# SHE-Route — Critical Map Correction: Route Line + Safety Data Alignment Report

## 1. Root Causes Diagnosed

### Issue 1 — Recommended Route Line Behavior & Fragilities
1. **Stale OSRM Cache & Custom Endpoint Sync Gaps:** `compute_routes` in [geo_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/geo_service.py) previously cached OSRM responses for 600 seconds (`_OSM_CACHE_TTL_SECONDS`) without checking retained SQLite `geo_cache` entries (`allow_stale=True`) during transient OSRM timeouts/outages. In [map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py), active custom `(src_pt, dst_pt)` endpoints did not automatically trigger or warn when `map_route_result` was missing/out-of-sync with the current origin/destination pair, leaving origin and destination pins on the map with no route polyline.
2. **Coordinate Validation & Dedicated Layer Grouping:** `_build_map(...)` in [map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py) attached `folium.PolyLine` directly to `m` without validating `[lat, lon]` bounds/pairs (`>= 2` points) or placing it in its own dedicated `folium.FeatureGroup(name="Recommended Route", show=True)`, and `sig_raw` for `st_folium(..., key=map_key)` did not incorporate route point count or distance.

### Issue 2 — Map vs Women's Safety Intelligence Facility Mismatch
Empirical testing against live external APIs on a copy of the database (`Trip #5`: Bengaluru → Goa) exposed four concrete defects:
1. **OSM Background Tile Icons vs Structured Facility Records:** Visual POIs baked into OpenStreetMap map tiles were distinct from structured API facility records, while Explore Nearby Places searched `/api/geo/places` (`4500 m` + city-wide Nominatim fallback) and Women's Safety Intelligence queried `600–1500 m` around the rural Goa centroid (`15.30045, 74.08551`) where 0 POIs returned.
2. **False Positive Availability on Empty Fallback:** When live Overpass timed out and `_fetch_nominatim_safety_fallback` returned HTTP 200 with `0` police stations, `0` hospitals, `0` pharmacies, and `0` transit stops, `fetch_safety_intelligence` previously set `facilities_available = True` and `data_status = "partial"`, hiding the outage and displaying `"No mapped ... listings were retrieved"` as if the area genuinely lacked facilities.
3. **Origin Fallback Skipped, Overpass Cooldown Waste & Itinerary Hub Ignored:** `evaluate_routes_safety` passed `allow_nominatim_fallback=(sp["label"] == "Destination")`, skipping Bengaluru Origin fallback completely; `_post_overpass` retried cooled-down Overpass endpoints across subsequent samples (`4–5s` wasted); `_fetch_nominatim_safety_fallback` lacked `"clinic"` and `"bus station"` queries; and geocoded itinerary stop hubs (e.g., Curchorem at `15.26138, 74.10850`) were never sampled by `corridor-safety`.
4. **Lighting Coupled to Facility Fallback:** Lighting queries were skipped whenever Overpass facilities failed without checking retained `ovp_lit` SQLite cache.

## 2. Changes Implemented

- [geo_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/geo_service.py):
  - Added `_ENDPOINT_COOLDOWN_REASON` and fast cooldown failure in `_post_overpass` when all endpoints are cooled down.
  - Updated `compute_routes` to validate `coords` (`>= 2` valid `[lat, lon]` pairs) and fall back to retained OSRM cache (`allow_stale=True`, marked `route_is_cached=True`) when live OSRM fails, without ever fabricating straight-line geometry.
  - Updated `_fetch_nominatim_safety_fallback` to query `"police station"`, `"hospital"`, `"pharmacy"`, `"bus station"` (plus `"clinic"` and `"railway station"` fallback passes when empty and within budget), deduplicate via `_dedupe_pois`, and separate `facilities_found` vs `zero_results`.
  - Updated `_dedupe_pois` with `_canonical_poi_group` (`Hospital`/`Clinic` → `medical`, etc.) and `150 m` same-name proximity deduplication.
  - Updated `fetch_safety_intelligence` and `_fetch_overpass_lighting` to run lighting independently (including retained stale `ovp_lit` cache) and track explicit `facility_lookup_status` (`live_found`, `live_zero_results`, `fallback_found`, `fallback_zero_results`, `cached`, `unavailable`).
  - Updated `_select_sample_points`, `_assemble_route_payload`, and `evaluate_routes_safety` to support optional `extra_points` (`Itinerary Hub` ≥ `1.5 km` from origin/destination), enable bounded `allow_nominatim_fallback=True` across samples, and expose per-sample lookup metadata and radius.
- [api.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/backend/api.py):
  - Updated `geo_corridor_safety` (`POST /api/geo/corridor-safety`) to forward optional `extra_points` to `geo_service.evaluate_routes_safety`.
  - Updated `geo_places` (`GET /api/geo/places`) to fall back cleanly to query `(lat, lon)` for weather if `venues["center"]` coordinates are absent.
- [map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py):
  - Added `_sanitize_coords` and updated `_build_map` to render the continuous `#2F6FDE` `Recommended Route` polyline inside `folium.FeatureGroup(name="Recommended Route", show=True)` whenever `>= 2` valid `[lat, lon]` points exist (never substituting straight lines).
  - Added `_build_extra_sample_points` to pass the geocoded itinerary centroid to `/api/geo/corridor-safety`, preserved stage-1 road geometry if safety fails/omits `coords`, tracked `map_route_sig` / `map_places_sig`, and added explicit route-unavailable warnings + base-tile vs marker disclaimer.
  - Aligned Explore Nearby Places (`Destination Area` merges `destination_safety` and `itinerary_hub_safety` deduplicated) and Women's Safety Intelligence to display search radius (`radius_m`), retrieval timestamp (`retrieved_at UTC`), explicit lookup status (`live_zero_results` vs `fallback_zero_results` vs `cached` vs `unavailable`), independent lighting states, verified vs pending community reports, and OSM disclaimers without altering the 7-section page layout.
- [test_map_and_geo.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_map_and_geo.py):
  - Added `test_route_polyline_coords_layers_missing_and_safety_outage` and `test_safety_lookup_status_categorisation_dedupe_and_cache` covering all 10 regression requirements.

## 3. Database Backup & Integrity

- **Verified SQLite Online Backup:** `she-route/data/backups/sheroute_backup_20261128_135844.db` (`PRAGMA integrity_check`: `ok`)
- **Post-Edit Live Database Verification (`PRAGMA integrity_check`):** `ok`
  - All existing records preserved: `users: 2`, `trips: 3`, `itineraries: 3`, `itinerary_activities: 80`, `community_reports: 3`, `trip_budgets: 6`, `planned_expenses: 23`, `trip_plans: 3`, `trip_versions: 3`, `geo_cache: 31`, `profiles: 2`, `saved_locations: 1`, `notifications: 9`, `user_sessions: 13`.

## 4. Verification Results

### Automated Unit & UI Smoke Suite
- **Command:** `python -m unittest discover -s she-route/tests -v`
- **Result:** **Ran 17 tests in 55.934s — OK** (exit code `0`)
  - Verified `[lon, lat]` → `[lat, lon]` conversion, `L.polyline(` & `#2F6FDE` rendering with all 8 layers OFF and all 8 ON, route preservation during Overpass/Nominatim failure, `< 2` coordinate missing-geometry safety (no fake straight line), `live_zero_results` vs `fallback_zero_results` distinction, `hospital`/`clinic`/`police`/`pharmacy`/`bus_stop`/`railway=station` categorisation + `150 m` deduplication, retained facility + lighting caching, `/api/geo/places`, and Streamlit `AppTest` smoke runs.

### Live External API Verification (Temporary DB Copy)
- **Diagnostic (`diag_map.py` with `AppTest` against live OSRM, Overpass & Nominatim on `Trip #5: bengaluru,karnataka -> goa`):**
  - **Before Fix:** `ROUTE_RES: True (39 coords)`, `SAFETY_CTX: partial`, Overpass timed out across mirrors, `police=0, hospitals=0, pharmacies=0, transit=0` (Origin skipped, Goa rural centroid returned 0 yet falsely flagged `facilities_available=True`).
  - **After Fix:** `EXCS: []`, `ROUTE_RES: True (39 coords)`, `CAPTURED_MAPS: [('osm_map_7b3414870896bbe5', True, True)]` (`L.polyline` present, `Recommended Route` present), `SAFETY_CTX: partial / fallback_found`, `radius_m=1000`, aggregated deduplicated counts **`police=5, hospitals=7, pharmacies=10, transit=5`**:
    - `Origin` (Bengaluru `12.97679, 77.59008`): `police=4, hospitals=5, pharmacies=5, transit=4` (`fallback_found`)
    - `Itinerary Hub` (Curchorem `15.26138, 74.1085`): `police=1, hospitals=2, pharmacies=5, transit=1` (`fallback_found`)
    - `Destination` (Goa state centroid `15.30045, 74.08551`): `0, 0, 0, 0` (`facilities_available=False`, `lookup_status=fallback_zero_results`)

## 5. Remaining Limitations
- Public Overpass mirrors (`overpass-api.de`, `overpass.kumi.systems`, `lz4.overpass-api.de`) intermittently timed out or returned HTTP 502 during live diagnostic runs; in those cases, facility data comes from rate-limited Nominatim category fallback (or retained SQLite `geo_cache`), while OSM `lit` street-lighting tags remain `unavailable` unless previously cached.
- Live visual inspection inside an interactive desktop Chrome window was not performed because Chrome DevTools remote debugging was not enabled (`DevToolsActivePort` absent); DOM/Leaflet script output and UI state were verified via automated Streamlit `AppTest` and `streamlit_folium` script generation checks.
