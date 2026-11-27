"""Verify weekly statistics, member scopes, and transactional draft confirmation."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest.mock import patch

import verify as fixture
from backend.main import Checkin, Plan, Session, app, engine, archive_answer
from fastapi.testclient import TestClient
from sqlalchemy import select


class WeeklyWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        self.client.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'})
        self.member = self.client.post('/api/v1/members', json={
            'name': '周报模拟成员', 'relation': '测试', 'birthday': '2000-01-01'}).json()['id']
        self.base = f'/api/v1/members/{self.member}/plan-weekly'
        self.clock = patch('backend.main.weekly_today', return_value=date(2025, 11, 19))
        self.clock.start()
        self.plan = self.client.post(f'/api/v1/members/{self.member}/plans', json={
            'title': '周报散步', 'kind': '运动', 'start': '2025-11-17', 'end': '2025-11-21', 'note': '按自己的安排执行',
        }).json()['id']
        with Session(engine) as db:
            db.add_all([Checkin(plan_id=self.plan, day=day, state=state) for day, state in [
                ('2025-11-17', '完成'), ('2025-11-18', '未完成'), ('2025-11-21', '完成')]])
            db.commit()

    def tearDown(self):
        self.clock.stop()
        self.context.__exit__(None, None, None)

    def get_report(self):
        result = self.client.get(self.base + '?week=2025-11-17')
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_elapsed_days_and_evidence_exclude_future(self):
        report = self.get_report()
        self.assertEqual(report['totals'], dict(total=3, scheduled=5, done=1, missed=1, blank=1, rate=33))
        self.assertEqual(len(report['plans'][0]['logs']), 2)
        self.assertEqual(report['plans'][0]['id'], self.plan)
        self.assertTrue(all(log['id'] for log in report['plans'][0]['logs']))
        future = self.client.get(self.base + '?week=2025-11-24').json()
        self.assertEqual(future['totals']['total'], 0)
        self.assertIsNone(future['totals']['rate'])
        self.assertEqual(self.client.get(self.base + '?week=2025-11-18').status_code, 422)

    def test_checkin_and_archive_answer_use_same_beijing_day(self):
        logs = f'/api/v1/members/{self.member}/plans/{self.plan}/logs'
        self.assertEqual(self.client.put(logs + '/2025-11-19', json={'state': '完成'}).status_code, 200)
        self.assertEqual(self.client.put(logs + '/2025-11-20', json={'state': '完成'}).status_code, 422)
        plans = self.client.get(f'/api/v1/members/{self.member}/plans').json()
        answer = archive_answer('今日计划', [], plans)
        self.assertIn('2025-11-19', answer)
        self.assertIn('周报散步：完成', answer)

    def test_draft_confirm_is_idempotent_and_concurrent(self):
        draft = self.client.post(self.base + '/drafts', json={'week': '2025-11-17'}).json()
        repeat = self.client.post(self.base + '/drafts', json={'week': '2025-11-17'}).json()
        self.assertEqual(repeat['id'], draft['id'])
        with Session(engine) as db:
            self.assertEqual(len(list(db.scalars(select(Plan).where(Plan.member_id == self.member)))), 1)
        item = {**draft['items'][0], 'title': '下周小目标'}
        url = self.base + f"/drafts/{draft['id']}"
        saved = self.client.put(url, json={'revision': draft['revision'], 'items': [item]}).json()
        self.assertEqual(self.client.put(url, json={'revision': draft['revision'], 'items': [item]}).status_code, 409)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.client.post(url + '/confirm', json={'revision': saved['revision']}), range(2)))
        self.assertTrue(all(result.status_code == 200 for result in results), [result.text for result in results])
        self.assertEqual(results[0].json()['confirmed_plan_ids'], results[1].json()['confirmed_plan_ids'])
        with Session(engine) as db:
            plans = list(db.scalars(select(Plan).where(Plan.member_id == self.member)))
            self.assertEqual(len(plans), 2)
            self.assertEqual(plans[-1].title, '下周小目标')
        with TestClient(app) as restarted:
            restarted.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'})
            self.assertEqual(restarted.get(self.base + '?week=2025-11-17').json()['draft']['state'], 'confirmed')

    def test_scope_revocation_and_cross_member_draft(self):
        draft = self.client.post(self.base + '/drafts', json={'week': '2025-11-17'}).json()
        other = self.client.post('/api/v1/members', json={'name': '另一成员', 'relation': '测试', 'birthday': '2000-01-01'}).json()['id']
        self.assertEqual(self.client.post(f"/api/v1/members/{other}/plan-weekly/drafts/{draft['id']}/confirm",
                                         json={'revision': draft['revision']}).status_code, 404)
        grants = f'/api/v1/members/{self.member}/grants'
        self.client.post(grants, json={'username': 'family', 'scope': 'supervise'})
        with TestClient(app) as family:
            family.post('/api/v1/sessions', json={'username': 'family', 'password': 'Health2026!'})
            self.assertEqual(family.get(self.base + '?week=2025-11-17').status_code, 200)
            self.assertEqual(family.post(self.base + '/drafts', json={'week': '2025-11-17'}).status_code, 403)
            grant = next(row for row in self.client.get(grants).json() if row['scope'] == 'supervise')
            self.client.delete(grants + '/' + str(grant['id']))
            self.assertEqual(family.get(self.base + '?week=2025-11-17').status_code, 403)

    def test_ai_validation_and_stale_detection(self):
        with patch('backend.main.model_configuration', return_value=('test', 'model-test', 'https://example.test/v1')), patch(
            'backend.main.model_reply', return_value=json.dumps({'suggestions': [{'plan_id': self.plan, 'action': 'fill'}]})) as model:
            self.assertEqual(self.client.post(self.base + '/ai', json={'week': '2025-11-17'}).status_code, 409)
            model.assert_not_called()
            consent = {'week': '2025-11-17', 'consent': True, 'destination': 'https://example.test/v1'}
            result = self.client.post(self.base + '/ai', json=consent)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()['ai']['suggestions'][0]['action'], 'fill')
            payload = json.loads(model.call_args.args[2])
            self.assertNotIn('note', payload['plans'][0])
            self.assertNotIn('member_id', payload['plans'][0])
            model.return_value = '{"suggestions":[{"plan_id":99999,"action":"continue"}]}'
            self.assertEqual(self.client.post(self.base + '/ai', json=consent).status_code, 502)
            self.assertEqual(len(self.get_report()['ai']['suggestions']), 1)
            with Session(engine) as db:
                db.add(Checkin(plan_id=self.plan, day='2025-11-19', state='完成'))
                db.commit()
            report = self.get_report()
            self.assertTrue(report['ai']['stale'])
            self.assertEqual(report['ai']['suggestions'], [])
            self.assertEqual(report['totals']['done'], 2)

    def test_adjust_existing_week_preserves_history_and_tail(self):
        with Session(engine) as db:
            source = db.get(Plan, self.plan)
            source.end = '2025-12-10'
            source.input_mode = 'number'
            source.target_amount = 30
            source.target_unit = '分钟'
            db.commit()
        draft = self.client.post(self.base + '/drafts', json={'week': '2025-11-17', 'adjust_existing': True}).json()
        item = {**draft['items'][0], 'weekdays': 21, 'target_amount': 15}
        url = self.base + f"/drafts/{draft['id']}"
        saved = self.client.put(url, json={'revision': draft['revision'], 'items': [item]}).json()
        body = {'revision': saved['revision']}
        confirmed = self.client.post(url + '/confirm', json=body).json()
        self.assertEqual(self.client.post(url + '/confirm', json=body).json(), confirmed)
        self.assertEqual(self.get_report()['totals']['done'], 1)
        with Session(engine) as db:
            rows = list(db.scalars(select(Plan).where(Plan.member_id == self.member).order_by(Plan.start)))
            self.assertEqual([(r.start, r.end, r.target_amount) for r in rows], [
                ('2025-11-17','2025-11-23',30), ('2025-11-24','2025-11-30',15), ('2025-12-01','2025-12-10',30)])
            self.assertEqual(rows[1].weekdays, 21)

    def test_ai_adjustment_is_previewed_before_atomic_confirmation(self):
        with Session(engine) as db:
            source = db.get(Plan, self.plan)
            source.input_mode, source.target_amount, source.target_unit = 'number', 30, '分钟'
            db.commit()
        consent = {'week': '2025-11-17', 'consent': True, 'destination': 'https://example.test'}
        suggestion = {'plan_id': self.plan, 'action': 'simplify',
                      'adjustment': {'weekly_days': 3, 'target_amount': 15, 'time': 'evening'}}
        with patch('backend.main.model_configuration', return_value=('test', 'test', consent['destination'])), patch(
                'backend.main.model_reply', return_value=json.dumps({'suggestions': [suggestion]})) as provider:
            response = self.client.post(self.base + '/ai', json=consent)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn('manual_indicators', json.loads(provider.call_args.args[2]))
            suggestion['adjustment']['target_amount'] = 60
            provider.return_value = json.dumps({'suggestions': [suggestion]})
            self.assertEqual(self.client.post(self.base + '/ai', json=consent).status_code, 502)
        draft = self.client.post(self.base + '/drafts', json={'week': consent['week']}).json()
        item = draft['items'][0]
        self.assertEqual((item['weekdays'].bit_count(), item['target_amount'], item['reminder_time']), (3, 15, '19:00'))
        self.assertEqual(len(self.get_report()['plans']), 1)
        url = self.base + f"/drafts/{draft['id']}/confirm"
        body = {'revision': draft['revision'], 'items': [{**item, 'title': '我的调整'}]}
        result = self.client.post(url, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.post(url, json=body).json(), result.json())
        with Session(engine) as db:
            self.assertEqual(db.get(Plan, result.json()['confirmed_plan_ids'][0]).title, '我的调整')
            self.assertEqual(db.get(Plan, self.plan).target_amount, 30)

    def test_running_plan_is_not_duplicated_by_draft(self):
        with Session(engine) as db:
            db.get(Plan, self.plan).end = '2025-12-31'
            db.commit()
        self.assertEqual(self.client.post(self.base + '/drafts', json={'week': '2025-11-17'}).status_code, 422)


if __name__ == '__main__':
    try:
        result = unittest.main(exit=False)
    finally:
        engine.dispose()
        fixture.temporary.cleanup()
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
