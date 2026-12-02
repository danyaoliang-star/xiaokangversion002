"""Exercise persistence, member isolation and plan statistics against a temporary database."""
import os
import tempfile
import unittest
import sys
import io
import json
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

temporary = tempfile.TemporaryDirectory()
test_mysql_url = os.getenv('JIAHE_TEST_MYSQL_URL')
if test_mysql_url:
    from sqlalchemy.engine import make_url
    test_url = make_url(test_mysql_url)
    if test_url.get_backend_name() != 'mysql' or not (test_url.database or '').endswith('_qa'):
        raise ValueError('JIAHE_TEST_MYSQL_URL must point to a dedicated MySQL schema ending in _qa')
os.environ["DATABASE_URL"] = test_mysql_url or "sqlite:///" + str(Path(temporary.name) / "test.db")
os.environ["DATA_DIR"] = str(Path(temporary.name) / "files")
os.environ["OCR_WORKER"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException
from backend.verification_login import sign_in
from fastapi.testclient import TestClient
from backend.main import app, engine, process_next_report, Report, Base, Session, AssistantMessage, ReportArchive, Observation, ReportConfirmationEvent, DATA, MessageMetadata, ReportFingerprint, ReportReceipt
from sqlalchemy import select
from backend.report_ocr import extract_dates
from backend.report_vision_ocr import ReportPage, VISION_DESTINATION, VisionOCRError
from backend.report_analysis import extract_indicators
from backend.report_labels import extract_report_label
from backend.indicator_catalog import candidate_fields
from backend.family_rules import assess_lpa
from PIL import Image, ImageDraw, ImageFont


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from backend.knowledge_import import load_drafts, publish

        bundle = json.loads((Path(__file__).parent / 'knowledge_data' / 'initial.json').read_text(encoding='utf-8'))
        Base.metadata.create_all(engine)
        with Session(engine) as db, db.begin():
            load_drafts(db, bundle)
            for document in bundle:
                publish(db, document['source_key'], document['version'], 'test fixture', 'Isolated integration test only')

    def test_public_knowledge_sources_persist_and_require_member_read_access(self):
        member = self.client.post('/api/v1/members', json={
            'name': '知识出处测试', 'relation': '测试', 'birthday': '2000-01-01'}).json()['id']
        path = f'/api/v1/members/{member}'
        messages = path + '/assistant/messages'
        with patch('backend.main.model_reply') as model:
            result = self.client.post(messages, json={'content': 'ＬＤＬ－Ｃ 是什么？'})
            answer = result.json()['messages'][1]
            self.assertEqual(answer['mode'], 'knowledge')
            self.assertEqual([row['indicator_code'] for row in answer['knowledge_sources']], ['ldl'])
            source = answer['knowledge_sources'][0]
            self.assertIn(f"[{source['id']}]", answer['content'])
            self.assertTrue(source['url'].startswith('https://www.chinagp.net/'))
            alias = self.client.post(messages, json={'content': '坏胆固醇是什么意思？'}).json()['messages'][1]
            self.assertEqual(alias['knowledge_sources'][0]['id'], source['id'])
            hdl = self.client.post(messages, json={'content': '好胆固醇是什么？'}).json()['messages'][1]
            self.assertEqual([item['indicator_code'] for item in hdl['knowledge_sources']], ['hdl'])
            tg = self.client.post(messages, json={'content': '甘油三酯是什么？'}).json()['messages'][1]
            self.assertEqual(tg['knowledge_sources'][0]['indicator_code'], 'tg')
            causes = self.client.post(messages, json={'content': '血脂异常可能是什么原因？'}).json()['messages'][1]
            self.assertIn('成人血脂异常的可能因素', causes['content'])
            blood_pressure = self.client.post(messages, json={'content': '在家怎么量血压？'}).json()['messages'][1]
            self.assertEqual(blood_pressure['knowledge_sources'][0]['title'], '家庭血压怎么测')
            if test_mysql_url:
                fulltext = self.client.post(messages, json={'content': '上臂与心脏同高是什么意思？'}).json()['messages'][1]
                self.assertEqual(fulltext['knowledge_sources'][0]['id'], blood_pressure['knowledge_sources'][0]['id'])
            unmatched = self.client.post(messages, json={'content': '什么是月球潮汐？'}).json()['messages'][1]
            self.assertIn('没有找到', unmatched['content'])
            self.assertNotIn('knowledge_sources', unmatched)
            model.assert_not_called()
        restored = next(row for row in self.client.get(messages).json() if row['id'] == answer['id'])
        self.assertEqual(restored['knowledge_sources'], answer['knowledge_sources'])
        self.assertEqual(self.client.post(path + '/grants', json={'username': 'family', 'scope': 'read'}).status_code, 200)
        grant = self.client.get(path + '/grants').json()[0]
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.post(messages, json={'content': 'LDL 是什么？'}).status_code, 200)
            self.assertEqual(self.client.delete(path + f"/grants/{grant['id']}").status_code, 200)
            self.assertEqual(family.get(messages).status_code, 403)

    def test_report_and_public_knowledge_are_both_cited(self):
        member, recent, root, _, payload = self.review_fixture()
        payload['report_date'] = '2025-02-01'
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 200)
        _, older, older_root, _, older_payload = self.review_fixture(content=b'older-knowledge-report', member_id=member)
        self.assertEqual(self.client.post(older_root + '/confirm', json=older_payload).status_code, 200)
        result = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={
            'content': '比较这两份报告的 LDL-C，并说明 LDL-C 是什么？', 'report_ids': [recent, older],
        })
        self.assertEqual(result.status_code, 200, result.text)
        answer = result.json()['messages'][1]
        self.assertEqual(answer['report_ids'], [recent, older])
        self.assertEqual(answer['knowledge_sources'][0]['indicator_code'], 'ldl')
        self.assertEqual([item['report_id'] for item in answer['report_sources']], [recent, older])
        self.assertIn('一起看这几份报告', answer['content'])

    def test_assistant_removes_forged_and_unsupported_citations_and_falls_back(self):
        member = self.memory_fixture()
        messages = f'/api/v1/members/{member}/assistant/messages'
        request = {'content': '坏胆固醇是什么？', 'model_destination': 'https://model.test/v1'}
        valid_reviews = []

        def generate(system, history, question, *, evidence):
            source = evidence['医学依据'][0]
            return (f"LDL-C 是低密度脂蛋白所携带的胆固醇。 [{source['id']}]\n\n"
                    f"LDL-C 越高越能保护心血管。 [{source['id']}]\n\n"
                    '虚构报告显示您已经确诊。 [REPORT-123456] [KB-99999]')

        def review(blocks, evidence, question, hints):
            from backend.report_pipeline import Finding, Review
            self.assertEqual(len(blocks), 2)
            self.assertNotIn('越高越能保护', evidence['医学依据'][0]['summary'])
            self.assertIn('越高越能保护', blocks[1])
            valid_reviews.append(True)
            return Review(issues=[Finding(block=1, kind='source_check', reason='与所引资料的风险方向相反')])

        with patch('backend.main.model_configuration', return_value=('test', 'test', request['model_destination'])):
            with patch('backend.main.model_reply', side_effect=generate), patch('backend.main.review_report_blocks', side_effect=review):
                result = self.client.post(messages, json=request).json()['messages'][1]
            self.assertTrue(valid_reviews)
            self.assertIn('低密度脂蛋白所携带', result['content'])
            self.assertNotIn('越高越能保护', result['content'])
            self.assertNotIn('虚构报告', result['content'])
            self.assertEqual(len(result['knowledge_sources']), 1)
            with patch('backend.main.model_reply', side_effect=HTTPException(502, 'synthetic timeout')):
                failure = self.client.post(messages, json=request).json()['messages'][1]
                self.assertIn('AI 暂未完成解读', failure['content'])
                self.assertEqual(len(failure['knowledge_sources']), 1)
            with patch('backend.main.model_reply', return_value='这是通用科普。') as model:
                unmatched = self.client.post(messages, json={**request, 'content': '什么是月球潮汐？'}).json()['messages'][1]
                self.assertEqual(unmatched['mode'], 'model')
                self.assertEqual(model.call_args.kwargs['evidence']['医学依据'], [])
                self.assertNotIn('knowledge_sources', unmatched)

    def test_knowledge_review_versions_deactivation_and_duplicate_import(self):
        from backend.knowledge import KnowledgeChunk, retrieve
        from backend.knowledge_import import load_drafts, publish

        bundle = json.loads((Path(__file__).parent / 'knowledge_data' / 'initial.json').read_text(encoding='utf-8'))
        fixture = bundle[0]
        fixture.update(source_key='test-unique-review', version='1', title='专用测试文献')
        fixture['chunks'] = [fixture['chunks'][0]]
        entry = fixture['chunks'][0]
        entry.update(title='演练专用指标释义', indicator_code='test-review', aliases=['演练专用指标'])
        question = '演练专用指标是什么？'
        with Session(engine) as db, db.begin():
            self.assertEqual(load_drafts(db, [fixture])['inserted'], 1)
            self.assertEqual(load_drafts(db, [fixture])['skipped'], 1)
            self.assertEqual(retrieve(db, question), [])
            publish(db, fixture['source_key'], '1', 'fixture reviewer', 'Review fixture only')
            old = retrieve(db, question)[0]
            fixture['version'] = '2'
            entry['required_facts'] = ['adult']
            self.assertEqual(load_drafts(db, [fixture])['inserted'], 1)
            publish(db, fixture['source_key'], '2', 'fixture reviewer', 'Review fixture only')
            self.assertEqual(retrieve(db, question), [])
            current = retrieve(db, question, facts={'adult'})[0]
            self.assertNotEqual(old['id'], current['id'])
            self.assertEqual(current['version'], '2')
            db.get(KnowledgeChunk, current['chunk_id']).enabled = False
            self.assertEqual(retrieve(db, question, facts={'adult'}), [])

    def test_report_followup_keeps_context_and_latest_uses_sampling_date(self):
        member, latest_id, root, _, payload = self.review_fixture()
        payload['report_date'] = '2025-02-01'
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 200)
        _, older_id, older_root, _, older_payload = self.review_fixture(content=b'followup-older-report', member_id=member)
        self.assertEqual(self.client.post(older_root + '/confirm', json=older_payload).status_code, 200)
        base = f'/api/v1/members/{member}/assistant'
        chat = self.client.post(base + '/conversations', json={'title': '报告追问'}).json()['id']
        with patch('backend.main.model_configuration', return_value=('test', 'test', 'https://example.com')), patch('backend.main.model_reply', return_value='第一项 LDL，第二项脂蛋白(a)') as model:
            def ask(content, **extra):
                response = self.client.post(base + '/messages', json={'content': content, 'conversation_id': chat, **extra})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()['messages'][1]
            self.assertEqual(ask('解读这份报告', report_id=latest_id, model_destination='https://example.com')['report_id'], latest_id)
            followup = ask('第二项是什么意思')
            self.assertEqual(followup['report_id'], latest_id)
            self.assertEqual(followup['mode'], 'archive')
            model.assert_called_once()
            ask('分析另一份报告', report_id=older_id, model_destination='https://example.com')
            self.assertEqual(model.call_args.args[1], [])
            self.assertEqual(ask('最近体检有什么异常')['report_id'], latest_id)
        history = self.client.get(base + f'/messages?conversation_id={chat}').json()
        self.assertEqual(history[-1]['report_id'], latest_id)

    def test_report_trash_permissions_sources_and_restore(self):
        member = self.client.post('/api/v1/members', json={
            'name': '删除报告测试', 'relation': '测试', 'birthday': '2000-01-01'}).json()['id']
        root = f'/api/v1/members/{member}/reports'
        content = b'\x89PNG\r\n\x1a\ntrash-workflow'
        report = self.client.post(root, files={'file': ('trash.png', content, 'image/png')}).json()
        url = root + f"/{report['id']}"
        observation = self.client.post(f'/api/v1/members/{member}/observations', json={
            'code': 'ldl', 'value': 2.5, 'condition': '空腹', 'measured_at': '2025-01-01T08:00', 'report_id': report['id']})
        self.assertEqual(observation.status_code, 200)
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'read'})
            self.assertEqual(family.delete(url).status_code, 403)
            self.assertEqual(family.post(url + '/restore').status_code, 403)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.client.delete(url), range(2)))
        self.assertTrue(all(row.status_code == 200 for row in results))
        self.assertEqual(self.client.get(root).json(), [])
        self.assertEqual(len(self.client.get(root + '?trash=true').json()), 1)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(url + '/file').content, content)
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/observations').json()), 1)
        self.assertEqual(self.client.post(root, files={'file': ('again.png', content, 'image/png')}).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/v1/members/2/reports/{report['id']}").status_code, 404)
        with TestClient(app) as restarted:
            sign_in(restarted, 'demo', 'Health2026!')
            self.assertEqual(len(restarted.get(root + '?trash=true').json()), 1)
            self.assertEqual(restarted.post(url + '/restore').status_code, 200)
            self.assertEqual(restarted.post(url + '/restore').status_code, 200)
        self.assertEqual(len(self.client.get(root).json()), 1)
        self.assertEqual(self.client.get(root + '?trash=true').json(), [])
        self.assertTrue(self.client.post(root, files={'file': ('again.png', content, 'image/png')}).json()['duplicate'])

    def test_visit_export_range_content_and_revocation(self):
        import pypdfium2 as pdfium
        member = self.memory_fixture()
        for day, condition in [('2025-01-01T00:00', 'START'), ('2025-01-31T23:59', 'END'),
                               ('2025-02-01T00:00', 'OUTSIDE')]:
            body = dict(code='ldl', value=2.5, measured_at=day, condition=condition)
            self.assertEqual(self.client.post(f'/api/v1/members/{member}/observations', json=body).status_code, 200)
        url = f'/api/v1/members/{member}/visit.pdf?start=2025-01-01&end=2025-01-31'
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.get(url).status_code, 403)
            grants = f'/api/v1/members/{member}/grants'
            self.client.post(grants, json={'username': 'family', 'scope': 'export'})
            result = family.get(url + '&report_list=false')
            self.assertEqual(result.headers['content-type'], 'application/pdf')
            with pdfium.PdfDocument(result.content) as pdf:
                text = ''.join(page.get_textpage().get_text_bounded() for page in pdf)
            for expected in ['已入档指标', 'START', 'END']:
                self.assertIn(expected, text)
            for excluded in ['OUTSIDE', '报告目录']:
                self.assertNotIn(excluded, text)
            self.assertEqual(family.get(url + '&indicators=false&report_list=false').status_code, 422)
            grant = next(row for row in self.client.get(grants).json() if row['scope'] == 'export')
            self.client.delete(f"{grants}/{grant['id']}")
            self.assertEqual(family.get(url).status_code, 403)

    def memory_fixture(self):
        return self.client.post('/api/v1/members', json={'name': '记忆功能模拟成员', 'relation': '测试', 'birthday': '2000-01-01'}).json()['id']

    def save_memory(self, member, content, **fields):
        return self.client.post(f'/api/v1/members/{member}/memories', json={'content': content, 'confirmed': True, **fields})

    def test_memory_chat_proposal_requires_confirmation_and_survives_new_conversation(self):
        member = self.memory_fixture()
        with patch.dict(os.environ, {'ASSISTANT_API_KEY': 'test', 'ASSISTANT_MODEL': 'test'}), patch('backend.main.model_reply') as model:
            result = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '小康，帮我记住：模拟乳糖不耐受'}).json()
            source = result['messages'][0]
            self.assertFalse(source['memory_proposal']['saved'])
            self.assertEqual(self.client.get(f'/api/v1/members/{member}/memories').json()['items'], [])
            body = self.save_memory(member, '模拟乳糖不耐受', category='allergy', source_message_id=source['id']).json()
            self.assertFalse(body['duplicate'])
            duplicate = self.save_memory(member, ' 模拟乳糖不耐受 ', source_message_id=source['id']).json()
            self.assertTrue(duplicate['duplicate'])
            self.assertEqual(duplicate['item']['id'], body['item']['id'])
            chat = self.client.post(f'/api/v1/members/{member}/assistant/conversations', json={}).json()
            response = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '你记住了什么', 'conversation_id': chat['id']}).json()
            self.assertIn('模拟乳糖不耐受', response['messages'][1]['content'])
            self.assertEqual(response['messages'][1]['mode'], 'memory')
            model.assert_not_called()
            history = self.client.get(f'/api/v1/members/{member}/assistant/messages').json()
            self.assertTrue(next(row for row in history if row['id'] == source['id'])['memory_proposal']['saved'])
        with TestClient(app) as restarted:
            sign_in(restarted, 'demo', 'Health2026!')
            self.assertEqual(len(restarted.get(f'/api/v1/members/{member}/memories').json()['items']), 1)

    def test_memory_versions_edit_duplicate_rollback_and_validation(self):
        member = self.memory_fixture()
        first = self.save_memory(member, 'first memory').json()['item']
        second = self.save_memory(member, 'second memory').json()['item']
        path = f'/api/v1/members/{member}/memories/{first["id"]}'
        payload = {'content': 'updated memory', 'category': 'preference', 'confirmed': True, 'revision': first['revision']}
        changed = self.client.put(path, json=payload)
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(self.client.put(path, json=payload).status_code, 409)
        duplicate = self.client.put(path, json={**payload, 'content': second['content'], 'revision': changed.json()['revision']})
        self.assertEqual(duplicate.status_code, 409)
        persisted = next(row for row in self.client.get(f'/api/v1/members/{member}/memories').json()['items'] if row['id'] == first['id'])
        self.assertEqual(persisted['content'], 'updated memory')
        self.assertEqual(self.save_memory(member, '   ').status_code, 422)
        self.assertEqual(self.save_memory(member, 'not confirmed', confirmed=False).status_code, 422)
        self.assertEqual(self.save_memory(member, 'bad date', valid_until='2025-99-99').status_code, 422)
        self.assertEqual(self.save_memory(member, 'bad category', category='diagnosis').status_code, 422)
        self.assertEqual(self.save_memory(member, 'ＦＩＲＳＴ MEMORY').status_code, 200)

    def test_memory_expiry_pause_trash_and_restore(self):
        member = self.memory_fixture()
        self.save_memory(member, 'expired-marker', valid_until='2000-01-01')
        self.save_memory(member, 'paused-marker', state='archived')
        current = self.save_memory(member, 'current-marker', valid_until=str(date.today())).json()['item']
        path = f'/api/v1/members/{member}/memories/{current["id"]}'
        def ask():
            with patch('backend.main.model_reply') as model:
                reply = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '我的健康记忆'}).json()['messages'][1]['content']
                model.assert_not_called()
                return reply
        self.assertIn('current-marker', ask())
        self.assertNotIn('expired-marker', ask())
        self.assertNotIn('paused-marker', ask())
        trashed = self.client.put(path, json={'content': current['content'], 'confirmed': True, 'state': 'deleted', 'revision': current['revision']}).json()
        self.assertNotIn('current-marker', ask())
        self.assertEqual(self.save_memory(member, current['content']).status_code, 409)
        restored = self.client.put(path, json={'content': current['content'], 'confirmed': True, 'state': 'archived', 'revision': trashed['revision']}).json()
        self.assertNotIn('current-marker', ask())
        self.client.put(path, json={'content': current['content'], 'confirmed': True, 'state': 'active', 'revision': restored['revision']})
        self.assertIn('current-marker', ask())

    def test_memory_permission_scopes_revoke_and_cross_member_source(self):
        member = self.memory_fixture()
        other = self.memory_fixture()
        source = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '帮我记住：test source'}).json()['messages'][0]
        self.assertEqual(self.save_memory(other, 'test source', source_message_id=source['id']).status_code, 404)
        saved = self.save_memory(member, 'test source', source_message_id=source['id']).json()['item']
        self.assertEqual(self.client.put(f'/api/v1/members/{other}/memories/{saved["id"]}', json={'content': 'hijack', 'confirmed': True}).status_code, 404)
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.get(f'/api/v1/members/{member}/memories').status_code, 403)
            grant = self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'read'})
            self.assertEqual(grant.status_code, 200)
            self.assertFalse(family.get(f'/api/v1/members/{member}/memories').json()['can_write'])
            self.assertEqual(family.post(f'/api/v1/members/{member}/memories', json={'content': 'blocked', 'confirmed': True}).status_code, 403)
            self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'write'})
            self.assertEqual(family.post(f'/api/v1/members/{member}/memories', json={'content': 'source blocked', 'confirmed': True, 'source_message_id': source['id']}).status_code, 404)
            read_grant = next(row for row in self.client.get(f'/api/v1/members/{member}/grants').json() if row['scope'] == 'read')
            self.client.delete(f'/api/v1/members/{member}/grants/{read_grant["id"]}')
            self.assertEqual(family.get(f'/api/v1/members/{member}/memories').status_code, 403)
            self.assertEqual(family.post(f'/api/v1/members/{member}/memories', json={'content': 'write alone', 'confirmed': True}).status_code, 403)

    def test_memory_model_opt_in_binds_destination_and_excludes_local_history(self):
        member = self.memory_fixture()
        other = self.memory_fixture()
        self.save_memory(member, 'LOCAL_ONLY_SECRET', category='history')
        self.save_memory(other, 'OTHER_MEMBER_SECRET', category='history')
        with patch.dict(os.environ, {'ASSISTANT_API_KEY': 'test', 'ASSISTANT_MODEL': 'test', 'ASSISTANT_API_BASE': 'https://model.test/v1'}), patch('backend.main.model_reply', return_value='mock reply') as model:
            self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '帮我记住：PENDING_SECRET'})
            self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '健康记忆'})
            self.assertEqual(self.save_memory(member, 'model consent mismatch', use_in_model=True, model_destination='https://wrong.test/v1').status_code, 409)
            allowed = self.save_memory(member, 'MODEL_ALLOWED', category='history', use_in_model=True, model_destination='https://model.test/v1').json()['item']
            probe = {'content': '如何结合我的病史解释血脂异常？', 'model_destination': 'https://model.test/v1'}
            self.client.post(f'/api/v1/members/{member}/assistant/messages', json=probe)
            payload = str(model.call_args.kwargs['evidence'])
            self.assertIn('MODEL_ALLOWED', payload)
            for marker in ['LOCAL_ONLY_SECRET', 'OTHER_MEMBER_SECRET', 'PENDING_SECRET']:
                self.assertNotIn(marker, payload + str(model.call_args.args[1]))
            self.client.post(f'/api/v1/members/{member}/assistant/messages', json={**probe, 'content': '你好'})
            self.assertNotIn('MODEL_ALLOWED', str(model.call_args.kwargs['evidence']))
            self.client.put(f'/api/v1/members/{member}/memories/{allowed["id"]}', json={'content': allowed['content'], 'confirmed': True, 'revision': allowed['revision'], 'state': 'archived'})
            self.client.post(f'/api/v1/members/{member}/assistant/messages', json=probe)
            self.assertNotIn('MODEL_ALLOWED', str(model.call_args.kwargs['evidence']))
            self.save_memory(member, 'OLD_DESTINATION', category='history', use_in_model=True, model_destination='https://model.test/v1')
            with patch.dict(os.environ, {'ASSISTANT_API_BASE': 'https://new-model.test/v1'}):
                self.client.post(f'/api/v1/members/{member}/assistant/messages', json={**probe, 'model_destination': 'https://new-model.test/v1'})
                self.assertNotIn('OLD_DESTINATION', str(model.call_args.kwargs['evidence']))

    def test_memory_long_proposals_and_category_queries(self):
        member = self.memory_fixture()
        long = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '帮我记住：' + 'a' * 501}).json()
        self.assertTrue(long['messages'][0]['memory_proposal']['too_long'])
        self.save_memory(member, 'ALLERGY_MARKER', category='allergy')
        self.save_memory(member, 'PREFERENCE_MARKER', category='preference')
        reply = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '我的过敏'}).json()['messages'][1]['content']
        self.assertIn('ALLERGY_MARKER', reply)
        self.assertNotIn('PREFERENCE_MARKER', reply)

    def family_fixture(self, first_value=60, second_value=80, first_code='lpa', second_code='lpa', first_upper=30, second_upper=30):
        people = []
        for name, relation, birthday in [('父亲对照测试', '父亲', '1965-01-01'), ('本人对照测试', '本人', '2000-01-01')]:
            people.append(self.client.post('/api/v1/members', json={'name': name, 'relation': relation, 'birthday': birthday}).json()['id'])
        records = []
        for member, value, code, upper in zip(people, [first_value, second_value], [first_code, second_code], [first_upper, second_upper]):
            response = self.client.post(f'/api/v1/members/{member}/observations', json={'code': code, 'value': value,
                'measured_at': '2025-01-01T08:00', 'condition': '未注明', 'ref_high': upper})
            self.assertEqual(response.status_code, 200, response.text)
            records.append(response.json()['id'])
        return people, records

    def compare_family(self, people, choices=None):
        response = self.client.post('/api/v1/family/lpa/compare', json={'member_ids': people, 'record_choices': choices or {}})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save_test_relation(self, people, kind='parent_child', revision=0):
        return self.client.put(f'/api/v1/family/relationships/{people[0]}/{people[1]}', json={'kind': kind, 'confirmed': True, 'revision': revision})

    def test_family_lpa_requires_confirmed_blood_relationship_and_never_calls_model(self):
        people, _ = self.family_fixture()
        with patch('backend.main.model_reply') as model:
            initial = self.compare_family(people)
            self.assertEqual(initial['signals'][0]['status'], 'relationship_required')
            self.assertFalse(initial['signals'][0]['family_signal'])
            self.assertEqual(self.save_test_relation(people).status_code, 200)
            compared = self.compare_family(people)
            signal = compared['signals'][0]
            self.assertTrue(signal['family_signal'])
            self.assertIn('均有已确认的 Lp(a) 升高记录', signal['text'])
            self.assertIn('建议结合家族心血管病史进一步评估', signal['text'])
            model.assert_not_called()
        with TestClient(app) as restarted:
            sign_in(restarted, 'demo', 'Health2026!')
            persisted = restarted.post('/api/v1/family/lpa/compare', json={'member_ids': people}).json()
            self.assertEqual(persisted['relationships'][0]['kind'], 'parent_child')
            self.assertTrue(persisted['signals'][0]['family_signal'])

    def test_family_lpa_separates_lab_ranges_from_guideline_cutpoints(self):
        people, _ = self.family_fixture(first_value=46, second_value=40)
        self.save_test_relation(people)
        result = self.compare_family(people)
        for member in result['members']:
            self.assertTrue(member['record']['assessment']['lab_high'])
            self.assertFalse(member['record']['assessment']['risk_high'])
        self.assertTrue(result['signals'][0]['family_signal'])
        self.assertIn('不能混为同一判断', result['signals'][0]['basis'])
        self.assertFalse(assess_lpa(49.9, 'mg/dL', None)['risk_high'])
        self.assertTrue(assess_lpa(50, 'mg/dL', 100)['risk_high'])
        self.assertTrue(assess_lpa(125, 'nmol/L', None)['risk_high'])
        self.assertFalse(assess_lpa(124.9, 'nmol/L', None)['risk_high'])
        self.assertTrue(assess_lpa(500, 'mg/L', None)['risk_high'])

    def test_family_lpa_supports_original_units_without_mass_molar_conversion(self):
        people, _ = self.family_fixture(first_value=60, second_value=130, second_code='lpa_nmol', second_upper=75)
        self.save_test_relation(people)
        result = self.compare_family(people)
        self.assertEqual([member['record']['unit'] for member in result['members']], ['mg/dL', 'nmol/L'])
        self.assertTrue(result['signals'][0]['family_signal'])
        self.assertIn('未换算', result['signals'][0]['unit_note'])
        candidates = candidate_fields(extract_indicators('脂蛋白(a) | 130 | nmol/L | 0-75\n脂蛋白(a) | 600 | mg/L | 0-300'))
        self.assertEqual([row['code'] for row in candidates], ['lpa_nmol', 'lpa_mg_l'])
        self.assertTrue(all(row['suggested'] for row in candidates))
        people2, _ = self.family_fixture(first_value=60, second_value=60, second_code='lpa_nmol', second_upper=None)
        self.save_test_relation(people2)
        self.assertFalse(self.compare_family(people2)['signals'][0]['family_signal'])

    def test_family_lpa_latest_record_and_explicit_historical_selection(self):
        people, records = self.family_fixture()
        self.save_test_relation(people)
        latest = self.client.post(f'/api/v1/members/{people[0]}/observations', json={'code': 'lpa', 'value': 20,
            'measured_at': '2026-01-01T08:00', 'condition': '未注明', 'ref_high': 30}).json()
        result = self.compare_family(people)
        self.assertEqual(result['members'][0]['record']['id'], latest['id'])
        self.assertFalse(result['signals'][0]['family_signal'])
        historical = self.compare_family(people, {people[0]: records[0]})
        self.assertTrue(historical['signals'][0]['family_signal'])
        self.assertIn('你选择的检测记录', historical['members'][0]['note'])
        self.assertEqual(self.client.post('/api/v1/family/lpa/compare', json={'member_ids': people, 'record_choices': {people[0]: records[1]}}).status_code, 404)

    def test_family_lpa_same_day_conflict_and_future_record_require_review(self):
        people, records = self.family_fixture()
        self.save_test_relation(people)
        self.client.post(f'/api/v1/members/{people[0]}/observations', json={'code': 'lpa', 'value': 90,
            'measured_at': '2025-01-01T09:00', 'condition': '未注明', 'ref_high': 30})
        conflict = self.compare_family(people)
        self.assertEqual(conflict['members'][0]['status'], 'needs_review')
        self.assertFalse(conflict['signals'][0]['family_signal'])
        self.assertTrue(self.compare_family(people, {people[0]: records[0]})['signals'][0]['family_signal'])
        future = self.client.post(f'/api/v1/members/{people[0]}/observations', json={'code': 'lpa', 'value': 100,
            'measured_at': '2999-01-01T08:00', 'condition': '未注明'}).json()
        self.assertEqual(self.compare_family(people)['members'][0]['status'], 'needs_review')
        self.assertEqual(self.client.post('/api/v1/family/lpa/compare', json={'member_ids': people, 'record_choices': {people[0]: future['id']}}).status_code, 422)

    def test_family_lpa_unconfirmed_ocr_is_not_evidence_and_confirmed_report_has_source(self):
        people, _ = self.family_fixture()
        empty = self.client.post('/api/v1/members', json={'name': '仅有OCR候选', 'relation': '家人', 'birthday': '2000-01-01'}).json()['id']
        _, identifier, root, _, payload = self.review_fixture(member_id=empty)
        self.assertEqual(self.compare_family([people[0], empty])['members'][1]['status'], 'missing')
        payload['items'] = [{**payload['items'][2], 'value': 65}]
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 200)
        result = self.compare_family([people[0], empty])
        record = result['members'][1]['record']
        self.assertEqual(record['value'], 65)
        self.assertEqual(record['source_kind'], '报告校对确认')
        self.assertEqual(record['source_url'], f'/api/v1/members/{empty}/reports/{identifier}/file')

    def test_family_lpa_non_blood_relationship_and_minors_do_not_get_adult_risk_label(self):
        people, _ = self.family_fixture()
        self.assertEqual(self.save_test_relation(people, 'not_blood').status_code, 200)
        compared = self.compare_family(people)
        self.assertEqual(compared['signals'][0]['status'], 'not_blood')
        self.assertFalse(compared['signals'][0]['family_signal'])
        self.assertEqual(self.save_test_relation(people, 'siblings', revision=0).status_code, 409)
        self.assertEqual(self.save_test_relation(people, 'siblings', revision=1).status_code, 200)
        self.assertTrue(self.compare_family(people)['signals'][0]['family_signal'])
        self.client.put(f'/api/v1/members/{people[1]}', json={'name': '未成年人测试', 'relation': '子女', 'birthday': '2015-01-01'})
        child = self.compare_family(people)['members'][1]['record']['assessment']
        self.assertIsNone(child['cutpoint'])
        self.assertFalse(child['risk_high'])

    def test_family_lpa_revoked_read_permission_hides_comparison_and_relation_write_is_restricted(self):
        people, _ = self.family_fixture()
        for member in people:
            self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'read'})
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.post('/api/v1/family/lpa/compare', json={'member_ids': people}).status_code, 200)
            self.assertEqual(family.put(f'/api/v1/family/relationships/{people[0]}/{people[1]}', json={'kind': 'parent_child', 'confirmed': True}).status_code, 403)
            permission = self.client.get(f'/api/v1/members/{people[1]}/grants').json()[0]
            self.client.delete(f'/api/v1/members/{people[1]}/grants/{permission["id"]}')
            denied = family.post('/api/v1/family/lpa/compare', json={'member_ids': people})
            self.assertEqual(denied.status_code, 403)
            self.assertNotIn('members', denied.json())
        self.assertEqual(self.client.post('/api/v1/family/lpa/compare', json={'member_ids': [people[0], people[0]]}).status_code, 422)
        self.assertEqual(self.client.put(f'/api/v1/family/relationships/{people[0]}/{people[0]}', json={'kind': 'siblings', 'confirmed': True}).status_code, 422)
    def test_upload_reuses_identical_files_but_preserves_distinct_files_and_member_boundaries(self):
        member = self.client.post('/api/v1/members', json={'name': '上传去重测试', 'relation': '演示', 'birthday': '2000-01-01'}).json()['id']
        content = b'\x89PNG\r\n\x1a\nupload-dedup-unique'
        root = f'/api/v1/members/{member}/reports'
        first = self.client.post(root, files={'file': ('first.png', content, 'image/png')}).json()
        second = self.client.post(root, files={'file': ('renamed.png', content, 'image/png')}).json()
        self.assertFalse(first['duplicate'])
        self.assertTrue(second['duplicate'])
        self.assertEqual(second['id'], first['id'])
        self.assertEqual(second['name'], 'first.png')
        self.assertEqual(len(self.client.get(root).json()), 1)
        changed = self.client.post(root, files={'file': ('first.png', content + b'new-content', 'image/png')}).json()
        self.assertNotEqual(changed['id'], first['id'])
        self.assertEqual(len(self.client.get(root).json()), 2)
        other = self.client.post('/api/v1/members/2/reports', files={'file': ('same.png', content, 'image/png')}).json()
        self.assertFalse(other['duplicate'])
        self.assertNotEqual(other['id'], first['id'])

    def test_concurrent_duplicate_uploads_create_one_report_and_one_original(self):
        member = self.client.post('/api/v1/members', json={'name': '并发上传去重', 'relation': '演示', 'birthday': '2000-01-01'}).json()['id']
        root = f'/api/v1/members/{member}/reports'
        before = set(DATA.iterdir())
        def upload(index):
            return self.client.post(root, files={'file': (f'copy-{index}.png', b'\x89PNG\r\n\x1a\nconcurrent-upload-unique', 'image/png')})
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(upload, range(2)))
        self.assertEqual([row.status_code for row in results], [200, 200], [row.text for row in results])
        self.assertEqual(len({row.json()['id'] for row in results}), 1)
        self.assertEqual(sorted(row.json()['duplicate'] for row in results), [False, True])
        self.assertEqual(len(self.client.get(root).json()), 1)
        self.assertEqual(len(set(DATA.iterdir()) - before), 1)
        with Session(engine) as db:
            self.assertEqual(len(list(db.scalars(select(Report.id).where(Report.member_id == member)))), 1)

    def test_duplicate_chat_upload_links_existing_report_without_reocr_or_model(self):
        marker = b'chat-reuse-fixture'
        member, identifier, root, review, payload = self.review_fixture(content=marker)
        self.client.post(root + '/confirm', json=payload)
        chat_root = f'/api/v1/members/{member}/assistant'
        chat = self.client.post(chat_root + '/conversations', json={}).json()['id']
        with patch('backend.main.recognize_report_with_vision') as ocr, patch('backend.main.model_reply') as model:
            result = self.client.post(f'/api/v1/members/{member}/reports?source=chat&conversation_id={chat}',
                files={'file': ('chat-copy.png', b'\x89PNG\r\n\x1a\n' + marker, 'image/png')})
            self.assertEqual(result.status_code, 200)
            self.assertTrue(result.json()['duplicate'])
            self.assertEqual(result.json()['id'], identifier)
            ocr.assert_not_called()
            model.assert_not_called()
        messages = self.client.get(chat_root + f'/messages?conversation_id={chat}').json()
        self.assertEqual(messages[0]['attachments'][0]['report_id'], identifier)
        self.assertIn('人工确认指标', messages[1]['content'])
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/reports').json()), 1)
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/observations').json()), 3)
        self.assertEqual(self.client.get(root).json()['revision'], review['revision'] + 1)
        with Session(engine) as db:
            self.assertIsNone(db.get(ReportReceipt, identifier))

    def test_legacy_duplicate_cards_collapse_without_deleting_originals_or_messages(self):
        member = self.client.post('/api/v1/members', json={'name': '历史重复报告归并', 'relation': '演示', 'birthday': '2000-01-01'}).json()['id']
        content = b'\x89PNG\r\n\x1a\nlegacy-duplicate-preservation'
        with Session(engine) as db:
            identifiers = []
            for index in [1, 2]:
                key = f'legacy-dedup-{member}-{index}'
                (DATA / key).write_bytes(content)
                report = Report(member_id=member, name=f'legacy-copy-{index}.png', file_key=key, mime='image/png', created_at='2024-01-03T12:00:00')
                db.add(report)
                db.flush()
                identifiers.append(report.id)
                db.add(ReportArchive(report_id=report.id, report_date='2024-01-03', ocr_status='done', ocr_text='葡萄糖 | 5.0 | mmol/L | 3.9-6.1'))
                message = AssistantMessage(member_id=member, account_id=1, role='user', content=f'上传报告「legacy-copy-{index}.png」')
                db.add(message)
                db.flush()
                db.add(MessageMetadata(message_id=message.id, report_id=report.id, created_at='2024-01-03T04:00:00+00:00'))
            db.add(Observation(member_id=member, report_id=identifiers[1], code='glucose', value=5, measured_at='2024-01-03', condition='未注明', note='已有记录', recorder_id=1))
            db.commit()
        with TestClient(app) as restarted:
            sign_in(restarted, 'demo', 'Health2026!')
            rows = restarted.get(f'/api/v1/members/{member}/reports').json()
            self.assertEqual([row['id'] for row in rows], [identifiers[1]])
            for identifier in identifiers:
                self.assertEqual(restarted.get(f'/api/v1/members/{member}/reports/{identifier}/file').content, content)
            messages = restarted.get(f'/api/v1/members/{member}/assistant/messages').json()
            self.assertEqual([message['attachments'][0]['report_id'] for message in messages], identifiers)
            self.assertEqual(restarted.get(f'/api/v1/members/{member}/observations').json()[0]['report_id'], identifiers[1])
            uploaded = restarted.post(f'/api/v1/members/{member}/reports', files={'file': ('again.png', content, 'image/png')}).json()
            self.assertEqual(uploaded['id'], identifiers[1])
            self.assertTrue(uploaded['duplicate'])
        with Session(engine) as db:
            self.assertEqual(len(list(db.scalars(select(Report.id).where(Report.member_id == member)))), 2)

    def test_report_test_names_distinguish_explicit_titles_indicators_and_unknown_text(self):
        explicit = extract_report_label('检验项目：血清肌酸激酶测定\n低密度脂蛋白胆固醇 | 3.50 | mmol/L | 0.00-3.12')
        self.assertEqual(explicit['test_name'], '血清肌酸激酶测定')
        self.assertEqual(explicit['test_name_source'], 'ocr')
        self.assertEqual(extract_report_label('血常规检验报告单')['test_name'], '血常规检测')
        mixed = extract_report_label('生化检验报告单\n葡萄糖 | 5.0 | mmol/L | 3.9-6.1\n谷丙转氨酶 | 39 | IU/L | 9-50\n谷草转氨酶 | 27 | IU/L | 15-40\n总胆固醇 | 5.15 | mmol/L | 0.00-5.20\n低密度脂蛋白胆固醇 | 3.50 | mmol/L | 0.00-3.12')
        self.assertEqual(mixed['test_name'], '肝功能、血脂、血糖检测')
        self.assertEqual(mixed['test_name_source'], 'indicators')
        self.assertEqual(extract_report_label('肌酐 | 80 | μmol/L | 50-110')['test_name'], '肌酐检测')
        for text in ['建议复查血脂、肝功能', '临床诊断：血脂异常\n姓名：测试', '检验项目 | 结果 | 单位 | 参考范围', '', '项目名称：姓名张某建议复查血脂']:
            result = extract_report_label(text)
            self.assertEqual(result['test_name'], '', text)
            self.assertEqual(result['test_name_source'], 'unknown')

    def test_ocr_worker_saves_test_name_without_model_calls(self):
        member = self.client.post('/api/v1/members', json={'name': '模拟检测名称', 'relation': '演示', 'birthday': '2000-01-01'}).json()['id']
        result = {'report_date': '2025-01-01', 'date_candidates': [], 'ocr_text': '检测项目：血清肌酸激酶测定'}
        with patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.main.recognize_report_with_vision', return_value=result), patch('backend.main.model_reply') as model:
            uploaded = self.client.post(f'/api/v1/members/{member}/reports', data={'ocr_destination': VISION_DESTINATION},
                files={'file': ('original-test-name.png', b'\x89PNG\r\n\x1a\nname-fixture', 'image/png')})
            self.assertEqual(uploaded.status_code, 200, uploaded.text)
            while process_next_report():
                pass
            model.assert_not_called()
        listed = self.client.get(f'/api/v1/members/{member}/reports').json()[0]
        self.assertEqual(listed['test_name'], '血清肌酸激酶测定')
        self.assertEqual(listed['test_name_source'], 'ocr')
        self.assertEqual(listed['name'], 'original-test-name.png')

    def test_manual_test_name_survives_date_changes_reocr_and_restart(self):
        member, identifier, root, _, _ = self.review_fixture()
        original = self.client.get(root).json()
        self.assertEqual(original['test_name'], '血脂、血糖检测')
        edited = self.client.patch(root + '/test-name', json={'test_name': ' 血脂复查（空腹） ', 'revision': original['revision']})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json()['test_name'], '血脂复查（空腹）')
        self.assertEqual(edited.json()['test_name_source'], 'manual')
        self.assertEqual(edited.json()['name'], original['name'])
        self.assertEqual(self.client.patch(root + '/test-name', json={'test_name': '旧页面备注', 'revision': original['revision']}).status_code, 409)
        date_result = self.client.patch(root + '/date', json={'report_date': '2024-01-02', 'revision': edited.json()['revision']}).json()
        self.assertEqual(date_result['test_name'], '血脂复查（空腹）')
        self.assertEqual(self.client.post(root + '/retry').status_code, 409)
        extracted = {'report_date': '2024-01-03', 'date_candidates': [], 'ocr_text': '检测项目：肝功能检测\n葡萄糖 | 5.0 | mmol/L | 3.9-6.1'}
        with patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.main.recognize_report_with_vision', return_value=extracted):
            retried = self.client.post(root + '/retry', json={'confirmed': True, 'destination': VISION_DESTINATION, 'revision': date_result['revision']})
            self.assertEqual(retried.json()['test_name'], '血脂复查（空腹）')
            while process_next_report():
                pass
        self.assertEqual(self.client.get(root).json()['test_name'], '血脂复查（空腹）')
        with TestClient(app) as restarted:
            sign_in(restarted, 'demo', 'Health2026!')
            self.assertEqual(restarted.get(f'/api/v1/members/{member}/reports').json()[0]['test_name'], '血脂复查（空腹）')

    def test_report_test_name_changes_require_member_write_access(self):
        member, identifier, root, _, _ = self.review_fixture()
        revision = self.client.get(root).json()['revision']
        payload = {'test_name': '血脂检测', 'revision': revision}
        self.assertEqual(self.client.patch(f'/api/v1/members/1/reports/{identifier}/test-name', json=payload).status_code, 404)
        for name in ['  ', '多行\n备注', '长' * 81]:
            self.assertEqual(self.client.patch(root + '/test-name', json={**payload, 'test_name': name}).status_code, 422)
        self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'read'})
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.get(root).status_code, 200)
            self.assertEqual(family.patch(root + '/test-name', json=payload).status_code, 403)

    def test_legacy_ocr_text_gets_report_test_name_without_reupload_or_model(self):
        member, identifier, root, _, _ = self.review_fixture()
        with patch('backend.main.recognize_report_with_vision') as ocr, patch('backend.main.model_reply') as model:
            with TestClient(app) as restarted:
                sign_in(restarted, 'demo', 'Health2026!')
                result = restarted.get(root).json()
                self.assertEqual(result['test_name'], '血脂、血糖检测')
            ocr.assert_not_called()
            model.assert_not_called()

    def review_fixture(self, content=None, member_id=None):
        member_id = member_id or self.client.post('/api/v1/members', json={
            'name': '模拟校对档案', 'relation': '家人', 'birthday': '2000-01-01'}).json()['id']
        marker = content or ('review-fixture-' + str(member_id)).encode()
        uploaded = self.client.post(f'/api/v1/members/{member_id}/reports',
            files={'file': ('模拟校对报告.png', b'\x89PNG\r\n\x1a\n' + marker, 'image/png')})
        self.assertEqual(uploaded.status_code, 200)
        identifier = uploaded.json()['id']
        with Session(engine) as db:
            archive = db.get(ReportArchive, identifier)
            archive.ocr_status = 'done'
            archive.report_date = '2024-01-03'
            archive.ocr_text = '葡萄糖 | 5.0 | mmol/L | 3.9-6.1\n低密度脂蛋白胆固醇 | 3.50 | mmol/L | 0.00-3.12\n脂蛋白a | 46 | mg/dl | 1-30'
            db.commit()
        root = f'/api/v1/members/{member_id}/reports/{identifier}'
        reviewed = self.client.get(root + '/review').json()
        payload = {'revision': reviewed['revision'], 'report_date': '2024-01-03', 'confirmed': True,
                   'items': [{key: row[key] for key in ['code', 'value', 'unit', 'condition', 'ref_low', 'ref_high', 'source_index']}
                             for row in reviewed['candidates']]}
        return member_id, identifier, root, reviewed, payload

    def test_report_batch_confirmation_persists_corrected_values_and_is_idempotent(self):
        member, identifier, root, review, payload = self.review_fixture()
        self.assertEqual(review['candidates'][0]['code'], 'glucose')
        self.assertEqual(review['candidates'][0]['condition'], '未注明')
        self.assertEqual(review['candidates'][2]['unit'], 'mg/dL')
        payload['items'][1]['value'] = 3.4
        result = self.client.post(root + '/confirm', json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()['replayed'])
        records = result.json()['confirmation']['records']
        self.assertEqual(len(records), 3)
        self.assertTrue(all(row['measured_at'] == '2024-01-03' and row['report_id'] == identifier for row in records))
        self.assertEqual(next(row for row in records if row['code'] == 'ldl')['value'], 3.4)
        repeat = self.client.post(root + '/confirm', json=payload)
        self.assertEqual(repeat.status_code, 200)
        self.assertTrue(repeat.json()['replayed'])
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/observations').json()), 3)
        with TestClient(app) as restarted:
            sign_in(restarted, 'demo', 'Health2026!')
            persisted = restarted.get(root + '/review').json()['confirmation']
            self.assertEqual(persisted['records'], records)
            self.assertEqual(persisted['snapshot']['items'][1]['source_index'], 1)
        self.assertEqual(self.client.get(root).json()['status'], '已确认入档')
        changed = {**payload, 'items': [{**payload['items'][0], 'value': 5.1}]}
        self.assertEqual(self.client.post(root + '/confirm', json=changed).status_code, 409)

    def test_report_batch_validation_is_atomic_and_rejects_stale_or_unfinished_ocr(self):
        member, identifier, root, review, payload = self.review_fixture()
        invalid_items = [
            [{**payload['items'][0], 'unit': 'kg'}],
            [{**payload['items'][0], 'code': 'unknown'}],
            [{**payload['items'][0], 'source_index': 999}],
            [{**payload['items'][0], 'ref_low': 10, 'ref_high': 1}],
            [{**payload['items'][0], 'code': 'fbg', 'condition': '未注明'}],
            [payload['items'][0], payload['items'][0]],
            [{**payload['items'][0], 'value': -1}],
        ]
        for items in invalid_items:
            self.assertEqual(self.client.post(root + '/confirm', json={**payload, 'items': items}).status_code, 422)
        self.assertEqual(self.client.post(root + '/confirm', json={**payload, 'confirmed': False}).status_code, 422)
        self.assertEqual(self.client.post(root + '/confirm', json={**payload, 'report_date': '2999-01-01'}).status_code, 422)
        self.assertEqual(self.client.post(root + '/confirm', json={**payload, 'revision': review['revision'] + 1}).status_code, 409)
        self.assertFalse(any(row['data_state'] in ('confirmed', 'corrected') for row in self.client.get(f'/api/v1/members/{member}/observations').json()))
        with Session(engine) as db:
            db.get(ReportArchive, identifier).ocr_status = 'processing'
            db.commit()
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 409)
        self.assertEqual(self.client.get(f'/api/v1/members/{member}/observations').json(), [])

    def test_identical_report_files_do_not_duplicate_trends_and_other_members_are_independent(self):
        marker = b'duplicate-confirmation-fixture'
        member, identifier, root, review, payload = self.review_fixture(content=marker)
        other_member, _, other_root, _, other_payload = self.review_fixture(content=marker)
        repeated = self.client.post(f'/api/v1/members/{member}/reports', files={'file': ('renamed-copy.png', b'\x89PNG\r\n\x1a\n' + marker, 'image/png')}).json()
        self.assertEqual(repeated['id'], identifier)
        self.assertTrue(repeated['duplicate'])
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 200)
        self.assertTrue(self.client.post(root + '/confirm', json=payload).json()['replayed'])
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/observations').json()), 3)
        self.assertEqual(self.client.post(other_root + '/confirm', json=other_payload).status_code, 200)
        self.assertEqual(len(self.client.get(f'/api/v1/members/{other_member}/observations').json()), 3)

    def test_report_date_correction_moves_confirmed_records_and_records_audit(self):
        member, identifier, root, _, payload = self.review_fixture()
        self.client.post(root + '/confirm', json=payload)
        revision = self.client.get(root).json()['revision']
        result = self.client.patch(root + '/date', json={'revision': revision, 'report_date': '2023-12-20'})
        self.assertEqual(result.status_code, 200)
        records = self.client.get(f'/api/v1/members/{member}/observations').json()
        self.assertTrue(all(row['measured_at'] == '2023-12-20' for row in records))
        self.assertEqual(self.client.get(root + '/review').json()['confirmation']['report_date'], '2023-12-20')
        self.assertTrue(self.client.post(root + '/confirm', json=payload).json()['replayed'])
        with Session(engine) as db:
            events = list(db.scalars(select(ReportConfirmationEvent).where(ReportConfirmationEvent.report_id == identifier)))
            self.assertEqual([event.kind for event in events], ['confirm', 'date'])

    def test_report_confirmation_requires_both_read_and_write_and_member_ownership(self):
        member, identifier, root, review, payload = self.review_fixture()
        self.assertEqual(self.client.get(f'/api/v1/members/1/reports/{identifier}/review').status_code, 404)
        self.assertEqual(self.client.post(f'/api/v1/members/1/reports/{identifier}/confirm', json=payload).status_code, 404)
        self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'read'})
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.get(root + '/review').status_code, 200)
            self.assertEqual(family.post(root + '/confirm', json=payload).status_code, 403)
        grants = self.client.get(f'/api/v1/members/{member}/grants').json()
        for grant in grants:
            self.client.delete(f'/api/v1/members/{member}/grants/{grant["id"]}')
        self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'write'})
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.get(root + '/review').status_code, 403)
            self.assertEqual(family.post(root + '/confirm', json=payload).status_code, 403)

    def test_existing_manual_report_project_is_not_imported_twice(self):
        member, identifier, root, review, payload = self.review_fixture()
        manual = {'code': 'ldl', 'value': 3.5, 'measured_at': '2024-01-03T08:00', 'condition': '空腹', 'report_id': identifier}
        self.assertEqual(self.client.post(f'/api/v1/members/{member}/observations', json=manual).status_code, 200)
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 409)
        payload['items'] = [row for row in payload['items'] if row['code'] != 'ldl']
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 200)
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/observations').json()), 3)
        self.assertEqual(self.client.post(f'/api/v1/members/{member}/observations', json=manual).status_code, 409)

    def test_concurrent_confirmation_saves_each_indicator_once(self):
        member, identifier, root, review, payload = self.review_fixture()
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(lambda _: self.client.post(root + '/confirm', json=payload), range(2)))
        self.assertEqual([response.status_code for response in responses], [200, 200], [response.text for response in responses])
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/observations').json()), 3)

    def test_confirmed_values_are_sent_to_model_and_old_reports_sort_by_report_date(self):
        member, _, root, review, payload = self.review_fixture()
        payload['report_date'] = '2025-02-01'
        payload['items'] = [{**payload['items'][1], 'value': 2.8, 'condition': '空腹'}]
        self.assertEqual(self.client.post(root + '/confirm', json=payload).status_code, 200)
        _, _, older_root, _, older_payload = self.review_fixture(content=b'older-review-report', member_id=member)
        older_payload['items'] = [{**older_payload['items'][1], 'condition': '空腹'}]
        self.assertEqual(self.client.post(older_root + '/confirm', json=older_payload).status_code, 200)
        records = self.client.get(f'/api/v1/members/{member}/observations').json()
        self.assertEqual([row['measured_at'] for row in records if row['data_state'] in ('confirmed', 'corrected')], ['2025-02-01', '2024-01-03'])
        self.assertEqual(sum(row['data_state'] == 'ocr' for row in records), 4)
        with patch('backend.main.model_configuration', return_value=('', '', '')):
            answer = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '最近血脂有什么变化'}).json()['messages'][1]['content']
            self.assertIn('减少 0.70', answer)
            identifier = int(root.rsplit('/', 1)[1])
            report_answer = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '分析报告', 'report_id': identifier}).json()['messages'][1]['content']
            self.assertIn('人工确认', report_answer)
            self.assertIn('2.8', report_answer)
            self.assertNotIn('3.5', report_answer)
        with patch.dict(os.environ, {'ASSISTANT_API_KEY': 'test', 'ASSISTANT_MODEL': 'test'}), patch('backend.main.model_reply', return_value='已根据确认指标解读') as model:
            identifier = int(root.rsplit('/', 1)[1])
            self.assertEqual(self.client.post(f'/api/v1/members/{member}/assistant/messages', json={
                'content': '分析报告', 'report_id': identifier, 'model_destination': 'https://api.openai.com/v1',
            }).status_code, 200)
            prompt = str(model.call_args.kwargs['evidence'])
            self.assertIn('人工确认', prompt)
            self.assertIn('2.8', prompt)
            self.assertIn('2025-02-01', prompt)
            readings = model.call_args.kwargs['evidence']['当前报告']['检测结果']
            self.assertTrue(any(row['name'] == '脂蛋白(a)' and row['value'] == 46 and row['unit'] == 'mg/dL'
                                for row in readings))
            summary = self.client.get(root + '/saved-analysis').json()['text']
            self.assertEqual(summary, '已根据确认指标解读')
            self.assertIsNone(self.client.get(older_root + '/saved-analysis').json())
            model.assert_called_once()
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.get(root + '/saved-analysis').status_code, 403)
            self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'read'})
            self.assertIsNone(family.get(root + '/saved-analysis').json())
        report = self.client.get(root).json()
        self.assertEqual(self.client.patch(root + '/date', json={'report_date': '2025-02-02', 'revision': report['revision']}).status_code, 200)
        self.assertIsNone(self.client.get(root + '/saved-analysis').json())

    def test_conversations_isolate_messages_model_context_and_persist_titles(self):
        root = '/api/v1/members/1/assistant'
        first = self.client.post(root + '/conversations', json={}).json()['id']
        second = self.client.post(root + '/conversations', json={}).json()['id']
        with patch.dict(os.environ, {'ASSISTANT_API_KEY': 'test', 'ASSISTANT_MODEL': 'test'}), patch('backend.main.model_reply', return_value='测试回复') as model:
            for identifier, text in [(first, '第一段的独立内容'), (second, '第二段的独立内容'), (first, '继续第一段')]:
                response = self.client.post(root + '/messages', json={
                    'conversation_id': identifier, 'content': text, 'model_destination': 'https://api.openai.com/v1',
                })
                self.assertEqual(response.status_code, 200)
            self.assertEqual(model.call_args_list[0].args[1], [])
            self.assertEqual(model.call_args_list[1].args[1], [])
            history = model.call_args_list[2].args[1]
            self.assertEqual(history, [])
        messages = self.client.get(root + f'/messages?conversation_id={first}').json()
        self.assertEqual([row['content'] for row in messages if row['role'] == 'user'], ['第一段的独立内容', '继续第一段'])
        self.assertEqual(self.client.patch(root + f'/conversations/{first}', json={'title': '我的独立对话'}).status_code, 200)
        self.assertEqual(self.client.patch(root + f'/conversations/{first}', json={'title': '  '}).status_code, 422)
        with TestClient(app) as restarted:
            sign_in(restarted, 'demo', 'Health2026!')
            chats = restarted.get(root + '/conversations').json()
            self.assertEqual(next(row for row in chats if row['id'] == first)['title'], '我的独立对话')
            self.assertEqual(restarted.get(root + f'/messages?conversation_id={first}').json(), messages)
        self.assertEqual(self.client.get(f'/api/v1/members/2/assistant/messages?conversation_id={first}').status_code, 404)

    def test_conversation_upload_and_report_lookup_stay_in_their_chat(self):
        root = '/api/v1/members/1/assistant'
        first = self.client.post(root + '/conversations', json={}).json()['id']
        second = self.client.post(root + '/conversations', json={}).json()['id']
        with patch('backend.main.vision_ocr_key', return_value='fixture'):
            uploaded = self.client.post(f'/api/v1/members/1/reports?source=chat&conversation_id={first}', data={'ocr_destination': VISION_DESTINATION},
                files={'file': ('thread-report.png', b'\x89PNG\r\n\x1a\nthread-report', 'image/png')})
        self.assertEqual(uploaded.status_code, 200)
        report_id = uploaded.json()['id']
        extracted = {'report_date': '2024-01-03', 'date_candidates': [], 'ocr_text': '葡萄糖 | 5.0 | mmol/L | 3.9-6.1'}
        with patch.dict(os.environ, {'ASSISTANT_API_KEY': 'test', 'ASSISTANT_MODEL': 'test'}), patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.main.recognize_report_with_vision', return_value=extracted), patch('backend.main.model_reply', return_value='独立报告解读') as model:
            while process_next_report():
                pass
            first_rows = self.client.get(root + f'/messages?conversation_id={first}').json()
            self.assertTrue(any('葡萄糖' in row['content'] and row['mode'] == 'archive' for row in first_rows))
            model.assert_not_called()
            self.assertEqual(first_rows[0]['attachments'][0]['report_id'], report_id)
            self.assertEqual(self.client.get(root + f'/messages?conversation_id={second}').json(), [])
            calls_before = model.call_count
            response = self.client.post(root + '/messages', json={'conversation_id': second, 'content': '分析报告'})
            self.assertEqual(response.json()['messages'][1]['mode'], 'report_selection')
            self.assertEqual(model.call_count, calls_before)
            self.client.post(root + '/messages', json={'conversation_id': first, 'content': '分析报告',
                'report_id': report_id, 'model_destination': 'https://api.openai.com/v1'})
            self.assertIn('thread-report.png', str(self.client.get(root + f'/messages?conversation_id={first}').json()))
            self.assertIn('2024-01-03', str(model.call_args.kwargs['evidence']))
            self.client.post(root + '/messages', json={'conversation_id': first, 'content': '这个严重吗？'})
            self.assertIn('2024-01-03', str(model.call_args.kwargs['evidence']))
            self.assertTrue(model.call_args.kwargs['report_analysis'])

    def test_conversations_are_private_to_accounts_with_same_member_access(self):
        root = '/api/v1/members/1/assistant'
        identifier = self.client.post(root + '/conversations', json={'title': '私有对话'}).json()['id']
        self.client.post('/api/v1/members/1/grants', json={'username': 'family', 'scope': 'read'})
        grant = next(row for row in self.client.get('/api/v1/members/1/grants').json() if row['scope'] == 'read')
        try:
            with TestClient(app) as family:
                sign_in(family, 'family', 'Health2026!')
                self.assertNotIn(identifier, [row['id'] for row in family.get(root + '/conversations').json()])
                self.assertEqual(family.get(root + f'/messages?conversation_id={identifier}').status_code, 404)
                self.assertEqual(family.post(root + '/messages', json={'conversation_id': identifier, 'content': '你好'}).status_code, 404)
                self.assertEqual(family.patch(root + f'/conversations/{identifier}', json={'title': '越权'}).status_code, 404)
        finally:
            self.client.delete(f'/api/v1/members/1/grants/{grant["id"]}')

    def test_member_profile_edit_requires_manage_and_valid_date(self):
        created = self.client.post('/api/v1/members', json={'name': '编辑测试', 'relation': '家人', 'birthday': '2000-01-01'}).json()
        path = f'/api/v1/members/{created["id"]}'
        updated = {'name': '已编辑', 'relation': '本人', 'birthday': '2001-02-03', 'note': '已保存备注'}
        self.assertEqual(self.client.put(path, json=updated).status_code, 200)
        self.assertEqual(next(row for row in self.client.get('/api/v1/members').json() if row['id'] == created['id'])['note'], '已保存备注')
        self.assertEqual(self.client.put(path, json={**updated, 'birthday': '2999-01-01'}).status_code, 422)
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.put(path, json=updated).status_code, 403)

    def test_chat_upload_has_persistent_attachment_and_timestamps(self):
        root = '/api/v1/members/1'
        chat = self.client.post(root + '/assistant/conversations', json={}).json()['id']
        path = root + f'/reports?source=chat&batch=true&conversation_id={chat}'
        files = [('file', (f'chat-image-{n}.png', b'\x89PNG\r\n\x1a\nchat-image-' + bytes([n]), 'image/png')) for n in (1, 2)]
        fields = {'content': '帮我对照这两张图', 'upload_token': '1' * 36}
        uploaded = self.client.post(path, files=files, data=fields)
        self.assertEqual(uploaded.status_code, 200)
        reports = uploaded.json()['reports']
        report_ids = [report['id'] for report in reports]
        self.assertTrue(all(report['ocr_status'] == 'failed' for report in reports))
        self.assertEqual(self.client.post(path, files=files, data=fields).status_code, 200)
        history = self.client.get(root + f'/assistant/messages?conversation_id={chat}').json()
        messages = [row for row in history if row['content'] == fields['content']]
        self.assertEqual(len(messages), 1)
        message = messages[0]
        self.assertEqual([attachment['report_id'] for attachment in message['attachments']], report_ids)
        self.assertEqual(message["attachments"][0]["mime"], "image/png")
        self.assertIsNotNone(datetime.fromisoformat(message["created_at"]).tzinfo)
        with TestClient(app) as restarted:
            sign_in(restarted, "demo", "Health2026!")
            rows = restarted.get("/api/v1/members/1/assistant/messages").json()
            persisted = next(row for row in rows if row["id"] == message["id"])
            self.assertEqual(persisted["attachments"], message["attachments"])
            self.assertEqual(persisted["created_at"], message["created_at"])
        reply = self.client.post("/api/v1/members/1/assistant/messages", json={"content": "你好"}).json()["messages"]
        self.assertLessEqual(datetime.fromisoformat(reply[0]["created_at"]), datetime.fromisoformat(reply[1]["created_at"]))
        self.assertEqual(reply[0]["attachments"], [])

    def test_legacy_image_messages_are_backfilled_without_inventing_text_times(self):
        member_id = self.client.post("/api/v1/members", json={
            "name": "历史消息测试", "relation": "家人", "birthday": "2000-01-01",
        }).json()["id"]
        with Session(engine) as db:
            reports = [Report(member_id=member_id, name="legacy-duplicate.png", mime="image/png", file_key=f"legacy-{index}", created_at=f"2025-01-0{index}T12:30:00")
                       for index in [1, 2]]
            uploads = [AssistantMessage(member_id=member_id, account_id=1, role="user", content="上传报告「legacy-duplicate.png」") for _ in [1, 2]]
            plain = AssistantMessage(member_id=member_id, account_id=1, role="user", content="legacy text without timestamp")
            db.add_all([*reports, *uploads, plain])
            db.commit()
            report_ids = [report.id for report in reports]
            message_ids = [message.id for message in uploads]
            plain_id = plain.id
        with TestClient(app) as restarted:
            sign_in(restarted, "demo", "Health2026!")
            rows = restarted.get(f"/api/v1/members/{member_id}/assistant/messages").json()
            for message_id, report_id in zip(message_ids, report_ids):
                row = next(row for row in rows if row["id"] == message_id)
                self.assertEqual(row["attachments"][0]["report_id"], report_id)
                self.assertTrue(row["created_at"].endswith("+00:00"))
            unknown = next(row for row in rows if row["id"] == plain_id)
            self.assertIsNone(unknown["created_at"])
    def test_deepseek_upload_updates_receipt_without_chat_model(self):
        extracted = {"report_date": "2024-01-03", "date_candidates": [],
                     "ocr_text": "葡萄糖 | 5.0 | mmol/L | 3.9-6.1"}
        with patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.main.recognize_report_with_vision', return_value=extracted), patch('backend.main.model_reply') as model:
            uploaded = self.client.post('/api/v1/members/1/reports?source=chat', data={'ocr_destination': VISION_DESTINATION},
                files={'file': ('automatic.pdf', b'%PDF-1.4\nautomatic-fixture\n%%EOF', 'application/pdf')})
            identifier = uploaded.json()['id']
            self.assertEqual(uploaded.json()['ocr_status'], 'queued')
            while process_next_report():
                pass
            model.assert_not_called()
        history = self.client.get("/api/v1/members/1/assistant/messages").json()
        self.assertTrue(any("葡萄糖" in row["content"] and row["mode"] == "archive" for row in history))
        report = self.client.get(f"/api/v1/members/1/reports/{identifier}").json()
        self.assertEqual(report["ocr_status"], "done")
        self.assertEqual(report['ocr_engine'], 'deepseek')
        self.assertIsNone(self.client.get(f"/api/v1/members/1/reports/{identifier}/saved-analysis").json())

    def test_incomplete_ocr_rows_are_not_interpreted_as_results(self):
        self.assertEqual(extract_indicators("总胆汁酸 | 0.00-5.20"), [])
        without_range = extract_indicators("谷草转氨酶 | 105 | IU/L")
        self.assertEqual(without_range[0]["value"], "105")
        self.assertEqual(without_range[0]["flag"], "未提供参考范围")
        items = extract_indicators("脂蛋白a | 46 | ↑mg/dl | 1-30")
        self.assertEqual(items[0]["unit"], "mg/dl")
        self.assertEqual(items[0]["flag"], "高于报告范围")

    def setUp(self):
        # Integration fixtures supply the clinician's draft locally. Semantic review
        # has its own protocol tests and real-provider browser acceptance run.
        from backend.report_pipeline import Finding, Review

        def fixture_review(blocks, evidence, question, hints):
            return Review(issues=[Finding(block=i, reason=reason, kind='source_check') for i, reason in hints.items()],
                          independent=[i for i in range(len(blocks)) if i not in hints])

        reviewer = patch('backend.main.review_report_blocks', side_effect=fixture_review)
        reviewer.start()
        self.addCleanup(reviewer.stop)
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        result = sign_in(self.client, "demo", "Health2026!")
        self.assertEqual(result.status_code, 200)

    def tearDown(self):
        self.context.__exit__(None, None, None)

    def test_health_record_and_persistence(self):
        payload = {"code": "ldl", "value": 2.5, "measured_at": "2025-01-01T08:00", "condition": "空腹", "note": "integration test"}
        result = self.client.post("/api/v1/members/1/observations", json=payload)
        self.assertEqual(result.status_code, 200)
        identifier = result.json()["id"]
        with TestClient(app) as second:
            sign_in(second, "demo", "Health2026!")
            rows = second.get("/api/v1/members/1/observations").json()
            self.assertTrue(any(row["id"] == identifier for row in rows))
        self.assertEqual(self.client.post("/api/v1/members/1/observations", json={**payload, "ref_low": 8, "ref_high": 1}).status_code, 422)

    def test_report_dates_ignore_birthday_and_choose_report_date(self):
        selected, candidates = extract_dates([(1, "出生日期：1968-05-16\n采样时间：2024/01/02\n报告日期：2024年01月03日")])
        self.assertEqual(selected, "2024-01-03")
        self.assertEqual(len(candidates), 2)
        selected, candidates = extract_dates([(1, "报告日期：2024-01-02\n报告日期：2024-01-03")])
        self.assertIsNone(selected)
        self.assertEqual(len(candidates), 2)
        self.assertEqual(extract_dates([(1, "报告日期：2024-02-30")]), (None, []))
        self.assertEqual(extract_dates([(1, "报告日期：\n20240103")])[0], "2024-01-03")
        self.assertEqual(extract_dates([(1, "报告日期：2024-01-0310:00")])[0], "2024-01-03")

    def test_legacy_report_gets_archive_metadata_on_startup(self):
        with Session(engine) as db:
            legacy = Report(member_id=3, name="legacy.png", mime="image/png", file_key="old-file", created_at="2023-01-01T09:00")
            db.add(legacy)
            db.commit()
            identifier = legacy.id
        with TestClient(app) as restarted:
            sign_in(restarted, "demo", "Health2026!")
            rows = restarted.get("/api/v1/members/3/reports").json()
            restored = next(row for row in rows if row["id"] == identifier)
            self.assertIsNone(restored["report_date"])
            self.assertEqual(restored["ocr_status"], "failed")

    def test_report_sort_date_confirmation_and_version(self):
        identifiers = []
        for name in ["newer", "older", "unknown"]:
            result = self.client.post("/api/v1/members/2/reports", files={"file": (name + ".pdf", b"%PDF-1.4\n" + name.encode() + b"\n%%EOF", "application/pdf")})
            identifiers.append(result.json()["id"])
        for identifier, report_date in zip(identifiers, ["2025-03-02", "2024-01-02"]):
            path = f"/api/v1/members/2/reports/{identifier}/date"
            self.assertEqual(self.client.patch(path, json={"report_date": report_date, "revision": 1}).status_code, 200)
            self.assertEqual(self.client.patch(path, json={"report_date": report_date, "revision": 1}).status_code, 409)
        newest = self.client.get("/api/v1/members/2/reports").json()
        self.assertEqual([r["id"] for r in newest], identifiers)
        oldest = self.client.get("/api/v1/members/2/reports?sort=oldest").json()
        self.assertEqual([r["id"] for r in oldest], [identifiers[1], identifiers[0], identifiers[2]])
        with TestClient(app) as family:
            sign_in(family, "family", "Health2026!")
            self.assertEqual(family.get(f"/api/v1/members/2/reports/{identifiers[0]}").status_code, 403)
            self.assertEqual(family.patch(f"/api/v1/members/2/reports/{identifiers[0]}/date", json={"report_date": "2023-01-01", "revision": 2}).status_code, 403)
            self.assertEqual(family.post("/api/v1/members/1/assistant/messages",
                json={"content": "分析报告", "report_id": identifiers[0]}).status_code, 403)

    def test_real_image_ocr_and_manual_date_survives_retry(self):
        image = Image.new("RGB", (1400, 900), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 48)
        draw.text((70, 70), "模拟检验报告（功能测试）", font=font, fill="black")
        draw.text((70, 220), "出生日期：1968-05-16", font=font, fill="black")
        draw.text((70, 350), "采样时间：2024-01-02 08:30", font=font, fill="black")
        draw.text((70, 480), "报告日期：2024-01-03 10:00", font=font, fill="black")
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        page = ReportPage.model_validate({'dates': ['采样时间：2024-01-02', '报告日期：2024-01-03'],
            'rows': [{'name': '葡萄糖', 'value': '5.0', 'unit': 'mmol/L', 'reference': '3.9-6.1'}]})
        with patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.report_vision_ocr._read_page', return_value=page):
            result = self.client.post('/api/v1/members/1/reports?source=chat', data={'ocr_destination': VISION_DESTINATION},
                files={'file': ('ocr-sample.png', stream.getvalue(), 'image/png')})
            identifier = result.json()['id']
            while process_next_report():
                pass
        path = f"/api/v1/members/1/reports/{identifier}"
        detail = self.client.get(path).json()
        self.assertEqual(detail["ocr_status"], "done", detail.get("ocr_error"))
        self.assertEqual(detail["report_date"], "2024-01-03", detail.get("ocr_text"))
        self.assertIn("indicators", detail)
        model_reply = {"choices": [{"message": {"content": "根据报告原文整理的测试回复"}}]}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "test-model"}):
            with patch("backend.main.httpx.Client") as mocked:
                response = mocked.return_value.__enter__.return_value.post.return_value
                response.json.return_value = model_reply
                answer = self.client.post("/api/v1/members/1/assistant/messages",
                    json={"content": "整理报告", "report_id": identifier, "model_destination": "https://api.openai.com/v1"})
                self.assertEqual(answer.status_code, 200)
                self.assertEqual(answer.json()["messages"][1]["mode"], "model")
                call = mocked.return_value.__enter__.return_value.post.call_args
                self.assertIn("报告日期", call.kwargs["json"]["messages"][1]["content"])
                self.assertIn('"当前报告"', call.kwargs["json"]["messages"][1]["content"])
                self.assertIn('"检测结果"', call.kwargs["json"]["messages"][1]["content"])
                self.assertNotIn('"文字"', call.kwargs["json"]["messages"][1]["content"])
                self.assertIn("https://api.openai.com/v1/chat/completions", call.args[0])
        self.assertEqual(self.client.get(path + "/thumbnail").status_code, 200)
        corrected = self.client.patch(path + "/date", json={"report_date": "2023-12-31", "revision": detail["revision"]})
        self.assertEqual(corrected.status_code, 200)
        with patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.report_vision_ocr._read_page', side_effect=VisionOCRError('测试识别失败')):
            revision = corrected.json()['revision']
            retried = self.client.post(path + '/retry', json={'confirmed': True, 'destination': VISION_DESTINATION, 'revision': revision})
            self.assertEqual(retried.status_code, 200, retried.text)
            while process_next_report():
                pass
        detail = self.client.get(path).json()
        self.assertEqual(detail["report_date"], "2023-12-31")
        self.assertEqual(detail["date_source"], "manual")
        self.assertEqual(detail['ocr_status'], 'done')
        self.assertEqual(detail['vision_ocr_error'], '测试识别失败')
        self.assertTrue(detail['indicators'])
        scan = io.BytesIO()
        image.save(scan, format="PDF", resolution=120)
        with patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.report_vision_ocr._read_page', return_value=page):
            uploaded_pdf = self.client.post('/api/v1/members/1/reports', data={'ocr_destination': VISION_DESTINATION},
                files={'file': ('scan.pdf', scan.getvalue(), 'application/pdf')})
            pdf_id = uploaded_pdf.json()['id']
            while process_next_report():
                pass
        scanned = self.client.get(f"/api/v1/members/1/reports/{pdf_id}").json()
        self.assertEqual(scanned["ocr_status"], "done", scanned.get("ocr_error"))
        self.assertEqual(scanned["report_date"], "2024-01-03", scanned.get("ocr_text"))

    def test_scope_and_revocation(self):
        with TestClient(app) as family:
            sign_in(family, "family", "Health2026!")
            self.assertEqual(family.get("/api/v1/members/1/observations").status_code, 403)
            self.assertEqual(family.get("/api/v1/members/1/plans").status_code, 200)
            self.assertEqual(family.get("/api/v1/members/2/plans").status_code, 403)
            grants = self.client.get("/api/v1/members/1/grants").json()
            permission = next(item for item in grants if item["scope"] == "supervise")
            self.assertEqual(self.client.delete(f'/api/v1/members/1/grants/{permission["id"]}').status_code, 200)
            self.assertEqual(family.get("/api/v1/members/1/plans").status_code, 403)
            self.client.post("/api/v1/members/1/grants", json={"username": "family", "scope": "supervise"})

    def test_report_ownership_and_file_validation(self):
        self.assertEqual(self.client.post("/api/v1/members/1/reports", files={"file": ("bad.pdf", b"<script>", "application/pdf")}).status_code, 422)
        upload = self.client.post("/api/v1/members/1/reports", files={"file": ("sample.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
        self.assertEqual(upload.status_code, 200)
        report_id = upload.json()["id"]
        self.assertEqual(self.client.get(f"/api/v1/members/2/reports/{report_id}/file").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/members/1/reports/{report_id}/file").status_code, 200)
        result = self.client.post("/api/v1/members/2/observations", json={"code": "ldl", "value": 2, "measured_at": "2025-01-01T08:00", "condition": "空腹", "report_id": report_id})
        self.assertEqual(result.status_code, 422)

    def test_checkin_retry_and_member_mismatch(self):
        today = str(date.today())
        plan = self.client.post("/api/v1/members/1/plans", json={"title": "测试计划", "kind": "运动", "start": today, "end": today}).json()
        path = f'/api/v1/members/1/plans/{plan["id"]}/logs/{today}'
        for state in ["完成", "完成", "未完成"]:
            self.assertEqual(self.client.put(path, json={"state": state}).status_code, 200)
        rows = self.client.get("/api/v1/members/1/plans").json()
        updated = next(row for row in rows if row["id"] == plan["id"])
        self.assertEqual(len(updated["logs"]), 1)
        self.assertEqual(updated["logs"][0]["state"], "未完成")
        bad = f'/api/v1/members/2/plans/{plan["id"]}/logs/{today}'
        self.assertEqual(self.client.put(bad, json={"state": "完成"}).status_code, 404)

    def test_logout_invalidates_session(self):
        self.client.delete("/api/v1/sessions")
        self.assertEqual(self.client.get("/api/v1/members").status_code, 401)
        self.assertEqual(sign_in(self.client, "demo", "wrong").status_code, 401)

    def test_assistant_uses_member_records_and_saves_history(self):
        result = self.client.post("/api/v1/members/1/assistant/messages", json={"content": "最近血压指标怎么样？"})
        self.assertEqual(result.status_code, 200)
        answer = result.json()["messages"][1]
        self.assertIn("收缩压", answer["content"])
        self.assertIn("记录 #", answer["content"])
        self.assertEqual(answer["mode"], "archive")
        history = self.client.get("/api/v1/members/1/assistant/messages").json()
        self.assertTrue(any(row["id"] == answer["id"] for row in history))
        self.assertEqual(self.client.get("/api/v1/members/2/assistant/messages").json(), [])
        self.assertEqual(self.client.post("/api/v1/members/1/assistant/messages", json={"content": "  "}).status_code, 422)
        with TestClient(app) as family:
            sign_in(family, "family", "Health2026!")
            self.assertEqual(family.get("/api/v1/members/1/assistant/messages").status_code, 403)
            self.assertEqual(family.post("/api/v1/members/2/assistant/messages", json={"content": "健康指标"}).status_code, 403)

    def test_assistant_respects_revoked_plan_permissions(self):
        self.client.post("/api/v1/members/1/grants", json={"username": "family", "scope": "read"})
        with TestClient(app) as family:
            sign_in(family, "family", "Health2026!")
            answer = family.post("/api/v1/members/1/assistant/messages", json={"content": "今天的计划完成了吗？"})
            self.assertEqual(answer.status_code, 200)
            self.assertIn("散步", answer.json()["messages"][1]["content"])
            permissions = self.client.get("/api/v1/members/1/grants").json()
            permission = next(item for item in permissions if item["scope"] == "supervise")
            self.client.delete(f'/api/v1/members/1/grants/{permission["id"]}')
            self.assertEqual(family.get("/api/v1/members/1/assistant/messages").json(), [])
            result = family.post("/api/v1/members/1/assistant/messages", json={"content": "今天的计划完成了吗？"})
            self.assertIn("没有", result.json()["messages"][1]["content"])
            self.assertNotIn("散步", result.json()["messages"][1]["content"])
            self.client.post("/api/v1/members/1/grants", json={"username": "family", "scope": "supervise"})
            permission = next(item for item in permissions if item["scope"] == "read")
            self.client.delete(f'/api/v1/members/1/grants/{permission["id"]}')


if __name__ == "__main__":
    try:
        result = unittest.main(exit=False)
    finally:
        engine.dispose()
        temporary.cleanup()
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
