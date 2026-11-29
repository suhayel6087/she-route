"""Genuine OpenStreetMap (Nominatim, OSRM, Overpass) geo & safety intelligence service."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import time
from threading import Lock, Semaphore
from typing import Any

import requests

from core import config
from core.database import db_session

_CACHE_LOCK = Lock()
_CACHE: dict[str, tuple[float, float, Any]] = {}
_GEO_CACHE_TTL_SECONDS = 3600.0
_OSM_CACHE_TTL_SECONDS = 600.0
_OSM_NEG_CACHE_TTL_SECONDS = 45.0
_RETAINED_CACHE_MAX_AGE_SECONDS = 7 * 24 * 3600.0  # Keep last known OSM snapshot up to 7 days for fallback reuse

_ENDPOINT_COOLDOWN_LOCK = Lock()
_ENDPOINT_COOLDOWN_UNTIL: dict[str, float] = {}
_ENDPOINT_COOLDOWN_REASON: dict[str, str] = {}
_ENDPOINT_COOLDOWN_SECONDS = 60.0

# Overpass public servers enforce strict per-IP concurrency limits; serialize to avoid 429 spikes
_OVERPASS_GATE = Semaphore(1)

_NOMINATIM_LOCK = Lock()
_LAST_NOMINATIM_TS = 0.0

_HTTP = requests.Session()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cache_get_with_meta(
    key: str,
    ttl: float | None = None,
    persist: bool = True,
    allow_stale: bool = False,
    stale_max_age_seconds: float = _RETAINED_CACHE_MAX_AGE_SECONDS,
) -> tuple[Any | None, dict[str, Any] | None]:
    """Retrieve a cached payload with freshness and creation-timestamp metadata."""
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is not None:
            ts, entry_ttl, val = entry
            effective_ttl = entry_ttl if ttl is None else min(ttl, entry_ttl)
            age = time.time() - ts
            if age <= effective_ttl:
                is_neg = isinstance(val, dict) and not (val.get("overpass_available", True) and val.get("available", True))
                if not (allow_stale and is_neg):
                    created_at = val.get("retrieved_at") if isinstance(val, dict) else None
                    return val, {"is_stale": False, "created_at": created_at or _now_iso(), "age_seconds": round(age, 1)}
            if age > effective_ttl:
                _CACHE.pop(key, None)

    if persist:
        try:
            with db_session() as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS geo_cache (cache_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, expires_at REAL NOT NULL, created_at TEXT NOT NULL)"
                )
                row = conn.execute(
                    "SELECT payload_json, expires_at, created_at FROM geo_cache WHERE cache_key = ?",
                    (key,),
                ).fetchone()
                if row is not None:
                    now_ts = time.time()
                    exp_ts = float(row["expires_at"])
                    created_str = str(row["created_at"] or "")
                    try:
                        created_ts = datetime.fromisoformat(created_str).timestamp()
                        age_sec = max(0.0, now_ts - created_ts)
                    except Exception:
                        age_sec = max(0.0, now_ts - exp_ts)

                    if exp_ts >= now_ts:
                        val = json.loads(row["payload_json"])
                        with _CACHE_LOCK:
                            _CACHE[key] = (now_ts, exp_ts - now_ts, val)
                        return val, {"is_stale": False, "created_at": created_str, "age_seconds": round(age_sec, 1)}

                    if age_sec <= stale_max_age_seconds:
                        if allow_stale:
                            val = json.loads(row["payload_json"])
                            return val, {"is_stale": True, "created_at": created_str, "age_seconds": round(age_sec, 1)}
                    else:
                        conn.execute("DELETE FROM geo_cache WHERE cache_key = ?", (key,))
        except Exception:
            pass
    return None, None


def _cache_get(key: str, ttl: float | None = None, persist: bool = True) -> Any | None:
    val, _ = _cache_get_with_meta(key, ttl=ttl, persist=persist, allow_stale=False)
    return val


def _cache_set(key: str, val: Any, ttl: float = _OSM_CACHE_TTL_SECONDS, persist: bool = False) -> None:
    with _CACHE_LOCK:
        if len(_CACHE) > 400:
            _CACHE.clear()
        _CACHE[key] = (time.time(), ttl, val)
    if persist:
        try:
            now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
            expires_at = time.time() + ttl
            payload_json = json.dumps(val)
            with db_session() as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS geo_cache (cache_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, expires_at REAL NOT NULL, created_at TEXT NOT NULL)"
                )
                conn.execute(
                    "INSERT OR REPLACE INTO geo_cache (cache_key, payload_json, expires_at, created_at) VALUES (?, ?, ?, ?)",
                    (key, payload_json, expires_at, now_iso),
                )
        except Exception:
            pass


def clear_geo_cache() -> None:
    """Clear in-memory and persistent geo caches and endpoint cooldowns."""
    with _CACHE_LOCK:
        _CACHE.clear()
    with _ENDPOINT_COOLDOWN_LOCK:
        _ENDPOINT_COOLDOWN_UNTIL.clear()
        _ENDPOINT_COOLDOWN_REASON.clear()
    try:
        with db_session() as conn:
            conn.execute("DELETE FROM geo_cache")
    except Exception:
        pass


def _is_endpoint_cooled_down(endpoint: str) -> bool:
    with _ENDPOINT_COOLDOWN_LOCK:
        until = _ENDPOINT_COOLDOWN_UNTIL.get(endpoint, 0.0)
        return time.time() < until


def _mark_endpoint_cooldown(endpoint: str, seconds: float = _ENDPOINT_COOLDOWN_SECONDS, reason: str = "") -> None:
    with _ENDPOINT_COOLDOWN_LOCK:
        _ENDPOINT_COOLDOWN_UNTIL[endpoint] = time.time() + seconds
        if reason:
            _ENDPOINT_COOLDOWN_REASON[endpoint] = reason


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _point_to_segment_m(lat: float, lon: float, a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    """Accurate local equirectangular point-to-line-segment distance in meters."""
    cos_lat = math.cos(math.radians(lat))
    m_per_deg_lat = 111320.0
    m_per_deg_lon = 111320.0 * cos_lat

    ax, ay = (a_lon - lon) * m_per_deg_lon, (a_lat - lat) * m_per_deg_lat
    bx, by = (b_lon - lon) * m_per_deg_lon, (b_lat - lat) * m_per_deg_lat
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-9:
        return math.hypot(ax, ay)
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / seg_len_sq))
    px, py = ax + t * dx, ay + t * dy
    return math.hypot(px, py)


def _min_distance_to_coords_m(lat: float, lon: float, coords: list[list[float]]) -> float:
    if not coords:
        return float("inf")
    if len(coords) == 1:
        return haversine_km(lat, lon, coords[0][0], coords[0][1]) * 1000.0
    step = max(1, len(coords) // 250)
    sampled = coords[::step]
    if coords[-1] != sampled[-1]:
        sampled.append(coords[-1])
    return min(
        _point_to_segment_m(lat, lon, a[0], a[1], b[0], b[1])
        for a, b in zip(sampled[:-1], sampled[1:])
    )


def _respect_nominatim_rate_limit() -> None:
    global _LAST_NOMINATIM_TS
    min_gap = float(getattr(config, "NOMINATIM_MIN_INTERVAL_SECONDS", 1.05))
    with _NOMINATIM_LOCK:
        elapsed = time.time() - _LAST_NOMINATIM_TS
        if _LAST_NOMINATIM_TS > 0 and elapsed < min_gap:
            time.sleep(min_gap - elapsed)
        _LAST_NOMINATIM_TS = time.time()


def search_locations(query: str, limit: int = 6) -> dict[str, Any]:
    """Query Nominatim with caching and policy-compliant rate limiting."""
    clean_q = " ".join((query or "").split())
    if len(clean_q) < 2:
        return {"available": True, "source": "OpenStreetMap Nominatim", "results": [], "error": None}

    cache_key = f"nom:{clean_q.lower()}:{limit}"
    cached = _cache_get(cache_key, ttl=_GEO_CACHE_TTL_SECONDS)
    if cached is not None:
        return cached

    _respect_nominatim_rate_limit()
    nom_read = float(getattr(config, "NOMINATIM_TIMEOUT_SECONDS", 6.0))
    try:
        resp = _HTTP.get(
            f"{config.NOMINATIM_URL}/search",
            params={"q": clean_q, "format": "jsonv2", "addressdetails": 1, "limit": limit},
            headers={"User-Agent": config.USER_AGENT, "Accept-Language": "en"},
            timeout=(3.5, min(nom_read, 8.0)),
        )
        resp.raise_for_status()
        raw = resp.json()
        if not isinstance(raw, list):
            return {
                "available": False,
                "source": "OpenStreetMap Nominatim",
                "results": [],
                "error": "Location search returned an unexpected response format.",
            }
        results = []
        for item in raw:
            addr = item.get("address", {}) or {}
            results.append({
                "name": item.get("name") or item.get("display_name", "").split(",")[0].strip(),
                "display_name": item.get("display_name", ""),
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
                "osm_id": str(item.get("osm_id", "")),
                "state": addr.get("state", ""),
                "country": addr.get("country", ""),
                "type": item.get("type", ""),
            })
        payload = {
            "available": True,
            "source": "OpenStreetMap Nominatim",
            "results": results,
            "error": None,
        }
        _cache_set(cache_key, payload, ttl=_GEO_CACHE_TTL_SECONDS, persist=bool(results))
        return payload
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else "HTTP"
        return {
            "available": False,
            "source": "OpenStreetMap Nominatim",
            "results": [],
            "error": f"Location search unavailable (Nominatim HTTP {code}).",
        }
    except requests.RequestException as exc:
        return {
            "available": False,
            "source": "OpenStreetMap Nominatim",
            "results": [],
            "error": f"Location search unavailable (Nominatim {exc.__class__.__name__}).",
        }


def geocode_place(query: str) -> dict[str, Any]:
    """
    Resolve a place string to coordinates via Nominatim without mutating user text.
    If a comma-separated string yields no match, tries reversing comma parts once.
    """
    clean_q = " ".join((query or "").split())
    if len(clean_q) < 2:
        return {
            "found": False,
            "available": True,
            "lat": None,
            "lon": None,
            "ambiguous": False,
            "candidates": [],
            "error": "Location text is too short to geocode.",
        }

    res = search_locations(clean_q, limit=3)
    if not res["available"]:
        return {
            "found": False,
            "available": False,
            "lat": None,
            "lon": None,
            "ambiguous": False,
            "candidates": [],
            "error": res["error"],
        }

    results = res["results"]
    if not results and "," in clean_q:
        parts = [p.strip() for p in clean_q.split(",") if p.strip()]
        if len(parts) >= 2:
            reversed_q = ", ".join(reversed(parts))
            alt_res = search_locations(reversed_q, limit=3)
            if alt_res["available"] and alt_res["results"]:
                results = alt_res["results"]

    if not results:
        return {
            "found": False,
            "available": True,
            "lat": None,
            "lon": None,
            "ambiguous": False,
            "candidates": [],
            "error": (
                f"No OpenStreetMap match found for '{clean_q}'. "
                "Please provide a more specific location (e.g., include city, state, or country)."
            ),
        }

    top = results[0]
    return {
        "found": True,
        "available": True,
        "lat": float(top["lat"]),
        "lon": float(top["lon"]),
        "display_name": top["display_name"],
        "ambiguous": len(results) > 1,
        "candidates": results,
        "error": None,
    }


def _overpass_endpoints() -> list[str]:
    eps = [u.strip() for u in getattr(config, "OVERPASS_ENDPOINTS", []) if u and u.strip()]
    if eps:
        return eps
    primary = getattr(config, "OVERPASS_URL", "").strip()
    return [primary] if primary else ["https://overpass-api.de/api/interpreter"]


def _post_overpass(ql: str, timeout: float | None = None, max_total_seconds: float = 8.0) -> dict[str, Any]:
    """
    Execute an Overpass QL query with strict (connect, read) timeouts,
    concurrency gating, limited backoff retry on transient 502/503/504,
    endpoint cooldowns, bounded duration, and exact HTTP status reporting.
    """
    read_timeout = min(float(timeout or getattr(config, "OVERPASS_TIMEOUT_SECONDS", 6.0)), 8.5)
    endpoints = _overpass_endpoints()
    healthy = [ep for ep in endpoints if not _is_endpoint_cooled_down(ep)]
    if not healthy:
        with _ENDPOINT_COOLDOWN_LOCK:
            reasons = [f"{ep}: {_ENDPOINT_COOLDOWN_REASON.get(ep, 'cooldown after recent failure')}" for ep in endpoints[:2]]
        return {
            "available": False,
            "elements": [],
            "endpoint": None,
            "error": f"Overpass API unavailable ({'; '.join(reasons)}).",
        }
    candidates = healthy[:2]  # Try at most 2 healthy endpoints per query

    errors: list[str] = []
    deadline = time.monotonic() + max_total_seconds

    with _OVERPASS_GATE:
        for ep_idx, endpoint in enumerate(candidates):
            max_tries = 2 if len(candidates) == 1 else 1
            for attempt in range(max_tries):
                remaining = deadline - time.monotonic()
                if remaining <= 0.6:
                    errors.append(f"{endpoint}: Time budget exceeded")
                    return {
                        "available": False,
                        "elements": [],
                        "endpoint": None,
                        "error": f"Overpass API unavailable ({'; '.join(errors)}).",
                    }
                if ep_idx == 0 and len(candidates) > 1:
                    per_req_read = min(read_timeout, max(3.5, remaining * 0.55))
                else:
                    per_req_read = min(read_timeout, max(1.5, remaining))
                try:
                    resp = _HTTP.post(
                        endpoint,
                        data={"data": ql},
                        headers={"User-Agent": config.USER_AGENT},
                        timeout=(3.0, per_req_read),
                    )
                    status = int(resp.status_code)
                    if status == 429:
                        reason = "HTTP 429"
                        errors.append(f"{endpoint}: {reason}")
                        _mark_endpoint_cooldown(endpoint, reason=reason)
                        break  # immediately try fallback endpoint instead of hammering 429 host
                    if status in (502, 503, 504):
                        reason = f"HTTP {status}"
                        errors.append(f"{endpoint}: {reason}")
                        _mark_endpoint_cooldown(endpoint, reason=reason)
                        if attempt + 1 < max_tries and (deadline - time.monotonic()) > 2.5:
                            time.sleep(0.35)
                            continue
                        break
                    if status >= 400:
                        errors.append(f"{endpoint}: HTTP {status}")
                        break

                    data = resp.json()
                    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
                        errors.append(f"{endpoint}: Invalid JSON payload")
                        _mark_endpoint_cooldown(endpoint, 20.0, reason="Invalid JSON payload")
                        break
                    return {
                        "available": True,
                        "elements": data["elements"],
                        "endpoint": endpoint,
                        "error": None,
                    }
                except requests.Timeout:
                    reason = f"Request timeout ({per_req_read:.1f}s)"
                    errors.append(f"{endpoint}: {reason}")
                    _mark_endpoint_cooldown(endpoint, reason=reason)
                    break
                except requests.RequestException as exc:
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    detail = f"HTTP {status}" if status else exc.__class__.__name__
                    errors.append(f"{endpoint}: {detail}")
                    _mark_endpoint_cooldown(endpoint, reason=detail)
                    break
                except ValueError:
                    errors.append(f"{endpoint}: Malformed JSON response")
                    _mark_endpoint_cooldown(endpoint, 20.0, reason="Malformed JSON response")
                    break

    return {
        "available": False,
        "elements": [],
        "endpoint": None,
        "error": f"Overpass API unavailable ({'; '.join(errors) or 'request failed'}).",
    }


def _fetch_overpass_facilities(
    lat: float,
    lon: float,
    radius_m: int,
    include_attractions: bool = True,
    max_total_seconds: float = 8.5,
) -> dict[str, Any]:
    """Fetch critical assistance facilities (and optionally attractions) without unbounded highway scans."""
    radius_m = max(300, min(5000, int(radius_m)))
    cache_key = f"ovp_fac:{round(lat, 3)}:{round(lon, 3)}:{radius_m}:{int(include_attractions)}"
    cached = _cache_get(cache_key, ttl=_OSM_CACHE_TTL_SECONDS)
    if cached is not None:
        return cached

    tourism_block = (
        f'nwr["tourism"~"^(attraction|museum|viewpoint)$"](around:{radius_m},{lat},{lon});\n'
        if include_attractions
        else ""
    )
    ql = f"""
    [out:json][timeout:10];
    (
      nwr["amenity"~"^(police|hospital|clinic|pharmacy|bus_station|toilets|drinking_water)$"](around:{radius_m},{lat},{lon});
      node["public_transport"="station"](around:{radius_m},{lat},{lon});
      node["railway"="station"](around:{radius_m},{lat},{lon});
      node["highway"="bus_stop"](around:{radius_m},{lat},{lon});
      {tourism_block}
    );
    out center tags 150;
    """
    res = _post_overpass(ql, timeout=min(8.5, max_total_seconds), max_total_seconds=max_total_seconds)
    if not res["available"]:
        err_payload = {
            "overpass_available": False,
            "overpass_error": res["error"],
            "overpass_endpoint": None,
            "police_stations": [],
            "hospitals": [],
            "pharmacies": [],
            "public_transport": [],
            "public_facilities": [],
            "attractions": [],
        }
        _cache_set(cache_key, err_payload, ttl=_OSM_NEG_CACHE_TTL_SECONDS)
        return err_payload

    police, hospitals, pharmacies, transit, facilities, attractions = [], [], [], [], [], []
    for el in res["elements"]:
        tags = el.get("tags", {}) or {}
        el_lat = el.get("lat") or (el.get("center") or {}).get("lat")
        el_lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if el_lat is None or el_lon is None:
            continue
        dist_m = int(round(haversine_km(lat, lon, float(el_lat), float(el_lon)) * 1000.0))
        amenity = tags.get("amenity", "")
        tourism = tags.get("tourism", "")
        name = tags.get("name") or tags.get("operator") or amenity or tourism or "Unnamed POI"
        entry = {
            "name": name,
            "lat": float(el_lat),
            "lon": float(el_lon),
            "distance_m": dist_m,
            "opening_hours": tags.get("opening_hours", "Not listed in OSM"),
            "source": "OpenStreetMap Overpass (Official/Public)",
        }
        if amenity == "police":
            entry["category"] = "Police Station"
            police.append(entry)
        elif amenity in ("hospital", "clinic"):
            entry["category"] = "Clinic" if amenity == "clinic" else "Hospital"
            hospitals.append(entry)
        elif amenity == "pharmacy":
            entry["category"] = "Pharmacy"
            pharmacies.append(entry)
        elif (
            amenity == "bus_station"
            or tags.get("public_transport") == "station"
            or tags.get("railway") == "station"
            or tags.get("highway") == "bus_stop"
        ):
            entry["category"] = "Public Transport"
            transit.append(entry)
        elif amenity in ("toilets", "drinking_water"):
            entry["category"] = amenity.replace("_", " ").title()
            facilities.append(entry)
        elif tourism:
            entry["category"] = f"Attraction ({tourism})"
            attractions.append(entry)

    for grp in (police, hospitals, pharmacies, transit, facilities, attractions):
        grp.sort(key=lambda x: x["distance_m"])

    payload = {
        "overpass_available": True,
        "overpass_error": None,
        "overpass_endpoint": res["endpoint"],
        "retrieved_at": _now_iso(),
        "police_stations": police[:30],
        "hospitals": hospitals[:30],
        "pharmacies": pharmacies[:30],
        "public_transport": transit[:35],
        "public_facilities": facilities[:30],
        "attractions": attractions[:30],
    }
    _cache_set(cache_key, payload, ttl=_OSM_CACHE_TTL_SECONDS, persist=True)
    return payload


def _nominatim_safety_search(query: str, lat: float, lon: float, radius_m: int, limit: int = 5) -> dict[str, Any]:
    """Bounded rate-limited Nominatim category lookup restricted around (lat, lon)."""
    clean_q = " ".join((query or "").split())
    cache_key = f"nom_cat:{clean_q.lower()}:{round(lat, 3)}:{round(lon, 3)}:{radius_m}"
    cached = _cache_get(cache_key, ttl=_GEO_CACHE_TTL_SECONDS, persist=True)
    if cached is not None:
        return cached

    _respect_nominatim_rate_limit()
    nom_read = min(float(getattr(config, "NOMINATIM_TIMEOUT_SECONDS", 6.0)), 6.0)
    deg_lat = max(0.015, (radius_m / 111000.0) * 1.4)
    deg_lon = max(0.015, deg_lat / max(0.25, math.cos(math.radians(lat))))
    viewbox = f"{lon - deg_lon:.5f},{lat + deg_lat:.5f},{lon + deg_lon:.5f},{lat - deg_lat:.5f}"
    try:
        resp = _HTTP.get(
            f"{config.NOMINATIM_URL}/search",
            params={
                "q": clean_q,
                "format": "jsonv2",
                "addressdetails": 1,
                "limit": limit,
                "viewbox": viewbox,
                "bounded": 1,
            },
            headers={"User-Agent": config.USER_AGENT, "Accept-Language": "en"},
            timeout=(3.0, nom_read),
        )
        resp.raise_for_status()
        raw = resp.json()
        items = raw if isinstance(raw, list) else []
        payload = {"available": True, "results": items, "error": None}
        _cache_set(cache_key, payload, ttl=_GEO_CACHE_TTL_SECONDS, persist=bool(items))
        return payload
    except requests.RequestException as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        detail = f"HTTP {code}" if code else exc.__class__.__name__
        return {"available": False, "results": [], "error": f"Nominatim {detail}"}


def _fetch_nominatim_safety_fallback(
    lat: float,
    lon: float,
    radius_m: int,
    max_total_seconds: float = 8.5,
) -> dict[str, Any]:
    """Sequential, rate-limited Nominatim fallback for safety facilities when Overpass fails."""
    cache_key = f"nom_saf:{round(lat, 3)}:{round(lon, 3)}:{radius_m}"
    cached = _cache_get(cache_key, ttl=_GEO_CACHE_TTL_SECONDS, persist=True)
    if cached is not None:
        return cached

    police, hospitals, pharmacies, transit = [], [], [], []
    deadline = time.monotonic() + max_total_seconds
    max_km = max(3.5, (radius_m / 1000.0) * 1.6)
    specs = [
        ("police station", "Police Station", police),
        ("hospital", "Hospital", hospitals),
        ("pharmacy", "Pharmacy", pharmacies),
        ("bus station", "Public Transport", transit),
    ]
    any_ok = False
    errors: list[str] = []

    def _run_cat(q_term: str, cat_label: str, target_list: list[dict[str, Any]]) -> bool:
        nonlocal any_ok
        if deadline - time.monotonic() < 1.1:
            errors.append("Nominatim fallback time budget reached")
            return False
        res = _nominatim_safety_search(q_term, lat, lon, radius_m, limit=5)
        if not res["available"]:
            errors.append(res["error"])
            return False
        any_ok = True
        for item in res["results"]:
            try:
                ilat, ilon = float(item["lat"]), float(item["lon"])
            except Exception:
                continue
            dist_km = haversine_km(lat, lon, ilat, ilon)
            if dist_km > max_km:
                continue
            name = item.get("name") or str(item.get("display_name", "")).split(",")[0].strip() or cat_label
            target_list.append({
                "name": name,
                "category": cat_label,
                "lat": ilat,
                "lon": ilon,
                "distance_m": int(round(dist_km * 1000.0)),
                "opening_hours": "Not listed via Nominatim (verify locally)",
                "source": "OpenStreetMap Nominatim (Fallback)",
            })
        return True

    for q_term, cat_label, target_list in specs:
        ok = _run_cat(q_term, cat_label, target_list)
        if not ok and not any_ok:
            break  # Avoid hammering Nominatim if offline/unreachable

    if any_ok and not hospitals and (deadline - time.monotonic()) >= 1.8:
        _run_cat("clinic", "Clinic", hospitals)
    if any_ok and not transit and (deadline - time.monotonic()) >= 1.8:
        _run_cat("railway station", "Public Transport", transit)

    if not any_ok:
        return {"available": False, "facilities_found": False, "zero_results": False, "error": "; ".join(errors) or "Nominatim fallback unavailable"}

    has_items = any(len(lst) > 0 for lst in (police, hospitals, pharmacies, transit))
    payload = {
        "available": True,
        "facilities_found": has_items,
        "zero_results": not has_items,
        "retrieved_at": _now_iso(),
        "police_stations": _dedupe_pois(police),
        "hospitals": _dedupe_pois(hospitals),
        "pharmacies": _dedupe_pois(pharmacies),
        "public_transport": _dedupe_pois(transit),
        "public_facilities": [],
        "attractions": [],
        "error": "; ".join(errors) if errors else None,
    }
    _cache_set(cache_key, payload, ttl=_GEO_CACHE_TTL_SECONDS, persist=has_items)
    return payload


def _lookup_retained_safety_cache(lat: float, lon: float, radius_m: int, include_attractions: bool) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Find the most recent retained SQLite safety facility snapshot around (lat, lon) without expiring stale entries prematurely."""
    r_lat, r_lon = round(lat, 3), round(lon, 3)
    radii_try = list(dict.fromkeys([radius_m, 1500, 1200, 1000, 800, 500]))
    keys_try: list[tuple[str, str]] = []
    for rad in radii_try:
        keys_try.append((f"ovp_fac:{r_lat}:{r_lon}:{rad}:{int(include_attractions)}", "OpenStreetMap Overpass"))
        keys_try.append((f"ovp_fac:{r_lat}:{r_lon}:{rad}:{int(not include_attractions)}", "OpenStreetMap Overpass"))
        keys_try.append((f"nom_saf:{r_lat}:{r_lon}:{rad}", "OpenStreetMap Nominatim Fallback"))

    for k, src_label in keys_try:
        val, meta = _cache_get_with_meta(k, persist=True, allow_stale=True)
        if not isinstance(val, dict):
            continue
        has_any = any(
            len(val.get(field, []) or []) > 0
            for field in ("police_stations", "hospitals", "pharmacies", "public_transport", "public_facilities")
        )
        if val.get("overpass_available") or (val.get("available") and has_any):
            return {**val, "_cached_origin_source": src_label}, meta
    return None, None


def _fetch_overpass_lighting(
    lat: float,
    lon: float,
    radius_m: int = 600,
    max_total_seconds: float = 6.0,
) -> dict[str, Any]:
    """Fetch only `lit`-tagged highway ways separately so lighting errors never block facility retrieval."""
    lit_radius = max(250, min(600, int(radius_m)))
    cache_key = f"ovp_lit:{round(lat, 3)}:{round(lon, 3)}:{lit_radius}"
    cached = _cache_get(cache_key, ttl=_OSM_CACHE_TTL_SECONDS)
    if cached is not None:
        return cached

    ql = f"""
    [out:json][timeout:10];
    way["highway"]["lit"](around:{lit_radius},{lat},{lon});
    out tags;
    """
    res = _post_overpass(ql, timeout=min(5.0, max_total_seconds), max_total_seconds=max_total_seconds)
    if not res["available"]:
        stale, meta = _cache_get_with_meta(cache_key, persist=True, allow_stale=True)
        if isinstance(stale, dict) and stale.get("status") in ("available", "no_tagged_ways"):
            return {
                **stale,
                "status": "cached" if stale["status"] == "available" else "no_tagged_ways",
                "is_cached": True,
                "retrieved_at": meta.get("created_at") if meta else None,
                "error": f"Live Overpass lighting unavailable ({res['error']}); showing cached snapshot.",
            }
        err_payload = {
            "status": "unavailable",
            "available": False,
            "is_cached": False,
            "lit_yes_ways": 0,
            "lit_no_ways": 0,
            "tagged_ways": 0,
            "lit_pct_of_tagged": None,
            "radius_m": lit_radius,
            "error": res["error"],
        }
        _cache_set(cache_key, err_payload, ttl=_OSM_NEG_CACHE_TTL_SECONDS)
        return err_payload

    lit_yes, lit_no = 0, 0
    for el in res["elements"]:
        lit = str((el.get("tags") or {}).get("lit", "")).lower()
        if lit in ("yes", "24/7", "automatic", "sunset-sunrise"):
            lit_yes += 1
        elif lit == "no":
            lit_no += 1

    tagged = lit_yes + lit_no
    payload = {
        "status": "available" if tagged > 0 else "no_tagged_ways",
        "available": tagged > 0,
        "is_cached": False,
        "retrieved_at": _now_iso(),
        "lit_yes_ways": lit_yes,
        "lit_no_ways": lit_no,
        "tagged_ways": tagged,
        "lit_pct_of_tagged": round((lit_yes / tagged) * 100.0, 1) if tagged > 0 else None,
        "radius_m": lit_radius,
        "error": None,
    }
    _cache_set(cache_key, payload, ttl=_OSM_CACHE_TTL_SECONDS, persist=True)
    return payload


def _query_local_reports(lat: float, lon: float, radius_m: int) -> tuple[list[dict], list[dict]]:
    deg_pad = radius_m / 111000.0 + 0.01
    verified, pending = [], []
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, location_name, lat, lon, category, description, supporting_details,
                   severity, observed_at, status, moderated_at
            FROM community_reports
            WHERE status IN ('Verified', 'Pending review')
              AND lat BETWEEN ? AND ?
              AND lon BETWEEN ? AND ?
            ORDER BY observed_at DESC
            """,
            (lat - deg_pad, lat + deg_pad, lon - deg_pad, lon + deg_pad),
        ).fetchall()
    for r in rows:
        dist_m = int(round(haversine_km(lat, lon, float(r["lat"]), float(r["lon"])) * 1000.0))
        if dist_m <= radius_m:
            item = {**dict(r), "distance_m": dist_m}
            if r["status"] == "Verified":
                verified.append(item)
            else:
                pending.append(item)
    return verified, pending


def fetch_safety_intelligence(
    lat: float,
    lon: float,
    radius_m: int = 1200,
    include_attractions: bool = True,
    max_safety_seconds: float = 12.0,
    allow_nominatim_fallback: bool = True,
) -> dict[str, Any]:
    """
    Retrieve safety facilities using bounded fallback chain:
      1. Live Overpass API (or fresh cache)
      2. Sequential rate-limited Nominatim category fallback (when Overpass fails)
      3. Retained historical SQLite geo_cache snapshot (marked clearly as cached + timestamp)
      4. Honest unavailable state alongside local SQLite verified + pending-review community reports
    """
    radius_m = max(300, min(5000, int(radius_m)))
    deadline = time.monotonic() + max_safety_seconds
    fac_budget = max(4.0, min(9.5, max_safety_seconds * 0.55))
    fac_data = _fetch_overpass_facilities(
        lat,
        lon,
        radius_m,
        include_attractions=include_attractions,
        max_total_seconds=fac_budget,
    )

    is_cached = False
    overpass_ok = bool(fac_data.get("overpass_available"))
    facilities_available = overpass_ok
    facility_source = f"OpenStreetMap Overpass ({fac_data.get('overpass_endpoint')})" if overpass_ok else "None"
    retrieved_at = fac_data.get("retrieved_at") or _now_iso()
    fallback_note: str | None = None
    facility_lookup_status = "unavailable"

    # Lighting retrieval runs independently (checking fresh/retained cache even if facilities fell back)
    rem_lit = deadline - time.monotonic()
    lighting = _fetch_overpass_lighting(lat, lon, min(radius_m, 600), max_total_seconds=max(2.0, min(5.5, rem_lit)))

    # Fallback Stage 2: Nominatim sequential category search if Overpass failed
    if not overpass_ok and allow_nominatim_fallback:
        rem_nom = max(6.5, deadline - time.monotonic())
        nom_fb = _fetch_nominatim_safety_fallback(lat, lon, radius_m, max_total_seconds=min(8.5, rem_nom))
        if nom_fb.get("available"):
            retrieved_at = nom_fb.get("retrieved_at") or _now_iso()
            if nom_fb.get("facilities_found"):
                facilities_available = True
                facility_source = "OpenStreetMap Nominatim (Fallback)"
                facility_lookup_status = "fallback_found"
                fallback_note = f"Live Overpass unavailable ({fac_data.get('overpass_error')}); using Nominatim category fallback."
                fac_data = {
                    **fac_data,
                    "police_stations": nom_fb["police_stations"],
                    "hospitals": nom_fb["hospitals"],
                    "pharmacies": nom_fb["pharmacies"],
                    "public_transport": nom_fb["public_transport"],
                    "public_facilities": nom_fb["public_facilities"],
                    "attractions": nom_fb["attractions"],
                }
            else:
                facility_source = "OpenStreetMap Nominatim Fallback (0 found)"
                facility_lookup_status = "fallback_zero_results"
                fallback_note = (
                    f"Live Overpass unavailable ({fac_data.get('overpass_error')}); Nominatim fallback within {radius_m} m "
                    "returned 0 facilities (limited fallback coverage — does not prove 0 nearby facilities)."
                )
        else:
            fallback_note = f"Nominatim fallback unavailable ({nom_fb.get('error')})"

    # Fallback Stage 3: Retained SQLite geo_cache snapshot (marked clearly as cached, NEVER live)
    if not facilities_available:
        cached_snap, meta = _lookup_retained_safety_cache(lat, lon, radius_m, include_attractions)
        if cached_snap is not None and meta is not None:
            is_cached = True
            facilities_available = True
            facility_lookup_status = "cached"
            retrieved_at = cached_snap.get("retrieved_at") or meta.get("created_at") or _now_iso()
            facility_source = f"Cached {cached_snap.get('_cached_origin_source', 'OpenStreetMap')} (Retrieved {retrieved_at[:19]} UTC)"
            fallback_note = f"Live external queries unavailable; displaying cached data last retrieved at {retrieved_at[:19]} UTC (not live-verified)."
            fac_data = {
                **fac_data,
                "police_stations": cached_snap.get("police_stations", []),
                "hospitals": cached_snap.get("hospitals", []),
                "pharmacies": cached_snap.get("pharmacies", []),
                "public_transport": cached_snap.get("public_transport", []),
                "public_facilities": cached_snap.get("public_facilities", []),
                "attractions": cached_snap.get("attractions", []),
            }

    verified_reports, pending_reports = _query_local_reports(lat, lon, radius_m)

    total_fac_found = sum(
        len(fac_data.get(k, []) or [])
        for k in ("police_stations", "hospitals", "pharmacies", "public_transport", "public_facilities")
    )

    if overpass_ok:
        facility_lookup_status = "live_found" if total_fac_found > 0 else "live_zero_results"
        official_prov = (
            f"Live OpenStreetMap Overpass ({fac_data['overpass_endpoint']}) within {radius_m} m"
            + (" (0 mapped POIs returned)" if total_fac_found == 0 else "")
        )
        data_status = "live" if lighting["status"] not in ("unavailable",) else "partial"
    elif is_cached:
        official_prov = f"{facility_source} within {radius_m} m [CACHED — not currently live-verified]"
        data_status = "cached"
    elif facility_lookup_status == "fallback_found":
        official_prov = f"{facility_source} within {radius_m} m (Overpass unavailable; lighting checked separately)"
        data_status = "partial"
    elif facility_lookup_status == "fallback_zero_results":
        official_prov = fallback_note or f"Overpass unavailable; Nominatim fallback found 0 items within {radius_m} m"
        data_status = "partial" if (verified_reports or pending_reports) else "unavailable"
    else:
        official_prov = f"Unavailable ({fac_data['overpass_error']})"
        data_status = "partial" if (verified_reports or pending_reports) else "unavailable"

    if lighting["status"] in ("available", "cached"):
        lit_mode = "Cached" if lighting.get("is_cached") else "Available"
        lit_prov = f"{lit_mode} ({lighting['lit_yes_ways']} lit=yes, {lighting['lit_no_ways']} lit=no within {lighting['radius_m']} m)"
    elif lighting["status"] == "no_tagged_ways":
        lit_prov = f"No `lit`-tagged OSM road ways found within {lighting['radius_m']} m (not assumed poorly lit)"
    else:
        lit_prov = f"Unavailable ({lighting['error']})"

    ver_cnt = len(verified_reports)
    pend_cnt = len(pending_reports)
    ver_note = (
        f"{ver_cnt} verified community report(s) within {radius_m} m"
        if ver_cnt > 0
        else f"0 verified community reports within {radius_m} m (absence of reports does NOT mean the area is safe)"
    )

    return {
        "center": {"lat": lat, "lon": lon},
        "radius_m": radius_m,
        **fac_data,
        "facilities_available": facilities_available,
        "facility_lookup_status": facility_lookup_status,
        "data_status": data_status,
        "is_cached": is_cached,
        "facility_source": facility_source,
        "retrieved_at": retrieved_at,
        "fallback_note": fallback_note,
        "lighting": lighting,
        "community_reports": {
            "verified": verified_reports,
            "pending_unverified": pending_reports,
            "verified_count": ver_cnt,
            "pending_count": pend_cnt,
        },
        "data_provenance": {
            "official_public": official_prov,
            "lighting": lit_prov,
            "verified_community": ver_note,
            "unverified_community": f"{pend_cnt} report(s) awaiting moderator review within {radius_m} m",
        },
    }


def _select_sample_points(
    src_lat: float,
    src_lon: float,
    dst_lat: float,
    dst_lon: float,
    coords: list[list[float]],
    extra_points: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Select bounded sample points: Origin, optional Midpoint, optional Itinerary Hub, and Destination."""
    pts: list[dict[str, Any]] = [
        {"label": "Origin", "lat": src_lat, "lon": src_lon},
    ]
    direct_km = haversine_km(src_lat, src_lon, dst_lat, dst_lon)
    if len(coords) >= 3 and 2.0 <= direct_km <= 50.0:
        c = coords[len(coords) // 2]
        if haversine_km(c[0], c[1], src_lat, src_lon) >= 0.8 and haversine_km(c[0], c[1], dst_lat, dst_lon) >= 0.8:
            pts.append({"label": "Route Midpoint", "lat": float(c[0]), "lon": float(c[1])})
    for ep in (extra_points or [])[:1]:
        try:
            elat, elon = float(ep["lat"]), float(ep["lon"])
        except Exception:
            continue
        if haversine_km(elat, elon, src_lat, src_lon) >= 1.5 and haversine_km(elat, elon, dst_lat, dst_lon) >= 1.5:
            pts.append({"label": str(ep.get("label") or "Itinerary Hub"), "lat": elat, "lon": elon})
    pts.append({"label": "Destination", "lat": dst_lat, "lon": dst_lon})
    return pts


def _canonical_poi_group(category: str) -> str:
    c = str(category or "").strip().lower()
    if c in ("hospital", "clinic"):
        return "medical"
    if "police" in c:
        return "police"
    if "pharmacy" in c:
        return "pharmacy"
    if "transport" in c or "bus" in c or "railway" in c:
        return "transit"
    if c.startswith("attraction"):
        return "attraction"
    return c or "facility"


def _dedupe_pois(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen_coords: set[tuple[str, float, float]] = set()
    kept_names: list[tuple[str, str, float, float]] = []
    out: list[dict[str, Any]] = []
    for item in items:
        if item.get("lat") is None or item.get("lon") is None:
            continue
        lat_f, lon_f = float(item["lat"]), float(item["lon"])
        grp = _canonical_poi_group(item.get("category", ""))
        norm_name = " ".join(str(item.get("name", "")).strip().lower().split())
        coord_key = (grp, round(lat_f, 4), round(lon_f, 4))
        if coord_key in seen_coords:
            continue
        if norm_name and any(
            g == grp and nm == norm_name and haversine_km(lat_f, lon_f, klat, klon) <= 0.15
            for g, nm, klat, klon in kept_names
        ):
            continue
        seen_coords.add(coord_key)
        if norm_name:
            kept_names.append((grp, norm_name, lat_f, lon_f))
        out.append(item)
    return out


def _aggregate_lighting(samples: list[dict[str, Any]]) -> dict[str, Any]:
    yes = sum(s["lighting"]["lit_yes_ways"] for s in samples if s["lighting"]["status"] in ("available", "cached"))
    no = sum(s["lighting"]["lit_no_ways"] for s in samples if s["lighting"]["status"] in ("available", "cached"))
    avail_samples = [s for s in samples if s["lighting"]["status"] in ("available", "cached")]
    cached_samples = [s for s in samples if s["lighting"].get("is_cached") or s["lighting"]["status"] == "cached"]
    unavail_samples = [s for s in samples if s["lighting"]["status"] == "unavailable"]
    tagged = yes + no
    if tagged > 0:
        status = "cached" if (len(cached_samples) == len(avail_samples)) else "available"
    elif len(unavail_samples) == len(samples):
        status = "unavailable"
    else:
        status = "no_tagged_ways"
    return {
        "status": status,
        "available": tagged > 0,
        "is_cached": bool(cached_samples) and status == "cached",
        "retrieved_at": next((s["lighting"].get("retrieved_at") for s in avail_samples if s["lighting"].get("retrieved_at")), None),
        "lit_yes_ways": yes,
        "lit_no_ways": no,
        "tagged_ways": tagged,
        "lit_pct_of_tagged": round((yes / tagged) * 100.0, 1) if tagged > 0 else None,
        "samples_with_data": len(avail_samples),
        "samples_unavailable": len(unavail_samples),
        "error": unavail_samples[0]["lighting"]["error"] if unavail_samples and not avail_samples else None,
    }


def _unavailable_sample(lat: float, lon: float, radius_m: int, label: str, reason: str) -> dict[str, Any]:
    return {
        "center": {"lat": lat, "lon": lon},
        "radius_m": radius_m,
        "sample_label": label,
        "overpass_available": False,
        "facilities_available": False,
        "facility_lookup_status": "unavailable",
        "overpass_error": reason,
        "overpass_endpoint": None,
        "retrieved_at": None,
        "police_stations": [],
        "hospitals": [],
        "pharmacies": [],
        "public_transport": [],
        "public_facilities": [],
        "attractions": [],
        "lighting": {
            "status": "unavailable",
            "available": False,
            "is_cached": False,
            "lit_yes_ways": 0,
            "lit_no_ways": 0,
            "tagged_ways": 0,
            "lit_pct_of_tagged": None,
            "radius_m": min(radius_m, 600),
            "error": reason,
        },
        "community_reports": {"verified": [], "pending_unverified": [], "verified_count": 0, "pending_count": 0},
        "data_provenance": {},
    }


def _assemble_route_payload(
    src_lat: float,
    src_lon: float,
    dst_lat: float,
    dst_lon: float,
    raw_candidates: list[dict[str, Any]],
    direct_km: float,
    overview_mode: str,
    corridor_radius_m: int,
    sample_results: list[dict[str, Any]],
    sample_radius_m: int,
    safety_evaluated: bool,
) -> dict[str, Any]:
    if sample_results:
        origin_safety = sample_results[0]
        destination_safety = sample_results[-1]
    else:
        origin_safety = _unavailable_sample(src_lat, src_lon, sample_radius_m, "Origin", "Safety facilities not queried yet.")
        destination_safety = _unavailable_sample(dst_lat, dst_lon, sample_radius_m, "Destination", "Safety facilities not queried yet.")

    all_police = _dedupe_pois([p for s in sample_results for p in s["police_stations"]])
    all_hospitals = _dedupe_pois([h for s in sample_results for h in s["hospitals"]])
    all_pharmacies = _dedupe_pois([ph for s in sample_results for ph in s["pharmacies"]])
    all_transit = _dedupe_pois([t for s in sample_results for t in s["public_transport"]])
    all_facilities = _dedupe_pois([f for s in sample_results for f in s["public_facilities"]])
    all_attractions = _dedupe_pois([a for s in sample_results for a in s["attractions"]])

    samples_ok = sum(1 for s in sample_results if s["overpass_available"])
    fac_samples_ok = sum(1 for s in sample_results if s.get("facilities_available") or s["overpass_available"])
    samples_total = len(sample_results)
    overpass_errors = [f"{s['sample_label']}: {s['overpass_error']}" for s in sample_results if not s["overpass_available"]]
    any_cached = any(s.get("is_cached") for s in sample_results)
    first_ret = next((s.get("retrieved_at") for s in sample_results if s.get("retrieved_at")), None)
    first_src = next((s.get("facility_source") for s in sample_results if s.get("facilities_available") or s.get("overpass_available")), "None")
    agg_lighting = _aggregate_lighting(sample_results) if sample_results else {
        "status": "unavailable",
        "available": False,
        "lit_yes_ways": 0,
        "lit_no_ways": 0,
        "tagged_ways": 0,
        "lit_pct_of_tagged": None,
        "samples_with_data": 0,
        "samples_unavailable": 0,
        "error": "Overpass lighting not evaluated yet." if not safety_evaluated else "No samples.",
    }

    with db_session() as conn:
        all_reports = [
            dict(r)
            for r in conn.execute(
                "SELECT id, location_name, lat, lon, category, description, severity, observed_at, status "
                "FROM community_reports WHERE status IN ('Verified', 'Pending review')"
            ).fetchall()
        ]

    candidates = []
    for rc in raw_candidates:
        idx = int(rc["candidate_index"])
        coords = rc["coords"]
        dist_km = float(rc["distance_km"])
        duration_min = float(rc["duration_min"])

        nearby_police = [p for p in all_police if _min_distance_to_coords_m(p["lat"], p["lon"], coords) <= corridor_radius_m]
        nearby_hospitals = [h for h in all_hospitals if _min_distance_to_coords_m(h["lat"], h["lon"], coords) <= corridor_radius_m]
        nearby_pharmacies = [ph for ph in all_pharmacies if _min_distance_to_coords_m(ph["lat"], ph["lon"], coords) <= corridor_radius_m]
        nearby_transit = [t for t in all_transit if _min_distance_to_coords_m(t["lat"], t["lon"], coords) <= corridor_radius_m]
        nearby_facilities = [f for f in all_facilities if _min_distance_to_coords_m(f["lat"], f["lon"], coords) <= corridor_radius_m]

        corridor_verified = [
            rep for rep in all_reports
            if rep["status"] == "Verified" and _min_distance_to_coords_m(float(rep["lat"]), float(rep["lon"]), coords) <= corridor_radius_m
        ]
        corridor_pending = [
            rep for rep in all_reports
            if rep["status"] == "Pending review" and _min_distance_to_coords_m(float(rep["lat"]), float(rep["lon"]), coords) <= corridor_radius_m
        ]

        if sample_results:
            cand_samples = [
                s for s in sample_results
                if _min_distance_to_coords_m(s["center"]["lat"], s["center"]["lon"], coords) <= max(corridor_radius_m, sample_radius_m)
            ] or [origin_safety, destination_safety]
            cand_lighting = _aggregate_lighting(cand_samples)
        else:
            cand_lighting = agg_lighting

        total_assistance = (
            len(nearby_police)
            + len(nearby_hospitals)
            + len(nearby_pharmacies)
            + len(nearby_transit)
            + len(nearby_facilities)
        )
        verified_hazard_count = sum(1 for rep in corridor_verified if int(rep.get("severity", 1)) >= 2)

        if not safety_evaluated:
            data_status = "partial" if corridor_verified else "unavailable"
        elif fac_samples_ok == 0 and len(corridor_verified) == 0:
            data_status = "unavailable"
        elif any_cached:
            data_status = "cached"
        elif fac_samples_ok < samples_total or cand_lighting["status"] != "available" or samples_ok < samples_total:
            data_status = "partial"
        else:
            data_status = "available"

        avail_parts = []
        unavail_parts = []
        if samples_ok > 0:
            avail_parts.append(
                f"{samples_ok}/{samples_total} Overpass area sample(s): {len(nearby_police)} police, "
                f"{len(nearby_hospitals)} hospital/clinic(s), {len(nearby_pharmacies)} pharmacy(ies), "
                f"{len(nearby_transit)} transit stop(s), {len(nearby_facilities)} public facility(ies) within {corridor_radius_m} m"
            )
        elif fac_samples_ok > 0:
            avail_parts.append(
                f"{fac_samples_ok}/{samples_total} fallback/cached area sample(s): {len(nearby_police)} police, "
                f"{len(nearby_hospitals)} hospital/clinic(s), {len(nearby_pharmacies)} pharmacy(ies), "
                f"{len(nearby_transit)} transit stop(s) within {corridor_radius_m} m"
            )
        else:
            unavail_parts.append(
                "Overpass safety facility scan pending" if not safety_evaluated else "External assistance-facility data unavailable"
            )

        if cand_lighting["status"] == "available":
            avail_parts.append(
                f"OSM lighting ({cand_lighting['lit_yes_ways']} lit=yes, {cand_lighting['lit_no_ways']} lit=no; {cand_lighting['lit_pct_of_tagged']}% lit of tagged)"
            )
        elif cand_lighting["status"] == "no_tagged_ways":
            unavail_parts.append("OSM `lit` tags not mapped on sampled ways (lighting unknown)")
        else:
            unavail_parts.append("OSM lighting query not yet available")

        if corridor_verified:
            avail_parts.append(f"{len(corridor_verified)} verified community report(s)")
        else:
            unavail_parts.append("no verified community reports along corridor (absence of reports does not guarantee safety)")

        if corridor_pending:
            avail_parts.append(f"{len(corridor_pending)} unverified pending-review report(s)")

        criteria_note = (
            ("Available: " + "; ".join(avail_parts) + ". " if avail_parts else "")
            + ("Unavailable/unmapped: " + "; ".join(unavail_parts) + "." if unavail_parts else "")
        )

        candidates.append({
            "candidate_index": idx,
            "coords": coords,
            "distance_km": dist_km,
            "duration_min": duration_min,
            "nearby_police": nearby_police,
            "nearby_hospitals": nearby_hospitals,
            "nearby_pharmacies": nearby_pharmacies,
            "nearby_transit": nearby_transit,
            "nearby_facilities": nearby_facilities,
            "verified_reports": corridor_verified,
            "pending_reports": corridor_pending,
            "lighting": cand_lighting,
            "corridor_metrics": {
                "police_count": len(nearby_police),
                "hospital_count": len(nearby_hospitals),
                "pharmacy_count": len(nearby_pharmacies),
                "transit_count": len(nearby_transit),
                "other_facility_count": len(nearby_facilities),
                "total_assistance_count": total_assistance,
                "verified_reports_count": len(corridor_verified),
                "verified_hazard_count": verified_hazard_count,
                "pending_reports_count": len(corridor_pending),
                "overpass_samples_ok": samples_ok,
                "overpass_samples_total": samples_total,
            },
            "safety_data_status": data_status,
            "criteria_explanation": criteria_note,
        })

    recommended = {**candidates[0], "mode_label": "Recommended Route"}

    merged_verified = _unique_reports([r for s in sample_results for r in s["community_reports"]["verified"]])
    merged_pending = _unique_reports([r for s in sample_results for r in s["community_reports"]["pending_unverified"]])
    total_fac_found = len(all_police) + len(all_hospitals) + len(all_pharmacies) + len(all_transit) + len(all_facilities)
    if samples_ok == samples_total and samples_total > 0:
        merged_lookup_status = "live_found" if total_fac_found > 0 else "live_zero_results"
    elif samples_ok > 0:
        merged_lookup_status = "partial_coverage"
    elif any_cached and fac_samples_ok > 0:
        merged_lookup_status = "cached"
    elif fac_samples_ok > 0:
        merged_lookup_status = "fallback_found"
    elif any(s.get("facility_lookup_status") == "fallback_zero_results" for s in sample_results):
        merged_lookup_status = "fallback_zero_results"
    else:
        merged_lookup_status = "unavailable"

    hub_sample = next((s for s in sample_results if s.get("sample_label") == "Itinerary Hub"), None)
    merged_safety_ctx = {
        "center": {"lat": dst_lat, "lon": dst_lon},
        "radius_m": sample_radius_m,
        "corridor_radius_m": corridor_radius_m,
        "overpass_available": samples_ok > 0,
        "facilities_available": fac_samples_ok > 0,
        "facility_lookup_status": merged_lookup_status,
        "data_status": (
            "live" if (samples_ok == samples_total and samples_total > 0 and agg_lighting["status"] != "unavailable")
            else ("cached" if (any_cached and samples_ok == 0 and fac_samples_ok > 0) else ("partial" if (samples_ok > 0 or fac_samples_ok > 0 or merged_verified or merged_pending) else "unavailable"))
        ),
        "is_cached": any_cached and samples_ok == 0,
        "facility_source": first_src,
        "retrieved_at": first_ret,
        "overpass_error": ("; ".join(overpass_errors) if overpass_errors else None) if safety_evaluated else "Pending Overpass safety query",
        "samples_checked": [
            {
                "label": s["sample_label"],
                "lat": s["center"]["lat"],
                "lon": s["center"]["lon"],
                "radius_m": s.get("radius_m", sample_radius_m),
                "overpass_available": s["overpass_available"],
                "facilities_available": bool(s.get("facilities_available") or s["overpass_available"]),
                "lookup_status": s.get("facility_lookup_status", "unavailable"),
                "source": s.get("facility_source", "None"),
                "retrieved_at": s.get("retrieved_at"),
                "police": len(s["police_stations"]),
                "hospitals": len(s["hospitals"]),
                "pharmacies": len(s["pharmacies"]),
                "transit": len(s["public_transport"]),
                "lighting_status": s["lighting"]["status"],
            }
            for s in sample_results
        ],
        "origin_safety": origin_safety,
        "itinerary_hub_safety": hub_sample,
        "destination_safety": destination_safety,
        "police_stations": all_police,
        "hospitals": all_hospitals,
        "pharmacies": all_pharmacies,
        "public_transport": all_transit,
        "public_facilities": all_facilities,
        "attractions": all_attractions,
        "lighting": agg_lighting,
        "community_reports": {
            "verified": merged_verified,
            "pending_unverified": merged_pending,
            "verified_count": len(merged_verified),
            "pending_count": len(merged_pending),
        },
        "data_provenance": {
            "official_public": (
                f"Overpass API ({samples_ok}/{samples_total} sample areas within {sample_radius_m} m)"
                if samples_ok > 0
                else (
                    f"{first_src} within {sample_radius_m} m (Overpass unavailable)"
                    if fac_samples_ok > 0
                    else ("Pending Overpass query" if not safety_evaluated else f"Unavailable ({'; '.join(overpass_errors)})")
                )
            ),
            "lighting": (
                f"{'Cached' if agg_lighting.get('is_cached') else 'Available'} ({agg_lighting['lit_yes_ways']} lit=yes, {agg_lighting['lit_no_ways']} lit=no)"
                if agg_lighting["status"] in ("available", "cached")
                else (
                    "No `lit`-tagged ways in sampled areas"
                    if agg_lighting["status"] == "no_tagged_ways"
                    else f"Unavailable ({agg_lighting['error']})"
                )
            ),
            "verified_community": f"{len(merged_verified)} verified report(s) near sampled areas",
            "unverified_community": f"{len(merged_pending)} pending-review report(s) near sampled areas",
        },
    }

    return {
        "available": True,
        "source": "OSRM + Multi-Point OpenStreetMap Safety + Verified Community Reports",
        "safety_evaluated": safety_evaluated,
        "origin": {"lat": src_lat, "lon": src_lon},
        "destination": {"lat": dst_lat, "lon": dst_lon},
        "candidates": raw_candidates[:1],
        "direct_distance_km": round(direct_km, 2),
        "overview_mode": overview_mode,
        "safety_context": merged_safety_ctx,
        "recommended_route": recommended,
        "error": None,
    }


def evaluate_routes_safety(
    route_payload: dict[str, Any],
    corridor_radius_m: int = 500,
    include_attractions: bool = True,
    max_total_seconds: float = 26.0,
    extra_points: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run bounded sequential safety facility/lighting sampling on a computed OSRM route payload."""
    if not route_payload or not route_payload.get("available"):
        return route_payload

    raw_candidates = route_payload.get("candidates")
    if not raw_candidates and route_payload.get("recommended_route"):
        rec = route_payload["recommended_route"]
        raw_candidates = [{
            "candidate_index": int(rec.get("candidate_index", 0)),
            "coords": rec["coords"],
            "distance_km": rec["distance_km"],
            "duration_min": rec["duration_min"],
        }]
    if not raw_candidates:
        return route_payload

    primary_coords = raw_candidates[0]["coords"]
    orig = route_payload.get("origin") or {"lat": primary_coords[0][0], "lon": primary_coords[0][1]}
    dest = route_payload.get("destination") or {"lat": primary_coords[-1][0], "lon": primary_coords[-1][1]}
    src_lat, src_lon = float(orig["lat"]), float(orig["lon"])
    dst_lat, dst_lon = float(dest["lat"]), float(dest["lon"])
    direct_km = float(route_payload.get("direct_distance_km", haversine_km(src_lat, src_lon, dst_lat, dst_lon)))
    overview_mode = str(route_payload.get("overview_mode", "full"))

    sample_radius_m = max(600, min(2000, int(corridor_radius_m) * 2))
    sample_specs = _select_sample_points(src_lat, src_lon, dst_lat, dst_lon, primary_coords, extra_points=extra_points)
    deadline = time.monotonic() + max_total_seconds
    sample_results: list[dict[str, Any]] = []

    for idx, sp in enumerate(sample_specs):
        remaining = deadline - time.monotonic()
        if sp["label"] == "Route Midpoint" and remaining < 6.0:
            s_ctx = _unavailable_sample(
                sp["lat"], sp["lon"], sample_radius_m, sp["label"], "Skipped midpoint query to preserve destination safety budget."
            )
        elif remaining < 2.5:
            s_ctx = _unavailable_sample(
                sp["lat"], sp["lon"], sample_radius_m, sp["label"], "Overpass route safety time budget exhausted."
            )
        else:
            rem_count = max(1, len(sample_specs) - idx)
            sample_budget = min(11.0, max(4.5, remaining / rem_count))
            try:
                s_ctx = fetch_safety_intelligence(
                    sp["lat"],
                    sp["lon"],
                    sample_radius_m,
                    include_attractions=include_attractions and sp["label"] in ("Origin", "Destination", "Itinerary Hub"),
                    max_safety_seconds=sample_budget,
                    allow_nominatim_fallback=True,
                )
            except Exception as exc:
                s_ctx = _unavailable_sample(
                    sp["lat"], sp["lon"], sample_radius_m, sp["label"], f"Overpass sample failed ({exc.__class__.__name__})."
                )
            s_ctx["sample_label"] = sp["label"]
        sample_results.append(s_ctx)

    res_out = _assemble_route_payload(
        src_lat,
        src_lon,
        dst_lat,
        dst_lon,
        raw_candidates,
        direct_km,
        overview_mode,
        corridor_radius_m,
        sample_results,
        sample_radius_m,
        safety_evaluated=True,
    )
    if route_payload.get("route_is_cached"):
        res_out["route_is_cached"] = True
        res_out["route_retrieved_at"] = route_payload.get("route_retrieved_at")
    return res_out


def compute_routes(
    src_lat: float,
    src_lon: float,
    dst_lat: float,
    dst_lon: float,
    corridor_radius_m: int = 500,
    include_attractions: bool = True,
    include_safety: bool = True,
) -> dict[str, Any]:
    """
    Compute real road routes using OSRM (with retained SQLite cache fallback when OSRM is temporarily unreachable)
    and optionally perform bounded multi-point safety evaluation across Origin, Destination, and intermediate samples.
    """
    direct_km = haversine_km(src_lat, src_lon, dst_lat, dst_lon)
    overview_mode = "simplified" if direct_km > 150.0 else "full"
    osrm_read = min(float(getattr(config, "OSRM_TIMEOUT_SECONDS", 12.0)), 14.0)
    cache_key = f"osrm:{round(src_lat, 5)},{round(src_lon, 5)}->{round(dst_lat, 5)},{round(dst_lon, 5)}:{overview_mode}"
    osrm_raw, osrm_meta = _cache_get_with_meta(cache_key, ttl=_OSM_CACHE_TTL_SECONDS, persist=True, allow_stale=False)
    route_is_cached = False
    route_retrieved_at = osrm_meta.get("created_at") if osrm_meta else None

    if osrm_raw is None:
        live_err: str | None = None
        try:
            url = f"{config.OSRM_URL}/route/v1/driving/{src_lon},{src_lat};{dst_lon},{dst_lat}"
            resp = _HTTP.get(
                url,
                params={
                    "alternatives": "false",
                    "overview": overview_mode,
                    "geometries": "geojson",
                    "steps": "false",
                },
                headers={"User-Agent": config.USER_AGENT},
                timeout=(4.0, osrm_read),
            )
            if resp.status_code >= 400:
                live_err = f"Routing service error (OSRM HTTP {resp.status_code})."
            else:
                parsed = resp.json()
                if parsed.get("code") != "Ok" or not parsed.get("routes"):
                    live_err = f"No driving route returned by OSRM ({parsed.get('message', 'NoRoute')})."
                else:
                    osrm_raw = parsed
                    route_retrieved_at = _now_iso()
                    _cache_set(cache_key, osrm_raw, ttl=_OSM_CACHE_TTL_SECONDS, persist=True)
        except requests.Timeout:
            live_err = f"Routing service timed out after {osrm_read:.0f}s (long-distance or busy OSRM server)."
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status}" if status else exc.__class__.__name__
            live_err = f"Routing service unavailable (OSRM {detail})."
        except ValueError:
            live_err = "Routing service returned invalid JSON."

        if osrm_raw is None:
            stale_osrm, stale_meta = _cache_get_with_meta(cache_key, persist=True, allow_stale=True)
            if isinstance(stale_osrm, dict) and stale_osrm.get("code") == "Ok" and stale_osrm.get("routes"):
                osrm_raw = stale_osrm
                route_is_cached = True
                route_retrieved_at = stale_meta.get("created_at") if stale_meta else None
            else:
                return {
                    "available": False,
                    "source": "OSRM",
                    "routes": {},
                    "error": live_err or "Routing service unavailable.",
                }

    raw_candidates = []
    for idx, r in enumerate(osrm_raw["routes"]):
        raw_pts = (r.get("geometry") or {}).get("coordinates") or []
        coords = []
        for c in raw_pts:
            if not isinstance(c, (list, tuple)) or len(c) < 2:
                continue
            lat_f, lon_f = float(c[1]), float(c[0])
            if -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0:
                coords.append([lat_f, lon_f])
        if len(coords) >= 2:
            raw_candidates.append({
                "candidate_index": idx,
                "coords": coords,
                "distance_km": round(float(r["distance"]) / 1000.0, 2),
                "duration_min": round(float(r["duration"]) / 60.0, 1),
            })

    if not raw_candidates:
        return {
            "available": False,
            "source": "OSRM",
            "routes": {},
            "error": "Routing service returned incomplete road geometry (< 2 valid coordinates).",
        }

    sample_radius_m = max(600, min(2000, int(corridor_radius_m) * 2))
    base_payload = _assemble_route_payload(
        src_lat,
        src_lon,
        dst_lat,
        dst_lon,
        raw_candidates,
        direct_km,
        overview_mode,
        corridor_radius_m,
        sample_results=[],
        sample_radius_m=sample_radius_m,
        safety_evaluated=False,
    )
    if route_is_cached:
        base_payload["route_is_cached"] = True
        base_payload["route_retrieved_at"] = route_retrieved_at
    if not include_safety:
        return base_payload
    return evaluate_routes_safety(base_payload, corridor_radius_m=corridor_radius_m, include_attractions=include_attractions)


def _unique_reports(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[int] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        rid = int(item["id"])
        if rid not in seen:
            seen.add(rid)
            out.append(item)
    return out
