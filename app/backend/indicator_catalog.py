"""Canonical storage units and conservative mapping of OCR candidates."""
import re
import math

CATALOG = {
    'sbp': {'name': '收缩压', 'unit': 'mmHg', 'group': '血压'},
    'dbp': {'name': '舒张压', 'unit': 'mmHg', 'group': '血压'},
    'fbg': {'name': '空腹血糖', 'unit': 'mmol/L', 'group': '血糖'},
    'weight': {'name': '体重', 'unit': 'kg', 'group': '体格测量'},
    'glucose': {'name': '葡萄糖', 'unit': 'mmol/L', 'group': '血糖'},
    'hba1c': {'name': '糖化血红蛋白', 'unit': '%', 'group': '血糖'},
    'ldl': {'name': '低密度脂蛋白胆固醇', 'unit': 'mmol/L', 'group': '血脂'},
    'hdl': {'name': '高密度脂蛋白胆固醇', 'unit': 'mmol/L', 'group': '血脂'},
    'tg': {'name': '甘油三酯', 'unit': 'mmol/L', 'group': '血脂'},
    'tc': {'name': '总胆固醇', 'unit': 'mmol/L', 'group': '血脂'},
    'lpa': {'name': '脂蛋白(a)', 'unit': 'mg/dL', 'group': '血脂'},
    'lpa_nmol': {'name': '脂蛋白(a)', 'unit': 'nmol/L', 'group': '血脂'},
    'lpa_mg_l': {'name': '脂蛋白(a)', 'unit': 'mg/L', 'group': '血脂'},
    'apob': {'name': '载脂蛋白B', 'unit': 'mg/dL', 'group': '血脂'},
    'apoa1': {'name': '载脂蛋白A1', 'unit': 'g/L', 'group': '血脂'},
    'apoe': {'name': '载脂蛋白E', 'unit': 'mg/L', 'group': '血脂'},
    'alt': {'name': '谷丙转氨酶', 'unit': 'IU/L', 'group': '肝功能'},
    'ast': {'name': '谷草转氨酶', 'unit': 'IU/L', 'group': '肝功能'},
    'alp': {'name': '碱性磷酸酶', 'unit': 'IU/L', 'group': '肝功能'},
    'ggt': {'name': '谷氨酰转肽酶', 'unit': 'IU/L', 'group': '肝功能'},
    'tp': {'name': '总蛋白', 'unit': 'g/L', 'group': '肝功能'},
    'alb': {'name': '白蛋白', 'unit': 'g/L', 'group': '肝功能'},
    'glob': {'name': '球蛋白', 'unit': 'g/L', 'group': '肝功能'},
    'ag': {'name': '白球比', 'unit': '', 'group': '肝功能'},
    'tbil': {'name': '总胆红素', 'unit': 'μmol/L', 'group': '肝功能'},
    'dbil': {'name': '直接胆红素', 'unit': 'μmol/L', 'group': '肝功能'},
    'ibil': {'name': '间接胆红素', 'unit': 'μmol/L', 'group': '肝功能'},
    'tba': {'name': '总胆汁酸', 'unit': 'μmol/L', 'group': '肝功能'},
    'creatinine': {'name': '肌酐', 'unit': 'μmol/L', 'group': '肾功能'},
    'ua': {'name': '尿酸', 'unit': 'μmol/L', 'group': '肾功能'},
    'egfr': {'name': '估算肾小球滤过率', 'unit': 'mL/min/1.73m²', 'group': '肾功能'},
    'hgb': {'name': '血红蛋白', 'unit': 'g/L', 'group': '血常规'},
    'wbc': {'name': '白细胞计数', 'unit': '10^9/L', 'group': '血常规'},
    'rbc': {'name': '红细胞计数', 'unit': '10^12/L', 'group': '血常规'},
    'plt': {'name': '血小板计数', 'unit': '10^9/L', 'group': '血常规'},
    'tsh': {'name': '促甲状腺激素', 'unit': 'mIU/L', 'group': '甲状腺功能'},
    'ft4': {'name': '游离甲状腺素', 'unit': 'pmol/L', 'group': '甲状腺功能'},
    'ft3': {'name': '游离三碘甲状腺原氨酸', 'unit': 'pmol/L', 'group': '甲状腺功能'},
    'ckmb': {'name': '肌酸激酶同工酶MB', 'unit': 'ng/mL', 'group': '心肌标志物'},
}


REFERENCE_NUMBER = r'\d+(?:\.\d+)?'
REFERENCE_RANGE = re.compile(rf'({REFERENCE_NUMBER})\s*[-‐‑–—−－~～至]+\s*({REFERENCE_NUMBER})')
REFERENCE_BOUND = re.compile(rf'(<=|>=|≤|≥|<|>|＜|＞)\s*({REFERENCE_NUMBER})')
MEASUREMENT_UNIT = (
    r'mL\s*/\s*min\s*/\s*1\.73\s*m(?:²|\^?2)|'
    r'(?:[×x*]\s*)?10\s*(?:\^\s*(?:12|9)|¹²|⁹)\s*/\s*L|'
    r'(?:[μµunmp]?mo[l1]|mg|g|ng|IU|[mμµu]IU|U|[mμµu]U|k)'
    r'\s*/\s*(?:[dmμµu]?[Ll1])|%|mmHg|kg'
)


def parse_report_reference(text):
    limits = REFERENCE_RANGE.fullmatch(text.strip())
    if limits:
        return float(limits[1]), float(limits[2]), False, False
    bound = REFERENCE_BOUND.fullmatch(text.strip())
    if not bound:
        return None, None, False, False
    operator, value = bound[1], float(bound[2])
    if operator in ('>', '＞', '>=', '≥'):
        return value, None, operator in ('>', '＞'), False
    return None, value, False, operator in ('<', '＜')


def report_reference_direction(value, low, high, lower_open=False, upper_open=False):
    if low is not None and (value < low or (lower_open and value == low)):
        return 'low'
    if high is not None and (value > high or (upper_open and value == high)):
        return 'high'
    return 'within' if low is not None or high is not None else 'unknown'


def canonical_unit(value):
    unit = re.sub(r'\s+', '', value).replace('µ', 'μ')
    unit = re.sub(r'mo1', 'mol', unit, flags=re.I)
    unit = re.sub(r'^([×x*])(?=10)', '', unit, flags=re.I).replace('¹²', '^12').replace('⁹', '^9')
    aliases = {row['unit'].lower(): row['unit'] for row in CATALOG.values()}
    aliases.update({'u/l': 'IU/L', 'umol/l': 'μmol/L', '1': '', '比值': '', 'g/dl': 'g/dL',
                    'μiu/ml': 'μIU/mL', 'uiu/ml': 'μIU/mL', 'μu/ml': 'μIU/mL', 'uu/ml': 'μIU/mL',
                    'mu/l': 'mIU/L', 'k/μl': 'K/μL', 'k/ul': 'K/μL', 'm^2': 'm²',
                    'ml/min/1.73m2': 'mL/min/1.73m²', 'ml/min/1.73m^2': 'mL/min/1.73m²'})
    return aliases.get(unit.lower(), unit)


UNIT_FACTORS = {
    'ldl': {'mg/dL': 1 / 38.67}, 'hdl': {'mg/dL': 1 / 38.67},
    'tc': {'mg/dL': 1 / 38.67}, 'tg': {'mg/dL': 1 / 88.57},
    'glucose': {'mg/dL': 1 / 18.018}, 'fbg': {'mg/dL': 1 / 18.018},
    'apob': {'g/L': 100}, 'apoa1': {'mg/dL': 0.01}, 'creatinine': {'mg/dL': 88.4},
    'lpa': {'mg/L': 0.1}, 'lpa_mg_l': {'mg/dL': 10},
    'hgb': {'g/dL': 10}, 'wbc': {'K/μL': 1}, 'plt': {'K/μL': 1}, 'tsh': {'μIU/mL': 1},
}


def convert_measurement(code, value, from_unit, to_unit):
    factors = {CATALOG[code]['unit']: 1.0, **UNIT_FACTORS.get(code, {})}
    origin, destination = (factors.get(canonical_unit(unit)) for unit in (from_unit, to_unit))
    return value * origin / destination if origin is not None and destination is not None else None


def normalize_measurement(code, value, unit, low=None, high=None):
    """Only explicit, analyte-specific conversions; Lp(a) molar/mass never mix."""
    unit = canonical_unit(unit or '')
    target = CATALOG[code]['unit']
    factor = convert_measurement(code, 1.0, unit, target)
    if factor is None:
        return None
    try:
        values = [float(item) * factor if item is not None else None for item in (value, low, high)]
    except (ValueError, TypeError):
        return None
    if any(item is not None and not math.isfinite(item) for item in values):
        return None
    return dict(value=values[0], unit=target, ref_low=values[1], ref_high=values[2])


def quality_issues(row):
    """Data checks, not a confidence score or a clinical normality judgement."""
    code = row.get('code')
    if code not in CATALOG:
        return ['指标项目无法对应']
    try:
        value = float(row.get('value'))
    except (TypeError, ValueError):
        return ['结果不是明确的数值，请核对识别字符或界限符号']
    if not math.isfinite(value):
        return ['结果不是有效的有限数值']
    unit = canonical_unit(row.get('unit') or '')
    if not unit and CATALOG[code]['unit']:
        return ['结果单位缺失，请核对原件单位']
    normalized = normalize_measurement(code, row.get('value'), row.get('unit'), row.get('ref_low'), row.get('ref_high'))
    if normalized is None:
        return [f"单位 {unit or '无单位'} 无法可靠换算，或参考范围格式无效"]
    value = normalized['value']
    if value is None or value < 0 or (code in ('sbp', 'dbp', 'weight') and value == 0):
        return ['数值格式或正负号不合理']
    # Deliberately broad input guards. An out-of-reference value is NOT an OCR error.
    maximum = 100 if code in ('ldl', 'hdl', 'tc', 'tg', 'glucose', 'fbg', 'ag') else 1000000
    if value > maximum:
        return ['数值数量级明显异常，请核对小数点及单位']
    low, high = normalized['ref_low'], normalized['ref_high']
    if (low is not None and low < 0) or (high is not None and high < 0) or (low is not None and high is not None and low > high):
        return ['参考范围格式冲突']
    return []


def candidate_fields(items):
    rows = []
    for index, item in enumerate(items):
        unit = canonical_unit(item['unit'])
        matches = [code for code, value in CATALOG.items() if value['name'] == item['name']]
        code = next((code for code in matches if CATALOG[code]['unit'] == unit), matches[0] if matches else '')
        low, high, lower_open, upper_open = parse_report_reference(item['reference'])
        numeric = bool(re.fullmatch(r'\d+(?:\.\d+)?', item['value']))
        rows.append({**item, 'source_index': index, 'code': code, 'unit': unit,
                     'ref_low': low, 'ref_high': high, 'lower_open': lower_open, 'upper_open': upper_open,
                     'condition': '空腹' if code == 'fbg' else '未注明',
                     'suggested': bool(code and numeric and normalize_measurement(code, item['value'], unit))})
        rows[-1]['quality_issues'] = quality_issues(rows[-1])
        rows[-1]['suggested'] = rows[-1]['suggested'] and not rows[-1]['quality_issues']
    return rows
