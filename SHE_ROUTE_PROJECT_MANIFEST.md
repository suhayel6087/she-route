# SHE-Route — Project Handover Manifest (Up to Phase 2)

- **Handover Archive:** `C:\Users\Suhayel\Desktop\SHE_ROUTE_HANDOVER_PHASE_2.zip`
- **Project State:** Completed through **Women's Safety Ecosystem Phase 2** (Phase 1: Personal Safety Profile, SafeStay, SafeZone; Phase 2: Transport Verification Assistant, Safe Arrival, and Phase 3 Guardian context readiness). Phase 3 has not been started.
- **Production Database Status (`she-route/data/sheroute.db`):** Preserved unmodified; staged consistent SQLite online backup verified with `PRAGMA integrity_check = ok`.

## 1. Included in Handover ZIP

- **Root Files & Configuration:**
  - `.streamlit/config.toml`
  - `app.py`
  - `run.bat`
  - `she-route/.env.example` (template only — zero real secrets)
  - `she-route/.streamlit/config.toml`
  - `she-route/.vscode/settings.json`
  - `she-route/README.md`
  - `she-route/requirements.txt`
  - `she-route/data/.gitkeep`
- **Backend, Core Services & Database Schema:**
  - `she-route/app.py`
  - `she-route/backend/__init__.py`, `she-route/backend/api.py`
  - `she-route/services/__init__.py`, `she-route/services/api_client.py`
  - `she-route/core/`: `config.py`, `constants.py`, `database.py`, `auth_service.py`, `trip_service.py`, `budget_service.py`, `itinerary_service.py`, `geo_service.py`, `discovery_service.py`, `auto_planner_service.py`, `simulator_service.py`, `report_service.py`, `notification_service.py`, `safety_profile_service.py`, `safety_ecosystem_service.py`, `transport_arrival_service.py`
- **Frontend UI Modules:**
  - `she-route/components/`: `styles.py`, `login.py`, `dashboard.py`, `trips.py`, `budget_planner.py`, `itinerary.py`, `map_view.py`, `simulator.py`, `community.py`, `profile.py`, `geo_widget.py`
- **Consistent Verified Database Copy:**
  - `she-route/data/sheroute.db` (created via SQLite online `.backup()` API from live `sheroute.db` and verified with `PRAGMA integrity_check = ok`, containing all user, trip, budget, expense, itinerary, report, plan, notification, and cache records).
- **Automated Test Suite:**
  - `she-route/tests/`: `test_end_to_end.py`, `test_auto_planner_and_simulator.py`, `test_map_and_geo.py`, `test_safety_and_weather.py`, `test_phase1_safety_ecosystem.py`, `test_phase2_transport_and_arrival.py`
- **Reports & Handover Documentation:**
  - `SHE_ROUTE_ACCOUNT_HANDOVER.md`
  - `SHE_ROUTE_PROJECT_MANIFEST.md`
  - `SHE_ROUTE_WOMENS_SAFETY_ECOSYSTEM_REPORT.md`
  - `SHE_ROUTE_MAP_SAFETY_DATA_ALIGNMENT_REPORT.md`
  - `SHE_ROUTE_MAP_EXPLORATION_UI_REPORT.md`
  - `SHE_ROUTE_UNIFIED_NAVIGATION_REPORT.md`
  - `SHE_ROUTE_SAFETY_DATA_IMPROVEMENT_REPORT.md`
  - `SHE_ROUTE_AUTOMATIC_TRAVEL_PLANNER_REPORT.md`
  - `SHE_ROUTE_PROJECT_AUDIT.md`

## 2. Strictly Excluded from Handover ZIP

- Virtual environments: `.venv/`, `.venv-1/`
- Python bytecode & caches: `__pycache__/`, `*.pyc`, `*.pyo`, `.pytest_cache/`
- Secrets & local secret storage: `.env`, `.env.*` (except sanitized `.env.example`), `she-route/data/.secret_key`
- Historical backup snapshots & old archives: `she-route/data/backups/*`, `SHE_ROUTE_SOURCE_CODE.zip`
- Temporary / WAL / journal files (`*.db-wal`, `*.db-shm`, `*.db-journal`, `*.log`, `*.tmp`)
