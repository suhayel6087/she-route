"""Dynamic What-If Simulator, automatic replanner, scenario persistence, and version rollback."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import math
from typing import Any

from core.auto_planner_service import (
    _build_planned_expense_rows,
    apply_plan_to_trip_tx,
    build_day_wise_schedule,
    compute_plan_budget_breakdown,
    get_trip_plan_bundle,
    optimize_plan_within_budget,
    save_trip_version_snapshot,
)
from core.budget_service import compute_budget_summary, get_budget_detail
from core.database import db_session
from core.discovery_service import (
    convert_from_inr,
    discover_destination_venues,
    discover_transport_options,
    fetch_destination_safety_summary,
    fetch_weather_forecast,
)
from core.geo_service import compute_routes, geocode_place, haversine_km, search_locations
from core.itinerary_service import get_itinerary_for_trip
from core.notification_service import create_notification
from core.trip_service import get_trip_detail


class SimulatorError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_date(iso_str: str, fallback: date | None = None) -> date:
    try:
        return date.fromisoformat(str(iso_str).strip())
    except Exception:
        return fallback or (date.today() + timedelta(days=7))


def _synthesize_baseline_from_records(
    trip: dict[str, Any],
    budget: dict[str, Any],
    base_summary: dict[str, Any],
    activities: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a baseline structured representation for manually created trips without a saved trip_plans row."""
    planned = budget.get("planned_expenses") or []
    tr_items = [p for p in planned if p["category_group"] == "transportation" and "local" not in p.get("subcategory", "").lower()]
    if not tr_items:
        tr_items = [p for p in planned if p["category_group"] == "transportation"]
    tr_total = round(sum(float(p["amount"]) for p in tr_items), 2)
    tr_sub = tr_items[0]["subcategory"] if tr_items else "Train"

    accom_items = [p for p in planned if p["category_group"] == "accommodation"]
    accom_total = round(sum(float(p["amount"]) for p in accom_items), 2)
    nights = max(1, int(trip["num_days"]) - 1)
    rooms = int(accom_items[0]["num_rooms"]) if accom_items else max(1, math.ceil(int(trip["num_travellers"]) / 2))
    accom_name = accom_items[0]["item_name"] if accom_items else f"Stay near {trip['destination_name']}"
    accom_type = accom_items[0]["accommodation_type"] or accom_items[0]["subcategory"] if accom_items else "Hotel"

    selected_tr = {
        "id": tr_sub.lower().replace(" ", "_"),
        "mode": tr_sub,
        "subcategory": tr_sub,
        "provider": tr_items[0]["item_name"] if tr_items else f"Saved {tr_sub}",
        "estimated_fare": round(tr_total / 2.0, 2) if tr_total > 0 else 0.0,
        "fare_per_person": round((tr_total / 2.0) / max(1, int(trip["num_travellers"])), 2) if tr_total > 0 else 0.0,
        "currency": trip["preferred_currency"],
        "pricing_type": "user_entered",
        "duration_min": 240.0,
        "duration_label": "Saved estimate",
        "departure_window": "08:00",
        "arrival_window": "12:00",
        "availability_status": "From saved trip budget",
        "source": "Saved Trip Budget",
        "booking_url": "",
    }
    selected_hotel = {
        "id": "saved_hotel",
        "name": accom_name,
        "accommodation_type": accom_type or "Hotel",
        "location": trip["destination_name"],
        "lat": trip.get("destination_lat"),
        "lon": trip.get("destination_lon"),
        "distance_from_center_km": 0.0,
        "cost_per_night": round(accom_total / max(1, nights * rooms), 2) if accom_total > 0 else 0.0,
        "nights": nights,
        "num_rooms": rooms,
        "total_cost": accom_total,
        "currency": trip["preferred_currency"],
        "pricing_type": "user_entered",
        "amenities": [],
        "source": "Saved Trip Budget",
        "verified_property": False,
    }
    return {
        "transport": {"selected": selected_tr, "options": [selected_tr]},
        "accommodation": {"selected": selected_hotel, "options": [selected_hotel]},
        "dining": {"restaurants": []},
        "attractions": [],
        "safety_summary": {
            "available": False,
            "police_count": 0,
            "hospital_count": 0,
            "pharmacy_count": 0,
            "transit_count": 0,
            "verified_reports_count": 0,
            "pending_reports_count": 0,
            "message": "Run discovery or destination check to retrieve live safety data.",
        },
        "weather": {"available": False, "days": {}},
        "budget_breakdown": {
            "outbound_transport": round(tr_total / 2.0, 2),
            "return_transport": round(tr_total / 2.0, 2),
            "accommodation": accom_total,
            "food": round(base_summary["total_food_cost"], 2),
            "local_transport": round(max(0.0, base_summary["total_transportation_cost"] - tr_total), 2),
            "sightseeing_activities": round(base_summary["total_activity_cost"], 2),
            "additional_expenses": round(base_summary["total_additional_cost"], 2),
            "emergency_reserve": 0.0,
            "original_budget": round(float(trip["available_budget"]), 2),
            "total_estimated_cost": round(base_summary["total_estimated_trip_cost"], 2),
            "remaining_budget": round(float(trip["available_budget"]) - base_summary["total_estimated_trip_cost"], 2),
            "cost_per_traveller": round(base_summary["cost_per_person"], 2),
            "daily_spending_estimate": round(base_summary["cost_per_day"], 2),
        },
    }


def _needs_discovery_refresh(payload: dict[str, Any], has_auto_plan: bool) -> bool:
    keys = (
        "new_destination_name",
        "hotel_unavailable",
        "selected_hotel_id",
        "new_accommodation_type",
        "transport_disrupted",
        "selected_transport_id",
        "new_transport_mode",
        "replace_expensive_activity",
        "weather_disruption",
        "optimize_within_budget",
    )
    if any(bool(payload.get(k)) for k in keys):
        return True
    if payload.get("add_attraction_names"):
        return True
    if has_auto_plan and (int(payload.get("extra_days", 0) or 0) != 0 or int(payload.get("travellers_delta", 0) or 0) != 0):
        return True
    return False


def run_what_if_simulation(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """
    Simulate changes against an actual saved trip, its budget, transport, accommodation,
    and itinerary. Preserves backward compatibility with legacy simulator parameters while
    supporting deep automatic replanning and scenario comparison.
    """
    try:
        trip_id = int(payload["trip_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SimulatorError("A valid saved trip_id is required.", 400) from exc

    bundle = get_trip_plan_bundle(user_id, trip_id)
    trip = bundle["trip"]
    budgets = trip.get("budgets", [])
    if not budgets:
        raise SimulatorError("This trip has no linked budget record yet.", 400)

    budget_id = int(payload.get("budget_id") or budgets[0]["id"])
    budget = get_budget_detail(user_id, budget_id)
    itinerary = bundle["itinerary"]

    base_planned = deepcopy(budget["planned_expenses"])
    base_actual = deepcopy(budget["actual_expenses"])
    base_summary = compute_budget_summary(budget, base_planned, base_actual)
    has_auto_plan = bundle["has_auto_plan"]
    base_plan = deepcopy(bundle["plan"]) if has_auto_plan else _synthesize_baseline_from_records(
        trip, budget, base_summary, itinerary["activities"]
    )
    base_prefs = deepcopy(bundle["preferences"]) if has_auto_plan else {
        "travel_style": trip.get("travel_preferences") or "Solo Explorer",
        "transport_preference": "Balanced (Cost & Time)",
        "accommodation_tier": "Mid-Range Safe Stay",
        "food_preference": "Balanced Local Cuisine",
        "interests": ["Heritage & Museums", "Nature & Parks"],
        "safety_priority": 4.0,
    }

    applied_changes: list[str] = []
    currency = trip["preferred_currency"]

    # Determine whether we run full replanner mode vs lightweight manual-record simulation
    # Note: manual trips with only simple legacy inputs preserve exact arithmetic compatibility
    advanced_flags = (
        has_auto_plan
        or int(payload.get("travellers_delta", 0) or 0) != 0
        or int(payload.get("extra_days", 0) or 0) < 0
        or int(payload.get("departure_date_shift_days", 0) or 0) != 0
        or bool(payload.get("hotel_unavailable"))
        or bool(payload.get("selected_hotel_id"))
        or bool(payload.get("new_accommodation_type"))
        or bool(payload.get("transport_disrupted"))
        or bool(payload.get("selected_transport_id"))
        or bool(payload.get("economical_meals"))
        or float(payload.get("food_budget_pct_change", 0.0) or 0.0) != 0.0
        or float(payload.get("emergency_expense", 0.0) or 0.0) != 0.0
        or bool(payload.get("add_attraction_names"))
        or bool(payload.get("replace_expensive_activity"))
        or bool(payload.get("weather_disruption"))
        or bool(payload.get("optimize_within_budget"))
    )

    sim_budget = deepcopy(budget)
    sim_planned = deepcopy(base_planned)
    sim_activities = deepcopy(itinerary["activities"])

    # Resolve target trip parameters
    new_dest_name = str(payload.get("new_destination_name", "")).strip()
    dest_changed = bool(new_dest_name and new_dest_name.lower() != trip["destination_name"].lower())
    target_dest = new_dest_name if dest_changed else trip["destination_name"]
    new_dest_lat = payload.get("new_destination_lat") if dest_changed else trip.get("destination_lat")
    new_dest_lon = payload.get("new_destination_lon") if dest_changed else trip.get("destination_lon")

    if dest_changed and (new_dest_lat is None or new_dest_lon is None):
        g = search_locations(new_dest_name, limit=1)
        if g.get("available") and g.get("results"):
            new_dest_lat = float(g["results"][0]["lat"])
            new_dest_lon = float(g["results"][0]["lon"])

    budget_delta = float(payload.get("budget_delta", 0.0) or 0.0)
    new_available_budget = max(0.0, round(float(budget["available_budget"]) + budget_delta, 2))
    if budget_delta != 0.0:
        applied_changes.append(f"Available budget adjusted by {budget_delta:+,.2f} {currency}")

    extra_days = int(payload.get("extra_days", 0) or 0)
    old_days = max(1, int(trip["num_days"]))
    new_days = max(1, old_days + extra_days)
    shift_days = int(payload.get("departure_date_shift_days", 0) or 0)
    dep_dt = _safe_date(trip["departure_date"]) + timedelta(days=shift_days)
    ret_dt = dep_dt + timedelta(days=new_days - 1)
    if shift_days != 0:
        applied_changes.append(f"Departure date shifted by {shift_days:+d} day(s) ({dep_dt.isoformat()} to {ret_dt.isoformat()})")
    if extra_days != 0:
        verb = f"Extended trip by {extra_days}" if extra_days > 0 else f"Shortened trip by {abs(extra_days)}"
        applied_changes.append(f"{verb} day(s) ({old_days} → {new_days} days)")

    trav_delta = int(payload.get("travellers_delta", 0) or 0)
    old_trav = max(1, int(trip["num_travellers"]))
    new_trav = max(1, old_trav + trav_delta)
    if trav_delta != 0:
        applied_changes.append(f"Travellers updated from {old_trav} to {new_trav}")

    # Travel & Route check (Nominatim + OSRM)
    travel_estimate: dict[str, Any] = {
        "destination_changed": dest_changed,
        "origin": trip["origin_name"],
        "destination": target_dest,
        "available": False,
        "message": "Original trip destination kept.",
    }
    if dest_changed:
        applied_changes.append(f"Destination changed from {trip['destination_name']} to {target_dest}")
        if trip.get("origin_lat") is not None and trip.get("origin_lon") is not None and new_dest_lat is not None and new_dest_lon is not None:
            rt = compute_routes(float(trip["origin_lat"]), float(trip["origin_lon"]), float(new_dest_lat), float(new_dest_lon), include_safety=False)
            if rt["available"]:
                rec = rt["recommended_route"]
                travel_estimate.update({
                    "available": True,
                    "distance_km": rec["distance_km"],
                    "duration_min": rec["duration_min"],
                    "message": f"OSRM road estimate to {target_dest}: {rec['distance_km']} km (~{rec['duration_min']} min).",
                })
            else:
                travel_estimate["message"] = f"Updated travel estimate unavailable: {rt['error']}"
        else:
            travel_estimate["message"] = "Updated travel estimate unavailable (missing coordinates or geocoder offline)."

    route_unavailable = bool(payload.get("route_unavailable", False)) or payload.get("transport_disrupted") == "route_unavailable"
    route_status: dict[str, Any] = {"simulated_unavailable": route_unavailable, "message": "Normal route assumed."}
    if route_unavailable:
        applied_changes.append("Simulated primary route unavailability")
        o_lat, o_lon = trip.get("origin_lat"), trip.get("origin_lon")
        d_lat, d_lon = new_dest_lat, new_dest_lon
        if None not in (o_lat, o_lon, d_lat, d_lon):
            rt = compute_routes(float(o_lat), float(o_lon), float(d_lat), float(d_lon), include_safety=False)
            if rt["available"]:
                rec = rt["recommended_route"]
                route_status["message"] = (
                    f"Primary road corridor ({rec['distance_km']} km, ~{rec['duration_min']} min) marked unavailable; "
                    "evaluate alternate transport modes (Train / Flight / Bus) or departure timing."
                )
            else:
                route_status["message"] = f"Alternate route check unavailable: {rt['error']}"
        else:
            route_status["message"] = "Primary route marked unavailable; coordinates are needed to query OSRM alternatives."

    if not advanced_flags:
        # Preserve exact legacy deterministic behavior for existing manual trips & tests
        sim_budget["available_budget"] = new_available_budget
        accom_pct = float(payload.get("accommodation_pct_change", 0.0) or 0.0)
        accom_delta = float(payload.get("accommodation_cost_delta", 0.0) or 0.0)
        if accom_pct != 0.0 or accom_delta != 0.0:
            accom_items = [p for p in sim_planned if p["category_group"] == "accommodation"]
            for p in accom_items:
                if accom_pct != 0.0:
                    p["amount"] = round(max(0.0, p["amount"] * (1.0 + accom_pct / 100.0)), 2)
            if accom_delta != 0.0:
                if accom_items:
                    accom_items[0]["amount"] = round(max(0.0, accom_items[0]["amount"] + accom_delta), 2)
                else:
                    sim_planned.append({
                        "id": -1, "budget_id": budget_id, "user_id": user_id,
                        "category_group": "accommodation", "subcategory": "Hotel",
                        "item_name": "Simulated accommodation change", "location": target_dest,
                        "amount": round(max(0.0, accom_delta), 2), "price_source": "user_entered",
                    })
            applied_changes.append(f"Accommodation adjusted ({accom_pct:+.1f}%, {accom_delta:+,.2f} {currency})")

        transport_delta = float(payload.get("transport_cost_delta", 0.0) or 0.0)
        new_transport_mode = str(payload.get("new_transport_mode", "")).strip()
        if transport_delta != 0.0 or new_transport_mode:
            trans_items = [p for p in sim_planned if p["category_group"] == "transportation"]
            if trans_items:
                trans_items[0]["amount"] = round(max(0.0, trans_items[0]["amount"] + transport_delta), 2)
                if new_transport_mode:
                    trans_items[0]["subcategory"] = new_transport_mode
            elif transport_delta > 0:
                sim_planned.append({
                    "id": -2, "budget_id": budget_id, "user_id": user_id,
                    "category_group": "transportation", "subcategory": new_transport_mode or "Other",
                    "item_name": f"Simulated transport ({new_transport_mode or 'updated'})", "location": target_dest,
                    "amount": round(transport_delta, 2), "price_source": "user_entered",
                })
            applied_changes.append(f"Transportation updated ({new_transport_mode or 'mode unchanged'}, {transport_delta:+,.2f} {currency})")

        if extra_days > 0:
            daily_accom = round(base_summary["total_accommodation_cost"] / old_days, 2)
            daily_food = round(base_summary["total_food_cost"] / old_days, 2)
            sim_budget["num_days"] = new_days
            if daily_accom > 0:
                sim_planned.append({
                    "id": -3, "budget_id": budget_id, "user_id": user_id,
                    "category_group": "accommodation", "subcategory": "Extra Nights",
                    "item_name": f"Extension ({extra_days} extra day(s))", "location": target_dest,
                    "amount": round(daily_accom * extra_days, 2), "price_source": "user_entered",
                })
            if daily_food > 0:
                sim_planned.append({
                    "id": -4, "budget_id": budget_id, "user_id": user_id,
                    "category_group": "food", "subcategory": "Other daily expenses",
                    "item_name": f"Food for {extra_days} extra day(s)", "location": target_dest,
                    "amount": round(daily_food * extra_days, 2), "price_source": "user_entered",
                })
            for d in range(old_days + 1, new_days + 1):
                sim_activities.append({
                    "id": -100 - d, "day_number": d, "start_time": "09:00", "end_time": "17:00",
                    "activity_type": "other", "title": f"Open Day {d} (Added by simulation)",
                    "location_name": target_dest, "estimated_cost": 0.0, "price_source": "user_entered",
                })

        cancelled_ids = {int(x) for x in (payload.get("cancelled_activity_ids") or [])}
        cancelled_items = []
        if cancelled_ids:
            kept = []
            for act in sim_activities:
                if int(act["id"]) in cancelled_ids:
                    cancelled_items.append(act)
                    cost = float(act.get("estimated_cost", 0.0) or 0.0)
                    if cost > 0:
                        matched = next((p for p in sim_planned if p["category_group"] == "activity" and p["amount"] >= cost), None)
                        if matched is not None:
                            matched["amount"] = round(matched["amount"] - cost, 2)
                else:
                    kept.append(act)
            sim_activities = kept
            if cancelled_items:
                saved_amt = sum(float(a.get("estimated_cost", 0.0) or 0.0) for a in cancelled_items)
                applied_changes.append(f"Cancelled {len(cancelled_items)} activity(ies) (saved {saved_amt:,.2f} {currency})")

        sim_summary = compute_budget_summary(sim_budget, sim_planned, base_actual)
        sim_bd = {
            "outbound_transport": round(sim_summary["total_transportation_cost"] / 2.0, 2),
            "return_transport": round(sim_summary["total_transportation_cost"] / 2.0, 2),
            "accommodation": round(sim_summary["total_accommodation_cost"], 2),
            "food": round(sim_summary["total_food_cost"], 2),
            "local_transport": 0.0,
            "sightseeing_activities": round(sim_summary["total_activity_cost"], 2),
            "additional_expenses": round(sim_summary["total_additional_cost"], 2),
            "emergency_reserve": 0.0,
            "original_budget": new_available_budget,
            "total_estimated_cost": round(sim_summary["total_estimated_trip_cost"], 2),
            "remaining_balance": round(new_available_budget - sim_summary["total_estimated_trip_cost"], 2),
            "cost_per_traveller": sim_summary["cost_per_person"],
            "daily_spending_estimate": sim_summary["cost_per_day"],
            "verified_live_total": 0.0,
            "estimated_benchmark_total": round(sim_summary["total_estimated_trip_cost"], 2),
        }
        comparison = _build_comparison_table(
            base_summary=base_summary,
            base_plan=base_plan,
            base_days=old_days,
            base_trav=old_trav,
            base_act_count=len(itinerary["activities"]),
            base_avail=float(budget["available_budget"]),
            sim_bd=sim_bd,
            sim_tr=base_plan["transport"]["selected"],
            sim_hotel=base_plan["accommodation"]["selected"],
            sim_days=new_days,
            sim_trav=new_trav,
            sim_act_count=len(sim_activities),
            sim_avail=new_available_budget,
            currency=currency,
            opt_alt=None,
        )
        return {
            "trip_id": trip_id,
            "trip_title": trip["title"],
            "currency": currency,
            "applied_changes": applied_changes,
            "baseline": {
                "available_budget": budget["available_budget"],
                "total_planned_expenses": base_summary["total_estimated_trip_cost"],
                "total_actual_expenses": base_summary["total_actual_expenses"],
                "remaining_budget": base_summary["remaining_budget"],
                "planned_remaining_budget": base_summary["planned_remaining_budget"],
                "num_days": old_days,
                "num_travellers": old_trav,
                "activity_count": len(itinerary["activities"]),
                "destination": trip["destination_name"],
            },
            "simulated": {
                "available_budget": new_available_budget,
                "total_planned_expenses": sim_summary["total_estimated_trip_cost"],
                "total_actual_expenses": sim_summary["total_actual_expenses"],
                "remaining_budget": sim_summary["remaining_budget"],
                "planned_remaining_budget": sim_summary["planned_remaining_budget"],
                "num_days": new_days,
                "num_travellers": new_trav,
                "activity_count": len(sim_activities),
                "destination": target_dest,
            },
            "deltas": {
                "planned_expenses_diff": round(sim_summary["total_estimated_trip_cost"] - base_summary["total_estimated_trip_cost"], 2),
                "available_budget_diff": round(new_available_budget - budget["available_budget"], 2),
                "remaining_budget_diff": round(sim_summary["remaining_budget"] - base_summary["remaining_budget"], 2),
                "planned_remaining_diff": round(sim_summary["planned_remaining_budget"] - base_summary["planned_remaining_budget"], 2),
            },
            "changed_itinerary": sim_activities,
            "cancelled_activities": cancelled_items,
            "travel_estimate": travel_estimate,
            "route_status": route_status,
            "comparison": comparison,
            "optimized_alternative": None,
            "safety_recalculation": base_plan["safety_summary"],
            "simulated_state": {
                "trip_updates": {**trip, "destination_name": target_dest, "destination_lat": new_dest_lat, "destination_lon": new_dest_lon, "num_days": new_days, "return_date": ret_dt.isoformat(), "available_budget": new_available_budget},
                "preferences": base_prefs,
                "plan_payload": base_plan,
                "planned_rows_builder_args": {
                    "dep_date": dep_dt.isoformat(),
                    "ret_date": ret_dt.isoformat(),
                    "selected_transport": base_plan["transport"]["selected"],
                    "selected_hotel": base_plan["accommodation"]["selected"],
                    "breakdown": sim_bd,
                    "destination_name": target_dest,
                },
                "activities": sim_activities,
            },
        }

    # ── Deep Dependent Replanning Mode ────────────────────────────────────────
    need_fresh = _needs_discovery_refresh(payload, has_auto_plan)
    if dest_changed or not base_plan.get("attractions") or (need_fresh and not has_auto_plan):
        tr_disc = discover_transport_options(
            trip["origin_name"],
            target_dest,
            trip.get("origin_lat"),
            trip.get("origin_lon"),
            new_dest_lat,
            new_dest_lon,
            dep_dt.isoformat(),
            num_travellers=new_trav,
            num_days=new_days,
            currency=currency,
            transport_preference=base_prefs.get("transport_preference", "Balanced (Cost & Time)"),
            safety_priority=float(base_prefs.get("safety_priority", 4.0)),
        )
        venues = discover_destination_venues(
            target_dest,
            new_dest_lat,
            new_dest_lon,
            num_travellers=new_trav,
            num_days=new_days,
            currency=currency,
            accommodation_tier=str(payload.get("new_accommodation_type") or base_prefs.get("accommodation_tier", "Mid-Range Safe Stay")),
            food_preference=base_prefs.get("food_preference", "Balanced Local Cuisine"),
            interests=base_prefs.get("interests"),
        )
        transport_options = tr_disc["options"]
        hotels = venues["hotels"]
        restaurants = venues["restaurants"]
        attractions = venues["attractions"]
    else:
        transport_options = deepcopy((base_plan.get("transport") or {}).get("options") or [])
        hotels = deepcopy((base_plan.get("accommodation") or {}).get("options") or [])
        restaurants = deepcopy((base_plan.get("dining") or {}).get("restaurants") or [])
        attractions = deepcopy(base_plan.get("attractions") or [])
        # Rescale option totals if days or travellers changed cleanly
        nights_new = max(1, new_days - 1)
        rooms_new = max(1, math.ceil(new_trav / 2))
        for opt in transport_options:
            if opt.get("fare_per_person") is not None and opt.get("mode") not in ("Cab", "Rental Vehicle"):
                opt["estimated_fare"] = round(float(opt["fare_per_person"]) * new_trav, 2)
        for h in hotels:
            h["nights"] = nights_new
            h["num_rooms"] = rooms_new
            h["total_cost"] = round(float(h.get("cost_per_night", 0.0)) * nights_new * rooms_new, 2)

    # Select / modify transport option
    cur_tr = deepcopy((base_plan.get("transport") or {}).get("selected"))
    if dest_changed and transport_options:
        cur_tr = deepcopy(transport_options[0])

    disruption = str(payload.get("transport_disrupted", "")).strip()
    if disruption in ("flight_cancelled", "train_cancelled") and transport_options:
        blocked = "Flight" if disruption == "flight_cancelled" else "Train"
        applied_changes.append(f"Simulated {blocked} disruption/cancellation — switched to next best available mode")
        alts = [o for o in transport_options if o["mode"] != blocked]
        if alts:
            cur_tr = deepcopy(alts[0])

    sel_tr_id = str(payload.get("selected_transport_id", "")).strip()
    new_tr_mode = str(payload.get("new_transport_mode", "")).strip()
    if sel_tr_id and transport_options:
        found_tr = next((o for o in transport_options if str(o["id"]) == sel_tr_id), None)
        if found_tr:
            cur_tr = deepcopy(found_tr)
            applied_changes.append(f"Switched transport to {cur_tr['mode']} ({cur_tr['provider']})")
    elif new_tr_mode and transport_options:
        found_tr = next(
            (o for o in transport_options if new_tr_mode.lower() in o["mode"].lower() or new_tr_mode.lower() == o.get("subcategory", "").lower()),
            None,
        )
        if found_tr:
            cur_tr = deepcopy(found_tr)
            applied_changes.append(f"Switched transport to {cur_tr['mode']}")
        elif cur_tr:
            cur_tr["mode"] = new_tr_mode
            cur_tr["subcategory"] = new_tr_mode
            applied_changes.append(f"Updated transport mode to {new_tr_mode}")

    if trav_delta != 0 and cur_tr and cur_tr.get("fare_per_person") is not None and not sel_tr_id and not new_tr_mode and not dest_changed:
        if cur_tr.get("mode") not in ("Cab", "Rental Vehicle"):
            cur_tr["estimated_fare"] = round(float(cur_tr["fare_per_person"]) * new_trav, 2)

    tr_pct = float(payload.get("transport_pct_change", 0.0) or 0.0)
    tr_delta = float(payload.get("transport_cost_delta", 0.0) or 0.0)
    if (tr_pct != 0.0 or tr_delta != 0.0) and cur_tr:
        cur_tr["estimated_fare"] = round(max(0.0, float(cur_tr["estimated_fare"]) * (1.0 + tr_pct / 100.0) + tr_delta / 2.0), 2)
        applied_changes.append(f"Transport fare adjusted ({tr_pct:+.1f}%, {tr_delta:+,.2f} {currency} round-trip)")

    cab_hike_pct = float(payload.get("cab_fare_increase_pct", 0.0) or 0.0)
    if cab_hike_pct != 0.0:
        applied_changes.append(f"Local & cab fares increased by {cab_hike_pct:+.1f}%")
        if cur_tr and cur_tr.get("mode") == "Cab":
            cur_tr["estimated_fare"] = round(float(cur_tr["estimated_fare"]) * (1.0 + cab_hike_pct / 100.0), 2)

    # Select / modify accommodation option
    cur_hotel = deepcopy((base_plan.get("accommodation") or {}).get("selected"))
    if dest_changed and hotels:
        cur_hotel = deepcopy(hotels[0])

    if bool(payload.get("hotel_unavailable")) and hotels:
        cur_id = (cur_hotel or {}).get("id")
        alts = [h for h in hotels if h.get("id") != cur_id]
        if alts:
            cur_hotel = deepcopy(alts[0])
            applied_changes.append(f"Primary hotel unavailable — switched to '{cur_hotel['name']}'")
        else:
            applied_changes.append("Primary hotel marked unavailable (using alternate stay benchmark)")

    sel_hotel_id = str(payload.get("selected_hotel_id", "")).strip()
    if sel_hotel_id and hotels:
        found_h = next((h for h in hotels if str(h.get("id")) == sel_hotel_id), None)
        if found_h:
            cur_hotel = deepcopy(found_h)
            applied_changes.append(f"Switched accommodation to '{cur_hotel['name']}'")

    new_accom_tier = str(payload.get("new_accommodation_type", "")).strip()
    if new_accom_tier and cur_hotel:
        tier_mult = {"Hostel / Women-Friendly Stay": 0.62, "Budget Friendly": 0.72, "Mid-Range Safe Stay": 1.0, "Comfort / Boutique": 1.55}.get(new_accom_tier, 1.0)
        cur_hotel["accommodation_type"] = new_accom_tier
        cur_hotel["cost_per_night"] = round(float(cur_hotel.get("cost_per_night", 0.0)) * tier_mult, 2)
        cur_hotel["total_cost"] = round(cur_hotel["cost_per_night"] * max(1, new_days - 1) * max(1, math.ceil(new_trav / 2)), 2)
        applied_changes.append(f"Changed accommodation category to {new_accom_tier}")

    if cur_hotel:
        nights_new = max(1, new_days - 1)
        rooms_new = max(1, math.ceil(new_trav / 2))
        cur_hotel["nights"] = nights_new
        cur_hotel["num_rooms"] = rooms_new
        cur_hotel["total_cost"] = round(float(cur_hotel.get("cost_per_night", 0.0)) * nights_new * rooms_new, 2)

    accom_pct = float(payload.get("accommodation_pct_change", 0.0) or 0.0)
    accom_delta = float(payload.get("accommodation_cost_delta", 0.0) or 0.0)
    if (accom_pct != 0.0 or accom_delta != 0.0) and cur_hotel:
        cur_hotel["total_cost"] = round(max(0.0, float(cur_hotel["total_cost"]) * (1.0 + accom_pct / 100.0) + accom_delta), 2)
        cur_hotel["cost_per_night"] = round(cur_hotel["total_cost"] / max(1, cur_hotel["nights"] * cur_hotel["num_rooms"]), 2)
        applied_changes.append(f"Accommodation cost adjusted ({accom_pct:+.1f}%, {accom_delta:+,.2f} {currency})")

    # Food, attractions, weather & safety updates
    food_mult = 1.0
    if bool(payload.get("economical_meals")):
        food_mult *= 0.72
        applied_changes.append("Switched to economical local dining options")
    food_pct = float(payload.get("food_budget_pct_change", 0.0) or 0.0)
    if food_pct != 0.0:
        food_mult *= max(0.25, 1.0 + food_pct / 100.0)
        applied_changes.append(f"Daily food budget adjusted by {food_pct:+.1f}%")

    cancelled_ids = {int(x) for x in (payload.get("cancelled_activity_ids") or [])}
    cancelled_titles = {a["title"].lower() for a in itinerary["activities"] if int(a["id"]) in cancelled_ids}
    if cancelled_titles:
        applied_changes.append(f"Removed {len(cancelled_titles)} cancelled itinerary activity(ies)")

    filtered_attractions = [
        a for a in attractions if a["name"].lower() not in " ".join(cancelled_titles)
    ]

    if bool(payload.get("replace_expensive_activity")) and filtered_attractions:
        paid = [a for a in filtered_attractions if float(a.get("estimated_ticket_per_person", 0.0)) > 0]
        if paid:
            priciest = max(paid, key=lambda x: float(x.get("estimated_ticket_per_person", 0.0)))
            filtered_attractions = [a for a in filtered_attractions if a["id"] != priciest["id"]]
            applied_changes.append(f"Replaced higher-cost attraction '{priciest['name']}' with free/budget-friendly stop")

    pinned_extras: list[dict[str, Any]] = []
    for raw_name in (payload.get("add_attraction_names") or []):
        clean_nm = str(raw_name).strip()
        if not clean_nm:
            continue
        g = geocode_place(f"{clean_nm}, {target_dest}")
        alat = g["lat"] if g.get("found") else new_dest_lat
        alon = g["lon"] if g.get("found") else new_dest_lon
        dist_c = (
            round(haversine_km(float(new_dest_lat), float(new_dest_lon), float(alat), float(alon)), 2)
            if None not in (new_dest_lat, new_dest_lon, alat, alon)
            else 2.0
        )
        pinned_extras.append({
            "id": f"custom_add_{clean_nm.lower().replace(' ', '_')}",
            "name": clean_nm,
            "category": "Added Attraction",
            "lat": alat,
            "lon": alon,
            "distance_km": dist_c,
            "opening_hours": "09:30–17:30 (verify)",
            "is_free": False,
            "indoor": False,
            "estimated_ticket_per_person": convert_from_inr(250.0, currency),
            "pricing_type": "estimated_benchmark",
            "interest_match": 10,
            "source": "OpenStreetMap Nominatim" if g.get("found") else "User added stop",
            "verified_venue": bool(g.get("found")),
        })
        applied_changes.append(f"Added attraction '{clean_nm}' (~{dist_c} km from center) & recalculated daily schedule")

    weather = (
        fetch_weather_forecast(new_dest_lat, new_dest_lon, dep_dt.isoformat(), new_days)
        if (dest_changed or shift_days != 0 or extra_days != 0)
        else (base_plan.get("weather") or {"available": False, "days": {}})
    )
    if bool(payload.get("weather_disruption")):
        applied_changes.append("Simulated weather disruption — shifted schedule toward indoor cultural & museum stops")
        d_map = deepcopy(weather.get("days") or {})
        for d_idx in range(new_days):
            d_str = (dep_dt + timedelta(days=d_idx)).isoformat()
            d_map[d_str] = {
                **(d_map.get(d_str) or {}),
                "rain_alert": True,
                "adverse_weather": True,
                "affected_window": "Daytime outdoor hours",
                "suggested_window": "Prefer covered / indoor itinerary stops",
                "reason": "Simulated adverse weather disruption",
                "indoor_recommendation": "Prioritize indoor museums, galleries, covered markets, or cafes during the affected window.",
                "summary": "Simulated heavy rain / indoor priority",
            }
        weather = {"available": True, "data_status": "live", "is_cached": False, "days": d_map, "source": "Simulated Weather Disruption"}

    safety_recalc = (
        fetch_destination_safety_summary(new_dest_lat, new_dest_lon, trip.get("origin_lat"), trip.get("origin_lon"))
        if (dest_changed or route_unavailable or bool(payload.get("hotel_unavailable")))
        else (base_plan.get("safety_summary") or {})
    )

    emergency_extra = round(max(0.0, float(payload.get("emergency_expense", 0.0) or 0.0)), 2)
    if emergency_extra > 0:
        applied_changes.append(f"Added unexpected/emergency expense of {emergency_extra:,.2f} {currency}")
    special_meal = round(max(0.0, float(payload.get("extra_special_meal_cost", 0.0) or 0.0)), 2)
    if special_meal > 0:
        applied_changes.append(f"Added special activity/dining cost of {special_meal:,.2f} {currency}")

    # Recalculate full dependent day-wise schedule & budget
    sched = build_day_wise_schedule(
        origin_name=trip["origin_name"],
        destination_name=target_dest,
        departure_date=dep_dt.isoformat(),
        num_days=new_days,
        num_travellers=new_trav,
        currency=currency,
        selected_transport=cur_tr,
        selected_hotel=cur_hotel,
        restaurants=restaurants,
        attractions=filtered_attractions,
        weather=weather,
        safety_summary=safety_recalc,
        food_budget_multiplier=food_mult,
        prefer_free_attractions=bool(payload.get("replace_expensive_activity")),
        pinned_extra_attractions=pinned_extras,
    )
    if cab_hike_pct != 0.0:
        sched["local_transport_total"] = round(sched["local_transport_total"] * (1.0 + cab_hike_pct / 100.0), 2)

    sim_bd = compute_plan_budget_breakdown(
        available_budget=new_available_budget,
        num_travellers=new_trav,
        num_days=new_days,
        currency=currency,
        selected_transport=cur_tr,
        selected_hotel=cur_hotel,
        schedule_result=sched,
        additional_extra=emergency_extra + special_meal,
    )

    # Optional budget optimization run (to compare Original vs Modified vs Optimised Alternative)
    opt_alt = None
    if bool(payload.get("optimize_within_budget")) or (sim_bd["total_estimated_cost"] > new_available_budget and new_available_budget > 0 and bool(payload.get("include_optimization_preview", True))):
        opt_res = optimize_plan_within_budget(
            available_budget=new_available_budget,
            origin_name=trip["origin_name"],
            destination_name=target_dest,
            departure_date=dep_dt.isoformat(),
            num_days=new_days,
            num_travellers=new_trav,
            currency=currency,
            transport_options=transport_options,
            selected_transport=cur_tr,
            hotels=hotels,
            selected_hotel=cur_hotel,
            restaurants=restaurants,
            attractions=filtered_attractions,
            weather=weather,
            safety_summary=safety_recalc,
            safety_priority=float(base_prefs.get("safety_priority", 4.0)),
            additional_extra=emergency_extra + special_meal,
            pinned_extra_attractions=pinned_extras,
        )
        if opt_res.get("optimization_log"):
            opt_alt = {
                "selected_transport": opt_res["selected_transport"],
                "selected_hotel": opt_res["selected_hotel"],
                "budget_breakdown": opt_res["budget_breakdown"],
                "activities": opt_res["schedule"]["activities"],
                "optimization_log": opt_res["optimization_log"],
            }

    sim_total_planned = sim_bd["total_estimated_cost"]
    base_actual_tot = base_summary["total_actual_expenses"]
    sim_rem_actual = round(new_available_budget - base_actual_tot, 2)
    sim_planned_rem = round(new_available_budget - sim_total_planned, 2)

    sim_plan_payload = {
        "generated_at": _now_iso(),
        "transport": {
            "selected": cur_tr,
            "options": transport_options,
            "road_distance_km": (base_plan.get("transport") or {}).get("road_distance_km"),
            "direct_distance_km": (base_plan.get("transport") or {}).get("direct_distance_km"),
            "road_source": (base_plan.get("transport") or {}).get("road_source", ""),
        },
        "accommodation": {"selected": cur_hotel, "options": hotels},
        "dining": {"restaurants": restaurants, "food_preference": base_prefs.get("food_preference", "Balanced Local Cuisine")},
        "attractions": filtered_attractions + pinned_extras,
        "weather": weather,
        "weather_adjustments": sched.get("weather_adjustments", []),
        "safety_summary": safety_recalc,
        "budget_breakdown": sim_bd,
        "optimization_log": opt_alt["optimization_log"] if opt_alt else [],
    }

    comparison = _build_comparison_table(
        base_summary=base_summary,
        base_plan=base_plan,
        base_days=old_days,
        base_trav=old_trav,
        base_act_count=len(itinerary["activities"]),
        base_avail=float(budget["available_budget"]),
        sim_bd=sim_bd,
        sim_tr=cur_tr,
        sim_hotel=cur_hotel,
        sim_days=new_days,
        sim_trav=new_trav,
        sim_act_count=len(sched["activities"]),
        sim_avail=new_available_budget,
        currency=currency,
        opt_alt=opt_alt,
    )

    return {
        "trip_id": trip_id,
        "trip_title": trip["title"],
        "currency": currency,
        "applied_changes": applied_changes,
        "baseline": {
            "available_budget": budget["available_budget"],
            "total_planned_expenses": base_summary["total_estimated_trip_cost"],
            "total_actual_expenses": base_actual_tot,
            "remaining_budget": base_summary["remaining_budget"],
            "planned_remaining_budget": base_summary["planned_remaining_budget"],
            "num_days": old_days,
            "num_travellers": old_trav,
            "activity_count": len(itinerary["activities"]),
            "destination": trip["destination_name"],
        },
        "simulated": {
            "available_budget": new_available_budget,
            "total_planned_expenses": sim_total_planned,
            "total_actual_expenses": base_actual_tot,
            "remaining_budget": sim_rem_actual,
            "planned_remaining_budget": sim_planned_rem,
            "num_days": new_days,
            "num_travellers": new_trav,
            "activity_count": len(sched["activities"]),
            "destination": target_dest,
        },
        "deltas": {
            "planned_expenses_diff": round(sim_total_planned - base_summary["total_estimated_trip_cost"], 2),
            "available_budget_diff": round(new_available_budget - budget["available_budget"], 2),
            "remaining_budget_diff": round(sim_rem_actual - base_summary["remaining_budget"], 2),
            "planned_remaining_diff": round(sim_planned_rem - base_summary["planned_remaining_budget"], 2),
        },
        "changed_itinerary": sched["activities"],
        "cancelled_activities": [a for a in itinerary["activities"] if int(a["id"]) in cancelled_ids],
        "travel_estimate": travel_estimate,
        "route_status": route_status,
        "comparison": comparison,
        "optimized_alternative": opt_alt,
        "safety_recalculation": safety_recalc,
        "budget_breakdown": sim_bd,
        "simulated_state": {
            "trip_updates": {
                **trip,
                "destination_name": target_dest,
                "destination_lat": new_dest_lat,
                "destination_lon": new_dest_lon,
                "departure_date": dep_dt.isoformat(),
                "return_date": ret_dt.isoformat(),
                "num_days": new_days,
                "num_travellers": new_trav,
                "available_budget": new_available_budget,
            },
            "preferences": base_prefs,
            "plan_payload": sim_plan_payload,
            "planned_rows_builder_args": {
                "dep_date": dep_dt.isoformat(),
                "ret_date": ret_dt.isoformat(),
                "selected_transport": cur_tr,
                "selected_hotel": cur_hotel,
                "breakdown": sim_bd,
                "destination_name": target_dest,
            },
            "activities": sched["activities"],
        },
    }


def _build_comparison_table(
    *,
    base_summary: dict[str, Any],
    base_plan: dict[str, Any],
    base_days: int,
    base_trav: int,
    base_act_count: int,
    base_avail: float,
    sim_bd: dict[str, Any],
    sim_tr: dict[str, Any] | None,
    sim_hotel: dict[str, Any] | None,
    sim_days: int,
    sim_trav: int,
    sim_act_count: int,
    sim_avail: float,
    currency: str,
    opt_alt: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    base_tr = (base_plan.get("transport") or {}).get("selected") or {}
    base_h = (base_plan.get("accommodation") or {}).get("selected") or {}
    opt_bd = (opt_alt or {}).get("budget_breakdown") or {}
    opt_tr = (opt_alt or {}).get("selected_transport") or {}
    opt_h = (opt_alt or {}).get("selected_hotel") or {}

    rows = [
        {
            "Metric": "Total Estimated Cost",
            "Original": f"{base_summary['total_estimated_trip_cost']:,.2f} {currency}",
            "Modified": f"{sim_bd['total_estimated_cost']:,.2f} {currency}",
            "Optimised Alternative": f"{opt_bd['total_estimated_cost']:,.2f} {currency}" if opt_alt else "—",
        },
        {
            "Metric": "Transport",
            "Original": f"{base_tr.get('mode', 'Saved')} ({base_summary['total_transportation_cost']:,.2f})",
            "Modified": f"{(sim_tr or {}).get('mode', 'Saved')} ({sim_bd['outbound_transport'] + sim_bd['return_transport']:,.2f})",
            "Optimised Alternative": f"{opt_tr.get('mode', '—')} ({opt_bd.get('outbound_transport', 0) + opt_bd.get('return_transport', 0):,.2f})" if opt_alt else "—",
        },
        {
            "Metric": "Accommodation",
            "Original": f"{base_h.get('name', 'Saved Stay')[:28]} ({base_summary['total_accommodation_cost']:,.2f})",
            "Modified": f"{((sim_hotel or {}).get('name', 'Saved Stay'))[:28]} ({sim_bd['accommodation']:,.2f})",
            "Optimised Alternative": f"{opt_h.get('name', '—')[:28]} ({opt_bd.get('accommodation', 0):,.2f})" if opt_alt else "—",
        },
        {
            "Metric": "Duration / Travellers",
            "Original": f"{base_days} day(s) / {base_trav} pax",
            "Modified": f"{sim_days} day(s) / {sim_trav} pax",
            "Optimised Alternative": f"{sim_days} day(s) / {sim_trav} pax" if opt_alt else "—",
        },
        {
            "Metric": "Food Budget",
            "Original": f"{base_summary['total_food_cost']:,.2f} {currency}",
            "Modified": f"{sim_bd['food']:,.2f} {currency}",
            "Optimised Alternative": f"{opt_bd.get('food', 0):,.2f} {currency}" if opt_alt else "—",
        },
        {
            "Metric": "Activities Scheduled",
            "Original": f"{base_act_count} items ({base_summary['total_activity_cost']:,.2f})",
            "Modified": f"{sim_act_count} items ({sim_bd['sightseeing_activities']:,.2f})",
            "Optimised Alternative": f"{len(opt_alt['activities'])} items ({opt_bd.get('sightseeing_activities', 0):,.2f})" if opt_alt else "—",
        },
        {
            "Metric": "Remaining Planned Balance",
            "Original": f"{base_avail - base_summary['total_estimated_trip_cost']:,.2f} {currency}",
            "Modified": f"{sim_avail - sim_bd['total_estimated_cost']:,.2f} {currency}",
            "Optimised Alternative": f"{sim_avail - opt_bd.get('total_estimated_cost', 0):,.2f} {currency}" if opt_alt else "—",
        },
    ]
    return rows


def save_scenario(
    user_id: int,
    trip_id: int,
    name: str,
    inputs: dict[str, Any],
    result: dict[str, Any] | None = None,
    status: str = "saved",
) -> dict[str, Any]:
    clean_name = (name or "").strip() or f"Scenario {datetime.now().strftime('%H:%M:%S')}"
    if result is None:
        result = run_what_if_simulation(user_id, {"trip_id": trip_id, **inputs})
    now = _now_iso()
    with db_session() as conn:
        tp = conn.execute("SELECT version_number FROM trip_plans WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
        base_v = int(tp["version_number"]) if tp else 0
        cur = conn.execute(
            """
            INSERT INTO trip_scenarios (trip_id, user_id, name, base_version, status, inputs_json, result_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (trip_id, user_id, clean_name, base_v, status, json.dumps(inputs), json.dumps(result), now, now),
        )
        sid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM trip_scenarios WHERE id = ?", (sid,)).fetchone()
    return _row_to_scenario(row)


def _row_to_scenario(r) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "trip_id": int(r["trip_id"]),
        "user_id": int(r["user_id"]),
        "name": r["name"],
        "base_version": int(r["base_version"]),
        "status": r["status"],
        "inputs": json.loads(r["inputs_json"]),
        "result": json.loads(r["result_json"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
        "applied_at": r["applied_at"] or "",
    }


def list_trip_scenarios(user_id: int, trip_id: int) -> list[dict[str, Any]]:
    get_trip_detail(user_id, trip_id)  # ownership check
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM trip_scenarios WHERE trip_id = ? AND user_id = ? ORDER BY id DESC",
            (trip_id, user_id),
        ).fetchall()
    return [_row_to_scenario(r) for r in rows]


def delete_trip_scenario(user_id: int, scenario_id: int) -> None:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM trip_scenarios WHERE id = ? AND user_id = ?", (scenario_id, user_id))
        if cur.rowcount == 0:
            raise SimulatorError("Scenario not found.", 404)


def apply_scenario_to_trip(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """
    Explicitly apply a simulated or optimised scenario to the saved trip inside one atomic transaction.
    Preserves a rollback version snapshot and leaves actual_expenses completely intact.
    """
    try:
        trip_id = int(payload["trip_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SimulatorError("trip_id is required.", 400) from exc

    scenario_id = payload.get("scenario_id")
    use_optimized = bool(payload.get("use_optimized", False))

    if scenario_id is not None and not payload.get("simulated_result"):
        with db_session() as conn:
            sc_row = conn.execute(
                "SELECT * FROM trip_scenarios WHERE id = ? AND trip_id = ? AND user_id = ?",
                (int(scenario_id), trip_id, user_id),
            ).fetchone()
            if sc_row is None:
                raise SimulatorError("Scenario not found.", 404)
            sim_res = json.loads(sc_row["result_json"])
    elif payload.get("simulated_result"):
        sim_res = payload["simulated_result"]
    else:
        sim_res = run_what_if_simulation(user_id, payload)

    state = sim_res.get("simulated_state")
    if not state:
        raise SimulatorError("Simulated state missing; rerun calculation first.", 400)

    if use_optimized and sim_res.get("optimized_alternative"):
        opt = sim_res["optimized_alternative"]
        state = deepcopy(state)
        state["plan_payload"]["transport"]["selected"] = opt["selected_transport"]
        state["plan_payload"]["accommodation"]["selected"] = opt["selected_hotel"]
        state["plan_payload"]["budget_breakdown"] = opt["budget_breakdown"]
        state["plan_payload"]["optimization_log"] = opt["optimization_log"]
        state["planned_rows_builder_args"]["selected_transport"] = opt["selected_transport"]
        state["planned_rows_builder_args"]["selected_hotel"] = opt["selected_hotel"]
        state["planned_rows_builder_args"]["breakdown"] = opt["budget_breakdown"]
        state["activities"] = opt["activities"]

    now = _now_iso()
    label = str(payload.get("label") or ("Applied Optimised Scenario" if use_optimized else "Applied What-If Scenario"))
    with db_session() as conn:
        new_ver = apply_plan_to_trip_tx(
            conn,
            user_id=user_id,
            trip_id=trip_id,
            trip_updates=state["trip_updates"],
            preferences=state["preferences"],
            plan_payload=state["plan_payload"],
            planned_rows_builder_args=state["planned_rows_builder_args"],
            activities=state["activities"],
            version_label=label,
            source_scenario_id=int(scenario_id) if scenario_id else None,
        )
        if scenario_id is not None:
            conn.execute(
                "UPDATE trip_scenarios SET status = 'applied', applied_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (now, now, int(scenario_id), user_id),
            )

    bundle = get_trip_plan_bundle(user_id, trip_id)
    bundle["applied_version"] = new_ver
    return bundle


def list_trip_versions(user_id: int, trip_id: int) -> list[dict[str, Any]]:
    get_trip_detail(user_id, trip_id)  # ownership check
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, trip_id, user_id, version_number, label, source_scenario_id, created_at "
            "FROM trip_versions WHERE trip_id = ? AND user_id = ? ORDER BY version_number DESC, id DESC",
            (trip_id, user_id),
        ).fetchall()
    return [dict(r) for r in rows]


def restore_trip_version(user_id: int, trip_id: int, version_id: int) -> dict[str, Any]:
    """Restore an earlier saved version snapshot transactionally without touching actual_expenses."""
    with db_session() as conn:
        v_row = conn.execute(
            "SELECT * FROM trip_versions WHERE id = ? AND trip_id = ? AND user_id = ?",
            (version_id, trip_id, user_id),
        ).fetchone()
        if v_row is None:
            raise SimulatorError("Trip version snapshot not found.", 404)
        snap = json.loads(v_row["snapshot_json"])

        # Save a safety checkpoint before restoring
        save_trip_version_snapshot(conn, user_id, trip_id, f"Before restore to v{v_row['version_number']}")

        now = _now_iso()
        tr = snap["trip"]
        conn.execute(
            """
            UPDATE trips
            SET title = ?, origin_name = ?, origin_lat = ?, origin_lon = ?,
                destination_name = ?, destination_lat = ?, destination_lon = ?,
                departure_date = ?, return_date = ?, num_travellers = ?, num_days = ?,
                available_budget = ?, preferred_currency = ?, travel_preferences = ?,
                notes = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                tr["title"], tr["origin_name"], tr.get("origin_lat"), tr.get("origin_lon"),
                tr["destination_name"], tr.get("destination_lat"), tr.get("destination_lon"),
                tr["departure_date"], tr["return_date"], int(tr["num_travellers"]), int(tr["num_days"]),
                float(tr["available_budget"]), tr["preferred_currency"], tr.get("travel_preferences", ""),
                tr.get("notes", ""), now, trip_id, user_id,
            ),
        )

        if snap.get("budget"):
            b = snap["budget"]
            conn.execute(
                """
                UPDATE trip_budgets
                SET origin_name = ?, destination_name = ?, departure_date = ?, return_date = ?,
                    num_travellers = ?, num_days = ?, available_budget = ?, preferred_currency = ?,
                    travel_preferences = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    b["origin_name"], b["destination_name"], b["departure_date"], b["return_date"],
                    int(b["num_travellers"]), int(b["num_days"]), float(b["available_budget"]),
                    b["preferred_currency"], b.get("travel_preferences", ""), now, int(b["id"]), user_id,
                ),
            )
            conn.execute("DELETE FROM planned_expenses WHERE budget_id = ? AND user_id = ?", (int(b["id"]), user_id))
            for p in snap.get("planned_expenses") or []:
                conn.execute(
                    """
                    INSERT INTO planned_expenses (
                        budget_id, user_id, category_group, subcategory, item_name, location, amount,
                        price_source, planned_date, check_in_date, check_out_date, num_rooms, nights,
                        cost_per_night, accommodation_type, notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(b["id"]), user_id, p["category_group"], p["subcategory"], p["item_name"],
                        p.get("location", ""), float(p["amount"]), p.get("price_source", "user_entered"),
                        p.get("planned_date", ""), p.get("check_in_date", ""), p.get("check_out_date", ""),
                        int(p.get("num_rooms", 1)), int(p.get("nights", 1)), float(p.get("cost_per_night", 0.0)),
                        p.get("accommodation_type", ""), p.get("notes", ""), p.get("created_at", now),
                    ),
                )

        if snap.get("itinerary"):
            it_id = int(snap["itinerary"]["id"])
            conn.execute("DELETE FROM itinerary_activities WHERE itinerary_id = ? AND user_id = ?", (it_id, user_id))
            for a in snap.get("itinerary_activities") or []:
                conn.execute(
                    """
                    INSERT INTO itinerary_activities (
                        itinerary_id, user_id, day_number, activity_date, start_time, end_time, sort_order,
                        activity_type, title, location_name, lat, lon, transport_mode, accommodation_name,
                        estimated_cost, price_source, notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        it_id, user_id, int(a["day_number"]), a.get("activity_date", ""), a.get("start_time", "09:00"),
                        a.get("end_time", "10:00"), int(a.get("sort_order", 0)), a.get("activity_type", "attraction"),
                        a["title"], a.get("location_name", ""), a.get("lat"), a.get("lon"),
                        a.get("transport_mode", ""), a.get("accommodation_name", ""), float(a.get("estimated_cost", 0.0)),
                        a.get("price_source", "user_entered"), a.get("notes", ""), a.get("created_at", now),
                    ),
                )

        if snap.get("trip_plan") is not None:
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
                (
                    trip_id, user_id, json.dumps(snap.get("preferences") or {}),
                    json.dumps(snap["trip_plan"]), int(snap.get("version_number", 1)), now, now,
                ),
            )
        else:
            conn.execute("DELETE FROM trip_plans WHERE trip_id = ? AND user_id = ?", (trip_id, user_id))

        create_notification(
            user_id=user_id,
            notif_type="itinerary_update",
            title=f"Restored version v{v_row['version_number']}: {tr['title']}",
            message=f"Restored trip, budget, and itinerary snapshot '{v_row['label']}'.",
            severity="info",
            related_entity_type="trip",
            related_entity_id=trip_id,
            conn=conn,
        )

    return get_trip_plan_bundle(user_id, trip_id)
