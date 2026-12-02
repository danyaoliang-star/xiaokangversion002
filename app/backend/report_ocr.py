"""Image preparation and date candidates for report recognition."""
import re
from datetime import date, timedelta

from PIL import ImageOps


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


def prepare_image(image):
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((2400, 3200))
    return image
