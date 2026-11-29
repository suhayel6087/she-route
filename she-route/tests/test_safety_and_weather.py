"""Acceptance tests A-H for multi-tier safety facility fallbacks, retained cache, community report framing, and Open-Meteo weather intelligence."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
for venv_sp in [APP_DIR.parent / ".venv" / "Lib" / "site-packages", APP_DIR / ".venv-1" / "Lib" / "site-packages"]:
    if venv_sp.exists() and str(venv_sp) not in sys.path:
        sys.path.append(str(venv_sp))


class SafetyAndWeatherTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_safety_weather.db"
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

    def test_scenarios_a_b_c_d_e_safety_fallback_and_cache(self) -> None:
        from core import auth_service, discovery_service, geo_service, report_service

        reg = auth_service.register_user("saf@example.com", "pass1234", "Safety Tester")
        uid = reg["user"]["id"]

        # Create a real Pending review report near Jaipur (26.9124, 75.7873), with 0 Verified reports (Scenario E)
        report_service.submit_report(
            uid,
            {
                "location_name": "MI Road Corner",
                "lat": 26.9130,
                "lon": 75.7880,
                "category": "Poor lighting",
                "description": "Streetlights flickering near main crossing after 8pm.",
                "severity": 2,
            },
        )

        # Scenario A: Live Overpass available
        def _ovp_ok(url, data=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            ql = (data or {}).get("data", "")
            if 'way["highway"]["lit"]' in ql:
                r.json.return_value = {"elements": [{"type": "way", "tags": {"highway": "primary", "lit": "yes"}}]}
            else:
                r.json.return_value = {
                    "elements": [
                        {"type": "node", "lat": 26.914, "lon": 75.789, "tags": {"amenity": "police", "name": "MI Road Police Station"}},
                        {"type": "node", "lat": 26.915, "lon": 75.790, "tags": {"amenity": "hospital", "name": "SMS Hospital"}},
                    ]
                }
            return r

        with patch.object(geo_service._HTTP, "post", side_effect=_ovp_ok):
            ctx_a = geo_service.fetch_safety_intelligence(26.9124, 75.7873, radius_m=1500)
        self.assertTrue(ctx_a["overpass_available"])
        self.assertTrue(ctx_a["facilities_available"])
        self.assertEqual(ctx_a["data_status"], "live")
        self.assertFalse(ctx_a["is_cached"])
        self.assertEqual(len(ctx_a["police_stations"]), 1)
        # Scenario E: 0 verified vs 1 pending + non-safe disclaimer
        self.assertEqual(ctx_a["community_reports"]["verified_count"], 0)
        self.assertEqual(ctx_a["community_reports"]["pending_count"], 1)
        self.assertIn("does NOT mean the area is safe", ctx_a["data_provenance"]["verified_community"])

        # Scenario C prep: Expire RAM cache + expire SQLite expires_at manually (simulate >10 min later)
        with geo_service._CACHE_LOCK:
            geo_service._CACHE.clear()
        with geo_service._ENDPOINT_COOLDOWN_LOCK:
            geo_service._ENDPOINT_COOLDOWN_UNTIL.clear()
        from core.database import db_session
        with db_session() as conn:
            conn.execute("UPDATE geo_cache SET expires_at = ?", (time.time() - 120.0,))

        # Scenario C: Both Overpass and Nominatim fail now -> retained cache snapshot must be served clearly marked as CACHED!
        with patch.object(geo_service._HTTP, "post", side_effect=requests.Timeout("ovp down")), \
             patch.object(geo_service._HTTP, "get", side_effect=requests.ConnectionError("nom down")):
            summ_c = discovery_service.fetch_destination_safety_summary(26.9124, 75.7873, radius_m=1500)
        self.assertFalse(summ_c["overpass_available"])
        self.assertTrue(summ_c["facilities_available"])
        self.assertEqual(summ_c["data_status"], "cached")
        self.assertTrue(summ_c["is_cached"])
        self.assertEqual(summ_c["police_count"], 1)
        self.assertIn("Cached", summ_c["status_label"])
        self.assertIsNotNone(summ_c["retrieved_at"])

        # Clear cache completely for Scenarios B & D
        geo_service.clear_geo_cache()

        # Scenario B: Overpass unavailable (504), Nominatim fallback succeeds sequentially
        def _ovp_504(*args, **kwargs):
            r = MagicMock()
            r.status_code = 504
            r.json.return_value = {}
            return r

        def _nom_cat(url, params=None, **kwargs):
            q = (params or {}).get("q", "").lower()
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = lambda: None
            if "police" in q:
                r.json.return_value = [{"name": "Pink City Police Chowki", "display_name": "Pink City Police Chowki, Jaipur", "lat": "26.914", "lon": "75.790"}]
            elif "hospital" in q:
                r.json.return_value = [{"name": "Fortis Escorts", "display_name": "Fortis Escorts, Jaipur", "lat": "26.916", "lon": "75.791"}]
            else:
                r.json.return_value = []
            return r

        with patch.object(geo_service._HTTP, "post", side_effect=_ovp_504), \
             patch.object(geo_service._HTTP, "get", side_effect=_nom_cat):
            summ_b = discovery_service.fetch_destination_safety_summary(26.9124, 75.7873, radius_m=1500)
        self.assertFalse(summ_b["overpass_available"])
        self.assertTrue(summ_b["facilities_available"])
        self.assertEqual(summ_b["data_status"], "partial")
        self.assertFalse(summ_b["is_cached"])
        self.assertEqual(summ_b["facility_source"], "OpenStreetMap Nominatim (Fallback)")
        self.assertEqual(summ_b["police_count"], 1)
        self.assertEqual(summ_b["hospital_count"], 1)
        self.assertEqual(summ_b["pending_reports_count"], 1)
        self.assertIn("does NOT indicate the area is safe", summ_b["verified_reports_note"])

        # Scenario D: Clear cache + all external sources fail (at a clean location without pending reports too)
        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "post", side_effect=requests.Timeout("ovp down")), \
             patch.object(geo_service._HTTP, "get", side_effect=requests.ConnectionError("nom down")):
            summ_d = discovery_service.fetch_destination_safety_summary(15.3004, 74.0855, radius_m=1500)
        self.assertFalse(summ_d["facilities_available"])
        self.assertEqual(summ_d["data_status"], "unavailable")
        self.assertEqual(summ_d["police_count"], 0)
        self.assertEqual(summ_d["hospital_count"], 0)
        self.assertIn("no cached facility snapshot", summ_d["message"])

    def test_scenarios_f_g_h_weather_and_resilient_planning(self) -> None:
        from core import auth_service, auto_planner_service, discovery_service, geo_service, simulator_service

        reg = auth_service.register_user("wx@example.com", "pass1234", "Weather Planner")
        uid = reg["user"]["id"]
        dep = (date.today() + timedelta(days=2)).isoformat()
        day2 = (date.today() + timedelta(days=3)).isoformat()
        ret = (date.today() + timedelta(days=4)).isoformat()

        # Scenario F: Open-Meteo available with rainy afternoon window vs dry morning + heat alert on day 3
        def _mock_get_wx(url, params=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = lambda: None
            u = url.lower()
            if "open-meteo" in u:
                r.json.return_value = {
                    "daily": {
                        "time": [dep, day2, ret],
                        "temperature_2m_max": [29.0, 27.0, 38.5],
                        "temperature_2m_min": [20.0, 19.0, 26.0],
                        "precipitation_probability_max": [15, 80, 10],
                        "weathercode": [0, 63, 0],
                    },
                    "hourly": {
                        "time": [
                            f"{day2}T09:00", f"{day2}T10:00", f"{day2}T14:00", f"{day2}T15:00",
                            f"{ret}T09:00", f"{ret}T14:00",
                        ],
                        "precipitation_probability": [10, 15, 80, 75, 5, 10],
                        "weathercode": [0, 0, 63, 63, 0, 0],
                        "temperature_2m": [23.0, 24.0, 25.0, 24.5, 29.0, 38.5],
                    },
                }
                return r
            if "nominatim" in u:
                q = (params or {}).get("q", "").lower()
                if "hotel" in q:
                    r.json.return_value = [{"name": "Safe Stay Hotel", "display_name": "Safe Stay Hotel, Mysuru", "lat": "12.305", "lon": "76.653"}]
                elif "restaurant" in q:
                    r.json.return_value = [{"name": "Green Leaf Veg", "display_name": "Green Leaf Veg, Mysuru", "lat": "12.306", "lon": "76.654"}]
                elif "museum" in q:
                    r.json.return_value = [{"name": "Mysuru Rail Museum", "display_name": "Mysuru Rail Museum, Mysuru", "lat": "12.310", "lon": "76.645"}]
                else:
                    r.json.return_value = [{"name": "Mysuru", "display_name": "Mysuru, Karnataka", "lat": "12.304", "lon": "76.653"}]
                return r
            # OSRM
            r.json.return_value = {
                "code": "Ok",
                "routes": [{"distance": 140000, "duration": 10200, "geometry": {"coordinates": [[77.59, 12.97], [76.65, 12.30]]}}],
            }
            return r

        with patch.object(geo_service._HTTP, "post", side_effect=requests.Timeout("ovp down")), \
             patch.object(geo_service._HTTP, "get", side_effect=_mock_get_wx):
            bundle = auto_planner_service.generate_auto_trip_plan(
                uid,
                {
                    "title": "Mysuru Weather Aware Trip",
                    "origin_name": "Bengaluru",
                    "destination_name": "Mysuru",
                    "departure_date": dep,
                    "return_date": ret,
                    "num_travellers": 1,
                    "available_budget": 15000.0,
                },
            )

        plan = bundle["plan"]
        self.assertTrue(plan["weather"]["available"])
        d2_wx = plan["weather"]["days"][day2]
        self.assertTrue(d2_wx["adverse_weather"])
        self.assertIn("Afternoon", d2_wx["affected_window"])
        self.assertIn("Morning", d2_wx["suggested_window"])
        self.assertIn("80%", d2_wx["reason"])
        self.assertTrue(len(plan["weather_adjustments"]) >= 1)
        # Museum indoor venue shifted/prioritized cleanly
        self.assertTrue(any("Museum" in a["title"] for a in bundle["itinerary"]["activities"]))
        # Day 3 heat window uses exact 38.5C without inventing UV/heat index
        d3_wx = plan["weather"]["days"][ret]
        self.assertTrue(d3_wx["heat_alert"])
        self.assertIn("38.5", d3_wx["reason"])

        # Beyond 15-day horizon never invents forecasts
        far_dep = (date.today() + timedelta(days=25)).isoformat()
        far_wx = discovery_service.fetch_weather_forecast(12.304, 76.653, far_dep, 3)
        self.assertFalse(far_wx["available"])
        self.assertIn("15 days", far_wx["reason"])

        # Scenario G & H: Weather + Overpass + Nominatim all failing still allows planning & What-If simulation cleanly
        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "post", side_effect=requests.Timeout("ovp down")), \
             patch.object(geo_service._HTTP, "get", side_effect=requests.ConnectionError("all apis down")):
            off_bundle = auto_planner_service.generate_auto_trip_plan(
                uid,
                {
                    "title": "Offline Resilient Trip",
                    "origin_name": "Pune",
                    "destination_name": "Lonavala",
                    "departure_date": dep,
                    "return_date": ret,
                    "num_travellers": 1,
                    "available_budget": 12000.0,
                },
            )
            self.assertFalse(off_bundle["plan"]["weather"]["available"])
            self.assertGreater(len(off_bundle["itinerary"]["activities"]), 3)
            sim_off = simulator_service.run_what_if_simulation(
                uid, {"trip_id": off_bundle["trip"]["id"], "extra_days": 1, "emergency_expense": 500.0}
            )
            self.assertEqual(sim_off["simulated"]["num_days"], 4)


if __name__ == "__main__":
    unittest.main()
