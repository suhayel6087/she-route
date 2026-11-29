"""Complete Trip Cost & Budget Planner (Steps A through K) backed by REST API + SQLite."""
from __future__ import annotations

from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from components.styles import page_header
from core.constants import (
    ACCOMMODATION_TYPES,
    ACTIVITY_SUBCATEGORIES,
    ADDITIONAL_SUBCATEGORIES,
    CATEGORY_GROUPS,
    CURRENCIES,
    FOOD_SUBCATEGORIES,
    PAYMENT_METHODS,
    TRANSPORT_SUBCATEGORIES,
    TRAVEL_STYLES,
    currency_symbol,
)
from services.api_client import ApiClient, ApiError


def render_budget_planner() -> None:
    page_header(
        "💰 Trip Cost & Budget Planner",
        "Plan transportation, accommodation, food, activities, and reserves; track actual expenses; and monitor real-time utilization.",
    )

    client = ApiClient()
    user = st.session_state.get("user") or {}
    default_currency = (user.get("profile") or {}).get("preferred_currency", "INR")

    try:
        budgets = client.get("/api/budgets")
        trips = client.get("/api/trips")
    except ApiError as exc:
        st.error(f"Could not load budget data: {exc}")
        return

    # ── Step K: Save, Reopen, Create, Duplicate, Delete Budgets ────────────────
    with st.container(border=True):
        st.markdown("##### 📁 Saved Trip Budgets")
        k1, k2, k3 = st.columns([3, 1, 1])
        if budgets:
            budget_ids = [b["id"] for b in budgets]
            budget_labels = {
                b["id"]: f"{b['name']} — {b['destination_name'] or 'No destination'} ({currency_symbol(b['preferred_currency'])}{b['available_budget']:,.0f})"
                for b in budgets
            }
            cur_sel = st.session_state.get("selected_budget_id")
            idx = budget_ids.index(cur_sel) if cur_sel in budget_ids else 0
            selected_id = k1.selectbox(
                "Select a saved budget to reopen",
                budget_ids,
                index=idx,
                format_func=budget_labels.get,
                key="budget_selector",
            )
            st.session_state.selected_budget_id = selected_id

            if k2.button("📄 Duplicate Budget", use_container_width=True):
                try:
                    dup = client.post(f"/api/budgets/{selected_id}/duplicate", {})
                    st.session_state.selected_budget_id = dup["id"]
                    st.success(f"Created copy '{dup['name']}'.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

            if k3.button("🗑️ Delete Budget", use_container_width=True):
                try:
                    client.delete(f"/api/budgets/{selected_id}")
                    st.session_state.pop("selected_budget_id", None)
                    st.success("Budget deleted.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
        else:
            st.info("No saved budgets yet. Create one below or create a Trip in the Trip Planner.")

        with st.expander("➕ Create New Standalone or Trip-Linked Budget", expanded=not bool(budgets)):
            with st.form("create_budget_form", clear_on_submit=True):
                c1, c2, c3 = st.columns(3)
                b_name = c1.text_input("Budget Name *", placeholder="e.g. Udaipur Weekend Budget")
                b_orig = c2.text_input("Starting Location", placeholder="e.g. Delhi")
                b_dest = c3.text_input("Destination", placeholder="e.g. Udaipur")

                d1, d2, d3, d4 = st.columns(4)
                b_dep = d1.date_input("Departure Date", value=date.today() + timedelta(days=5))
                b_ret = d2.date_input("Return Date", value=date.today() + timedelta(days=7))
                b_trav = d3.number_input("Number of Travellers", min_value=1, max_value=50, value=1)
                b_avail = d4.number_input("Total Available Budget", min_value=0.0, value=15000.0, step=500.0)

                e1, e2, e3 = st.columns(3)
                b_cur = e1.selectbox(
                    "Preferred Currency",
                    CURRENCIES,
                    index=CURRENCIES.index(default_currency) if default_currency in CURRENCIES else 0,
                )
                b_pref = e2.selectbox("Travel Preferences", TRAVEL_STYLES, index=0)
                trip_opts = [None] + [t["id"] for t in trips]
                trip_labels = {None: "Standalone (not linked to a trip)", **{t["id"]: t["title"] for t in trips}}
                b_trip = e3.selectbox("Link to Trip (optional)", trip_opts, format_func=trip_labels.get)

                create_b_btn = st.form_submit_button("Create & Open Budget", type="primary", use_container_width=True)

            if create_b_btn:
                if not b_name.strip():
                    st.error("Budget name is required.")
                elif b_ret < b_dep:
                    st.error("Return date cannot be earlier than departure date.")
                else:
                    try:
                        created = client.post(
                            "/api/budgets",
                            {
                                "name": b_name.strip(),
                                "origin_name": b_orig.strip(),
                                "destination_name": b_dest.strip(),
                                "departure_date": b_dep.isoformat(),
                                "return_date": b_ret.isoformat(),
                                "num_travellers": int(b_trav),
                                "num_days": (b_ret - b_dep).days + 1,
                                "available_budget": float(b_avail),
                                "preferred_currency": b_cur,
                                "travel_preferences": b_pref,
                                "trip_id": b_trip,
                            },
                        )
                        st.session_state.selected_budget_id = created["id"]
                        st.success(f"Budget '{created['name']}' created.")
                        st.rerun()
                    except ApiError as exc:
                        st.error(str(exc))

    if not budgets:
        return

    try:
        budget = client.get(f"/api/budgets/{st.session_state.selected_budget_id}")
    except ApiError as exc:
        st.error(str(exc))
        return

    sym = currency_symbol(budget["preferred_currency"])
    summary = budget["summary"]

    # ── Step G: Live Backend Summary KPIs ──────────────────────────────────────
    st.markdown(f"### 📊 {budget['name']} — Live Summary")
    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Available Budget", f"{sym}{budget['available_budget']:,.2f}")
    m2.metric("Planned Trip Cost", f"{sym}{summary['total_estimated_trip_cost']:,.2f}")
    m3.metric("Actual Expenses", f"{sym}{summary['total_actual_expenses']:,.2f}")
    rem = summary["remaining_budget"]
    m4.metric(
        "Remaining Budget",
        f"{sym}{rem:,.2f}",
        delta=f"{sym}{rem:,.2f}" if rem >= 0 else f"-{sym}{abs(rem):,.2f}",
        delta_color="normal" if rem >= 0 else "inverse",
    )
    m5.metric("Cost / Person (Planned)", f"{sym}{summary['cost_per_person']:,.2f}")
    m6.metric("Cost / Day (Planned)", f"{sym}{summary['cost_per_day']:,.2f}")

    # Utilization bar + Step J Alerts
    util = min(100.0, max(0.0, summary["budget_utilization_pct"]))
    st.progress(int(round(util)), text=f"Budget Utilization (Actual / Available): {summary['budget_utilization_pct']:.1f}%")
    for alert in summary["alerts"]:
        if alert["severity"] == "critical":
            st.error(f"🚨 {alert['message']}")
        elif alert["severity"] == "warning":
            st.warning(f"⚠️ {alert['message']}")
        else:
            st.info(f"ℹ️ {alert['message']}")

    if budget.get("trip_id"):
        b_nav1, b_nav2, b_nav3 = st.columns(3)
        if b_nav1.button("🔮 Simulate Budget Impact & Optimise", use_container_width=True):
            st.session_state.sim_trip_id = budget["trip_id"]
            st.session_state.nav_page = "🔮 What-If Simulator"
            st.rerun()
        if b_nav2.button("🧳 Open Auto-Plan & Trip Details", use_container_width=True):
            st.session_state.selected_trip_id = budget["trip_id"]
            st.session_state.nav_page = "🧳 Trip Planner"
            st.rerun()
        if b_nav3.button("📅 Open Day-Wise Itinerary", use_container_width=True):
            st.session_state.itinerary_trip_id = budget["trip_id"]
            st.session_state.nav_page = "📅 Itinerary Planner"
            st.rerun()

    tab_info, tab_planned, tab_actual, tab_charts = st.tabs([
        "⚙️ Step A: Trip Info",
        "📝 Steps B–F: Planned Costs",
        "💳 Step H: Actual Expense Tracker",
        "📈 Step I: Budget Charts",
    ])

    # ── Step A: Trip Information ───────────────────────────────────────────────
    with tab_info:
        with st.form(f"edit_budget_info_{budget['id']}"):
            a1, a2, a3 = st.columns(3)
            u_name = a1.text_input("Budget Name", value=budget["name"])
            u_orig = a2.text_input("Starting Location", value=budget["origin_name"])
            u_dest = a3.text_input("Destination", value=budget["destination_name"])

            b1, b2, b3, b4 = st.columns(4)
            dep_val = date.fromisoformat(budget["departure_date"]) if budget["departure_date"] else date.today()
            ret_val = date.fromisoformat(budget["return_date"]) if budget["return_date"] else date.today()
            u_dep = b1.date_input("Departure Date", value=dep_val)
            u_ret = b2.date_input("Return Date", value=ret_val)
            u_trav = b3.number_input("Number of Travellers", min_value=1, max_value=50, value=int(budget["num_travellers"]))
            u_days = b4.number_input("Number of Days", min_value=1, max_value=365, value=int(budget["num_days"]))

            c1, c2, c3 = st.columns(3)
            u_avail = c1.number_input("Total Available Budget", min_value=0.0, value=float(budget["available_budget"]), step=500.0)
            u_cur = c2.selectbox(
                "Preferred Currency",
                CURRENCIES,
                index=CURRENCIES.index(budget["preferred_currency"]) if budget["preferred_currency"] in CURRENCIES else 0,
            )
            u_pref = c3.text_input("Travel Preferences", value=budget["travel_preferences"])

            if st.form_submit_button("Save Trip Information", type="primary"):
                try:
                    client.put(
                        f"/api/budgets/{budget['id']}",
                        {
                            "name": u_name,
                            "origin_name": u_orig,
                            "destination_name": u_dest,
                            "departure_date": u_dep.isoformat(),
                            "return_date": u_ret.isoformat(),
                            "num_travellers": int(u_trav),
                            "num_days": int(u_days),
                            "available_budget": float(u_avail),
                            "preferred_currency": u_cur,
                            "travel_preferences": u_pref,
                        },
                    )
                    st.success("Budget information updated.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

    # ── Steps B–F: Planned Expenses ────────────────────────────────────────────
    with tab_planned:
        st.caption(
            f"Category Subtotals — Transportation: **{sym}{summary['total_transportation_cost']:,.2f}** · "
            f"Accommodation: **{sym}{summary['total_accommodation_cost']:,.2f}** · "
            f"Food: **{sym}{summary['total_food_cost']:,.2f}** · "
            f"Activities: **{sym}{summary['total_activity_cost']:,.2f}** · "
            f"Additional: **{sym}{summary['total_additional_cost']:,.2f}**"
        )

        st.markdown("##### Add Planned Cost Item")
        step_choice = st.radio(
            "Cost Category",
            [
                ("transportation", "🚆 Step B: Transportation"),
                ("accommodation", "🏨 Step C: Accommodation"),
                ("food", "🍽️ Step D: Food & Daily"),
                ("activity", "🏛️ Step E: Activities & Attractions"),
                ("additional", "🛍️ Step F: Additional Expenses"),
            ],
            format_func=lambda x: x[1],
            horizontal=True,
            key="planned_cat_radio",
        )
        cg = step_choice[0]

        with st.form(f"add_planned_{budget['id']}_{cg}", clear_on_submit=True):
            if cg == "transportation":
                t1, t2, t3, t4 = st.columns(4)
                subcat = t1.selectbox("Mode", TRANSPORT_SUBCATEGORIES)
                item_name = t2.text_input("Route / Carrier *", placeholder="e.g. Shatabdi Express Delhi–Jaipur")
                amount = t3.number_input(f"Fare / Cost ({sym})", min_value=0.0, value=0.0, step=100.0)
                price_src = t4.selectbox("Price Source", ["user_entered", "api_sourced"])
                notes = st.text_input("Notes (optional)")
                submitted = st.form_submit_button("Add Transportation Cost", type="primary")
                payload = {
                    "category_group": "transportation",
                    "subcategory": subcat,
                    "item_name": item_name,
                    "amount": amount,
                    "price_source": price_src,
                    "notes": notes,
                }
            elif cg == "accommodation":
                h1, h2, h3 = st.columns(3)
                item_name = h1.text_input("Hotel / Stay Name *", placeholder="e.g. Hotel Pearl Palace")
                accom_type = h2.selectbox("Accommodation Type", ACCOMMODATION_TYPES)
                location = h3.text_input("Location / Area", placeholder="e.g. Hathroi Fort, Jaipur")

                d1, d2, d3, d4 = st.columns(4)
                ci = d1.date_input("Check-in Date", value=date.today())
                co = d2.date_input("Check-out Date", value=date.today() + timedelta(days=1))
                rooms = d3.number_input("Rooms", min_value=1, max_value=20, value=1)
                cpn = d4.number_input(f"Cost per Night ({sym}) *", min_value=0.0, value=0.0, step=100.0)
                notes = st.text_input("Notes (optional)")
                submitted = st.form_submit_button("Add Accommodation Cost", type="primary")
                payload = {
                    "category_group": "accommodation",
                    "subcategory": accom_type,
                    "accommodation_type": accom_type,
                    "item_name": item_name,
                    "location": location,
                    "check_in_date": ci.isoformat(),
                    "check_out_date": co.isoformat(),
                    "num_rooms": int(rooms),
                    "cost_per_night": float(cpn),
                    "price_source": "user_entered",
                    "notes": notes,
                }
            elif cg == "food":
                f1, f2, f3 = st.columns(3)
                subcat = f1.selectbox("Meal / Daily Item", FOOD_SUBCATEGORIES)
                item_name = f2.text_input("Description *", placeholder="e.g. Day 1–3 Breakfasts")
                amount = f3.number_input(f"Planned Cost ({sym}) *", min_value=0.0, value=0.0, step=50.0)
                pdate = st.date_input("Planned Date (optional)", value=date.today())
                notes = st.text_input("Notes (optional)")
                submitted = st.form_submit_button("Add Food / Daily Expense", type="primary")
                payload = {
                    "category_group": "food",
                    "subcategory": subcat,
                    "item_name": item_name,
                    "amount": amount,
                    "planned_date": pdate.isoformat(),
                    "price_source": "user_entered",
                    "notes": notes,
                }
            elif cg == "activity":
                a1, a2, a3 = st.columns(3)
                item_name = a1.text_input("Attraction / Activity Name *", placeholder="e.g. Amer Fort Entry")
                location = a2.text_input("Location", placeholder="e.g. Amer, Jaipur")
                subcat = a3.selectbox("Activity Type", ACTIVITY_SUBCATEGORIES)
                b1, b2, b3 = st.columns(3)
                entry_fee = b1.number_input(f"Entry Fee ({sym})", min_value=0.0, value=0.0, step=50.0)
                act_cost = b2.number_input(f"Activity / Guide Cost ({sym})", min_value=0.0, value=0.0, step=50.0)
                pdate = b3.date_input("Planned Date", value=date.today())
                c1, c2 = st.columns(2)
                price_src = c1.selectbox("Fee Source", ["user_entered", "api_sourced"])
                notes = c2.text_input("Notes (optional)")
                submitted = st.form_submit_button("Add Activity / Attraction", type="primary")
                payload = {
                    "category_group": "activity",
                    "subcategory": subcat,
                    "item_name": item_name,
                    "location": location,
                    "amount": float(entry_fee) + float(act_cost),
                    "planned_date": pdate.isoformat(),
                    "price_source": price_src,
                    "notes": notes,
                }
            else:
                x1, x2, x3 = st.columns(3)
                subcat = x1.selectbox("Expense Type", ADDITIONAL_SUBCATEGORIES)
                item_name = x2.text_input("Description *", placeholder="e.g. Emergency Medical Reserve")
                amount = x3.number_input(f"Amount ({sym}) *", min_value=0.0, value=0.0, step=100.0)
                notes = st.text_input("Notes (optional)")
                submitted = st.form_submit_button("Add Additional Expense", type="primary")
                payload = {
                    "category_group": "additional",
                    "subcategory": subcat,
                    "item_name": item_name,
                    "amount": amount,
                    "price_source": "user_entered",
                    "notes": notes,
                }

        if submitted:
            try:
                client.post(f"/api/budgets/{budget['id']}/planned-expenses", payload)
                st.success("Planned item saved to database.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        st.markdown("##### Saved Planned Cost Items")
        planned_items = budget["planned_expenses"]
        if not planned_items:
            st.info("No planned expense items added yet.")
        else:
            p_df = pd.DataFrame([
                {
                    "ID": p["id"],
                    "Category": CATEGORY_GROUPS.get(p["category_group"], p["category_group"]),
                    "Type": p["subcategory"],
                    "Item": p["item_name"],
                    "Location": p["location"] or "—",
                    "Details": (
                        f"{p['num_rooms']} rm × {p['nights']} nt @ {sym}{p['cost_per_night']:,.0f}"
                        if p["category_group"] == "accommodation" and p["cost_per_night"] > 0
                        else (p["planned_date"] or "—")
                    ),
                    "Amount": f"{sym}{p['amount']:,.2f}",
                    "Source": "User-entered" if p["price_source"] == "user_entered" else "API-sourced",
                }
                for p in planned_items
            ])
            st.dataframe(p_df, hide_index=True, use_container_width=True)

            del_col1, del_col2 = st.columns([3, 1])
            p_ids = [p["id"] for p in planned_items]
            p_map = {p["id"]: f"#{p['id']} · {p['item_name']} ({sym}{p['amount']:,.2f})" for p in planned_items}
            pick_p = del_col1.selectbox("Select planned item to remove", p_ids, format_func=p_map.get, key="del_planned_sel")
            if del_col2.button("Delete Planned Item", use_container_width=True):
                try:
                    client.delete(f"/api/planned-expenses/{pick_p}")
                    st.success("Planned item deleted.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

    # ── Step H: Actual Expense Tracker ─────────────────────────────────────────
    with tab_actual:
        st.markdown("##### Log Actual Expense")
        with st.form(f"add_actual_{budget['id']}", clear_on_submit=True):
            a1, a2, a3 = st.columns(3)
            exp_name = a1.text_input("Expense Name *", placeholder="e.g. Auto to Hawa Mahal")
            exp_cat = a2.selectbox(
                "Category *",
                list(CATEGORY_GROUPS.keys()),
                format_func=CATEGORY_GROUPS.get,
            )
            exp_amt = a3.number_input(f"Amount ({sym}) *", min_value=0.0, value=0.0, step=50.0)

            b1, b2, b3 = st.columns(3)
            exp_date = b1.date_input("Expense Date *", value=date.today())
            exp_pay = b2.selectbox("Payment Method", PAYMENT_METHODS)
            exp_notes = b3.text_input("Notes (optional)")

            add_act_btn = st.form_submit_button("Record Actual Expense", type="primary")

        if add_act_btn:
            try:
                client.post(
                    f"/api/budgets/{budget['id']}/actual-expenses",
                    {
                        "expense_name": exp_name,
                        "category_group": exp_cat,
                        "amount": float(exp_amt),
                        "expense_date": exp_date.isoformat(),
                        "payment_method": exp_pay,
                        "notes": exp_notes,
                    },
                )
                st.success("Actual expense recorded.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        st.markdown("##### Expense History & Filters")
        fc1, fc2 = st.columns(2)
        filt_cat = fc1.selectbox(
            "Filter by Category",
            [""] + list(CATEGORY_GROUPS.keys()),
            format_func=lambda k: "All Categories" if k == "" else CATEGORY_GROUPS[k],
            key="act_filt_cat",
        )
        filt_pay = fc2.selectbox(
            "Filter by Payment Method",
            [""] + PAYMENT_METHODS,
            format_func=lambda p: "All Payment Methods" if p == "" else p,
            key="act_filt_pay",
        )

        try:
            actual_items = client.get(
                f"/api/budgets/{budget['id']}/actual-expenses",
                params={k: v for k, v in {"category_group": filt_cat, "payment_method": filt_pay}.items() if v},
            )
        except ApiError as exc:
            st.error(str(exc))
            actual_items = []

        if not actual_items:
            st.info("No actual expenses match the current filter.")
        else:
            a_df = pd.DataFrame([
                {
                    "ID": a["id"],
                    "Date": a["expense_date"],
                    "Expense": a["expense_name"],
                    "Category": CATEGORY_GROUPS.get(a["category_group"], a["category_group"]),
                    "Amount": f"{sym}{a['amount']:,.2f}",
                    "Payment": a["payment_method"],
                    "Notes": a["notes"] or "—",
                }
                for a in actual_items
            ])
            st.dataframe(a_df, hide_index=True, use_container_width=True)

            st.markdown("##### Edit or Delete Recorded Expense")
            a_ids = [a["id"] for a in actual_items]
            a_map = {a["id"]: f"#{a['id']} · {a['expense_name']} ({sym}{a['amount']:,.2f} on {a['expense_date']})" for a in actual_items}
            sel_a_id = st.selectbox("Select expense", a_ids, format_func=a_map.get, key="edit_act_sel")
            sel_a = next(a for a in actual_items if a["id"] == sel_a_id)

            with st.form(f"edit_actual_form_{sel_a_id}"):
                ea1, ea2, ea3 = st.columns(3)
                e_name = ea1.text_input("Expense Name", value=sel_a["expense_name"])
                e_cat = ea2.selectbox(
                    "Category",
                    list(CATEGORY_GROUPS.keys()),
                    index=list(CATEGORY_GROUPS.keys()).index(sel_a["category_group"]),
                    format_func=CATEGORY_GROUPS.get,
                )
                e_amt = ea3.number_input(f"Amount ({sym})", min_value=0.01, value=float(sel_a["amount"]), step=50.0)
                eb1, eb2, eb3 = st.columns(3)
                e_date = eb1.date_input("Date", value=date.fromisoformat(sel_a["expense_date"]))
                e_pay = eb2.selectbox(
                    "Payment Method",
                    PAYMENT_METHODS,
                    index=PAYMENT_METHODS.index(sel_a["payment_method"]) if sel_a["payment_method"] in PAYMENT_METHODS else 0,
                )
                e_notes = eb3.text_input("Notes", value=sel_a["notes"])
                upd_btn = st.form_submit_button("Update Expense", type="primary")

            if upd_btn:
                try:
                    client.put(
                        f"/api/actual-expenses/{sel_a_id}",
                        {
                            "expense_name": e_name,
                            "category_group": e_cat,
                            "amount": float(e_amt),
                            "expense_date": e_date.isoformat(),
                            "payment_method": e_pay,
                            "notes": e_notes,
                        },
                    )
                    st.success("Expense updated.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

            if st.button("🗑️ Delete Selected Expense", key=f"del_act_{sel_a_id}"):
                try:
                    client.delete(f"/api/actual-expenses/{sel_a_id}")
                    st.success("Expense deleted.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

        st.markdown("##### Planned vs Actual Comparison")
        comp_df = pd.DataFrame([
            {
                "Category": row["category"],
                f"Planned ({sym})": row["planned"],
                f"Actual ({sym})": row["actual"],
                f"Variance ({sym})": row["difference"],
            }
            for row in summary["category_comparison"]
        ])
        st.dataframe(comp_df, hide_index=True, use_container_width=True)

    # ── Step I: Real Data Visualizations ───────────────────────────────────────
    with tab_charts:
        comp_rows = summary["category_comparison"]
        has_planned = any(r["planned"] > 0 for r in comp_rows)
        has_actual = any(r["actual"] > 0 for r in comp_rows)

        if not has_planned and not has_actual:
            st.info("Add planned costs or actual expenses to generate budget charts.")
            return

        c_left, c_right = st.columns(2, gap="large")
        with c_left:
            st.markdown("**Planned vs Actual by Category**")
            melted = []
            for r in comp_rows:
                melted.append({"Category": r["category"], "Type": "Planned", "Amount": r["planned"]})
                melted.append({"Category": r["category"], "Type": "Actual", "Amount": r["actual"]})
            pv_df = pd.DataFrame(melted)
            chart_pv = (
                alt.Chart(pv_df)
                .mark_bar(cornerRadiusEnd=4)
                .encode(
                    x=alt.X("Category:N", title=None),
                    xOffset="Type:N",
                    y=alt.Y("Amount:Q", title=f"Amount ({sym})"),
                    color=alt.Color("Type:N", scale=alt.Scale(domain=["Planned", "Actual"], range=["#0E7C86", "#7C5CBF"])),
                    tooltip=["Category", "Type", alt.Tooltip("Amount:Q", format=",.2f")],
                )
                .properties(height=300)
            )
            st.altair_chart(chart_pv, use_container_width=True)

        with c_right:
            st.markdown("**Expense Distribution by Category**")
            dist_source = [
                {"Category": r["category"], "Amount": r["actual"] if has_actual else r["planned"]}
                for r in comp_rows
                if (r["actual"] if has_actual else r["planned"]) > 0
            ]
            if dist_source:
                dist_df = pd.DataFrame(dist_source)
                donut = (
                    alt.Chart(dist_df)
                    .mark_arc(innerRadius=55)
                    .encode(
                        theta=alt.Theta("Amount:Q"),
                        color=alt.Color("Category:N"),
                        tooltip=["Category", alt.Tooltip("Amount:Q", format=",.2f")],
                    )
                    .properties(height=300)
                )
                st.altair_chart(donut, use_container_width=True)
                st.caption("Showing actual spending distribution." if has_actual else "Showing planned spending distribution (no actual expenses yet).")

        st.markdown("**Daily Actual Expenditure**")
        daily = summary["daily_expenditure"]
        if not daily:
            st.info("No dated actual expenses recorded yet.")
        else:
            d_df = pd.DataFrame(daily)
            daily_chart = (
                alt.Chart(d_df)
                .mark_bar(color="#2E9E6B", cornerRadiusEnd=4)
                .encode(
                    x=alt.X("date:N", title="Date"),
                    y=alt.Y("amount:Q", title=f"Spent ({sym})"),
                    tooltip=["date", alt.Tooltip("amount:Q", format=",.2f")],
                )
                .properties(height=240)
            )
            st.altair_chart(daily_chart, use_container_width=True)

