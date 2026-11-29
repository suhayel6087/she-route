# SHE-Route — Complete Project Audit & Architecture Assessment

**Audit Date:** 2026-11-27  
**Workspace Root:** `c:\Users\Suhayel\Desktop\she-route`  
**Audit Type:** Inspection-Only (no source files or database records modified)

---

## 1. Project Overview

**SHE-Route** is an AI-powered, safety-aware tourism, budgeting, itinerary, and navigation platform designed for women travelers. It combines personal trip/budget/itinerary management with OpenStreetMap-based geocoding, driving route comparison, public safety facility retrieval (police stations, hospitals, clinics, pharmacies, transit stops, street-lighting tags), moderated community safety reporting, and deterministic what-if scenario analysis.

The project runs as a decoupled two-tier local web application: a **Streamlit** multi-page UI communicating over HTTP+JSON with a **Starlette + Uvicorn** REST API backed by a relational **SQLite** database (`she-route/data/sheroute.db`).

---

## 2. Technology Stack

| Layer | Technologies & Libraries | Notes |
|---|---|---|
| **Language** | Python 3.12 (`3.12.6` verified) | Unified frontend/backend codebase |
| **Frontend UI** | `streamlit >= 1.50`, `folium >= 0.17`, `streamlit-folium >= 0.25`, `altair >= 5.0`, `pandas >= 2.0`, `numpy >= 1.26` | Interactive multi-page app, Leaflet maps, Altair charts |
| **Backend REST API** | `starlette >= 0.37`, `uvicorn >= 0.29`, `requests >= 2.31` | 35-route ASGI API + `run_in_threadpool` offloading |
| **Database** | `sqlite3` (stdlib) with `PRAGMA foreign_keys = ON` | Persistent relational file `she-route/data/sheroute.db` |
| **Security & Auth** | `hashlib.pbkdf2_hmac` (SHA-256, 200k iterations, 16-byte salt), `hmac.compare_digest`, `itsdangerous.URLSafeTimedSerializer` | Server-verified tokens in `user_sessions` |
| **External Geo APIs** | OpenStreetMap **Nominatim**, **OSRM** (`router.project-osrm.org`), **Overpass API** (`overpass-api.de`, `overpass.kumi.systems`, `lz4.overpass-api.de`) | Real-time geocoding, routing, and POI/lighting lookup |
| **Testing** | `unittest`, `unittest.mock`, `streamlit.testing.v1.AppTest` | `tests/test_end_to_end.py`, `tests/test_map_and_geo.py` (temporary DBs) |
| **Configuration** | `core/config.py`, `she-route/.env.example`, `.streamlit/config.toml` | Env-var overrides; auto-generated `data/.secret_key` |

---

## 3. Complete Project Structure

```text
c:\Users\Suhayel\Desktop\she-route\
├── app.py                              # Root Streamlit launcher delegating to she-route/app.py
├── run.bat                             # Windows launcher (`python -m streamlit run app.py`)
├── SHE_ROUTE_PROJECT_AUDIT.md          # This audit report
├── SHE_ROUTE_SOURCE_CODE.zip           # Sanitized source export (generated in prior export task)
├── .streamlit\config.toml              # Theme & headless server settings
└── she-route\
    ├── .env.example                    # Environment configuration template
    ├── .streamlit\config.toml          # App-level Streamlit theme & browser config
    ├── .vscode\settings.json           # VS Code env file integration
    ├── README.md                       # Setup, execution, and test documentation
    ├── requirements.txt                # Declared Python package dependencies
    ├── app.py                          # Main Streamlit shell, sidebar, SOS expander, auth gate, router
    ├── backend\
    │   ├── __init__.py
    │   └── api.py                      # Starlette ASGI application (35 endpoints)
    ├── components\
    │   ├── __init__.py
    │   ├── budget_planner.py           # Steps A–K budget planner, actual expense tracker, Altair charts
    │   ├── community.py                # Safety report form, feed/map, my reports, moderator console
    │   ├── dashboard.py                # Live DB-backed dashboard (KPIs, quick search, quick actions)
    │   ├── geo_widget.py               # Reusable Nominatim search & save location widget
    │   ├── itinerary.py                # Day 1..N itinerary builder, editor, reorder controls
    │   ├── login.py                    # Sign-in and registration portal
    │   ├── map_view.py                 # Saved trip selector, map focus modes, OSRM/Overpass safety view
    │   ├── profile.py                  # Notifications feed, user profile editor, password change
    │   ├── simulator.py                # Deterministic What-If scenario UI
    │   ├── styles.py                   # Shared CSS, header, badges, legend helpers
    │   └── trips.py                    # Trip CRUD, upcoming/completed tabs, detail links
    ├── core\
    │   ├── __init__.py
    │   ├── auth_service.py             # Registration, login, token auth, profile & password updates
    │   ├── budget_service.py           # Budget CRUD, exact math, threshold alerts, expense CRUD
    │   ├── config.py                   # Env loader, DB path, secret key, timeouts, OSM endpoints
    │   ├── constants.py                # Reference enums (currencies, categories, helplines, statuses)
    │   ├── database.py                 # SQLite schema DDL & connection context manager
    │   ├── geo_service.py              # Nominatim, OSRM, Overpass, multi-point safety evaluation
    │   ├── itinerary_service.py        # Day-wise itinerary & activity CRUD + reordering
    │   ├── notification_service.py     # Event-driven notification creation & upcoming-trip sync
    │   ├── report_service.py           # Community report creation, PII masking, moderation
    │   ├── simulator_service.py        # Deterministic scenario calculation engine
    │   └── trip_service.py             # Trip CRUD, geocode backfill, saved locations, dashboard stats
    ├── data\
    │   ├── .gitkeep
    │   ├── .secret_key                 # Auto-generated 64-char hex token signing secret
    │   ├── sheroute.db                 # Live production SQLite database
    │   └── backups\                    # Verified Phase 2 SQLite & project backups
    ├── services\
    │   ├── __init__.py
    │   └── api_client.py               # Authenticated HTTP client + local Uvicorn auto-bootstrap
    └── tests\
        ├── test_end_to_end.py          # Auth, isolation, trips, budgets, reports, simulator, persistence
        └── test_map_and_geo.py         # Auto-geocoding, Overpass 429/504/fallback, OSRM, AppTest map sync
```

---

## 4. Existing Feature Inventory

1. **Login & Registration (`components/login.py`, `core/auth_service.py`)**
   - *Does:* Email/password registration and sign-in, salted PBKDF2-SHA256 hashing, `user_sessions` persistence, logout token revocation, optional moderator role via `SHE_ROUTE_MODERATOR_KEY`.
   - *Works:* All registration, sign-in, logout, and session validation flows work and are tested.
   - *Needs improvement:* No brute-force login rate-limiting; expired `user_sessions` rows are only deleted lazily on token use; `config.MODERATOR_KEY` defaults to `"SHEROUTE-MOD-2026"` if unset in `.env`.
2. **Dashboard (`components/dashboard.py`, `core/trip_service.py`)**
   - *Does:* Displays personalized greeting, quick Nominatim destination search/save, travel counts (`total_trips`, `upcoming_trips`, `completed_trips`, `saved_itineraries`), financial totals (`total_planned_budget`, `actual_expenses`, `remaining_budget`, `budget_utilization_pct`), upcoming trips, recent itineraries, saved destinations, recent expenses, safety report counts, active alerts, and quick-navigation buttons.
   - *Works:* 100% SQLite-driven; renders zero-state cleanly for new users.
   - *Needs improvement:* `total_planned_budget` sums across all `trip_budgets` rows—if a user creates duplicate standalone budgets, the total sums all of them; quick safety overview does not auto-fetch local facilities until the user clicks into Map & Safety Intelligence.
3. **Trip Planner (`components/trips.py`, `core/trip_service.py`)**
   - *Does:* Create, view, edit, and delete trips; classifies `upcoming`/`ongoing`/`completed` from dates; auto-creates a linked `trip_budgets` row and `itineraries` shell; auto-geocodes origin/destination when coordinates are omitted; opens Trip Details with **View Route & Safety**.
   - *Partially implemented:* `update_trip()` updates the `trips` table (and re-geocodes changed names) but **does not propagate edited dates, destination, or `available_budget` to the linked `trip_budgets` row**.
4. **Budget Planner (`components/budget_planner.py`, `core/budget_service.py`)**
   - *Does:* Multi-budget management (save, reopen, edit, duplicate, delete), Step A trip metadata, Steps B–F planned expenses across 5 category groups, Step G backend calculations (subtotals, total estimated cost, cost/person, cost/day, remaining budget, utilization %), Step I Altair charts, Step J threshold alerts.
   - *Partially implemented / UX edge cases:* (a) Accommodation form calculates `num_rooms * nights * cost_per_night` when `cost_per_night > 0`, leaving `amount = 0.0` if the user leaves nightly rate at `0` (observed in live DB `planned_expenses` id #2); (b) `api_sourced` option exists in UI dropdowns without a live fare/ticket API; (c) no idempotency token prevents accidental duplicate budget creation on rapid double-clicks (observed in live DB `trip_budgets` #6 and #7).
5. **Expense Tracker (`components/budget_planner.py`, `core/budget_service.py`)**
   - *Does:* Record, edit, delete, and filter actual expenses (by category and payment method), view planned-vs-actual variance table and daily expenditure chart, trigger `budget_warning` notifications at `>= 80%` and `> 100%`.
   - *Works:* Fully functional and tested.
6. **Itinerary Planner (`components/itinerary.py`, `core/itinerary_service.py`)**
   - *Does:* Day 1..N schedule builder with activity types (`attraction`, `accommodation`, `transport`, `meal`, `other`), start/end times, location + optional Nominatim picker + auto-geocoding, transport mode, accommodation name, estimated cost, notes, edit/delete, and up/down reordering (`sort_order`).
   - *Needs improvement:* Fully manual—no automated day-wise generation, opening-hours conflict checking, or inter-stop travel-time estimation inside the itinerary editor.
7. **Map & Safety Intelligence (`components/map_view.py`, `core/geo_service.py`)**
   - *Does:* Saved trip selector (`Load Saved Trip`), non-destructive on-demand geocoding (`POST /api/trips/{id}/geocode`), Nominatim custom search, OSRM routing (`Shortest`, `Fastest`, `Safety-Aware`) with single-route detection, multi-point Overpass retrieval (facilities separate from `lit` lighting), endpoint cooldowns, `Full Route` / `Origin Safety` / `Destination Safety` focus modes, itinerary activity markers + optional stop-to-stop OSRM legs, community report overlays, and dynamic `st_folium` keys.
   - *Partially implemented / Runtime caveats:* Requires outbound internet to reach Nominatim/OSRM/Overpass; long-distance routes (`> 50 km`) only sample Origin & Destination (not mid-route highway stops); public Overpass mirrors can still rate-limit (`429`/`504`) under heavy load; OSM `lit` tagging in India is sparse.
8. **Community Safety Reports (`components/community.py`, `core/report_service.py`)**
   - *Does:* Submit reports (Nominatim or interactive map click) starting as `Pending review`, filterable public feed/map masking reporter identity, user's own report history, and moderator-only status updates (`Verified` / `Rejected`) triggering `report_status` notifications.
   - *Works:* Fully functional and tested.
9. **What-If Simulator (`components/simulator.py`, `core/simulator_service.py`)**
   - *Does:* Deterministic simulations on saved trip/budget/itinerary data across 7 dimensions (budget delta, accommodation %/flat delta, transport mode/cost delta, destination change via Nominatim+OSRM, extra days using saved daily averages, activity cancellation, primary route unavailability).
   - *Partially implemented:* Activity cancellation only deducts from planned `activity` rows when a single planned row has `amount >= cost`; destination change only estimates road distance/time via OSRM (no flight/train/hotel cost re-estimation).
10. **User Profile & Password Change (`components/profile.py`, `core/auth_service.py`)**
    - *Does:* Edit name, phone, emergency contact (SOS), home city, preferred currency, travel style, safety priority, accessibility notes, optional moderator elevation, and verified password change.
    - *Works:* Fully functional and tested.
11. **Notifications (`components/profile.py`, `core/notification_service.py`)**
    - *Does:* Real event-driven SQLite notifications (`upcoming_trip`, `budget_warning`, `report_status`, `itinerary_update`) with deduplication, unread count badge in sidebar, and mark-read / mark-all-read controls.
    - *UI-only / Missing external delivery:* Notifications are in-app only; there is no email, SMS, WhatsApp, or push delivery.
12. **Emergency SOS Expander (`she-route/app.py` lines 82–88)**
    - *UI-only / Reference links:* Displays saved personal SOS contact text and clickable `tel:` links (`112`, `1091`, `181`, `1363`). No live SOS broadcast, location-sharing endpoint, or automated dispatch exists.

---

## 5. Working, Partially Working, and Broken Modules

- **Fully Working & Tested:** Login/Registration, User Dashboard, Expense Tracker, Itinerary Planner (manual CRUD/reordering), Community Reporting & Moderation, User Profile & Password Change, Notifications (in-app), Backend REST API (`backend/api.py`).
- **Partially Working (Functional Core with Identified Gaps):**
  - **Trip Planner:** `update_trip()` does not sync changes to linked `trip_budgets`.
  - **Budget Planner:** Accommodation entry lacks a direct total-cost input when `cost_per_night` is left `0`; duplicate-submit protection is absent; `api_sourced` has no live price feed.
  - **Map & Safety Intelligence:** Phase 2 + 2.1 fixes resolved the infinite spinner and trip sync, and automated tests pass with mocked HTTP, but live Overpass/OSRM behavior depends on external public servers (unreachable inside offline environments) and long-distance routes skip intermediate highway attractions/POIs.
  - **What-If Simulator:** Activity cancellation cost deduction misses cases split across items or not pre-budgeted; destination changes do not re-price transport/stays.
- **UI-Only / Not Implemented:** Automated budget-based trip generation, route-corridor attraction discovery, Journey Guardian check-ins, live GPS route-deviation monitoring, automated trusted-contact SOS alerts, Safe Exit Planner, and Trip Readiness Report.
- **Broken Modules:** None currently crash or fail `unittest` (`7/7` tests pass in `tests/`), though **live external OSM calls** cannot be verified inside this sandbox because outbound DNS/network is disabled here.

---

## 6. Database and API Architecture

### Database Schema & Connections (`core/database.py`)
`she-route/data/sheroute.db` (`135,168 bytes`, `PRAGMA integrity_check = ok`) contains 14 domain tables plus `sqlite_sequence`:
- **Auth & Users:** `users` ← `user_sessions`, `users` ← `profiles` (1-to-1).
- **Trips, Budgets & Itineraries:**
  - `trips` (`user_id` FK) stores origin/destination names and coordinates, dates, travellers, days, available budget, currency, and preferences.
  - `trip_budgets` (`trip_id` FK nullable `ON DELETE SET NULL`, `user_id` FK) holds budget headers; `create_trip()` automatically inserts one linked `trip_budgets` row and one `itineraries` row.
  - `planned_expenses` (`budget_id` FK `ON DELETE CASCADE`) and `actual_expenses` (`budget_id` FK `ON DELETE CASCADE`, `trip_id` FK `ON DELETE SET NULL`) link to budgets/trips.
  - `itineraries` (`trip_id` UNIQUE FK `ON DELETE CASCADE`) ← `itinerary_activities` (`itinerary_id` FK `ON DELETE CASCADE`), storing `day_number`, `sort_order`, timings, `location_name`, `lat`, `lon`, transport/accommodation text, and `estimated_cost`.
- **Geo, Safety & Alerts:** `destinations` ← `saved_locations` (`user_id` FK), `community_reports` (`user_id` FK, `moderated_by` FK), `notifications` (`user_id` FK).
- **Observed Live Records (Read-Only):** `users: 1`, `profiles: 1`, `trips: 1` (Trip #3 `'goa trip'`), `trip_budgets: 4`, `planned_expenses: 2`, `actual_expenses: 0`, `itineraries: 1`, `itinerary_activities: 0`, `saved_locations: 1`, `destinations: 1`, `community_reports: 3` (`Pending review`), `notifications: 4`, `user_sessions: 8`, `expense_categories: 5`.

### REST API Architecture (`backend/api.py` & `services/api_client.py`)
35 Starlette routes behind Bearer token authentication (`_require_user`), using `run_in_threadpool` on all endpoints that perform geo/external HTTP calls:
- **Auth/Profile:** `/api/health`, `/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`, `/api/profile`, `/api/profile/change-password`
- **Dashboard/Trips/Locations:** `/api/dashboard`, `/api/trips`, `/api/trips/{trip_id}`, `/api/trips/{trip_id}/geocode`, `/api/trips/{trip_id}/itinerary`, `/api/saved-locations`, `/api/saved-locations/{loc_id}`
- **Budgets/Expenses:** `/api/budgets`, `/api/budgets/{budget_id}`, `/api/budgets/{budget_id}/duplicate`, `/api/budgets/{budget_id}/planned-expenses`, `/api/planned-expenses/{expense_id}`, `/api/budgets/{budget_id}/actual-expenses`, `/api/actual-expenses/{expense_id}`
- **Itineraries:** `/api/itineraries/{itinerary_id}`, `/api/itineraries/{itinerary_id}/activities`, `/api/itineraries/{itinerary_id}/reorder`, `/api/activities/{activity_id}`
- **Geo/Reports/Simulator/Notifications:** `/api/geo/search`, `/api/geo/safety-intelligence`, `/api/geo/route`, `/api/reports`, `/api/reports/mine`, `/api/reports/{report_id}/status`, `/api/simulator/run`, `/api/notifications`, `/api/notifications/{notif_id}/read`, `/api/notifications/read-all`

---

## 7. Data Authenticity Audit

| Information Domain | Classification | Exact Source & Behavior |
|---|---|---|
| **Dashboard Statistics** | **Calculated values from SQLite** | `get_dashboard_summary()` runs SQL `COUNT`/`SUM` over user's `trips`, `itineraries`, `trip_budgets`, `actual_expenses`, `saved_locations`, `community_reports`, and `notifications`. |
| **Travel / Transport / Accommodation / Attraction Costs** | **Actual user-entered data** | All amounts in `planned_expenses`, `actual_expenses`, and `itinerary_activities.estimated_cost` come from user input. No live flight, rail, hotel, or ticket pricing API exists. |
| **Budget Totals, Per-Person, Per-Day, Utilization** | **Calculated values** | Computed deterministically in `budget_service.compute_budget_summary()`. |
| **What-If Extra-Day Estimates** | **Estimated from user averages** | `simulator_service.py` multiplies `extra_days` by `total_accommodation_cost / num_days` and `total_food_cost / num_days` from the user's own saved budget. |
| **Location Coordinates & Addresses** | **Actual external API data** | OpenStreetMap **Nominatim** (`/search`); stored as `NULL` with warnings if unavailable/unmatched. |
| **Route Geometry, Distance, Duration** | **Actual external API data** | **OSRM** (`/route/v1/driving/...`). Unavailable error returned if OSRM fails; single-route responses explicitly flagged. |
| **Police, Hospitals, Clinics, Pharmacies, Transit, Attractions, Street Lighting** | **Actual external API data** | OpenStreetMap **Overpass API**. Missing `lit` tags are labeled `no_tagged_ways` (unknown), never assumed poorly lit; API failures return `overpass_available=False`, never zero. |
| **Safety Evaluation / Route Selection** | **Calculated from real counts + verified reports** | Arbitrary `0–100` safety scores were removed. Candidate routes are compared solely on verified hazard report count, nearby Overpass facility counts, and confirmed `lit=yes` ratio. |
| **Community Reports** | **Actual user-entered data** | 100% user submissions in `community_reports`; zero sample/seeded rows remain. |
| **Hardcoded Constants** | **Structural reference enums only** | `core/constants.py` holds currency codes/symbols, expense category labels, payment methods, report categories, and official Indian helplines (`112`, `1091`, `181`, `1363`). |
| **Mocked / Sample Data** | **None in production code** | Zero `random` imports or dummy records in app/core/components. (`tests/` mock `_HTTP` only inside isolated test runs.) |

---

## 8. Budget-Based Trip Generation Audit

**Target Capability:** User enters starting location, destination, available budget, dates, travellers, and interests/preferences → platform generates suitable attractions, day-wise itinerary, transportation options, accommodation suggestions, food & local travel estimates, total expected expenditure, budget-friendly alternatives, and attractions along the route.

| Required Output | Current Status | Code Reality & Gap |
|---|---|---|
| **Inputs (origin, destination, budget, dates, travellers, preferences)** | **Available** | Captured in `trips` and `trip_budgets` via `trips.py` and `budget_planner.py`. |
| **Suitable attractions** | **Missing / Partial** | `geo_service.fetch_safety_intelligence()` retrieves nearby OSM `tourism` POIs (`attraction`, `museum`, `viewpoint`), but only inside `map_view.py`—not filtered by interests or fed into trip/itinerary generation. |
| **Day-wise itinerary generation** | **Missing** | `itinerary.py` / `itinerary_service.py` only support manual activity creation and reordering across Day 1..N. |
| **Transportation options & costs** | **Missing** | No fare API or distance-based multi-modal estimator; users enter transport items manually in Step B. |
| **Accommodation suggestions & prices** | **Missing** | No hotel search/pricing API or verified accommodation directory; users enter hotel & nightly rate manually in Step C. |
| **Food & local travel estimates** | **Missing** | Users enter planned food & local transport manually in Steps B & D. |
| **Total expected expenditure & budget comparison** | **Available** | `budget_service.compute_budget_summary()` computes total planned cost, remaining budget, cost/person, cost/day, and alerts. |
| **Budget-friendly alternatives when over budget** | **Missing** | No automated recommender swaps destinations, stays, or activities when `total_planned > available_budget`. |
| **Attractions along the actual route** | **Missing** | `compute_routes()` omits attractions on intermediate corridor segments and does not search along the full OSRM polyline. |

---

## 9. Attraction Discovery Audit

- **What Exists:** `geo_service._fetch_overpass_facilities()` queries Overpass for `node/way["tourism"~"attraction|museum|viewpoint"]` around a single point (`radius_m` up to `5000 m`), returning name, lat/lon, distance in meters, `opening_hours` (if mapped in OSM), and `category`. Users can view them on the Map tab and save searched places via `nominatim_picker` (`allow_save=True`) into `saved_locations`.
- **What Is Missing:**
  1. **No interest/category mapping** (e.g., matching `travel_preferences` to heritage, nature, museums, markets, religious sites, viewpoints).
  2. **No route-corridor discovery** (sampling attractions at intervals or bounding boxes along an OSRM polyline, calculating detour distance/time via OSRM).
  3. **No rich descriptions, entry fees, or popularity/verification metadata** (Overpass provides only OSM tags; Wikipedia/Wikidata/OpenTripMap would be needed for descriptions/summaries without inventing data).
  4. **No one-click "Add to Itinerary Day X" or "Add to Budget Step E"** bridge from Map attraction results into `itinerary_activities` / `planned_expenses`.

---

## 10. Map and Routing Audit (Phase 2 + 2.1)

| Component | Observed Implementation (`map_view.py`, `geo_service.py`, `trips.py`) | Status & Remaining Risks |
|---|---|---|
| **Trip Selector** | `map_trip_dropdown` loads `/api/trips`, defaults to `map_selected_trip_id` or first trip, displays synced trip summary. | **Working.** |
| **Automatic Geocoding** | `trip_service` + `itinerary_service` auto-geocode on create/update; `POST /api/trips/{id}/geocode` backfills missing trip & activity coordinates non-destructively with `>= 1.05s` Nominatim rate limiting + 1h cache. | **Working.** Broad state-only strings (e.g., `"assam"`) still resolve to state centroids unless the user enters a city/landmark. |
| **OSRM Routing** | Requests `alternatives=true`, `steps=false`, `overview=simplified` (`> 150 km`) or `full` (`<= 150 km`), `(4s, <= 14s)` timeout, driving profile only. | **Working.** Single-route responses are detected (`single_route_only`) and explained honestly. No walking/transit profiles. |
| **Overpass Facility Retrieval** | Split from lighting query; fetches police, hospitals, clinics, pharmacies, public transport, toilets/water, and attractions with `(3s, <= 8s)` timeouts, max 2 endpoints, 60s endpoint cooldown, and 45s negative cache. | **Working (code verified).** Still subject to public Overpass IP throttling under heavy usage and local cache loss on server restart. |
| **Shortest / Fastest / Safety-Aware** | Shortest = min `distance_km`; Fastest = min `duration_min`; Safety-Aware = ranks `>= 2` candidates by `(-verified_hazard_count, facility_support, lit_pct, -duration_min)`. | **Working** when OSRM returns `>= 2` candidates; collapses transparently to 1 route when OSRM returns 1. |
| **Multi-Point Safety Analysis** | Concurrent `ThreadPoolExecutor` across Origin + Destination (`> 50 km`) or Origin + Midpoint + Destination (`<= 50 km`), 11s per-sample timeout, `_point_to_segment_m` corridor checks. | **Working.** Long-distance trips intentionally skip mid-highway Overpass queries to prevent timeouts. |
| **Itinerary Markers** | Plots geocoded activities with `D{day}·#{order}` DivIcons, popups, and optional stop-to-stop OSRM leg calculation (`btn_itin_legs`). | **Working.** Ungeocoded activities are listed as `❌ No coords` in the sidebar table. |
| **Map Focus Modes** | `Full Route` (fits bounds), `Origin Safety` (zoom 14 at origin + origin context), `Destination Safety` (zoom 14 at destination + destination context). | **Working.** |
| **Timeouts, Reruns & Caching** | `map_synced_sig` is set *before* `/api/geo/route` inside `_load_trip_onto_map`, preventing infinite rerun loops on errors; `st_folium` key hashes trip ID, focus, mode, coords, itinerary count, legs, and toggles; Starlette uses `run_in_threadpool`. | **Working.** |

---

## 11. Women's Safety Features Audit (7 Target Capabilities)

### 1. Journey Guardian — Scheduled Check-Ins & Trusted-Contact Escalation
- **Existing:** `profiles.emergency_contact` (plain text), `notifications` table, sidebar SOS display.
- **Missing:** Check-in schedule engine, active journey state, check-in confirmation UI, missed check-in detection, and outbound notification dispatch (SMS/Email/WhatsApp) to trusted contacts.
- **Required APIs/Infrastructure:** Background scheduler/worker (APScheduler/Celery/cron outside Streamlit request lifecycle) + SMS/Email/Messaging provider (Twilio, SMTP, WhatsApp Business API) with explicit user consent & opt-in. *Streamlit alone cannot run reliable background escalation when the browser tab closes.*
- **DB Requirements:** `journey_sessions` (trip_id, status, started_at, interval_min, next_checkin_due, last_checkin_at, escalated_at), `trusted_contacts` (name, phone, email, consent_verified).
- **Security & Privacy:** Explicit contact consent, encrypted/protected contact PII, rate-limited escalation to prevent false alarms/spam, audit log of alerts sent.
- **Complexity & Dependencies:** **High** · Depends on Trips, User Profile, Notifications, external messaging credentials, and a persistent background worker.

### 2. SafeStop — Nearby Assistance & Emergency Facilities
- **Existing:** `geo_service._fetch_overpass_facilities()` already fetches `police`, `hospital`, `clinic`, `pharmacy`, `public_transport`, `toilets`, `drinking_water` with distances & `opening_hours` tag; `map_view.py` displays them.
- **Missing:** Dedicated one-tap "Find Nearest SafeStop Right Now" workflow using live device coordinates (`navigator.geolocation`), 24x7 open-now parsing of OSM `opening_hours`, and quick-call / directions to the nearest open shelter/police/hospital.
- **Required APIs/Services:** Browser Geolocation API (requires HTTPS in production + user permission) + existing Overpass + OSRM walking/driving route.
- **DB Requirements:** Optional `geo_cache` table for offline/low-connectivity fallback.
- **Security & Privacy:** Do not persist raw real-time user GPS history unless explicitly requested; request location permission only on action.
- **Complexity & Dependencies:** **Low–Medium** · Builds directly on `geo_service.py` and `map_view.py`.

### 3. Route Intelligence — Safety-Aware Route Comparison
- **Existing:** `geo_service.compute_routes()` compares OSRM alternatives using verified hazard reports, corridor assistance facility counts, and OSM `lit` tags.
- **Missing:** Time-of-day awareness (solar sunset/after-dark calculation for the user's departure time), multi-modal/walking routing when needed, clearer side-by-side tradeoff table, and alternative route generation when OSRM returns only 1 route.
- **Required APIs/Services:** Existing OSRM + Overpass, plus optional OpenRouteService/GraphHopper (for walking/avoid-area routing) and local astronomical sunset calculation (`astral` or solar formula).
- **DB Requirements:** None mandatory (optional route-history or `geo_cache`).
- **Security & Privacy:** Low risk; ensure user's saved trip route endpoints remain strictly scoped by `user_id`.
- **Complexity & Dependencies:** **Medium** · Extends `geo_service.py` and `map_view.py`.

### 4. Route Deviation & Arrival Monitoring
- **Existing:** None (trips only store planned dates and static start/end coordinates).
- **Missing:** Live GPS ingestion, corridor distance checks against the OSRM polyline (`_min_distance_to_coords_m` already exists in `geo_service.py`!), arrival confirmation near destination, and deviation/overdue alerts.
- **Required APIs/Infrastructure:** Browser Geolocation polling (active only while webpage is open in mobile browser) or native mobile/PWA background location permissions (impossible purely in standard desktop Streamlit when screen locks or tab closes).
- **DB Requirements:** `journey_sessions` + ephemeral `journey_location_pings` (with strict retention/auto-purge).
- **Security & Privacy:** **High sensitivity** — continuous GPS coordinates are high-risk PII; require explicit opt-in, TLS, strict `user_id` access, and automatic deletion after journey ends.
- **Complexity & Dependencies:** **High** · Requires Journey Guardian, Geolocation bridge / PWA, and background timeout worker.

### 5. Community Safety Intelligence
- **Existing:** `report_service.py` + `community.py` already store `Pending review` reports, protect reporter PII, support moderator verification/rejection, send notifications, and feed verified reports into `geo_service.py`.
- **Missing:** Report expiration/freshness weighting (stale 6-month-old reports vs recent reports), duplicate/cluster summarization on the map, optional photo/evidence attachment storage, and user-facing trust/evidence explanation panel for area summaries.
- **Required APIs/Services:** None externally (optional reverse-geocoding via Nominatim for clicked map pins).
- **DB Requirements:** Optional `report_votes` or `expires_at` column on `community_reports` (preserving existing rows).
- **Security & Privacy:** Keep reporter `user_id` unexposed publicly; sanitize descriptions against XSS/injection; prevent self-verification (already enforced).
- **Complexity & Dependencies:** **Low–Medium** · Extends `report_service.py`, `community.py`, and `geo_service.py`.

### 6. Safe Exit Planner
- **Existing:** None directly (though `map_view.py` fetches nearby `public_transport`, `police_stations`, and `hospitals` around a point).
- **Missing:** Dedicated "Safe Exit" computation from any selected point or trip stop identifying the nearest well-lit/active transit hubs (metro/rail/bus stations), 24x7 medical/police safe havens, and shortest/safest OSRM exit routes away from a flagged/uncomfortable zone.
- **Required APIs/Services:** Existing Overpass + OSRM (plus `opening_hours` parsing and solar sunset check).
- **DB Requirements:** None mandatory.
- **Security & Privacy:** Low risk if triggered on-demand without logging sensitive panic locations permanently unless saved by user.
- **Complexity & Dependencies:** **Low–Medium** · Reuses `geo_service.py` and `map_view.py`.

### 7. Trip Readiness Report
- **Existing:** Individual trip, budget, itinerary, profile SOS, and destination safety data all exist in separate services (`trip_service`, `budget_service`, `itinerary_service`, `auth_service`, `geo_service`).
- **Missing:** Unified pre-trip readiness aggregator & checklist verifying: (a) SOS emergency contact configured in profile, (b) origin/destination/itinerary coordinates resolved, (c) budget planned + emergency reserve included + not over budget, (d) itinerary days populated without unassigned days, (e) destination police/hospital/transit & verified community report summary checked, and exportable/printable summary.
- **Required APIs/Services:** Existing internal services + optional Overpass/Nominatim check for destination summary.
- **DB Requirements:** Optional `trip_checklists` table for user-checked readiness items.
- **Security & Privacy:** Scoped strictly to authenticated `user_id`; do not include sensitive auth fields in exports.
- **Complexity & Dependencies:** **Low** · Pure aggregation across existing services + new UI section/page.

---

## 12. Technical Problems and Limitations

1. **Trip-to-Budget Edit Desync:** `trip_service.update_trip()` does not sync updated dates, destination, or `available_budget` into its linked `trip_budgets` row.
2. **Accommodation Direct-Total Gap:** Leaving `cost_per_night = 0` in Budget Planner Step C saves `amount = 0.0` with no direct total override field.
3. **Duplicate Budget Submissions:** No idempotency guard on `POST /api/budgets` (duplicate entries observed in live DB).
4. **No Persistent Geo Cache:** In-memory `_CACHE` in `geo_service.py` clears on every server restart, forcing fresh Overpass/Nominatim/OSRM calls.
5. **External OSM Constraints:** Public OSRM only supports driving routes and often returns 1 route; Overpass public mirrors enforce IP rate limits and Indian street-lighting (`lit`) tags are frequently unmapped; Nominatim limits requests to `1/sec`.
6. **Auth & SQLite Hardening:** Default dev `MODERATOR_KEY` fallback in `config.py`; no login rate-limiting; expired `user_sessions` not periodically pruned; SQLite WAL mode not yet enabled.
7. **Streamlit Background/Mobile Limitations:** Streamlit cannot run persistent background timers for missed check-ins when tabs close, lacks native background GPS tracking, and multi-column desktop layouts compress tightly on narrow mobile viewports.

---

## 13. Recommended Development Priorities

1. **Priority 1 — Reliability, Data Sync & Security Foundations:**
   - Sync `update_trip()` with linked `trip_budgets`; allow direct accommodation total OR nightly rate; add form submit idempotency.
   - Add SQLite `geo_cache` table + WAL mode + periodic expired session cleanup + login throttling + strict `SHE_ROUTE_MODERATOR_KEY` handling.
2. **Priority 2 — High-Value Travel & Attraction Intelligence:**
   - Route-corridor & destination attraction discovery (Overpass + Wikipedia/Wikidata summaries, filtered by `travel_preferences`, with OSRM detour calculations and one-click add-to-itinerary).
   - Smart Budget-Aware Day-Wise Itinerary Generator & Optimizer (using actual user budgets, transparent templates/FX conversion, and real OSRM stop-to-stop transit times).
3. **Priority 3 — Practical Women's Safety Upgrades (Within Web/REST Architecture):**
   - **Trip Readiness Report** (aggregates SOS, budget reserve, itinerary completeness, destination hospitals/police/reports).
   - **SafeStop & Safe Exit Planner** (nearest police, hospital, 24h pharmacy, and transit exit routes, with browser Geolocation opt-in).
   - **Route Intelligence Enhancements** (solar sunset/after-dark warnings + freshness-weighted community report clustering).
4. **Priority 4 — Proactive Monitoring & External Escalation Infrastructure:**
   - **Journey Guardian** (scheduled check-ins + external SMTP/SMS/Telegram trusted-contact alerts via dedicated background worker).
   - **Route Deviation & Arrival Monitoring** (requires persistent worker + mobile PWA/native geolocation permissions).

---

## 14. Suggested Phased Implementation Roadmap

- **Phase A (Data Integrity & Caching — Low Risk):** Sync trip updates to linked budgets, improve accommodation cost entry, enable SQLite WAL mode, add `geo_cache` table for Overpass/Nominatim/OSRM, harden login throttling.
- **Phase B (Trip Readiness & SafeStop / Safe Exit — Immediate Safety Value):** Build Trip Readiness Report aggregator, SafeStop quick-assistance lookup, Safe Exit transit/haven routing, and solar sunset awareness on itinerary legs.
- **Phase C (Corridor Attraction Discovery & Smart Itinerary Builder):** Add destination + along-route attraction discovery with detour time/distance calculation, interest filtering, and budget-aware day-wise itinerary drafting.
- **Phase D (Journey Guardian & Real-Time Alerts — Infrastructure Expansion):** Add `journey_sessions` & `trusted_contacts` tables, persistent background check-in monitor, user-configured SMTP/SMS/messaging escalation, and optional mobile PWA geolocation bridge for route deviation monitoring.
