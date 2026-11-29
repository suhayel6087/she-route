"""Interactive Map, Unified Route Explorer, Nearby Places & Independent Women's Safety Intelligence."""
from __future__ import annotations

import hashlib
from urllib.parse import quote_plus

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from components.geo_widget import nominatim_picker
from components.styles import (
    badge,
    legend_html,
    page_header,
    render_guardian_panel,
    render_safe_arrival_panel,
    render_safestay_panel,
)
from core.constants import REPORT_STATUS_STYLE
from services.api_client import ApiClient, ApiError

ROUTE_COLOR = "#2F6FDE"

LAYER_STYLES = {
    "hotels": ("🏨 Hotels & Stays", "🏨", "#0D9488"),
    "attractions": ("🏛️ Tourist Attractions", "🏛️", "#7C5CBF"),
    "restaurants": ("🍽️ Restaurants & Cafes", "🍽️", "#D97706"),
    "hospitals": ("🏥 Hospitals & Clinics", "🏥", "#DC2626"),
    "pharmacies": ("💊 Pharmacies", "💊", "#16A34A"),
    "police": ("🚓 Police Stations", "🚓", "#2563EB"),
    "transit": ("🚉 Public Transport", "🚉", "#0891B2"),
    "reports": ("💬 Community Reports", "💬", "#E8A317"),
}

DEFAULT_LAYER_STATE = {
    "hotels": False,
    "attractions": True,
    "restaurants": False,
    "hospitals": False,
    "pharmacies": False,
    "police": True,
    "transit": False,
    "reports": True,
}


def _sanitize_coords(raw_coords: list | None) -> list[list[float]]:
    """Return validated [lat, lon] float pairs suitable for Folium PolyLine."""
    clean: list[list[float]] = []
    for pt in raw_coords or []:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            continue
        try:
            lat_f, lon_f = float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            continue
        if -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0:
            clean.append([lat_f, lon_f])
    return clean


def _build_map(
    recommended_route: dict | None,
    src_pt: dict | None,
    dst_pt: dict | None,
    safety_ctx: dict | None,
    itinerary_activities: list[dict] | None,
    activity_legs: list[dict] | None,
    layer_toggles: dict[str, bool] | None = None,
    discovery_places: dict | None = None,
    highlighted_place: dict | None = None,
) -> folium.Map:
    """Build the interactive OpenStreetMap folium map with full-journey framing and toggleable categories."""
    layers = {**DEFAULT_LAYER_STATE, **(layer_toggles or {})}
    route_coords = _sanitize_coords((recommended_route or {}).get("coords"))

    if highlighted_place and highlighted_place.get("lat") is not None and highlighted_place.get("lon") is not None:
        center = [float(highlighted_place["lat"]), float(highlighted_place["lon"])]
        zoom = 15
    elif len(route_coords) >= 2:
        center = route_coords[len(route_coords) // 2]
        zoom = 10
    elif dst_pt:
        center = [float(dst_pt["lat"]), float(dst_pt["lon"])]
        zoom = 13
    elif src_pt:
        center = [float(src_pt["lat"]), float(src_pt["lon"])]
        zoom = 13
    else:
        center = [20.0, 0.0]
        zoom = 2

    m = folium.Map(location=center, zoom_start=zoom, tiles="OpenStreetMap", control_scale=True)
    all_coords: list[list[float]] = []

    if len(route_coords) >= 2:
        all_coords.extend(route_coords)
        fg_route = folium.FeatureGroup(name="Recommended Route", show=True)
        folium.PolyLine(
            route_coords,
            color=ROUTE_COLOR,
            weight=6,
            opacity=0.92,
            smooth_factor=1.0,
            tooltip=f"Recommended Route: {recommended_route['distance_km']} km, {recommended_route['duration_min']} min",
        ).add_to(fg_route)
        fg_route.add_to(m)

    if activity_legs:
        fg_legs = folium.FeatureGroup(name="Itinerary Stop-to-Stop Routes")
        for leg in activity_legs:
            if leg.get("coords"):
                folium.PolyLine(
                    leg["coords"],
                    color="#7C5CBF",
                    weight=4,
                    opacity=0.85,
                    dash_array="5 5",
                    tooltip=f"{leg['from_title']} → {leg['to_title']}: {leg['distance_km']} km, {leg['duration_min']} min",
                ).add_to(fg_legs)
        fg_legs.add_to(m)

    if src_pt:
        all_coords.append([float(src_pt["lat"]), float(src_pt["lon"])])
        folium.Marker(
            [float(src_pt["lat"]), float(src_pt["lon"])],
            icon=folium.Icon(color="green", icon="play"),
            tooltip=f"Origin: {src_pt['name']}",
        ).add_to(m)
    if dst_pt:
        all_coords.append([float(dst_pt["lat"]), float(dst_pt["lon"])])
        folium.Marker(
            [float(dst_pt["lat"]), float(dst_pt["lon"])],
            icon=folium.Icon(color="red", icon="flag"),
            tooltip=f"Destination: {dst_pt['name']}",
        ).add_to(m)

    if itinerary_activities:
        fg_itin = folium.FeatureGroup(name="Planned Itinerary Stops")
        for order_idx, act in enumerate(itinerary_activities, start=1):
            if act.get("lat") is None or act.get("lon") is None:
                continue
            alat, alon = float(act["lat"]), float(act["lon"])
            all_coords.append([alat, alon])
            day_num = act.get("day_number", 1)
            icon = folium.DivIcon(
                html=(
                    f'<div style="background:#7C5CBF;color:#fff;border:2px solid #fff;'
                    f'border-radius:14px;padding:1px 6px;font-size:11px;font-weight:700;'
                    f'white-space:nowrap;box-shadow:0 1px 4px rgba(0,0,0,.35)">'
                    f'D{day_num}·#{order_idx}</div>'
                ),
                icon_size=(46, 22),
                icon_anchor=(23, 11),
            )
            loc_txt = act.get("location_name") or "Location not specified"
            folium.Marker(
                [alat, alon],
                icon=icon,
                tooltip=f"Day {day_num} (#{order_idx}): {act['title']} — {loc_txt}",
                popup=folium.Popup(
                    f"<b>{act['title']}</b><br>Day {day_num} · Stop #{order_idx}<br>"
                    f"Time: {act.get('start_time', '')}–{act.get('end_time', '')}<br>Location: {loc_txt}",
                    max_width=250,
                ),
            ).add_to(fg_itin)
        fg_itin.add_to(m)

    def _add_emoji_markers(group_name: str, items: list[dict], emoji: str, color: str) -> None:
        if not items:
            return
        fg = folium.FeatureGroup(name=group_name)
        for item in items:
            if item.get("lat") is None or item.get("lon") is None:
                continue
            icon = folium.DivIcon(
                html=(
                    f'<div style="font-size:13px;background:#fff;border:2px solid {color};'
                    f'border-radius:50%;width:25px;height:25px;text-align:center;'
                    f'line-height:21px;box-shadow:0 1px 3px rgba(0,0,0,.3)">{emoji}</div>'
                ),
                icon_size=(25, 25),
                icon_anchor=(12, 12),
            )
            dist_txt = f"{item['distance_m']} m" if item.get("distance_m") is not None else (
                f"{item['distance_km']} km" if item.get("distance_km") is not None else "Nearby"
            )
            cat_txt = item.get("category") or item.get("accommodation_type") or item.get("cuisine") or group_name
            src_txt = item.get("source", "OpenStreetMap")
            folium.Marker(
                [float(item["lat"]), float(item["lon"])],
                icon=icon,
                tooltip=f"{item['name']} ({cat_txt}, {dist_txt})",
                popup=folium.Popup(
                    f"<b>{item['name']}</b><br>{cat_txt}<br>Distance: {dist_txt}<br><i>{src_txt}</i>",
                    max_width=250,
                ),
            ).add_to(fg)
        fg.add_to(m)

    # Safety facility layers
    if safety_ctx:
        if layers.get("police"):
            _add_emoji_markers("Police Stations", safety_ctx.get("police_stations", []), "🚓", "#2563EB")
        if layers.get("hospitals"):
            _add_emoji_markers("Hospitals & Clinics", safety_ctx.get("hospitals", []), "🏥", "#DC2626")
        if layers.get("pharmacies"):
            _add_emoji_markers("Pharmacies", safety_ctx.get("pharmacies", []), "💊", "#16A34A")
        if layers.get("transit"):
            _add_emoji_markers("Public Transport", safety_ctx.get("public_transport", []), "🚉", "#0891B2")

    # Place discovery layers
    places = discovery_places or {}
    if layers.get("hotels"):
        hotel_items = [h for h in places.get("hotels", []) if h.get("verified_property", True)]
        _add_emoji_markers("Hotels & Stays", hotel_items, "🏨", "#0D9488")
    if layers.get("restaurants"):
        _add_emoji_markers("Restaurants & Cafes", places.get("restaurants", []), "🍽️", "#D97706")
    if layers.get("attractions"):
        att_items = list(places.get("attractions", [])) + [
            a for a in (safety_ctx or {}).get("attractions", [])
            if a.get("name") not in {x.get("name") for x in places.get("attractions", [])}
        ]
        _add_emoji_markers("Tourist Attractions", att_items, "🏛️", "#7C5CBF")

    if safety_ctx and layers.get("reports"):
        fg_rep = folium.FeatureGroup(name="Community Reports")
        reps = safety_ctx.get("community_reports", {})
        rep_items = (
            list(reps.get("verified", [])) + list(reps.get("pending_unverified", []))
            if isinstance(reps, dict)
            else list(reps or [])
        )
        for rep in rep_items:
            rlat = rep.get("lat") if rep.get("lat") is not None else rep.get("latitude")
            rlon = rep.get("lon") if rep.get("lon") is not None else rep.get("longitude")
            if rlat is None or rlon is None:
                continue
            status = rep.get("status", "pending")
            _, color = REPORT_STATUS_STYLE.get(status, ("🟡", "#E8A317"))
            cat = rep.get("category", "report")
            loc_lbl = rep.get("location_name", "")
            desc = rep.get("description", "")
            folium.CircleMarker(
                [float(rlat), float(rlon)],
                radius=7,
                color="#fff",
                weight=1.5,
                fill=True,
                fill_color=color,
                fill_opacity=0.92,
                tooltip=f"{cat} ({status})",
                popup=folium.Popup(
                    f"<b>{cat}</b> ({status})<br>{loc_lbl}<br>{desc}",
                    max_width=250,
                ),
            ).add_to(fg_rep)
        fg_rep.add_to(m)

    if highlighted_place and highlighted_place.get("lat") is not None and highlighted_place.get("lon") is not None:
        hlat, hlon = float(highlighted_place["lat"]), float(highlighted_place["lon"])
        folium.Marker(
            [hlat, hlon],
            icon=folium.Icon(color="orange", icon="star"),
            tooltip=f"Selected: {highlighted_place['name']}",
            popup=folium.Popup(
                f"<b>{highlighted_place['name']}</b><br>{highlighted_place.get('category', 'Selected Place')}<br>"
                f"<i>{highlighted_place.get('source', 'OpenStreetMap')}</i>",
                max_width=250,
            ),
        ).add_to(m)

    folium.LayerControl(collapsed=True).add_to(m)
    if not highlighted_place and len(all_coords) >= 2:
        lats = [c[0] for c in all_coords]
        lons = [c[1] for c in all_coords]
        m.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(35, 35))
    return m


def _data_status_badge(status: str) -> str:
    if status in ("available", "live"):
        return badge("Live", "#2E9E6B")
    if status == "cached":
        return badge("Cached", "#2F6FDE")
    if status == "partial":
        return badge("Partial", "#E8A317")
    return badge("Unavailable", "#D64550")


def _build_extra_sample_points(itinerary_activities: list[dict] | None) -> list[dict]:
    """Compute a centroid hub for geocoded itinerary stops so corridor safety covers where the traveler actually stays/visits."""
    coords = [
        (float(a["lat"]), float(a["lon"]))
        for a in (itinerary_activities or [])
        if a.get("lat") is not None and a.get("lon") is not None
    ]
    if not coords:
        return []
    avg_lat = sum(c[0] for c in coords) / len(coords)
    avg_lon = sum(c[1] for c in coords) / len(coords)
    return [{"label": "Itinerary Hub", "lat": round(avg_lat, 5), "lon": round(avg_lon, 5)}]


def _fetch_routes_and_safety_staged(
    client: ApiClient,
    src_pt: dict,
    dst_pt: dict,
    corridor_radius: int,
    itinerary_activities: list[dict] | None = None,
) -> tuple[dict, dict | None]:
    """Run OSRM routing first, then safety evaluation separately so route display never blocks on Overpass."""
    with st.spinner("Loading Recommended Route via OpenStreetMap OSRM..."):
        route_res = client.get(
            "/api/geo/route",
            params={
                "src_lat": src_pt["lat"],
                "src_lon": src_pt["lon"],
                "dst_lat": dst_pt["lat"],
                "dst_lon": dst_pt["lon"],
                "radius_m": corridor_radius,
                "include_safety": "false",
            },
            timeout=20,
        )
    if not route_res.get("available"):
        try:
            ctx = client.get(
                "/api/geo/safety-intelligence",
                params={"lat": dst_pt["lat"], "lon": dst_pt["lon"], "radius_m": corridor_radius},
                timeout=22,
            )
        except ApiError:
            ctx = None
        return route_res, ctx

    extra_pts = _build_extra_sample_points(itinerary_activities)
    try:
        with st.spinner("Retrieving Women's Safety Intelligence (facilities, lighting & community reports)..."):
            full_res = client.post(
                "/api/geo/corridor-safety",
                {
                    "route_payload": route_res,
                    "radius_m": corridor_radius,
                    "include_attractions": True,
                    "extra_points": extra_pts,
                },
                timeout=30,
            )
        # Guarantee road geometry from stage 1 is preserved even if safety payload omits it
        if not _sanitize_coords(((full_res or {}).get("recommended_route") or {}).get("coords")):
            if isinstance(full_res, dict) and route_res.get("recommended_route"):
                full_res["recommended_route"] = route_res["recommended_route"]
        return full_res, (full_res or {}).get("safety_context")
    except ApiError as exc:
        ctx = dict(route_res.get("safety_context") or {})
        ctx["overpass_available"] = False
        ctx["facilities_available"] = False
        ctx["facility_lookup_status"] = "unavailable"
        ctx["overpass_error"] = f"Safety facility retrieval failed: {exc}"
        route_res["safety_context"] = ctx
        return route_res, ctx


def _load_places_for_target(
    client: ApiClient,
    dest_name: str,
    lat: float | None,
    lon: float | None,
    trip_id: int | None = None,
    dep_date: str = "",
    num_days: int = 3,
) -> dict:
    """Reuse saved Auto-Plan discovery records when present, else fetch cached/live places once via /api/geo/places."""
    if trip_id is not None:
        try:
            pb = client.get(f"/api/trips/{trip_id}/plan")
            if pb.get("has_auto_plan") and pb.get("plan"):
                pl = pb["plan"]
                hotels = [h for h in (pl.get("accommodation") or {}).get("options", []) if h.get("verified_property")]
                restaurants = (pl.get("dining") or {}).get("restaurants", [])
                attractions = pl.get("attractions", [])
                weather = pl.get("weather")
                if hotels or restaurants or attractions:
                    return {
                        "destination_name": dest_name,
                        "center": {"lat": lat, "lon": lon},
                        "source_status": pl.get("venue_source_status", "Saved Trip Auto-Plan"),
                        "overpass_error": pl.get("overpass_error"),
                        "hotels": hotels,
                        "restaurants": restaurants,
                        "attractions": attractions,
                        "last_checked_at": pl.get("generated_at"),
                        "weather": weather,
                    }
        except ApiError:
            pass

    if lat is None or lon is None:
        return {"hotels": [], "restaurants": [], "attractions": [], "source_status": "unavailable", "weather": None}

    try:
        with st.spinner("Loading nearby hotels, attractions, and restaurants..."):
            return client.get(
                "/api/geo/places",
                params={
                    "destination_name": dest_name,
                    "lat": lat,
                    "lon": lon,
                    "departure_date": dep_date,
                    "num_days": num_days,
                },
                timeout=22,
            )
    except ApiError as exc:
        return {
            "hotels": [],
            "restaurants": [],
            "attractions": [],
            "source_status": "unavailable",
            "overpass_error": str(exc),
            "weather": None,
        }


def _load_trip_onto_map(
    client: ApiClient,
    detail: dict,
    corridor_radius: int,
    attempt_geocode: bool = True,
) -> None:
    """Sync saved trip coordinates, unified Recommended Route, Safety Intelligence, and Nearby Places into session state."""
    trip_id = int(detail["id"])
    missing_trip_coords = (
        detail.get("origin_lat") is None
        or detail.get("origin_lon") is None
        or detail.get("destination_lat") is None
        or detail.get("destination_lon") is None
    )
    acts = (detail.get("itinerary") or {}).get("activities", [])
    missing_act_coords = any(a.get("lat") is None and (a.get("location_name") or "").strip() for a in acts)

    if attempt_geocode and (missing_trip_coords or missing_act_coords):
        try:
            with st.spinner("Resolving missing trip coordinates via OpenStreetMap Nominatim..."):
                detail = client.post(
                    f"/api/trips/{trip_id}/geocode",
                    {"include_activities": True, "force": False},
                    timeout=25,
                )
                st.session_state.map_geo_warnings = detail.get("geocoding_warnings", [])
        except ApiError as exc:
            st.session_state.map_geo_warnings = [f"Coordinate lookup timed out/failed: {exc}"]
    else:
        st.session_state.map_geo_warnings = []

    st.session_state.map_loaded_trip_detail = detail
    acts = (detail.get("itinerary") or {}).get("activities", [])
    st.session_state.map_itinerary_activities = acts
    st.session_state.pop("map_highlighted_place", None)
    st.session_state.pop("map_safestay_result", None)
    st.session_state.pop("map_safezone_data", None)
    st.session_state.pop("map_safe_arrival_data", None)

    if detail.get("origin_lat") is not None and detail.get("origin_lon") is not None:
        st.session_state.map_preselect_src = {
            "name": detail["origin_name"],
            "lat": float(detail["origin_lat"]),
            "lon": float(detail["origin_lon"]),
        }
    else:
        st.session_state.pop("map_preselect_src", None)

    if detail.get("destination_lat") is not None and detail.get("destination_lon") is not None:
        st.session_state.map_preselect_dst = {
            "name": detail["destination_name"],
            "lat": float(detail["destination_lat"]),
            "lon": float(detail["destination_lon"]),
        }
    else:
        st.session_state.pop("map_preselect_dst", None)

    st.session_state.map_synced_sig = (
        f"{trip_id}:{corridor_radius}:{len(acts)}:{sum(1 for a in acts if a.get('lat') is not None)}"
    )

    src_pt = st.session_state.get("map_preselect_src")
    dst_pt = st.session_state.get("map_preselect_dst")
    st.session_state.map_activity_legs = []

    if src_pt and dst_pt:
        st.session_state.map_route_sig = f"{src_pt['lat']}:{src_pt['lon']}->{dst_pt['lat']}:{dst_pt['lon']}:{corridor_radius}"
        try:
            res, ctx = _fetch_routes_and_safety_staged(client, src_pt, dst_pt, corridor_radius, itinerary_activities=acts)
            st.session_state.map_route_result = res
            if ctx is not None:
                st.session_state.map_area_safety = ctx
            else:
                st.session_state.pop("map_area_safety", None)
        except ApiError as exc:
            st.session_state.map_route_result = {"available": False, "error": str(exc)}
            try:
                st.session_state.map_area_safety = client.get(
                    "/api/geo/safety-intelligence",
                    params={"lat": dst_pt["lat"], "lon": dst_pt["lon"], "radius_m": corridor_radius},
                    timeout=20,
                )
            except ApiError:
                st.session_state.pop("map_area_safety", None)
    elif dst_pt or src_pt:
        target = dst_pt or src_pt
        st.session_state.pop("map_route_result", None)
        st.session_state.pop("map_route_sig", None)
        try:
            with st.spinner("Fetching Women's Safety Intelligence..."):
                ctx = client.get(
                    "/api/geo/safety-intelligence",
                    params={"lat": target["lat"], "lon": target["lon"], "radius_m": corridor_radius},
                    timeout=20,
                )
            st.session_state.map_area_safety = ctx
        except ApiError as exc:
            st.session_state.map_area_safety = {
                "overpass_available": False,
                "facilities_available": False,
                "facility_lookup_status": "unavailable",
                "radius_m": corridor_radius,
                "data_status": "unavailable",
                "overpass_error": str(exc),
                "lighting": {"status": "unavailable", "error": str(exc)},
                "community_reports": {"verified": [], "pending_unverified": [], "verified_count": 0, "pending_count": 0},
                "data_provenance": {"official_public": f"Unavailable ({exc})", "lighting": f"Unavailable ({exc})"},
            }
    else:
        st.session_state.pop("map_route_result", None)
        st.session_state.pop("map_route_sig", None)
        st.session_state.pop("map_area_safety", None)

    places_target = dst_pt or src_pt
    st.session_state.map_places_data = _load_places_for_target(
        client,
        places_target["name"] if places_target else detail["destination_name"],
        places_target["lat"] if places_target else None,
        places_target["lon"] if places_target else None,
        trip_id=trip_id,
        dep_date=detail.get("departure_date", ""),
        num_days=int(detail.get("num_days", 3)),
    )
    if places_target:
        st.session_state.map_places_sig = f"{places_target['lat']}:{places_target['lon']}"


def render_navigator() -> None:
    # Clear legacy route-comparison or focus-radio keys if left in session
    st.session_state.pop("map_route_mode", None)
    st.session_state.pop("map_focus_mode", None)

    # ── 1. Page Title & Trip Origin / Destination Controls ────────────────────
    page_header(
        "🗺️ Interactive Map, Nearby Explorer & Women's Safety",
        "View your complete Recommended Route, toggle nearby hotels, dining, attractions & emergency facilities, and inspect independent Women's Safety Intelligence.",
    )

    client = ApiClient()
    try:
        trips = client.get("/api/trips")
    except ApiError:
        trips = []
    try:
        saved_locs = client.get("/api/saved-locations")
    except ApiError:
        saved_locs = []

    with st.container(border=True):
        trip_opts: list[int | None] = [None] + [t["id"] for t in trips]
        trip_labels = {
            None: "— Manual Search / Custom Destination —",
            **{
                t["id"]: f"Trip #{t['id']}: {t['title']} ({t['origin_name']} → {t['destination_name']})"
                for t in trips
            },
        }
        default_trip = st.session_state.get("map_selected_trip_id")
        if default_trip is None and trips and "map_preselect_src" not in st.session_state and "map_preselect_dst" not in st.session_state:
            default_trip = trips[0]["id"]
        if default_trip not in trip_opts:
            default_trip = None

        t_col1, t_col2, t_col3 = st.columns([4, 1, 1], vertical_alignment="bottom")
        selected_trip_id = t_col1.selectbox(
            "Select Saved Trip",
            trip_opts,
            index=trip_opts.index(default_trip),
            format_func=trip_labels.get,
            key="map_trip_dropdown",
        )
        st.session_state.map_selected_trip_id = selected_trip_id
        rad_options = [300, 500, 800, 1200, 2000]
        saved_rad = st.session_state.get("map_corridor_radius", 500)
        if saved_rad not in rad_options:
            saved_rad = 500
        corridor_radius = t_col2.select_slider("Search Radius (m)", rad_options, value=saved_rad, key="map_rad_slider")
        st.session_state.map_corridor_radius = corridor_radius
        refresh_trip_btn = t_col3.button("🔄 Refresh Trip", use_container_width=True, disabled=(selected_trip_id is None))

        if selected_trip_id is not None:
            try:
                cur_detail = client.get(f"/api/trips/{selected_trip_id}")
                cur_acts = (cur_detail.get("itinerary") or {}).get("activities", [])
                expected_sig = f"{selected_trip_id}:{corridor_radius}:{len(cur_acts)}:{sum(1 for a in cur_acts if a.get('lat') is not None)}"
                if refresh_trip_btn or st.session_state.get("map_synced_sig") != expected_sig:
                    _load_trip_onto_map(client, cur_detail, corridor_radius, attempt_geocode=True)
            except ApiError as exc:
                st.error(f"Could not load selected trip: {exc}")

            for warn in st.session_state.get("map_geo_warnings", []):
                st.warning(f"📍 {warn}")
        else:
            st.session_state.pop("map_loaded_trip_detail", None)
            st.session_state.map_itinerary_activities = []
            st.session_state.map_activity_legs = []

    with st.expander("📍 Custom Origin & Destination Search", expanded=(selected_trip_id is None)):
        c1, c2 = st.columns(2, gap="large")
        with c1:
            src_picked = nominatim_picker("Search Starting Location", "map_src")
            if src_picked:
                st.session_state.map_preselect_src = src_picked
        with c2:
            dst_picked = nominatim_picker("Search Destination", "map_dst", allow_save=True)
            if dst_picked:
                st.session_state.map_preselect_dst = dst_picked

        if saved_locs:
            s_col1, s_col2 = st.columns(2)
            loc_map = {loc["id"]: f"{loc['name']} ({loc['lat']:.4f}, {loc['lon']:.4f})" for loc in saved_locs}
            with s_col1:
                pick_s = st.selectbox("Or pick saved start", [None] + list(loc_map), format_func=lambda x: "—" if x is None else loc_map[x], key="map_saved_src")
                if pick_s is not None:
                    loc = next(l for l in saved_locs if l["id"] == pick_s)
                    st.session_state.map_preselect_src = {"name": loc["name"], "lat": loc["lat"], "lon": loc["lon"]}
            with s_col2:
                pick_d = st.selectbox("Or pick saved destination", [None] + list(loc_map), format_func=lambda x: "—" if x is None else loc_map[x], key="map_saved_dst")
                if pick_d is not None:
                    loc = next(l for l in saved_locs if l["id"] == pick_d)
                    st.session_state.map_preselect_dst = {"name": loc["name"], "lat": loc["lat"], "lon": loc["lon"]}

        src_pt = st.session_state.get("map_preselect_src")
        dst_pt = st.session_state.get("map_preselect_dst")
        b1, b2 = st.columns(2)
        if b1.button("🧭 Load Route, Nearby Places & Safety", type="primary", use_container_width=True, disabled=not (src_pt and dst_pt)):
            st.session_state.pop("map_highlighted_place", None)
            st.session_state.map_route_sig = f"{src_pt['lat']}:{src_pt['lon']}->{dst_pt['lat']}:{dst_pt['lon']}:{corridor_radius}"
            try:
                res, ctx = _fetch_routes_and_safety_staged(
                    client,
                    src_pt,
                    dst_pt,
                    corridor_radius,
                    itinerary_activities=st.session_state.get("map_itinerary_activities"),
                )
                st.session_state.map_route_result = res
                if ctx is not None:
                    st.session_state.map_area_safety = ctx
            except ApiError as exc:
                st.session_state.map_route_result = {"available": False, "error": str(exc)}
                st.error(str(exc))
            st.session_state.map_places_data = _load_places_for_target(
                client, dst_pt["name"], dst_pt["lat"], dst_pt["lon"], trip_id=selected_trip_id
            )
            st.session_state.map_places_sig = f"{dst_pt['lat']}:{dst_pt['lon']}"

        if b2.button("🔍 Explore Destination Places & Safety Only", use_container_width=True, disabled=not (dst_pt or src_pt)):
            target = dst_pt or src_pt
            st.session_state.pop("map_highlighted_place", None)
            try:
                with st.spinner("Fetching Women's Safety Intelligence..."):
                    ctx = client.get(
                        "/api/geo/safety-intelligence",
                        params={"lat": target["lat"], "lon": target["lon"], "radius_m": corridor_radius},
                        timeout=22,
                    )
                st.session_state.map_area_safety = ctx
            except ApiError as exc:
                st.error(str(exc))
            st.session_state.map_places_data = _load_places_for_target(
                client, target["name"], target["lat"], target["lon"], trip_id=selected_trip_id
            )
            st.session_state.map_places_sig = f"{target['lat']}:{target['lon']}"

    src_pt = st.session_state.get("map_preselect_src")
    dst_pt = st.session_state.get("map_preselect_dst")
    itinerary_activities = st.session_state.get("map_itinerary_activities", [])
    geocoded_stops = [a for a in itinerary_activities if a.get("lat") is not None and a.get("lon") is not None]
    loaded_trip = st.session_state.get("map_loaded_trip_detail")

    # Auto-sync route for active custom Origin + Destination endpoints if not yet loaded for this pair
    if selected_trip_id is None and src_pt and dst_pt:
        custom_pair_sig = f"{src_pt['lat']}:{src_pt['lon']}->{dst_pt['lat']}:{dst_pt['lon']}:{corridor_radius}"
        if st.session_state.get("map_route_sig") != custom_pair_sig:
            st.session_state.map_route_sig = custom_pair_sig
            try:
                res, ctx = _fetch_routes_and_safety_staged(
                    client, src_pt, dst_pt, corridor_radius, itinerary_activities=itinerary_activities
                )
                st.session_state.map_route_result = res
                if ctx is not None:
                    st.session_state.map_area_safety = ctx
            except ApiError as exc:
                st.session_state.map_route_result = {"available": False, "error": str(exc)}

    route_res = st.session_state.get("map_route_result")
    safety_ctx = st.session_state.get("map_area_safety")
    places_data = st.session_state.get("map_places_data") or {}

    # Ensure custom-destination navigation or reloaded sessions also populate places once cleanly without looping
    places_sig = f"{dst_pt['lat'] if dst_pt else 'x'}:{dst_pt['lon'] if dst_pt else 'x'}"
    if (dst_pt or src_pt) and st.session_state.get("map_places_sig") != places_sig and not places_data:
        target = dst_pt or src_pt
        places_data = _load_places_for_target(
            client,
            target["name"],
            target["lat"],
            target["lon"],
            trip_id=selected_trip_id,
            dep_date=(loaded_trip or {}).get("departure_date", ""),
            num_days=int((loaded_trip or {}).get("num_days", 3)),
        )
        st.session_state.map_places_data = places_data
        st.session_state.map_places_sig = places_sig

    p1, p2 = st.columns(2)
    p1.caption(f"🟢 **Origin:** {src_pt['name']} (`{src_pt['lat']:.4f}, {src_pt['lon']:.4f}`)" if src_pt else "🟢 **Origin:** *Not selected*")
    p2.caption(f"🔴 **Destination:** {dst_pt['name']} (`{dst_pt['lat']:.4f}, {dst_pt['lon']:.4f}`)" if dst_pt else "🔴 **Destination:** *Not selected*")

    # Accessible itinerary drawer that does not squeeze the map
    if itinerary_activities:
        with st.expander(f"📅 Trip Itinerary Stops ({len(geocoded_stops)}/{len(itinerary_activities)} pinned on map)", expanded=False):
            st.dataframe(
                pd.DataFrame([
                    {
                        "Day": f"Day {a['day_number']}",
                        "Order": f"#{idx_a}",
                        "Time": f"{a.get('start_time', '')}–{a.get('end_time', '')}",
                        "Activity": a["title"],
                        "Location": a.get("location_name") or "—",
                        "Pinned": "✅" if (a.get("lat") is not None and a.get("lon") is not None) else "❌ No coords",
                    }
                    for idx_a, a in enumerate(itinerary_activities, start=1)
                ]),
                hide_index=True,
                use_container_width=True,
            )

    # ── 2. Recommended Route Summary ──────────────────────────────────────────
    raw_rec = route_res.get("recommended_route") if (route_res and route_res.get("available")) else None
    rec_coords = _sanitize_coords((raw_rec or {}).get("coords"))
    rec_route = {**raw_rec, "coords": rec_coords} if (raw_rec and len(rec_coords) >= 2) else None
    if route_res and not route_res.get("available"):
        st.warning(f"Road routing currently unavailable ({route_res.get('error', 'OSRM unreachable')}). Nearby Places and Women's Safety Intelligence remain accessible below.")
    elif raw_rec and len(rec_coords) < 2:
        st.warning("Recommended Route road geometry is unavailable (< 2 valid route coordinates). Nearby Places and Women's Safety Intelligence remain accessible below.")
    elif src_pt and dst_pt and not rec_route:
        st.warning("Recommended Route road geometry could not be loaded for these endpoints yet.")
    elif rec_route:
        dur_min = float(rec_route["duration_min"])
        dur_h, dur_m = divmod(int(round(dur_min)), 60)
        dur_str = f"{dur_h}h {dur_m:02d}m" if dur_h > 0 else f"{int(round(dur_min))} min"
        with st.container(border=True):
            rc1, rc2, rc3, rc4 = st.columns([3, 1.5, 1.5, 2], vertical_alignment="center")
            rc1.markdown(
                f"##### 🛣️ Recommended Route\n"
                f"**{src_pt['name'] if src_pt else 'Origin'} → {dst_pt['name'] if dst_pt else 'Destination'}**"
            )
            rc2.metric("Distance", f"{rec_route['distance_km']} km")
            rc3.metric("Est. Travel Time", dur_str)
            if src_pt and dst_pt:
                rc4.link_button(
                    "🧭 Turn-by-Turn Navigation",
                    f"https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route={src_pt['lat']}%2C{src_pt['lon']}%3B{dst_pt['lat']}%2C{dst_pt['lon']}",
                    use_container_width=True,
                )
            cache_note = (
                f" · **Cached OSRM geometry** (`{str(route_res.get('route_retrieved_at') or '')[:19]} UTC`)"
                if route_res.get("route_is_cached")
                else ""
            )
            st.caption(
                f"Direct distance: **{route_res.get('direct_distance_km', rec_route['distance_km'])} km** · "
                f"Source: OpenStreetMap OSRM (`{route_res.get('overview_mode', 'full')}` geometry, {len(rec_coords)} points){cache_note}"
            )

    # ── 3. Large Interactive Map with Selectable Category Layers ──────────────
    st.markdown("#### 🗺️ Interactive Journey Map")
    highlighted = st.session_state.get("map_highlighted_place")
    if highlighted:
        hc1, hc2 = st.columns([5, 1], vertical_alignment="center")
        hc1.info(f"⭐ Showing selected location on map: **{highlighted['name']}** ({highlighted.get('category', 'Place')})")
        if hc2.button("Clear Pin", use_container_width=True):
            st.session_state.pop("map_highlighted_place", None)
            st.rerun()

    st.caption("Toggle map layers independently to keep the map focused and uncluttered:")
    l_keys = list(LAYER_STYLES.keys())
    row1_cols = st.columns(4)
    row2_cols = st.columns(4)
    layer_toggles: dict[str, bool] = {}
    for idx_l, lk in enumerate(l_keys):
        col = row1_cols[idx_l] if idx_l < 4 else row2_cols[idx_l - 4]
        label, _, _ = LAYER_STYLES[lk]
        saved_val = st.session_state.get(f"map_layer_{lk}", DEFAULT_LAYER_STATE[lk])
        val = col.checkbox(label, value=saved_val, key=f"chk_layer_{lk}")
        st.session_state[f"map_layer_{lk}"] = val
        layer_toggles[lk] = val

    act_legs = st.session_state.get("map_activity_legs", [])
    f_map = _build_map(
        rec_route,
        src_pt,
        dst_pt,
        safety_ctx,
        itinerary_activities,
        act_legs,
        layer_toggles=layer_toggles,
        discovery_places=places_data,
        highlighted_place=highlighted,
    )

    layer_sig = "".join("1" if layer_toggles[k] else "0" for k in l_keys)
    hi_sig = f"{highlighted['name']}:{highlighted.get('lat')}" if highlighted else "none"
    sig_raw = (
        f"trip={selected_trip_id}|route={bool(rec_route)}:{len(rec_coords)}:{(rec_route or {}).get('distance_km', 0)}|"
        f"layers={layer_sig}|hi={hi_sig}|"
        f"src={src_pt['lat'] if src_pt else 'x'},{src_pt['lon'] if src_pt else 'x'}|"
        f"dst={dst_pt['lat'] if dst_pt else 'x'},{dst_pt['lon'] if dst_pt else 'x'}|"
        f"itin={len(geocoded_stops)}|legs={len(act_legs)}|"
        f"saf={len((safety_ctx or {}).get('police_stations', []))}:{len((safety_ctx or {}).get('hospitals', []))}:{len((safety_ctx or {}).get('pharmacies', []))}:{len((safety_ctx or {}).get('public_transport', []))}|"
        f"pl={len(places_data.get('hotels', []))}:{len(places_data.get('attractions', []))}:{len(places_data.get('restaurants', []))}"
    )
    map_key = "osm_map_" + hashlib.md5(sig_raw.encode("utf-8")).hexdigest()[:16]
    st_folium(f_map, height=540, use_container_width=True, returned_objects=[], key=map_key)

    st.markdown(
        legend_html([
            ("Recommended Route", ROUTE_COLOR),
            ("Itinerary Stop", "#7C5CBF"),
            ("Police", "#2563EB"),
            ("Hospital / Clinic", "#DC2626"),
            ("Pharmacy", "#16A34A"),
            ("Hotel", "#0D9488"),
            ("Attraction", "#7C5CBF"),
            ("Restaurant", "#D97706"),
            ("Transit", "#0891B2"),
            ("Verified Report", "#2E9E6B"),
            ("Pending Review Report", "#E8A317"),
        ]),
        unsafe_allow_html=True,
    )
    st.caption("ℹ️ Interactive map markers match the structured OpenStreetMap records listed below; icons embedded in the map background belong to OpenStreetMap base tiles and are not counted as retrieved facilities.")

    if len(geocoded_stops) >= 2:
        if st.button("🛣️ Draw Driving Legs Between Planned Itinerary Stops", key="btn_itin_legs"):
            legs = []
            for a1, a2 in zip(geocoded_stops[:-1], geocoded_stops[1:]):
                if abs(float(a1["lat"]) - float(a2["lat"])) < 1e-5 and abs(float(a1["lon"]) - float(a2["lon"])) < 1e-5:
                    continue
                try:
                    leg_res = client.get(
                        "/api/geo/route",
                        params={
                            "src_lat": a1["lat"],
                            "src_lon": a1["lon"],
                            "dst_lat": a2["lat"],
                            "dst_lon": a2["lon"],
                            "radius_m": corridor_radius,
                            "include_safety": "false",
                        },
                        timeout=25,
                    )
                    if leg_res.get("available") and leg_res.get("recommended_route"):
                        f_leg = leg_res["recommended_route"]
                        legs.append({
                            "from_title": a1["title"],
                            "to_title": a2["title"],
                            "distance_km": f_leg["distance_km"],
                            "duration_min": f_leg["duration_min"],
                            "coords": f_leg["coords"],
                        })
                except ApiError as exc:
                    st.warning(f"Could not route {a1['title']} → {a2['title']}: {exc}")
            st.session_state.map_activity_legs = legs
            st.rerun()

    st.divider()

    # ── 4. Explore Nearby Places ──────────────────────────────────────────────
    st.markdown("#### 🔍 Explore Nearby Places")
    explore_areas: list[str] = ["Destination Area"]
    if src_pt and dst_pt:
        explore_areas = ["Destination Area", "Origin Area", "Full Journey Corridor"]
    elif src_pt and not dst_pt:
        explore_areas = ["Origin Area"]

    sel_area = st.radio("Filter Exploration Area", explore_areas, index=0, horizontal=True, key="map_explore_area_radio")
    st.caption(
        "Prioritizing locations around your destination and itinerary stops. Click **Show on Map** to inspect any location cleanly."
        if sel_area == "Destination Area"
        else f"Showing retrieved places for **{sel_area}**."
    )

    # Select corresponding safety context slice cleanly without dropping itinerary hub coverage
    def _merge_safety_slices(a: dict | None, b: dict | None) -> dict:
        if not a and not b:
            return {}
        if not b:
            return dict(a or {})
        if not a:
            return dict(b or {})

        def _dedupe_list(lst: list[dict]) -> list[dict]:
            seen: set[tuple[str, float, float]] = set()
            out: list[dict] = []
            for it in lst:
                if it.get("lat") is None or it.get("lon") is None:
                    continue
                k = (str(it.get("name", "")).strip().lower(), round(float(it["lat"]), 4), round(float(it["lon"]), 4))
                if k not in seen:
                    seen.add(k)
                    out.append(it)
            return out

        return {
            **a,
            "facilities_available": bool(a.get("facilities_available") or b.get("facilities_available")),
            "overpass_available": bool(a.get("overpass_available") or b.get("overpass_available")),
            "facility_lookup_status": (
                a.get("facility_lookup_status")
                if a.get("facilities_available") or a.get("overpass_available")
                else b.get("facility_lookup_status", a.get("facility_lookup_status"))
            ),
            "police_stations": _dedupe_list(list(a.get("police_stations", [])) + list(b.get("police_stations", []))),
            "hospitals": _dedupe_list(list(a.get("hospitals", [])) + list(b.get("hospitals", []))),
            "pharmacies": _dedupe_list(list(a.get("pharmacies", [])) + list(b.get("pharmacies", []))),
            "public_transport": _dedupe_list(list(a.get("public_transport", [])) + list(b.get("public_transport", []))),
            "attractions": _dedupe_list(list(a.get("attractions", [])) + list(b.get("attractions", []))),
        }

    area_safety = safety_ctx or {}
    if safety_ctx:
        if sel_area == "Destination Area" and safety_ctx.get("destination_safety"):
            area_safety = _merge_safety_slices(safety_ctx.get("destination_safety"), safety_ctx.get("itinerary_hub_safety"))
        elif sel_area == "Origin Area" and safety_ctx.get("origin_safety"):
            area_safety = safety_ctx["origin_safety"]

    area_radius = int(area_safety.get("radius_m") or (safety_ctx or {}).get("radius_m") or corridor_radius)
    area_lookup_status = area_safety.get("facility_lookup_status") or (
        "live_found" if area_safety.get("overpass_available") else ("fallback_found" if area_safety.get("facilities_available") else "unavailable")
    )

    # Helper for place cards with map select & external link
    def _render_place_cards(
        items: list[dict],
        tab_key: str,
        category_label: str,
        api_ok: bool,
        unavail_msg: str,
        zero_lookup_msg: str | None = None,
    ) -> None:
        if not items:
            if not api_ok:
                st.warning(unavail_msg)
            elif zero_lookup_msg:
                st.info(zero_lookup_msg)
            else:
                st.info(f"Lookup succeeded within {area_radius} m, with 0 mapped {category_label} listings in OpenStreetMap (absence of records does not confirm none exist).")
            return
        for idx_p, item in enumerate(items[:15]):
            with st.container(border=True):
                pc1, pc2, pc3 = st.columns([3.5, 2.5, 1.5], vertical_alignment="center")
                cat_txt = item.get("category") or item.get("accommodation_type") or item.get("cuisine") or category_label
                pc1.markdown(f"**{item['name']}** · `{cat_txt}`")
                loc_parts = []
                if item.get("location"):
                    loc_parts.append(str(item["location"]))
                if item.get("distance_m") is not None:
                    loc_parts.append(f"{item['distance_m']} m away")
                elif item.get("distance_km") is not None:
                    loc_parts.append(f"{item['distance_km']} km from center")
                if loc_parts:
                    pc1.caption("📍 " + " · ".join(loc_parts))

                src_lbl = item.get("source", "OpenStreetMap")
                st_tag = "Cached" if "Cached" in src_lbl else ("Fallback" if "Nominatim" in src_lbl else "Live / Mapped")
                pc2.caption(f"Source: **{src_lbl}** (`{st_tag}`)")
                if item.get("lat") is not None and item.get("lon") is not None:
                    pc2.caption(f"Coords: `{float(item['lat']):.5f}, {float(item['lon']):.5f}`")

                ext_url = item.get("booking_url")
                if not ext_url and item.get("lat") is not None and item.get("lon") is not None:
                    ext_url = f"https://www.openstreetmap.org/?mlat={item['lat']}&mlon={item['lon']}#map=16/{item['lat']}/{item['lon']}"
                if ext_url:
                    pc3.link_button("🔗 View / Directions", ext_url, use_container_width=True)
                if item.get("lat") is not None and item.get("lon") is not None:
                    if pc3.button("📍 Show on Map", key=f"pin_{tab_key}_{idx_p}_{item['name'][:12]}", use_container_width=True):
                        st.session_state.map_highlighted_place = {
                            "name": item["name"],
                            "category": cat_txt,
                            "lat": float(item["lat"]),
                            "lon": float(item["lon"]),
                            "source": src_lbl,
                        }
                        st.rerun()
                    if tab_key == "hot":
                        if pc3.button("🛡️ SafeStay", key=f"ss_{tab_key}_{idx_p}_{item['name'][:12]}", use_container_width=True):
                            try:
                                with st.spinner(f"Assessing {item['name']}..."):
                                    st.session_state.map_safestay_result = client.post(
                                        "/api/safety/safestay",
                                        {
                                            "stay_name": item["name"],
                                            "address": item.get("location", ""),
                                            "lat": item["lat"],
                                            "lon": item["lon"],
                                            "radius_m": max(corridor_radius, 1200),
                                            "osm_tags": item.get("osm_tags") or {},
                                            "booking_url": item.get("booking_url", ""),
                                            "source_hint": src_lbl,
                                            "trip_id": selected_trip_id,
                                        },
                                        timeout=24,
                                    )
                            except ApiError as exc:
                                st.error(str(exc))

    dest_hotels = [h for h in places_data.get("hotels", []) if h.get("verified_property", True)] if sel_area != "Origin Area" else []
    dest_rests = places_data.get("restaurants", []) if sel_area != "Origin Area" else []
    dest_atts = list(places_data.get("attractions", [])) if sel_area != "Origin Area" else []
    seen_att_keys = {
        (str(x.get("name", "")).strip().lower(), round(float(x["lat"]), 3), round(float(x["lon"]), 3))
        for x in dest_atts
        if x.get("lat") is not None and x.get("lon") is not None
    }
    for a in area_safety.get("attractions", []):
        if a.get("lat") is not None and a.get("lon") is not None:
            ak = (str(a.get("name", "")).strip().lower(), round(float(a["lat"]), 3), round(float(a["lon"]), 3))
            if ak not in seen_att_keys:
                seen_att_keys.add(ak)
                dest_atts.append(a)

    places_api_ok = places_data.get("source_status") != "unavailable"
    saf_api_ok = bool(area_safety.get("overpass_available") or area_safety.get("facilities_available"))
    saf_zero_msg = (
        f"Live OpenStreetMap Overpass query succeeded within {area_radius} m and returned 0 mapped entries for this category (does not imply absence or safety)."
        if area_lookup_status == "live_zero_results"
        else None
    )

    tab_h, tab_a, tab_r, tab_hosp, tab_ph, tab_pol, tab_tr = st.tabs([
        f"🏨 Hotels ({len(dest_hotels)})",
        f"🏛️ Tourist Attractions ({len(dest_atts)})",
        f"🍽️ Restaurants ({len(dest_rests)})",
        f"🏥 Hospitals & Clinics ({len(area_safety.get('hospitals', []))})",
        f"💊 Pharmacies ({len(area_safety.get('pharmacies', []))})",
        f"🚓 Police Stations ({len(area_safety.get('police_stations', []))})",
        f"🚉 Public Transport ({len(area_safety.get('public_transport', []))})",
    ])

    with tab_h:
        _render_place_cards(dest_hotels, "hot", "Hotel", places_api_ok, "Hotel discovery currently unavailable (check Technical Diagnostics).")
        if st.session_state.get("map_safestay_result"):
            render_safestay_panel(st.session_state["map_safestay_result"])
    with tab_a:
        _render_place_cards(dest_atts, "att", "Attraction", places_api_ok or saf_api_ok, "Attraction discovery currently unavailable (check Technical Diagnostics).")
    with tab_r:
        _render_place_cards(dest_rests, "rest", "Restaurant", places_api_ok, "Restaurant discovery currently unavailable (check Technical Diagnostics).")
    with tab_hosp:
        _render_place_cards(area_safety.get("hospitals", []), "hosp", "Hospital / Clinic", saf_api_ok, f"Hospital lookup incomplete/unavailable within {area_radius} m (Overpass unavailable & fallback/cache returned no hospitals).", saf_zero_msg)
    with tab_ph:
        _render_place_cards(area_safety.get("pharmacies", []), "ph", "Pharmacy", saf_api_ok, f"Pharmacy lookup incomplete/unavailable within {area_radius} m (Overpass unavailable & fallback/cache returned no pharmacies).", saf_zero_msg)
    with tab_pol:
        _render_place_cards(area_safety.get("police_stations", []), "pol", "Police Station", saf_api_ok, f"Police station lookup incomplete/unavailable within {area_radius} m (Overpass unavailable & fallback/cache returned no police stations).", saf_zero_msg)
    with tab_tr:
        _render_place_cards(area_safety.get("public_transport", []), "tr", "Public Transport", saf_api_ok, f"Transit lookup incomplete/unavailable within {area_radius} m (Overpass unavailable & fallback/cache returned no transit stops).", saf_zero_msg)

    # ── SafeZone Assistance & Busy Public Hubs (Integrated Discovery) ─────────
    sz_target = dst_pt or src_pt
    if sz_target:
        with st.expander("🛡️ SafeZone Discovery — Emergency Assistance, Civic & Busy Public Hubs", expanded=bool(st.session_state.get("map_safezone_data"))):
            if st.button("🔎 Discover SafeZones Around Destination", key="btn_discover_safezone", use_container_width=True):
                try:
                    with st.spinner("Loading SafeZone assistance centres, medical help, transit & public hubs..."):
                        st.session_state.map_safezone_data = client.post(
                            "/api/safety/safezone",
                            {
                                "lat": sz_target["lat"],
                                "lon": sz_target["lon"],
                                "radius_m": max(corridor_radius, 1200),
                                "origin_lat": src_pt["lat"] if src_pt else None,
                                "origin_lon": src_pt["lon"] if src_pt else None,
                                "places_data": places_data,
                            },
                            timeout=24,
                        )
                except ApiError as exc:
                    st.error(str(exc))

            sz = st.session_state.get("map_safezone_data")
            if sz:
                cnts = sz.get("counts") or {}
                st.caption(
                    f"Status: **{str(sz.get('data_status', 'unavailable')).upper()}** · "
                    f"Radius: **{sz.get('radius_m', corridor_radius)} m** · "
                    f"Source: `{sz.get('facility_source', 'OpenStreetMap')}` · "
                    f"Checked: `{str(sz.get('retrieved_at') or '')[:19]} UTC`"
                )
                sz_pol, sz_med, sz_ass, sz_tr, sz_bus = st.tabs([
                    f"🚓 Police ({cnts.get('police', 0)})",
                    f"🏥 Medical & Pharmacies ({cnts.get('medical_and_pharmacies', 0)})",
                    f"🏛️ Assistance & Civic ({cnts.get('assistance_centres', 0)})",
                    f"🚉 Transit ({cnts.get('transport_hubs', 0)})",
                    f"📍 Busy Public Places ({cnts.get('busy_public_places', 0)})",
                ])

                def _render_sz_items(sz_items: list[dict], sz_key: str, empty_note: str) -> None:
                    if not sz_items:
                        st.info(empty_note)
                        return
                    for s_idx, s_it in enumerate(sz_items[:12]):
                        with st.container(border=True):
                            z1, z2 = st.columns([4, 2], vertical_alignment="center")
                            z1.markdown(f"**{s_it['name']}** · `{s_it.get('category', 'Hub')}`")
                            hrs = s_it.get("opening_hours") or "Not listed in OSM"
                            z1.caption(f"📍 {s_it.get('distance_m', '?')} m · Hours: {hrs} · Source: {s_it.get('source', 'OSM')}")
                            if s_it.get("directions_url"):
                                z2.link_button("🧭 Walk Directions", s_it["directions_url"], use_container_width=True)
                            if z2.button("📍 Pin SafeZone", key=f"sz_pin_{sz_key}_{s_idx}_{s_it['name'][:10]}", use_container_width=True):
                                st.session_state.map_highlighted_place = {
                                    "name": s_it["name"],
                                    "category": f"SafeZone · {s_it.get('category', 'Assistance')}",
                                    "lat": float(s_it["lat"]),
                                    "lon": float(s_it["lon"]),
                                    "source": s_it.get("source", "OpenStreetMap"),
                                }
                                st.rerun()

                with sz_pol:
                    _render_sz_items(sz.get("police_stations", []), "pol", "No mapped police stations retrieved in this radius.")
                with sz_med:
                    _render_sz_items(sz.get("medical_and_pharmacies", []), "med", "No mapped hospitals, clinics, or pharmacies retrieved in this radius.")
                with sz_ass:
                    _render_sz_items(sz.get("assistance_centres", []), "ass", "No mapped assistance or civic centres retrieved in this radius.")
                with sz_tr:
                    _render_sz_items(sz.get("transport_hubs", []), "tr", "No mapped transit hubs retrieved in this radius.")
                with sz_bus:
                    _render_sz_items(sz.get("busy_public_places", []), "bus", "No mapped public places or dining venues retrieved in this radius.")
                st.caption(f"⚠️ {sz.get('disclaimer', '')}")

    # ── 5. Compact Weather Summary (Separate Section) ─────────────────────────
    wx = places_data.get("weather")
    if wx and isinstance(wx, dict):
        st.divider()
        st.markdown("#### 🌦️ Destination Weather Summary (Open-Meteo)")
        if wx.get("available"):
            wx_mode = "Cached" if wx.get("is_cached") else "Live"
            st.caption(f"Status: **{wx_mode} Open-Meteo Forecast** · Retrieved `{str(wx.get('retrieved_at') or '')[:19]} UTC`")
            days_raw = wx.get("days") or {}
            day_items = (
                list(days_raw.items())
                if isinstance(days_raw, dict)
                else [(str(d.get("date") or ""), d) for d in (days_raw if isinstance(days_raw, list) else []) if isinstance(d, dict)]
            )
            wx_rows = [
                {
                    "Date": d_str,
                    "Min–Max (°C)": f"{w_d.get('temp_min_c')}–{w_d.get('temp_max_c')}°C",
                    "Precip Prob": f"{w_d.get('precip_prob_pct')}%",
                    "Outlook": w_d.get("summary") or w_d.get("condition") or "",
                }
                for d_str, w_d in day_items
            ]
            if wx_rows:
                st.dataframe(pd.DataFrame(wx_rows), hide_index=True, use_container_width=True)
        else:
            st.info(f"Weather forecast unavailable: {wx.get('reason', 'Outside Open-Meteo 15-day forecast window.')}")

    st.divider()

    # ── 6. Women's Safety Intelligence (Separate Independent Section) ─────────
    st.markdown("#### 🛡️ Women's Safety Intelligence")
    if not safety_ctx:
        st.info("Select a saved trip or destination above to inspect assistance facilities, lighting tags, and community safety reports.")
    else:
        fac_ok = bool(safety_ctx.get("facilities_available") or safety_ctx.get("overpass_available"))
        d_status = safety_ctx.get("data_status") or ("live" if safety_ctx.get("overpass_available") else "unavailable")
        lookup_status = safety_ctx.get("facility_lookup_status") or (
            "live_found" if safety_ctx.get("overpass_available") else ("cached" if safety_ctx.get("is_cached") else ("fallback_found" if fac_ok else "unavailable"))
        )
        s_radius = int(safety_ctx.get("radius_m") or corridor_radius)
        ret_ts = str(safety_ctx.get("retrieved_at") or "")[:19]
        st.markdown(_data_status_badge(d_status), unsafe_allow_html=True)
        st.caption(
            f"Search Radius: **{s_radius} m** per sampled area"
            + (f" · Retrieved: `{ret_ts} UTC`" if ret_ts else "")
        )

        if lookup_status == "live_zero_results":
            st.info(
                f"Live OpenStreetMap Overpass lookup succeeded within **{s_radius} m** and returned **0 mapped** safety facilities. "
                "Zero mapped entries in OpenStreetMap does not confirm an area lacks facilities or is safe."
            )
        elif safety_ctx.get("is_cached") or lookup_status == "cached":
            st.info(
                f"Showing **cached** safety snapshot (`{safety_ctx.get('facility_source', 'OpenStreetMap')}`) "
                f"within **{s_radius} m**, last retrieved `{ret_ts} UTC` — not live-verified."
            )
        elif lookup_status in ("partial_coverage", "fallback_found"):
            st.info(
                f"Partial geographic coverage: using `{safety_ctx.get('facility_source', 'Fallback / Local DB')}` "
                f"within **{s_radius} m** (retrieved `{ret_ts} UTC`)."
            )
        elif lookup_status == "fallback_zero_results":
            st.warning(
                f"External Overpass lookup timed out and bounded Nominatim fallback within **{s_radius} m** returned 0 facilities. "
                "Zero results from a limited fallback does **not** mean nearby hospitals, police, or pharmacies do not exist."
            )
        elif d_status == "unavailable" or not fac_ok:
            st.warning(
                f"External safety facility lookup failed within **{s_radius} m** and no cached facility snapshot was available. "
                "Shown zero counts reflect retrieval unavailability, not verified absence. Community reports remain checked below."
            )

        sm1, sm2, sm3, sm4, sm5 = st.columns(5)
        sm1.metric("Police Stations", len(safety_ctx.get("police_stations", [])))
        sm2.metric("Hospitals & Clinics", len(safety_ctx.get("hospitals", [])))
        sm3.metric("Pharmacies", len(safety_ctx.get("pharmacies", [])))
        sm4.metric("Public Transit", len(safety_ctx.get("public_transport", [])))
        lit = safety_ctx.get("lighting", {})
        if lit.get("status") == "available":
            lit_lbl = f"{lit['lit_pct_of_tagged']}% lit"
        elif lit.get("status") == "cached":
            lit_lbl = f"{lit['lit_pct_of_tagged']}% lit (Cached)"
        elif lit.get("status") == "no_tagged_ways":
            lit_lbl = "Not mapped"
        else:
            lit_lbl = "Unavailable"
        sm5.metric("Street Lighting (`lit`)", lit_lbl)

        if lit.get("status") == "no_tagged_ways":
            st.caption("💡 No OpenStreetMap `lit`-tagged road ways were mapped in this radius; unmapped lighting does **not** indicate dark or unlit streets.")
        elif lit.get("status") == "cached":
            st.caption(f"💡 Street lighting percentage comes from a cached Overpass snapshot (`{str(lit.get('retrieved_at') or '')[:19]} UTC`).")
        elif lit.get("status") == "unavailable":
            st.caption("💡 Street lighting lookup is currently unavailable due to Overpass timeout/outage (not assumed unlit).")

        st.caption(
            "⚠️ OpenStreetMap facility records indicate mapped locations only and do NOT verify live staffing, 24/7 operation, or generate safety scores. "
            "Neither zero facilities nor zero reports proves an area is safe."
        )

        reps = safety_ctx.get("community_reports", {})
        v_cnt = int(reps.get("verified_count", 0))
        p_cnt = int(reps.get("pending_count", 0))
        cr1, cr2 = st.columns(2)
        cr1.metric("Verified Community Reports", v_cnt)
        cr2.metric("Pending Moderation Reports", p_cnt)
        if v_cnt == 0:
            st.caption("ℹ️ Zero verified community reports in this area does **not** confirm the area is safe or incident-free.")

        all_r = reps.get("verified", []) + reps.get("pending_unverified", [])
        if all_r:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Moderation Status": r["status"],
                        "Category": r["category"],
                        "Location": r["location_name"],
                        "Distance (m)": r["distance_m"],
                        "Details": r["description"],
                    }
                    for r in all_r
                ]),
                hide_index=True,
                use_container_width=True,
            )

    if selected_trip_id is not None and dst_pt:
        with st.expander("🏁 Safe Arrival Readiness & Confirmation (Active Trip)", expanded=bool(st.session_state.get("map_safe_arrival_data"))):
            if st.button("🔎 Evaluate Safe Arrival Readiness", key="btn_map_safe_arrival", use_container_width=True):
                try:
                    with st.spinner("Checking Safe Arrival ETA, destination lighting & assistance..."):
                        st.session_state.map_safe_arrival_data = client.post(
                            "/api/safety/safe-arrival",
                            {
                                "trip_id": selected_trip_id,
                                "target_name": dst_pt["name"],
                                "lat": dst_pt["lat"],
                                "lon": dst_pt["lon"],
                                "origin_lat": src_pt["lat"] if src_pt else None,
                                "origin_lon": src_pt["lon"] if src_pt else None,
                                "radius_m": max(corridor_radius, 1200),
                            },
                            timeout=25,
                        )
                except ApiError as exc:
                    st.error(str(exc))
            if st.session_state.get("map_safe_arrival_data"):
                render_safe_arrival_panel(client, st.session_state["map_safe_arrival_data"], key_suffix="map")

    with st.expander("🛡️ Journey Guardian, Check-Ins & Trusted Location Sharing", expanded=True):
        render_guardian_panel(
            client,
            trip_id=selected_trip_id,
            src_pt=src_pt,
            dst_pt=dst_pt,
            route_coords=rec_route.get("coords") if rec_route else None,
            key_suffix="map",
        )

    # ── 7. Expandable Technical Diagnostics ───────────────────────────────────
    with st.expander("🔧 Technical Diagnostics & Data Provenance", expanded=False):
        if safety_ctx:
            prov = safety_ctx.get("data_provenance", {})
            st.markdown(
                f"- **External Facility Source:** {prov.get('official_public', safety_ctx.get('facility_source', 'Unavailable'))}\n"
                f"- **Lighting Query:** {prov.get('lighting', 'Unavailable')}\n"
                f"- **Verified Reports:** {prov.get('verified_community', '0 verified')}\n"
                f"- **Pending Moderation:** {prov.get('unverified_community', '0 pending')}\n"
                f"- **Overpass Diagnostics:** `{safety_ctx.get('overpass_error') or 'None'}`"
            )
            if safety_ctx.get("samples_checked"):
                st.dataframe(pd.DataFrame(safety_ctx["samples_checked"]), hide_index=True, use_container_width=True)
        else:
            st.caption("No external diagnostic run recorded yet.")
        if places_data:
            st.caption(f"Place discovery source: `{places_data.get('source_status', 'N/A')}` · Overpass note: `{places_data.get('overpass_error') or 'None'}`")
