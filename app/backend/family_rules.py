"""Local, traceable Lp(a) flags. No disease diagnosis or inheritance probability."""
from itertools import combinations

RELATIONSHIPS = {
    'unknown': '尚未确认', 'parent_child': '亲生父母与子女', 'siblings': '亲生兄弟姐妹',
    'grandparent': '祖孙（血缘）', 'other_blood': '其他血缘亲属', 'not_blood': '无血缘关系',
}
BLOOD_RELATIONS = {'parent_child', 'siblings', 'grandparent', 'other_blood'}
LPA_CODES = {'lpa': 'mg/dL', 'lpa_nmol': 'nmol/L', 'lpa_mg_l': 'mg/L'}
CUTPOINTS = {'mg/dL': 50, 'nmol/L': 125, 'mg/L': 500}
REFERENCES = [
    {'title': '美国心脏协会：脂蛋白(a)', 'url': 'https://www.heart.org/en/health-topics/cholesterol/genetic-conditions/lipoprotein-a'},
    {'title': 'NLA 2024 Lp(a) 科学声明更新', 'url': 'https://www.lipid.org/resource/a-focused-update-to-the-2019-nla-scientific-statement-on-use-of-lipoproteina-in-clinical-practice/'},
    {'title': '2026 血脂管理指南要点', 'url': 'https://professional.heart.org/en/science-news/2026-guideline-on-the-management-of-dyslipidemia/top-things-to-know'},
]


def assess_lpa(value, unit, upper, adult=True):
    cutoff = CUTPOINTS[unit]
    lab_high = upper is not None and value > upper
    risk_high = adult and value >= cutoff
    return {'lab_high': lab_high, 'risk_high': risk_high, 'elevated': lab_high or risk_high,
            'cutpoint': cutoff if adult else None, 'lab_label': '超出报告参考上限' if lab_high else '报告未提供参考上限' if upper is None else '未超出报告参考上限',
            'risk_label': ('达到 Lp(a) 风险提示切点' if risk_high else '未达到该风险提示切点') if adult else '本页不对未成年人或年龄未知的记录套用成人切点'}


def family_lpa_signals(members, relationships):
    indexed = {(row['first_member_id'], row['second_member_id']): row for row in relationships}
    signals = []
    for first, second in combinations(members, 2):
        key = tuple(sorted((first['id'], second['id'])))
        relation = indexed.get(key, {'kind': 'unknown'})
        names = first['name'] + '与' + second['name']
        pair = {'member_ids': [first['id'], second['id']], 'names': names, 'kind': relation['kind'],
                'relationship': RELATIONSHIPS[relation['kind']], 'unit_note': '', 'family_signal': False}
        if first['status'] != 'ready' or second['status'] != 'ready':
            signals.append({**pair, 'status': 'insufficient', 'title': '资料还不完整',
                            'text': names + '的资料尚不足以生成共同升高提示，请补充或核对各自的已确认记录。'})
            continue
        a, b = first['record'], second['record']
        if a['unit'] != b['unit']:
            pair['unit_note'] = '原单位不同，分别按各自参考范围和切点评估，未换算或比较数值高低。'
        if not (a['assessment']['elevated'] and b['assessment']['elevated']):
            signals.append({**pair, 'status': 'no_shared_signal', 'title': '本次未形成共同升高提示',
                'text': '所列记录未同时出现升高信号。这个结果不能排除遗传因素，也不代表个人心血管风险低。'})
            continue
        if relation['kind'] == 'unknown':
            signals.append({**pair, 'status': 'relationship_required', 'title': '请先确认血缘关系',
                'text': names + '的检测记录均出现 Lp(a) 升高信号；血缘关系尚未确认，暂不生成家族线索。'})
            continue
        if relation['kind'] not in BLOOD_RELATIONS:
            signals.append({**pair, 'status': 'not_blood', 'title': '共同升高记录',
                'text': names + '均有 Lp(a) 升高记录，已登记为无血缘关系，因此不生成家族遗传线索。'})
            continue
        both_lab = a['assessment']['lab_high'] and b['assessment']['lab_high']
        both_cutoff = a['assessment']['risk_high'] and b['assessment']['risk_high']
        basis = '二人的结果均超出各自报告参考上限。' if both_lab else '二人的结果均达到各自单位对应的风险提示切点。' if both_cutoff else '二人分别依据报告参考上限或风险提示切点出现升高信号，判断依据不同。'
        if both_lab and not both_cutoff:
            basis += '超出医院参考范围与达到指南风险提示切点分别列示，不能混为同一判断。'
        signals.append({**pair, 'status': 'family_elevation', 'family_signal': True, 'title': '发现家族共同升高线索',
            'text': names + '均有已确认的 Lp(a) 升高记录，发现家族共同升高线索，建议结合家族心血管病史进一步评估。',
            'basis': basis, 'next_step': '可携带双方报告咨询医生，评估个人整体心血管风险，并咨询其他一级亲属是否需要检测 Lp(a)。此提示不确定遗传来源，也不作遗传病确诊或遗传概率估算。'})
    return signals
