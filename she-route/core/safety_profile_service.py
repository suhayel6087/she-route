"""Personal Safety Profile and multi-contact emergency circle management."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

from core.constants import (
    DEFAULT_EMERGENCY_MESSAGE_TEMPLATE,
    SAFE_ACCOMMODATION_REQUIREMENTS,
    SAFE_CHECKIN_INTERVALS,
    SAFE_TRANSPORT_REQUIREMENTS,
)
from core.database import db_session


class SafetyProfileError(ValueError):
    """Raised on validation or ownership error in personal safety profile APIs."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_json_list(raw: str | None) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except Exception:
        return []


def _serialize_contact(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "name": row["name"],
        "relationship": row["relationship"] or "",
        "phone": row["phone"] or "",
        "email": row["email"] or "",
        "priority_order": int(row["priority_order"]),
        "is_primary": bool(row["is_primary"]),
        "notify_on_sos": bool(row["notify_on_sos"]),
        "allow_live_location": bool(row["allow_live_location"]),
        "notes": row["notes"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _sync_legacy_emergency_contact(conn, user_id: int) -> None:
    """Keep profiles.emergency_contact aligned with primary trusted contact when present."""
    prim = conn.execute(
        """
        SELECT name, phone, email FROM trusted_contacts
        WHERE user_id = ?
        ORDER BY is_primary DESC, priority_order ASC, id ASC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()
    if prim is None:
        return
    handle = prim["phone"] or prim["email"] or ""
    summary = f"{prim['name']} ({handle})" if handle else prim["name"]
    conn.execute(
        "UPDATE profiles SET emergency_contact = ?, updated_at = ? WHERE user_id = ?",
        (summary, _now_iso(), user_id),
    )


def list_trusted_contacts(user_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM trusted_contacts
            WHERE user_id = ?
            ORDER BY is_primary DESC, priority_order ASC, id ASC
            """,
            (user_id,),
        ).fetchall()
    return [_serialize_contact(r) for r in rows]


def get_safety_profile(user_id: int) -> dict[str, Any]:
    now = _now_iso()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM safety_profiles WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO safety_profiles (
                    user_id, checkin_interval_minutes, emergency_message_template,
                    location_sharing_consent, share_live_coords, share_trip_itinerary,
                    discreet_mode_default, preferred_safe_transport_json,
                    accommodation_safety_reqs_json, medical_allergy_notes, updated_at
                ) VALUES (?, 60, ?, 0, 1, 1, 0, '[]', '[]', '', ?)
                """,
                (user_id, DEFAULT_EMERGENCY_MESSAGE_TEMPLATE, now),
            )
            row = conn.execute("SELECT * FROM safety_profiles WHERE user_id = ?", (user_id,)).fetchone()
        contacts = conn.execute(
            """
            SELECT * FROM trusted_contacts
            WHERE user_id = ?
            ORDER BY is_primary DESC, priority_order ASC, id ASC
            """,
            (user_id,),
        ).fetchall()
        prof_row = conn.execute(
            "SELECT emergency_contact FROM profiles WHERE user_id = ?",
            (user_id,),
        ).fetchone()

    return {
        "user_id": int(user_id),
        "checkin_interval_minutes": int(row["checkin_interval_minutes"]),
        "emergency_message_template": row["emergency_message_template"] or DEFAULT_EMERGENCY_MESSAGE_TEMPLATE,
        "location_sharing_consent": bool(row["location_sharing_consent"]),
        "share_live_coords": bool(row["share_live_coords"]),
        "share_trip_itinerary": bool(row["share_trip_itinerary"]),
        "discreet_mode_default": bool(row["discreet_mode_default"]),
        "preferred_safe_transport": _safe_json_list(row["preferred_safe_transport_json"]),
        "accommodation_safety_reqs": _safe_json_list(row["accommodation_safety_reqs_json"]),
        "medical_allergy_notes": row["medical_allergy_notes"] or "",
        "updated_at": row["updated_at"],
        "legacy_emergency_contact": (prof_row["emergency_contact"] or "") if prof_row else "",
        "trusted_contacts": [_serialize_contact(c) for c in contacts],
    }


def update_safety_profile(user_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    current = get_safety_profile(user_id)
    interval = updates.get("checkin_interval_minutes", current["checkin_interval_minutes"])
    try:
        interval_int = int(interval)
    except (TypeError, ValueError) as exc:
        raise SafetyProfileError("Check-in interval must be an integer number of minutes.", 400) from exc
    if interval_int not in SAFE_CHECKIN_INTERVALS:
        raise SafetyProfileError(
            f"Check-in interval must be one of: {', '.join(str(x) for x in SAFE_CHECKIN_INTERVALS)} minutes.",
            400,
        )

    template = updates.get("emergency_message_template", current["emergency_message_template"])
    clean_template = str(template or "").strip() or DEFAULT_EMERGENCY_MESSAGE_TEMPLATE
    if len(clean_template) < 10:
        raise SafetyProfileError("Emergency message template must be at least 10 characters.", 400)

    tr_prefs = updates.get("preferred_safe_transport", current["preferred_safe_transport"])
    if not isinstance(tr_prefs, list):
        raise SafetyProfileError("preferred_safe_transport must be a list.", 400)
    clean_tr = [str(x) for x in tr_prefs if str(x) in SAFE_TRANSPORT_REQUIREMENTS]

    stay_reqs = updates.get("accommodation_safety_reqs", current["accommodation_safety_reqs"])
    if not isinstance(stay_reqs, list):
        raise SafetyProfileError("accommodation_safety_reqs must be a list.", 400)
    clean_stay = [str(x) for x in stay_reqs if str(x) in SAFE_ACCOMMODATION_REQUIREMENTS]

    loc_consent = bool(updates.get("location_sharing_consent", current["location_sharing_consent"]))
    share_live = bool(updates.get("share_live_coords", current["share_live_coords"]))
    share_itin = bool(updates.get("share_trip_itinerary", current["share_trip_itinerary"]))
    discreet_def = bool(updates.get("discreet_mode_default", current["discreet_mode_default"]))
    med_notes = str(updates.get("medical_allergy_notes", current["medical_allergy_notes"]) or "").strip()
    now = _now_iso()

    with db_session() as conn:
        conn.execute(
            """
            UPDATE safety_profiles
            SET checkin_interval_minutes = ?,
                emergency_message_template = ?,
                location_sharing_consent = ?,
                share_live_coords = ?,
                share_trip_itinerary = ?,
                discreet_mode_default = ?,
                preferred_safe_transport_json = ?,
                accommodation_safety_reqs_json = ?,
                medical_allergy_notes = ?,
                updated_at = ?
            WHERE user_id = ?
            """,
            (
                interval_int,
                clean_template,
                int(loc_consent),
                int(share_live),
                int(share_itin),
                int(discreet_def),
                json.dumps(clean_tr),
                json.dumps(clean_stay),
                med_notes,
                now,
                user_id,
            ),
        )
    return get_safety_profile(user_id)


def create_trusted_contact(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name", "")).strip()
    relationship = str(data.get("relationship", "")).strip()
    phone = str(data.get("phone", "")).strip()
    email = str(data.get("email", "")).strip()
    notes = str(data.get("notes", "")).strip()
    if len(name) < 2:
        raise SafetyProfileError("Contact name must be at least 2 characters.", 400)
    if not phone and not email:
        raise SafetyProfileError("Provide at least a phone number or email address for the trusted contact.", 400)

    try:
        priority_order = max(1, int(data.get("priority_order", 1)))
    except (TypeError, ValueError) as exc:
        raise SafetyProfileError("Priority order must be a positive integer.", 400) from exc

    is_primary = bool(data.get("is_primary", False))
    notify_on_sos = bool(data.get("notify_on_sos", True))
    allow_live_location = bool(data.get("allow_live_location", True))
    now = _now_iso()

    with db_session() as conn:
        existing_cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM trusted_contacts WHERE user_id = ?",
            (user_id,),
        ).fetchone()["c"]
        if existing_cnt == 0:
            is_primary = True
        if is_primary:
            conn.execute("UPDATE trusted_contacts SET is_primary = 0 WHERE user_id = ?", (user_id,))
        cur = conn.execute(
            """
            INSERT INTO trusted_contacts (
                user_id, name, relationship, phone, email, priority_order,
                is_primary, notify_on_sos, allow_live_location, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                name,
                relationship,
                phone,
                email,
                priority_order,
                int(is_primary),
                int(notify_on_sos),
                int(allow_live_location),
                notes,
                now,
                now,
            ),
        )
        cid = int(cur.lastrowid)
        _sync_legacy_emergency_contact(conn, user_id)
        row = conn.execute("SELECT * FROM trusted_contacts WHERE id = ? AND user_id = ?", (cid, user_id)).fetchone()
    return _serialize_contact(row)


def update_trusted_contact(user_id: int, contact_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now = _now_iso()
    with db_session() as conn:
        cur_row = conn.execute(
            "SELECT * FROM trusted_contacts WHERE id = ? AND user_id = ?",
            (contact_id, user_id),
        ).fetchone()
        if cur_row is None:
            raise SafetyProfileError("Trusted contact not found.", 404)

        name = str(data.get("name", cur_row["name"])).strip()
        relationship = str(data.get("relationship", cur_row["relationship"])).strip()
        phone = str(data.get("phone", cur_row["phone"])).strip()
        email = str(data.get("email", cur_row["email"])).strip()
        notes = str(data.get("notes", cur_row["notes"])).strip()
        if len(name) < 2:
            raise SafetyProfileError("Contact name must be at least 2 characters.", 400)
        if not phone and not email:
            raise SafetyProfileError("Provide at least a phone number or email address for the trusted contact.", 400)

        try:
            priority_order = max(1, int(data.get("priority_order", cur_row["priority_order"])))
        except (TypeError, ValueError) as exc:
            raise SafetyProfileError("Priority order must be a positive integer.", 400) from exc

        is_primary = bool(data.get("is_primary", cur_row["is_primary"]))
        notify_on_sos = bool(data.get("notify_on_sos", cur_row["notify_on_sos"]))
        allow_live_location = bool(data.get("allow_live_location", cur_row["allow_live_location"]))

        if is_primary:
            conn.execute("UPDATE trusted_contacts SET is_primary = 0 WHERE user_id = ?", (user_id,))
        conn.execute(
            """
            UPDATE trusted_contacts
            SET name = ?, relationship = ?, phone = ?, email = ?, priority_order = ?,
                is_primary = ?, notify_on_sos = ?, allow_live_location = ?, notes = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                name,
                relationship,
                phone,
                email,
                priority_order,
                int(is_primary),
                int(notify_on_sos),
                int(allow_live_location),
                notes,
                now,
                contact_id,
                user_id,
            ),
        )
        _sync_legacy_emergency_contact(conn, user_id)
        updated = conn.execute("SELECT * FROM trusted_contacts WHERE id = ? AND user_id = ?", (contact_id, user_id)).fetchone()
    return _serialize_contact(updated)


def delete_trusted_contact(user_id: int, contact_id: int) -> None:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM trusted_contacts WHERE id = ? AND user_id = ?",
            (contact_id, user_id),
        )
        if cur.rowcount == 0:
            raise SafetyProfileError("Trusted contact not found.", 404)
        _sync_legacy_emergency_contact(conn, user_id)
