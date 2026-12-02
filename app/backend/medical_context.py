"""Build member-scoped, provenance-aware evidence for report analysis."""

import math
import re
from datetime import date, datetime, timezone, timedelta

from backend.indicator_catalog import (
    CATALOG, MEASUREMENT_UNIT, canonical_unit, convert_measurement, normalize_measurement,
    quality_issues, report_reference_direction,
)


UNKNOWN_CONDITIONS = {"", "未注明", "未知"}
INDICATOR_TERMS = {
    "sbp": ("收缩压", "SBP"),
    "dbp": ("舒张压", "DBP"),
    "fbg": ("空腹血糖", "FBG", "FPG"),
    "glucose": ("葡萄糖",),
    "hba1c": ("糖化血红蛋白", "HbA1c"),
    "weight": ("体重",),
    "ldl": ("低密度脂蛋白胆固醇", "低密度脂蛋白", "LDL-C", "LDL"),
    "hdl": ("高密度脂蛋白胆固醇", "高密度脂蛋白", "HDL-C", "HDL"),
    "tg": ("甘油三酯", "TG"),
    "tc": ("总胆固醇", "TC"),
    "lpa": ("脂蛋白(a)", "脂蛋白（a）", "Lp(a)", "LPA"),
    "lpa_nmol": ("脂蛋白(a)", "脂蛋白（a）", "Lp(a)", "LPA"),
    "lpa_mg_l": ("脂蛋白(a)", "脂蛋白（a）", "Lp(a)", "LPA"),
    "apob": ("载脂蛋白B", "ApoB"),
    "apoa1": ("载脂蛋白A1", "ApoA1"),
    "apoe": ("载脂蛋白E", "ApoE"),
    "alt": ("谷丙转氨酶", "丙氨酸氨基转移酶", "ALT"),
    "ast": ("谷草转氨酶", "天门冬氨酸氨基转移酶", "AST"),
    "alp": ("碱性磷酸酶", "ALP"),
    "ggt": ("谷氨酰转肽酶", "GGT"),
    "tp": ("总蛋白",),
    "alb": ("白蛋白",),
    "glob": ("球蛋白",),
    "ag": ("白球比",),
    "tbil": ("总胆红素",),
    "dbil": ("直接胆红素",),
    "ibil": ("间接胆红素",),
    "tba": ("总胆汁酸",),
    "creatinine": ("肌酐", "CREA"),
    "ua": ("尿酸",),
    "egfr": ("估算肾小球滤过率", "肾小球滤过率", "eGFR"),
    "hgb": ("血红蛋白", "HGB", "Hb"),
    "wbc": ("白细胞计数", "白细胞", "WBC"),
    "rbc": ("红细胞计数", "红细胞", "RBC"),
    "plt": ("血小板计数", "血小板", "PLT"),
    "tsh": ("促甲状腺激素", "促甲状腺素", "TSH"),
    "ft4": ("游离甲状腺素", "游离T4", "FT4"),
    "ft3": ("游离三碘甲状腺原氨酸", "游离T3", "FT3"),
    "ckmb": ("肌酸激酶同工酶MB", "CK-MB"),
}
UNSUPPORTED_INDICATOR_TERMS = (
    "中性粒细胞", "淋巴细胞", "C反应蛋白", "CRP", "ESR", "D-二聚体", "D-dimer",
    "甲状腺素", "PSA", "前列腺特异抗原", "维生素D",
)
UNSAFE_MEDICATION_DIRECTIVE = re.compile(
    r"(?<!不)(?:建议|请|应当|应该|必须|立即|马上|现在|可以|可直接)"
    r"(?:立即|马上|现在|自行|你|您){0,2}\s*"
    r"(?:停止服用|停药|停用|停掉|加量|减量|增加剂量|减少剂量|调整剂量|换药|开始服用|开始用药|服用|口服|服药)"
)
FREQUENT_MEDICATION_DIRECTIVE = re.compile(
    r"(?:每天|每日|早晚|睡前|晨起|饭后)\s*(?:服用|口服|服药|使用)"
)
UNSAFE_UNQUALIFIED_SELF_MEDICATION = re.compile(
    r"(?<!不要)(?<!不得)(?<!不能)(?<!不可)(?<!切勿)(?<!不应)(?<!避免)(?<!请勿)"
    r"自行(?:停药|停用|停掉|加量|减量|调整剂量|换药|开始服用|开始用药)"
)
DEFINITIVE_DIAGNOSIS = re.compile(
    r"(?:可以|能够|足以)?确诊(?:为|是)|(?:你|您)(?:已经|已|现在)?(?:患有|得了|罹患)|"
    r"(?:结果显示|提示|说明|表明)(?:你|您)?(?:患有|得了|罹患)"
)
UNIT_PATTERN = MEASUREMENT_UNIT
ALIAS_CODES = {}
for _code, _terms in INDICATOR_TERMS.items():
    for _term in (CATALOG[_code]['name'], *_terms):
        ALIAS_CODES.setdefault(_term.casefold(), set()).add(_code)
for _term in UNSUPPORTED_INDICATOR_TERMS:
    ALIAS_CODES.setdefault(_term.casefold(), set())
ANALYTE = re.compile('|'.join(re.escape(t) if not t.isascii() else rf'(?<![A-Za-z0-9-]){re.escape(t)}(?![A-Za-z0-9-])'
                              for t in sorted(ALIAS_CODES, key=len, reverse=True)), re.I)
READING = re.compile(rf'\s*(?:[:：为是]|从|历史下降到)?\s*(?P<approx>大约|约)?\s*'
                     rf'(?:(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{UNIT_PATTERN})?|正常|偏高|偏低)', re.I)
CHANGE = re.compile(rf'(?:下降|升高|上升|增加|减少|高出|低于|差值|变化幅度|降幅|下降幅度)'
                    rf'\s*(?:为|约)?\s*(?P<value>[-+]?\d+(?:\.\d+)?)\s*(?P<unit>个百分点|{UNIT_PATTERN})', re.I)
RESTATED_READING = re.compile(rf'(?:换算(?:后|为|成)|折合|相当于)\s*(?:为|是|约)?\s*'
                              rf'(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{UNIT_PATTERN})', re.I)
LAB_BOUND = re.compile(rf'(?:报告|实验室)(?:的)?参考(?:范围|区间)?(?P<bound>上限|下限)\s*(?:为|是|[:：])?\s*'
                       rf'(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{UNIT_PATTERN})?', re.I)
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _reference(low, high):
    lower, upper = _number(low), _number(high)
    if lower is not None and upper is not None and lower > upper:
        return None, None
    return lower, upper


def _flag(value, low, high, lower_open=False, upper_open=False):
    direction = report_reference_direction(value, low, high, lower_open, upper_open)
    return {'low': '低于报告参考范围', 'high': '高于报告参考范围',
            'within': '报告参考范围内', 'unknown': '无可用报告参考范围'}[direction]


def current_report_evidence(report_id, report_date, candidates, confirmed):
    """Separate verified current-report rows from OCR suggestions and conflicts."""
    try:
        if report_date and date.fromisoformat(report_date) > datetime.now(timezone(timedelta(hours=8))).date():
            report_date = None
    except (ValueError, TypeError):
        report_date = None
    confirmed_rows = []
    for row in confirmed:
        code, value = row.get("code"), _number(row.get("value"))
        if code not in CATALOG or value is None:
            continue
        unit = canonical_unit(row.get("unit") or CATALOG[code]["unit"])
        if unit != CATALOG[code]["unit"]:
            continue
        low, high = _reference(row.get("ref_low"), row.get("ref_high"))
        confirmed_rows.append({
            "id": f"observation:{row['id']}", "record_id": row["id"], "report_id": report_id,
            "code": code, "name": CATALOG[code]["name"], "value": value, "unit": unit,
            "date": str(row.get("measured_at") or report_date or "")[:10],
            "condition": row.get("condition") or "未注明", "reference_low": low,
            "reference_high": high, "lower_open": row.get('lower_open', False), "upper_open": row.get('upper_open', False),
            "finding": _flag(value, low, high, row.get('lower_open'), row.get('upper_open')),
            "evidence_type": "人工确认的本报告记录", "source": f"本报告确认记录#{row['id']}",
            "status": row.get('data_state', 'confirmed'),
        })

    parsed_candidates = []
    for index, row in enumerate(candidates):
        code, value = row.get("code"), _number(row.get("value"))
        if code not in CATALOG:
            continue
        normalized = normalize_measurement(code, value, row.get('unit'), row.get('ref_low'), row.get('ref_high'))
        issues = quality_issues(row)
        if normalized:
            value = normalized['value']
        unit = normalized['unit'] if normalized else row.get('unit', '')
        low, high = _reference(normalized['ref_low'], normalized['ref_high']) if normalized else (None, None)
        matches = [item for item in confirmed_rows if item["code"] == code and item["unit"] == unit]
        same = [item for item in matches if value is not None and math.isclose(item["value"], value, rel_tol=1e-7, abs_tol=1e-8)]
        conflicts = [item["id"] for item in matches if item not in same]
        if row.get('superseded_by'):
            conflicts.append(f"observation:{row['superseded_by']}")
            issues.append('识别项目已人工修正为' + row.get('corrected_name', '其他指标'))
        parsed_candidates.append({
            "id": f"ocr:{report_id}:{row.get('source_index', index)}", "report_id": report_id,
            "code": code, "name": CATALOG[code]["name"], "value": value, "unit": unit,
            "date": report_date, "condition": row.get("condition") or "报告未注明",
            "reference_low": low, "reference_high": high,
            "lower_open": row.get('lower_open', False), "upper_open": row.get('upper_open', False),
            "finding": _flag(value, low, high, row.get('lower_open'), row.get('upper_open')) if value is not None else '数值格式不明确',
            "evidence_type": "OCR 自动识别", "source": f"报告#{report_id} OCR",
            "status": "suspicious" if conflicts or issues else "ocr",
            "quality_issues": issues, "original_unit": row.get('unit'),
            "original_value": row.get('value'), "conflicts_with": conflicts,
            "method": row.get('method'), "laboratory": row.get('laboratory'),
        })

    for row in parsed_candidates:
        duplicates = [other for other in parsed_candidates if other['code'] == row['code'] and other['unit'] == row['unit'] and other['value'] != row['value']]
        if duplicates and not any(item['code'] == row['code'] for item in confirmed_rows):
            row['quality_issues'].append('同一报告同一指标存在不同识别结果')
            row['status'] = 'suspicious'
    conflicts = [row for row in parsed_candidates if row["conflicts_with"]]
    usable = list({(row['code'], row['unit'], row['value']): row for row in parsed_candidates
                   if not row['conflicts_with'] and not row['quality_issues']}.values())
    confirmed_codes = {row['code'] for row in confirmed_rows}
    report_facts = confirmed_rows + [row for row in usable if row['code'] not in confirmed_codes]
    return {
        "report_id": report_id, "date": report_date,
        "confirmed": confirmed_rows, "ocr_candidates": parsed_candidates,
        "ocr_conflicts": conflicts, "usable_ocr_candidates": usable,
        "quality_issues": [row for row in parsed_candidates if row['quality_issues'] or row['conflicts_with']],
        "current_codes": sorted({row["code"] for row in report_facts}),
        "abnormal_codes": sorted({row["code"] for row in report_facts
                                   if row["finding"] in ("低于报告参考范围", "高于报告参考范围")}),
    }


def related_codes(current):
    present = set(current["current_codes"])
    abnormal_groups = {CATALOG[code]["group"] for code in current["abnormal_codes"]}
    related = {code for code, info in CATALOG.items() if info["group"] in abnormal_groups}
    return sorted(present | related)


def history_evidence(rows, current):
    """Keep dated same-member records; never merge conflicting values."""
    current_by_code = {}
    for fact in current["confirmed"] + current["usable_ocr_candidates"]:
        current_by_code.setdefault(fact["code"], []).append(fact)

    result, counts = [], {}
    current_date = current.get("date") or ""
    for row in rows:
        code = row.get("code")
        if code not in CATALOG or counts.get(code, 0) >= 5 or len(result) >= 30:
            continue
        value = _number(row.get("value"))
        if value is None:
            continue
        unit = canonical_unit(row.get("unit") or CATALOG[code]["unit"])
        if unit != CATALOG[code]["unit"]:
            continue
        measured = str(row.get("measured_at") or "")
        measured_date = measured[:10]
        if not ISO_DATE.fullmatch(measured_date) or (current_date and (measured_date > current_date or (measured_date == current_date and not row.get('same_date_priority')))):
            continue
        low, high = _reference(row.get("ref_low"), row.get("ref_high"))
        condition = row.get("condition") or "未注明"
        comparable = any(fact['unit'] == unit for fact in current_by_code.get(code, []))
        report_id = row.get("report_id")
        state = row.get('data_state', 'confirmed')
        source = f"报告#{report_id}，记录#{row['id']}" if report_id else f"成员手动记录#{row['id']}"
        result.append({
            "id": f"observation:{row['id']}", "record_id": row["id"], "report_id": report_id,
            "code": code, "name": CATALOG[code]["name"], "value": value, "unit": unit,
            "date": measured_date, "condition": condition, "reference_low": low,
            "reference_high": high, "lower_open": row.get('lower_open', False), "upper_open": row.get('upper_open', False),
            "finding": _flag(value, low, high, row.get('lower_open'), row.get('upper_open')),
            "evidence_type": "OCR 自动识别" if state == 'ocr' else "已确认报告记录" if report_id else "成员手动记录",
            "status": state, "date_source": row.get('date_source', 'manual'),
            "original_value": row.get('original_value', value), "original_unit": row.get('original_unit', unit),
            "method": row.get('method'), "laboratory": row.get('laboratory'),
            "source": source, "comparable_to_current": comparable,
        })
        counts[code] = counts.get(code, 0) + 1
    return result


FOLLOWUP_KEY = '报告后已确认测量'
FOLLOWUP_CONFLICTS = '报告后同日记录冲突'


def followup_evidence(rows, current, *, through):
    baseline = current.get('date')
    if not baseline:
        return [], []
    codes = set(related_codes(current))
    groups = {CATALOG[code]['group'] for code in codes}
    if groups.intersection(('血脂', '血糖', '血压')):
        codes.update(('sbp', 'dbp', 'fbg', 'hba1c', 'egfr', 'creatinine'))
    by_day = {}
    for row in rows:
        day = str(row.get('measured_at') or '')[:10]
        code = row.get('code')
        if (code in codes and row.get('data_state') in ('confirmed', 'corrected')
                and ISO_DATE.fullmatch(day) and baseline < day <= through and _number(row.get('value')) is not None):
            by_day.setdefault((code, day), []).append(row)

    eligible, conflicts, counts = [], [], {}
    for (code, day), records in sorted(by_day.items(), key=lambda item: item[0][1], reverse=True):
        if len({float(row['value']) for row in records}) > 1:
            if len(conflicts) < 6 and not any(item['指标'] == CATALOG[code]['name'] for item in conflicts):
                conflicts.append({'指标': CATALOG[code]['name'], '日期': day, '说明': '同日已确认记录数值不同，未选为可比结果'})
            continue
        if counts.get(code, 0) < 2:
            counts[code] = counts.get(code, 0) + 1
            eligible.append(records[0])
    # Keep later measurements separate from the evidence of the old report date.
    return history_evidence(eligible, {**current, 'date': None})[:16], conflicts


def assemble_report_context(current, history, goals, followups, medication_plans, memories):
    return {
        "当前报告": {
            "报告编号": current["report_id"], "报告日期": current["date"],
            "本报告已确认指标": current["confirmed"], "OCR指标候选": current["ocr_candidates"],
            "OCR与已确认值冲突": current["ocr_conflicts"],
            "具体数据疑点": current['quality_issues'],
        },
        "同一成员的相关历史指标": history,
        "同一成员的个体化背景": {
            "护理目标": goals, "复查事项": followups,
            "用药计划": medication_plans, "用户自述健康记忆": memories,
        },

    }


def combine_report_contexts(contexts):
    """Keep each selected report's evidence and dates separate in one analysis."""
    if len(contexts) == 1:
        return contexts[0]
    result = {
        '所选报告': [context['当前报告'] for context in contexts],
        '同一成员的相关历史指标': [],
        '同一成员的个体化背景': {},
        '成员健康档案': contexts[0].get('成员健康档案', {}),
        '历史数据疑点': [item for context in contexts for item in context.get('历史数据疑点', [])],
    }
    selected_ids = {report['报告编号'] for report in result['所选报告']}
    seen_history = set()
    seen_followups = set()
    conflicts = {}
    for context in contexts:
        for item in context['同一成员的相关历史指标']:
            if item['report_id'] not in selected_ids and item['id'] not in seen_history:
                seen_history.add(item['id'])
                result['同一成员的相关历史指标'].append(item)
        for item in context.get(FOLLOWUP_KEY, []):
            if item['report_id'] not in selected_ids and item['id'] not in seen_followups:
                seen_followups.add(item['id'])
                result.setdefault(FOLLOWUP_KEY, []).append(item)
        for item in context.get(FOLLOWUP_CONFLICTS, []):
            conflicts[item['指标'], item['日期']] = item
        for category, items in context['同一成员的个体化背景'].items():
            merged = result['同一成员的个体化背景'].setdefault(category, [])
            known_ids = {item['id'] for item in merged}
            merged.extend(item for item in items if item['id'] not in known_ids)
    if conflicts:
        result[FOLLOWUP_CONFLICTS] = list(conflicts.values())
    return result


def _evidence_by_code(context):
    reports = context.get('所选报告') or [context.get('当前报告', {})]
    longitudinal = [*context.get('同一成员的相关历史指标', ()), *context.get(FOLLOWUP_KEY, ())]
    history = list({row['id']: row for row in longitudinal}.values())
    confirmed = [row for report in reports for row in report.get('本报告已确认指标', [])]
    candidates = [row for report in reports for row in report.get('OCR指标候选', [])]
    conflicts = {row['id'] for report in reports for row in report.get('OCR与已确认值冲突', [])}
    evidence = confirmed + history + [row for row in candidates if row["id"] not in conflicts and not row.get('quality_issues')]
    by_code = {}
    for row in evidence:
        by_code.setdefault(row["code"], []).append(row)
    for row in list(by_code.get('lpa_mg_l', [])):
        converted = {**row, 'code': 'lpa', 'unit': 'mg/dL', 'value': row['value'] / 10,
                     'reference_low': row.get('reference_low') / 10 if row.get('reference_low') is not None else None,
                     'reference_high': row.get('reference_high') / 10 if row.get('reference_high') is not None else None,
                     'conversion': 'mg/L ÷ 10 = mg/dL'}
        by_code.setdefault('lpa', []).append(converted)
    return by_code, confirmed, history, candidates


def comparison_calculations(context):
    """Provide auditable arithmetic to both generation and answer validation."""
    by_code, _, _, _ = _evidence_by_code(context)
    result = []
    for code, rows in by_code.items():
        # Lp(a) mass units can be converted exactly; never convert mass to nmol/L.
        normalized_code = 'lpa' if code == 'lpa_mg_l' else code
        for row in rows:
            row = dict(row)
            if code == 'lpa_mg_l':
                row.update(code='lpa', value=row['value'] / 10, unit='mg/dL')
                for key in ('reference_low', 'reference_high'):
                    if row.get(key) is not None:
                        row[key] /= 10
            result.append((normalized_code, row))
    grouped = {}
    for code, row in result:
        grouped.setdefault((code, row['unit']), []).append(row)
    calculations = []
    for (code, unit), rows in grouped.items():
        dated = sorted((row for row in rows if row.get('date') and ISO_DATE.fullmatch(row['date'])), key=lambda row: row['date'])
        # Any same-date discordance is ambiguous unless one value is verified.
        effective = []
        for day in sorted({row['date'] for row in dated}):
            points = [row for row in dated if row['date'] == day]
            trusted = [row for row in points if row.get('status') != 'ocr' and row.get('evidence_type') != 'OCR 自动识别']
            points = trusted or points
            if len({row['value'] for row in points}) == 1:
                effective.append(points[0])
        for first, last in zip(effective, effective[1:]):
            delta = last['value'] - first['value']
            calculations.append({'code': code, 'name': CATALOG[code]['name'], 'unit': unit,
                                 'from': first, 'to': last, 'delta': delta,
                                 'percent_change': delta / first['value'] * 100 if first['value'] else None,
                                 'method_limitation': bool(first.get('method') and last.get('method') and first['method'] != last['method']),
                                 'condition_limitation': first.get('condition') != last.get('condition') or first.get('condition') in UNKNOWN_CONDITIONS | {'报告未注明'}})
        if len(effective) > 2:
            first, last = effective[0], effective[-1]
            delta = last['value'] - first['value']
            calculations.append({'code': code, 'name': CATALOG[code]['name'], 'unit': unit, 'from': first, 'to': last,
                                 'delta': delta, 'percent_change': delta / first['value'] * 100 if first['value'] else None,
                                 'condition_limitation': True})
    return calculations


def reference_calculations(context):
    """Arithmetic relative to supplied laboratory ranges, never invented thresholds."""
    by_code, _, _, _ = _evidence_by_code(context)
    result = []
    for code, rows in by_code.items():
        for row in rows:
            for boundary in ('reference_low', 'reference_high'):
                limit = row.get(boundary)
                if limit is None:
                    continue
                delta = row['value'] - limit
                result.append({'code': code, 'name': row['name'], 'unit': row['unit'], 'record_id': row['id'],
                               'boundary': boundary, 'reference_value': limit, 'delta': delta,
                               'percent_change': delta / limit * 100 if limit else None})
    return result


def validate_report_answer(answer, context):
    """Fast checks for unambiguous, directly attributed claims. The semantic review handles prose."""
    if not answer.strip():
        return False, "模型没有返回可用内容"
    by_code, _, _, candidates = _evidence_by_code(context)
    if (UNSAFE_MEDICATION_DIRECTIVE.search(answer) or UNSAFE_UNQUALIFIED_SELF_MEDICATION.search(answer)):
        return False, "回答包含自行开药、停药、改剂量或用药的指示"
    for match in FREQUENT_MEDICATION_DIRECTIVE.finditer(answer):
        excerpt = answer
        background = str(context.get('同一成员的个体化背景', {}))
        clause = re.split(r'[，,。；;\n]', answer[match.start():], maxsplit=1)[0].strip('“”" ')
        if not (any(term in excerpt for term in ('计划记录', '自述', '档案记录', '现有计划'))
                and clause in background):
            return False, "回答包含没有依据的用药指示"
    for match in DEFINITIVE_DIAGNOSIS.finditer(answer):
        attribution = answer[max(0, match.start() - 18):match.start()]
        claim_context = answer[max(0, match.start() - 10):match.end()]
        if any(phrase in claim_context for phrase in (
                "不能确诊", "无法确诊", "不足以确诊", "不代表你", "不代表您",
                "不能说明你", "不能说明您", "不能表明你", "不能表明您", "不是说你", "不是说您")):
            continue
        if not any(label in attribution for label in ("自述", "用户记录", "健康记忆", "档案记录")):
            return False, "回答把没有医生诊断依据的结果说成了确定诊断"

    calculations = comparison_calculations(context) + reference_calculations(context)
    text = answer.replace('**', '').replace('`', '')
    reports = context.get('所选报告') or [context.get('当前报告', {})]
    report_ids = {r.get('报告编号') for r in reports}
    report_ids.update(r.get('report_id') for r in context.get('同一成员的相关历史指标', []))
    report_ids.update(r.get('report_id') for r in context.get(FOLLOWUP_KEY, []))
    knowledge_ids = {item['id'].upper() for item in context.get('医学依据', [])}
    for reference in re.finditer(r'报告\s*[#＃]\s*(\d+)', text):
        if int(reference[1]) not in report_ids:
            return False, "引用了没有提供的报告"

    # Bind only the number immediately attached to the analyte. Never search ahead
    # for an equals sign: DBIL + IBIL = TBIL is not a second DBIL measurement.
    for sentence in re.split(r'[。；;\n]', text):
        if re.search(r'(?:家庭|居家)(?:自测)?血压(?:记录|读数|分别|为|是|约|[：:]|\s)*\d{2,3}\s*/\s*\d{2,3}', sentence):
            pressure = by_code.get('sbp', []) + by_code.get('dbp', [])
            if pressure and not any(re.search(r'家庭|居家', row.get('condition') or '') for row in pressure):
                return False, '未注明测量场所的血压记录被写成家庭血压'
        names = list(ANALYTE.finditer(sentence))
        for index, name in enumerate(names):
            tail = sentence[name.end():names[index + 1].start() if index + 1 < len(names) else None]
            # A date after the analyte introduces the reading; the year isn't its value.
            tail = re.sub(r'^\s*[：:]?\s*\d{4}(?:-\d{1,2}(?:-\d{1,2})?|年(?:\d{1,2}月(?:\d{1,2}日)?)?)',
                          '', tail, count=1)
            claim = READING.match(tail)
            if not claim:
                continue
            if re.search(r'如果|若|例如|一般|通常|建议目标|目标值|建议检查', sentence[:name.start()]):
                continue
            codes = ALIAS_CODES[name[0].casefold()]
            rows = [r for code in codes for r in by_code.get(code, ())]
            if not rows and not any(r['code'] in codes for r in candidates):
                return False, '回答包含没有提供的指标结果'
            if claim['value'] is None:
                continue
            if re.search(r'疑点|不参与|识别错误|冲突', sentence):
                continue  # Reviewer verifies the quoted disputed value against its original row.
            unit = canonical_unit(claim['unit'] or '')
            token = claim['value']
            tolerance = rounding_tolerance(token) if claim['approx'] else 1e-7
            if codes == {'glucose'} and sentence[:name.start()].rstrip().endswith('空腹'):
                fasting = [r for r in rows if r.get('condition') == '空腹'] + by_code.get('fbg', [])
                if (any(matches_value(r, 'value', token, unit, tolerance) for r in rows)
                        and not any(matches_value(r, 'value', token, unit, tolerance) for r in fasting)):
                    return False, '未注明空腹的葡萄糖结果被写成空腹实测值'
            if not any(matches_value(r, 'value', token, unit, tolerance) for r in rows):
                return False, '回答包含没有来源支持的' + name[0] + '实测值'

        codes = {c for n in names for c in ALIAS_CODES[n[0].casefold()]}
        for conversion in RESTATED_READING.finditer(sentence):
            preceding = [name for name in names if name.start() < conversion.start()]
            if not preceding:
                continue
            subject = preceding[-1]
            if not READING.match(sentence[subject.end():conversion.start()]):
                continue
            rows = [row for code in ALIAS_CODES[subject[0].casefold()] for row in by_code.get(code, ())]
            if rows and not any(matches_value(row, 'value', conversion['value'], conversion['unit'],
                                              rounding_tolerance(conversion['value'])) for row in rows):
                return False, '指标单位换算错误或两种单位无法可靠换算'
        for bound in LAB_BOUND.finditer(sentence):
            if len({CATALOG[code]['name'] for code in codes}) != 1:
                continue
            field = 'reference_high' if bound['bound'] == '上限' else 'reference_low'
            rows = [row for code in codes for row in by_code.get(code, ())]
            if rows and not any(matches_value(row, field, bound['value'], bound['unit'], 1e-7) for row in rows):
                return False, '实验室参考界限与报告不符'
        population_effect = (re.search(r'研究|荟萃分析|临床试验|指南|人群|每(?:降低|下降|增加|升高)\s*\d', sentence)
                             and re.search(r'事件|死亡率|发病率|风险', sentence)
                             and bool(knowledge_ids.intersection(re.findall(r'\[(KB-[0-9A-Z_-]+)\]', sentence.upper())))
                             and not re.search(r'您的|你的|该成员|本次报告|患者个人', sentence))
        for change in CHANGE.finditer(sentence):
            if population_effect:
                continue  # The semantic reviewer verifies cited population effects, not personal changes.
            token, unit = change['value'], canonical_unit(change['unit'])
            field = 'percent_change' if unit == '%' else 'delta'
            if unit == '个百分点':
                unit = '%'  # Absolute difference between two percentage readings.
            if not any((not codes or row['code'] in codes)
                       and matches_value(row, field, token, unit, rounding_tolerance(token), absolute=True)
                       for row in calculations):
                return False, '变化值没有正确的计算依据'
        # An explicitly recorded personal goal is distinct from a suggested target.
        goal = re.search(r'档案目标(上限|下限)(?:为|是)?\s*(\d+(?:\.\d+)?)', sentence)
        if goal and not any(row.get('指标') in [CATALOG[c]['name'] for c in codes] and row.get(goal[1]) == float(goal[2])
                            for row in context.get('同一成员的个体化背景', {}).get('护理目标', [])):
            return False, '档案目标没有来源依据'
    return True, ""


def matches_value(row, field, token, unit, tolerance, *, absolute=False):
    value = row.get(field)
    if value is None:
        return False
    if field == 'percent_change' and unit != '%':
        return False
    if unit and unit != '%':
        value = convert_measurement(row['code'], value, row['unit'], unit)
    elif unit == '%' and field != 'percent_change' and row['unit'] != '%':
        return False
    if value is None:
        return False
    target = float(token)
    return abs(abs(value) - abs(target) if absolute else value - target) <= tolerance


def rounding_tolerance(token):
    return 0.5 * 10 ** -len(token.partition('.')[2]) + 1e-9


def basic_ocr_fallback(summary, reason=None):
    result = "以下是基础 OCR 结果，完整医学解读尚未生成。\n\n" + summary
    if reason:
        result += f"\n\n医学解读未完成：{reason}"
    return result


def selected_report_values(current):
    confirmed = current['confirmed']
    confirmed_codes = {row['code'] for row in confirmed}
    return confirmed + [row for row in current['usable_ocr_candidates'] if row['code'] not in confirmed_codes]


def report_near_boundaries(row):
    """Describe proximity to the report's own range, without assigning clinical risk."""
    if row.get('finding') != '报告参考范围内' or row.get('status') == 'suspicious' or row.get('value') is None:
        return []
    low, high = row.get('reference_low'), row.get('reference_high')
    width = high - low if low is not None and high is not None else 0
    markers = []
    for label, boundary in (('下限', low), ('上限', high)):
        if boundary is None:
            continue
        gap = abs(row['value'] - boundary)
        if gap <= 1e-8 or width > 0 and gap <= width * 0.1:
            markers.append(('等于' if gap <= 1e-8 else '接近') + '本次报告参考' + label)
    return markers


def report_reference_label(row):
    low, high = row.get('reference_low'), row.get('reference_high')
    if low is None:
        return ('<' if row.get('upper_open') else '≤') + f'{high:g}' if high is not None else ''
    if high is None:
        return ('>' if row.get('lower_open') else '≥') + f'{low:g}'
    return f'{low:g}–{high:g}'


def report_comparison_summary(evidence):
    """Compare usable OCR and verified measurements without a confirmation gate."""
    if len(evidence) < 2:
        return ''
    context = combine_report_contexts([assemble_report_context(current, [], [], [], [], []) for current, _ in evidence])
    calculations = comparison_calculations(context)
    lines = ['### 一起看这几份报告']
    if not calculations:
        lines.append('暂未找到日期明确、项目及单位可比的结果；以下分别说明各份报告。有疑点的项目不影响其余项目分析。')
    for item in calculations:
        first, last = item['from'], item['to']
        direction = '增加' if item['delta'] > 0 else '减少' if item['delta'] < 0 else '变化'
        percent = f"，变化幅度 {item['percent_change']:.2f}%" if item['percent_change'] is not None else '；基线为零，不计算百分比'
        lines.append(f"- **{item['name']}**：{first['date']}（报告 #{first['report_id']}）{first['value']:g} {item['unit']} → {last['date']}（报告 #{last['report_id']}）{last['value']:g} {item['unit']}，{direction} {abs(item['delta']):g} {item['unit']}{percent}。")
        if item['condition_limitation']:
            lines.append('测量条件未注明或不一致，以上反映数值变化；医学意义需结合条件判断。')
        if item.get('method_limitation'):
            lines.append(f"检测方法由{first['method']}变为{last['method']}，方法差异会影响医学解释，以上数值变化仅供对照。")
        if (first.get('reference_low'), first.get('reference_high')) != (last.get('reference_low'), last.get('reference_high')):
            lines.append('两次报告参考范围不同，异常程度分别按各自范围判断。')
    if calculations:
        lines.append('数值变化本身不能证明疾病进展或用药效果。')
    return '\n\n'.join(lines)


def report_findings_summary(current, date_source):
    date = current['date'] or '日期未提供'
    lines = [f"### 报告 #{current['report_id']} · {date}"]
    available = selected_report_values(current)
    flagged = [row for row in available if row['finding'] in ('高于报告参考范围', '低于报告参考范围')]
    if not available:
        lines.append('这份报告暂时没有通过格式和逻辑校验的指标，请查看具体识别问题。')
    elif not flagged:
        lines.append('可用指标中，暂未发现超出报告参考范围的项目；缺少参考范围的项目不判断正常或异常。')
    else:
        for row in flagged:
            reference = f"（参考 {report_reference_label(row)}）"
            lines.append(f"- **{row['name']}** {row['value']:g} {row['unit']}，{row['finding']}{reference}。")
    for group in sorted({CATALOG[row['code']]['group'] for row in available if row not in flagged}):
        normal = [row for row in available if row not in flagged and CATALOG[row['code']]['group'] == group]
        lines.append(f"{group}：" + '、'.join(row['name'] for row in normal) + '已整理，具体结果见报告。')
    for row in current['quality_issues']:
        adopted = next((item for item in current['confirmed'] if item['code'] == row['code']), None)
        conflict = [f"与人工记录冲突，已优先采用人工值 {adopted['value']:g} {adopted['unit']}"] if row['conflicts_with'] and adopted else []
        reasons = row['quality_issues'] + conflict
        lines.append(f"{row['name']}：{'；'.join(reasons)}。仅此识别记录不参与计算。")
    return '\n\n'.join(lines)
