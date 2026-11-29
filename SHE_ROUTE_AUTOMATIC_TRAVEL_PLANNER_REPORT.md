# SHE-ROUTE — Automatic Trip Planner & Dynamic What-If Simulator Report

## 1. Executive Summary
SHE-Route (`she-route/`) has been upgraded into a budget-aware automatic travel planning and dynamic trip-replanning platform built directly on the existing **Starlette + SQLite + Streamlit** application. Every existing module (Authentication, Dashboard, Trip Planner, Budget Planner, Expense Tracker, Itinerary Planner, Map & Safety Intelligence, Community Reports, Profile, and existing What-If Simulator behavior) is preserved without rebuilding the application or resetting the SQLite database.

The central workflow now works end-to-end:
1. A user enters starting point, destination, dates (or trip duration), total budget, travellers, and flexible preferences (transport priority, accommodation tier, food/dietary choice, interests).
2. SHE-Route discovers genuine OpenStreetMap accommodations, restaurants, and attractions (via Overpass with automatic Nominatim category fallback), computes real road distances/durations via OSRM, retrieves short-horizon daily weather via Open-Meteo, retrieves safety intelligence (OSM police/hospitals/pharmacies/transit + lighting + SQLite community reports), allocates a complete category budget, optimises over-budget selections transparently, and saves a multi-day geographically clustered itinerary.
3. From **Dashboard**, **Trip Planner**, **Budget Planner**, **Itinerary Planner**, **Transport cards**, or **Hotel cards**, the user can open the integrated **Dynamic What-If Simulator**, simulate changes across transport, accommodation, dates/duration, travellers, destination, attractions, dining, unexpected emergency expenses, and weather, compare **Original vs Modified vs Optimised Alternative**, save scenarios without touching the live trip, apply changes atomically inside a single database transaction, and undo/restore any prior trip version.

---

## 2. Architecture Findings & Pre-Edit Audit
- **Existing Relational Schema (`she-route/core/database.py`):** Contained `trips`, `trip_budgets` (with `planned_expenses` and `actual_expenses`), `itineraries` + `itinerary_activities`, `community_reports`, `notifications`, `saved_locations`, and `geo_cache`.
- **Legacy Simulator Limitation (`she-route/core/simulator_service.py`):** Previously operated as a stateless preview-only calculator adjusting flat cost deltas without saving scenarios, maintaining trip version checkpoints, recalculating dependent multi-day schedules/nights/travellers/rooms, optimizing budgets, or applying updates back to linked relational tables.
- **API Configuration & Keys (`she-route/core/config.py`, `she-route/.env.example`):**
  - OpenStreetMap **Nominatim**, **OSRM**, **Overpass**, and **Open-Meteo** operate without API keys.
  - Live airline fare offers via **Amadeus Flight Offers API** require optional user-supplied `SHE_ROUTE_AMADEUS_CLIENT_ID` and `SHE_ROUTE_AMADEUS_CLIENT_SECRET` environment variables (never hardcoded). When unconfigured or unreachable, SHE-Route explicitly marks fares as `"estimated_benchmark"` and provides direct external booking/search links rather than fabricating live ticket inventory.

---

## 3. Backups & Non-Destructive Database Changes
- **Pre-Edit Backups Created (`2026-11-28 12:14:06`):**
  - SQLite online backup: `she-route/data/backups/sheroute_backup_20261128_121406.db` (`PRAGMA integrity_check: ok`).
  - Source archive: `she-route/data/backups/project_backup_20261128_121406.zip` (`106.53 KB`).
- **Non-Destructive Schema Additions (`she-route/core/database.py`):**
  1. `trip_plans` — 1-to-1 per `trip_id`, storing `preferences_json`, `plan_json` (transport options, hotels, restaurants, attractions, budget allocation, optimisation log, safety & weather snapshots), and `version_number`.
  2. `trip_versions` — immutable chronological version snapshots (`trip`, `budget`, `planned_expenses`, `itinerary`, `itinerary_activities`, `trip_plan`) created before every auto-plan update or applied simulation to enable one-click rollback without altering `actual_expenses`.
  3. `trip_scenarios` — isolated What-If simulations (`status IN ('draft','saved','applied','discarded','optimised')`, `inputs_json`, `result_json`) strictly scoped by `(trip_id, user_id)`.
- **Data Integrity Check After Completion:** `PRAGMA integrity_check: ok` on live `she-route/data/sheroute.db`; existing user accounts, trips, budgets, community reports, and actual expenses remain intact.

---

## 4. Files Inspected, Created, and Modified

### New Backend Modules & Test Suite
- `she-route/core/discovery_service.py` — Multi-modal transport evaluator (Flight, Train, Intercity Bus, Cab, Rental Vehicle, Local Public Transport, Walking Connection), Overpass + Nominatim venue discovery (hotels, restaurants, attractions), keyless Open-Meteo 15-day forecast client, and women's safety summary wrapper.
- `she-route/core/auto_planner_service.py` — Geographic nearest-neighbor day-wise scheduler (`build_day_wise_schedule`), full 8-part budget allocator (`compute_plan_budget_breakdown`), iterative budget optimiser (`optimize_plan_within_budget`), single-day regeneration (`regenerate_itinerary_day`), and atomic versioned persistence (`apply_plan_to_trip_tx`).
- `she-route/tests/test_auto_planner_and_simulator.py` — Isolated integration tests covering all Part F acceptance criteria + Streamlit `AppTest` smoke suite.

### Modified Existing Modules
- `she-route/core/config.py` & `she-route/.env.example` — Added `OPEN_METEO_URL`, `AMADEUS_BASE_URL`, `AMADEUS_CLIENT_ID`, and `AMADEUS_CLIENT_SECRET` config hooks.
- `she-route/core/constants.py` — Added `TRANSPORT_PREFERENCES`, `ACCOMMODATION_TIERS`, `FOOD_PREFERENCES`, and `INTEREST_CATEGORIES`.
- `she-route/core/database.py` — Added `trip_plans`, `trip_versions`, `trip_scenarios` tables and indexes.
- `she-route/core/simulator_service.py` — Extended to support dynamic multi-variable replanning, scenario comparison (`Original | Modified | Optimised Alternative`), budget optimization, scenario persistence (`save_scenario`), atomic scenario application (`apply_scenario_to_trip`), and rollback (`restore_trip_version`), while preserving full backward compatibility with legacy `POST /api/simulator/run`.
- `she-route/backend/api.py` — Added `/api/trips/auto-plan`, `/api/trips/{trip_id}/plan`, `/api/trips/{trip_id}/plan/regenerate-day`, `/api/trips/{trip_id}/scenarios`, `/api/scenarios/{scenario_id}`, `/api/trips/{trip_id}/versions`, `/api/trips/{trip_id}/versions/{version_id}/restore`, `/api/simulator/optimize`, and `/api/simulator/apply`.
- `she-route/components/trips.py` — Added Automatic AI Trip Planner expander + integrated Transport, Stays, Dining & Sights, Budget Allocation, and Safety & Weather detail tabs with direct `Simulate` triggers on individual transport and hotel cards.
- `she-route/components/simulator.py` — Rebuilt UI around saved-trip context, categorized What-If controls, comparison table, optimization preview, post-simulation action bar (`Apply Changes`, `Keep Original`, `Optimise`, `Save Scenario`, `Regenerate Itinerary`), Saved Scenarios tab, and Version History / Undo tab.
- `she-route/components/itinerary.py` — Added Auto-Generate button, What-If Simulator deep-link, Safety Map link, and per-day `Regenerate Day N` controls.
- `she-route/components/budget_planner.py` & `she-route/components/dashboard.py` — Added direct deep-links into the trip's What-If Simulator and Auto-Plan view.

---

## 5. External Integrations & Transparent Limitations
| Service | Auth / Key | Usage in SHE-Route | Honest Limitation & Fallback |
|---|---|---|---|
| **Nominatim (OSM)** | None (User-Agent + 1.05s gap) | Origin/destination/attraction geocoding + fallback venue search | Rate-limited; falls back to explicit missing-coords warnings if offline |
| **OSRM** | None | Live road driving distance & route geometry | Falls back to Haversine road factor (`×1.24`) if offline |
| **Overpass API (OSM)** | None | Hotels, restaurants, attractions, police, hospitals, pharmacies, transit, road `lit` tags | Public servers frequently return 502/timeout under load; falls back to Nominatim category search for venues and surfaces explicit unavailable notice for lighting/facilities |
| **Open-Meteo** | None | Daily precipitation probability & temperature forecast | Forecast covers next 15 days only; beyond 15 days reports date horizon limit transparently |
| **Amadeus API (Optional)** | `SHE_ROUTE_AMADEUS_CLIENT_ID` & `SECRET` | Live commercial flight fare offers when configured | Disabled cleanly by default; displays transparent distance-based benchmarks (`pricing_type="estimated_benchmark"`) and booking links |

No live prices, seat availability, hotel vacancy, weather forecasts, verified community reports, or safety facilities are ever fabricated when an API is offline or unconfigured.

---

## 6. Verification Results

### A. Automated Unit & Integration Test Suite (Mocked External HTTP, Isolated Temp SQLite DBs)
Command: `python -m unittest discover -s she-route/tests -v`
- **Result:** **`Ran 12 tests in 56.760s — OK` (12 passed, 0 failed, 0 skipped)**
  - `test_auto_planner_and_simulator.py`: Verified all 16 Part F scenarios (within-budget generation, over-budget optimization log, hotel swap, transport switch, trip extension, extra traveller scaling, attraction add/cancel, emergency expense, over-budget scenario optimization, non-mutating scenario save, atomic apply preserving actual expenses, single-day regeneration + v1 version restore, cross-user isolation `404`, and complete external API outage resilience) plus Streamlit `AppTest` smoke runs across `Trip Planner`, `Itinerary Planner`, and `What-If Simulator`.
  - `test_end_to_end.py`: Verified existing auth, trips, budgets, actual expenses, itinerary reorder, geo search/routing, community moderation, notifications, legacy What-If simulator, and server persistence.
  - `test_map_and_geo.py`: Verified geocoding, Overpass fallback, focus modes, SQLite `geo_cache`, and zero duplicate requests across page navigation.

### B. Live External API Verification (Unmocked Network, Isolated Temp SQLite DB)
Executed `live_auto_planner_probe.py` (`Bengaluru` → `Mysuru`, 3 days, ₹15,000 INR budget):
- **Total Auto-Plan Time:** `26.369s`
- **Nominatim Geocoding:** Origin `[12.9767936, 77.590082]`, Destination `[12.3041464, 76.6529521]`
- **OSRM Routing:** `140.59 km` via `OSRM Live Driving Geometry`; selected `Train` among `4` transport modes
- **OSM Venue Discovery (`OpenStreetMap Nominatim (Overpass fallback)`):** `5` verified OSM hotels (including `"Hotel Kaveri Mysuru"`), `5` restaurants, `6` attractions
- **Open-Meteo Live Weather:** `weather_available: true` (`3` forecast days retrieved)
- **Live Safety Check:** `Overpass API` endpoint timed out (`lz4.overpass-api.de: Request timeout (5.8s)`); transparently reported unavailability + `0` local verified reports instead of fabricating safety figures
- **Live Schedule & Replanning Verification:** Allocated `₹10,824.43` budget with `17` activities across `3` days; simulated extension to `4` days → applied (`4` days) → restored v1 (`3` days).

---

## 7. Remaining Work & Setup Instructions
1. **Live Server Launch:** Run `cd she-route && python -m streamlit run app.py` (uses `python` on PATH; automatically bootstraps Starlette REST API on port `8000`).
2. **Optional Live Flight Pricing:** Copy `.env.example` to `.env` and populate `SHE_ROUTE_AMADEUS_CLIENT_ID` / `SHE_ROUTE_AMADEUS_CLIENT_SECRET` if live flight offers are desired.
3. **Future Optional Enhancements (Out of Current Scope):** Paid live hotel inventory / rail PNR APIs (e.g., Booking.com Affiliate or IRCTC partner APIs) when commercial API keys are procured.
