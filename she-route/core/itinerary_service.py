"""Day-wise itinerary management service backed by SQLite."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from core.constants import ITINERARY_ACTIVITY_TYPES
from core.database import db_session
from core.geo_service import geocode_place
from core.notification_service import create_notification


class ItineraryError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row_to_activity(r) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "itinerary_id": int(r["itinerary_id"]),
        "user_id": int(r["user_id"]),
        "day_number": int(r["day_number"]),
        "activity_date": r["activity_date"] or "",
        "start_time": r["start_time"] or "09:00",
        "end_time": r["end_time"] or "10:00",
        "sort_order": int(r["sort_order"]),
        "activity_type": r["activity_type"],
        "title": r["title"],
        "location_name": r["location_name"] or "",
        "lat": r["lat"],
        "lon": r["lon"],
        "transport_mode": r["transport_mode"] or "",
        "accommodation_name": r["accommodation_name"] or "",
        "estimated_cost": float(r["estimated_cost"] or 0.0),
        "price_source": r["price_source"] or "user_entered",
        "notes": r["notes"] or "",
        "created_at": r["created_at"],
    }


def get_itinerary_for_trip(user_id: int, trip_id: int) -> dict[str, Any]:
    with db_session() as conn:
        trip = conn.execute("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
        if trip is None:
            raise ItineraryError("Trip not found.", 404)
        it_row = conn.execute(
            "SELECT * FROM itineraries WHERE trip_id = ? AND user_id = ?",
            (trip_id, user_id),
        ).fetchone()
        if it_row is None:
            now = _now_iso()
            cur = conn.execute(
                "INSERT INTO itineraries (trip_id, user_id, title, notes, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?)",
                (trip_id, user_id, f"{trip['title']} Itinerary", now, now),
            )
            it_id = int(cur.lastrowid)
            it_row = conn.execute("SELECT * FROM itineraries WHERE id = ?", (it_id,)).fetchone()
        acts = conn.execute(
            """
            SELECT * FROM itinerary_activities
            WHERE itinerary_id = ? AND user_id = ?
            ORDER BY day_number ASC, sort_order ASC, start_time ASC, id ASC
            """,
            (it_row["id"], user_id),
        ).fetchall()

    activities = [_row_to_activity(a) for a in acts]
    num_days = max(int(trip["num_days"]), max((a["day_number"] for a in activities), default=1))
    days_map: dict[int, list[dict[str, Any]]] = {d: [] for d in range(1, num_days + 1)}
    for a in activities:
        days_map.setdefault(a["day_number"], []).append(a)

    return {
        "id": int(it_row["id"]),
        "trip_id": int(it_row["trip_id"]),
        "trip_title": trip["title"],
        "destination_name": trip["destination_name"],
        "departure_date": trip["departure_date"],
        "return_date": trip["return_date"],
        "num_days": num_days,
        "preferred_currency": trip["preferred_currency"],
        "title": it_row["title"],
        "notes": it_row["notes"] or "",
        "total_estimated_cost": round(sum(a["estimated_cost"] for a in activities), 2),
        "activities": activities,
        "days": [
            {
                "day_number": d,
                "date": _day_date(trip["departure_date"], d),
                "total_estimated_cost": round(sum(x["estimated_cost"] for x in days_map[d]), 2),
                "activities": days_map[d],
            }
            for d in sorted(days_map.keys())
        ],
    }


def _day_date(departure_date: str, day_number: int) -> str:
    try:
        return (date.fromisoformat(departure_date) + timedelta(days=day_number - 1)).isoformat()
    except Exception:
        return ""


def update_itinerary_meta(user_id: int, itinerary_id: int, title: str, notes: str) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT trip_id FROM itineraries WHERE id = ? AND user_id = ?",
            (itinerary_id, user_id),
        ).fetchone()
        if row is None:
            raise ItineraryError("Itinerary not found.", 404)
        clean_title = title.strip()
        if not clean_title:
            raise ItineraryError("Itinerary title is required.", 400)
        conn.execute(
            "UPDATE itineraries SET title = ?, notes = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (clean_title, notes.strip(), _now_iso(), itinerary_id, user_id),
        )
        trip_id = int(row["trip_id"])
    return get_itinerary_for_trip(user_id, trip_id)


def add_activity(user_id: int, itinerary_id: int, data: dict[str, Any]) -> dict[str, Any]:
    title = str(data.get("title", "")).strip()
    if not title:
        raise ItineraryError("Activity title is required.", 400)
    day_number = max(1, int(data.get("day_number", 1)))
    activity_type = str(data.get("activity_type", "attraction")).strip().lower()
    if activity_type not in ITINERARY_ACTIVITY_TYPES:
        activity_type = "other"
    estimated_cost = round(float(data.get("estimated_cost", 0.0) or 0.0), 2)
    if estimated_cost < 0:
        raise ItineraryError("Estimated cost cannot be negative.", 400)
    now = _now_iso()

    with db_session() as conn:
        it_row = conn.execute(
            "SELECT i.id, i.trip_id, t.departure_date, t.title AS trip_title FROM itineraries i JOIN trips t ON t.id = i.trip_id WHERE i.id = ? AND i.user_id = ?",
            (itinerary_id, user_id),
        ).fetchone()
        if it_row is None:
            raise ItineraryError("Itinerary not found.", 404)
        max_order_row = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) AS m FROM itinerary_activities WHERE itinerary_id = ? AND day_number = ?",
            (itinerary_id, day_number),
        ).fetchone()
        next_order = int(max_order_row["m"]) + 1
        act_date = str(data.get("activity_date", "")).strip() or _day_date(it_row["departure_date"], day_number)
        loc_name = str(data.get("location_name", "")).strip()
        lat = data.get("lat")
        lon = data.get("lon")
        if (lat is None or lon is None) and loc_name:
            g = geocode_place(loc_name)
            if g["found"]:
                lat, lon = g["lat"], g["lon"]

        conn.execute(
            """
            INSERT INTO itinerary_activities (
                itinerary_id, user_id, day_number, activity_date, start_time, end_time,
                sort_order, activity_type, title, location_name, lat, lon,
                transport_mode, accommodation_name, estimated_cost, price_source, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                itinerary_id,
                user_id,
                day_number,
                act_date,
                str(data.get("start_time", "09:00")).strip(),
                str(data.get("end_time", "10:00")).strip(),
                next_order,
                activity_type,
                title,
                loc_name,
                lat,
                lon,
                str(data.get("transport_mode", "")).strip(),
                str(data.get("accommodation_name", "")).strip(),
                estimated_cost,
                str(data.get("price_source", "user_entered")).strip(),
                str(data.get("notes", "")).strip(),
                now,
            ),
        )
        conn.execute("UPDATE itineraries SET updated_at = ? WHERE id = ?", (now, itinerary_id))
        create_notification(
            user_id=user_id,
            notif_type="itinerary_update",
            title=f"Itinerary updated: {it_row['trip_title']}",
            message=f"Added '{title}' to Day {day_number}.",
            severity="info",
            related_entity_type="itinerary",
            related_entity_id=itinerary_id,
            conn=conn,
        )
        trip_id = int(it_row["trip_id"])
    return get_itinerary_for_trip(user_id, trip_id)


def update_activity(user_id: int, activity_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now = _now_iso()
    with db_session() as conn:
        row = conn.execute(
            "SELECT a.*, i.trip_id FROM itinerary_activities a JOIN itineraries i ON i.id = a.itinerary_id WHERE a.id = ? AND a.user_id = ?",
            (activity_id, user_id),
        ).fetchone()
        if row is None:
            raise ItineraryError("Itinerary activity not found.", 404)
        cur = _row_to_activity(row)
        title = str(data.get("title", cur["title"])).strip()
        if not title:
            raise ItineraryError("Activity title cannot be empty.", 400)
        day_number = max(1, int(data.get("day_number", cur["day_number"])))
        activity_type = str(data.get("activity_type", cur["activity_type"])).strip().lower()
        if activity_type not in ITINERARY_ACTIVITY_TYPES:
            activity_type = cur["activity_type"]
        estimated_cost = round(float(data.get("estimated_cost", cur["estimated_cost"]) or 0.0), 2)
        if estimated_cost < 0:
            raise ItineraryError("Estimated cost cannot be negative.", 400)

        new_loc = str(data.get("location_name", cur["location_name"])).strip()
        loc_changed = new_loc.lower() != cur["location_name"].lower()
        lat = data["lat"] if "lat" in data else (None if loc_changed else cur["lat"])
        lon = data["lon"] if "lon" in data else (None if loc_changed else cur["lon"])
        if (lat is None or lon is None) and new_loc:
            g = geocode_place(new_loc)
            if g["found"]:
                lat, lon = g["lat"], g["lon"]

        conn.execute(
            """
            UPDATE itinerary_activities
            SET day_number = ?, activity_date = ?, start_time = ?, end_time = ?,
                activity_type = ?, title = ?, location_name = ?, lat = ?, lon = ?,
                transport_mode = ?, accommodation_name = ?, estimated_cost = ?, notes = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                day_number,
                str(data.get("activity_date", cur["activity_date"])).strip(),
                str(data.get("start_time", cur["start_time"])).strip(),
                str(data.get("end_time", cur["end_time"])).strip(),
                activity_type,
                title,
                new_loc,
                lat,
                lon,
                str(data.get("transport_mode", cur["transport_mode"])).strip(),
                str(data.get("accommodation_name", cur["accommodation_name"])).strip(),
                estimated_cost,
                str(data.get("notes", cur["notes"])).strip(),
                activity_id,
                user_id,
            ),
        )
        conn.execute("UPDATE itineraries SET updated_at = ? WHERE id = ?", (now, cur["itinerary_id"]))
        trip_id = int(row["trip_id"])
    return get_itinerary_for_trip(user_id, trip_id)


def delete_activity(user_id: int, activity_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT a.itinerary_id, i.trip_id FROM itinerary_activities a JOIN itineraries i ON i.id = a.itinerary_id WHERE a.id = ? AND a.user_id = ?",
            (activity_id, user_id),
        ).fetchone()
        if row is None:
            raise ItineraryError("Itinerary activity not found.", 404)
        conn.execute("DELETE FROM itinerary_activities WHERE id = ? AND user_id = ?", (activity_id, user_id))
        conn.execute("UPDATE itineraries SET updated_at = ? WHERE id = ?", (_now_iso(), row["itinerary_id"]))
        trip_id = int(row["trip_id"])
    return get_itinerary_for_trip(user_id, trip_id)


def reorder_day_activities(user_id: int, itinerary_id: int, day_number: int, ordered_ids: list[int]) -> dict[str, Any]:
    with db_session() as conn:
        it_row = conn.execute(
            "SELECT trip_id FROM itineraries WHERE id = ? AND user_id = ?",
            (itinerary_id, user_id),
        ).fetchone()
        if it_row is None:
            raise ItineraryError("Itinerary not found.", 404)
        for idx, act_id in enumerate(ordered_ids):
            conn.execute(
                "UPDATE itinerary_activities SET sort_order = ?, day_number = ? WHERE id = ? AND itinerary_id = ? AND user_id = ?",
                (idx, day_number, int(act_id), itinerary_id, user_id),
            )
        conn.execute("UPDATE itineraries SET updated_at = ? WHERE id = ?", (_now_iso(), itinerary_id))
        trip_id = int(it_row["trip_id"])
    return get_itinerary_for_trip(user_id, trip_id)

