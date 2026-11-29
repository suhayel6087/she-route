"""Authentication, session management, and user profile service."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from core import config
from core.constants import CURRENCIES, TRAVEL_STYLES
from core.database import db_session

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


class AuthError(ValueError):
    """Raised on authentication, registration, or authorization failure."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(config.SECRET_KEY, salt="sheroute-auth-session")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    if len(password) < 6:
        raise AuthError("Password must be at least 6 characters long.", 400)
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return f"pbkdf2_sha256$200000${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_s, salt_hex, hash_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iter_s))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _issue_session(conn, user_id: int, role: str) -> str:
    nonce = os.urandom(12).hex()
    token = _serializer().dumps({"uid": user_id, "role": role, "nonce": nonce})
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=config.TOKEN_MAX_AGE_SECONDS)).isoformat(
        timespec="seconds"
    )
    conn.execute(
        "INSERT INTO user_sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (_token_hash(token), user_id, expires_at, _now_iso()),
    )
    return token


def _user_with_profile(conn, user_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT u.id, u.email, u.full_name, u.role, u.is_active, u.created_at,
               p.phone, p.emergency_contact, p.preferred_currency, p.travel_style,
               p.safety_priority, p.home_city, p.accessibility_notes, p.updated_at
        FROM users u
        LEFT JOIN profiles p ON p.user_id = u.id
        WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()
    if row is None:
        raise AuthError("User account not found.", 404)
    return {
        "id": row["id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
        "profile": {
            "phone": row["phone"] or "",
            "emergency_contact": row["emergency_contact"] or "",
            "preferred_currency": row["preferred_currency"] or "INR",
            "travel_style": row["travel_style"] or "Solo Explorer",
            "safety_priority": float(row["safety_priority"] if row["safety_priority"] is not None else 4.0),
            "home_city": row["home_city"] or "",
            "accessibility_notes": row["accessibility_notes"] or "",
            "updated_at": row["updated_at"] or row["created_at"],
        },
    }


def register_user(
    email: str,
    password: str,
    full_name: str,
    phone: str = "",
    emergency_contact: str = "",
    preferred_currency: str = "INR",
    travel_style: str = "Solo Explorer",
    home_city: str = "",
    moderator_key: str = "",
) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    clean_name = (full_name or "").strip()
    if not EMAIL_RE.match(clean_email):
        raise AuthError("Please enter a valid email address.", 400)
    if len(clean_name) < 2:
        raise AuthError("Full name must be at least 2 characters.", 400)
    if preferred_currency not in CURRENCIES:
        preferred_currency = "INR"
    if travel_style not in TRAVEL_STYLES:
        travel_style = "Solo Explorer"

    role = "traveler"
    if moderator_key.strip():
        if not config.MODERATOR_KEY or not hmac.compare_digest(moderator_key.strip(), config.MODERATOR_KEY):
            raise AuthError("Invalid moderator access key.", 403)
        role = "moderator"

    pw_hash = hash_password(password or "")
    now = _now_iso()

    with db_session() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (clean_email,)).fetchone()
        if existing is not None:
            raise AuthError("An account with this email already exists.", 409)

        cur = conn.execute(
            "INSERT INTO users (email, password_hash, full_name, role, is_active, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 1, ?, ?)",
            (clean_email, pw_hash, clean_name, role, now, now),
        )
        user_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO profiles (
                user_id, phone, emergency_contact, preferred_currency,
                travel_style, safety_priority, home_city, accessibility_notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, 4.0, ?, '', ?)
            """,
            (
                user_id,
                phone.strip(),
                emergency_contact.strip(),
                preferred_currency,
                travel_style,
                home_city.strip(),
                now,
            ),
        )
        token = _issue_session(conn, user_id, role)
        user = _user_with_profile(conn, user_id)

    return {"token": token, "user": user}


def login_user(email: str, password: str) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        raise AuthError("Email and password are required.", 400)

    with db_session() as conn:
        row = conn.execute(
            "SELECT id, password_hash, role, is_active FROM users WHERE email = ?",
            (clean_email,),
        ).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            raise AuthError("Invalid email or password.", 401)
        if not row["is_active"]:
            raise AuthError("This account is disabled.", 403)

        user_id = int(row["id"])
        token = _issue_session(conn, user_id, row["role"])
        user = _user_with_profile(conn, user_id)

    return {"token": token, "user": user}


def authenticate_token(token: str) -> dict[str, Any]:
    if not token:
        raise AuthError("Authentication token required.", 401)
    try:
        payload = _serializer().loads(token, max_age=config.TOKEN_MAX_AGE_SECONDS)
    except SignatureExpired as exc:
        raise AuthError("Session expired. Please sign in again.", 401) from exc
    except BadSignature as exc:
        raise AuthError("Invalid session token.", 401) from exc

    user_id = int(payload.get("uid", 0))
    t_hash = _token_hash(token)

    with db_session() as conn:
        sess = conn.execute(
            "SELECT user_id, expires_at FROM user_sessions WHERE token_hash = ?",
            (t_hash,),
        ).fetchone()
        if sess is None or int(sess["user_id"]) != user_id:
            raise AuthError("Session is no longer active. Please sign in again.", 401)
        if datetime.fromisoformat(sess["expires_at"]) < datetime.now(timezone.utc):
            conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (t_hash,))
            raise AuthError("Session expired. Please sign in again.", 401)
        return _user_with_profile(conn, user_id)


def logout_user(token: str) -> None:
    if not token:
        return
    with db_session() as conn:
        conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (_token_hash(token),))


def get_profile(user_id: int) -> dict[str, Any]:
    with db_session() as conn:
        return _user_with_profile(conn, user_id)


def update_profile(user_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    full_name = updates.get("full_name")
    phone = updates.get("phone")
    emergency_contact = updates.get("emergency_contact")
    preferred_currency = updates.get("preferred_currency")
    travel_style = updates.get("travel_style")
    safety_priority = updates.get("safety_priority")
    home_city = updates.get("home_city")
    accessibility_notes = updates.get("accessibility_notes")
    moderator_key = updates.get("moderator_key", "")
    now = _now_iso()

    with db_session() as conn:
        current = _user_with_profile(conn, user_id)
        if full_name is not None:
            clean_name = str(full_name).strip()
            if len(clean_name) < 2:
                raise AuthError("Full name must be at least 2 characters.", 400)
            conn.execute("UPDATE users SET full_name = ?, updated_at = ? WHERE id = ?", (clean_name, now, user_id))

        if moderator_key and str(moderator_key).strip():
            if not config.MODERATOR_KEY or not hmac.compare_digest(str(moderator_key).strip(), config.MODERATOR_KEY):
                raise AuthError("Invalid moderator access key.", 403)
            conn.execute("UPDATE users SET role = 'moderator', updated_at = ? WHERE id = ?", (now, user_id))

        cur_p = current["profile"]
        new_currency = preferred_currency if preferred_currency in CURRENCIES else cur_p["preferred_currency"]
        new_style = travel_style if travel_style in TRAVEL_STYLES else cur_p["travel_style"]
        new_safety = cur_p["safety_priority"]
        if safety_priority is not None:
            val = float(safety_priority)
            if not (1.0 <= val <= 8.0):
                raise AuthError("Safety priority must be between 1.0 and 8.0.", 400)
            new_safety = val

        conn.execute(
            """
            UPDATE profiles
            SET phone = ?, emergency_contact = ?, preferred_currency = ?,
                travel_style = ?, safety_priority = ?, home_city = ?,
                accessibility_notes = ?, updated_at = ?
            WHERE user_id = ?
            """,
            (
                cur_p["phone"] if phone is None else str(phone).strip(),
                cur_p["emergency_contact"] if emergency_contact is None else str(emergency_contact).strip(),
                new_currency,
                new_style,
                new_safety,
                cur_p["home_city"] if home_city is None else str(home_city).strip(),
                cur_p["accessibility_notes"] if accessibility_notes is None else str(accessibility_notes).strip(),
                now,
                user_id,
            ),
        )
        return _user_with_profile(conn, user_id)


def change_password(user_id: int, current_password: str, new_password: str) -> None:
    if not current_password or not new_password:
        raise AuthError("Current password and new password are required.", 400)
    if current_password == new_password:
        raise AuthError("New password must differ from your current password.", 400)
    new_hash = hash_password(new_password)
    now = _now_iso()

    with db_session() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise AuthError("User not found.", 404)
        if not verify_password(current_password, row["password_hash"]):
            raise AuthError("Current password is incorrect.", 401)
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (new_hash, now, user_id),
        )

