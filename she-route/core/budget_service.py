"""Trip cost, budget planning, actual expense tracking, and analytics service."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from core.constants import CATEGORY_GROUPS, CURRENCIES, PAYMENT_METHODS, currency_symbol
from core.database import db_session
from core.notification_service import create_notification


class BudgetError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row_to_budget(r) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "trip_id": int(r["trip_id"]) if r["trip_id"] is not None else None,
        "user_id": int(r["user_id"]),
        "name": r["name"],
        "origin_name": r["origin_name"],
        "destination_name": r["destination_name"],
        "departure_date": r["departure_date"],
        "return_date": r["return_date"],
        "num_travellers": int(r["num_travellers"]),
        "num_days": int(r["num_days"]),
        "available_budget": float(r["available_budget"]),
        "preferred_currency": r["preferred_currency"],
        "travel_preferences": r["travel_preferences"] or "",
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def _row_to_planned(r) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "budget_id": int(r["budget_id"]),
        "user_id": int(r["user_id"]),
        "category_group": r["category_group"],
        "subcategory": r["subcategory"],
        "item_name": r["item_name"],
        "location": r["location"] or "",
        "amount": float(r["amount"]),
        "price_source": r["price_source"],
        "planned_date": r["planned_date"] or "",
        "check_in_date": r["check_in_date"] or "",
        "check_out_date": r["check_out_date"] or "",
        "num_rooms": int(r["num_rooms"] or 1),
        "nights": int(r["nights"] or 1),
        "cost_per_night": float(r["cost_per_night"] or 0.0),
        "accommodation_type": r["accommodation_type"] or "",
        "notes": r["notes"] or "",
        "created_at": r["created_at"],
    }


def _row_to_actual(r) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "budget_id": int(r["budget_id"]),
        "trip_id": int(r["trip_id"]) if r["trip_id"] is not None else None,
        "user_id": int(r["user_id"]),
        "expense_name": r["expense_name"],
        "category_group": r["category_group"],
        "subcategory": r["subcategory"] or "",
        "amount": float(r["amount"]),
        "expense_date": r["expense_date"],
        "payment_method": r["payment_method"],
        "notes": r["notes"] or "",
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def compute_budget_summary(
    budget: dict[str, Any],
    planned_items: list[dict[str, Any]],
    actual_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute exact backend budget totals, per-person/per-day metrics, charts, and alerts."""
    planned_by_cat: dict[str, float] = {k: 0.0 for k in CATEGORY_GROUPS}
    actual_by_cat: dict[str, float] = {k: 0.0 for k in CATEGORY_GROUPS}
    daily_actual_map: dict[str, float] = defaultdict(float)

    for item in planned_items:
        cg = item["category_group"]
        if cg in planned_by_cat:
            planned_by_cat[cg] += float(item["amount"])

    for exp in actual_items:
        cg = exp["category_group"]
        amt = float(exp["amount"])
        if cg in actual_by_cat:
            actual_by_cat[cg] += amt
        if exp.get("expense_date"):
            daily_actual_map[exp["expense_date"]] += amt

    total_planned = round(sum(planned_by_cat.values()), 2)
    total_actual = round(sum(actual_by_cat.values()), 2)
    available = float(budget.get("available_budget", 0.0))
    travellers = max(1, int(budget.get("num_travellers", 1)))
    days = max(1, int(budget.get("num_days", 1)))

    remaining_budget = round(available - total_actual, 2)
    planned_remaining = round(available - total_planned, 2)
    cost_per_person = round(total_planned / travellers, 2)
    cost_per_day = round(total_planned / days, 2)
    actual_per_person = round(total_actual / travellers, 2)
    actual_per_day = round(total_actual / days, 2)

    utilization_pct = round((total_actual / available) * 100.0, 2) if available > 0 else 0.0
    planned_utilization_pct = round((total_planned / available) * 100.0, 2) if available > 0 else 0.0

    sym = currency_symbol(budget.get("preferred_currency", "INR"))
    alerts: list[dict[str, str]] = []

    if available > 0:
        if total_actual > available:
            alerts.append({
                "severity": "critical",
                "code": "budget_exceeded",
                "message": f"Budget exceeded by {sym}{abs(remaining_budget):,.2f} (spent {sym}{total_actual:,.2f} of {sym}{available:,.2f}).",
            })
        elif utilization_pct >= 80.0:
            alerts.append({
                "severity": "warning",
                "code": "approaching_limit",
                "message": f"Approaching budget limit: {utilization_pct:.1f}% utilized ({sym}{remaining_budget:,.2f} remaining).",
            })
        else:
            alerts.append({
                "severity": "info",
                "code": "remaining_budget",
                "message": f"Remaining budget: {sym}{remaining_budget:,.2f} ({utilization_pct:.1f}% utilized).",
            })

        if total_planned > available:
            alerts.append({
                "severity": "warning",
                "code": "planned_over_budget",
                "message": f"Planned trip cost ({sym}{total_planned:,.2f}) exceeds available budget ({sym}{available:,.2f}) by {sym}{total_planned - available:,.2f}.",
            })

    category_comparison = []
    for cg, label in CATEGORY_GROUPS.items():
        p_val = round(planned_by_cat[cg], 2)
        a_val = round(actual_by_cat[cg], 2)
        category_comparison.append({
            "category_group": cg,
            "category": label,
            "planned": p_val,
            "actual": a_val,
            "difference": round(p_val - a_val, 2),
        })
        if a_val > 0 and ((p_val > 0 and a_val > p_val) or (available > 0 and (a_val / available) >= 0.40)):
            alerts.append({
                "severity": "warning",
                "code": f"high_spending_{cg}",
                "message": f"High spending in {label}: {sym}{a_val:,.2f}" + (f" vs planned {sym}{p_val:,.2f}." if p_val > 0 else "."),
            })

    daily_expenditure = [
        {"date": d, "amount": round(daily_actual_map[d], 2)}
        for d in sorted(daily_actual_map.keys())
    ]

    return {
        "total_transportation_cost": round(planned_by_cat["transportation"], 2),
        "total_accommodation_cost": round(planned_by_cat["accommodation"], 2),
        "total_food_cost": round(planned_by_cat["food"], 2),
        "total_activity_cost": round(planned_by_cat["activity"], 2),
        "total_additional_cost": round(planned_by_cat["additional"], 2),
        "total_estimated_trip_cost": total_planned,
        "total_actual_expenses": total_actual,
        "remaining_budget": remaining_budget,
        "planned_remaining_budget": planned_remaining,
        "cost_per_person": cost_per_person,
        "cost_per_day": cost_per_day,
        "actual_cost_per_person": actual_per_person,
        "actual_cost_per_day": actual_per_day,
        "budget_utilization_pct": utilization_pct,
        "planned_utilization_pct": planned_utilization_pct,
        "planned_by_category": {k: round(v, 2) for k, v in planned_by_cat.items()},
        "actual_by_category": {k: round(v, 2) for k, v in actual_by_cat.items()},
        "category_comparison": category_comparison,
        "daily_expenditure": daily_expenditure,
        "alerts": alerts,
    }


def _sync_budget_notifications(conn, user_id: int, budget: dict[str, Any], summary: dict[str, Any]) -> None:
    available = float(budget.get("available_budget", 0.0))
    if available <= 0:
        return
    actual = summary["total_actual_expenses"]
    pct = summary["budget_utilization_pct"]
    sym = currency_symbol(budget.get("preferred_currency", "INR"))
    if actual > available:
        create_notification(
            user_id=user_id,
            notif_type="budget_warning",
            title=f"Budget exceeded: {budget['name']}",
            message=f"Actual expenses ({sym}{actual:,.2f}) exceeded your budget ({sym}{available:,.2f}).",
            severity="critical",
            related_entity_type="budget",
            related_entity_id=budget["id"],
            dedupe_key=f"budget_exceeded:{budget['id']}:{round(actual, 2)}",
            conn=conn,
        )
    elif pct >= 80.0:
        create_notification(
            user_id=user_id,
            notif_type="budget_warning",
            title=f"Approaching budget limit: {budget['name']}",
            message=f"You have spent {pct:.1f}% of your budget ({sym}{actual:,.2f} / {sym}{available:,.2f}).",
            severity="warning",
            related_entity_type="budget",
            related_entity_id=budget["id"],
            dedupe_key=f"budget_80pct:{budget['id']}:{int(pct // 5)}",
            conn=conn,
        )


def _validate_dates_and_days(dep_str: str, ret_str: str, num_days: int | None) -> int:
    if dep_str and ret_str:
        try:
            dep = date.fromisoformat(dep_str)
            ret = date.fromisoformat(ret_str)
        except ValueError as exc:
            raise BudgetError("Dates must be in YYYY-MM-DD format.", 400) from exc
        if ret < dep:
            raise BudgetError("Return date cannot be earlier than departure date.", 400)
        calc_days = (ret - dep).days + 1
        return max(1, int(num_days) if num_days else calc_days)
    return max(1, int(num_days or 1))


def create_budget(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name", "")).strip()
    if not name:
        raise BudgetError("Budget name is required.", 400)
    origin_name = str(data.get("origin_name", "")).strip()
    destination_name = str(data.get("destination_name", "")).strip()
    departure_date = str(data.get("departure_date", "")).strip()
    return_date = str(data.get("return_date", "")).strip()
    num_travellers = int(data.get("num_travellers", 1))
    if num_travellers < 1:
        raise BudgetError("Number of travellers must be at least 1.", 400)
    num_days = _validate_dates_and_days(departure_date, return_date, data.get("num_days"))
    available_budget = float(data.get("available_budget", 0.0))
    if available_budget < 0:
        raise BudgetError("Available budget cannot be negative.", 400)
    preferred_currency = str(data.get("preferred_currency", "INR")).upper()
    if preferred_currency not in CURRENCIES:
        preferred_currency = "INR"
    travel_preferences = str(data.get("travel_preferences", "")).strip()
    trip_id = data.get("trip_id")

    now = _now_iso()
    with db_session() as conn:
        if trip_id is not None:
            t = conn.execute("SELECT id FROM trips WHERE id = ? AND user_id = ?", (int(trip_id), user_id)).fetchone()
            if t is None:
                raise BudgetError("Linked trip not found.", 404)
        cur = conn.execute(
            """
            INSERT INTO trip_budgets (
                trip_id, user_id, name, origin_name, destination_name,
                departure_date, return_date, num_travellers, num_days,
                available_budget, preferred_currency, travel_preferences, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(trip_id) if trip_id is not None else None,
                user_id,
                name,
                origin_name,
                destination_name,
                departure_date,
                return_date,
                num_travellers,
                num_days,
                available_budget,
                preferred_currency,
                travel_preferences,
                now,
                now,
            ),
        )
        budget_id = int(cur.lastrowid)
    return get_budget_detail(user_id, budget_id)


def list_budgets(user_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM trip_budgets WHERE user_id = ? ORDER BY updated_at DESC, id DESC",
            (user_id,),
        ).fetchall()
        out = []
        for r in rows:
            b = _row_to_budget(r)
            p_rows = conn.execute("SELECT * FROM planned_expenses WHERE budget_id = ?", (b["id"],)).fetchall()
            a_rows = conn.execute("SELECT * FROM actual_expenses WHERE budget_id = ?", (b["id"],)).fetchall()
            planned = [_row_to_planned(x) for x in p_rows]
            actual = [_row_to_actual(x) for x in a_rows]
            b["summary"] = compute_budget_summary(b, planned, actual)
            b["planned_count"] = len(planned)
            b["actual_count"] = len(actual)
            out.append(b)
    return out


def get_budget_detail(user_id: int, budget_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM trip_budgets WHERE id = ? AND user_id = ?",
            (budget_id, user_id),
        ).fetchone()
        if row is None:
            raise BudgetError("Budget not found.", 404)
        b = _row_to_budget(row)
        planned = [
            _row_to_planned(r)
            for r in conn.execute(
                "SELECT * FROM planned_expenses WHERE budget_id = ? ORDER BY category_group, id ASC",
                (budget_id,),
            ).fetchall()
        ]
        actual = [
            _row_to_actual(r)
            for r in conn.execute(
                "SELECT * FROM actual_expenses WHERE budget_id = ? ORDER BY expense_date DESC, id DESC",
                (budget_id,),
            ).fetchall()
        ]
        b["planned_expenses"] = planned
        b["actual_expenses"] = actual
        b["summary"] = compute_budget_summary(b, planned, actual)
        return b


def update_budget(user_id: int, budget_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM trip_budgets WHERE id = ? AND user_id = ?",
            (budget_id, user_id),
        ).fetchone()
        if row is None:
            raise BudgetError("Budget not found.", 404)
        cur_b = _row_to_budget(row)

        name = str(data.get("name", cur_b["name"])).strip()
        if not name:
            raise BudgetError("Budget name cannot be empty.", 400)
        dep = str(data.get("departure_date", cur_b["departure_date"])).strip()
        ret = str(data.get("return_date", cur_b["return_date"])).strip()
        num_days = _validate_dates_and_days(dep, ret, data.get("num_days", cur_b["num_days"]))
        num_travellers = int(data.get("num_travellers", cur_b["num_travellers"]))
        if num_travellers < 1:
            raise BudgetError("Number of travellers must be at least 1.", 400)
        available_budget = float(data.get("available_budget", cur_b["available_budget"]))
        if available_budget < 0:
            raise BudgetError("Available budget cannot be negative.", 400)
        currency = str(data.get("preferred_currency", cur_b["preferred_currency"])).upper()
        if currency not in CURRENCIES:
            currency = cur_b["preferred_currency"]

        conn.execute(
            """
            UPDATE trip_budgets
            SET name = ?, origin_name = ?, destination_name = ?,
                departure_date = ?, return_date = ?, num_travellers = ?,
                num_days = ?, available_budget = ?, preferred_currency = ?,
                travel_preferences = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                name,
                str(data.get("origin_name", cur_b["origin_name"])).strip(),
                str(data.get("destination_name", cur_b["destination_name"])).strip(),
                dep,
                ret,
                num_travellers,
                num_days,
                available_budget,
                currency,
                str(data.get("travel_preferences", cur_b["travel_preferences"])).strip(),
                _now_iso(),
                budget_id,
                user_id,
            ),
        )
    return get_budget_detail(user_id, budget_id)


def delete_budget(user_id: int, budget_id: int) -> None:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM trip_budgets WHERE id = ? AND user_id = ?",
            (budget_id, user_id),
        )
        if cur.rowcount == 0:
            raise BudgetError("Budget not found.", 404)


def duplicate_budget(user_id: int, budget_id: int, new_name: str = "") -> dict[str, Any]:
    src = get_budget_detail(user_id, budget_id)
    now = _now_iso()
    copy_name = new_name.strip() or f"{src['name']} (Copy)"
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO trip_budgets (
                trip_id, user_id, name, origin_name, destination_name,
                departure_date, return_date, num_travellers, num_days,
                available_budget, preferred_currency, travel_preferences, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                src["trip_id"],
                user_id,
                copy_name,
                src["origin_name"],
                src["destination_name"],
                src["departure_date"],
                src["return_date"],
                src["num_travellers"],
                src["num_days"],
                src["available_budget"],
                src["preferred_currency"],
                src["travel_preferences"],
                now,
                now,
            ),
        )
        new_id = int(cur.lastrowid)
        for p in src["planned_expenses"]:
            conn.execute(
                """
                INSERT INTO planned_expenses (
                    budget_id, user_id, category_group, subcategory, item_name,
                    location, amount, price_source, planned_date, check_in_date,
                    check_out_date, num_rooms, nights, cost_per_night, accommodation_type,
                    notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id,
                    user_id,
                    p["category_group"],
                    p["subcategory"],
                    p["item_name"],
                    p["location"],
                    p["amount"],
                    p["price_source"],
                    p["planned_date"],
                    p["check_in_date"],
                    p["check_out_date"],
                    p["num_rooms"],
                    p["nights"],
                    p["cost_per_night"],
                    p["accommodation_type"],
                    p["notes"],
                    now,
                ),
            )
    return get_budget_detail(user_id, new_id)


def _compute_planned_amount(category_group: str, data: dict[str, Any]) -> tuple[float, int, int, float]:
    num_rooms = max(1, int(data.get("num_rooms", 1) or 1))
    nights = max(1, int(data.get("nights", 1) or 1))
    check_in = str(data.get("check_in_date", "")).strip()
    check_out = str(data.get("check_out_date", "")).strip()
    if check_in and check_out:
        try:
            ci = date.fromisoformat(check_in)
            co = date.fromisoformat(check_out)
        except ValueError as exc:
            raise BudgetError("Check-in/check-out dates must be YYYY-MM-DD.", 400) from exc
        if co <= ci:
            raise BudgetError("Check-out date must be after check-in date.", 400)
        nights = (co - ci).days

    cost_per_night = float(data.get("cost_per_night", 0.0) or 0.0)
    if cost_per_night < 0:
        raise BudgetError("Cost per night cannot be negative.", 400)

    if category_group == "accommodation" and cost_per_night > 0:
        amount = round(num_rooms * nights * cost_per_night, 2)
    else:
        amount = round(float(data.get("amount", 0.0) or 0.0), 2)
    if amount < 0:
        raise BudgetError("Expense amount cannot be negative.", 400)
    return amount, num_rooms, nights, cost_per_night


def add_planned_expense(user_id: int, budget_id: int, data: dict[str, Any]) -> dict[str, Any]:
    category_group = str(data.get("category_group", "")).strip().lower()
    if category_group not in CATEGORY_GROUPS:
        raise BudgetError(f"Invalid category group '{category_group}'.", 400)
    subcategory = str(data.get("subcategory", "Other")).strip() or "Other"
    item_name = str(data.get("item_name", "")).strip()
    if not item_name:
        raise BudgetError("Item name is required.", 400)
    price_source = str(data.get("price_source", "user_entered")).strip()
    if price_source not in ("user_entered", "api_sourced"):
        price_source = "user_entered"

    amount, num_rooms, nights, cost_per_night = _compute_planned_amount(category_group, data)
    now = _now_iso()

    with db_session() as conn:
        b = conn.execute("SELECT id FROM trip_budgets WHERE id = ? AND user_id = ?", (budget_id, user_id)).fetchone()
        if b is None:
            raise BudgetError("Budget not found.", 404)
        cur = conn.execute(
            """
            INSERT INTO planned_expenses (
                budget_id, user_id, category_group, subcategory, item_name,
                location, amount, price_source, planned_date, check_in_date,
                check_out_date, num_rooms, nights, cost_per_night, accommodation_type,
                notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                budget_id,
                user_id,
                category_group,
                subcategory,
                item_name,
                str(data.get("location", "")).strip(),
                amount,
                price_source,
                str(data.get("planned_date", "")).strip(),
                str(data.get("check_in_date", "")).strip(),
                str(data.get("check_out_date", "")).strip(),
                num_rooms,
                nights,
                cost_per_night,
                str(data.get("accommodation_type", "")).strip(),
                str(data.get("notes", "")).strip(),
                now,
            ),
        )
        conn.execute("UPDATE trip_budgets SET updated_at = ? WHERE id = ?", (now, budget_id))
        item_id = int(cur.lastrowid)
    return {"item_id": item_id, "budget": get_budget_detail(user_id, budget_id)}


def update_planned_expense(user_id: int, expense_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now = _now_iso()
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM planned_expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        ).fetchone()
        if row is None:
            raise BudgetError("Planned expense not found.", 404)
        cur_p = _row_to_planned(row)
        category_group = str(data.get("category_group", cur_p["category_group"])).strip().lower()
        if category_group not in CATEGORY_GROUPS:
            raise BudgetError("Invalid category group.", 400)
        item_name = str(data.get("item_name", cur_p["item_name"])).strip()
        if not item_name:
            raise BudgetError("Item name cannot be empty.", 400)
        merged = {**cur_p, **data}
        amount, num_rooms, nights, cost_per_night = _compute_planned_amount(category_group, merged)

        conn.execute(
            """
            UPDATE planned_expenses
            SET category_group = ?, subcategory = ?, item_name = ?, location = ?,
                amount = ?, price_source = ?, planned_date = ?, check_in_date = ?,
                check_out_date = ?, num_rooms = ?, nights = ?, cost_per_night = ?,
                accommodation_type = ?, notes = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                category_group,
                str(merged.get("subcategory", cur_p["subcategory"])).strip(),
                item_name,
                str(merged.get("location", "")).strip(),
                amount,
                merged.get("price_source", "user_entered"),
                str(merged.get("planned_date", "")).strip(),
                str(merged.get("check_in_date", "")).strip(),
                str(merged.get("check_out_date", "")).strip(),
                num_rooms,
                nights,
                cost_per_night,
                str(merged.get("accommodation_type", "")).strip(),
                str(merged.get("notes", "")).strip(),
                expense_id,
                user_id,
            ),
        )
        conn.execute("UPDATE trip_budgets SET updated_at = ? WHERE id = ?", (now, cur_p["budget_id"]))
        budget_id = cur_p["budget_id"]
    return get_budget_detail(user_id, budget_id)


def delete_planned_expense(user_id: int, expense_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT budget_id FROM planned_expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        ).fetchone()
        if row is None:
            raise BudgetError("Planned expense not found.", 404)
        budget_id = int(row["budget_id"])
        conn.execute("DELETE FROM planned_expenses WHERE id = ? AND user_id = ?", (expense_id, user_id))
        conn.execute("UPDATE trip_budgets SET updated_at = ? WHERE id = ?", (_now_iso(), budget_id))
    return get_budget_detail(user_id, budget_id)


def add_actual_expense(user_id: int, budget_id: int, data: dict[str, Any]) -> dict[str, Any]:
    expense_name = str(data.get("expense_name", "")).strip()
    if not expense_name:
        raise BudgetError("Expense name is required.", 400)
    category_group = str(data.get("category_group", "")).strip().lower()
    if category_group not in CATEGORY_GROUPS:
        raise BudgetError("Invalid expense category.", 400)
    amount = round(float(data.get("amount", 0.0)), 2)
    if amount <= 0:
        raise BudgetError("Expense amount must be greater than zero.", 400)
    expense_date = str(data.get("expense_date", date.today().isoformat())).strip()
    try:
        date.fromisoformat(expense_date)
    except ValueError as exc:
        raise BudgetError("Expense date must be YYYY-MM-DD.", 400) from exc
    payment_method = str(data.get("payment_method", "UPI")).strip()
    if payment_method not in PAYMENT_METHODS:
        payment_method = "Other"
    now = _now_iso()

    with db_session() as conn:
        b_row = conn.execute("SELECT * FROM trip_budgets WHERE id = ? AND user_id = ?", (budget_id, user_id)).fetchone()
        if b_row is None:
            raise BudgetError("Budget not found.", 404)
        budget = _row_to_budget(b_row)
        cur = conn.execute(
            """
            INSERT INTO actual_expenses (
                budget_id, trip_id, user_id, expense_name, category_group, subcategory,
                amount, expense_date, payment_method, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                budget_id,
                budget["trip_id"],
                user_id,
                expense_name,
                category_group,
                str(data.get("subcategory", "")).strip(),
                amount,
                expense_date,
                payment_method,
                str(data.get("notes", "")).strip(),
                now,
                now,
            ),
        )
        conn.execute("UPDATE trip_budgets SET updated_at = ? WHERE id = ?", (now, budget_id))
        exp_id = int(cur.lastrowid)

        planned = [_row_to_planned(r) for r in conn.execute("SELECT * FROM planned_expenses WHERE budget_id = ?", (budget_id,)).fetchall()]
        actual = [_row_to_actual(r) for r in conn.execute("SELECT * FROM actual_expenses WHERE budget_id = ?", (budget_id,)).fetchall()]
        summary = compute_budget_summary(budget, planned, actual)
        _sync_budget_notifications(conn, user_id, budget, summary)

    return {"expense_id": exp_id, "budget": get_budget_detail(user_id, budget_id)}


def list_actual_expenses(
    user_id: int,
    budget_id: int,
    category_group: str = "",
    payment_method: str = "",
    start_date: str = "",
    end_date: str = "",
) -> list[dict[str, Any]]:
    with db_session() as conn:
        b = conn.execute("SELECT id FROM trip_budgets WHERE id = ? AND user_id = ?", (budget_id, user_id)).fetchone()
        if b is None:
            raise BudgetError("Budget not found.", 404)
        query = "SELECT * FROM actual_expenses WHERE budget_id = ? AND user_id = ?"
        params: list[Any] = [budget_id, user_id]
        if category_group:
            query += " AND category_group = ?"
            params.append(category_group)
        if payment_method:
            query += " AND payment_method = ?"
            params.append(payment_method)
        if start_date:
            query += " AND expense_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND expense_date <= ?"
            params.append(end_date)
        query += " ORDER BY expense_date DESC, id DESC"
        rows = conn.execute(query, params).fetchall()
    return [_row_to_actual(r) for r in rows]


def update_actual_expense(user_id: int, expense_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now = _now_iso()
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM actual_expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        ).fetchone()
        if row is None:
            raise BudgetError("Actual expense not found.", 404)
        cur_a = _row_to_actual(row)

        expense_name = str(data.get("expense_name", cur_a["expense_name"])).strip()
        if not expense_name:
            raise BudgetError("Expense name cannot be empty.", 400)
        category_group = str(data.get("category_group", cur_a["category_group"])).strip().lower()
        if category_group not in CATEGORY_GROUPS:
            raise BudgetError("Invalid expense category.", 400)
        amount = round(float(data.get("amount", cur_a["amount"])), 2)
        if amount <= 0:
            raise BudgetError("Expense amount must be greater than zero.", 400)
        expense_date = str(data.get("expense_date", cur_a["expense_date"])).strip()
        try:
            date.fromisoformat(expense_date)
        except ValueError as exc:
            raise BudgetError("Expense date must be YYYY-MM-DD.", 400) from exc
        payment_method = str(data.get("payment_method", cur_a["payment_method"])).strip()
        if payment_method not in PAYMENT_METHODS:
            payment_method = cur_a["payment_method"]

        conn.execute(
            """
            UPDATE actual_expenses
            SET expense_name = ?, category_group = ?, subcategory = ?,
                amount = ?, expense_date = ?, payment_method = ?, notes = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                expense_name,
                category_group,
                str(data.get("subcategory", cur_a["subcategory"])).strip(),
                amount,
                expense_date,
                payment_method,
                str(data.get("notes", cur_a["notes"])).strip(),
                now,
                expense_id,
                user_id,
            ),
        )
        budget_id = cur_a["budget_id"]
        conn.execute("UPDATE trip_budgets SET updated_at = ? WHERE id = ?", (now, budget_id))
        b_row = conn.execute("SELECT * FROM trip_budgets WHERE id = ?", (budget_id,)).fetchone()
        budget = _row_to_budget(b_row)
        planned = [_row_to_planned(r) for r in conn.execute("SELECT * FROM planned_expenses WHERE budget_id = ?", (budget_id,)).fetchall()]
        actual = [_row_to_actual(r) for r in conn.execute("SELECT * FROM actual_expenses WHERE budget_id = ?", (budget_id,)).fetchall()]
        summary = compute_budget_summary(budget, planned, actual)
        _sync_budget_notifications(conn, user_id, budget, summary)
    return get_budget_detail(user_id, budget_id)


def delete_actual_expense(user_id: int, expense_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT budget_id FROM actual_expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        ).fetchone()
        if row is None:
            raise BudgetError("Actual expense not found.", 404)
        budget_id = int(row["budget_id"])
        conn.execute("DELETE FROM actual_expenses WHERE id = ? AND user_id = ?", (expense_id, user_id))
        conn.execute("UPDATE trip_budgets SET updated_at = ? WHERE id = ?", (_now_iso(), budget_id))
    return get_budget_detail(user_id, budget_id)

