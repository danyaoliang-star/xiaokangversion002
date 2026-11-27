"""Describe what a report tests using its OCR text, without model calls."""
import re
import unicodedata

from backend.report_analysis import extract_indicators

PANELS = [
    ('肝功能', r'肝(?:脏)?功(?:能)?(?:全套|组合|检查|检测|测定)?'),
    ('肾功能', r'肾(?:脏)?功(?:能)?(?:全套|组合|检查|检测|测定)?'),
    ('血脂', r'血脂(?:全套|组合|分析|检查|检测|测定|[二三四六七八]项)?|脂质谱'),
    ('血常规', r'血(?:液)?常规|血细胞分析'),
    ('尿常规', r'尿(?:液)?常规|尿液分析'),
    ('甲状腺功能', r'甲状腺功能|甲功(?:三项|五项|七项|全套)?'),
    ('凝血功能', r'凝血(?:功能|四项|全套|检测|检查)'),
    ('电解质', r'电解质(?:全套|组合|测定|检测|检查)?'),
    ('心肌酶', r'心肌酶(?:谱|全套|组合)?'),
    ('肿瘤标志物', r'肿瘤标志物'),
    ('糖化血红蛋白', r'糖化血红蛋白'),
    ('糖耐量试验', r'葡萄糖耐量|糖耐量'),
    ('血糖', r'血糖(?:检测|测定|检查|组合|全套)?'),
]
FIELDS = re.compile(r'(?:检测项目|检验项目|检查项目|检验名称|检查名称|项目名称|项目组合)\s*[:：|]\s*')
PRIVATE = re.compile(r'姓名|患者|病人|身份证|住址|电话|门诊号|住院号|病历号|条码|建议|复查|诊断|病史|医嘱')
END_FIELD = re.compile(r'(?:标本|样本|送检|采样|采集|报告|审核|打印|性别|年龄|科室|床号|备注|姓名|患者|门诊号|住院号)\s*[:：]')
TITLE_CONTEXT = re.compile(r'检验报告|检查报告|检测报告|报告单|检测单|化验单|检验单|结果报告')


def panels_in(value):
    return [name for name, pattern in PANELS if re.search(pattern, value)]


def extract_report_label(text):
    text = unicodedata.normalize('NFKC', text or '')
    lines = [re.sub(r'[\t ]+', '', line).strip() for line in text.splitlines() if line.strip()]
    # Structured test-name fields take priority. Never reuse diagnosis or identity fields.
    for line in lines:
        for match in FIELDS.finditer(line):
            value = END_FIELD.split(line[match.end():], maxsplit=1)[0].strip(' |:：;；')
            value = re.split(r'[|;；]', value)[0].strip()
            if not value or len(value) > 60 or PRIVATE.search(value):
                continue
            if re.search(r'结果|参考(?:范围|区间)|单位', value):
                continue
            if re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9()（）+、，,\-/]+', value) and (
                panels_in(value) or re.search(r'检测|检查|测定|试验|筛查|分析|常规|功能|全套|组合|CT|MRI|超声|心电图', value, re.I)
            ):
                return {'test_name': value, 'test_name_source': 'ocr', 'test_name_evidence': ['报告项目名称字段']}
    for line in lines[:25]:
        if not PRIVATE.search(line) and TITLE_CONTEXT.search(line):
            labels = panels_in(line)
            if labels:
                return {'test_name': '、'.join(labels) + '检测', 'test_name_source': 'ocr', 'test_name_evidence': ['报告标题']}

    items = extract_indicators(text)
    names = {item['name'] for item in items}
    groups = [
        ('肝功能', {'谷丙转氨酶', '谷草转氨酶', '碱性磷酸酶', '谷氨酰转肽酶', '总蛋白', '白蛋白', '球蛋白', '白球比', '总胆红素', '直接胆红素', '间接胆红素', '总胆汁酸'}, 2),
        ('肾功能', {'肌酐', '尿酸'}, 2),
        ('血脂', {'总胆固醇', '甘油三酯', '高密度脂蛋白胆固醇', '低密度脂蛋白胆固醇', '脂蛋白(a)', '载脂蛋白B'}, 2),
        ('血糖', {'葡萄糖', '空腹血糖'}, 1),
    ]
    labels, evidence = [], []
    for label, members, minimum in groups:
        hits = sorted(names & members)
        if len(hits) >= minimum:
            labels.append(label)
            evidence.extend(hits)
    # Cell counts and thyroid panels are also identifiable even outside the trend catalog.
    families = [
        ('血常规', [r'(?:白细胞(?:计数)?|WBC)', r'(?:红细胞(?:计数)?|RBC)', r'(?:血红蛋白|HGB|Hb)', r'(?:血小板(?:计数)?|PLT)'], 3),
        ('甲状腺功能', [r'(?:促甲状腺激素|TSH)', r'(?:游离三碘甲状腺原氨酸|FT3)', r'(?:游离甲状腺素|FT4)'], 2),
    ]
    for label, patterns, minimum in families:
        hits = [pattern for pattern in patterns if any(re.search(pattern + r'[|:：↑↓]*\d', line, re.I) for line in lines)]
        if len(hits) >= minimum and not (label == '血常规' and re.search(r'尿常规|标本[:：|]*尿|尿液', text)):
            labels.append(label)
            evidence.append(label + '项目组合')
    if labels:
        return {'test_name': '、'.join(labels[:4]) + ('等检测' if len(labels) > 4 else '检测'),
                'test_name_source': 'indicators', 'test_name_evidence': evidence[:12]}
    if names:
        ordered = list(dict.fromkeys(item['name'] for item in items))
        title = '、'.join(ordered[:2]) + ('等检测' if len(ordered) > 2 else '检测')
        return {'test_name': title[:80], 'test_name_source': 'indicators', 'test_name_evidence': ordered[:2]}
    return {'test_name': '', 'test_name_source': 'unknown', 'test_name_evidence': []}
