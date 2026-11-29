"""Dynamic What-If Simulator integrated directly with saved trips, auto-plans, budgets, and version rollback."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components.styles import page_header
from core.constants import ACCOMMODATION_TIERS, TRANSPORT_SUBCATEGORIES, currency_symbol
from services.api_client import ApiClient, ApiError


def render_simulator() -> None:
    page_header(
        "🔮 Dynamic What-If Simulator & Replanner",
        "Simulate transport cancellations, hotel changes, trip extensions, extra travellers, added attractions, food swaps, weather, and emergency expenses on your actual saved trip.",
    )

    client = ApiClient()
    try:
        trips = client.get("/api/trips")
    except ApiError as exc:
        st.error(f"Could not load trips: {exc}")
        return

    if not trips:
        st.info("Create a trip in the **Trip Planner** first so the What-If Simulator can run calculations on your real saved trip data.")
        return

    trip_ids = [t["id"] for t in trips]
    trip_labels = {t["id"]: f"{t['title']} ({t['origin_name']} → {t['destination_name']})" for t in trips}
    cur_id = st.session_state.get("sim_trip_id")
    idx = trip_ids.index(cur_id) if cur_id in trip_ids else 0
    selected_trip_id = st.selectbox("Select Saved Trip to Simulate", trip_ids, index=idx, format_func=trip_labels.get)
    st.session_state.sim_trip_id = selected_trip_id

    try:
        plan_bundle = client.get(f"/api/trips/{selected_trip_id}/plan")
        scenarios_list = client.get(f"/api/trips/{selected_trip_id}/scenarios")
        versions_list = client.get(f"/api/trips/{selected_trip_id}/versions")
    except ApiError as exc:
        st.error(str(exc))
        return

    trip_detail = plan_bundle["trip"]
    budgets = trip_detail.get("budgets") or []
    itinerary = plan_bundle.get("itinerary") or {"activities": []}
    activities = itinerary.get("activities", [])
    sym = currency_symbol(trip_detail["preferred_currency"])

    if not budgets:
        st.warning("This trip does not have a linked budget yet. Create one in the Budget Planner.")
        return

    plan_data = plan_bundle.get("plan") or {}
    prefill = st.session_state.get("sim_prefill") or {}
    discovered_trs = (plan_data.get("transport") or {}).get("options") or []
    discovered_hotels = (plan_data.get("accommodation") or {}).get("options") or []

    ctrl_col, out_col = st.columns([2, 3], gap="large")
    with ctrl_col:
        st.markdown("##### 🎛️ Scenario Controls")
        with st.form(f"sim_form_{selected_trip_id}"):
            with st.expander("🚆 Transport & Departure Dates", expanded=True):
                disruption = st.selectbox(
                    "Transport disruption event",
                    ["", "flight_cancelled", "train_cancelled", "route_unavailable"],
                    format_func=lambda x: {
                        "": "None",
                        "flight_cancelled": "Flight cancelled (switch mode)",
                        "train_cancelled": "Train cancelled (switch mode)",
                        "route_unavailable": "Primary highway/route unavailable",
                    }[x],
                )
                tr_id_opts = [""] + [str(o["id"]) for o in discovered_trs]
                tr_id_labels = {"": "Keep / choose by mode below", **{str(o["id"]): f"{o['mode']} ({sym}{o['estimated_fare']:,.0f})" for o in discovered_trs}}
                def_tr_id = str(prefill.get("selected_transport_id", ""))
                sel_tr_id = st.selectbox(
                    "Switch to discovered transport option",
                    tr_id_opts,
                    index=tr_id_opts.index(def_tr_id) if def_tr_id in tr_id_opts else 0,
                    format_func=tr_id_labels.get,
                )
                new_trans_mode = st.selectbox("Or switch transport mode", [""] + TRANSPORT_SUBCATEGORIES, format_func=lambda x: "Keep existing" if x == "" else x)
                tr_pct = st.slider("Transport fare % change", -40, 150, 0, step=5)
                trans_delta = st.number_input(f"Transport flat adjustment ({sym})", min_value=-100000.0, max_value=100000.0, value=0.0, step=200.0)
                cab_hike = st.slider("Cab / local transfer fare % increase", 0, 150, 0, step=5)
                shift_days = st.number_input("Shift departure date (days)", min_value=-7, max_value=30, value=0, step=1)

            with st.expander("🏨 Accommodation Changes", expanded=False):
                hotel_unavail = st.checkbox("Current hotel becomes unavailable (auto-substitute)", value=False)
                hot_opts = [""] + [str(h["id"]) for h in discovered_hotels]
                hot_labels = {"": "Keep current stay", **{str(h["id"]): f"{h['name'][:30]} ({sym}{h['total_cost']:,.0f})" for h in discovered_hotels}}
                def_h_id = str(prefill.get("selected_hotel_id", ""))
                sel_hotel_id = st.selectbox(
                    "Switch to discovered hotel",
                    hot_opts,
                    index=hot_opts.index(def_h_id) if def_h_id in hot_opts else 0,
                    format_func=hot_labels.get,
                )
                new_accom_tier = st.selectbox("Change accommodation tier", [""] + ACCOMMODATION_TIERS, format_func=lambda x: "Keep existing tier" if x == "" else x)
                accom_pct = st.slider("Accommodation cost % change", -50, 200, 0, step=5)
                accom_delta = st.number_input(f"Accommodation flat adjustment ({sym})", min_value=-100000.0, max_value=100000.0, value=0.0, step=250.0)

            with st.expander("📅 Trip Duration, Travellers & Attractions", expanded=True):
                extra_days = st.number_input("Extend (+) or Shorten (-) trip days", min_value=-14, max_value=21, value=0, step=1)
                travellers_delta = st.number_input("Add (+) or Remove (-) travellers", min_value=-10, max_value=15, value=0, step=1)
                new_dest = st.text_input("Change destination (optional)", placeholder=f"Current: {trip_detail['destination_name']}")
                add_atts_raw = st.text_input("Add attractions (comma-separated)", placeholder="e.g. Nahargarh Fort, Albert Hall")
                replace_expensive = st.checkbox("Replace priciest attraction with lower-cost/free stop", value=False)
                act_options = {a["id"]: f"Day {a['day_number']}: {a['title']} ({sym}{a['estimated_cost']:,.0f})" for a in activities}
                cancelled_ids = st.multiselect("Cancel specific itinerary activities", list(act_options.keys()), format_func=act_options.get)

            with st.expander("🍽️ Food, Budget & Unexpected Situations", expanded=False):
                budget_delta = st.number_input(f"Available budget adjustment ({sym})", min_value=-500000.0, max_value=500000.0, value=0.0, step=500.0)
                economical_meals = st.checkbox("Switch to economical dining options", value=False)
                food_pct = st.slider("Daily food budget % change", -50, 100, 0, step=5)
                special_meal_cost = st.number_input(f"Special meal / activity add-on ({sym})", min_value=0.0, max_value=100000.0, value=0.0, step=100.0)
                emergency_expense = st.number_input(f"Unexpected / emergency expense ({sym})", min_value=0.0, max_value=200000.0, value=0.0, step=250.0)
                weather_disruption = st.checkbox("Weather disruption (prefer indoor cultural options)", value=False)

            run_btn = st.form_submit_button("🔮 Run Dynamic Simulation", type="primary", use_container_width=True)
            opt_btn = st.form_submit_button("🎯 Simulate + Optimise Within Budget", use_container_width=True)

    if run_btn or opt_btn:
        st.session_state.pop("sim_prefill", None)
        sim_inputs = {
            "trip_id": selected_trip_id,
            "budget_id": budgets[0]["id"],
            "budget_delta": float(budget_delta),
            "accommodation_pct_change": float(accom_pct),
            "accommodation_cost_delta": float(accom_delta),
            "hotel_unavailable": bool(hotel_unavail),
            "selected_hotel_id": sel_hotel_id,
            "new_accommodation_type": new_accom_tier,
            "new_transport_mode": new_trans_mode,
            "selected_transport_id": sel_tr_id,
            "transport_disrupted": disruption,
            "transport_pct_change": float(tr_pct),
            "transport_cost_delta": float(trans_delta),
            "cab_fare_increase_pct": float(cab_hike),
            "departure_date_shift_days": int(shift_days),
            "new_destination_name": new_dest.strip(),
            "extra_days": int(extra_days),
            "travellers_delta": int(travellers_delta),
            "add_attraction_names": [x.strip() for x in add_atts_raw.split(",") if x.strip()],
            "replace_expensive_activity": bool(replace_expensive),
            "cancelled_activity_ids": cancelled_ids,
            "economical_meals": bool(economical_meals),
            "food_budget_pct_change": float(food_pct),
            "extra_special_meal_cost": float(special_meal_cost),
            "emergency_expense": float(emergency_expense),
            "weather_disruption": bool(weather_disruption),
            "route_unavailable": disruption == "route_unavailable",
            "optimize_within_budget": bool(opt_btn),
            "include_optimization_preview": True,
        }
        try:
            with st.spinner("Recalculating transport, hotel, daily itinerary, budget, and safety..."):
                endpoint = "/api/simulator/optimize" if opt_btn else "/api/simulator/run"
                sim_res = client.post(endpoint, sim_inputs, timeout=40)
            st.session_state.last_sim_inputs = sim_inputs
            st.session_state.last_sim_result = sim_res
        except ApiError as exc:
            st.error(str(exc))

    with out_col:
        tab_out, tab_saved, tab_versions = st.tabs([
            "📊 Simulation Comparison & Actions",
            f"💾 Saved Scenarios ({len(scenarios_list)})",
            f"🕒 Version History / Undo ({len(versions_list)})",
        ])

        with tab_out:
            sim_res = st.session_state.get("last_sim_result")
            if not sim_res or sim_res.get("trip_id") != selected_trip_id:
                st.info("Adjust scenario controls on the left and click **Run Dynamic Simulation** to see recalculated trip, budget, itinerary, and safety outcomes.")
            else:
                sim = sim_res["simulated"]
                deltas = sim_res["deltas"]

                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Simulated Total Cost", f"{sym}{sim['total_planned_expenses']:,.2f}", delta=f"{deltas['planned_expenses_diff']:+,.2f}", delta_color="inverse")
                m2.metric("Available Budget", f"{sym}{sim['available_budget']:,.2f}", delta=f"{deltas['available_budget_diff']:+,.2f}")
                m3.metric("Remaining (vs Actual)", f"{sym}{sim['remaining_budget']:,.2f}", delta=f"{deltas['remaining_budget_diff']:+,.2f}")
                m4.metric("Planned Balance", f"{sym}{sim['planned_remaining_budget']:,.2f}", delta=f"{deltas['planned_remaining_diff']:+,.2f}")

                if sim_res.get("applied_changes"):
                    st.markdown("**Simulated Changes Applied (Preview Only — Saved Trip Untouched Until Applied):**")
                    for ch in sim_res["applied_changes"]:
                        st.markdown(f"- {ch}")

                if sim_res.get("comparison"):
                    st.markdown("##### 📋 Original vs Modified vs Optimised Comparison")
                    st.dataframe(pd.DataFrame(sim_res["comparison"]), hide_index=True, use_container_width=True)

                bd = sim_res.get("budget_breakdown") or {}
                if bd:
                    st.caption(
                        f"Price Provenance — Verified Live API: **{sym}{bd.get('verified_live_total', 0):,.2f}** · "
                        f"Benchmark Estimates: **{sym}{bd.get('estimated_benchmark_total', 0):,.2f}**"
                    )

                opt_alt = sim_res.get("optimized_alternative")
                if opt_alt and opt_alt.get("optimization_log"):
                    with st.expander("🎯 Budget Optimisation Suggestions", expanded=True):
                        for line in opt_alt["optimization_log"]:
                            st.markdown(f"- {line}")

                saf = sim_res.get("safety_recalculation") or {}
                if saf:
                    st.markdown("##### 🛡️ Recalculated Women's Safety Intelligence")
                    st_lbl = saf.get("status_label") or ("Live data available" if saf.get("available") else "External service unavailable")
                    d_stat = saf.get("data_status") or ("live" if saf.get("available") else "unavailable")
                    fn = st.success if d_stat == "live" else (st.info if d_stat in ("cached", "partial") else st.warning)
                    fn(f"**Status: {st_lbl}** — {saf.get('message', '')}")
                    st.caption(
                        f"Verified reports: **{saf.get('verified_reports_count', 0)}** · "
                        f"Pending moderation: **{saf.get('pending_reports_count', 0)}** · "
                        "Zero verified reports does not confirm area safety."
                    )

                sim_plan_wx = ((sim_res.get("simulated_state") or {}).get("plan_payload") or {}).get("weather") or {}
                sim_wx_adj = ((sim_res.get("simulated_state") or {}).get("plan_payload") or {}).get("weather_adjustments") or []
                if sim_plan_wx:
                    st.markdown("##### 🌦️ Weather Forecast & Schedule Impact")
                    if sim_plan_wx.get("available"):
                        wx_lbl = "Cached" if sim_plan_wx.get("is_cached") else "Live Open-Meteo"
                        st.info(f"**Weather Status: {wx_lbl}** ({len(sim_plan_wx.get('days') or {})} day(s) in forecast window)")
                        for adj in sim_wx_adj:
                            st.caption(f"Day {adj['day_number']} ({adj['date']}): {adj['reason']} → {adj['adjustment']}")
                    else:
                        st.caption(f"**Weather Status: Unavailable** — {sim_plan_wx.get('reason', 'Outside forecast window or offline')}")

                if sim_res["travel_estimate"]["destination_changed"]:
                    st.info(f"**Destination Route Check:** {sim_res['travel_estimate']['message']}")
                if sim_res["route_status"]["simulated_unavailable"]:
                    st.warning(f"**Alternate Route Check:** {sim_res['route_status']['message']}")

                # Action Buttons (Part C #11)
                st.markdown("##### ⚡ Actions for This Simulation")
                ac1, ac2, ac3, ac4 = st.columns(4)
                use_opt_apply = bool(opt_alt and ac1.checkbox("Apply Optimised version instead", key=f"chk_use_opt_{selected_trip_id}"))
                if ac1.button("✅ Apply Changes to My Trip", type="primary", use_container_width=True):
                    try:
                        with st.spinner("Saving version checkpoint and applying changes atomically..."):
                            client.post(
                                "/api/simulator/apply",
                                {
                                    "trip_id": selected_trip_id,
                                    "simulated_result": sim_res,
                                    "use_optimized": use_opt_apply,
                                    "label": f"Applied {'Optimised ' if use_opt_apply else ''}Simulation",
                                },
                                timeout=30,
                            )
                        st.session_state.pop("last_sim_result", None)
                        st.success("Applied changes to saved trip, budget & itinerary (previous snapshot preserved for Undo)!")
                        st.rerun()
                    except ApiError as exc:
                        st.error(str(exc))

                if ac2.button("🛡️ Keep Original / Discard", use_container_width=True):
                    st.session_state.pop("last_sim_result", None)
                    st.session_state.pop("last_sim_inputs", None)
                    st.info("Simulation discarded; your saved trip remains unchanged.")
                    st.rerun()

                if ac3.button("🎯 Optimise Within Budget", use_container_width=True):
                    try:
                        inp = dict(st.session_state.get("last_sim_inputs") or {"trip_id": selected_trip_id})
                        inp["optimize_within_budget"] = True
                        with st.spinner("Exploring economical hotels, transport & free activities..."):
                            st.session_state.last_sim_result = client.post("/api/simulator/optimize", inp, timeout=35)
                        st.rerun()
                    except ApiError as exc:
                        st.error(str(exc))

                if ac4.button("📅 Regenerate Full Itinerary", use_container_width=True):
                    st.session_state.itinerary_trip_id = selected_trip_id
                    st.session_state.nav_page = "📅 Itinerary Planner"
                    st.rerun()

                sc_c1, sc_c2 = st.columns([3, 1])
                sc_name = sc_c1.text_input("Save scenario name", placeholder="e.g. +1 Day & Train Fallback", key=f"sc_name_{selected_trip_id}")
                if sc_c2.button("💾 Save Scenario", use_container_width=True):
                    try:
                        client.post(
                            f"/api/trips/{selected_trip_id}/scenarios",
                            {
                                "name": sc_name.strip() or "Saved Simulation",
                                "inputs": st.session_state.get("last_sim_inputs") or {},
                                "result": sim_res,
                                "status": "saved",
                            },
                        )
                        st.success("Scenario saved without modifying your original trip.")
                        st.rerun()
                    except ApiError as exc:
                        st.error(str(exc))

                st.markdown("**Recalculated Day-Wise Itinerary Preview:**")
                changed_itin = sim_res["changed_itinerary"]
                if not changed_itin:
                    st.info("No activities in simulated itinerary.")
                else:
                    st.dataframe(
                        pd.DataFrame([
                            {
                                "Day": f"Day {a['day_number']}",
                                "Time": f"{a.get('start_time', '')}–{a.get('end_time', '')}",
                                "Type": str(a.get("activity_type", "")).title(),
                                "Activity": a["title"],
                                "Location": a.get("location_name") or "—",
                                "Est. Cost": f"{sym}{float(a.get('estimated_cost', 0)):,.2f}",
                            }
                            for a in changed_itin
                        ]),
                        hide_index=True,
                        use_container_width=True,
                    )

        with tab_saved:
            if not scenarios_list:
                st.info("No saved scenarios for this trip yet. Run a simulation and click **Save Scenario** to compare options anytime.")
            for sc in scenarios_list:
                sc_res = sc.get("result") or {}
                sc_sim = sc_res.get("simulated") or {}
                with st.container(border=True):
                    s1, s2, s3 = st.columns([3, 1, 1])
                    s1.markdown(f"**{sc['name']}** · `{sc['status'].upper()}`")
                    s1.caption(
                        f"Cost: {sym}{float(sc_sim.get('total_planned_expenses', 0)):,.2f} · "
                        f"Days: {sc_sim.get('num_days', '?')} · Travellers: {sc_sim.get('num_travellers', '?')} · "
                        f"Saved: {sc['created_at'][:16]}"
                    )
                    if s2.button("📂 Load", key=f"load_sc_{sc['id']}", use_container_width=True):
                        st.session_state.last_sim_result = sc_res
                        st.session_state.last_sim_inputs = sc.get("inputs") or {}
                        st.rerun()
                    if s3.button("🗑️ Delete", key=f"del_sc_{sc['id']}", use_container_width=True):
                        try:
                            client.delete(f"/api/scenarios/{sc['id']}")
                            st.rerun()
                        except ApiError as exc:
                            st.error(str(exc))

        with tab_versions:
            if not versions_list:
                st.info("Version checkpoints are created automatically whenever you auto-plan a trip or apply a simulation.")
            for v in versions_list:
                with st.container(border=True):
                    v1, v2 = st.columns([4, 1])
                    v1.markdown(f"**v{v['version_number']}** — {v['label']}")
                    v1.caption(f"Saved: {v['created_at'][:19]}")
                    if v2.button("↩️ Restore", key=f"restore_ver_{v['id']}", use_container_width=True):
                        try:
                            with st.spinner(f"Restoring version v{v['version_number']}..."):
                                client.post(f"/api/trips/{selected_trip_id}/versions/{v['id']}/restore", {})
                            st.session_state.pop("last_sim_result", None)
                            st.success(f"Restored trip, budget, and itinerary to v{v['version_number']}!")
                            st.rerun()
                        except ApiError as exc:
                            st.error(str(exc))
