"""Transport Verification Assistant & Safe Arrival intelligence service backed by SQLite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any

from core import geo_service, safety_ecosystem_service, safety_profile_service
from core.constants import TRANSPORT_VERIFICATION_CHECKLIST, VERIFICATION_TRANSPORT_TYPES
from core.database import db_session
from core.notification_service import create_notification


class TransportArrivalError(ValueError):
    """Raised on validation or ownership failures in Phase 2 endpoints."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_coord(val: Any, min_v: float, max_v: float) -> float | None:
    if val in (None, ""):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError) as exc:
        raise TransportArrivalError("Invalid coordinate value.", 400) from exc
    if not (min_v <= f <= max_v):
        raise TransportArrivalError("Coordinate out of valid bounds.", 400)
    return f


def _normalize_checklist(raw: dict[str, Any] | None) -> dict[str, bool]:
    src = raw if isinstance(raw, dict) else {}
    return {k: bool(src.get(k, False)) for k, _ in TRANSPORT_VERIFICATION_CHECKLIST}


def _serialize_verification(row) -> dict[str, Any]:
    try:
        chk = _normalize_checklist(json.loads(row["checklist_json"] or "{}"))
    except Exception:
        chk = _normalize_checklist({})
    completed_count = sum(1 for v in chk.values() if v)
    return {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "trip_id": int(row["trip_id"]),
        "activity_id": int(row["activity_id"]) if row["activity_id"] is not None else None,
        "transport_type": row["transport_type"],
        "provider_name": row["provider_name"] or "",
        "booking_reference": row["booking_reference"] or "",
        "pickup_location": row["pickup_location"] or "",
        "pickup_lat": row["pickup_lat"],
        "pickup_lon": row["pickup_lon"],
        "dropoff_location": row["dropoff_location"] or "",
        "dropoff_lat": row["dropoff_lat"],
        "dropoff_lon": row["dropoff_lon"],
        "scheduled_departure": row["scheduled_departure"] or "",
        "scheduled_arrival": row["scheduled_arrival"] or "",
        "vehicle_registration": row["vehicle_registration"] or "",
        "driver_name": row["driver_name"] or "",
        "driver_contact": row["driver_contact"] or "",
        "booking_notes": row["booking_notes"] or "",
        "data_source": row["data_source"] or "user_entered",
        "provider_verified": bool(row["provider_verified"]),
        "verification_source_note": (
            "Independent provider integration confirmed."
            if row["provider_verified"]
            else "User-entered / manual record — NOT independently verified by a live transport provider API."
        ),
        "checklist": chk,
        "checklist_completed_count": completed_count,
        "checklist_total_count": len(TRANSPORT_VERIFICATION_CHECKLIST),
        "verification_status": row["verification_status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _serialize_arrival(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "trip_id": int(row["trip_id"]),
        "activity_id": int(row["activity_id"]) if row["activity_id"] is not None else None,
        "destination_name": row["destination_name"],
        "destination_lat": row["destination_lat"],
        "destination_lon": row["destination_lon"],
        "expected_arrival": row["expected_arrival"] or "",
        "estimated_duration_min": row["estimated_duration_min"],
        "arrival_status": row["arrival_status"],
        "confirmed_at": row["confirmed_at"] or "",
        "confirmation_note": row["confirmation_note"] or "",
        "data_source": row["data_source"] or "estimated_route",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _verify_trip_and_activity(conn, user_id: int, trip_id: int, activity_id: int | None = None):
    trip = conn.execute("SELECT * FROM trips WHERE id = ? AND user_id = ?", (int(trip_id), int(user_id))).fetchone()
    if trip is None:
        raise TransportArrivalError("Trip not found.", 404)
    act = None
    if activity_id is not None:
        act = conn.execute(
            """
            SELECT a.* FROM itinerary_activities a
            JOIN itineraries i ON i.id = a.itinerary_id
            WHERE a.id = ? AND i.trip_id = ? AND a.user_id = ?
            """,
            (int(activity_id), int(trip_id), int(user_id)),
        ).fetchone()
        if act is None:
            raise TransportArrivalError("Itinerary activity not found for this trip.", 404)
    return trip, act


def list_transport_verifications(user_id: int, trip_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        _verify_trip_and_activity(conn, user_id, trip_id)
        rows = conn.execute(
            """
            SELECT * FROM transport_verifications
            WHERE trip_id = ? AND user_id = ?
            ORDER BY COALESCE(activity_id, 0) ASC, id DESC
            """,
            (int(trip_id), int(user_id)),
        ).fetchall()
    return [_serialize_verification(r) for r in rows]


def upsert_transport_verification(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    if "trip_id" not in data:
        raise TransportArrivalError("trip_id is required.", 400)
    trip_id = int(data["trip_id"])
    activity_id = int(data["activity_id"]) if data.get("activity_id") not in (None, "") else None
    verif_id = int(data["id"]) if data.get("id") not in (None, "") else None

    t_type = str(data.get("transport_type") or "Taxi / Cab").strip()
    if t_type not in VERIFICATION_TRANSPORT_TYPES:
        raise TransportArrivalError(
            f"transport_type must be one of: {', '.join(VERIFICATION_TRANSPORT_TYPES)}.",
            400,
        )

    p_lat = _clean_coord(data.get("pickup_lat"), -90.0, 90.0)
    p_lon = _clean_coord(data.get("pickup_lon"), -180.0, 180.0)
    d_lat = _clean_coord(data.get("dropoff_lat"), -90.0, 90.0)
    d_lon = _clean_coord(data.get("dropoff_lon"), -180.0, 180.0)

    provider_name = str(data.get("provider_name") or "").strip()
    booking_reference = str(data.get("booking_reference") or "").strip()
    pickup_location = str(data.get("pickup_location") or "").strip()
    dropoff_location = str(data.get("dropoff_location") or "").strip()
    scheduled_departure = str(data.get("scheduled_departure") or "").strip()
    scheduled_arrival = str(data.get("scheduled_arrival") or "").strip()
    vehicle_registration = str(data.get("vehicle_registration") or "").strip()
    driver_name = str(data.get("driver_name") or "").strip()
    driver_contact = str(data.get("driver_contact") or "").strip()
    booking_notes = str(data.get("booking_notes") or "").strip()

    if not any([provider_name, booking_reference, pickup_location, dropoff_location, vehicle_registration, driver_name]):
        raise TransportArrivalError("Enter provider, booking reference, pickup/drop-off, or vehicle details.", 400)

    checklist = _normalize_checklist(data.get("checklist"))
    req_status = str(data.get("verification_status") or "").strip()
    if req_status == "discrepancy_flagged":
        status = "discrepancy_flagged"
    elif all(checklist.values()):
        status = "checklist_completed"
    else:
        status = "pending"

    # Never falsely mark as provider_verified without an actual live integration
    data_source = "estimated_plan" if data.get("data_source") == "estimated_plan" else "user_entered"
    provider_verified = 0
    now = _now_iso()

    with db_session() as conn:
        trip, act = _verify_trip_and_activity(conn, user_id, trip_id, activity_id)
        if not pickup_location:
            pickup_location = trip["origin_name"]
            if p_lat is None and trip["origin_lat"] is not None:
                p_lat, p_lon = float(trip["origin_lat"]), float(trip["origin_lon"])
        if not dropoff_location:
            dropoff_location = (act["location_name"] or act["title"]) if act else trip["destination_name"]
            if d_lat is None and act and act["lat"] is not None:
                d_lat, d_lon = float(act["lat"]), float(act["lon"])
            elif d_lat is None and trip["destination_lat"] is not None:
                d_lat, d_lon = float(trip["destination_lat"]), float(trip["destination_lon"])

        existing = None
        if verif_id is not None:
            existing = conn.execute(
                "SELECT * FROM transport_verifications WHERE id = ? AND user_id = ?",
                (verif_id, user_id),
            ).fetchone()
            if existing is None:
                raise TransportArrivalError("Transport verification record not found.", 404)
        elif activity_id is not None:
            existing = conn.execute(
                "SELECT * FROM transport_verifications WHERE trip_id = ? AND activity_id = ? AND user_id = ?",
                (trip_id, activity_id, user_id),
            ).fetchone()

        if existing is not None:
            conn.execute(
                """
                UPDATE transport_verifications
                SET activity_id = ?, transport_type = ?, provider_name = ?, booking_reference = ?,
                    pickup_location = ?, pickup_lat = ?, pickup_lon = ?,
                    dropoff_location = ?, dropoff_lat = ?, dropoff_lon = ?,
                    scheduled_departure = ?, scheduled_arrival = ?, vehicle_registration = ?,
                    driver_name = ?, driver_contact = ?, booking_notes = ?,
                    data_source = ?, provider_verified = ?, checklist_json = ?,
                    verification_status = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    activity_id, t_type, provider_name, booking_reference,
                    pickup_location, p_lat, p_lon, dropoff_location, d_lat, d_lon,
                    scheduled_departure, scheduled_arrival, vehicle_registration,
                    driver_name, driver_contact, booking_notes,
                    data_source, provider_verified, json.dumps(checklist), status, now,
                    int(existing["id"]), user_id,
                ),
            )
            vid = int(existing["id"])
        else:
            cur = conn.execute(
                """
                INSERT INTO transport_verifications (
                    user_id, trip_id, activity_id, transport_type, provider_name, booking_reference,
                    pickup_location, pickup_lat, pickup_lon, dropoff_location, dropoff_lat, dropoff_lon,
                    scheduled_departure, scheduled_arrival, vehicle_registration, driver_name, driver_contact,
                    booking_notes, data_source, provider_verified, checklist_json, verification_status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id, trip_id, activity_id, t_type, provider_name, booking_reference,
                    pickup_location, p_lat, p_lon, dropoff_location, d_lat, d_lon,
                    scheduled_departure, scheduled_arrival, vehicle_registration, driver_name, driver_contact,
                    booking_notes, data_source, provider_verified, json.dumps(checklist), status,
                    now, now,
                ),
            )
            vid = int(cur.lastrowid)

        if status == "discrepancy_flagged":
            create_notification(
                user_id=user_id,
                notif_type="itinerary_update",
                title=f"Transport discrepancy flagged ({t_type})",
                message=f"Trip '{trip['title']}' transport check flagged a discrepancy for {dropoff_location}. Verify before boarding.",
                severity="warning",
                related_entity_type="transport_verification",
                related_entity_id=vid,
                dedupe_key=f"tr_flag:{vid}:{now[:16]}",
                conn=conn,
            )

        row = conn.execute(
            "SELECT * FROM transport_verifications WHERE id = ? AND user_id = ?",
            (vid, user_id),
        ).fetchone()
    return _serialize_verification(row)


def update_transport_verification_by_id(user_id: int, verif_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM transport_verifications WHERE id = ? AND user_id = ?",
            (int(verif_id), int(user_id)),
        ).fetchone()
        if row is None:
            raise TransportArrivalError("Transport verification record not found.", 404)
    merged = {**_serialize_verification(row), **data, "id": int(verif_id), "trip_id": int(row["trip_id"])}
    return upsert_transport_verification(user_id, merged)


def delete_transport_verification(user_id: int, verif_id: int) -> None:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM transport_verifications WHERE id = ? AND user_id = ?",
            (int(verif_id), int(user_id)),
        )
        if cur.rowcount == 0:
            raise TransportArrivalError("Transport verification record not found.", 404)


def _lookup_plan_venue_hours(conn, user_id: int, trip_id: int, target_name: str) -> tuple[str, str]:
    """Return (opening_hours, source_note) if found in saved trip_plans."""
    row = conn.execute(
        "SELECT plan_json FROM trip_plans WHERE trip_id = ? AND user_id = ?",
        (int(trip_id), int(user_id)),
    ).fetchone()
    if row is None or not target_name:
        return "", ""
    try:
        plan = json.loads(row["plan_json"] or "{}")
    except Exception:
        return "", ""
    tl = target_name.strip().lower()
    for a in plan.get("attractions", []) or []:
        if tl in str(a.get("name", "")).lower() or str(a.get("name", "")).lower() in tl:
            return str(a.get("opening_hours") or ""), str(a.get("source") or "OpenStreetMap")
    for r in (plan.get("dining") or {}).get("restaurants", []) or []:
        if tl in str(r.get("name", "")).lower() or str(r.get("name", "")).lower() in tl:
            return str(r.get("opening_hours") or ""), str(r.get("source") or "OpenStreetMap")
    for h in (plan.get("accommodation") or {}).get("options", []) or []:
        if tl in str(h.get("name", "")).lower() or str(h.get("name", "")).lower() in tl:
            tags = h.get("osm_tags") or {}
            return str(tags.get("opening_hours") or ""), str(h.get("source") or "OpenStreetMap")
    return "", ""


def confirm_safe_arrival(
    user_id: int,
    trip_id: int,
    activity_id: int | None = None,
    destination_name: str = "",
    lat: float | None = None,
    lon: float | None = None,
    arrival_status: str = "arrived_confirmed",
    confirmation_note: str = "",
    expected_arrival: str = "",
    estimated_duration_min: float | None = None,
) -> dict[str, Any]:
    if arrival_status not in ("awaiting_arrival", "arrived_confirmed", "delayed_or_assisted"):
        raise TransportArrivalError("Invalid arrival_status.", 400)
    d_lat = _clean_coord(lat, -90.0, 90.0)
    d_lon = _clean_coord(lon, -180.0, 180.0)
    now = _now_iso()

    with db_session() as conn:
        trip, act = _verify_trip_and_activity(conn, user_id, trip_id, activity_id)
        dest_name = str(destination_name or "").strip() or (
            (act["location_name"] or act["title"]) if act else trip["destination_name"]
        )
        if d_lat is None and act and act["lat"] is not None:
            d_lat, d_lon = float(act["lat"]), float(act["lon"])
        elif d_lat is None and trip["destination_lat"] is not None:
            d_lat, d_lon = float(trip["destination_lat"]), float(trip["destination_lon"])

        if activity_id is not None:
            existing = conn.execute(
                "SELECT * FROM arrival_confirmations WHERE trip_id = ? AND activity_id = ? AND user_id = ?",
                (int(trip_id), int(activity_id), int(user_id)),
            ).fetchone()
        else:
            existing = conn.execute(
                "SELECT * FROM arrival_confirmations WHERE trip_id = ? AND activity_id IS NULL AND user_id = ?",
                (int(trip_id), int(user_id)),
            ).fetchone()

        conf_at = now if arrival_status == "arrived_confirmed" else ""
        if existing is not None:
            conn.execute(
                """
                UPDATE arrival_confirmations
                SET destination_name = ?, destination_lat = ?, destination_lon = ?,
                    expected_arrival = COALESCE(NULLIF(?, ''), expected_arrival),
                    estimated_duration_min = COALESCE(?, estimated_duration_min),
                    arrival_status = ?, confirmed_at = ?, confirmation_note = ?,
                    data_source = 'user_confirmed', updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    dest_name, d_lat, d_lon, expected_arrival, estimated_duration_min,
                    arrival_status, conf_at, confirmation_note.strip(), now,
                    int(existing["id"]), int(user_id),
                ),
            )
            aid = int(existing["id"])
        else:
            cur = conn.execute(
                """
                INSERT INTO arrival_confirmations (
                    user_id, trip_id, activity_id, destination_name, destination_lat, destination_lon,
                    expected_arrival, estimated_duration_min, arrival_status, confirmed_at,
                    confirmation_note, data_source, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'user_confirmed', ?, ?)
                """,
                (
                    user_id, trip_id, activity_id, dest_name, d_lat, d_lon,
                    expected_arrival, estimated_duration_min, arrival_status, conf_at,
                    confirmation_note.strip(), now, now,
                ),
            )
            aid = int(cur.lastrowid)

        if arrival_status == "delayed_or_assisted":
            create_notification(
                user_id=user_id,
                notif_type="upcoming_trip",
                title=f"Safe Arrival alert: {dest_name}",
                message=f"Arrival marked delayed/needs assistance for '{dest_name}'. Inspect nearby SafeZones and trusted contacts.",
                severity="warning",
                related_entity_type="arrival_confirmation",
                related_entity_id=aid,
                dedupe_key=f"arr_delay:{aid}:{now[:16]}",
                conn=conn,
            )

        saved = conn.execute(
            "SELECT * FROM arrival_confirmations WHERE id = ? AND user_id = ?",
            (aid, user_id),
        ).fetchone()
    return _serialize_arrival(saved)


def assess_safe_arrival(
    user_id: int,
    trip_id: int,
    activity_id: int | None = None,
    target_name: str = "",
    lat: float | None = None,
    lon: float | None = None,
    origin_lat: float | None = None,
    origin_lon: float | None = None,
    expected_arrival: str = "",
    radius_m: int = 1200,
) -> dict[str, Any]:
    """
    Evaluate Safe Arrival evidence for a trip destination or itinerary stop:
    route ETA, destination hours (if mapped), nearby police/medical/pharmacy/transit/assistance,
    final walking-segment lighting tags, explicit missing/outdated warnings, and user arrival status.
    """
    rad = max(500, min(3000, int(radius_m)))
    with db_session() as conn:
        trip, act = _verify_trip_and_activity(conn, user_id, trip_id, activity_id)
        dest_name = str(target_name or "").strip() or (
            (act["location_name"] or act["title"]) if act else trip["destination_name"]
        )
        dst_lat = _clean_coord(lat, -90.0, 90.0)
        dst_lon = _clean_coord(lon, -180.0, 180.0)
        if dst_lat is None and act and act["lat"] is not None:
            dst_lat, dst_lon = float(act["lat"]), float(act["lon"])
        elif dst_lat is None and trip["destination_lat"] is not None:
            dst_lat, dst_lon = float(trip["destination_lat"]), float(trip["destination_lon"])

        src_lat = _clean_coord(origin_lat, -90.0, 90.0)
        src_lon = _clean_coord(origin_lon, -180.0, 180.0)
        if src_lat is None and trip["origin_lat"] is not None:
            src_lat, src_lon = float(trip["origin_lat"]), float(trip["origin_lon"])

        verif_row = conn.execute(
            """
            SELECT * FROM transport_verifications
            WHERE trip_id = ? AND user_id = ? AND (? IS NULL AND activity_id IS NULL OR activity_id = ?)
            ORDER BY id DESC LIMIT 1
            """,
            (int(trip_id), int(user_id), activity_id, activity_id),
        ).fetchone()

        arr_row = conn.execute(
            """
            SELECT * FROM arrival_confirmations
            WHERE trip_id = ? AND user_id = ? AND (? IS NULL AND activity_id IS NULL OR activity_id = ?)
            ORDER BY id DESC LIMIT 1
            """,
            (int(trip_id), int(user_id), activity_id, activity_id),
        ).fetchone()

        opening_hours, hours_source = _lookup_plan_venue_hours(conn, user_id, trip_id, dest_name)

    verif = _serialize_verification(verif_row) if verif_row else None
    arr_conf = _serialize_arrival(arr_row) if arr_row else None

    if verif and verif.get("pickup_lat") is not None and verif.get("pickup_lon") is not None:
        src_lat, src_lon = float(verif["pickup_lat"]), float(verif["pickup_lon"])
    if verif and verif.get("dropoff_lat") is not None and verif.get("dropoff_lon") is not None:
        dst_lat, dst_lon = float(verif["dropoff_lat"]), float(verif["dropoff_lon"])

    warnings_list: list[str] = []
    eta_source = "unavailable"
    est_duration_min: float | None = None
    route_distance_km: float | None = None
    route_is_cached = False
    exp_arr_str = str(expected_arrival or "").strip()

    if not exp_arr_str and verif and verif.get("scheduled_arrival"):
        exp_arr_str = verif["scheduled_arrival"]
        eta_source = "user_entered_transport_schedule"
    elif not exp_arr_str and act and act["end_time"]:
        day_pref = f"{act['activity_date']} " if act["activity_date"] else ""
        exp_arr_str = f"{day_pref}{act['start_time']} (scheduled arrival/start)"
        eta_source = "itinerary_schedule"

    if src_lat is not None and src_lon is not None and dst_lat is not None and dst_lon is not None:
        r_res = geo_service.compute_routes(src_lat, src_lon, dst_lat, dst_lon, include_safety=False)
        if r_res.get("available") and r_res.get("recommended_route"):
            rec = r_res["recommended_route"]
            est_duration_min = float(rec["duration_min"])
            route_distance_km = float(rec["distance_km"])
            route_is_cached = bool(r_res.get("route_is_cached"))
            if not exp_arr_str:
                eta_utc = (datetime.now(timezone.utc) + timedelta(minutes=est_duration_min)).isoformat(timespec="minutes")
                exp_arr_str = f"Est. +{int(round(est_duration_min))} min ({eta_utc} if departing now)"
                eta_source = "cached_osrm_route" if route_is_cached else "estimated_osrm_route"
        else:
            warnings_list.append(f"Road travel-time estimate unavailable ({r_res.get('error') or 'OSRM offline'}).")
    else:
        warnings_list.append("Origin or destination coordinates missing — road ETA cannot be calculated.")

    if not opening_hours:
        warnings_list.append("Destination opening hours not verified in OpenStreetMap — verify operating status locally.")

    if dst_lat is None or dst_lon is None:
        warnings_list.append("Destination coordinates unavailable — SafeZone and lighting evidence could not be queried.")
        sz_data: dict[str, Any] = {
            "data_status": "unavailable",
            "facility_lookup_status": "unavailable",
            "is_cached": False,
            "retrieved_at": _now_iso(),
            "police_stations": [],
            "medical_and_pharmacies": [],
            "assistance_centres": [],
            "transport_hubs": [],
            "lighting": {"status": "unavailable", "error": "Destination coordinates missing"},
        }
    else:
        sz_data = safety_ecosystem_service.discover_safezones(
            dst_lat,
            dst_lon,
            radius_m=rad,
            origin_lat=src_lat,
            origin_lon=src_lon,
        )
        if sz_data.get("is_cached"):
            warnings_list.append(
                f"Using cached OpenStreetMap facility snapshot last retrieved {str(sz_data.get('retrieved_at') or '')[:19]} UTC — verify live status on arrival."
            )
        elif sz_data.get("data_status") in ("unavailable", "partial") and not sz_data.get("police_stations") and not sz_data.get("medical_and_pharmacies"):
            warnings_list.append(
                f"External facility lookup was incomplete or timed out ({sz_data.get('overpass_error') or 'unavailable'})."
            )

    lit = sz_data.get("lighting") or {}
    if lit.get("status") in ("available", "cached"):
        lit_summary = f"{lit['lit_pct_of_tagged']}% lit across {lit['tagged_ways']} tagged road way(s) within {lit.get('radius_m', 600)} m" + (
            " (cached)" if lit.get("is_cached") else ""
        )
    elif lit.get("status") == "no_tagged_ways":
        lit_summary = f"No OSM `lit`-tagged ways found within {lit.get('radius_m', 600)} m for the final walking segment (unmapped ≠ unlit)."
        warnings_list.append("Final walking-segment lighting (`lit` tags) is not mapped in OpenStreetMap — check street lighting visually on arrival.")
    else:
        lit_summary = f"Lighting evidence unavailable ({lit.get('error') or 'Overpass timeout'})."
        warnings_list.append("Final walking-segment street lighting lookup is unavailable (not assumed unlit).")

    if not verif:
        warnings_list.append("No transport verification record saved for this leg yet.")

    med_items = sz_data.get("medical_and_pharmacies", [])
    hospitals = [m for m in med_items if m.get("category") in ("Hospital", "Clinic")]
    pharmacies = [m for m in med_items if m.get("category") == "Pharmacy"]

    sp = safety_profile_service.get_safety_profile(user_id)
    return {
        "trip_id": trip_id,
        "activity_id": activity_id,
        "destination": {
            "name": dest_name,
            "lat": dst_lat,
            "lon": dst_lon,
            "opening_hours": opening_hours or "Not listed / unverified",
            "hours_source": hours_source or "Unverified",
        },
        "eta": {
            "expected_arrival": exp_arr_str or "Not specified",
            "eta_source": eta_source,
            "estimated_duration_min": est_duration_min,
            "route_distance_km": route_distance_km,
            "route_is_cached": route_is_cached,
        },
        "nearby_safety": {
            "radius_m": rad,
            "data_status": sz_data.get("data_status", "unavailable"),
            "facility_lookup_status": sz_data.get("facility_lookup_status", "unavailable"),
            "is_cached": bool(sz_data.get("is_cached")),
            "retrieved_at": sz_data.get("retrieved_at"),
            "police_stations": sz_data.get("police_stations", [])[:6],
            "hospitals": hospitals[:6],
            "pharmacies": pharmacies[:6],
            "public_transport": sz_data.get("transport_hubs", [])[:6],
            "assistance_centres": sz_data.get("assistance_centres", [])[:6],
        },
        "final_segment_lighting": {
            "status": lit.get("status", "unavailable"),
            "lit_pct_of_tagged": lit.get("lit_pct_of_tagged"),
            "summary": lit_summary,
        },
        "warnings": warnings_list,
        "arrival_confirmation": arr_conf or {
            "arrival_status": "awaiting_arrival",
            "confirmed_at": "",
            "confirmation_note": "",
        },
        "transport_verification": verif,
        # Structured payload prepared cleanly for Phase 3 Journey Guardian reuse
        "guardian_context": {
            "trip_id": trip_id,
            "activity_id": activity_id,
            "pickup_coords": {"lat": src_lat, "lon": src_lon} if src_lat is not None and src_lon is not None else None,
            "dropoff_coords": {"lat": dst_lat, "lon": dst_lon} if dst_lat is not None and dst_lon is not None else None,
            "expected_arrival": exp_arr_str,
            "arrival_status": (arr_conf or {}).get("arrival_status", "awaiting_arrival"),
            "trusted_contacts_count": len(sp.get("trusted_contacts") or []),
            "checkin_interval_minutes": sp.get("checkin_interval_minutes", 60),
        },
        "disclaimer": (
            "Safe Arrival aggregates available route estimates, OpenStreetMap facilities, and lighting tags. "
            "It never declares a destination automatically safe."
        ),
    }


def get_trip_arrival_and_guardian_readiness(user_id: int, trip_id: int) -> dict[str, Any]:
    with db_session() as conn:
        trip, _ = _verify_trip_and_activity(conn, user_id, trip_id)
        verifs = conn.execute(
            "SELECT * FROM transport_verifications WHERE trip_id = ? AND user_id = ? ORDER BY COALESCE(activity_id, 0) ASC, id DESC",
            (int(trip_id), int(user_id)),
        ).fetchall()
        arrs = conn.execute(
            "SELECT * FROM arrival_confirmations WHERE trip_id = ? AND user_id = ? ORDER BY COALESCE(activity_id, 0) ASC, id DESC",
            (int(trip_id), int(user_id)),
        ).fetchall()
    sp = safety_profile_service.get_safety_profile(user_id)
    return {
        "trip_id": int(trip_id),
        "origin_coords": {"lat": trip["origin_lat"], "lon": trip["origin_lon"]} if trip["origin_lat"] is not None else None,
        "destination_coords": {"lat": trip["destination_lat"], "lon": trip["destination_lon"]} if trip["destination_lat"] is not None else None,
        "transport_verifications": [_serialize_verification(v) for v in verifs],
        "arrival_confirmations": [_serialize_arrival(a) for a in arrs],
        "trusted_contacts": sp.get("trusted_contacts", []),
    }
