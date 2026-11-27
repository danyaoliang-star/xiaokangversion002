from io import BytesIO
import os
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate


def visit_pdf(name, start, end, sections):
    font = 'VisitChinese'
    if font not in pdfmetrics.getRegisteredFontNames():
        path = Path(os.getenv('VISIT_PDF_FONT') or Path(os.getenv('WINDIR', 'C:/Windows')) / 'Fonts/simhei.ttf')
        if not path.is_file():
            raise FileNotFoundError('请配置 VISIT_PDF_FONT 为可嵌入的中文 TrueType 字体')
        pdfmetrics.registerFont(TTFont(font, str(path)))
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, title='复诊资料', leftMargin=42, rightMargin=42)
    def style(size, gap, **options):
        return ParagraphStyle(str(size), fontName=font, fontSize=size, leading=size * 1.55,
                              spaceAfter=gap, wordWrap='CJK', **options)
    title, heading, body = style(22, 10), style(15, 5, spaceBefore=15, keepWithNext=True), style(11, 5)
    story = [Paragraph('复诊资料', title), Paragraph(f'{escape(name)}　{start} 至 {end}', body)]
    for label, items in sections:
        story.append(Paragraph(f'{label}（{len(items)}）', heading))
        for item in items or ['所选日期内暂无记录']:
            story.append(Paragraph(escape(item), body))
    def footer(canvas, doc):
        canvas.setFont(font, 9)
        canvas.setFillColor(colors.HexColor('#515a68'))
        canvas.drawRightString(A4[0] - 42, 34, f'第 {doc.page} 页')
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
