"""End-to-end integration tests covering auth, isolation, budgets, itineraries, reports, simulator, and persistence."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
import uvicorn

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
for venv_sp in [APP_DIR.parent / ".venv" / "Lib" / "site-packages", APP_DIR / ".venv-1" / "Lib" / "site-packages"]:
    if venv_sp.exists() and str(venv_sp) not in sys.path:
        sys.path.append(str(venv_sp))


class SheRouteEndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls._tmpdir.name) / "test_sheroute.db"
        os.environ["SHE_ROUTE_DB_PATH"] = str(cls.db_path)
        os.environ["SHE_ROUTE_SECRET_KEY"] = "test-secret-key-for-integration-suite"
        os.environ["SHE_ROUTE_MODERATOR_KEY"] = "TEST-MOD-KEY"

        from core import config
        config.DB_PATH = cls.db_path
        config.SECRET_KEY = "test-secret-key-for-integration-suite"
        config.MODERATOR_KEY = "TEST-MOD-KEY"

        from backend.api import create_app
        cls.port = 18765
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls._start_server(create_app())

    @classmethod
    def _start_server(cls, asgi_app) -> None:
        uv_cfg = uvicorn.Config(asgi_app, host="127.0.0.1", port=cls.port, log_level="error", access_log=False)
        cls.server = uvicorn.Server(uv_cfg)
        cls.server.install_signal_handlers = lambda: None
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        for _ in range(50):
            try:
                r = requests.get(f"{cls.base_url}/api/health", timeout=0.5)
                if r.ok:
                    return
            except requests.RequestException:
                time.sleep(0.1)
        raise RuntimeError("Test API server did not start.")

    @classmethod
    def _stop_server(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=3)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._stop_server()
        cls._tmpdir.cleanup()

    def _hdr(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def test_full_workflow_and_user_isolation(self) -> None:
        # 1. Register two separate user accounts (User A = traveler, User B = moderator)
        r_a = requests.post(
            f"{self.base_url}/api/auth/register",
            json={
                "email": "alice@example.com",
                "password": "passwordA1",
                "full_name": "Alice Traveler",
                "preferred_currency": "INR",
                "emergency_contact": "Mom +91 99999 00001",
            },
            timeout=5,
        )
        self.assertEqual(r_a.status_code, 201, r_a.text)
        token_a = r_a.json()["data"]["token"]

        r_b = requests.post(
            f"{self.base_url}/api/auth/register",
            json={
                "email": "bob@example.com",
                "password": "passwordB1",
                "full_name": "Bob Moderator",
                "preferred_currency": "USD",
                "moderator_key": "TEST-MOD-KEY",
            },
            timeout=5,
        )
        self.assertEqual(r_b.status_code, 201, r_b.text)
        token_b = r_b.json()["data"]["token"]
        self.assertEqual(r_b.json()["data"]["user"]["role"], "moderator")

        # 2. Protected route rejection without token & logout invalidation
        r_unauth = requests.get(f"{self.base_url}/api/dashboard", timeout=5)
        self.assertEqual(r_unauth.status_code, 401)

        r_out = requests.post(f"{self.base_url}/api/auth/logout", headers=self._hdr(token_a), timeout=5)
        self.assertEqual(r_out.status_code, 200)
        r_after_out = requests.get(f"{self.base_url}/api/dashboard", headers=self._hdr(token_a), timeout=5)
        self.assertEqual(r_after_out.status_code, 401)

        # Log back in as Alice
        r_login = requests.post(
            f"{self.base_url}/api/auth/login",
            json={"email": "alice@example.com", "password": "passwordA1"},
            timeout=5,
        )
        self.assertEqual(r_login.status_code, 200)
        token_a = r_login.json()["data"]["token"]

        # 3. Clean zero-state dashboard for new user
        dash_0 = requests.get(f"{self.base_url}/api/dashboard", headers=self._hdr(token_a), timeout=5).json()["data"]
        self.assertEqual(dash_0["travel_overview"]["total_trips"], 0)
        self.assertEqual(dash_0["financial_overview"]["total_planned_budget"], 0.0)
        self.assertEqual(dash_0["financial_overview"]["actual_expenses"], 0.0)
        self.assertEqual(dash_0["safety_overview"]["verified_reports_count"], 0)

        # 4. Create upcoming trip & completed trip for Alice
        dep = (date.today() + timedelta(days=3)).isoformat()
        ret = (date.today() + timedelta(days=5)).isoformat()
        tr_res = requests.post(
            f"{self.base_url}/api/trips",
            headers=self._hdr(token_a),
            json={
                "title": "Jaipur Solo Trip",
                "origin_name": "Delhi",
                "origin_lat": 28.6139,
                "origin_lon": 77.2090,
                "destination_name": "Jaipur",
                "destination_lat": 26.9124,
                "destination_lon": 75.7873,
                "departure_date": dep,
                "return_date": ret,
                "num_travellers": 2,
                "available_budget": 20000.0,
                "preferred_currency": "INR",
            },
            timeout=5,
        )
        self.assertEqual(tr_res.status_code, 201, tr_res.text)
        trip = tr_res.json()["data"]
        trip_id = trip["id"]
        budget_id = trip["budgets"][0]["id"]
        itin_id = trip["itinerary"]["id"]
        self.assertEqual(trip["num_days"], 3)
        self.assertEqual(trip["status"], "upcoming")

        # 5. Edit trip & verify user isolation (Bob cannot see or delete Alice's trip)
        r_bob_get = requests.get(f"{self.base_url}/api/trips/{trip_id}", headers=self._hdr(token_b), timeout=5)
        self.assertEqual(r_bob_get.status_code, 404)
        r_bob_list = requests.get(f"{self.base_url}/api/trips", headers=self._hdr(token_b), timeout=5).json()["data"]
        self.assertEqual(len(r_bob_list), 0)

        r_upd = requests.put(
            f"{self.base_url}/api/trips/{trip_id}",
            headers=self._hdr(token_a),
            json={"title": "Jaipur Heritage Trip", "available_budget": 24000.0},
            timeout=5,
        )
        self.assertEqual(r_upd.status_code, 200)
        self.assertEqual(r_upd.json()["data"]["title"], "Jaipur Heritage Trip")

        # 6 & 7. Planned expenses across Transportation, Accommodation (2 rooms x 2 nights x 1500 = 6000), Food, Activity, Additional
        requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/planned-expenses",
            headers=self._hdr(token_a),
            json={"category_group": "transportation", "subcategory": "Train", "item_name": "Shatabdi Express", "amount": 2400.0},
            timeout=5,
        )
        requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/planned-expenses",
            headers=self._hdr(token_a),
            json={
                "category_group": "accommodation",
                "subcategory": "Hotel",
                "item_name": "Pearl Palace",
                "check_in_date": dep,
                "check_out_date": (date.today() + timedelta(days=5)).isoformat(),
                "num_rooms": 2,
                "cost_per_night": 1500.0,
            },
            timeout=5,
        )
        requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/planned-expenses",
            headers=self._hdr(token_a),
            json={"category_group": "food", "subcategory": "Dinner", "item_name": "Daily Meals", "amount": 3000.0},
            timeout=5,
        )
        requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/planned-expenses",
            headers=self._hdr(token_a),
            json={"category_group": "activity", "subcategory": "Tourist Attraction", "item_name": "Amer Fort", "amount": 1100.0},
            timeout=5,
        )
        requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/planned-expenses",
            headers=self._hdr(token_a),
            json={"category_group": "additional", "subcategory": "Emergency reserve", "item_name": "Reserve", "amount": 1500.0},
            timeout=5,
        )

        # 8 & 9. Actual expenses + exact calculations check
        requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/actual-expenses",
            headers=self._hdr(token_a),
            json={"expense_name": "Train Tickets", "category_group": "transportation", "amount": 2500.0, "expense_date": date.today().isoformat(), "payment_method": "UPI"},
            timeout=5,
        )
        act2 = requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/actual-expenses",
            headers=self._hdr(token_a),
            json={"expense_name": "Cab Advance", "category_group": "transportation", "amount": 15500.0, "expense_date": date.today().isoformat(), "payment_method": "Credit Card"},
            timeout=5,
        ).json()["data"]
        summary = act2["budget"]["summary"]
        # Total planned = 2400 + 6000 + 3000 + 1100 + 1500 = 14000
        self.assertEqual(summary["total_accommodation_cost"], 6000.0)
        self.assertEqual(summary["total_estimated_trip_cost"], 14000.0)
        self.assertEqual(summary["total_actual_expenses"], 18000.0)
        # Available budget on budget row = 20000 => remaining = 20000 - 18000 = 2000; utilization = 90.0%
        self.assertEqual(summary["remaining_budget"], 2000.0)
        self.assertEqual(summary["budget_utilization_pct"], 90.0)
        self.assertEqual(summary["cost_per_person"], 7000.0)  # 14000 / 2
        self.assertEqual(round(summary["cost_per_day"], 2), round(14000.0 / 3, 2))
        self.assertTrue(any(a["code"] == "approaching_limit" for a in summary["alerts"]))

        # 10. Duplicate & reopen budget
        dup = requests.post(
            f"{self.base_url}/api/budgets/{budget_id}/duplicate",
            headers=self._hdr(token_a),
            json={"name": "Jaipur Backup Budget"},
            timeout=5,
        ).json()["data"]
        self.assertEqual(dup["summary"]["total_estimated_trip_cost"], 14000.0)

        # 11 & 12. Multi-day itinerary activities + reorder
        a1 = requests.post(
            f"{self.base_url}/api/itineraries/{itin_id}/activities",
            headers=self._hdr(token_a),
            json={"day_number": 1, "title": "Hawa Mahal", "start_time": "09:00", "end_time": "10:30", "estimated_cost": 200.0},
            timeout=5,
        )
        self.assertEqual(a1.status_code, 201)
        a2 = requests.post(
            f"{self.base_url}/api/itineraries/{itin_id}/activities",
            headers=self._hdr(token_a),
            json={"day_number": 1, "title": "City Palace", "start_time": "11:00", "end_time": "13:00", "estimated_cost": 700.0},
            timeout=5,
        ).json()["data"]
        act_ids = [x["id"] for x in a2["days"][0]["activities"]]
        requests.post(
            f"{self.base_url}/api/itineraries/{itin_id}/reorder",
            headers=self._hdr(token_a),
            json={"day_number": 1, "ordered_ids": list(reversed(act_ids))},
            timeout=5,
        )
        itin_after = requests.get(f"{self.base_url}/api/trips/{trip_id}/itinerary", headers=self._hdr(token_a), timeout=5).json()["data"]
        self.assertEqual(itin_after["days"][0]["activities"][0]["title"], "City Palace")

        # 13 & 14. Geo search & route endpoints (mocked OSM response verifies real parsing & error handling)
        from core import config as cfg, geo_service
        cfg.NOMINATIM_MIN_INTERVAL_SECONDS = 0.0
        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "get") as mock_get, patch.object(geo_service._HTTP, "post") as mock_post:
            def _fake_get(url, **kwargs):
                resp = MagicMock()
                resp.status_code = 200
                resp.raise_for_status = lambda: None
                if "nominatim" in url:
                    resp.json.return_value = [
                        {"name": "Jaipur", "display_name": "Jaipur, Rajasthan, India", "lat": "26.9124", "lon": "75.7873", "osm_id": "123", "address": {"state": "Rajasthan", "country": "India"}, "type": "city"}
                    ]
                else:
                    resp.json.return_value = {
                        "code": "Ok",
                        "routes": [
                            {"distance": 12000, "duration": 1500, "geometry": {"coordinates": [[75.80, 26.91], [75.82, 26.92]]}, "legs": [{"steps": [1, 2]}]},
                            {"distance": 14500, "duration": 1320, "geometry": {"coordinates": [[75.80, 26.91], [75.81, 26.925], [75.82, 26.92]]}, "legs": [{"steps": [1, 2, 3]}]},
                        ],
                    }
                return resp

            mock_get.side_effect = _fake_get
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = lambda: None
            mock_post.return_value.json.return_value = {
                "elements": [
                    {"type": "node", "lat": 26.915, "lon": 75.81, "tags": {"amenity": "police", "name": "MI Road Police Post"}},
                    {"type": "node", "lat": 26.916, "lon": 75.812, "tags": {"amenity": "hospital", "name": "City Hospital"}},
                    {"type": "way", "tags": {"highway": "primary", "lit": "yes"}},
                ]
            }

            geo_res = requests.get(f"{self.base_url}/api/geo/search", params={"q": "Jaipur"}, headers=self._hdr(token_a), timeout=5).json()["data"]
            self.assertTrue(geo_res["available"])
            self.assertEqual(geo_res["results"][0]["name"], "Jaipur")

            rt_res = requests.get(
                f"{self.base_url}/api/geo/route",
                params={"src_lat": 26.91, "src_lon": 75.80, "dst_lat": 26.92, "dst_lon": 75.82},
                headers=self._hdr(token_a),
                timeout=5,
            ).json()["data"]
            self.assertTrue(rt_res["available"])
            self.assertNotIn("routes", rt_res)
            self.assertEqual(rt_res["recommended_route"]["mode_label"], "Recommended Route")
            self.assertEqual(rt_res["recommended_route"]["distance_km"], 12.0)
            self.assertEqual(rt_res["recommended_route"]["duration_min"], 25.0)
            self.assertGreaterEqual(rt_res["recommended_route"]["corridor_metrics"]["police_count"], 1)

        # 15 & 16. Community report submission (always Pending review) + non-moderator forbidden + moderator verify + notification
        rep = requests.post(
            f"{self.base_url}/api/reports",
            headers=self._hdr(token_a),
            json={
                "location_name": "MI Road Underpass",
                "lat": 26.917,
                "lon": 75.806,
                "category": "Poor lighting",
                "description": "Street lights out near the pedestrian crossing.",
                "severity": 3,
                "observed_at": "2026-11-26T18:30:00",
            },
            timeout=5,
        )
        self.assertEqual(rep.status_code, 201, rep.text)
        rep_id = rep.json()["data"]["id"]
        self.assertEqual(rep.json()["data"]["status"], "Pending review")

        # Alice cannot self-verify
        r_self_mod = requests.patch(
            f"{self.base_url}/api/reports/{rep_id}/status",
            headers=self._hdr(token_a),
            json={"status": "Verified"},
            timeout=5,
        )
        self.assertEqual(r_self_mod.status_code, 403)

        # Bob (moderator) verifies it
        r_mod = requests.patch(
            f"{self.base_url}/api/reports/{rep_id}/status",
            headers=self._hdr(token_b),
            json={"status": "Verified", "moderation_note": "Confirmed by municipal feed."},
            timeout=5,
        )
        self.assertEqual(r_mod.status_code, 200)
        self.assertEqual(r_mod.json()["data"]["status"], "Verified")

        # Alice receives report_status + upcoming_trip + budget_warning notifications
        dash_alice = requests.get(f"{self.base_url}/api/dashboard", headers=self._hdr(token_a), timeout=5).json()["data"]
        self.assertEqual(dash_alice["travel_overview"]["total_trips"], 1)
        self.assertEqual(dash_alice["financial_overview"]["actual_expenses"], 18000.0)
        notifs_alice = requests.get(f"{self.base_url}/api/notifications", headers=self._hdr(token_a), timeout=5).json()["data"]
        types_seen = {n["notif_type"] for n in notifs_alice["items"]}
        self.assertIn("report_status", types_seen)
        self.assertIn("budget_warning", types_seen)
        self.assertIn("upcoming_trip", types_seen)

        # 17. Deterministic What-If Simulator
        sim = requests.post(
            f"{self.base_url}/api/simulator/run",
            headers=self._hdr(token_a),
            json={
                "trip_id": trip_id,
                "budget_id": budget_id,
                "budget_delta": 5000.0,
                "accommodation_pct_change": 10.0,
                "extra_days": 1,
                "cancelled_activity_ids": [act_ids[0]],
            },
            timeout=5,
        )
        self.assertEqual(sim.status_code, 200, sim.text)
        sim_data = sim.json()["data"]
        self.assertEqual(sim_data["simulated"]["available_budget"], 25000.0)
        self.assertEqual(sim_data["simulated"]["num_days"], 4)
        self.assertGreater(sim_data["simulated"]["total_planned_expenses"], sim_data["baseline"]["total_planned_expenses"])

        # 18. Restart server & confirm database persistence
        self._stop_server()
        from backend.api import create_app
        self._start_server(create_app())

        r_persist = requests.get(f"{self.base_url}/api/trips/{trip_id}", headers=self._hdr(token_a), timeout=5)
        self.assertEqual(r_persist.status_code, 200)
        self.assertEqual(r_persist.json()["data"]["title"], "Jaipur Heritage Trip")
        self.assertEqual(len(r_persist.json()["data"]["itinerary"]["activities"]), 2)

        # 19. Profile & password change + login with new password
        r_pw = requests.post(
            f"{self.base_url}/api/profile/change-password",
            headers=self._hdr(token_a),
            json={"current_password": "passwordA1", "new_password": "passwordA2"},
            timeout=5,
        )
        self.assertEqual(r_pw.status_code, 200)
        r_relogin = requests.post(
            f"{self.base_url}/api/auth/login",
            json={"email": "alice@example.com", "password": "passwordA2"},
            timeout=5,
        )
        self.assertEqual(r_relogin.status_code, 200)


if __name__ == "__main__":
    unittest.main()
