"""Citation checks and minimum disclosure for assistant model requests."""

import re

from backend.indicator_catalog import MEASUREMENT_UNIT, canonical_unit
from backend.medical_context import (
    ALIAS_CODES, ANALYTE, UNSAFE_MEDICATION_DIRECTIVE, UNSAFE_UNQUALIFIED_SELF_MEDICATION,
    matches_value, rounding_tolerance,
)

CITATION = re.compile(r'\[\s*((?:KB|REPORT)-[0-9A-Za-z_-]+)\s*\]', re.I)
CITATION_TOKEN = re.compile(r'(?<![A-Z0-9_-])(?:KB|REPORT)-[0-9A-Z_-]+', re.I)
MARKDOWN_LINK = re.compile(r'\[([^]\n]*)\]\(https?://[^)\s]+\)', re.I)
CITATION_PROMPT = (
    '把报告事实、医学依据、分析推测和缺失信息写清楚。用 [REPORT-数字] 标示用到的个人报告，'
    '用 [KB-数字] 标示真正支持当前说法的已审资料。请紧邻相应句子标注，使用资料里给出的完整编号。'
    '可以补充可靠、低风险的通用医学知识，用「一般来说」等自然措辞交代来源层次。通用提示不挂文献编号。'
    '只在会改变判断时说明具体不确定性，合并在一处。不要在正文里描述知识库检索状态。'
    '分开说明本次实验室参考区间、诊断界值、风险增强阈值、启动治疗条件与个体化治疗目标。'
    '诊断、个人风险分层、用药和临床数值界限需要直接适用的证据。证据不足时改为说明还缺什么或建议专业评估。'
    '报出指南数值时紧跟支持它的确切原文引用，并交代条件；勿编造指南、链接或引用。'
    '未人工确认的 OCR 指标要注明来源，具体有疑点的候选不可用于个人定量结论。'
    '缺失的资料只说明本次未提供，不推断档案是否存在相应记录。'
    '以自己的话综合陈述，禁止粘贴原文段落或整张表作为回答。文献书名、章节、页码由客户端从真实来源展开。'
    '一次说明同一项数据和结论，简要问题直接回答，不描述内部审核过程。'
)
_CLAIM_BREAK = re.compile(r'[。！？；;\n]|(?<!\d)\.(?=\s)')
_LEADING_CITATIONS = re.compile(rf'^\s*(?:(?:{CITATION.pattern})\s*)+', re.I)
_LIMIT_LABEL = (
    r'诊断(?:标准|界值|阈值|切点)|(?:高血压|家庭血压|诊室血压|空腹血糖受损|糖尿病前期)(?:的)?(?:阈值|界值|切点|起点)|'
    r'风险增强(?:因素)?(?:阈值|界值|切点)|'
    r'(?:启动|开始|起始)(?:药物)?治疗(?:的)?(?:阈值|界值|切点)|治疗(?:的)?目标(?:值)?|降脂目标|'
    r'(?:您|你)(?:的)?(?:目标(?:值)?|应控制在|应降(?:到|至))'
)
_CLINICAL_LIMIT = re.compile(
    rf'(?P<kind>{_LIMIT_LABEL})[^。；\n\d]{{0,36}}(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{MEASUREMENT_UNIT})', re.I)
_CLINICAL_LIMIT_AFTER_NUMBER = re.compile(
    rf'(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{MEASUREMENT_UNIT})\s*(?:才|便|即|就)?(?:达到|属于|作为|是|为)'
    rf'[^，,。；;\n]{{0,12}}?(?P<kind>{_LIMIT_LABEL})', re.I)
_SOURCE_NUMBER = re.compile(rf'(?<![A-Za-z0-9.])(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>{MEASUREMENT_UNIT})', re.I)
_PERSONAL_RISK = re.compile(
    r'(?:您|你|该成员|这位(?:患者|成员)|本次报告).{0,12}(?:属于|已(?:达到|归为)|是|判定为)(?:心血管)?'
    r'(?:极高危|超高危|很高危|高危|中危|低危)(?:人群|患者|组|风险)?')
_NAMED_SOURCE = re.compile(r'(?:根据|依据|参照|按照|参见|引自)[^，,。；;\n]{1,42}(?:指南|专家共识|教材|随机对照试验)')
_BP_ACTION_LIMIT = re.compile(r'(?:达到|超过|高于)\s*\d{2,3}\s*/\s*\d{2,3}\s*mmHg', re.I)


def report_id(identifier):
    return f'REPORT-{identifier:03}'


def _canonical_citation(identifier):
    prefix, _, suffix = identifier.upper().partition('-')
    return f'{prefix}-{int(suffix):03}' if re.fullmatch(r'[0-9]{1,12}', suffix) else identifier.upper()


def cited_ids(text):
    return list(dict.fromkeys(_canonical_citation(match[1]) for match in CITATION.finditer(text)))


def citation_claims(text):
    """Keep each citation with its sentence, including citations placed after punctuation."""
    claims = []
    for fragment in _CLAIM_BREAK.split(text):
        if claims and (prefix := _LEADING_CITATIONS.match(fragment)):
            claims[-1] += ' ' + prefix[0].strip()
            fragment = fragment[prefix.end():]
        if fragment.strip():
            claims.append(fragment.strip())
    return claims


def _indicator_codes(text):
    return {'lpa' if code in ('lpa_mg_l', 'lpa_nmol') else code
            for name in ANALYTE.finditer(text) for code in ALIAS_CODES[name[0].casefold()]}


def _threshold_supported(limit, kind, codes, sources):
    for source in sources:
        types = source.get('evidence_types') or []
        if types and kind not in types:
            continue
        excerpt = source.get('excerpt') or ''
        for printed in _SOURCE_NUMBER.finditer(excerpt):
            if canonical_unit(printed['unit']) == canonical_unit(limit['unit']):
                if float(printed['value']) == float(limit['value']):
                    return True
                continue
            if len(codes) == 1 and matches_value(
                    {'code': next(iter(codes)), 'value': float(printed['value']), 'unit': printed['unit']},
                    'value', limit['value'], limit['unit'], rounding_tolerance(limit['value'])):
                return True
    return False


def citation_issue(text, evidence):
    sources = {item['id']: item for item in evidence.get('医学依据', [])}
    available = sources.keys() | set(evidence.get('报告证据', {}))
    if set(cited_ids(text)) - available:
        return '段落引用了本次没有提供的证据'
    if UNSAFE_MEDICATION_DIRECTIVE.search(text) or UNSAFE_UNQUALIFIED_SELF_MEDICATION.search(text):
        return '回答含有自行用药或更改处方的指示'
    for claim in citation_claims(text):
        linked = [sources[identifier] for identifier in cited_ids(claim) if identifier in sources]
        codes = _indicator_codes(claim)
        for source in linked:
            direct = set(source.get('matched_indicators') or [])
            if source.get('indicator_code'):
                direct.add(source['indicator_code'])
            if direct.intersection(('lpa_mg_l', 'lpa_nmol')):
                direct.add('lpa')
            if codes and direct and codes.isdisjoint(direct):
                return '该文献片段讨论的指标与对应陈述不一致'
        if _PERSONAL_RISK.search(claim) and not linked:
            return '个体风险分层缺少直接适用的文献及个人风险资料'
        if _NAMED_SOURCE.search(claim) and not linked:
            return '声称依据指南或教材的结论缺少对应的文献引用'
        if _BP_ACTION_LIMIT.search(claim) and re.search(r'家庭|诊室|血压', claim) and not linked:
            return '血压行动阈值缺少直接适用的原文引用'
        limits = [*_CLINICAL_LIMIT.finditer(claim), *_CLINICAL_LIMIT_AFTER_NUMBER.finditer(claim)]
        for limit in limits:
            if re.search(r'(?:档案|记录)(?:中的?|已定的?)?$', claim[:limit.start()]):
                continue  # A pre-existing personal goal is checked against the member ledger.
            label = limit['kind']
            kind = ('clinical_threshold' if label.startswith(('诊断', '高血压', '家庭血压', '诊室血压',
                                                               '空腹血糖受损', '糖尿病前期')) else
                    'risk_enhancer' if label.startswith('风险') else
                    'treatment_start' if label.startswith(('启动', '开始', '起始')) else 'treatment_target')
            if not _threshold_supported(limit, kind, codes, linked):
                return '对应句子的文献未支持这个临床数值、单位或阈值类别'
    compact = re.sub(r'\s+', '', text)
    for item in evidence.get('医学依据', []):
        excerpt = re.sub(r'\s+', '', item.get('excerpt') or '')
        if len(excerpt) >= 96 and any(
                compact[start:start + 96] in excerpt for start in range(0, len(compact) - 95, 16)):
            return '段落连续照抄来源原文，需要用中文重新组织解读'
    return None


def strip_citations(text, valid):
    return CITATION.sub(lambda match: f'[{key}]' if (key := _canonical_citation(match[1])) in valid else '', text)


def validated_model_text(text):
    # Sources are rendered by the application from verified metadata.
    text = MARKDOWN_LINK.sub(r'\1', text)
    pattern = r'\[\s*(' + CITATION_TOKEN.pattern + r')\s*\]|【\s*(' + CITATION_TOKEN.pattern + r')\s*】|(' + CITATION_TOKEN.pattern + r')'
    return re.sub(pattern, lambda match: '[' + _canonical_citation(next(part for part in match.groups() if part)) + ']', text, flags=re.I)


def redact_text(text, identity_values):
    for value in sorted({value for value in identity_values if value}, key=len, reverse=True):
        if len(value) < 2:
            continue
        if value.isascii() and value.isalnum():
            text = re.sub(r'(?<!\w)' + re.escape(value) + r'(?!\w)', '当前成员', text, flags=re.I)
        else:
            text = text.replace(value, '当前成员')
    text = re.sub(r'(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}', '[已隐去]', text)
    text = re.sub(r'(?<!\d)(?:\d{17}[\dXx]|1[3-9]\d{9})(?!\d)', '[已隐去]', text)
    return re.sub(r'(?:姓名|身份证号?|住院号|门诊号|手机号|联系方式|家庭住址|住址)\s*[:：]\s*[^，。；,;\n]+',
                  '[已隐去]', text)
