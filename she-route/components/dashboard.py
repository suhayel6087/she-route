"""Data-driven User Dashboard populated strictly from SQLite via REST API."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components.geo_widget import nominatim_picker
from components.styles import page_header
from core.constants import CATEGORY_GROUPS, currency_symbol
from services.api_client import ApiClient, ApiError


def _go(page_name: str, **state_updates) -> None:
    for k, v in state_updates.items():
        st.session_state[k] = v
    st.session_state.nav_page = page_name
    st.rerun()


def render_dashboard() -> None:
    user = st.session_state.get("user") or {}
    profile = user.get("profile") or {}
    currency = profile.get("preferred_currency", "INR")
    sym = currency_symbol(currency)

    page_header(
        f"🏠 Welcome back, {user.get('full_name', 'Traveler')}",
        f"Travel style: {profile.get('travel_style', 'Solo Explorer')} · Preferred currency: {currency} · Live database overview",
    )

    try:
        with st.spinner("Loading your dashboard..."):
            dash = ApiClient().get("/api/dashboard")
    except ApiError as exc:
        st.error(f"Could not load dashboard: {exc}")
        return

    travel = dash["travel_overview"]
    fin = dash["financial_overview"]
    safety = dash["safety_overview"]

    # ── A. Welcome & Quick Destination Search + Create Trip ────────────────────
    with st.container(border=True):
        w1, w2 = st.columns([3, 1], vertical_alignment="bottom")
        with w1:
            st.markdown("##### 🔍 Quick Destination Search (OpenStreetMap)")
            picked = nominatim_picker("Search a destination to explore or save", "dash_geo", allow_save=True)
            if picked:
                st.caption(f"Coordinates: `{picked['lat']:.5f}, {picked['lon']:.5f}` · {picked.get('country', '')}")
                if st.button("🗺️ Inspect Safety & Routes Here", key="dash_inspect_geo"):
                    st.session_state.map_preselect_dst = picked
                    _go("🗺️ Map & Safety Intelligence")
        with w2:
            st.markdown(f"**Account:** `{user.get('email', '')}`")
            st.markdown(f"**SOS:** `{profile.get('emergency_contact') or 'Not set'}`")
            if st.button("➕ Create New Trip", type="primary", use_container_width=True):
                _go("🧳 Trip Planner")

    # ── B. Travel Overview ─────────────────────────────────────────────────────
    st.markdown("#### 🧭 Travel Overview")
    t1, t2, t3, t4 = st.columns(4)
    t1.metric("Total Trips", travel["total_trips"])
    t2.metric("Upcoming & Ongoing", travel["upcoming_trips"])
    t3.metric("Completed Trips", travel["completed_trips"])
    t4.metric("Saved Itineraries", travel["saved_itineraries"])

    # ── C. Financial Overview ──────────────────────────────────────────────────
    st.markdown("#### 💰 Financial Overview")
    f1, f2, f3, f4 = st.columns(4)
    f1.metric("Total Planned Budget", f"{sym}{fin['total_planned_budget']:,.2f}")
    f2.metric("Actual Expenses", f"{sym}{fin['actual_expenses']:,.2f}")
    rem = fin["remaining_budget"]
    f3.metric(
        "Remaining Budget",
        f"{sym}{rem:,.2f}",
        delta=None if fin["total_planned_budget"] == 0 else (f"{sym}{rem:,.2f}" if rem >= 0 else f"-{sym}{abs(rem):,.2f}"),
        delta_color="normal" if rem >= 0 else "inverse",
    )
    f4.metric("Budget Utilization", f"{fin['budget_utilization_pct']:.1f}%")

    # ── F. Quick Actions ───────────────────────────────────────────────────────
    st.markdown("#### ⚡ Quick Actions")
    qa1, qa2, qa3, qa4, qa5 = st.columns(5)
    if qa1.button("🧳 Plan a Trip", use_container_width=True):
        _go("🧳 Trip Planner")
    if qa2.button("💰 Calculate Budget", use_container_width=True):
        _go("💰 Budget Planner")
    if qa3.button("🗺️ View Map & Safety", use_container_width=True):
        _go("🗺️ Map & Safety Intelligence")
    if qa4.button("💬 Submit Safety Report", use_container_width=True):
        _go("💬 Community Reports")
    if qa5.button("🔮 What-If Simulator", use_container_width=True):
        _go("🔮 What-If Simulator")

    st.divider()

    # ── D. Travel Planning ─────────────────────────────────────────────────────
    col_l, col_r = st.columns(2, gap="large")
    with col_l:
        st.markdown("#### 📅 Upcoming Trips")
        upcoming = dash["upcoming_trips"]
        if not upcoming:
            st.info("No upcoming trips yet. Click **Plan a Trip** to create your first trip.")
        else:
            for tr in upcoming:
                with st.container(border=True):
                    c_info, c_btn, c_sim = st.columns([3, 1, 1])
                    c_info.markdown(f"**{tr['title']}** · `{tr['status'].title()}`")
                    c_info.caption(
                        f"{tr['origin_name']} → {tr['destination_name']} | "
                        f"{tr['departure_date']} to {tr['return_date']} ({tr['num_days']} d)"
                    )
                    if c_btn.button("Open", key=f"dash_open_trip_{tr['id']}", use_container_width=True):
                        _go("🧳 Trip Planner", selected_trip_id=tr["id"])
                    if c_sim.button("🔮 Simulate", key=f"dash_sim_trip_{tr['id']}", use_container_width=True):
                        _go("🔮 What-If Simulator", sim_trip_id=tr["id"])

        st.markdown("#### 🗓️ Recent Itineraries")
        itins = dash["recent_itineraries"]
        if not itins:
            st.info("No itineraries saved yet. Create a trip to start building day-wise activities.")
        else:
            for it in itins:
                with st.container(border=True):
                    i1, i2 = st.columns([3, 1])
                    i1.markdown(f"**{it['title']}**")
                    i1.caption(f"{it['destination_name']} · {it['activity_count']} activities · Est. {sym}{float(it['estimated_cost']):,.2f}")
                    if i2.button("Plan Days", key=f"dash_open_itin_{it['trip_id']}", use_container_width=True):
                        _go("📅 Itinerary Planner", itinerary_trip_id=it["trip_id"])

    with col_r:
        st.markdown("#### ⭐ Saved Destinations")
        saved = dash["saved_destinations"]
        if not saved:
            st.info("No saved destinations yet. Use the Quick Destination Search above to bookmark places.")
        else:
            for loc in saved:
                with st.container(border=True):
                    s1, s2 = st.columns([4, 1])
                    s1.markdown(f"**{loc['name']}**")
                    s1.caption(loc.get("address") or f"{loc['lat']:.4f}, {loc['lon']:.4f}")
                    if s2.button("Remove", key=f"dash_del_loc_{loc['id']}", use_container_width=True):
                        try:
                            ApiClient().delete(f"/api/saved-locations/{loc['id']}")
                            st.rerun()
                        except ApiError as exc:
                            st.error(str(exc))

        st.markdown("#### 🧾 Recently Added Expenses")
        exps = dash["recent_expenses"]
        if not exps:
            st.info("No actual expenses recorded yet. Log expenses in the Budget Planner as you travel.")
        else:
            exp_df = pd.DataFrame([
                {
                    "Date": e["expense_date"],
                    "Expense": e["expense_name"],
                    "Category": CATEGORY_GROUPS.get(e["category_group"], e["category_group"]),
                    "Amount": f"{currency_symbol(e.get('preferred_currency'))}{float(e['amount']):,.2f}",
                    "Budget": e["budget_name"],
                }
                for e in exps
            ])
            st.dataframe(exp_df, hide_index=True, use_container_width=True)

    st.divider()

    # ── E. Safety Overview ─────────────────────────────────────────────────────
    st.markdown("#### 🛡️ Safety Overview")
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Verified Community Reports", safety["verified_reports_count"])
    s2.metric("Pending Review Reports", safety["pending_reports_count"])
    s3.metric("Your Submitted Reports", safety["my_reports_count"])
    s4.metric("Unread Alerts", safety["unread_notifications"])

    sa1, sa2 = st.columns(2, gap="large")
    with sa1:
        st.markdown("**🔔 Active Travel & Budget Alerts**")
        alerts = safety["active_alerts"]
        if not alerts:
            st.success("No unread alerts right now.")
        else:
            for al in alerts:
                fn = st.error if al["severity"] == "critical" else (st.warning if al["severity"] == "warning" else st.info)
                fn(f"**{al['title']}** — {al['message']}")

    with sa2:
        st.markdown("**🟢 Recent Verified Community Reports**")
        v_reps = safety["verified_reports"]
        if not v_reps:
            st.info("No verified community reports in the database yet. Open Map & Safety Intelligence to check live OpenStreetMap police, hospitals, and facilities.")
        else:
            for r in v_reps:
                with st.container(border=True):
                    st.markdown(f"**{r['category']}** · {r['location_name']} (`Verified`)")
                    st.caption(f"{r['description']} · Observed: {r['observed_at']}")

    st.divider()
    st.markdown("#### 🛡️ Journey Guardian & Live Check-Ins")
    try:
        guardian_data = ApiClient().get("/api/guardian/sessions", params={"active_only": "true"})
        active_g = guardian_data.get("active_session")
    except ApiError:
        active_g = None

    with st.container(border=True):
        if active_g:
            prog = active_g.get("progress") or {}
            st.markdown(f"**Active Session:** `{active_g['session_label']}` · Status: `{active_g['status'].upper()}`")
            st.caption(
                f"Next Check-In Due: `{str(active_g.get('next_checkin_due_at') or '')[:19]} UTC` · "
                f"Check-ins: {len(active_g.get('checkins', []))} · Escalations: {len(active_g.get('escalations', []))}"
            )
            if prog.get("is_checkin_overdue"):
                st.error(f"🚨 Check-in overdue by {prog.get('overdue_minutes', 0)} min! Check in safe now.")
            gc1, gc2 = st.columns(2)
            if gc1.button("✅ Check In Safe Now", key="dash_guardian_checkin", type="primary", use_container_width=True):
                try:
                    ApiClient().post(f"/api/guardian/sessions/{active_g['id']}/checkin", {"status": "checked_in_safe"})
                    st.success("Checked in safe.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
            if gc2.button("🗺️ Open Guardian Controls", key="dash_guardian_map", use_container_width=True):
                _go("🗺️ Map & Safety Intelligence", selected_trip_id=active_g.get("trip_id"))
        else:
            gd1, gd2 = st.columns([3, 1], vertical_alignment="center")
            gd1.markdown("No active Journey Guardian session right now. Start timed check-ins and trusted sharing from the Map when travelling.")
            if gd2.button("🛡️ Open Guardian", key="dash_open_guardian", use_container_width=True):
                _go("🗺️ Map & Safety Intelligence")

