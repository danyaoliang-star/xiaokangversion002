"""Extract source text, import drafts and publish human-reviewed knowledge."""

import argparse
import hashlib
import json
import os
import re
import shutil
import unicodedata
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.knowledge import (CATEGORIES, INDEX_VERSION, SEARCHABLE_REVIEW_STATES, TOPICS, KnowledgeAlias, KnowledgeChapter, KnowledgeChunk,
                               KnowledgeDocument, KnowledgeDocumentPage, build_embeddings, ensure_schema,
                               normalize)


class DraftChunk(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    entry_key: str = Field(pattern=r'^[a-z0-9-]{1,80}$')
    title: str = Field(min_length=2, max_length=180)
    summary: str = Field(min_length=10, max_length=1400)
    category: str
    indicator_code: str | None = Field(default=None, pattern=r'^[a-z0-9_-]{1,40}$')
    standard_name: str = Field(min_length=2, max_length=120)
    topic: str
    aliases: list[str] = Field(max_length=30)
    keywords: list[str] = Field(max_length=30)
    audience: str = Field(min_length=2, max_length=160)
    required_facts: list[str] = Field(default_factory=list, max_length=10)
    applicability: str = Field(min_length=2, max_length=500)
    section: str = Field(min_length=2, max_length=200)
    page: str | None = Field(default=None, max_length=40)

    @field_validator('aliases', 'keywords', 'required_facts')
    @classmethod
    def valid_terms(cls, terms):
        terms = [normalize(term.strip()) for term in terms]
        if any(not term or len(term) > 100 for term in terms):
            raise ValueError('terms must contain 1–100 characters')
        return sorted(set(terms))

    @field_validator('category', 'topic')
    @classmethod
    def valid_classification(cls, value, info):
        if value not in (CATEGORIES if info.field_name == 'category' else TOPICS):
            raise ValueError('unknown category or topic')
        return value


class DraftDocument(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source_key: str = Field(pattern=r'^[a-z0-9-]{1,80}$')
    title: str = Field(min_length=2, max_length=200)
    publisher: str = Field(min_length=2, max_length=240)
    version: str = Field(min_length=1, max_length=64)
    published_on: date | None = None
    url: str = Field(max_length=700)
    rights: str = Field(min_length=10, max_length=700)
    chunks: list[DraftChunk] = Field(min_length=1, max_length=500)

    @field_validator('url')
    @classmethod
    def source_url(cls, value):
        parts = urlsplit(value)
        if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or re.search(r'\s', value):
            raise ValueError('use a public HTTPS source URL')
        return value


class FullDocumentMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source_key: str = Field(pattern=r'^[a-z0-9-]{1,80}$')
    title: str = Field(min_length=2, max_length=200)
    publisher: str = Field(min_length=2, max_length=240)
    version: str = Field(min_length=1, max_length=64)
    published_on: date | None = None
    url: str = Field(max_length=700)
    rights: str = Field(min_length=10, max_length=700)

    @field_validator('url')
    @classmethod
    def source_url(cls, value):
        parts = urlsplit(value)
        if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or re.search(r'\s', value):
            raise ValueError('use a public HTTPS source URL')
        return value


def document_for(db, key, version):
    return db.scalar(select(KnowledgeDocument)
                     .where(KnowledgeDocument.source_key == key, KnowledgeDocument.version == version)
                     .with_for_update())


def load_drafts(db, bundle):
    counts = dict(documents=0, documents_updated=0, inserted=0, updated=0, skipped=0)
    for item in bundle:
        draft = DraftDocument.model_validate(item)
        metadata = draft.model_dump(exclude={'chunks'})
        document = document_for(db, draft.source_key, draft.version)
        if document is None:
            document = KnowledgeDocument(**metadata)
            db.add(document)
            db.flush()
            counts['documents'] += 1
        elif any(getattr(document, key) != value for key, value in metadata.items()):
            if document.review_state != 'draft':
                raise ValueError('approved metadata requires a new version')
            for key, value in metadata.items():
                setattr(document, key, value)
            counts['documents_updated'] += 1
        entry_keys = set()
        for item in draft.chunks:
            chunk = db.scalar(select(KnowledgeChunk).where(
                KnowledgeChunk.document_id == document.id, KnowledgeChunk.entry_key == item.entry_key))
            fields = item.model_dump(exclude={'aliases', 'standard_name'})
            digest = hashlib.sha256(normalize(re.sub(r'\s+', '', item.summary)).encode()).hexdigest()
            if item.entry_key in entry_keys or db.scalar(select(KnowledgeChunk.id).where(
                KnowledgeChunk.document_id == document.id, KnowledgeChunk.digest == digest,
                KnowledgeChunk.entry_key != item.entry_key)):
                raise ValueError(f'duplicate content or entry key in {draft.source_key}: {item.entry_key}')
            entry_keys.add(item.entry_key)
            alias_rows = list(db.scalars(select(KnowledgeAlias).where(KnowledgeAlias.chunk_id == chunk.id))) if chunk else []
            aliases = {term: item.standard_name for term in item.aliases}
            if chunk and all(getattr(chunk, key) == val for key, val in fields.items()) and (
                {row.term: row.standard_name for row in alias_rows} == aliases
            ):
                counts['skipped'] += 1
                continue
            if document.review_state != 'draft':
                raise ValueError('approved content requires a new version')
            if chunk is None:
                chunk = KnowledgeChunk(document_id=document.id, **fields, digest=digest)
                db.add(chunk)
                counts['inserted'] += 1
            else:
                for key, value in fields.items():
                    setattr(chunk, key, value)
                chunk.digest = digest
                for alias in alias_rows:
                    db.delete(alias)
                counts['updated'] += 1
            db.flush()
            db.add_all(KnowledgeAlias(chunk_id=chunk.id, term=term, standard_name=name) for term, name in aliases.items())
            db.flush()
    return counts


def publish(db, key, version, reviewer, note):
    reviewer, note = reviewer.strip(), note.strip()
    if not reviewer or len(reviewer) > 100 or not note or len(note) > 500:
        raise ValueError('record the human reviewer and the source/rights verification in the review note')
    versions = list(db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.source_key == key)
                               .order_by(KnowledgeDocument.id).with_for_update()))
    document = next((row for row in versions if row.version == version), None)
    if not document:
        raise ValueError('document/version not found')
    order = lambda row: (row.published_on or date.min, row.id)
    if any(row.review_state == 'approved' and order(row) > order(document) for row in versions):
        raise ValueError('a newer approved version exists')
    chunks = list(db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id).with_for_update()))
    if not any(chunk.review_state == 'draft' or chunk.enabled for chunk in chunks):
        raise ValueError('the document has no publishable entries')
    for previous in versions:
        previous.enabled = previous.id == document.id
    document.review_state = 'approved'
    document.reviewed_by = reviewer
    document.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    document.review_note = note
    for chunk in chunks:
        if chunk.review_state in ('draft', 'source_verified'):
            chunk.review_state = 'approved'
            chunk.enabled = True


def enable_verified_original(db, key, version, *, source_url, rights_url, verifier):
    """Activate a licensed original with an explicit source check and separate review status."""
    document = document_for(db, key, version)
    if (not document or document.url != source_url or not document.file_hash or not document.source_type
            or not document.chunk_count or not document.rights or not rights_url.startswith('https://')):
        raise ValueError('indexed original, official source and verified licence are required')
    if document.review_state == 'approved':
        return
    if document.review_state not in ('draft', 'source_verified'):
        raise ValueError('the source version has been withdrawn')
    document.review_state = 'source_verified'
    document.enabled = True
    document.reviewed_by = verifier
    document.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    document.review_note = f'原文与许可已核验。许可依据 {rights_url}'[:500]
    for chunk in db.scalars(select(KnowledgeChunk).where(
        KnowledgeChunk.document_id == document.id, KnowledgeChunk.review_state == 'draft',
        KnowledgeChunk.category == 'full_text', KnowledgeChunk.original_text.is_not(None),
        KnowledgeChunk.retrievable.is_(True)
    )):
        chunk.review_state = 'source_verified'
        chunk.enabled = True


class SourceHTML(HTMLParser):
    """Extract semantic headings, prose and tables while retaining anchors and header mapping."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.heading_stack = []
        self.ignored = 0
        self.capture = None
        self.table_depth = 0
        self.table = None
        self.row = None
        self.cell = None
        self.last_table = None
        self.page_url = None
        self.page_url_stack = []

    def path(self):
        return ' / '.join(item['title'] for item in self.heading_stack)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'section':
            self.page_url_stack.append(self.page_url)
            if attrs.get('data-source-url'):
                self.page_url = attrs['data-source-url']
        if tag in ('script', 'style', 'noscript', 'svg', 'nav'):
            self.ignored += 1
            return
        if self.ignored:
            return
        if self.table_depth:
            if tag == 'table':
                self.table_depth += 1
            elif tag == 'caption' and self.table is not None:
                self.capture = {'tag': 'caption', 'data': []}
            elif tag == 'tr':
                self.row = []
            elif tag in ('td', 'th') and self.row is not None:
                self.cell = {'tag': tag, 'data': [], 'scope': attrs.get('scope'),
                             'colspan': int(attrs.get('colspan') or 1), 'rowspan': int(attrs.get('rowspan') or 1)}
            return
        if tag == 'table':
            self.table_depth = 1
            self.table = {'caption': '', 'rows': [], 'anchor': self.heading_stack[-1]['anchor'] if self.heading_stack else None,
                          'source_url': self.page_url}
            self.last_table = None
        elif tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            self.capture = {'tag': tag, 'level': int(tag[1]), 'anchor': attrs.get('id'), 'data': []}
        elif tag in ('p', 'li', 'dd', 'dt', 'blockquote', 'figcaption'):
            self.capture = {'tag': tag, 'anchor': attrs.get('id'), 'data': []}

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript', 'svg', 'nav'):
            self.ignored = max(0, self.ignored - 1)
            return
        if self.ignored:
            return
        if self.table_depth:
            if tag in ('td', 'th') and self.cell is not None:
                self.cell['text'] = ' '.join(''.join(self.cell.pop('data')).split())
                self.row.append(self.cell)
                self.cell = None
            elif tag == 'tr' and self.row is not None:
                if any(cell.get('text') for cell in self.row):
                    self.table['rows'].append(self.row)
                self.row = None
            elif tag == 'caption' and self.capture and self.capture['tag'] == 'caption':
                self.table['caption'] = ' '.join(''.join(self.capture['data']).split())
                self.capture = None
            elif tag == 'table':
                self.table_depth -= 1
                if not self.table_depth:
                    rows = self.table['rows']
                    title_index = next((i for i, row in enumerate(rows) if len(row) == 1 and row[0]['tag'] == 'th'
                                        and row[0].get('colspan', 1) > 1), None)
                    header_index = next((i for i, row in enumerate(rows) if len(row) > 1
                                         and any(c['tag'] == 'th' for c in row)), None)
                    if header_index is None:
                        header_index = next((i for i, row in enumerate(rows) if len(row) == 1 and row[0]['tag'] == 'th'
                            and all(len(other) == 1 for j, other in enumerate(rows) if j != i)), None)
                    headers = [c['text'] for c in rows[header_index]] if header_index is not None else []
                    if headers and not headers[0]:
                        headers[0] = '行名/项目'
                    rendered = []
                    caption = self.table['caption'] or (rows[title_index][0]['text'] if title_index is not None else '')
                    if caption:
                        rendered.append('表格：' + caption)
                    if headers:
                        rendered.append('列标题：' + ' | '.join(headers))
                    for index, row in enumerate(rows):
                        if index == title_index or index == header_index:
                            continue
                        cells = [cell['text'] for cell in row]
                        if any(cell['tag'] == 'th' for cell in row):
                            rendered.append('分组/补充表头：' + ' | '.join(cells))
                            continue
                        has_span = any(cell.get('colspan', 1) > 1 or cell.get('rowspan', 1) > 1 for cell in row)
                        if headers and len(cells) == len(headers) and not has_span:
                            rendered.append('行：' + headers[0] + '：' + cells[0] + '；' + '；'.join(
                                f'{headers[i]}：{cells[i]}' for i in range(1, len(cells))) +
                                ''.join(f'（跨列 {i + 1} 列）' for i, cell in enumerate(row) if cell.get('colspan', 1) > 1))
                        else:
                            spans = ', '.join(f'第{i + 1}格 colspan={cell["colspan"]} rowspan={cell["rowspan"]}'
                                              for i, cell in enumerate(row) if cell.get('colspan', 1) > 1 or cell.get('rowspan', 1) > 1)
                            rendered.append('行（原始单元格顺序' + (f'；合并关系：{spans}' if spans else '') + '）：' + ' | '.join(cells))
                    if rendered:
                        block = {'kind': 'table', 'text': '\n'.join(rendered), 'chapter_path': self.path(),
                                 'anchor': self.table.get('anchor'), 'table_header': headers, 'table_rows': len(rows),
                                 'source_url': self.table.get('source_url')}
                        self.blocks.append(block)
                        self.last_table = block
                    self.table = None
            return
        if self.capture and tag == self.capture['tag']:
            capture = self.capture
            self.capture = None
            value = ' '.join(''.join(capture['data']).replace('¶', '').split())
            if not value:
                return
            if capture['tag'].startswith('h'):
                self.last_table = None
                level = capture['level']
                self.heading_stack = self.heading_stack[:level - 1]
                self.heading_stack.append({'title': value, 'anchor': capture['anchor']})
                self.blocks.append({'kind': 'heading', 'text': value, 'level': level,
                                    'anchor': capture['anchor'], 'chapter_path': self.path()})
            elif re.match(r'^(?:[*†‡§]+|(?:\d+|[a-z])\s*[.)]|注\s*[:：]|注[0-9一二三四五六七八九十]|notes?\s*[:.]|footnotes?\s*[:.]|source\s*[:.])', value, re.I) and self.last_table:
                self.last_table['text'] += '\n脚注：' + value
                self.last_table.setdefault('footnotes', []).append(value)
            else:
                self.last_table = None
                self.blocks.append({'kind': 'paragraph', 'text': value, 'chapter_path': self.path(),
                                    'source_url': self.page_url,
                                    'anchor': capture.get('anchor') or (self.heading_stack[-1]['anchor'] if self.heading_stack else None)})
        if tag == 'section' and self.page_url_stack:
            self.page_url = self.page_url_stack.pop()

    def handle_data(self, data):
        if self.ignored:
            return
        if self.table_depth:
            if self.capture and self.capture['tag'] == 'caption':
                self.capture['data'].append(data)
            elif self.cell is not None:
                self.cell['data'].append(data)
        elif self.capture:
            self.capture['data'].append(data)


_PDF_REFERENCE_HEADING = re.compile(r'^(?:references|bibliography|参考文献|参考资料)\s*$', re.I)
_PDF_RUNNING_CITATION = re.compile(r'\bet\s+al\..{0,100}\bdoi\s*:\s*10\.\d+/\S+', re.I)


def _pdf_heading(line):
    value = line.strip().lstrip('#').strip()
    if _PDF_REFERENCE_HEADING.fullmatch(value):
        return 1, value
    if (value.isupper() and re.fullmatch(r'[A-Z][A-Z -]{8,100}\??', value) and len(value.split()) >= 3):
        return 1, value
    if re.match(r'^(?:chapter|unit|appendix|annex)\s+(?:[0-9ivxlcdm]+)\b', value, re.I):
        return 1, value
    if re.match(r'^第[一二三四五六七八九十百0-9]+[章节篇卷]\s*\S', value):
        return 1, value
    match = re.match(r'^(\d{1,2}(?:\.\d{1,2}){0,3})(?:[.、:]\s*|\s+)(.{2,120})$', value)
    if match:
        if re.match(r'^(?:\d|mm\s*hg|mg\b|g\b|kg\b|ml\b|l\b|mmol\b|mol\b|cm\b|m\b|%|/)', match[2], re.I):
            return None
        level = min(4, match[1].count('.') + 1)
        return level, value
    return None


def _page_blocks(text, heading_stack, physical_page):
    lines = [line.strip() for line in text.replace('\r', '\n').split('\n')]
    lines = [line for line in lines if line]
    printed_page = None
    if lines and _PDF_RUNNING_CITATION.search(lines[0]):
        header = lines.pop(0)
        page_match = re.match(r'^\d{1,4}(?=\s)', header) or re.search(r'(?<=\s)\d{1,4}$', header)
        printed_page = page_match[0] if page_match else None
        if lines and lines[0].lower() in ('guideline', 'review', 'original research'):
            lines.pop(0)
    if lines and re.fullmatch(r'(?:\d{1,4}|[ivxlcdm]{1,8})', lines[-1], re.I):
        printed_page = lines.pop()
    blocks = []
    pending = []
    def flush():
        value = ' '.join(pending).strip()
        if value:
            blocks.append({'kind': 'paragraph', 'text': value, 'chapter_path': ' / '.join(x['title'] for x in heading_stack),
                           'physical_page': physical_page, 'printed_page': printed_page})
        pending.clear()
    references = bool(heading_stack and _PDF_REFERENCE_HEADING.fullmatch(heading_stack[0]['title']))
    for line in lines:
        starts_new_section = bool(re.match(r'^(?:chapter|appendix|annex)\s+\d|^附录\s*[A-Z0-9]', line, re.I))
        heading = _pdf_heading(line) if not references or starts_new_section else None
        if heading:
            flush()
            level, title = heading
            heading_stack[:] = heading_stack[:level - 1] + [{'title': title, 'anchor': None}]
            references = bool(_PDF_REFERENCE_HEADING.fullmatch(title))
            blocks.append({'kind': 'heading', 'text': title, 'level': level,
                           'chapter_path': ' / '.join(x['title'] for x in heading_stack),
                           'physical_page': physical_page, 'printed_page': printed_page})
        else:
            pending.append(line)
    flush()
    return blocks, printed_page


def extract_source(path):
    path = Path(path)
    if path.suffix.lower() in ('.html', '.htm'):
        parser = SourceHTML()
        parser.feed(path.read_text(encoding='utf-8-sig'))
        return {'source_type': 'html', 'blocks': parser.blocks, 'pages': [], 'page_count': 0}
    if path.suffix.lower() == '.pdf':
        from contextlib import closing
        from pypdfium2 import PdfDocument
        pages, blocks, stack = [], [], []
        with PdfDocument(str(path)) as pdf:
            for index in range(len(pdf)):
                physical_page = index + 1
                with closing(pdf[index]) as page, closing(page.get_textpage()) as text_page:
                    value = text_page.get_text_bounded()
                page_blocks, printed_page = _page_blocks(value, stack, physical_page)
                text_value = '\n'.join(block['text'] for block in page_blocks)
                reason = None
                status = 'indexable'
                if len(re.sub(r'\s', '', value)) < 20:
                    status, reason = 'needs_review', '未提取到足够文字；可能是扫描页、空白页或文字层缺失。'
                elif value.count('\ufffd') or value.count('\x00'):
                    status, reason = 'needs_review', '检测到替换符或空字符，文字层可能乱码。'
                elif re.search(r'^\s*(?:table\s+\d+|表\s*[0-9一二三四五六七八九十]+)', value, re.I | re.M):
                    status, reason = 'needs_review', '检测到表格标题，但 PDF 文字层未保留可靠的行列对应关系；该页暂不参与检索。'
                pages.append({'physical_page': physical_page, 'printed_page': printed_page,
                              'character_count': len(value), 'status': status, 'reason': reason})
                for block in page_blocks:
                    chapter = block['chapter_path'].split(' / ')[0]
                    block['retrievable'] = status == 'indexable' and not _PDF_REFERENCE_HEADING.fullmatch(chapter)
                blocks.extend(page_blocks)
        return {'source_type': 'pdf', 'blocks': blocks, 'pages': pages, 'page_count': len(pages)}
    raise ValueError('use a local PDF or UTF-8 HTML file')


def extract(path):
    """Backward-compatible text extraction command used by the original draft workflow."""
    result = extract_source(path)
    if result['source_type'] == 'pdf':
        by_page = {}
        for block in result['blocks']:
            by_page.setdefault(block.get('physical_page'), []).append(block['text'])
        return [{'pdf_page': page['physical_page'], 'text': '\n'.join(by_page.get(page['physical_page'], [])),
                 'printed_page': page['printed_page'], 'status': page['status'], 'reason': page['reason']}
                for page in result['pages']]
    return result['blocks']


def _split_text(value, max_chars=700, overlap=100):
    value = re.sub(r'\s+', ' ', value).strip()
    if len(value) <= max_chars:
        return [value]
    result, start = [], 0
    while start < len(value):
        end = min(len(value), start + max_chars)
        if end < len(value):
            cut = max(value.rfind(mark, start + max_chars // 2, end) for mark in '。！？；;.!? ')
            if cut > start:
                end = cut + 1
        result.append(value[start:end].strip())
        if end >= len(value):
            break
        start = max(start + 1, end - overlap)
    return [item for item in result if item]


def _split_table(value, max_chars=700):
    """Split HTML tables only between rows and repeat caption/header/footnotes in every chunk."""
    lines = [re.sub(r'\s+', ' ', line).strip() for line in value.splitlines() if line.strip()]
    headers = [line for line in lines if re.match(r'^(?:表格：|列标题：|Table:|Column headers:)', line, re.I)]
    footnotes = [line for line in lines if re.match(r'^(?:脚注：|注：|notes?\s*[:.]|footnotes?\s*[:.]|source\s*[:.])', line, re.I)]
    rows = [line for line in lines if line not in headers and line not in footnotes]
    if not rows:
        return _split_text(value, max_chars=max_chars)
    result, current = [], []
    def flush():
        if current:
            result.append('\n'.join([*headers, *current, *footnotes]))
            current.clear()
    for row in rows:
        candidate = '\n'.join([*headers, *current, row, *footnotes])
        if current and len(candidate) > max_chars:
            flush()
        current.append(row)
    flush()
    return result


def _chapter_rows(blocks):
    found, path_parts = {}, {}
    for index, block in enumerate(blocks):
        path = block.get('chapter_path') or ''
        if block.get('kind') == 'heading' and path:
            parts = path.split(' / ')
            parent = ' / '.join(parts[:-1])
            found.setdefault(path, {'title': block['text'][:240], 'parent_path': parent,
                                    'level': min(8, block.get('level', len(parts))),
                                    'anchor': block.get('anchor'), 'order_index': index})
            path_parts[path] = parts
        elif path and path not in found:
            parts = path.split(' / ')
            found[path] = {'title': parts[-1][:240], 'parent_path': ' / '.join(parts[:-1]),
                           'level': len(parts), 'anchor': block.get('anchor'), 'order_index': index}
    return found


def _prepared_chunks(blocks, document_title):
    buckets = []
    current_key, current = None, []
    def append_pieces(items, value, pieces, kind):
        location = items[0]
        for part_index, piece in enumerate(pieces):
            buckets.append({'text': piece, 'chapter_path': location.get('chapter_path') or document_title,
                            'physical_page': location.get('physical_page'), 'printed_page': location.get('printed_page'),
                            'anchor': location.get('anchor'), 'retrievable': all(item.get('retrievable', True) for item in items),
                            'position': {'physical_page': location.get('physical_page'),
                                         'printed_page': location.get('printed_page'), 'anchor': location.get('anchor'),
                                         'source_url': location.get('source_url'),
                                         'block_start': items[0].get('block_index'),
                                         'block_end': items[-1].get('block_index'), 'part': part_index,
                                         'kind': kind, 'table_header': location.get('table_header'),
                                         'table_rows': location.get('table_rows'),
                                         'footnotes': location.get('footnotes', [])}})
    def flush():
        nonlocal current
        if not current:
            return
        value = '\n'.join(block['text'] for block in current if block['text']).strip()
        append_pieces(current, value, _split_text(value),
                      'table' if any(block.get('kind') == 'table' for block in current) else 'prose')
        current = []
    for index, block in enumerate(blocks):
        if block.get('kind') == 'heading' or not block.get('text', '').strip():
            continue
        block = {**block, 'block_index': index}
        if block.get('kind') == 'table':
            flush()
            append_pieces([block], block['text'], _split_table(block['text']), 'table')
            current_key = None
            continue
        key = (block.get('chapter_path') or document_title, block.get('physical_page'),
               block.get('anchor') if block.get('physical_page') is None else None,
               bool(block.get('retrievable', True)))
        if current_key is not None and key != current_key:
            flush()
        current_key = key
        if current and sum(len(item['text']) for item in current) + len(block['text']) > 700:
            flush()
        current.append(block)
        if len(block['text']) > 1400:
            flush()
    flush()
    return buckets


def _source_root():
    default = Path(__file__).resolve().parents[1] / '.runtime' / 'knowledge_sources'
    return Path(os.getenv('KNOWLEDGE_SOURCE_DIR', str(default))).resolve()


def _slug(value):
    return re.sub(r'[^a-zA-Z0-9._-]+', '_', value).strip('._')[:90] or 'source'


def _install_full_text_index(db, document, extracted, prepared, *, force_embeddings=False):
    """Replace only a document version's derived index; message citation snapshots remain untouched."""
    old_chunks = list(db.scalars(select(KnowledgeChunk).where(
        KnowledgeChunk.document_id == document.id)))
    old_states = {row.digest: (row.review_state, row.enabled) for row in old_chunks}
    if old_chunks:
        old_ids = [row.id for row in old_chunks]
        db.execute(delete(KnowledgeAlias).where(KnowledgeAlias.chunk_id.in_(old_ids)))
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id))
    deepest = db.scalar(select(func.max(KnowledgeChapter.level)).where(
        KnowledgeChapter.document_id == document.id)) or 0
    while deepest:
        db.execute(delete(KnowledgeChapter).where(KnowledgeChapter.document_id == document.id,
                                                  KnowledgeChapter.level == deepest))
        deepest -= 1
    db.execute(delete(KnowledgeDocumentPage).where(KnowledgeDocumentPage.document_id == document.id))
    db.flush()

    chapters = _chapter_rows(extracted['blocks'])
    chapter_ids, chapter_hashes = {}, {}
    for chapter_path in chapters:
        chapter_hashes[chapter_path] = hashlib.sha256(chapter_path.encode('utf-8')).hexdigest()
    for chapter_path, item in sorted(chapters.items(), key=lambda pair: (pair[1]['level'], pair[1]['order_index'])):
        row = KnowledgeChapter(document_id=document.id, parent_id=chapter_ids.get(item['parent_path']),
            title=item['title'], chapter_path=chapter_path, path_hash=chapter_hashes[chapter_path],
            level=item['level'], anchor=item['anchor'], order_index=item['order_index'])
        db.add(row)
        db.flush()
        chapter_ids[chapter_path] = row.id
    for page in extracted['pages']:
        db.add(KnowledgeDocumentPage(document_id=document.id, **page))
    for index, item in enumerate(prepared):
        chapter_path = item['chapter_path']
        text_value = item['text']
        source_url = item['position'].get('source_url')
        if source_url:
            source_parts, document_parts = urlsplit(source_url), urlsplit(document.url)
            if source_parts.scheme != 'https' or source_parts.hostname != document_parts.hostname:
                source_url = None
        page_key = item['physical_page'] or item['anchor'] or 'html'
        entry_key = f"full-{hashlib.sha256(f'{chapter_path}|{page_key}|{index}'.encode()).hexdigest()[:24]}"
        digest = hashlib.sha256((chapter_path + '|' + str(page_key) + '|' +
                                 re.sub(r'\s+', '', normalize(text_value))).encode('utf-8')).hexdigest()
        previous_state = old_states.get(digest)
        if previous_state and previous_state[0] == 'withdrawn':
            review_state, enabled = 'withdrawn', False
        elif previous_state:
            review_state, enabled = previous_state[0], previous_state[1] and document.enabled
        elif document.review_state == 'approved':
            review_state, enabled = 'approved', document.enabled
        else:
            review_state, enabled = 'draft', False
        db.add(KnowledgeChunk(document_id=document.id, entry_key=entry_key,
            title=chapter_path.split(' / ')[-1][:180] or document.title[:180], summary=text_value[:1400],
            category='full_text', indicator_code=None, topic='definition', keywords=[], audience='一般读者',
            required_facts=[], applicability='以文献原文标明的适用人群和条件为准',
            section=chapter_path.split(' / ')[-1][:200],
            page=(item['printed_page'] or (str(item['physical_page']) if item['physical_page'] else None)),
            digest=digest, review_state=review_state, enabled=enabled, chapter_id=chapter_ids.get(chapter_path),
            chapter_path=chapter_path, original_text=text_value,
            location={**item['position'], 'source_url': source_url},
            physical_page=item['physical_page'], printed_page=item['printed_page'], anchor=item['anchor'],
            retrievable=item['retrievable']))
    issue_count = sum(page['status'] != 'indexable' for page in extracted['pages'])
    document.page_count = extracted['page_count']
    document.chapter_count = len(chapters)
    document.chunk_count = len(prepared)
    document.issue_count = issue_count
    document.index_version = INDEX_VERSION
    document.index_status = 'building'
    db.flush()
    vector = build_embeddings(db, document.id, force=force_embeddings)
    document.embedding_model = vector['model'] if vector['mode'] == 'hybrid' else None
    document.embedding_dimensions = vector.get('dimensions')
    document.index_status = 'needs_attention' if issue_count else (
        'ready' if vector['mode'] == 'hybrid' else 'lexical_only')
    db.flush()
    return {'pages': document.page_count, 'chapters': document.chapter_count,
            'chunks': document.chunk_count, 'searchable_chunks': sum(item['retrievable'] for item in prepared),
            'issues': issue_count, 'index_status': document.index_status, 'embedding': vector}


def import_full_document(db, source_path, metadata):
    source_path = Path(source_path).expanduser().resolve()
    if not source_path.is_file():
        raise ValueError(f'source file does not exist: {source_path}')
    if source_path.suffix.lower() not in ('.pdf', '.html', '.htm'):
        raise ValueError('source file must be PDF or UTF-8 HTML')
    metadata = FullDocumentMetadata.model_validate(metadata).model_dump()
    metadata = {
        'source_key': metadata['source_key'], 'title': metadata['title'], 'publisher': metadata['publisher'],
        'version': metadata['version'], 'published_on': metadata.get('published_on'), 'url': metadata['url'],
        'rights': metadata['rights'],
    }
    metadata['published_on'] = date.fromisoformat(str(metadata['published_on'])) if metadata.get('published_on') else None
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    duplicate = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.file_hash == digest))
    if duplicate:
        return {'duplicate': True, 'source_key': duplicate.source_key, 'version': duplicate.version,
                'pages': duplicate.page_count, 'chapters': duplicate.chapter_count, 'chunks': duplicate.chunk_count,
                'index_status': duplicate.index_status, 'file_hash': digest}
    document = document_for(db, metadata['source_key'], metadata['version'])
    if document:
        raise ValueError('this source/version already exists with different file content; use a new version to preserve old citations')
    extracted = extract_source(source_path)
    prepared = _prepared_chunks(extracted['blocks'], metadata['title'])
    if not prepared:
        raise ValueError('no usable text could be extracted; the PDF may be scanned or the HTML may be empty')
    target = _source_root() / _slug(metadata['source_key']) / _slug(metadata['version'])
    target.mkdir(parents=True, exist_ok=True)
    stored = target / f'{digest[:20]}{source_path.suffix.lower()}'
    if source_path.resolve() != stored.resolve():
        shutil.copy2(source_path, stored)
    document = KnowledgeDocument(**metadata, review_state='draft', enabled=False, file_hash=digest,
        source_path=str(stored.resolve()), source_type=extracted['source_type'],
        imported_at=datetime.now(timezone.utc).replace(tzinfo=None), index_status='building',
        index_version=INDEX_VERSION, page_count=extracted['page_count'])
    db.add(document)
    db.flush()
    result = _install_full_text_index(db, document, extracted, prepared)
    return {'duplicate': False, 'source_key': document.source_key, 'version': document.version,
            **result, 'file_hash': digest}


def rebuild_full_document(db, document):
    if not document.source_path or not Path(document.source_path).is_file():
        raise ValueError(f"full source file is unavailable for {document.source_key} {document.version}")
    source_path = Path(document.source_path)
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if document.file_hash and digest != document.file_hash:
        raise ValueError(f"stored source hash changed for {document.source_key} {document.version}; import as a new version")
    extracted = extract_source(source_path)
    prepared = _prepared_chunks(extracted['blocks'], document.title)
    if not prepared:
        raise ValueError(f"no usable text could be extracted from {document.source_path}")
    document.file_hash = digest
    result = _install_full_text_index(db, document, extracted, prepared, force_embeddings=True)
    return {'source_key': document.source_key, 'version': document.version, **result}


def status_document(db, document):
    total = db.scalar(select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.document_id == document.id)) or 0
    vectors = db.scalar(select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.document_id == document.id,
        KnowledgeChunk.embedding.is_not(None))) or 0
    pages = list(db.scalars(select(KnowledgeDocumentPage).where(
        KnowledgeDocumentPage.document_id == document.id, KnowledgeDocumentPage.status != 'indexable')
        .order_by(KnowledgeDocumentPage.physical_page)))
    return {'source_key': document.source_key, 'title': document.title, 'version': document.version,
        'review_state': document.review_state, 'enabled': document.enabled, 'index_status': document.index_status,
        'file_hash': document.file_hash, 'pages': document.page_count, 'chapters': document.chapter_count,
        'chunks': total, 'searchable_chunks': db.scalar(select(func.count(KnowledgeChunk.id)).where(
            KnowledgeChunk.document_id == document.id, KnowledgeChunk.retrievable.is_(True))) or 0,
        'vectors': vectors, 'embedding_model': document.embedding_model, 'index_version': document.index_version,
        'issues': [{'physical_page': row.physical_page, 'printed_page': row.printed_page,
                    'status': row.status, 'reason': row.reason} for row in pages]}


def _print_status(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _metadata_arguments(command):
    command.add_argument('--source-key', required=True)
    command.add_argument('--title', required=True)
    command.add_argument('--publisher', required=True)
    command.add_argument('--version', required=True)
    command.add_argument('--url', required=True)
    command.add_argument('--rights', required=True)
    command.add_argument('--published-on')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    extraction = commands.add_parser('extract')
    extraction.add_argument('source', type=Path)
    extraction.add_argument('output', type=Path)
    importing = commands.add_parser('import')
    importing.add_argument('bundle', type=Path)
    importing.add_argument('--embed', action='store_true', help='also build vectors for imported drafts')
    full_import = commands.add_parser('import-document')
    full_import.add_argument('source', type=Path)
    _metadata_arguments(full_import)
    batch = commands.add_parser('import-batch')
    batch.add_argument('manifest', type=Path, help='UTF-8 JSON array with file and document metadata')
    verified = commands.add_parser('enable-verified-originals')
    verified.add_argument('manifest', type=Path)
    verified.add_argument('--verifier', required=True)
    listing = commands.add_parser('list')
    listing.add_argument('query', nargs='?', default='')
    status = commands.add_parser('status')
    status.add_argument('source_key', nargs='?')
    status.add_argument('version', nargs='?')
    for action in ('approve', 'disable', 'enable'):
        command = commands.add_parser(action)
        command.add_argument('source_key')
        command.add_argument('version')
        if action == 'approve':
            command.add_argument('--reviewer', required=True)
            command.add_argument('--note', required=True)
        elif action == 'disable':
            command.add_argument('--entry')
    rebuild = commands.add_parser('rebuild-index')
    rebuild.add_argument('source_key', nargs='?')
    rebuild.add_argument('version', nargs='?')
    rebuild.add_argument('--force', action='store_true')
    args = parser.parse_args()
    try:
        if args.command == 'extract':
            extracted = extract(args.source)
            with args.output.open('x', encoding='utf-8') as output:
                json.dump(extracted, output, ensure_ascii=False, indent=2)
            return
        if not os.getenv('DATABASE_URL'):
            parser.error('set DATABASE_URL to the intended application database')
        from backend.main import engine
        ensure_schema(engine)
        with Session(engine) as db, db.begin():
            if args.command == 'import':
                bundle = json.loads(args.bundle.read_text(encoding='utf-8-sig'))
                if not isinstance(bundle, list) or not bundle:
                    raise ValueError('the bundle must be a nonempty array of documents')
                print(load_drafts(db, bundle))
            elif args.command == 'import-document':
                _print_status(import_full_document(db, args.source, {name: getattr(args, name) for name in
                    ('source_key', 'title', 'publisher', 'version', 'published_on', 'url', 'rights')}))
            elif args.command == 'import-batch':
                manifest_path = args.manifest.resolve()
                bundle = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
                if not isinstance(bundle, list) or not bundle:
                    raise ValueError('the batch manifest must be a nonempty array')
                results = []
                for item in bundle:
                    item = dict(item)
                    file_path = Path(item.pop('file'))
                    if not file_path.is_absolute():
                        file_path = manifest_path.parent / file_path
                    results.append(import_full_document(db, file_path, item))
                _print_status(results)
            elif args.command == 'list':
                chunk_counts = dict(db.execute(select(KnowledgeChunk.document_id, func.count(KnowledgeChunk.id))
                                               .group_by(KnowledgeChunk.document_id)).all())
                for document in db.scalars(select(KnowledgeDocument).order_by(KnowledgeDocument.id)):
                    line = f'{document.source_key} {document.version} {document.title}'
                    if args.query in line:
                        print(line, document.review_state, 'enabled' if document.enabled else 'disabled',
                              document.index_status, f'{chunk_counts.get(document.id, 0)} chunks')
            elif args.command == 'status':
                query = select(KnowledgeDocument).order_by(KnowledgeDocument.id)
                if args.source_key:
                    query = query.where(KnowledgeDocument.source_key == args.source_key)
                if args.version:
                    query = query.where(KnowledgeDocument.version == args.version)
                documents = list(db.scalars(query))
                if not documents:
                    raise ValueError('document/version not found')
                _print_status([status_document(db, row) for row in documents])
            elif args.command == 'enable-verified-originals':
                for item in json.loads(args.manifest.read_text(encoding='utf-8')):
                    enable_verified_original(db, item['source_key'], item['version'],
                        source_url=item['source_url'], rights_url=item['rights_url'], verifier=args.verifier)
                print('Verified original versions enabled.')
            elif args.command == 'approve':
                publish(db, args.source_key, args.version, args.reviewer, args.note)
            elif args.command == 'disable':
                document = document_for(db, args.source_key, args.version)
                if not document:
                    raise ValueError('document/version not found')
                if args.entry:
                    chunk = db.scalar(select(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id,
                                      KnowledgeChunk.entry_key == args.entry).with_for_update())
                    if not chunk:
                        raise ValueError('entry not found')
                    chunk.enabled = False
                    if chunk.review_state == 'draft':
                        chunk.review_state = 'withdrawn'
                else:
                    document.enabled = False
                    for chunk in db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id)):
                        chunk.enabled = False
            elif args.command == 'enable':
                document = document_for(db, args.source_key, args.version)
                if not document:
                    raise ValueError('document/version not found')
                if document.review_state not in SEARCHABLE_REVIEW_STATES:
                    raise ValueError('a reviewed or source-verified document version is required before enabling')
                documents = list(db.scalars(select(KnowledgeDocument).where(
                    KnowledgeDocument.source_key == args.source_key).with_for_update()))
                for version in documents:
                    version.enabled = version.id == document.id
                for chunk in db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id,
                                                                     KnowledgeChunk.review_state.in_(SEARCHABLE_REVIEW_STATES))):
                    chunk.enabled = True
            elif args.command == 'rebuild-index':
                query = select(KnowledgeDocument).order_by(KnowledgeDocument.id)
                if args.source_key:
                    query = query.where(KnowledgeDocument.source_key == args.source_key)
                if args.version:
                    query = query.where(KnowledgeDocument.version == args.version)
                documents = list(db.scalars(query))
                if not documents:
                    raise ValueError('document/version not found')
                results = []
                for document in documents:
                    if document.source_path:
                        result = rebuild_full_document(db, document)
                        vectors = db.scalar(select(func.count(KnowledgeChunk.id)).where(
                            KnowledgeChunk.document_id == document.id,
                            KnowledgeChunk.embedding.is_not(None))) or 0
                        results.append({**result, 'vectors': vectors})
                    else:
                        source_chunks = db.scalar(select(func.count(KnowledgeChunk.id)).where(
                            KnowledgeChunk.document_id == document.id,
                            KnowledgeChunk.original_text.is_not(None))) or 0
                        if not source_chunks:
                            results.append({'source_key': document.source_key, 'version': document.version,
                                            'skipped': 'legacy curated document has no full-text source'})
                            continue
                        result = build_embeddings(db, document.id, force=args.force)
                        vectors = db.scalar(select(func.count(KnowledgeChunk.id)).where(
                            KnowledgeChunk.document_id == document.id,
                            KnowledgeChunk.embedding.is_not(None))) or 0
                        document.embedding_model = result['model'] if vectors else None
                        document.embedding_dimensions = result.get('dimensions') or document.embedding_dimensions
                        document.index_version = INDEX_VERSION
                        document.index_status = 'needs_attention' if document.issue_count else (
                            'ready' if vectors else 'lexical_only')
                        results.append({'source_key': document.source_key, 'version': document.version,
                                        'indexed_now': result['indexed'], 'vectors': vectors, 'result': result})
                _print_status(results)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f'Knowledge operation failed: {exc}\n')
    except SQLAlchemyError as exc:
        parser.exit(1, f'Knowledge database operation failed ({type(exc).__name__}).\n')


if __name__ == '__main__':
    main()
