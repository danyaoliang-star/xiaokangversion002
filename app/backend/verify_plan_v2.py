"""Regression coverage for V2 dates, upgrades and draft confirmation."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from tempfile import TemporaryDirectory
from unittest.mock import patch

import verify  # Isolated database configuration
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text

from backend.main import Checkin, Plan, ReportConfirmation, Session, app, engine
from backend.plan_execution import migrate_plan_execution


class PlanV2Tests(unittest.TestCase):
    def setUp(self):
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        self.client.post("/api/v1/sessions", json={"username": "demo", "password": "Health2026!"})
        self.member = self.create_member()
        self.root = f"/api/v1/members/{self.member}"
        self.clock = patch("backend.main.weekly_today", return_value=date(2026, 11, 25))
        self.today = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.addCleanup(self.context.__exit__, None, None, None)

    def create_member(self):
        return self.client.post("/api/v1/members", json={
            "name": "V2测试成员", "relation": "家人", "birthday": "1990-01-01",
        }).json()["id"]

    def create_plan(self, start="2026-11-23", end="2026-11-29"):
        response = self.client.post(self.root + "/plans", json={
            "title": "日常散步", "kind": "运动", "start": start, "end": end,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return self.root + "/plans/" + str(response.json()["id"])

    def test_history_and_midweek_totals(self):
        url = self.create_plan() + "/logs/"
        logs = [("2026-11-23", {"state": "完成"}), ("2026-11-24", {"state": "部分完成", "amount": 10, "unit": "分钟", "note": "工作较晚"})]
        for day, data in logs:
            self.assertEqual(self.client.put(url + day, json=data).status_code, 200)
        for day in ("2026-11-22", "2026-11-26", "2026-11-30"):
            self.assertEqual(self.client.put(url + day, json={"state": "完成"}).status_code, 422)
        week = self.client.get(self.root + "/plan-weekly?week=2026-11-23").json()
        self.assertEqual(week["execution"], dict(total=3, scheduled=7, done=1, partial=1, missed=0,
                                                 skipped=0, blank=1, rate=33, progress=29,
                                                 goal_met=0, goal_assessed=0, goal_rate=None, recorded=2, record_rate=67))
        self.assertEqual([item["total"] for item in week["daily"]], [1, 1, 1, 0, 0, 0, 0])
        self.assertEqual(week["reasons"][0]["note"], "工作较晚")
        self.assertEqual(week["categories"][0]["partial"], 1)
        path = url + "2026-11-24"
        changed = self.client.put(path, json={"state": "跳过", "amount": None, "revision": 1}).json()
        history = self.client.get(path + "/history").json()
        self.assertEqual([row["state"] for row in history], ["跳过", "部分完成"])
        self.assertEqual(history[1]["amount"], 10)
        self.assertEqual(changed["submitted_at"], history[1]["submitted_at"])
        self.assertEqual(changed["day"], "2026-11-24")
        self.assertEqual(self.client.put(path, json={"state": "完成", "revision": 1}).status_code, 409)
        other = self.create_member()
        self.assertEqual(self.client.get(path.replace(self.root, f"/api/v1/members/{other}") + "/history").status_code, 404)

    def test_lifecycle_preserves_history(self):
        path = self.create_plan()
        history = path + "/logs/2026-11-24"
        self.assertEqual(self.client.put(history, json={"state": "已完成"}).status_code, 200)
        for action, revision in (("pause", 1), ("resume", 2), ("end", 3), ("archive", 4)):
            response = self.client.post(path + "/lifecycle", json={"action": action, "revision": revision})
            self.assertEqual(response.status_code, 200, response.text)
            if action in ("pause", "end"):
                self.assertEqual(self.client.put(path + "/logs/2026-11-25", json={"state": "完成"}).status_code, 422)
            if action == "pause":
                self.today.return_value = date(2026, 11, 26)
        result = self.client.get(self.root + "/plans").json()[0]
        self.assertEqual(result["status"], "archived")
        self.assertEqual(result["statistics"]["scheduled"], 2)
        self.assertEqual(self.client.put(history, json={"state": "未完成"}).status_code, 200)
        self.assertEqual(self.client.get(history + "/history").json()[1]["state"], "完成")

    def test_wizard_rejects_bad_model_output_then_confirms_once(self):
        path = self.root + "/plan-wizard/drafts"
        payload = {"goal": "日常活动", "ability": "comfortable", "restricted": True, "preference": "evening",
                   "destination": "https://example.test", "request_key": "1111111111111111"}
        with patch("backend.main.model_configuration", return_value=("secret", "test", "https://example.test")):
            with patch("backend.main.model_reply", return_value='{"tasks":[{"id":"easy_walk","days":7}]}'):
                self.assertEqual(self.client.post(path, json=payload).status_code, 502)
            with patch("backend.main.httpx.Client") as provider:
                provider.return_value.__enter__.return_value.post.side_effect = httpx.ReadTimeout("timeout")
                response = self.client.post(path, json=payload)
                self.assertEqual(response.status_code, 502)
                self.assertIn("模型", response.json()["detail"])
            with patch("backend.main.model_reply", return_value='{"tasks":[{"id":"activity_log","days":3}]}'):
                response = self.client.post(path, json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                draft = response.json()
        self.assertEqual(self.client.get(self.root + "/plans").json(), [])
        url = path + f"/{draft['id']}/confirm"
        item = {key: draft["tasks"][0][key] for key in ("id", "start", "end")}
        self.assertEqual(self.client.post(url, json={"items": [{**item, "start": "2026-11-20"}]}).status_code, 422)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.client.post(url, json={"items": [item]}), range(2)))
        self.assertTrue(all(result.status_code == 200 for result in results), [result.text for result in results])
        self.assertEqual(results[0].json()["plan_ids"], results[1].json()["plan_ids"])
        with Session(engine) as db:
            self.assertEqual(len(list(db.scalars(select(Plan).where(Plan.member_id == self.member)))), 1)
        other = self.create_member()
        self.assertEqual(self.client.post(url.replace(self.root, f"/api/v1/members/{other}"),
                                          json={"items": [item]}).status_code, 404)
        self.assertEqual(self.client.post(path, json={**payload, "report_ids": [999999]}).status_code, 409)

    def test_wizard_uses_only_selected_member_confirmed_sources(self):
        image = b"\x89PNG\r\n\x1a\nplan-v2"
        report = self.client.post(self.root + "/reports", files={"file": ("fixture.png", image, "image/png")}).json()["id"]
        selected = self.client.post(self.root + "/observations", json={
            "code": "ldl", "value": 3.5, "condition": "空腹", "report_id": report,
            "measured_at": "2026-11-20T08:00",
        }).json()["id"]
        manual = self.client.post(self.root + "/observations", json={
            "code": "weight", "value": 65, "condition": "晨起", "measured_at": "2026-11-24T08:00",
        }).json()["id"]
        path = self.root + "/plan-wizard/drafts"
        payload = {"goal": "饮食习惯", "ability": "unsure", "restricted": True, "preference": "morning",
                   "report_ids": [report], "use_model": False, "request_key": "2222222222222222"}
        self.assertEqual(self.client.post(path, json=payload).status_code, 422)
        with Session(engine) as db:
            db.add(ReportConfirmation(report_id=report, account_id=1, report_date="2026-11-20"))
            db.commit()
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        draft = response.json()
        self.assertEqual([row["id"] for row in draft["evidence"]], [selected])
        self.assertEqual(draft["tasks"][0]["evidence"], [selected])
        self.assertNotIn(manual, [row["id"] for row in draft["evidence"]])
        other = self.create_member()
        self.assertEqual(self.client.post(path.replace(self.root, f"/api/v1/members/{other}"),
                                          json=payload).status_code, 404)
        with TestClient(app) as family:
            family.post("/api/v1/sessions", json={"username": "family", "password": "Health2026!"})
            self.client.post(self.root + "/grants", json={"username": "family", "scope": "supervise"})
            self.assertEqual(family.post(path, json=payload).status_code, 403)

    def test_recorded_does_not_imply_goal_met(self):
        base = self.root + "/plans"
        plan = self.client.post(base, json={
            "title": "今天是否吃了蔬菜", "kind": "饮食", "start": "2026-11-23", "end": "2026-11-29",
            "input_mode": "yes_no", "weekdays": 5, "reminder_time": "08:30",
        }).json()
        path = f"{base}/{plan['id']}/logs/"
        self.assertEqual(self.client.put(path + "2026-11-24", json={"state": "完成", "answer": True}).status_code, 422)
        self.assertEqual(self.client.put(path + "2026-11-23", json={"state": "完成"}).status_code, 422)
        self.assertIs(self.client.put(path + "2026-11-23", json={"state": "完成", "answer": False}).json()["goal_met"], False)
        self.assertIs(self.client.put(path + "2026-11-25", json={"state": "完成", "answer": True}).json()["goal_met"], True)
        stats = self.client.get(self.root + "/plan-weekly?week=2026-11-23").json()["execution"]
        self.assertEqual((stats["record_rate"], stats["goal_rate"], stats["goal_assessed"]), (100, 50, 2))
        self.assertEqual(self.client.get(base).json()[0]["statistics"]["scheduled"], 2)

    def test_legacy_completion_flag_is_not_goal_evidence(self):
        path = self.create_plan()
        self.client.put(path + "/logs/2026-11-24", json={"state": "完成"})
        with Session(engine) as db:
            plan = db.get(Plan, int(path.split("/")[-1]))
            plan.input_mode = "completion"
            row = db.scalar(select(Checkin).where(Checkin.plan_id == plan.id))
            row.goal_met = True
            db.commit()
        listed = self.client.get(self.root + "/plans").json()[0]
        self.assertIsNone(listed["logs"][0]["goal_met"])
        self.assertIsNone(listed["statistics"]["goal_rate"])
        report = self.client.get(self.root + "/plan-weekly?week=2026-11-23").json()
        self.assertIsNone(report["execution"]["goal_rate"])
        self.assertIsNone(report["daily"][1]["goal_rate"])
        self.assertIsNone(self.client.get(path + "/logs/2026-11-24/history").json()[0]["goal_met"])

    def test_quick_undo_scope_revision_and_statistics(self):
        path = self.create_plan() + "/logs/2026-11-25"
        quick = {"state": "完成", "revision": 0, "quick_key": "a" * 20}
        first = self.client.put(path, json=quick).json()
        receipt = {"quick_key": quick["quick_key"], "submitted_at": first["submitted_at"]}
        self.assertIsNone(first["goal_met"])
        self.assertEqual(self.client.put(path, json={**quick, "quick_key": "b" * 20}).status_code, 409)
        self.assertEqual(self.client.post(path + "/undo", json=receipt).status_code, 200)
        self.assertEqual(self.client.get(self.root + "/plan-calendar?day=2026-11-25").json()["streak"], 0)
        second = self.client.put(path, json={**quick, "quick_key": "b" * 20}).json()
        self.assertEqual(self.client.post(path + "/undo", json=receipt).status_code, 409)
        self.client.put(path, json={"state": "部分完成", "revision": 1})
        self.assertEqual(self.client.post(path + "/undo", json={
            "quick_key": "b" * 20, "submitted_at": second["submitted_at"]}).status_code, 409)
        calendar = self.client.get(self.root + "/plan-calendar?day=2026-11-25").json()
        report = self.client.get(self.root + "/plan-weekly?week=2026-11-23").json()
        self.assertEqual(calendar["execution"], report["execution"])
        self.assertEqual(calendar["daily"], report["daily"])
        self.assertEqual(calendar["streak"], 1)
        self.assertEqual(report["execution"]["recorded"], 1)

    def test_manual_create_retry_and_pressure_pair(self):
        url = self.root + "/plans"
        data = {"title": "记录血压", "kind": "血压记录", "start": "2026-11-23", "end": "2026-12-01",
                "input_mode": "blood_pressure", "request_key": "p" * 16}
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.client.post(url, json=data), range(2)))
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(responses[0].json()["id"], responses[1].json()["id"])
        self.assertEqual(self.client.post(url, json={**data, "title": "新内容"}).status_code, 409)
        path = url + "/" + str(responses[0].json()["id"]) + "/logs/2026-11-24"
        self.assertEqual(self.client.put(path, json={"state": "完成", "systolic": 118}).status_code, 422)
        row = self.client.put(path, json={"state": "完成", "systolic": 118, "diastolic": 76}).json()
        self.assertEqual((row["systolic"], row["diastolic"], row["goal_met"]), (118, 76, None))
        other = path.replace(self.root, "/api/v1/members/" + str(self.create_member()))
        self.assertEqual(self.client.get(other + "/history").status_code, 404)
        self.assertEqual(self.client.put(path, json={"state": "跳过", "revision": 1}).json()["systolic"], None)

    def test_cycle_frequency_targets_and_user_authored_task(self):
        api = self.root + "/plan-wizard"
        sources = self.client.get(api + "/sources").json()
        self.assertFalse(sources["manual_available"])
        self.assertFalse(sources["plans_available"])
        payload = {"request_key": "w" * 16, "goal": "日常活动", "use_model": False, "ability": "unsure",
                   "restricted": True, "preference": "morning", "cycle_days": 28, "weekly_days": 3}
        draft = self.client.post(api + "/drafts", json=payload).json()
        task = draft["tasks"][0]
        self.assertEqual(task["end"], "2026-12-22")
        self.assertEqual(task["weekdays"].bit_count(), 3)
        selected = {k: task[k] for k in ("id", "start", "end", "weekdays")}
        confirm = api + "/drafts/" + str(draft["id"]) + "/confirm"
        response = self.client.post(confirm, json={"items": [{**selected, "target_amount": 10},
            {**selected, "id": "custom_walk", "custom_kind": "作息", "title": "回顾入睡时间"}]})
        self.assertEqual(response.status_code, 200, response.text)
        plans = self.client.get(self.root + "/plans").json()
        self.assertEqual(len(plans), 2)
        measured = next(row for row in plans if row["input_mode"] == "number")
        self.assertEqual((measured["target_amount"], measured["target_unit"]), (10, "分钟"))

    def test_legacy_sqlite_columns_upgrade_idempotently(self):
        with TemporaryDirectory() as folder:
            old_engine = create_engine("sqlite:///" + folder + "/old.db")
            try:
                with old_engine.begin() as conn:
                    conn.execute(text("CREATE TABLE plan (id INTEGER PRIMARY KEY, title VARCHAR(100), kind VARCHAR(20))"))
                    conn.execute(text("CREATE TABLE checkin (id INTEGER PRIMARY KEY, plan_id INTEGER, day VARCHAR(10), state VARCHAR(20))"))
                    conn.execute(text("INSERT INTO plan VALUES (1, 'legacy', '运动'), (2, '记录今天是否吃了蔬菜', '饮食')"))
                    conn.execute(text("INSERT INTO checkin VALUES (1, 1, '2026-11-20', '完成')"))
                migrate_plan_execution(old_engine)
                migrate_plan_execution(old_engine)
                with old_engine.connect() as conn:
                    self.assertEqual(conn.execute(text("SELECT title, revision, pauses FROM plan WHERE id = 1")).one(),
                                     ("legacy", 1, None))
                    self.assertEqual(conn.execute(text("SELECT input_mode FROM plan WHERE id = 2")).scalar(), "yes_no")
                    self.assertEqual(conn.execute(text("SELECT state, revision, submitted_at FROM checkin")).one(),
                                     ("完成", 1, None))
            finally:
                old_engine.dispose()


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        engine.dispose()

