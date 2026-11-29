"""Event-driven notification service backed by SQLite."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from core.database import db_session


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_notification(
    user_id: int,
    notif_type: str,
    title: str,
    message: str,
    severity: str = "info",
    related_entity_type: str = "",
    related_entity_id: int | None = None,
    dedupe_key: str = "",
    conn=None,
) -> int | None:
    """Create a notification record, optionally deduplicating by dedupe_key."""
    def _insert(c) -> int | None:
        if dedupe_key:
            exists = c.execute(
                "SELECT id FROM notifications WHERE user_id = ? AND dedupe_key = ?",
                (user_id, dedupe_key),
            ).fetchone()
            if exists is not None:
                return int(exists["id"])
        cur = c.execute(
            """
            INSERT INTO notifications (
                user_id, notif_type, title, message, severity,
                related_entity_type, related_entity_id, dedupe_key, is_read, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                user_id,
                notif_type,
                title,
                message,
                severity,
                related_entity_type,
                related_entity_id,
                dedupe_key,
                _now_iso(),
            ),
        )
        return int(cur.lastrowid)

    if conn is not None:
        return _insert(conn)
    with db_session() as own_conn:
        return _insert(own_conn)


def sync_upcoming_trip_notifications(user_id: int) -> None:
    """Generate genuine alerts for saved trips departing within the next 7 days."""
    today = date.today()
    with db_session() as conn:
        trips = conn.execute(
            "SELECT id, title, destination_name, departure_date FROM trips WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        for t in trips:
            try:
                dep = date.fromisoformat(t["departure_date"])
            except Exception:
                continue
            days_until = (dep - today).days
            if 0 <= days_until <= 7:
                when = "today" if days_until == 0 else ("tomorrow" if days_until == 1 else f"in {days_until} days")
                sev = "warning" if days_until <= 2 else "info"
                create_notification(
                    user_id=user_id,
                    notif_type="upcoming_trip",
                    title=f"Upcoming trip: {t['title']}",
                    message=f"Your trip to {t['destination_name']} departs {when} ({t['departure_date']}).",
                    severity=sev,
                    related_entity_type="trip",
                    related_entity_id=int(t["id"]),
                    dedupe_key=f"upcoming_trip:{t['id']}:{t['departure_date']}:{days_until}",
                    conn=conn,
                )


def list_notifications(user_id: int, unread_only: bool = False) -> dict[str, Any]:
    with db_session() as conn:
        query = "SELECT * FROM notifications WHERE user_id = ?"
        params: list[Any] = [user_id]
        if unread_only:
            query += " AND is_read = 0"
        query += " ORDER BY id DESC LIMIT 100"
        rows = conn.execute(query, params).fetchall()
        unread_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM notifications WHERE user_id = ? AND is_read = 0",
            (user_id,),
        ).fetchone()["cnt"]
    items = [
        {
            "id": int(r["id"]),
            "notif_type": r["notif_type"],
            "title": r["title"],
            "message": r["message"],
            "severity": r["severity"],
            "related_entity_type": r["related_entity_type"],
            "related_entity_id": r["related_entity_id"],
            "is_read": bool(r["is_read"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return {"items": items, "unread_count": int(unread_count)}


def mark_notification_read(user_id: int, notif_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
            (notif_id, user_id),
        )
        return cur.rowcount > 0


def mark_all_read(user_id: int) -> int:
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0",
            (user_id,),
        )
        return int(cur.rowcount)

