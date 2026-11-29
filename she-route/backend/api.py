"""Starlette REST API backend for SHE-Route."""
from __future__ import annotations

import json
from typing import Any

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from core import (
    auth_service,
    auto_planner_service,
    budget_service,
    discovery_service,
    geo_service,
    guardian_service,
    itinerary_service,
    notification_service,
    report_service,
    safety_ecosystem_service,
    safety_profile_service,
    simulator_service,
    sos_service,
    transport_arrival_service,
    trip_service,
)
from core.database import init_db


def _err(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status_code)


def _ok(data: Any, status_code: int = 200) -> JSONResponse:
    return JSONResponse({"ok": True, "data": data}, status_code=status_code)


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:
        return {}


def _require_user(request: Request) -> tuple[dict[str, Any], str]:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise auth_service.AuthError("Missing or invalid Authorization Bearer token.", 401)
    token = auth.split(" ", 1)[1].strip()
    return auth_service.authenticate_token(token), token


def _handle_exception(exc: Exception) -> JSONResponse:
    status_code = getattr(exc, "status_code", None)
    if status_code:
        return _err(str(exc), int(status_code))
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return _err(str(exc), 400)
    return _err(f"Internal server error: {exc}", 500)


async def health(request: Request) -> JSONResponse:
    init_db()
    return _ok({"status": "healthy", "service": "she-route-api"})


# ---- Auth & Profile ---------------------------------------------------------

async def auth_register(request: Request) -> JSONResponse:
    try:
        data = await _json_body(request)
        res = auth_service.register_user(
            email=data.get("email", ""),
            password=data.get("password", ""),
            full_name=data.get("full_name", ""),
            phone=data.get("phone", ""),
            emergency_contact=data.get("emergency_contact", ""),
            preferred_currency=data.get("preferred_currency", "INR"),
            travel_style=data.get("travel_style", "Solo Explorer"),
            home_city=data.get("home_city", ""),
            moderator_key=data.get("moderator_key", ""),
        )
        return _ok(res, 201)
    except Exception as exc:
        return _handle_exception(exc)


async def auth_login(request: Request) -> JSONResponse:
    try:
        data = await _json_body(request)
        res = auth_service.login_user(data.get("email", ""), data.get("password", ""))
        return _ok(res)
    except Exception as exc:
        return _handle_exception(exc)


async def auth_logout(request: Request) -> JSONResponse:
    try:
        _, token = _require_user(request)
        auth_service.logout_user(token)
        return _ok({"logged_out": True})
    except Exception as exc:
        return _handle_exception(exc)


async def auth_me(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        return _ok(user)
    except Exception as exc:
        return _handle_exception(exc)


async def profile_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            return _ok(auth_service.get_profile(user["id"]))
        data = await _json_body(request)
        return _ok(auth_service.update_profile(user["id"], data))
    except Exception as exc:
        return _handle_exception(exc)


async def change_password_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        data = await _json_body(request)
        auth_service.change_password(
            user["id"],
            data.get("current_password", ""),
            data.get("new_password", ""),
        )
        return _ok({"password_updated": True})
    except Exception as exc:
        return _handle_exception(exc)


# ---- Dashboard --------------------------------------------------------------

async def dashboard_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        return _ok(trip_service.get_dashboard_summary(user["id"]))
    except Exception as exc:
        return _handle_exception(exc)


# ---- Trips & Saved Locations ------------------------------------------------

async def trips_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            return _ok(trip_service.list_trips(user["id"]))
        data = await _json_body(request)
        return _ok(await run_in_threadpool(trip_service.create_trip, user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def trip_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        trip_id = int(request.path_params["trip_id"])
        if request.method == "GET":
            return _ok(trip_service.get_trip_detail(user["id"], trip_id))
        if request.method == "PUT":
            data = await _json_body(request)
            return _ok(await run_in_threadpool(trip_service.update_trip, user["id"], trip_id, data))
        trip_service.delete_trip(user["id"], trip_id)
        return _ok({"deleted": True})
    except Exception as exc:
        return _handle_exception(exc)


async def saved_locations_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            return _ok(trip_service.list_saved_locations(user["id"]))
        data = await _json_body(request)
        return _ok(trip_service.save_location(user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def saved_location_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        loc_id = int(request.path_params["loc_id"])
        trip_service.delete_saved_location(user["id"], loc_id)
        return _ok({"deleted": True})
    except Exception as exc:
        return _handle_exception(exc)


# ---- Budgets & Expenses -----------------------------------------------------

async def budgets_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            return _ok(budget_service.list_budgets(user["id"]))
        data = await _json_body(request)
        return _ok(budget_service.create_budget(user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def budget_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        budget_id = int(request.path_params["budget_id"])
        if request.method == "GET":
            return _ok(budget_service.get_budget_detail(user["id"], budget_id))
        if request.method == "PUT":
            data = await _json_body(request)
            return _ok(budget_service.update_budget(user["id"], budget_id, data))
        budget_service.delete_budget(user["id"], budget_id)
        return _ok({"deleted": True})
    except Exception as exc:
        return _handle_exception(exc)


async def budget_duplicate(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        budget_id = int(request.path_params["budget_id"])
        data = await _json_body(request)
        return _ok(budget_service.duplicate_budget(user["id"], budget_id, data.get("name", "")), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def planned_expenses_create(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        budget_id = int(request.path_params["budget_id"])
        data = await _json_body(request)
        return _ok(budget_service.add_planned_expense(user["id"], budget_id, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def planned_expense_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        expense_id = int(request.path_params["expense_id"])
        if request.method == "PUT":
            data = await _json_body(request)
            return _ok(budget_service.update_planned_expense(user["id"], expense_id, data))
        return _ok(budget_service.delete_planned_expense(user["id"], expense_id))
    except Exception as exc:
        return _handle_exception(exc)


async def actual_expenses_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        budget_id = int(request.path_params["budget_id"])
        if request.method == "GET":
            qp = request.query_params
            return _ok(
                budget_service.list_actual_expenses(
                    user["id"],
                    budget_id,
                    category_group=qp.get("category_group", ""),
                    payment_method=qp.get("payment_method", ""),
                    start_date=qp.get("start_date", ""),
                    end_date=qp.get("end_date", ""),
                )
            )
        data = await _json_body(request)
        return _ok(budget_service.add_actual_expense(user["id"], budget_id, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def actual_expense_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        expense_id = int(request.path_params["expense_id"])
        if request.method == "PUT":
            data = await _json_body(request)
            return _ok(budget_service.update_actual_expense(user["id"], expense_id, data))
        return _ok(budget_service.delete_actual_expense(user["id"], expense_id))
    except Exception as exc:
        return _handle_exception(exc)


# ---- Itineraries ------------------------------------------------------------

async def trip_itinerary(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        trip_id = int(request.path_params["trip_id"])
        return _ok(itinerary_service.get_itinerary_for_trip(user["id"], trip_id))
    except Exception as exc:
        return _handle_exception(exc)


async def trip_geocode(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        trip_id = int(request.path_params["trip_id"])
        data = await _json_body(request)
        include_activities = bool(data.get("include_activities", True))
        force = bool(data.get("force", False))
        res = await run_in_threadpool(
            trip_service.geocode_trip_locations,
            user["id"],
            trip_id,
            include_activities,
            force,
        )
        return _ok(res)
    except Exception as exc:
        return _handle_exception(exc)


async def itinerary_meta(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        it_id = int(request.path_params["itinerary_id"])
        data = await _json_body(request)
        return _ok(itinerary_service.update_itinerary_meta(user["id"], it_id, data.get("title", ""), data.get("notes", "")))
    except Exception as exc:
        return _handle_exception(exc)


async def itinerary_activities_create(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        it_id = int(request.path_params["itinerary_id"])
        data = await _json_body(request)
        return _ok(await run_in_threadpool(itinerary_service.add_activity, user["id"], it_id, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def itinerary_activity_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        act_id = int(request.path_params["activity_id"])
        if request.method == "PUT":
            data = await _json_body(request)
            return _ok(await run_in_threadpool(itinerary_service.update_activity, user["id"], act_id, data))
        return _ok(await run_in_threadpool(itinerary_service.delete_activity, user["id"], act_id))
    except Exception as exc:
        return _handle_exception(exc)


async def itinerary_reorder(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        it_id = int(request.path_params["itinerary_id"])
        data = await _json_body(request)
        return _ok(
            itinerary_service.reorder_day_activities(
                user["id"],
                it_id,
                int(data.get("day_number", 1)),
                data.get("ordered_ids", []),
            )
        )
    except Exception as exc:
        return _handle_exception(exc)


# ---- Geo & Safety Intelligence ----------------------------------------------

async def geo_search(request: Request) -> JSONResponse:
    try:
        _require_user(request)
        q = request.query_params.get("q", "")
        limit = int(request.query_params.get("limit", "6"))
        return _ok(await run_in_threadpool(geo_service.search_locations, q, limit))
    except Exception as exc:
        return _handle_exception(exc)


async def geo_safety(request: Request) -> JSONResponse:
    try:
        _require_user(request)
        lat = float(request.query_params["lat"])
        lon = float(request.query_params["lon"])
        radius_m = int(request.query_params.get("radius_m", "1200"))
        return _ok(await run_in_threadpool(geo_service.fetch_safety_intelligence, lat, lon, radius_m))
    except Exception as exc:
        return _handle_exception(exc)


async def geo_route(request: Request) -> JSONResponse:
    try:
        _require_user(request)
        qp = request.query_params
        src_lat = float(qp["src_lat"])
        src_lon = float(qp["src_lon"])
        dst_lat = float(qp["dst_lat"])
        dst_lon = float(qp["dst_lon"])
        radius_m = int(qp.get("radius_m", "500"))
        include_safety = qp.get("include_safety", "true").lower() != "false"
        return _ok(
            await run_in_threadpool(
                geo_service.compute_routes,
                src_lat,
                src_lon,
                dst_lat,
                dst_lon,
                radius_m,
                True,
                include_safety,
            )
        )
    except Exception as exc:
        return _handle_exception(exc)


async def geo_corridor_safety(request: Request) -> JSONResponse:
    try:
        _require_user(request)
        data = await _json_body(request)
        route_payload = data.get("route_payload") or {}
        radius_m = int(data.get("radius_m", 500))
        include_attractions = bool(data.get("include_attractions", True))
        extra_points = data.get("extra_points") or None
        return _ok(
            await run_in_threadpool(
                geo_service.evaluate_routes_safety,
                route_payload,
                radius_m,
                include_attractions,
                26.0,
                extra_points,
            )
        )
    except Exception as exc:
        return _handle_exception(exc)


async def geo_places(request: Request) -> JSONResponse:
    try:
        _require_user(request)
        qp = request.query_params
        dest_name = qp.get("destination_name", "").strip()
        lat = float(qp["lat"]) if qp.get("lat") else None
        lon = float(qp["lon"]) if qp.get("lon") else None
        dep_date = qp.get("departure_date", "").strip()
        num_days = int(qp.get("num_days", "3"))

        venues = await run_in_threadpool(
            discovery_service.discover_destination_venues,
            dest_name,
            lat,
            lon,
            1,
            num_days,
        )
        verified_hotels = [h for h in venues.get("hotels", []) if h.get("verified_property")]
        weather = None
        w_center = venues.get("center") or {}
        w_lat = w_center.get("lat") if w_center.get("lat") is not None else lat
        w_lon = w_center.get("lon") if w_center.get("lon") is not None else lon
        if dep_date and w_lat is not None and w_lon is not None:
            weather = await run_in_threadpool(
                discovery_service.fetch_weather_forecast,
                w_lat,
                w_lon,
                dep_date,
                num_days,
            )
        return _ok({
            "destination_name": dest_name,
            "center": venues.get("center"),
            "source_status": venues.get("source_status", "unavailable"),
            "overpass_error": venues.get("overpass_error"),
            "hotels": verified_hotels,
            "restaurants": venues.get("restaurants", []),
            "attractions": venues.get("attractions", []),
            "last_checked_at": venues.get("last_checked_at"),
            "weather": weather,
        })
    except Exception as exc:
        return _handle_exception(exc)


# ---- Phase 1 Safety Ecosystem: Safety Profile, SafeStay & SafeZone ----------

async def safety_profile_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            return _ok(safety_profile_service.get_safety_profile(user["id"]))
        data = await _json_body(request)
        return _ok(safety_profile_service.update_safety_profile(user["id"], data))
    except Exception as exc:
        return _handle_exception(exc)


async def trusted_contacts_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            return _ok(safety_profile_service.list_trusted_contacts(user["id"]))
        data = await _json_body(request)
        return _ok(safety_profile_service.create_trusted_contact(user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def trusted_contact_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        cid = int(request.path_params["contact_id"])
        if request.method == "PUT":
            data = await _json_body(request)
            return _ok(safety_profile_service.update_trusted_contact(user["id"], cid, data))
        safety_profile_service.delete_trusted_contact(user["id"], cid)
        return _ok({"deleted": True, "id": cid})
    except Exception as exc:
        return _handle_exception(exc)


async def safety_safestay_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            qp = request.query_params
            data: dict[str, Any] = {
                "stay_name": qp.get("stay_name", ""),
                "address": qp.get("address", ""),
                "lat": qp.get("lat"),
                "lon": qp.get("lon"),
                "radius_m": qp.get("radius_m", 1500),
                "booking_url": qp.get("booking_url", ""),
                "source_hint": qp.get("source_hint", ""),
                "trip_id": qp.get("trip_id"),
            }
        else:
            data = await _json_body(request)

        stay_name = str(data.get("stay_name") or "Selected Accommodation").strip()
        address = str(data.get("address") or "").strip()
        lat = float(data["lat"]) if data.get("lat") not in (None, "") else None
        lon = float(data["lon"]) if data.get("lon") not in (None, "") else None
        radius_m = int(data.get("radius_m") or 1500)
        booking_url = str(data.get("booking_url") or "").strip()
        source_hint = str(data.get("source_hint") or "").strip()
        osm_tags = data.get("osm_tags") if isinstance(data.get("osm_tags"), dict) else None

        if data.get("trip_id") not in (None, ""):
            plan_ctx = safety_ecosystem_service.resolve_stay_context_from_plan(
                user["id"], int(data["trip_id"]), stay_name
            )
            if plan_ctx:
                osm_tags = osm_tags or plan_ctx.get("osm_tags")
                booking_url = booking_url or str(plan_ctx.get("booking_url") or "")
                source_hint = source_hint or str(plan_ctx.get("source") or "")
                address = address or str(plan_ctx.get("address") or "")
                if lat is None and plan_ctx.get("lat") is not None:
                    lat = float(plan_ctx["lat"])
                if lon is None and plan_ctx.get("lon") is not None:
                    lon = float(plan_ctx["lon"])

        sp = safety_profile_service.get_safety_profile(user["id"])
        res = await run_in_threadpool(
            safety_ecosystem_service.assess_safestay,
            stay_name,
            lat,
            lon,
            address,
            radius_m,
            osm_tags,
            booking_url,
            source_hint,
            sp.get("accommodation_safety_reqs", []),
        )
        return _ok(res)
    except Exception as exc:
        return _handle_exception(exc)


async def safety_safezone_endpoint(request: Request) -> JSONResponse:
    try:
        _require_user(request)
        if request.method == "GET":
            qp = request.query_params
            lat = float(qp["lat"])
            lon = float(qp["lon"])
            radius_m = int(qp.get("radius_m", "1500"))
            origin_lat = float(qp["origin_lat"]) if qp.get("origin_lat") else None
            origin_lon = float(qp["origin_lon"]) if qp.get("origin_lon") else None
            places_data = None
        else:
            data = await _json_body(request)
            lat = float(data["lat"])
            lon = float(data["lon"])
            radius_m = int(data.get("radius_m", 1500))
            origin_lat = float(data["origin_lat"]) if data.get("origin_lat") not in (None, "") else None
            origin_lon = float(data["origin_lon"]) if data.get("origin_lon") not in (None, "") else None
            places_data = data.get("places_data") if isinstance(data.get("places_data"), dict) else None

        res = await run_in_threadpool(
            safety_ecosystem_service.discover_safezones,
            lat,
            lon,
            radius_m,
            origin_lat,
            origin_lon,
            places_data,
        )
        return _ok(res)
    except Exception as exc:
        return _handle_exception(exc)


# ---- Phase 2 Safety Ecosystem: Transport Verification & Safe Arrival --------

async def trip_transport_verifications_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid = int(request.path_params["trip_id"])
        if request.method == "GET":
            return _ok(transport_arrival_service.list_transport_verifications(user["id"], tid))
        data = await _json_body(request)
        data["trip_id"] = tid
        return _ok(transport_arrival_service.upsert_transport_verification(user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def transport_verification_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        vid = int(request.path_params["verif_id"])
        if request.method == "PUT":
            data = await _json_body(request)
            return _ok(transport_arrival_service.update_transport_verification_by_id(user["id"], vid, data))
        transport_arrival_service.delete_transport_verification(user["id"], vid)
        return _ok({"deleted": True, "id": vid})
    except Exception as exc:
        return _handle_exception(exc)


async def safety_safe_arrival_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            qp = request.query_params
            data: dict[str, Any] = {
                "trip_id": int(qp["trip_id"]),
                "activity_id": int(qp["activity_id"]) if qp.get("activity_id") else None,
                "target_name": qp.get("target_name", ""),
                "lat": qp.get("lat"),
                "lon": qp.get("lon"),
                "origin_lat": qp.get("origin_lat"),
                "origin_lon": qp.get("origin_lon"),
                "expected_arrival": qp.get("expected_arrival", ""),
                "radius_m": int(qp.get("radius_m", "1200")),
            }
        else:
            data = await _json_body(request)
        res = await run_in_threadpool(
            transport_arrival_service.assess_safe_arrival,
            user["id"],
            int(data["trip_id"]),
            int(data["activity_id"]) if data.get("activity_id") not in (None, "") else None,
            str(data.get("target_name") or ""),
            data.get("lat"),
            data.get("lon"),
            data.get("origin_lat"),
            data.get("origin_lon"),
            str(data.get("expected_arrival") or ""),
            int(data.get("radius_m") or 1200),
        )
        return _ok(res)
    except Exception as exc:
        return _handle_exception(exc)


async def safety_safe_arrival_confirm_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        data = await _json_body(request)
        res = transport_arrival_service.confirm_safe_arrival(
            user["id"],
            int(data["trip_id"]),
            int(data["activity_id"]) if data.get("activity_id") not in (None, "") else None,
            str(data.get("destination_name") or ""),
            data.get("lat"),
            data.get("lon"),
            str(data.get("arrival_status") or "arrived_confirmed"),
            str(data.get("confirmation_note") or ""),
            str(data.get("expected_arrival") or ""),
            float(data["estimated_duration_min"]) if data.get("estimated_duration_min") not in (None, "") else None,
        )
        return _ok(res)
    except Exception as exc:
        return _handle_exception(exc)


async def trip_arrival_status_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid = int(request.path_params["trip_id"])
        return _ok(transport_arrival_service.get_trip_arrival_and_guardian_readiness(user["id"], tid))
    except Exception as exc:
        return _handle_exception(exc)


# ---- Phase 3: Journey Guardian, Check-Ins & Tokenized Share Links -----------

async def guardian_state_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid_raw = request.query_params.get("trip_id")
        tid = int(tid_raw) if tid_raw not in (None, "") else None
        return _ok(guardian_service.get_guardian_state(user["id"], trip_id=tid))
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_sessions_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            qp = request.query_params
            tid_raw = qp.get("trip_id")
            tid = int(tid_raw) if tid_raw not in (None, "") else None
            active_only = qp.get("active_only", "").lower() == "true"
            return _ok(guardian_service.list_guardian_sessions(user["id"], trip_id=tid, active_only=active_only))
        data = await _json_body(request)
        res = await run_in_threadpool(guardian_service.start_guardian_session, user["id"], data)
        return _ok(res, 201)
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_session_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        sid = int(request.path_params["session_id"])
        return _ok(guardian_service.get_guardian_session_detail(user["id"], sid))
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_session_status_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        sid = int(request.path_params["session_id"])
        data = await _json_body(request)
        return _ok(
            guardian_service.update_guardian_status(
                user["id"],
                sid,
                data.get("action", ""),
                str(data.get("note") or ""),
                bool(data.get("confirm_safe_arrival", False)),
            )
        )
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_session_ping_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        sid = int(request.path_params["session_id"])
        data = await _json_body(request)
        return _ok(guardian_service.record_guardian_ping(user["id"], sid, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_session_checkin_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        sid = int(request.path_params["session_id"])
        data = await _json_body(request)
        return _ok(guardian_service.record_checkin(user["id"], sid, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_session_escalate_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        sid = int(request.path_params["session_id"])
        data = await _json_body(request)
        return _ok(guardian_service.trigger_escalation(user["id"], sid, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_share_links_create(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        sid = int(request.path_params["session_id"])
        data = await _json_body(request)
        return _ok(guardian_service.create_share_link(user["id"], sid, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_share_link_revoke(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        lid = int(request.path_params["link_id"])
        return _ok(guardian_service.revoke_share_link(user["id"], lid))
    except Exception as exc:
        return _handle_exception(exc)


async def guardian_share_public_view(request: Request) -> JSONResponse:
    try:
        token = str(request.path_params["share_token"])
        return _ok(guardian_service.get_shared_guardian_view(token))
    except Exception as exc:
        return _handle_exception(exc)


# ---- Phase 5: Discreet SOS --------------------------------------------------

async def sos_state_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        return _ok(sos_service.get_sos_state(user["id"]))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_settings_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            return _ok(sos_service.get_sos_settings(user["id"]))
        data = await _json_body(request)
        return _ok(sos_service.update_sos_settings(user["id"], data))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_activate_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        data = await _json_body(request)
        return _ok(sos_service.activate_sos(user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def sos_event_detail_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        eid = int(request.path_params["event_id"])
        return _ok(sos_service.get_sos_event_detail(user["id"], eid))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_event_location_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        eid = int(request.path_params["event_id"])
        data = await _json_body(request)
        return _ok(sos_service.update_sos_location(user["id"], eid, data))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_event_share_action_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        eid = int(request.path_params["event_id"])
        data = await _json_body(request)
        return _ok(sos_service.record_user_share_action(user["id"], eid, data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def sos_event_close_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        eid = int(request.path_params["event_id"])
        data = await _json_body(request)
        return _ok(sos_service.close_sos_event(user["id"], eid, data))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_event_revoke_share_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        eid = int(request.path_params["event_id"])
        return _ok(sos_service.revoke_sos_share(user["id"], eid))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_share_public_view(request: Request) -> JSONResponse:
    try:
        token = str(request.path_params["share_token"])
        return _ok(sos_service.get_shared_sos_view(token))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_notify_whatsapp_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        eid = int(request.path_params["event_id"])
        return _ok(await run_in_threadpool(sos_service.retry_whatsapp_notifications, user["id"], eid))
    except Exception as exc:
        return _handle_exception(exc)


async def sos_whatsapp_webhook_endpoint(request: Request) -> Any:
    try:
        from starlette.responses import PlainTextResponse
        import hmac
        from core import config

        if request.method == "GET":
            qp = request.query_params
            mode = qp.get("hub.mode", "")
            token = qp.get("hub.verify_token", "")
            challenge = qp.get("hub.challenge", "")
            expected = getattr(config, "WHATSAPP_WEBHOOK_VERIFY_TOKEN", "")
            if mode == "subscribe" and expected and hmac.compare_digest(token, expected):
                return PlainTextResponse(challenge, status_code=200)
            return _err("Invalid webhook verification token.", 403)

        data = await _json_body(request)
        count = sos_service.apply_whatsapp_webhook_payload(data)
        return _ok({"updated_attempts": count})
    except Exception as exc:
        return _handle_exception(exc)


# ---- Community Reports ------------------------------------------------------

async def reports_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        if request.method == "GET":
            qp = request.query_params
            statuses = [s for s in qp.get("status", "").split(",") if s] or None
            cats = [c for c in qp.get("category", "").split(",") if c] or None
            days = int(qp["days"]) if qp.get("days") else None
            return _ok(report_service.list_public_reports(statuses, cats, days))
        data = await _json_body(request)
        return _ok(report_service.submit_report(user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def my_reports_endpoint(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        return _ok(report_service.list_user_reports(user["id"]))
    except Exception as exc:
        return _handle_exception(exc)


async def report_moderate(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        rid = int(request.path_params["report_id"])
        data = await _json_body(request)
        return _ok(
            report_service.moderate_report(
                user,
                rid,
                data.get("status", ""),
                data.get("moderation_note", ""),
            )
        )
    except Exception as exc:
        return _handle_exception(exc)


# ---- What-If Simulator ------------------------------------------------------

async def simulator_run(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        data = await _json_body(request)
        return _ok(await run_in_threadpool(simulator_service.run_what_if_simulation, user["id"], data))
    except Exception as exc:
        return _handle_exception(exc)


async def simulator_optimize(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        data = await _json_body(request)
        data["optimize_within_budget"] = True
        data["include_optimization_preview"] = True
        return _ok(await run_in_threadpool(simulator_service.run_what_if_simulation, user["id"], data))
    except Exception as exc:
        return _handle_exception(exc)


async def simulator_apply(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        data = await _json_body(request)
        return _ok(await run_in_threadpool(simulator_service.apply_scenario_to_trip, user["id"], data))
    except Exception as exc:
        return _handle_exception(exc)


async def trips_auto_plan(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        data = await _json_body(request)
        return _ok(await run_in_threadpool(auto_planner_service.generate_auto_trip_plan, user["id"], data), 201)
    except Exception as exc:
        return _handle_exception(exc)


async def trip_plan_get(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid = int(request.path_params["trip_id"])
        return _ok(auto_planner_service.get_trip_plan_bundle(user["id"], tid))
    except Exception as exc:
        return _handle_exception(exc)


async def trip_plan_regenerate_day(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid = int(request.path_params["trip_id"])
        data = await _json_body(request)
        day_num = int(data.get("day_number", 1))
        return _ok(await run_in_threadpool(auto_planner_service.regenerate_itinerary_day, user["id"], tid, day_num))
    except Exception as exc:
        return _handle_exception(exc)


async def trip_scenarios_collection(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid = int(request.path_params["trip_id"])
        if request.method == "GET":
            return _ok(simulator_service.list_trip_scenarios(user["id"], tid))
        data = await _json_body(request)
        sc = await run_in_threadpool(
            simulator_service.save_scenario,
            user["id"],
            tid,
            data.get("name", ""),
            data.get("inputs") or {},
            data.get("result"),
            data.get("status", "saved"),
        )
        return _ok(sc, 201)
    except Exception as exc:
        return _handle_exception(exc)


async def trip_scenario_item(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        sid = int(request.path_params["scenario_id"])
        simulator_service.delete_trip_scenario(user["id"], sid)
        return _ok({"deleted": True})
    except Exception as exc:
        return _handle_exception(exc)


async def trip_versions_list(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid = int(request.path_params["trip_id"])
        return _ok(simulator_service.list_trip_versions(user["id"], tid))
    except Exception as exc:
        return _handle_exception(exc)


async def trip_version_restore(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        tid = int(request.path_params["trip_id"])
        vid = int(request.path_params["version_id"])
        return _ok(await run_in_threadpool(simulator_service.restore_trip_version, user["id"], tid, vid))
    except Exception as exc:
        return _handle_exception(exc)


# ---- Notifications ----------------------------------------------------------

async def notifications_list(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        unread_only = request.query_params.get("unread_only", "").lower() == "true"
        return _ok(notification_service.list_notifications(user["id"], unread_only=unread_only))
    except Exception as exc:
        return _handle_exception(exc)


async def notification_read(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        nid = int(request.path_params["notif_id"])
        ok = notification_service.mark_notification_read(user["id"], nid)
        if not ok:
            return _err("Notification not found.", 404)
        return _ok({"read": True})
    except Exception as exc:
        return _handle_exception(exc)


async def notifications_read_all(request: Request) -> JSONResponse:
    try:
        user, _ = _require_user(request)
        count = notification_service.mark_all_read(user["id"])
        return _ok({"marked_read": count})
    except Exception as exc:
        return _handle_exception(exc)


routes = [
    Route("/api/health", health, methods=["GET"]),
    Route("/api/auth/register", auth_register, methods=["POST"]),
    Route("/api/auth/login", auth_login, methods=["POST"]),
    Route("/api/auth/logout", auth_logout, methods=["POST"]),
    Route("/api/auth/me", auth_me, methods=["GET"]),
    Route("/api/profile", profile_endpoint, methods=["GET", "PUT"]),
    Route("/api/profile/change-password", change_password_endpoint, methods=["POST"]),
    Route("/api/dashboard", dashboard_endpoint, methods=["GET"]),
    Route("/api/trips", trips_collection, methods=["GET", "POST"]),
    Route("/api/trips/{trip_id:int}", trip_item, methods=["GET", "PUT", "DELETE"]),
    Route("/api/trips/{trip_id:int}/geocode", trip_geocode, methods=["POST"]),
    Route("/api/trips/{trip_id:int}/itinerary", trip_itinerary, methods=["GET"]),
    Route("/api/trips/auto-plan", trips_auto_plan, methods=["POST"]),
    Route("/api/trips/{trip_id:int}/plan", trip_plan_get, methods=["GET"]),
    Route("/api/trips/{trip_id:int}/plan/regenerate-day", trip_plan_regenerate_day, methods=["POST"]),
    Route("/api/trips/{trip_id:int}/scenarios", trip_scenarios_collection, methods=["GET", "POST"]),
    Route("/api/scenarios/{scenario_id:int}", trip_scenario_item, methods=["DELETE"]),
    Route("/api/trips/{trip_id:int}/versions", trip_versions_list, methods=["GET"]),
    Route("/api/trips/{trip_id:int}/versions/{version_id:int}/restore", trip_version_restore, methods=["POST"]),
    Route("/api/saved-locations", saved_locations_collection, methods=["GET", "POST"]),
    Route("/api/saved-locations/{loc_id:int}", saved_location_item, methods=["DELETE"]),
    Route("/api/budgets", budgets_collection, methods=["GET", "POST"]),
    Route("/api/budgets/{budget_id:int}", budget_item, methods=["GET", "PUT", "DELETE"]),
    Route("/api/budgets/{budget_id:int}/duplicate", budget_duplicate, methods=["POST"]),
    Route("/api/budgets/{budget_id:int}/planned-expenses", planned_expenses_create, methods=["POST"]),
    Route("/api/planned-expenses/{expense_id:int}", planned_expense_item, methods=["PUT", "DELETE"]),
    Route("/api/budgets/{budget_id:int}/actual-expenses", actual_expenses_collection, methods=["GET", "POST"]),
    Route("/api/actual-expenses/{expense_id:int}", actual_expense_item, methods=["PUT", "DELETE"]),
    Route("/api/itineraries/{itinerary_id:int}", itinerary_meta, methods=["PUT"]),
    Route("/api/itineraries/{itinerary_id:int}/activities", itinerary_activities_create, methods=["POST"]),
    Route("/api/itineraries/{itinerary_id:int}/reorder", itinerary_reorder, methods=["POST"]),
    Route("/api/activities/{activity_id:int}", itinerary_activity_item, methods=["PUT", "DELETE"]),
    Route("/api/geo/search", geo_search, methods=["GET"]),
    Route("/api/geo/safety-intelligence", geo_safety, methods=["GET"]),
    Route("/api/geo/route", geo_route, methods=["GET"]),
    Route("/api/geo/corridor-safety", geo_corridor_safety, methods=["POST"]),
    Route("/api/geo/places", geo_places, methods=["GET"]),
    Route("/api/safety-profile", safety_profile_endpoint, methods=["GET", "PUT"]),
    Route("/api/trusted-contacts", trusted_contacts_collection, methods=["GET", "POST"]),
    Route("/api/trusted-contacts/{contact_id:int}", trusted_contact_item, methods=["PUT", "DELETE"]),
    Route("/api/safety/safestay", safety_safestay_endpoint, methods=["GET", "POST"]),
    Route("/api/safety/safezone", safety_safezone_endpoint, methods=["GET", "POST"]),
    Route("/api/trips/{trip_id:int}/transport-verifications", trip_transport_verifications_collection, methods=["GET", "POST"]),
    Route("/api/transport-verifications/{verif_id:int}", transport_verification_item, methods=["PUT", "DELETE"]),
    Route("/api/safety/safe-arrival", safety_safe_arrival_endpoint, methods=["GET", "POST"]),
    Route("/api/safety/safe-arrival/confirm", safety_safe_arrival_confirm_endpoint, methods=["POST"]),
    Route("/api/trips/{trip_id:int}/arrival-status", trip_arrival_status_endpoint, methods=["GET"]),
    Route("/api/guardian/state", guardian_state_endpoint, methods=["GET"]),
    Route("/api/guardian/sessions", guardian_sessions_collection, methods=["GET", "POST"]),
    Route("/api/guardian/sessions/{session_id:int}", guardian_session_item, methods=["GET"]),
    Route("/api/guardian/sessions/{session_id:int}/status", guardian_session_status_endpoint, methods=["POST"]),
    Route("/api/guardian/sessions/{session_id:int}/ping", guardian_session_ping_endpoint, methods=["POST"]),
    Route("/api/guardian/sessions/{session_id:int}/checkin", guardian_session_checkin_endpoint, methods=["POST"]),
    Route("/api/guardian/sessions/{session_id:int}/escalate", guardian_session_escalate_endpoint, methods=["POST"]),
    Route("/api/guardian/sessions/{session_id:int}/share-links", guardian_share_links_create, methods=["POST"]),
    Route("/api/guardian/share-links/{link_id:int}", guardian_share_link_revoke, methods=["DELETE"]),
    Route("/api/guardian/share/{share_token:str}", guardian_share_public_view, methods=["GET"]),
    Route("/api/sos/state", sos_state_endpoint, methods=["GET"]),
    Route("/api/sos/settings", sos_settings_endpoint, methods=["GET", "PUT"]),
    Route("/api/sos/activate", sos_activate_endpoint, methods=["POST"]),
    Route("/api/sos/events/{event_id:int}", sos_event_detail_endpoint, methods=["GET"]),
    Route("/api/sos/events/{event_id:int}/location", sos_event_location_endpoint, methods=["POST"]),
    Route("/api/sos/events/{event_id:int}/share-action", sos_event_share_action_endpoint, methods=["POST"]),
    Route("/api/sos/events/{event_id:int}/close", sos_event_close_endpoint, methods=["POST"]),
    Route("/api/sos/events/{event_id:int}/revoke-share", sos_event_revoke_share_endpoint, methods=["POST"]),
    Route("/api/sos/events/{event_id:int}/notify-whatsapp", sos_notify_whatsapp_endpoint, methods=["POST"]),
    Route("/api/sos/webhooks/whatsapp", sos_whatsapp_webhook_endpoint, methods=["GET", "POST"]),
    Route("/api/sos/share/{share_token:str}", sos_share_public_view, methods=["GET"]),
    Route("/api/reports", reports_collection, methods=["GET", "POST"]),
    Route("/api/reports/mine", my_reports_endpoint, methods=["GET"]),
    Route("/api/reports/{report_id:int}/status", report_moderate, methods=["PATCH"]),
    Route("/api/simulator/run", simulator_run, methods=["POST"]),
    Route("/api/simulator/optimize", simulator_optimize, methods=["POST"]),
    Route("/api/simulator/apply", simulator_apply, methods=["POST"]),
    Route("/api/notifications", notifications_list, methods=["GET"]),
    Route("/api/notifications/{notif_id:int}/read", notification_read, methods=["POST"]),
    Route("/api/notifications/read-all", notifications_read_all, methods=["POST"]),
]


def create_app() -> Starlette:
    init_db()
    middleware = [
        Middleware(
            CORSMiddleware,
            allow_origins=[
    "http://localhost:5173",
    "http://localhost:3000",
    "http://10.97.90.188:5173"
],
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
        )
    ]
    return Starlette(debug=False, routes=routes, middleware=middleware)


app = create_app()

