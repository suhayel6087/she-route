# SHE-Route — Map & Safety Intelligence UI Redesign Report

## 1. Summary of Changes

The **Map & Safety Intelligence** page (`she-route/components/map_view.py`) was redesigned for clearer traveller exploration while preserving the unified `Recommended Route`, geocoding, SQLite `geo_cache`, fallback logic, and all existing application modules.

### Modified Files
- [api.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/backend/api.py):
  - Added `geo_places` handler and registered `GET /api/geo/places` wrapping `discovery_service.discover_destination_venues` (filtering out placeholder hotel entries where `verified_property` is falsy) and `discovery_service.fetch_weather_forecast`.
- [map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py):
  - Removed the `Map Focus` radio buttons (`Full Route`, `Origin Safety`, `Destination Safety`) and cleared legacy `st.session_state["map_focus_mode"]`.
  - Refactored `_build_map(...)` to remove `focus_mode`, keep the unified `Recommended Route`, origin/destination pins, planned itinerary markers, and route-framing `fit_bounds`, and add 8 toggleable `folium.FeatureGroup` layers (`hotels`, `attractions`, `restaurants`, `hospitals`, `pharmacies`, `police`, `transit`, `reports`) plus a `highlighted_place` marker.
  - Added defensive handling for both `dict` and `list` shapes in `community_reports` inside `_build_map` and `weather["days"]` inside `render_navigator`.
  - Structured `render_navigator()` into clear full-width sections:
    1. Title, Origin/Destination controls, and collapsible Itinerary Drawer
    2. Unified Recommended Route summary
    3. Full-width Interactive Map and layer checkboxes
    4. **Explore Nearby Places** (`Destination Area` / `Origin Area` / `Full Journey Corridor`, categorized tabs, source/status tags, coordinates, external links, and `📍 Show on Map` highlight trigger)
    5. **Destination Weather Summary (Open-Meteo)** (separate section)
    6. **Women's Safety Intelligence** (`Live` / `Cached` / `Partial` / `Unavailable` badges, facility counts, lighting tags, OpenStreetMap non-verification disclaimer, and community reports)
    7. Expandable Technical Diagnostics
- [test_map_and_geo.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_map_and_geo.py):
  - Replaced `test_map_focus_modes_route_polyline_and_itinerary_markers` with `test_map_layers_highlight_and_no_focus_radios`.
  - Added `test_geo_places_endpoint_and_ui_removes_focus_controls` verifying `GET /api/geo/places`, `AppTest` rendering of Explore Nearby Places / Weather Summary / Women's Safety Intelligence when OSRM fails, absence of `Map Focus` / `Full Route` / `Origin Safety` / `Destination Safety` radio controls, and `📍 Show on Map` state updates.

## 2. Backup & Database Integrity

- **SQLite Backup:** `she-route/data/backups/sheroute_backup_20261128_132201.db` (`PRAGMA integrity_check`: `ok`)
- **Archive Backup:** `she-route/data/backups/project_backup_20261128_132201.zip` (`199.37 KB`)
- **Post-Edit Live Database Verification (`PRAGMA integrity_check`):** `ok`
  - Preserved records verified: `users: 2`, `trips: 3`, `itineraries: 3`, `itinerary_activities: 80`, `community_reports: 3`, `trip_budgets: 6`, `planned_expenses: 23`, `trip_plans: 3`, `trip_versions: 3`, `geo_cache: 31`, `profiles: 2`, `saved_locations: 1`, `notifications: 9`

## 3. Verification Results

- **Full Unit & Smoke Suite:** `python -m unittest discover -s she-route/tests -v`
  - Result: **Ran 15 tests in 54.303s — OK** (exit code `0`)
  - Includes end-to-end workflow/isolation tests, auto-planner + What-If Simulator acceptance & `AppTest` smoke tests, safety/weather fallback tests, SQLite `geo_cache` / zero-duplicate-request `AppTest` smoke tests, layer-toggle map tests, and `GET /api/geo/places` + UI redesign `AppTest` checks.
- **Removed UI Strings Audit:** Read-only `Select-String` across `she-route/*.py` confirmed no remaining UI references to `Map Focus`, `Full Route`, `Origin Safety`, or `Destination Safety` (`map_view.py` only cleans up legacy `map_focus_mode` session key, and `tests/test_map_and_geo.py` asserts absence).

## 4. Scope & Limitations

- Automated tests execute against mocked external HTTP calls (`OSRM`, `Overpass`, `Nominatim`, `Open-Meteo`) and Streamlit `AppTest`; an interactive browser session against live external APIs was not manually launched in this environment.
