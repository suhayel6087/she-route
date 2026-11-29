"""Tests for auto-geocoding, Overpass retries/fallbacks, OSRM multi-point routing, and map sync."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
for venv_sp in [APP_DIR.parent / ".venv" / "Lib" / "site-packages", APP_DIR / ".venv-1" / "Lib" / "site-packages"]:
    if venv_sp.exists() and str(venv_sp) not in sys.path:
        sys.path.append(str(venv_sp))


class MapAndGeoTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_geo.db"
        os.environ["SHE_ROUTE_DB_PATH"] = str(self.db_path)

        from core import config, geo_service
        config.DB_PATH = self.db_path
        config.NOMINATIM_MIN_INTERVAL_SECONDS = 0.0
        config.OVERPASS_ENDPOINTS = [
            "https://primary.overpass.test/api/interpreter",
            "https://fallback.overpass.test/api/interpreter",
        ]
        geo_service.clear_geo_cache()

        from core.database import init_db
        init_db()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_auto_geocode_and_missing_coords_trip_and_itinerary(self) -> None:
        from core import auth_service, geo_service, itinerary_service, trip_service

        reg = auth_service.register_user("geo_user@example.com", "pass1234", "Geo Tester")
        uid = reg["user"]["id"]

        # 1. Offline / failed geocoding preserves trip without crashing
        with patch.object(geo_service._HTTP, "get", side_effect=requests.ConnectionError("offline")):
            trip_offline = trip_service.create_trip(
                uid,
                {
                    "title": "Solo trip",
                    "origin_name": "Bengaluru",
                    "destination_name": "Assam, Guwahati",
                    "departure_date": "2026-12-03",
                    "return_date": "2026-12-29",
                    "available_budget": 10000.0,
                },
            )
            self.assertIsNone(trip_offline["origin_lat"])
            self.assertIsNone(trip_offline["destination_lat"])
            self.assertEqual(trip_offline["origin_name"], "Bengaluru")
            self.assertEqual(trip_offline["destination_name"], "Assam, Guwahati")
            self.assertTrue(len(trip_offline["geocoding_warnings"]) >= 2)

            # Add itinerary activity while offline (simulating existing Trip #1 / Activity #1 without coords)
            itin_id = trip_offline["itinerary"]["id"]
            itinerary_service.add_activity(
                uid,
                itin_id,
                {"day_number": 1, "title": "city palace", "location_name": "assam", "estimated_cost": 200.0},
            )

        # 2. On-demand non-destructive geocode resolves Trip #1 + Activity #1 without altering names
        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "get") as mock_get:
            def _nom_mock(url, params=None, **kwargs):
                q = (params or {}).get("q", "").lower()
                r = MagicMock()
                r.status_code = 200
                r.raise_for_status = lambda: None
                if "bengaluru" in q:
                    r.json.return_value = [{"name": "Bengaluru", "display_name": "Bengaluru, Karnataka", "lat": "12.9716", "lon": "77.5946", "address": {}}]
                elif "guwahati" in q:
                    r.json.return_value = [{"name": "Guwahati", "display_name": "Guwahati, Assam", "lat": "26.1445", "lon": "91.7362", "address": {}}]
                else:
                    r.json.return_value = [{"name": "Assam", "display_name": "Assam, India", "lat": "26.4073", "lon": "93.2551", "address": {}}]
                return r

            mock_get.side_effect = _nom_mock
            resolved = trip_service.geocode_trip_locations(uid, trip_offline["id"], include_activities=True)

        self.assertEqual(resolved["origin_name"], "Bengaluru")
        self.assertEqual(resolved["destination_name"], "Assam, Guwahati")
        self.assertAlmostEqual(resolved["origin_lat"], 12.9716, places=4)
        self.assertAlmostEqual(resolved["destination_lat"], 26.1445, places=4)
        self.assertEqual(resolved["activities_geocoded"], 1)
        self.assertAlmostEqual(resolved["itinerary"]["activities"][0]["lat"], 26.4073, places=4)

        # 3. Auto-geocode on trip creation when online
        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "get") as mock_get:
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = lambda: None
            r.json.return_value = [{"name": "Mysuru", "display_name": "Mysuru, Karnataka", "lat": "12.2958", "lon": "76.6394", "address": {}}]
            mock_get.return_value = r
            auto_trip = trip_service.create_trip(
                uid,
                {
                    "title": "Auto Geo Trip",
                    "origin_name": "Mysuru",
                    "destination_name": "Mysuru",
                    "departure_date": "2026-12-10",
                    "return_date": "2026-12-11",
                },
            )
            self.assertAlmostEqual(auto_trip["origin_lat"], 12.2958, places=4)
            self.assertAlmostEqual(auto_trip["destination_lat"], 12.2958, places=4)

    def test_overpass_429_504_fallback_and_lighting_isolation(self) -> None:
        from core import geo_service

        # Simulate primary returning 429 then 504 on facilities, fallback returning real police/hospital;
        # while lighting query fails completely -> facilities MUST still succeed!
        def _mock_post(url, data=None, **kwargs):
            ql = (data or {}).get("data", "")
            r = MagicMock()
            if 'way["highway"]["lit"]' in ql:
                r.status_code = 504
                r.json.return_value = {}
                return r
            if "primary.overpass.test" in url:
                r.status_code = 429 if not getattr(_mock_post, "seen_primary", False) else 504
                _mock_post.seen_primary = True
                r.json.return_value = {}
                return r
            r.status_code = 200
            r.json.return_value = {
                "elements": [
                    {"type": "node", "lat": 26.145, "lon": 91.737, "tags": {"amenity": "police", "name": "Panbazar Police Station"}},
                    {"type": "node", "lat": 26.146, "lon": 91.738, "tags": {"amenity": "hospital", "name": "GMCH Hospital"}},
                    {"type": "node", "lat": 26.147, "lon": 91.739, "tags": {"amenity": "pharmacy", "name": "Care Pharmacy"}},
                ]
            }
            return r

        with patch.object(geo_service._HTTP, "post", side_effect=_mock_post):
            ctx = geo_service.fetch_safety_intelligence(26.1445, 91.7362, radius_m=1200)

        self.assertTrue(ctx["overpass_available"])
        self.assertEqual(ctx["overpass_endpoint"], "https://fallback.overpass.test/api/interpreter")
        self.assertEqual(len(ctx["police_stations"]), 1)
        self.assertEqual(len(ctx["hospitals"]), 1)
        self.assertEqual(len(ctx["pharmacies"]), 1)
        self.assertEqual(ctx["lighting"]["status"], "unavailable")
        self.assertIn("504", ctx["lighting"]["error"])

    def test_unified_recommended_route_and_long_distance_sampling(self) -> None:
        from core import geo_service

        # Long-distance Bengaluru -> Guwahati unified Recommended Route + safety sampling
        with patch.object(geo_service._HTTP, "get") as mock_get, patch.object(geo_service._HTTP, "post") as mock_post:
            r_osrm = MagicMock()
            r_osrm.status_code = 200
            r_osrm.json.return_value = {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 2650000,
                        "duration": 162000,
                        "geometry": {
                            "coordinates": [
                                [77.5946, 12.9716],
                                [80.2707, 13.0827],
                                [85.8245, 20.2961],
                                [88.3639, 22.5726],
                                [91.7362, 26.1445],
                            ]
                        },
                    }
                ],
            }
            mock_get.return_value = r_osrm

            r_ovp = MagicMock()
            r_ovp.status_code = 200
            r_ovp.json.return_value = {"elements": []}
            mock_post.return_value = r_ovp

            long_res = geo_service.compute_routes(12.9716, 77.5946, 26.1445, 91.7362)
            self.assertTrue(long_res["available"])
            self.assertNotIn("routes", long_res)
            self.assertNotIn("single_route_only", long_res)
            self.assertEqual(long_res["overview_mode"], "simplified")
            self.assertEqual(long_res["recommended_route"]["mode_label"], "Recommended Route")
            self.assertEqual(long_res["recommended_route"]["distance_km"], 2650.0)
            self.assertEqual(long_res["recommended_route"]["duration_min"], 2700.0)
            self.assertEqual(len(long_res["safety_context"]["samples_checked"]), 2)
            self.assertEqual(long_res["safety_context"]["samples_checked"][0]["label"], "Origin")
            self.assertEqual(long_res["safety_context"]["samples_checked"][-1]["label"], "Destination")

        # Short distance route with corridor safety evidence & independent safety check
        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "get") as mock_get, patch.object(geo_service._HTTP, "post") as mock_post:
            r_osrm = MagicMock()
            r_osrm.status_code = 200
            r_osrm.json.return_value = {
                "code": "Ok",
                "routes": [
                    {"distance": 5500, "duration": 780, "geometry": {"coordinates": [[77.59, 12.97], [77.58, 12.975], [77.60, 12.98]]}},
                ],
            }
            mock_get.return_value = r_osrm

            def _ovp_side(url, data=None, **kwargs):
                ql = (data or {}).get("data", "")
                resp = MagicMock()
                resp.status_code = 200
                if 'way["highway"]["lit"]' in ql:
                    resp.json.return_value = {"elements": [{"type": "way", "tags": {"highway": "primary", "lit": "yes"}}]}
                else:
                    resp.json.return_value = {
                        "elements": [
                            {"type": "node", "lat": 12.975, "lon": 77.580, "tags": {"amenity": "police", "name": "Safe Corridor Police"}},
                            {"type": "node", "lat": 12.975, "lon": 77.581, "tags": {"amenity": "hospital", "name": "Corridor Hospital"}},
                        ]
                    }
                return resp

            mock_post.side_effect = _ovp_side
            uni_res = geo_service.compute_routes(12.97, 77.59, 12.98, 77.60, corridor_radius_m=500)

        self.assertEqual(uni_res["recommended_route"]["distance_km"], 5.5)
        self.assertEqual(uni_res["recommended_route"]["duration_min"], 13.0)
        self.assertEqual(uni_res["recommended_route"]["corridor_metrics"]["police_count"], 1)

    def test_map_layers_highlight_and_no_focus_radios(self) -> None:
        from components.map_view import _build_map

        src = {"name": "Bengaluru", "lat": 12.9716, "lon": 77.5946}
        dst = {"name": "Assam, Guwahati", "lat": 26.1445, "lon": 91.7362}
        acts = [{"id": 1, "day_number": 1, "title": "city palace", "location_name": "assam", "lat": 26.4073, "lon": 93.2551, "start_time": "09:00", "end_time": "10:00"}]
        rec_route = {"distance_km": 2650.0, "duration_min": 2700.0, "coords": [[12.9716, 77.5946], [26.1445, 91.7362]]}
        safety_ctx = {
            "police_stations": [{"name": "Guwahati Central PS", "lat": 26.1450, "lon": 91.7370, "source": "osm_overpass"}],
            "hospitals": [{"name": "GMCH Hospital", "lat": 26.1500, "lon": 91.7400, "source": "nominatim_fallback"}],
            "pharmacies": [{"name": "Apollo Pharmacy", "lat": 26.1460, "lon": 91.7380, "source": "osm_overpass"}],
            "public_transport": [{"name": "Guwahati Junction", "lat": 26.1820, "lon": 91.7510, "source": "osm_overpass"}],
            "community_reports": [
                {"id": 10, "category": "safe_spot", "severity": "info", "description": "Well-lit taxi stand", "lat": 26.1448, "lon": 91.7365, "status": "verified"}
            ],
        }
        places = {
            "hotels": [{"name": "Brahmaputra Stay", "category": "Hotels", "lat": 26.1480, "lon": 91.7390, "data_status": "Live"}],
            "attractions": [{"name": "Kamakhya Temple", "category": "Tourist Attractions", "lat": 26.1664, "lon": 91.7055, "data_status": "Live"}],
            "restaurants": [{"name": "Paradise Dining", "category": "Restaurants", "lat": 26.1490, "lon": 91.7410, "data_status": "Live"}],
        }

        # Default uncluttered layers: Attractions, Police, Reports ON; Hotels, Restaurants, Hospitals, Pharmacies, Transit OFF
        m_default = _build_map(
            rec_route,
            src,
            dst,
            safety_ctx,
            acts,
            [],
            layer_toggles={
                "hotels": False,
                "attractions": True,
                "restaurants": False,
                "hospitals": False,
                "pharmacies": False,
                "police": True,
                "transit": False,
                "reports": True,
            },
            discovery_places=places,
            highlighted_place={"name": "Brahmaputra Stay", "category": "Hotels", "lat": 26.1480, "lon": 91.7390, "data_status": "Live"},
        )
        html_default = m_default.get_root().render()
        self.assertIn("Recommended Route", html_default)
        self.assertNotIn("Shortest Route", html_default)
        self.assertNotIn("Fastest Route", html_default)
        self.assertNotIn("Safety-Aware Route", html_default)
        self.assertIn("Kamakhya Temple", html_default)
        self.assertIn("Guwahati Central PS", html_default)
        self.assertIn("Selected: Brahmaputra Stay", html_default)
        self.assertNotIn("GMCH Hospital", html_default)
        self.assertNotIn("Paradise Dining", html_default)
        self.assertIn("D1\\u00b7#1", html_default)
        self.assertIn("Day 1 (#1): city palace", html_default)

        # Turning Hotels, Hospitals, Pharmacies, Restaurants, Transit ON shows all layers
        m_all = _build_map(
            rec_route,
            src,
            dst,
            safety_ctx,
            acts,
            [],
            layer_toggles={
                "hotels": True,
                "attractions": True,
                "restaurants": True,
                "hospitals": True,
                "pharmacies": True,
                "police": True,
                "transit": True,
                "reports": True,
            },
            discovery_places=places,
        )
        html_all = m_all.get_root().render()
        self.assertIn("Brahmaputra Stay", html_all)
        self.assertIn("GMCH Hospital", html_all)
        self.assertIn("Apollo Pharmacy", html_all)
        self.assertIn("Guwahati Junction", html_all)
        self.assertIn("Paradise Dining", html_all)

    def test_saved_trip_selector_ui_sync_via_apptest(self) -> None:
        from core import auth_service, config, geo_service, itinerary_service, trip_service
        from services import api_client
        from streamlit.testing.v1 import AppTest

        config.API_PORT = 18766
        config.API_URL = "http://127.0.0.1:18766"
        os.environ["SHE_ROUTE_API_PORT"] = "18766"
        os.environ["SHE_ROUTE_API_URL"] = "http://127.0.0.1:18766"

        reg = auth_service.register_user("ui_map@example.com", "pass1234", "Map UI User")
        uid = reg["user"]["id"]

        with patch.object(geo_service._HTTP, "get", side_effect=requests.ConnectionError("offline")):
            tr = trip_service.create_trip(
                uid,
                {
                    "title": "Solo trip",
                    "origin_name": "Bengaluru",
                    "destination_name": "Assam, Guwahati",
                    "departure_date": "2026-12-03",
                    "return_date": "2026-12-29",
                    "available_budget": 10000.0,
                },
            )
            itinerary_service.add_activity(
                uid,
                tr["itinerary"]["id"],
                {"day_number": 1, "title": "city palace", "location_name": "assam", "estimated_cost": 200.0},
            )

        geo_service.clear_geo_cache()

        def _mock_get(url, params=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = lambda: None
            if "nominatim" in url:
                q = (params or {}).get("q", "").lower()
                if "bengaluru" in q:
                    r.json.return_value = [{"name": "Bengaluru", "display_name": "Bengaluru, Karnataka", "lat": "12.9716", "lon": "77.5946", "address": {}}]
                elif "guwahati" in q:
                    r.json.return_value = [{"name": "Guwahati", "display_name": "Guwahati, Assam", "lat": "26.1445", "lon": "91.7362", "address": {}}]
                else:
                    r.json.return_value = [{"name": "Assam", "display_name": "Assam, India", "lat": "26.4073", "lon": "93.2551", "address": {}}]
            else:
                r.json.return_value = {
                    "code": "Ok",
                    "routes": [{"distance": 2600000, "duration": 150000, "geometry": {"coordinates": [[77.5946, 12.9716], [91.7362, 26.1445]]}}],
                }
            return r

        def _mock_post(url, data=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {"elements": []}
            return r

        api_client.ensure_backend_running.clear()
        with patch.object(geo_service._HTTP, "get", side_effect=_mock_get), patch.object(geo_service._HTTP, "post", side_effect=_mock_post):
            at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at.session_state["authenticated"] = True
            at.session_state["auth_token"] = reg["token"]
            at.session_state["user"] = reg["user"]
            at.session_state["nav_page"] = "🗺️ Map & Safety Intelligence"
            at.run()
            self.assertEqual(len(at.exception), 0, [str(e.value) for e in at.exception])
            self.assertEqual(at.session_state["map_selected_trip_id"], tr["id"])
            self.assertAlmostEqual(at.session_state["map_preselect_src"]["lat"], 12.9716, places=4)
            self.assertAlmostEqual(at.session_state["map_preselect_dst"]["lat"], 26.1445, places=4)
            self.assertTrue(at.session_state["map_route_result"]["available"])
            self.assertEqual(len(at.session_state["map_itinerary_activities"]), 1)
            self.assertAlmostEqual(at.session_state["map_itinerary_activities"][0]["lat"], 26.4073, places=4)

    def test_bounded_overpass_timeout_cooldown_and_no_rerun_loop(self) -> None:
        from core import auth_service, config, geo_service, trip_service
        from services import api_client
        from streamlit.testing.v1 import AppTest

        config.API_PORT = 18767
        config.API_URL = "http://127.0.0.1:18767"
        os.environ["SHE_ROUTE_API_PORT"] = "18767"
        os.environ["SHE_ROUTE_API_URL"] = "http://127.0.0.1:18767"

        reg = auth_service.register_user("loop_test@example.com", "pass1234", "Loop Guard User")
        uid = reg["user"]["id"]
        tr = trip_service.create_trip(
            uid,
            {
                "title": "Bounded Timeout Trip",
                "origin_name": "Bengaluru",
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "destination_name": "Guwahati",
                "destination_lat": 26.1445,
                "destination_lon": 91.7362,
                "departure_date": "2026-12-03",
                "return_date": "2026-12-10",
            },
        )

        # Verify Overpass timeout triggers cooldown and bounds calls on route load
        overpass_calls = []

        def _timeout_post(url, data=None, **kwargs):
            overpass_calls.append(url)
            raise requests.Timeout("simulated timeout")

        def _fast_osrm(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {
                "code": "Ok",
                "routes": [{"distance": 2600000, "duration": 150000, "geometry": {"coordinates": [[77.59, 12.97], [91.73, 26.14]]}}],
            }
            return r

        geo_service.clear_geo_cache()
        with patch.object(geo_service._HTTP, "get", side_effect=_fast_osrm), patch.object(geo_service._HTTP, "post", side_effect=_timeout_post):
            res = geo_service.compute_routes(12.9716, 77.5946, 26.1445, 91.7362)
        self.assertTrue(res["available"])
        self.assertFalse(res["safety_context"]["overpass_available"])
        self.assertLessEqual(len(overpass_calls), 8)  # bounded (down from 24-60 calls)

        # Verify map_view sets map_synced_sig and does not loop when OSRM is offline/failing
        geo_service.clear_geo_cache()
        api_client.ensure_backend_running.clear()
        with patch.object(geo_service._HTTP, "get", side_effect=requests.Timeout("osrm timeout")):
            at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=20)
            at.session_state["authenticated"] = True
            at.session_state["auth_token"] = reg["token"]
            at.session_state["user"] = reg["user"]
            at.session_state["nav_page"] = "🗺️ Map & Safety Intelligence"
            at.run()
            self.assertEqual(len(at.exception), 0, [str(e.value) for e in at.exception])
            self.assertTrue(bool(at.session_state["map_synced_sig"]))
            self.assertFalse(at.session_state["map_route_result"]["available"])
            self.assertAlmostEqual(at.session_state["map_preselect_src"]["lat"], 12.9716, places=4)
            self.assertAlmostEqual(at.session_state["map_preselect_dst"]["lat"], 26.1445, places=4)

    def test_nominatim_unavailable_and_ambiguous_empty_handling(self) -> None:
        from core import geo_service

        with patch.object(geo_service._HTTP, "get", side_effect=requests.Timeout("nominatim timeout")):
            res_down = geo_service.geocode_place("Goa")
        self.assertFalse(res_down["found"])
        self.assertFalse(res_down["available"])
        self.assertIsNone(res_down["lat"])
        self.assertIn("Timeout", res_down["error"])

        geo_service.clear_geo_cache()
        r_empty = MagicMock()
        r_empty.status_code = 200
        r_empty.raise_for_status = lambda: None
        r_empty.json.return_value = []
        with patch.object(geo_service._HTTP, "get", return_value=r_empty):
            res_miss = geo_service.geocode_place("XyzNonexistentPlace123")
        self.assertFalse(res_miss["found"])
        self.assertTrue(res_miss["available"])
        self.assertIn("more specific location", res_miss["error"])

    def test_all_overpass_unavailable_preserves_staged_osrm_route(self) -> None:
        from core import geo_service

        r_osrm = MagicMock()
        r_osrm.status_code = 200
        r_osrm.json.return_value = {
            "code": "Ok",
            "routes": [
                {"distance": 12000, "duration": 900, "geometry": {"coordinates": [[77.5573, 12.9587], [74.0855, 15.3005]]}}
            ],
        }
        with patch.object(geo_service._HTTP, "get", return_value=r_osrm):
            base_route = geo_service.compute_routes(12.9587, 77.5573, 15.3005, 74.0855, include_safety=False)
        self.assertTrue(base_route["available"])
        self.assertFalse(base_route["safety_evaluated"])

        def _all_503(*args, **kwargs):
            r = MagicMock()
            r.status_code = 503
            r.json.return_value = {}
            return r

        with patch.object(geo_service._HTTP, "post", side_effect=_all_503):
            evaluated = geo_service.evaluate_routes_safety(base_route, corridor_radius_m=500)
        self.assertTrue(evaluated["available"])
        self.assertTrue(evaluated["safety_evaluated"])
        self.assertFalse(evaluated["safety_context"]["overpass_available"])
        self.assertIn("503", evaluated["safety_context"]["overpass_error"])

    def test_sqlite_geo_cache_and_page_return_zero_duplicate_requests(self) -> None:
        from core import auth_service, config, geo_service, trip_service
        from services import api_client
        from streamlit.testing.v1 import AppTest

        config.API_PORT = 18768
        config.API_URL = "http://127.0.0.1:18768"
        os.environ["SHE_ROUTE_API_PORT"] = "18768"
        os.environ["SHE_ROUTE_API_URL"] = "http://127.0.0.1:18768"

        reg = auth_service.register_user("nav_cache@example.com", "pass1234", "Nav Cache User")
        uid = reg["user"]["id"]
        trip_service.create_trip(
            uid,
            {
                "title": "goa trip",
                "origin_name": "banglore,karnataka",
                "origin_lat": 12.9587464,
                "origin_lon": 77.5573456,
                "destination_name": "goa",
                "destination_lat": 15.3004543,
                "destination_lon": 74.0855134,
                "departure_date": "2026-12-03",
                "return_date": "2026-12-10",
            },
        )

        get_calls: list[str] = []
        post_calls: list[str] = []

        def _mock_get(url, **kwargs):
            get_calls.append(url)
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {
                "code": "Ok",
                "routes": [
                    {"distance": 560000, "duration": 36000, "geometry": {"coordinates": [[77.5573456, 12.9587464], [74.0855134, 15.3004543]]}}
                ],
            }
            return r

        def _mock_post(url, data=None, **kwargs):
            post_calls.append(url)
            r = MagicMock()
            r.status_code = 200
            r.json.return_value = {"elements": []}
            return r

        geo_service.clear_geo_cache()
        api_client.ensure_backend_running.clear()
        with patch.object(geo_service._HTTP, "get", side_effect=_mock_get), patch.object(geo_service._HTTP, "post", side_effect=_mock_post):
            at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at.session_state["authenticated"] = True
            at.session_state["auth_token"] = reg["token"]
            at.session_state["user"] = reg["user"]
            at.session_state["nav_page"] = "🗺️ Map & Safety Intelligence"
            at.run()
            self.assertEqual(len(at.exception), 0, [str(e.value) for e in at.exception])
            initial_gets = len(get_calls)
            initial_posts = len(post_calls)
            self.assertGreaterEqual(initial_gets, 1)
            self.assertGreaterEqual(initial_posts, 1)

            # Verify clearing ONLY in-memory cache still serves persisted SQLite geo_cache cleanly
            with geo_service._CACHE_LOCK:
                geo_service._CACHE.clear()
            cached_res = geo_service.compute_routes(12.9587464, 77.5573456, 15.3004543, 74.0855134, corridor_radius_m=500)
            self.assertTrue(cached_res["available"])
            self.assertEqual(len(get_calls), initial_gets)
            self.assertEqual(len(post_calls), initial_posts)

            # Switch away to Dashboard and return to Map & Safety Intelligence -> 0 new HTTP calls
            at.session_state["nav_page"] = "🏠 Dashboard"
            at.run()
            self.assertEqual(len(at.exception), 0, [str(e.value) for e in at.exception])

            at.session_state["nav_page"] = "🗺️ Map & Safety Intelligence"
            at.run()
            self.assertEqual(len(at.exception), 0, [str(e.value) for e in at.exception])
            self.assertEqual(len(get_calls), initial_gets)
            self.assertEqual(len(post_calls), initial_posts)

    def test_geo_places_endpoint_and_ui_removes_focus_controls(self) -> None:
        import asyncio
        from types import SimpleNamespace
        from backend.api import geo_places
        from core import auth_service, config, discovery_service, geo_service, trip_service
        from services import api_client
        from streamlit.testing.v1 import AppTest

        config.API_PORT = 18769
        config.API_URL = "http://127.0.0.1:18769"
        os.environ["SHE_ROUTE_API_PORT"] = "18769"
        os.environ["SHE_ROUTE_API_URL"] = "http://127.0.0.1:18769"

        reg = auth_service.register_user("places_ui@example.com", "pass1234", "Places UI User")
        uid = reg["user"]["id"]
        trip_service.create_trip(
            uid,
            {
                "title": "jaipur trip",
                "origin_name": "Delhi",
                "origin_lat": 28.6139,
                "origin_lon": 77.2090,
                "destination_name": "Jaipur",
                "destination_lat": 26.9124,
                "destination_lon": 75.7873,
                "departure_date": "2026-12-03",
                "return_date": "2026-12-06",
            },
        )

        sample_venues = {
            "destination_name": "Jaipur",
            "center": {"lat": 26.9124, "lon": 75.7873},
            "source_status": "live",
            "overpass_error": None,
            "last_checked_at": "2026-11-28T10:00:00Z",
            "hotels": [
                {"name": "Pink City Heritage Hotel", "category": "Hotels", "address": "MI Road, Jaipur", "lat": 26.915, "lon": 75.79, "verified_property": True, "data_status": "Live"},
                {"name": "Unverified Placeholder", "category": "Hotels", "lat": 26.916, "lon": 75.791, "verified_property": False},
            ],
            "attractions": [
                {"name": "Hawa Mahal", "category": "Tourist Attractions", "address": "Badi Choupad, Jaipur", "lat": 26.9239, "lon": 75.8267, "data_status": "Live"},
            ],
            "restaurants": [
                {"name": "LMB Dining", "category": "Restaurants", "address": "Johari Bazar, Jaipur", "lat": 26.919, "lon": 75.824, "data_status": "Live"},
            ],
        }
        sample_weather = {
            "available": True,
            "data_status": "Live",
            "source": "open_meteo",
            "source_label": "Open-Meteo Forecast API",
            "retrieved_at": "2026-11-28T10:00:00Z",
            "days": [{"date": "2026-12-03", "condition": "Clear", "temp_min_c": 12.0, "temp_max_c": 26.0, "precip_prob_pct": 5}],
        }

        from starlette.datastructures import Headers
        mock_req = SimpleNamespace(
            headers=Headers({"Authorization": f"Bearer {reg['token']}"}),
            query_params={
                "lat": "26.9124",
                "lon": "75.7873",
                "destination_name": "Jaipur",
                "departure_date": "2026-12-03",
                "num_days": "3",
            },
        )
        with patch.object(discovery_service, "discover_destination_venues", return_value=sample_venues), patch.object(
            discovery_service, "fetch_weather_forecast", return_value=sample_weather
        ):
            resp = asyncio.run(geo_places(mock_req))
        self.assertEqual(resp.status_code, 200)
        import json as _json
        payload = _json.loads(resp.body.decode("utf-8"))
        self.assertTrue(payload["ok"])
        body = payload["data"]
        self.assertEqual(len(body["hotels"]), 1)
        self.assertEqual(body["hotels"][0]["name"], "Pink City Heritage Hotel")
        self.assertEqual(body["attractions"][0]["name"], "Hawa Mahal")
        self.assertTrue(body["weather"]["available"])

        geo_service.clear_geo_cache()
        api_client.ensure_backend_running.clear()

        def _mock_osrm_fail(*args, **kwargs):
            raise requests.Timeout("osrm unreachable")

        with patch.object(geo_service._HTTP, "get", side_effect=_mock_osrm_fail), patch.object(
            geo_service._HTTP, "post", side_effect=_mock_osrm_fail
        ), patch.object(discovery_service, "discover_destination_venues", return_value=sample_venues), patch.object(
            discovery_service, "fetch_weather_forecast", return_value=sample_weather
        ):
            at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=25)
            at.session_state["authenticated"] = True
            at.session_state["auth_token"] = reg["token"]
            at.session_state["user"] = reg["user"]
            at.session_state["nav_page"] = "🗺️ Map & Safety Intelligence"
            at.run()
            self.assertEqual(len(at.exception), 0, [str(e.value) for e in at.exception])
            # Map Focus radios must be completely gone
            radio_labels = [str(getattr(r, "label", "")) for r in at.radio]
            self.assertFalse(any("Map Focus" in lbl for lbl in radio_labels), radio_labels)
            all_radio_options = [opt for r in at.radio for opt in (getattr(r, "options", []) or [])]
            for forbidden in ("Full Route", "Origin Safety", "Destination Safety"):
                self.assertNotIn(forbidden, all_radio_options)
            # Explore Nearby Places, Weather Summary, Women's Safety Intelligence render cleanly even when OSRM fails
            markdown_blob = "\n".join(str(m.value) for m in at.markdown)
            self.assertIn("Explore Nearby Places", markdown_blob)
            self.assertIn("Weather Summary", markdown_blob)
            self.assertIn("Women's Safety Intelligence", markdown_blob)
            self.assertIn("Pink City Heritage Hotel", markdown_blob)
            # Clicking Show on Map highlights the selected place cleanly
            show_btns = [b for b in at.button if "Show on Map" in str(b.label)]
            self.assertGreaterEqual(len(show_btns), 1)
            show_btns[0].click().run()
            self.assertEqual(len(at.exception), 0, [str(e.value) for e in at.exception])
            self.assertEqual(at.session_state["map_highlighted_place"]["name"], "Pink City Heritage Hotel")

    def test_route_polyline_coords_layers_missing_and_safety_outage(self) -> None:
        from components.map_view import _build_map, _sanitize_coords
        from core import geo_service

        # 1 & 2. OSRM [lon, lat] -> [lat, lon] conversion and PolyLine rendering
        with patch.object(geo_service._HTTP, "get") as mock_get, patch.object(
            geo_service._HTTP, "post", side_effect=requests.Timeout("ovp down")
        ):
            r_osrm = MagicMock()
            r_osrm.status_code = 200
            r_osrm.json.return_value = {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 125000,
                        "duration": 7200,
                        "geometry": {
                            "coordinates": [
                                [77.5900, 12.9700],
                                [76.9500, 13.8200],
                                [74.0855, 15.3004],
                            ]
                        },
                    }
                ],
            }
            mock_get.return_value = r_osrm
            res = geo_service.compute_routes(12.97, 77.59, 15.3004, 74.0855, include_safety=True)

        # 4. Route stays available & retains exact [lat, lon] geometry even when all safety APIs fail
        self.assertTrue(res["available"])
        rec = res["recommended_route"]
        self.assertEqual(rec["coords"], [[12.97, 77.59], [13.82, 76.95], [15.3004, 74.0855]])

        src = {"name": "Origin", "lat": 12.97, "lon": 77.59}
        dst = {"name": "Destination", "lat": 15.3004, "lon": 74.0855}

        # 3. Route polyline renders clearly both when all 8 map layers are OFF and when all 8 are ON
        all_off = {k: False for k in ("hotels", "attractions", "restaurants", "hospitals", "pharmacies", "police", "transit", "reports")}
        all_on = {k: True for k in all_off}
        m_off = _build_map(rec, src, dst, res["safety_context"], [], [], layer_toggles=all_off)
        html_off = m_off.get_root().render()
        self.assertIn("L.polyline(", html_off)
        self.assertIn("[13.82, 76.95]", html_off)
        self.assertIn("#2F6FDE", html_off)
        self.assertIn("Recommended Route", html_off)

        m_on = _build_map(rec, src, dst, res["safety_context"], [], [], layer_toggles=all_on)
        html_on = m_on.get_root().render()
        self.assertIn("L.polyline(", html_on)
        self.assertIn("[13.82, 76.95]", html_on)
        self.assertIn("Recommended Route", html_on)

        # 5. Missing/incomplete route geometry (< 2 coords) MUST NOT draw a fake straight line
        self.assertEqual(_sanitize_coords([[12.97, 77.59], ["bad", 10], [999, 10]]), [[12.97, 77.59]])
        m_missing = _build_map({"distance_km": 10, "duration_min": 15, "coords": [[12.97, 77.59]]}, src, dst, None, [], [])
        html_missing = m_missing.get_root().render()
        self.assertNotIn("L.polyline(", html_missing)
        self.assertIn("Origin:", html_missing)
        self.assertIn("Destination:", html_missing)

    def test_safety_lookup_status_categorisation_dedupe_and_cache(self) -> None:
        import time
        from core import geo_service
        from core.database import db_session

        # 7. Successful Overpass lookup with 0 mapped results -> live_zero_results (distinct from failure!)
        r_zero = MagicMock()
        r_zero.status_code = 200
        r_zero.json.return_value = {"elements": []}
        with patch.object(geo_service._HTTP, "post", return_value=r_zero):
            ctx_zero = geo_service.fetch_safety_intelligence(15.3004, 74.0855, radius_m=1000)
        self.assertTrue(ctx_zero["overpass_available"])
        self.assertTrue(ctx_zero["facilities_available"])
        self.assertEqual(ctx_zero["facility_lookup_status"], "live_zero_results")
        self.assertEqual(ctx_zero["lighting"]["status"], "no_tagged_ways")

        # 8. Failed Overpass + Nominatim returning HTTP 200 empty -> fallback_zero_results & facilities_available=False
        geo_service.clear_geo_cache()
        r_nom_empty = MagicMock()
        r_nom_empty.status_code = 200
        r_nom_empty.raise_for_status = lambda: None
        r_nom_empty.json.return_value = []
        with patch.object(geo_service._HTTP, "post", side_effect=requests.Timeout("ovp timeout")), patch.object(
            geo_service._HTTP, "get", return_value=r_nom_empty
        ):
            ctx_fail = geo_service.fetch_safety_intelligence(15.3004, 74.0855, radius_m=1000)
        self.assertFalse(ctx_fail["overpass_available"])
        self.assertFalse(ctx_fail["facilities_available"])
        self.assertEqual(ctx_fail["facility_lookup_status"], "fallback_zero_results")

        # 10. Categorisation + duplicate prevention (Overpass clinic/hospital/bus_stop/railway + close duplicate Nominatim/Overpass POI)
        geo_service.clear_geo_cache()
        def _ovp_cats(url, data=None, **kwargs):
            r = MagicMock()
            r.status_code = 200
            ql = (data or {}).get("data", "")
            if 'way["highway"]["lit"]' in ql:
                r.json.return_value = {"elements": [{"type": "way", "tags": {"highway": "residential", "lit": "yes"}}]}
            else:
                r.json.return_value = {
                    "elements": [
                        {"type": "node", "lat": 15.2580, "lon": 74.1080, "tags": {"amenity": "police", "name": "Curchorem Police Station"}},
                        {"type": "node", "lat": 15.2585, "lon": 74.1085, "tags": {"amenity": "hospital", "name": "Curchorem Hospital"}},
                        {"type": "node", "lat": 15.2590, "lon": 74.1090, "tags": {"amenity": "clinic", "name": "Care Clinic"}},
                        {"type": "node", "lat": 15.2592, "lon": 74.1092, "tags": {"amenity": "pharmacy", "name": "Apollo Pharmacy"}},
                        {"type": "node", "lat": 15.2595, "lon": 74.1095, "tags": {"highway": "bus_stop", "name": "Curchorem Bus Stand"}},
                        {"type": "node", "lat": 15.2600, "lon": 74.1100, "tags": {"railway": "station", "name": "Sanvordem Curchorem"}},
                    ]
                }
            return r

        with patch.object(geo_service._HTTP, "post", side_effect=_ovp_cats):
            ctx_cats = geo_service.fetch_safety_intelligence(15.2575, 74.1085, radius_m=1200)
        self.assertEqual(ctx_cats["facility_lookup_status"], "live_found")
        self.assertEqual(len(ctx_cats["police_stations"]), 1)
        self.assertEqual(len(ctx_cats["hospitals"]), 2)
        self.assertEqual(len(ctx_cats["pharmacies"]), 1)
        self.assertEqual(len(ctx_cats["public_transport"]), 2)

        deduped = geo_service._dedupe_pois([
            {"name": "Curchorem Hospital", "category": "Hospital", "lat": 15.25850, "lon": 74.10850},
            {"name": "Curchorem Hospital", "category": "Clinic", "lat": 15.25880, "lon": 74.10880},  # within 150m & same canonical medical group
            {"name": "Other Hospital", "category": "Hospital", "lat": 15.26500, "lon": 74.11500},
        ])
        self.assertEqual(len(deduped), 2)

        # 9. Cached facility + lighting data reused transparently when live APIs go offline later
        with geo_service._CACHE_LOCK:
            geo_service._CACHE.clear()
        with geo_service._ENDPOINT_COOLDOWN_LOCK:
            geo_service._ENDPOINT_COOLDOWN_UNTIL.clear()
        with db_session() as conn:
            conn.execute("UPDATE geo_cache SET expires_at = ?", (time.time() - 300.0,))
        with patch.object(geo_service._HTTP, "post", side_effect=requests.Timeout("ovp down")), patch.object(
            geo_service._HTTP, "get", side_effect=requests.ConnectionError("nom down")
        ):
            ctx_cached = geo_service.fetch_safety_intelligence(15.2575, 74.1085, radius_m=1200)
        self.assertTrue(ctx_cached["facilities_available"])
        self.assertTrue(ctx_cached["is_cached"])
        self.assertEqual(ctx_cached["data_status"], "cached")
        self.assertEqual(ctx_cached["facility_lookup_status"], "cached")
        self.assertEqual(len(ctx_cached["hospitals"]), 2)
        self.assertEqual(ctx_cached["lighting"]["status"], "cached")
        self.assertIsNotNone(ctx_cached["retrieved_at"])


if __name__ == "__main__":
    unittest.main()
