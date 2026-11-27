"""Verify goal revisions, date reminders and member-scoped care permissions."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date

temporary = tempfile.TemporaryDirectory()
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(temporary.name) / 'care.db')
os.environ['DATA_DIR'] = str(Path(temporary.name) / 'files')
os.environ['OCR_WORKER'] = '0'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.main import app, engine


class CareTests(unittest.TestCase):
    def setUp(self):
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        self.client.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'})
        self.member = self.client.post('/api/v1/members', json={
            'name': '目标与复查测试', 'relation': '本人', 'birthday': '1990-01-01'}).json()['id']
        self.base = f'/api/v1/members/{self.member}/care'

    def tearDown(self):
        self.context.__exit__(None, None, None)

    def goal(self, **values):
        return dict(code='ldl', low=None, high=2.5, condition='空腹', source='模拟门诊医嘱',
                    goal_date='2025-01-01', **values)

    def test_goal_validation_and_latest_matching_record(self):
        bad = self.goal()
        bad.update(low=4, high=2)
        self.assertEqual(self.client.post(self.base + '/goals', json=bad).status_code, 422)
        bad.update(low=None, high=None)
        self.assertEqual(self.client.post(self.base + '/goals', json=bad).status_code, 422)
        bad.update(high=2.5, source='   ')
        self.assertEqual(self.client.post(self.base + '/goals', json=bad).status_code, 422)
        self.assertEqual(self.client.post(self.base + '/goals', json=self.goal()).status_code, 200)
        for value, day, condition in [(3, '2024-12-31T08:00', '空腹'), (2, '2025-01-10T08:00', '空腹'),
                                       (5, '2025-01-11T08:00', '餐后')]:
            self.client.post(f'/api/v1/members/{self.member}/observations', json={
                'code': 'ldl', 'value': value, 'measured_at': day, 'condition': condition})
        result = self.client.get(self.base).json()['goals'][0]
        self.assertEqual(result['latest']['value'], 2)
        self.assertEqual(result['comparison'], 'within')

    def test_revision_conflict_and_member_isolation(self):
        row = self.client.post(self.base + '/goals', json=self.goal()).json()
        body = {**self.goal(), 'high': 2, 'revision': row['revision']}
        url = self.base + f"/goals/{row['id']}"
        self.assertEqual(self.client.put(url, json=body).status_code, 200)
        self.assertEqual(self.client.put(url, json=body).status_code, 409)
        self.assertEqual(self.client.get(self.base).json()['goals'][0]['high'], 2)
        other = self.client.post('/api/v1/members', json={'name': '另一成员', 'relation': '家人', 'birthday': '1991-01-01'}).json()['id']
        self.assertEqual(self.client.put(f'/api/v1/members/{other}/care/goals/{row["id"]}', json={**body, 'revision': 2}).status_code, 404)
        with TestClient(app) as restarted:
            restarted.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'})
            self.assertEqual(restarted.get(self.base).json()['goals'][0]['high'], 2)

    def test_followup_reminders_complete_and_reopen(self):
        with patch('backend.main.care_today', return_value=date(2025, 2, 10)):
            created = []
            for day in ['2025-02-09', '2025-02-10', '2025-02-17', '2025-02-18']:
                created.append(self.client.post(self.base + '/followups', json={'title': '复查', 'due_date': day}).json())
            data = self.client.get(self.base).json()
            self.assertEqual([item['urgency'] for item in data['reminders']], ['overdue', 'today', 'upcoming'])
            row = created[0]
            body = {'title': row['title'], 'due_date': row['due_date'], 'state': 'done', 'revision': row['revision']}
            url = self.base + f"/followups/{row['id']}"
            result = self.client.put(url, json=body).json()
            self.assertTrue(result['completed_at'])
            self.assertEqual(len(self.client.get(self.base).json()['reminders']), 2)
            self.assertEqual(self.client.put(url, json=body).status_code, 409)
            body.update(state='pending', revision=result['revision'])
            self.assertIsNone(self.client.put(url, json=body).json()['completed_at'])
            self.assertEqual(len(self.client.get(self.base).json()['reminders']), 3)

    def test_read_and_write_grants_are_checked_independently(self):
        grants = f'/api/v1/members/{self.member}/grants'
        with TestClient(app) as family:
            family.post('/api/v1/sessions', json={'username': 'family', 'password': 'Health2026!'})
            self.assertEqual(family.get(self.base).status_code, 403)
            self.client.post(grants, json={'username': 'family', 'scope': 'read'})
            read = next(row for row in self.client.get(grants).json() if row['scope'] == 'read')
            self.assertEqual(family.get(self.base).status_code, 200)
            self.assertFalse(family.get(self.base).json()['can_write'])
            self.assertEqual(family.post(self.base + '/goals', json=self.goal()).status_code, 403)
            self.client.post(grants, json={'username': 'family', 'scope': 'write'})
            self.assertTrue(family.get(self.base).json()['can_write'])
            self.assertEqual(family.post(self.base + '/goals', json=self.goal()).status_code, 200)
            self.client.delete(grants + f"/{read['id']}")
            self.assertEqual(family.get(self.base).status_code, 403)


if __name__ == '__main__':
    try:
        result = unittest.main(exit=False)
    finally:
        engine.dispose()
        temporary.cleanup()
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
