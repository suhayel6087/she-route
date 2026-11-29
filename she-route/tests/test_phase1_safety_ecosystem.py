"""Phase 1 tests: Personal Safety Profile, SafeStay, SafeZone, API permissions, UI integration & migration preservation."""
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

import requests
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


class Phase1SafetyEcosystemTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_phase1.db"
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

    def test_personal_safety_profile_crud_and_user_isolation(self) -> None:
        from backend.api import safety_profile_endpoint, trusted_contact_item, trusted_contacts_collection
        from core import auth_service

        u1 = auth_service.register_user("p1_a@example.com", "pass1234", "Traveler One")
        u2 = auth_service.register_user("p1_b@example.com", "pass1234", "Traveler Two")
        tok1, tok2 = u1["token"], u2["token"]

        # Unauthenticated rejected (401)
        r_unauth = asyncio.run(safety_profile_endpoint(_mock_request("GET")))
        self.assertEqual(r_unauth.status_code, 401)

        # Initial default profile
        r_get = asyncio.run(safety_profile_endpoint(_mock_request("GET", tok1)))
        self.assertEqual(r_get.status_code, 200)
        d0 = json.loads(r_get.body)["data"]
        self.assertEqual(d0["checkin_interval_minutes"], 60)
        self.assertFalse(d0["location_sharing_consent"])
        self.assertEqual(d0["trusted_contacts"], [])

        # Invalid interval rejected cleanly
        r_bad = asyncio.run(safety_profile_endpoint(_mock_request("PUT", tok1, body={"checkin_interval_minutes": 17})))
        self.assertEqual(r_bad.status_code, 400)

        # Valid safety profile update
        r_upd = asyncio.run(
            safety_profile_endpoint(
                _mock_request(
                    "PUT",
                    tok1,
                    body={
                        "checkin_interval_minutes": 30,
                        "emergency_message_template": "Need help at {location} ({coords_url}) at {timestamp}.",
                        "location_sharing_consent": True,
                        "share_live_coords": True,
                        "share_trip_itinerary": False,
                        "discreet_mode_default": True,
                        "preferred_safe_transport": ["Well-lit official stations / stops", "Daylight departure & arrival preferred"],
                        "accommodation_safety_reqs": ["24/7 front desk / staffed reception", "Near public transit & medical assistance"],
                        "medical_allergy_notes": "B+ blood group",
                    },
                )
            )
        )
        self.assertEqual(r_upd.status_code, 200)
        d1 = json.loads(r_upd.body)["data"]
        self.assertEqual(d1["checkin_interval_minutes"], 30)
        self.assertTrue(d1["location_sharing_consent"])
        self.assertFalse(d1["share_trip_itinerary"])
        self.assertTrue(d1["discreet_mode_default"])
        self.assertEqual(len(d1["preferred_safe_transport"]), 2)
        self.assertEqual(d1["medical_allergy_notes"], "B+ blood group")

        # Add multiple contacts & verify primary sync to profiles.emergency_contact
        rc1 = asyncio.run(
            trusted_contacts_collection(
                _mock_request("POST", tok1, body={"name": "Asha Rao", "relationship": "Mother", "phone": "+91 9800000001", "priority_order": 1})
            )
        )
        self.assertEqual(rc1.status_code, 201)
        c1 = json.loads(rc1.body)["data"]
        self.assertTrue(c1["is_primary"])

        rc2 = asyncio.run(
            trusted_contacts_collection(
                _mock_request("POST", tok1, body={"name": "Meera Nair", "relationship": "Sister", "email": "meera@example.com", "priority_order": 2, "is_primary": True})
            )
        )
        self.assertEqual(rc2.status_code, 201)
        c2 = json.loads(rc2.body)["data"]
        self.assertTrue(c2["is_primary"])

        # Confirm User 1 has 2 contacts, only c2 primary, and profile emergency_contact synced
        r_list1 = asyncio.run(trusted_contacts_collection(_mock_request("GET", tok1)))
        contacts1 = json.loads(r_list1.body)["data"]
        self.assertEqual(len(contacts1), 2)
        self.assertEqual([c["id"] for c in contacts1 if c["is_primary"]], [c2["id"]])
        prof1 = auth_service.get_profile(u1["user"]["id"])
        self.assertIn("Meera Nair", prof1["profile"]["emergency_contact"])

        # Edit c1
        rc1_edit = asyncio.run(
            trusted_contact_item(
                _mock_request("PUT", tok1, path_params={"contact_id": str(c1["id"])}, body={"phone": "+91 9800000099", "allow_live_location": False})
            )
        )
        self.assertEqual(rc1_edit.status_code, 200)
        self.assertEqual(json.loads(rc1_edit.body)["data"]["phone"], "+91 9800000099")
        self.assertFalse(json.loads(rc1_edit.body)["data"]["allow_live_location"])

        # Cross-user IDOR checks: User 2 cannot view, edit, or delete User 1 contacts
        r_list2 = asyncio.run(trusted_contacts_collection(_mock_request("GET", tok2)))
        self.assertEqual(json.loads(r_list2.body)["data"], [])
        r_idor_put = asyncio.run(
            trusted_contact_item(_mock_request("PUT", tok2, path_params={"contact_id": str(c1["id"])}, body={"name": "Hijacked"}))
        )
        self.assertEqual(r_idor_put.status_code, 404)
        r_idor_del = asyncio.run(trusted_contact_item(_mock_request("DELETE", tok2, path_params={"contact_id": str(c1["id"])})))
        self.assertEqual(r_idor_del.status_code, 404)

        # User 1 delete works cleanly
        r_del1 = asyncio.run(trusted_contact_item(_mock_request("DELETE", tok1, path_params={"contact_id": str(c1["id"])})))
        self.assertEqual(r_del1.status_code, 200)
        self.assertEqual(len(json.loads(asyncio.run(trusted_contacts_collection(_mock_request("GET", tok1))).body)["data"]), 1)

    def test_safestay_and_safezone_api_evidence_and_honesty(self) -> None:
        from backend.api import safety_profile_endpoint, safety_safestay_endpoint, safety_safezone_endpoint
        from core import auth_service, geo_service, report_service

        u = auth_service.register_user("ss_sz@example.com", "pass1234", "Safe Explorer")
        tok = u["token"]
        uid = u["user"]["id"]

        # Set accommodation requirements in safety profile
        asyncio.run(
            safety_profile_endpoint(
                _mock_request(
                    "PUT",
                    tok,
                    body={"accommodation_safety_reqs": ["24/7 front desk / staffed reception", "Near public transit & medical assistance"]},
                )
            )
        )

        # Add 1 Pending review report nearby
        report_service.submit_report(
            uid,
            {
                "location_name": "Station Approach Road",
                "lat": 15.2580,
                "lon": 74.1090,
                "category": "Poor lighting",
                "description": "Lights were dimmed near the eastern junction.",
                "severity": 2,
            },
        )

        def _ovp_mock(url, data=None, **kwargs):
            ql = (data or {}).get("data", "")
            r = MagicMock()
            r.status_code = 200
            if 'way["highway"]["lit"]' in ql:
                r.json.return_value = {"elements": [{"type": "way", "tags": {"highway": "secondary", "lit": "yes"}}]}
            elif "social_facility" in ql:
                r.json.return_value = {
                    "elements": [
                        {"type": "node", "lat": 15.2588, "lon": 74.1088, "tags": {"amenity": "community_centre", "name": "Curchorem Civic Hall", "opening_hours": "09:00-18:00"}}
                    ]
                }
            else:
                r.json.return_value = {
                    "elements": [
                        {"type": "node", "lat": 15.2579, "lon": 74.1082, "tags": {"amenity": "police", "name": "Curchorem PS"}},
                        {"type": "node", "lat": 15.2582, "lon": 74.1089, "tags": {"amenity": "hospital", "name": "Curchorem PHC"}},
                        {"type": "node", "lat": 15.2583, "lon": 74.1087, "tags": {"amenity": "pharmacy", "name": "Wellness Pharmacy"}},
                        {"type": "node", "lat": 15.2584, "lon": 74.1081, "tags": {"amenity": "bus_station", "name": "Curchorem Bus Stand"}},
                        {"type": "node", "lat": 15.2590, "lon": 74.1092, "tags": {"amenity": "toilets", "name": "Public Washroom"}},
                        {"type": "node", "lat": 15.2595, "lon": 74.1096, "tags": {"tourism": "attraction", "name": "Salaulim Viewpoint"}},
                    ]
                }
            return r

        with patch.object(geo_service._HTTP, "post", side_effect=_ovp_mock):
            resp_ss = asyncio.run(
                safety_safestay_endpoint(
                    _mock_request(
                        "POST",
                        tok,
                        body={
                            "stay_name": "Heritage Courtyard Stay",
                            "address": "Curchorem, Goa",
                            "lat": 15.2575,
                            "lon": 74.1085,
                            "radius_m": 1500,
                            "osm_tags": {"opening_hours": "24/7", "phone": "+91 8322000111", "internet_access": "wlan"},
                            "booking_url": "https://example.com/stay",
                        },
                    )
                )
            )
        self.assertEqual(resp_ss.status_code, 200)
        ss = json.loads(resp_ss.body)["data"]
        self.assertEqual(ss["data_status"], "live")
        self.assertEqual(ss["surrounding_facilities"]["police_count"], 1)
        self.assertEqual(ss["surrounding_facilities"]["hospital_count"], 1)
        self.assertEqual(ss["surrounding_facilities"]["pharmacy_count"], 1)
        self.assertEqual(ss["surrounding_facilities"]["transit_count"], 1)
        self.assertEqual(ss["reviews_and_community"]["verified_reports_count"], 0)
        self.assertEqual(ss["reviews_and_community"]["pending_reports_count"], 1)
        self.assertNotIn("safety_score", ss)
        checks = {c["requirement"]: c["status"] for c in ss["security_and_reception"]["requirement_checks"]}
        self.assertEqual(checks["24/7 front desk / staffed reception"], "supported")
        self.assertEqual(checks["Near public transit & medical assistance"], "supported")
        self.assertTrue(any("CCTV" in m or "guest reviews" in m for m in ss["missing_information"]))

        # Missing coordinates returns explicit missing information cleanly
        resp_missing = asyncio.run(safety_safestay_endpoint(_mock_request("POST", tok, body={"stay_name": "Unmapped Stay"})))
        self.assertEqual(resp_missing.status_code, 200)
        ss_miss = json.loads(resp_missing.body)["data"]
        self.assertEqual(ss_miss["data_status"], "unavailable")
        self.assertTrue(len(ss_miss["missing_information"]) >= 2)

        # SafeZone endpoint returns all 5 assistance/public buckets + directions links
        with patch.object(geo_service._HTTP, "post", side_effect=_ovp_mock):
            resp_sz = asyncio.run(
                safety_safezone_endpoint(
                    _mock_request(
                        "POST",
                        tok,
                        body={
                            "lat": 15.2575,
                            "lon": 74.1085,
                            "radius_m": 1500,
                            "origin_lat": 15.2500,
                            "origin_lon": 74.1000,
                            "places_data": {
                                "restaurants": [{"name": "Shilpa Cafe", "lat": 15.2577, "lon": 74.1086, "opening_hours": "08:00-22:00"}],
                                "attractions": [],
                            },
                        },
                    )
                )
            )
        self.assertEqual(resp_sz.status_code, 200)
        sz = json.loads(resp_sz.body)["data"]
        self.assertEqual(sz["counts"]["police"], 1)
        self.assertEqual(sz["counts"]["medical_and_pharmacies"], 2)
        self.assertEqual(sz["counts"]["assistance_centres"], 2)  # Curchorem Civic Hall + Public Washroom
        self.assertEqual(sz["counts"]["transport_hubs"], 1)
        self.assertGreaterEqual(sz["counts"]["busy_public_places"], 2)
        self.assertIn("engine=fossgis_osrm_foot", sz["police_stations"][0]["directions_url"])

    def test_phase1_ui_apptest_and_live_db_migration_preservation(self) -> None:
        from core import auth_service, config, geo_service, safety_profile_service, trip_service
        from services import api_client
        from streamlit.testing.v1 import AppTest

        # 1. Verify existing live DB copy migration leaves all pre-existing user records intact
        live_db = APP_DIR / "data" / "sheroute.db"
        if live_db.exists():
            mig_db = Path(self._tmp.name) / "live_mig.db"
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
            # Confirm new Phase 1 tables exist cleanly
            tbls = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("trusted_contacts", tbls)
            self.assertIn("safety_profiles", tbls)
            dst.close()

            # Restore isolated test DB path for AppTest
            os.environ["SHE_ROUTE_DB_PATH"] = str(self.db_path)
            config.DB_PATH = self.db_path

        config.API_PORT = 18778
        config.API_URL = "http://127.0.0.1:18778"
        os.environ["SHE_ROUTE_API_PORT"] = "18778"
        os.environ["SHE_ROUTE_API_URL"] = "http://127.0.0.1:18778"

        reg = auth_service.register_user("ui_p1@example.com", "pass1234", "Phase 1 UI User")
        uid = reg["user"]["id"]
        safety_profile_service.create_trusted_contact(uid, {"name": "Mom", "phone": "+91 9811111111", "relationship": "Mother"})
        trip_service.create_trip(
            uid,
            {
                "title": "Goa Safety Trip",
                "origin_name": "Bengaluru",
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "destination_name": "Curchorem, Goa",
                "destination_lat": 15.2575,
                "destination_lon": 74.1085,
                "departure_date": "2026-12-03",
                "return_date": "2026-12-06",
            },
        )

        # Profile page AppTest
        api_client.ensure_backend_running.clear()
        at_prof = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
        at_prof.session_state["authenticated"] = True
        at_prof.session_state["auth_token"] = reg["token"]
        at_prof.session_state["user"] = reg["user"]
        at_prof.session_state["nav_page"] = "🔔 Notifications & Profile"
        at_prof.run()
        self.assertEqual(len(at_prof.exception), 0, [str(e.value) for e in at_prof.exception])
        prof_md = "\n".join(str(m.value) for m in at_prof.markdown)
        self.assertIn("Trusted Emergency Contacts", prof_md)
        self.assertIn("Mom", prof_md)

        # Map & Safety Intelligence SafeZone UI click AppTest
        def _mock_get(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {
                "code": "Ok",
                "routes": [{"distance": 550000, "duration": 36000, "geometry": {"coordinates": [[77.5946, 12.9716], [74.1085, 15.2575]]}}],
            }
            return r

        def _mock_post(url, data=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {
                "elements": [
                    {"type": "node", "lat": 15.2580, "lon": 74.1088, "tags": {"amenity": "police", "name": "Curchorem PS"}}
                ]
            }
            return r

        geo_service.clear_geo_cache()
        api_client.ensure_backend_running.clear()
        with patch.object(geo_service._HTTP, "get", side_effect=_mock_get), patch.object(geo_service._HTTP, "post", side_effect=_mock_post):
            at_map = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at_map.session_state["authenticated"] = True
            at_map.session_state["auth_token"] = reg["token"]
            at_map.session_state["user"] = reg["user"]
            at_map.session_state["nav_page"] = "🗺️ Map & Safety Intelligence"
            at_map.run()
            self.assertEqual(len(at_map.exception), 0, [str(e.value) for e in at_map.exception])

            sz_btns = [b for b in at_map.button if "Discover SafeZones" in str(b.label)]
            self.assertEqual(len(sz_btns), 1)
            sz_btns[0].click().run()
            self.assertEqual(len(at_map.exception), 0, [str(e.value) for e in at_map.exception])
            self.assertEqual(at_map.session_state["map_safezone_data"]["counts"]["police"], 1)


if __name__ == "__main__":
    unittest.main()
