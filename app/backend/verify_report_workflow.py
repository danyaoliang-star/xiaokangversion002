"""Verify recognition and export with synthetic documents and a simulated DeepSeek response."""

import io
import json
import math
import os
import sys
from collections import Counter
from datetime import date
from itertools import combinations, islice
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ITEMS = [('低密度脂蛋白胆固醇', 3.61, 'mmol/L', '0-3.12'),
         ('葡萄糖', 5.32, 'mmol/L', '3.9-6.1')]
FONT = Path(os.getenv('VISIT_PDF_FONT') or Path(os.environ['WINDIR']) / 'Fonts' / 'simhei.ttf')


def fixture(kind, number):
    month = {'text_pdf': 1, 'png': 2, 'scan_pdf': 3}[kind]
    day = date(2025, month, number)
    expected = [(name, round(value + number / 10, 2), unit, ref) for name, value, unit, ref in ITEMS]
    lines = ['合成检验报告', f'报告日期：{day.isoformat()}', '项目 | 结果 | 单位 | 参考范围']
    for name, value, unit, ref in expected[::1 if number % 2 else -1]:
        lines.append(f'{name} | {value:.2f} | {unit} | {ref}')
    output = io.BytesIO()
    if kind == 'text_pdf':
        pdf = canvas.Canvas(output)
        pdf.setFont('FixtureCJK', 14)
        for index, line in enumerate(lines):
            pdf.drawString(50, 765 - 37 * index, line)
        pdf.save()
    else:
        image = Image.new('RGB', (1050, 580), 'white')
        painter = ImageDraw.Draw(image)
        font = ImageFont.truetype(str(FONT), 31)
        for index, line in enumerate(lines):
            painter.text((36 if number % 2 else 58, 36 + 74 * index), line, fill='black', font=font)
        image.save(output, format='PNG' if kind == 'png' else 'PDF', resolution=135)
    ext = 'png' if kind == 'png' else 'pdf'
    return f'{kind}-{number}.{ext}', output.getvalue(), day.isoformat(), expected


def run():
    pdfmetrics.registerFont(TTFont('FixtureCJK', str(FONT)))
    from backend.verification_login import sign_in
    from fastapi.testclient import TestClient
    from backend import main
    from backend.report_vision_ocr import ReportPage, VISION_DESTINATION

    def upload(client, root, data):
        filename, content, day, expected = data
        page = ReportPage.model_validate({'dates': [f'报告日期：{day}'], 'rows': [
            {'name': name, 'value': f'{value:.2f}', 'unit': unit, 'reference': reference}
            for name, value, unit, reference in expected]})
        with patch('backend.main.vision_ocr_key', return_value='fixture'), patch('backend.report_vision_ocr._read_page', return_value=page):
            response = client.post(root + '/reports', data={'ocr_destination': VISION_DESTINATION}, files={'file': (filename, content)})
            response.raise_for_status()
            assert main.process_next_report()
        identifier = response.json()['id']
        report = client.get(f'{root}/reports/{identifier}')
        report.raise_for_status()
        return report.json()

    def contains_number(text, value, unit):
        return any(f'{shown} {unit}' in text for shown in (f'{value:g}', f'{value:.2f}'))

    with TestClient(main.app) as client:
        sign_in(client, 'demo', 'Health2026!').raise_for_status()
        response = client.post('/api/v1/members', json={'name': '合成验收成员', 'relation': '本人', 'birthday': '1980-01-01', 'note': ''})
        response.raise_for_status()
        root = f"/api/v1/members/{response.json()['id']}"
        counts = {}
        checked = 0
        text_reports = []
        fixtures = {(kind, n): fixture(kind, n) for kind in ('text_pdf', 'png', 'scan_pdf') for n in range(1, 11)}
        started = perf_counter()
        for kind in ('text_pdf', 'png', 'scan_pdf'):
            score = Counter()
            for number in range(1, 11):
                data = fixtures[kind, number]
                _, _, day, expected = data
                report = upload(client, root, data)
                if kind == 'text_pdf':
                    text_reports.append((report['id'], day, sorted(expected)))
                score['date'] += report['report_date'] == day
                for name, value, unit, _ in expected:
                    item = next((item for item in report.get('indicators', []) if item['name'] == name), None)
                    score['name'] += item is not None
                    if item and item['value'].replace('.', '', 1).isdigit():
                        score['value'] += math.isclose(float(item['value']), value)
                    score['unit'] += bool(item and item['unit'] == unit)
            counts[kind] = dict(score)
        duration = perf_counter() - started
        for (first_id, first_day, first_values), (last_id, last_day, last_values) in islice(combinations(text_reports, 2), 20):
            summary = client.post(root + '/assistant/messages', json={
                'content': '请在本地比较两份报告', 'report_ids': [first_id, last_id],
            })
            summary.raise_for_status()
            reply = summary.json()['messages'][1]
            text = reply['content']
            sources_match = (reply['mode'] == 'archive' and reply['report_ids'] == [first_id, last_id]
                             and f'{first_day}（报告 #{first_id}）' in text and f'{last_day}（报告 #{last_id}）' in text)
            values_match = all(
                contains_number(text, before, unit) and contains_number(text, after, unit)
                and contains_number(text, round(after - before, 8), unit)
                and f'{(after - before) / before * 100:.2f}%' in text
                for (_, before, unit, _), (_, after, _, _) in zip(first_values, last_values)
            )
            checked += sources_match and values_match

        # Measure two new text PDFs from upload through confirmation and PDF response.
        export_sources = [fixture('text_pdf', n) for n in (11, 12)]
        started = perf_counter()
        ids = []
        for data in export_sources:
            report = upload(client, root, data)
            ids.append(report['id'])
            url = f'{root}/reports/{report["id"]}'
            review = client.get(url + '/review').json()
            selected = [{key: row[key] for key in ('code', 'value', 'unit', 'ref_low', 'ref_high', 'condition', 'source_index')}
                        for row in review['candidates'] if row['suggested']]
            assert len(selected) == len(ITEMS), review
            client.post(url + '/confirm', json={'revision': review['revision'], 'report_date': data[2],
                'confirmed': True, 'items': selected}).raise_for_status()
        pdf = client.get(root + '/visit.pdf', params={'start': '2025-01-11', 'end': '2025-01-12'})
        pdf.raise_for_status()
        elapsed = perf_counter() - started
        with io.BytesIO(pdf.content) as source:
            import pypdfium2
            with pypdfium2.PdfDocument(source) as doc:
                page = doc[0]
                try:
                    text_page = page.get_textpage()
                    try:
                        extracted = text_page.get_text_range()
                    finally:
                        text_page.close()
                finally:
                    page.close()
        assert all(f'#{identifier}' in extracted for identifier in ids) and '2025-01-10' not in extracted
        print(json.dumps({'mock_ocr_counts': counts, 'denominators_per_format': {'name': 20, 'value': 20, 'unit': 20, 'date': 10},
                          'source_verified_local_summaries': [checked, 20], 'sample_seconds': round(duration, 2),
                          'two_reports_upload_confirm_export_seconds': round(elapsed, 2)}, ensure_ascii=True))
    main.engine.dispose()


if __name__ == '__main__':
    with TemporaryDirectory(prefix='jiahe-workflow-') as directory:
        root = Path(directory)
        os.environ['DATA_DIR'] = str(root / 'files')
        os.environ['DATABASE_URL'] = f'sqlite:///{root / "isolated.db"}'
        os.environ['OCR_WORKER'] = '0'
        run()
