"""Calendar-based plan statistics and controlled execution suggestions."""
import hashlib
import json
from collections import defaultdict
from datetime import timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.plan_execution import EXTENDED_COUNTS, add_rates, calendar_days, counts_for_days, plan_statistics, planned_on


ACTIONS = {
    "continue": "保留当前安排，按实际执行情况继续记录。",
    "review": "回顾未完成的原因，再决定下周的安排。",
    "simplify": "确认下周草稿时，可把目标改成更容易执行的小步骤。",
    "fill": "补齐实际执行情况，方便下次回顾。",
}


class WeeklyAdjustment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weekly_days: int | None = Field(default=None, strict=True, ge=1, le=7)
    time: Literal["morning", "evening"] | None = None
    target_amount: float | None = Field(default=None, gt=0, allow_inf_nan=False)


def check_adjustment(choice, plan):
    adjustment = WeeklyAdjustment.model_validate(choice.get("adjustment", {})).model_dump(exclude_none=True)
    if adjustment and (plan["kind"] not in ("饮食", "运动", "作息") or choice["action"] not in ("review", "simplify")):
        raise ValueError("Ineligible lifestyle adjustment")
    if adjustment.get("weekly_days", 1) > (plan.get("weekdays") or 127).bit_count():
        raise ValueError("Frequency exceeds existing schedule")
    if "target_amount" in adjustment and not (
        plan["kind"] == "运动" and plan.get("input_mode") == "number" and plan.get("target_unit") == "分钟"
        and 0 < adjustment["target_amount"] < (plan.get("target_amount") or 0)
    ):
        raise ValueError("Only a lower existing activity duration is eligible")
    return adjustment


def weekly_snapshot(plans, logs, week, today):
    end = week + timedelta(days=6)
    through = min(today, end)
    rows = []
    logs_by_plan = defaultdict(list)
    for log in logs:
        logs_by_plan[log["plan_id"]].append(log)
    for plan in plans:
        counts, evidence = plan_statistics(plan, logs_by_plan[plan["id"]],
                                           str(today), week, end)
        logs_by_plan[plan["id"]] = evidence
        explicit_missed = sum(log["state"] == "未完成" and log.get("goal_met") is None for log in evidence)
        rows.append({**plan, **counts, "explicit_missed": explicit_missed, "logs": evidence})
    counts = add_rates({key: sum(row[key] for row in rows) for key in EXTENDED_COUNTS})
    totals = {key: counts[key] for key in ("total", "scheduled", "done", "missed", "blank", "rate")}
    result = {"week": str(week), "end": str(end), "through": str(through) if through >= week else None,
              "plans": rows, "totals": totals, "execution": counts}
    result["explicit_missed"] = sum(row["explicit_missed"] for row in rows)
    kinds = sorted({row["kind"] for row in rows})
    result["categories"] = [{"kind": kind, **add_rates({
        key: sum(row[key] for row in rows if row["kind"] == kind) for key in EXTENDED_COUNTS
    })} for kind in kinds]
    days = []
    for day in calendar_days(week, end):
        scheduled = (plan["id"] for plan in plans if planned_on(plan, day))
        stats = [counts_for_days([day], logs_by_plan[identifier], str(today))[0] for identifier in scheduled]
        days.append({"day": day, **add_rates({key: sum(row[key] for row in stats) for key in EXTENDED_COUNTS})})
    result["daily"] = days
    result["reasons"] = [{"plan_id": row["id"], "title": row["title"], "day": log["day"],
                          "state": log["state"], "note": log.get("note")}
                         for row in rows for log in row["logs"]
                         if log["state"] in ("部分完成", "未完成", "跳过")]
    result["source_hash"] = hashlib.sha256(json.dumps(result, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return result
