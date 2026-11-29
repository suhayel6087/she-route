"""Trip Planner component: Create, view, edit, and delete trips connected to budgets & itineraries."""
from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from components.geo_widget import nominatim_picker
from components.styles import page_header, render_safe_arrival_panel, render_safestay_panel, render_transport_verification_widget
from core.constants import (
    ACCOMMODATION_TIERS,
    CURRENCIES,
    FOOD_PREFERENCES,
    INTEREST_CATEGORIES,
    TRANSPORT_PREFERENCES,
    TRAVEL_STYLES,
    currency_symbol,
)
from services.api_client import ApiClient, ApiError


def render_trips() -> None:
    page_header(
        "🧳 Trip Planner",
        "Plan, save, edit, and manage your trips. Every trip connects directly to its own Budget and Day-wise Itinerary.",
    )

    user = st.session_state.get("user") or {}
    default_currency = (user.get("profile") or {}).get("preferred_currency", "INR")
    default_style = (user.get("profile") or {}).get("travel_style", "Solo Explorer")

    client = ApiClient()

    # ── Create New Trip ────────────────────────────────────────────────────────
    with st.expander("➕ Create a New Trip", expanded=st.session_state.get("expand_new_trip", False)):
        st.caption("Optionally search OpenStreetMap to attach exact coordinates for routing & safety checks.")
        g1, g2 = st.columns(2)
        with g1:
            origin_geo = nominatim_picker("Search Starting Location (Optional)", "trip_new_orig")
        with g2:
            dest_geo = nominatim_picker("Search Destination (Optional)", "trip_new_dest", allow_save=True)

        with st.form("create_trip_form", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            title = c1.text_input("Trip Title *", placeholder="e.g. Jaipur Heritage Solo Trip")
            origin_name = c2.text_input(
                "Starting Location *",
                value=origin_geo["name"] if origin_geo else "",
                placeholder="e.g. New Delhi",
            )
            dest_name = c3.text_input(
                "Destination *",
                value=dest_geo["name"] if dest_geo else "",
                placeholder="e.g. Jaipur",
            )

            d1, d2, d3, d4 = st.columns(4)
            dep_date = d1.date_input("Departure Date *", value=date.today() + timedelta(days=7))
            ret_date = d2.date_input("Return Date *", value=date.today() + timedelta(days=9))
            travellers = d3.number_input("Travellers", min_value=1, max_value=50, value=1, step=1)
            budget = d4.number_input("Available Budget", min_value=0.0, value=0.0, step=500.0)

            e1, e2, e3 = st.columns(3)
            currency = e1.selectbox(
                "Preferred Currency",
                CURRENCIES,
                index=CURRENCIES.index(default_currency) if default_currency in CURRENCIES else 0,
            )
            prefs = e2.selectbox(
                "Travel Preferences",
                TRAVEL_STYLES,
                index=TRAVEL_STYLES.index(default_style) if default_style in TRAVEL_STYLES else 0,
            )
            notes = e3.text_input("Trip Notes (optional)", placeholder="Safety preferences, priorities...")

            submitted = st.form_submit_button("Save Trip", type="primary", use_container_width=True)

        if submitted:
            if ret_date < dep_date:
                st.error("Return date cannot be earlier than departure date.")
            elif not title.strip() or not origin_name.strip() or not dest_name.strip():
                st.error("Trip title, starting location, and destination are required.")
            else:
                try:
                    with st.spinner("Creating trip, linked budget, and itinerary..."):
                        created = client.post(
                            "/api/trips",
                            {
                                "title": title.strip(),
                                "origin_name": origin_name.strip(),
                                "origin_lat": origin_geo["lat"] if origin_geo else None,
                                "origin_lon": origin_geo["lon"] if origin_geo else None,
                                "destination_name": dest_name.strip(),
                                "destination_lat": dest_geo["lat"] if dest_geo else None,
                                "destination_lon": dest_geo["lon"] if dest_geo else None,
                                "departure_date": dep_date.isoformat(),
                                "return_date": ret_date.isoformat(),
                                "num_travellers": int(travellers),
                                "available_budget": float(budget),
                                "preferred_currency": currency,
                                "travel_preferences": prefs,
                                "notes": notes.strip(),
                            },
                        )
                    st.session_state.selected_trip_id = created["id"]
                    st.session_state.expand_new_trip = False
                    st.session_state.last_trip_geo_warnings = created.get("geocoding_warnings", [])
                    st.success(f"Trip '{created['title']}' created with linked Budget and Itinerary!")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

    for warn in st.session_state.pop("last_trip_geo_warnings", []):
        st.info(f"📍 {warn}")

    # ── Automatic AI Trip Planner ──────────────────────────────────────────────
    with st.expander("🤖 Automatic AI Trip Planner (Generate Transport, Stays, Dining & Itinerary from Budget)", expanded=False):
        st.caption(
            "Enter your starting point, destination, dates (or duration), budget, and flexible preferences. "
            "SHE-Route discovers real OSM places, compares transport & accommodation options, optimises within budget, and attaches live safety intelligence."
        )
        ag1, ag2 = st.columns(2)
        with ag1:
            auto_orig_geo = nominatim_picker("Optional: Search Origin via OpenStreetMap", "auto_orig_pick")
        with ag2:
            auto_dst_geo = nominatim_picker("Optional: Search Destination via OpenStreetMap", "auto_dst_pick")

        with st.form("auto_trip_planner_form"):
            r1a, r1b, r1c = st.columns(3)
            a_title = r1a.text_input("Trip Name *", placeholder="e.g. Jaipur 3-Day Smart Plan")
            a_orig = r1b.text_input("Starting Location *", value=auto_orig_geo["name"] if auto_orig_geo else "", placeholder="e.g. New Delhi")
            a_dest = r1c.text_input("Destination *", value=auto_dst_geo["name"] if auto_dst_geo else "", placeholder="e.g. Jaipur")

            r2a, r2b, r2c, r2d = st.columns(4)
            a_dep = r2a.date_input("Departure Date *", value=date.today() + timedelta(days=7), key="auto_dep_date")
            a_date_mode = r2b.radio("Specify End By", ["Return Date", "Trip Duration (Days)"], horizontal=True, key="auto_date_mode")
            a_ret = r2c.date_input("Return Date", value=date.today() + timedelta(days=9), key="auto_ret_date")
            a_dur = r2c.number_input("Duration (Days)", min_value=1, max_value=30, value=3, key="auto_dur_days") if a_date_mode == "Trip Duration (Days)" else (a_ret - a_dep).days + 1
            a_budget = r2d.number_input("Total Budget *", min_value=500.0, value=18000.0, step=500.0)

            r3a, r3b, r3c, r3d = st.columns(4)
            a_trav = r3a.number_input("Travellers", min_value=1, max_value=20, value=1, step=1)
            a_cur = r3b.selectbox("Currency", CURRENCIES, index=CURRENCIES.index(default_currency) if default_currency in CURRENCIES else 0, key="auto_cur")
            a_tr_pref = r3c.selectbox("Transport Priority", TRANSPORT_PREFERENCES)
            a_ac_tier = r3d.selectbox("Accommodation Preference", ACCOMMODATION_TIERS)

            r4a, r4b, r4c = st.columns([2, 3, 1])
            a_food = r4a.selectbox("Food / Dietary Preference", FOOD_PREFERENCES)
            a_interests = r4b.multiselect("Interests & Preferred Activities", INTEREST_CATEGORIES, default=["Heritage & Museums", "Nature & Parks"])
            a_opt = r4c.checkbox("Auto-optimise to fit budget", value=True)

            auto_submit = st.form_submit_button("✨ Generate Complete Automatic Trip Plan", type="primary", use_container_width=True)

        if auto_submit:
            eff_ret = a_ret.isoformat() if a_date_mode == "Return Date" else (a_dep + timedelta(days=max(1, int(a_dur)) - 1)).isoformat()
            if not a_orig.strip() or not a_dest.strip():
                st.error("Starting location and destination are required.")
            elif date.fromisoformat(eff_ret) < a_dep:
                st.error("Return date cannot be earlier than departure date.")
            else:
                try:
                    with st.spinner("Discovering transport, stays, restaurants, attractions, routes, weather & safety..."):
                        bundle = client.post(
                            "/api/trips/auto-plan",
                            {
                                "title": a_title.strip() or f"{a_dest.strip()} Smart Trip",
                                "origin_name": a_orig.strip(),
                                "origin_lat": auto_orig_geo["lat"] if auto_orig_geo else None,
                                "origin_lon": auto_orig_geo["lon"] if auto_orig_geo else None,
                                "destination_name": a_dest.strip(),
                                "destination_lat": auto_dst_geo["lat"] if auto_dst_geo else None,
                                "destination_lon": auto_dst_geo["lon"] if auto_dst_geo else None,
                                "departure_date": a_dep.isoformat(),
                                "return_date": eff_ret,
                                "num_travellers": int(a_trav),
                                "available_budget": float(a_budget),
                                "preferred_currency": a_cur,
                                "travel_style": default_style,
                                "transport_preference": a_tr_pref,
                                "accommodation_tier": a_ac_tier,
                                "food_preference": a_food,
                                "interests": a_interests,
                                "auto_optimize": bool(a_opt),
                            },
                            timeout=40,
                        )
                    st.session_state.selected_trip_id = bundle["trip"]["id"]
                    st.success(f"Generated complete automatic plan for '{bundle['trip']['title']}'!")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

    # ── Load Saved Trips ───────────────────────────────────────────────────────
    try:
        trips = client.get("/api/trips")
    except ApiError as exc:
        st.error(f"Could not load trips: {exc}")
        return

    if not trips:
        st.info("You have no saved trips yet. Use **Create a New Trip** above to get started.")
        return

    upcoming = [t for t in trips if t["status"] in ("upcoming", "ongoing")]
    completed = [t for t in trips if t["status"] == "completed"]

    tab_up, tab_comp = st.tabs([
        f"🛫 Upcoming & Ongoing ({len(upcoming)})",
        f"✅ Completed ({len(completed)})",
    ])

    def _render_trip_cards(trip_list: list[dict], empty_msg: str) -> None:
        if not trip_list:
            st.info(empty_msg)
            return
        for tr in trip_list:
            sym = currency_symbol(tr["preferred_currency"])
            with st.container(border=True):
                c1, c2, c3 = st.columns([4, 2, 2])
                c1.markdown(f"#### {tr['title']} &nbsp; `{tr['status'].upper()}`")
                c1.caption(
                    f"📍 {tr['origin_name']} → {tr['destination_name']} · "
                    f"📅 {tr['departure_date']} to {tr['return_date']} ({tr['num_days']} day(s), {tr['num_travellers']} traveller(s))"
                )
                c2.metric("Budget", f"{sym}{tr['available_budget']:,.2f}")
                c2.caption(f"Itinerary activities: {tr.get('activity_count', 0)}")
                if c3.button("📂 Open Details", key=f"open_trip_{tr['id']}", use_container_width=True):
                    st.session_state.selected_trip_id = tr["id"]
                    st.rerun()
                if tr.get("budget_id") and c3.button("💰 Open Budget", key=f"trip_to_b_{tr['id']}", use_container_width=True):
                    st.session_state.selected_budget_id = tr["budget_id"]
                    st.session_state.nav_page = "💰 Budget Planner"
                    st.rerun()
                if c3.button("📅 Open Itinerary", key=f"trip_to_i_{tr['id']}", use_container_width=True):
                    st.session_state.itinerary_trip_id = tr["id"]
                    st.session_state.nav_page = "📅 Itinerary Planner"
                    st.rerun()

    with tab_up:
        _render_trip_cards(upcoming, "No upcoming trips scheduled.")
    with tab_comp:
        _render_trip_cards(completed, "No completed trips yet.")

    # ── Selected Trip Detail & Edit/Delete ─────────────────────────────────────
    sel_id = st.session_state.get("selected_trip_id") or trips[0]["id"]
    if sel_id not in {t["id"] for t in trips}:
        sel_id = trips[0]["id"]

    try:
        detail = client.get(f"/api/trips/{sel_id}")
    except ApiError as exc:
        st.error(str(exc))
        return

    st.divider()
    sym = currency_symbol(detail["preferred_currency"])
    st.markdown(f"### 📋 Trip Details: {detail['title']}")

    budgets = detail.get("budgets") or []
    itin = detail.get("itinerary")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Status", detail["status"].title())
    m2.metric("Duration / Travellers", f"{detail['num_days']} d / {detail['num_travellers']} pax")
    if budgets:
        b_sum = budgets[0]["summary"]
        m3.metric("Planned Cost", f"{sym}{b_sum['total_estimated_trip_cost']:,.2f}")
        m4.metric("Actual Spent", f"{sym}{b_sum['total_actual_expenses']:,.2f}")
    else:
        m3.metric("Available Budget", f"{sym}{detail['available_budget']:,.2f}")
        m4.metric("Itinerary Activities", len(itin["activities"]) if itin else 0)

    b_col1, b_col2, b_col3, b_col4 = st.columns(4)
    if budgets and b_col1.button("💰 Manage Budget", use_container_width=True):
        st.session_state.selected_budget_id = budgets[0]["id"]
        st.session_state.nav_page = "💰 Budget Planner"
        st.rerun()
    if b_col2.button("📅 Edit Itinerary", use_container_width=True):
        st.session_state.itinerary_trip_id = detail["id"]
        st.session_state.nav_page = "📅 Itinerary Planner"
        st.rerun()
    if b_col3.button("🔮 Run What-If", use_container_width=True):
        st.session_state.sim_trip_id = detail["id"]
        st.session_state.nav_page = "🔮 What-If Simulator"
        st.rerun()
    if b_col4.button("🗺️ View Route & Safety", use_container_width=True):
        st.session_state.map_selected_trip_id = detail["id"]
        if detail.get("origin_lat") is not None and detail.get("origin_lon") is not None:
            st.session_state.map_preselect_src = {
                "name": detail["origin_name"],
                "lat": detail["origin_lat"],
                "lon": detail["origin_lon"],
            }
        else:
            st.session_state.pop("map_preselect_src", None)
        if detail.get("destination_lat") is not None and detail.get("destination_lon") is not None:
            st.session_state.map_preselect_dst = {
                "name": detail["destination_name"],
                "lat": detail["destination_lat"],
                "lon": detail["destination_lon"],
            }
        else:
            st.session_state.pop("map_preselect_dst", None)
        st.session_state.nav_page = "🗺️ Map & Safety Intelligence"
        st.rerun()

    # ── Automatic Plan Discovery & Recommendations View ─────────────────────────
    try:
        plan_bundle = client.get(f"/api/trips/{detail['id']}/plan")
    except ApiError:
        plan_bundle = {"has_auto_plan": False, "plan": None}

    if not plan_bundle.get("has_auto_plan"):
        if st.button("🤖 Generate Automatic Transport, Stay, Dining & Itinerary Plan for This Trip", key=f"auto_existing_{detail['id']}", type="primary"):
            try:
                with st.spinner("Generating automatic travel plan for your saved trip..."):
                    client.post("/api/trips/auto-plan", {"trip_id": detail["id"], "auto_optimize": True}, timeout=40)
                st.success("Automatic trip plan generated and synced!")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        with st.expander("🚕 Manual Transport Verification & Safe Arrival (Pre-Boarding / Check-In)", expanded=False):
            try:
                m_bundle = client.get(f"/api/trips/{detail['id']}/arrival-status")
                m_verif = next((v for v in m_bundle.get("transport_verifications", []) if v.get("activity_id") is None), None)
            except ApiError:
                m_verif = None
            render_transport_verification_widget(
                client,
                detail["id"],
                activity_id=None,
                existing_verif=m_verif,
                defaults={
                    "transport_type": "Taxi / Cab",
                    "pickup_location": detail["origin_name"],
                    "pickup_lat": detail.get("origin_lat"),
                    "pickup_lon": detail.get("origin_lon"),
                    "dropoff_location": detail["destination_name"],
                    "dropoff_lat": detail.get("destination_lat"),
                    "dropoff_lon": detail.get("destination_lon"),
                },
                key_suffix=f"mtrp_{detail['id']}",
            )
            if st.button("🏁 Check Safe Arrival for Trip Destination", key=f"btn_mtrp_sa_{detail['id']}", use_container_width=True):
                try:
                    with st.spinner("Evaluating destination Safe Arrival evidence..."):
                        st.session_state[f"trip_sa_{detail['id']}"] = client.post(
                            "/api/safety/safe-arrival",
                            {"trip_id": detail["id"], "target_name": detail["destination_name"]},
                            timeout=25,
                        )
                except ApiError as exc:
                    st.error(str(exc))
            if st.session_state.get(f"trip_sa_{detail['id']}"):
                render_safe_arrival_panel(client, st.session_state[f"trip_sa_{detail['id']}"], key_suffix=f"mtrp_{detail['id']}")
    else:
        plan = plan_bundle["plan"]
        bd = plan.get("budget_breakdown") or {}
        t_tr, t_hot, t_din, t_bud, t_saf, t_wx = st.tabs([
            f"🚆 Transport ({len((plan.get('transport') or {}).get('options', []))})",
            f"🏨 Stays ({len((plan.get('accommodation') or {}).get('options', []))})",
            f"🍽️ Dining & Sights ({len((plan.get('dining') or {}).get('restaurants', []))})",
            "💰 Budget Allocation & Optimisation",
            "🛡️ Women's Safety Intelligence",
            "🌦️ Weather & Schedule Impact",
        ])

        with t_tr:
            sel_tr = (plan.get("transport") or {}).get("selected") or {}
            if sel_tr:
                st.success(f"**Selected Outbound/Return Mode:** {sel_tr.get('mode')} · {sel_tr.get('provider')} (~{sym}{sel_tr.get('estimated_fare', 0):,.2f} per way) · {sel_tr.get('recommended_reason', '')}")
            for opt in (plan.get("transport") or {}).get("options", []):
                with st.container(border=True):
                    tc1, tc2, tc3 = st.columns([3, 2, 2])
                    p_badge = "`LIVE API`" if opt.get("pricing_type") == "verified_live" else "`ESTIMATE`"
                    tc1.markdown(f"**{opt['mode']}** — {opt['provider']} {p_badge}")
                    tc1.caption(f"Depart: {opt['departure_window']} · Arrive: {opt['arrival_window']} · Duration: {opt['duration_label']}")
                    tc2.markdown(f"**{sym}{opt['estimated_fare']:,.2f}** (`{sym}{opt['fare_per_person']:,.2f}`/pax)")
                    tc2.caption(f"{opt['availability_status']} · Source: {opt['source']} · Checked: {opt['last_checked_at'][:16]}")
                    if opt.get("booking_url"):
                        tc3.link_button("🔗 Search / Book", opt["booking_url"], use_container_width=True)
                    if tc3.button("🔮 Simulate This Transport", key=f"sim_tr_{detail['id']}_{opt['id']}", use_container_width=True):
                        st.session_state.sim_trip_id = detail["id"]
                        st.session_state.sim_prefill = {"selected_transport_id": opt["id"]}
                        st.session_state.nav_page = "🔮 What-If Simulator"
                        st.rerun()

            st.divider()
            try:
                trip_arr_bundle = client.get(f"/api/trips/{detail['id']}/arrival-status")
                trip_verif = next((v for v in trip_arr_bundle.get("transport_verifications", []) if v.get("activity_id") is None), None)
            except ApiError:
                trip_verif = None
            mode_map = {"Flight": "Flight", "Train": "Train", "Bus": "Bus", "Cab": "Taxi / Cab"}
            def_tr_mode = mode_map.get(sel_tr.get("mode", ""), "Taxi / Cab") if sel_tr else "Train"
            render_transport_verification_widget(
                client,
                detail["id"],
                activity_id=None,
                existing_verif=trip_verif,
                defaults={
                    "transport_type": def_tr_mode,
                    "provider_name": sel_tr.get("provider", "") if sel_tr else "",
                    "pickup_location": detail["origin_name"],
                    "pickup_lat": detail.get("origin_lat"),
                    "pickup_lon": detail.get("origin_lon"),
                    "dropoff_location": detail["destination_name"],
                    "dropoff_lat": detail.get("destination_lat"),
                    "dropoff_lon": detail.get("destination_lon"),
                    "scheduled_departure": f"{detail['departure_date']} {sel_tr.get('departure_window', '')}".strip(),
                    "scheduled_arrival": f"{detail['departure_date']} {sel_tr.get('arrival_window', '')}".strip(),
                },
                key_suffix=f"trp_{detail['id']}",
            )
            if st.button("🏁 Check Safe Arrival for Trip Destination", key=f"btn_trp_sa_{detail['id']}", use_container_width=True):
                try:
                    with st.spinner("Evaluating destination Safe Arrival evidence..."):
                        st.session_state[f"trip_sa_{detail['id']}"] = client.post(
                            "/api/safety/safe-arrival",
                            {"trip_id": detail["id"], "target_name": detail["destination_name"]},
                            timeout=25,
                        )
                except ApiError as exc:
                    st.error(str(exc))
            if st.session_state.get(f"trip_sa_{detail['id']}"):
                render_safe_arrival_panel(client, st.session_state[f"trip_sa_{detail['id']}"], key_suffix=f"trp_{detail['id']}")

        with t_hot:
            sel_h = (plan.get("accommodation") or {}).get("selected") or {}
            if sel_h:
                st.success(f"**Selected Stay:** {sel_h.get('name')} ({sel_h.get('accommodation_type')}) · {sel_h.get('nights')} night(s) × {sel_h.get('num_rooms')} room(s) = **{sym}{sel_h.get('total_cost', 0):,.2f}**")
            for h in (plan.get("accommodation") or {}).get("options", [])[:8]:
                with st.container(border=True):
                    hc1, hc2, hc3 = st.columns([3, 2, 2])
                    v_tag = "`VERIFIED OSM`" if h.get("verified_property") else "`AREA BENCHMARK`"
                    hc1.markdown(f"**{h['name']}** ({h['accommodation_type']}) {v_tag}")
                    hc1.caption(f"📍 {h['location']} ({h['distance_from_center_km']} km from center) · Amenities: {', '.join(h.get('amenities', []))}")
                    hc1.caption(f"Ratings: {h.get('rating_info')} · Cancellation: {h.get('cancellation_info')}")
                    hc2.markdown(f"**{sym}{h['cost_per_night']:,.2f}/night** · Total: **{sym}{h['total_cost']:,.2f}**")
                    hc2.caption(f"{h['nights']} night(s), {h['num_rooms']} room(s) · `ESTIMATE` · Checked: {h['last_checked_at'][:16]}")
                    if h.get("booking_url"):
                        hc3.link_button("🔗 Check Availability", h["booking_url"], use_container_width=True)
                    if hc3.button("🛡️ SafeStay Assessment", key=f"safestay_trip_{detail['id']}_{h['id']}", use_container_width=True):
                        try:
                            with st.spinner("Running evidence-based SafeStay assessment..."):
                                res_ss = client.post(
                                    "/api/safety/safestay",
                                    {
                                        "trip_id": detail["id"],
                                        "stay_name": h["name"],
                                        "address": h.get("location", ""),
                                        "lat": h.get("lat"),
                                        "lon": h.get("lon"),
                                        "osm_tags": h.get("osm_tags") or {},
                                        "booking_url": h.get("booking_url", ""),
                                        "source_hint": h.get("source", ""),
                                    },
                                    timeout=25,
                                )
                            st.session_state[f"trip_safestay_{detail['id']}"] = res_ss
                        except ApiError as exc:
                            st.error(str(exc))
                    if hc3.button("🔮 Simulate Switching Stay", key=f"sim_hot_{detail['id']}_{h['id']}", use_container_width=True):
                        st.session_state.sim_trip_id = detail["id"]
                        st.session_state.sim_prefill = {"selected_hotel_id": h["id"]}
                        st.session_state.nav_page = "🔮 What-If Simulator"
                        st.rerun()

            if st.session_state.get(f"trip_safestay_{detail['id']}"):
                render_safestay_panel(st.session_state[f"trip_safestay_{detail['id']}"])

        with t_din:
            rests = (plan.get("dining") or {}).get("restaurants") or []
            atts = plan.get("attractions") or []
            dcol1, dcol2 = st.columns(2)
            with dcol1:
                st.markdown("**🍽️ Discovered Dining Options (OSM)**")
                if not rests:
                    st.info("No restaurant listings retrieved from OSM yet; meal estimates use benchmark dining rates.")
                for r in rests[:8]:
                    st.markdown(f"- **{r['name']}** ({r['cuisine']}) · {r['distance_km']} km · Est. {sym}{r['estimated_meal_cost_per_person']:,.0f}/meal (`Estimated; OSM has no live menu prices`)")
            with dcol2:
                st.markdown("**🏛️ Discovered Attractions & Landmarks**")
                if not atts:
                    st.info("No attraction listings retrieved from OSM yet.")
                for a in atts[:8]:
                    fee_lbl = "Free (OSM tag)" if a.get("is_free") else f"Est. ticket {sym}{a['estimated_ticket_per_person']:,.0f}"
                    st.markdown(f"- **{a['name']}** ({a['category']}) · {a['distance_km']} km · {fee_lbl} · Hours: {a['opening_hours']}")

        with t_bud:
            bc1, bc2, bc3, bc4 = st.columns(4)
            bc1.metric("Original User Budget", f"{sym}{bd.get('original_budget', 0):,.2f}")
            bc2.metric("Estimated Total Cost", f"{sym}{bd.get('total_estimated_cost', 0):,.2f}")
            bc3.metric("Remaining Balance", f"{sym}{bd.get('remaining_balance', 0):,.2f}")
            bc4.metric("Cost / Traveller · Daily", f"{sym}{bd.get('cost_per_traveller', 0):,.0f} · {sym}{bd.get('daily_spending_estimate', 0):,.0f}")
            st.caption(
                f"Outbound: **{sym}{bd.get('outbound_transport', 0):,.2f}** · Return: **{sym}{bd.get('return_transport', 0):,.2f}** · "
                f"Accommodation: **{sym}{bd.get('accommodation', 0):,.2f}** · Food: **{sym}{bd.get('food', 0):,.2f}** · "
                f"Local Transit: **{sym}{bd.get('local_transport', 0):,.2f}** · Sightseeing: **{sym}{bd.get('sightseeing_activities', 0):,.2f}** · "
                f"Additional: **{sym}{bd.get('additional_expenses', 0):,.2f}** · Emergency Reserve: **{sym}{bd.get('emergency_reserve', 0):,.2f}**"
            )
            st.caption(f"Price Provenance — Verified Live API: **{sym}{bd.get('verified_live_total', 0):,.2f}** · Benchmark Estimates: **{sym}{bd.get('estimated_benchmark_total', 0):,.2f}**")
            if plan.get("optimization_log"):
                st.markdown("**Automatic Budget Optimisation Log:**")
                for line in plan["optimization_log"]:
                    st.markdown(f"- {line}")

        with t_saf:
            saf = plan.get("safety_summary") or {}
            status_lbl = saf.get("status_label") or ("Live data available" if saf.get("available") else "External service unavailable")
            d_stat = saf.get("data_status") or ("live" if saf.get("available") else "unavailable")
            badge_fn = st.success if d_stat == "live" else (st.info if d_stat in ("cached", "partial") else st.warning)
            badge_fn(f"**Safety Data Status: {status_lbl}** — {saf.get('message', '')}")
            if saf.get("is_cached"):
                st.caption(f"⏱️ Showing **cached** snapshot (`{saf.get('facility_source', '')}`) last retrieved at `{str(saf.get('retrieved_at') or '')[:19]} UTC` — not live-verified.")

            sc1, sc2, sc3, sc4 = st.columns(4)
            sc1.metric("Police (OSM)", saf.get("police_count", 0))
            sc2.metric("Hospitals / Clinics", saf.get("hospital_count", 0))
            sc3.metric("Pharmacies", saf.get("pharmacy_count", 0))
            sc4.metric("Public Transit", saf.get("transit_count", 0))
            st.caption(f"ℹ️ {saf.get('facility_disclaimer', 'OSM facility counts indicate mapped locations only and do NOT verify operational status or safety.')}")

            st.markdown("**💬 Community Safety Reports (SQLite Moderation Status)**")
            ver_c = saf.get("verified_reports_count", 0)
            pend_c = saf.get("pending_reports_count", 0)
            st.markdown(f"- **Verified Reports ({ver_c}):** {saf.get('verified_reports_note', '0 verified reports — absence of reports does NOT indicate safety.')}")
            st.markdown(f"- **Pending Moderation ({pend_c}):** {saf.get('pending_reports_note', '0 reports awaiting moderator review.')}")
            st.caption(f"🌙 **After-dark & Transit Guidance:** {saf.get('after_dark_guidance', '')}")

        with t_wx:
            w = plan.get("weather") or {}
            w_adj = plan.get("weather_adjustments") or []
            if w.get("available"):
                w_mode = "Cached Open-Meteo Forecast" if w.get("is_cached") else "Live Open-Meteo Forecast"
                st.success(f"**Weather Status: {w_mode}** (Retrieved: `{str(w.get('retrieved_at') or '')[:19]} UTC`)")
                for d_str, w_d in (w.get("days") or {}).items():
                    adv = bool(w_d.get("adverse_weather") or w_d.get("rain_alert"))
                    box = st.warning if adv else st.info
                    box(
                        f"**{d_str}** · Temp: `{w_d.get('temp_min_c')}–{w_d.get('temp_max_c')}°C` · Precip prob: `{w_d.get('precip_prob_pct')}%` · "
                        f"Window: **{w_d.get('affected_window', 'None')}** → Suggested: **{w_d.get('suggested_window', 'All day')}**\n\n"
                        f"Reason: {w_d.get('reason', w_d.get('summary', ''))}"
                        + (f"\n\nIndoor guidance: {w_d.get('indoor_recommendation')}" if w_d.get("indoor_recommendation") else "")
                    )
                if w_adj:
                    st.markdown("**🗓️ Applied Itinerary Weather Adjustments:**")
                    for adj in w_adj:
                        st.markdown(f"- **Day {adj['day_number']} ({adj['date']}):** {adj['reason']} → {adj['adjustment']}")
            else:
                st.info(f"**Weather Status: Unavailable** — {w.get('reason', 'Forecast outside Open-Meteo 15-day window or offline (itinerary generated without blocking).')}")

    with st.expander("✏️ Edit or Delete This Trip", expanded=False):
        with st.form(f"edit_trip_{detail['id']}"):
            ec1, ec2, ec3 = st.columns(3)
            e_title = ec1.text_input("Trip Title", value=detail["title"])
            e_orig = ec2.text_input("Origin", value=detail["origin_name"])
            e_dest = ec3.text_input("Destination", value=detail["destination_name"])

            ed1, ed2, ed3, ed4 = st.columns(4)
            e_dep = ed1.date_input("Departure Date", value=date.fromisoformat(detail["departure_date"]))
            e_ret = ed2.date_input("Return Date", value=date.fromisoformat(detail["return_date"]))
            e_trav = ed3.number_input("Travellers", min_value=1, max_value=50, value=int(detail["num_travellers"]))
            e_bud = ed4.number_input("Available Budget", min_value=0.0, value=float(detail["available_budget"]), step=500.0)

            ee1, ee2, ee3 = st.columns(3)
            e_cur = ee1.selectbox(
                "Currency",
                CURRENCIES,
                index=CURRENCIES.index(detail["preferred_currency"]) if detail["preferred_currency"] in CURRENCIES else 0,
            )
            e_pref = ee2.text_input("Travel Preferences", value=detail["travel_preferences"])
            e_notes = ee3.text_input("Notes", value=detail["notes"])

            save_btn = st.form_submit_button("Save Changes", type="primary")

        if save_btn:
            try:
                updated = client.put(
                    f"/api/trips/{detail['id']}",
                    {
                        "title": e_title,
                        "origin_name": e_orig,
                        "destination_name": e_dest,
                        "departure_date": e_dep.isoformat(),
                        "return_date": e_ret.isoformat(),
                        "num_travellers": int(e_trav),
                        "available_budget": float(e_bud),
                        "preferred_currency": e_cur,
                        "travel_preferences": e_pref,
                        "notes": e_notes,
                    },
                )
                st.session_state.last_trip_geo_warnings = updated.get("geocoding_warnings", [])
                st.success("Trip updated.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        if st.button("🗑️ Delete This Trip", key=f"del_trip_{detail['id']}"):
            try:
                client.delete(f"/api/trips/{detail['id']}")
                st.session_state.pop("selected_trip_id", None)
                st.success("Trip deleted.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

