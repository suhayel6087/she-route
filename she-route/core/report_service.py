"""Community safety reporting and moderation service backed by SQLite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from core.constants import REPORT_CATEGORIES, REPORT_STATUSES
from core.database import db_session
from core.notification_service import create_notification


class ReportError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _public_report_dict(r) -> dict[str, Any]:
    """Serialize report without exposing reporter's personal identity."""
    return {
        "id": int(r["id"]),
        "location_name": r["location_name"],
        "lat": float(r["lat"]),
        "lon": float(r["lon"]),
        "category": r["category"],
        "description": r["description"],
        "supporting_details": r["supporting_details"] or "",
        "severity": int(r["severity"]),
        "observed_at": r["observed_at"],
        "status": r["status"],
        "moderation_note": r["moderation_note"] or "",
        "moderated_at": r["moderated_at"] or "",
        "created_at": r["created_at"],
        "reporter_label": "Anonymous community member",
    }


def submit_report(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    location_name = str(data.get("location_name", "")).strip()
    category = str(data.get("category", "")).strip()
    description = str(data.get("description", "")).strip()
    supporting_details = str(data.get("supporting_details", "")).strip()

    if not location_name:
        raise ReportError("Location name is required.", 400)
    if category not in REPORT_CATEGORIES:
        raise ReportError(f"Category must be one of: {', '.join(REPORT_CATEGORIES)}.", 400)
    if len(description) < 10:
        raise ReportError("Description must be at least 10 characters.", 400)

    try:
        lat = float(data["lat"])
        lon = float(data["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError("Valid latitude and longitude coordinates are required.", 400) from exc
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ReportError("Latitude/longitude out of valid range.", 400)

    severity = int(data.get("severity", 2))
    if severity not in (1, 2, 3):
        raise ReportError("Severity must be 1, 2, or 3.", 400)

    observed_raw = str(data.get("observed_at", "")).strip()
    if not observed_raw:
        observed_dt = datetime.now()
    else:
        try:
            observed_dt = datetime.fromisoformat(observed_raw.replace("Z", "+00:00"))
            if observed_dt.tzinfo is not None:
                observed_dt = observed_dt.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError as exc:
            raise ReportError("Invalid observed_at timestamp.", 400) from exc

    if observed_dt > datetime.now() + timedelta(minutes=5):
        raise ReportError("Observation timestamp cannot be in the future.", 400)

    now = _now_iso()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO community_reports (
                user_id, location_name, lat, lon, category, description,
                supporting_details, severity, observed_at, status,
                moderation_note, moderated_by, moderated_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending review', '', NULL, '', ?, ?)
            """,
            (
                user_id,
                location_name,
                lat,
                lon,
                category,
                description,
                supporting_details,
                severity,
                observed_dt.isoformat(timespec="seconds"),
                now,
                now,
            ),
        )
        rid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM community_reports WHERE id = ?", (rid,)).fetchone()
    return _public_report_dict(row)


def list_public_reports(
    status_filter: list[str] | None = None,
    category_filter: list[str] | None = None,
    days_window: int | None = None,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM community_reports WHERE 1=1"
    params: list[Any] = []
    if status_filter:
        valid = [s for s in status_filter if s in REPORT_STATUSES]
        if not valid:
            return []
        placeholders = ",".join("?" for _ in valid)
        query += f" AND status IN ({placeholders})"
        params.extend(valid)
    if category_filter:
        valid_c = [c for c in category_filter if c in REPORT_CATEGORIES]
        if not valid_c:
            return []
        placeholders = ",".join("?" for _ in valid_c)
        query += f" AND category IN ({placeholders})"
        params.extend(valid_c)
    if days_window and days_window > 0:
        cutoff = (datetime.now() - timedelta(days=int(days_window))).isoformat(timespec="seconds")
        query += " AND observed_at >= ?"
        params.append(cutoff)

    query += " ORDER BY observed_at DESC, id DESC"
    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_public_report_dict(r) for r in rows]


def list_user_reports(user_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM community_reports WHERE user_id = ? ORDER BY created_at DESC, id DESC",
            (user_id,),
        ).fetchall()
    return [_public_report_dict(r) for r in rows]


def moderate_report(
    moderator_user: dict[str, Any],
    report_id: int,
    new_status: str,
    moderation_note: str = "",
) -> dict[str, Any]:
    if moderator_user.get("role") != "moderator":
        raise ReportError("Moderator privileges required to change report status.", 403)
    if new_status not in REPORT_STATUSES:
        raise ReportError(f"Status must be one of: {', '.join(REPORT_STATUSES)}.", 400)

    now = _now_iso()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM community_reports WHERE id = ?", (report_id,)).fetchone()
        if row is None:
            raise ReportError("Community report not found.", 404)
        old_status = row["status"]
        conn.execute(
            """
            UPDATE community_reports
            SET status = ?, moderation_note = ?, moderated_by = ?, moderated_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, moderation_note.strip(), moderator_user["id"], now, now, report_id),
        )
        if old_status != new_status:
            sev = "info" if new_status == "Verified" else "warning"
            create_notification(
                user_id=int(row["user_id"]),
                notif_type="report_status",
                title=f"Safety report #{report_id} status updated",
                message=(
                    f"Your report at '{row['location_name']}' changed from "
                    f"'{old_status}' to '{new_status}'."
                    + (f" Note: {moderation_note.strip()}" if moderation_note.strip() else "")
                ),
                severity=sev,
                related_entity_type="report",
                related_entity_id=report_id,
                conn=conn,
            )
        updated = conn.execute("SELECT * FROM community_reports WHERE id = ?", (report_id,)).fetchone()
    return _public_report_dict(updated)

