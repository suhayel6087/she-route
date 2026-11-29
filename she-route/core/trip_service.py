"""Trip management, saved locations, and real-time database dashboard service."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from core.budget_service import _row_to_actual, _row_to_budget, _row_to_planned, compute_budget_summary
from core.constants import CURRENCIES
from core.database import db_session
from core.geo_service import geocode_place
from core.notification_service import list_notifications, sync_upcoming_trip_notifications


class TripError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compute_trip_status(departure_date: str, return_date: str) -> str:
    today = date.today()
    try:
        dep = date.fromisoformat(departure_date)
        ret = date.fromisoformat(return_date)
    except Exception:
        return "upcoming"
    if ret < today:
        return "completed"
    if dep <= today <= ret:
        return "ongoing"
    return "upcoming"


def _row_to_trip(r) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "user_id": int(r["user_id"]),
        "title": r["title"],
        "origin_name": r["origin_name"],
        "origin_lat": r["origin_lat"],
        "origin_lon": r["origin_lon"],
        "destination_name": r["destination_name"],
        "destination_lat": r["destination_lat"],
        "destination_lon": r["destination_lon"],
        "departure_date": r["departure_date"],
        "return_date": r["return_date"],
        "num_travellers": int(r["num_travellers"]),
        "num_days": int(r["num_days"]),
        "available_budget": float(r["available_budget"]),
        "preferred_currency": r["preferred_currency"],
        "travel_preferences": r["travel_preferences"] or "",
        "notes": r["notes"] or "",
        "status": compute_trip_status(r["departure_date"], r["return_date"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def create_trip(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    title = str(data.get("title", "")).strip()
    origin_name = str(data.get("origin_name", "")).strip()
    destination_name = str(data.get("destination_name", "")).strip()
    departure_date = str(data.get("departure_date", "")).strip()
    return_date = str(data.get("return_date", "")).strip()
    if not title or not origin_name or not destination_name:
        raise TripError("Title, starting location, and destination are required.", 400)
    try:
        dep = date.fromisoformat(departure_date)
        ret = date.fromisoformat(return_date)
    except ValueError as exc:
        raise TripError("Departure and return dates must be YYYY-MM-DD.", 400) from exc
    if ret < dep:
        raise TripError("Return date cannot be earlier than departure date.", 400)

    num_days = (ret - dep).days + 1
    num_travellers = int(data.get("num_travellers", 1))
    if num_travellers < 1:
        raise TripError("Number of travellers must be at least 1.", 400)
    available_budget = float(data.get("available_budget", 0.0))
    if available_budget < 0:
        raise TripError("Available budget cannot be negative.", 400)
    preferred_currency = str(data.get("preferred_currency", "INR")).upper()
    if preferred_currency not in CURRENCIES:
        preferred_currency = "INR"
    travel_preferences = str(data.get("travel_preferences", "")).strip()
    notes = str(data.get("notes", "")).strip()
    now = _now_iso()

    origin_lat = data.get("origin_lat")
    origin_lon = data.get("origin_lon")
    dest_lat = data.get("destination_lat")
    dest_lon = data.get("destination_lon")
    geo_warnings: list[str] = []

    if origin_lat is None or origin_lon is None:
        g_orig = geocode_place(origin_name)
        if g_orig["found"]:
            origin_lat, origin_lon = g_orig["lat"], g_orig["lon"]
            if g_orig.get("ambiguous"):
                geo_warnings.append(f"Origin '{origin_name}' matched multiple places; using '{g_orig.get('display_name', origin_name)}'.")
        elif g_orig.get("error"):
            geo_warnings.append(f"Origin geocoding: {g_orig['error']}")

    if dest_lat is None or dest_lon is None:
        g_dest = geocode_place(destination_name)
        if g_dest["found"]:
            dest_lat, dest_lon = g_dest["lat"], g_dest["lon"]
            if g_dest.get("ambiguous"):
                geo_warnings.append(f"Destination '{destination_name}' matched multiple places; using '{g_dest.get('display_name', destination_name)}'.")
        elif g_dest.get("error"):
            geo_warnings.append(f"Destination geocoding: {g_dest['error']}")

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO trips (
                user_id, title, origin_name, origin_lat, origin_lon,
                destination_name, destination_lat, destination_lon,
                departure_date, return_date, num_travellers, num_days,
                available_budget, preferred_currency, travel_preferences, notes,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                title,
                origin_name,
                origin_lat,
                origin_lon,
                destination_name,
                dest_lat,
                dest_lon,
                departure_date,
                return_date,
                num_travellers,
                num_days,
                available_budget,
                preferred_currency,
                travel_preferences,
                notes,
                now,
                now,
            ),
        )
        trip_id = int(cur.lastrowid)

        # Automatically create a linked budget & itinerary shell so trip, budget, and itinerary stay connected
        conn.execute(
            """
            INSERT INTO trip_budgets (
                trip_id, user_id, name, origin_name, destination_name,
                departure_date, return_date, num_travellers, num_days,
                available_budget, preferred_currency, travel_preferences, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trip_id,
                user_id,
                f"{title} Budget",
                origin_name,
                destination_name,
                departure_date,
                return_date,
                num_travellers,
                num_days,
                available_budget,
                preferred_currency,
                travel_preferences,
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO itineraries (trip_id, user_id, title, notes, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?)",
            (trip_id, user_id, f"{title} Itinerary", now, now),
        )

    detail = get_trip_detail(user_id, trip_id)
    detail["geocoding_warnings"] = geo_warnings
    return detail


def list_trips(user_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM trips WHERE user_id = ? ORDER BY departure_date ASC, id DESC",
            (user_id,),
        ).fetchall()
        trips = []
        for r in rows:
            t = _row_to_trip(r)
            b_row = conn.execute(
                "SELECT id, available_budget, preferred_currency FROM trip_budgets WHERE trip_id = ? AND user_id = ? ORDER BY id DESC LIMIT 1",
                (t["id"], user_id),
            ).fetchone()
            it_row = conn.execute(
                "SELECT id FROM itineraries WHERE trip_id = ? AND user_id = ?",
                (t["id"], user_id),
            ).fetchone()
            t["budget_id"] = int(b_row["id"]) if b_row else None
            t["itinerary_id"] = int(it_row["id"]) if it_row else None
            if it_row:
                t["activity_count"] = int(
                    conn.execute("SELECT COUNT(*) AS c FROM itinerary_activities WHERE itinerary_id = ?", (it_row["id"],)).fetchone()["c"]
                )
            else:
                t["activity_count"] = 0
            trips.append(t)
    return trips


def get_trip_detail(user_id: int, trip_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
        if row is None:
            raise TripError("Trip not found.", 404)
        trip = _row_to_trip(row)

        b_rows = conn.execute(
            "SELECT * FROM trip_budgets WHERE trip_id = ? AND user_id = ? ORDER BY id DESC",
            (trip_id, user_id),
        ).fetchall()
        budgets = []
        for br in b_rows:
            b = _row_to_budget(br)
            planned = [_row_to_planned(x) for x in conn.execute("SELECT * FROM planned_expenses WHERE budget_id = ?", (b["id"],)).fetchall()]
            actual = [_row_to_actual(x) for x in conn.execute("SELECT * FROM actual_expenses WHERE budget_id = ?", (b["id"],)).fetchall()]
            b["planned_expenses"] = planned
            b["actual_expenses"] = actual
            b["summary"] = compute_budget_summary(b, planned, actual)
            budgets.append(b)

        it_row = conn.execute("SELECT * FROM itineraries WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
        itinerary = None
        if it_row is not None:
            acts = conn.execute(
                "SELECT * FROM itinerary_activities WHERE itinerary_id = ? ORDER BY day_number ASC, sort_order ASC, start_time ASC, id ASC",
                (it_row["id"],),
            ).fetchall()
            itinerary = {
                "id": int(it_row["id"]),
                "trip_id": int(it_row["trip_id"]),
                "title": it_row["title"],
                "notes": it_row["notes"] or "",
                "activities": [dict(a) for a in acts],
            }

        trip["budgets"] = budgets
        trip["itinerary"] = itinerary
        return trip


def update_trip(user_id: int, trip_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
        if row is None:
            raise TripError("Trip not found.", 404)
        cur_t = _row_to_trip(row)

        title = str(data.get("title", cur_t["title"])).strip()
        origin_name = str(data.get("origin_name", cur_t["origin_name"])).strip()
        destination_name = str(data.get("destination_name", cur_t["destination_name"])).strip()
        departure_date = str(data.get("departure_date", cur_t["departure_date"])).strip()
        return_date = str(data.get("return_date", cur_t["return_date"])).strip()
        if not title or not origin_name or not destination_name:
            raise TripError("Title, origin, and destination are required.", 400)
        try:
            dep = date.fromisoformat(departure_date)
            ret = date.fromisoformat(return_date)
        except ValueError as exc:
            raise TripError("Departure and return dates must be YYYY-MM-DD.", 400) from exc
        if ret < dep:
            raise TripError("Return date cannot be earlier than departure date.", 400)

        num_days = (ret - dep).days + 1
        num_travellers = int(data.get("num_travellers", cur_t["num_travellers"]))
        if num_travellers < 1:
            raise TripError("Number of travellers must be at least 1.", 400)
        available_budget = float(data.get("available_budget", cur_t["available_budget"]))
        if available_budget < 0:
            raise TripError("Available budget cannot be negative.", 400)
        preferred_currency = str(data.get("preferred_currency", cur_t["preferred_currency"])).upper()
        if preferred_currency not in CURRENCIES:
            preferred_currency = cur_t["preferred_currency"]
        now = _now_iso()

        origin_changed = origin_name.lower() != cur_t["origin_name"].lower()
        dest_changed = destination_name.lower() != cur_t["destination_name"].lower()
        origin_lat = data["origin_lat"] if "origin_lat" in data else (None if origin_changed else cur_t["origin_lat"])
        origin_lon = data["origin_lon"] if "origin_lon" in data else (None if origin_changed else cur_t["origin_lon"])
        dest_lat = data["destination_lat"] if "destination_lat" in data else (None if dest_changed else cur_t["destination_lat"])
        dest_lon = data["destination_lon"] if "destination_lon" in data else (None if dest_changed else cur_t["destination_lon"])
        geo_warnings: list[str] = []

        if origin_lat is None or origin_lon is None:
            g_orig = geocode_place(origin_name)
            if g_orig["found"]:
                origin_lat, origin_lon = g_orig["lat"], g_orig["lon"]
            elif g_orig.get("error"):
                geo_warnings.append(f"Origin geocoding: {g_orig['error']}")

        if dest_lat is None or dest_lon is None:
            g_dest = geocode_place(destination_name)
            if g_dest["found"]:
                dest_lat, dest_lon = g_dest["lat"], g_dest["lon"]
            elif g_dest.get("error"):
                geo_warnings.append(f"Destination geocoding: {g_dest['error']}")

        conn.execute(
            """
            UPDATE trips
            SET title = ?, origin_name = ?, origin_lat = ?, origin_lon = ?,
                destination_name = ?, destination_lat = ?, destination_lon = ?,
                departure_date = ?, return_date = ?, num_travellers = ?, num_days = ?,
                available_budget = ?, preferred_currency = ?, travel_preferences = ?,
                notes = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                title,
                origin_name,
                origin_lat,
                origin_lon,
                destination_name,
                dest_lat,
                dest_lon,
                departure_date,
                return_date,
                num_travellers,
                num_days,
                available_budget,
                preferred_currency,
                str(data.get("travel_preferences", cur_t["travel_preferences"])).strip(),
                str(data.get("notes", cur_t["notes"])).strip(),
                now,
                trip_id,
                user_id,
            ),
        )
    detail = get_trip_detail(user_id, trip_id)
    detail["geocoding_warnings"] = geo_warnings
    return detail


def geocode_trip_locations(
    user_id: int,
    trip_id: int,
    include_activities: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    """
    Non-destructively resolve missing origin/destination (and itinerary activity) coordinates
    for an existing trip without modifying user-entered location names.
    """
    with db_session() as conn:
        row = conn.execute("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
        if row is None:
            raise TripError("Trip not found.", 404)
        cur_t = _row_to_trip(row)

    origin_lat, origin_lon = cur_t["origin_lat"], cur_t["origin_lon"]
    dest_lat, dest_lon = cur_t["destination_lat"], cur_t["destination_lon"]
    warnings: list[str] = []
    updated_fields: list[str] = []

    if force or origin_lat is None or origin_lon is None:
        g_orig = geocode_place(cur_t["origin_name"])
        if g_orig["found"]:
            origin_lat, origin_lon = g_orig["lat"], g_orig["lon"]
            updated_fields.append("origin")
            if g_orig.get("ambiguous"):
                warnings.append(f"Origin '{cur_t['origin_name']}' had multiple matches; selected '{g_orig.get('display_name', '')}'.")
        else:
            warnings.append(f"Origin '{cur_t['origin_name']}': {g_orig.get('error', 'Geocoding failed')}")

    if force or dest_lat is None or dest_lon is None:
        g_dest = geocode_place(cur_t["destination_name"])
        if g_dest["found"]:
            dest_lat, dest_lon = g_dest["lat"], g_dest["lon"]
            updated_fields.append("destination")
            if g_dest.get("ambiguous"):
                warnings.append(f"Destination '{cur_t['destination_name']}' had multiple matches; selected '{g_dest.get('display_name', '')}'.")
        else:
            warnings.append(f"Destination '{cur_t['destination_name']}': {g_dest.get('error', 'Geocoding failed')}")

    now = _now_iso()
    activities_updated = 0
    with db_session() as conn:
        if "origin" in updated_fields or "destination" in updated_fields:
            conn.execute(
                "UPDATE trips SET origin_lat = ?, origin_lon = ?, destination_lat = ?, destination_lon = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (origin_lat, origin_lon, dest_lat, dest_lon, now, trip_id, user_id),
            )

        if include_activities:
            it_row = conn.execute("SELECT id FROM itineraries WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
            if it_row is not None:
                acts = conn.execute(
                    "SELECT id, title, location_name, lat, lon FROM itinerary_activities WHERE itinerary_id = ? AND user_id = ?",
                    (it_row["id"], user_id),
                ).fetchall()
                for a in acts:
                    if not force and a["lat"] is not None and a["lon"] is not None:
                        continue
                    loc_q = (a["location_name"] or "").strip()
                    if not loc_q:
                        continue
                    # Use destination context when activity location is brief
                    query_str = loc_q if ("," in loc_q or len(loc_q) > 12) else f"{a['title']}, {loc_q}"
                    g_act = geocode_place(query_str)
                    if not g_act["found"] and loc_q != query_str:
                        g_act = geocode_place(loc_q)
                    if g_act["found"]:
                        conn.execute(
                            "UPDATE itinerary_activities SET lat = ?, lon = ? WHERE id = ? AND user_id = ?",
                            (g_act["lat"], g_act["lon"], a["id"], user_id),
                        )
                        activities_updated += 1
                    else:
                        warnings.append(f"Activity '{a['title']}' ({loc_q}): {g_act.get('error', 'No coordinates found')}")

    detail = get_trip_detail(user_id, trip_id)
    detail["geocoding_warnings"] = warnings
    detail["geocoded_fields"] = updated_fields
    detail["activities_geocoded"] = activities_updated
    return detail


def delete_trip(user_id: int, trip_id: int) -> None:
    with db_session() as conn:
        # Delete linked budgets explicitly too since trip_id uses ON DELETE SET NULL
        conn.execute("DELETE FROM trip_budgets WHERE trip_id = ? AND user_id = ?", (trip_id, user_id))
        cur = conn.execute("DELETE FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id))
        if cur.rowcount == 0:
            raise TripError("Trip not found.", 404)


def list_saved_locations(user_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM saved_locations WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def save_location(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name", "")).strip()
    if not name:
        raise TripError("Location name is required.", 400)
    try:
        lat = float(data["lat"])
        lon = float(data["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise TripError("Valid latitude and longitude are required.", 400) from exc
    now = _now_iso()
    with db_session() as conn:
        dest_cur = conn.execute(
            "INSERT INTO destinations (name, state, country, lat, lon, source, osm_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                str(data.get("state", "")).strip(),
                str(data.get("country", "")).strip(),
                lat,
                lon,
                str(data.get("source", "user")).strip(),
                str(data.get("osm_id", "")).strip(),
                now,
            ),
        )
        dest_id = int(dest_cur.lastrowid)
        cur = conn.execute(
            """
            INSERT INTO saved_locations (user_id, destination_id, name, address, lat, lon, category, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                dest_id,
                name,
                str(data.get("address", "")).strip(),
                lat,
                lon,
                str(data.get("category", "destination")).strip(),
                str(data.get("notes", "")).strip(),
                now,
            ),
        )
        loc_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM saved_locations WHERE id = ?", (loc_id,)).fetchone()
    return dict(row)


def delete_saved_location(user_id: int, loc_id: int) -> None:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM saved_locations WHERE id = ? AND user_id = ?", (loc_id, user_id))
        if cur.rowcount == 0:
            raise TripError("Saved location not found.", 404)


def get_dashboard_summary(user_id: int) -> dict[str, Any]:
    """Build dashboard exclusively from actual database records for the signed-in user."""
    sync_upcoming_trip_notifications(user_id)
    trips = list_trips(user_id)
    upcoming = [t for t in trips if t["status"] in ("upcoming", "ongoing")]
    completed = [t for t in trips if t["status"] == "completed"]

    with db_session() as conn:
        itinerary_rows = conn.execute(
            """
            SELECT i.id, i.trip_id, i.title, i.updated_at, t.destination_name, t.departure_date,
                   (SELECT COUNT(*) FROM itinerary_activities a WHERE a.itinerary_id = i.id) AS activity_count,
                   (SELECT COALESCE(SUM(a.estimated_cost), 0) FROM itinerary_activities a WHERE a.itinerary_id = i.id) AS estimated_cost
            FROM itineraries i
            JOIN trips t ON t.id = i.trip_id
            WHERE i.user_id = ?
            ORDER BY i.updated_at DESC, i.id DESC
            """,
            (user_id,),
        ).fetchall()

        budget_rows = conn.execute("SELECT * FROM trip_budgets WHERE user_id = ?", (user_id,)).fetchall()
        total_planned_budget = round(sum(float(b["available_budget"]) for b in budget_rows), 2)
        total_planned_expenses = float(
            conn.execute("SELECT COALESCE(SUM(amount), 0) AS s FROM planned_expenses WHERE user_id = ?", (user_id,)).fetchone()["s"]
        )
        total_actual_expenses = float(
            conn.execute("SELECT COALESCE(SUM(amount), 0) AS s FROM actual_expenses WHERE user_id = ?", (user_id,)).fetchone()["s"]
        )

        recent_expenses_rows = conn.execute(
            """
            SELECT ae.*, tb.name AS budget_name, tb.preferred_currency
            FROM actual_expenses ae
            JOIN trip_budgets tb ON tb.id = ae.budget_id
            WHERE ae.user_id = ?
            ORDER BY ae.expense_date DESC, ae.id DESC
            LIMIT 8
            """,
            (user_id,),
        ).fetchall()

        saved_locs = conn.execute(
            "SELECT * FROM saved_locations WHERE user_id = ? ORDER BY id DESC LIMIT 8",
            (user_id,),
        ).fetchall()

        verified_reports = conn.execute(
            """
            SELECT id, location_name, lat, lon, category, description, severity, observed_at, status
            FROM community_reports
            WHERE status = 'Verified'
            ORDER BY observed_at DESC
            LIMIT 6
            """
        ).fetchall()
        verified_count = int(
            conn.execute("SELECT COUNT(*) AS c FROM community_reports WHERE status = 'Verified'").fetchone()["c"]
        )
        pending_count = int(
            conn.execute("SELECT COUNT(*) AS c FROM community_reports WHERE status = 'Pending review'").fetchone()["c"]
        )
        my_reports_count = int(
            conn.execute("SELECT COUNT(*) AS c FROM community_reports WHERE user_id = ?", (user_id,)).fetchone()["c"]
        )

    remaining_budget = round(total_planned_budget - total_actual_expenses, 2)
    utilization_pct = round((total_actual_expenses / total_planned_budget) * 100.0, 2) if total_planned_budget > 0 else 0.0
    notifs = list_notifications(user_id, unread_only=False)

    return {
        "travel_overview": {
            "total_trips": len(trips),
            "upcoming_trips": len(upcoming),
            "completed_trips": len(completed),
            "saved_itineraries": len(itinerary_rows),
        },
        "financial_overview": {
            "total_planned_budget": round(total_planned_budget, 2),
            "total_planned_expenses": round(total_planned_expenses, 2),
            "actual_expenses": round(total_actual_expenses, 2),
            "remaining_budget": remaining_budget,
            "budget_utilization_pct": utilization_pct,
            "budget_count": len(budget_rows),
        },
        "upcoming_trips": upcoming[:6],
        "completed_trips": completed[:6],
        "recent_itineraries": [dict(r) for r in itinerary_rows[:6]],
        "saved_destinations": [dict(r) for r in saved_locs],
        "recent_expenses": [dict(r) for r in recent_expenses_rows],
        "safety_overview": {
            "verified_reports_count": verified_count,
            "pending_reports_count": pending_count,
            "my_reports_count": my_reports_count,
            "verified_reports": [dict(r) for r in verified_reports],
            "active_alerts": [n for n in notifs["items"] if not n["is_read"]][:6],
            "unread_notifications": notifs["unread_count"],
        },
    }

