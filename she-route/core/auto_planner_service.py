"""Automatic end-to-end trip planner, geographic day-wise scheduler, budget optimizer, and snapshot manager."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import math
from typing import Any

from core.budget_service import get_budget_detail
from core.constants import CURRENCIES
from core.database import db_session
from core.discovery_service import (
    convert_from_inr,
    discover_destination_venues,
    discover_transport_options,
    fetch_destination_safety_summary,
    fetch_weather_forecast,
)
from core.geo_service import geocode_place, haversine_km
from core.itinerary_service import get_itinerary_for_trip
from core.notification_service import create_notification
from core.trip_service import create_trip, get_trip_detail


class AutoPlannerError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hhmm_to_min(hhmm: str, default: int = 540) -> int:
    try:
        h, m = map(int, hhmm.split(":"))
        return h * 60 + m
    except Exception:
        return default


def _min_to_hhmm(mins: int) -> str:
    mins = max(0, min(23 * 60 + 55, int(mins)))
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _nearest_unused(
    anchor_lat: float | None,
    anchor_lon: float | None,
    pool: list[dict[str, Any]],
    used_ids: set[str],
    *,
    prefer_indoor: bool = False,
    free_first: bool = False,
) -> dict[str, Any] | None:
    avail = [x for x in pool if str(x.get("id")) not in used_ids]
    if not avail:
        return None

    def _key(x: dict[str, Any]) -> tuple:
        d = (
            haversine_km(anchor_lat, anchor_lon, float(x["lat"]), float(x["lon"]))
            if None not in (anchor_lat, anchor_lon, x.get("lat"), x.get("lon"))
            else float(x.get("distance_km", 2.0))
        )
        indoor_pen = 0 if (not prefer_indoor or x.get("indoor")) else 1
        fee_pen = 0 if (not free_first or x.get("is_free") or x.get("estimated_ticket_per_person", 0) == 0) else 1
        return (indoor_pen, fee_pen, round(d, 2), -int(x.get("interest_match", 0)))

    return min(avail, key=_key)


def _pick_restaurant_near(
    anchor_lat: float | None,
    anchor_lon: float | None,
    restaurants: list[dict[str, Any]],
    offset_idx: int,
    economical: bool = False,
) -> dict[str, Any] | None:
    if not restaurants:
        return None
    if None not in (anchor_lat, anchor_lon):
        ranked = sorted(
            restaurants,
            key=lambda r: (
                round(haversine_km(anchor_lat, anchor_lon, float(r["lat"]), float(r["lon"])), 2)
                if r.get("lat") is not None and r.get("lon") is not None
                else 5.0,
                r.get("estimated_meal_cost_per_person", 0.0) if economical else 0.0,
            ),
        )
        return ranked[offset_idx % min(3, len(ranked))]
    return restaurants[offset_idx % len(restaurants)]


def _leg_cost_and_minutes(
    lat1: float | None,
    lon1: float | None,
    lat2: float | None,
    lon2: float | None,
    currency: str,
    travellers: int,
) -> tuple[float, int, str]:
    if None in (lat1, lon1, lat2, lon2):
        dist = 2.5
    else:
        dist = max(0.3, haversine_km(float(lat1), float(lon1), float(lat2), float(lon2)))
    if dist <= 0.9:
        mins = max(8, int(round((dist / 4.0) * 60)))
        return 0.0, mins, "Walking (Daylight short hop)"
    mins = max(12, int(round((dist * 1.25 / 22.0) * 60 + 5)))
    cabs = max(1, math.ceil(travellers / 3))
    fare_inr = max(55.0, (40.0 + dist * 19.0) * cabs)
    return convert_from_inr(fare_inr, currency), mins, f"Local Cab / Auto (~{dist:.1f} km)"


def build_day_wise_schedule(
    *,
    origin_name: str,
    destination_name: str,
    departure_date: str,
    num_days: int,
    num_travellers: int,
    currency: str,
    selected_transport: dict[str, Any] | None,
    selected_hotel: dict[str, Any] | None,
    restaurants: list[dict[str, Any]],
    attractions: list[dict[str, Any]],
    weather: dict[str, Any] | None = None,
    safety_summary: dict[str, Any] | None = None,
    food_budget_multiplier: float = 1.0,
    prefer_free_attractions: bool = False,
    pinned_extra_attractions: list[dict[str, Any]] | None = None,
    seed_offset: int = 0,
) -> dict[str, Any]:
    """
    Build geographically coherent, non-overlapping day-wise activities across morning, lunch,
    afternoon, evening, dinner, hotel check-in/out, and outbound/return transport.
    """
    days = max(1, int(num_days))
    travellers = max(1, int(num_travellers))
    hotel_lat = selected_hotel.get("lat") if selected_hotel else None
    hotel_lon = selected_hotel.get("lon") if selected_hotel else None
    hotel_name = selected_hotel["name"] if selected_hotel else f"Stay near {destination_name}"

    merged_attractions = list(pinned_extra_attractions or []) + list(attractions or [])
    used_att_ids: set[str] = set()
    activities: list[dict[str, Any]] = []
    local_transport_total = 0.0
    meals_total = 0.0
    attractions_total = 0.0
    weather_days = (weather or {}).get("days") or {}
    weather_adjustments: list[dict[str, Any]] = []
    safety_note = (safety_summary or {}).get("after_dark_guidance") or "Prefer well-lit main routes after sunset."

    tr_mode = selected_transport["mode"] if selected_transport else "Train"
    tr_fare = float(selected_transport["estimated_fare"]) if selected_transport else 0.0
    arr_str = (selected_transport or {}).get("arrival_window", "12:00").split(" ")[0]
    arr_min = _hhmm_to_min(arr_str, 720)
    economical_food = food_budget_multiplier < 0.9

    default_meal_inr = 260.0 * food_budget_multiplier
    sort_counter = 0

    def _add_act(
        d_num: int,
        d_date: str,
        start_m: int,
        end_m: int,
        a_type: str,
        title: str,
        loc: str,
        lat: float | None,
        lon: float | None,
        cost: float,
        p_source: str,
        t_mode: str,
        notes: str,
    ) -> None:
        nonlocal sort_counter
        activities.append({
            "day_number": d_num,
            "activity_date": d_date,
            "start_time": _min_to_hhmm(start_m),
            "end_time": _min_to_hhmm(max(start_m + 30, end_m)),
            "sort_order": sort_counter,
            "activity_type": a_type,
            "title": title,
            "location_name": loc,
            "lat": lat,
            "lon": lon,
            "transport_mode": t_mode,
            "accommodation_name": hotel_name if selected_hotel else "",
            "estimated_cost": round(max(0.0, cost), 2),
            "price_source": p_source,
            "notes": notes,
        })
        sort_counter += 1

    try:
        dep_dt = date.fromisoformat(departure_date)
    except Exception:
        dep_dt = date.today() + timedelta(days=7)

    for d_num in range(1, days + 1):
        sort_counter = 0
        d_date = (dep_dt + timedelta(days=d_num - 1)).isoformat()
        day_weather = weather_days.get(d_date, {})
        adverse_day = bool(day_weather.get("adverse_weather") or day_weather.get("rain_alert"))
        rainy_day = bool(day_weather.get("rain_alert") or adverse_day)
        day_indoor_picked: list[str] = []
        day_outdoor_notes: list[str] = []
        cur_lat, cur_lon = hotel_lat, hotel_lon

        # Day 1 outbound transport & hotel check-in
        if d_num == 1:
            dep_min = _hhmm_to_min((selected_transport or {}).get("departure_window", "07:00").split(" ")[0], 420)
            dur_min = int(round(float((selected_transport or {}).get("duration_min", 240))))
            effective_arr = min(20 * 60, max(10 * 60, dep_min + min(dur_min, 12 * 60)))
            tr_src = "api_sourced" if (selected_transport or {}).get("pricing_type") == "verified_live" else "user_entered"
            _add_act(
                d_num,
                d_date,
                dep_min,
                effective_arr,
                "transport",
                f"Outbound {tr_mode}: {origin_name} → {destination_name}",
                f"{origin_name} to {destination_name}",
                hotel_lat,
                hotel_lon,
                tr_fare,
                tr_src,
                tr_mode,
                f"Provider: {(selected_transport or {}).get('provider', tr_mode)} · {(selected_transport or {}).get('availability_status', '')}",
            )
            checkin_m = max(12 * 60, min(effective_arr + 45, 20 * 60 + 30))
            _add_act(
                d_num,
                d_date,
                checkin_m,
                checkin_m + 45,
                "accommodation",
                f"Check-in: {hotel_name}",
                (selected_hotel or {}).get("location", destination_name),
                hotel_lat,
                hotel_lon,
                0.0,
                "user_entered",
                "Local Cab / Auto",
                "Total stay accounted in Accommodation budget breakdown. Verify street lighting & front desk contacts.",
            )
            cursor_m = checkin_m + 60
        else:
            # Breakfast near hotel on Days 2..N
            b_rest = _pick_restaurant_near(hotel_lat, hotel_lon, restaurants, d_num + seed_offset, economical=economical_food)
            b_cost = (
                round(float(b_rest["estimated_meal_cost_per_person"]) * 0.7 * travellers * food_budget_multiplier, 2)
                if b_rest
                else convert_from_inr(default_meal_inr * 0.7 * travellers, currency)
            )
            meals_total += b_cost
            _add_act(
                d_num,
                d_date,
                8 * 60 + 15,
                9 * 60,
                "meal",
                f"Breakfast: {b_rest['name']}" if b_rest else "Breakfast near accommodation (Unverified venue)",
                b_rest["name"] if b_rest else destination_name,
                b_rest.get("lat") if b_rest else hotel_lat,
                b_rest.get("lon") if b_rest else hotel_lon,
                b_cost,
                "user_entered",
                "Walk / Local Transit",
                (f"{b_rest['cuisine']} · {b_rest['price_note']}" if b_rest else "Estimated breakfast benchmark (OSM unavailable)"),
            )
            cur_lat = b_rest.get("lat") if b_rest else hotel_lat
            cur_lon = b_rest.get("lon") if b_rest else hotel_lon
            cursor_m = 9 * 60 + 15

        # Morning Sightseeing (Days 2..N, or Day 1 if early arrival < 11:30)
        if d_num > 1 or cursor_m <= 11 * 60 + 30:
            morn_att = _nearest_unused(
                cur_lat, cur_lon, merged_attractions, used_att_ids, prefer_indoor=rainy_day, free_first=prefer_free_attractions
            )
            if morn_att:
                used_att_ids.add(str(morn_att["id"]))
                leg_c, leg_m, leg_desc = _leg_cost_and_minutes(cur_lat, cur_lon, morn_att["lat"], morn_att["lon"], currency, travellers)
                local_transport_total += leg_c
                ticket = round(float(morn_att.get("estimated_ticket_per_person", 0.0)) * travellers, 2)
                attractions_total += ticket
                st_m = max(cursor_m, 9 * 60 + 30) + leg_m
                _add_act(
                    d_num,
                    d_date,
                    st_m,
                    st_m + 105,
                    "attraction",
                    f"{morn_att['name']} ({morn_att['category']})",
                    f"{morn_att['name']}, {destination_name}",
                    morn_att["lat"],
                    morn_att["lon"],
                    round(ticket + leg_c, 2),
                    "user_entered",
                    leg_desc,
                    f"Hours: {morn_att['opening_hours']} · Ticket est: {ticket:,.2f} + Transit est: {leg_c:,.2f}"
                    + (f" · Indoor pick adjusted for weather: {day_weather.get('reason', '')}" if adverse_day and morn_att.get("indoor") else ""),
                )
                if adverse_day:
                    if morn_att.get("indoor"):
                        day_indoor_picked.append(f"Morning: {morn_att['name']}")
                    else:
                        day_outdoor_notes.append(f"Morning: {morn_att['name']}")
                cur_lat, cur_lon = morn_att["lat"], morn_att["lon"]
                cursor_m = st_m + 115

        # Lunch Break (~12:45 - 14:15 unless Day 1 late arrival)
        if cursor_m <= 14 * 60 + 30:
            l_rest = _pick_restaurant_near(cur_lat, cur_lon, restaurants, d_num + 1 + seed_offset, economical=economical_food)
            l_cost = (
                round(float(l_rest["estimated_meal_cost_per_person"]) * travellers * food_budget_multiplier, 2)
                if l_rest
                else convert_from_inr(default_meal_inr * travellers, currency)
            )
            meals_total += l_cost
            lunch_start = max(cursor_m + 10, 12 * 60 + 45)
            _add_act(
                d_num,
                d_date,
                lunch_start,
                lunch_start + 55,
                "meal",
                f"Lunch: {l_rest['name']}" if l_rest else "Lunch stop near route (Unverified venue)",
                l_rest["name"] if l_rest else destination_name,
                l_rest.get("lat") if l_rest else cur_lat,
                l_rest.get("lon") if l_rest else cur_lon,
                l_cost,
                "user_entered",
                "Short Local Hop",
                (f"{l_rest['cuisine']} · Hours: {l_rest['opening_hours']} · {l_rest['price_note']}" if l_rest else "Estimated lunch cost"),
            )
            if l_rest:
                cur_lat, cur_lon = l_rest.get("lat"), l_rest.get("lon")
            cursor_m = lunch_start + 65

        # Afternoon & Evening (skip on Final Day if return transport leaves afternoon)
        if d_num < days:
            if cursor_m <= 17 * 60:
                aft_att = _nearest_unused(
                    cur_lat, cur_lon, merged_attractions, used_att_ids, prefer_indoor=rainy_day, free_first=prefer_free_attractions
                )
                if aft_att:
                    used_att_ids.add(str(aft_att["id"]))
                    leg_c, leg_m, leg_desc = _leg_cost_and_minutes(cur_lat, cur_lon, aft_att["lat"], aft_att["lon"], currency, travellers)
                    local_transport_total += leg_c
                    ticket = round(float(aft_att.get("estimated_ticket_per_person", 0.0)) * travellers, 2)
                    attractions_total += ticket
                    st_m = cursor_m + leg_m
                    _add_act(
                        d_num,
                        d_date,
                        st_m,
                        min(18 * 60 + 30, st_m + 105),
                        "attraction",
                        f"{aft_att['name']} ({aft_att['category']})",
                        f"{aft_att['name']}, {destination_name}",
                        aft_att["lat"],
                        aft_att["lon"],
                        round(ticket + leg_c, 2),
                        "user_entered",
                        leg_desc,
                        f"Hours: {aft_att['opening_hours']} · Daylight return recommended ({safety_note})"
                        + (f" · Indoor pick adjusted for weather: {day_weather.get('reason', '')}" if adverse_day and aft_att.get("indoor") else ""),
                    )
                    if adverse_day:
                        if aft_att.get("indoor"):
                            day_indoor_picked.append(f"Afternoon: {aft_att['name']}")
                        else:
                            day_outdoor_notes.append(f"Afternoon: {aft_att['name']}")
                    cur_lat, cur_lon = aft_att["lat"], aft_att["lon"]
                    cursor_m = min(18 * 60 + 45, st_m + 115)

            # Safe evening stroll / leisure slot finishing before 19:45
            if cursor_m <= 18 * 60 + 45:
                eve_att = _nearest_unused(cur_lat, cur_lon, merged_attractions, used_att_ids, prefer_indoor=True, free_first=True)
                if eve_att:
                    used_att_ids.add(str(eve_att["id"]))
                    leg_c, leg_m, leg_desc = _leg_cost_and_minutes(cur_lat, cur_lon, eve_att["lat"], eve_att["lon"], currency, travellers)
                    local_transport_total += leg_c
                    ticket = round(float(eve_att.get("estimated_ticket_per_person", 0.0)) * travellers, 2)
                    attractions_total += ticket
                    st_m = max(cursor_m, 17 * 60 + 30) + leg_m
                    _add_act(
                        d_num,
                        d_date,
                        st_m,
                        min(19 * 60 + 45, st_m + 75),
                        "attraction",
                        f"Evening Visit: {eve_att['name']}",
                        f"{eve_att['name']}, {destination_name}",
                        eve_att["lat"],
                        eve_att["lon"],
                        round(ticket + leg_c, 2),
                        "user_entered",
                        leg_desc,
                        f"Early evening schedule (<20:00). {safety_note}",
                    )
                    cur_lat, cur_lon = eve_att["lat"], eve_att["lon"]

            # Dinner near hotel + safe return cab
            d_rest = _pick_restaurant_near(hotel_lat, hotel_lon, restaurants, d_num + 2 + seed_offset, economical=economical_food)
            d_cost = (
                round(float(d_rest["estimated_meal_cost_per_person"]) * 1.15 * travellers * food_budget_multiplier, 2)
                if d_rest
                else convert_from_inr(default_meal_inr * 1.15 * travellers, currency)
            )
            meals_total += d_cost
            ret_leg_c, _, ret_leg_desc = _leg_cost_and_minutes(cur_lat, cur_lon, hotel_lat, hotel_lon, currency, travellers)
            local_transport_total += ret_leg_c
            _add_act(
                d_num,
                d_date,
                19 * 60 + 45,
                21 * 60,
                "meal",
                f"Dinner near stay: {d_rest['name']}" if d_rest else "Dinner near hotel (Unverified venue)",
                d_rest["name"] if d_rest else destination_name,
                d_rest.get("lat") if d_rest else hotel_lat,
                d_rest.get("lon") if d_rest else hotel_lon,
                round(d_cost + ret_leg_c, 2),
                "user_entered",
                ret_leg_desc,
                "Evening return near hotel using verified cab / busy well-lit corridor.",
            )
        else:
            # Final day check-out & return transport
            co_m = max(cursor_m + 10, 14 * 60)
            _add_act(
                d_num,
                d_date,
                co_m,
                co_m + 30,
                "accommodation",
                f"Check-out: {hotel_name}",
                (selected_hotel or {}).get("location", destination_name),
                hotel_lat,
                hotel_lon,
                0.0,
                "user_entered",
                "Local Cab / Auto",
                "Confirm luggage check & safe station/airport transfer.",
            )
            ret_dep = co_m + 60
            dur_min = int(round(float((selected_transport or {}).get("duration_min", 240))))
            ret_arr = min(23 * 60 + 30, ret_dep + min(dur_min, 10 * 60))
            tr_src = "api_sourced" if (selected_transport or {}).get("pricing_type") == "verified_live" else "user_entered"
            _add_act(
                d_num,
                d_date,
                ret_dep,
                ret_arr,
                "transport",
                f"Return {tr_mode}: {destination_name} → {origin_name}",
                f"{destination_name} to {origin_name}",
                hotel_lat,
                hotel_lon,
                tr_fare,
                tr_src,
                tr_mode,
                f"Return leg · {(selected_transport or {}).get('availability_status', '')}",
            )

        if adverse_day:
            if day_indoor_picked:
                action_txt = f"Prioritized indoor venue(s): {', '.join(day_indoor_picked)}."
            else:
                action_txt = (
                    f"Outdoor stop(s) ({', '.join(day_outdoor_notes) or 'Day schedule'}) kept due to limited mapped indoor OSM venues — "
                    f"{day_weather.get('indoor_recommendation', 'prefer indoor museums/cafes if rain occurs.')}"
                )
            weather_adjustments.append({
                "day_number": d_num,
                "date": d_date,
                "affected_window": day_weather.get("affected_window", "Daytime"),
                "suggested_window": day_weather.get("suggested_window", "Check hourly updates"),
                "reason": day_weather.get("reason", "Adverse weather condition"),
                "adjustment": action_txt,
            })

    return {
        "activities": activities,
        "weather_adjustments": weather_adjustments,
        "local_transport_total": round(local_transport_total, 2),
        "meals_total": round(meals_total, 2),
        "attractions_total": round(attractions_total, 2),
    }


def compute_plan_budget_breakdown(
    *,
    available_budget: float,
    num_travellers: int,
    num_days: int,
    currency: str,
    selected_transport: dict[str, Any] | None,
    selected_hotel: dict[str, Any] | None,
    schedule_result: dict[str, Any],
    additional_extra: float = 0.0,
    reserve_pct: float = 0.08,
) -> dict[str, Any]:
    travellers = max(1, int(num_travellers))
    days = max(1, int(num_days))
    tr_leg = round(float(selected_transport["estimated_fare"]), 2) if selected_transport else 0.0
    accom_total = round(float(selected_hotel["total_cost"]), 2) if selected_hotel else 0.0
    meals_total = round(float(schedule_result["meals_total"]), 2)
    local_tr = round(float(schedule_result["local_transport_total"]), 2)
    attractions_total = round(float(schedule_result["attractions_total"]), 2)

    base_add = convert_from_inr(180.0 * days * travellers, currency) + float(additional_extra)
    subtotal = tr_leg * 2.0 + accom_total + meals_total + local_tr + attractions_total + base_add
    emergency_reserve = round(subtotal * max(0.0, reserve_pct), 2)
    total_cost = round(subtotal + emergency_reserve, 2)
    remaining = round(float(available_budget) - total_cost, 2)

    verified_live_total = (tr_leg * 2.0) if (selected_transport and selected_transport.get("pricing_type") == "verified_live") else 0.0
    estimated_total = round(total_cost - verified_live_total, 2)

    return {
        "outbound_transport": tr_leg,
        "return_transport": tr_leg,
        "accommodation": accom_total,
        "food": meals_total,
        "local_transport": local_tr,
        "sightseeing_activities": attractions_total,
        "additional_expenses": round(base_add, 2),
        "emergency_reserve": emergency_reserve,
        "original_budget": round(float(available_budget), 2),
        "total_estimated_cost": total_cost,
        "remaining_balance": remaining,
        "over_budget_by": round(max(0.0, -remaining), 2),
        "cost_per_traveller": round(total_cost / travellers, 2),
        "daily_spending_estimate": round(total_cost / days, 2),
        "verified_live_total": round(verified_live_total, 2),
        "estimated_benchmark_total": estimated_total,
    }


def optimize_plan_within_budget(
    *,
    available_budget: float,
    origin_name: str,
    destination_name: str,
    departure_date: str,
    num_days: int,
    num_travellers: int,
    currency: str,
    transport_options: list[dict[str, Any]],
    selected_transport: dict[str, Any] | None,
    hotels: list[dict[str, Any]],
    selected_hotel: dict[str, Any] | None,
    restaurants: list[dict[str, Any]],
    attractions: list[dict[str, Any]],
    weather: dict[str, Any] | None,
    safety_summary: dict[str, Any] | None,
    safety_priority: float = 4.0,
    additional_extra: float = 0.0,
    pinned_extra_attractions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Iteratively explore cheaper hotels, transport, economical meals, free attractions, and tighter reserves."""
    cur_tr = selected_transport
    cur_hotel = selected_hotel
    food_mult = 1.0
    prefer_free = False
    reserve_pct = 0.08
    log: list[str] = []

    def _eval():
        sched = build_day_wise_schedule(
            origin_name=origin_name,
            destination_name=destination_name,
            departure_date=departure_date,
            num_days=num_days,
            num_travellers=num_travellers,
            currency=currency,
            selected_transport=cur_tr,
            selected_hotel=cur_hotel,
            restaurants=restaurants,
            attractions=attractions,
            weather=weather,
            safety_summary=safety_summary,
            food_budget_multiplier=food_mult,
            prefer_free_attractions=prefer_free,
            pinned_extra_attractions=pinned_extra_attractions,
        )
        bd = compute_plan_budget_breakdown(
            available_budget=available_budget,
            num_travellers=num_travellers,
            num_days=num_days,
            currency=currency,
            selected_transport=cur_tr,
            selected_hotel=cur_hotel,
            schedule_result=sched,
            additional_extra=additional_extra,
            reserve_pct=reserve_pct,
        )
        return sched, bd

    sched, bd = _eval()
    if available_budget <= 0 or bd["total_estimated_cost"] <= available_budget:
        return {
            "optimized": False,
            "selected_transport": cur_tr,
            "selected_hotel": cur_hotel,
            "schedule": sched,
            "budget_breakdown": bd,
            "optimization_log": log,
        }

    # Step 1: Switch to a cheaper hotel option if available
    if hotels and cur_hotel:
        cheaper_hotels = sorted(hotels, key=lambda h: float(h["total_cost"]))
        if float(cheaper_hotels[0]["total_cost"]) < float(cur_hotel["total_cost"]) * 0.96:
            old_h, cur_hotel = cur_hotel, cheaper_hotels[0]
            saved = round(float(old_h["total_cost"]) - float(cur_hotel["total_cost"]), 2)
            log.append(f"Switched accommodation from '{old_h['name']}' to economical option '{cur_hotel['name']}' (saved {saved:,.2f} {currency}).")
            sched, bd = _eval()

    # Step 2: Switch to a cheaper safe transport mode if still over budget
    if bd["total_estimated_cost"] > available_budget and transport_options and cur_tr:
        candidates = [
            o for o in transport_options
            if float(o["estimated_fare"]) < float(cur_tr["estimated_fare"]) * 0.92
            and not (safety_priority >= 4.0 and o["mode"] == "Intercity Bus" and float(o["duration_min"]) > 600)
        ]
        if candidates:
            cheaper_tr = min(candidates, key=lambda o: float(o["estimated_fare"]))
            old_tr, cur_tr = cur_tr, cheaper_tr
            saved = round((float(old_tr["estimated_fare"]) - float(cur_tr["estimated_fare"])) * 2.0, 2)
            log.append(f"Switched round-trip transport from {old_tr['mode']} to {cur_tr['mode']} (saved {saved:,.2f} {currency}).")
            sched, bd = _eval()

    # Step 3: Economical food choices
    if bd["total_estimated_cost"] > available_budget:
        food_mult = 0.72
        log.append("Adjusted meal picks toward economical local/casual dining venues (~28% dining reduction).")
        sched, bd = _eval()

    # Step 4: Prioritize free / zero-ticket attractions
    if bd["total_estimated_cost"] > available_budget:
        prefer_free = True
        log.append("Prioritized free/public-access attractions, parks, and heritage walks to trim entry fees.")
        sched, bd = _eval()

    # Step 5: Reduce emergency reserve floor from 8% to 3% while warning user clearly
    if bd["total_estimated_cost"] > available_budget:
        reserve_pct = 0.03
        log.append("Lowered contingency reserve buffer from 8% to 3% emergency floor (kept essential activities intact).")
        sched, bd = _eval()

    if bd["total_estimated_cost"] > available_budget:
        log.append(
            f"Note: Minimum essential plan ({bd['total_estimated_cost']:,.2f} {currency}) still exceeds budget ({available_budget:,.2f} {currency}) "
            f"by {bd['over_budget_by']:,.2f} {currency} without dropping core travel or shortening days."
        )

    return {
        "optimized": True,
        "selected_transport": cur_tr,
        "selected_hotel": cur_hotel,
        "schedule": sched,
        "budget_breakdown": bd,
        "optimization_log": log,
        "food_budget_multiplier": food_mult,
        "prefer_free_attractions": prefer_free,
        "reserve_pct": reserve_pct,
    }


def _build_planned_expense_rows(
    budget_id: int,
    user_id: int,
    dep_date: str,
    ret_date: str,
    selected_transport: dict[str, Any] | None,
    selected_hotel: dict[str, Any] | None,
    breakdown: dict[str, Any],
    destination_name: str,
) -> list[dict[str, Any]]:
    tr_mode = selected_transport["subcategory"] if selected_transport else "Train"
    tr_src = "api_sourced" if (selected_transport and selected_transport.get("pricing_type") == "verified_live") else "user_entered"
    rows = [
        {
            "budget_id": budget_id,
            "user_id": user_id,
            "category_group": "transportation",
            "subcategory": tr_mode,
            "item_name": f"Round-trip {selected_transport['mode'] if selected_transport else 'Intercity'} ({selected_transport['provider'] if selected_transport else 'Est.'})",
            "location": destination_name,
            "amount": round(breakdown["outbound_transport"] + breakdown["return_transport"], 2),
            "price_source": tr_src,
            "planned_date": dep_date,
            "notes": f"Outbound + Return ({(selected_transport or {}).get('source', 'Benchmark estimate')})",
        },
        {
            "budget_id": budget_id,
            "user_id": user_id,
            "category_group": "transportation",
            "subcategory": "Local transport",
            "item_name": "Local sightseeing transfers & cabs",
            "location": destination_name,
            "amount": round(breakdown["local_transport"], 2),
            "price_source": "user_entered",
            "planned_date": dep_date,
            "notes": "Distance-weighted transfers across daily stops",
        },
        {
            "budget_id": budget_id,
            "user_id": user_id,
            "category_group": "accommodation",
            "subcategory": selected_hotel["accommodation_type"] if selected_hotel else "Hotel",
            "item_name": selected_hotel["name"] if selected_hotel else f"Stay near {destination_name}",
            "location": destination_name,
            "amount": round(breakdown["accommodation"], 2),
            "price_source": "user_entered",
            "check_in_date": dep_date,
            "check_out_date": ret_date,
            "num_rooms": selected_hotel["num_rooms"] if selected_hotel else 1,
            "nights": selected_hotel["nights"] if selected_hotel else 1,
            "cost_per_night": selected_hotel["cost_per_night"] if selected_hotel else 0.0,
            "accommodation_type": selected_hotel["accommodation_type"] if selected_hotel else "Hotel",
            "notes": (selected_hotel or {}).get("source", "Estimated accommodation benchmark"),
        },
        {
            "budget_id": budget_id,
            "user_id": user_id,
            "category_group": "food",
            "subcategory": "Other daily expenses",
            "item_name": "Daily meals (Breakfast, Lunch & Dinner)",
            "location": destination_name,
            "amount": round(breakdown["food"], 2),
            "price_source": "user_entered",
            "planned_date": dep_date,
            "notes": "Estimated from discovered OSM restaurants and dietary preferences",
        },
        {
            "budget_id": budget_id,
            "user_id": user_id,
            "category_group": "activity",
            "subcategory": "Tourist Attraction",
            "item_name": "Sightseeing & attraction tickets",
            "location": destination_name,
            "amount": round(breakdown["sightseeing_activities"], 2),
            "price_source": "user_entered",
            "planned_date": dep_date,
            "notes": "Calculated from scheduled itinerary attractions",
        },
        {
            "budget_id": budget_id,
            "user_id": user_id,
            "category_group": "additional",
            "subcategory": "Miscellaneous expenses",
            "item_name": "Daily essentials & local contingency",
            "location": destination_name,
            "amount": round(breakdown["additional_expenses"], 2),
            "price_source": "user_entered",
            "planned_date": dep_date,
            "notes": "Water, local essentials & incidentals",
        },
        {
            "budget_id": budget_id,
            "user_id": user_id,
            "category_group": "additional",
            "subcategory": "Emergency reserve",
            "item_name": "Safety & emergency reserve fund",
            "location": destination_name,
            "amount": round(breakdown["emergency_reserve"], 2),
            "price_source": "user_entered",
            "planned_date": dep_date,
            "notes": "Women's travel safety reserve",
        },
    ]
    return rows


def capture_trip_snapshot(conn, user_id: int, trip_id: int) -> dict[str, Any]:
    """Capture complete relational state of a trip for non-destructive rollback."""
    trip = conn.execute("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
    if trip is None:
        raise AutoPlannerError("Trip not found.", 404)
    budget = conn.execute(
        "SELECT * FROM trip_budgets WHERE trip_id = ? AND user_id = ? ORDER BY id ASC LIMIT 1",
        (trip_id, user_id),
    ).fetchone()
    planned = []
    if budget is not None:
        planned = [
            dict(r)
            for r in conn.execute("SELECT * FROM planned_expenses WHERE budget_id = ? ORDER BY id ASC", (budget["id"],)).fetchall()
        ]
    itin = conn.execute("SELECT * FROM itineraries WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
    acts = []
    if itin is not None:
        acts = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM itinerary_activities WHERE itinerary_id = ? ORDER BY day_number ASC, sort_order ASC, id ASC",
                (itin["id"],),
            ).fetchall()
        ]
    tp = conn.execute("SELECT * FROM trip_plans WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
    return {
        "trip": dict(trip),
        "budget": dict(budget) if budget else None,
        "planned_expenses": planned,
        "itinerary": dict(itin) if itin else None,
        "itinerary_activities": acts,
        "trip_plan": json.loads(tp["plan_json"]) if tp else None,
        "preferences": json.loads(tp["preferences_json"]) if tp else None,
        "version_number": int(tp["version_number"]) if tp else 0,
    }


def save_trip_version_snapshot(
    conn,
    user_id: int,
    trip_id: int,
    label: str,
    source_scenario_id: int | None = None,
) -> int:
    snap = capture_trip_snapshot(conn, user_id, trip_id)
    max_v = conn.execute(
        "SELECT COALESCE(MAX(version_number), 0) AS m FROM trip_versions WHERE trip_id = ? AND user_id = ?",
        (trip_id, user_id),
    ).fetchone()["m"]
    next_v = int(max_v) + 1
    conn.execute(
        """
        INSERT INTO trip_versions (trip_id, user_id, version_number, label, source_scenario_id, snapshot_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (trip_id, user_id, next_v, label, source_scenario_id, json.dumps(snap), _now_iso()),
    )
    return next_v


def apply_plan_to_trip_tx(
    conn,
    *,
    user_id: int,
    trip_id: int,
    trip_updates: dict[str, Any],
    preferences: dict[str, Any],
    plan_payload: dict[str, Any],
    planned_rows_builder_args: dict[str, Any],
    activities: list[dict[str, Any]],
    version_label: str,
    source_scenario_id: int | None = None,
) -> int:
    """Atomically save snapshot + apply updated trip, budget, planned_expenses, itinerary, and plan_json."""
    now = _now_iso()
    existing_tp = conn.execute("SELECT version_number FROM trip_plans WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
    existing_acts = conn.execute(
        "SELECT COUNT(*) AS c FROM itinerary_activities a JOIN itineraries i ON i.id = a.itinerary_id WHERE i.trip_id = ? AND a.user_id = ?",
        (trip_id, user_id),
    ).fetchone()["c"]
    if existing_tp or existing_acts > 0:
        save_trip_version_snapshot(conn, user_id, trip_id, f"Before: {version_label}", source_scenario_id)

    conn.execute(
        """
        UPDATE trips
        SET origin_name = ?, origin_lat = ?, origin_lon = ?,
            destination_name = ?, destination_lat = ?, destination_lon = ?,
            departure_date = ?, return_date = ?, num_travellers = ?, num_days = ?,
            available_budget = ?, preferred_currency = ?, travel_preferences = ?, updated_at = ?
        WHERE id = ? AND user_id = ?
        """,
        (
            trip_updates["origin_name"],
            trip_updates.get("origin_lat"),
            trip_updates.get("origin_lon"),
            trip_updates["destination_name"],
            trip_updates.get("destination_lat"),
            trip_updates.get("destination_lon"),
            trip_updates["departure_date"],
            trip_updates["return_date"],
            int(trip_updates["num_travellers"]),
            int(trip_updates["num_days"]),
            float(trip_updates["available_budget"]),
            trip_updates["preferred_currency"],
            trip_updates.get("travel_preferences", ""),
            now,
            trip_id,
            user_id,
        ),
    )

    b_row = conn.execute(
        "SELECT id FROM trip_budgets WHERE trip_id = ? AND user_id = ? ORDER BY id ASC LIMIT 1",
        (trip_id, user_id),
    ).fetchone()
    if b_row is None:
        cur_b = conn.execute(
            """
            INSERT INTO trip_budgets (
                trip_id, user_id, name, origin_name, destination_name, departure_date, return_date,
                num_travellers, num_days, available_budget, preferred_currency, travel_preferences, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trip_id,
                user_id,
                f"{trip_updates['title']} Budget",
                trip_updates["origin_name"],
                trip_updates["destination_name"],
                trip_updates["departure_date"],
                trip_updates["return_date"],
                int(trip_updates["num_travellers"]),
                int(trip_updates["num_days"]),
                float(trip_updates["available_budget"]),
                trip_updates["preferred_currency"],
                trip_updates.get("travel_preferences", ""),
                now,
                now,
            ),
        )
        budget_id = int(cur_b.lastrowid)
    else:
        budget_id = int(b_row["id"])
        conn.execute(
            """
            UPDATE trip_budgets
            SET origin_name = ?, destination_name = ?, departure_date = ?, return_date = ?,
                num_travellers = ?, num_days = ?, available_budget = ?, preferred_currency = ?,
                travel_preferences = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                trip_updates["origin_name"],
                trip_updates["destination_name"],
                trip_updates["departure_date"],
                trip_updates["return_date"],
                int(trip_updates["num_travellers"]),
                int(trip_updates["num_days"]),
                float(trip_updates["available_budget"]),
                trip_updates["preferred_currency"],
                trip_updates.get("travel_preferences", ""),
                now,
                budget_id,
                user_id,
            ),
        )

    conn.execute("DELETE FROM planned_expenses WHERE budget_id = ? AND user_id = ?", (budget_id, user_id))
    expense_rows = _build_planned_expense_rows(budget_id, user_id, **planned_rows_builder_args)
    for row in expense_rows:
        conn.execute(
            """
            INSERT INTO planned_expenses (
                budget_id, user_id, category_group, subcategory, item_name, location, amount,
                price_source, planned_date, check_in_date, check_out_date, num_rooms, nights,
                cost_per_night, accommodation_type, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                budget_id,
                user_id,
                row["category_group"],
                row["subcategory"],
                row["item_name"],
                row.get("location", ""),
                float(row["amount"]),
                row["price_source"],
                row.get("planned_date", ""),
                row.get("check_in_date", ""),
                row.get("check_out_date", ""),
                int(row.get("num_rooms", 1)),
                int(row.get("nights", 1)),
                float(row.get("cost_per_night", 0.0)),
                row.get("accommodation_type", ""),
                row.get("notes", ""),
                now,
            ),
        )

    it_row = conn.execute("SELECT id FROM itineraries WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
    if it_row is None:
        cur_i = conn.execute(
            "INSERT INTO itineraries (trip_id, user_id, title, notes, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?)",
            (trip_id, user_id, f"{trip_updates['title']} Itinerary", now, now),
        )
        itin_id = int(cur_i.lastrowid)
    else:
        itin_id = int(it_row["id"])
        conn.execute("UPDATE itineraries SET updated_at = ? WHERE id = ?", (now, itin_id))

    conn.execute("DELETE FROM itinerary_activities WHERE itinerary_id = ? AND user_id = ?", (itin_id, user_id))
    for act in activities:
        conn.execute(
            """
            INSERT INTO itinerary_activities (
                itinerary_id, user_id, day_number, activity_date, start_time, end_time, sort_order,
                activity_type, title, location_name, lat, lon, transport_mode, accommodation_name,
                estimated_cost, price_source, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                itin_id,
                user_id,
                int(act["day_number"]),
                act.get("activity_date", ""),
                act.get("start_time", "09:00"),
                act.get("end_time", "10:00"),
                int(act.get("sort_order", 0)),
                act.get("activity_type", "attraction"),
                act["title"],
                act.get("location_name", ""),
                act.get("lat"),
                act.get("lon"),
                act.get("transport_mode", ""),
                act.get("accommodation_name", ""),
                float(act.get("estimated_cost", 0.0)),
                act.get("price_source", "user_entered"),
                act.get("notes", ""),
                now,
            ),
        )

    new_ver = (int(existing_tp["version_number"]) + 1) if existing_tp else 1
    conn.execute(
        """
        INSERT INTO trip_plans (trip_id, user_id, preferences_json, plan_json, version_number, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(trip_id) DO UPDATE SET
            preferences_json = excluded.preferences_json,
            plan_json = excluded.plan_json,
            version_number = excluded.version_number,
            updated_at = excluded.updated_at
        """,
        (trip_id, user_id, json.dumps(preferences), json.dumps(plan_payload), new_ver, now, now),
    )

    if existing_tp is None and existing_acts == 0:
        save_trip_version_snapshot(conn, user_id, trip_id, version_label, source_scenario_id)

    create_notification(
        user_id=user_id,
        notif_type="itinerary_update",
        title=f"Auto-Plan synced: {trip_updates['title']}",
        message=f"Updated {trip_updates['num_days']}-day itinerary and budget (v{new_ver}).",
        severity="info",
        related_entity_type="trip",
        related_entity_id=trip_id,
        conn=conn,
    )
    return new_ver


def generate_auto_trip_plan(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    """
    Create or load a trip, discover real transport/accommodation/dining/attractions/safety/weather,
    build an optimised budget & day-wise itinerary, and save atomically.
    """
    trip_id = data.get("trip_id")
    if trip_id is not None:
        trip = get_trip_detail(user_id, int(trip_id))
        origin_name = str(data.get("origin_name") or trip["origin_name"]).strip()
        dest_name = str(data.get("destination_name") or trip["destination_name"]).strip()
        departure_date = str(data.get("departure_date") or trip["departure_date"]).strip()
        return_date = str(data.get("return_date") or trip["return_date"]).strip()
        num_travellers = int(data.get("num_travellers") or trip["num_travellers"])
        available_budget = float(data.get("available_budget") if data.get("available_budget") is not None else trip["available_budget"])
        currency = str(data.get("preferred_currency") or trip["preferred_currency"]).upper()
        title = str(data.get("title") or trip["title"]).strip()
        src_lat, src_lon = trip.get("origin_lat"), trip.get("origin_lon")
        dst_lat, dst_lon = trip.get("destination_lat"), trip.get("destination_lon")
    else:
        origin_name = str(data.get("origin_name", "")).strip()
        dest_name = str(data.get("destination_name", "")).strip()
        departure_date = str(data.get("departure_date", "")).strip()
        return_date = str(data.get("return_date", "")).strip()
        duration_days = data.get("duration_days")
        if not return_date and departure_date and duration_days:
            dep_d = date.fromisoformat(departure_date)
            return_date = (dep_d + timedelta(days=max(1, int(duration_days)) - 1)).isoformat()
        title = str(data.get("title") or f"{dest_name.split(',')[0].strip()} Auto Trip").strip()
        num_travellers = int(data.get("num_travellers", 1))
        available_budget = float(data.get("available_budget", 0.0))
        currency = str(data.get("preferred_currency", "INR")).upper()
        if currency not in CURRENCIES:
            currency = "INR"
        created = create_trip(
            user_id,
            {
                "title": title,
                "origin_name": origin_name,
                "origin_lat": data.get("origin_lat"),
                "origin_lon": data.get("origin_lon"),
                "destination_name": dest_name,
                "destination_lat": data.get("destination_lat"),
                "destination_lon": data.get("destination_lon"),
                "departure_date": departure_date,
                "return_date": return_date,
                "num_travellers": num_travellers,
                "available_budget": available_budget,
                "preferred_currency": currency,
                "travel_preferences": str(data.get("travel_style") or data.get("travel_preferences") or "Solo Explorer"),
                "notes": str(data.get("notes", "")).strip(),
            },
        )
        trip = created
        trip_id = int(trip["id"])
        src_lat, src_lon = trip.get("origin_lat"), trip.get("origin_lon")
        dst_lat, dst_lon = trip.get("destination_lat"), trip.get("destination_lon")

    if src_lat is None or src_lon is None:
        g = geocode_place(origin_name)
        if g.get("found"):
            src_lat, src_lon = g["lat"], g["lon"]
    if dst_lat is None or dst_lon is None:
        g = geocode_place(dest_name)
        if g.get("found"):
            dst_lat, dst_lon = g["lat"], g["lon"]

    dep_dt = date.fromisoformat(departure_date)
    ret_dt = date.fromisoformat(return_date)
    num_days = max(1, (ret_dt - dep_dt).days + 1)

    preferences = {
        "travel_style": str(data.get("travel_style") or trip.get("travel_preferences") or "Solo Explorer"),
        "transport_preference": str(data.get("transport_preference") or "Balanced (Cost & Time)"),
        "accommodation_tier": str(data.get("accommodation_tier") or "Mid-Range Safe Stay"),
        "food_preference": str(data.get("food_preference") or "Balanced Local Cuisine"),
        "interests": list(data.get("interests") or ["Heritage & Museums", "Nature & Parks"]),
        "auto_optimize": bool(data.get("auto_optimize", True)),
        "safety_priority": float(data.get("safety_priority", 4.0)),
    }

    transport = discover_transport_options(
        origin_name,
        dest_name,
        src_lat,
        src_lon,
        dst_lat,
        dst_lon,
        departure_date,
        num_travellers=num_travellers,
        num_days=num_days,
        currency=currency,
        transport_preference=preferences["transport_preference"],
        safety_priority=preferences["safety_priority"],
    )
    venues = discover_destination_venues(
        dest_name,
        dst_lat,
        dst_lon,
        num_travellers=num_travellers,
        num_days=num_days,
        currency=currency,
        accommodation_tier=preferences["accommodation_tier"],
        food_preference=preferences["food_preference"],
        interests=preferences["interests"],
    )
    weather = fetch_weather_forecast(dst_lat, dst_lon, departure_date, num_days)
    safety_summary = fetch_destination_safety_summary(dst_lat, dst_lon, src_lat, src_lon)

    sel_tr = transport.get("selected_option")
    sel_hotel = venues["hotels"][0] if venues["hotels"] else None

    if preferences["auto_optimize"]:
        opt = optimize_plan_within_budget(
            available_budget=available_budget,
            origin_name=origin_name,
            destination_name=dest_name,
            departure_date=departure_date,
            num_days=num_days,
            num_travellers=num_travellers,
            currency=currency,
            transport_options=transport["options"],
            selected_transport=sel_tr,
            hotels=venues["hotels"],
            selected_hotel=sel_hotel,
            restaurants=venues["restaurants"],
            attractions=venues["attractions"],
            weather=weather,
            safety_summary=safety_summary,
            safety_priority=preferences["safety_priority"],
        )
        sel_tr = opt["selected_transport"]
        sel_hotel = opt["selected_hotel"]
        sched = opt["schedule"]
        breakdown = opt["budget_breakdown"]
        opt_log = opt["optimization_log"]
    else:
        sched = build_day_wise_schedule(
            origin_name=origin_name,
            destination_name=dest_name,
            departure_date=departure_date,
            num_days=num_days,
            num_travellers=num_travellers,
            currency=currency,
            selected_transport=sel_tr,
            selected_hotel=sel_hotel,
            restaurants=venues["restaurants"],
            attractions=venues["attractions"],
            weather=weather,
            safety_summary=safety_summary,
        )
        breakdown = compute_plan_budget_breakdown(
            available_budget=available_budget,
            num_travellers=num_travellers,
            num_days=num_days,
            currency=currency,
            selected_transport=sel_tr,
            selected_hotel=sel_hotel,
            schedule_result=sched,
        )
        opt_log = []

    plan_payload = {
        "generated_at": _now_iso(),
        "transport": {
            "selected": sel_tr,
            "options": transport["options"],
            "road_distance_km": transport["road_distance_km"],
            "direct_distance_km": transport["direct_distance_km"],
            "road_source": transport["road_source"],
        },
        "accommodation": {
            "selected": sel_hotel,
            "options": venues["hotels"],
        },
        "dining": {
            "restaurants": venues["restaurants"],
            "food_preference": preferences["food_preference"],
        },
        "attractions": venues["attractions"],
        "venue_source_status": venues["source_status"],
        "overpass_error": venues["overpass_error"],
        "weather": weather,
        "weather_adjustments": sched.get("weather_adjustments", []),
        "safety_summary": safety_summary,
        "budget_breakdown": breakdown,
        "optimization_log": opt_log,
    }

    with db_session() as conn:
        ver = apply_plan_to_trip_tx(
            conn,
            user_id=user_id,
            trip_id=int(trip_id),
            trip_updates={
                "title": title,
                "origin_name": origin_name,
                "origin_lat": src_lat,
                "origin_lon": src_lon,
                "destination_name": dest_name,
                "destination_lat": dst_lat,
                "destination_lon": dst_lon,
                "departure_date": departure_date,
                "return_date": return_date,
                "num_travellers": num_travellers,
                "num_days": num_days,
                "available_budget": available_budget,
                "preferred_currency": currency,
                "travel_preferences": preferences["travel_style"],
            },
            preferences=preferences,
            plan_payload=plan_payload,
            planned_rows_builder_args={
                "dep_date": departure_date,
                "ret_date": return_date,
                "selected_transport": sel_tr,
                "selected_hotel": sel_hotel,
                "breakdown": breakdown,
                "destination_name": dest_name,
            },
            activities=sched["activities"],
            version_label="Initial Automatic Plan",
        )

    return get_trip_plan_bundle(user_id, int(trip_id))


def get_trip_plan_bundle(user_id: int, trip_id: int) -> dict[str, Any]:
    trip = get_trip_detail(user_id, trip_id)
    itinerary = get_itinerary_for_trip(user_id, trip_id)
    with db_session() as conn:
        tp = conn.execute("SELECT * FROM trip_plans WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
    plan_data = json.loads(tp["plan_json"]) if tp else None
    prefs = json.loads(tp["preferences_json"]) if tp else {}
    return {
        "trip": trip,
        "itinerary": itinerary,
        "has_auto_plan": plan_data is not None,
        "version_number": int(tp["version_number"]) if tp else 0,
        "preferences": prefs,
        "plan": plan_data,
    }


def regenerate_itinerary_day(user_id: int, trip_id: int, day_number: int) -> dict[str, Any]:
    """Regenerate only a single day of the trip itinerary using fresh/rotated venues and recalculate costs."""
    bundle = get_trip_plan_bundle(user_id, trip_id)
    trip = bundle["trip"]
    num_days = max(1, int(trip["num_days"]))
    target_day = max(1, min(num_days, int(day_number)))

    if not bundle["has_auto_plan"]:
        return generate_auto_trip_plan(user_id, {"trip_id": trip_id, "auto_optimize": False})

    plan = deepcopy(bundle["plan"])
    prefs = deepcopy(bundle["preferences"])
    sel_tr = (plan.get("transport") or {}).get("selected")
    sel_hotel = (plan.get("accommodation") or {}).get("selected")
    restaurants = (plan.get("dining") or {}).get("restaurants") or []
    attractions = plan.get("attractions") or []
    weather = plan.get("weather")

    existing_acts = bundle["itinerary"]["activities"]
    other_days_acts = [a for a in existing_acts if int(a["day_number"]) != target_day]
    used_titles_other = {a["title"].lower() for a in other_days_acts}
    fresh_pool = [a for a in attractions if a["name"].lower() not in " ".join(used_titles_other)] or attractions

    seed = int(datetime.now().timestamp()) % 7 + target_day
    regen_sched = build_day_wise_schedule(
        origin_name=trip["origin_name"],
        destination_name=trip["destination_name"],
        departure_date=trip["departure_date"],
        num_days=num_days,
        num_travellers=trip["num_travellers"],
        currency=trip["preferred_currency"],
        selected_transport=sel_tr,
        selected_hotel=sel_hotel,
        restaurants=restaurants,
        attractions=fresh_pool,
        weather=weather,
        safety_summary=plan.get("safety_summary"),
        seed_offset=seed,
    )
    new_day_acts = [a for a in regen_sched["activities"] if int(a["day_number"]) == target_day]
    merged_acts = sorted(other_days_acts + new_day_acts, key=lambda a: (int(a["day_number"]), a.get("start_time", "09:00")))
    for idx, a in enumerate(merged_acts):
        a["sort_order"] = idx

    meals_sum = sum(float(a.get("estimated_cost", 0.0)) for a in merged_acts if a.get("activity_type") == "meal")
    act_sum = sum(float(a.get("estimated_cost", 0.0)) for a in merged_acts if a.get("activity_type") == "attraction")
    local_tr = round(act_sum * 0.15, 2)
    bd = compute_plan_budget_breakdown(
        available_budget=trip["available_budget"],
        num_travellers=trip["num_travellers"],
        num_days=num_days,
        currency=trip["preferred_currency"],
        selected_transport=sel_tr,
        selected_hotel=sel_hotel,
        schedule_result={"meals_total": meals_sum, "attractions_total": round(act_sum * 0.85, 2), "local_transport_total": local_tr},
    )
    plan["budget_breakdown"] = bd

    with db_session() as conn:
        apply_plan_to_trip_tx(
            conn,
            user_id=user_id,
            trip_id=trip_id,
            trip_updates=trip,
            preferences=prefs,
            plan_payload=plan,
            planned_rows_builder_args={
                "dep_date": trip["departure_date"],
                "ret_date": trip["return_date"],
                "selected_transport": sel_tr,
                "selected_hotel": sel_hotel,
                "breakdown": bd,
                "destination_name": trip["destination_name"],
            },
            activities=merged_acts,
            version_label=f"Regenerated Day {target_day}",
        )
    return get_trip_plan_bundle(user_id, trip_id)
