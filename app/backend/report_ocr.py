"""Local document OCR and date candidates for the member's medical folder."""
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps
import numpy as np
import cv2
import logging


DATE_PATTERN = re.compile(
    r"(?<!\d)(20\d{2}|19\d{2})\s*(?:年|[-/.])\s*(\d{1,2})\s*(?:月|[-/.])\s*(\d{1,2})(?:\s*日)?"
    r"(?:\s*[0-2]\d[:：][0-5]\d(?::[0-5]\d)?)?(?!\d)"
    r"|(?<!\d)(20\d{2})([01]\d)([0-3]\d)(?:\s*[0-2]\d[:：][0-5]\d)?(?!\d)"
)
DATE_LABELS = {
    "报告日期": 100, "报告时间": 100, "审核时间": 95, "审核日期": 95,
    "检查日期": 90, "检查时间": 90, "检验日期": 90, "检验时间": 90,
    "就诊日期": 85, "就诊时间": 85, "采样时间": 80, "采样日期": 80,
    "采集时间": 80, "申请日期": 70, "申请时间": 70, "打印时间": 60, "打印日期": 60,
    "出生日期": -1, "出生时间": -1, "生日": -1,
}
LABEL_PATTERN = re.compile("|".join(DATE_LABELS))


def extract_dates(pages):
    candidates = {}
    for page_no, text in pages:
        normalized = text.translate(str.maketrans("０１２３４５６７８９：", "0123456789:"))
        for match in DATE_PATTERN.finditer(normalized):
            parts = match.groups()[:3] if match.group(1) else match.groups()[3:]
            try:
                value = date(*map(int, parts))
            except ValueError:
                continue
            if value > date.today() + timedelta(days=1):
                continue
            prefix = normalized[max(0, match.start() - 25):match.start()]
            labels = list(LABEL_PATTERN.finditer(prefix))
            label = labels[-1].group() if labels else "日期"
            score = DATE_LABELS.get(label, 20)
            if score < 0:
                continue
            candidate = {
                "date": str(value), "label": label, "page": page_no, "score": score,
                "snippet": normalized[max(0, match.start() - 18):match.end() + 8].strip(),
            }
            previous = candidates.get(str(value))
            if not previous or score > previous["score"]:
                candidates[str(value)] = candidate
    ordered = sorted(candidates.values(), key=lambda item: (-item["score"], item["date"]))
    selected = None
    if ordered and (len(ordered) == 1 or ordered[0]["score"] > ordered[1]["score"]):
        selected = ordered[0]["date"]
    return selected, ordered


@lru_cache(maxsize=1)
def ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def prepare_image(image):
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((2400, 3200))
    return image


def document_image(image):
    pixels = np.asarray(image)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    mask = cv2.threshold(gray, 145, 255, cv2.THRESH_BINARY)[1]
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((21, 21), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return image
    contour = max(contours, key=cv2.contourArea)
    if cv2.contourArea(contour) < pixels.shape[0] * pixels.shape[1] * .35:
        return image
    polygon = cv2.approxPolyDP(cv2.convexHull(contour), .025 * cv2.arcLength(contour, True), True)
    if len(polygon) != 4:
        return image
    points = polygon.reshape(4, 2).astype(np.float32)
    ordered = np.array([points[np.argmin(points.sum(axis=1))], points[np.argmin(np.diff(points, axis=1))],
                        points[np.argmax(points.sum(axis=1))], points[np.argmax(np.diff(points, axis=1))]], dtype=np.float32)
    top_left, top_right, bottom_right, bottom_left = ordered
    width = int(max(np.linalg.norm(top_right - top_left), np.linalg.norm(bottom_right - bottom_left)))
    height = int(max(np.linalg.norm(bottom_left - top_left), np.linalg.norm(bottom_right - top_right)))
    if min(width, height) < 200:
        return image
    destination = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32)
    corrected = cv2.warpPerspective(pixels, cv2.getPerspectiveTransform(ordered, destination), (width, height))
    return Image.fromarray(corrected)


def image_text(image):
    image = document_image(image)
    result, _ = ocr_engine()(np.asarray(image))
    if not result:
        return ""
    vertical = sum(np.ptp(np.array(item[0])[:, 1]) > 1.5 * np.ptp(np.array(item[0])[:, 0]) for item in result)
    if vertical > len(result) / 2:
        result, _ = ocr_engine()(np.asarray(image.rotate(90, expand=True)))
    rows = []
    for box, text, confidence in result or []:
        points = np.array(box)
        rows.append({"x": float(points[:, 0].mean()), "y": float(points[:, 1].mean()),
                     "height": float(np.ptp(points[:, 1])), "text": text})
    rows.sort(key=lambda item: item["y"])
    lines = []
    for row in rows:
        if lines and abs(row["y"] - lines[-1][0]["y"]) < max(8, min(row["height"], lines[-1][0]["height"]) * .42):
            lines[-1].append(row)
        else:
            lines.append([row])
    text = "\n".join(" | ".join(item["text"] for item in sorted(line, key=lambda item: item["x"])) for line in lines)
    aligned = numbered_table(result or [])
    if aligned:
        text += "\n【按列对齐的编号表格】\n" + "\n".join(aligned)
    return text


def numbered_table(result):
    cells = [{"text": text, "x": float(np.array(box)[:, 0].mean()),
              "y": float(np.array(box)[:, 1].mean()), "left": float(np.array(box)[:, 0].min())}
             for box, text, _ in result]
    headers = [cell for cell in cells if cell["text"] == "中文名称"]
    output = []
    for header in headers:
        nearby = sorted([cell for cell in cells if cell["x"] > header["x"] and abs(cell["y"] - header["y"]) < 100
                         and cell["text"] in ("结果", "单位", "参考区间")], key=lambda cell: cell["x"])
        if len(nearby) < 3 or [cell["text"] for cell in nearby[:3]] != ["结果", "单位", "参考区间"]:
            continue
        value_header, unit_header, range_header = nearby[:3]
        anchors = []
        for cell in cells:
            match = re.match(r"^(\d{1,3})\s*[*＊]?\s*([\u4e00-\u9fff].*)", cell["text"])
            if match and header["x"] - 150 < cell["x"] < value_header["x"] - 50 and cell["y"] > header["y"]:
                anchors.append((int(match[1]), match[2], cell))
        anchors.sort(key=lambda item: item[0])
        if len(anchors) < 5 or [item[0] for item in anchors] != list(range(anchors[0][0], anchors[0][0] + len(anchors))):
            continue
        bottom = max(item[2]["y"] for item in anchors) + 45
        values = sorted([cell for cell in cells if abs(cell["x"] - value_header["x"]) < 65
                         and value_header["y"] + 10 < cell["y"] < bottom
                         and re.fullmatch(r"\d+(?:\.\d+)?", cell["text"])], key=lambda cell: cell["y"])
        ranges = sorted([cell for cell in cells if abs(cell["x"] - range_header["x"]) < 80
                         and range_header["y"] < cell["y"] < bottom
                         and re.fullmatch(r"\d+(?:\.\d+)?\s*[-~～]\s*\d+(?:\.\d+)?", cell["text"])], key=lambda cell: cell["y"])
        units = sorted([cell for cell in cells if abs(cell["x"] - unit_header["x"]) < 90
                        and header["y"] - 50 < cell["y"] < bottom
                        and re.search(r"/[dm]?[Ll1]|%", cell["text"])], key=lambda cell: cell["y"])
        embedded = [re.search(r"(\d+(?:\.\d+)?)$", item[1]) for item in anchors]
        unitless = [bool(re.search(r"白球比|白蛋白.?球蛋白", item[1])) for item in anchors]
        logging.getLogger(__name__).debug("Table counts names=%s values=%s embedded=%s ranges=%s units=%s unitless=%s",
                                         len(anchors), len(values), sum(bool(match) for match in embedded), len(ranges), len(units), sum(unitless))
        if len(values) + sum(bool(match) for match in embedded) != len(anchors) or len(ranges) != len(anchors):
            continue
        if len(units) + sum(unitless) != len(anchors):
            continue
        value_iterator, unit_iterator = iter(values), iter(units)
        for index, (_, name, _) in enumerate(anchors):
            match = embedded[index]
            value = match[1] if match else next(value_iterator)["text"]
            label = name[:match.start()] if match else name
            unit = "" if unitless[index] else next(unit_iterator)["text"]
            output.append(f"{label} | {value} | {unit} | {ranges[index]['text']}")
    return output


def recognize_report(path: Path, mime: str):
    pages = []
    thumbnail_path = path.with_name(path.name + ".thumb.jpg")
    if mime == "application/pdf":
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(str(path)) as document:
            if len(document) > 10:
                raise ValueError("PDF 最多支持 10 页，请拆分后上传")
            for index in range(len(document)):
                page = document[index]
                try:
                    text_page = page.get_textpage()
                    try:
                        text = text_page.get_text_range()
                    finally:
                        text_page.close()
                    if index == 0 or len(text.strip()) < 30:
                        bitmap = page.render(scale=1.6)
                        try:
                            image = prepare_image(bitmap.to_pil())
                        finally:
                            bitmap.close()
                        if index == 0:
                            preview = image.copy()
                            preview.thumbnail((440, 600))
                            preview.save(thumbnail_path, "JPEG", quality=82)
                        if len(text.strip()) < 30:
                            text = image_text(image)
                    pages.append((index + 1, text))
                finally:
                    page.close()
    else:
        with Image.open(path) as original:
            image = prepare_image(original)
        preview = image.copy()
        preview.thumbnail((440, 600))
        preview.save(thumbnail_path, "JPEG", quality=82)
        pages.append((1, image_text(image)))
    selected, candidates = extract_dates(pages)
    return {
        "report_date": selected,
        "date_candidates": candidates,
        "ocr_text": "\n\n".join(f"第 {number} 页\n{text}" for number, text in pages)[:100000],
    }
