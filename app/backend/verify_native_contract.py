"""Exercise native app workflows and optionally export synthetic DTO fixtures for XCTest."""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
temporary = tempfile.TemporaryDirectory(dir=ROOT / '.runtime')
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(temporary.name) / 'native.db')
os.environ['DATA_DIR'] = str(Path(temporary.name) / 'files')
os.environ['OCR_WORKER'] = '0'
for name in ['OPENAI_API_KEY', 'OPENAI_MODEL', 'ASSISTANT_API_KEY', 'ASSISTANT_MODEL']:
    os.environ.pop(name, None)
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient
from backend.main import app, engine, weekly_today


def check(response):
    assert response.status_code == 200, (response.request.method, response.request.url.path, response.status_code, response.text[:300])
    return response.json()


def verify():
    fixture = {}
    today = weekly_today()
    with TestClient(app) as client:
        assert client.get('/api/v1/members').status_code == 401
        fixture['account'] = check(client.post('/api/v1/sessions', json={'username': 'demo', 'password': 'Health2026!'}))
        member = check(client.post('/api/v1/members', json={'name': '原生接口测试', 'relation': '本人', 'birthday': '2000-01-01', 'note': '合成测试资料'}))
        identifier = member['id']
        base = f'/api/v1/members/{identifier}'
        fixture['member'] = next(row for row in check(client.get('/api/v1/members')) if row['id'] == identifier)
        fixture['catalog'] = check(client.get('/api/v1/catalog'))
        raw_file = b'\x89PNG\r\n\x1a\nsynthetic-native-report'
        report = check(client.post(base + '/reports', files={'file': ('native.png', raw_file, 'image/png')}))
        fixture['report'] = report
        assert client.get(base + f"/reports/{report['id']}/file").content == raw_file
        review = check(client.get(base + f"/reports/{report['id']}/review"))
        # Skip the asynchronous OCR in this contract test and verify the manual-confirmation API.
        from backend.main import Session, ReportArchive
        with Session(engine) as db:
            archive = db.get(ReportArchive, report['id'])
            archive.ocr_status = 'done'
            db.commit()
        fixture['review'] = check(client.get(base + f"/reports/{report['id']}/review"))
        confirmation = check(client.post(base + f"/reports/{report['id']}/confirm", json={
            'revision': review['revision'], 'report_date': str(today), 'confirmed': True,
            'items': [{'code': 'ldl', 'value': 3.8, 'unit': 'mmol/L', 'condition': '空腹', 'ref_low': None, 'ref_high': 3.4, 'source_index': None}]}))
        fixture['confirmed_review'] = check(client.get(base + f"/reports/{report['id']}/review"))
        fixture['observations'] = check(client.get(base + '/observations'))
        assert len(fixture['observations']) == 1
        check(client.post(base + '/care/goals', json={'code': 'ldl', 'low': None, 'high': 2.6, 'condition': '空腹', 'source': '模拟医嘱', 'goal_date': str(today)}))
        check(client.post(base + '/care/followups', json={'title': '模拟复查', 'due_date': str(today + timedelta(days=3)), 'note': '测试事项'}))
        fixture['care'] = check(client.get(base + '/care'))
        assert fixture['care']['goals'][0]['latest']['value'] == 3.8
        plan = check(client.post(base + '/plans', json={'title': '测试散步', 'kind': '运动', 'start': str(today), 'end': str(today + timedelta(days=6)), 'note': '模拟安排'}))
        check(client.put(base + f"/plans/{plan['id']}/logs/{today}", json={'state': '完成'}))
        fixture['plans'] = check(client.get(base + '/plans'))
        monday = today - timedelta(days=today.weekday())
        fixture['weekly'] = check(client.get(base + f'/plan-weekly?week={monday}'))
        assert fixture['weekly']['totals']['done'] == 1
        draft = check(client.post(base + '/plan-weekly/drafts', json={'week': str(monday)}))
        fixture['weekly_draft'] = draft
        memory = check(client.post(base + '/memories', json={'category': 'preference', 'content': '测试偏好：少油', 'confirmed': True, 'use_in_model': False}))
        fixture['memories'] = check(client.get(base + '/memories'))
        conversation = check(client.post(base + '/assistant/conversations', json={'title': '原生端测试'}))
        reply = check(client.post(base + '/assistant/messages', json={'content': '最近的健康指标怎么样？', 'conversation_id': conversation['id']}))
        fixture['conversations'] = check(client.get(base + '/assistant/conversations'))
        fixture['messages'] = check(client.get(base + f"/assistant/messages?conversation_id={conversation['id']}"))
        fixture['reply'] = reply
        assert len(fixture['messages']) == 2
        fixture['lifestyle_context'] = check(client.get(base + '/lifestyle'))
        fixture['lifestyle'] = check(client.post(base + '/lifestyle', json={'report_ids': [report['id']], 'readiness': 'comfortable', 'special_care': False, 'use_model': False, 'destination': ''}))
        assert fixture['lifestyle']['actions']
        consent = check(client.put(base + '/apple-health', json={'scopes': ['steps', 'heartRate'], 'consent': True, 'is_self': True, 'policy_version': '2026-11-16'}))
        utc_today = datetime.now(timezone.utc).date()
        payload = {'consent_id': consent['consent_id'], 'window_start': str(utc_today - timedelta(days=6)), 'window_end': str(utc_today), 'timezone': 'Asia/Shanghai', 'records': [{'code': 'steps', 'day': str(utc_today), 'value': 1128}]}
        fixture['health'] = check(client.post(base + '/apple-health/sync', json=payload))
        fixture['health']['consent_id'] = 'synthetic-fixture-consent-not-valid-on-server'
        other = check(client.post('/api/v1/members', json={'name': '对照合成成员', 'relation': '家人', 'birthday': '1970-01-01'}))
        fixture['comparison'] = check(client.post('/api/v1/family/lpa/compare', json={'member_ids': [identifier, other['id']], 'record_choices': {}}))
        check(client.post(base + '/grants', json={'username': 'family', 'scope': 'read'}))
        fixture['grants'] = check(client.get(base + '/grants'))
        with TestClient(app) as family:
            check(family.post('/api/v1/sessions', json={'username': 'family', 'password': 'Health2026!'}))
            assert check(family.get(base + '/apple-health'))['records'] == []
            assert family.get(base + '/plans').status_code == 403
        check(client.delete(base + '/apple-health'))
        assert client.post(base + '/apple-health/sync', json=payload).status_code == 409
        pdf = client.get(base + f'/visit.pdf?start={today}&end={today}')
        assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')
        check(client.delete('/api/v1/sessions'))
        assert client.get(base + '/observations').status_code == 401
    if '--write-fixtures' in sys.argv:
        output = ROOT / 'ios/FamilyHealthTests/native-contract.json'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(fixture, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Native contract workflows passed; {len(fixture)} synthetic response fixtures validated.')


if __name__ == '__main__':
    try:
        verify()
    finally:
        engine.dispose()
        temporary.cleanup()
