"""Community Safety Reporting & Moderation Module backed by REST API + SQLite."""
from __future__ import annotations

from datetime import datetime

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from components.geo_widget import nominatim_picker
from components.styles import legend_html, page_header
from core.constants import (
    REPORT_CATEGORIES,
    REPORT_CATEGORY_ICONS,
    REPORT_STATUS_STYLE,
    REPORT_STATUSES,
)
from services.api_client import ApiClient, ApiError

SEVERITY_LABELS = {1: "1 - Info", 2: "2 - Moderate Concern", 3: "3 - Serious Concern"}


def render_community() -> None:
    page_header(
        "💬 Community Safety Reporting",
        "Submit location-based safety observations. All new submissions start as 'Pending review' and require moderator verification.",
    )

    client = ApiClient()
    user = st.session_state.get("user") or {}
    is_moderator = user.get("role") == "moderator"

    tab_submit, tab_feed, tab_mine, tab_mod = st.tabs([
        "📝 Submit Safety Report",
        "🗺️ Community Reports Map & Feed",
        "📋 My Submitted Reports",
        "🛡️ Moderation Console",
    ])

    # ── Submit Report ──────────────────────────────────────────────────────────
    with tab_submit:
        st.info("Personal details are never shown on public reports. Every new report begins with status **Pending review**.")
        geo = nominatim_picker("1. Search location on OpenStreetMap (or drop a pin on the map below)", "rep_sub_geo")
        if geo:
            st.session_state.rep_pin = (geo["lat"], geo["lon"])
            st.session_state.rep_loc_default = geo["name"]

        with st.expander("📍 Drop or adjust pin on interactive map", expanded=True):
            pin = st.session_state.get("rep_pin")
            center = pin or (20.5937, 78.9629)
            m = folium.Map(location=center, zoom_start=13 if pin else 5, tiles="OpenStreetMap")
            if pin:
                folium.Marker(pin, icon=folium.Icon(color="purple"), tooltip="Selected spot").add_to(m)
            click = st_folium(m, height=300, use_container_width=True, returned_objects=["last_clicked"], key="rep_pin_map")
            if click and click.get("last_clicked"):
                st.session_state.rep_pin = (click["last_clicked"]["lat"], click["last_clicked"]["lng"])
                pin = st.session_state.rep_pin
            if pin:
                st.success(f"Selected coordinates: `{pin[0]:.5f}, {pin[1]:.5f}`")
            else:
                st.warning("Search a place or click on the map to set report coordinates.")

        with st.form("submit_report_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            category = c1.selectbox("Report Category *", REPORT_CATEGORIES, format_func=lambda c: f"{REPORT_CATEGORY_ICONS[c]} {c}")
            loc_name = c2.text_input(
                "Location / Landmark *",
                value=st.session_state.get("rep_loc_default", ""),
                placeholder="e.g. Underpass near Bus Stand",
            )
            d1, d2, d3 = st.columns(3)
            obs_date = d1.date_input("Observation Date", value=datetime.now().date(), max_value=datetime.now().date())
            obs_time = d2.time_input("Observation Time", value=datetime.now().time().replace(second=0, microsecond=0))
            severity = d3.select_slider("Severity", [1, 2, 3], value=2, format_func=SEVERITY_LABELS.get)

            desc = st.text_area("Description * (min. 10 characters)", max_chars=600, placeholder="Describe what you observed without sharing personal info.")
            supporting = st.text_input("Optional Supporting Details", placeholder="e.g. Nearby landmark, lighting condition, time window")
            submitted = st.form_submit_button("Submit Safety Report", type="primary")

        if submitted:
            pin = st.session_state.get("rep_pin")
            if not pin:
                st.error("Please select coordinates via location search or map click before submitting.")
            elif not loc_name.strip():
                st.error("Please provide a location name or landmark.")
            elif len(desc.strip()) < 10:
                st.error("Description must be at least 10 characters.")
            else:
                obs_dt = datetime.combine(obs_date, obs_time)
                try:
                    created = client.post(
                        "/api/reports",
                        {
                            "location_name": loc_name.strip(),
                            "lat": pin[0],
                            "lon": pin[1],
                            "category": category,
                            "description": desc.strip(),
                            "supporting_details": supporting.strip(),
                            "severity": int(severity),
                            "observed_at": obs_dt.isoformat(timespec="seconds"),
                        },
                    )
                    st.session_state.pop("rep_pin", None)
                    st.session_state.pop("rep_loc_default", None)
                    st.success(f"Report #{created['id']} saved with status **{created['status']}**.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

    # ── Public Map & Feed ──────────────────────────────────────────────────────
    with tab_feed:
        f1, f2, f3 = st.columns(3)
        filt_status = f1.multiselect("Filter Status", REPORT_STATUSES, default=["Pending review", "Verified"])
        filt_cat = f2.multiselect("Filter Category", REPORT_CATEGORIES, placeholder="All categories")
        filt_days = f3.selectbox("Time Window", [("All time", ""), ("Last 24h", "1"), ("Last 7 days", "7"), ("Last 30 days", "30")], format_func=lambda x: x[0])

        params = {}
        if filt_status:
            params["status"] = ",".join(filt_status)
        if filt_cat:
            params["category"] = ",".join(filt_cat)
        if filt_days[1]:
            params["days"] = filt_days[1]

        try:
            reports = client.get("/api/reports", params=params)
        except ApiError as exc:
            st.error(str(exc))
            reports = []

        if not reports:
            st.info("No community safety reports match the selected filters.")
        else:
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Shown Reports", len(reports))
            k2.metric("Verified", sum(1 for r in reports if r["status"] == "Verified"))
            k3.metric("Pending Review", sum(1 for r in reports if r["status"] == "Pending review"))
            k4.metric("Rejected", sum(1 for r in reports if r["status"] == "Rejected"))

            m_col, t_col = st.columns([2, 3], gap="large")
            with m_col:
                center = [reports[0]["lat"], reports[0]["lon"]]
                rmap = folium.Map(location=center, zoom_start=12, tiles="OpenStreetMap")
                for r in reports:
                    _, color = REPORT_STATUS_STYLE.get(r["status"], ("🟡", "#E8A317"))
                    folium.CircleMarker(
                        [r["lat"], r["lon"]],
                        radius=5 + 2 * r["severity"],
                        color="#fff",
                        weight=1.5,
                        fill=True,
                        fill_color=color,
                        fill_opacity=0.9,
                        tooltip=f"#{r['id']} {r['category']} ({r['status']})",
                        popup=folium.Popup(
                            f"<b>{r['category']}</b><br>Status: <b>{r['status']}</b><br>{r['location_name']}<br>{r['description']}<br><i>Observed: {r['observed_at']}</i>",
                            max_width=260,
                        ),
                    ).add_to(rmap)
                if len(reports) > 1:
                    lats = [r["lat"] for r in reports]
                    lons = [r["lon"] for r in reports]
                    rmap.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(30, 30))
                st_folium(rmap, height=400, use_container_width=True, returned_objects=[], key=f"feed_map_{len(reports)}")
                st.markdown(legend_html([(s, c) for s, (_, c) in REPORT_STATUS_STYLE.items()]), unsafe_allow_html=True)

            with t_col:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "ID": r["id"],
                            "Status": f"{REPORT_STATUS_STYLE[r['status']][0]} {r['status']}",
                            "Category": r["category"],
                            "Location": r["location_name"],
                            "Severity": r["severity"],
                            "Observed": r["observed_at"],
                            "Description": r["description"],
                        }
                        for r in reports
                    ]),
                    hide_index=True,
                    use_container_width=True,
                    height=400,
                )

    # ── My Reports ─────────────────────────────────────────────────────────────
    with tab_mine:
        try:
            mine = client.get("/api/reports/mine")
        except ApiError as exc:
            st.error(str(exc))
            mine = []
        if not mine:
            st.info("You have not submitted any safety reports yet.")
        else:
            st.dataframe(
                pd.DataFrame([
                    {
                        "ID": r["id"],
                        "Location": r["location_name"],
                        "Category": r["category"],
                        "Status": r["status"],
                        "Observed": r["observed_at"],
                        "Moderation Note": r["moderation_note"] or "—",
                    }
                    for r in mine
                ]),
                hide_index=True,
                use_container_width=True,
            )

    # ── Moderation Console ─────────────────────────────────────────────────────
    with tab_mod:
        if not is_moderator:
            st.warning(
                "Moderation requires a **Moderator** account so users cannot self-verify their own submissions. "
                "You can elevate an account in **Notifications & Profile** using the configured Moderator Access Key (`SHE_ROUTE_MODERATOR_KEY`)."
            )
            return

        st.success("Moderator access active. Review reports below and update their status.")
        try:
            all_reports = client.get("/api/reports")
        except ApiError as exc:
            st.error(str(exc))
            return

        if not all_reports:
            st.info("No reports in the database yet.")
            return

        rep_ids = [r["id"] for r in all_reports]
        rep_map = {r["id"]: f"#{r['id']} [{r['status']}] {r['category']} — {r['location_name']}" for r in all_reports}
        sel_rid = st.selectbox("Select Report to Moderate", rep_ids, format_func=rep_map.get)
        rep = next(r for r in all_reports if r["id"] == sel_rid)

        with st.container(border=True):
            st.markdown(f"**Report #{rep['id']}** · Current Status: `{rep['status']}` · Severity: `{rep['severity']}/3`")
            st.markdown(f"**Location:** {rep['location_name']} (`{rep['lat']:.5f}, {rep['lon']:.5f}`)")
            st.markdown(f"**Description:** {rep['description']}")
            if rep["supporting_details"]:
                st.caption(f"Supporting details: {rep['supporting_details']}")

        with st.form(f"mod_form_{sel_rid}"):
            new_status = st.selectbox(
                "New Status",
                REPORT_STATUSES,
                index=REPORT_STATUSES.index(rep["status"]) if rep["status"] in REPORT_STATUSES else 0,
            )
            mod_note = st.text_input("Moderation Note (sent to reporter in notification)", value=rep["moderation_note"])
            if st.form_submit_button("Update Report Status", type="primary"):
                try:
                    updated = client.patch(
                        f"/api/reports/{sel_rid}/status",
                        {"status": new_status, "moderation_note": mod_note},
                    )
                    st.success(f"Report #{updated['id']} updated to **{updated['status']}**.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
