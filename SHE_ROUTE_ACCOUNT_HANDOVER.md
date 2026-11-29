# SHE-Route — Account Handover & Continuation Guide (Up to Phase 2)

## 1. Project Purpose & Architecture

**SHE-Route** is a safety-aware travel planning, budgeting, navigation, and women's safety ecosystem built for solo and small-group women travellers.

- **Frontend:** Streamlit multi-page UI (`she-route/app.py`, `she-route/components/*.py`) with responsive desktop + mobile `@media (max-width: 768px)` CSS (`components/styles.py`), Folium + `streamlit-folium` interactive maps (`components/map_view.py`), and HTTP client (`services/api_client.py`).
- **Backend:** Starlette + Uvicorn REST API (`she-route/backend/api.py`) wrapping modular business services in `she-route/core/*.py`. When Streamlit starts locally, `ensure_backend_running()` automatically launches Uvicorn on `127.0.0.1:8000` if it is not already running.
- **Database:** Persistent SQLite (`she-route/data/sheroute.db`) managed via `she-route/core/database.py` with foreign keys enabled (`PRAGMA foreign_keys = ON`) and idempotent `CREATE TABLE IF NOT EXISTS` migrations in `init_db()`.
- **External APIs:**
  - OpenStreetMap **Nominatim** (geocoding & rate-limited fallback POI search)
  - **OSRM** (unified driving road route geometry & ETA)
  - OpenStreetMap **Overpass API** (multi-mirror fallback for safety facilities, `lit` road lighting tags, civic assistance hubs, hotels/dining/attractions)
  - **Open-Meteo** (hourly & daily weather forecasts up to 15 days ahead)
  - Optional keyed **Amadeus** endpoint config (only active when credentials are provided in `.env`)

---

## 2. Folder Structure

```text
she-route/                         # Workspace root
├── .streamlit/config.toml         # Root Streamlit theme/server config
├── app.py                         # Root thin entry wrapper
├── run.bat                        # Windows quick launcher
├── SHE_ROUTE_*.md                 # Audit, phase, and handover reports
└── she-route/                     # Application package root
    ├── .env.example               # Template environment configuration (no secrets)
    ├── .streamlit/config.toml     # App Streamlit configuration
    ├── .vscode/settings.json      # Editor settings
    ├── README.md                  # Quickstart documentation
    ├── requirements.txt           # Python package requirements
    ├── app.py                     # Main Streamlit app & sidebar navigation
    ├── backend/
    │   ├── __init__.py
    │   └── api.py                 # Starlette REST API routes & app factory
    ├── services/
    │   ├── __init__.py
    │   └── api_client.py          # Authenticated HTTP client + local Uvicorn bootstrap
    ├── components/                # Streamlit UI modules
    │   ├── dashboard.py
    │   ├── login.py
    │   ├── trips.py
    │   ├── budget_planner.py
    │   ├── itinerary.py
    │   ├── map_view.py
    │   ├── simulator.py
    │   ├── community.py
    │   ├── profile.py
    │   ├── geo_widget.py
    │   └── styles.py
    ├── core/                      # Domain services & SQLite access
    │   ├── config.py
    │   ├── constants.py
    │   ├── database.py
    │   ├── auth_service.py
    │   ├── trip_service.py
    │   ├── budget_service.py
    │   ├── itinerary_service.py
    │   ├── geo_service.py
    │   ├── discovery_service.py
    │   ├── auto_planner_service.py
    │   ├── simulator_service.py
    │   ├── report_service.py
    │   ├── notification_service.py
    │   ├── safety_profile_service.py      # Phase 1
    │   ├── safety_ecosystem_service.py    # Phase 1
    │   └── transport_arrival_service.py   # Phase 2
    ├── data/
    │   ├── .gitkeep
    │   └── sheroute.db            # SQLite database (verified consistent copy in handover ZIP)
    └── tests/
        ├── test_end_to_end.py
        ├── test_auto_planner_and_simulator.py
        ├── test_map_and_geo.py
        ├── test_safety_and_weather.py
        ├── test_phase1_safety_ecosystem.py
        └── test_phase2_transport_and_arrival.py
```

---

## 3. Installation & Running the Application

1. **Create & activate a virtual environment (Python 3.12+ recommended):**
   ```powershell
   cd she-route
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. **Environment setup:**
   - Copy `she-route/.env.example` to `she-route/.env` if customizing ports, API URLs, `SHE_ROUTE_MODERATOR_KEY`, or `SHE_ROUTE_SECRET_KEY`.
   - If `SHE_ROUTE_SECRET_KEY` is left unset, `core/config.py` automatically generates `she-route/data/.secret_key` on startup (existing users log in normally with their saved email and password; legacy session tokens issued under the excluded `.secret_key` simply require a fresh login).
3. **Run the application:**
   ```powershell
   cd she-route
   python -m streamlit run app.py
   ```
   *(Or run `backend.api:app` separately via `python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000` before `python -m streamlit run app.py`.)*
4. **Run the full test suite:**
   ```powershell
   python -m unittest discover -s she-route/tests -v
   ```

---

## 4. Existing Database Location, Schema & Data Preservation

- **Database file:** `she-route/data/sheroute.db` (configured in `core/config.py`, overridable via `SHE_ROUTE_DB_PATH`).
- **Existing preserved user data (verified on handoff):**
  - `users`: 2 | `profiles`: 2 | `trips`: 3 | `itineraries`: 3 | `itinerary_activities`: 80
  - `trip_budgets`: 6 | `planned_expenses`: 23 | `trip_plans`: 3 | `trip_versions`: 3
  - `community_reports`: 3 | `destinations`: 1 | `saved_locations`: 1 | `notifications`: 9 | `geo_cache`: 41
- **Core & Safety Ecosystem Tables (`core/database.py`):**
  - Core: `users`, `user_sessions`, `profiles`, `destinations`, `saved_locations`, `trips`, `trip_budgets`, `expense_categories`, `planned_expenses`, `actual_expenses`, `itineraries`, `itinerary_activities`, `community_reports`, `notifications`, `geo_cache`, `trip_plans`, `trip_versions`, `trip_scenarios`.
  - Phase 1: `trusted_contacts`, `safety_profiles`.
  - Phase 2: `transport_verifications`, `arrival_confirmations`.
- **Data Preservation Rules for Next Account:**
  1. **NEVER** delete, drop, or recreate `she-route/data/sheroute.db`.
  2. Create a verified online SQLite backup (`sqlite3.Connection.backup()` + `PRAGMA integrity_check`) before any Phase 3–7 schema or code changes.
  3. Keep all new schema changes additive (`CREATE TABLE IF NOT EXISTS` or guarded `ALTER TABLE` migrations).
  4. Never seed fabricated users, trips, safety scores, or verified facilities into production tables.

---

## 5. Completed Features & Modules

### Existing Platform Modules (Pre-Phase 1 & Stabilisation)
- **Authentication & Profile (`auth_service.py`, `login.py`, `profile.py`):** PBKDF2-SHA256 authentication, timed signed tokens backed by `user_sessions`, traveler/moderator roles, password change.
- **Dashboard (`dashboard.py`):** Live travel & financial overview, quick OpenStreetMap search, upcoming trips, saved destinations.
- **Trip Planner & Auto-Planner (`trip_service.py`, `auto_planner_service.py`, `discovery_service.py`, `trips.py`):** Non-destructive geocoding, budget-aware multi-day plan generation, Open-Meteo weather adjustments, transport/stay/dining/attraction discovery, and budget sync.
- **Budget Planner & Expense Tracker (`budget_service.py`, `budget_planner.py`):** Multi-category planned & actual expense tracking with budget alerts and duplication.
- **Day-Wise Itinerary Planner (`itinerary_service.py`, `itinerary.py`):** Day-wise schedule, reordering, single-day regeneration, stop geocoding.
- **What-If Simulator (`simulator_service.py`, `simulator.py`):** Disruption, stay/transport swap, budget optimization, scenario comparison, non-destructive preview, and `trip_versions` rollback.
- **Map & Safety Intelligence (`geo_service.py`, `map_view.py`):** Unified OSRM **Recommended Route** polyline, 8 toggleable POI/safety map layers, Explore Nearby Places (`Hotels`, `Attractions`, `Restaurants`, `Hospitals & Clinics`, `Pharmacies`, `Police Stations`, `Public Transport`), `📍 Show on Map` highlighting, multi-point Overpass + Nominatim fallback + 7-day SQLite `geo_cache` safety retrieval, independent `lit` street lighting checks, Verified vs Pending community reports, and expandable Technical Diagnostics.
- **Community Reports & Notifications (`report_service.py`, `notification_service.py`, `community.py`):** Anonymous-to-public location safety reports with moderator verification workflow and notifications.

### Phase 1 — Personal Safety Profile, SafeStay & SafeZone (Completed & Tested)
- **Personal Safety Profile (`core/safety_profile_service.py`, `components/profile.py`):**
  - Multiple user-scoped `trusted_contacts` (create/edit/delete/set primary, synced to `profiles.emergency_contact`).
  - Check-in cadence (`15, 30, 60, 120, 240` min), editable SOS message template (`{traveler_name}`, `{location}`, `{coords_url}`, `{timestamp}`), privacy & location-sharing opt-in controls, safe transport & accommodation requirement checklists, medical/allergy notes.
- **SafeStay (`core/safety_ecosystem_service.py`, `components/styles.py`, `components/trips.py`, `components/map_view.py`):**
  - Evidence-based accommodation assessment displaying OSM reception/hours/phone/Wi-Fi/wheelchair tags, street lighting (`lit`), nearby police/hospitals/pharmacies/transit distances, Verified vs Pending community reports, personal requirement checks, sources/timestamps, and explicit **Missing Information** disclosures (zero invented ratings or safety scores).
- **SafeZone Discovery (`core/safety_ecosystem_service.py`, `components/map_view.py`):**
  - Discovers nearby police stations, hospitals & pharmacies, civic/public assistance centres (`social_facility`, `community_centre`, `townhall`, `post_office`, `toilets`, `drinking_water`), transit hubs, and busy public places with `📍 Pin SafeZone` map pins and walking directions links (`engine=fossgis_osrm_foot`).
- **Mobile-Friendly CSS:** `@media (max-width: 768px)` layout stacking and touch-target sizing in `components/styles.py`.

### Phase 2 — Transport Verification Assistant & Safe Arrival (Completed & Tested)
- **Transport Verification Assistant (`core/transport_arrival_service.py`, `components/styles.py`, `components/itinerary.py`, `components/trips.py`):**
  - Supports `Flight`, `Train`, `Bus`, `Taxi / Cab`, `Rental Vehicle`, `Local Transport`, and `Other` on trips or specific `itinerary_activities`.
  - Records provider, booking reference, pickup/drop-off locations + coordinates, scheduled times, vehicle registration, driver name/contact, notes, and the 5-item verification checklist.
  - Enforces honest provenance (`provider_verified` remains `False`, rejecting spoofing) and flags discrepancies with SQLite notifications.
- **Safe Arrival (`core/transport_arrival_service.py`, `components/itinerary.py`, `components/trips.py`, `components/map_view.py`):**
  - Computes OSRM ETA/route estimates, checks OSM destination hours when mapped, evaluates nearby police/hospitals/pharmacies/transit/assistance and final walking-segment `lit` lighting evidence, lists missing/outdated warnings, supports user-controlled arrival confirmation (`awaiting_arrival`, `arrived_confirmed`, `delayed_or_assisted`), and outputs `guardian_context` for Phase 3.

---

## 6. API Endpoints Added (Phases 1 & 2)

All endpoints below require `Authorization: Bearer <token>` and enforce per-user record ownership (`401`/`404` on invalid/cross-user access):

- **Geo Places (UI Support):** `GET /api/geo/places`
- **Phase 1:**
  - `GET / PUT /api/safety-profile`
  - `GET / POST /api/trusted-contacts`
  - `PUT / DELETE /api/trusted-contacts/{contact_id:int}`
  - `GET / POST /api/safety/safestay`
  - `GET / POST /api/safety/safezone`
- **Phase 2:**
  - `GET / POST /api/trips/{trip_id:int}/transport-verifications`
  - `PUT / DELETE /api/transport-verifications/{verif_id:int}`
  - `GET / POST /api/safety/safe-arrival`
  - `POST /api/safety/safe-arrival/confirm`
  - `GET /api/trips/{trip_id:int}/arrival-status`

---

## 7. Test Results & Known Limitations

- **Verified Automated Test Suite:** `python -m unittest discover -s she-route/tests -v` passed **23 tests in 71.211s (`OK`)** across 6 test modules (`test_end_to_end.py`, `test_auto_planner_and_simulator.py`, `test_map_and_geo.py`, `test_safety_and_weather.py`, `test_phase1_safety_ecosystem.py`, `test_phase2_transport_and_arrival.py`).
- **Known Limitations:**
  - Automated tests mock external HTTP APIs (OSRM/Overpass/Nominatim/Open-Meteo); live Chrome DevTools PNG screenshots were not captured because Chrome remote debugging (`DevToolsActivePort`) was unavailable.
  - Public Overpass mirrors periodically experience latency/502s (mitigated by multi-mirror fallback, Nominatim fallback, and 7-day SQLite `geo_cache`).
  - No commercial flight/cab dispatch API credentials are integrated; transport verification records are honestly marked `user_entered`.
  - Background GPS polling, foreground location service, automated carrier SMS dispatch, hardware SOS triggers, and push notifications require a future Android app / SMS gateway and are out of scope for the current Streamlit web tier.

---

## 8. Unimplemented Phases & Next Steps (Starting at Phase 3)

| Remaining Phase | Requirements & Next Development Steps |
| :--- | :--- |
| **Phase 3 (Next)** | **Journey Guardian, Check-Ins & Trusted-Contact Location Sharing:** Add `guardian_sessions`, `guardian_pings`, and `location_share_links` tables; reuse `guardian_context` from Phase 2 (`pickup_coords`, `dropoff_coords`, `expected_arrival`, `trusted_contacts`, `arrival_status`); support user-initiated start/stop monitoring, manual/session coordinate updates, route-deviation distance checks (`geo_service._min_distance_to_coords_m`), check-in countdown & missed check-in escalation alerts, and revocable read-only `/api/guardian/share/{token}` view inside `map_view.py` & `dashboard.py`. Document Streamlit session bounds vs future Android background service clearly. |
| **Phase 4** | **Discreet Emergency Mode, Safe Exit & Emergency Readiness:** Add `emergency_events` audit table, discreet trigger + cancel window, preset SOS messages, `tel:`/`sms:`/`mailto:` links (no fake SMS/authority claims), nearest Safe Exit finder, and offline downloadable HTML/JSON emergency + itinerary bundle. |
| **Phase 5** | **AI Safety Companion & Dynamic Safety Replanning:** Contextual safety/disruption guidance grounded strictly in live/cached trip, weather, and SafeZone records, wired to `simulator_service.py` & `trip_versions` without mutating the original itinerary until applied. |
| **Phase 6** | **Community Safety Intelligence & Safety vs Cost Engine:** Expand community report categories cleanly and compare cheaper vs safer/daylight travel options transparently without synthetic safety scores. |
| **Phase 7** | **Full Security Audit, Mobile UX & End-to-End Validation:** Comprehensive IDOR audit, responsiveness verification, regression testing, and final readiness review before Android integration. |
