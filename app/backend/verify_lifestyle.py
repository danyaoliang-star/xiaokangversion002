"""Verify report evidence, privacy and atomic lifestyle-plan confirmation."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest.mock import patch

import verify as fixture
from backend.main import app, engine, Session, Observation, Plan, HealthMemory, ReportTrash
from backend.lifestyle import lifestyle_actions
from fastapi.testclient import TestClient
from sqlalchemy import select


class LifestyleTests(unittest.TestCase):
    def setUp(self):
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        self.client.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'})
        self.member = self.client.post('/api/v1/members', json={'name': '生活建议测试', 'relation': '测试', 'birthday': '1980-01-01'}).json()['id']
        self.base = f'/api/v1/members/{self.member}'
        self.report = self.client.post(self.base + '/reports', files={'file': ('test.png', b'\x89PNG\r\n\x1a\nlifestyle', 'image/png')}).json()['id']
        self.observation = self.client.post(self.base + '/observations', json={'code': 'ldl', 'value': 4.5,
            'ref_high': 3.4, 'measured_at': '2026-01-01T08:00', 'condition': '空腹', 'report_id': self.report}).json()['id']
        self.body = {'report_ids': [self.report], 'readiness': 'comfortable'}

    def tearDown(self):
        self.context.__exit__(None, None, None)

    def draft(self, **changes):
        result = self.client.post(self.base + '/lifestyle', json={**self.body, **changes})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_evidence_links_and_draft_does_not_create_plans(self):
        result = self.draft()
        actions = {item['id']: item for item in result['actions']}
        self.assertIn('fat_swap', actions)
        self.assertIn('walk', actions)
        self.assertEqual(actions['fat_swap']['evidence_ids'], [self.observation])
        self.assertEqual(result['evidence'][0]['report_id'], self.report)
        self.assertEqual(self.client.get(self.base + '/plans').json(), [])
        self.assertEqual(self.draft()['id'], result['id'])
        context = self.client.get(self.base + '/lifestyle').json()
        self.assertEqual(context['reports'][0]['confirmed_count'], 1)

    def test_unconfirmed_or_trashed_reports_and_permissions(self):
        empty = self.client.post(self.base + '/reports', files={'file': ('empty.png', b'\x89PNG\r\n\x1a\nempty', 'image/png')}).json()['id']
        self.assertEqual(self.client.post(self.base + '/lifestyle', json={'report_ids': [empty]}).status_code, 422)
        with TestClient(app) as family:
            family.post('/api/v1/sessions', json={'username': 'family', 'password': 'Health2026!'})
            self.assertEqual(family.get(self.base + '/lifestyle').status_code, 403)
            self.client.post(self.base + '/grants', json={'username': 'family', 'scope': 'read'})
            self.assertEqual(family.get(self.base + '/lifestyle').status_code, 200)
            self.assertEqual(family.post(self.base + '/lifestyle', json=self.body).status_code, 403)
        self.client.delete(self.base + f'/reports/{self.report}')
        self.assertEqual(self.client.post(self.base + '/lifestyle', json=self.body).status_code, 404)

    def test_model_has_only_permitted_memories_and_validated_actions(self):
        for content, allowed in [('private-allergy', False), ('allowed-preference', True)]:
            with patch('backend.main.model_configuration', return_value=('test', 'test-model', 'https://example.test/v1')):
                saved = self.client.post(self.base + '/memories', json={'content': content, 'confirmed': True}).json()['item']
            if allowed:
                with Session(engine) as db:
                    db.get(HealthMemory, saved['id']).model_base = 'https://example.test/v1'
                    db.commit()
        with patch('backend.main.model_configuration', return_value=('test', 'test-model', 'https://example.test/v1')), patch(
            'backend.main.model_reply', return_value='{"actions":["fat_swap"]}') as model:
            result = self.draft(use_model=True, destination='https://example.test/v1')
            payload = json.loads(model.call_args.args[2])
            self.assertEqual([row['content'] for row in payload['memories']], ['allowed-preference'])
            self.assertNotIn('name', payload)
            self.assertEqual(result['mode'], 'model')
            model.return_value = '{"actions":["start_medication"]}'
            invalid = self.client.post(self.base + '/lifestyle', json={**self.body, 'readiness': 'unsure', 'use_model': True, 'destination': 'https://example.test/v1'})
            self.assertEqual(invalid.status_code, 502)
            wrong = self.client.post(self.base + '/lifestyle', json={**self.body, 'use_model': True, 'destination': 'https://other.test'})
            self.assertEqual(wrong.status_code, 409)

    def test_atomic_confirmation_and_no_health_values_in_supervision(self):
        result = self.draft()
        url = self.base + f"/lifestyle/{result['id']}/confirm"
        body = {'action_ids': ['fat_swap', 'walk'], 'start': str(date.today())}
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.client.post(url, json=body), range(2)))
        self.assertTrue(all(row.status_code == 200 for row in responses), [row.text for row in responses])
        self.assertEqual(responses[0].json()['plan_ids'], responses[1].json()['plan_ids'])
        plans = self.client.get(self.base + '/plans').json()
        self.assertEqual(len(plans), 2)
        self.assertTrue(all('4.5' not in row['note'] and 'mmol/L' not in row['note'] for row in plans))
        self.assertEqual(self.client.post('/api/v1/members/2' + f"/lifestyle/{result['id']}/confirm", json=body).status_code, 404)

    def test_changed_records_block_confirmation(self):
        result = self.draft()
        with Session(engine) as db:
            db.get(Observation, self.observation).value = 2.5
            db.commit()
        response = self.client.post(self.base + f"/lifestyle/{result['id']}/confirm", json={'action_ids': ['fat_swap'], 'start': str(date.today())})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get(self.base + '/plans').json(), [])

    def test_future_and_legacy_invalid_values_are_excluded(self):
        with Session(engine) as db:
            db.add_all([Observation(member_id=self.member, report_id=self.report, code='ldl', value=9,
                                    measured_at='2099-01-01', condition='空腹'),
                        Observation(member_id=self.member, report_id=self.report, code='ldl', value=None,
                                    measured_at='2025-01-01', condition='空腹')])
            db.commit()
        result = self.draft()
        self.assertEqual([row['id'] for row in result['evidence']], [self.observation])

    def test_exercise_and_special_health_boundaries(self):
        def actions(rows, **kwargs):
            return lifestyle_actions(rows, kwargs.get('adult', True), kwargs.get('readiness', 'comfortable'), kwargs.get('special', False), kwargs.get('memories', []))[0]
        row = {'id': 1, 'code': 'sbp', 'value': 190, 'ref_low': None, 'ref_high': 140}
        self.assertNotIn('walk', [item['id'] for item in actions([row])])
        low_glucose = {**row, 'code': 'fbg', 'value': 3, 'ref_low': 3.9, 'ref_high': 6.1}
        self.assertNotIn('walk', [item['id'] for item in actions([low_glucose])])
        for options in [dict(adult=False), dict(readiness='limited'), dict(special=True), dict(memories=[{'content': '透析治疗'}])]:
            self.assertNotIn('walk', [item['id'] for item in actions([], **options)])
        high_hdl = {**row, 'code': 'hdl', 'value': 2, 'ref_high': 1.8}
        self.assertNotIn('fat_swap', [item['id'] for item in actions([high_hdl])])


if __name__ == '__main__':
    try:
        result = unittest.main(exit=False)
    finally:
        engine.dispose()
        fixture.temporary.cleanup()
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
