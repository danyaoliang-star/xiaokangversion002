"""Constrain model choices to server-owned low-risk activities."""
import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.plan_execution import PlanSchedule


class WizardRequest(BaseModel):
    request_key: str = Field(min_length=16, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    goal: Literal["饮食习惯", "日常活动", "健康记录", "作息规律"]
    use_archive: bool = False
    use_existing: bool = False
    report_ids: list[int] = Field(default_factory=list, max_length=3)
    ability: Literal["unsure", "comfortable", "limited"]
    restricted: bool
    preference: Literal["morning", "evening", "flexible"]
    cycle_days: Literal[7, 14, 28] | None = None
    weekly_days: int = Field(default=7, ge=1, le=7)
    daily_minutes: int | None = Field(default=None, ge=1, le=180)
    intensity: Literal["light", "usual"] = "light"
    destination: str = Field(default="", max_length=500)
    use_model: bool = True


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    days: int = Field(strict=True, ge=1, le=7)
    sessions: int | None = Field(default=None, strict=True, ge=1, le=7)


class ModelDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: list[Candidate] = Field(min_length=1, max_length=4)


class TaskDates(PlanSchedule):
    id: str = Field(max_length=64)
    target_amount: float | None = Field(default=None, gt=0, le=1000000, allow_inf_nan=False)
    custom_kind: Literal["饮食", "运动", "健康记录", "作息"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=500)
    start: date
    end: date


class WizardConfirm(BaseModel):
    items: list[TaskDates] = Field(min_length=1, max_length=8)


def task_options(body, adult, indicators):
    def option(identifier, title, kind, note, basis, codes=(), mode="record", unit=None):
        return {"id": identifier, "title": title, "kind": kind, "note": note,
                "basis": basis, "input_mode": mode, "target_unit": unit, "evidence": [row["id"] for row in indicators if row["code"] in codes][:5]}

    rows = {
        "饮食习惯": [
            option("meal_log", "记录一餐的搭配", "饮食", "简单记录主食、蔬菜和蛋白质来源。",
                   "从可回顾的一餐记录开始。", ("ldl", "tg", "fbg")),
            option("vegetable_check", "记录今天是否吃了蔬菜", "饮食", "记录实际情况，按已有饮食要求选择。",
                   "关注日常饮食是否有蔬菜。", mode="yes_no"),
            option("nutrition_label", "记录一份食品的营养标签", "饮食", "记录包装标注的份量和感兴趣的营养成分。",
                   "用可核对的标签帮助回顾饮食选择。", ("ldl", "tg", "fbg")),
        ],
        "日常活动": [
            option("activity_log", "记录一次日常活动", "运动", "记录当天已有的活动及感受，按已有活动限制执行。",
                   "用现有活动记录建立执行基线。", mode="number", unit="分钟"),
        ],
        "健康记录": [
            option("record_review", "核对当天健康记录", "健康记录", "查看已经测量的数据和测量条件，补齐遗漏。",
                   "便于回顾实际记录。", tuple(row["code"] for row in indicators)),
        ],
        "作息规律": [
            option("sleep_log", "记录起床和就寝时间", "作息", "记录实际时间，观察自己的作息规律。",
                   "从连续几天的记录了解当前作息。"),
            option("evening_routine", "记录睡前做了什么", "作息", "简单记录你睡前做过的一项活动和大致时间。",
                   "识别哪些日常安排可能影响你的入睡时间。"),
        ],
    }[body.goal]
    if body.goal == "作息规律" and not body.use_model:
        rows = rows[:1]
    if body.goal == "日常活动" and adult and body.ability == "comfortable" and not body.restricted:
        rows.append(option("easy_walk", "按平时节奏轻松步行", "运动",
                           "在自己已熟悉且舒适的活动范围内安排，感到不适就停下。",
                           "你选择了可舒适进行日常活动，并确认没有活动限制。", mode="completion"))
    preferred_time = {"morning": "08:00", "evening": "19:00", "flexible": None}
    for row in rows:
        row.update(reminder_time=preferred_time[body.preference], weekdays=None)
    return rows


def model_tasks(answer, options):
    raw = answer.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    result = ModelDraft.model_validate_json(raw)
    if any(task.sessions is not None and task.sessions > task.days for task in result.tasks):
        raise ValueError("Sessions exceed the schedule window")
    ids = {task.id for task in result.tasks}
    if len(ids) != len(result.tasks) or not ids.issubset({item["id"] for item in options}):
        raise ValueError("Invalid task selection")
    return result.tasks

