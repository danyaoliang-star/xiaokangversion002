"""Clinical query planning, hybrid retrieval and evidence screening for report questions."""

import logging
import os
import re
from dataclasses import dataclass

from sqlalchemy import desc, select
from sqlalchemy.dialects.mysql import match
from sqlalchemy.exc import SQLAlchemyError

from backend import knowledge as kb
from backend.indicator_catalog import CATALOG
from backend.medical_context import INDICATOR_TERMS, report_near_boundaries, selected_report_values

logger = logging.getLogger(__name__)
RERANK_VERSION = 'clinical-evidence-v2'
RERANK_MIN_SCORE = 0.70
RECALL_LIMIT = 36

# Topic synonyms are shared by all indicators in a clinical area. Individual
# measurements still require their own evidence before being marked covered.
TOPIC_TERMS = {
    '血脂': ('血脂异常', '血脂管理', '胆固醇', '动脉粥样硬化性心血管疾病',
             'dyslipidemia', 'lipid management', 'cholesterol', 'ascvd'),
    '血压': ('高血压', '家庭血压', '血压测量', 'hypertension', 'blood pressure'),
    '血糖': ('血糖', '糖尿病', '空腹血糖', 'glycemic', 'diabetes', 'blood glucose'),
    '肝功能': ('肝功能', '肝酶', '转氨酶', 'liver biochemistries', 'liver function', 'liver enzymes', 'liver blood tests', 'suspected liver disease'),
    '肾功能': ('肾功能', '慢性肾病', '尿酸', 'kidney function', 'chronic kidney disease', 'uric acid'),
    '血常规': ('血常规', '全血细胞计数', 'complete blood count', 'haematology', 'hematology'),
    '甲状腺功能': ('甲状腺功能', 'thyroid function', 'thyroid function tests'),
    '体格测量': ('体重管理', '体质指数', 'weight management', 'body mass index'),
    '心肌标志物': ('心肌损伤', '心肌酶', 'myocardial injury', 'cardiac biomarkers'),
}

EXTRA_TERMS = {
    'ldl': ('LDL-C', 'low-density lipoprotein cholesterol', '坏胆固醇'),
    'hdl': ('HDL-C', 'high-density lipoprotein cholesterol', '好胆固醇'),
    'lpa': ('lipoprotein(a)', 'lipoprotein (a)', 'lipoprotein little a'),
    'apoe': ('Apo-E', 'Apo E', 'apolipoprotein E'),
    'apob': ('apolipoprotein B',),
    'apoa1': ('ApoA-I', 'apolipoprotein A-I'),
    'sbp': ('systolic blood pressure', 'systolic pressure'),
    'dbp': ('diastolic blood pressure', 'diastolic pressure'),
    'fbg': ('FPG', 'fasting plasma glucose', 'fasting blood glucose'),
    'glucose': ('blood glucose',),
    'tg': ('triglycerides', 'triglyceride'),
    'tc': ('total cholesterol',),
    'alt': ('alanine aminotransferase',),
    'ast': ('aspartate aminotransferase',),
    'alp': ('alkaline phosphatase',),
    'ggt': ('gamma-glutamyl transferase',),
    'creatinine': ('creatinine',),
    'hba1c': ('glycated hemoglobin', 'glycated haemoglobin'),
    'egfr': ('estimated glomerular filtration rate',),
    'hgb': ('hemoglobin', 'haemoglobin'),
    'wbc': ('white blood cell count', 'leukocyte count'),
    'rbc': ('red blood cell count', 'erythrocyte count'),
    'plt': ('platelet count',),
    'tsh': ('thyroid stimulating hormone', 'thyroid-stimulating hormone'),
    'ft4': ('free thyroxine', 'free T4'),
    'ft3': ('free triiodothyronine', 'free T3'),
    'ua': ('uric acid', 'urate'),
    'tbil': ('total bilirubin',),
    'ckmb': ('creatine kinase mb', 'CKMB'),
}

_CLINICAL = re.compile(
    r'建议|指南|检测|评估|危险因素|风险|异常|参考范围|诊断|治疗|管理|复查|'
    r'\b(?:recommend\w*|guideline\w*|assess\w*|risk|diagnos\w*|treat\w*|management|screen\w*|'
    r'follow.up|reference interval|measurement|monitor\w*|clinical|cut.?off|threshold)\b')
_QUESTION_INTENTS = {
    'comparison': (r'变化|趋势|对比|上次|历次|历史|compar|trend', '复查 指标变化 检测条件', 'follow-up monitoring change'),
    'cause': (r'为什么|原因|影响因素|caus|why', '异常 原因 影响因素', 'causes determinants abnormal'),
    'measurement': (r'单位|换算|参考范围|检测方法|unit|assay', '检测 单位 参考范围', 'measurement units reference interval'),
    'management': (r'怎么办|改善|处理|下一步|复查|目标|用药|预防|治疗|manage|treat|target', '风险评估 管理 复查', 'risk assessment management follow-up'),
    'definition': (r'是什么|什么意思|何谓|定义|what is', '定义 含义 检测', 'definition interpretation measurement'),
}
_DEFAULT_FOCUS = ('异常 风险评估 临床意义', 'abnormal clinical significance risk assessment')
_BIBLIOGRAPHY = re.compile(r'^(?:references|bibliography|参考文献|参考资料)(?:\s*/|$)')
_PEDIATRIC = re.compile(r'儿童|青少年|儿科|小儿|新生儿|婴儿|\b(?:pediatric|paediatric|newborns?|infants?|children|adolescents?)\b')
_ADULT = re.compile(r'成人|成年人|\badults?\b')
_MATERNAL = re.compile(r'妊娠|孕妇|孕期|产妇|产后|母乳|哺乳期|围产期|胎儿|'
                       r'\b(?:pregnan\w*|preeclampsia|eclampsia|gestational|breast ?milk|breastfeed\w*|lactation|postpartum|maternal|perinatal)\b')
_WOMEN = re.compile(r'^(?:妇女|女性(?:人群|患者|专章)?|绝经后(?:女性)?|women|female patients|postmenopausal women)(?:\s*$|\s*[:：])')
_MEN = re.compile(r'^(?:男性(?:人群|患者|专章)?|men|male patients)(?:\s*$|\s*[:：])')
_LEARNING = re.compile(r'learning objectives|review questions|critical thinking questions|chapter review|复习题|学习目标')
_SPECIAL_SETTING = re.compile(r'灾难|难民|人道主义|covid.?19|humanitarian|disaster|refugees')
_RESEARCH_OR_DRUG = re.compile(r'新药|新型.{0,15}药|药物治疗|\b(?:drug therapy|new .*drugs?|phase [1-4iv]+|lipid-lowering drugs)\b')
_SPECIAL_LIPID_FRACTION = re.compile(r'\bsdldl\b|\bsdldl-c\b|small[, -]+dense ldl|小而密低密度脂蛋白')
_APOE_CONCENTRATION = re.compile(
    r'(?:serum|plasma|血清|血浆)\s*(?:concentration of\s+)?(?:apoe|apo-e|apolipoprotein e|载脂蛋白e)'
    r'|(?:apoe|apo-e|apolipoprotein e|载脂蛋白e)\s*(?:concentrations?|levels in (?:serum|plasma)|浓度|血清浓度|血浆浓度)')
_ASSESSMENT_SECTION = re.compile(r'风险评估|检测|测量|参考|阈值|诊断|随访|'
                                 r'risk assessment|testing|measurement|reference|threshold|diagnos|follow.up')
_LOW_RISK = re.compile(r'low[- ](?:overall )?risk|低危|低风险')
_DOSING_SECTION = re.compile(r'剂量方案|药物剂量|受体阻滞剂|通道阻滞剂|药名|'
                             r'dose regimens?|dosing|dosage|channel blockers?|receptor blockers?')
_DELIVERY_SECTION = re.compile(r'人员提供治疗|工作人员开展治疗|任务转移|task (?:shifting|sharing)|nonphysician')
_FIBROSIS_STAGING = re.compile(r'纤维化分期|fibrosis staging|stage of liver fibrosis')
_FIBROSIS_QUESTION = re.compile(r'纤维化|肝硬化|脂肪肝|弹性成像|cirrhosis|fibrosis|steatosis|steatotic|masld|fib-4')
_MEDICATION_REQUEST = re.compile(r'服药|药物|用药|药品|副作用|药名|用过|服用|medicine|drug|medication')
_EVIDENCE_TYPES = {
    'risk_enhancer': r'风险增强|危险增强|风险修饰|risk enhanc|risk modifi',
    'risk_stratification': r'风险分层|危险分层|总体风险|overall risk|risk stratification|risk assessment',
    'clinical_threshold': r'诊断(?:标准|阈值|界值|切点)|diagnostic (?:criteria|threshold|cut.?off)|threshold for diagnosis',
    'treatment_target': r'治疗目标|干预目标|目标值|达标|treatment (?:goal|target)|target levels?|therapeutic goal',
    'treatment_start': r'药物治疗(?:的)?(?:血压)?阈值|(?:initiat\w*|start\w*)[^.。]{0,55}(?:treatment|therapy)',
    'population_reference': r'参考标准|参考范围|reference (?:standard|range|interval)|desirable level',
}


@dataclass(frozen=True)
class SearchPlan:
    indicators: tuple[str, ...]
    borderline: tuple[str, ...]
    groups: tuple[str, ...]
    phrases: tuple[str, ...]
    keywords: tuple[str, ...]
    intent: str
    lanes: tuple[tuple[str, str], ...]


def _canonical(code):
    return 'lpa' if code in ('lpa_nmol', 'lpa_mg_l') else code


def indicator_terms(code):
    return tuple(dict.fromkeys((CATALOG[code]['name'], *INDICATOR_TERMS.get(code, ()), *EXTRA_TERMS.get(code, ()))))


def _normalize(value):
    return re.sub(r'\s*\)', ')', re.sub(r'\s*\(\s*', '(', kb.normalize(value)))


def _mentions(value, terms):
    return any(kb.contains(_normalize(term), value) for term in terms)


def plan_search(question, findings, profile):
    normalized = _normalize(question)
    explicit = [_canonical(code) for code in CATALOG if _mentions(normalized, indicator_terms(code))]
    abnormal = [code for report in findings for code in report.get('abnormal_codes', ()) if code in CATALOG]
    borderline = tuple(dict.fromkeys(_canonical(row['code']) for report in findings
                                    for row in selected_report_values(report) if report_near_boundaries(row)))
    measured = [code for report in findings for code in report.get('current_codes', ()) if code in CATALOG]
    indicators = tuple(dict.fromkeys([*explicit, *map(_canonical, abnormal), *borderline,
                                      *map(_canonical, measured[:8] if not abnormal and not borderline else [])]))
    groups = tuple(dict.fromkeys([*(CATALOG[code]['group'] for code in indicators),
                                  *(group for group, terms in TOPIC_TERMS.items() if group in normalized or _mentions(normalized, terms))]))
    intent, focus = next(((key, (zh, en)) for key, (pattern, zh, en) in _QUESTION_INTENTS.items()
                          if re.search(pattern, normalized)), ('review', _DEFAULT_FOCUS))
    age = profile.get('年龄')
    sex = profile.get('性别')
    population = ('儿童' if age is not None and age < 18 else '老年人' if age is not None and age >= 65 else '成人' if age is not None else '')
    population_en = {'儿童': 'children', '老年人': 'older adults', '成人': 'adults', '': ''}[population]
    keywords, lanes = [], []
    for code in indicators:
        terms = indicator_terms(code)
        english = next((term for term in reversed(terms) if term.isascii() and len(term) > 4), '')
        group = CATALOG[code]['group']
        topics = TOPIC_TERMS.get(group, (group,))
        variants = ' '.join(term for term in terms if term.isascii())
        lanes.append((code, ' '.join(filter(None, [terms[0], variants, topics[0], focus[0], population, sex]))))
        if english:
            lanes.append((code, ' '.join(filter(None, [english, focus[1], population_en, {'男': 'male', '女': 'female'}.get(sex)]))))
        if code in borderline:
            lanes.append((code, f'{terms[0]} 接近参考界限 检测意义 复查 {population}'.strip()))
        keywords.extend(terms)
    for group in groups:
        terms = TOPIC_TERMS.get(group, (group,))
        keywords.extend(terms)
        if not any(CATALOG[code]['group'] == group for code in indicators):
            lanes.append((group, f'{terms[0]} {focus[0]} {population}'.strip()))
    if len(indicators) > 1:
        names = [indicator_terms(code)[0] for code in indicators]
        english = [next((term for term in reversed(indicator_terms(code)) if term.isascii()), code) for code in indicators]
        lanes.extend((('joint', ' '.join([*names, '联合解读 危险因素 风险分层', population]).strip()),
                      ('joint', ' '.join([*english, 'combined findings risk assessment', population_en]).strip())))
        for group in groups:
            related = [indicator_terms(code)[0] for code in indicators if CATALOG[code]['group'] == group]
            if 1 < len(related) < len(indicators):
                lanes.append(('joint', f"{' '.join(related)} {group} 指标关联 临床评估 {population}".strip()))
    return SearchPlan(indicators, borderline, groups, tuple(dict.fromkeys(query for _, query in lanes)),
                      tuple(dict.fromkeys(keywords)), intent, tuple(lanes))


def population_exclusion(chunk, document, profile):
    """Only use section scope or an explicit audience to infer exclusivity."""
    age, sex = profile.get('年龄'), profile.get('性别')
    path = kb.normalize(' / '.join(filter(None, (chunk.chapter_path or chunk.section, chunk.audience))))
    parts = [part.strip() for part in path.split(' / ')]
    if any(_BIBLIOGRAPHY.match(part) for part in parts) or _LEARNING.search(path):
        return 'references'
    if age is not None and age >= 18 and _PEDIATRIC.search(path) and not _ADULT.search(path):
        return 'pediatric'
    if age is not None and age < 18:
        if (_ADULT.search(path) or _ADULT.search(kb.normalize(document.title))) and not _PEDIATRIC.search(path):
            return 'adult_only'
    if sex == '男' and (_MATERNAL.search(path) or any(_WOMEN.match(part) for part in parts)):
        return 'maternal_or_female'
    if sex == '女' and any(_MEN.match(part) for part in parts):
        return 'male_only'
    return None


def _special_scope(chunk, document, plan, question, profile):
    path = _normalize(chunk.chapter_path or chunk.section)
    body = _normalize(chunk.original_text or chunk.summary)
    article = _normalize(document.title)
    question = _normalize(question)
    if _LEARNING.search(body[:120]) or re.match(r'^\s*(?:figure|图)\s*[0-9一二三四五六七八九十]', body):
        return 'learning_or_figure_caption'
    if body.startswith('表格:') and _LOW_RISK.search(body.splitlines()[0]) and not _LOW_RISK.search(question):
        return 'risk_group_unspecified'
    if _SPECIAL_SETTING.search(path) and not _SPECIAL_SETTING.search(question):
        return 'special_setting'
    if _DELIVERY_SECTION.search(path) and not _DELIVERY_SECTION.search(question):
        return 'service_delivery'
    if _FIBROSIS_STAGING.search(path) and not _FIBROSIS_QUESTION.search(question):
        return 'fibrosis_scope_unspecified'
    if re.match(r'^\d+(?:[.,]\d+)?\s*(?:mmhg|mmol|mg/dl|\d{3}\s)', path.split(' / ')[-1]):
        return 'layout_artifact'
    if _MATERNAL.search(path) and not _MATERNAL.search(question):
        return 'maternal_scope_unspecified'
    if (age := profile.get('年龄')) is not None and age < 18:
        if re.search(r'(?:\badults?\b|成人).{0,50}\d|\d.{0,35}(?:\badults?\b|成人)|over \d+ years of age', body):
            return 'adult_reference_values'
    document_topics = {group for group, terms in TOPIC_TERMS.items() if _mentions(article, terms)}
    if document_topics and not document_topics.intersection(plan.groups):
        return 'different_document_topic'
    if _DOSING_SECTION.search(path) and not _MEDICATION_REQUEST.search(question):
        return 'dosing_scope_unspecified'
    if (_RESEARCH_OR_DRUG.search(path) and not _MEDICATION_REQUEST.search(question)
            and not _ASSESSMENT_SECTION.search(path.split(' / ')[-1])):
        return 'treatment_scope_unspecified'
    return None


def _fulltext_ranks(db, terms):
    if db.get_bind().dialect.name != 'mysql':
        return {}
    # MySQL boolean operators in abbreviations such as Lp(a) must not become query syntax.
    safe_terms = ' '.join(re.sub(r'[^\w\s]', ' ', token) for token in terms)
    if not safe_terms.strip():
        return {}
    score = match(kb.KnowledgeChunk.title, kb.KnowledgeChunk.summary, against=safe_terms, in_boolean_mode=True)
    try:
        with db.begin_nested():
            result = db.execute(kb.active_chunks().with_only_columns(kb.KnowledgeChunk.id, score.label('score'))
                .where(kb.KnowledgeChunk.retrievable.is_(True), score)
                .order_by(desc('score'), kb.KnowledgeChunk.id).limit(RECALL_LIMIT)).all()
        return {identifier: rank for rank, (identifier, _) in enumerate(result, 1)}
    except SQLAlchemyError as exc:
        logger.warning('Clinical MySQL full-text unavailable: %s', type(exc).__name__)
        return {}


def _vector_scores(rows, phrases):
    if not rows or not phrases:
        return {}, {}
    queries = kb._vector_queries(phrases)
    if not queries:
        return {}, {}
    import numpy as np
    vectors, identifiers = [], []
    model = os.getenv('KNOWLEDGE_EMBEDDING_MODEL', kb.DEFAULT_EMBEDDING_MODEL)
    for chunk, _ in rows:
        if chunk.embedding_model == model and chunk.embedding and len(chunk.embedding) == queries[0].size * 4:
            vectors.append(np.frombuffer(chunk.embedding, dtype=np.float32))
            identifiers.append(chunk.id)
    if not vectors:
        return {}, {}
    vectors = np.stack(vectors)
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-8)
    queries = np.stack(queries)
    queries /= np.maximum(np.linalg.norm(queries, axis=1, keepdims=True), 1e-8)
    similarities = vectors @ queries.T
    best = similarities.max(axis=1)
    hits = np.argsort(-similarities, axis=0, kind='stable')[:RECALL_LIMIT]
    ranks = {}
    for rank, indexes in enumerate(hits, 1):
        for index in indexes:
            ranks.setdefault(identifiers[index], rank)
    return {identifier: float(value) for identifier, value in zip(identifiers, best)}, ranks


def _evidence_features(chunk, plan, terms, topics):
    heading = _normalize(' '.join((chunk.chapter_path or chunk.section).split(' / ')[-2:]))
    passage = _normalize(chunk.original_text or chunk.summary)
    if passage.startswith('表格:'):
        # Footnotes provide units and applicability for a matching row. An
        # abbreviation expanded only in a footnote does not answer the question.
        passage = '\n'.join(line for line in passage.splitlines() if re.match(r'^行:', line))
    body_matches = {code for code in plan.indicators
                    if chunk.indicator_code == code or _mentions(passage, terms[code])}
    heading_matches = {code for code in plan.indicators if _mentions(heading, terms[code])}
    # A section heading can identify a subject, but the passage must mention
    # the actual measurement to count as coverage for that indicator.
    topic_body = any(_mentions(passage, topics[group]) for group in topics)
    topic_heading = any(_mentions(heading, topics[group]) for group in topics)
    clinical = bool(_CLINICAL.search(passage))
    # Serum ApoE concentration and APOE genotype are different tests. Genetic
    # papers alone cannot interpret a measured ApoE concentration.
    if 'apoe' in body_matches and not _APOE_CONCENTRATION.search(passage):
        body_matches.discard('apoe')
        heading_matches.discard('apoe')
    if 'ldl' in body_matches and _SPECIAL_LIPID_FRACTION.search(heading):
        body_matches.discard('ldl')
        heading_matches.discard('ldl')
    return body_matches, heading_matches, topic_body, topic_heading, clinical


def retrieve_report(db, question, findings, profile, *, facts=(), limit=None):
    """Recall by medical phrases and cosine, then rerank with passage-level support."""
    kb._retrieval_mode.set('lexical')
    add_risk_slot = limit is None and 'KNOWLEDGE_TOP_K' not in os.environ
    limit = max(1, min(5, limit if limit is not None else int(os.getenv('KNOWLEDGE_TOP_K', '4'))))
    plan = plan_search(question, findings, profile)
    threshold = RERANK_MIN_SCORE
    audit = {'rerank_version': RERANK_VERSION, 'threshold': threshold, 'intent': plan.intent,
             'indicators': list(plan.indicators), 'borderline_indicators': list(plan.borderline),
             'topics': list(plan.groups), 'queries': list(plan.phrases),
             'query_lanes': [{'scope': scope, 'query': query} for scope, query in plan.lanes],
             'keywords': list(plan.keywords), 'recall': [], 'selected': [], 'uncovered': list(plan.indicators),
             'excluded_by_population': {}, 'filtered_examples': [], 'retrieval_mode': 'lexical'}
    if not plan.phrases:
        return [], audit
    rows = list(db.execute(kb.active_chunks().where(kb.KnowledgeChunk.retrievable.is_(True))
                           .order_by(kb.KnowledgeChunk.id)))
    terms = {code: indicator_terms(code) for code in plan.indicators}
    topics = {group: TOPIC_TERMS.get(group, (group,)) for group in plan.groups}
    facts = set(facts)
    eligible, excluded = [], {}
    for chunk, document in rows:
        reason = population_exclusion(chunk, document, profile) or _special_scope(chunk, document, plan, question, profile)
        if reason or not set(chunk.required_facts or []).issubset(facts):
            reason = reason or 'required_facts'
            excluded[reason] = excluded.get(reason, 0) + 1
            if len(audit['filtered_examples']) < 16:
                matches, _, topic_body, topic_heading, _ = _evidence_features(chunk, plan, terms, topics)
                if matches or (topic_body and topic_heading):
                    audit['filtered_examples'].append({
                        'id': f'KB-{chunk.id:03}', 'document': document.title, 'chapter': chunk.chapter_path or chunk.section,
                        'excerpt': (chunk.original_text or chunk.summary)[:260], 'reason': reason})
        else:
            eligible.append((chunk, document))
    audit['excluded_by_population'] = excluded
    lexical_native = _fulltext_ranks(db, plan.keywords)
    for code in plan.indicators:
        for identifier, rank in _fulltext_ranks(db, terms[code]).items():
            lexical_native[identifier] = min(rank, lexical_native.get(identifier, rank))
    cosine, vector_ranks = _vector_scores(eligible, plan.phrases)
    mode = 'hybrid' if cosine else 'lexical'
    kb._retrieval_mode.set(mode)

    features = {chunk.id: _evidence_features(chunk, plan, terms, topics) for chunk, _ in eligible}
    lexical = sorted((chunk.id for chunk, _ in eligible if features[chunk.id][0] or
                      features[chunk.id][1] or (features[chunk.id][2] and features[chunk.id][3])),
                     key=lambda identifier: (-len(features[identifier][0]), -len(features[identifier][1]),
                                             -int(features[identifier][4]), lexical_native.get(identifier, 999), identifier))
    lexical_ranks = {identifier: rank for rank, identifier in enumerate(lexical, 1)}
    candidates = set(lexical) | set(lexical_native) | set(vector_ranks)
    ranked = []
    for chunk, document in eligible:
        identifier = chunk.id
        if identifier not in candidates:
            continue
        markers, heading, topic_body, topic_heading, clinical = features[identifier]
        similarity = cosine.get(identifier)
        passage = kb.normalize(chunk.original_text or chunk.summary)
        section = kb.normalize((chunk.chapter_path or chunk.section).split(' / ')[-1])
        is_references = bool(re.match(r'^(?:\[?\d+\]?\s+)?[A-Z][\w-]+\s+[A-Z]\.', (chunk.original_text or '').strip()))
        score = (0.51 if markers else 0.28 if topic_body and topic_heading else 0.0)
        score += 0.11 if markers & heading else 0.0
        score += 0.10 if topic_body else 0.0
        score += 0.08 if topic_heading else 0.0
        score += 0.13 if clinical else 0.0
        score += 0.05 if len(markers) > 1 else 0.0
        score += min(0.08, max(0.0, (similarity or 0) - 0.25) * 0.20)
        if plan.intent in ('review', 'measurement', 'management', 'comparison') and _ASSESSMENT_SECTION.search(section):
            score += 0.09
        if plan.intent == 'definition' and markers:
            score += 0.07
        if plan.intent == 'management' and re.search(r'风[险險]|干预|治疗|随访|管理|risk|target|treat|follow.up|management',
                                                     passage):
            score += 0.04
        if markers and not clinical and plan.intent != 'definition':
            score -= 0.15
        # Passage relevance is an absolute gate; reciprocal ranks only break
        # ties and cannot rescue a weakly related vector or keyword match.
        passed = bool((markers or (topic_body and topic_heading and clinical)) and score >= threshold and not is_references)
        reason = ('bibliography' if is_references else
                  'no_direct_support' if not (markers or (topic_body and topic_heading and clinical)) else
                  'below_threshold' if not passed else 'eligible')
        purposes = [kind for kind, pattern in _EVIDENCE_TYPES.items() if re.search(pattern, section + '\n' + passage)]
        fused = sum(1 / (60 + ranks[identifier]) for ranks in (lexical_ranks, lexical_native, vector_ranks)
                    if identifier in ranks)
        entry = {'id': f'KB-{identifier:03}', 'document': document.title, 'version': document.version,
                 'chapter': chunk.chapter_path or chunk.section, 'keyword_rank': lexical_ranks.get(identifier),
                 'vector_rank': vector_ranks.get(identifier), 'similarity': round(similarity, 4) if similarity is not None else None,
                 'rerank_score': round(score, 4), 'matches': sorted(markers), 'heading_matches': sorted(heading),
                 'passes': passed, 'reason': reason, 'evidence_types': purposes,
                 'excerpt': (chunk.original_text or chunk.summary)[:320]}
        ranked.append((entry, score, fused, chunk, document))
    ranked.sort(key=lambda item: (-item[1], -item[2], item[3].id))
    audit['recall'] = [row[0] for row in ranked[:40]]
    audit['retrieval_mode'] = mode
    audit['candidate_count'] = len(ranked)
    approved = [row for row in ranked if row[0]['passes']]
    ordered = [max((row for row in approved if code in row[0]['matches']),
                   key=lambda row: row[1] + (0.06 if code in row[0]['heading_matches'] else 0), default=None)
               for code in plan.indicators]
    joint = next((row for row in approved if len(row[0]['matches']) >= 2
                  and set(row[0]['evidence_types']).intersection(('risk_enhancer', 'risk_stratification', 'treatment_target'))), None)
    audit['joint_candidate'] = joint[0]['id'] if joint else None
    found, seen, covered = [], set(), set()
    for row in [*filter(None, ordered), *([joint] if joint else []), *approved]:
        entry, _, _, chunk, document = row
        key = (document.id, chunk.chapter_path or chunk.section, tuple(entry['matches']))
        if key in seen:
            continue
        seen.add(key)
        item = kb.source(chunk, document)
        entry['reason'] = 'selected'
        item.update(retrieval_mode=mode, matched_indicators=entry['matches'], evidence_types=entry['evidence_types'])
        found.append(item)
        if entry not in audit['recall']:
            audit['recall'].append(entry)
        covered.update(entry['matches'])
        if len(found) >= limit:
            break
    assessment = re.compile(r'overall risk assessment|overall risk stratification|总体风险评估|总体危险分层')
    if add_risk_slot and findings and len(plan.indicators) > 1 and plan.intent in ('review', 'management') and len(found) < 5:
        risk = next((row for row in approved if row[0]['matches'] and 'risk_stratification' in row[0]['evidence_types']
                     and assessment.search(kb.normalize(row[3].section))), None)
        if risk and not any(assessment.search(kb.normalize(item['section'])) for item in found):
            entry, _, _, chunk, document = risk
            item = kb.source(chunk, document)
            item.update(retrieval_mode=mode, matched_indicators=entry['matches'], evidence_types=entry['evidence_types'])
            entry['reason'] = 'selected'
            found.append(item)
            covered.update(entry['matches'])
            if entry not in audit['recall']:
                audit['recall'].append(entry)
            audit['risk_candidate'] = item['id']
    audit['selected'] = [item['id'] for item in found]
    for entry in audit['recall']:
        if entry['reason'] == 'eligible':
            entry['reason'] = 'eligible_not_selected'
    audit['uncovered'] = [code for code in plan.indicators if code not in covered]
    return found, audit
