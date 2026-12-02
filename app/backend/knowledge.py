"""Versioned public medical evidence and lexical/structured retrieval."""

import logging
import math
import os
import re
import struct
import unicodedata
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from sqlalchemy import (Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, JSON,
                        LargeBinary, String, Text, UniqueConstraint, and_, desc, or_, select, text)
from sqlalchemy.dialects.mysql import match
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import declarative_base
from backend import knowledge_debug

Base = declarative_base()
logger = logging.getLogger(__name__)
SEARCHABLE_REVIEW_STATES = ('approved', 'source_verified')


class LegacyKnowledgeEntry(Base):
    """Retained for old database backups and SQLite-to-MySQL migration."""

    __tablename__ = 'knowledge_entry'
    id = Column(String(64), primary_key=True)
    title = Column(String(160), nullable=False)
    summary = Column(Text, nullable=False)
    aliases = Column(String(300), nullable=False)
    publisher = Column(String(160), nullable=False)
    url = Column(String(500), nullable=False)
    section = Column(String(160), nullable=False)
    audience = Column(String(100), nullable=False)
    version = Column(String(16), nullable=False)
    checked_on = Column(Date, nullable=False)
    active = Column(Boolean, nullable=False, default=True)


class KnowledgeDocument(Base):
    __tablename__ = 'knowledge_documents'
    id = Column(Integer, primary_key=True)
    source_key = Column(String(80), nullable=False)
    title = Column(String(200), nullable=False)
    publisher = Column(String(240), nullable=False)
    version = Column(String(64), nullable=False)
    published_on = Column(Date, nullable=True)
    url = Column(String(700), nullable=False)
    rights = Column(String(700), nullable=False)
    review_state = Column(String(16), nullable=False, default='draft')
    enabled = Column(Boolean, nullable=False, default=False)
    reviewed_by = Column(String(100), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_note = Column(String(500), nullable=True)
    file_hash = Column(String(64), nullable=True, index=True)
    source_path = Column(Text, nullable=True)
    source_type = Column(String(12), nullable=True)
    imported_at = Column(DateTime, nullable=True)
    index_status = Column(String(24), nullable=False, default='legacy')
    index_version = Column(String(48), nullable=True)
    embedding_model = Column(String(160), nullable=True)
    embedding_dimensions = Column(Integer, nullable=True)
    page_count = Column(Integer, nullable=False, default=0)
    chapter_count = Column(Integer, nullable=False, default=0)
    chunk_count = Column(Integer, nullable=False, default=0)
    issue_count = Column(Integer, nullable=False, default=0)
    __table_args__ = (UniqueConstraint('source_key', 'version'),)


class KnowledgeChapter(Base):
    __tablename__ = 'knowledge_chapters'
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey('knowledge_documents.id'), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey('knowledge_chapters.id'), nullable=True)
    title = Column(String(240), nullable=False)
    chapter_path = Column(Text, nullable=False)
    path_hash = Column(String(64), nullable=False)
    level = Column(Integer, nullable=False, default=1)
    anchor = Column(String(240), nullable=True)
    order_index = Column(Integer, nullable=False, default=0)
    __table_args__ = (UniqueConstraint('document_id', 'path_hash'),)


class KnowledgeDocumentPage(Base):
    __tablename__ = 'knowledge_document_pages'
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey('knowledge_documents.id'), nullable=False, index=True)
    physical_page = Column(Integer, nullable=False)
    printed_page = Column(String(40), nullable=True)
    character_count = Column(Integer, nullable=False, default=0)
    status = Column(String(24), nullable=False)
    reason = Column(String(500), nullable=True)
    __table_args__ = (UniqueConstraint('document_id', 'physical_page'),)


class KnowledgeChunk(Base):
    __tablename__ = 'knowledge_chunks'
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey('knowledge_documents.id'), nullable=False)
    entry_key = Column(String(80), nullable=False)
    title = Column(String(180), nullable=False)
    summary = Column(Text, nullable=False)
    category = Column(String(40), nullable=False, index=True)
    indicator_code = Column(String(40), nullable=True, index=True)
    topic = Column(String(40), nullable=False)
    keywords = Column(JSON, nullable=False)
    audience = Column(String(160), nullable=False)
    required_facts = Column(JSON, nullable=False)
    applicability = Column(String(500), nullable=False)
    section = Column(String(200), nullable=False)
    page = Column(String(40), nullable=True)
    digest = Column(String(64), nullable=False)
    review_state = Column(String(16), nullable=False, default='draft')
    enabled = Column(Boolean, nullable=False, default=False)
    chapter_id = Column(Integer, ForeignKey('knowledge_chapters.id'), nullable=True, index=True)
    chapter_path = Column(Text, nullable=True)
    original_text = Column(Text, nullable=True)
    location = Column(JSON, nullable=True)
    physical_page = Column(Integer, nullable=True)
    printed_page = Column(String(40), nullable=True)
    anchor = Column(String(240), nullable=True)
    embedding = Column(LargeBinary, nullable=True)
    embedding_model = Column(String(160), nullable=True)
    retrievable = Column(Boolean, nullable=False, default=True)
    __table_args__ = (UniqueConstraint('document_id', 'entry_key'), UniqueConstraint('document_id', 'digest'))


Index('ix_knowledge_chunks_ngram', KnowledgeChunk.title, KnowledgeChunk.summary,
      mysql_prefix='FULLTEXT', mysql_with_parser='ngram').ddl_if(dialect='mysql')


class KnowledgeAlias(Base):
    __tablename__ = 'knowledge_aliases'
    chunk_id = Column(Integer, ForeignKey('knowledge_chunks.id'), primary_key=True)
    term = Column(String(100), primary_key=True, index=True)
    standard_name = Column(String(120), nullable=False)


class KnowledgeRetrievalLog(Base):
    __tablename__ = 'knowledge_retrieval_logs'
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, nullable=False)
    structured_count = Column(Integer, nullable=False)
    fulltext_count = Column(Integer, nullable=False)
    selected_count = Column(Integer, nullable=False)


CATEGORIES = {
    'lipids': ('血脂', '胆固醇', '甘油三酯'),
    'blood_pressure': ('血压', '高血压'),
    'glucose': ('血糖',),
    'liver': ('肝功能',),
    'kidney': ('肾功能',),
    'blood_count': ('血常规',),
    'urinalysis': ('尿常规',),
    'diet': ('饮食',),
    'exercise': ('运动',),
    'medication': ('用药科普',),
}
TOPICS = {
    'definition': r'是什么|什么是|什么意思|指什么|释义|代表什么|什么叫',
    'measurement': r'(?:怎么|如何|怎样|正确).{0,5}(?:测|量)|测量方法|测量步骤|血压计|在家.{0,5}(?:测|量)',
    'causes': r'原因|为什么|为何|怎么回事|引起|偏[高低]|升高|异常',
    'management': r'管理|改善|怎么办|吃什么|怎么降|目标|达标|控制|风险',
}


def normalize(value):
    return unicodedata.normalize('NFKC', value).lower().translate(str.maketrans('‑–—−', '----'))


def contains(term, value):
    pattern = re.escape(normalize(term))
    if term.isascii():
        pattern = r'(?<![a-z0-9])' + pattern + r'(?![a-z0-9])'
    if term in ('hdl', 'hdl-c', '高密度脂蛋白', '高密度脂蛋白胆固醇'):
        pattern = r'(?<!非)(?<!non-)(?<!non)' + pattern
    return bool(re.search(pattern, value))


def educational_question(question):
    return bool(re.search('|'.join(TOPICS.values()) + r'|科普|正常范围|参考范围|标准值|单位是什么|多少算', question))


def medical_question(question):
    question = normalize(question)
    category_terms = tuple(term for terms in CATEGORIES.values() for term in terms)
    broader_terms = ('药物', '用药', '药品', '症状', '治疗', '疾病', '发热', '发烧', '感冒', '抗生素',
                     '头痛', '睡眠', '怀孕', '孕妇', '感染', '疫苗')
    return any(term in question for term in category_terms + broader_terms)


def retrieval_mode_label(mode=None):
    mode = mode or retrieval_mode()
    if mode == 'hybrid':
        return '本地中文全文 + 向量检索'
    return '本地中文全文检索（当前未使用向量）'


def local_source_path(document):
    if not document.source_path:
        return None
    root = Path(os.getenv('KNOWLEDGE_SOURCE_DIR', Path(__file__).resolve().parents[1] / '.runtime' / 'knowledge_sources')).resolve()
    path = Path(document.source_path).resolve()
    if root not in path.parents or not path.is_file() or document.source_type != 'pdf':
        return None
    return path


def active_chunks():
    return (select(KnowledgeChunk, KnowledgeDocument)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(KnowledgeChunk.review_state.in_(SEARCHABLE_REVIEW_STATES), KnowledgeChunk.enabled.is_(True),
                   KnowledgeDocument.review_state.in_(SEARCHABLE_REVIEW_STATES), KnowledgeDocument.enabled.is_(True)))


def active_chunk_ids(db, ids):
    if not ids:
        return set()
    return set(db.scalars(active_chunks().with_only_columns(KnowledgeChunk.id)
                          .where(KnowledgeChunk.id.in_(ids))))


def source(chunk, document):
    original = chunk.original_text or chunk.summary
    physical_page = chunk.physical_page
    printed_page = chunk.printed_page or chunk.page
    source_path = Path(document.source_path) if document.source_path else None
    local_pdf_url = None
    if document.source_type == 'pdf' and physical_page and source_path and source_path.is_file():
        local_pdf_url = f'/api/v1/knowledge/documents/{document.id}/source?page={physical_page}#page={physical_page}'
    location = chunk.location if isinstance(chunk.location, dict) else {}
    source_url = location.get('source_url') or document.url
    if chunk.anchor and source_url:
        parts = urlsplit(source_url)
        source_url = urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, quote(chunk.anchor, safe='-._~')))
    return {
        'id': f'KB-{chunk.id:03}', 'chunk_id': chunk.id, 'title': chunk.title,
        'summary': chunk.summary, 'excerpt': original[:2400],
        'excerpt_kind': 'original' if chunk.original_text else 'summary',
        'document': document.title, 'publisher': document.publisher,
        'version': document.version, 'published_on': document.published_on.isoformat() if document.published_on else None,
        'published_year': (document.published_on.year if document.published_on else
                           int(year[0]) if (year := re.search(r'\b(?:19|20)\d{2}\b', document.version)) else None),
        'source_review': document.review_state,
        'url': document.url, 'rights': document.rights, 'section': chunk.section, 'chapter_path': chunk.chapter_path or chunk.section,
        'source_url': source_url,
        'page': printed_page or (str(physical_page) if physical_page else None),
        'physical_page': physical_page, 'printed_page': printed_page, 'anchor': chunk.anchor,
        'local_pdf_url': local_pdf_url,
        'audience': chunk.audience, 'applicability': chunk.applicability,
        'indicator_code': chunk.indicator_code,
    }


def fulltext_phrase(question):
    phrase = re.sub(r'请问|科普|是什么意思|是什么|什么是|什么意思|指什么|的?测量方法|的?测量步骤|吗', '', question)
    return next((part for part in re.findall(r'[\u4e00-\u9fff]+', phrase) if 4 <= len(part) <= 16), '')


def indicator_aliases(db, question):
    query = (active_chunks().join(KnowledgeAlias, KnowledgeAlias.chunk_id == KnowledgeChunk.id)
             .with_only_columns(KnowledgeAlias.term, KnowledgeChunk.indicator_code))
    normalized = normalize(question)
    return {code for term, code in db.execute(query.distinct()) if code and contains(term, normalized)}


INDEX_VERSION = 'fulltext-rag-v5'
DEFAULT_EMBEDDING_MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
_BILINGUAL_TERMS = (
    ('骨骼肌', 'skeletal muscle'), ('健康年轻人', 'healthy young individual'),
    ('静息状态', 'at rest', 'resting state'), ('静息', 'resting', 'at rest'),
    ('血流量', 'blood flow'), ('心动周期', 'cardiac cycle'),
    ('舒张期', 'diastole', 'ventricular diastole'), ('心房', 'atrium', 'atria'),
    ('心室', 'ventricle', 'ventricles'),
    ('收缩压', 'systolic pressure'), ('舒张压', 'diastolic pressure'),
    ('动脉血压', 'arterial blood pressure'), ('高血压', 'hypertension'),
    ('降压药', '降压治疗', '药物降压治疗', 'antihypertensive medication', 'antihypertensive treatment'),
    ('药物治疗', 'pharmacological treatment', 'drug therapy'),
    ('儿童', 'children', 'pediatric'), ('成人', 'adults', 'adult'),
    ('感冒', 'common cold'), ('发热', 'fever'), ('抗生素', 'antibiotic', 'antibiotics'),
    ('适用人群', 'population', 'population group'), ('脚注', 'footnote'),
    ('表格', 'table'), ('单位', 'unit', 'units'), ('血压', 'blood pressure'),
)
_embedding_model = None
_embedding_error = None
_retrieval_mode = ContextVar('knowledge_retrieval_mode', default='lexical')


def retrieval_mode():
    return _retrieval_mode.get()


def ensure_schema(engine):
    """Create the RAG tables and add nullable/defaulted columns to existing installations."""
    Base.metadata.create_all(engine)
    additions = {
        'knowledge_documents': {
            'file_hash': 'VARCHAR(64) NULL', 'source_path': 'TEXT NULL', 'source_type': 'VARCHAR(12) NULL',
            'imported_at': 'DATETIME NULL', "index_status": "VARCHAR(24) NOT NULL DEFAULT 'legacy'",
            'index_version': 'VARCHAR(48) NULL', 'embedding_model': 'VARCHAR(160) NULL',
            'embedding_dimensions': 'INTEGER NULL', 'page_count': 'INTEGER NOT NULL DEFAULT 0',
            'chapter_count': 'INTEGER NOT NULL DEFAULT 0', 'chunk_count': 'INTEGER NOT NULL DEFAULT 0',
            'issue_count': 'INTEGER NOT NULL DEFAULT 0',
        },
        'knowledge_chunks': {
            'chapter_id': 'INTEGER NULL', 'chapter_path': 'TEXT NULL', 'original_text': 'TEXT NULL',
            'location': 'JSON NULL', 'physical_page': 'INTEGER NULL', 'printed_page': 'VARCHAR(40) NULL',
            'anchor': 'VARCHAR(240) NULL', 'embedding': 'BLOB NULL', 'embedding_model': 'VARCHAR(160) NULL',
            'retrievable': 'BOOLEAN NOT NULL DEFAULT 1',
        },
    }
    inspector = __import__('sqlalchemy').inspect(engine)
    with engine.begin() as connection:
        for table, columns in additions.items():
            existing = {item['name'] for item in inspector.get_columns(table)}
            for column, declaration in columns.items():
                if column not in existing:
                    connection.execute(text(f'ALTER TABLE {table} ADD COLUMN {column} {declaration}'))


def _text_terms(value):
    value = normalize(value)
    terms = set(re.findall(r'[a-z0-9]+(?:[-/][a-z0-9]+)*', value))
    for run in re.findall(r'[\u3400-\u9fff]+', value):
        if len(run) == 1:
            terms.add(run)
        else:
            terms.update(run[index:index + 2] for index in range(len(run) - 1))
            if len(run) >= 3:
                terms.update(run[index:index + 3] for index in range(len(run) - 2))
    return terms


def _cross_language_terms(query):
    """Add a small corpus-independent Chinese/English bridge for mixed-language sources."""
    normalized = normalize(query)
    expanded = set()
    for group in _BILINGUAL_TERMS:
        if any(normalize(term) in normalized for term in group):
            expanded.update(term for term in group if normalize(term) not in normalized)
    return expanded


def _load_embedding_model():
    global _embedding_model, _embedding_error
    if _embedding_model is not None:
        return _embedding_model
    if _embedding_error:
        return None
    try:
        from fastembed import TextEmbedding
        root = Path(__file__).resolve().parents[1]
        cache_dir = Path(os.getenv('KNOWLEDGE_MODEL_CACHE', root / '.runtime' / 'embedding_models'))
        cache_dir.mkdir(parents=True, exist_ok=True)
        _embedding_model = TextEmbedding(
            model_name=os.getenv('KNOWLEDGE_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL),
            cache_dir=str(cache_dir),
        )
        return _embedding_model
    except Exception as exc:
        _embedding_error = type(exc).__name__
        logger.warning('Local vector retrieval unavailable: %s', _embedding_error)
        return None


def embedding_status():
    model_name = os.getenv('KNOWLEDGE_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL)
    return {'model': model_name, 'available': _embedding_model is not None and _embedding_error is None,
            'error': _embedding_error, 'index_version': INDEX_VERSION}


def build_embeddings(db, document_id=None, *, force=False):
    """Create/update local float32 vectors for source chunks. Failure leaves lexical search usable."""
    model = _load_embedding_model()
    if model is None:
        return {'model': os.getenv('KNOWLEDGE_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL),
                'indexed': 0, 'mode': 'lexical', 'error': _embedding_error}
    query = select(KnowledgeChunk).where(KnowledgeChunk.original_text.is_not(None),
                                         KnowledgeChunk.original_text != '')
    if document_id is not None:
        query = query.where(KnowledgeChunk.document_id == document_id)
    all_rows = list(db.scalars(query.order_by(KnowledgeChunk.id)))
    rows = []
    for row in all_rows:
        if not row.retrievable or len((row.original_text or '').strip()) < 32:
            row.embedding = None
            row.embedding_model = None
        else:
            rows.append(row)
    model_name = os.getenv('KNOWLEDGE_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL)
    rows = [row for row in rows if force or row.embedding is None or row.embedding_model != model_name]
    if not rows:
        return {'model': model_name, 'indexed': 0, 'mode': 'hybrid', 'error': None}
    try:
        import numpy as np
        texts = [f'{row.title}. {row.chapter_path or row.section}. {row.original_text}' for row in rows]
        vectors = list(model.embed(texts))
        for row, vector in zip(rows, vectors):
            row.embedding = np.asarray(vector, dtype=np.float32).tobytes()
            row.embedding_model = model_name
        db.flush()
        return {'model': model_name, 'indexed': len(rows), 'dimensions': len(vectors[0]), 'mode': 'hybrid', 'error': None}
    except Exception as exc:
        logger.warning('Local vector indexing failed: %s', type(exc).__name__)
        return {'model': model_name, 'indexed': 0, 'mode': 'lexical', 'error': type(exc).__name__}


def _vector_queries(queries):
    model = _load_embedding_model()
    if model is None:
        return []
    try:
        import numpy as np
        return [np.asarray(vector, dtype=np.float32) for vector in model.query_embed(list(queries))]
    except Exception as exc:
        logger.warning('Local vector query failed: %s', type(exc).__name__)
        return []


def _vector_query(query):
    vectors = _vector_queries((query,))
    return vectors[0] if vectors else None


def retrieve(db, question, *, report_codes=(), facts=(), limit=None, trace_id=None):
    """Hybrid n-gram/full-text and local cosine retrieval over approved source text."""
    _retrieval_mode.set('lexical')
    limit = max(1, min(5, limit if limit is not None else int(os.getenv('KNOWLEDGE_TOP_K', '4'))))
    normalized_question = normalize(question)
    facts = set(facts)
    query = active_chunks().where(KnowledgeChunk.retrievable.is_(True))
    rows = list(db.execute(query.order_by(KnowledgeDocument.id.desc(), KnowledgeChunk.id)))
    if not rows:
        knowledge_debug.record(trace_id, 'retrieval', queries=[question], recall=[], selected=[], retrieval_mode='lexical')
        return []
    aliases = {}
    alias_terms = set()
    codes = set()
    alias_rows = db.execute(active_chunks().join(KnowledgeAlias, KnowledgeAlias.chunk_id == KnowledgeChunk.id)
        .with_only_columns(KnowledgeAlias.term, KnowledgeAlias.chunk_id, KnowledgeChunk.indicator_code))
    for term, chunk_id, code in alias_rows:
        if contains(term, normalized_question):
            aliases[chunk_id] = max(len(term), aliases.get(chunk_id, 0))
            alias_terms.add(normalize(term))
            if code:
                codes.add(code)
    explicit_categories = {category for category, terms in CATEGORIES.items()
                           if any(term in normalized_question for term in terms)}
    codes = codes or (set(report_codes) if not explicit_categories else set())
    focused_question = re.sub(r'请问|是什么|什么是|什么意思|指什么|什么叫|可能|指标|问题', ' ', normalized_question)
    qterms = _text_terms(focused_question)
    qterms.update(alias_terms)
    bilingual_terms = _cross_language_terms(normalized_question)
    qterms.update(_text_terms(' '.join(bilingual_terms)))
    requested_concepts = [group for group in _BILINGUAL_TERMS
                          if any(normalize(term) in normalized_question for term in group)]
    time_intent = bool(re.search(r'多久|多长时间|什么时候|何时|最迟|几(?:天|周|个月)|how long|when|within',
                                 normalized_question))
    start_intent = bool(re.search(r'开始|启动|吃上|服用|start|initiat', normalized_question))
    diagnosis_intent = bool(re.search(r'确诊|診斷|诊断|初诊|diagnos', normalized_question))
    definition_only = (re.search(TOPICS['definition'], normalized_question)
                       and not any(re.search(TOPICS[topic], normalized_question) for topic in ('measurement', 'causes', 'management')))
    time_sensitive_start = time_intent and start_intent
    documents = []
    doc_freq = {}
    for chunk, document in rows:
        required = set(chunk.required_facts or [])
        if not required.issubset(facts):
            continue
        if chunk.category != 'full_text':
            if codes and chunk.indicator_code and chunk.indicator_code not in codes:
                continue
            if definition_only and (codes or aliases) and chunk.topic != 'definition':
                continue
        text_value = normalize(' '.join((document.title or '', chunk.title or '', chunk.section or '', chunk.chapter_path or '',
                                         chunk.summary or '', chunk.original_text or '',
                                         ' '.join(chunk.keywords or []))))
        content_value = normalize(' '.join((document.title or '', chunk.chapter_path or '',
                                            chunk.original_text or chunk.summary or '')))
        if requested_concepts:
            missing_concept = False
            for group in requested_concepts:
                if any(normalize(term) in content_value for term in group):
                    continue
                if any(normalize(term) == 'unit' or normalize(term) == 'units' for term in group) and re.search(
                        r'\b(?:mmhg|mmol/l|mg/dl|ml/min|l/min|bpm|kg|g|ml|%)\b', content_value):
                    continue
                missing_concept = True
                break
            if missing_concept:
                continue
        if time_sensitive_start and chunk.category == 'full_text':
            body = normalize(chunk.original_text or chunk.summary or '')
            has_duration = bool(re.search(
                r'\d+(?:\.\d+)?\s*(?:小时|天|周|星期|个月|月|年|hours?|days?|weeks?|months?|years?)|'
                r'每月|monthly|within\s+\d+|in\s+\d+', body))
            has_start = bool(re.search(r'启动|开始|start|initiat', body))
            diagnosis_window = any(
                re.search(
                    r'(?:确诊|诊断|初诊)\s*(?:之后|后|起)\s*(?:的)?\s*[0-9一二三四五六七八九十]+'
                    r'\s*(?:个)?(?:天|周|星期|月|年)\s*(?:以内|之内|内|后)',
                    sentence,
                ) or re.search(
                    r'(?:within|no later than|up to)\s+(?:\d+|one|two|three|four|five|six|seven|eight)\s+'
                    r'(?:days?|weeks?|months?|years?)\s+(?:after|from|of)\s+(?:the\s+)?diagnos\w*',
                    sentence,
                )
                for sentence in re.split(r'[。！？；]|[.!?;]\s+', body)
                if re.search(r'启动|开始|start|initiat', sentence)
            )
            if not has_duration or not has_start or (diagnosis_intent and not diagnosis_window):
                continue
        terms = _text_terms(text_value)
        for term in qterms & terms:
            doc_freq[term] = doc_freq.get(term, 0) + 1
        documents.append((chunk, document, text_value, terms))
    lexical = []
    n_documents = max(1, len(documents))
    min_document_frequency = max(8, int(max(1, len(rows)) * 0.20))
    for chunk, document, text_value, terms in documents:
        matched = qterms & terms
        strong_matches = {term for term in matched if doc_freq.get(term, 0) <= min_document_frequency}
        phrase = re.sub(r'\s+', '', normalized_question)
        compact_text = re.sub(r'\s+', '', text_value)
        exact_phrase = len(phrase) >= 4 and phrase in compact_text
        min_matches = 2 if re.search(r'[\u3400-\u9fff]', normalized_question) and len(normalized_question) >= 8 else 1
        if (len(strong_matches) < min_matches and not exact_phrase
                and chunk.id not in aliases):
            continue
        score = sum(math.log(1 + n_documents / (1 + doc_freq.get(term, 0))) for term in strong_matches)
        if exact_phrase:
            score += 3.0
        if time_sensitive_start and chunk.category == 'full_text' and re.search(
                r'(?:确诊|诊断|diagnos\w*).{0,24}\d+(?:\.\d+)?\s*(?:周|星期|week).{0,8}(?:内|within).{0,10}(?:启动|开始|start|initiat)',
                normalize(chunk.original_text or chunk.summary or '')):
            score += 5.0
        score += min(2.0, aliases.get(chunk.id, 0) / 20)
        if chunk.indicator_code and chunk.indicator_code in codes:
            score += 1.5
        if chunk.category != 'full_text' and explicit_categories and chunk.category in explicit_categories:
            score += 0.7
        lexical.append((score, chunk, document))
    lexical.sort(key=lambda row: (-row[0], -row[2].id, row[1].id))
    lexical_ranks = {row[1].id: rank for rank, row in enumerate(lexical, 1)}

    fulltext_ranks = {}
    if db.get_bind().dialect.name == 'mysql' and documents:
        try:
            eligible_ids = [chunk.id for chunk, _, _, _ in documents]
            score = match(KnowledgeChunk.title, KnowledgeChunk.summary,
                          against=question, in_boolean_mode=True)
            fulltext_rows = db.execute(select(KnowledgeChunk.id, score.label('score'))
                .where(KnowledgeChunk.id.in_(eligible_ids), score)
                .order_by(desc('score'), KnowledgeChunk.id).limit(min(1000, len(eligible_ids)))).all()
            fulltext_ranks = {chunk_id: rank for rank, (chunk_id, _) in enumerate(fulltext_rows, 1)}
        except SQLAlchemyError as exc:
            logger.warning('MySQL ngram full-text retrieval failed: %s', type(exc).__name__)

    vector_queries = [_vector_query(normalized_question)]
    if bilingual_terms:
        vector_queries.append(_vector_query(' '.join(sorted(bilingual_terms))))
    vector_queries = [value for value in vector_queries if value is not None]
    vector_ranks = {}
    vector_scores = {}
    if vector_queries:
        try:
            import numpy as np
            candidates = []
            for chunk, document, _, _ in documents:
                if (chunk.embedding and len((chunk.original_text or '').strip()) >= 32
                        and chunk.embedding_model == os.getenv('KNOWLEDGE_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL)):
                    stored = np.frombuffer(chunk.embedding, dtype=np.float32)
                    similarities = []
                    for vector in vector_queries:
                        if len(stored) == len(vector):
                            denom = float(np.linalg.norm(stored) * np.linalg.norm(vector))
                            similarities.append(float(np.dot(stored, vector) / denom) if denom else -1.0)
                    if similarities:
                        candidates.append((max(similarities), chunk, document))
            candidates.sort(key=lambda row: (-row[0], -row[2].id, row[1].id))
            vector_ranks = {row[1].id: rank for rank, row in enumerate(candidates, 1)}
            vector_scores = {row[1].id: row[0] for row in candidates}
        except Exception as exc:
            logger.warning('Local vector scoring failed: %s', type(exc).__name__)
            vector_ranks = {}
    mode = 'hybrid' if vector_ranks else 'lexical'
    _retrieval_mode.set(mode)

    candidates_by_id = {chunk.id: (chunk, document) for chunk, document, _, _ in documents}
    ranked = []
    for chunk_id, (chunk, document) in candidates_by_id.items():
        lex_rank = lexical_ranks.get(chunk_id)
        vec_rank = vector_ranks.get(chunk_id)
        semantic_hit = (vec_rank is not None
                        and vector_scores.get(chunk_id, -1.0) >= float(os.getenv('KNOWLEDGE_VECTOR_MIN_SCORE', '0.66'))
                        and lex_rank is not None)
        fulltext_rank = fulltext_ranks.get(chunk_id)
        if not lex_rank and not semantic_hit:
            continue
        # Reciprocal-rank fusion preserves precise n-gram matches while allowing paraphrase recall.
        fused = ((1 / (60 + lex_rank) if lex_rank else 0)
                 + (1 / (60 + fulltext_rank) if fulltext_rank else 0)
                 + (1 / (60 + vec_rank) if semantic_hit else 0))
        fused += min(0.0008, aliases.get(chunk_id, 0) / 50000)
        ranked.append((fused, chunk, document))
    ranked.sort(key=lambda row: (-row[0], -row[2].id, row[1].id))
    found, seen = [], set()
    for _, chunk, document in ranked:
        path = chunk.chapter_path or chunk.section
        key = (document.id, normalize(path), chunk.digest)
        if key in seen:
            continue
        item = source(chunk, document)
        item['retrieval_mode'] = mode
        found.append(item)
        seen.add(key)
        if len(found) == limit:
            break
    if os.getenv('KNOWLEDGE_LOG') == '1':
        db.add(KnowledgeRetrievalLog(created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            structured_count=len(aliases), fulltext_count=max(len(lexical), len(fulltext_ranks)), selected_count=len(found)))
    if trace_id:
        knowledge_debug.record(trace_id, 'retrieval', queries=[question, *sorted(bilingual_terms)],
            keywords=sorted(qterms), retrieval_mode=mode, candidate_count=len(ranked), selected=[item['id'] for item in found],
            recall=[{'id': f'KB-{chunk.id:03}', 'document': document.title,
                     'chapter': chunk.chapter_path or chunk.section, 'similarity': vector_scores.get(chunk.id),
                     'fused_score': score} for score, chunk, document in ranked[:40]])
    return found
