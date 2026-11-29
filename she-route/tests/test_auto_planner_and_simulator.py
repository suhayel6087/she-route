"""Isolated integration & acceptance tests for Automatic Trip Planner, Dynamic What-If Simulator, and Versioning."""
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


def _mock_http_factory():
    """Return realistic deterministic mock responses for Nominatim, OSRM, Overpass, and Open-Meteo."""
    def _mock_get(url, params=None, **kwargs):
        r = MagicMock()
        r.status_code = 200
        r.raise_for_status = lambda: None
        u = url.lower()
        if "nominatim" in u:
            q = (params or {}).get("q", "").lower()
            if "delhi" in q:
                r.json.return_value = [{"name": "New Delhi", "display_name": "New Delhi, Delhi, India", "lat": "28.6139", "lon": "77.2090", "address": {"state": "Delhi", "country": "India"}}]
            elif "jaipur" in q or "nahargarh" in q:
                r.json.return_value = [{"name": "Nahargarh Fort", "display_name": "Nahargarh Fort, Jaipur, Rajasthan, India", "lat": "26.9373", "lon": "75.8155", "address": {"state": "Rajasthan", "country": "India"}}]
            elif "udaipur" in q:
                r.json.return_value = [{"name": "Udaipur", "display_name": "Udaipur, Rajasthan, India", "lat": "24.5854", "lon": "73.7125", "address": {"state": "Rajasthan", "country": "India"}}]
            else:
                r.json.return_value = [{"name": "Jaipur", "display_name": "Jaipur, Rajasthan, India", "lat": "26.9124", "lon": "75.7873", "address": {"state": "Rajasthan", "country": "India"}}]
            return r
        if "open-meteo" in u:
            dep = (params or {}).get("start_date", date.today().isoformat())
            r.json.return_value = {
                "daily": {
                    "time": [dep],
                    "temperature_2m_max": [31.0],
                    "temperature_2m_min": [18.0],
                    "precipitation_probability_max": [10],
                    "weathercode": [0],
                }
            }
            return r
        # OSRM
        r.json.return_value = {
            "code": "Ok",
            "routes": [
                {"distance": 272000, "duration": 16800, "geometry": {"coordinates": [[77.2090, 28.6139], [75.7873, 26.9124]]}},
                {"distance": 290000, "duration": 18000, "geometry": {"coordinates": [[77.2090, 28.6139], [76.50, 27.60], [75.7873, 26.9124]]}},
            ],
        }
        return r

    def _mock_post(url, data=None, **kwargs):
        ql = (data or {}).get("data", "")
        r = MagicMock()
        r.status_code = 200
        if 'way["highway"]["lit"]' in ql:
            r.json.return_value = {"elements": [{"type": "way", "tags": {"highway": "primary", "lit": "yes"}}]}
            return r
        if "tourism" in ql and "restaurant" in ql:
            r.json.return_value = {
                "elements": [
                    {"type": "node", "id": 101, "lat": 26.915, "lon": 75.792, "tags": {"tourism": "hotel", "name": "Hotel Pearl Palace Heritage", "stars": "4", "internet_access": "yes"}},
                    {"type": "node", "id": 102, "lat": 26.913, "lon": 75.788, "tags": {"tourism": "hostel", "name": "Zostel Jaipur Women Hostel", "internet_access": "yes"}},
                    {"type": "node", "id": 201, "lat": 26.918, "lon": 75.801, "tags": {"amenity": "restaurant", "name": "Lassiwala Veg Kitchen", "diet:vegetarian": "yes", "cuisine": "indian"}},
                    {"type": "node", "id": 202, "lat": 26.921, "lon": 75.805, "tags": {"amenity": "cafe", "name": "Wind View Cafe", "diet:vegetarian": "yes", "cuisine": "cafe"}},
                    {"type": "node", "id": 301, "lat": 26.9239, "lon": 75.8267, "tags": {"tourism": "attraction", "name": "Hawa Mahal", "opening_hours": "09:00-17:00"}},
                    {"type": "node", "id": 302, "lat": 26.9258, "lon": 75.8237, "tags": {"tourism": "museum", "name": "City Palace Museum", "opening_hours": "09:30-17:30"}},
                    {"type": "node", "id": 303, "lat": 26.9248, "lon": 75.8246, "tags": {"tourism": "attraction", "name": "Jantar Mantar", "fee": "no"}},
                    {"type": "node", "id": 304, "lat": 26.9010, "lon": 75.8060, "tags": {"leisure": "park", "name": "Central Park Walk", "fee": "no"}},
                    {"type": "node", "id": 305, "lat": 26.9110, "lon": 75.8090, "tags": {"tourism": "gallery", "name": "Albert Hall Museum", "opening_hours": "09:00-17:00"}},
                    {"type": "node", "id": 306, "lat": 26.9370, "lon": 75.8150, "tags": {"tourism": "viewpoint", "name": "Nahargarh Sunset Viewpoint", "fee": "no"}},
                ]
            }
            return r
        # Safety intelligence Overpass query
        r.json.return_value = {
            "elements": [
                {"type": "node", "id": 401, "lat": 26.914, "lon": 75.790, "tags": {"amenity": "police", "name": "MI Road Police Station"}},
                {"type": "node", "id": 402, "lat": 26.916, "lon": 75.795, "tags": {"amenity": "hospital", "name": "SMS Hospital"}},
                {"type": "node", "id": 403, "lat": 26.917, "lon": 75.796, "tags": {"amenity": "pharmacy", "name": "Apollo Pharmacy"}},
                {"type": "node", "id": 404, "lat": 26.919, "lon": 75.788, "tags": {"railway": "station", "name": "Jaipur Junction"}},
            ]
        }
        return r

    return _mock_get, _mock_post


class AutoPlannerAndSimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls._tmpdir.name) / "test_auto_sim.db"
        os.environ["SHE_ROUTE_DB_PATH"] = str(cls.db_path)
        os.environ["SHE_ROUTE_SECRET_KEY"] = "test-auto-sim-secret-key"

        from core import config, geo_service
        config.DB_PATH = cls.db_path
        config.SECRET_KEY = "test-auto-sim-secret-key"
        config.NOMINATIM_MIN_INTERVAL_SECONDS = 0.0
        geo_service.clear_geo_cache()

        from backend.api import create_app
        cls.port = 18771
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        uv_cfg = uvicorn.Config(create_app(), host="127.0.0.1", port=cls.port, log_level="error", access_log=False)
        cls.server = uvicorn.Server(uv_cfg)
        cls.server.install_signal_handlers = lambda: None
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        for _ in range(50):
            try:
                if requests.get(f"{cls.base_url}/api/health", timeout=0.5).ok:
                    break
            except requests.RequestException:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=3)
        cls._tmpdir.cleanup()

    def _hdr(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def test_16_part_f_acceptance_scenarios(self) -> None:
        from core import geo_service
        mock_get, mock_post = _mock_http_factory()
        geo_service.clear_geo_cache()

        # Register User A & User B for isolation verification
        tok_a = requests.post(
            f"{self.base_url}/api/auth/register",
            json={"email": "planner_a@example.com", "password": "passwordA1", "full_name": "Priya A", "preferred_currency": "INR"},
            timeout=5,
        ).json()["data"]["token"]
        tok_b = requests.post(
            f"{self.base_url}/api/auth/register",
            json={"email": "planner_b@example.com", "password": "passwordB1", "full_name": "Neha B", "preferred_currency": "INR"},
            timeout=5,
        ).json()["data"]["token"]

        dep = (date.today() + timedelta(days=3)).isoformat()
        ret = (date.today() + timedelta(days=5)).isoformat()

        with patch.object(geo_service._HTTP, "get", side_effect=mock_get), patch.object(geo_service._HTTP, "post", side_effect=mock_post):
            # Case 1: Generate a trip within budget
            res_ok = requests.post(
                f"{self.base_url}/api/trips/auto-plan",
                headers=self._hdr(tok_a),
                json={
                    "title": "Jaipur Comfort Auto Trip",
                    "origin_name": "New Delhi",
                    "destination_name": "Jaipur",
                    "departure_date": dep,
                    "return_date": ret,
                    "num_travellers": 1,
                    "available_budget": 25000.0,
                    "preferred_currency": "INR",
                    "transport_preference": "Balanced (Cost & Time)",
                    "accommodation_tier": "Mid-Range Safe Stay",
                    "food_preference": "Pure Vegetarian",
                    "interests": ["Heritage & Museums", "Nature & Parks"],
                    "auto_optimize": True,
                },
                timeout=15,
            )
            self.assertEqual(res_ok.status_code, 201, res_ok.text)
            bundle = res_ok.json()["data"]
            trip_id = bundle["trip"]["id"]
            budget_id = bundle["trip"]["budgets"][0]["id"]
            self.assertTrue(bundle["has_auto_plan"])
            self.assertEqual(bundle["version_number"], 1)
            bd = bundle["plan"]["budget_breakdown"]
            self.assertLessEqual(bd["total_estimated_cost"], 25000.0)
            self.assertGreater(len(bundle["itinerary"]["activities"]), 6)
            self.assertTrue(any(a["activity_type"] == "meal" for a in bundle["itinerary"]["activities"]))
            self.assertTrue(any(a["activity_type"] == "transport" for a in bundle["itinerary"]["activities"]))
            self.assertGreaterEqual(bundle["plan"]["safety_summary"]["police_count"], 1)
            self.assertGreaterEqual(len(bundle["plan"]["transport"]["options"]), 4)

            # Log an actual expense BEFORE simulating/applying to ensure actual expenses are NEVER overwritten!
            act_log = requests.post(
                f"{self.base_url}/api/budgets/{budget_id}/actual-expenses",
                headers=self._hdr(tok_a),
                json={"expense_name": "Advance Booking Fee", "category_group": "additional", "amount": 500.0, "expense_date": date.today().isoformat(), "payment_method": "UPI"},
                timeout=5,
            )
            self.assertEqual(act_log.status_code, 201)

            # Case 2: Generate a trip that initially exceeds budget -> triggers optimization_log
            res_tight = requests.post(
                f"{self.base_url}/api/trips/auto-plan",
                headers=self._hdr(tok_a),
                json={
                    "title": "Tight Budget Jaipur",
                    "origin_name": "New Delhi",
                    "destination_name": "Jaipur",
                    "departure_date": dep,
                    "return_date": ret,
                    "num_travellers": 1,
                    "available_budget": 5500.0,
                    "preferred_currency": "INR",
                    "transport_preference": "Flight Preferred",
                    "accommodation_tier": "Comfort / Boutique",
                    "auto_optimize": True,
                },
                timeout=15,
            )
            self.assertEqual(res_tight.status_code, 201, res_tight.text)
            tight_plan = res_tight.json()["data"]["plan"]
            self.assertTrue(len(tight_plan["optimization_log"]) >= 2)
            self.assertNotEqual(tight_plan["transport"]["selected"]["mode"], "Flight")

            # Case 3: Replace hotel & verify recalculation
            alt_hotel = bundle["plan"]["accommodation"]["options"][-1]
            sim_hotel = requests.post(
                f"{self.base_url}/api/simulator/run",
                headers=self._hdr(tok_a),
                json={"trip_id": trip_id, "selected_hotel_id": alt_hotel["id"]},
                timeout=10,
            ).json()["data"]
            self.assertNotEqual(sim_hotel["simulated"]["total_planned_expenses"], sim_hotel["baseline"]["total_planned_expenses"])
            self.assertTrue(any(alt_hotel["name"] in a.get("accommodation_name", "") for a in sim_hotel["changed_itinerary"]))

            # Case 4: Change transport mode & verify outbound/return itinerary updates
            sim_tr = requests.post(
                f"{self.base_url}/api/simulator/run",
                headers=self._hdr(tok_a),
                json={"trip_id": trip_id, "new_transport_mode": "Bus"},
                timeout=10,
            ).json()["data"]
            self.assertTrue(any("Bus" in a["title"] for a in sim_tr["changed_itinerary"] if a["activity_type"] == "transport"))

            # Case 5: Extend trip by +1 day -> nights, meals & Day 4 itinerary generated
            sim_ext = requests.post(
                f"{self.base_url}/api/simulator/run",
                headers=self._hdr(tok_a),
                json={"trip_id": trip_id, "extra_days": 1},
                timeout=10,
            ).json()["data"]
            self.assertEqual(sim_ext["simulated"]["num_days"], 4)
            self.assertEqual(max(a["day_number"] for a in sim_ext["changed_itinerary"]), 4)
            self.assertGreater(sim_ext["simulated"]["total_planned_expenses"], sim_ext["baseline"]["total_planned_expenses"])

            # Case 6: Add another traveller -> recalculated meals, transport, rooms & per-person breakdown
            sim_trav = requests.post(
                f"{self.base_url}/api/simulator/run",
                headers=self._hdr(tok_a),
                json={"trip_id": trip_id, "travellers_delta": 1},
                timeout=10,
            ).json()["data"]
            self.assertEqual(sim_trav["simulated"]["num_travellers"], 2)
            self.assertGreater(sim_trav["simulated"]["total_planned_expenses"], sim_trav["baseline"]["total_planned_expenses"])

            # Case 7: Add and remove an attraction
            first_act_id = bundle["itinerary"]["activities"][2]["id"]
            sim_att = requests.post(
                f"{self.base_url}/api/simulator/run",
                headers=self._hdr(tok_a),
                json={"trip_id": trip_id, "add_attraction_names": ["Nahargarh Fort"], "cancelled_activity_ids": [first_act_id]},
                timeout=10,
            ).json()["data"]
            self.assertTrue(any("Nahargarh" in a["title"] for a in sim_att["changed_itinerary"]))

            # Case 8 & 9: Simulate unexpected emergency expense -> over-budget -> Optimise scenario
            sim_emerg = requests.post(
                f"{self.base_url}/api/simulator/optimize",
                headers=self._hdr(tok_a),
                json={"trip_id": trip_id, "emergency_expense": 22000.0},
                timeout=10,
            ).json()["data"]
            self.assertGreater(sim_emerg["simulated"]["total_planned_expenses"], 25000.0)
            self.assertIsNotNone(sim_emerg["optimized_alternative"])
            self.assertLess(
                sim_emerg["optimized_alternative"]["budget_breakdown"]["total_estimated_cost"],
                sim_emerg["simulated"]["total_planned_expenses"],
            )
            self.assertGreaterEqual(len(sim_emerg["comparison"]), 6)

            # Case 10: Save scenario WITHOUT changing original saved trip
            sc_save = requests.post(
                f"{self.base_url}/api/trips/{trip_id}/scenarios",
                headers=self._hdr(tok_a),
                json={"name": "+1 Day Jaipur", "inputs": {"extra_days": 1}, "result": sim_ext},
                timeout=10,
            )
            self.assertEqual(sc_save.status_code, 201)
            sc_id = sc_save.json()["data"]["id"]
            orig_after_save = requests.get(f"{self.base_url}/api/trips/{trip_id}", headers=self._hdr(tok_a), timeout=5).json()["data"]
            self.assertEqual(orig_after_save["num_days"], 3)  # Untouched!

            # Case 11: Apply saved scenario -> updates trip, budget & itinerary atomically; preserves actual expenses
            applied_res = requests.post(
                f"{self.base_url}/api/simulator/apply",
                headers=self._hdr(tok_a),
                json={"trip_id": trip_id, "scenario_id": sc_id, "label": "Extend to 4 days"},
                timeout=10,
            )
            self.assertEqual(applied_res.status_code, 200, applied_res.text)
            applied_bundle = applied_res.json()["data"]
            self.assertEqual(applied_bundle["trip"]["num_days"], 4)
            self.assertEqual(max(a["day_number"] for a in applied_bundle["itinerary"]["activities"]), 4)
            self.assertEqual(applied_bundle["trip"]["budgets"][0]["summary"]["total_actual_expenses"], 500.0)

            # Case 12: Individual day regeneration + Restore earlier version v1
            regen = requests.post(
                f"{self.base_url}/api/trips/{trip_id}/plan/regenerate-day",
                headers=self._hdr(tok_a),
                json={"day_number": 2},
                timeout=10,
            )
            self.assertEqual(regen.status_code, 200)

            versions = requests.get(f"{self.base_url}/api/trips/{trip_id}/versions", headers=self._hdr(tok_a), timeout=5).json()["data"]
            self.assertGreaterEqual(len(versions), 2)
            v1 = min(versions, key=lambda v: v["version_number"])
            restored = requests.post(
                f"{self.base_url}/api/trips/{trip_id}/versions/{v1['id']}/restore",
                headers=self._hdr(tok_a),
                json={},
                timeout=10,
            ).json()["data"]
            self.assertEqual(restored["trip"]["num_days"], 3)
            self.assertEqual(restored["trip"]["budgets"][0]["summary"]["total_actual_expenses"], 500.0)

            # Case 13: User-level isolation (User B blocked from User A's plan, scenarios, versions, apply)
            self.assertEqual(requests.get(f"{self.base_url}/api/trips/{trip_id}/plan", headers=self._hdr(tok_b), timeout=5).status_code, 404)
            self.assertEqual(requests.get(f"{self.base_url}/api/trips/{trip_id}/scenarios", headers=self._hdr(tok_b), timeout=5).status_code, 404)
            self.assertEqual(requests.get(f"{self.base_url}/api/trips/{trip_id}/versions", headers=self._hdr(tok_b), timeout=5).status_code, 404)
            self.assertEqual(requests.delete(f"{self.base_url}/api/scenarios/{sc_id}", headers=self._hdr(tok_b), timeout=5).status_code, 404)

        # Case 14: External API failure resilience (all external APIs offline -> no crash, clear unverified labeling)
        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "get", side_effect=requests.ConnectionError("offline")), \
             patch.object(geo_service._HTTP, "post", side_effect=requests.Timeout("overpass down")):
            res_offline = requests.post(
                f"{self.base_url}/api/trips/auto-plan",
                headers=self._hdr(tok_a),
                json={
                    "title": "Offline Plan Test",
                    "origin_name": "Mumbai",
                    "destination_name": "Pune",
                    "departure_date": dep,
                    "return_date": ret,
                    "num_travellers": 1,
                    "available_budget": 12000.0,
                },
                timeout=15,
            )
            self.assertEqual(res_offline.status_code, 201, res_offline.text)
            off_plan = res_offline.json()["data"]["plan"]
            self.assertFalse(off_plan["accommodation"]["selected"]["verified_property"])
            self.assertFalse(off_plan["safety_summary"]["available"])

    def test_streamlit_apptest_trips_and_simulator_smoke(self) -> None:
        from core import auth_service, config, geo_service
        from services import api_client
        from streamlit.testing.v1 import AppTest

        config.API_PORT = self.port
        config.API_URL = self.base_url
        reg = auth_service.register_user("ui_auto@example.com", "pass1234", "UI Auto User")
        mock_get, mock_post = _mock_http_factory()
        geo_service.clear_geo_cache()
        api_client.ensure_backend_running.clear()

        # Pre-seed an auto-planned trip via REST API so Simulator renders full rich tabs cleanly
        dep = (date.today() + timedelta(days=4)).isoformat()
        ret = (date.today() + timedelta(days=6)).isoformat()
        with patch.object(geo_service._HTTP, "get", side_effect=mock_get), patch.object(geo_service._HTTP, "post", side_effect=mock_post):
            created = requests.post(
                f"{self.base_url}/api/trips/auto-plan",
                headers=self._hdr(reg["token"]),
                json={
                    "title": "UI Jaipur Smoke",
                    "origin_name": "New Delhi",
                    "destination_name": "Jaipur",
                    "departure_date": dep,
                    "return_date": ret,
                    "num_travellers": 1,
                    "available_budget": 20000.0,
                },
                timeout=15,
            ).json()["data"]

            for page_name in ("🧳 Trip Planner", "📅 Itinerary Planner", "🔮 What-If Simulator"):
                at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
                at.session_state["authenticated"] = True
                at.session_state["auth_token"] = reg["token"]
                at.session_state["user"] = reg["user"]
                at.session_state["selected_trip_id"] = created["trip"]["id"]
                at.session_state["itinerary_trip_id"] = created["trip"]["id"]
                at.session_state["sim_trip_id"] = created["trip"]["id"]
                at.session_state["nav_page"] = page_name
                at.run()
                self.assertEqual(len(at.exception), 0, f"Exception on {page_name}: {[str(e.value) for e in at.exception]}")


if __name__ == "__main__":
    unittest.main()
