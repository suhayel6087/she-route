"""Relational SQLite database schema and connection management for SHE-Route."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from core import config
from core.constants import CATEGORY_GROUPS

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'traveler' CHECK (role IN ('traveler', 'moderator')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS profiles (
    user_id INTEGER PRIMARY KEY,
    phone TEXT DEFAULT '',
    emergency_contact TEXT DEFAULT '',
    preferred_currency TEXT NOT NULL DEFAULT 'INR',
    travel_style TEXT NOT NULL DEFAULT 'Solo Explorer',
    safety_priority REAL NOT NULL DEFAULT 4.0,
    home_city TEXT DEFAULT '',
    accessibility_notes TEXT DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS destinations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    state TEXT DEFAULT '',
    country TEXT DEFAULT '',
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    source TEXT NOT NULL DEFAULT 'nominatim',
    osm_id TEXT DEFAULT '',
    metadata_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS saved_locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    destination_id INTEGER,
    name TEXT NOT NULL,
    address TEXT DEFAULT '',
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    category TEXT DEFAULT 'destination',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (destination_id) REFERENCES destinations(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    origin_name TEXT NOT NULL,
    origin_lat REAL,
    origin_lon REAL,
    destination_name TEXT NOT NULL,
    destination_lat REAL,
    destination_lon REAL,
    departure_date TEXT NOT NULL,
    return_date TEXT NOT NULL,
    num_travellers INTEGER NOT NULL DEFAULT 1 CHECK (num_travellers >= 1),
    num_days INTEGER NOT NULL DEFAULT 1 CHECK (num_days >= 1),
    available_budget REAL NOT NULL DEFAULT 0.0 CHECK (available_budget >= 0),
    preferred_currency TEXT NOT NULL DEFAULT 'INR',
    travel_preferences TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS trip_budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    origin_name TEXT NOT NULL DEFAULT '',
    destination_name TEXT NOT NULL DEFAULT '',
    departure_date TEXT DEFAULT '',
    return_date TEXT DEFAULT '',
    num_travellers INTEGER NOT NULL DEFAULT 1 CHECK (num_travellers >= 1),
    num_days INTEGER NOT NULL DEFAULT 1 CHECK (num_days >= 1),
    available_budget REAL NOT NULL DEFAULT 0.0 CHECK (available_budget >= 0),
    preferred_currency TEXT NOT NULL DEFAULT 'INR',
    travel_preferences TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE SET NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS expense_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    group_type TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS planned_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    budget_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    category_group TEXT NOT NULL CHECK (category_group IN ('transportation', 'accommodation', 'food', 'activity', 'additional')),
    subcategory TEXT NOT NULL,
    item_name TEXT NOT NULL,
    location TEXT DEFAULT '',
    amount REAL NOT NULL DEFAULT 0.0 CHECK (amount >= 0),
    price_source TEXT NOT NULL DEFAULT 'user_entered' CHECK (price_source IN ('user_entered', 'api_sourced')),
    planned_date TEXT DEFAULT '',
    check_in_date TEXT DEFAULT '',
    check_out_date TEXT DEFAULT '',
    num_rooms INTEGER DEFAULT 1,
    nights INTEGER DEFAULT 1,
    cost_per_night REAL DEFAULT 0.0,
    accommodation_type TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (budget_id) REFERENCES trip_budgets(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS actual_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    budget_id INTEGER NOT NULL,
    trip_id INTEGER,
    user_id INTEGER NOT NULL,
    expense_name TEXT NOT NULL,
    category_group TEXT NOT NULL CHECK (category_group IN ('transportation', 'accommodation', 'food', 'activity', 'additional')),
    subcategory TEXT DEFAULT '',
    amount REAL NOT NULL CHECK (amount >= 0),
    expense_date TEXT NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'UPI',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (budget_id) REFERENCES trip_budgets(id) ON DELETE CASCADE,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE SET NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS itineraries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS itinerary_activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    itinerary_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    day_number INTEGER NOT NULL CHECK (day_number >= 1),
    activity_date TEXT DEFAULT '',
    start_time TEXT DEFAULT '09:00',
    end_time TEXT DEFAULT '10:00',
    sort_order INTEGER NOT NULL DEFAULT 0,
    activity_type TEXT NOT NULL DEFAULT 'attraction' CHECK (activity_type IN ('attraction', 'accommodation', 'transport', 'meal', 'other')),
    title TEXT NOT NULL,
    location_name TEXT DEFAULT '',
    lat REAL,
    lon REAL,
    transport_mode TEXT DEFAULT '',
    accommodation_name TEXT DEFAULT '',
    estimated_cost REAL NOT NULL DEFAULT 0.0 CHECK (estimated_cost >= 0),
    price_source TEXT NOT NULL DEFAULT 'user_entered',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (itinerary_id) REFERENCES itineraries(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS community_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    location_name TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    supporting_details TEXT DEFAULT '',
    severity INTEGER NOT NULL DEFAULT 2 CHECK (severity BETWEEN 1 AND 3),
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending review' CHECK (status IN ('Pending review', 'Verified', 'Rejected')),
    moderation_note TEXT DEFAULT '',
    moderated_by INTEGER,
    moderated_at TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (moderated_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    notif_type TEXT NOT NULL CHECK (notif_type IN ('upcoming_trip', 'budget_warning', 'report_status', 'itinerary_update')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warning', 'critical')),
    related_entity_type TEXT DEFAULT '',
    related_entity_id INTEGER,
    dedupe_key TEXT DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS geo_cache (
    cache_key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    expires_at REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trip_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    preferences_json TEXT NOT NULL DEFAULT '{}',
    plan_json TEXT NOT NULL DEFAULT '{}',
    version_number INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS trip_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL,
    label TEXT NOT NULL,
    source_scenario_id INTEGER,
    snapshot_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS trip_scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    base_version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'saved' CHECK (status IN ('draft', 'saved', 'applied', 'discarded', 'optimised')),
    inputs_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    applied_at TEXT DEFAULT '',
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS trusted_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    relationship TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    email TEXT DEFAULT '',
    priority_order INTEGER NOT NULL DEFAULT 1,
    is_primary INTEGER NOT NULL DEFAULT 0,
    notify_on_sos INTEGER NOT NULL DEFAULT 1,
    allow_live_location INTEGER NOT NULL DEFAULT 1,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS safety_profiles (
    user_id INTEGER PRIMARY KEY,
    checkin_interval_minutes INTEGER NOT NULL DEFAULT 60,
    emergency_message_template TEXT NOT NULL DEFAULT '',
    location_sharing_consent INTEGER NOT NULL DEFAULT 0,
    share_live_coords INTEGER NOT NULL DEFAULT 1,
    share_trip_itinerary INTEGER NOT NULL DEFAULT 1,
    discreet_mode_default INTEGER NOT NULL DEFAULT 0,
    sos_pin_hash TEXT NOT NULL DEFAULT '',
    sos_discreet_trigger TEXT NOT NULL DEFAULT 'hold_confirm',
    preferred_safe_transport_json TEXT NOT NULL DEFAULT '[]',
    accommodation_safety_reqs_json TEXT NOT NULL DEFAULT '[]',
    medical_allergy_notes TEXT DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS transport_verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    trip_id INTEGER NOT NULL,
    activity_id INTEGER,
    transport_type TEXT NOT NULL DEFAULT 'Taxi / Cab',
    provider_name TEXT DEFAULT '',
    booking_reference TEXT DEFAULT '',
    pickup_location TEXT DEFAULT '',
    pickup_lat REAL,
    pickup_lon REAL,
    dropoff_location TEXT DEFAULT '',
    dropoff_lat REAL,
    dropoff_lon REAL,
    scheduled_departure TEXT DEFAULT '',
    scheduled_arrival TEXT DEFAULT '',
    vehicle_registration TEXT DEFAULT '',
    driver_name TEXT DEFAULT '',
    driver_contact TEXT DEFAULT '',
    booking_notes TEXT DEFAULT '',
    data_source TEXT NOT NULL DEFAULT 'user_entered' CHECK (data_source IN ('user_entered', 'provider_verified', 'estimated_plan')),
    provider_verified INTEGER NOT NULL DEFAULT 0,
    checklist_json TEXT NOT NULL DEFAULT '{}',
    verification_status TEXT NOT NULL DEFAULT 'pending' CHECK (verification_status IN ('pending', 'checklist_completed', 'discrepancy_flagged')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE,
    FOREIGN KEY (activity_id) REFERENCES itinerary_activities(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS arrival_confirmations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    trip_id INTEGER NOT NULL,
    activity_id INTEGER,
    destination_name TEXT NOT NULL,
    destination_lat REAL,
    destination_lon REAL,
    expected_arrival TEXT DEFAULT '',
    estimated_duration_min REAL,
    arrival_status TEXT NOT NULL DEFAULT 'awaiting_arrival' CHECK (arrival_status IN ('awaiting_arrival', 'arrived_confirmed', 'delayed_or_assisted')),
    confirmed_at TEXT DEFAULT '',
    confirmation_note TEXT DEFAULT '',
    data_source TEXT NOT NULL DEFAULT 'estimated_route',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE,
    FOREIGN KEY (activity_id) REFERENCES itinerary_activities(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS guardian_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    trip_id INTEGER,
    transport_verification_id INTEGER,
    session_label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'completed', 'stopped')),
    origin_name TEXT DEFAULT '',
    origin_lat REAL,
    origin_lon REAL,
    destination_name TEXT DEFAULT '',
    destination_lat REAL,
    destination_lon REAL,
    route_coords_json TEXT NOT NULL DEFAULT '[]',
    checkin_interval_minutes INTEGER NOT NULL DEFAULT 60,
    next_checkin_due_at TEXT DEFAULT '',
    last_checkin_at TEXT DEFAULT '',
    last_ping_at TEXT DEFAULT '',
    last_lat REAL,
    last_lon REAL,
    last_location_label TEXT DEFAULT '',
    share_authorized INTEGER NOT NULL DEFAULT 0,
    authorized_contact_ids_json TEXT NOT NULL DEFAULT '[]',
    monitoring_mode TEXT NOT NULL DEFAULT 'web_session_checkin',
    notes TEXT DEFAULT '',
    started_at TEXT NOT NULL,
    ended_at TEXT DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE SET NULL,
    FOREIGN KEY (transport_verification_id) REFERENCES transport_verifications(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS guardian_pings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    accuracy_m REAL,
    location_label TEXT DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual_update' CHECK (source IN ('manual_update', 'session_browser_geolocation', 'itinerary_checkpoint')),
    deviation_distance_m REAL,
    is_route_deviation INTEGER NOT NULL DEFAULT 0,
    unexpected_stop_minutes REAL DEFAULT 0.0,
    is_unexpected_stop INTEGER NOT NULL DEFAULT 0,
    recorded_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES guardian_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS guardian_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'checked_in_safe' CHECK (status IN ('checked_in_safe', 'need_assistance', 'delayed_note')),
    note TEXT DEFAULT '',
    lat REAL,
    lon REAL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES guardian_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS location_share_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    trusted_contact_id INTEGER,
    share_token TEXT NOT NULL UNIQUE,
    label TEXT DEFAULT '',
    include_live_coords INTEGER NOT NULL DEFAULT 1,
    include_itinerary INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT NOT NULL,
    revoked_at TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES guardian_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (trusted_contact_id) REFERENCES trusted_contacts(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS guardian_escalations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    escalation_type TEXT NOT NULL CHECK (escalation_type IN ('missed_checkin', 'assistance_requested', 'route_deviation', 'unexpected_stop', 'manual_alert')),
    severity TEXT NOT NULL DEFAULT 'warning' CHECK (severity IN ('info', 'warning', 'critical')),
    message TEXT NOT NULL,
    recipients_snapshot_json TEXT NOT NULL DEFAULT '[]',
    delivery_status TEXT NOT NULL DEFAULT 'logged_in_app_external_sms_not_configured',
    due_window_key TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES guardian_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sos_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    trip_id INTEGER,
    guardian_session_id INTEGER,
    activation_mode TEXT NOT NULL DEFAULT 'normal' CHECK (activation_mode IN ('normal', 'discreet')),
    sos_mode TEXT NOT NULL DEFAULT 'silent' CHECK (sos_mode IN ('silent', 'loud')),
    trigger_method TEXT NOT NULL DEFAULT 'manual_button',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled', 'resolved')),
    note TEXT DEFAULT '',
    lat REAL,
    lon REAL,
    accuracy_m REAL,
    location_label TEXT DEFAULT '',
    location_status TEXT NOT NULL DEFAULT 'unavailable' CHECK (location_status IN ('fresh_gps', 'stale_gps', 'guardian_checkpoint', 'trip_fallback', 'unavailable')),
    location_timestamp TEXT DEFAULT '',
    share_token TEXT NOT NULL UNIQUE,
    share_active INTEGER NOT NULL DEFAULT 1,
    share_expires_at TEXT NOT NULL,
    share_revoked_at TEXT DEFAULT '',
    activated_at TEXT NOT NULL,
    resolved_at TEXT DEFAULT '',
    resolution_note TEXT DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE SET NULL,
    FOREIGN KEY (guardian_session_id) REFERENCES guardian_sessions(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS sos_notification_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sos_event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    trusted_contact_id INTEGER,
    contact_name TEXT NOT NULL,
    contact_relationship TEXT DEFAULT '',
    channel TEXT NOT NULL DEFAULT 'in_app_log',
    recipient_target TEXT DEFAULT '',
    prepared_message TEXT NOT NULL,
    delivery_status TEXT NOT NULL DEFAULT 'logged_in_app_no_external_provider',
    provider_name TEXT DEFAULT 'none',
    provider_message_id TEXT DEFAULT '',
    status_detail TEXT DEFAULT '',
    attempted_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (sos_event_id) REFERENCES sos_events(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (trusted_contact_id) REFERENCES trusted_contacts(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_trips_user ON trips(user_id);
CREATE INDEX IF NOT EXISTS idx_budgets_user ON trip_budgets(user_id);
CREATE INDEX IF NOT EXISTS idx_planned_budget ON planned_expenses(budget_id);
CREATE INDEX IF NOT EXISTS idx_actual_budget ON actual_expenses(budget_id);
CREATE INDEX IF NOT EXISTS idx_itineraries_user ON itineraries(user_id);
CREATE INDEX IF NOT EXISTS idx_activities_itinerary ON itinerary_activities(itinerary_id, day_number, sort_order);
CREATE INDEX IF NOT EXISTS idx_saved_locations_user ON saved_locations(user_id);
CREATE INDEX IF NOT EXISTS idx_reports_status ON community_reports(status);
CREATE INDEX IF NOT EXISTS idx_reports_user ON community_reports(user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_trip_plans_trip ON trip_plans(trip_id, user_id);
CREATE INDEX IF NOT EXISTS idx_trip_versions_trip ON trip_versions(trip_id, user_id, version_number);
CREATE INDEX IF NOT EXISTS idx_trip_scenarios_trip ON trip_scenarios(trip_id, user_id, status);
CREATE INDEX IF NOT EXISTS idx_trusted_contacts_user ON trusted_contacts(user_id, is_primary, priority_order);
CREATE INDEX IF NOT EXISTS idx_transport_verif_trip ON transport_verifications(trip_id, user_id, activity_id);
CREATE INDEX IF NOT EXISTS idx_arrival_conf_trip ON arrival_confirmations(trip_id, user_id, activity_id);
CREATE INDEX IF NOT EXISTS idx_guardian_sessions_user ON guardian_sessions(user_id, status, trip_id);
CREATE INDEX IF NOT EXISTS idx_guardian_pings_session ON guardian_pings(session_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_guardian_checkins_session ON guardian_checkins(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_location_shares_token ON location_share_links(share_token, is_active);
CREATE INDEX IF NOT EXISTS idx_guardian_escalations_session ON guardian_escalations(session_id, due_window_key);
CREATE INDEX IF NOT EXISTS idx_sos_events_user ON sos_events(user_id, status, activated_at);
CREATE INDEX IF NOT EXISTS idx_sos_events_token ON sos_events(share_token, share_active);
CREATE INDEX IF NOT EXISTS idx_sos_attempts_event ON sos_notification_attempts(sos_event_id, user_id);
"""


def get_db_path() -> Path:
    return Path(config.DB_PATH)


def get_connection() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Initialize relational schema and clean out legacy demo/fake tables."""
    with db_session() as conn:
        # Remove legacy demo tables that held seeded fake data
        conn.execute("DROP TABLE IF EXISTS reports")
        conn.execute("DROP TABLE IF EXISTS budget_settings")
        conn.executescript(SCHEMA_SQL)
        # Safe additive column migrations for existing SQLite databases
        sp_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(safety_profiles)").fetchall()
        }
        if "sos_pin_hash" not in sp_cols:
            conn.execute("ALTER TABLE safety_profiles ADD COLUMN sos_pin_hash TEXT NOT NULL DEFAULT ''")
        if "sos_discreet_trigger" not in sp_cols:
            conn.execute("ALTER TABLE safety_profiles ADD COLUMN sos_discreet_trigger TEXT NOT NULL DEFAULT 'hold_confirm'")
        sos_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sos_events)").fetchall()}
        if "sos_mode" not in sos_cols:
            conn.execute("ALTER TABLE sos_events ADD COLUMN sos_mode TEXT NOT NULL DEFAULT 'silent'")
        att_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sos_notification_attempts)").fetchall()}
        if "provider_message_id" not in att_cols:
            conn.execute("ALTER TABLE sos_notification_attempts ADD COLUMN provider_message_id TEXT DEFAULT ''")
        for code, name in CATEGORY_GROUPS.items():
            conn.execute(
                "INSERT OR IGNORE INTO expense_categories (code, name, group_type) VALUES (?, ?, ?)",
                (code, name, code),
            )
