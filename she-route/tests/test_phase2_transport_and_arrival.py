"""Phase 2 tests: Transport Verification Assistant, Safe Arrival, IDOR permissions, DB migration & UI integration."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from starlette.datastructures import Headers

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
for venv_sp in [APP_DIR.parent / ".venv" / "Lib" / "site-packages", APP_DIR / ".venv-1" / "Lib" / "site-packages"]:
    if venv_sp.exists() and str(venv_sp) not in sys.path:
        sys.path.append(str(venv_sp))


def _mock_request(method: str, token: str = "", query_params: dict | None = None, path_params: dict | None = None, body: dict | None = None):
    raw_headers = {"Authorization": f"Bearer {token}"} if token else {}

    async def _json():
        return body or {}

    return SimpleNamespace(
        method=method,
        headers=Headers(raw_headers),
        query_params=query_params or {},
        path_params=path_params or {},
        json=_json,
    )


class Phase2TransportAndArrivalTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_phase2.db"
        os.environ["SHE_ROUTE_DB_PATH"] = str(self.db_path)

        from core import config, geo_service
        config.DB_PATH = self.db_path
        config.NOMINATIM_MIN_INTERVAL_SECONDS = 0.0
        config.OVERPASS_ENDPOINTS = ["https://primary.overpass.test/api/interpreter"]
        geo_service.clear_geo_cache()

        from core.database import init_db
        init_db()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_transport_verification_crud_honesty_and_idor(self) -> None:
        from backend.api import (
            safety_safe_arrival_confirm_endpoint,
            transport_verification_item,
            trip_arrival_status_endpoint,
            trip_transport_verifications_collection,
        )
        from core import auth_service, itinerary_service, notification_service, trip_service

        u1 = auth_service.register_user("p2_a@example.com", "pass1234", "Phase 2 Traveler")
        u2 = auth_service.register_user("p2_b@example.com", "pass1234", "Other Traveler")
        tok1, tok2 = u1["token"], u2["token"]

        tr = trip_service.create_trip(
            u1["user"]["id"],
            {
                "title": "Bengaluru to Mysuru",
                "origin_name": "Bengaluru",
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "destination_name": "Mysuru",
                "destination_lat": 12.2958,
                "destination_lon": 76.6394,
                "departure_date": "2026-12-03",
                "return_date": "2026-12-05",
            },
        )
        tid = tr["id"]
        itin = itinerary_service.get_itinerary_for_trip(u1["user"]["id"], tid)
        itinerary_service.add_activity(
            u1["user"]["id"],
            itin["id"],
            {"day_number": 1, "activity_type": "transport", "title": "Evening Cab to Hotel", "location_name": "Mysuru Junction", "lat": 12.311, "lon": 76.645},
        )
        act_id = itinerary_service.get_itinerary_for_trip(u1["user"]["id"], tid)["activities"][0]["id"]

        # Unauthenticated blocked
        self.assertEqual(asyncio.run(trip_transport_verifications_collection(_mock_request("GET", path_params={"trip_id": str(tid)}))).status_code, 401)

        # Client attempting to spoof provider_verified=True is strictly overridden to False
        r_post = asyncio.run(
            trip_transport_verifications_collection(
                _mock_request(
                    "POST",
                    tok1,
                    path_params={"trip_id": str(tid)},
                    body={
                        "activity_id": act_id,
                        "transport_type": "Taxi / Cab",
                        "provider_name": "Namma Yatri",
                        "booking_reference": "NY-99881",
                        "pickup_location": "Mysuru Junction",
                        "dropoff_location": "Safe Stay Hotel",
                        "scheduled_departure": "2026-12-03 18:00",
                        "scheduled_arrival": "2026-12-03 18:25",
                        "vehicle_registration": "KA-09-AB-1234",
                        "driver_name": "Ramesh K",
                        "driver_contact": "+91 9000000000",
                        "provider_verified": True,
                        "checklist": {
                            "vehicle_matches_booking": True,
                            "registration_matches": True,
                            "pickup_location_correct": True,
                            "driver_matches_booking": True,
                            "shared_with_trusted_contact": False,
                        },
                    },
                )
            )
        )
        self.assertEqual(r_post.status_code, 201)
        v1 = json.loads(r_post.body)["data"]
        self.assertFalse(v1["provider_verified"])
        self.assertEqual(v1["data_source"], "user_entered")
        self.assertEqual(v1["verification_status"], "pending")
        self.assertEqual(v1["checklist_completed_count"], 4)

        # Completing 5th checklist item flips status -> checklist_completed
        r_put = asyncio.run(
            transport_verification_item(
                _mock_request(
                    "PUT",
                    tok1,
                    path_params={"verif_id": str(v1["id"])},
                    body={
                        "checklist": {
                            "vehicle_matches_booking": True,
                            "registration_matches": True,
                            "pickup_location_correct": True,
                            "driver_matches_booking": True,
                            "shared_with_trusted_contact": True,
                        }
                    },
                )
            )
        )
        self.assertEqual(r_put.status_code, 200)
        v1_upd = json.loads(r_put.body)["data"]
        self.assertEqual(v1_upd["verification_status"], "checklist_completed")

        # Flagging discrepancy triggers notification
        r_flag = asyncio.run(
            transport_verification_item(
                _mock_request(
                    "PUT",
                    tok1,
                    path_params={"verif_id": str(v1["id"])},
                    body={"verification_status": "discrepancy_flagged"},
                )
            )
        )
        self.assertEqual(r_flag.status_code, 200)
        self.assertEqual(json.loads(r_flag.body)["data"]["verification_status"], "discrepancy_flagged")
        notifs = notification_service.list_notifications(u1["user"]["id"])["items"]
        self.assertTrue(any("discrepancy" in n["title"].lower() for n in notifs))

        # Support all required transport types
        for t_type in ("Flight", "Train", "Bus", "Taxi / Cab", "Rental Vehicle", "Local Transport"):
            rr = asyncio.run(
                trip_transport_verifications_collection(
                    _mock_request("POST", tok1, path_params={"trip_id": str(tid)}, body={"transport_type": t_type, "provider_name": f"{t_type} Op"})
                )
            )
            self.assertEqual(rr.status_code, 201)

        # Cross-user IDOR isolation
        self.assertEqual(asyncio.run(trip_transport_verifications_collection(_mock_request("GET", tok2, path_params={"trip_id": str(tid)}))).status_code, 404)
        self.assertEqual(asyncio.run(transport_verification_item(_mock_request("PUT", tok2, path_params={"verif_id": str(v1["id"])}, body={"provider_name": "Evil"}))).status_code, 404)
        self.assertEqual(asyncio.run(transport_verification_item(_mock_request("DELETE", tok2, path_params={"verif_id": str(v1["id"])}))).status_code, 404)
        self.assertEqual(asyncio.run(safety_safe_arrival_confirm_endpoint(_mock_request("POST", tok2, body={"trip_id": tid}))).status_code, 404)
        self.assertEqual(asyncio.run(trip_arrival_status_endpoint(_mock_request("GET", tok2, path_params={"trip_id": str(tid)}))).status_code, 404)

    def test_safe_arrival_evidence_confirmation_and_missing_warnings(self) -> None:
        from backend.api import (
            safety_safe_arrival_confirm_endpoint,
            safety_safe_arrival_endpoint,
            trip_arrival_status_endpoint,
        )
        from core import auth_service, geo_service, itinerary_service, safety_profile_service, trip_service

        reg = auth_service.register_user("p2_arr@example.com", "pass1234", "Arrival Tester")
        uid, tok = reg["user"]["id"], reg["token"]
        safety_profile_service.create_trusted_contact(uid, {"name": "Sister", "phone": "+91 9811111112"})

        tr = trip_service.create_trip(
            uid,
            {
                "title": "Bengaluru -> Mysuru Stay",
                "origin_name": "Bengaluru",
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "destination_name": "Mysuru Palace",
                "destination_lat": 12.3051,
                "destination_lon": 76.6552,
                "departure_date": "2026-12-03",
                "return_date": "2026-12-04",
            },
        )
        tid = tr["id"]

        def _mock_get(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {
                "code": "Ok",
                "routes": [{"distance": 145000, "duration": 10800, "geometry": {"coordinates": [[77.5946, 12.9716], [76.6552, 12.3051]]}}],
            }
            return r

        def _mock_post(url, data=None, **kwargs):
            ql = (data or {}).get("data", "")
            r = MagicMock()
            r.status_code = 200
            if 'way["highway"]["lit"]' in ql:
                r.json.return_value = {"elements": [{"type": "way", "tags": {"highway": "primary", "lit": "yes"}}, {"type": "way", "tags": {"highway": "footway", "lit": "no"}}]}
            elif "social_facility" in ql:
                r.json.return_value = {"elements": [{"type": "node", "lat": 12.306, "lon": 76.656, "tags": {"amenity": "community_centre", "name": "Help Kiosk"}}]}
            else:
                r.json.return_value = {
                    "elements": [
                        {"type": "node", "lat": 12.3055, "lon": 76.6555, "tags": {"amenity": "police", "name": "Devaraja PS"}},
                        {"type": "node", "lat": 12.3060, "lon": 76.6560, "tags": {"amenity": "hospital", "name": "KR Hospital"}},
                        {"type": "node", "lat": 12.3058, "lon": 76.6559, "tags": {"amenity": "pharmacy", "name": "Jan Aushadhi"}},
                        {"type": "node", "lat": 12.3070, "lon": 76.6540, "tags": {"amenity": "bus_station", "name": "Mysuru City Bus Stand"}},
                    ]
                }
            return r

        with patch.object(geo_service._HTTP, "get", side_effect=_mock_get), patch.object(geo_service._HTTP, "post", side_effect=_mock_post):
            r_sa = asyncio.run(
                safety_safe_arrival_endpoint(_mock_request("POST", tok, body={"trip_id": tid}))
            )
        self.assertEqual(r_sa.status_code, 200)
        sa = json.loads(r_sa.body)["data"]
        self.assertEqual(sa["eta"]["route_distance_km"], 145.0)
        self.assertEqual(sa["eta"]["estimated_duration_min"], 180.0)
        self.assertEqual(len(sa["nearby_safety"]["police_stations"]), 1)
        self.assertEqual(len(sa["nearby_safety"]["hospitals"]), 1)
        self.assertEqual(len(sa["nearby_safety"]["pharmacies"]), 1)
        self.assertEqual(len(sa["nearby_safety"]["public_transport"]), 1)
        self.assertEqual(len(sa["nearby_safety"]["assistance_centres"]), 1)
        self.assertEqual(sa["final_segment_lighting"]["lit_pct_of_tagged"], 50.0)
        self.assertEqual(sa["guardian_context"]["trusted_contacts_count"], 1)
        self.assertIn("never declares a destination automatically safe", sa["disclaimer"].lower())
        # Missing opening hours & transport verification warned explicitly
        self.assertTrue(any("opening hours" in w.lower() for w in sa["warnings"]))
        self.assertTrue(any("transport verification" in w.lower() for w in sa["warnings"]))

        # Confirm Safe Arrival & verify Guardian bundle updates
        r_conf = asyncio.run(
            safety_safe_arrival_confirm_endpoint(
                _mock_request(
                    "POST",
                    tok,
                    body={"trip_id": tid, "arrival_status": "arrived_confirmed", "confirmation_note": "Reached reception safely"},
                )
            )
        )
        self.assertEqual(r_conf.status_code, 200)
        conf = json.loads(r_conf.body)["data"]
        self.assertEqual(conf["arrival_status"], "arrived_confirmed")
        self.assertTrue(bool(conf["confirmed_at"]))

        r_stat = asyncio.run(trip_arrival_status_endpoint(_mock_request("GET", tok, path_params={"trip_id": str(tid)})))
        stat = json.loads(r_stat.body)["data"]
        self.assertEqual(stat["arrival_confirmations"][0]["arrival_status"], "arrived_confirmed")
        self.assertEqual(len(stat["trusted_contacts"]), 1)

    def test_phase2_ui_apptest_itinerary_trips_and_live_db_migration(self) -> None:
        from core import auth_service, config, geo_service, itinerary_service, trip_service
        from services import api_client
        from streamlit.testing.v1 import AppTest

        live_db = APP_DIR / "data" / "sheroute.db"
        if live_db.exists():
            mig_db = Path(self._tmp.name) / "live_mig_p2.db"
            shutil.copy2(live_db, mig_db)
            src = sqlite3.connect(f"file:{live_db}?mode=ro", uri=True)
            before_counts = {
                t: src.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("users", "trips", "trip_budgets", "planned_expenses", "itinerary_activities", "community_reports", "trip_plans")
            }
            src.close()

            os.environ["SHE_ROUTE_DB_PATH"] = str(mig_db)
            config.DB_PATH = mig_db
            from core.database import init_db
            init_db()
            dst = sqlite3.connect(str(mig_db))
            self.assertEqual(dst.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            for t, cnt in before_counts.items():
                self.assertEqual(dst.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], cnt)
            tbls = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("transport_verifications", tbls)
            self.assertIn("arrival_confirmations", tbls)
            dst.close()

            os.environ["SHE_ROUTE_DB_PATH"] = str(self.db_path)
            config.DB_PATH = self.db_path

        config.API_PORT = 18779
        config.API_URL = "http://127.0.0.1:18779"
        os.environ["SHE_ROUTE_API_PORT"] = "18779"
        os.environ["SHE_ROUTE_API_URL"] = "http://127.0.0.1:18779"

        reg = auth_service.register_user("p2_ui@example.com", "pass1234", "Phase 2 UI")
        uid = reg["user"]["id"]
        tr = trip_service.create_trip(
            uid,
            {
                "title": "UI Mysuru Trip",
                "origin_name": "Bengaluru",
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "destination_name": "Mysuru",
                "destination_lat": 12.3051,
                "destination_lon": 76.6552,
                "departure_date": "2026-12-03",
                "return_date": "2026-12-04",
            },
        )
        itin = itinerary_service.get_itinerary_for_trip(uid, tr["id"])
        itinerary_service.add_activity(
            uid,
            itin["id"],
            {"day_number": 1, "activity_type": "attraction", "title": "Mysuru Palace", "location_name": "Mysuru", "lat": 12.3051, "lon": 76.6552},
        )

        def _mock_get(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {"code": "Ok", "routes": [{"distance": 140000, "duration": 10000, "geometry": {"coordinates": [[77.5946, 12.9716], [76.6552, 12.3051]]}}]}
            return r

        def _mock_post(url, data=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {"elements": []}
            return r

        geo_service.clear_geo_cache()
        api_client.ensure_backend_running.clear()
        with patch.object(geo_service._HTTP, "get", side_effect=_mock_get), patch.object(geo_service._HTTP, "post", side_effect=_mock_post):
            # Itinerary Planner integrates Transport Verification + Safe Arrival stop-level actions
            at_it = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at_it.session_state["authenticated"] = True
            at_it.session_state["auth_token"] = reg["token"]
            at_it.session_state["user"] = reg["user"]
            at_it.session_state["nav_page"] = "📅 Itinerary Planner"
            at_it.run()
            self.assertEqual(len(at_it.exception), 0, [str(e.value) for e in at_it.exception])
            sa_btns = [b for b in at_it.button if "Safe Arrival Check" in str(b.label)]
            self.assertEqual(len(sa_btns), 1)
            sa_btns[0].click().run()
            self.assertEqual(len(at_it.exception), 0, [str(e.value) for e in at_it.exception])
            conf_btns = [b for b in at_it.button if "Confirm Safe Arrival" in str(b.label)]
            self.assertEqual(len(conf_btns), 1)
            conf_btns[0].click().run()
            self.assertEqual(len(at_it.exception), 0, [str(e.value) for e in at_it.exception])

            # Trip Planner manual transport verification & Safe Arrival works too
            at_tr = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at_tr.session_state["authenticated"] = True
            at_tr.session_state["auth_token"] = reg["token"]
            at_tr.session_state["user"] = reg["user"]
            at_tr.session_state["nav_page"] = "🧳 Trip Planner"
            at_tr.run()
            self.assertEqual(len(at_tr.exception), 0, [str(e.value) for e in at_tr.exception])
            tr_md = "\n".join(str(m.value) for m in at_tr.markdown)
            self.assertIn("Transport Verification Assistant", tr_md)


if __name__ == "__main__":
    unittest.main()
