"""Run health isolation/revocation checks for Android, including cross-platform consent."""
import os
import unittest

os.environ['HEALTH_TEST_PROVIDER'] = 'android'
import verify_apple_health as shared


class AndroidHealthTests(shared.HealthTests):
    def test_apple_and_android_consent_domains_are_independent(self):
        android = self.consent()
        apple_base = self.base.replace('/android-health', '/apple-health')
        apple = self.client.put(apple_base, json={
            'consent': True, 'is_self': True, 'scopes': ['steps', 'heartRate'],
            'policy_version': '2026-11-16'})
        self.assertEqual(apple.status_code, 200, apple.text)
        self.assertNotEqual(android['consent_id'], apple.json()['consent_id'])
        payload = self.payload(android['consent_id'])
        self.assertEqual(self.client.post(apple_base + '/sync', json=payload).status_code, 409)
        self.assertEqual(self.client.post(self.base + '/sync', json=payload).status_code, 200)
        self.assertEqual(self.client.get(apple_base).json()['records'], [])
        self.client.delete(apple_base)
        self.assertEqual(len(self.client.get(self.base).json()['records']), 2)
        self.assertEqual(self.client.put(self.base, json={
            'consent': True, 'is_self': True, 'scopes': ['steps'],
            'policy_version': '2026-11-16'}).status_code, 422)


if __name__ == '__main__':
    try:
        result = unittest.main(exit=False)
    finally:
        shared.engine.dispose()
        shared.temporary.cleanup()
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
