"""Real OSM/OSRM/Open-Meteo/optional Amadeus discovery service for transport, stays, dining, and attractions."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math
from typing import Any
from urllib.parse import quote_plus

import requests

from core import config
from core.geo_service import (
    _HTTP,
    _cache_get,
    _cache_set,
    _post_overpass,
    compute_routes,
    fetch_safety_intelligence,
    haversine_km,
    search_locations,
)

_CURRENCY_PER_INR: dict[str, float] = {
    "INR": 1.0,
    "USD": 0.012,
    "EUR": 0.011,
    "GBP": 0.0094,
    "AED": 0.044,
    "SGD": 0.016,
    "AUD": 0.018,
    "CAD": 0.0165,
    "JPY": 1.80,
}

_DISCOVERY_CACHE_TTL = 1800.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def convert_from_inr(amount_inr: float, currency: str) -> float:
    factor = _CURRENCY_PER_INR.get((currency or "INR").upper(), 1.0)
    return round(float(amount_inr) * factor, 2)


def _format_duration(minutes: float) -> str:
    mins = max(5, int(round(minutes)))
    h, m = divmod(mins, 60)
    if h == 0:
        return f"{m} min"
    return f"{h}h {m:02d}m"


def _add_minutes_hhmm(hhmm: str, minutes: int) -> str:
    try:
        hh, mm = map(int, hhmm.split(":"))
        total = (hh * 60 + mm + int(minutes)) % (24 * 60)
        return f"{total // 60:02d}:{total % 60:02d}"
    except Exception:
        return "18:00"


def _try_amadeus_flight_offers(
    origin_name: str,
    dest_name: str,
    dep_date: str,
    travellers: int,
    currency: str,
) -> dict[str, Any]:
    """Attempt live flight pricing only when explicit Amadeus API credentials are configured in env."""
    cid = getattr(config, "AMADEUS_CLIENT_ID", "").strip()
    csec = getattr(config, "AMADEUS_CLIENT_SECRET", "").strip()
    if not cid or not csec:
        return {"available": False, "reason": "Amadeus API credentials not configured"}

    cache_key = f"ama_fl:{origin_name.lower()}:{dest_name.lower()}:{dep_date}:{travellers}:{currency}"
    cached = _cache_get(cache_key, ttl=900.0, persist=True)
    if cached is not None:
        return cached

    try:
        base = config.AMADEUS_BASE_URL
        tok_resp = _HTTP.post(
            f"{base}/v1/security/oauth2/token",
            data={"grant_type": "client_credentials", "client_id": cid, "client_secret": csec},
            timeout=(3.0, 5.0),
        )
        if tok_resp.status_code >= 400:
            return {"available": False, "reason": f"Amadeus auth HTTP {tok_resp.status_code}"}
        token = tok_resp.json().get("access_token")
        if not token:
            return {"available": False, "reason": "Amadeus token missing"}

        def _iata(place: str) -> str | None:
            r = _HTTP.get(
                f"{base}/v1/reference-data/locations",
                params={"subType": "CITY,AIRPORT", "keyword": place.split(",")[0][:24], "page[limit]": 1},
                headers={"Authorization": f"Bearer {token}"},
                timeout=(3.0, 5.0),
            )
            if r.ok and r.json().get("data"):
                return r.json()["data"][0].get("iataCode")
            return None

        o_code = _iata(origin_name)
        d_code = _iata(dest_name)
        if not o_code or not d_code or o_code == d_code:
            return {"available": False, "reason": "No distinct IATA codes found"}

        f_resp = _HTTP.get(
            f"{base}/v2/shopping/flight-offers",
            params={
                "originLocationCode": o_code,
                "destinationLocationCode": d_code,
                "departureDate": dep_date,
                "adults": max(1, travellers),
                "currencyCode": currency.upper(),
                "max": 3,
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=(3.0, 7.0),
        )
        if not f_resp.ok:
            return {"available": False, "reason": f"Amadeus offers HTTP {f_resp.status_code}"}
        offers = f_resp.json().get("data", [])
        if not offers:
            return {"available": False, "reason": "No Amadeus flight offers returned"}
        best = offers[0]
        total_price = float((best.get("price") or {}).get("grandTotal", 0.0))
        carrier = ((best.get("validatingAirlineCodes") or ["Airline"])[0])
        payload = {
            "available": True,
            "carrier": carrier,
            "origin_iata": o_code,
            "dest_iata": d_code,
            "total_price": round(total_price, 2),
            "currency": (best.get("price") or {}).get("currency", currency),
            "source": f"Amadeus Flight Offers API ({o_code}->{d_code})",
        }
        _cache_set(cache_key, payload, ttl=900.0, persist=True)
        return payload
    except Exception as exc:
        return {"available": False, "reason": f"Amadeus unavailable ({exc.__class__.__name__})"}


def discover_transport_options(
    origin_name: str,
    dest_name: str,
    src_lat: float | None,
    src_lon: float | None,
    dst_lat: float | None,
    dst_lon: float | None,
    departure_date: str,
    num_travellers: int = 1,
    num_days: int = 3,
    currency: str = "INR",
    transport_preference: str = "Balanced (Cost & Time)",
    safety_priority: float = 4.0,
) -> dict[str, Any]:
    """
    Evaluate all practical transport options using OSRM road data, distance,
    optional Amadeus API fares, and transparent distance-based cost benchmarks.
    Never invents live fares or seat availability when external pricing APIs are unavailable.
    """
    checked_at = _now_iso()
    travellers = max(1, int(num_travellers))
    days = max(1, int(num_days))

    direct_km = (
        haversine_km(src_lat, src_lon, dst_lat, dst_lon)
        if None not in (src_lat, src_lon, dst_lat, dst_lon)
        else 350.0
    )

    osrm_data = None
    road_km = round(direct_km * 1.24, 1) if direct_km > 0 else 5.0
    car_duration_min = max(20.0, (road_km / 52.0) * 60.0)
    road_source = "Haversine road factor estimate (OSRM coords unavailable)"

    if None not in (src_lat, src_lon, dst_lat, dst_lon):
        rt = compute_routes(float(src_lat), float(src_lon), float(dst_lat), float(dst_lon), include_safety=False)
        if rt.get("available"):
            osrm_data = rt
            rec = rt["recommended_route"]
            road_km = float(rec["distance_km"])
            car_duration_min = float(rec["duration_min"])
            road_source = "OSRM Live Driving Geometry"
        else:
            road_source = f"Estimated distance ({rt.get('error', 'OSRM unavailable')})"

    o_q = quote_plus(origin_name.split(",")[0].strip())
    d_q = quote_plus(dest_name.split(",")[0].strip())
    options: list[dict[str, Any]] = []

    # 1. Flight (practical when direct > 160 km)
    if direct_km > 160.0:
        ama = _try_amadeus_flight_offers(origin_name, dest_name, departure_date, travellers, currency)
        fl_min = max(135.0, (direct_km / 650.0) * 60.0 + 110.0)  # includes airport check-in/transfer
        if ama.get("available"):
            total_fare = float(ama["total_price"])
            pricing_type = "verified_live"
            source_lbl = ama["source"]
            provider = f"{ama['carrier']} ({ama['origin_iata']} → {ama['dest_iata']})"
            avail_lbl = "Live offer retrieved via Amadeus (confirm before booking)"
        else:
            inr_per_pax = max(3200.0, min(14500.0, 2200.0 + direct_km * 4.2))
            total_fare = convert_from_inr(inr_per_pax * travellers, currency)
            pricing_type = "estimated_benchmark"
            source_lbl = f"Distance benchmark ({ama.get('reason', 'live airfare unavailable')})"
            provider = "Commercial Airlines (Skyscanner / Google Flights)"
            avail_lbl = "Estimated fare only — check live schedule & seats on airline portal"

        options.append({
            "id": "flight",
            "mode": "Flight",
            "subcategory": "Flight",
            "provider": provider,
            "estimated_fare": round(total_fare, 2),
            "fare_per_person": round(total_fare / travellers, 2),
            "currency": currency,
            "pricing_type": pricing_type,
            "duration_min": round(fl_min, 1),
            "duration_label": _format_duration(fl_min),
            "departure_window": "08:00 (Check airline schedule)",
            "arrival_window": _add_minutes_hhmm("08:00", int(round(fl_min))),
            "availability_status": avail_lbl,
            "source": source_lbl,
            "last_checked_at": checked_at,
            "booking_url": f"https://www.google.com/travel/flights?q=Flights%20from%20{o_q}%20to%20{d_q}",
            "convenience_score": 8.8,
            "safety_note": "Fastest daylight arrival minimizes overnight highway transit.",
        })

    # 2. Train (practical when road > 40 km)
    if road_km > 40.0:
        tr_min = max(60.0, (road_km / 58.0) * 60.0 + 25.0)
        inr_per_pax = max(350.0, min(4200.0, 180.0 + road_km * 1.45))
        tr_total = convert_from_inr(inr_per_pax * travellers, currency)
        options.append({
            "id": "train",
            "mode": "Train",
            "subcategory": "Train",
            "provider": "Indian Railways / Regional Rail (IRCTC Search)",
            "estimated_fare": round(tr_total, 2),
            "fare_per_person": round(tr_total / travellers, 2),
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "duration_min": round(tr_min, 1),
            "duration_label": _format_duration(tr_min),
            "departure_window": "06:30 (Check rail timetable)",
            "arrival_window": _add_minutes_hhmm("06:30", int(round(tr_min))),
            "availability_status": "Estimated fare only — check seat/berth availability on IRCTC",
            "source": f"Distance benchmark ({round(road_km, 1)} km corridor)",
            "last_checked_at": checked_at,
            "booking_url": "https://www.irctc.co.in/nget/train-search",
            "convenience_score": 8.2 if road_km <= 800 else 7.2,
            "safety_note": "Prefer AC coaches / daytime arrival at main staffed stations.",
        })

    # 3. Intercity Bus (practical when road > 25 km and <= 1100 km)
    if 25.0 < road_km <= 1100.0:
        bus_min = car_duration_min * 1.18
        inr_per_pax = max(250.0, min(3200.0, 140.0 + road_km * 1.85))
        bus_total = convert_from_inr(inr_per_pax * travellers, currency)
        options.append({
            "id": "bus",
            "mode": "Intercity Bus",
            "subcategory": "Bus",
            "provider": "State RTC / Private Intercity Operators (RedBus)",
            "estimated_fare": round(bus_total, 2),
            "fare_per_person": round(bus_total / travellers, 2),
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "duration_min": round(bus_min, 1),
            "duration_label": _format_duration(bus_min),
            "departure_window": "07:00 (Check operator schedule)",
            "arrival_window": _add_minutes_hhmm("07:00", int(round(bus_min))),
            "availability_status": "Estimated fare only — verify operator seats & pickup point",
            "source": road_source,
            "last_checked_at": checked_at,
            "booking_url": f"https://www.redbus.in/bus-tickets/{origin_name.split(',')[0].strip().lower().replace(' ', '-')}-to-{dest_name.split(',')[0].strip().lower().replace(' ', '-')}",
            "convenience_score": 6.8 if road_km <= 450 else 5.2,
            "safety_note": "Verify female-reserved seats / well-lit central boarding points.",
        })

    # 4. Cab / Intercity Taxi (practical up to 700 km; split per vehicle)
    if road_km <= 700.0:
        cab_cars = max(1, math.ceil(travellers / 4))
        inr_per_car = max(650.0, 350.0 + road_km * 15.0)
        cab_total = convert_from_inr(inr_per_car * cab_cars, currency)
        options.append({
            "id": "cab",
            "mode": "Cab",
            "subcategory": "Cab",
            "provider": "App Cab / Intercity Taxi (Savaari / Uber / Ola)",
            "estimated_fare": round(cab_total, 2),
            "fare_per_person": round(cab_total / travellers, 2),
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "duration_min": round(car_duration_min, 1),
            "duration_label": _format_duration(car_duration_min),
            "departure_window": "08:00 (Flexible door-to-door)",
            "arrival_window": _add_minutes_hhmm("08:00", int(round(car_duration_min))),
            "availability_status": "Estimated per-km tariff — confirm live cab quote before departure",
            "source": road_source,
            "last_checked_at": checked_at,
            "booking_url": f"https://www.savaari.com/",
            "convenience_score": 8.9 if road_km <= 350 else 7.0,
            "safety_note": "Door-to-door pickup; share live ride tracking link with emergency contact.",
        })

    # 5. Rental Vehicle (self-drive car/scooter for multi-day road trips <= 750 km)
    if 15.0 <= road_km <= 750.0:
        vehicles = max(1, math.ceil(travellers / 4))
        rental_inr = (1900.0 * max(1, days) + road_km * 7.5) * vehicles
        rental_total = convert_from_inr(rental_inr, currency)
        options.append({
            "id": "rental",
            "mode": "Rental Vehicle",
            "subcategory": "Personal vehicle",
            "provider": "Self-Drive Car Rental (Zoomcar / Revv)",
            "estimated_fare": round(rental_total, 2),
            "fare_per_person": round(rental_total / travellers, 2),
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "duration_min": round(car_duration_min * 1.05, 1),
            "duration_label": _format_duration(car_duration_min * 1.05),
            "departure_window": "08:00 (Flexible pickup)",
            "arrival_window": _add_minutes_hhmm("08:00", int(round(car_duration_min * 1.05))),
            "availability_status": "Estimated rental + fuel — verify license & vehicle availability",
            "source": road_source,
            "last_checked_at": checked_at,
            "booking_url": "https://www.zoomcar.com/",
            "convenience_score": 7.6,
            "safety_note": "Inspect vehicle lighting, spare tire, and 24/7 roadside assistance coverage.",
        })

    # 6. Local Public Transport (practical for regional <= 65 km trips)
    if road_km <= 65.0:
        loc_min = max(25.0, car_duration_min * 1.35)
        loc_inr = max(45.0, 20.0 + road_km * 2.5) * travellers
        loc_total = convert_from_inr(loc_inr, currency)
        options.append({
            "id": "local_transit",
            "mode": "Local Public Transport",
            "subcategory": "Local transport",
            "provider": "City Metro / Suburban Rail / City Bus",
            "estimated_fare": round(loc_total, 2),
            "fare_per_person": round(loc_total / travellers, 2),
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "duration_min": round(loc_min, 1),
            "duration_label": _format_duration(loc_min),
            "departure_window": "Frequent daytime departures",
            "arrival_window": _add_minutes_hhmm("09:00", int(round(loc_min))),
            "availability_status": "Estimated local transit tariff — check city metro/bus app",
            "source": road_source,
            "last_checked_at": checked_at,
            "booking_url": f"https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route={src_lat or ''}%2C{src_lon or ''}%3B{dst_lat or ''}%2C{dst_lon or ''}",
            "convenience_score": 7.4,
            "safety_note": "Use women's metro coaches / well-lit manned stations.",
        })

    # 7. Walking Connection (practical <= 3.5 km)
    if direct_km <= 3.5:
        walk_min = max(10.0, (direct_km / 4.2) * 60.0)
        options.append({
            "id": "walking",
            "mode": "Walking Connection",
            "subcategory": "Local transport",
            "provider": "Pedestrian / Walking Path",
            "estimated_fare": 0.0,
            "fare_per_person": 0.0,
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "duration_min": round(walk_min, 1),
            "duration_label": _format_duration(walk_min),
            "departure_window": "Daylight recommended",
            "arrival_window": _add_minutes_hhmm("09:00", int(round(walk_min))),
            "availability_status": "Zero fare pedestrian transfer",
            "source": "OpenStreetMap corridor distance",
            "last_checked_at": checked_at,
            "booking_url": f"https://www.openstreetmap.org/directions?engine=fossgis_osrm_foot&route={src_lat or ''}%2C{src_lon or ''}%3B{dst_lat or ''}%2C{dst_lon or ''}",
            "convenience_score": 6.5 if direct_km <= 1.5 else 4.5,
            "safety_note": "Recommended during daylight on mapped busy streets only.",
        })

    # Multi-criteria ranking (not blindly cheapest)
    max_fare = max((o["estimated_fare"] for o in options), default=1.0) or 1.0
    max_dur = max((o["duration_min"] for o in options), default=1.0) or 1.0
    pref_l = transport_preference.lower()

    for opt in options:
        norm_cost = opt["estimated_fare"] / max_fare
        norm_dur = opt["duration_min"] / max_dur
        norm_conv = opt["convenience_score"] / 10.0

        if "cheapest" in pref_l:
            score = (1.0 - norm_cost) * 0.65 + norm_conv * 0.20 + (1.0 - norm_dur) * 0.15
        elif "fastest" in pref_l:
            score = (1.0 - norm_dur) * 0.65 + norm_conv * 0.25 + (1.0 - norm_cost) * 0.10
        elif "safety" in pref_l:
            safe_bonus = 0.25 if opt["mode"] in ("Flight", "Cab", "Train") else 0.05
            score = norm_conv * 0.45 + safe_bonus + (1.0 - norm_dur) * 0.25 + (1.0 - norm_cost) * 0.15
        else:
            score = norm_conv * 0.40 + (1.0 - norm_cost) * 0.32 + (1.0 - norm_dur) * 0.28

        if "train" in pref_l and opt["mode"] == "Train":
            score += 0.35
        elif "flight" in pref_l and opt["mode"] == "Flight":
            score += 0.35
        elif "bus" in pref_l and opt["mode"] == "Intercity Bus":
            score += 0.35

        # Penalize walking/overnight bus slightly if safety priority is high
        if safety_priority >= 4.0 and opt["mode"] == "Intercity Bus" and road_km > 500:
            score -= 0.12

        opt["overall_score"] = round(score, 4)

    options.sort(key=lambda o: o["overall_score"], reverse=True)
    if options:
        top = options[0]
        top["recommended_reason"] = (
            f"Best {transport_preference} balance ({top['duration_label']}, ~{top['estimated_fare']:,.0f} {currency}, convenience {top['convenience_score']}/10)."
        )

    return {
        "origin_name": origin_name,
        "destination_name": dest_name,
        "direct_distance_km": round(direct_km, 2),
        "road_distance_km": round(road_km, 2),
        "road_source": road_source,
        "osrm_available": osrm_data is not None,
        "selected_option": options[0] if options else None,
        "options": options,
        "last_checked_at": checked_at,
    }


def _fallback_nominatim_pois(
    destination_name: str,
    lat: float,
    lon: float,
    query_prefix: str,
    category: str,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Use Nominatim real OSM search as resilient fallback if Overpass API times out."""
    city = destination_name.split(",")[0].strip()
    res = search_locations(f"{query_prefix} in {city}", limit=limit)
    out: list[dict[str, Any]] = []
    if not res.get("available"):
        return out
    for idx, item in enumerate(res.get("results", [])):
        ilat, ilon = float(item["lat"]), float(item["lon"])
        dist_km = haversine_km(lat, lon, ilat, ilon)
        if dist_km > 35.0:
            continue
        out.append({
            "id": f"nom_{category}_{item.get('osm_id') or idx}",
            "name": item["name"] or item["display_name"].split(",")[0].strip(),
            "address": item["display_name"],
            "lat": ilat,
            "lon": ilon,
            "distance_km": round(dist_km, 2),
            "category": category,
            "tags": {},
            "source": "OpenStreetMap Nominatim (Verified OSM place)",
            "verified_venue": True,
        })
    return out


def _assess_day_weather(
    d_str: str,
    t_max: float | None,
    t_min: float | None,
    precip_max: int,
    w_code: int,
    hourly_slots: list[tuple[int, int, int, float | None]],
) -> dict[str, Any]:
    """Derive explainable outdoor/indoor timing guidance strictly from returned Open-Meteo values."""
    rain_codes = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
    rain_alert = precip_max >= 50 or w_code in rain_codes
    heat_alert = t_max is not None and float(t_max) >= 36.0
    adverse = rain_alert or heat_alert

    windows = [
        ("Morning (08:00–12:00)", 8, 12),
        ("Afternoon (12:00–17:00)", 12, 17),
        ("Evening (17:00–20:00)", 17, 20),
    ]
    bad_windows: list[str] = []
    good_windows: list[str] = []
    if hourly_slots and adverse:
        for w_label, h_start, h_end in windows:
            win_hours = [s for s in hourly_slots if h_start <= s[0] < h_end]
            if not win_hours:
                continue
            win_rain = any(p >= 50 or c in rain_codes for _, p, c, _ in win_hours)
            win_hot = any((temp is not None and temp >= 36.0) for _, _, _, temp in win_hours)
            if win_rain or win_hot:
                bad_windows.append(w_label)
            else:
                good_windows.append(w_label)

    reasons: list[str] = []
    if rain_alert:
        reasons.append(f"Open-Meteo precipitation probability {precip_max}% (WMO code {w_code})")
    if heat_alert:
        reasons.append(f"Open-Meteo forecast daytime max temperature {t_max}°C")
    reason_str = "; ".join(reasons) if reasons else f"Favorable Open-Meteo forecast ({precip_max}% precip prob, max {t_max}°C)"

    if bad_windows:
        affected_window = ", ".join(bad_windows)
    elif heat_alert:
        affected_window = "Afternoon (12:00–16:30 peak daytime temperature)"
    elif rain_alert:
        affected_window = "Outdoor daytime hours"
    else:
        affected_window = "None"

    if good_windows:
        suggested_window = ", ".join(good_windows)
    elif heat_alert:
        suggested_window = "Morning (07:30–11:00)"
    elif rain_alert:
        suggested_window = "Lower-risk indoor schedule recommended"
    else:
        suggested_window = "All daytime windows suitable"

    if adverse:
        summary = f"Adverse outdoor weather ({affected_window}): {reason_str}. Prefer {suggested_window} for outdoor stops or indoor venues."
        indoor_rec = "Prioritize indoor museums, galleries, covered markets, or cafes during the affected window."
    else:
        summary = "Favorable weather"
        indoor_rec = ""

    return {
        "date": d_str,
        "temp_max_c": t_max,
        "temp_min_c": t_min,
        "precip_prob_pct": precip_max,
        "weathercode": w_code,
        "rain_alert": rain_alert,
        "heat_alert": heat_alert,
        "adverse_weather": adverse,
        "affected_window": affected_window,
        "suggested_window": suggested_window,
        "reason": reason_str,
        "indoor_recommendation": indoor_rec,
        "summary": summary,
    }


def fetch_weather_forecast(
    lat: float | None,
    lon: float | None,
    departure_date: str,
    num_days: int,
) -> dict[str, Any]:
    """Fetch free keyless Open-Meteo daily + optional hourly forecast strictly within its 15-day horizon."""
    if lat is None or lon is None:
        return {"available": False, "data_status": "unavailable", "is_cached": False, "days": {}, "reason": "Destination coordinates missing"}
    try:
        dep = date.fromisoformat(departure_date)
        ret = dep + timedelta(days=max(1, int(num_days)) - 1)
    except Exception:
        return {"available": False, "data_status": "unavailable", "is_cached": False, "days": {}, "reason": "Invalid travel dates"}

    today = date.today()
    if dep < today - timedelta(days=1) or ret > today + timedelta(days=15):
        return {
            "available": False,
            "data_status": "unavailable",
            "is_cached": False,
            "days": {},
            "reason": "Open-Meteo forecast covers up to 15 days ahead (no forecast invented beyond provider horizon).",
        }

    from core.geo_service import _cache_get_with_meta
    cache_key = f"meteo_v2:{round(lat, 2)}:{round(lon, 2)}:{dep.isoformat()}:{ret.isoformat()}"
    cached, meta = _cache_get_with_meta(cache_key, ttl=3600.0, persist=True, allow_stale=False)
    if cached is not None:
        return {**cached, "data_status": "live", "is_cached": False}

    try:
        resp = _HTTP.get(
            f"{config.OPEN_METEO_URL}/forecast",
            params={
                "latitude": round(lat, 4),
                "longitude": round(lon, 4),
                "daily": "weathercode,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "hourly": "temperature_2m,precipitation_probability,weathercode",
                "timezone": "auto",
                "start_date": dep.isoformat(),
                "end_date": ret.isoformat(),
            },
            timeout=(3.0, 5.5),
        )
        if not resp.ok:
            stale, s_meta = _cache_get_with_meta(cache_key, persist=True, allow_stale=True)
            if stale is not None and s_meta is not None:
                return {**stale, "data_status": "cached", "is_cached": True, "retrieved_at": s_meta.get("created_at")}
            return {"available": False, "data_status": "unavailable", "is_cached": False, "days": {}, "reason": f"Open-Meteo HTTP {resp.status_code}"}

        raw_json = resp.json()
        daily = raw_json.get("daily") or {}
        dates = daily.get("time") or []
        tmax = daily.get("temperature_2m_max") or []
        tmin = daily.get("temperature_2m_min") or []
        precip = daily.get("precipitation_probability_max") or []
        codes = daily.get("weathercode") or []

        # Parse optional hourly Open-Meteo breakdown by date without assuming presence
        hourly = raw_json.get("hourly") or {}
        h_times = hourly.get("time") or []
        h_temps = hourly.get("temperature_2m") or []
        h_precips = hourly.get("precipitation_probability") or []
        h_codes = hourly.get("weathercode") or []
        hourly_by_day: dict[str, list[tuple[int, int, int, float | None]]] = {}
        for idx_h, ts_str in enumerate(h_times):
            if "T" not in str(ts_str):
                continue
            day_part, hr_part = str(ts_str).split("T", 1)
            try:
                hr_int = int(hr_part.split(":")[0])
            except Exception:
                continue
            hp = int(h_precips[idx_h]) if idx_h < len(h_precips) and h_precips[idx_h] is not None else 0
            hc = int(h_codes[idx_h]) if idx_h < len(h_codes) and h_codes[idx_h] is not None else 0
            ht = float(h_temps[idx_h]) if idx_h < len(h_temps) and h_temps[idx_h] is not None else None
            hourly_by_day.setdefault(day_part, []).append((hr_int, hp, hc, ht))

        days_map: dict[str, dict[str, Any]] = {}
        for i, d_str in enumerate(dates):
            p_val = int(precip[i]) if i < len(precip) and precip[i] is not None else 0
            w_code = int(codes[i]) if i < len(codes) and codes[i] is not None else 0
            t_max_v = float(tmax[i]) if i < len(tmax) and tmax[i] is not None else None
            t_min_v = float(tmin[i]) if i < len(tmin) and tmin[i] is not None else None
            days_map[d_str] = _assess_day_weather(
                d_str, t_max_v, t_min_v, p_val, w_code, hourly_by_day.get(d_str, [])
            )

        now_str = _now_iso()
        payload = {
            "available": True,
            "data_status": "live",
            "is_cached": False,
            "retrieved_at": now_str,
            "days": days_map,
            "source": "Open-Meteo Live Forecast",
        }
        _cache_set(cache_key, payload, ttl=3600.0, persist=True)
        return payload
    except Exception as exc:
        stale, s_meta = _cache_get_with_meta(cache_key, persist=True, allow_stale=True)
        if stale is not None and s_meta is not None:
            return {**stale, "data_status": "cached", "is_cached": True, "retrieved_at": s_meta.get("created_at")}
        return {"available": False, "data_status": "unavailable", "is_cached": False, "days": {}, "reason": f"Weather API unavailable ({exc.__class__.__name__})"}


def discover_destination_venues(
    destination_name: str,
    dst_lat: float | None,
    dst_lon: float | None,
    num_travellers: int = 1,
    num_days: int = 3,
    currency: str = "INR",
    accommodation_tier: str = "Mid-Range Safe Stay",
    food_preference: str = "Balanced Local Cuisine",
    interests: list[str] | None = None,
) -> dict[str, Any]:
    """
    Discover real accommodations, restaurants, attractions, and transport hubs
    around the destination via OpenStreetMap Overpass with Nominatim fallback.
    Never invents fake venue names when live discovery is unavailable.
    """
    checked_at = _now_iso()
    travellers = max(1, int(num_travellers))
    nights = max(1, int(num_days) - 1)
    rooms = max(1, math.ceil(travellers / 2))
    interests = interests or ["Heritage & Museums", "Nature & Parks"]
    tier_l = accommodation_tier.lower()
    food_l = food_preference.lower()

    if dst_lat is None or dst_lon is None:
        g = search_locations(destination_name, limit=1)
        if g.get("available") and g.get("results"):
            dst_lat = float(g["results"][0]["lat"])
            dst_lon = float(g["results"][0]["lon"])

    hotels_raw: list[dict[str, Any]] = []
    restaurants_raw: list[dict[str, Any]] = []
    attractions_raw: list[dict[str, Any]] = []
    poi_source_status = "unavailable"
    overpass_error: str | None = None

    if dst_lat is not None and dst_lon is not None:
        cache_key = f"disc_pois:{round(dst_lat, 3)}:{round(dst_lon, 3)}"
        cached_pois = _cache_get(cache_key, ttl=_DISCOVERY_CACHE_TTL, persist=True)
        if cached_pois is not None:
            hotels_raw = cached_pois["hotels"]
            restaurants_raw = cached_pois["restaurants"]
            attractions_raw = cached_pois["attractions"]
            poi_source_status = cached_pois["source_status"]
        else:
            radius_m = 4500
            ql = f"""
            [out:json][timeout:10];
            (
              nwr["tourism"~"^(hotel|hostel|guest_house|apartment|resort)$"](around:{radius_m},{dst_lat},{dst_lon});
              nwr["amenity"~"^(restaurant|cafe|fast_food|food_court)$"](around:{radius_m},{dst_lat},{dst_lon});
              nwr["tourism"~"^(attraction|museum|viewpoint|gallery|theme_park|zoo)$"](around:{radius_m},{dst_lat},{dst_lon});
              node["leisure"="park"](around:{radius_m},{dst_lat},{dst_lon});
            );
            out center tags 180;
            """
            ovp = _post_overpass(ql, timeout=8.5, max_total_seconds=9.5)
            if ovp["available"]:
                poi_source_status = f"OpenStreetMap Overpass ({ovp['endpoint']})"
                for el in ovp["elements"]:
                    tags = el.get("tags", {}) or {}
                    elat = el.get("lat") or (el.get("center") or {}).get("lat")
                    elon = el.get("lon") or (el.get("center") or {}).get("lon")
                    if elat is None or elon is None:
                        continue
                    name = (tags.get("name") or "").strip()
                    if not name:
                        continue
                    elat_f, elon_f = float(elat), float(elon)
                    dist_km = round(haversine_km(dst_lat, dst_lon, elat_f, elon_f), 2)
                    t_tag = tags.get("tourism", "")
                    a_tag = tags.get("amenity", "")
                    item = {
                        "id": f"osm_{el.get('type', 'n')}_{el.get('id', '')}",
                        "name": name,
                        "lat": elat_f,
                        "lon": elon_f,
                        "distance_km": dist_km,
                        "tags": tags,
                        "source": poi_source_status,
                        "verified_venue": True,
                    }
                    if t_tag in ("hotel", "hostel", "guest_house", "apartment", "resort"):
                        item["category"] = t_tag
                        hotels_raw.append(item)
                    elif a_tag in ("restaurant", "cafe", "fast_food", "food_court"):
                        item["category"] = a_tag
                        restaurants_raw.append(item)
                    else:
                        item["category"] = t_tag or tags.get("leisure", "attraction")
                        attractions_raw.append(item)
            else:
                overpass_error = ovp["error"]

            # Nominatim fallback if Overpass failed or missed categories
            if not hotels_raw:
                hotels_raw.extend(_fallback_nominatim_pois(destination_name, dst_lat, dst_lon, "hotel", "hotel", limit=5))
            if not restaurants_raw:
                restaurants_raw.extend(_fallback_nominatim_pois(destination_name, dst_lat, dst_lon, "restaurant", "restaurant", limit=5))
            if not attractions_raw:
                for q_kw, q_cat in (("museum", "museum"), ("palace", "attraction"), ("park", "park"), ("garden", "park")):
                    if len(attractions_raw) >= 6:
                        break
                    attractions_raw.extend(_fallback_nominatim_pois(destination_name, dst_lat, dst_lon, q_kw, q_cat, limit=4))

            if (hotels_raw or restaurants_raw or attractions_raw) and poi_source_status == "unavailable":
                poi_source_status = "OpenStreetMap Nominatim (Overpass fallback)"

            if hotels_raw or restaurants_raw or attractions_raw:
                _cache_set(
                    cache_key,
                    {
                        "hotels": hotels_raw,
                        "restaurants": restaurants_raw,
                        "attractions": attractions_raw,
                        "source_status": poi_source_status,
                    },
                    ttl=_DISCOVERY_CACHE_TTL,
                    persist=True,
                )

    # ---- Score & Enrich Hotels ----------------------------------------------
    base_nightly_inr = {
        "budget": 1400.0,
        "hostel": 950.0,
        "mid-range": 2600.0,
        "comfort": 4800.0,
    }
    tier_rate = 2600.0
    for k, v in base_nightly_inr.items():
        if k in tier_l:
            tier_rate = v
            break

    hotels: list[dict[str, Any]] = []
    seen_h: set[str] = set()
    for h in hotels_raw[:15]:
        nm = h["name"]
        if nm.lower() in seen_h:
            continue
        seen_h.add(nm.lower())
        tags = h.get("tags", {})
        cat = h.get("category", "hotel")
        stars = tags.get("stars", "")
        mult = 1.0
        if cat in ("hostel", "guest_house"):
            mult = 0.65
        elif cat == "resort":
            mult = 1.65
        elif stars in ("4", "5"):
            mult = 1.55
        elif stars == "3":
            mult = 1.1
        per_night = convert_from_inr(tier_rate * mult, currency)
        total_stay = round(per_night * nights * rooms, 2)
        amenities = []
        if tags.get("internet_access") in ("yes", "wlan"):
            amenities.append("Wi-Fi")
        if tags.get("wheelchair") == "yes":
            amenities.append("Wheelchair Accessible")
        if tags.get("air_conditioning") == "yes":
            amenities.append("A/C")
        if not amenities:
            amenities.append(cat.replace("_", " ").title())
        q_hotel = quote_plus(f"{nm} {destination_name.split(',')[0]}")
        hotels.append({
            "id": h["id"],
            "name": nm,
            "accommodation_type": "Hostel" if cat == "hostel" else ("Guest House" if cat == "guest_house" else ("Resort" if cat == "resort" else "Hotel")),
            "location": h.get("address") or destination_name,
            "lat": h["lat"],
            "lon": h["lon"],
            "distance_from_center_km": h["distance_km"],
            "cost_per_night": per_night,
            "nights": nights,
            "num_rooms": rooms,
            "total_cost": total_stay,
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "amenities": amenities,
            "rating_info": f"{stars}-star (OSM tag)" if stars else "OSM community listing (check booking site for ratings)",
            "cancellation_info": "Verify free cancellation & check-in policy on booking portal",
            "booking_url": tags.get("website") or f"https://www.booking.com/searchresults.html?ss={q_hotel}",
            "osm_tags": {
                k: tags[k]
                for k in ("phone", "contact:phone", "website", "opening_hours", "internet_access", "wheelchair", "reception", "24/7", "stars")
                if tags.get(k)
            },
            "source": h["source"],
            "last_checked_at": checked_at,
            "verified_property": True,
        })

    if not hotels:
        # Honest fallback when OSM/Nominatim unavailable — explicitly marked unverified
        per_night = convert_from_inr(tier_rate, currency)
        hotels.append({
            "id": "area_stay_unverified",
            "name": f"Central Safe Stay Zone — {destination_name.split(',')[0].strip()} (Unverified)",
            "accommodation_type": "Hostel" if "hostel" in tier_l else "Hotel",
            "location": destination_name,
            "lat": dst_lat,
            "lon": dst_lon,
            "distance_from_center_km": 0.0,
            "cost_per_night": per_night,
            "nights": nights,
            "num_rooms": rooms,
            "total_cost": round(per_night * nights * rooms, 2),
            "currency": currency,
            "pricing_type": "estimated_benchmark",
            "amenities": ["Central Area Placeholder (OSM API Unavailable)"],
            "rating_info": "Live property lookup unavailable — check verified listings before booking",
            "cancellation_info": "Not verified",
            "booking_url": f"https://www.booking.com/searchresults.html?ss={quote_plus(destination_name)}",
            "source": f"Distance-tier benchmark ({overpass_error or 'Live OSM unavailable'})",
            "last_checked_at": checked_at,
            "verified_property": False,
        })
    else:
        hotels.sort(key=lambda x: (x["total_cost"], x["distance_from_center_km"]))

    # ---- Score & Enrich Restaurants -----------------------------------------
    meal_base_inr = 220.0 if "budget" in food_l else (380.0 if "cafe" in food_l else 300.0)
    restaurants: list[dict[str, Any]] = []
    seen_r: set[str] = set()
    for r in restaurants_raw[:25]:
        nm = r["name"]
        if nm.lower() in seen_r:
            continue
        seen_r.add(nm.lower())
        tags = r.get("tags", {})
        cat = r.get("category", "restaurant")
        diet_veg = tags.get("diet:vegetarian", "")
        diet_vegan = tags.get("diet:vegan", "")
        cuisine = tags.get("cuisine", cat).replace(";", ", ").replace("_", " ").title()
        veg_match = ("vegetarian" in food_l and diet_veg in ("yes", "only")) or ("vegan" in food_l and diet_vegan in ("yes", "only"))
        est_meal_inr = meal_base_inr * (0.78 if cat in ("cafe", "fast_food") else 1.0)
        restaurants.append({
            "id": r["id"],
            "name": nm,
            "category": cat.replace("_", " ").title(),
            "cuisine": cuisine,
            "vegetarian_friendly": diet_veg in ("yes", "only") or "veg" in nm.lower(),
            "dietary_match": veg_match,
            "opening_hours": tags.get("opening_hours", "Typical hours ~08:00–22:30 (verify)"),
            "accessibility": "Wheelchair accessible" if tags.get("wheelchair") == "yes" else "Check entrance on arrival",
            "lat": r["lat"],
            "lon": r["lon"],
            "distance_km": r["distance_km"],
            "estimated_meal_cost_per_person": convert_from_inr(est_meal_inr, currency),
            "pricing_type": "estimated_benchmark",
            "price_note": "Estimated meal budget (OSM does not publish live menu prices)",
            "source": r["source"],
            "verified_venue": True,
        })

    if "vegetarian" in food_l or "vegan" in food_l:
        restaurants.sort(key=lambda x: (not x["dietary_match"], not x["vegetarian_friendly"], x["distance_km"]))
    else:
        restaurants.sort(key=lambda x: (x["distance_km"], x["estimated_meal_cost_per_person"]))

    # ---- Score & Enrich Attractions -----------------------------------------
    attractions: list[dict[str, Any]] = []
    seen_a: set[str] = set()
    interest_words = {w.lower() for item in interests for w in item.replace("&", " ").split() if len(w) > 2}
    for a in attractions_raw[:25]:
        nm = a["name"]
        if nm.lower() in seen_a:
            continue
        seen_a.add(nm.lower())
        tags = a.get("tags", {})
        cat = a.get("category", "attraction")
        fee_tag = str(tags.get("fee", "")).lower()
        is_free = fee_tag == "no" or cat in ("park", "viewpoint")
        entry_inr = 0.0 if is_free else (250.0 if cat == "museum" else (450.0 if cat == "theme_park" else 180.0))
        indoor = cat in ("museum", "gallery")
        text_blob = f"{nm} {cat} {tags.get('historic', '')}".lower()
        match_score = sum(1 for w in interest_words if w in text_blob)
        attractions.append({
            "id": a["id"],
            "name": nm,
            "category": cat.replace("_", " ").title(),
            "lat": a["lat"],
            "lon": a["lon"],
            "distance_km": a["distance_km"],
            "opening_hours": tags.get("opening_hours", "09:00–17:30 (verify locally)"),
            "is_free": is_free,
            "indoor": indoor,
            "estimated_ticket_per_person": convert_from_inr(entry_inr, currency),
            "pricing_type": "osm_free_tag" if fee_tag == "no" else "estimated_benchmark",
            "interest_match": match_score,
            "source": a["source"],
            "verified_venue": True,
        })

    attractions.sort(key=lambda x: (-x["interest_match"], x["distance_km"]))

    return {
        "destination_name": destination_name,
        "center": {"lat": dst_lat, "lon": dst_lon},
        "source_status": poi_source_status,
        "overpass_error": overpass_error,
        "hotels": hotels,
        "restaurants": restaurants,
        "attractions": attractions,
        "last_checked_at": checked_at,
    }


def fetch_destination_safety_summary(
    dst_lat: float | None,
    dst_lon: float | None,
    src_lat: float | None = None,
    src_lon: float | None = None,
    radius_m: int = 1500,
) -> dict[str, Any]:
    """
    Retrieve multi-tier safety intelligence (Live Overpass -> Nominatim fallback -> Cached snapshot -> Local Community Reports)
    without ever falsely claiming safety from absent verified reports or hiding partial availability.
    """
    if dst_lat is None or dst_lon is None:
        return {
            "available": False,
            "facilities_available": False,
            "data_status": "unavailable",
            "status_label": "External service unavailable",
            "is_cached": False,
            "facility_source": "None",
            "retrieved_at": None,
            "message": "Destination coordinates missing — unable to run OpenStreetMap safety lookups.",
            "police_count": 0,
            "hospital_count": 0,
            "pharmacy_count": 0,
            "transit_count": 0,
            "police_stations": [],
            "hospitals": [],
            "pharmacies": [],
            "public_transport": [],
            "verified_reports_count": 0,
            "pending_reports_count": 0,
            "verified_reports": [],
            "pending_reports": [],
            "verified_reports_note": "No coordinates resolved; verified community reports not checked.",
            "pending_reports_note": "No coordinates resolved; moderation queue not checked.",
            "facility_disclaimer": "OSM facility counts do not verify live operation or physical safety.",
            "lighting_status": "unavailable",
            "after_dark_guidance": "Verify local emergency contacts and hotel neighborhood lighting on arrival.",
        }

    ctx = fetch_safety_intelligence(
        float(dst_lat),
        float(dst_lon),
        radius_m=radius_m,
        max_safety_seconds=10.0,
        allow_nominatim_fallback=True,
    )
    origin_ctx = (
        fetch_safety_intelligence(float(src_lat), float(src_lon), radius_m=1200, max_safety_seconds=6.0, allow_nominatim_fallback=True)
        if src_lat is not None and src_lon is not None
        else None
    )
    reps = ctx.get("community_reports") or {}
    lit = ctx.get("lighting") or {}
    ver_cnt = int(reps.get("verified_count", 0))
    pend_cnt = int(reps.get("pending_count", 0))
    data_status = str(ctx.get("data_status") or ("live" if ctx.get("overpass_available") else "unavailable"))
    fac_ok = bool(ctx.get("facilities_available") or ctx.get("overpass_available"))

    status_labels = {
        "live": "Live data available",
        "cached": "Cached data available",
        "partial": "Partial information available",
        "unavailable": "External service unavailable",
    }
    status_label = status_labels.get(data_status, "Partial information available")

    ver_note = (
        f"{ver_cnt} verified community hazard report(s) within {radius_m} m"
        if ver_cnt > 0
        else f"0 verified community reports available within {radius_m} m — absence of verified reports does NOT indicate the area is safe or incident-free."
    )
    pend_note = (
        f"{pend_cnt} unverified report(s) currently awaiting moderator review within {radius_m} m"
        if pend_cnt > 0
        else "0 pending-review community reports awaiting moderation in this radius."
    )

    pol_c = len(ctx.get("police_stations", []))
    hosp_c = len(ctx.get("hospitals", []))
    ph_c = len(ctx.get("pharmacies", []))
    tr_c = len(ctx.get("public_transport", []))
    src_str = ctx.get("facility_source") or "OpenStreetMap"
    ret_at = str(ctx.get("retrieved_at") or "")[:19]

    if ctx.get("is_cached"):
        msg = (
            f"Cached facility snapshot ({src_str}, retrieved {ret_at} UTC — not live-verified): "
            f"{pol_c} police, {hosp_c} hospitals/clinics, {ph_c} pharmacies, {tr_c} transit stops."
        )
    elif fac_ok and ctx.get("overpass_available"):
        msg = (
            f"Live OpenStreetMap Overpass ({ctx.get('overpass_endpoint')}): "
            f"{pol_c} police, {hosp_c} hospitals/clinics, {ph_c} pharmacies, {tr_c} transit stops."
        )
    elif fac_ok:
        msg = (
            f"Fallback facility lookup via {src_str} (checked {ret_at} UTC; live Overpass timed out): "
            f"{pol_c} police, {hosp_c} hospitals/clinics, {ph_c} pharmacies, {tr_c} transit stops."
        )
    else:
        msg = (
            f"External OSM facility retrieval unavailable ({ctx.get('overpass_error')}); no cached facility snapshot found. "
            f"Community reports checked locally ({ver_cnt} verified, {pend_cnt} pending review)."
        )

    return {
        "available": fac_ok,
        "overpass_available": bool(ctx.get("overpass_available")),
        "facilities_available": fac_ok,
        "data_status": data_status,
        "status_label": status_label,
        "is_cached": bool(ctx.get("is_cached")),
        "facility_source": src_str,
        "retrieved_at": ctx.get("retrieved_at"),
        "fallback_note": ctx.get("fallback_note"),
        "overpass_error": ctx.get("overpass_error"),
        "police_count": pol_c,
        "hospital_count": hosp_c,
        "pharmacy_count": ph_c,
        "transit_count": tr_c,
        "police_stations": ctx.get("police_stations", [])[:8],
        "hospitals": ctx.get("hospitals", [])[:8],
        "pharmacies": ctx.get("pharmacies", [])[:8],
        "public_transport": ctx.get("public_transport", [])[:8],
        "verified_reports_count": ver_cnt,
        "pending_reports_count": pend_cnt,
        "verified_reports": reps.get("verified", []),
        "pending_reports": reps.get("pending_unverified", []),
        "verified_reports_note": ver_note,
        "pending_reports_note": pend_note,
        "facility_disclaimer": "OSM facility records indicate community-mapped locations only and do NOT verify live staffing, hours, or physical safety.",
        "lighting_status": lit.get("status", "unavailable"),
        "lighting_pct": lit.get("lit_pct_of_tagged"),
        "lighting_error": lit.get("error"),
        "origin_available": bool(origin_ctx and origin_ctx.get("facilities_available")),
        "origin_police_count": len(origin_ctx.get("police_stations", [])) if origin_ctx else 0,
        "after_dark_guidance": (
            "Verified hazard reports exist nearby — avoid late evening walks in unlit zones and prefer app cabs."
            if ver_cnt > 0
            else "Schedule outdoor sightseeing during daylight (08:30–18:00) and verify hotel street lighting on arrival."
        ),
        "message": msg,
    }
