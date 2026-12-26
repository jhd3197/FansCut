"""Covers for virtual movies: collages of the films' own posters.

Each style takes the posters in playing order and leaves a 2:3 picture. Nothing is drawn
by a model; the only thing added is the movie's name.
"""

from __future__ import annotations

import colorsys
import io
import math
from collections.abc import Callable

import numpy as np
from marcarr.common.errors import AppError
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .cards import FONT

W, H = 1000, 1500
STYLES = {"slices": "Slices", "grid": "Grid", "fan": "Fan", "wall": "Wall"}
OWN = "own"  # a picture that was sent in
VERSION = 1  # raise when a style changes: old files stop matching
MARGIN, GAP = 64, 6
INK, SOFT = "#FFFFFF", (255, 255, 255, 170)


def opened(data: bytes) -> Image.Image | None:
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.convert("RGB")
    except (OSError, ValueError):
        return None


def own(data: bytes) -> bytes:
    """A picture that was sent in as a cover: a JPEG in a poster's shape, not above 1200 px
    wide. What sticks out of the shape is cut off evenly."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            if min(im.size) < 100 or max(im.size) > 8000:
                raise AppError("a cover is between 100 and 8000 pixels on each side")
            img = ImageOps.exif_transpose(im).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise AppError("that is not a picture FansCut can read. Use a JPEG, PNG or WebP") from exc
    w = min(img.width, img.height * 2 // 3, 1200)
    return jpeg(ImageOps.fit(img, (w, w * 3 // 2), Image.Resampling.LANCZOS))


def blank(title: str, tone: tuple[int, int, int] = (38, 44, 56)) -> Image.Image:
    """Stands in for a film without a poster: its name on a plain sheet."""
    img = Image.new("RGB", (W, H), tone)
    _write(img, (0, 0, W, H), title, "")
    return img


def tone(posters: list[Image.Image]) -> tuple[int, int, int]:
    """A dark colour that belongs with the posters: their strongest hue, turned down."""
    px = np.concatenate([np.asarray(p.resize((24, 36))).reshape(-1, 3) for p in posters]) / 255
    top, low = px.max(axis=1), px.min(axis=1)
    weight = (top - low) * (top > 0.12)
    r, g, b = (px * weight[:, None]).sum(axis=0) / max(weight.sum(), 1e-6)
    h, s, _ = colorsys.rgb_to_hsv(float(r), float(g), float(b))
    r, g, b = colorsys.hsv_to_rgb(h, min(s * 1.2, 0.62), 0.155)
    return int(r * 255), int(g * 255), int(b * 255)


def _filled(img: Image.Image, w: int, h: int) -> Image.Image:
    """The picture scaled and cut to w x h, kept where there is most to see."""
    k = max(w / img.width, h / img.height)
    big = img.resize((max(w, round(img.width * k)), max(h, round(img.height * k))),
                     Image.Resampling.LANCZOS)
    x, y = (big.width - w) // 2, max(0, (big.height - h) // 3)
    if big.width > w:
        small = np.asarray(big.convert("L").resize((100, 100)), dtype=float)[10:75]
        detail = np.abs(np.diff(small, axis=0)).sum(axis=0) + small.std(axis=0)
        span = max(1, round(100 * w / big.width))
        sums = np.convolve(detail, np.ones(span), "valid")
        off = np.abs(np.arange(len(sums)) - (len(sums) - 1) / 2) / 100
        x = min(big.width - w, round(int(np.argmax(sums * (1 - 0.5 * off))) * big.width / 100))
    return big.crop((x, y, x + w, y + h))


def _lines(text: str, font: ImageFont.FreeTypeFont, room: float) -> list[str]:
    out = [""]
    for word in text.split():
        longer = f"{out[-1]} {word}".strip()
        if out[-1] and font.getlength(longer) > room:
            out.append(word)
        else:
            out[-1] = longer
    return out


def _write(img: Image.Image, box: tuple[int, int, int, int], title: str, note: str,
           largest: int = 118) -> None:
    """The title as large as the box allows, on up to three lines, the note under it."""
    x0, y0, x1, y1 = box
    margin = min(MARGIN, (x1 - x0) // 9)
    room, tall = x1 - x0 - 2 * margin, y1 - y0 - 2 * margin
    px = largest
    while True:
        font = ImageFont.truetype(str(FONT), px)
        small = ImageFont.truetype(str(FONT), max(20, min(34, round(px * 0.42))))
        lines = _lines(title, font, room)
        under = small.size * 1.7 if note else 0
        if px <= 24 or (len(lines) <= 3 and len(lines) * px * 1.08 + under <= tall
                        and max(map(font.getlength, lines)) <= room):
            break
        px -= 4
    d = ImageDraw.Draw(img, "RGBA")
    y = y0 + (y1 - y0 - len(lines) * px * 1.08 - under) / 2
    for line in lines:
        d.text((x0 + margin, y), line, font=font, fill=INK)
        y += px * 1.08
    if note:
        d.text((x0 + margin + 2, y + small.size * 0.55), note, font=small, fill=SOFT)


def _rows(n: int, w: int, h: int, shape: float) -> list[int]:
    """How many pictures go in each row so that they come closest to `shape` (w / h)."""
    r = min(range(1, n + 1),
            key=lambda r: abs(math.log((w / math.ceil(n / r)) / (h / r) / shape)))
    return [n // r + (i >= r - n % r) for i in range(r)]


def _slanted(posters: list[Image.Image], w: int, h: int, back: tuple[int, int, int],
             shape: float) -> Image.Image:
    img, left = Image.new("RGB", (w, h), back), list(posters)
    rows = _rows(len(posters), w, h, shape)
    for r, count in enumerate(rows):
        top, bottom = round(h * r / len(rows)), round(h * (r + 1) / len(rows))
        tall = bottom - top - (GAP if r < len(rows) - 1 else 0)
        lean = min(tall * 0.16, w / count * 0.45) if count > 1 else 0
        for i in range(count):
            a, b = w * i / count, w * (i + 1) / count
            x0, x1 = max(0, math.floor(a - lean / 2)), min(w, math.ceil(b + lean / 2))
            mask = Image.new("L", ((x1 - x0) * 2, tall * 2))
            edge = [(a + lean / 2 if i else 0, 0), (b + lean / 2 if i < count - 1 else w, 0),
                    (b - lean / 2 if i < count - 1 else w, tall), (a - lean / 2 if i else 0, tall)]
            half = GAP / 2
            inset = [half if i else 0, -half if i < count - 1 else 0,
                     -half if i < count - 1 else 0, half if i else 0]
            ImageDraw.Draw(mask).polygon(
                [((x + d - x0) * 2, y * 2) for (x, y), d in zip(edge, inset, strict=True)],
                fill=255)
            mask = mask.resize((x1 - x0, tall), Image.Resampling.LANCZOS)
            img.paste(_filled(left.pop(0), x1 - x0, tall), (x0, top), mask)
    return img


def slices(posters: list[Image.Image], title: str, note: str) -> Image.Image:
    back, band = tone(posters), 290
    img = Image.new("RGB", (W, H), back)
    img.paste(_slanted(posters, W, H - band, back, 0.45), (0, 0))
    _write(img, (0, H - band, W, H), title, note)
    return img


def _placed(n: int) -> tuple[int, list[tuple[int, int, int]], list[tuple[int, int]]]:
    """(cells a side, a (column, row, cells wide) for each poster, cells left for the title).

    Cells of an N x N grid on a 2:3 cover are 2:3 themselves, so posters stay whole; some
    are two cells wide to come out even."""
    side = max(2, math.ceil(math.sqrt(n)))
    big = max(0, (side * side - n) // 3)
    if n == 2:  # the title gets the lower half
        big = 0
    free = {(x, y) for y in range(side) for x in range(side)}
    out = []
    for i in range(n):
        size = 2 if i < big else 1
        x, y = next((x, y) for y in range(side) for x in range(side) if all(
            (x + a, y + b) in free for a in range(size) for b in range(size)))
        free -= {(x + a, y + b) for a in range(size) for b in range(size)}
        out.append((x, y, size))
    return side, out, sorted(free, key=lambda c: (c[1], c[0]))


def grid(posters: list[Image.Image], title: str, note: str) -> Image.Image:
    img = Image.new("RGB", (W, H), tone(posters))
    side, places, free = _placed(len(posters))

    def at(v: int, whole: int) -> int:
        return round(whole * v / side)
    for p, (x, y, size) in zip(posters, places, strict=True):
        x0, y0, x1, y1 = at(x, W), at(y, H), at(x + size, W), at(y + size, H)
        img.paste(_filled(p, x1 - x0, y1 - y0), (x0, y0))
    if free:
        (x0, y0), (x1, y1) = free[0], free[-1]
        _write(img, (at(x0, W), at(y0, H), at(x1 + 1, W), at(y1 + 1, H)), title, note, 96)
    return img


def _card(poster: Image.Image, w: int, h: int) -> Image.Image:
    """A poster as a card with rounded corners and a soft shadow around it."""
    pad = 40
    mask = Image.new("L", (w * 2, h * 2))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), 32, fill=255)
    mask = mask.resize((w, h), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (w + 2 * pad, h + 2 * pad))
    shade = Image.new("L", out.size)
    d = ImageDraw.Draw(shade)
    for i in range(pad, 0, -4):
        d.rounded_rectangle((pad - i, pad - i, pad + w + i, pad + h + i), 16 + i,
                            fill=int(120 * (1 - i / pad) ** 2))
    out.putalpha(shade)
    out.paste(_filled(poster, w, h), (pad, pad), mask)
    solid = Image.new("L", out.size)
    solid.paste(mask, (pad, pad))
    out.putalpha(Image.fromarray(np.maximum(np.asarray(shade), np.asarray(solid))))
    return out


def fan(posters: list[Image.Image], title: str, note: str) -> Image.Image:
    """The posters held like a hand of cards."""
    back, band, most = tone(posters), 290, 10
    if len(posters) > most:
        posters = [posters[round(i * (len(posters) - 1) / (most - 1))] for i in range(most)]
    n = len(posters)
    w = {2: 560, 3: 520, 4: 480}.get(n, 430)
    spread = min(76, 15 * (n - 1))
    # from the point the cards turn around to their middles, so that the outer two just fit
    outer = math.radians(spread / 2)
    half = (w * math.cos(outer) + w * 1.5 * math.sin(outer)) / 2
    reach = min(1500, max(330, (W / 2 + 46 - half) / math.sin(outer)))
    img = Image.new("RGB", (W, H), back)
    drop = reach * (1 - math.cos(outer))
    middle = (H - band) / 2 - drop / 2 + 20
    for i, poster in reversed(list(enumerate(posters))):  # the first film on top
        angle = -spread / 2 + spread * i / (n - 1)
        turned = _card(poster, w, w * 3 // 2).rotate(-angle, Image.Resampling.BICUBIC, expand=True)
        x = W / 2 + math.sin(math.radians(angle)) * reach
        y = middle + (1 - math.cos(math.radians(angle))) * reach
        img.paste(turned, (round(x - turned.width / 2), round(y - turned.height / 2)), turned)
    img.paste(Image.new("RGB", (W, band), back), (0, H - band))
    _write(img, (0, H - band, W, H), title, note)
    return img


def wall(posters: list[Image.Image], title: str, note: str) -> Image.Image:
    back, band, gap = tone(posters), 290, 18
    n = len(posters)
    w = 330 if n < 10 else 270
    h = w * 3 // 2
    columns, rows = 2200 // (w + gap) + 1, 2400 // (h + gap) + 1
    sheet = Image.new("RGB", (columns * (w + gap), rows * (h + gap)), back)
    small = [_filled(p, w, h) for p in posters]
    step = next(s for s in (3, 2, 5, 1) if math.gcd(s, n) == 1 or s == 1)
    for c in range(columns):
        for r in range(-1, rows):
            y = r * (h + gap) + (h + gap) // 2 * (c % 2)
            sheet.paste(small[(r + 1 + c * step) % n], (c * (w + gap), y))
    turned = sheet.rotate(12, Image.Resampling.BICUBIC, fillcolor=back)
    x, y = (turned.width - W) // 2, (turned.height - H) // 2
    img = turned.crop((x, y, x + W, y + H))
    img.paste(Image.new("RGB", (W, band), back), (0, H - band))
    _write(img, (0, H - band, W, H), title, note)
    return img


def backdrop(pictures: list[Image.Image]) -> Image.Image:
    """The wide picture players put behind a movie's page."""
    return _slanted(pictures, 1920, 1080, tone(pictures), 0.75)


def jpeg(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()


MAKE: dict[str, Callable[[list[Image.Image], str, str], Image.Image]] = {
    "slices": slices, "grid": grid, "fan": fan, "wall": wall}
