"""Evidence-based SafeStay accommodation assessment and SafeZone assistance discovery."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from core import geo_service
from core.database import db_session


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _osm_map_url(lat: float, lon: float) -> str:
    return f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}"


def _osm_directions_url(
    dst_lat: float,
    dst_lon: float,
    src_lat: float | None = None,
    src_lon: float | None = None,
) -> str:
    if src_lat is not None and src_lon is not None:
        return (
            "https://www.openstreetmap.org/directions?engine=fossgis_osrm_foot"
            f"&route={src_lat:.6f}%2C{src_lon:.6f}%3B{dst_lat:.6f}%2C{dst_lon:.6f}"
        )
    return _osm_map_url(dst_lat, dst_lon)


def _enrich_place_links(
    items: list[dict[str, Any]],
    src_lat: float | None = None,
    src_lon: float | None = None,
) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for item in items:
        if item.get("lat") is None or item.get("lon") is None:
            continue
        lat_f, lon_f = float(item["lat"]), float(item["lon"])
        enriched.append({
            **item,
            "lat": lat_f,
            "lon": lon_f,
            "map_url": _osm_map_url(lat_f, lon_f),
            "directions_url": _osm_directions_url(lat_f, lon_f, src_lat, src_lon),
        })
    return enriched


def _fetch_assistance_hubs_cached(lat: float, lon: float, radius_m: int, overpass_ok: bool) -> list[dict[str, Any]]:
    """Query community/assistance centres only when Overpass is healthy or retained cache exists."""
    rad = max(300, min(5000, int(radius_m)))
    cache_key = f"ovp_assist:{round(lat, 3)}:{round(lon, 3)}:{rad}"
    cached = geo_service._cache_get(cache_key, ttl=geo_service._OSM_CACHE_TTL_SECONDS, persist=True)
    if isinstance(cached, list):
        return cached

    if not overpass_ok:
        stale, _ = geo_service._cache_get_with_meta(cache_key, persist=True, allow_stale=True)
        return stale if isinstance(stale, list) else []

    ql = f"""
    [out:json][timeout:8];
    (
      nwr["amenity"~"^(social_facility|community_centre|townhall|post_office)$"](around:{rad},{lat},{lon});
    );
    out center tags 60;
    """
    res = geo_service._post_overpass(ql, timeout=6.0, max_total_seconds=6.5)
    if not res["available"]:
        stale, _ = geo_service._cache_get_with_meta(cache_key, persist=True, allow_stale=True)
        return stale if isinstance(stale, list) else []

    out: list[dict[str, Any]] = []
    for el in res["elements"]:
        tags = el.get("tags", {}) or {}
        elat = el.get("lat") or (el.get("center") or {}).get("lat")
        elon = el.get("lon") or (el.get("center") or {}).get("lon")
        if elat is None or elon is None:
            continue
        amenity = tags.get("amenity", "assistance")
        name = tags.get("name") or amenity.replace("_", " ").title()
        dist_m = int(round(geo_service.haversine_km(lat, lon, float(elat), float(elon)) * 1000.0))
        out.append({
            "name": name,
            "category": amenity.replace("_", " ").title(),
            "lat": float(elat),
            "lon": float(elon),
            "distance_m": dist_m,
            "opening_hours": tags.get("opening_hours", "Not listed in OSM"),
            "source": "OpenStreetMap Overpass (Assistance/Civic)",
        })
    out.sort(key=lambda x: x["distance_m"])
    geo_service._cache_set(cache_key, out[:20], ttl=geo_service._OSM_CACHE_TTL_SECONDS, persist=bool(out))
    return out[:20]


def assess_safestay(
    stay_name: str,
    lat: float | None,
    lon: float | None,
    address: str = "",
    radius_m: int = 1500,
    osm_tags: dict[str, Any] | None = None,
    booking_url: str = "",
    source_hint: str = "",
    user_reqs: list[str] | None = None,
) -> dict[str, Any]:
    """
    Build an evidence-based accommodation safety assessment strictly from OpenStreetMap
    metadata, surrounding structured facility lookups, lighting tags, and SQLite community reports.
    Never invents numeric ratings or unverified safety scores.
    """
    clean_name = str(stay_name or "Selected Accommodation").strip()
    rad = max(500, min(3000, int(radius_m)))
    tags = {str(k): str(v) for k, v in (osm_tags or {}).items() if v is not None and str(v).strip()}
    missing_info: list[str] = []
    data_sources: list[str] = []
    if source_hint:
        data_sources.append(source_hint)

    if lat is None or lon is None:
        missing_info.extend([
            "Exact accommodation coordinates unavailable — surrounding safety facilities could not be queried.",
            "24/7 front desk staffing, CCTV, and on-site security presence are not verified.",
            "Live guest safety reviews are unavailable without an external verified review provider.",
        ])
        return {
            "stay_name": clean_name,
            "address": address,
            "center": None,
            "radius_m": rad,
            "data_status": "unavailable",
            "facility_lookup_status": "unavailable",
            "is_cached": False,
            "retrieved_at": _now_iso(),
            "data_sources": data_sources or ["User / Trip Record"],
            "security_and_reception": {
                "opening_hours": tags.get("opening_hours", "Not listed"),
                "reception_24_7_evidence": "Unknown (coordinates & OSM tags unavailable)",
                "phone": tags.get("phone") or tags.get("contact:phone") or "Not listed",
                "website": tags.get("website") or booking_url or "",
                "internet_access": tags.get("internet_access", "Not listed"),
                "wheelchair": tags.get("wheelchair", "Not listed"),
                "lighting_status": "unavailable",
                "lighting_summary": "Coordinates missing — street lighting not checked.",
                "requirement_checks": [],
            },
            "surrounding_facilities": {
                "police_count": 0,
                "hospital_count": 0,
                "pharmacy_count": 0,
                "transit_count": 0,
                "nearest_police": None,
                "nearest_hospital": None,
                "nearest_pharmacy": None,
                "nearest_transit": None,
                "police_stations": [],
                "hospitals": [],
                "pharmacies": [],
                "public_transport": [],
            },
            "transport_accessibility": {
                "nearest_transit_m": None,
                "summary": "Coordinates unavailable — nearby transit stops could not be measured.",
                "map_url": "",
            },
            "reviews_and_community": {
                "osm_listing_note": "No live property ratings are stored in OpenStreetMap; no scores fabricated.",
                "booking_url": booking_url,
                "verified_reports_count": 0,
                "pending_reports_count": 0,
                "verified_reports": [],
                "pending_reports": [],
                "community_note": "Coordinates missing — local community reports not checked.",
            },
            "missing_information": missing_info,
            "disclaimer": (
                "SafeStay displays retrieved OpenStreetMap and community report evidence only. "
                "It does NOT invent ratings, assign a safety score, or verify physical security staffing."
            ),
        }

    lat_f, lon_f = float(lat), float(lon)
    intel = geo_service.fetch_safety_intelligence(
        lat_f,
        lon_f,
        radius_m=rad,
        include_attractions=False,
        max_safety_seconds=12.0,
        allow_nominatim_fallback=True,
    )
    if intel.get("facility_source") and intel["facility_source"] != "None":
        data_sources.append(intel["facility_source"])

    police = _enrich_place_links(intel.get("police_stations", []), lat_f, lon_f)
    hospitals = _enrich_place_links(intel.get("hospitals", []), lat_f, lon_f)
    pharmacies = _enrich_place_links(intel.get("pharmacies", []), lat_f, lon_f)
    transit = _enrich_place_links(intel.get("public_transport", []), lat_f, lon_f)
    lit = intel.get("lighting") or {}
    reps = intel.get("community_reports") or {}

    opening_hours = tags.get("opening_hours") or ""
    reception_tag = tags.get("reception") or tags.get("24/7") or ""
    has_24_7 = "24/7" in opening_hours.lower() or reception_tag.lower() in ("yes", "24/7")
    phone = tags.get("phone") or tags.get("contact:phone") or ""
    website = tags.get("website") or booking_url or ""
    internet_tag = tags.get("internet_access") or ""
    wheelchair_tag = tags.get("wheelchair") or ""

    if not tags:
        missing_info.append("Property-level OpenStreetMap security/amenity tags (hours, reception, phone, Wi-Fi) were not present.")
    if not has_24_7:
        missing_info.append("24/7 front desk / staffed reception is not explicitly confirmed in OpenStreetMap — verify directly with the property.")
    missing_info.append("On-site CCTV, door locks, and security guard staffing are not published in OpenStreetMap.")
    missing_info.append("Verified guest reviews & safety ratings require checking an external booking portal (none invented).")

    if not intel.get("facilities_available"):
        missing_info.append(
            f"External surrounding facility lookup ({rad} m) was unavailable or incomplete ({intel.get('overpass_error') or 'timeout'})."
        )
    if lit.get("status") == "no_tagged_ways":
        missing_info.append("Street lighting (`lit`) tags are unmapped near this property (unmapped does not mean dark/unlit).")
    elif lit.get("status") == "unavailable":
        missing_info.append("Street lighting lookup was unavailable due to Overpass timeout/outage.")

    if lit.get("status") in ("available", "cached"):
        lit_summary = f"{lit['lit_pct_of_tagged']}% lit of {lit['tagged_ways']} tagged road way(s) within {lit['radius_m']} m" + (
            " (cached)" if lit.get("is_cached") else ""
        )
    elif lit.get("status") == "no_tagged_ways":
        lit_summary = f"No OSM `lit`-tagged ways within {lit.get('radius_m', 600)} m (unmapped ≠ unlit)."
    else:
        lit_summary = f"Unavailable ({lit.get('error') or 'Overpass timeout'})"

    nearest_transit = transit[0] if transit else None
    transit_summary = (
        f"Nearest mapped stop: {nearest_transit['name']} ({nearest_transit['distance_m']} m away)"
        if nearest_transit
        else (
            f"0 mapped transit stops retrieved within {rad} m"
            if intel.get("facilities_available")
            else "Transit accessibility unavailable (external lookup failed)"
        )
    )

    req_checks: list[dict[str, str]] = []
    for req in user_reqs or []:
        rl = req.lower()
        if "24/7" in rl or "reception" in rl:
            req_checks.append({
                "requirement": req,
                "status": "supported" if has_24_7 else "unknown_not_mapped",
                "detail": "OSM opening_hours/reception shows 24/7." if has_24_7 else "Not confirmed in OSM tags; verify before booking.",
            })
        elif "lit" in rl:
            st_val = "supported" if (lit.get("lit_pct_of_tagged") or 0) >= 60 else "unknown_not_mapped"
            req_checks.append({"requirement": req, "status": st_val, "detail": lit_summary})
        elif "transit" in rl or "medical" in rl:
            has_near = bool(transit and transit[0]["distance_m"] <= 800) and bool(hospitals or pharmacies)
            req_checks.append({
                "requirement": req,
                "status": "supported" if has_near else ("unknown_not_mapped" if not intel.get("facilities_available") else "not_supported"),
                "detail": f"{transit_summary}; {len(hospitals)} hospital/clinic(s), {len(pharmacies)} pharmacy(ies) within {rad} m.",
            })
        else:
            req_checks.append({
                "requirement": req,
                "status": "unknown_not_mapped",
                "detail": "Manual verification required on booking portal / arrival.",
            })

    ver_cnt = int(reps.get("verified_count", 0))
    pend_cnt = int(reps.get("pending_count", 0))
    comm_note = (
        f"{ver_cnt} verified report(s) and {pend_cnt} pending-review report(s) within {rad} m."
        if (ver_cnt or pend_cnt)
        else f"0 community reports within {rad} m (absence of reports does NOT prove the area is safe)."
    )

    return {
        "stay_name": clean_name,
        "address": address,
        "center": {"lat": lat_f, "lon": lon_f},
        "radius_m": rad,
        "data_status": intel.get("data_status", "unavailable"),
        "facility_lookup_status": intel.get("facility_lookup_status", "unavailable"),
        "is_cached": bool(intel.get("is_cached")),
        "retrieved_at": intel.get("retrieved_at") or _now_iso(),
        "data_sources": list(dict.fromkeys(data_sources)) or ["OpenStreetMap / Local SQLite Reports"],
        "security_and_reception": {
            "opening_hours": opening_hours or "Not listed in OSM",
            "reception_24_7_evidence": "24/7 listed in OSM" if has_24_7 else "Not listed in OSM (verify with property)",
            "phone": phone or "Not listed in OSM",
            "website": website,
            "internet_access": internet_tag or "Not listed in OSM",
            "wheelchair": wheelchair_tag or "Not listed in OSM",
            "lighting_status": lit.get("status", "unavailable"),
            "lighting_summary": lit_summary,
            "requirement_checks": req_checks,
        },
        "surrounding_facilities": {
            "police_count": len(police),
            "hospital_count": len(hospitals),
            "pharmacy_count": len(pharmacies),
            "transit_count": len(transit),
            "nearest_police": police[0] if police else None,
            "nearest_hospital": hospitals[0] if hospitals else None,
            "nearest_pharmacy": pharmacies[0] if pharmacies else None,
            "nearest_transit": nearest_transit,
            "police_stations": police[:8],
            "hospitals": hospitals[:8],
            "pharmacies": pharmacies[:8],
            "public_transport": transit[:8],
        },
        "transport_accessibility": {
            "nearest_transit_m": nearest_transit["distance_m"] if nearest_transit else None,
            "summary": transit_summary,
            "map_url": _osm_map_url(lat_f, lon_f),
        },
        "reviews_and_community": {
            "osm_listing_note": "OSM does not publish verified guest safety ratings; check linked portal for live guest reviews.",
            "booking_url": booking_url or website,
            "verified_reports_count": ver_cnt,
            "pending_reports_count": pend_cnt,
            "verified_reports": reps.get("verified", []),
            "pending_reports": reps.get("pending_unverified", []),
            "community_note": comm_note,
        },
        "missing_information": missing_info,
        "disclaimer": (
            "SafeStay aggregates retrieved OpenStreetMap records and moderated community reports only. "
            "It never fabricates review ratings, safety scores, or unverified security claims."
        ),
    }


def discover_safezones(
    lat: float,
    lon: float,
    radius_m: int = 1500,
    origin_lat: float | None = None,
    origin_lon: float | None = None,
    places_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Discover nearby police stations, hospitals, pharmacies, assistance/public centres,
    transport hubs, and busy/public venues with map coordinates and OSM navigation links.
    """
    lat_f, lon_f = float(lat), float(lon)
    rad = max(400, min(4000, int(radius_m)))
    intel = geo_service.fetch_safety_intelligence(
        lat_f,
        lon_f,
        radius_m=rad,
        include_attractions=True,
        max_safety_seconds=12.0,
        allow_nominatim_fallback=True,
    )
    civic_hubs = _fetch_assistance_hubs_cached(lat_f, lon_f, rad, bool(intel.get("overpass_available")))

    nav_src_lat = float(origin_lat) if origin_lat is not None else lat_f
    nav_src_lon = float(origin_lon) if origin_lon is not None else lon_f

    police = _enrich_place_links(intel.get("police_stations", []), nav_src_lat, nav_src_lon)
    medical = _enrich_place_links(
        geo_service._dedupe_pois(list(intel.get("hospitals", [])) + list(intel.get("pharmacies", []))),
        nav_src_lat,
        nav_src_lon,
    )
    assistance = _enrich_place_links(
        geo_service._dedupe_pois(civic_hubs + list(intel.get("public_facilities", []))),
        nav_src_lat,
        nav_src_lon,
    )
    transit = _enrich_place_links(intel.get("public_transport", []), nav_src_lat, nav_src_lon)

    busy_raw: list[dict[str, Any]] = list(intel.get("attractions", []))
    if isinstance(places_data, dict):
        for r in places_data.get("restaurants", [])[:15]:
            if r.get("lat") is not None and r.get("lon") is not None:
                dist_m = int(round(geo_service.haversine_km(lat_f, lon_f, float(r["lat"]), float(r["lon"])) * 1000.0))
                busy_raw.append({
                    "name": r["name"],
                    "category": r.get("category", "Restaurant / Cafe"),
                    "lat": float(r["lat"]),
                    "lon": float(r["lon"]),
                    "distance_m": dist_m,
                    "opening_hours": r.get("opening_hours", "Not verified in OSM"),
                    "source": r.get("source", "OpenStreetMap"),
                })
        for a in places_data.get("attractions", [])[:15]:
            if a.get("lat") is not None and a.get("lon") is not None:
                dist_m = int(round(geo_service.haversine_km(lat_f, lon_f, float(a["lat"]), float(a["lon"])) * 1000.0))
                busy_raw.append({
                    "name": a["name"],
                    "category": a.get("category", "Public Place / Attraction"),
                    "lat": float(a["lat"]),
                    "lon": float(a["lon"]),
                    "distance_m": dist_m,
                    "opening_hours": a.get("opening_hours", "Not verified in OSM"),
                    "source": a.get("source", "OpenStreetMap"),
                })
    busy_places = _enrich_place_links(geo_service._dedupe_pois(busy_raw), nav_src_lat, nav_src_lon)
    busy_places.sort(key=lambda x: x.get("distance_m", 999999))

    return {
        "center": {"lat": lat_f, "lon": lon_f},
        "radius_m": rad,
        "data_status": intel.get("data_status", "unavailable"),
        "facility_lookup_status": intel.get("facility_lookup_status", "unavailable"),
        "is_cached": bool(intel.get("is_cached")),
        "facility_source": intel.get("facility_source", "None"),
        "retrieved_at": intel.get("retrieved_at") or _now_iso(),
        "overpass_error": intel.get("overpass_error"),
        "lighting": intel.get("lighting") or {"status": "unavailable"},
        "community_reports": intel.get("community_reports") or {"verified": [], "pending_unverified": [], "verified_count": 0, "pending_count": 0},
        "police_stations": police,
        "medical_and_pharmacies": medical,
        "assistance_centres": assistance,
        "transport_hubs": transit,
        "busy_public_places": busy_places[:20],
        "counts": {
            "police": len(police),
            "medical_and_pharmacies": len(medical),
            "assistance_centres": len(assistance),
            "transport_hubs": len(transit),
            "busy_public_places": len(busy_places[:20]),
        },
        "disclaimer": (
            "SafeZone locations come from OpenStreetMap Overpass/Nominatim/cached records. "
            "Presence of a listing or opening_hours tag does NOT guarantee live 24/7 staffing or safety."
        ),
    }


def resolve_stay_context_from_plan(user_id: int, trip_id: int, stay_name: str = "") -> dict[str, Any]:
    """Fetch stored OSM tags and booking metadata for a hotel inside a user's saved trip_plans."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT plan_json FROM trip_plans WHERE trip_id = ? AND user_id = ?",
            (int(trip_id), int(user_id)),
        ).fetchone()
    if row is None:
        return {}
    try:
        import json
        plan = json.loads(row["plan_json"] or "{}")
    except Exception:
        return {}
    options = (plan.get("accommodation") or {}).get("options") or []
    target_lower = stay_name.strip().lower()
    for opt in options:
        if not target_lower or str(opt.get("name", "")).strip().lower() == target_lower:
            return {
                "osm_tags": opt.get("osm_tags") or {},
                "booking_url": opt.get("booking_url") or "",
                "source": opt.get("source") or "",
                "address": opt.get("location") or "",
                "lat": opt.get("lat"),
                "lon": opt.get("lon"),
                "stay_name": opt.get("name") or stay_name,
            }
    return {}
