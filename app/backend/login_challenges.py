import base64
import io
import secrets
import threading
import time
from collections import OrderedDict

from PIL import Image, ImageDraw, ImageFont


CODE_LENGTH = 5
_ALPHABET = '23456789ACDEFGHJKMNPQRTUVWXY'
_TTL = 120
_CAPACITY = 1024
_challenges: OrderedDict[str, tuple[float, str]] = OrderedDict()
_lock = threading.Lock()
_random = secrets.SystemRandom()


def _new_code():
    return ''.join(secrets.choice(_ALPHABET) for _ in range(CODE_LENGTH))


def _draw_code(code):
    width, height = 150, 50
    canvas = Image.new('RGB', (width, height), '#efedfd')
    draw = ImageDraw.Draw(canvas)
    for _ in range(120):
        point = (_random.randrange(width), _random.randrange(height))
        draw.point(point, fill=_random.choice(('#b8b0d8', '#a9b6d8', '#ccc5e2')))

    font = ImageFont.load_default(size=29)
    for index, letter in enumerate(code):
        glyph = Image.new('RGBA', (30, 40))
        color = _random.choice(('#263477', '#4c326f', '#1e506c'))
        ImageDraw.Draw(glyph).text((15, 20), letter, fill=color, font=font, anchor='mm')
        glyph = glyph.rotate(_random.randint(-17, 17), resample=Image.Resampling.BICUBIC)
        canvas.paste(glyph, (5 + index * 27, _random.randint(2, 8)), glyph)

    for _ in range(2):
        points = [(x, _random.randrange(13, 39)) for x in (0, 35, 75, 112, width - 1)]
        draw.line(points, fill='#a59bc7', width=1)

    output = io.BytesIO()
    canvas.save(output, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')


def issue_challenge():
    code = _new_code()
    image = _draw_code(code)
    identifier = secrets.token_urlsafe(24)
    with _lock:
        now = time.monotonic()
        while _challenges:
            expired = next(iter(_challenges.values()))[0] <= now
            if not expired and len(_challenges) < _CAPACITY:
                break
            _challenges.popitem(last=False)
        _challenges[identifier] = (now + _TTL, code)
    return {'id': identifier, 'image': image}


def consume_challenge(identifier, entered):
    with _lock:
        challenge = _challenges.pop(identifier, None)
    code = entered.strip().upper()
    return bool(challenge and challenge[0] > time.monotonic() and code.isascii()
                and secrets.compare_digest(code, challenge[1]))
