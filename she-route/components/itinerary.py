"""Day-wise Itinerary Planner backed by REST API + SQLite."""
from __future__ import annotations

from datetime import time

import streamlit as st

from components.geo_widget import nominatim_picker
from components.styles import page_header, render_safe_arrival_panel, render_transport_verification_widget
from core.constants import ITINERARY_ACTIVITY_TYPES, currency_symbol
from services.api_client import ApiClient, ApiError


def _parse_hhmm(val: str, default: time = time(9, 0)) -> time:
    try:
        parts = val.strip().split(":")
        return time(int(parts[0]) % 24, int(parts[1]) % 60)
    except Exception:
        return default


def render_itinerary() -> None:
    page_header(
        "📅 Day-Wise Itinerary Planner",
        "Organize Day 1, Day 2, Day 3 and beyond — schedule attractions, timings, accommodation, transport, and expenses.",
    )

    client = ApiClient()
    try:
        trips = client.get("/api/trips")
    except ApiError as exc:
        st.error(f"Could not load trips: {exc}")
        return

    if not trips:
        st.info("Create a trip in the **Trip Planner** first to build its day-wise itinerary.")
        return

    trip_ids = [t["id"] for t in trips]
    trip_labels = {t["id"]: f"{t['title']} ({t['destination_name']} · {t['departure_date']} to {t['return_date']})" for t in trips}
    cur_trip_id = st.session_state.get("itinerary_trip_id")
    idx = trip_ids.index(cur_trip_id) if cur_trip_id in trip_ids else 0

    selected_trip_id = st.selectbox("Select Trip", trip_ids, index=idx, format_func=trip_labels.get)
    st.session_state.itinerary_trip_id = selected_trip_id

    try:
        itin = client.get(f"/api/trips/{selected_trip_id}/itinerary")
    except ApiError as exc:
        st.error(f"Could not load itinerary: {exc}")
        return

    try:
        arr_bundle = client.get(f"/api/trips/{selected_trip_id}/arrival-status")
    except ApiError:
        arr_bundle = {"transport_verifications": [], "arrival_confirmations": []}
    verif_by_act = {v["activity_id"]: v for v in arr_bundle.get("transport_verifications", [])}
    arr_by_act = {a["activity_id"]: a for a in arr_bundle.get("arrival_confirmations", [])}

    sym = currency_symbol(itin.get("preferred_currency", "INR"))

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Destination", itin["destination_name"])
    m2.metric("Trip Days", itin["num_days"])
    m3.metric("Planned Activities", len(itin["activities"]))
    m4.metric("Total Itinerary Est.", f"{sym}{itin['total_estimated_cost']:,.2f}")

    act_bar1, act_bar2, act_bar3 = st.columns(3)
    if act_bar1.button("🤖 Auto-Generate Complete Itinerary", use_container_width=True, key="itin_btn_autoplan"):
        try:
            with st.spinner("Generating full day-wise itinerary from OpenStreetMap POIs & routes..."):
                client.post("/api/trips/auto-plan", {"trip_id": selected_trip_id, "auto_optimize": True}, timeout=35)
            st.success("Generated full automatic itinerary, transport, hotel, dining, and budget!")
            st.rerun()
        except ApiError as exc:
            st.error(str(exc))
    if act_bar2.button("🔮 What-If Simulator for This Itinerary", use_container_width=True, key="itin_btn_sim"):
        st.session_state.sim_trip_id = selected_trip_id
        st.session_state.nav_page = "🔮 What-If Simulator"
        st.rerun()
    if act_bar3.button("🗺️ View Activities on Safety Map", use_container_width=True, key="itin_btn_map"):
        st.session_state.map_selected_trip_id = selected_trip_id
        st.session_state.nav_page = "🗺️ Map & Safety Intelligence"
        st.rerun()

    with st.expander("📝 Itinerary Title & Notes", expanded=False):
        with st.form(f"itin_meta_{itin['id']}"):
            i_title = st.text_input("Itinerary Title", value=itin["title"])
            i_notes = st.text_area("General Notes", value=itin["notes"])
            if st.form_submit_button("Save Itinerary Details"):
                try:
                    client.put(f"/api/itineraries/{itin['id']}", {"title": i_title, "notes": i_notes})
                    st.success("Itinerary metadata saved.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

    # ── Add Activity Form ──────────────────────────────────────────────────────
    with st.expander("➕ Add Activity / Stop / Accommodation / Transport", expanded=True):
        geo = nominatim_picker("Optional: Search place on OpenStreetMap to autofill coordinates", "itin_add_geo")
        with st.form(f"add_act_{itin['id']}", clear_on_submit=True):
            c1, c2, c3, c4 = st.columns(4)
            day_choices = list(range(1, max(itin["num_days"], 1) + 2))
            day_num = c1.selectbox("Day", day_choices, format_func=lambda d: f"Day {d}")
            act_type = c2.selectbox("Entry Type", ITINERARY_ACTIVITY_TYPES, format_func=str.title)
            title = c3.text_input("Activity / Place Title *", value=geo["name"] if geo else "", placeholder="e.g. Visit City Palace")
            loc_name = c4.text_input("Location / Address", value=geo["display_name"] if geo else "", placeholder="e.g. Old City, Jaipur")

            t1, t2, t3, t4 = st.columns(4)
            st_time = t1.time_input("Start Time", value=time(9, 30), step=900)
            en_time = t2.time_input("End Time", value=time(11, 30), step=900)
            trans_mode = t3.text_input("Transport Details", placeholder="e.g. App Cab / Metro")
            accom_name = t4.text_input("Accommodation (if applicable)", placeholder="e.g. Hotel Pearl Palace")

            b1, b2 = st.columns([1, 3])
            est_cost = b1.number_input(f"Estimated Expense ({sym})", min_value=0.0, value=0.0, step=50.0)
            notes = b2.text_input("Notes", placeholder="Opening hours, dress code, safety reminders...")

            add_btn = st.form_submit_button("Add to Itinerary", type="primary")

        if add_btn:
            if not title.strip():
                st.error("Activity title is required.")
            else:
                try:
                    client.post(
                        f"/api/itineraries/{itin['id']}/activities",
                        {
                            "day_number": int(day_num),
                            "activity_type": act_type,
                            "title": title.strip(),
                            "location_name": loc_name.strip(),
                            "lat": geo["lat"] if geo else None,
                            "lon": geo["lon"] if geo else None,
                            "start_time": st_time.strftime("%H:%M"),
                            "end_time": en_time.strftime("%H:%M"),
                            "transport_mode": trans_mode.strip(),
                            "accommodation_name": accom_name.strip(),
                            "estimated_cost": float(est_cost),
                            "notes": notes.strip(),
                        },
                    )
                    st.success(f"Added '{title.strip()}' to Day {day_num}.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

    # ── Day-by-Day Schedule View ───────────────────────────────────────────────
    st.markdown("### 🗓️ Day-by-Day Schedule")
    days_list = itin.get("days", [])
    if not days_list:
        st.info("No days scheduled yet.")
        return

    for day_obj in days_list:
        d_num = day_obj["day_number"]
        d_date = day_obj["date"]
        acts = day_obj["activities"]
        header_label = f"Day {d_num}" + (f" · {d_date}" if d_date else "") + f" — {len(acts)} item(s) · Est. {sym}{day_obj['total_estimated_cost']:,.2f}"

        with st.expander(header_label, expanded=True):
            d_hdr1, d_hdr2 = st.columns([4, 1])
            d_hdr1.caption(f"Day {d_num} daily cost estimate: **{sym}{day_obj['total_estimated_cost']:,.2f}** · {len(acts)} scheduled stop(s)")
            if d_hdr2.button(f"🔄 Regenerate Day {d_num}", key=f"regen_day_{selected_trip_id}_{d_num}", use_container_width=True):
                try:
                    with st.spinner(f"Regenerating Day {d_num} schedule..."):
                        client.post(f"/api/trips/{selected_trip_id}/plan/regenerate-day", {"day_number": d_num}, timeout=30)
                    st.success(f"Day {d_num} regenerated without changing other days!")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
            if not acts:
                st.caption("No activities planned for this day yet.")
                continue

            for idx_a, act in enumerate(acts):
                with st.container(border=True):
                    col_main, col_ctrl = st.columns([5, 2])
                    with col_main:
                        st.markdown(
                            f"**{act['start_time']} – {act['end_time']}** · `{act['activity_type'].upper()}` · **{act['title']}**"
                        )
                        meta_parts = []
                        if act["location_name"]:
                            meta_parts.append(f"📍 {act['location_name']}")
                        if act["transport_mode"]:
                            meta_parts.append(f"🚕 {act['transport_mode']}")
                        if act["accommodation_name"]:
                            meta_parts.append(f"🏨 {act['accommodation_name']}")
                        meta_parts.append(f"💰 {sym}{act['estimated_cost']:,.2f}")
                        st.caption(" · ".join(meta_parts))
                        if act["notes"]:
                            st.caption(f"📝 {act['notes']}")

                    with col_ctrl:
                        r1, r2, r3 = st.columns(3)
                        if r1.button("⬆️", key=f"up_{act['id']}", disabled=(idx_a == 0), help="Move earlier"):
                            ids = [a["id"] for a in acts]
                            ids[idx_a - 1], ids[idx_a] = ids[idx_a], ids[idx_a - 1]
                            try:
                                client.post(f"/api/itineraries/{itin['id']}/reorder", {"day_number": d_num, "ordered_ids": ids})
                                st.rerun()
                            except ApiError as exc:
                                st.error(str(exc))

                        if r2.button("⬇️", key=f"dn_{act['id']}", disabled=(idx_a == len(acts) - 1), help="Move later"):
                            ids = [a["id"] for a in acts]
                            ids[idx_a + 1], ids[idx_a] = ids[idx_a], ids[idx_a + 1]
                            try:
                                client.post(f"/api/itineraries/{itin['id']}/reorder", {"day_number": d_num, "ordered_ids": ids})
                                st.rerun()
                            except ApiError as exc:
                                st.error(str(exc))

                        if r3.button("🗑️", key=f"del_act_it_{act['id']}", help="Remove activity"):
                            try:
                                client.delete(f"/api/activities/{act['id']}")
                                st.rerun()
                            except ApiError as exc:
                                st.error(str(exc))

                    with st.expander("✏️ Edit", expanded=False):
                        with st.form(f"edit_act_{act['id']}"):
                            e1, e2, e3 = st.columns(3)
                            u_day = e1.number_input("Day", min_value=1, max_value=365, value=int(act["day_number"]))
                            u_type = e2.selectbox(
                                "Type",
                                ITINERARY_ACTIVITY_TYPES,
                                index=ITINERARY_ACTIVITY_TYPES.index(act["activity_type"]) if act["activity_type"] in ITINERARY_ACTIVITY_TYPES else 0,
                            )
                            u_title = e3.text_input("Title", value=act["title"])

                            u1, u2, u3, u4 = st.columns(4)
                            u_st = u1.time_input("Start", value=_parse_hhmm(act["start_time"], time(9, 0)), step=900)
                            u_en = u2.time_input("End", value=_parse_hhmm(act["end_time"], time(10, 0)), step=900)
                            u_loc = u3.text_input("Location", value=act["location_name"])
                            u_cost = u4.number_input(f"Est. Cost ({sym})", min_value=0.0, value=float(act["estimated_cost"]), step=50.0)

                            x1, x2, x3 = st.columns(3)
                            u_tr = x1.text_input("Transport", value=act["transport_mode"])
                            u_ac = x2.text_input("Accommodation", value=act["accommodation_name"])
                            u_notes = x3.text_input("Notes", value=act["notes"])

                            if st.form_submit_button("Save Activity"):
                                try:
                                    client.put(
                                        f"/api/activities/{act['id']}",
                                        {
                                            "day_number": int(u_day),
                                            "activity_type": u_type,
                                            "title": u_title,
                                            "start_time": u_st.strftime("%H:%M"),
                                            "end_time": u_en.strftime("%H:%M"),
                                            "location_name": u_loc,
                                            "estimated_cost": float(u_cost),
                                            "transport_mode": u_tr,
                                            "accommodation_name": u_ac,
                                            "notes": u_notes,
                                        },
                                    )
                                    st.success("Activity updated.")
                                    st.rerun()
                                except ApiError as exc:
                                    st.error(str(exc))

                    act_verif = verif_by_act.get(act["id"])
                    act_arr = arr_by_act.get(act["id"])
                    arr_tag = f" · Arrival: {act_arr['arrival_status']}" if act_arr else ""
                    ver_tag = f" · Transport: {act_verif['verification_status']}" if act_verif else ""
                    with st.expander(f"🛡️ Transport Check & Safe Arrival{ver_tag}{arr_tag}", expanded=False):
                        render_transport_verification_widget(
                            client,
                            selected_trip_id,
                            activity_id=act["id"],
                            existing_verif=act_verif,
                            defaults={
                                "transport_type": "Taxi / Cab" if act["activity_type"] != "transport" else "Train",
                                "provider_name": act.get("transport_mode", ""),
                                "dropoff_location": act.get("location_name") or act["title"],
                                "dropoff_lat": act.get("lat"),
                                "dropoff_lon": act.get("lon"),
                                "scheduled_departure": f"{act.get('activity_date', '')} {act.get('start_time', '')}".strip(),
                                "scheduled_arrival": f"{act.get('activity_date', '')} {act.get('end_time', '')}".strip(),
                            },
                            key_suffix=f"it_{act['id']}",
                        )
                        st.divider()
                        if st.button("🏁 Run Safe Arrival Check for This Stop", key=f"btn_itin_sa_{act['id']}", use_container_width=True):
                            try:
                                with st.spinner(f"Evaluating Safe Arrival for {act['title']}..."):
                                    sa_res = client.post(
                                        "/api/safety/safe-arrival",
                                        {
                                            "trip_id": selected_trip_id,
                                            "activity_id": act["id"],
                                            "target_name": act.get("location_name") or act["title"],
                                            "lat": act.get("lat"),
                                            "lon": act.get("lon"),
                                        },
                                        timeout=25,
                                    )
                                st.session_state[f"itin_sa_{act['id']}"] = sa_res
                            except ApiError as exc:
                                st.error(str(exc))
                        if st.session_state.get(f"itin_sa_{act['id']}"):
                            render_safe_arrival_panel(client, st.session_state[f"itin_sa_{act['id']}"], key_suffix=f"it_{act['id']}")

