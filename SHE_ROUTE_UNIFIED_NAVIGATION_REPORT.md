# SHE-ROUTE — Unified Navigation & Route Cleanup Report

## 1. Backup & Database Verification
- **Pre-Edit SQLite Online Backup:** Created at `she-route/data/backups/sheroute_backup_20261128_130828.db` (`PRAGMA integrity_check: ok`).
- **Pre-Edit Project Archive:** `she-route/data/backups/project_backup_20261128_130828.zip` (`199.66 KB`).
- **Post-Edit Production DB Integrity:** Verified read-only against `she-route/data/sheroute.db`: `PRAGMA integrity_check: ok` with all existing users, trips, itineraries, budgets, planned/actual expenses, community reports, `trip_plans`, `trip_versions`, and `geo_cache` preserved.

---

## 2. Changes Implemented

### A. Backend Routing Unification (`she-route/core/geo_service.py`)
- Removed three-route comparison logic (`shortest`, `fastest`, `safest`, `_safety_rank_key`, `single_route_only`, `single_route_note`, and `"routes": {...}` comparison dictionary).
- Changed OSRM request parameter to `"alternatives": "false"`.
- Unified route payload under a single **`recommended_route`** object (`"mode_label": "Recommended Route"`, `coords`, `distance_km`, `duration_min`, `corridor_metrics`, `safety_data_status`, `criteria_explanation`), while retaining independent multi-point `safety_context` (`police_stations`, `hospitals`, `pharmacies`, `public_transport`, `lighting`, `community_reports`, `data_status`, `is_cached`, `facility_source`, `retrieved_at`).
- Updated `evaluate_routes_safety` to consume either `candidates` or `recommended_route`.

### B. Dependent Service Callers (`she-route/core/discovery_service.py`, `she-route/core/simulator_service.py`)
- Updated `discover_transport_options` to read distance and driving duration from `rt["recommended_route"]`.
- Updated `run_what_if_simulation` (destination distance estimation and primary route unavailability simulation) to read `rt["recommended_route"]` without three-route comparison text.

### C. Unified Map & Navigation UI (`she-route/components/map_view.py`)
- Removed `MODE_COLORS`, route-selection radio (`map_route_mode_radio`), unused session key `map_route_mode` (explicitly popped cleanly on render), multi-route legend entries, and the `"Route Comparison & Multi-Point Evidence"` 3-card block.
- Updated `_build_map(...)` to render one solid **`Recommended Route`** polyline (`#2F6FDE`) alongside origin/destination pins, itinerary markers, assistance facilities, attractions, and community reports.
- Replaced comparison cards with a clean **🛣️ Recommended Route & Navigation Details** card displaying:
  - Origin → Destination
  - Road Distance (`km`), Estimated Travel Time, Direct Distance (`km`)
  - Corridor assistance counts & OpenStreetMap turn-by-turn navigation link
- Preserved **Women's Safety Intelligence** independently of route selection (Full Route / Origin Safety / Destination Safety focus, Police, Hospitals/Clinics, Pharmacies, Transit, Lighting, Community Reports with Live / Cached / Partial / Service Unavailable status banners and zero invented safety scores).

### D. Updated Tests
- **[she-route/tests/test_end_to_end.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_end_to_end.py):** Updated `/api/geo/route` assertions to validate `"routes" not in rt_res` and `recommended_route` fields.
- **[she-route/tests/test_map_and_geo.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_map_and_geo.py):** Updated `test_unified_recommended_route_and_long_distance_sampling` and `test_map_focus_modes_route_polyline_and_itinerary_markers` to verify unified route generation, `_build_map` polyline rendering, absence of `Shortest Route` / `Fastest Route` / `Safety-Aware Route` UI strings, and independent safety intelligence.

---

## 3. Automated Test Results (Isolated Temp DBs)
Command: `python -m unittest discover -s she-route/tests -v`
- **Result:** **`Ran 14 tests in 51.231s — OK` (14 passed, 0 failed, 0 skipped)**
  - Covers unified Recommended Route generation, folium map rendering, Map & Safety Intelligence `AppTest` navigation/caching/API outage handling, Automatic Trip Planner, Dynamic What-If Simulator (all 16 Part F cases), Safety/Weather fallback scenarios A–H, and existing authentication/budget/expense/itinerary/report workflows.

---

## 4. Remaining Limitations
1. Because only a single primary OSRM driving route is requested (`alternatives=false`), secondary road detours are not displayed on the map; when primary road corridors are marked unavailable in the What-If Simulator, SHE-Route recommends switching to alternate transport modes (Train, Flight, Bus) or shifting travel timing.
2. Live Overpass API availability depends on public OSM server health; when Overpass times out, street `lit` road tags remain `Unavailable` while assistance facilities fall back sequentially to Nominatim or retained SQLite `geo_cache` snapshots.
