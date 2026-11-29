# SHE-Route — Women's Travel Safety Ecosystem Implementation Report

## 1. Architecture & Phased Roadmap

SHE-Route is being evolved incrementally on top of the existing **Starlette REST API + SQLite + Streamlit** architecture without rebuilding existing modules or altering saved user data.

| Phase | Scope | Status |
| :--- | :--- | :--- |
| **Phase 1** | Personal Safety Profile, SafeStay & SafeZone | **Implemented & Tested** |
| **Phase 2** | Transport Verification Assistant & Safe Arrival | **Implemented & Tested** |
| **Phase 3** | Journey Guardian, Check-Ins & Trusted-Contact Location Sharing | **Implemented & Tested** |
| **Phase 4** | Discreet Emergency Mode, Safe Exit & Emergency Readiness | Pending Approval |
| **Phase 5** | AI Safety Companion & Dynamic Safety Replanning | Pending Approval |
| **Phase 6** | Community Safety Intelligence & Safety vs Cost Decision Engine | Pending Approval |
| **Phase 7** | Security Audit, Mobile UX & End-to-End Validation | Pending Approval |

### Streamlit Web vs Future Android Capability Split (Guardian & Emergency)
- **Current Streamlit + Starlette Web App:** Supports user-initiated safety settings, trusted contacts circle management, manual/session check-ins, revocable tokenized sharing endpoints, SQLite notification/escalation logs, pre-filled `tel:` / `sms:` / `mailto:` links, SafeZone directions, and downloadable offline emergency/itinerary bundles.
- **Requires Future Android Application / External Infrastructure:** Continuous background GPS tracking when the screen is off/app backgrounded, Android Foreground Service, hardware power/volume SOS triggers, automated outbound carrier SMS/voice calls (SMS gateway such as Twilio), Firebase push notifications, and lock-screen widgets.

---

## 2. Phase 1 Implemented Features

### A. Personal Safety Profile & Trusted Emergency Circle
- **Services:** [safety_profile_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/safety_profile_service.py), [constants.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/constants.py#L183-L208)
- Supports multiple user-scoped trusted contacts (`name`, `relationship`, `phone`, `email`, `priority_order`, `is_primary`, `notify_on_sos`, `allow_live_location`, `notes`).
- Automatically synchronizes primary trusted contact summary to `profiles.emergency_contact` for Dashboard & Sidebar SOS visibility.
- Supports configurable check-in intervals (`15, 30, 60, 120, 240` minutes), customizable emergency message template (`{traveler_name}`, `{location}`, `{coords_url}`, `{timestamp}`), privacy & location-sharing consent controls (`location_sharing_consent`, `share_live_coords`, `share_trip_itinerary`, `discreet_mode_default`), preferred safe transport requirements, accommodation safety requirements, and optional medical/allergy notes.
- **UI Integration:** Added the `🛡️ Personal Safety Profile` tab inside [profile.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/profile.py).

### B. SafeStay — Evidence-Based Accommodation Assessment
- **Service:** `assess_safestay` and `resolve_stay_context_from_plan` in [safety_ecosystem_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/safety_ecosystem_service.py); preserved OSM metadata (`osm_tags`) on hotel discoveries in [discovery_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/discovery_service.py#L848-L853).
- Evaluates accommodation using real OpenStreetMap tags, surrounding structured facilities (`police_stations`, `hospitals`, `pharmacies`, `public_transport`), street lighting (`lit` tags), local SQLite community reports (`Verified` vs `Pending review`), personal safety requirement checks, data sources, retrieval timestamp, and an explicit **Missing / Unverified Information** list.
- Never invents numeric property ratings, review scores, or synthetic safety scores.
- **UI Integration:** Shared reusable `render_safestay_panel` in [styles.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/styles.py#L94-L169), integrated into **Trip Planner** (`🏨 Stays` tab in [trips.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/trips.py#L353-L396)) and **Map & Safety Intelligence** (`Explore Nearby Places -> 🏨 Hotels` in [map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py#L995-L1070)).

### C. SafeZone Discovery
- **Service:** `discover_safezones` in [safety_ecosystem_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/safety_ecosystem_service.py).
- Discovers nearby police stations, hospitals/clinics & pharmacies, civic/public assistance centres (`social_facility`, `community_centre`, `townhall`, `post_office`, `toilets`, `drinking_water`), transit hubs, and busy public/dining venues with OpenStreetMap `map_url`, walking `directions_url` (`engine=fossgis_osrm_foot`), map pinning (`📍 Pin SafeZone`), and explicit OSM availability caveats.
- **UI Integration:** Expandable `🛡️ SafeZone Discovery` panel integrated directly inside [map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py#L1064-L1135).

- **Mobile-Friendly CSS:** `@media (max-width: 768px)` responsive layout rules in [styles.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/styles.py#L48-L59) stacking multi-column Streamlit horizontal blocks cleanly and enforcing mobile touch targets (`min-height: 2.6rem`).

---

## 3. Phase 2 Implemented Features

### A. Transport Verification Assistant
- **Service:** [transport_arrival_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/transport_arrival_service.py) & constants (`VERIFICATION_TRANSPORT_TYPES`, `TRANSPORT_VERIFICATION_CHECKLIST`) in [constants.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/constants.py#L204-L220).
- Supports `Flight`, `Train`, `Bus`, `Taxi / Cab`, `Rental Vehicle`, `Local Transport`, and `Other` attached to either a saved trip or a specific itinerary stop (`activity_id`).
- Stores provider, booking reference, pickup/drop-off locations + optional coordinates, scheduled departure/arrival, vehicle registration number, driver name & contact, and booking notes.
- Enforces honest source tracking: `provider_verified` remains `False` (`data_source` is `user_entered` or `estimated_plan`) unless a real transport API confirms it; client spoofing of `provider_verified=True` is rejected/overridden server-side.
- Provides the 5-item verification checklist (`vehicle_matches_booking`, `registration_matches`, `pickup_location_correct`, `driver_matches_booking`, `shared_with_trusted_contact`) and discrepancy flagging (`discrepancy_flagged`) with automatic SQLite notification alerts.

### B. Safe Arrival & Phase 3 Journey Guardian Readiness
- **Service:** `assess_safe_arrival`, `confirm_safe_arrival`, and `get_trip_arrival_and_guardian_readiness` in [transport_arrival_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/transport_arrival_service.py).
- Evaluates expected arrival time (distinguishing `user_entered_transport_schedule`, `itinerary_schedule`, `estimated_osrm_route`, `cached_osrm_route`, or `unavailable`), destination opening hours when present in `trip_plans`, nearby police stations, hospitals, pharmacies, public transport, civic/assistance centres, and final walking-segment `lit` street-lighting evidence (`discover_safezones` in [safety_ecosystem_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/safety_ecosystem_service.py#L417-L425)).
- Explicitly surfaces missing/unavailable/cached warnings and never labels a destination automatically safe.
- Supports user-controlled arrival confirmation (`awaiting_arrival`, `arrived_confirmed`, `delayed_or_assisted`) and prepares structured `guardian_context` (`pickup_coords`, `dropoff_coords`, `expected_arrival`, `trusted_contacts`, `arrival_status`, `transport_verifications`) for Phase 3 Journey Guardian.

### C. UI Integration
- Added shared mobile-friendly `render_transport_verification_widget` and `render_safe_arrival_panel` in [styles.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/styles.py#L171-L355).
- Integrated directly into:
  - **Day-Wise Itinerary Planner** ([itinerary.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/itinerary.py#L261-L303)): per-activity `🛡️ Transport Check & Safe Arrival` expander with pre-filled stop transport defaults, checklist, and stop-level Safe Arrival check & confirmation.
  - **Trip Planner** ([trips.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/trips.py#L319-L410)): trip-level Transport Verification & Destination Safe Arrival inside both Auto-Plan (`🚆 Transport` tab) and manual trip views.
  - **Map & Safety Intelligence** ([map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py#L1281-L1304)): `🏁 Safe Arrival Readiness & Confirmation (Active Trip)` expander.

---

## 4. Phase 3 Implemented Features

### A. Journey Guardian Session Lifecycle & Readiness Integration
- **Service & Constants:** [guardian_service.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/guardian_service.py) and Guardian constants (`GUARDIAN_SESSION_STATUSES`, `GUARDIAN_PING_SOURCES`, `GUARDIAN_DEVIATION_THRESHOLD_M`, `GUARDIAN_STOP_DISTANCE_M`, `GUARDIAN_STOP_THRESHOLD_MINUTES`, `LOCATION_SHARE_TTL_HOURS`) in [constants.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/constants.py#L224-L237).
- User-initiated monitoring session (`start`, `pause`, `resume`, `complete`, `stop`) linked optionally to saved trips (`trip_id`) and Phase 2 transport verifications (`transport_verification_id`).
- Enforces Phase 1 Personal Safety Profile consent (`location_sharing_consent` or explicit per-session authorization) and filters selected trusted contacts against `allow_live_location`.
- Uses OSRM route coordinates when available to establish corridor baselines (`monitoring_mode`: `web_session_route_and_checkin` vs `web_session_checkin_only`) and supports confirming Phase 2 Safe Arrival on completion (`confirm_safe_arrival=True`).

### B. Coordinate Updates, Route Deviation, Unexpected Stop & Timed Check-In Escalation
- Records manual/session coordinate updates (`guardian_pings`), computing estimated remaining haversine distance/ETA (`eta_source`: `haversine_estimate_35kmh`), off-corridor deviation (`>= 800.0 m` via `geo_service._min_distance_to_coords_m`), and stationary intervals (`<= 120.0 m` for `>= 15 min` ordered chronologically).
- Configurable check-in timer (`next_checkin_due_at`), one-tap `"Check In Safe"` / `"Need Assistance"` (`guardian_checkins`), automatic deduplicated overdue escalation (`_evaluate_overdue_checkin`), and internal SQLite escalation/notification logging (`guardian_escalations` + `notifications` with `notif_type='upcoming_trip'` and honest `delivery_status='logged_in_app_external_sms_not_configured'`).

### C. Tokenized, Expiring & Revocable Trusted-Contact Sharing
- Generates cryptographic `share_token` URLs (`?guardian_share=<token>`) stored in `location_share_links` with strict `expires_at` enforcement, immediate manual revocation (`DELETE /api/guardian/share-links/{link_id}`), automatic closure on session completion/stop, and privacy flag enforcement (`share_live_coords`, `share_trip_itinerary`).
- Never leaks traveler email addresses, auth tokens, or disallowed fields on public read-only `GET /api/guardian/share/{share_token}`.

### D. UI Integration
- Shared mobile-friendly panels `render_guardian_panel` and `render_guardian_share_public_view` in [styles.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/styles.py#L366-L699).
- Integrated into **Map & Safety Intelligence** ([map_view.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/map_view.py#L1308-L1318)), active-session quick controls on **Dashboard** ([dashboard.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/components/dashboard.py#L179-L212)), and unauthenticated read-only share-link routing (`?guardian_share=<token>`) in [app.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/app.py#L108-L115).

---

## 5. Database & API Changes

### Additive Database Tables ([database.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/core/database.py#L288-L490))
- **Phase 1:** `trusted_contacts`, `safety_profiles` (`idx_trusted_contacts_user`)
- **Phase 2:** `transport_verifications`, `arrival_confirmations` (`idx_transport_verif_trip`, `idx_arrival_conf_trip`)
- **Phase 3:** `guardian_sessions`, `guardian_pings`, `guardian_checkins`, `location_share_links`, `guardian_escalations` (`idx_guardian_sessions_user`, `idx_guardian_pings_session`, `idx_guardian_checkins_session`, `idx_location_shares_token`, `idx_guardian_escalations_session`)
- **Pre-Phase-3 Verified Backup:** `she-route/data/backups/sheroute_backup_20261128_214350.db` (`PRAGMA integrity_check`: `ok`)
- **Post-Phase-3 Live Integrity Check:** `PRAGMA integrity_check`: `ok`; existing data preserved (`users: 2`, `trips: 3`, `trip_budgets: 6`, `planned_expenses: 23`, `itinerary_activities: 80`, `community_reports: 3`, `trip_plans: 3`, `trip_versions: 4`, `geo_cache: 44`, `profiles: 2`, `saved_locations: 1`, `notifications: 10`).

### REST API Endpoints ([api.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/backend/api.py#L486-L1070))
- **Phase 1:** `/api/safety-profile`, `/api/trusted-contacts`, `/api/trusted-contacts/{contact_id:int}`, `/api/safety/safestay`, `/api/safety/safezone`
- **Phase 2:** `/api/trips/{trip_id:int}/transport-verifications`, `/api/transport-verifications/{verif_id:int}`, `/api/safety/safe-arrival`, `/api/safety/safe-arrival/confirm`, `/api/trips/{trip_id:int}/arrival-status`
- **Phase 3:**
  - `GET /api/guardian/state`
  - `GET / POST /api/guardian/sessions`
  - `GET /api/guardian/sessions/{session_id:int}`
  - `POST /api/guardian/sessions/{session_id:int}/status` (`pause` / `resume` / `complete` / `stop`)
  - `POST /api/guardian/sessions/{session_id:int}/ping`
  - `POST /api/guardian/sessions/{session_id:int}/checkin`
  - `POST /api/guardian/sessions/{session_id:int}/escalate`
  - `POST /api/guardian/sessions/{session_id:int}/share-links`
  - `DELETE /api/guardian/share-links/{link_id:int}`
  - `GET /api/guardian/share/{share_token:str}` (public read-only tokenized view)

---

## 6. Verification & Test Results

- **Compile Verification:** `python -m compileall -q she-route/core she-route/backend she-route/components she-route/services she-route/tests` -> exit code `0`.
- **Full Test Suite:** `python -m unittest discover -s she-route/tests -v`
  - **Result:** **Ran 26 tests in 68.685s — OK** (exit code `0`)
  - **Phase 1 Tests ([test_phase1_safety_ecosystem.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_phase1_safety_ecosystem.py)):** Safety Profile CRUD/IDOR, SafeStay/SafeZone evidence & non-fabrication, live DB migration, and Profile + Map SafeZone `AppTest` checks.
  - **Phase 2 Tests ([test_phase2_transport_and_arrival.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_phase2_transport_and_arrival.py)):** Transport Verification CRUD, anti-spoofing, Safe Arrival evidence & confirmations, live DB migration, and Itinerary/Trip Planner `AppTest` checks.
  - **Phase 3 Tests ([test_phase3_journey_guardian.py](file:///c:/Users/Suhayel/Desktop/she-route/she-route/tests/test_phase3_journey_guardian.py)):**
    - `test_guardian_lifecycle_deviation_stops_missed_checkin_and_arrival`: consent/permission gates, on-route/off-route (`>800 m`) pings, stationary stop (`>=15 min` within `120 m`), automatic overdue check-in escalation & SQLite notifications, `"Check In Safe"` timer reset, `pause`/`resume`/`complete` + Safe Arrival confirmation, and auto-closure of share links.
    - `test_share_privacy_expiry_revocation_and_idor_security`: `401` unauthenticated rejection, `404` cross-user IDOR isolation across all endpoints, privacy suppression (`share_live_coords=False`, `share_trip_itinerary=False`), `410` expired link handling, and `410` immediate revocation.
    - `test_live_db_migration_and_streamlit_ui_smoke`: non-destructive migration on live `sheroute.db` copy plus Streamlit `AppTest` verification on `🗺️ Map & Safety Intelligence`, `🏠 Dashboard`, and public `?guardian_share=<token>` read-only route.
  - All existing suites (`test_end_to_end.py`, `test_auto_planner_and_simulator.py`, `test_map_and_geo.py`, `test_safety_and_weather.py`) continued to pass cleanly.

---

## 7. Limitations & Next Steps

- **Web vs Future Native Mobile Scope:** In the current Streamlit + Starlette architecture, coordinate updates occur via traveler input / active web sessions and escalations are recorded in SQLite (`logged_in_app_external_sms_not_configured`). Continuous locked-screen background GPS polling and external carrier SMS/WhatsApp/FCM delivery require future native Android foreground services and messaging gateway credentials.
- **Remaining Work:** Phases 4–7 remain unimplemented pending your approval to begin **Phase 4: Discreet Emergency Mode, Safe Exit and Emergency Readiness**.
