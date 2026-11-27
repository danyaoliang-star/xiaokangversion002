"""Shared execution dates, statistics and additive schema migration."""
import json
import math
from collections import Counter
from datetime import date, timedelta

from sqlalchemy import inspect, text
from pydantic import BaseModel, Field


CHECKIN_STATES = {"完成": "done", "部分完成": "partial", "未完成": "missed", "跳过": "skipped"}
EXTENDED_COUNTS = ("total", "scheduled", "done", "partial", "missed", "skipped", "blank", "goal_met", "goal_assessed")


class PlanSchedule(BaseModel):
    weekdays: int | None = Field(default=None, ge=1, le=127)
    reminder_time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


def migrate_plan_execution(engine):
    columns = {
        "plan": {"pauses": "TEXT", "ended_on": "VARCHAR(10)", "archived_at": "VARCHAR(40)",
                 "revision": "INTEGER NOT NULL DEFAULT 1", "input_mode": "VARCHAR(16)",
                 "target_amount": "FLOAT", "target_unit": "VARCHAR(24)", "weekdays": "INTEGER",
                 "reminder_time": "VARCHAR(5)", "basis": "VARCHAR(500)", "wizard_draft_id": "INTEGER"},
        "checkin": {"amount": "FLOAT", "unit": "VARCHAR(24)", "note": "VARCHAR(500)",
                    "submitted_at": "VARCHAR(40)", "updated_at": "VARCHAR(40)",
                    "updated_by": "INTEGER", "revision": "INTEGER NOT NULL DEFAULT 1",
                    "answer": "BOOLEAN", "goal_met": "BOOLEAN", "systolic": "INTEGER", "diastolic": "INTEGER",
                    "quick_key": "VARCHAR(64)"},
    }
    with engine.begin() as conn:
        inspector = inspect(conn)
        for table, definitions in columns.items():
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, definition in definitions.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))
        conn.execute(text("UPDATE plan SET input_mode = 'yes_no' WHERE input_mode IS NULL "
                          "AND kind = :kind AND title IN (:legacy, :short)"),
                     {"kind": "饮食", "legacy": "记录今天是否吃了蔬菜", "short": "今天是否吃了蔬菜"})


def pause_ranges(plan):
    value = plan.get("pauses")
    return json.loads(value or "[]") if isinstance(value, (str, type(None))) else value


def scheduled_weekday(mask, day):
    return mask is None or bool(mask & (1 << date.fromisoformat(day).weekday()))


def planned_on(plan, day):
    return (plan["start"] <= day <= min(plan["end"], plan.get("ended_on") or plan["end"])
            and scheduled_weekday(plan.get("weekdays"), day)
            and not any(start <= day and (end is None or day < end)
                        for start, end in pause_ranges(plan)))


def plan_status(plan, today):
    if plan.get("archived_at"):
        return "archived"
    if plan.get("ended_on") or plan["end"] < today:
        return "ended"
    if any(end is None for _, end in pause_ranges(plan)):
        return "paused"
    if plan["start"] > today:
        return "upcoming"
    return "active"


def calendar_days(first, last):
    return (str(first + timedelta(days=offset)) for offset in range((last - first).days + 1))


def counts_for_days(scheduled, logs, today):
    due = {day for day in scheduled if day <= today}
    evidence = [log for log in logs if log["day"] in due and log["state"] in CHECKIN_STATES]
    counts = Counter(CHECKIN_STATES[log["state"]] for log in evidence)
    return add_rates({"total": len(due), "scheduled": len(scheduled),
                      **{key: counts[key] for key in CHECKIN_STATES.values()},
                      "blank": len(due) - len(evidence),
                      "goal_met": sum(log.get("goal_met") is True for log in evidence),
                      "goal_assessed": sum(log.get("goal_met") is not None for log in evidence)}), evidence


def percent(part, total):
    return (200 * part + total) // (2 * total) if total else None


def add_rates(counts):
    recorded = counts["total"] - counts["blank"]
    assessed = counts.get("goal_assessed", 0)
    return {**counts, "recorded": recorded,
            "record_rate": percent(recorded, counts["total"]),
            "goal_rate": percent(counts.get("goal_met", 0), assessed),
            "rate": round(counts["done"] / counts["total"] * 100) if counts["total"] else None,
            "progress": round(recorded / counts["scheduled"] * 100) if counts["scheduled"] else None}


def execution_log(plan, log):
    if log.get("goal_met") is None:
        return log
    mode = plan.get("input_mode")
    amount = log.get("amount")
    measured = (mode in ("count", "number") and plan.get("target_amount") is not None
                and isinstance(amount, (int, float)) and math.isfinite(amount) and amount >= 0)
    answered = mode == "yes_no" and isinstance(log.get("answer"), bool)
    if log["state"] != "跳过" and (measured or answered):
        return log
    return {**log, "goal_met": None}


def plan_statistics(plan, logs, today, first=None, last=None):
    first = max(first or date.min, date.fromisoformat(plan["start"]))
    last = min(last or date.max, date.fromisoformat(plan["end"]))
    scheduled = [day for day in calendar_days(first, last) if planned_on(plan, day)]
    return counts_for_days(scheduled, (execution_log(plan, log) for log in logs), today)

