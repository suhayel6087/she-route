"""Phase 5 Discreet SOS service backed by SQLite, Trusted Contacts & Journey Guardian."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
from typing import Any

from core import config, guardian_service, safety_profile_service, whatsapp_service
from core.constants import DEFAULT_EMERGENCY_MESSAGE_TEMPLATE
from core.database import db_session
from core.notification_service import create_notification

SOS_ACTIVATION_MODES = ("normal", "discreet")
SOS_MODES = ("silent", "loud")
SOS_TRIGGER_METHODS = (
    "manual_button",
    "hold_to_activate",
    "discreet_tap_sequence",
    "decoy_utility",
)
SOS_DISCREET_TRIGGERS = ("hold_confirm", "tap_sequence", "calculator_decoy")
SOS_LOCATION_STATUSES = (
    "fresh_gps",
    "stale_gps",
    "guardian_checkpoint",
    "trip_fallback",
    "unavailable",
)

SOS_CAPABILITY_DISCLOSURE = {
    "environment": "Web / Mobile Browser PWA + Starlette SQLite Backend",
    "supported_now": [
        "Silent SOS (discreet activation, zero siren/flash) and Loud SOS (Web Audio speaker siren + MediaDevices torch strobe where hardware allows)",
        "Persistent SOS event creation linked to authenticated user, active trip, and active/paused Guardian session",
        "Foreground browser geolocation capture + periodic open-tab updates with location age & honest stale/unavailable fallback",
        "Official Meta WhatsApp Business Cloud API integration (tracks sent, delivered, failed, and unavailable credentials honestly)",
        "Explicit user-initiated SMS, WhatsApp intent, email, 112 emergency dial, and share-link actions",
        "Secure tokenized read-only emergency status link with expiry and immediate revocation",
        "Optional PIN verification before cancelling or resolving an active emergency",
    ],
    "native_android_required": [
        "Background siren audio playback when screen is locked or app is backgrounded",
        "Native Android CameraManager flashlight control without holding a camera VideoStream open",
        "Continuous background OS GPS tracking while screen is locked or browser is closed",
        "Lock-screen and hardware power/volume button triggers",
        "Reliable closed-app notifications (FCM / ForegroundService)",
    ],
    "honesty_note": (
        "External WhatsApp alerts require valid Meta WhatsApp Business Cloud API credentials and an approved template; "
        "without credentials or webhook confirmation, messages are never claimed as delivered."
    ),
}


class SosError(ValueError):
    """Domain error with explicit HTTP status code for SOS endpoints."""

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


def _hash_pin(pin: str) -> str:
    clean = str(pin or "").strip()
    if len(clean) < 4 or len(clean) > 8 or not clean.isalnum():
        raise SosError("SOS PIN must be 4 to 8 alphanumeric characters or digits.", 400)
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", clean.encode("utf-8"), salt, 120_000)
    return f"pbkdf2_sha256$120000${salt.hex()}${digest.hex()}"


def _verify_pin(pin: str, stored_hash: str) -> bool:
    if not stored_hash:
        return True
    try:
        scheme, iter_s, salt_hex, hash_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        actual = hashlib.pbkdf2_hmac("sha256", str(pin or "").strip().encode("utf-8"), salt, int(iter_s))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _clean_coord(val: Any, min_v: float, max_v: float) -> float | None:
    if val in (None, ""):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError) as exc:
        raise SosError("Invalid latitude or longitude coordinate.", 400) from exc
    if not (min_v <= f <= max_v):
        raise SosError("Coordinate out of valid range.", 400)
    return f


def _serialize_attempt(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "sos_event_id": int(row["sos_event_id"]),
        "trusted_contact_id": int(row["trusted_contact_id"]) if row["trusted_contact_id"] is not None else None,
        "contact_name": row["contact_name"],
        "contact_relationship": row["contact_relationship"] or "",
        "channel": row["channel"],
        "recipient_target": row["recipient_target"] or "",
        "prepared_message": row["prepared_message"],
        "delivery_status": row["delivery_status"],
        "provider_name": row["provider_name"] or "none",
        "provider_message_id": (row["provider_message_id"] or "") if "provider_message_id" in row.keys() else "",
        "status_detail": row["status_detail"] or "",
        "attempted_at": row["attempted_at"],
        "updated_at": row["updated_at"],
    }


def _serialize_sos_event(conn, row, include_attempts: bool = True) -> dict[str, Any]:
    exp_dt = _parse_dt(row["share_expires_at"])
    is_expired = bool(exp_dt and _now_dt() > exp_dt)
    is_revoked = bool(not row["share_active"] or row["share_revoked_at"])

    loc_age_sec = None
    loc_dt = _parse_dt(row["location_timestamp"])
    if loc_dt:
        loc_age_sec = max(0, int(round((_now_dt() - loc_dt).total_seconds())))

    trip_summary = None
    if row["trip_id"] is not None:
        tr = conn.execute(
            "SELECT id, title, origin_name, destination_name, departure_date, return_date FROM trips WHERE id = ? AND user_id = ?",
            (int(row["trip_id"]), int(row["user_id"])),
        ).fetchone()
        if tr:
            trip_summary = dict(tr)

    guardian_summary = None
    if row["guardian_session_id"] is not None:
        gs = conn.execute(
            "SELECT id, session_label, status, last_checkin_at, next_checkin_due_at FROM guardian_sessions WHERE id = ? AND user_id = ?",
            (int(row["guardian_session_id"]), int(row["user_id"])),
        ).fetchone()
        if gs:
            guardian_summary = dict(gs)

    out: dict[str, Any] = {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "trip_id": int(row["trip_id"]) if row["trip_id"] is not None else None,
        "guardian_session_id": int(row["guardian_session_id"]) if row["guardian_session_id"] is not None else None,
        "activation_mode": row["activation_mode"],
        "sos_mode": (row["sos_mode"] or "silent") if "sos_mode" in row.keys() else "silent",
        "trigger_method": row["trigger_method"],
        "status": row["status"],
        "note": row["note"] or "",
        "lat": float(row["lat"]) if row["lat"] is not None else None,
        "lon": float(row["lon"]) if row["lon"] is not None else None,
        "accuracy_m": float(row["accuracy_m"]) if row["accuracy_m"] is not None else None,
        "location_label": row["location_label"] or "",
        "location_status": row["location_status"],
        "location_timestamp": row["location_timestamp"] or "",
        "location_age_seconds": loc_age_sec,
        "share_token": row["share_token"],
        "share_active": bool(row["share_active"]) and not is_expired and not is_revoked,
        "share_expired": is_expired,
        "share_revoked": is_revoked,
        "share_expires_at": row["share_expires_at"],
        "share_revoked_at": row["share_revoked_at"] or "",
        "activated_at": row["activated_at"],
        "resolved_at": row["resolved_at"] or "",
        "resolution_note": row["resolution_note"] or "",
        "updated_at": row["updated_at"],
        "trip_summary": trip_summary,
        "guardian_summary": guardian_summary,
    }
    if include_attempts:
        atts = conn.execute(
            "SELECT * FROM sos_notification_attempts WHERE sos_event_id = ? AND user_id = ? ORDER BY id ASC",
            (int(row["id"]), int(row["user_id"])),
        ).fetchall()
        out["notification_attempts"] = [_serialize_attempt(a) for a in atts]
    return out


def _require_owned_event(conn, user_id: int, event_id: int):
    row = conn.execute(
        "SELECT * FROM sos_events WHERE id = ? AND user_id = ?",
        (int(event_id), int(user_id)),
    ).fetchone()
    if not row:
        raise SosError("SOS event not found.", 404)
    return row


def _build_prepared_message(
    safety_profile: dict[str, Any],
    traveler_name: str,
    location_label: str,
    lat: float | None,
    lon: float | None,
    location_status: str,
    timestamp: str,
    share_token: str,
) -> str:
    tpl = str(safety_profile.get("emergency_message_template") or DEFAULT_EMERGENCY_MESSAGE_TEMPLATE).strip()
    if lat is not None and lon is not None:
        coords_url = f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=16/{lat:.5f}/{lon:.5f}"
        loc_text = location_label or f"{lat:.5f}, {lon:.5f} ({location_status})"
    else:
        coords_url = "Location unavailable"
        loc_text = "Unavailable (GPS denied or offline)"
    try:
        base = tpl.format(
            traveler_name=traveler_name or "SHE-Route Traveler",
            location=loc_text,
            coords_url=coords_url,
            timestamp=timestamp,
        )
    except Exception:
        base = f"SHE-Route Emergency Alert from {traveler_name or 'Traveler'}: Location: {loc_text} ({coords_url}) at {timestamp}."
    return f"{base} Status link token: /sos/share/{share_token}"


def get_sos_settings(user_id: int) -> dict[str, Any]:
    sp = safety_profile_service.get_safety_profile(user_id)
    with db_session() as conn:
        row = conn.execute(
            "SELECT sos_pin_hash, sos_discreet_trigger FROM safety_profiles WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
    trig = (row["sos_discreet_trigger"] if row else "") or "hold_confirm"
    if trig not in SOS_DISCREET_TRIGGERS:
        trig = "hold_confirm"
    return {
        "has_sos_pin": bool(row and row["sos_pin_hash"]),
        "discreet_mode_default": bool(sp.get("discreet_mode_default", False)),
        "sos_discreet_trigger": trig,
        "location_sharing_consent": bool(sp.get("location_sharing_consent", False)),
        "trusted_contacts_count": len(sp.get("trusted_contacts") or []),
        "sos_contacts_count": sum(1 for c in (sp.get("trusted_contacts") or []) if c.get("notify_on_sos")),
    }


def update_sos_settings(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    safety_profile_service.get_safety_profile(uid)  # ensure safety_profiles row exists

    with db_session() as conn:
        row = conn.execute(
            "SELECT sos_pin_hash, sos_discreet_trigger, discreet_mode_default FROM safety_profiles WHERE user_id = ?",
            (uid,),
        ).fetchone()
        cur_pin_hash = row["sos_pin_hash"] if row else ""
        trig = str(data.get("sos_discreet_trigger", row["sos_discreet_trigger"] if row else "hold_confirm")).strip()
        if trig not in SOS_DISCREET_TRIGGERS:
            raise SosError(f"sos_discreet_trigger must be one of {SOS_DISCREET_TRIGGERS}.", 400)
        discreet_def = int(bool(data.get("discreet_mode_default", row["discreet_mode_default"] if row else False)))

        new_pin_hash = cur_pin_hash
        if data.get("clear_pin"):
            if cur_pin_hash and not _verify_pin(str(data.get("current_pin") or ""), cur_pin_hash):
                raise SosError("Current SOS PIN is required and must match to clear the PIN.", 403)
            new_pin_hash = ""
        elif data.get("new_pin") not in (None, ""):
            if cur_pin_hash and not _verify_pin(str(data.get("current_pin") or ""), cur_pin_hash):
                raise SosError("Current SOS PIN is required and must match to change the PIN.", 403)
            new_pin_hash = _hash_pin(str(data["new_pin"]))

        conn.execute(
            """
            UPDATE safety_profiles
            SET sos_pin_hash = ?, sos_discreet_trigger = ?, discreet_mode_default = ?, updated_at = ?
            WHERE user_id = ?
            """,
            (new_pin_hash, trig, discreet_def, _now_iso(), uid),
        )
    return get_sos_settings(uid)


def get_sos_state(user_id: int) -> dict[str, Any]:
    uid = int(user_id)
    settings = get_sos_settings(uid)
    sp = safety_profile_service.get_safety_profile(uid)
    guard_state = guardian_service.list_guardian_sessions(uid, active_only=True)

    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM sos_events WHERE user_id = ? ORDER BY id DESC LIMIT 25",
            (uid,),
        ).fetchall()
        events = [_serialize_sos_event(conn, r, include_attempts=True) for r in rows]

    active_event = next((e for e in events if e["status"] == "active"), None)
    return {
        "active_event": active_event,
        "history": [e for e in events if e["status"] != "active"],
        "settings": settings,
        "trusted_contacts": sp.get("trusted_contacts") or [],
        "active_guardian_session": guard_state.get("active_session"),
        "whatsapp_status": whatsapp_service.get_whatsapp_integration_status(),
        "platform_capabilities": SOS_CAPABILITY_DISCLOSURE,
    }


def _dispatch_whatsapp_for_event(
    conn,
    *,
    sos_id: int,
    uid: int,
    traveler_name: str,
    activated_at: str,
    location_label: str,
    lat: float | None,
    lon: float | None,
    location_status: str,
    share_token: str,
    prepared_msg: str,
    sos_contacts: list[dict[str, Any]],
) -> None:
    now_iso = _now_iso()
    base = getattr(config, "PUBLIC_BASE_URL", "") or ""
    status_link = f"{base}/sos/share/{share_token}" if base else f"/sos/share/{share_token}"
    loc_summary = (
        f"{location_label} ({lat:.5f}, {lon:.5f})"
        if lat is not None and lon is not None
        else f"Unavailable ({location_status})"
    )

    if not sos_contacts:
        conn.execute(
            """
            INSERT INTO sos_notification_attempts (
                sos_event_id, user_id, trusted_contact_id, contact_name, contact_relationship,
                channel, recipient_target, prepared_message, delivery_status, provider_name,
                provider_message_id, status_detail, attempted_at, updated_at
            ) VALUES (?, ?, NULL, 'No SOS Contacts Enabled', '', 'in_app_log', '', ?, 'failed', 'none', '', ?, ?, ?)
            """,
            (
                sos_id,
                uid,
                prepared_msg,
                "No trusted contacts have 'Notify on SOS' enabled. Share emergency link manually or call 112.",
                now_iso,
                now_iso,
            ),
        )
        return

    for c in sos_contacts:
        phone = str(c.get("phone") or "").strip()
        email = str(c.get("email") or "").strip()
        if phone:
            wa_res = whatsapp_service.send_sos_whatsapp_message(
                recipient_phone=phone,
                traveler_name=traveler_name,
                activated_at=activated_at,
                location_text=loc_summary,
                status_link=status_link,
                text_body=prepared_msg,
            )
            conn.execute(
                """
                INSERT INTO sos_notification_attempts (
                    sos_event_id, user_id, trusted_contact_id, contact_name, contact_relationship,
                    channel, recipient_target, prepared_message, delivery_status, provider_name,
                    provider_message_id, status_detail, attempted_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'whatsapp_cloud_api', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sos_id,
                    uid,
                    int(c["id"]),
                    c["name"],
                    c.get("relationship", ""),
                    phone,
                    prepared_msg,
                    wa_res["delivery_status"],
                    wa_res["provider_name"],
                    wa_res["provider_message_id"],
                    wa_res["status_detail"],
                    now_iso,
                    now_iso,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO sos_notification_attempts (
                    sos_event_id, user_id, trusted_contact_id, contact_name, contact_relationship,
                    channel, recipient_target, prepared_message, delivery_status, provider_name,
                    provider_message_id, status_detail, attempted_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'in_app_log', ?, ?, 'unavailable', 'none', '', ?, ?, ?)
                """,
                (
                    sos_id,
                    uid,
                    int(c["id"]),
                    c["name"],
                    c.get("relationship", ""),
                    email or "No phone/email",
                    prepared_msg,
                    "Contact has no phone number for WhatsApp; use Email or manual share below.",
                    now_iso,
                    now_iso,
                ),
            )


def activate_sos(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    mode = str(data.get("activation_mode") or "normal").strip().lower()
    if mode not in SOS_ACTIVATION_MODES:
        raise SosError("activation_mode must be 'normal' or 'discreet'.", 400)

    sos_mode = str(data.get("sos_mode") or ("silent" if mode == "discreet" else "silent")).strip().lower()
    if sos_mode not in SOS_MODES:
        raise SosError("sos_mode must be 'silent' or 'loud'.", 400)
    if mode == "discreet" and sos_mode == "loud":
        raise SosError("Discreet activation cannot enable loud siren mode.", 400)

    trigger_method = str(data.get("trigger_method") or ("discreet_tap_sequence" if mode == "discreet" else "manual_button")).strip()
    if trigger_method not in SOS_TRIGGER_METHODS:
        raise SosError(f"trigger_method must be one of {SOS_TRIGGER_METHODS}.", 400)

    note = str(data.get("note") or "").strip()[:500]
    lat = _clean_coord(data.get("lat"), -90.0, 90.0)
    lon = _clean_coord(data.get("lon"), -180.0, 180.0)
    accuracy_m = None
    if data.get("accuracy_m") not in (None, ""):
        try:
            accuracy_m = float(data["accuracy_m"])
        except (TypeError, ValueError) as exc:
            raise SosError("accuracy_m must be numeric.", 400) from exc

    try:
        ttl_hours = int(data.get("share_expires_hours") or 24)
    except (TypeError, ValueError) as exc:
        raise SosError("share_expires_hours must be an integer.", 400) from exc
    if not (1 <= ttl_hours <= 72):
        raise SosError("Share link expiry must be between 1 and 72 hours.", 400)

    now_dt = _now_dt()
    now_iso = now_dt.isoformat(timespec="seconds")
    exp_iso = (now_dt + timedelta(hours=ttl_hours)).isoformat(timespec="seconds")

    sp = safety_profile_service.get_safety_profile(uid)
    contacts = sp.get("trusted_contacts") or []
    sos_contacts = [c for c in contacts if c.get("notify_on_sos")]

    with db_session() as conn:
        existing_active = conn.execute(
            "SELECT id FROM sos_events WHERE user_id = ? AND status = 'active'",
            (uid,),
        ).fetchone()
        if existing_active:
            raise SosError("An active SOS emergency is already open. Update, cancel, or resolve it first.", 409)

        user_row = conn.execute("SELECT full_name FROM users WHERE id = ?", (uid,)).fetchone()
        traveler_name = user_row["full_name"] if user_row else "SHE-Route Traveler"

        trip_id = int(data["trip_id"]) if data.get("trip_id") not in (None, "") else None
        trip_row = None
        if trip_id is not None:
            trip_row = conn.execute(
                "SELECT * FROM trips WHERE id = ? AND user_id = ?",
                (trip_id, uid),
            ).fetchone()
            if not trip_row:
                raise SosError("Trip not found.", 404)

        guardian_sid = int(data["guardian_session_id"]) if data.get("guardian_session_id") not in (None, "") else None
        guard_row = None
        if guardian_sid is not None:
            guard_row = conn.execute(
                "SELECT * FROM guardian_sessions WHERE id = ? AND user_id = ?",
                (guardian_sid, uid),
            ).fetchone()
            if not guard_row:
                raise SosError("Guardian session not found.", 404)
        else:
            guard_row = conn.execute(
                "SELECT * FROM guardian_sessions WHERE user_id = ? AND status IN ('active', 'paused') ORDER BY id DESC LIMIT 1",
                (uid,),
            ).fetchone()
            if guard_row:
                guardian_sid = int(guard_row["id"])
                if trip_id is None and guard_row["trip_id"] is not None:
                    trip_id = int(guard_row["trip_id"])
                    trip_row = conn.execute(
                        "SELECT * FROM trips WHERE id = ? AND user_id = ?",
                        (trip_id, uid),
                    ).fetchone()

        # Honest location resolution: real GPS > Guardian checkpoint > Trip fallback > Unavailable
        location_label = str(data.get("location_label") or "").strip()
        loc_ts = str(data.get("location_timestamp") or "").strip()
        if lat is not None and lon is not None:
            parsed_loc_dt = _parse_dt(loc_ts)
            if bool(data.get("is_stale")) or (parsed_loc_dt and (now_dt - parsed_loc_dt).total_seconds() > 300):
                loc_status = "stale_gps"
            else:
                loc_status = "fresh_gps"
            loc_ts = loc_ts or now_iso
            location_label = location_label or "Browser GPS position"
        elif guard_row and guard_row["last_lat"] is not None and guard_row["last_lon"] is not None:
            lat = float(guard_row["last_lat"])
            lon = float(guard_row["last_lon"])
            loc_status = "guardian_checkpoint"
            loc_ts = guard_row["last_ping_at"] or guard_row["started_at"] or ""
            location_label = guard_row["last_location_label"] or "Last Guardian checkpoint"
        elif trip_row and trip_row["destination_lat"] is not None and trip_row["destination_lon"] is not None:
            lat = float(trip_row["destination_lat"])
            lon = float(trip_row["destination_lon"])
            loc_status = "trip_fallback"
            loc_ts = trip_row["updated_at"] or ""
            location_label = f"Trip destination fallback ({trip_row['destination_name']})"
        else:
            loc_status = "unavailable"
            loc_ts = ""
            location_label = "Location unavailable"

        share_token = secrets.token_urlsafe(24)
        cur = conn.execute(
            """
            INSERT INTO sos_events (
                user_id, trip_id, guardian_session_id, activation_mode, sos_mode, trigger_method,
                status, note, lat, lon, accuracy_m, location_label, location_status,
                location_timestamp, share_token, share_active, share_expires_at,
                share_revoked_at, activated_at, resolved_at, resolution_note, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, '', ?, '', '', ?)
            """,
            (
                uid,
                trip_id,
                guardian_sid,
                mode,
                sos_mode,
                trigger_method,
                note,
                lat,
                lon,
                accuracy_m,
                location_label,
                loc_status,
                loc_ts,
                share_token,
                exp_iso,
                now_iso,
                now_iso,
            ),
        )
        sos_id = int(cur.lastrowid)

        prepared_msg = _build_prepared_message(
            sp, traveler_name, location_label, lat, lon, loc_status, now_iso, share_token
        )

        _dispatch_whatsapp_for_event(
            conn,
            sos_id=sos_id,
            uid=uid,
            traveler_name=traveler_name,
            activated_at=now_iso,
            location_label=location_label,
            lat=lat,
            lon=lon,
            location_status=loc_status,
            share_token=share_token,
            prepared_msg=prepared_msg,
            sos_contacts=sos_contacts,
        )

        # Internal in-app notification (honors SQLite notifications.notif_type CHECK constraint)
        create_notification(
            user_id=uid,
            notif_type="upcoming_trip",
            title=f"SOS Activated ({sos_mode.title()} / {mode.title()})",
            message=f"Emergency event #{sos_id} recorded at {now_iso} ({loc_status}).",
            severity="critical",
            related_entity_type="sos_event",
            related_entity_id=sos_id,
            dedupe_key=f"sos_activated_{sos_id}",
            conn=conn,
        )

        # If linked to an active/paused Guardian session, record linked escalation
        if guard_row and guard_row["status"] in ("active", "paused"):
            guardian_service._create_escalation_record(
                conn,
                guard_row,
                escalation_type="manual_alert",
                severity="critical",
                message=f"Linked SOS event #{sos_id} activated ({mode} mode). Note: {note or 'None'}",
                due_window_key=f"sos_link_{sos_id}",
            )

        row = conn.execute("SELECT * FROM sos_events WHERE id = ?", (sos_id,)).fetchone()
        event_out = _serialize_sos_event(conn, row, include_attempts=True)

    return {
        "event": event_out,
        "prepared_message": prepared_msg,
        "platform_capabilities": SOS_CAPABILITY_DISCLOSURE,
    }


def get_sos_event_detail(user_id: int, event_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = _require_owned_event(conn, user_id, event_id)
        return _serialize_sos_event(conn, row, include_attempts=True)


def update_sos_location(user_id: int, event_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    lat = _clean_coord(data.get("lat"), -90.0, 90.0)
    lon = _clean_coord(data.get("lon"), -180.0, 180.0)
    if lat is None or lon is None:
        raise SosError("Valid latitude and longitude are required.", 400)

    acc = None
    if data.get("accuracy_m") not in (None, ""):
        try:
            acc = float(data["accuracy_m"])
        except (TypeError, ValueError) as exc:
            raise SosError("accuracy_m must be numeric.", 400) from exc

    now_iso = _now_iso()
    loc_ts = str(data.get("location_timestamp") or now_iso).strip()
    loc_status = "stale_gps" if bool(data.get("is_stale")) else "fresh_gps"
    label = str(data.get("location_label") or "Foreground GPS update").strip()

    with db_session() as conn:
        row = _require_owned_event(conn, uid, event_id)
        if row["status"] != "active":
            raise SosError("Location can only be updated on an active SOS event.", 409)
        conn.execute(
            """
            UPDATE sos_events
            SET lat = ?, lon = ?, accuracy_m = ?, location_label = ?,
                location_status = ?, location_timestamp = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (lat, lon, acc, label, loc_status, loc_ts, now_iso, int(event_id), uid),
        )
        updated = _require_owned_event(conn, uid, event_id)
        return _serialize_sos_event(conn, updated, include_attempts=True)


def record_user_share_action(user_id: int, event_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    channel_detail = str(data.get("channel") or "user_initiated_share").strip()[:40]
    contact_id = int(data["trusted_contact_id"]) if data.get("trusted_contact_id") not in (None, "") else None
    contact_name = str(data.get("contact_name") or "User Manual Share").strip()
    target = str(data.get("recipient_target") or "").strip()
    now_iso = _now_iso()

    with db_session() as conn:
        row = _require_owned_event(conn, uid, event_id)
        sp = safety_profile_service.get_safety_profile(uid)
        user_row = conn.execute("SELECT full_name FROM users WHERE id = ?", (uid,)).fetchone()
        msg = _build_prepared_message(
            sp,
            user_row["full_name"] if user_row else "Traveler",
            row["location_label"] or "",
            row["lat"],
            row["lon"],
            row["location_status"],
            row["activated_at"],
            row["share_token"],
        )
        conn.execute(
            """
            INSERT INTO sos_notification_attempts (
                sos_event_id, user_id, trusted_contact_id, contact_name, contact_relationship,
                channel, recipient_target, prepared_message, delivery_status, provider_name,
                status_detail, attempted_at, updated_at
            ) VALUES (?, ?, ?, ?, '', 'user_initiated_share', ?, ?, 'user_share_opened', 'device_intent', ?, ?, ?)
            """,
            (
                int(event_id),
                uid,
                contact_id,
                contact_name,
                target,
                msg,
                f"Traveler opened manual share intent ({channel_detail}); actual external receipt depends on device app/network.",
                now_iso,
                now_iso,
            ),
        )
        updated = _require_owned_event(conn, uid, event_id)
        return _serialize_sos_event(conn, updated, include_attempts=True)


def close_sos_event(user_id: int, event_id: int, data: dict[str, Any]) -> dict[str, Any]:
    uid = int(user_id)
    action = str(data.get("action") or "").strip().lower()
    if action not in ("cancel", "resolve"):
        raise SosError("Action must be 'cancel' or 'resolve'.", 400)
    new_status = "cancelled" if action == "cancel" else "resolved"
    res_note = str(data.get("resolution_note") or "").strip()[:400]
    pin = str(data.get("pin") or "")
    now_iso = _now_iso()

    with db_session() as conn:
        row = _require_owned_event(conn, uid, event_id)
        if row["status"] != "active":
            raise SosError(f"SOS event is already {row['status']}.", 409)

        sp_row = conn.execute("SELECT sos_pin_hash FROM safety_profiles WHERE user_id = ?", (uid,)).fetchone()
        pin_hash = sp_row["sos_pin_hash"] if sp_row else ""
        if pin_hash and not _verify_pin(pin, pin_hash):
            raise SosError("Invalid SOS cancellation PIN.", 403)

        conn.execute(
            """
            UPDATE sos_events
            SET status = ?, share_active = 0, share_revoked_at = COALESCE(NULLIF(share_revoked_at, ''), ?),
                resolved_at = ?, resolution_note = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (new_status, now_iso, now_iso, res_note, now_iso, int(event_id), uid),
        )
        create_notification(
            user_id=uid,
            notif_type="upcoming_trip",
            title=f"SOS {new_status.title()} (#{event_id})",
            message=f"Emergency event #{event_id} marked {new_status} at {now_iso}. Share link revoked.",
            severity="info",
            related_entity_type="sos_event",
            related_entity_id=int(event_id),
            dedupe_key=f"sos_closed_{event_id}_{new_status}",
            conn=conn,
        )
        updated = _require_owned_event(conn, uid, event_id)
        return _serialize_sos_event(conn, updated, include_attempts=True)


def revoke_sos_share(user_id: int, event_id: int) -> dict[str, Any]:
    uid = int(user_id)
    now_iso = _now_iso()
    with db_session() as conn:
        _require_owned_event(conn, uid, event_id)
        conn.execute(
            "UPDATE sos_events SET share_active = 0, share_revoked_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (now_iso, now_iso, int(event_id), uid),
        )
        updated = _require_owned_event(conn, uid, event_id)
        return _serialize_sos_event(conn, updated, include_attempts=True)


def retry_whatsapp_notifications(user_id: int, event_id: int) -> dict[str, Any]:
    """Retry dispatching WhatsApp Business Cloud API alerts for an active SOS event."""
    uid = int(user_id)
    sp = safety_profile_service.get_safety_profile(uid)
    sos_contacts = [c for c in (sp.get("trusted_contacts") or []) if c.get("notify_on_sos")]
    with db_session() as conn:
        row = _require_owned_event(conn, uid, event_id)
        if row["status"] != "active":
            raise SosError("Notifications can only be sent for an active SOS event.", 409)
        user_row = conn.execute("SELECT full_name FROM users WHERE id = ?", (uid,)).fetchone()
        traveler_name = user_row["full_name"] if user_row else "SHE-Route Traveler"
        msg = _build_prepared_message(
            sp,
            traveler_name,
            row["location_label"] or "",
            row["lat"],
            row["lon"],
            row["location_status"],
            row["activated_at"],
            row["share_token"],
        )
        _dispatch_whatsapp_for_event(
            conn,
            sos_id=int(event_id),
            uid=uid,
            traveler_name=traveler_name,
            activated_at=row["activated_at"],
            location_label=row["location_label"] or "",
            lat=row["lat"],
            lon=row["lon"],
            location_status=row["location_status"],
            share_token=row["share_token"],
            prepared_msg=msg,
            sos_contacts=sos_contacts,
        )
        updated = _require_owned_event(conn, uid, event_id)
        return _serialize_sos_event(conn, updated, include_attempts=True)


def apply_whatsapp_webhook_payload(payload: dict[str, Any]) -> int:
    """Update delivery_status from real Meta WhatsApp Cloud API webhook callbacks."""
    updates = whatsapp_service.extract_webhook_status_updates(payload)
    if not updates:
        return 0
    now_iso = _now_iso()
    applied = 0
    with db_session() as conn:
        for upd in updates:
            cur = conn.execute(
                """
                UPDATE sos_notification_attempts
                SET delivery_status = ?, status_detail = ?, updated_at = ?
                WHERE provider_message_id = ? AND provider_message_id != ''
                """,
                (upd["delivery_status"], upd["status_detail"], now_iso, upd["provider_message_id"]),
            )
            applied += int(cur.rowcount)
    return applied


def get_shared_sos_view(share_token: str) -> dict[str, Any]:
    token = str(share_token or "").strip()
    if not token:
        raise SosError("Emergency share token is required.", 400)

    with db_session() as conn:
        row = conn.execute("SELECT * FROM sos_events WHERE share_token = ?", (token,)).fetchone()
        if not row:
            raise SosError("Emergency share link not found.", 404)
        if not row["share_active"] or row["share_revoked_at"]:
            raise SosError("This emergency share link has been revoked by the traveler.", 410)

        exp_dt = _parse_dt(row["share_expires_at"])
        if exp_dt and _now_dt() > exp_dt:
            raise SosError("This emergency share link has expired.", 410)

        user_row = conn.execute("SELECT full_name FROM users WHERE id = ?", (int(row["user_id"]),)).fetchone()
        trip_summary = None
        if row["trip_id"] is not None:
            tr = conn.execute(
                "SELECT title, origin_name, destination_name FROM trips WHERE id = ?",
                (int(row["trip_id"]),),
            ).fetchone()
            if tr:
                trip_summary = dict(tr)

        guardian_summary = None
        if row["guardian_session_id"] is not None:
            gs = conn.execute(
                "SELECT session_label, status, last_checkin_at FROM guardian_sessions WHERE id = ?",
                (int(row["guardian_session_id"]),),
            ).fetchone()
            if gs:
                guardian_summary = dict(gs)

    return {
        "traveler_name": user_row["full_name"] if user_row else "SHE-Route Traveler",
        "status": row["status"],
        "activation_mode": row["activation_mode"],
        "sos_mode": (row["sos_mode"] or "silent") if "sos_mode" in row.keys() else "silent",
        "activated_at": row["activated_at"],
        "resolved_at": row["resolved_at"] or "",
        "note": row["note"] or "",
        "lat": float(row["lat"]) if row["lat"] is not None else None,
        "lon": float(row["lon"]) if row["lon"] is not None else None,
        "accuracy_m": float(row["accuracy_m"]) if row["accuracy_m"] is not None else None,
        "location_label": row["location_label"] or "",
        "location_status": row["location_status"],
        "location_timestamp": row["location_timestamp"] or "",
        "trip_summary": trip_summary,
        "guardian_summary": guardian_summary,
        "share_expires_at": row["share_expires_at"],
        "capability_note": (
            "Read-only SHE-Route emergency status view. Coordinates reflect the latest foreground report submitted by the traveler's device."
        ),
    }
