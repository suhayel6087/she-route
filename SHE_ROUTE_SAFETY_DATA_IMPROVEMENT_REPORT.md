# SHE-ROUTE — Safety Data Availability & Weather Intelligence Improvement Report

## 1. Original Problems & Root Causes
During live testing after implementing the automatic trip planner, trips displayed:
> `"Live Overpass facility query unavailable ... Request timeout ... local SQLite verified reports: 0."`

Inspection of `core/geo_service.py`, `core/discovery_service.py`, `core/report_service.py`, `components/map_view.py`, `components/trips.py`, `components/simulator.py`, and the live SQLite database (`she-route/data/sheroute.db`) identified four root causes:
1. **No Safety Facility Fallback:** While venue discovery (`discover_destination_venues`) fell back to Nominatim when Overpass timed out, `fetch_safety_intelligence` depended solely on public Overpass API endpoints (`overpass-api.de`, `overpass.kumi.systems`, `lz4.overpass-api.de`) for police stations, hospitals, clinics, pharmacies, and public transit.
2. **Short Cache Deletion in `geo_cache`:** `_cache_get` expired Overpass facility entries after `600s` (10 minutes) and immediately deleted them (`DELETE FROM geo_cache WHERE cache_key = ?`), preventing reuse of previously retrieved safety datasets as explicitly marked cached fallbacks during later Overpass outages.
3. **Coupled Safety & Community Messaging + Missing Disclaimer:** `fetch_destination_safety_summary` merged Overpass failure with `local SQLite verified reports: 0`, omitted pending moderation counts (all 3 existing SQLite community reports are `'Pending review'`), and lacked an explicit notice that `0 verified reports` does not prove safety. `components/map_view.py` also blocked POI tables whenever `overpass_available` was `False`.
4. **Coupled Weather/Safety UI & Coarse Weather Guidance:** Weather and Women's Safety shared one combined tab (`🛡️ Safety & Weather`), and Open-Meteo `rain_alert` lacked explainable affected time windows, alternative time suggestions, daytime high-temperature checks (using actual Open-Meteo `temperature_2m_max`), or a structured per-day `weather_adjustments` log.

---

## 2. Backup & Database Integrity Verification
- **Pre-Edit SQLite Online Backup:** Created at `she-route/data/backups/sheroute_backup_20261128_125103.db` (`PRAGMA integrity_check: ok`).
- **Pre-Edit Source Archive:** Created at `she-route/data/backups/project_backup_20261128_125103.zip` (`187.87 KB`).
- **Post-Implementation Production DB Check:** Read-only inspection of `she-route/data/sheroute.db` confirmed `PRAGMA integrity_check: ok` with all existing user accounts, trips, budgets, community reports, `geo_cache`, `trip_plans`, and `trip_versions` preserved intact.

---

## 3. Files Modified & Exact Changes

1. **[core/geo_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/geo_service.py)**
   - Added `_cache_get_with_meta(...)` supporting retained stale SQLite `geo_cache` snapshots up to `_RETAINED_CACHE_MAX_AGE_SECONDS = 7 * 24 * 3600` seconds (7 days), returning `is_stale`, `created_at`, and `age_seconds`. Expired negative in-memory errors never mask valid positive retained snapshots when `allow_stale=True`.
   - Added bounded sequential, policy-rate-limited Nominatim category fallback (`_nominatim_safety_search`, `_fetch_nominatim_safety_fallback`) searching `police station`, `hospital`, `pharmacy`, and `railway station` within a geographic `viewbox` around `(lat, lon)`, stopping fast if offline and persisting non-empty hits in `geo_cache`.
   - Added `_lookup_retained_safety_cache(...)` to serve previously retrieved Overpass or Nominatim snapshots when both live services fail, clearly marked `is_cached=True`, `data_status="cached"`, and tagged with `retrieved_at`.
   - Updated `fetch_safety_intelligence(...)`, `_assemble_route_payload(...)`, and `evaluate_routes_safety(...)` to expose explicit `data_status` (`"live"`, `"cached"`, `"partial"`, `"unavailable"`), `facilities_available`, `facility_source`, `retrieved_at`, `fallback_note`, and explicit non-safety community report disclaimers while keeping `overpass_available` strictly accurate.

2. **[core/discovery_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/discovery_service.py)**
   - Enhanced `fetch_weather_forecast(...)` to request optional `hourly=temperature_2m,precipitation_probability,weathercode` alongside `daily` inside the same single Open-Meteo request (strictly within its 15-day horizon; never inventing forecasts beyond horizon or fake heat-index/UV metrics).
   - Added `_assess_day_weather(...)` to produce explainable `affected_window`, `suggested_window`, `reason`, `indoor_recommendation`, `rain_alert`, `heat_alert` (strictly `temperature_2m_max >= 36.0°C`), and `adverse_weather` flags, plus retained weather cache fallback when offline.
   - Updated `fetch_destination_safety_summary(...)` to return separated provenance fields (`status_label`, `data_status`, `is_cached`, `facility_source`, `retrieved_at`, `police_stations`, `hospitals`, `pharmacies`, `public_transport`, `verified_reports_note`, `pending_reports_note`, `facility_disclaimer`).

3. **[core/auto_planner_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/auto_planner_service.py)** & **[core/simulator_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/simulator_service.py)**
   - Updated `build_day_wise_schedule(...)` to populate structured `weather_adjustments` (`day_number`, `date`, `affected_window`, `suggested_window`, `reason`, `adjustment`) and enrich itinerary activity notes cleanly.
   - Propagated `weather_adjustments` through initial trip plans and recalculated What-If simulation payloads.

4. **UI Separation & Provenance Clarity**
   - **[components/map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py):** Updated `_data_status_badge` (`Live Data Available`, `Cached Data`, `Partial Information`, `Service Unavailable`); surfaced live vs fallback vs cached-with-timestamp banners; rendered POI tables cleanly for Nominatim fallback and cached facilities; separated Verified vs Pending Moderation counts in the Community Reports tab with the zero-report non-safety warning.
   - **[components/trips.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/trips.py):** Split the combined tab into separate **🛡️ Women's Safety Intelligence** and **🌦️ Weather & Schedule Impact** tabs displaying status indicators, facility counts, moderation distinctions, daily forecast windows, indoor guidance, and `weather_adjustments`.
   - **[components/simulator.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/simulator.py):** Separated **Recalculated Women's Safety Intelligence** and **Weather Forecast & Schedule Impact** panels.

5. **[tests/test_safety_and_weather.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_safety_and_weather.py)**
   - Added isolated test suite explicitly covering Scenarios A through H.

---

## 4. Cache & Fallback Behaviour
1. **Tier 1 (Live Overpass):** Checked first in `fetch_safety_intelligence`; on success, stored in memory (`600s` TTL) and SQLite `geo_cache` (`retrieved_at` UTC embedded).
2. **Tier 2 (Sequential Nominatim Fallback):** Triggered only if live Overpass fails; runs rate-limited bounded `viewbox` queries (`1.05s` spacing, stopping on first network error) and persists valid hits in `geo_cache` (`3600s` fresh TTL). Marked `data_status="partial"`, `facility_source="OpenStreetMap Nominatim (Fallback)"`.
3. **Tier 3 (Retained Stale SQLite Cache):** If both live Overpass and Nominatim fail, queries `geo_cache` up to 7 days old (`allow_stale=True`, ignoring negative RAM entries). Marked `data_status="cached"`, `is_cached=True`, displaying the exact `retrieved_at` timestamp and advising local verification.
4. **Tier 4 (Unavailable + Local Moderation Status):** Returns empty facility lists cleanly (`facilities_available=False`) alongside accurate SQLite `Verified` and `Pending review` counts. Neither trip planning, itinerary generation, map rendering, budget calculation, nor What-If simulation is blocked.

---

## 5. Automated Test Suite Results (Isolated Temp DBs, Mocked External HTTP)
Executed `python -m unittest discover -s she-route/tests -v` after final edit:
- **Result:** **`Ran 14 tests in 65.459s — OK` (14 passed, 0 failed, 0 skipped)**
  - `test_scenarios_a_b_c_d_e_safety_fallback_and_cache`: Verified Scenario A (Live Overpass), Scenario B (Overpass `504` -> Nominatim fallback), Scenario C (expired cache retained & served as `cached` with timestamp when both services fail), Scenario D (all offline + no cache -> `unavailable`), and Scenario E (`0` verified + `1` pending moderation + zero-report disclaimer).
  - `test_scenarios_f_g_h_weather_and_resilient_planning`: Verified Scenario F (Open-Meteo hourly + daily rain `80%` / indoor Museum shift + `38.5°C` heat warning + 15-day horizon guard), Scenario G (weather offline non-blocking), and Scenario H (map/auto-planner/What-If resilience).
  - Existing `test_auto_planner_and_simulator.py`, `test_end_to_end.py`, and `test_map_and_geo.py` (including Streamlit `AppTest` smoke runs across `Trip Planner`, `Itinerary Planner`, `What-If Simulator`, and `Map & Safety Intelligence`) all passed.

---

## 6. Live API Verification Results (Unmocked Network, Isolated Temp DB)
Executed `live_safety_weather_probe.py` against destination coordinates `(15.3004543, 74.0855134)` (Goa) and origin `(12.9587464, 77.5573456)` (Bengaluru):
- **Safety Intelligence (`fetch_destination_safety_summary`):**
  - Public Overpass servers timed out; controlled fallback transitioned cleanly to Nominatim in `17.948s` (`data_status: "partial"`, `status_label: "Partial information available"`, `facilities_available: true`, `facility_source: "OpenStreetMap Nominatim (Fallback)"`, `retrieved_at: "2026-11-28T07:29:42+00:00"`).
  - Community framing verified: `verified_reports_note: "0 verified community reports available within 1500 m — absence of verified reports does NOT indicate the area is safe or incident-free."`
  - Unverified queue separated: `pending_reports_note: "0 pending-review community reports awaiting moderation in this radius."`
- **Live Open-Meteo Weather (`fetch_weather_forecast`):**
  - Responded in `1.224s` (`weather_available: true`, `weather_status: "live"`), returning real daily + hourly forecasts (e.g. `2026-11-30`: `22.1–34.7°C`, `0%` precip, WMO code `3`, `"Favorable weather"`).

---

## 7. Known Limitations
1. **Nominatim Category Coverage in Sparse Rural Centroids:** When Overpass is unreachable, Nominatim keyword `viewbox` search is less exhaustive than Overpass `around:` queries in rural/broad state centroids (such as Goa's administrative centroid `15.3004, 74.0855`, where `0` facilities matched within `1500 m`), whereas city coordinates (e.g., Bengaluru, Mysuru, Jaipur) match mapped POIs reliably.
2. **Street Lighting Tags During Overpass Outages:** `lit` road tags are only queryable via Overpass; when Overpass is down, street lighting correctly reports `"Unavailable"` (`not assumed lit or dark`).
3. **15-Day Weather Window:** Trips scheduled more than 15 days out accurately show `"Unavailable"` rather than inventing seasonal weather assumptions.

---

## 8. Manual UI Verification Steps (For Local Browser Testing)
*(Automated Streamlit `AppTest` UI smoke verification passed; interactive browser rendering was not launched automatically in this step.)*
To inspect manually in a browser:
1. Run `cd c:\Users\Suhayel\Desktop\she-route\she-route && python -m streamlit run app.py`.
2. Open **🧳 Trip Planner** → select your saved trip (`goa trip` or `mumbai_trip`) or auto-plan a near-term trip (within next 15 days, e.g., Bengaluru → Mysuru).
3. Inspect the two separate tabs: **🛡️ Women's Safety Intelligence** and **🌦️ Weather & Schedule Impact**, verifying clear status indicators (`Live`, `Cached`, `Partial`, `Unavailable`) and separate Verified vs Pending community counts.
4. Open **🗺️ Map & Safety Intelligence** → inspect the data status badge, provenance lines, facility tables, and Community Reports tab.
5. Open **🔮 What-If Simulator** → run a scenario changing destination or toggling weather disruption to verify separate Safety and Weather recalculation sections.
