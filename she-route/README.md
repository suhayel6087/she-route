# SHE-Route: Safety-Aware Tourism and Navigation Platform

SHE-Route is a full-stack, database-driven tourism, budgeting, itinerary, and safety-intelligence platform built with **Streamlit** (frontend), **Starlette + Uvicorn** (REST API backend), **SQLite** (persistent relational database), and **OpenStreetMap** services (**Nominatim**, **OSRM**, **Overpass API**).

## Architecture

- `she-route/backend/api.py` — Authenticated REST API (Starlette) covering auth, profiles, dashboard, trips, budgets, planned/actual expenses, itineraries, geo/OSM routing & safety intelligence, community reports & moderation, what-if simulator, and notifications.
- `she-route/core/` — Modular backend services (`auth_service.py`, `budget_service.py`, `trip_service.py`, `itinerary_service.py`, `geo_service.py`, `report_service.py`, `simulator_service.py`, `notification_service.py`, `database.py`, `config.py`, `constants.py`).
- `she-route/services/api_client.py` — HTTP client used by all Streamlit pages, plus automatic local Uvicorn startup if the API server isn't already running.
- `she-route/components/` — Streamlit UI modules (`login.py`, `dashboard.py`, `trips.py`, `budget_planner.py`, `itinerary.py`, `map_view.py`, `simulator.py`, `community.py`, `profile.py`, `geo_widget.py`, `styles.py`).

## Configuration

Copy `she-route/.env.example` to `she-route/.env` and customize as needed:
- `SHE_ROUTE_SECRET_KEY`: Secret key for signing session tokens (auto-generated in `data/.secret_key` if omitted).
- `SHE_ROUTE_MODERATOR_KEY`: Access key required to register or elevate an account as a `moderator` (default in development: `SHEROUTE-MOD-2026`).
- `SHE_ROUTE_API_URL`: Backend REST API URL (default: `http://127.0.0.1:8000`).

## Running the Application

Option 1 (All-in-one via Streamlit, auto-starts the Starlette REST API locally):
```bash
cd she-route
python -m streamlit run app.py
```

Option 2 (Run backend and frontend separately):
```bash
cd she-route
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
python -m streamlit run app.py
```

## Running Tests

```bash
python -m unittest discover -s she-route/tests -v
```

