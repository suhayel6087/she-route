"""Theme CSS and clean HTML helpers for SHE-Route."""
from __future__ import annotations

import streamlit as st

SAFE, CAUTION, RISK, TEAL, PURPLE = "#2E9E6B", "#E8A317", "#D64550", "#0E7C86", "#7C5CBF"

CSS = """
<style>
.block-container {padding-top: 1.2rem; max-width: 1450px;}
.she-header {
    background: linear-gradient(120deg, #0E7C86 0%, #7C5CBF 100%);
    color: #fff;
    padding: 1.2rem 1.6rem;
    border-radius: 16px;
    margin-bottom: 1.2rem;
    box-shadow: 0 4px 15px rgba(14, 124, 134, 0.15);
}
.she-header h1 {color: #fff; margin: 0; font-size: 1.75rem; font-weight: 750; padding: 0;}
.she-header p {margin: .3rem 0 0; opacity: .94; font-size: .98rem;}
.badge {
    display: inline-block;
    padding: .16rem .65rem;
    border-radius: 999px;
    font-size: .78rem;
    font-weight: 600;
    color: #fff;
    white-space: nowrap;
}
.she-card {
    background: #fff;
    border-radius: 12px;
    padding: 0.9rem 1.1rem;
    border: 1px solid rgba(43, 42, 58, 0.08);
    box-shadow: 0 2px 6px rgba(60, 40, 100, 0.05);
    margin-bottom: 0.6rem;
}
.legend span {margin-right: 1rem; font-size: .85rem; white-space: nowrap;}
.dot {display: inline-block; width: 11px; height: 11px; border-radius: 50%; margin-right: .35rem; vertical-align: middle;}
[data-testid="stMetric"] {
    background: #fff;
    padding: .75rem .95rem;
    border-radius: 12px;
    border: 1px solid rgba(0, 0, 0, 0.05);
    box-shadow: 0 2px 6px rgba(60, 40, 100, .06);
}
[data-testid="stMetricValue"] {font-size: 1.45rem !important; font-weight: 700;}
@media (max-width: 768px) {
    .block-container {padding: 0.7rem 0.65rem 2rem !important;}
    .she-header {padding: 0.9rem 1rem; border-radius: 12px;}
    .she-header h1 {font-size: 1.3rem;}
    .she-header p {font-size: 0.88rem;}
    [data-testid="stHorizontalBlock"] {flex-wrap: wrap !important; gap: 0.5rem !important;}
    [data-testid="stHorizontalBlock"] > div {min-width: 100% !important; flex: 1 1 100% !important;}
    .stButton > button, .stLinkButton > a {min-height: 2.6rem !important; width: 100% !important;}
    [data-testid="stMetricValue"] {font-size: 1.2rem !important;}
    .legend {display: flex; flex-wrap: wrap; gap: 0.35rem 0.7rem;}
}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def page_header(title: str, subtitle: str) -> None:
    st.markdown(f'<div class="she-header"><h1>{title}</h1><p>{subtitle}</p></div>', unsafe_allow_html=True)


def badge(text: str, color: str) -> str:
    return f'<span class="badge" style="background:{color}">{text}</span>'


def safety_band(score: float | None) -> tuple[str, str]:
    if score is None:
        return "Insufficient data", "#6B6880"
    if score >= 75:
        return "Higher evidence support", SAFE
    if score >= 50:
        return "Moderate evidence support", CAUTION
    return "Lower evidence support / Caution", RISK


def safety_badge(score: float | None) -> str:
    label, color = safety_band(score)
    return badge(f"{label} · {score:.0f}/100" if score is not None else label, color)


def legend_html(items: list[tuple[str, str]]) -> str:
    return '<div class="legend">' + "".join(
        f'<span><i class="dot" style="background:{c}"></i>{t}</span>' for t, c in items
    ) + "</div>"


def render_safestay_panel(assessment: dict) -> None:
    """Render an honest, evidence-based SafeStay accommodation assessment card."""
    if not assessment:
        return
    sec = assessment.get("security_and_reception") or {}
    fac = assessment.get("surrounding_facilities") or {}
    tr = assessment.get("transport_accessibility") or {}
    rev = assessment.get("reviews_and_community") or {}
    d_status = str(assessment.get("data_status") or "unavailable").lower()
    st_color = SAFE if d_status == "live" else ("#2F6FDE" if d_status == "cached" else (CAUTION if d_status == "partial" else RISK))

    with st.container(border=True):
        st.markdown(
            f"##### 🛡️ SafeStay Evidence Assessment: **{assessment.get('stay_name', 'Accommodation')}** &nbsp; "
            + badge(d_status.upper(), st_color),
            unsafe_allow_html=True,
        )
        if assessment.get("address"):
            st.caption(f"📍 {assessment['address']}")
        st.caption(
            f"Search Radius: **{assessment.get('radius_m', 1500)} m** · "
            f"Last Checked: `{str(assessment.get('retrieved_at') or '')[:19]} UTC` · "
            f"Sources: {', '.join(assessment.get('data_sources') or ['OpenStreetMap'])}"
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Police Nearby", fac.get("police_count", 0))
        m2.metric("Hospitals / Clinics", fac.get("hospital_count", 0))
        m3.metric("Pharmacies", fac.get("pharmacy_count", 0))
        m4.metric("Transit Stops", fac.get("transit_count", 0))

        c_sec, c_tr = st.columns(2)
        with c_sec:
            st.markdown("**🔒 Reception, Security & Connectivity (OSM Evidence)**")
            st.markdown(
                f"- **24/7 Reception:** {sec.get('reception_24_7_evidence', 'Not listed')}\n"
                f"- **Listed Hours:** {sec.get('opening_hours', 'Not listed')}\n"
                f"- **Phone:** {sec.get('phone', 'Not listed')} · **Wi-Fi Tag:** {sec.get('internet_access', 'Not listed')}\n"
                f"- **Wheelchair Tag:** {sec.get('wheelchair', 'Not listed')}\n"
                f"- **Street Lighting (`lit`):** {sec.get('lighting_summary', 'Unavailable')}"
            )
            if sec.get("requirement_checks"):
                st.markdown("**Personal Requirement Checks:**")
                for chk in sec["requirement_checks"]:
                    ico = "✅" if chk["status"] == "supported" else ("⚠️" if chk["status"] == "not_supported" else "â“")
                    st.caption(f"{ico} **{chk['requirement']}** — {chk['detail']}")

        with c_tr:
            st.markdown("**ðŸš‰ Transport Accessibility & Nearest Help**")
            st.markdown(f"- **Transit Access:** {tr.get('summary', 'Unavailable')}")
            for lbl, key in (
                ("Nearest Police", "nearest_police"),
                ("Nearest Hospital/Clinic", "nearest_hospital"),
                ("Nearest Pharmacy", "nearest_pharmacy"),
            ):
                item = fac.get(key)
                if item:
                    st.markdown(f"- **{lbl}:** {item['name']} (`{item['distance_m']} m`)")
                else:
                    st.markdown(f"- **{lbl}:** None retrieved in radius")

            st.markdown("**â­ Reviews & Community Reports**")
            st.caption(f"{rev.get('osm_listing_note', '')}")
            st.caption(f"Community Reports: **{rev.get('verified_reports_count', 0)} verified**, **{rev.get('pending_reports_count', 0)} pending review** — {rev.get('community_note', '')}")
            if rev.get("booking_url"):
                st.link_button("🔗 Inspect Property & Guest Reviews Externally", rev["booking_url"])

        missing = assessment.get("missing_information") or []
        if missing:
            with st.expander(f"â“ Missing / Unverified Information ({len(missing)})", expanded=True):
                for item in missing:
                    st.markdown(f"- {item}")

        st.caption(f"⚠️ {assessment.get('disclaimer', '')}")


def render_transport_verification_widget(
    client,
    trip_id: int,
    activity_id: int | None = None,
    existing_verif: dict | None = None,
    defaults: dict | None = None,
    key_suffix: str = "trip",
) -> None:
    """Reusable mobile-friendly Transport Verification Assistant form + 5-item checklist."""
    from core.constants import TRANSPORT_VERIFICATION_CHECKLIST, VERIFICATION_TRANSPORT_TYPES
    from services.api_client import ApiError

    cur = existing_verif or {}
    defs = defaults or {}
    st_val = cur.get("verification_status", "pending")
    badge_color = SAFE if st_val == "checklist_completed" else (RISK if st_val == "discrepancy_flagged" else CAUTION)
    st.markdown(
        "**ðŸš• Transport Verification Assistant** &nbsp; "
        + badge(st_val.replace("_", " ").upper(), badge_color)
        + " &nbsp; "
        + badge("USER-ENTERED / UNVERIFIED", "#6B6880"),
        unsafe_allow_html=True,
    )
    st.caption(cur.get("verification_source_note") or "Details recorded here are user-entered unless confirmed by a real transport provider integration.")

    def_type = cur.get("transport_type") or defs.get("transport_type") or "Taxi / Cab"
    if def_type not in VERIFICATION_TRANSPORT_TYPES:
        def_type = "Other"

    with st.form(f"tr_verif_form_{key_suffix}_{trip_id}_{activity_id or 0}"):
        r1c1, r1c2, r1c3 = st.columns(3)
        t_type = r1c1.selectbox(
            "Transport Type",
            VERIFICATION_TRANSPORT_TYPES,
            index=VERIFICATION_TRANSPORT_TYPES.index(def_type),
        )
        provider = r1c2.text_input("Provider / Operator", value=cur.get("provider_name") or defs.get("provider_name", ""), placeholder="e.g. IndiGo / IRCTC / Uber")
        booking_ref = r1c3.text_input("Booking Reference / PNR", value=cur.get("booking_reference", ""), placeholder="Optional PNR or booking ID")

        r2c1, r2c2 = st.columns(2)
        pickup = r2c1.text_input("Pickup Location", value=cur.get("pickup_location") or defs.get("pickup_location", ""))
        dropoff = r2c2.text_input("Drop-off Location", value=cur.get("dropoff_location") or defs.get("dropoff_location", ""))

        r3c1, r3c2 = st.columns(2)
        sched_dep = r3c1.text_input("Scheduled Departure", value=cur.get("scheduled_departure") or defs.get("scheduled_departure", ""), placeholder="e.g. 2026-12-03 08:30")
        sched_arr = r3c2.text_input("Scheduled Arrival", value=cur.get("scheduled_arrival") or defs.get("scheduled_arrival", ""), placeholder="e.g. 2026-12-03 11:00")

        r4c1, r4c2, r4c3 = st.columns(3)
        veh_reg = r4c1.text_input("Vehicle Registration #", value=cur.get("vehicle_registration", ""), placeholder="If cab/rental")
        drv_name = r4c2.text_input("Driver Name", value=cur.get("driver_name", ""), placeholder="If supplied")
        drv_contact = r4c3.text_input("Driver Contact", value=cur.get("driver_contact", ""), placeholder="If supplied")

        notes = st.text_input("Booking / Boarding Notes", value=cur.get("booking_notes", ""))

        st.markdown("**Pre-Boarding Verification Checklist**")
        chk_state = cur.get("checklist") or {}
        new_chk = {}
        for c_key, c_lbl in TRANSPORT_VERIFICATION_CHECKLIST:
            new_chk[c_key] = st.checkbox(c_lbl, value=bool(chk_state.get(c_key, False)), key=f"chk_{c_key}_{key_suffix}_{trip_id}_{activity_id or 0}")

        bc1, bc2 = st.columns(2)
        save_btn = bc1.form_submit_button("ðŸ’¾ Save Transport Verification", type="primary", use_container_width=True)
        flag_btn = bc2.form_submit_button("⚠️ Flag Discrepancy", use_container_width=True)

        if save_btn or flag_btn:
            payload = {
                "id": cur.get("id"),
                "trip_id": trip_id,
                "activity_id": activity_id,
                "transport_type": t_type,
                "provider_name": provider,
                "booking_reference": booking_ref,
                "pickup_location": pickup,
                "pickup_lat": cur.get("pickup_lat") if cur.get("pickup_lat") is not None else defs.get("pickup_lat"),
                "pickup_lon": cur.get("pickup_lon") if cur.get("pickup_lon") is not None else defs.get("pickup_lon"),
                "dropoff_location": dropoff,
                "dropoff_lat": cur.get("dropoff_lat") if cur.get("dropoff_lat") is not None else defs.get("dropoff_lat"),
                "dropoff_lon": cur.get("dropoff_lon") if cur.get("dropoff_lon") is not None else defs.get("dropoff_lon"),
                "scheduled_departure": sched_dep,
                "scheduled_arrival": sched_arr,
                "vehicle_registration": veh_reg,
                "driver_name": drv_name,
                "driver_contact": drv_contact,
                "booking_notes": notes,
                "checklist": new_chk,
                "verification_status": "discrepancy_flagged" if flag_btn else "pending",
            }
            try:
                client.post(f"/api/trips/{trip_id}/transport-verifications", payload)
                st.success("Transport verification saved." if save_btn else "Discrepancy flagged — review safety options before boarding.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))


def render_safe_arrival_panel(client, arrival_data: dict, key_suffix: str = "trip") -> None:
    """Reusable mobile-friendly Safe Arrival evidence & arrival confirmation panel."""
    from services.api_client import ApiError

    if not arrival_data:
        return
    dest = arrival_data.get("destination") or {}
    eta = arrival_data.get("eta") or {}
    saf = arrival_data.get("nearby_safety") or {}
    lit = arrival_data.get("final_segment_lighting") or {}
    conf = arrival_data.get("arrival_confirmation") or {}

    arr_st = conf.get("arrival_status", "awaiting_arrival")
    st_color = SAFE if arr_st == "arrived_confirmed" else (RISK if arr_st == "delayed_or_assisted" else "#2F6FDE")

    with st.container(border=True):
        st.markdown(
            f"##### ðŸ Safe Arrival: **{dest.get('name', 'Destination')}** &nbsp; "
            + badge(arr_st.replace("_", " ").upper(), st_color),
            unsafe_allow_html=True,
        )
        st.caption(
            f"Expected Arrival: **{eta.get('expected_arrival', 'Not specified')}** (`{eta.get('eta_source', 'unavailable')}`) · "
            f"Destination Hours: **{dest.get('opening_hours', 'Unverified')}** ({dest.get('hours_source', 'Unverified')})"
        )
        if eta.get("route_distance_km") is not None:
            st.caption(
                f"Estimated Road Leg: **{eta['route_distance_km']} km** · ~**{eta['estimated_duration_min']} min**"
                + (" *(Cached OSRM route)*" if eta.get("route_is_cached") else " *(OSRM estimate)*")
            )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Police Nearby", len(saf.get("police_stations", [])))
        m2.metric("Hospitals / Clinics", len(saf.get("hospitals", [])))
        m3.metric("Pharmacies", len(saf.get("pharmacies", [])))
        m4.metric("Transit & Assist", len(saf.get("public_transport", [])) + len(saf.get("assistance_centres", [])))

        st.markdown(f"- **Final Walking Segment Lighting (`lit`):** {lit.get('summary', 'Unavailable')}")
        st.caption(
            f"Nearby Facility Data Status: `{str(saf.get('data_status', 'unavailable')).upper()}` · Radius: `{saf.get('radius_m', 1200)} m` · "
            f"Retrieved: `{str(saf.get('retrieved_at') or '')[:19]} UTC`"
        )

        for w in arrival_data.get("warnings") or []:
            st.warning(f"⚠️ {w}")

        note_val = st.text_input(
            "Arrival Confirmation Note (optional)",
            value=conf.get("confirmation_note", ""),
            key=f"arr_note_{key_suffix}_{arrival_data['trip_id']}_{arrival_data.get('activity_id') or 0}",
            placeholder="e.g. Checked in safely / waiting at platform 2",
        )
        ab1, ab2 = st.columns(2)
        if ab1.button("✅ Confirm Safe Arrival", key=f"btn_arr_ok_{key_suffix}_{arrival_data['trip_id']}_{arrival_data.get('activity_id') or 0}", type="primary", use_container_width=True):
            try:
                updated_conf = client.post(
                    "/api/safety/safe-arrival/confirm",
                    {
                        "trip_id": arrival_data["trip_id"],
                        "activity_id": arrival_data.get("activity_id"),
                        "destination_name": dest.get("name", ""),
                        "lat": dest.get("lat"),
                        "lon": dest.get("lon"),
                        "arrival_status": "arrived_confirmed",
                        "confirmation_note": note_val,
                        "expected_arrival": eta.get("expected_arrival", ""),
                        "estimated_duration_min": eta.get("estimated_duration_min"),
                    },
                )
                arrival_data["arrival_confirmation"] = updated_conf
                st.success(f"Safe Arrival confirmed at {updated_conf.get('confirmed_at', '')[:19]} UTC.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))
        if ab2.button("⚠️ Delayed / Need Assistance", key=f"btn_arr_del_{key_suffix}_{arrival_data['trip_id']}_{arrival_data.get('activity_id') or 0}", use_container_width=True):
            try:
                updated_conf = client.post(
                    "/api/safety/safe-arrival/confirm",
                    {
                        "trip_id": arrival_data["trip_id"],
                        "activity_id": arrival_data.get("activity_id"),
                        "destination_name": dest.get("name", ""),
                        "lat": dest.get("lat"),
                        "lon": dest.get("lon"),
                        "arrival_status": "delayed_or_assisted",
                        "confirmation_note": note_val,
                        "expected_arrival": eta.get("expected_arrival", ""),
                        "estimated_duration_min": eta.get("estimated_duration_min"),
                    },
                )
                arrival_data["arrival_confirmation"] = updated_conf
                st.warning("Arrival flagged as delayed/needs assistance. Inspect SafeZones or trusted contacts.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        st.caption(f"ℹ️ {arrival_data.get('disclaimer', '')}")


def render_guardian_share_public_view(client, share_token: str) -> None:
    """Render read-only tokenized Guardian share page for trusted contacts."""
    from services.api_client import ApiError

    st.markdown("## 🛡️ SHE-Route Trusted Contact Live Share (Read-Only)")
    try:
        shared = client.get(f"/api/guardian/share/{share_token}")
    except ApiError as exc:
        st.error(f"Share link unavailable: {exc}")
        return

    st.caption(f"ℹ️ {shared.get('capability_note', '')}")
    prog = shared.get("progress") or {}
    st_val = str(shared.get("status") or "active")
    st_color = SAFE if st_val in ("active", "completed") else (RISK if st_val == "stopped" else CAUTION)

    with st.container(border=True):
        st.markdown(
            f"**Traveler:** {shared.get('traveler_name', 'SHE-Route Traveler')} &nbsp; "
            + badge(st_val.upper(), st_color),
            unsafe_allow_html=True,
        )
        st.markdown(f"**Session:** {shared.get('session_label', '')}")
        st.caption(
            f"Route: {shared.get('origin_name') or 'Not shared'} -> {shared.get('destination_name') or 'Not shared'} · "
            f"Link Expires: `{str(shared.get('share_expires_at') or '')[:19]} UTC`"
        )
        m1, m2, m3 = st.columns(3)
        m1.metric("Last Check-In", str(shared.get("last_checkin_at") or "None")[:19].replace("T", " "))
        m2.metric("Next Due", str(shared.get("next_checkin_due_at") or "N/A")[:19].replace("T", " "))
        m3.metric(
            "Remaining (Est.)",
            f"{prog['remaining_direct_km']} km" if prog.get("remaining_direct_km") is not None else "Unavailable",
        )
        if prog.get("is_checkin_overdue"):
            st.error(f"🚨 Check-in overdue by {prog.get('overdue_minutes', 0)} min.")

        last_loc = shared.get("last_location")
        if last_loc and last_loc.get("lat") is not None and last_loc.get("lon") is not None:
            lat_f, lon_f = float(last_loc["lat"]), float(last_loc["lon"])
            osm_url = f"https://www.openstreetmap.org/?mlat={lat_f:.5f}&mlon={lon_f:.5f}#map=16/{lat_f:.5f}/{lon_f:.5f}"
            st.info(
                f"📍 Last reported coordinates: `{lat_f:.5f}, {lon_f:.5f}` "
                f"({last_loc.get('label') or 'Reported point'}) · Updated `{str(last_loc.get('updated_at') or '')[:19]} UTC` · "
                f"[Open in OpenStreetMap]({osm_url})"
            )
        elif not (shared.get("privacy_applied") or {}).get("live_coordinates_shared", False):
            st.caption("🔒 Live coordinates are withheld by the traveler's privacy settings.")

        escs = shared.get("escalations") or []
        if escs:
            st.markdown("**⚠️ Guardian Escalations**")
            for esc in escs:
                st.warning(f"`{esc['escalation_type']}` ({esc['created_at'][:19]}): {esc['message']}")


def render_guardian_panel(
    client,
    trip_id: int | None = None,
    src_pt: dict | None = None,
    dst_pt: dict | None = None,
    route_coords: list | None = None,
    key_suffix: str = "map",
) -> None:
    """Mobile-friendly Journey Guardian controls, timed check-ins, and revocable share links."""
    from core.constants import SAFE_CHECKIN_INTERVALS
    from services.api_client import ApiError

    try:
        params = {"trip_id": trip_id} if trip_id is not None else None
        gstate = client.get("/api/guardian/state", params=params)
    except ApiError as exc:
        st.error(f"Could not load Journey Guardian state: {exc}")
        return

    sess = gstate.get("active_session")
    sp = gstate.get("safety_profile") or {}
    contacts = sp.get("trusted_contacts") or []
    caps = gstate.get("platform_capabilities") or {}

    st.info(
        f"**Web Session Guardian Notice:** {caps.get('honesty_note', '')} "
        "Continuous locked-screen background GPS and automatic external SMS/push require future native Android & gateway services."
    )

    if not sess:
        with st.container(border=True):
            st.markdown("##### 🛡️ Start Journey Guardian Monitoring")
            if not contacts:
                st.warning(
                    "No trusted contacts configured in Personal Safety Profile yet. "
                    "You can start local timed check-ins now or add trusted contacts in **Notifications & Profile**."
                )

            live_contacts = [c for c in contacts if c.get("allow_live_location")]
            contact_labels = {
                f"{c['name']} ({c.get('relationship') or 'Trusted'})"
                + (" [Live OK]" if c.get("allow_live_location") else " [Live Off]"): int(c["id"])
                for c in contacts
            }
            default_labels = [
                lbl for lbl, cid in contact_labels.items()
                if any(int(c["id"]) == cid and c.get("allow_live_location") for c in contacts)
            ]

            c_top1, c_top2 = st.columns(2)
            def_interval = int(sp.get("checkin_interval_minutes") or 60)
            if def_interval not in SAFE_CHECKIN_INTERVALS:
                interval_opts = sorted(set(SAFE_CHECKIN_INTERVALS + [def_interval]))
            else:
                interval_opts = SAFE_CHECKIN_INTERVALS
            sel_interval = c_top1.selectbox(
                "Check-in Timer (minutes)",
                interval_opts,
                index=interval_opts.index(def_interval),
                key=f"g_int_{key_suffix}_{trip_id or 0}",
            )
            share_hours = c_top2.selectbox(
                "Trusted Share Link Expiry (hours)",
                [2, 6, 12, 24, 48],
                index=2,
                key=f"g_ttl_{key_suffix}_{trip_id or 0}",
            )
            sel_contact_labels = st.multiselect(
                "Authorize Trusted Contacts for Sharing",
                options=list(contact_labels.keys()),
                default=default_labels,
                key=f"g_contacts_{key_suffix}_{trip_id or 0}",
            )
            share_enabled = st.checkbox(
                "Share journey status with authorized contacts via revocable link",
                value=bool(sp.get("location_sharing_consent", False) and live_contacts),
                key=f"g_share_en_{key_suffix}_{trip_id or 0}",
            )
            explicit_consent = False
            if share_enabled and not sp.get("location_sharing_consent", False):
                explicit_consent = st.checkbox(
                    "I explicitly consent to temporary session location sharing (profile consent currently off)",
                    value=False,
                    key=f"g_exp_consent_{key_suffix}_{trip_id or 0}",
                )
            sess_label = st.text_input(
                "Guardian Session Label",
                value=f"{src_pt['name']} -> {dst_pt['name']}" if src_pt and dst_pt else "",
                placeholder="e.g. Evening cab to hotel / Station transfer",
                key=f"g_lbl_{key_suffix}_{trip_id or 0}",
            )
            if st.button("🛡️ Start Journey Guardian", type="primary", use_container_width=True, key=f"g_start_{key_suffix}_{trip_id or 0}"):
                sel_ids = [contact_labels[l] for l in sel_contact_labels]
                payload = {
                    "trip_id": trip_id,
                    "session_label": sess_label,
                    "origin_name": src_pt.get("name", "") if src_pt else "",
                    "origin_lat": src_pt.get("lat") if src_pt else None,
                    "origin_lon": src_pt.get("lon") if src_pt else None,
                    "destination_name": dst_pt.get("name", "") if dst_pt else "",
                    "destination_lat": dst_pt.get("lat") if dst_pt else None,
                    "destination_lon": dst_pt.get("lon") if dst_pt else None,
                    "route_coords": route_coords or [],
                    "checkin_interval_minutes": sel_interval,
                    "share_with_contacts": share_enabled,
                    "explicit_location_consent": explicit_consent,
                    "selected_contact_ids": sel_ids if share_enabled else [],
                    "create_share_link": share_enabled,
                    "share_expires_hours": share_hours,
                }
                try:
                    client.post("/api/guardian/sessions", payload, timeout=25)
                    st.success("Journey Guardian started.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
        return

    # ── Active / Paused Session View ──────────────────────────────────────────
    sid = int(sess["id"])
    prog = sess.get("progress") or {}
    st_val = sess.get("status", "active")
    st_color = SAFE if st_val == "active" else CAUTION

    if st_val == "paused":
        st.warning(
            "⏸️ **Guardian session is PAUSED** — timed check-ins are suspended "
            "and monitoring is not active. Use the ▶️ Resume button below to restart monitoring."
        )

    with st.container(border=True):
        st.markdown(
            f"##### 🛡️ {sess.get('session_label', 'Journey Guardian')} &nbsp; " + badge(st_val.upper(), st_color),
            unsafe_allow_html=True,
        )
        st.caption(
            f"Mode: `{sess.get('monitoring_mode', 'web_session_checkin')}` · "
            f"Check-in every `{sess.get('checkin_interval_minutes')} min` · "
            f"Next due: `{str(sess.get('next_checkin_due_at') or '')[:19]} UTC`"
        )

        gm1, gm2, gm3, gm4 = st.columns(4)
        gm1.metric(
            "Check-In Timer",
            "OVERDUE" if prog.get("is_checkin_overdue") else f"{prog.get('checkin_due_in_minutes', 0)} min",
        )
        gm2.metric(
            "Remaining (Est.)",
            f"{prog['remaining_direct_km']} km" if prog.get("remaining_direct_km") is not None else "N/A",
        )
        gm3.metric(
            "Est. ETA",
            f"~{prog['estimated_remaining_min']} min" if prog.get("estimated_remaining_min") is not None else "N/A",
        )
        gm4.metric("Check-Ins / Escalations", f"{len(sess.get('checkins', []))} / {len(sess.get('escalations', []))}")

        if prog.get("is_checkin_overdue"):
            st.error(
                f"🚨 Check-in is overdue by {prog.get('overdue_minutes', 0)} minutes! "
                "Internal escalation has been logged. Check in below if you are safe."
            )

        chk_note = st.text_input(
            "Quick Check-In Note (optional)",
            key=f"g_chk_note_{key_suffix}_{sid}",
            placeholder="e.g. Boarded verified cab / reached junction",
        )
        b1, b2, b3, b4 = st.columns(4)
        if b1.button("✅ Check In Safe", type="primary", use_container_width=True, key=f"g_chk_ok_{key_suffix}_{sid}"):
            try:
                client.post(f"/api/guardian/sessions/{sid}/checkin", {"status": "checked_in_safe", "note": chk_note})
                st.success("Checked in safe. Check-in timer reset.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        if b2.button("🆘 Need Assistance", use_container_width=True, key=f"g_chk_sos_{key_suffix}_{sid}"):
            try:
                client.post(f"/api/guardian/sessions/{sid}/checkin", {"status": "need_assistance", "note": chk_note})
                st.error("Internal assistance alert logged in database & notifications (external SMS/push requires gateway).")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        if st_val == "active":
            if b3.button("â¸ï¸ Pause", use_container_width=True, key=f"g_pause_{key_suffix}_{sid}"):
                try:
                    client.post(f"/api/guardian/sessions/{sid}/status", {"action": "pause"})
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
        else:
            if b3.button("▶️ Resume", use_container_width=True, key=f"g_resume_{key_suffix}_{sid}"):
                try:
                    client.post(f"/api/guardian/sessions/{sid}/status", {"action": "resume"})
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

        if b4.button("ðŸ Complete Trip", use_container_width=True, key=f"g_comp_{key_suffix}_{sid}"):
            try:
                client.post(
                    f"/api/guardian/sessions/{sid}/status",
                    {"action": "complete", "confirm_safe_arrival": True, "note": chk_note},
                )
                st.success("Journey Guardian completed and active share links automatically closed.")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

        # ── Manual / Checkpoint Position Update ───────────────────────────────
        with st.expander("📍 Update Position / Route Deviation Check", expanded=False):
            default_lat = sess.get("last_lat") if sess.get("last_lat") is not None else (src_pt.get("lat") if src_pt else 15.2993)
            default_lon = sess.get("last_lon") if sess.get("last_lon") is not None else (src_pt.get("lon") if src_pt else 74.1240)
            pc1, pc2, pc3 = st.columns(3)
            ping_lat = pc1.number_input("Latitude", value=float(default_lat), format="%.6f", key=f"g_plat_{key_suffix}_{sid}")
            ping_lon = pc2.number_input("Longitude", value=float(default_lon), format="%.6f", key=f"g_plon_{key_suffix}_{sid}")
            ping_lbl = pc3.text_input("Checkpoint Label", value=sess.get("last_location_label") or "", key=f"g_plbl_{key_suffix}_{sid}")
            if st.button("📍¡ Log Coordinate Update", use_container_width=True, key=f"g_ping_btn_{key_suffix}_{sid}"):
                try:
                    res = client.post(
                        f"/api/guardian/sessions/{sid}/ping",
                        {"lat": ping_lat, "lon": ping_lon, "location_label": ping_lbl, "source": "manual_update"},
                    )
                    p = res.get("ping") or {}
                    if p.get("is_route_deviation") or p.get("is_unexpected_stop"):
                        st.warning(
                            f"Alert logged — Deviation: {p.get('deviation_distance_m')} m · Stationary: {p.get('unexpected_stop_minutes')} min"
                        )
                    else:
                        st.success("Position updated in Guardian log.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

        # ── Tokenized Trusted-Contact Share Links ─────────────────────────────
        with st.expander("🔗 Trusted-Contact Share Links (Revocable & Expiring)", expanded=True):
            links = sess.get("share_links") or []
            active_links = [lk for lk in links if lk.get("is_active")]
            if not active_links:
                st.caption("No active share links for this session.")
            for lk in active_links:
                lc1, lc2, lc3 = st.columns([3, 1, 1])
                share_tok = lk["share_token"]
                lc1.markdown(f"**{lk.get('label') or 'Share Link'}** · Expires `{lk['expires_at'][:19]} UTC`")
                lc1.code(f"?guardian_share={share_tok}", language=None)
                if lc2.button("ðŸ‘ï¸ Preview", key=f"g_prev_{key_suffix}_{lk['id']}", use_container_width=True):
                    st.session_state[f"g_preview_tok_{sid}"] = share_tok
                if lc3.button("🚫 Revoke", key=f"g_rev_{key_suffix}_{lk['id']}", use_container_width=True):
                    try:
                        client.delete(f"/api/guardian/share-links/{lk['id']}")
                        st.session_state.pop(f"g_preview_tok_{sid}", None)
                        st.success("Share link revoked immediately.")
                        st.rerun()
                    except ApiError as exc:
                        st.error(str(exc))

            if st.button("➕ Create New Share Link (12h)", key=f"g_mk_link_{key_suffix}_{sid}"):
                try:
                    client.post(f"/api/guardian/sessions/{sid}/share-links", {"expires_hours": 12, "explicit_location_consent": True})
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))

            prev_tok = st.session_state.get(f"g_preview_tok_{sid}")
            if prev_tok:
                render_guardian_share_public_view(client, prev_tok)

        # ── Escalation & Stop Controls ────────────────────────────────────────
        escs = sess.get("escalations") or []
        if escs:
            with st.expander(f"⚠️ Historical Logged Escalations ({len(escs)})", expanded=False):
                for esc in escs:
                    st.info(
                        f"📋 [Historical Log] **{esc['escalation_type'].replace('_', ' ').title()}** (`{esc['created_at'][:19]} UTC`) — "
                        f"{esc['message']} *(Status: `{esc['delivery_status']}`)*"
                    )
        if st.button("â¹ï¸ Stop Guardian Monitoring", key=f"g_stop_{key_suffix}_{sid}"):
            try:
                client.post(f"/api/guardian/sessions/{sid}/status", {"action": "stop"})
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

