"""Offline regressions for report-driven retrieval and citation guards."""

import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.assistant_evidence import citation_issue
from backend.indicator_catalog import candidate_fields
from backend.knowledge import Base, KnowledgeChunk, KnowledgeDocument
from backend.knowledge_import import _page_blocks
from backend.knowledge_relevance import plan_search, retrieve_report
from backend.main import Account, AssistantInput, Member, REPORT_UPLOAD_HELP, answer_assistant
from backend.medical_context import assemble_report_context, current_report_evidence, selected_report_values, validate_report_answer
from backend.report_pipeline import model_evidence, review_blocks
from backend.report_analysis import extract_indicators

LIPIDS = 'LDL-C 3.62 mmol/L 0–3.4\nLp(a) 491.6 mg/L 0–300\nApoE 55 mg/L 27–45'
PROFILE = {'年龄': 46, '性别': '男'}
PASTED_LIPIDS = ('体检报告 年龄\t46岁 性别\t男 项目\t结果\t参考范围\t单位 '
                 'LDL-C\t3.62\t0–3.4\tmmol/L\tLp(a)\t491.6\t0–300\tmg/L\tApoE\t55\t27–45\tmg/L')


def findings(text):
    return current_report_evidence(1, '2025-01-03', candidate_fields(extract_indicators(text)), [])


class ReportRetrievalTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://')
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        offline = patch('backend.knowledge._vector_queries', return_value=[])
        offline.start()
        self.addCleanup(offline.stop)

    def put(self, title, section, text, *, enabled=True):
        digest = hashlib.sha256(text.encode()).hexdigest()
        document = KnowledgeDocument(source_key=digest, title=title, version='Regression fixture', publisher='Fixture',
                                     url='https://example.test/source', rights='Test only', review_state='approved', enabled=enabled)
        self.db.add(document)
        self.db.flush()
        chunk = KnowledgeChunk(document_id=document.id, entry_key='body', digest=digest,
            title=section, section=section, chapter_path=section, summary=text, original_text=text, category='full_text',
            topic='fixture', keywords=[], audience='', applicability='', required_facts=[],
            page='9', physical_page=11, review_state='approved', enabled=enabled)
        self.db.add(chunk)
        self.db.flush()
        return f'KB-{chunk.id:03}'

    def test_report_abbreviations_and_query_expansion(self):
        result = findings(LIPIDS)
        self.assertEqual(result['abnormal_codes'], ['apoe', 'ldl', 'lpa_mg_l'])
        self.assertEqual([(row['value'], row['unit']) for row in result['usable_ocr_candidates']],
                         [(3.62, 'mmol/L'), (491.6, 'mg/L'), (55, 'mg/L')])
        self.assertFalse(extract_indicators('non-HDL-C 3.9 mmol/L'))
        plan = plan_search('帮我分析一下', [result], PROFILE)
        self.assertEqual(set(plan.indicators), {'ldl', 'lpa', 'apoe'})
        self.assertIn('lipoprotein(a)', plan.keywords)
        self.assertTrue(any('成人 男' in phrase for phrase in plan.phrases))
        self.assertTrue(all('491.6' not in phrase for phrase in plan.phrases))

    def test_clinical_rerank_does_not_confuse_similar_markers(self):
        ldl = self.put('Guideline for lipid management', 'LDL-C testing and risk assessment',
                       'LDL-C measurement and risk assessment guide interpretation in adults with dyslipidemia.')
        lpa = self.put('Guideline for lipid management', 'Lipoprotein(a) testing',
                       'Lipoprotein (a) elevations inform cardiovascular risk assessment. Interpret Lp(a) measurement with its unit.')
        self.put('Guideline for lipid management', 'Small, dense LDL particle testing',
                 'Small, dense LDL-C is a subfraction used in research on lipid risk. This is an sdLDL measurement.')
        self.put('Guideline for lipid management', 'Familial hypercholesterolemia',
                 'Genetic diagnosis may involve genetic testing of ApoE and ApoB. This risk assessment is for familial cases.')
        self.put('Hypertension guideline', 'Pregnancy and hypertension',
                 'Elevated blood pressure in pregnancy and the role of LDL-C screening for cardiovascular risk.')
        self.put('Anatomy textbook', 'Components of breast milk',
                 'The composition of breast milk changes with diet. Milk cholesterol is described here.')
        found, audit = retrieve_report(self.db, '帮我分析一下', [findings(LIPIDS)], PROFILE, facts={'adult'})
        self.assertEqual({row['id'] for row in found}, {ldl, lpa})
        self.assertEqual(audit['uncovered'], ['apoe'])
        self.assertEqual(audit['retrieval_mode'], 'lexical')
        self.assertTrue(all(row['printed_page'] == '9' and row['physical_page'] == 11 for row in found))

    def test_other_domains_and_evidence_absence(self):
        alt = self.put('Evaluation of abnormal liver enzymes', 'Interpretation and follow-up of elevated ALT',
                       'Elevated alanine aminotransferase (ALT) warrants clinical evaluation of liver enzymes and follow-up testing.')
        self.put('Lipid management', 'Statins and adverse reactions',
                 'ALT elevation during statin drug therapy can prompt clinical assessment and follow-up monitoring.')
        self.put('Guideline for lipid management', 'LDL-C risk assessment',
                 'LDL-C and dyslipidemia matter to clinical risk assessment.', enabled=False)
        found, _ = retrieve_report(self.db, '这项异常需要怎么复查？',
                                   [findings('谷丙转氨酶 85 IU/L 7–40')], PROFILE, facts={'adult'})
        self.assertEqual([row['id'] for row in found], [alt])
        found, _ = retrieve_report(self.db, '帮我分析一下', [findings(LIPIDS)], PROFILE, facts={'adult'})
        self.assertEqual(found, [])
        found, _ = retrieve_report(self.db, '帮我解读这份报告', [findings('无指标')], PROFILE, facts={'adult'})
        self.assertEqual(found, [])

    def test_age_applicability_keeps_general_explanations(self):
        self.put('Adult hypertension', 'Adult systolic blood pressure threshold',
                 'Adults with systolic blood pressure of 140 mmHg have a clinical threshold for diagnosis.')
        general = self.put('Physiology textbook', 'Blood pressure measurement',
                           'Systolic blood pressure measures arterial pressure during contraction. Measurement requires attention to cuff size.')
        result, audit = retrieve_report(self.db, '收缩压怎么测量',
                                        [findings('收缩压 139 mmHg 80–119')], {'年龄': 12, '性别': '女'})
        self.assertEqual([row['id'] for row in result], [general])
        self.assertIn('adult_only', audit['excluded_by_population'])

    def test_citations_reject_copied_passages_and_unknown_sources(self):
        source = 'This source discusses several components of clinical evaluation and can be verified in the source panel. ' * 2
        evidence = {'医学依据': [{'id': 'KB-101', 'excerpt': source}], '报告证据': {'REPORT-001': 1}}
        self.assertIsNone(citation_issue('该报告资料有限，还需结合病史。[REPORT-001]', evidence))
        self.assertIsNotNone(citation_issue('个人风险已经确定。[KB-777]', evidence))
        self.assertIsNotNone(citation_issue(source + '[KB-101]', evidence))

    def test_citation_padding_does_not_discard_the_valid_claim(self):
        from backend.assistant_evidence import cited_ids, validated_model_text
        evidence = {'报告证据': {'REPORT-019': 19}, '医学依据': [{'id': 'KB-042'}]}
        draft = '本次报告记载了检测结果【REPORT-19】。一般信息见 [kb-42]。'
        normalized = validated_model_text(draft)
        self.assertEqual(cited_ids(normalized), ['REPORT-019', 'KB-042'])
        self.assertIn('[REPORT-019]', normalized)
        self.assertIsNone(citation_issue(normalized, evidence))
        self.assertIsNotNone(citation_issue('来自另一个报告 [REPORT-018]。', evidence))

    def test_clinical_limits_require_matching_sentence_source_type_and_value(self):
        evidence = {'医学依据': [
            {'id': 'KB-101', 'matched_indicators': ['ldl'], 'evidence_types': ['treatment_target'],
             'excerpt': 'For this risk group the LDL-C treatment target is below 1.8 mmol/L.'},
            {'id': 'KB-102', 'matched_indicators': ['fbg'], 'evidence_types': ['clinical_threshold'],
             'excerpt': '空腹血糖的诊断界值为7.0 mmol/L。'},
            {'id': 'KB-103', 'matched_indicators': ['lpa'], 'evidence_types': ['risk_enhancer'],
             'excerpt': 'Lp(a) is a risk enhancer at 50 mg/dL.'},
        ]}
        self.assertIsNone(citation_issue('该风险组 LDL-C 的治疗目标低于 1.8 mmol/L。[KB-101]', evidence))
        self.assertIsNone(citation_issue('空腹血糖诊断界值 7.0 mmol/L [KB-102]。', evidence))
        self.assertIsNone(citation_issue('Lp(a) 风险增强阈值为 500 mg/L [KB-103]。', evidence))
        for claim in (
            'LDL-C 治疗目标低于 1.7 mmol/L [KB-101]。',
            'LDL-C 诊断界值为 1.8 mmol/L [KB-101]。',
            'LDL-C 治疗目标低于 1.8 mmol/L。空腹血糖诊断界值 7.0 mmol/L [KB-102]。',
            '空腹血糖诊断界值为 7.0 mmol/L [KB-101] [KB-102]。',
            'Lp(a) 风险增强阈值为 125 nmol/L [KB-103]。',
            '诊室血压 ≥140/90 mmHg 才达到高血压诊断阈值。',
            '如果多次达到或超过 135/85 mmHg（家庭），请医生评估。',
            '空腹血糖受损的起点是 6.1 mmol/L。',
            '根据某某医学指南，建议讨论进一步检查。',
            '您属于极高危人群。',
            '建议立即停药。',
        ):
            with self.subTest(claim=claim):
                self.assertIsNotNone(citation_issue(claim, evidence))
        self.assertIsNone(citation_issue('一般来说，既往的检测条件会影响数值能否直接比较。', {}))

    def test_review_receives_each_claim_and_each_citation(self):
        evidence = {'医学依据': [{'id': 'KB-101', 'excerpt': 'Source one.'}, {'id': 'KB-102', 'excerpt': 'Source two.'}]}
        def review(_, __, payload, **kwargs):
            packet = json.loads(payload)
            self.assertEqual([['KB-101', 'KB-102'], ['REPORT-001']],
                             [claim['需核对的编号'] for claim in packet['逐句引用']])
            return '{"issues":[{"block":0,"kind":"source_check","reason":"KB-102 不支持前句"}]}'
        result = review_blocks(['文献结论 [KB-101] [KB-102]。本次检测正常 [REPORT-001]。'],
                               evidence, {}, {}, review)
        self.assertEqual('source_check', result.issues[0].kind)

    def test_report_units_and_lab_bounds_are_verified_against_readings(self):
        report = findings('Lp(a) 420 mg/L 0–300\n肌酐 88.4 μmol/L 45–110\nTSH 4.5 μIU/mL 0.3–4.5')
        context = assemble_report_context(report, [], [], [], [], [])
        for claim in ('Lp(a) 420 mg/L，折合 42 mg/dL。', '肌酐 1 mg/dL。',
                      '促甲状腺激素 4.5 mIU/L，报告参考上限 4.5 μIU/mL。'):
            self.assertTrue(validate_report_answer(claim, context)[0], claim)
        for claim in ('Lp(a) 420 mg/L，折合 105 nmol/L。', 'Lp(a) 420 mg/L，折合 4.2 mg/dL。',
                      '肌酐 88.4 mg/dL。', '促甲状腺激素 4.5 mIU/L，实验室参考上限 10 mIU/L。'):
            self.assertFalse(validate_report_answer(claim, context)[0], claim)

    def test_percentage_points_are_not_relative_percent_change(self):
        previous = current_report_evidence(2, '2024-02-01',
            candidate_fields(extract_indicators('HbA1c 6.0 % 4–6.0')), [])
        context = assemble_report_context(findings('HbA1c 5.7 % 4–6.0'),
                                          selected_report_values(previous), [], [], [], [])
        self.assertTrue(validate_report_answer('糖化血红蛋白下降 0.3 个百分点。', context)[0])
        self.assertTrue(validate_report_answer('糖化血红蛋白下降 5%。', context)[0])
        self.assertFalse(validate_report_answer('糖化血红蛋白下降 0.3%。', context)[0])

    def test_pdf_keeps_clinical_headings_and_running_page_numbers(self):
        headings = []
        blocks, page = _page_blocks(
            '8 Example A, et al. Journal 2026;0:1–12. doi:10.5000/fixture\nGuideline\n'
            'INVESTIGATION OF ABNORMAL LIVER BLOOD TESTS\nBody text.\nREFERENCES\n18 Example A. ALT assay article.',
            headings, 8)
        self.assertEqual(page, '8')
        self.assertEqual([row['text'] for row in blocks if row['kind'] == 'heading'],
                         ['INVESTIGATION OF ABNORMAL LIVER BLOOD TESTS', 'REFERENCES'])
        self.assertEqual('REFERENCES', blocks[-1]['chapter_path'])
        continued, page = _page_blocks(
            'Example A, et al. Journal 2026;0:1–12. doi:10.5000/fixture 9\nGuideline\n19 Example B. More bibliography.',
            headings, 9)
        self.assertEqual(page, '9')
        self.assertEqual('REFERENCES', continued[0]['chapter_path'])

    def test_cited_population_effect_is_distinct_from_a_personal_trend(self):
        report = findings('LDL-C 3.8 mmol/L 0–3.4')
        context = assemble_report_context(report, [], [], [], [], [])
        context['医学依据'] = [{'id': 'KB-101'}]
        sentence = '荟萃分析中，LDL-C 每降低 1 mmol/L，心血管事件下降 20% [KB-101]。'
        self.assertTrue(validate_report_answer(sentence, context)[0])
        self.assertFalse(validate_report_answer(sentence.replace('KB-101', 'KB-999'), context)[0])
        self.assertFalse(validate_report_answer('根据研究，你的心血管风险下降 20% [KB-101]。', context)[0])

    def test_multidisease_retrieval_coverage_and_grounding(self):
        sources = {
            'lipid-ldl': self.put('Guideline for lipid management', 'LDL-C assessment and risk stratification',
                'Dyslipidemia and LDL-C measurement are considered in cardiovascular risk assessment. LDL-C treatment targets depend on risk.'),
            'lipid-lpa': self.put('Guideline for dyslipidemia', 'Lipoprotein(a) testing and risk assessment',
                'Lp(a) and LDL-C can inform cardiovascular risk assessment in adults with dyslipidemia. Lp(a) is a risk modifier.'),
            'bp-adult': self.put('Adult hypertension guideline', 'Adult blood pressure measurement',
                'In adults, systolic blood pressure and diastolic blood pressure require standardized clinical measurement and risk assessment.'),
            'glucose-fpg': self.put('Blood glucose diagnosis guidance', 'Fasting plasma glucose clinical diagnosis',
                'Fasting plasma glucose (FPG) is a blood glucose measurement. Diagnostic criteria require an appropriate sample and confirmation.'),
            'liver-adult': self.put('Evaluation of abnormal liver enzymes', 'Alanine aminotransferase and aspartate aminotransferase follow-up',
                'ALT and AST are liver enzymes. Abnormal liver enzymes require clinical assessment and follow-up in context.'),
            'kidney-creatinine': self.put('Clinical guideline on chronic kidney disease', 'Creatinine measurement and kidney function',
                'Creatinine measurement is used for assessment of kidney function. A single result cannot establish chronic kidney disease.'),
            'blood-count': self.put('Guideline for the evaluation of the complete blood count', 'Hemoglobin and platelet count assessment',
                'Clinical assessment of low hemoglobin and elevated platelet count includes symptoms and comparison with prior blood counts.'),
            'thyroid-function': self.put('Guideline for thyroid function testing', 'TSH and free thyroxine measurement',
                'Thyroid-stimulating hormone (TSH) and free thyroxine (FT4) are assessed together in thyroid function testing.'),
        }
        self.put('Guideline for lipid management', 'Familial hypercholesterolemia',
                 'ApoE genotype can inform genetic diagnosis. This concerns variants, not blood ApoE measurement.')
        cases = json.loads((Path(__file__).parent / 'knowledge_data' / 'rag_report_cases.json').read_text(encoding='utf-8'))
        for case in cases:
            with self.subTest(case=case['case']):
                report = findings(case['readings'])
                profile = case['profile']
                evidence, audit = retrieve_report(self.db, case['question'], [report], profile,
                    facts={'adult'} if profile['年龄'] >= 18 else set())
                expected = {sources[name] for name in case['expected_sources']}
                actual = {item['id'] for item in evidence}
                self.assertEqual(expected, actual, audit)
                self.assertEqual(set(case['expected_uncovered']), set(audit['uncovered']))
                if case.get('joint'):
                    self.assertTrue(any(item['scope'] == 'joint' for item in audit['query_lanes']))
                prior = current_report_evidence(2, '2024-02-01',
                    candidate_fields(extract_indicators(case.get('prior_readings', ''))), [])
                context = assemble_report_context(report, selected_report_values(prior), [], [], [], [])
                context.update({'本报告解读对象': profile, '医学依据': evidence, '报告证据': {'REPORT-001': 1},
                                '本地文献检索说明': 'test'})
                projected = model_evidence(context)
                actual_report = projected['当前报告']
                self.assertEqual(case['expected_values'], [row['value'] for row in actual_report['检测结果']])
                current = {row['name']: row for row in actual_report['检测结果']}
                for name in case.get('expected_in_range', []):
                    self.assertEqual('报告参考范围内', current[name]['finding'])
                for name, marker in case.get('expected_boundary', {}).items():
                    self.assertIn(marker, current[name]['实验室范围内边界提示'])
                if change := case.get('expected_change'):
                    self.assertTrue(any(all(item[k] == v for k, v in change.items())
                                        for item in projected['历史变化计算']))
                self.assertEqual(profile, projected['本报告解读对象'])
                self.assertEqual('2025-01-03', actual_report['报告日期'])
                for identifier in expected:
                    self.assertIsNone(citation_issue(f'相关证据见 [{identifier}]。', projected))
                self.assertIsNotNone(citation_issue('相关证据见 [KB-99999]。', projected))
                self.assertFalse(validate_report_answer('建议立即停药。', context)[0])
                self.assertIsNotNone(citation_issue('治疗目标 1.4 mmol/L。', projected))

    def chat_account(self):
        account = Account(id=1, username='fixture', name='Synthetic', password_hash='unused')
        self.db.add(account)
        self.db.add(Member(id=1, owner_id=1, name='Fixture', birthday='1980-01-01', relation='本人'))
        self.db.commit()
        return account

    def test_upload_steps_never_trigger_retrieval_or_ai(self):
        account = self.chat_account()
        for question in ('如何上传血脂报告？', '血压体检报告能上传 PDF 吗？', '报告上传后在哪里看？'):
            with self.subTest(question=question), patch('backend.knowledge.retrieve') as generic, \
                    patch('backend.knowledge_relevance.retrieve_report') as clinical, \
                    patch('backend.main.grounded_chat_reply') as ai:
                body = AssistantInput(content=question, model_destination='https://model.test')
                answer = answer_assistant(1, body, self.db, account)['messages'][-1]
                self.assertEqual(answer['content'], REPORT_UPLOAD_HELP)
                self.assertFalse(answer.get('knowledge_sources'))
                self.assertNotIn('knowledge_mode', answer)
                generic.assert_not_called()
                clinical.assert_not_called()
                ai.assert_not_called()

    def test_flattened_report_routes_to_clinical_retrieval_and_reports_values(self):
        account = self.chat_account()
        with patch('backend.knowledge.retrieve') as generic:
            answer = answer_assistant(1, AssistantInput(content=PASTED_LIPIDS), self.db, account)['messages'][-1]
        generic.assert_not_called()
        self.assertIn('你粘贴的报告文字', answer['content'])
        self.assertTrue(all(number in answer['content'] for number in ('3.62', '491.6', '55')))
        self.assertIn('证据不足', answer['knowledge_notice'])
        self.assertEqual('pasted_report', answer['evidence_origin'])
        self.assertNotIn('附件按钮', answer['content'])
        self.assertFalse(answer['knowledge_sources'])
        self.assertFalse(answer['report_sources'])

    def test_pasted_ai_sends_structured_evidence_and_never_sends_the_raw_paste(self):
        account = self.chat_account()
        kb = self.put('Guideline for lipid management', 'Lipoprotein(a) testing',
                      'Lipoprotein(a) measurement and cardiovascular risk assessment apply in the context of dyslipidemia.')
        self.db.commit()
        body = AssistantInput(content=PASTED_LIPIDS + ' 姓名〔Synthetic identifier〕', model_destination='https://model.test')
        with patch('backend.main.model_configuration', return_value=('test', 'test', 'https://model.test')), \
                patch('backend.main.validated_report_reply', return_value=f'可结合风险评估理解该指标 [{kb}]。') as ai:
            result = answer_assistant(1, body, self.db, account)['messages'][-1]
        context, history, question = ai.call_args.args
        self.assertEqual([], history)
        self.assertNotIn('Synthetic identifier', question + str(context))
        self.assertEqual(PROFILE, context['本报告解读对象'])
        self.assertEqual({}, context['报告证据'])
        self.assertEqual('pasted_report', result['evidence_origin'])
        self.assertEqual([kb], [row['id'] for row in result['knowledge_sources']])

    def test_pasted_report_local_mode_exposes_related_sources_separately(self):
        account = self.chat_account()
        ref = self.put('Guideline for lipid management', 'Lipoprotein(a) testing',
                       'Lipoprotein(a) measurement and cardiovascular risk assessment apply in the context of dyslipidemia.')
        self.db.commit()
        result = answer_assistant(1, AssistantInput(content=PASTED_LIPIDS), self.db, account)['messages'][-1]
        self.assertEqual('pasted_report', result['evidence_origin'])
        self.assertEqual([(ref, ['lpa'])], [(item['id'], item['matched_indicators']) for item in result['knowledge_sources']])
        self.assertIn('可展开查看', result['content'])
        self.assertNotIn('Lipoprotein(a) measurement', result['content'])
        self.assertNotIn('脂蛋白(a)', result['knowledge_notice'])
        self.assertIn('载脂蛋白E', result['knowledge_notice'])
        self.assertFalse(result['report_sources'])


if __name__ == '__main__':
    unittest.main()
