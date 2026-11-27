"""Health consent, data isolation, replacement and revocation using a disposable database."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone

temporary = tempfile.TemporaryDirectory()
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(temporary.name) / 'health.db')
os.environ['DATA_DIR'] = str(Path(temporary.name) / 'files')
os.environ['OCR_WORKER'] = '0'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.main import app, engine

PROVIDER = os.environ.get('HEALTH_TEST_PROVIDER', 'apple')
POLICY = '2026-11-16' if PROVIDER == 'apple' else '2026-11-17'


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        self.client.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'})
        self.member = self.client.post('/api/v1/members', json={
            'name': '健康接入测试', 'relation': '本人', 'birthday': '2000-01-01'}).json()['id']
        self.base = f'/api/v1/members/{self.member}/{PROVIDER}-health'

    def tearDown(self):
        self.client.delete(self.base)
        self.context.__exit__(None, None, None)

    def consent(self, scopes=None):
        response = self.client.put(self.base, json={
            'consent': True, 'is_self': True, 'scopes': scopes or ['steps', 'heartRate'], 'policy_version': POLICY})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def payload(self, consent_id):
        today = datetime.now(timezone.utc).date()
        return {'consent_id': consent_id, 'window_start': str(today - timedelta(days=6)),
                'window_end': str(today), 'timezone': 'Asia/Shanghai',
                'records': [{'code': 'steps', 'day': str(today), 'value': 1128},
                            {'code': 'heartRate', 'day': str(today), 'value': 72}]}

    def test_explicit_consent_and_self_binding(self):
        state = self.client.get(self.base).json()
        self.assertFalse(state['active'])
        self.assertEqual(state['records'], [])
        for field in ['consent', 'is_self']:
            body = dict(consent=True, is_self=True, scopes=['steps'], policy_version=POLICY)
            body[field] = False
            self.assertEqual(self.client.put(self.base, json=body).status_code, 422)
        self.assertEqual(self.client.put(f'/api/v1/members/1/{PROVIDER}-health', json={
            'consent': True, 'is_self': True, 'scopes': ['steps'], 'policy_version': POLICY}).status_code, 403)
        body = self.payload('invalid-before-consent-12345')
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 409)

    def test_snapshot_replacement_empty_readings_and_persistence(self):
        body = self.payload(self.consent()['consent_id'])
        for _ in range(2):
            response = self.client.post(self.base + '/sync', json=body)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(response.json()['records']), 2)
        with TestClient(app) as restarted:
            restarted.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'})
            self.assertEqual(len(restarted.get(self.base).json()['records']), 2)
        body['records'] = []
        response = self.client.post(self.base + '/sync', json=body)
        self.assertEqual(response.json()['records'], [])
        self.assertTrue(response.json()['last_synced_at'])

    def test_scope_validation_and_transaction_rollback(self):
        body = self.payload(self.consent(['steps'])['consent_id'])
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 422)
        self.assertIsNone(self.client.get(self.base).json()['last_synced_at'])
        body['records'] = body['records'][:1]
        body['records'][0]['value'] = 0
        self.assertEqual(self.client.post(self.base + '/sync', json=body).json()['records'][0]['value'], 0)
        body['records'] *= 2
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 422)
        body['records'] = body['records'][:1]
        for bad_value in [-1, 99999999]:
            body['records'][0]['value'] = bad_value
            self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 422)
        body['records'][0]['value'] = 12
        body['records'][0]['day'] = '2001-01-01'
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 422)
        body['window_start'] = '2001-01-01'
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 422)
        self.assertEqual(self.client.get(self.base).json()['records'][0]['value'], 0)

    def test_revoke_invalidates_inflight_and_reconnect_tokens(self):
        body = self.payload(self.consent()['consent_id'])
        self.client.post(self.base + '/sync', json=body)
        self.assertEqual(self.client.delete(self.base).status_code, 200)
        self.assertEqual(self.client.get(self.base).json()['records'], [])
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 409)
        newer = self.consent(['steps'])
        self.assertNotEqual(newer['consent_id'], body['consent_id'])
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 409)

    def test_family_read_write_grants_do_not_share_healthkit(self):
        body = self.payload(self.consent()['consent_id'])
        self.client.post(self.base + '/sync', json=body)
        for scope in ['read', 'write']:
            self.client.post(f'/api/v1/members/{self.member}/grants', json={'username': 'family', 'scope': scope})
        with TestClient(app) as family:
            family.post('/api/v1/sessions', json={'username': 'family', 'password': 'Health2026!'})
            state = family.get(self.base).json()
            self.assertFalse(state['active'])
            self.assertFalse(state['can_connect'])
            self.assertEqual(state['records'], [])
            self.assertIsNone(state['consent_id'])
            self.assertEqual(family.post(self.base + '/sync', json=body).status_code, 403)
            self.assertEqual(family.delete(self.base).status_code, 403)

    def test_one_profile_binding_and_scope_reduction(self):
        body = self.payload(self.consent()['consent_id'])
        self.client.post(self.base + '/sync', json=body)
        reduced = self.consent(['steps'])
        self.assertEqual([r['code'] for r in reduced['records']], ['steps'])
        self.assertEqual(self.client.post(self.base + '/sync', json=body).status_code, 409)
        other = self.client.post('/api/v1/members', json={'name': '另一本人', 'relation': '本人', 'birthday': '2000-01-01'}).json()['id']
        self.assertEqual(self.client.put(f'/api/v1/members/{other}/{PROVIDER}-health', json={
            'consent': True, 'is_self': True, 'scopes': ['steps'], 'policy_version': POLICY}).status_code, 409)


if __name__ == '__main__':
    try:
        result = unittest.main(exit=False)
    finally:
        engine.dispose()
        temporary.cleanup()
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
