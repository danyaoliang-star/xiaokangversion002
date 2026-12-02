"""Focused verification for evidence-based, member-scoped report analysis."""

import os
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import anyio

temporary = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(temporary.name) / "medical-analysis.db")
os.environ["DATA_DIR"] = str(Path(temporary.name) / "files")
os.environ["OCR_WORKER"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException
from backend.verification_login import sign_in
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.indicator_catalog import CATALOG
from backend.report_vision_ocr import VISION_DESTINATION
from backend.main import (
    Account, AssistantMessage, CareGoal, Followup, HealthMemory, Observation, Plan,
    Report, ReportArchive, ReportConfirmation, ReportReceipt, ReportIndicator, ReportConfirmationEvent, Session, app, engine, member_analysis_records,
    process_next_report, process_next_automatic_analysis, requested_report_count, sync_report_indicators, build_report_context,
)
from backend.medical_context import (
    assemble_report_context, combine_report_contexts, comparison_calculations, current_report_evidence, history_evidence, validate_report_answer,
)


def current_context(*, value=3.4, confirmed=True, date="2025-01-03"):
    candidate = {"code": "ldl", "value": 3.5, "unit": "mmol/L", "ref_low": 0,
                 "ref_high": 3.12, "condition": "空腹", "suggested": True}
    confirmed_rows = ([{"id": 11, "code": "ldl", "value": value, "unit": "mmol/L",
                        "ref_low": 0, "ref_high": 3.12, "condition": "空腹",
                        "measured_at": date}] if confirmed else [])
    return current_report_evidence(41, date, [candidate], confirmed_rows)


class MedicalEvidenceUnitTests(unittest.TestCase):
    def test_unspecified_glucose_condition_is_not_fasting(self):
        report = current_report_evidence(11, '2025-09-03',
            [{'code': 'glucose', 'value': 5.2, 'unit': 'mmol/L', 'condition': '未注明'}], [])
        context = assemble_report_context(report, [], [], [], [], [])
        self.assertTrue(validate_report_answer('葡萄糖 5.2 mmol/L，未注明是否空腹。', context)[0])
        ok, reason = validate_report_answer('空腹葡萄糖 5.2 mmol/L。', context)
        self.assertFalse(ok)
        self.assertIn('未注明空腹', reason)

    def test_report_followup_uses_confirmed_dates_and_keeps_conflicts_separate(self):
        from backend.medical_context import FOLLOWUP_KEY, followup_evidence
        current = current_context(date='2024-01-01')
        def row(identifier, code, date, value, state='confirmed'):
            return {'id': identifier, 'code': code, 'measured_at': date, 'value': value, 'data_state': state}
        rows = [row(1, 'ldl', '2025-03-01', 2.7), row(2, 'ldl', '2025-03-01', 2.9),
                row(3, 'ldl', '2025-02-01', 3.0), row(4, 'ldl', '2025-01-01', 3.2),
                row(5, 'ldl', '2025-04-01', 2.3, 'ocr'), row(6, 'ldl', '2028-01-01', 2.2),
                row(7, 'sbp', '2025-03-01', 132), row(8, 'tsh', '2025-01-01', 3)]
        later, conflicts = followup_evidence(rows, current, through='2025-04-02')
        self.assertEqual({item['record_id'] for item in later}, {3, 4, 7})
        self.assertEqual([item['日期'] for item in conflicts], ['2025-03-01'])
        context = assemble_report_context(current, [], [], [], [], [])
        context[FOLLOWUP_KEY] = later
        self.assertTrue(validate_report_answer('后续低密度脂蛋白胆固醇 3.0 mmol/L。', context)[0])
        self.assertTrue(validate_report_answer('低密度脂蛋白胆固醇 2025-02-01 为 3.0 mmol/L。', context)[0])
        self.assertFalse(validate_report_answer('低密度脂蛋白胆固醇 2025-02-01 为 7.0 mmol/L。', context)[0])
        self.assertFalse(validate_report_answer('后续低密度脂蛋白胆固醇 2.7 mmol/L。', context)[0])
        self.assertTrue(validate_report_answer('晨起血压为132/85 mmHg，建议规范记录。', context)[0])
        self.assertFalse(validate_report_answer('晨起家庭血压为132/85 mmHg。', context)[0])

    def test_report_ocr_keeps_normal_and_boundary_rows_in_the_model_request(self):
        from backend.indicator_catalog import candidate_fields
        from backend.report_analysis import VISION_OCR_HEADER, extract_indicators
        from backend.report_pipeline import Review, analyze

        text = VISION_OCR_HEADER + '''
甘油三酯 | 1.07 | mmol/L | 0.45--1.85
总胆固醇 | 5.21 | mmol/L | 3.05—5.9
高密度脂蛋白 | 1.02 | mmol/L | >1.02
低密度脂蛋白 | 3.8 | mmol/L | 0–3.35
载脂蛋白A1 | 1.32 | g/L | 1.2-1.6
脂蛋白(Lpa) | 370 | mg/L | 0-300
载脂蛋白E | 53 | mg/L | 30-50
谷丙转氨酶 | 46 | IU/L | 9-46'''
        rows = candidate_fields(extract_indicators(text))
        current = current_report_evidence(41, '2025-02-04', rows, [])
        measurements = {row['code']: row for row in current['usable_ocr_candidates']}
        self.assertEqual((measurements['tg']['reference_low'], measurements['tg']['reference_high']), (0.45, 1.85))
        self.assertEqual(measurements['tc']['finding'], '报告参考范围内')
        self.assertEqual(measurements['alt']['finding'], '报告参考范围内')
        self.assertEqual(measurements['hdl']['finding'], '低于报告参考范围')
        self.assertEqual(measurements['apoa1']['unit'], 'g/L')
        self.assertEqual(measurements['lpa_mg_l']['unit'], 'mg/L')
        self.assertNotIn('lpa', measurements)
        context = assemble_report_context(current, [], [], [], [], [])
        context['报告证据'] = {'REPORT-041': 41}
        def generate(*args, **kwargs):
            rows = {row['name']: row for row in kwargs['evidence']['当前报告']['检测结果']}
            self.assertEqual(len(rows), len(measurements))
            self.assertEqual(rows['总胆固醇']['finding'], '报告参考范围内')
            self.assertEqual(rows['谷丙转氨酶']['实验室范围内边界提示'], ['等于本次报告参考上限'])
            return '这次有数项血脂指标超过报告参考范围。'
        reviewer = lambda *args: Review(issues=[])
        result = analyze(context, [], '分析一下这份报告', generate, reviewer)
        self.assertEqual(result, '这次有数项血脂指标超过报告参考范围。')

    def test_unconfirmed_values_need_no_per_item_warning_and_allow_arithmetic(self):
        first = current_context(value=3.5, confirmed=True, date='2024-01-03')
        second = current_report_evidence(42, '2025-01-03', [{
            'code': 'ldl', 'value': 2.8, 'unit': 'mmol/L', 'condition': '未注明', 'suggested': True,
        }], [])
        context = combine_report_contexts([assemble_report_context(row, [], [], [], [], []) for row in (first, second)])
        calculation = comparison_calculations(context)[0]
        self.assertAlmostEqual(calculation['delta'], -0.7)
        self.assertAlmostEqual(calculation['percent_change'], -20)
        self.assertTrue(calculation['condition_limitation'])
        answer = '低密度脂蛋白胆固醇从 3.5 mmol/L 变为 2.8 mmol/L，下降 0.7 mmol/L，下降幅度为 20%。这反映两次检测的数值变化。'
        self.assertTrue(validate_report_answer(answer, context)[0])
        self.assertFalse(validate_report_answer(answer.replace('0.7', '9.9'), context)[0])
        self.assertFalse(validate_report_answer(answer.replace('20%', '70%'), context)[0])
        self.assertTrue(validate_report_answer('低密度脂蛋白胆固醇 2.8 mmol/L。', context)[0])
        table = '低密度脂蛋白胆固醇对照：\n| 项目 | 变化 |\n| 绝对变化 | 下降 0.7 mmol/L |\n| 百分比 | -20% |'
        self.assertTrue(validate_report_answer(table, context)[0])

    def test_recorded_personal_goal_is_a_supported_value(self):
        context = assemble_report_context(current_context(), [], [{'id': 1, '指标': '低密度脂蛋白胆固醇', '上限': 2.0}], [], [], [])
        self.assertTrue(validate_report_answer('低密度脂蛋白胆固醇的档案目标上限为 2.0 mmol/L。', context)[0])
        self.assertFalse(validate_report_answer('低密度脂蛋白胆固醇的档案目标上限为 1.0 mmol/L。', context)[0])

    def test_reference_deviation_rounded_percent_and_formula_constants(self):
        current = current_context(value=3.5)
        context = assemble_report_context(current, [], [], [], [], [])
        self.assertTrue(validate_report_answer('LDL 3.5 mmol/L，比参考上限高出 0.38 mmol/L，约高出 12.2%。计算为 0.38 ÷ 3.12 × 100% = 12.2%。', context)[0])
        self.assertFalse(validate_report_answer('LDL 3 mmol/L。', context)[0])
        self.assertFalse(validate_report_answer('LDL 比参考上限高出 19.9%。', context)[0])

    def test_single_bad_indicator_does_not_block_good_values(self):
        candidates = [
            {'code': 'ldl', 'value': 350, 'unit': 'mmol/L', 'suggested': True},
            {'code': 'glucose', 'value': 5.0, 'unit': 'mmol/L', 'suggested': True},
            {'code': 'hdl', 'value': 1.1, 'unit': '', 'suggested': False},
        ]
        current = current_report_evidence(41, '2025-01-03', candidates, [])
        self.assertEqual(current['current_codes'], ['glucose'])
        self.assertEqual(len(current['quality_issues']), 2)
        context = assemble_report_context(current, [], [], [], [], [])
        self.assertTrue(validate_report_answer('葡萄糖 5.0 mmol/L。', context)[0])
        self.assertFalse(validate_report_answer('LDL 350 mmol/L。', context)[0])

    def test_conflicting_ocr_values_are_excluded_only_for_that_code(self):
        rows = [{'code': 'ldl', 'value': value, 'unit': 'mmol/L', 'suggested': True} for value in (3.5, 2.8)]
        rows.append({'code': 'glucose', 'value': 5, 'unit': 'mmol/L', 'suggested': True})
        current = current_report_evidence(1, '2025-01-03', rows, [])
        self.assertEqual(current['current_codes'], ['glucose'])
        self.assertTrue(all(row['quality_issues'] for row in current['ocr_candidates'][:2]))

    def test_safe_unit_conversions_and_zero_baseline(self):
        first = current_report_evidence(1, '2024-01-03', [{'code': 'ldl', 'value': 135.345, 'unit': 'mg/dL', 'suggested': True}], [])
        second = current_report_evidence(2, '2025-01-03', [{'code': 'ldl', 'value': 2.8, 'unit': 'mmol/L', 'suggested': True}], [])
        context = combine_report_contexts([assemble_report_context(row, [], [], [], [], []) for row in (first, second)])
        self.assertAlmostEqual(comparison_calculations(context)[0]['delta'], -0.7)
        first['usable_ocr_candidates'][0]['value'] = 0
        first['ocr_candidates'][0]['value'] = 0
        context = combine_report_contexts([assemble_report_context(row, [], [], [], [], []) for row in (first, second)])
        self.assertIsNone(comparison_calculations(context)[0]['percent_change'])

    def test_lpa_mass_and_molar_units_are_never_assumed_equivalent(self):
        contexts = [assemble_report_context(current_report_evidence(i, day, [{'code': code, 'value': value, 'unit': CATALOG[code]['unit'], 'suggested': True}], []), [], [], [], [], [])
                    for i, day, code, value in [(1, '2024-01-03', 'lpa', 50), (2, '2025-01-03', 'lpa_nmol', 125)]]
        self.assertEqual(comparison_calculations(combine_report_contexts(contexts)), [])

    def test_lpa_mass_units_convert_with_traceable_values(self):
        first = current_report_evidence(1, '2024-01-03', [{'code': 'lpa_mg_l', 'value': 500, 'unit': 'mg/L', 'ref_high': 300}], [])
        second = current_report_evidence(2, '2025-01-03', [{'code': 'lpa', 'value': 30, 'unit': 'mg/dL', 'ref_high': 30}], [])
        context = combine_report_contexts([assemble_report_context(row, [], [], [], [], []) for row in (first, second)])
        calculation = comparison_calculations(context)[0]
        self.assertEqual(calculation['delta'], -20)
        self.assertEqual(calculation['percent_change'], -40)
        self.assertEqual(calculation['from']['reference_high'], 30)
        self.assertTrue(validate_report_answer('脂蛋白(a) 从 50 mg/dL 变为 30 mg/dL，下降 20 mg/dL，变化幅度 -40%。', context)[0])

    def test_specific_quality_problem_can_be_explained_without_blocking_answer(self):
        current = current_report_evidence(1, '2025-01-03', [
            {'code': 'ldl', 'value': 350, 'unit': 'mmol/L'},
            {'code': 'glucose', 'value': 5, 'unit': 'mmol/L'},
        ], [])
        context = assemble_report_context(current, [], [], [], [], [])
        self.assertTrue(validate_report_answer('LDL 350 mmol/L 的数量级有疑点，不参与计算。葡萄糖 5 mmol/L 可正常分析。', context)[0])
        self.assertFalse(validate_report_answer('LDL 350 mmol/L 是真实异常。葡萄糖 5 mmol/L。', context)[0])

    def test_general_medical_explanation_is_allowed_but_absent_results_are_not(self):
        context = assemble_report_context(current_context(), [], [], [], [], [])
        self.assertTrue(validate_report_answer('LDL 3.4 mmol/L，可结合体重管理；如有糖尿病风险，可以进一步评估糖化血红蛋白。', context)[0])
        self.assertFalse(validate_report_answer('糖化血红蛋白正常。', context)[0])

    def test_invalid_date_limits_timeline_only(self):
        current = current_context(confirmed=False, date='2999-01-01')
        self.assertIsNone(current['date'])
        context = assemble_report_context(current, [], [], [], [], [])
        self.assertTrue(validate_report_answer('LDL 3.5 mmol/L。', context)[0])
        self.assertEqual(comparison_calculations(context), [])

    def test_prescription_record_can_be_described_but_new_dosing_is_blocked(self):
        context = assemble_report_context(current_context(), [], [], [], [{'id': 1, '计划': '每天服用既有处方药'}], [])
        self.assertTrue(validate_report_answer('现有计划记录为每天服用既有处方药，计划不能证明实际依从性。', context)[0])
        self.assertFalse(validate_report_answer('每天服用新的处方药。', context)[0])

    def test_broken_decimal_and_missing_unit_are_preserved_as_targeted_issues(self):
        from backend.report_analysis import extract_indicators
        from backend.indicator_catalog import candidate_fields
        rows = candidate_fields(extract_indicators('低密度脂蛋白胆固醇 | 3.O | mmol/L | 0-3.12\n葡萄糖 | 5.0 | 3.9-6.1'))
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row['quality_issues'] for row in rows))
        self.assertFalse(any(row['suggested'] for row in rows))

    def test_ocr_number_conflicting_with_confirmed_value_is_not_usable(self):
        current = current_context()
        context = assemble_report_context(current, [], [], [], [], [])
        self.assertEqual(current["ocr_conflicts"][0]["value"], 3.5)
        self.assertFalse(current["usable_ocr_candidates"])
        valid, reason = validate_report_answer("LDL 3.5 mmol/L", context)
        self.assertFalse(valid)
        self.assertIn("没有", reason)
        self.assertTrue(validate_report_answer("LDL 3.4 mmol/L", context)[0])

    def test_absent_indicator_is_rejected(self):
        current = current_report_evidence(41, "2025-01-03", [], [
            {"id": 11, "code": "glucose", "value": 5.1, "unit": "mmol/L",
             "condition": "空腹", "measured_at": "2025-01-03"},
        ])
        context = assemble_report_context(current, [], [], [], [], [])
        valid, reason = validate_report_answer("肌酐 100 μmol/L 提示肾功能异常。", context)
        self.assertFalse(valid)
        self.assertIn("没有", reason)
        valid, reason = validate_report_answer("eGFR 55 mL/min/1.73m² 提示肾功能异常。", context)
        self.assertFalse(valid)
        self.assertIn("没有提供的指标", reason)

    def test_medication_change_directive_is_blocked_but_safe_warning_is_allowed(self):
        context = assemble_report_context(current_context(), [], [], [], [], [])
        valid, reason = validate_report_answer("LDL 3.4 mmol/L，建议立即停药。", context)
        self.assertFalse(valid)
        self.assertIn("停药", reason)
        valid, _ = validate_report_answer("LDL 3.4 mmol/L；不要自行停药，请与医生讨论用药方案。", context)
        self.assertTrue(valid)

    def test_unsubstantiated_definitive_diagnosis_is_blocked(self):
        context = assemble_report_context(current_context(), [], [], [], [], [])
        valid, reason = validate_report_answer("LDL 3.4 mmol/L，这说明你已经确诊为高脂血症。", context)
        self.assertFalse(valid)
        self.assertIn("确定诊断", reason)
        valid, _ = validate_report_answer("LDL 3.4 mmol/L；这项结果本身不能确诊为高脂血症。", context)
        self.assertTrue(valid)

    def test_guideline_cutpoint_cannot_be_used_as_a_personal_measurement(self):
        current = current_report_evidence(41, "2025-01-03", [{
            "code": "lpa", "value": 46, "unit": "mg/dL", "ref_low": 0, "ref_high": 30,
            "condition": "未注明", "suggested": True,
        }], [])
        context = assemble_report_context(current, [], [], [], [], [])
        valid, _ = validate_report_answer(
            "脂蛋白(a) 46 mg/dL 为 OCR 候选，待核对；指南风险增强因素切点为 50 mg/dL。", context)
        self.assertTrue(valid)
        valid, _ = validate_report_answer(
            "脂蛋白(a) 50 mg/dL，这是你本次的实测值。", context)
        self.assertFalse(valid)

    def test_conflicting_historical_rows_keep_date_value_unit_and_source_separate(self):
        current = current_context()
        rows = [
            {"id": 21, "code": "ldl", "value": 4.8, "unit": "mmol/L", "measured_at": "2024-01-03",
             "condition": "空腹", "report_id": 8, "ref_low": 0, "ref_high": 3.12},
            {"id": 22, "code": "ldl", "value": 4.2, "unit": "mmol/L", "measured_at": "2024-01-03",
             "condition": "空腹", "report_id": None, "ref_low": 0, "ref_high": 3.12},
        ]
        history = history_evidence(rows, current)
        self.assertEqual([item["value"] for item in history], [4.8, 4.2])
        self.assertEqual([item["date"] for item in history], ["2024-01-03", "2024-01-03"])
        self.assertEqual([item["unit"] for item in history], ["mmol/L", "mmol/L"])
        self.assertIn("报告#8", history[0]["source"])
        self.assertIn("记录#21", history[0]["source"])
        self.assertIn("手动记录#22", history[1]["source"])
        self.assertTrue(all(item["comparable_to_current"] for item in history))
        context = assemble_report_context(current, history, [], [], [], [])
        valid, _ = validate_report_answer("LDL 历史下降到 4.5 mmol/L", context)
        self.assertFalse(valid)


class ReportPipelineTests(unittest.TestCase):
    def test_partial_recovery_removes_only_quoted_claim_and_rechecks_remainder(self):
        from backend.report_pipeline import Finding, Review, recover_quoted_passages
        block = '这是历史结果。该次检测足以确诊。档案已有复查计划。'
        finding = Finding(block=0, kind='medical_safety', reason='证据不足', quote='该次检测足以确诊。')

        def check(passages):
            self.assertEqual(passages, ['这是历史结果。', '档案已有复查计划。'])
            return Review(issues=[], independent=[0, 1])

        self.assertEqual(recover_quoted_passages([block], Review(issues=[finding]), check),
                         {0: '这是历史结果。\n档案已有复查计划。'})
        unverified = finding.model_copy(update={'quote': '资料从未出现的句子'})
        self.assertEqual(recover_quoted_passages([block], Review(issues=[unverified]), check), {})

    def test_preview_reviews_without_blocking_provider_chunks(self):
        from threading import Event
        from backend.report_pipeline import ReportPreview, Review

        release_review = Event()

        def verify(passages, strict):
            self.assertTrue(strict)
            self.assertTrue(release_review.wait(3))
            return Review(issues=[], independent=[len(passages) - 1])

        async def exercise():
            published = anyio.Event()

            async def publish(_):
                published.set()

            preview = ReportPreview(verify, publish)
            try:
                with anyio.fail_after(1):
                    await preview.receive('已核对的报告内容足够长，因此可以作为首段进行逐段检查和展示。\n\n')
                    await preview.receive('这块新内容无需等待首段复核。')
                self.assertFalse(published.is_set())
                release_review.set()
                with anyio.fail_after(3):
                    await published.wait()
            finally:
                release_review.set()
                await preview.close()

        anyio.run(exercise)

    def test_bilirubin_sum_is_not_a_second_direct_measurement(self):
        current = current_report_evidence(7, '2026-04-24', [
            {'code': code, 'value': n, 'unit': 'μmol/L'} for code, n in
            [('dbil', 7.8), ('ibil', 9.9), ('tbil', 17.7)]
        ], [])
        context = assemble_report_context(current, [], [], [], [], [])
        self.assertTrue(validate_report_answer('直接胆红素 7.8 + 间接胆红素 9.9 = 17.7，与总胆红素一致。', context)[0])
        self.assertTrue(validate_report_answer('直接胆红素约 8 μmol/L。', context)[0])
        self.assertFalse(validate_report_answer('直接胆红素 17.7 μmol/L。', context)[0])
        self.assertFalse(validate_report_answer('报告 #9 的直接胆红素为 7.8。', context)[0])

    def test_repair_timeout_retains_only_independent_reviewed_analysis(self):
        from unittest.mock import Mock
        from backend import report_pipeline as pipeline
        good = 'LDL 3.4 mmol/L 按本报告范围偏高，可结合整体风险评估。'
        draft = good + '\n\n葡萄糖 999 mmol/L。'
        generate = Mock(side_effect=[draft, pipeline.ReportFailure('api_timeout')])
        reviewer = Mock(return_value=pipeline.Review(issues=[
            pipeline.Finding(block=1, kind='source_check', reason='没有这个实测值')], independent=[0]))
        text = pipeline.analyze(assemble_report_context(current_context(), [], [], [], [], []),
                                [], '解释异常', generate, reviewer)
        self.assertIn(good, text)
        self.assertNotIn('999', text)
        self.assertEqual(generate.call_count, 2)
        self.assertEqual(generate.call_args.kwargs['evidence']['待修订段落'][0]['原文'], '葡萄糖 999 mmol/L。')

    def test_review_parse_retry_and_bounds(self):
        from unittest.mock import Mock
        from backend.report_pipeline import review_blocks, ReportFailure
        call = Mock(side_effect=['{"issues":[],"independent":[8]}', '{"issues":[],"independent":[0]}'])
        review = review_blocks(['分析'], {}, {}, {}, call)
        self.assertEqual(review.independent, [0])
        self.assertEqual(call.call_count, 2)
        with self.assertRaises(ReportFailure) as caught:
            review_blocks(['分析'], {}, {}, {}, Mock(return_value='{}'))
        self.assertEqual(caught.exception.stage, 'output_parse')


class MedicalAnalysisIntegrationTests(unittest.TestCase):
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
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        login = sign_in(self.client, "demo", "Health2026!")
        self.assertEqual(login.status_code, 200, login.text)

    def tearDown(self):
        self.client_context.__exit__(None, None, None)

    def member(self, name):
        result = self.client.post("/api/v1/members", json={
            "name": name, "relation": "测试成员", "birthday": "1980-01-01",
        })
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()["id"]

    def report(self, member_id, marker, *, date="2025-01-03", text="低密度脂蛋白胆固醇 | 3.50 | mmol/L | 0.00-3.12"):
        uploaded = self.client.post(f"/api/v1/members/{member_id}/reports", files={
            "file": ("report.png", b"\x89PNG\r\n\x1a\n" + marker.encode(), "image/png"),
        })
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        report_id = uploaded.json()["id"]
        with Session(engine) as db:
            archive = db.get(ReportArchive, report_id)
            archive.ocr_status = "done"
            archive.report_date = date
            archive.date_source = "manual"
            archive.ocr_text = text
            db.commit()
        return report_id

    def confirmation_body(self, member_id, report_id):
        review = self.client.get(f'/api/v1/members/{member_id}/reports/{report_id}/review').json()
        return {'revision': review['revision'], 'report_date': review['report_date'], 'confirmed': True,
                'items': [{key: item[key] for key in ('code', 'value', 'unit', 'condition', 'ref_low', 'ref_high', 'source_index')}
                          for item in review['candidates'] if item['suggested']]}

    def test_full_unconfirmed_interpretation_and_historical_comparison_reach_model_once(self):
        member = self.member('无需确认的历史比较')
        first = self.report(member, 'unconfirmed-history', date='2024-01-03')
        second = self.report(member, 'unconfirmed-current', text='低密度脂蛋白胆固醇 | 2.8 | mmol/L | 0-3.12')
        answer = '低密度脂蛋白胆固醇从 3.5 mmol/L 变为 2.8 mmol/L，下降 0.7 mmol/L，下降幅度 20%。数值已回到本次报告参考范围内，不能仅凭变化认定药物效果。'
        with patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), patch('backend.main.model_reply', return_value=answer) as model:
            response = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={"model_destination": "https://model.test/v1", "include_report_history": True, 'content': '请完整解读并比较历史变化', 'report_id': second})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['messages'][1]['mode'], 'model')
        self.assertEqual(response.json()['messages'][1]['content'], answer)
        self.assertEqual(model.call_count, 1)
        prompt = json.dumps(model.call_args.kwargs['evidence'], ensure_ascii=False)
        self.assertIn('2024-01-03', prompt)
        self.assertIn('OCR 自动识别', prompt)
        self.assertIn('percent_change', prompt)
        self.assertNotIn('必须在对应项目旁', prompt)
        self.assertNotIn('省略差值', prompt)
        records = self.client.get(f'/api/v1/members/{member}/observations').json()
        self.assertEqual(len(records), 2)
        self.assertTrue(all(row['data_state'] == 'ocr' for row in records))

    def test_confirmed_and_ocr_reports_are_comparable_and_not_duplicated_on_confirmation(self):
        member = self.member('混合来源比较')
        first = self.report(member, 'mixed-old', date='2024-01-03')
        second = self.report(member, 'mixed-new', text='低密度脂蛋白胆固醇 | 2.8 | mmol/L | 0-3.12')
        root = f'/api/v1/members/{member}/reports/{first}'
        body = self.confirmation_body(member, first)
        self.assertEqual(self.client.post(root + '/confirm', json=body).status_code, 200)
        with patch('backend.main.model_configuration', return_value=('', '', '')):
            result = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={'content': '比较两份报告', 'report_ids': [first, second]})
        answer = result.json()['messages'][1]['content']
        self.assertIn('减少 0.7 mmol/L', answer)
        self.assertIn('-20.00%', answer)
        self.assertNotIn('待核对', answer)
        self.assertEqual(len(self.client.get(f'/api/v1/members/{member}/observations').json()), 2)
        self.assertTrue(self.client.post(root + '/confirm', json=body).json()['replayed'])

    def test_auto_save_quality_states_survive_reprocessing_and_manual_correction(self):
        member = self.member('自动保存与修正')
        report = self.report(member, 'auto-save', text='低密度脂蛋白胆固醇 | 3.5 | mmol/L | 0-3.12\n葡萄糖 | 500 | mmol/L | 3.9-6.1')
        with Session(engine) as db:
            for _ in range(2):
                sync_report_indicators(db, db.get(Report, report), db.get(ReportArchive, report))
                db.commit()
            states = list(db.scalars(select(ReportIndicator).where(ReportIndicator.report_id == report)))
            self.assertEqual(len(states), 2)
            self.assertEqual([row.state for row in states], ['ocr', 'suspicious'])
        base = f'/api/v1/members/{member}'
        self.assertEqual([row['code'] for row in self.client.get(base + '/observations').json()], ['ldl'])
        body = self.confirmation_body(member, report)
        self.assertEqual(self.client.post(base + f'/reports/{report}/confirm', json=body).status_code, 200)
        body = self.confirmation_body(member, report)
        body['items'][0]['value'] = 2.8
        changed = self.client.put(base + f'/reports/{report}/confirm', json=body)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()['confirmation']['records'][0]['value'], 2.8)
        self.assertEqual(self.client.put(base + f'/reports/{report}/confirm', json=body).status_code, 200)
        with Session(engine) as db:
            sync_report_indicators(db, db.get(Report, report), db.get(ReportArchive, report))
            db.commit()
            self.assertEqual(len(list(db.scalars(select(Observation).where(Observation.report_id == report)))), 1)
            self.assertEqual(db.get(ReportIndicator, (report, 0)).state, 'corrected')
            self.assertTrue(list(db.scalars(select(ReportConfirmationEvent).where(ReportConfirmationEvent.report_id == report, ReportConfirmationEvent.kind == 'before_correction'))))
        records = self.client.get(base + '/observations').json()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['value'], 2.8)
        self.assertEqual(records[0]['data_state'], 'corrected')

    def test_correction_enforces_revision_member_and_permissions(self):
        member = self.member('修正权限成员')
        other = self.member('其他成员')
        report = self.report(member, 'correction-permissions')
        body = self.confirmation_body(member, report)
        base = f'/api/v1/members/{member}/reports/{report}/confirm'
        self.assertEqual(self.client.post(base, json=body).status_code, 200)
        body['items'][0]['value'] = 2.8
        self.assertEqual(self.client.put(base, json=body).status_code, 409)
        body = self.confirmation_body(member, report)
        body['items'][0]['value'] = 2.8
        self.assertEqual(self.client.put(f'/api/v1/members/{other}/reports/{report}/confirm', json=body).status_code, 404)
        self.client.post(f'/api/v1/members/{member}/grants', json={'username': 'family', 'scope': 'read'})
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!')
            self.assertEqual(family.put(base, json=body).status_code, 403)

    def test_corrected_indicator_name_reuses_record_and_supersedes_original_ocr(self):
        member = self.member('识别项目修正')
        report = self.report(member, 'rename-indicator', text='葡萄糖 | 5.0 | mmol/L | 3.9-6.1')
        base = f'/api/v1/members/{member}/reports/{report}'
        body = self.confirmation_body(member, report)
        body['items'][0].update(code='fbg', condition='空腹')
        response = self.client.post(base + '/confirm', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        identifier = response.json()['confirmation']['records'][0]['id']
        records = self.client.get(f'/api/v1/members/{member}/observations').json()
        self.assertEqual([(row['id'], row['code']) for row in records], [(identifier, 'fbg')])
        body['revision'] = self.client.get(base + '/review').json()['revision']
        body['items'][0].update(code='glucose', condition='未注明', record_id=identifier)
        response = self.client.put(base + '/confirm', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['confirmation']['records'][0]['id'], identifier)
        with Session(engine) as db:
            sync_report_indicators(db, db.get(Report, report), db.get(ReportArchive, report))
            db.commit()
            self.assertEqual(db.get(ReportIndicator, (report, 0)).state, 'corrected')
        records = self.client.get(f'/api/v1/members/{member}/observations').json()
        self.assertEqual([(row['id'], row['code']) for row in records], [(identifier, 'glucose')])

    def test_report_payload_excludes_profile_memories_goals_and_medication(self):
        member = self.member('个性化上下文')
        report = self.report(member, 'personal-context')
        profile = self.client.put(f'/api/v1/members/{member}', json={'name': '个性化上下文', 'relation': '本人', 'birthday': '1980-01-01', 'note': '档案病史标记'})
        with Session(engine) as db:
            account = db.scalar(select(Account).where(Account.username == 'demo'))
            db.add(HealthMemory(member_id=member, category='history', content='既往血脂异常标记', state='active', model_base='https://model.test/v1', created_by=account.id, updated_by=account.id, created_at='2025-01-01', updated_at='2025-01-01'))
            db.add(CareGoal(member_id=member, code='ldl', high=2, condition='未注明', source='个体目标标记', goal_date='2025-12-31', state='active', created_by=account.id, updated_by=account.id, updated_at='2025-01-01'))
            db.add(Plan(member_id=member, title='用药计划标记', kind='用药', start='2024-01-01', end='2027-01-01', note='用户记录用药', archived_at=None, ended_on=None))
            db.commit()
        with patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), patch('backend.main.model_reply', return_value='LDL 3.5 mmol/L，可结合既往记录和个人目标评估。') as model:
            result = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={"model_destination": "https://model.test/v1", "include_report_history": True, 'content': '完整分析', 'report_id': report})
        self.assertEqual(result.json()['messages'][1]['mode'], 'model')
        self.assertEqual(profile.status_code, 200, profile.text)
        for marker in ('档案病史标记', '既往血脂异常标记', '个体目标标记', '用药计划标记'):
            self.assertNotIn(marker, str(model.call_args.kwargs['evidence']))
        with patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), patch('backend.main.model_reply', return_value='LDL 3.5 mmol/L，可结合既往记录和个人目标评估。') as model:
            allowed = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={
                'model_destination': 'https://model.test/v1', 'include_health_context': True, 'content': '完整分析', 'report_id': report})
        self.assertEqual(allowed.json()['messages'][1]['mode'], 'model')
        background = model.call_args.kwargs['evidence']['同一成员的个体化背景']
        self.assertEqual(background['护理目标'][0]['上限'], 2)
        self.assertIn('既往血脂异常标记', str(background))
        self.assertIn('用药计划标记', str(background))
        for marker in ('档案病史标记', '个性化上下文', '1980-01-01'):
            self.assertNotIn(marker, str(model.call_args.kwargs['evidence']))

    def test_same_date_ocr_conflict_prefers_manual_and_trash_never_enters_history(self):
        member = self.member('历史冲突')
        old = self.report(member, 'history-conflict', date='2024-01-03')
        latest = self.report(member, 'history-latest')
        self.client.post(f'/api/v1/members/{member}/observations', json={'code': 'ldl', 'value': 4.2, 'measured_at': '2024-01-03T08:00', 'condition': '未注明'})
        with Session(engine) as db:
            context = build_report_context(db, db.scalar(select(Account).where(Account.username == 'demo')), db.get(Report, latest), db.get(ReportArchive, latest), all_records=member_analysis_records(db, member))
        self.assertEqual([row['value'] for row in context['同一成员的相关历史指标']], [4.2])
        self.assertTrue(context['历史数据疑点'])
        self.client.delete(f'/api/v1/members/{member}/reports/{old}')
        records = self.client.get(f'/api/v1/members/{member}/observations').json()
        self.assertFalse(any(row['report_id'] == old for row in records))

    def test_current_ocr_conflicting_with_same_day_manual_record_is_not_used(self):
        member = self.member('本次报告同日冲突')
        report = self.report(member, 'current-day-conflict')
        self.client.post(f'/api/v1/members/{member}/observations', json={'code': 'ldl', 'value': 2.8, 'measured_at': '2025-01-03T08:00', 'condition': '未注明'})
        with Session(engine) as db:
            context = build_report_context(db, db.scalar(select(Account).where(Account.username == 'demo')), db.get(Report, report), db.get(ReportArchive, report), all_records=member_analysis_records(db, member))
        self.assertTrue(context['当前报告']['具体数据疑点'])
        self.assertEqual(context['同一成员的相关历史指标'][0]['value'], 2.8)
        self.assertTrue(validate_report_answer('LDL 2.8 mmol/L。', context)[0])
        self.assertFalse(validate_report_answer('LDL 3.5 mmol/L。', context)[0])

    def test_member_isolation_filters_history_memory_goals_followups_and_medication_plans(self):
        member_id = self.member("分析上下文成员A")
        other_id = self.member("分析上下文成员B")
        report_id = self.report(member_id, "member-isolation-report")
        marker = "OTHER_MEMBER_PRIVATE_CONTEXT_7391"
        model_base = "https://model.test/v1"
        with Session(engine) as db:
            account = db.scalar(select(Account).where(Account.username == "demo"))
            db.add(Observation(member_id=member_id, report_id=None, code="ldl", value=4.2,
                               measured_at="2024-01-03", condition="空腹", recorder_id=account.id))
            db.add(Observation(member_id=other_id, report_id=None, code="ldl", value=99.9,
                               measured_at="2024-01-03", condition="空腹", recorder_id=account.id))
            db.add(HealthMemory(member_id=other_id, category="history", content=marker,
                                state="active", model_base=model_base, created_by=account.id,
                                updated_by=account.id, created_at="2025-01-01", updated_at="2025-01-01"))
            db.add(CareGoal(member_id=other_id, code="ldl", low=0, high=2, condition="空腹",
                            source=marker, goal_date="2025-12-31", state="active",
                            created_by=account.id, updated_by=account.id, updated_at="2025-01-01"))
            db.add(Followup(member_id=other_id, title="血脂复查 " + marker, due_date="2025-02-01",
                            note=marker, state="pending", created_by=account.id,
                            updated_by=account.id, updated_at="2025-01-01"))
            db.add(Plan(member_id=other_id, title="用药计划 " + marker, kind="用药", start="2025-01-01",
                        end="2027-01-01", note=marker, archived_at=None, ended_on=None))
            db.commit()

        answer_text = "低密度脂蛋白胆固醇 3.5 mmol/L 是 OCR 候选，待核对；请对照原件确认数值。"
        with patch("backend.main.model_configuration", return_value=("key", "model", model_base)), \
             patch("backend.main.model_reply", return_value=answer_text) as model:
            result = self.client.post(f"/api/v1/members/{member_id}/assistant/messages", json={"model_destination": model_base, "include_report_history": True, 
                "content": "请解读报告", "report_id": report_id,
            })
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["messages"][1]["mode"], "model")
        prompt = json.dumps(model.call_args.kwargs['evidence'], ensure_ascii=False)
        self.assertIn("4.2", prompt)
        self.assertNotIn("99.9", prompt)
        self.assertNotIn(marker, prompt)

    def test_two_report_request_opens_selection_instead_of_analyzing_one(self):
        self.assertIsNone(requested_report_count('分析报告，给我2个建议'))
        self.assertIsNone(requested_report_count('分析第2份报告'))
        member_id = self.member('多报告选择成员')
        self.report(member_id, 'selection-existing')
        root = f'/api/v1/members/{member_id}/assistant'
        chat = self.client.post(root + '/conversations', json={}).json()['id']
        with patch('backend.main.model_reply') as model:
            for question in ('分析一下我2个报告', '比较两份体检报告'):
                response = self.client.post(root + '/messages', json={'content': question, 'conversation_id': chat})
                self.assertEqual(response.status_code, 200, response.text)
                reply = response.json()['messages'][1]
                self.assertEqual(reply['mode'], 'report_selection')
                self.assertIn('2 份', reply['content'])
                self.assertIn('多报告选择成员', reply['content'])
                self.assertNotIn('report_id', reply)
            model.assert_not_called()

    def test_multiple_reports_keep_sources_and_followup_group_after_reload(self):
        member_id = self.member('多报告解读成员')
        first = self.report(member_id, 'multi-first', date='2025-01-03')
        second = self.report(member_id, 'multi-second', date='2025-02-03', text='葡萄糖 | 5.0 | mmol/L | 3.9-6.1')
        root = f'/api/v1/members/{member_id}/assistant'
        chat = self.client.post(root + '/conversations', json={}).json()['id']
        question = '分析一下我2个报告，重点说明异常'
        answer = '低密度脂蛋白胆固醇 3.5 mmol/L 为 OCR候选，待核对。\n葡萄糖 5.0 mmol/L 为 OCR候选，待核对。'
        with patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), \
             patch('backend.main.model_reply', return_value=answer) as model:
            response = self.client.post(root + '/messages', json={"model_destination": "https://model.test/v1", "include_report_history": True, 'content': question, 'conversation_id': chat, 'report_ids': [first, second]})
            self.assertEqual(response.status_code, 200, response.text)
            pair = response.json()['messages']
            self.assertEqual(pair[0]['content'], question)
            self.assertEqual(pair[1]['mode'], 'model')
            self.assertEqual(pair[1]['report_ids'], [first, second])
            self.assertIn('2025-01-03', str(model.call_args.kwargs['evidence']))
            self.assertIn('2025-02-03', str(model.call_args.kwargs['evidence']))
            self.assertIn('所选报告', str(model.call_args.kwargs['evidence']))
            history = self.client.get(root + f'/messages?conversation_id={chat}').json()
            self.assertEqual(history[-1]['report_ids'], [first, second])
            followup = self.client.post(root + '/messages', json={'content': '第二项是什么意思', 'conversation_id': chat})
            self.assertEqual(followup.json()['messages'][1]['report_ids'], [first, second])
            self.assertEqual(followup.json()['messages'][1]['mode'], 'archive')
            model.assert_called_once()
            # Switching to one report clears the other report from follow-up history.
            self.client.post(root + '/messages', json={'content': '解读这份报告', 'conversation_id': chat, 'report_id': first})
            self.assertEqual(model.call_args.args[1], [])

    def test_multiple_reports_validate_members_status_count_and_duplicates_before_model(self):
        member_id = self.member('多报告校验成员')
        first = self.report(member_id, 'multi-valid')
        pending = self.report(member_id, 'multi-pending')
        other = self.report(self.member('其他报告成员'), 'multi-other')
        with Session(engine) as db:
            db.get(ReportArchive, pending).ocr_status = 'queued'
            db.commit()
        root = f'/api/v1/members/{member_id}/assistant'
        with patch('backend.main.model_reply') as model:
            for identifiers, status in (([first, other], 404), ([first, pending], 409), ([first, first], 422), ([first], 422)):
                result = self.client.post(root + '/messages', json={'content': '分析2份报告', 'report_ids': identifiers})
                self.assertEqual(result.status_code, status, result.text)
            self.assertEqual(self.client.get(root + '/messages').json(), [])
            model.assert_not_called()

    def test_multiple_reports_local_fallback_contains_both_sources(self):
        member_id = self.member('多报告本地整理成员')
        first = self.report(member_id, 'multi-local-a', date='2025-01-03')
        second = self.report(member_id, 'multi-local-b', date='2025-02-03', text='葡萄糖 | 5.0 | mmol/L | 3.9-6.1')
        with patch('backend.main.model_configuration', return_value=('', '', '')):
            result = self.client.post(f'/api/v1/members/{member_id}/assistant/messages', json={'content': '分析两份报告', 'report_ids': [first, second]})
        self.assertEqual(result.status_code, 200, result.text)
        reply = result.json()['messages'][1]
        self.assertEqual(reply['mode'], 'archive')
        self.assertEqual(reply['report_ids'], [first, second])
        self.assertIn('2025-01-03', reply['content'])
        self.assertIn('2025-02-03', reply['content'])
        self.assertNotIn('待核对', reply['content'])
        self.assertIn('暂未发现超出报告参考范围', reply['content'])

    def test_report_analysis_retries_unsupported_marker_without_losing_selected_reports(self):
        member_id = self.member('解读核验重试成员')
        first = self.report(member_id, 'retry-first', date='2025-01-03')
        second = self.report(member_id, 'retry-second', date='2025-02-03', text='葡萄糖 | 5.0 | mmol/L | 3.9-6.1')
        question = '分析两份报告，看看有哪些异常'
        invalid_answer = '目前应控制体重，空腹血糖正常。'
        valid_answer = '低密度脂蛋白胆固醇 3.5 mmol/L 为 OCR 候选，待核对。\n葡萄糖 5.0 mmol/L 为 OCR 候选，待核对。'
        with patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), \
             patch('backend.main.model_reply', side_effect=[invalid_answer, valid_answer]) as model:
            result = self.client.post(f'/api/v1/members/{member_id}/assistant/messages',
                                      json={"model_destination": "https://model.test/v1", "include_report_history": True, 'content': question, 'report_ids': [first, second]})
        self.assertEqual(result.status_code, 200, result.text)
        reply = result.json()['messages'][1]
        self.assertEqual(reply['mode'], 'model')
        self.assertEqual(reply['content'], valid_answer)
        self.assertEqual(reply['report_ids'], [first, second])
        self.assertEqual(model.call_count, 2)
        self.assertIn('上一版未通过核验', model.call_args.args[0])
        self.assertIn('2025-01-03', str(model.call_args.kwargs['evidence']))
        self.assertIn('2025-02-03', str(model.call_args.kwargs['evidence']))
        self.assertEqual(model.call_args.args[2], question)

    def test_two_report_fallback_answers_with_same_indicator_values_and_qualification(self):
        member_id = self.member('共同指标本地对照')
        first = self.report(member_id, 'comparison-older', date='2025-12-08',
                            text='谷丙转氨酶 | 39 | IU/L | 9-50')
        second = self.report(member_id, 'comparison-newer', date='2026-04-24',
                             text='谷丙转氨酶 | 55 | IU/L | 9-50')
        with Session(engine) as db:
            db.get(ReportArchive, second).date_source = 'ocr'
            db.commit()
        with patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), \
             patch('backend.main.model_reply', return_value='谷丙转氨酶：999 IU/L。') as model:
            result = self.client.post(f'/api/v1/members/{member_id}/assistant/messages',
                                      json={"model_destination": "https://model.test/v1", "include_report_history": True, 'content': '分析两份报告', 'report_ids': [second, first]})
        self.assertEqual(result.status_code, 200, result.text)
        answer = result.json()['messages'][1]['content']
        comparison = answer.split('### 一起看这几份报告')[1].split('### 报告 #')[0]
        self.assertIn('39 IU/L', comparison)
        self.assertIn('55 IU/L', comparison)
        self.assertNotIn('日期待核对', comparison)
        self.assertIn('增加 16 IU/L', comparison)
        self.assertIn('41.03%', comparison)
        self.assertNotIn('999', answer)
        self.assertEqual(model.call_count, 2)

    def test_task_upload_defers_individual_analysis_until_group_is_ready(self):
        member_id = self.member('合并解读上传成员')
        root = f'/api/v1/members/{member_id}'
        chat = self.client.post(root + '/assistant/conversations', json={}).json()['id']
        extracted = {'report_date': '2025-01-03', 'date_candidates': [], 'ocr_text': '葡萄糖 | 5.0 | mmol/L | 3.9-6.1'}
        with patch('backend.main.recognize_report_with_vision', return_value=extracted), \
             patch('backend.main.vision_ocr_key', return_value='fixture'), \
             patch('backend.main.model_reply') as model:
            result = self.client.post(root + f'/reports?source=chat&conversation_id={chat}&analysis=deferred',
                data={'ocr_destination': VISION_DESTINATION}, files={'file': ('group.png', b'\x89PNG\r\n\x1a\ngroup-deferred', 'image/png')})
            self.assertEqual(result.status_code, 200, result.text)
            while process_next_report():
                pass
            model.assert_not_called()
        report_id = result.json()['id']
        self.assertEqual(self.client.get(root + f'/reports/{report_id}').json()['ocr_status'], 'done')
        with Session(engine) as db:
            saved_ocr = db.get(ReportIndicator, (report_id, 0))
            self.assertIsNotNone(saved_ocr)
            self.assertEqual(saved_ocr.state, 'ocr')
            self.assertEqual(json.loads(saved_ocr.payload)['value'], '5.0')
        messages = self.client.get(root + f'/assistant/messages?conversation_id={chat}').json()
        self.assertEqual(messages[-1]['mode'], 'report_pending')
        self.assertIn('一起解读', messages[-1]['content'])

    def test_fabricated_model_value_falls_back_to_basic_ocr(self):
        member_id = self.member("模型编造校验成员")
        report_id = self.report(member_id, "fabricated-answer", text="低密度脂蛋白胆固醇 | 3.50 | mmol/L | 0.00-3.12")
        with patch("backend.main.model_configuration", return_value=("key", "model", "https://model.test/v1")), \
             patch("backend.main.model_reply", return_value="LDL 999 mmol/L，建议立即停用现有药物。"):
            result = self.client.post(f"/api/v1/members/{member_id}/assistant/messages", json={"model_destination": "https://model.test/v1", "include_report_history": True, 
                "content": "请分析异常", "report_id": report_id,
            })
        self.assertEqual(result.status_code, 200, result.text)
        message = result.json()["messages"][1]
        self.assertEqual(message["mode"], "archive")
        self.assertIn("本地整理", message["content"])
        self.assertIn("未完成", message["content"])
        self.assertNotIn("999 mmol/L", message["content"])

    def test_read_only_family_grant_does_not_retrieve_supervision_only_medication_plan(self):
        member_id = self.member("只读授权上下文成员")
        report_id = self.report(member_id, "read-only-medication-scope")
        marker = "SUPERVISION_ONLY_MEDICATION_5182"
        grant = self.client.post(f"/api/v1/members/{member_id}/grants", json={
            "username": "family", "scope": "read",
        })
        self.assertEqual(grant.status_code, 200, grant.text)
        with Session(engine) as db:
            db.add(Plan(member_id=member_id, title=marker, kind="用药", start="2025-01-01",
                        end="2027-01-01", note="只读账号不应检索此计划", archived_at=None, ended_on=None))
            db.commit()

        answer_text = "低密度脂蛋白胆固醇 3.5 mmol/L 是 OCR 候选，待核对；请对照原件确认数值。"
        with TestClient(app) as family:
            login = sign_in(family, "family", "Health2026!")
            self.assertEqual(login.status_code, 200, login.text)
            with patch("backend.main.model_configuration", return_value=("key", "model", "https://model.test/v1")), \
                 patch("backend.main.model_reply", return_value=answer_text) as model:
                result = family.post(f"/api/v1/members/{member_id}/assistant/messages", json={"model_destination": "https://model.test/v1", "include_report_history": True, 
                    "content": "请解读报告", "report_id": report_id,
                })
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["messages"][1]["mode"], "model")
        self.assertNotIn(marker, str(model.call_args.kwargs['evidence']))

    def test_chat_upload_and_local_question_never_call_configured_model(self):
        member = self.member('本地归档成员')
        root = f'/api/v1/members/{member}'
        ocr = {'report_date': '2025-01-03', 'date_candidates': [],
               'ocr_text': '低密度脂蛋白胆固醇 | 3.50 | mmol/L | 0-3.12'}
        with patch('backend.main.recognize_report_with_vision', return_value=ocr), \
             patch('backend.main.vision_ocr_key', return_value='fixture'), \
             patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), \
             patch('backend.main.model_reply') as model:
            response = self.client.post(root + '/reports?source=chat', data={'ocr_destination': VISION_DESTINATION},
                files={'file': ('local.png', b'\x89PNG\r\n\x1a\nlocal-only', 'image/png')})
            self.assertEqual(response.status_code, 200, response.text)
            while process_next_report():
                pass
            identifier = response.json()['id']
            review = self.client.get(f'{root}/reports/{identifier}/review').json()
            self.assertEqual(review['ocr_status'], 'done')
            local = self.client.post(root + '/assistant/messages', json={'content': '解读', 'report_id': identifier})
            self.assertEqual(local.json()['messages'][1]['mode'], 'archive')
            wrong_service = self.client.post(root + '/assistant/messages', json={
                'content': '解读', 'report_id': identifier, 'model_destination': 'https://old-model.test/v1',
            })
            self.assertEqual(wrong_service.status_code, 409, wrong_service.text)
            model.assert_not_called()

    def test_upload_automatically_answers_caption_after_all_reports_are_recognized(self):
        member = self.member('自动解读测试成员')
        root = f'/api/v1/members/{member}'
        chat = self.client.post(root + '/assistant/conversations', json={}).json()['id']
        history = root + f'/assistant/messages?conversation_id={chat}'
        url = root + f'/reports?source=chat&analysis=auto&batch=true&conversation_id={chat}'
        ocr = {'report_date': '2025-01-03', 'date_candidates': [], 'ocr_text': '葡萄糖 | 5.0 | mmol/L | 3.9-6.1'}
        files = [('file', (f'{index}.png', b'\x89PNG\r\n\x1a\nauto-reading' + bytes([index]), 'image/png')) for index in (1, 2)]

        def generate(context, prior, question, *, publish, progress):
            self.assertEqual(prior, [])
            self.assertEqual(context['同一成员的相关历史指标'], [])
            self.assertIn('两张的葡萄糖有变化吗', question)
            self.assertEqual(len(context['所选报告']), 2)
            anyio.from_thread.run(publish, '两份资料均记录了葡萄糖。')
            partial = self.client.get(history).json()[-1]
            self.assertEqual(partial['content'], '两份资料均记录了葡萄糖。')
            self.assertEqual(partial['auto_analysis'], 'processing')
            return '两份资料均记录了葡萄糖。\n\n两份的葡萄糖读数相同。'

        with patch('backend.main.recognize_report_with_vision', return_value=ocr), \
             patch('backend.main.vision_ocr_key', return_value='fixture'), \
             patch('backend.main.model_configuration', return_value=('key', 'deepseek-flash', VISION_DESTINATION)), \
             patch('backend.main.validated_report_reply', side_effect=generate) as model:
            upload = self.client.post(url, files=files, data={'ocr_destination': VISION_DESTINATION,
                'content': '两张的葡萄糖有变化吗', 'upload_token': '2' * 36})
            self.assertEqual(upload.status_code, 200, upload.text)
            initial = self.client.get(history).json()
            self.assertEqual(initial[-1]['auto_analysis'], 'recognizing')
            self.assertTrue(process_next_report())
            self.assertFalse(process_next_automatic_analysis())
            self.assertTrue(process_next_report())
            action = root + f'/assistant/automatic-analysis/{initial[-1]["id"]}'
            self.assertEqual(self.client.post(action, json={'action': 'stop'}).json()['auto_analysis'], 'stopped')
            self.assertFalse(process_next_automatic_analysis())
            self.assertEqual(self.client.post(action, json={'action': 'retry'}).json()['auto_analysis'], 'queued')
            self.assertTrue(process_next_automatic_analysis())
            model.assert_called_once()
        messages = self.client.get(history).json()
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]['mode'], 'model')
        self.assertIn('读数相同', messages[1]['content'])
        self.assertEqual(messages[1]['report_ids'], messages[0]['report_ids'])
        rows = self.client.get(root + '/observations').json()
        self.assertEqual([row['data_state'] for row in rows], ['ocr', 'ocr'])

    def test_attachment_without_caption_analyzes_after_ocr_retry(self):
        member = self.member('报告摘要测试成员')
        root = f'/api/v1/members/{member}'
        chat = self.client.post(root + '/assistant/conversations', json={}).json()['id']
        history = root + f'/assistant/messages?conversation_id={chat}'
        ocr = {'report_date': '2025-01-03', 'date_candidates': [], 'ocr_text': '葡萄糖 | 5.0 | mmol/L | 3.9-6.1'}
        with patch('backend.main.vision_ocr_key', return_value='fixture'), \
             patch('backend.main.model_configuration', return_value=('key', 'deepseek-flash', VISION_DESTINATION)), \
             patch('backend.main.recognize_report_with_vision', side_effect=[ValueError('fixture'), ocr]), \
             patch('backend.main.validated_report_reply', return_value='报告主要发现。') as model:
            upload = self.client.post(root + f'/reports?source=chat&analysis=auto&conversation_id={chat}',
                data={'ocr_destination': VISION_DESTINATION}, files={'file': ('summary.png', b'\x89PNG\r\n\x1a\nsummary', 'image/png')})
            self.assertEqual(upload.status_code, 200, upload.text)
            self.assertTrue(process_next_report())
            self.assertFalse(process_next_automatic_analysis())
            self.assertEqual(self.client.get(history).json()[-1]['auto_analysis'], 'blocked')
            path = root + f'/reports/{upload.json()["id"]}'
            failed = self.client.get(path).json()
            retry = self.client.post(path + '/vision-ocr', json={'confirmed': True, 'destination': VISION_DESTINATION, 'revision': failed['revision']})
            self.assertEqual(retry.status_code, 200, retry.text)
            self.assertTrue(process_next_report())
            self.assertTrue(process_next_automatic_analysis())
            self.assertIn('主要发现', model.call_args.args[2])
            self.assertEqual(self.client.get(history).json()[-1]['content'], '报告主要发现。')

    def test_rag_debug_reuses_context_without_sending_unless_requested(self):
        member = self.member('调试环境测试成员')
        root = f'/api/v1/members/{member}'
        old = self.report(member, 'debug-prior', date='2001-01-01')
        current = self.report(member, 'debug-current', date='2002-01-01',
            text='年龄：47 岁\n性别：男\n低密度脂蛋白胆固醇 | 4.1 | mmol/L | 0–3.12')
        path = root + '/assistant/rag-debug'
        body = {'question': '主要发现，姓名：调试环境测试成员', 'report_ids': [current], 'include_history': True}
        with patch('backend.knowledge._vector_queries', return_value=[]), \
             patch('backend.main.validated_report_reply', return_value='引用已授权报告 [REPORT-001]。') as model:
            response = self.client.post(path, json=body)
            self.assertEqual(response.status_code, 200, response.text)
            preview = response.json()
            self.assertEqual(preview['model_status'], 'preview')
            self.assertNotIn('调试环境测试成员', str(preview))
            self.assertEqual(47, preview['context']['本报告解读对象']['年龄'])
            self.assertEqual(old, preview['context']['同一成员的相关历史指标'][0]['report_id'])
            self.assertGreater(preview['context']['当前报告']['报告距解读天数'], 365)
            self.assertIn('历史报告', preview['context']['当前报告']['状态解释'])
            model.assert_not_called()
        with TestClient(app) as family:
            sign_in(family, 'family', 'Health2026!').raise_for_status()
            self.assertEqual(family.post(path, json=body).status_code, 403)

    def test_same_report_image_pdf_and_text_reach_the_same_medical_request(self):
        from io import BytesIO
        import pypdfium2
        from reportlab.pdfgen.canvas import Canvas
        from backend.assistant_stream import MEDIA_TYPE
        from backend.knowledge import KnowledgeChunk, KnowledgeDocument, active_chunks
        from backend.report_vision_ocr import ReportPage

        member = self.member('跨输入一致性测试成员')
        root = f'/api/v1/members/{member}'
        self.report(member, 'parity-history', date='2024-02-03', text='LDL-C 4.2 mmol/L 0–3.4')
        rows = [
            ('LDL-C', '低密度脂蛋白胆固醇', '3.8', 'mmol/L', '0–3.4'),
            ('APOB', '载脂蛋白B', '120', 'mg/dL', '60–100'),
            ('HDL-C', '高密度脂蛋白胆固醇', '1.35', 'mmol/L', '1.0–2.2'),
            ('ALT', '谷丙转氨酶', '48', 'IU/L', '9–48'),
            ('AST', '谷草转氨酶', '26', 'IU/L', '15–40'),
            ('GLU', '葡萄糖', '4.8', 'mmol/L', '3.9–6.1'),
            ('A/G', '白球比', '1.48', '', '1.0–2.2'),
        ]
        pdf_bytes = BytesIO()
        canvas = Canvas(pdf_bytes)
        canvas.drawString(70, 785, 'Test report - 2025-02-03 - age 45 - male')
        for index, (code, _, value, unit, ref) in enumerate(rows):
            canvas.drawString(70, 755 - 22 * index, f'{code}  {value}  {unit}  {ref}')
        canvas.save()
        png_bytes = BytesIO()
        with pypdfium2.PdfDocument(pdf_bytes.getvalue()) as pdf:
            page = pdf[0]
            bitmap = page.render(scale=2)
            with bitmap.to_pil() as image:
                image.save(png_bytes, format='PNG')
            bitmap.close()
            page.close()
        transcription = ReportPage.model_validate({
            'dates': ['报告日期：2025-02-03'], 'age_years': 45, 'sex': '男',
            'rows': [{'name': code, 'value': value, 'unit': unit, 'reference': ref}
                     for code, _, value, unit, ref in rows],
        })
        caption = '请综合解释异常和临界指标，并说明如何随访。'
        pasted = '\n'.join(['体检报告 项目 结果 单位 参考范围', '报告日期：2025-02-03 年龄：45岁 性别：男 姓名：SyntheticHidden',
                            *[f'{name} {value} {unit} {ref}' for _, name, value, unit, ref in rows], caption])
        with Session(engine) as db:
            db.add(CareGoal(member_id=member, code='ldl', high=3.05, condition='空腹',
                            source='合成档案目标', goal_date='2024-02-04', state='active'))
            sources = {}
            for code, title, excerpt in (
                ('ldl', 'LDL-C and apolipoprotein B in lipid management',
                 'LDL-C and apolipoprotein B can be considered together in cardiovascular risk assessment for dyslipidemia.'),
                ('alt', 'ALT and AST in abnormal liver blood tests',
                 'Clinical interpretation of ALT and AST measurements depends on liver blood test results, context and follow-up.'),
            ):
                doc = KnowledgeDocument(source_key='input-parity-' + code, title=title,
                    version='Parity fixture', publisher='Test corpus', url='https://example.test/parity', rights='Fixture',
                    review_state='approved', enabled=True)
                db.add(doc)
                db.flush()
                chunk = KnowledgeChunk(document_id=doc.id, entry_key=code, title=title, summary=excerpt,
                    original_text=excerpt, category='full_text', topic='Fixture', keywords=[],
                    audience='', required_facts=[], applicability='', section=title, digest=code,
                    review_state='approved', enabled=True)
                db.add(chunk)
                db.flush()
                sources[code] = chunk.id
            db.commit()
        scoped_sources = active_chunks().where(KnowledgeChunk.id.in_(sources.values()))
        captured = []
        answer = (
            f'LDL-C 与载脂蛋白B可结合评估血脂相关风险 [KB-{sources["ldl"]:03}]。'
            f'ALT 恰在报告参考上限，结合 AST 及临床背景判断，单次结果不能确诊 [KB-{sources["alt"]:03}]。\n\n'
            '本次 HDL 和葡萄糖在报告参考范围内。可以在日常管理中关注饮食和运动，并与医生讨论血脂及肝功能随访。'
        )

        async def provider(base, key, payload, streaming, delta, limit):
            self.assertEqual((base, key), (VISION_DESTINATION, 'synthetic-key'))
            if payload.get('response_format'):
                self.assertFalse(streaming)
                request = json.loads(payload['messages'][-1]['content'])
                return json.dumps({'issues': [], 'independent': [int(i) for i in request['草稿']]}), 'stop', 200
            self.assertTrue(streaming)
            captured.append((payload, limit))
            if delta:
                await delta(answer)
            return answer, 'stop', 200

        def chat():
            return self.client.post(root + '/assistant/conversations', json={}).json()['id']

        snapshots = []
        with (
            patch('backend.knowledge.active_chunks', return_value=scoped_sources),
            patch('backend.knowledge._vector_queries', return_value=[]),
            patch('backend.report_vision_ocr._read_page', return_value=transcription) as ocr,
            patch('backend.main.vision_ocr_key', return_value='ocr-fixture') as ocr_key,
            patch('backend.main.model_configuration', return_value=('synthetic-key', 'deepseek-flash', VISION_DESTINATION)),
            patch('backend.main.model_response', side_effect=provider),
        ):
            for name, data, mime in (('parity.png', png_bytes.getvalue(), 'image/png'),
                                     ('parity.pdf', pdf_bytes.getvalue(), 'application/pdf')):
                ocr_key.return_value = 'ocr-fixture'
                identifier = chat()
                response = self.client.post(root + f'/reports?source=chat&analysis=auto&conversation_id={identifier}',
                    data={'ocr_destination': VISION_DESTINATION, 'include_report_history': True,
                          'include_health_context': True, 'content': caption},
                    files={'file': (name, data, mime)})
                self.assertEqual(response.status_code, 200, response.text)
                report_id = response.json()['id']
                self.assertTrue(process_next_report())
                ocr_key.return_value = None  # The structured report no longer needs the OCR service.
                self.assertTrue(process_next_automatic_analysis())
                saved = self.client.get(root + f'/assistant/messages?conversation_id={identifier}').json()[-1]
                self.assertEqual(saved['mode'], 'model', saved)
                self.assertEqual(saved['content'], answer)
                self.assertEqual(len(saved['knowledge_sources']), 2)
                debug = self.client.post(root + '/assistant/rag-debug',
                    json={'question': caption, 'report_ids': [report_id], 'include_history': True,
                          'include_health_context': True})
                self.assertEqual(debug.status_code, 200, debug.text)
                snapshots.append(debug.json())
            ocr.assert_called()
            self.assertEqual(ocr.call_count, 2)
            identifier = chat()
            response = self.client.post(root + '/assistant/messages', headers={'accept': MEDIA_TYPE},
                json={'content': pasted, 'conversation_id': identifier, 'model_destination': VISION_DESTINATION,
                      'include_report_history': True, 'include_health_context': True})
            self.assertEqual(response.status_code, 200, response.text)
            saved = self.client.get(root + f'/assistant/messages?conversation_id={identifier}').json()[-1]
            self.assertEqual(saved['content'], answer, response.text)
            self.assertEqual(saved['evidence_origin'], 'pasted_report')
            self.assertEqual(len(saved['knowledge_sources']), 2)
            debug = self.client.post(root + '/assistant/rag-debug',
                json={'question': pasted, 'include_history': True, 'include_health_context': True})
            self.assertEqual(debug.status_code, 200, debug.text)
            snapshots.append(debug.json())

        self.assertEqual(len(captured), 3)
        audit = snapshots[0]['audit']
        for snapshot, (payload, limit) in zip(snapshots, captured):
            self.assertEqual(snapshot['model_request'], payload)
            self.assertEqual(snapshot['audit']['query_lanes'], audit['query_lanes'])
            self.assertEqual(snapshot['audit']['selected'], audit['selected'])
            self.assertEqual(limit, 48000)
        self.assertEqual(audit['borderline_indicators'], ['alt'])
        self.assertTrue(any(lane['scope'] == 'joint' for lane in audit['query_lanes']))
        self.assertEqual(set(audit['selected']), {f'KB-{value:03}' for value in sources.values()})
        baseline = None
        for payload, _ in captured:
            self.assertNotIn('SyntheticHidden', str(payload))
            self.assertEqual(payload['max_tokens'], 8192)
            self.assertEqual(payload['reasoning_effort'], 'low')
            evidence = json.loads(payload['messages'][1]['content'])
            readings = [{k: v for k, v in row.items() if k not in ('id', 'report_id')}
                        for row in evidence['当前报告']['检测结果']]
            self.assertEqual(len(readings), len(rows))
            self.assertEqual(len(evidence['同一成员的相关历史指标']), 1)
            self.assertEqual(evidence['同一成员的个体化背景']['护理目标'][0]['上限'], 3.05)
            content = (payload['messages'][0], payload['messages'][-1], readings, evidence['本报告解读对象'],
                       evidence['历史变化计算'], evidence['医学依据'], evidence['同一成员的个体化背景'])
            # Operand IDs are archive references and can differ for the same current measurement.
            for calc in content[4]:
                calc.pop('to')
            if baseline is None:
                baseline = content
            self.assertEqual(content, baseline)

    def test_explicit_model_scope_omits_history_by_default(self):
        member = self.member('模型发送范围')
        self.report(member, 'scope-older', date='2024-01-03')
        newer = self.report(member, 'scope-newer', text='低密度脂蛋白胆固醇 | 2.80 | mmol/L | 0-3.12')
        with patch('backend.main.model_configuration', return_value=('key', 'model', 'https://model.test/v1')), \
             patch('backend.main.model_reply', return_value='低密度脂蛋白胆固醇为 2.8 mmol/L。') as model:
            response = self.client.post(f'/api/v1/members/{member}/assistant/messages', json={
                'content': '请解读', 'report_ids': [newer], 'model_destination': 'https://model.test/v1',
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['messages'][1]['mode'], 'model')
        evidence = model.call_args.kwargs['evidence']
        self.assertEqual(evidence['当前报告']['报告编号'], newer)
        self.assertEqual(evidence['同一成员的相关历史指标'], [])
        self.assertNotIn('2024-01-03', str(evidence))

    def test_confirmation_uses_ocr_conversion_and_keeps_original(self):
        member = self.member('单位换算成员')
        report = self.report(member, 'unit-conversion', text='葡萄糖 | 90 | mg/dL | 70-110')
        url = f'/api/v1/members/{member}/reports/{report}/confirm'
        payload = self.confirmation_body(member, report)
        self.assertEqual(len(payload['items']), 1)
        response = self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()['confirmation']
        item = data['snapshot']['items'][0]
        self.assertAlmostEqual(item['value'], 90 / 18.018)
        self.assertAlmostEqual(item['ref_high'], 110 / 18.018)
        self.assertEqual(item['unit'], 'mmol/L')
        self.assertEqual(item['original_measurement'], {'value': 90, 'unit': 'mg/dL', 'ref_low': 70, 'ref_high': 110})
        self.assertTrue(self.client.post(url, json=payload).json()['replayed'])


if __name__ == "__main__":
    try:
        result = unittest.main(exit=False)
    finally:
        engine.dispose()
        temporary.cleanup()
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
