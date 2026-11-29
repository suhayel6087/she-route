"""
SHE-Route: Safety-Aware Tourism and Navigation Platform for Women.
Run with:  streamlit run app.py
"""
from __future__ import annotations

import sys
from pathlib import Path

_app_dir = Path(__file__).resolve().parent
if str(_app_dir) not in sys.path:
    sys.path.insert(0, str(_app_dir))
for _candidate in [_app_dir / ".venv" / "Lib" / "site-packages", _app_dir / ".venv-1" / "Lib" / "site-packages", _app_dir.parent / ".venv" / "Lib" / "site-packages"]:
    if _candidate.exists() and str(_candidate) not in sys.path:
        sys.path.append(str(_candidate))

import streamlit as st

st.set_page_config(page_title="SHE-Route", page_icon="🛡️", layout="wide", initial_sidebar_state="expanded")

from components import budget_planner, community, dashboard, itinerary, map_view, profile, simulator, trips
from components.login import render_login
from components.styles import inject_css, render_guardian_share_public_view
from core.constants import EMERGENCY_CONTACTS
from services.api_client import ApiClient, ApiError, ensure_backend_running

PAGES = {
    "🏠 Dashboard": dashboard.render_dashboard,
    "🧳 Trip Planner": trips.render_trips,
    "💰 Budget Planner": budget_planner.render_budget_planner,
    "📅 Itinerary Planner": itinerary.render_itinerary,
    "🗺️ Map & Safety Intelligence": map_view.render_navigator,
    "🔮 What-If Simulator": simulator.render_simulator,
    "💬 Community Reports": community.render_community,
    "🔔 Notifications & Profile": profile.render_profile,
}


def init_state() -> None:
    ensure_backend_running()
    st.session_state.setdefault("authenticated", False)
    st.session_state.setdefault("auth_token", "")
    st.session_state.setdefault("user", None)
    st.session_state.setdefault("nav_page", "🏠 Dashboard")

    if st.session_state.get("authenticated") and st.session_state.get("auth_token") and not st.session_state.get("user"):
        try:
            st.session_state.user = ApiClient().get("/api/auth/me")
        except ApiError:
            st.session_state.authenticated = False
            st.session_state.auth_token = ""
            st.session_state.user = None


def sidebar() -> str:
    with st.sidebar:
        user = st.session_state.get("user") or {}
        prof = user.get("profile") or {}
        st.markdown("## 🛡️ SHE-Route")
        st.markdown(f"👤 **{user.get('full_name', 'Traveler')}**")
        st.caption(f"{prof.get('travel_style', 'Traveler')} · {prof.get('preferred_currency', 'INR')} · Role: {user.get('role', 'traveler')}")

        unread_cnt = 0
        try:
            notif_data = ApiClient().get("/api/notifications", params={"unread_only": "true"})
            unread_cnt = int(notif_data.get("unread_count", 0))
        except ApiError:
            pass
        if unread_cnt > 0:
            st.info(f"🔔 {unread_cnt} unread notification(s)")

        st.divider()
        page_keys = list(PAGES.keys())
        cur_page = st.session_state.get("nav_page", page_keys[0])
        if cur_page not in page_keys:
            cur_page = page_keys[0]
        selected = st.radio(
            "Navigation",
            page_keys,
            index=page_keys.index(cur_page),
            label_visibility="collapsed",
        )
        st.session_state.nav_page = selected
        st.divider()

        with st.expander("🆘 Emergency SOS & Helplines", expanded=False):
            sos = prof.get("emergency_contact")
            if sos:
                st.markdown(f"**Personal SOS:** `{sos}`")
            else:
                st.caption("Set your personal SOS contact in Notifications & Profile.")
            for label, number in EMERGENCY_CONTACTS:
                st.markdown(f"**{label}:** [{number}](tel:{number})")

        if st.button("🚪 Sign Out", use_container_width=True):
            try:
                ApiClient().post("/api/auth/logout", {})
            except ApiError:
                pass
            st.session_state.authenticated = False
            st.session_state.auth_token = ""
            st.session_state.user = None
            st.session_state.nav_page = "🏠 Dashboard"
            st.rerun()
    return selected


def main() -> None:
    inject_css()
    init_state()
    share_token = st.query_params.get("guardian_share")
    if share_token:
        render_guardian_share_public_view(ApiClient(), str(share_token))
        return
    if not st.session_state.get("authenticated", False) or not st.session_state.get("auth_token"):
        render_login()
        return
    page = sidebar()
    PAGES[page]()


main()
