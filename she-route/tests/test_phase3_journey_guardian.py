"""Phase 3 tests: Journey Guardian, Timed Check-Ins, Escalations, Tokenized Sharing, IDOR & UI."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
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


class Phase3JourneyGuardianTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_phase3.db"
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

    def test_guardian_lifecycle_deviation_stops_missed_checkin_and_arrival(self) -> None:
        from backend.api import (
            guardian_session_checkin_endpoint,
            guardian_session_item,
            guardian_session_ping_endpoint,
            guardian_session_status_endpoint,
            guardian_sessions_collection,
            guardian_share_public_view,
            notifications_list,
        )
        from core import auth_service, safety_profile_service, transport_arrival_service, trip_service
        from core.database import db_session

        alice = auth_service.register_user("alice_p3@example.com", "pass1234", "Alice P3")
        aid, atok = alice["user"]["id"], alice["token"]

        # Configure Phase 1 trusted contacts (one live-permitted, one live-disabled)
        safety_profile_service.update_safety_profile(
            aid,
            {
                "checkin_interval_minutes": 30,
                "location_sharing_consent": False,
                "share_live_coords": True,
                "share_trip_itinerary": True,
            },
        )
        live_c = safety_profile_service.create_trusted_contact(
            aid, {"name": "Meera", "relationship": "Sister", "phone": "+919800000001", "allow_live_location": True, "notify_on_sos": True}
        )
        no_live_c = safety_profile_service.create_trusted_contact(
            aid, {"name": "Ravi", "relationship": "Uncle", "phone": "+919800000002", "allow_live_location": False, "notify_on_sos": True}
        )

        tr = trip_service.create_trip(
            aid,
            {
                "title": "Bengaluru Evening Transfer",
                "origin_name": "MG Road Bengaluru",
                "origin_lat": 12.9756,
                "origin_lon": 77.6066,
                "destination_name": "Whitefield Bengaluru",
                "destination_lat": 12.9698,
                "destination_lon": 77.7499,
                "departure_date": "2026-12-05",
                "return_date": "2026-12-06",
            },
        )
        tv = transport_arrival_service.upsert_transport_verification(
            aid,
            {
                "trip_id": tr["id"],
                "transport_type": "Taxi / Cab",
                "provider_name": "Metro Cab",
                "pickup_location": "MG Road",
                "dropoff_location": "Whitefield",
            },
        )

        # Disabled consent without explicit consent blocks sharing
        blocked = asyncio.run(
            guardian_sessions_collection(
                _mock_request(
                    "POST",
                    atok,
                    body={
                        "trip_id": tr["id"],
                        "share_with_contacts": True,
                        "explicit_location_consent": False,
                        "route_coords": [[12.9756, 77.6066], [12.9720, 77.6800], [12.9698, 77.7499]],
                    },
                )
            )
        )
        self.assertEqual(blocked.status_code, 400)

        # Selecting only contact with allow_live_location=False blocks sharing
        blocked_c = asyncio.run(
            guardian_sessions_collection(
                _mock_request(
                    "POST",
                    atok,
                    body={
                        "trip_id": tr["id"],
                        "share_with_contacts": True,
                        "explicit_location_consent": True,
                        "selected_contact_ids": [no_live_c["id"]],
                    },
                )
            )
        )
        self.assertEqual(blocked_c.status_code, 400)

        # Valid start with Phase 1 live contact + Phase 2 transport + straight-ish route geometry
        route_coords = [[12.9756, 77.6066], [12.9725, 77.6800], [12.9698, 77.7499]]
        started = asyncio.run(
            guardian_sessions_collection(
                _mock_request(
                    "POST",
                    atok,
                    body={
                        "trip_id": tr["id"],
                        "transport_verification_id": tv["id"],
                        "share_with_contacts": True,
                        "explicit_location_consent": True,
                        "selected_contact_ids": [live_c["id"]],
                        "route_coords": route_coords,
                        "checkin_interval_minutes": 30,
                        "create_share_link": True,
                        "share_expires_hours": 6,
                    },
                )
            )
        )
        self.assertEqual(started.status_code, 201, started.body)
        sdata = started.body.decode()
        import json as _json

        payload = _json.loads(sdata)["data"]
        sid = payload["session"]["id"]
        share_tok = payload["session"]["share_links"][0]["share_token"]

        # Duplicate active session on same trip -> 409
        dup = asyncio.run(
            guardian_sessions_collection(
                _mock_request("POST", atok, body={"trip_id": tr["id"], "share_with_contacts": False})
            )
        )
        self.assertEqual(dup.status_code, 409)

        # 1. On-route ping -> no deviation
        t0 = datetime.now(timezone.utc) - timedelta(minutes=25)
        p_on = asyncio.run(
            guardian_session_ping_endpoint(
                _mock_request(
                    "POST",
                    atok,
                    path_params={"session_id": sid},
                    body={
                        "lat": 12.9725,
                        "lon": 77.6800,
                        "location_label": "HAL Junction",
                        "recorded_at": t0.isoformat(timespec="seconds"),
                    },
                )
            )
        )
        self.assertEqual(p_on.status_code, 201)
        p_on_d = _json.loads(p_on.body)["data"]
        self.assertFalse(p_on_d["ping"]["is_route_deviation"])

        # 2. Stationary ping 18 minutes later within 30m -> unexpected stop alert logged honestly
        t1 = t0 + timedelta(minutes=18)
        p_stop = asyncio.run(
            guardian_session_ping_endpoint(
                _mock_request(
                    "POST",
                    atok,
                    path_params={"session_id": sid},
                    body={
                        "lat": 12.9726,
                        "lon": 77.6801,
                        "location_label": "HAL Junction Stop",
                        "recorded_at": t1.isoformat(timespec="seconds"),
                    },
                )
            )
        )
        self.assertEqual(p_stop.status_code, 201)
        p_stop_d = _json.loads(p_stop.body)["data"]
        self.assertTrue(p_stop_d["ping"]["is_unexpected_stop"])
        self.assertGreaterEqual(p_stop_d["ping"]["unexpected_stop_minutes"], 15.0)
        self.assertTrue(any(e["escalation_type"] == "unexpected_stop" for e in p_stop_d["triggered_escalations"]))

        # 3. Off-route ping ~3.5 km north -> route deviation escalation
        t2 = t1 + timedelta(minutes=3)
        p_off = asyncio.run(
            guardian_session_ping_endpoint(
                _mock_request(
                    "POST",
                    atok,
                    path_params={"session_id": sid},
                    body={
                        "lat": 13.0050,
                        "lon": 77.6800,
                        "location_label": "Off-Corridor Detour",
                        "recorded_at": t2.isoformat(timespec="seconds"),
                    },
                )
            )
        )
        self.assertEqual(p_off.status_code, 201)
        p_off_d = _json.loads(p_off.body)["data"]
        self.assertTrue(p_off_d["ping"]["is_route_deviation"])
        self.assertGreater(p_off_d["ping"]["deviation_distance_m"], 800.0)
        self.assertEqual(
            p_off_d["triggered_escalations"][0]["delivery_status"],
            "logged_in_app_external_sms_not_configured",
        )

        # 4. Missed check-in detection (push due time into the past) -> automatic escalation + notification (no duplicates)
        past_due = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
        with db_session() as conn:
            conn.execute("UPDATE guardian_sessions SET next_checkin_due_at = ? WHERE id = ?", (past_due, sid))

        g_get1 = _json.loads(asyncio.run(guardian_session_item(_mock_request("GET", atok, path_params={"session_id": sid}))).body)["data"]
        g_get2 = _json.loads(asyncio.run(guardian_session_item(_mock_request("GET", atok, path_params={"session_id": sid}))).body)["data"]
        missed_escs = [e for e in g_get2["session"]["escalations"] if e["escalation_type"] == "missed_checkin"]
        self.assertEqual(len(missed_escs), 1)
        self.assertTrue(g_get1["session"]["progress"]["is_checkin_overdue"])

        notifs = _json.loads(asyncio.run(notifications_list(_mock_request("GET", atok))).body)["data"]
        self.assertTrue(any("Journey Guardian" in n["title"] for n in notifs["items"]))

        # 5. Manual "Check In Safe" resets timer into future
        chk = asyncio.run(
            guardian_session_checkin_endpoint(
                _mock_request("POST", atok, path_params={"session_id": sid}, body={"status": "checked_in_safe", "note": "Back on main road"})
            )
        )
        self.assertEqual(chk.status_code, 201)
        chk_d = _json.loads(chk.body)["data"]
        self.assertFalse(chk_d["session"]["progress"]["is_checkin_overdue"])

        # 6. Pause -> blocks ping (409) -> Resume -> Complete & Confirm Safe Arrival
        paused = asyncio.run(
            guardian_session_status_endpoint(_mock_request("POST", atok, path_params={"session_id": sid}, body={"action": "pause"}))
        )
        self.assertEqual(paused.status_code, 200)
        ping_paused = asyncio.run(
            guardian_session_ping_endpoint(
                _mock_request("POST", atok, path_params={"session_id": sid}, body={"lat": 12.97, "lon": 77.70})
            )
        )
        self.assertEqual(ping_paused.status_code, 409)

        resumed = asyncio.run(
            guardian_session_status_endpoint(_mock_request("POST", atok, path_params={"session_id": sid}, body={"action": "resume"}))
        )
        self.assertEqual(resumed.status_code, 200)

        comp = asyncio.run(
            guardian_session_status_endpoint(
                _mock_request(
                    "POST",
                    atok,
                    path_params={"session_id": sid},
                    body={"action": "complete", "confirm_safe_arrival": True, "note": "Arrived at hotel"},
                )
            )
        )
        self.assertEqual(comp.status_code, 200)
        comp_d = _json.loads(comp.body)["data"]
        self.assertEqual(comp_d["session"]["status"], "completed")
        self.assertEqual(comp_d["arrival_confirmation"]["arrival_status"], "arrived_confirmed")

        # Share link automatically closed when Guardian session completes -> 410
        closed_share = asyncio.run(
            guardian_share_public_view(_mock_request("GET", path_params={"share_token": share_tok}))
        )
        self.assertEqual(closed_share.status_code, 410)

    def test_share_privacy_expiry_revocation_and_idor_security(self) -> None:
        import json as _json

        from backend.api import (
            guardian_session_checkin_endpoint,
            guardian_session_escalate_endpoint,
            guardian_session_item,
            guardian_session_ping_endpoint,
            guardian_session_status_endpoint,
            guardian_sessions_collection,
            guardian_share_link_revoke,
            guardian_share_links_create,
            guardian_share_public_view,
            guardian_state_endpoint,
        )
        from core import auth_service, safety_profile_service
        from core.database import db_session

        alice = auth_service.register_user("alice_sec@example.com", "pass1234", "Alice Secure")
        bob = auth_service.register_user("bob_sec@example.com", "pass1234", "Bob Intruder")
        aid, atok = alice["user"]["id"], alice["token"]
        btok = bob["token"]

        # Unauthenticated requests rejected with 401
        self.assertEqual(asyncio.run(guardian_state_endpoint(_mock_request("GET"))).status_code, 401)
        self.assertEqual(asyncio.run(guardian_sessions_collection(_mock_request("GET"))).status_code, 401)

        safety_profile_service.update_safety_profile(
            aid,
            {"location_sharing_consent": True, "share_live_coords": False, "share_trip_itinerary": False},
        )
        c = safety_profile_service.create_trusted_contact(
            aid, {"name": "Mom", "phone": "+919811111111", "allow_live_location": True}
        )

        st_res = asyncio.run(
            guardian_sessions_collection(
                _mock_request(
                    "POST",
                    atok,
                    body={
                        "session_label": "Private Airport Ride",
                        "origin_name": "Airport T1",
                        "origin_lat": 13.1986,
                        "origin_lon": 77.7066,
                        "destination_name": "Indiranagar",
                        "destination_lat": 12.9784,
                        "destination_lon": 77.6408,
                        "share_with_contacts": True,
                        "selected_contact_ids": [c["id"]],
                        "create_share_link": True,
                    },
                )
            )
        )
        self.assertEqual(st_res.status_code, 201)
        s_payload = _json.loads(st_res.body)["data"]
        sid = s_payload["session"]["id"]
        link_id = s_payload["session"]["share_links"][0]["id"]
        tok = s_payload["session"]["share_links"][0]["share_token"]

        # Cross-user IDOR isolation -> 404 across all private Guardian routes
        self.assertEqual(asyncio.run(guardian_session_item(_mock_request("GET", btok, path_params={"session_id": sid}))).status_code, 404)
        self.assertEqual(
            asyncio.run(guardian_session_status_endpoint(_mock_request("POST", btok, path_params={"session_id": sid}, body={"action": "stop"}))).status_code,
            404,
        )
        self.assertEqual(
            asyncio.run(guardian_session_ping_endpoint(_mock_request("POST", btok, path_params={"session_id": sid}, body={"lat": 12.9, "lon": 77.6}))).status_code,
            404,
        )
        self.assertEqual(
            asyncio.run(guardian_session_checkin_endpoint(_mock_request("POST", btok, path_params={"session_id": sid}, body={"status": "checked_in_safe"}))).status_code,
            404,
        )
        self.assertEqual(
            asyncio.run(guardian_session_escalate_endpoint(_mock_request("POST", btok, path_params={"session_id": sid}, body={"escalation_type": "manual_alert"}))).status_code,
            404,
        )
        self.assertEqual(
            asyncio.run(guardian_share_links_create(_mock_request("POST", btok, path_params={"session_id": sid}, body={"expires_hours": 4}))).status_code,
            404,
        )
        self.assertEqual(
            asyncio.run(guardian_share_link_revoke(_mock_request("DELETE", btok, path_params={"link_id": link_id}))).status_code,
            404,
        )

        # Public share respects privacy toggles (coords and itinerary withheld, no emails exposed)
        pub = asyncio.run(guardian_share_public_view(_mock_request("GET", path_params={"share_token": tok})))
        self.assertEqual(pub.status_code, 200)
        pub_d = _json.loads(pub.body)["data"]
        self.assertIsNone(pub_d["last_location"])
        self.assertEqual(pub_d["recent_pings"], [])
        self.assertEqual(pub_d["origin_name"], "Withheld by privacy setting")
        self.assertNotIn("alice_sec@example.com", pub.body.decode())

        # New share link with expired timestamp -> 410
        mk2 = asyncio.run(
            guardian_share_links_create(
                _mock_request(
                    "POST",
                    atok,
                    path_params={"session_id": sid},
                    body={"expires_hours": 2, "include_live_coords": True, "include_itinerary": True},
                )
            )
        )
        self.assertEqual(mk2.status_code, 201)
        lk2 = _json.loads(mk2.body)["data"]
        past_exp = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
        with db_session() as conn:
            conn.execute("UPDATE location_share_links SET expires_at = ? WHERE id = ?", (past_exp, lk2["id"]))
        self.assertEqual(
            asyncio.run(guardian_share_public_view(_mock_request("GET", path_params={"share_token": lk2["share_token"]}))).status_code,
            410,
        )

        # Immediate revocation -> 410
        rev = asyncio.run(guardian_share_link_revoke(_mock_request("DELETE", atok, path_params={"link_id": link_id})))
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(
            asyncio.run(guardian_share_public_view(_mock_request("GET", path_params={"share_token": tok}))).status_code,
            410,
        )

    def test_live_db_migration_and_streamlit_ui_smoke(self) -> None:
        from streamlit.testing.v1 import AppTest

        from core import auth_service, config, geo_service, safety_profile_service, trip_service
        from services import api_client

        # 1. Verify additive Phase 3 schema migration on copy of live sheroute.db
        live_db = APP_DIR / "data" / "sheroute.db"
        if live_db.exists():
            mig_db = Path(self._tmp.name) / "mig_phase3.db"
            shutil.copy2(live_db, mig_db)
            src = sqlite3.connect(str(live_db))
            existing_tables = [
                r[0]
                for r in src.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            before_counts = {t: src.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in existing_tables}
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
            for new_tbl in ("guardian_sessions", "guardian_pings", "guardian_checkins", "location_share_links", "guardian_escalations"):
                self.assertIn(new_tbl, tbls)
            dst.close()

            os.environ["SHE_ROUTE_DB_PATH"] = str(self.db_path)
            config.DB_PATH = self.db_path

        # 2. Streamlit UI smoke across Map & Dashboard + public share query-param view
        config.API_PORT = 18781
        config.API_URL = "http://127.0.0.1:18781"
        os.environ["SHE_ROUTE_API_PORT"] = "18781"
        os.environ["SHE_ROUTE_API_URL"] = "http://127.0.0.1:18781"

        reg = auth_service.register_user("p3_ui@example.com", "pass1234", "Phase 3 UI")
        uid = reg["user"]["id"]
        safety_profile_service.update_safety_profile(
            uid, {"location_sharing_consent": True, "share_live_coords": True, "share_trip_itinerary": True}
        )
        safety_profile_service.create_trusted_contact(
            uid, {"name": "Ananya", "phone": "+919822222222", "allow_live_location": True}
        )
        trip_service.create_trip(
            uid,
            {
                "title": "UI Guardian Trip",
                "origin_name": "Kochi",
                "origin_lat": 9.9312,
                "origin_lon": 76.2673,
                "destination_name": "Munnar",
                "destination_lat": 10.0889,
                "destination_lon": 77.0595,
                "departure_date": "2026-12-10",
                "return_date": "2026-12-12",
            },
        )

        def _mock_get(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {"code": "Ok", "routes": [{"distance": 125000, "duration": 10800, "geometry": {"coordinates": [[76.2673, 9.9312], [77.0595, 10.0889]]}}]}
            return r

        def _mock_post(url, data=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {"elements": []}
            return r

        geo_service.clear_geo_cache()
        api_client.ensure_backend_running.clear()
        with patch.object(geo_service._HTTP, "get", side_effect=_mock_get), patch.object(geo_service._HTTP, "post", side_effect=_mock_post):
            # Map page: start Journey Guardian via UI button
            at_map = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at_map.session_state["authenticated"] = True
            at_map.session_state["auth_token"] = reg["token"]
            at_map.session_state["user"] = reg["user"]
            at_map.session_state["nav_page"] = "🗺️ Map & Safety Intelligence"
            at_map.run()
            self.assertEqual(len(at_map.exception), 0, [str(e.value) for e in at_map.exception])

            start_btns = [b for b in at_map.button if "Start Journey Guardian" in str(b.label)]
            self.assertEqual(len(start_btns), 1)
            start_btns[0].click().run()
            self.assertEqual(len(at_map.exception), 0, [str(e.value) for e in at_map.exception])

            # Dashboard shows active Guardian quick check-in button
            at_dash = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at_dash.session_state["authenticated"] = True
            at_dash.session_state["auth_token"] = reg["token"]
            at_dash.session_state["user"] = reg["user"]
            at_dash.session_state["nav_page"] = "🏠 Dashboard"
            at_dash.run()
            self.assertEqual(len(at_dash.exception), 0, [str(e.value) for e in at_dash.exception])
            chk_btns = [b for b in at_dash.button if "Check In Safe Now" in str(b.label)]
            self.assertEqual(len(chk_btns), 1)
            chk_btns[0].click().run()
            self.assertEqual(len(at_dash.exception), 0, [str(e.value) for e in at_dash.exception])

            # Public read-only tokenized share query-param view renders without login
            from core import guardian_service

            cur_state = guardian_service.get_guardian_state(uid)
            share_tok = cur_state["active_session"]["share_links"][0]["share_token"]
            at_pub = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at_pub.query_params["guardian_share"] = share_tok
            at_pub.run()
            self.assertEqual(len(at_pub.exception), 0, [str(e.value) for e in at_pub.exception])
            pub_md = "\n".join(str(m.value) for m in at_pub.markdown)
            self.assertIn("Trusted Contact Live Share (Read-Only)", pub_md)


if __name__ == "__main__":
    unittest.main()
