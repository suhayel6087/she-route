"""Phase 3 Journey Guardian, Timed Check-Ins, and Trusted-Contact Location Sharing service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import secrets
from typing import Any

from core import geo_service, safety_profile_service, transport_arrival_service
from core.constants import (
    DEFAULT_EMERGENCY_MESSAGE_TEMPLATE,
    GUARDIAN_DEVIATION_THRESHOLD_M,
    GUARDIAN_PING_SOURCES,
    GUARDIAN_STOP_DISTANCE_M,
    GUARDIAN_STOP_THRESHOLD_MINUTES,
)
from core.database import db_session
from core.notification_service import create_notification

PLATFORM_CAPABILITY_DISCLOSURE = {
    "current_environment": "Streamlit Web + Starlette REST API (Local/Server SQLite)",
    "supported_now": [
        "Traveler-initiated Guardian monitoring session with configurable check-in timer",
        "Manual coordinate / checkpoint check-in and open-tab session position updates",
        "Route deviation & stationary stop calculation when an active OSRM road route and coordinate pings exist",
        "Tokenized, time-limited, immediately revocable read-only share links respecting privacy flags",
        "Internal SQLite escalation logs and in-app notifications when check-ins are missed or help is requested",
    ],
    "future_native_android_required": [
        "Continuous background OS-level GPS tracking while screen is locked or app is backgrounded",
        "Carrier SMS gateway / WhatsApp / FCM push notifications dispatched externally without an open app session",
        "Hardware lock-screen SOS triggers and background wake-locks",
    ],
    "honesty_note": (
        "Escalation entries and notifications logged here are recorded internally in SQLite; "
        "no external SMS, phone call, or push notification is transmitted unless an external messaging gateway is configured."
    ),
}


class GuardianError(ValueError):
    """Domain error with explicit HTTP status code for Guardian endpoints."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_dt().isoformat(timespec="seconds")


def _parse_dt(val: str | None) -> datetime | None:
    raw = str(val or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _clean_coord(val: Any, min_v: float, max_v: float) -> float | None:
    if val in (None, ""):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError) as exc:
        raise GuardianError("Invalid latitude or longitude coordinate.", 400) from exc
    if not (min_v <= f <= max_v):
        raise GuardianError("Coordinate out of valid range.", 400)
    return f


def _sanitize_route_coords(raw: Any) -> list[list[float]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return []
    clean: list[list[float]] = []
    for pt in raw or []:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            continue
        try:
            lat_f, lon_f = float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            continue
        if -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0:
            clean.append([round(lat_f, 6), round(lon_f, 6)])
    return clean


def _require_owned_session(conn, user_id: int, session_id: int):
    row = conn.execute(
        "SELECT * FROM guardian_sessions WHERE id = ? AND user_id = ?",
        (int(session_id), int(user_id)),
    ).fetchone()
    if not row:
        raise GuardianError("Guardian session not found.", 404)
    return row


def _verify_trip(conn, user_id: int, trip_id: int):
    row = conn.execute(
        "SELECT id, title, origin_name, origin_lat, origin_lon, destination_name, destination_lat, destination_lon, "
        "departure_date, return_date FROM trips WHERE id = ? AND user_id = ?",
        (int(trip_id), int(user_id)),
    ).fetchone()
    if not row:
        raise GuardianError("Trip not found.", 404)
    return row


def _resolve_authorized_contacts(
    safety_profile: dict[str, Any],
    selected_contact_ids: list[int] | None,
    share_requested: bool,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Filter user's trusted contacts cleanly, validating ownership and live-location permissions."""
    all_contacts = safety_profile.get("trusted_contacts") or []
    by_id = {int(c["id"]): c for c in all_contacts}
    warnings: list[str] = []

    if selected_contact_ids is not None:
        cleaned_ids: list[int] = []
        for raw_cid in selected_contact_ids:
            try:
                cid = int(raw_cid)
            except (TypeError, ValueError) as exc:
                raise GuardianError("Invalid trusted contact ID.", 400) from exc
            if cid not in by_id:
                raise GuardianError(f"Trusted contact {cid} not found for this account.", 404)
            if cid not in cleaned_ids:
                cleaned_ids.append(cid)
        candidates = [by_id[cid] for cid in cleaned_ids]
    else:
        candidates = [c for c in all_contacts if c.get("allow_live_location")]

    if not share_requested:
        return [], warnings

    authorized: list[dict[str, Any]] = []
    for c in candidates:
        if not c.get("allow_live_location"):
            warnings.append(
                f"Contact '{c['name']}' does not have live location permission enabled in Personal Safety Profile and was excluded from sharing."
            )
            continue
        authorized.append(c)

    if selected_contact_ids and not authorized:
        raise GuardianError(
            "None of the selected trusted contacts have 'Allow live location sharing' enabled in your Safety Profile.",
            400,
        )
    return authorized, warnings


def _render_emergency_message(
    safety_profile: dict[str, Any],
    traveler_name: str,
    location_label: str,
    lat: float | None,
    lon: float | None,
    timestamp: str,
) -> str:
    tpl = str(safety_profile.get("emergency_message_template") or DEFAULT_EMERGENCY_MESSAGE_TEMPLATE).strip()
    coords_url = (
        f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=16/{lat:.5f}/{lon:.5f}"
        if lat is not None and lon is not None
        else "Coordinates unavailable"
    )
    loc = location_label or (f"{lat:.5f}, {lon:.5f}" if lat is not None and lon is not None else "Unknown location")
    try:
        return tpl.format(
            traveler_name=traveler_name or "SHE-Route Traveler",
            location=loc,
            coords_url=coords_url,
            timestamp=timestamp,
        )
    except Exception:
        return f"SHE-Route Alert ({traveler_name or 'Traveler'}): Check-in escalation at {loc} ({coords_url}) [{timestamp}]."


def _create_escalation_record(
    conn,
    session_row,
    escalation_type: str,
    severity: str,
    message: str,
    due_window_key: str = "",
) -> dict[str, Any]:
    uid = int(session_row["user_id"])
    sid = int(session_row["id"])
    now = _now_iso()

    if due_window_key:
        existing = conn.execute(
            "SELECT * FROM guardian_escalations WHERE session_id = ? AND due_window_key = ?",
            (sid, due_window_key),
        ).fetchone()
        if existing:
            return _serialize_escalation(existing)

    safety_profile = safety_profile_service.get_safety_profile(uid)
    user_row = conn.execute("SELECT full_name FROM users WHERE id = ?", (uid,)).fetchone()
    traveler_name = user_row["full_name"] if user_row else "SHE-Route Traveler"

    try:
        auth_ids = [int(x) for x in json.loads(session_row["authorized_contact_ids_json"] or "[]")]
    except Exception:
        auth_ids = []

    recipients = []
    for c in safety_profile.get("trusted_contacts") or []:
        if (not auth_ids and c.get("notify_on_sos")) or (int(c["id"]) in auth_ids):
            recipients.append({
                "id": int(c["id"]),
                "name": c["name"],
                "relationship": c.get("relationship", ""),
                "phone": c.get("phone", ""),
                "email": c.get("email", ""),
                "notify_on_sos": bool(c.get("notify_on_sos")),
                "allow_live_location": bool(c.get("allow_live_location")),
            })

    rendered_msg = _render_emergency_message(
        safety_profile,
        traveler_name,
        session_row["last_location_label"] or session_row["origin_name"] or session_row["session_label"],
        session_row["last_lat"],
        session_row["last_lon"],
        now,
    )
    full_msg = f"{message} Draft contact message: {rendered_msg}"
    delivery_status = "logged_in_app_external_sms_not_configured"

    cur = conn.execute(
        """
        INSERT INTO guardian_escalations (
            session_id, user_id, escalation_type, severity, message,
            recipients_snapshot_json, delivery_status, due_window_key, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sid,
            uid,
            escalation_type,
            severity,
            full_msg,
            json.dumps(recipients),
            delivery_status,
            due_window_key,
            now,
        ),
    )

    # Note: SQLite notifications.notif_type CHECK constraint allows
    # ('upcoming_trip', 'budget_warning', 'report_status', 'itinerary_update').
    create_notification(
        user_id=uid,
        notif_type="upcoming_trip",
        title=f"Journey Guardian: {escalation_type.replace('_', ' ').title()}",
        message=full_msg[:380],
        severity=severity if severity in ("info", "warning", "critical") else "warning",
        related_entity_type="guardian_session",
        related_entity_id=sid,
        dedupe_key=due_window_key or f"guardian_{sid}_{escalation_type}_{cur.lastrowid}",
        conn=conn,
    )

    row = conn.execute("SELECT * FROM guardian_escalations WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _serialize_escalation(row)


def _evaluate_overdue_checkin(conn, session_row) -> dict[str, Any] | None:
    if session_row["status"] != "active":
        return None
    due_dt = _parse_dt(session_row["next_checkin_due_at"])
    if not due_dt:
        return None
    now_dt = _now_dt()
    if now_dt <= due_dt:
        return None
    overdue_min = round((now_dt - due_dt).total_seconds() / 60.0, 1)
    due_key = f"missed_checkin_{session_row['id']}_{session_row['next_checkin_due_at']}"
    return _create_escalation_record(
        conn,
        session_row,
        escalation_type="missed_checkin",
        severity="critical",
        message=(
            f"Scheduled check-in overdue by {overdue_min} min (due {session_row['next_checkin_due_at']}). "
            "Internal alert logged; automatic external SMS/push requires future gateway integration."
        ),
        due_window_key=due_key,
    )


def _serialize_ping(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "session_id": int(row["session_id"]),
        "lat": float(row["lat"]),
        "lon": float(row["lon"]),
        "accuracy_m": float(row["accuracy_m"]) if row["accuracy_m"] is not None else None,
        "location_label": row["location_label"] or "",
        "source": row["source"],
        "deviation_distance_m": float(row["deviation_distance_m"]) if row["deviation_distance_m"] is not None else None,
        "is_route_deviation": bool(row["is_route_deviation"]),
        "unexpected_stop_minutes": float(row["unexpected_stop_minutes"] or 0.0),
        "is_unexpected_stop": bool(row["is_unexpected_stop"]),
        "recorded_at": row["recorded_at"],
    }


def _serialize_checkin(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "session_id": int(row["session_id"]),
        "status": row["status"],
        "note": row["note"] or "",
        "lat": float(row["lat"]) if row["lat"] is not None else None,
        "lon": float(row["lon"]) if row["lon"] is not None else None,
        "created_at": row["created_at"],
    }


def _serialize_share_link(row) -> dict[str, Any]:
    exp_dt = _parse_dt(row["expires_at"])
    is_expired = bool(exp_dt and _now_dt() > exp_dt)
    is_revoked = bool(not row["is_active"] or row["revoked_at"])
    return {
        "id": int(row["id"]),
        "session_id": int(row["session_id"]),
        "trusted_contact_id": int(row["trusted_contact_id"]) if row["trusted_contact_id"] is not None else None,
        "share_token": row["share_token"],
        "label": row["label"] or "",
        "include_live_coords": bool(row["include_live_coords"]),
        "include_itinerary": bool(row["include_itinerary"]),
        "is_active": bool(row["is_active"]) and not is_expired and not is_revoked,
        "is_expired": is_expired,
        "is_revoked": is_revoked,
        "expires_at": row["expires_at"],
        "revoked_at": row["revoked_at"] or "",
        "created_at": row["created_at"],
    }


def _serialize_escalation(row) -> dict[str, Any]:
    try:
        recs = json.loads(row["recipients_snapshot_json"] or "[]")
    except Exception:
        recs = []
    return {
        "id": int(row["id"]),
        "session_id": int(row["session_id"]),
        "escalation_type": row["escalation_type"],
        "severity": row["severity"],
        "message": row["message"],
        "recipients": recs,
        "delivery_status": row["delivery_status"],
        "delivery_note": "Logged in SQLite & in-app notifications only; no external SMS/push transmitted.",
        "due_window_key": row["due_window_key"] or "",
        "created_at": row["created_at"],
    }


def _compute_progress(session_row) -> dict[str, Any]:
    d_lat = session_row["destination_lat"]
    d_lon = session_row["destination_lon"]
    c_lat = session_row["last_lat"] if session_row["last_lat"] is not None else session_row["origin_lat"]
    c_lon = session_row["last_lon"] if session_row["last_lon"] is not None else session_row["origin_lon"]
    o_lat = session_row["origin_lat"]
    o_lon = session_row["origin_lon"]

    remaining_km = None
    estimated_eta_min = None
    progress_pct = None
    if c_lat is not None and c_lon is not None and d_lat is not None and d_lon is not None:
        remaining_km = round(geo_service.haversine_km(float(c_lat), float(c_lon), float(d_lat), float(d_lon)), 2)
        estimated_eta_min = round(max(1.0, (remaining_km / 35.0) * 60.0), 1) if remaining_km > 0.05 else 0.0
        if o_lat is not None and o_lon is not None:
            total_km = geo_service.haversine_km(float(o_lat), float(o_lon), float(d_lat), float(d_lon))
            if total_km > 0.1:
                progress_pct = round(max(0.0, min(100.0, ((total_km - remaining_km) / total_km) * 100.0)), 1)

    due_dt = _parse_dt(session_row["next_checkin_due_at"])
    is_overdue = False
    overdue_minutes = 0.0
    due_in_minutes = None
    if session_row["status"] == "active" and due_dt:
        diff_min = (due_dt - _now_dt()).total_seconds() / 60.0
        if diff_min < 0:
            is_overdue = True
            overdue_minutes = round(abs(diff_min), 1)
            due_in_minutes = 0.0
        else:
            due_in_minutes = round(diff_min, 1)

    return {
        "remaining_direct_km": remaining_km,
        "estimated_remaining_min": estimated_eta_min,
        "eta_source": "haversine_estimate_35kmh" if estimated_eta_min is not None else "unavailable",
        "progress_pct": progress_pct,
        "is_checkin_overdue": is_overdue,
        "overdue_minutes": overdue_minutes,
        "checkin_due_in_minutes": due_in_minutes,
    }


def _serialize_session(conn, row, include_children: bool = True) -> dict[str, Any]:
    try:
        auth_cids = [int(x) for x in json.loads(row["authorized_contact_ids_json"] or "[]")]
    except Exception:
        auth_cids = []
    route_coords = _sanitize_route_coords(row["route_coords_json"])
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "trip_id": int(row["trip_id"]) if row["trip_id"] is not None else None,
        "transport_verification_id": int(row["transport_verification_id"]) if row["transport_verification_id"] is not None else None,
        "session_label": row["session_label"],
        "status": row["status"],
        "origin_name": row["origin_name"] or "",
        "origin_lat": float(row["origin_lat"]) if row["origin_lat"] is not None else None,
        "origin_lon": float(row["origin_lon"]) if row["origin_lon"] is not None else None,
        "destination_name": row["destination_name"] or "",
        "destination_lat": float(row["destination_lat"]) if row["destination_lat"] is not None else None,
        "destination_lon": float(row["destination_lon"]) if row["destination_lon"] is not None else None,
        "route_coords": route_coords,
        "has_route_geometry": len(route_coords) >= 2,
        "checkin_interval_minutes": int(row["checkin_interval_minutes"]),
        "next_checkin_due_at": row["next_checkin_due_at"] or "",
        "last_checkin_at": row["last_checkin_at"] or "",
        "last_ping_at": row["last_ping_at"] or "",
        "last_lat": float(row["last_lat"]) if row["last_lat"] is not None else None,
        "last_lon": float(row["last_lon"]) if row["last_lon"] is not None else None,
        "last_location_label": row["last_location_label"] or "",
        "share_authorized": bool(row["share_authorized"]),
        "authorized_contact_ids": auth_cids,
        "monitoring_mode": row["monitoring_mode"],
        "notes": row["notes"] or "",
        "started_at": row["started_at"],
        "ended_at": row["ended_at"] or "",
        "updated_at": row["updated_at"],
        "progress": _compute_progress(row),
    }

    if include_children:
        pings = conn.execute(
            "SELECT * FROM guardian_pings WHERE session_id = ? ORDER BY id DESC LIMIT 25",
            (int(row["id"]),),
        ).fetchall()
        checkins = conn.execute(
            "SELECT * FROM guardian_checkins WHERE session_id = ? ORDER BY id DESC LIMIT 20",
            (int(row["id"]),),
        ).fetchall()
        shares = conn.execute(
            "SELECT * FROM location_share_links WHERE session_id = ? ORDER BY id DESC LIMIT 20",
            (int(row["id"]),),
        ).fetchall()
        escs = conn.execute(
            "SELECT * FROM guardian_escalations WHERE session_id = ? ORDER BY id DESC LIMIT 20",
            (int(row["id"]),),
        ).fetchall()
        out["pings"] = [_serialize_ping(p) for p in pings]
        out["checkins"] = [_serialize_checkin(c) for c in checkins]
        out["share_links"] = [_serialize_share_link(s) for s in shares]
        out["escalations"] = [_serialize_escalation(e) for e in escs]
    return out


def start_guardian_session(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    """Create and activate a user-initiated Journey Guardian monitoring session."""
    uid = int(user_id)
    trip_id = int(data["trip_id"]) if data.get("trip_id") not in (None, "") else None
    transport_verif_id = (
        int(data["transport_verification_id"])
        if data.get("transport_verification_id") not in (None, "")
        else None
    )

    safety_profile = safety_profile_service.get_safety_profile(uid)
    share_requested = bool(data.get("share_with_contacts", True))
    explicit_consent = bool(data.get("explicit_location_consent", False))

    if share_requested and not (safety_profile.get("location_sharing_consent") or explicit_consent):
        raise GuardianError(
            "Location sharing consent is disabled in your Personal Safety Profile. "
            "Enable consent in Profile or explicitly authorize sharing for this session.",
            400,
        )

    raw_selected = data.get("selected_contact_ids")
    selected_ids = list(raw_selected) if isinstance(raw_selected, list) else None
    auth_contacts, contact_warnings = _resolve_authorized_contacts(safety_profile, selected_ids, share_requested)
    share_authorized = bool(share_requested and (safety_profile.get("location_sharing_consent") or explicit_consent))

    try:
        interval_min = int(data.get("checkin_interval_minutes") or safety_profile.get("checkin_interval_minutes") or 60)
    except (TypeError, ValueError) as exc:
        raise GuardianError("Check-in interval must be an integer number of minutes.", 400) from exc
    if not (5 <= interval_min <= 720):
        raise GuardianError("Check-in interval must be between 5 and 720 minutes.", 400)

    o_lat = _clean_coord(data.get("origin_lat"), -90.0, 90.0)
    o_lon = _clean_coord(data.get("origin_lon"), -180.0, 180.0)
    d_lat = _clean_coord(data.get("destination_lat"), -90.0, 90.0)
    d_lon = _clean_coord(data.get("destination_lon"), -180.0, 180.0)
    origin_name = str(data.get("origin_name") or "").strip()
    destination_name = str(data.get("destination_name") or "").strip()
    route_coords = _sanitize_route_coords(data.get("route_coords"))

    readiness_meta: dict[str, Any] = {}
    with db_session() as conn:
        trip_row = _verify_trip(conn, uid, trip_id) if trip_id is not None else None
        if trip_row:
            existing = conn.execute(
                "SELECT id FROM guardian_sessions WHERE user_id = ? AND trip_id = ? AND status IN ('active', 'paused')",
                (uid, trip_id),
            ).fetchone()
            if existing:
                raise GuardianError(
                    "An active or paused Guardian session already exists for this trip. Resume or stop it before starting a new one.",
                    409,
                )
            if not origin_name:
                origin_name = trip_row["origin_name"] or ""
            if o_lat is None and trip_row["origin_lat"] is not None:
                o_lat = float(trip_row["origin_lat"])
            if o_lon is None and trip_row["origin_lon"] is not None:
                o_lon = float(trip_row["origin_lon"])
            if not destination_name:
                destination_name = trip_row["destination_name"] or ""
            if d_lat is None and trip_row["destination_lat"] is not None:
                d_lat = float(trip_row["destination_lat"])
            if d_lon is None and trip_row["destination_lon"] is not None:
                d_lon = float(trip_row["destination_lon"])
        else:
            existing_gen = conn.execute(
                "SELECT id FROM guardian_sessions WHERE user_id = ? AND trip_id IS NULL AND status IN ('active', 'paused')",
                (uid,),
            ).fetchone()
            if existing_gen:
                raise GuardianError(
                    "An active or paused Guardian session is already running. Pause, complete, or stop it first.",
                    409,
                )

        if transport_verif_id is not None:
            tv = conn.execute(
                "SELECT * FROM transport_verifications WHERE id = ? AND user_id = ?",
                (transport_verif_id, uid),
            ).fetchone()
            if not tv:
                raise GuardianError("Transport verification record not found.", 404)
            if not origin_name and tv["pickup_location"]:
                origin_name = tv["pickup_location"]
            if o_lat is None and tv["pickup_lat"] is not None:
                o_lat = float(tv["pickup_lat"])
            if o_lon is None and tv["pickup_lon"] is not None:
                o_lon = float(tv["pickup_lon"])
            if not destination_name and tv["dropoff_location"]:
                destination_name = tv["dropoff_location"]
            if d_lat is None and tv["dropoff_lat"] is not None:
                d_lat = float(tv["dropoff_lat"])
            if d_lon is None and tv["dropoff_lon"] is not None:
                d_lon = float(tv["dropoff_lon"])

    # Resolve route baseline cleanly if coordinates exist and route_coords not provided
    if not route_coords and o_lat is not None and o_lon is not None and d_lat is not None and d_lon is not None:
        try:
            rt_res = geo_service.compute_routes(o_lat, o_lon, d_lat, d_lon)
            rec = rt_res.get("recommended_route") or {}
            route_coords = _sanitize_route_coords(rec.get("coords"))
        except Exception:
            route_coords = []

    if trip_id is not None:
        try:
            readiness_meta = transport_arrival_service.get_trip_arrival_and_guardian_readiness(uid, trip_id)
        except Exception:
            readiness_meta = {}

    now_dt = _now_dt()
    now_iso = now_dt.isoformat(timespec="seconds")
    due_iso = (now_dt + timedelta(minutes=interval_min)).isoformat(timespec="seconds")
    session_label = str(data.get("session_label") or "").strip() or (
        f"Guardian: {trip_row['title']}" if trip_row else f"Guardian: {origin_name or 'Current Location'} -> {destination_name or 'Destination'}"
    )
    monitoring_mode = "web_session_route_and_checkin" if len(route_coords) >= 2 else "web_session_checkin_only"

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO guardian_sessions (
                user_id, trip_id, transport_verification_id, session_label, status,
                origin_name, origin_lat, origin_lon, destination_name, destination_lat, destination_lon,
                route_coords_json, checkin_interval_minutes, next_checkin_due_at, last_checkin_at,
                last_ping_at, last_lat, last_lon, last_location_label,
                share_authorized, authorized_contact_ids_json, monitoring_mode, notes,
                started_at, ended_at, updated_at
            ) VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)
            """,
            (
                uid,
                trip_id,
                transport_verif_id,
                session_label,
                origin_name,
                o_lat,
                o_lon,
                destination_name,
                d_lat,
                d_lon,
                json.dumps(route_coords),
                interval_min,
                due_iso,
                now_iso,
                now_iso if o_lat is not None and o_lon is not None else "",
                o_lat,
                o_lon,
                origin_name,
                1 if share_authorized else 0,
                json.dumps([int(c["id"]) for c in auth_contacts]),
                monitoring_mode,
                str(data.get("notes") or "").strip(),
                now_iso,
                now_iso,
            ),
        )
        sid = int(cur.lastrowid)

        # Record initial baseline checkpoint if starting coordinates are known
        if o_lat is not None and o_lon is not None:
            conn.execute(
                """
                INSERT INTO guardian_pings (
                    session_id, user_id, lat, lon, accuracy_m, location_label, source,
                    deviation_distance_m, is_route_deviation, unexpected_stop_minutes, is_unexpected_stop, recorded_at
                ) VALUES (?, ?, ?, ?, NULL, ?, 'itinerary_checkpoint', 0.0, 0, 0.0, 0, ?)
                """,
                (sid, uid, o_lat, o_lon, origin_name or "Trip origin", now_iso),
            )

        # Optional initial share link creation
        if share_authorized and bool(data.get("create_share_link", True)):
            ttl_hours = int(data.get("share_expires_hours") or 12)
            ttl_hours = max(1, min(72, ttl_hours))
            exp_iso = (now_dt + timedelta(hours=ttl_hours)).isoformat(timespec="seconds")
            token = secrets.token_urlsafe(24)
            primary_cid = int(auth_contacts[0]["id"]) if auth_contacts else None
            conn.execute(
                """
                INSERT INTO location_share_links (
                    session_id, user_id, trusted_contact_id, share_token, label,
                    include_live_coords, include_itinerary, is_active, expires_at, revoked_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, '', ?)
                """,
                (
                    sid,
                    uid,
                    primary_cid,
                    token,
                    f"Trusted Share ({session_label[:48]})",
                    1 if safety_profile.get("share_live_coords", True) else 0,
                    1 if safety_profile.get("share_trip_itinerary", True) else 0,
                    exp_iso,
                    now_iso,
                ),
            )

        row = conn.execute("SELECT * FROM guardian_sessions WHERE id = ?", (sid,)).fetchone()
        session_out = _serialize_session(conn, row, include_children=True)

    return {
        "session": session_out,
        "authorized_contacts": auth_contacts,
        "warnings": contact_warnings,
        "readiness": readiness_meta,
        "platform_capabilities": PLATFORM_CAPABILITY_DISCLOSURE,
    }


def list_guardian_sessions(user_id: int, trip_id: int | None = None, active_only: bool = False) -> dict[str, Any]:
    uid = int(user_id)
    with db_session() as conn:
        clauses = ["user_id = ?"]
        params: list[Any] = [uid]
        if trip_id is not None:
            clauses.append("trip_id = ?")
            params.append(int(trip_id))
        if active_only:
            clauses.append("status IN ('active', 'paused')")
        sql = f"SELECT * FROM guardian_sessions WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT 30"
        rows = conn.execute(sql, tuple(params)).fetchall()
        for r in rows:
            if r["status"] == "active":
                _evaluate_overdue_checkin(conn, r)
        rows = conn.execute(sql, tuple(params)).fetchall()
        sessions = [_serialize_session(conn, r, include_children=True) for r in rows]

    active_session = next((s for s in sessions if s["status"] in ("active", "paused")), None)
    return {
        "active_session": active_session,
        "sessions": sessions,
        "platform_capabilities": PLATFORM_CAPABILITY_DISCLOSURE,
    }


def get_guardian_session_detail(user_id: int, session_id: int) -> dict[str, Any]:
    uid = int(user_id)
    with db_session() as conn:
        row = _require_owned_session(conn, uid, session_id)
        if row["status"] == "active":
            _evaluate_overdue_checkin(conn, row)
            row = _require_owned_session(conn, uid, session_id)
        session_out = _serialize_session(conn, row, include_children=True)

    safety_profile = safety_profile_service.get_safety_profile(uid)
    readiness = (
        transport_arrival_service.get_trip_arrival_and_guardian_readiness(uid, session_out["trip_id"])
        if session_out.get("trip_id") is not None
        else {}
    )
    return {
        "session": session_out,
        "safety_profile": safety_profile,
        "readiness": readiness,
        "platform_capabilities": PLATFORM_CAPABILITY_DISCLOSURE,
    }


def get_guardian_state(user_id: int, trip_id: int | None = None) -> dict[str, Any]:
    uid = int(user_id)
    listed = list_guardian_sessions(uid, trip_id=trip_id, active_only=False)
    safety_profile = safety_profile_service.get_safety_profile(uid)
    readiness = (
        transport_arrival_service.get_trip_arrival_and_guardian_readiness(uid, int(trip_id))
        if trip_id is not None
        else {}
    )
    return {
        "active_session": listed["active_session"],
        "sessions": listed["sessions"],
        "safety_profile": safety_profile,
        "readiness": readiness,
        "platform_capabilities": PLATFORM_CAPABILITY_DISCLOSURE,
    }


def update_guardian_status(
    user_id: int,
    session_id: int,
    action: str,
    note: str = "",
    confirm_safe_arrival: bool = False,
) -> dict[str, Any]:
    uid = int(user_id)
    act = str(action or "").strip().lower()
    if act not in ("pause", "resume", "complete", "stop"):
        raise GuardianError("Action must be 'pause', 'resume', 'complete', or 'stop'.", 400)

    now_dt = _now_dt()
    now_iso = now_dt.isoformat(timespec="seconds")
    arrival_conf: dict[str, Any] | None = None

    with db_session() as conn:
        row = _require_owned_session(conn, uid, session_id)
        cur_status = row["status"]

        if act == "pause":
            if cur_status != "active":
                raise GuardianError("Only an active Guardian session can be paused.", 409)
            new_status = "paused"
            due_iso = row["next_checkin_due_at"]
            ended_iso = ""
        elif act == "resume":
            if cur_status != "paused":
                raise GuardianError("Only a paused Guardian session can be resumed.", 409)
            new_status = "active"
            due_iso = (now_dt + timedelta(minutes=int(row["checkin_interval_minutes"]))).isoformat(timespec="seconds")
            ended_iso = ""
        else:
            if cur_status in ("completed", "stopped"):
                raise GuardianError(f"Guardian session is already {cur_status}.", 409)
            new_status = "completed" if act == "complete" else "stopped"
            due_iso = row["next_checkin_due_at"]
            ended_iso = now_iso
            conn.execute(
                "UPDATE location_share_links SET is_active = 0, revoked_at = ? WHERE session_id = ? AND is_active = 1",
                (now_iso, int(session_id)),
            )

        updated_notes = row["notes"] or ""
        if note.strip():
            updated_notes = f"{updated_notes}\n[{new_status.upper()}] {note.strip()}".strip()

        conn.execute(
            """
            UPDATE guardian_sessions
            SET status = ?, next_checkin_due_at = ?, ended_at = ?, notes = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (new_status, due_iso, ended_iso, updated_notes, now_iso, int(session_id), uid),
        )
        updated_row = _require_owned_session(conn, uid, session_id)
        session_out = _serialize_session(conn, updated_row, include_children=True)

    if act == "complete" and confirm_safe_arrival and session_out.get("trip_id") is not None:
        arrival_conf = transport_arrival_service.confirm_safe_arrival(
            uid,
            int(session_out["trip_id"]),
            None,
            session_out.get("destination_name") or "Trip Destination",
            session_out.get("destination_lat"),
            session_out.get("destination_lon"),
            "arrived_confirmed",
            note or "Confirmed safe arrival via Journey Guardian completion.",
        )

    return {
        "session": session_out,
        "arrival_confirmation": arrival_conf,
        "platform_capabilities": PLATFORM_CAPABILITY_DISCLOSURE,
    }


def record_guardian_ping(user_id: int, session_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    lat = _clean_coord(data.get("lat"), -90.0, 90.0)
    lon = _clean_coord(data.get("lon"), -180.0, 180.0)
    if lat is None or lon is None:
        raise GuardianError("Valid latitude and longitude are required.", 400)

    acc_m = None
    if data.get("accuracy_m") not in (None, ""):
        try:
            acc_m = float(data["accuracy_m"])
        except (TypeError, ValueError) as exc:
            raise GuardianError("accuracy_m must be numeric.", 400) from exc

    source = str(data.get("source") or "manual_update").strip()
    if source not in GUARDIAN_PING_SOURCES:
        raise GuardianError(f"source must be one of {GUARDIAN_PING_SOURCES}.", 400)

    label = str(data.get("location_label") or "").strip()
    recorded_dt = _parse_dt(data.get("recorded_at")) or _now_dt()
    recorded_iso = recorded_dt.isoformat(timespec="seconds")

    with db_session() as conn:
        row = _require_owned_session(conn, uid, session_id)
        if row["status"] != "active":
            raise GuardianError("Coordinates can only be logged to an active Guardian session.", 409)

        route_coords = _sanitize_route_coords(row["route_coords_json"])
        deviation_m = None
        is_deviation = False
        if len(route_coords) >= 2:
            deviation_m = round(geo_service._min_distance_to_coords_m(lat, lon, route_coords), 1)
            is_deviation = deviation_m >= GUARDIAN_DEVIATION_THRESHOLD_M

        prev_pings = conn.execute(
            "SELECT lat, lon, recorded_at FROM guardian_pings "
            "WHERE session_id = ? AND recorded_at <= ? "
            "ORDER BY recorded_at DESC, id DESC LIMIT 15",
            (int(session_id), recorded_iso),
        ).fetchall()

        earliest_stationary_dt = recorded_dt
        for p in prev_pings:
            dist_m = geo_service.haversine_km(lat, lon, float(p["lat"]), float(p["lon"])) * 1000.0
            if dist_m <= GUARDIAN_STOP_DISTANCE_M:
                p_dt = _parse_dt(p["recorded_at"])
                if p_dt and p_dt < earliest_stationary_dt:
                    earliest_stationary_dt = p_dt
            else:
                break

        stop_minutes = round(max(0.0, (recorded_dt - earliest_stationary_dt).total_seconds() / 60.0), 1)
        is_unexpected_stop = stop_minutes >= GUARDIAN_STOP_THRESHOLD_MINUTES

        cur = conn.execute(
            """
            INSERT INTO guardian_pings (
                session_id, user_id, lat, lon, accuracy_m, location_label, source,
                deviation_distance_m, is_route_deviation, unexpected_stop_minutes, is_unexpected_stop, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(session_id),
                uid,
                lat,
                lon,
                acc_m,
                label,
                source,
                deviation_m,
                1 if is_deviation else 0,
                stop_minutes,
                1 if is_unexpected_stop else 0,
                recorded_iso,
            ),
        )
        ping_id = int(cur.lastrowid)

        conn.execute(
            """
            UPDATE guardian_sessions
            SET last_ping_at = ?, last_lat = ?, last_lon = ?, last_location_label = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (recorded_iso, lat, lon, label or row["last_location_label"] or "", recorded_iso, int(session_id), uid),
        )
        updated_row = _require_owned_session(conn, uid, session_id)

        triggered_escalations: list[dict[str, Any]] = []
        if is_deviation:
            esc = _create_escalation_record(
                conn,
                updated_row,
                escalation_type="route_deviation",
                severity="warning",
                message=(
                    f"Recorded coordinate is {deviation_m:.0f} m away from planned OSRM route corridor "
                    f"(threshold {GUARDIAN_DEVIATION_THRESHOLD_M:.0f} m)."
                ),
                due_window_key=f"route_deviation_{session_id}_{recorded_iso[:16]}",
            )
            triggered_escalations.append(esc)
        if is_unexpected_stop:
            esc = _create_escalation_record(
                conn,
                updated_row,
                escalation_type="unexpected_stop",
                severity="warning",
                message=(
                    f"Traveler remained within {GUARDIAN_STOP_DISTANCE_M:.0f} m for {stop_minutes:.1f} min "
                    f"(threshold {GUARDIAN_STOP_THRESHOLD_MINUTES} min)."
                ),
                due_window_key=f"unexpected_stop_{session_id}_{earliest_stationary_dt.isoformat(timespec='minutes')}",
            )
            triggered_escalations.append(esc)

        ping_row = conn.execute("SELECT * FROM guardian_pings WHERE id = ?", (ping_id,)).fetchone()
        session_out = _serialize_session(conn, updated_row, include_children=True)
        return {
            "ping": _serialize_ping(ping_row),
            "triggered_escalations": triggered_escalations,
            "session": session_out,
        }


def record_checkin(user_id: int, session_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    status = str(data.get("status") or "checked_in_safe").strip()
    if status not in ("checked_in_safe", "need_assistance", "delayed_note"):
        raise GuardianError("Check-in status must be 'checked_in_safe', 'need_assistance', or 'delayed_note'.", 400)

    note = str(data.get("note") or "").strip()
    lat = _clean_coord(data.get("lat"), -90.0, 90.0)
    lon = _clean_coord(data.get("lon"), -180.0, 180.0)
    now_dt = _now_dt()
    now_iso = now_dt.isoformat(timespec="seconds")

    with db_session() as conn:
        row = _require_owned_session(conn, uid, session_id)
        if row["status"] not in ("active", "paused"):
            raise GuardianError("Cannot check in to a completed or stopped Guardian session.", 409)

        cur = conn.execute(
            """
            INSERT INTO guardian_checkins (session_id, user_id, status, note, lat, lon, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (int(session_id), uid, status, note, lat, lon, now_iso),
        )
        cid = int(cur.lastrowid)

        next_due = (
            (now_dt + timedelta(minutes=int(row["checkin_interval_minutes"]))).isoformat(timespec="seconds")
            if row["status"] == "active"
            else row["next_checkin_due_at"]
        )
        conn.execute(
            """
            UPDATE guardian_sessions
            SET last_checkin_at = ?, next_checkin_due_at = ?,
                last_lat = COALESCE(?, last_lat), last_lon = COALESCE(?, last_lon),
                last_ping_at = CASE WHEN ? IS NOT NULL THEN ? ELSE last_ping_at END,
                updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (now_iso, next_due, lat, lon, lat, now_iso, now_iso, int(session_id), uid),
        )
        updated_row = _require_owned_session(conn, uid, session_id)

        escalation = None
        if status == "need_assistance":
            escalation = _create_escalation_record(
                conn,
                updated_row,
                escalation_type="assistance_requested",
                severity="critical",
                message=f"Traveler signaled 'Need Assistance' check-in. Note: {note or 'No note provided'}",
                due_window_key=f"assist_{session_id}_{cid}",
            )

        chk_row = conn.execute("SELECT * FROM guardian_checkins WHERE id = ?", (cid,)).fetchone()
        return {
            "checkin": _serialize_checkin(chk_row),
            "escalation": escalation,
            "session": _serialize_session(conn, updated_row, include_children=True),
        }


def trigger_escalation(user_id: int, session_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    esc_type = str(data.get("escalation_type") or "manual_alert").strip()
    if esc_type not in ("missed_checkin", "assistance_requested", "route_deviation", "unexpected_stop", "manual_alert"):
        raise GuardianError("Invalid escalation_type.", 400)
    note = str(data.get("note") or "").strip()

    with db_session() as conn:
        row = _require_owned_session(conn, uid, session_id)
        if row["status"] in ("completed", "stopped"):
            raise GuardianError("Cannot escalate a closed Guardian session.", 409)

        if esc_type == "missed_checkin":
            esc = _evaluate_overdue_checkin(conn, row)
            if esc is None:
                esc = _create_escalation_record(
                    conn,
                    row,
                    escalation_type="manual_alert",
                    severity="warning",
                    message=note or "Traveler manually triggered Guardian escalation check.",
                    due_window_key="",
                )
        else:
            esc = _create_escalation_record(
                conn,
                row,
                escalation_type=esc_type,
                severity="critical" if esc_type in ("assistance_requested", "manual_alert") else "warning",
                message=note or f"Traveler escalated Guardian alert ({esc_type.replace('_', ' ')}).",
                due_window_key="",
            )
        updated_row = _require_owned_session(conn, uid, session_id)
        return {
            "escalation": esc,
            "session": _serialize_session(conn, updated_row, include_children=True),
        }


def create_share_link(user_id: int, session_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    safety_profile = safety_profile_service.get_safety_profile(uid)

    try:
        expires_hours = int(data.get("expires_hours") or 12)
    except (TypeError, ValueError) as exc:
        raise GuardianError("expires_hours must be an integer.", 400) from exc
    if not (1 <= expires_hours <= 72):
        raise GuardianError("Share link expiry must be between 1 and 72 hours.", 400)

    trusted_contact_id = (
        int(data["trusted_contact_id"])
        if data.get("trusted_contact_id") not in (None, "")
        else None
    )

    with db_session() as conn:
        row = _require_owned_session(conn, uid, session_id)
        if row["status"] not in ("active", "paused"):
            raise GuardianError("Share links can only be created for active or paused Guardian sessions.", 409)

        explicit_consent = bool(data.get("explicit_location_consent", False))
        if not (row["share_authorized"] or safety_profile.get("location_sharing_consent") or explicit_consent):
            raise GuardianError("Explicit location-sharing consent is required before creating a share link.", 400)

        if trusted_contact_id is not None:
            tc = conn.execute(
                "SELECT id, allow_live_location FROM trusted_contacts WHERE id = ? AND user_id = ?",
                (trusted_contact_id, uid),
            ).fetchone()
            if not tc:
                raise GuardianError("Trusted contact not found.", 404)
            if not tc["allow_live_location"]:
                raise GuardianError("Selected trusted contact does not have live location sharing permitted.", 400)

        now_dt = _now_dt()
        now_iso = now_dt.isoformat(timespec="seconds")
        exp_iso = (now_dt + timedelta(hours=expires_hours)).isoformat(timespec="seconds")
        token = secrets.token_urlsafe(24)
        include_coords = 1 if bool(data.get("include_live_coords", safety_profile.get("share_live_coords", True))) else 0
        include_itin = 1 if bool(data.get("include_itinerary", safety_profile.get("share_trip_itinerary", True))) else 0
        label = str(data.get("label") or f"Share link ({expires_hours}h)").strip()

        cur = conn.execute(
            """
            INSERT INTO location_share_links (
                session_id, user_id, trusted_contact_id, share_token, label,
                include_live_coords, include_itinerary, is_active, expires_at, revoked_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, '', ?)
            """,
            (int(session_id), uid, trusted_contact_id, token, label, include_coords, include_itin, exp_iso, now_iso),
        )
        link_row = conn.execute("SELECT * FROM location_share_links WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _serialize_share_link(link_row)


def revoke_share_link(user_id: int, link_id: int) -> dict[str, Any]:
    uid = int(user_id)
    now_iso = _now_iso()
    with db_session() as conn:
        link_row = conn.execute(
            "SELECT * FROM location_share_links WHERE id = ? AND user_id = ?",
            (int(link_id), uid),
        ).fetchone()
        if not link_row:
            raise GuardianError("Location share link not found.", 404)
        conn.execute(
            "UPDATE location_share_links SET is_active = 0, revoked_at = ? WHERE id = ? AND user_id = ?",
            (now_iso, int(link_id), uid),
        )
        updated = conn.execute("SELECT * FROM location_share_links WHERE id = ?", (int(link_id),)).fetchone()
        return _serialize_share_link(updated)


def get_shared_guardian_view(share_token: str) -> dict[str, Any]:
    """Read-only tokenized share endpoint payload for trusted contacts (no auth credentials exposed)."""
    token = str(share_token or "").strip()
    if not token:
        raise GuardianError("Share token is required.", 400)

    with db_session() as conn:
        link = conn.execute(
            "SELECT * FROM location_share_links WHERE share_token = ?",
            (token,),
        ).fetchone()
        if not link:
            raise GuardianError("Location share link not found.", 404)

        if not link["is_active"] or link["revoked_at"]:
            raise GuardianError("This location share link has been revoked by the traveler.", 410)

        exp_dt = _parse_dt(link["expires_at"])
        if exp_dt and _now_dt() > exp_dt:
            raise GuardianError("This location share link has expired.", 410)

        sess = conn.execute(
            "SELECT * FROM guardian_sessions WHERE id = ? AND user_id = ?",
            (int(link["session_id"]), int(link["user_id"])),
        ).fetchone()
        if not sess:
            raise GuardianError("Associated Guardian session no longer exists.", 404)

        if sess["status"] == "active":
            _evaluate_overdue_checkin(conn, sess)
            sess = conn.execute("SELECT * FROM guardian_sessions WHERE id = ?", (int(sess["id"]),)).fetchone()

        user_row = conn.execute("SELECT full_name FROM users WHERE id = ?", (int(sess["user_id"]),)).fetchone()
        sp = safety_profile_service.get_safety_profile(int(sess["user_id"]))

        allow_coords = bool(link["include_live_coords"]) and bool(sp.get("share_live_coords", True))
        allow_itin = bool(link["include_itinerary"]) and bool(sp.get("share_trip_itinerary", True))

        pings = []
        last_location = None
        route_coords: list[list[float]] = []
        if allow_coords:
            ping_rows = conn.execute(
                "SELECT id, session_id, lat, lon, accuracy_m, location_label, source, deviation_distance_m, "
                "is_route_deviation, unexpected_stop_minutes, is_unexpected_stop, recorded_at "
                "FROM guardian_pings WHERE session_id = ? ORDER BY id DESC LIMIT 10",
                (int(sess["id"]),),
            ).fetchall()
            pings = [_serialize_ping(p) for p in ping_rows]
            last_location = {
                "lat": float(sess["last_lat"]) if sess["last_lat"] is not None else None,
                "lon": float(sess["last_lon"]) if sess["last_lon"] is not None else None,
                "label": sess["last_location_label"] or "",
                "updated_at": sess["last_ping_at"] or "",
            }
            route_coords = _sanitize_route_coords(sess["route_coords_json"])

        trip_summary = None
        if allow_itin and sess["trip_id"] is not None:
            tr = conn.execute(
                "SELECT title, origin_name, destination_name, departure_date, return_date FROM trips WHERE id = ?",
                (int(sess["trip_id"]),),
            ).fetchone()
            if tr:
                trip_summary = dict(tr)

        chk_rows = conn.execute(
            "SELECT status, note, created_at FROM guardian_checkins WHERE session_id = ? ORDER BY id DESC LIMIT 5",
            (int(sess["id"]),),
        ).fetchall()
        esc_rows = conn.execute(
            "SELECT escalation_type, severity, message, delivery_status, created_at "
            "FROM guardian_escalations WHERE session_id = ? ORDER BY id DESC LIMIT 5",
            (int(sess["id"]),),
        ).fetchall()

        return {
            "traveler_name": user_row["full_name"] if user_row else "SHE-Route Traveler",
            "session_label": sess["session_label"],
            "status": sess["status"],
            "started_at": sess["started_at"],
            "ended_at": sess["ended_at"] or "",
            "last_checkin_at": sess["last_checkin_at"] or "",
            "next_checkin_due_at": sess["next_checkin_due_at"] or "",
            "progress": _compute_progress(sess),
            "origin_name": sess["origin_name"] or "" if allow_itin else "Withheld by privacy setting",
            "destination_name": sess["destination_name"] or "" if allow_itin else "Withheld by privacy setting",
            "last_location": last_location,
            "recent_pings": pings,
            "route_coords": route_coords,
            "trip_summary": trip_summary,
            "recent_checkins": [dict(r) for r in chk_rows],
            "escalations": [dict(r) for r in esc_rows],
            "privacy_applied": {
                "live_coordinates_shared": allow_coords,
                "itinerary_details_shared": allow_itin,
            },
            "share_expires_at": link["expires_at"],
            "capability_note": (
                "Read-only web Guardian status view. Updates appear when the traveler checks in or updates coordinates; "
                "continuous locked-screen background GPS is not active in the web version."
            ),
        }
