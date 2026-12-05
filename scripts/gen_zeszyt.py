# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow==12.3.0"]
# ///
"""Generuje syntetyczne zdjęcia zeszytu agregatu AGR-DPS oraz wzorcowy JSON dla OCR.

Wszystko jest fikcyjne. Trzy „zdjęcia” strony „Dziennik agregatu”: czysta kartka, zła kartka
(obrót, nierówne oświetlenie, szum, rozmycie) z tych samych wpisów i wcześniejsza kartka z próbnymi uruchomieniami (poprawka i kleks).
Obok leży oczekiwane.json z prawdą wzorcową. Uwagi nie trafiają do JSON-a.

Uruchomienie:  uv run scripts/gen_zeszyt.py [--out <katalog>]

Skrypt nie używa sieci, bieżącej daty ani globalnego random. Stały seed plus numer strony daje
pliki identyczne bajt w bajt przy każdym uruchomieniu.
"""

from __future__ import annotations

import argparse
import functools
import json
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

SEED = 20261205
W, H = 1100, 780
PAPER = (245, 240, 225)
PRINT = (40, 40, 40)
INK = (25, 45, 140)
RULE = (196, 210, 232)
MARGIN = (200, 70, 70)
DARK = (60, 55, 50)
REPO = Path(__file__).resolve().parents[1]
OUT_DIR = Path("data/dps/zeszyt_agregatu")

COLS = [40, 230, 370, 530, 740, 1060]  # granice kolumn tabeli
HEADERS = ["Data", "Godzina", "Paliwo [l]", "Wpisał", "Uwagi"]
TABLE_TOP, HEAD_H, ROW_H, BODY_ROWS = 140, 50, 64, 8
BODY_TOP = TABLE_TOP + HEAD_H

# Wiersz: (data, godzina, paliwo, wpisał, uwagi). Paliwo: tekst, ("popr", stare, nowe)
# albo ("nieczytelne", wartość) przykryta plamą atramentu.
ROWS_BLACKOUT = [
    ("04.12.2026", "16:00", "60", "K. Wrona", "start, pełny"),
    ("04.12.2026", "20:00", "48", "M. Sikora", ""),
    ("05.12.2026", "00:00", "36", "M. Sikora", ""),
    ("05.12.2026", "03:00", "27", "A. Zięba", ""),
    ("05.12.2026", "06:00", "18", "A. Zięba", ""),
]
ROWS_PROBY = [
    ("02.11.2026", "10:00", "60", "K. Wrona", "dolano do pełna"),
    ("02.11.2026", "10:30", "58,5", "K. Wrona", "próba 30 min"),
    ("16.11.2026", "10:30", ("popr", "56", "57"), "M. Sikora", "próba 30 min"),
    ("30.11.2026", "10:30", ("nieczytelne", "55,5"), "A. Zięba", "próba 30 min"),
]
# (plik, wiersze, indeks strony do seeda, czy zła kopia)
PAGES = [
    ("kartka1.png", ROWS_BLACKOUT, 0, False),
    ("kartka2.png", ROWS_BLACKOUT, 1, True),
    ("kartka3.png", ROWS_PROBY, 2, False),
]


@functools.cache
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(name, size)
    except OSError as exc:
        raise SystemExit(f"Brak czcionki DejaVu (pakiet fonts-dejavu): {name}") from exc


def _printed(d: ImageDraw.ImageDraw) -> None:
    for y in range(0, H, 32):
        d.line([(0, y), (W, y)], fill=RULE, width=1)
    d.line([(28, 0), (28, H)], fill=MARGIN, width=2)
    d.text((40, 28), "Dziennik agregatu", font=_font("DejaVuSans.ttf", 34), fill=PRINT,
           stroke_width=1, stroke_fill=PRINT)
    d.text((40, 88), "Agregat: AGR-DPS     Obiekt: DPS Leśna     Zbiornik: 60 l",
           font=_font("DejaVuSans.ttf", 20), fill=PRINT)
    head_font = _font("DejaVuSans.ttf", 20)
    bottom = BODY_TOP + BODY_ROWS * ROW_H
    for y in [TABLE_TOP, BODY_TOP] + [BODY_TOP + k * ROW_H for k in range(1, BODY_ROWS + 1)]:
        d.line([(COLS[0], y), (COLS[-1], y)], fill=PRINT, width=2)
    for x in COLS:
        d.line([(x, TABLE_TOP), (x, bottom)], fill=PRINT, width=2)
    for x, label in zip(COLS, HEADERS):
        d.text((x + 10, (TABLE_TOP + BODY_TOP) // 2), label, font=head_font, fill=PRINT, anchor="lm")


def _hand(d: ImageDraw.ImageDraw, x: float, yc: int, text: str, rng: random.Random) -> float:
    """Pisze tekst znak po znaku z drżeniem; zwraca x po ostatnim znaku."""
    for ch in text:
        font = _font("DejaVuSans-Oblique.ttf", rng.randint(27, 29))
        d.text((round(x), yc + rng.randint(-2, 2)), ch, font=font, fill=INK, anchor="lm")
        x += d.textlength(ch, font=font) + rng.randint(0, 2)
    return x


def _strike(d: ImageDraw.ImageDraw, x0: float, x1: float, yc: int) -> None:
    d.line([(x0 - 4, yc + 14), (x1 + 4, yc - 14)], fill=INK, width=3)
    d.line([(x0 - 4, yc - 6), (x1 + 4, yc + 10)], fill=INK, width=3)


def _blot(d: ImageDraw.ImageDraw, x0: float, x1: float, yc: int, rng: random.Random) -> None:
    left, right, top, bot = x0 - 6, x1 + 6, yc - 16, yc + 16  # plama nie wychodzi z komórki
    for _ in range(10):
        cx, cy = rng.uniform(left, right), rng.uniform(top, bot)
        rx, ry = rng.randint(8, 16), rng.randint(7, 12)
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=INK)
    for _ in range(3):
        pts = [(rng.uniform(left, right), rng.uniform(top, bot)) for _ in range(3)]
        d.line(pts, fill=INK, width=6, joint="curve")


def _paliwo(d: ImageDraw.ImageDraw, x: float, yc: int, value, rng: random.Random) -> None:
    if isinstance(value, str):
        _hand(d, x, yc, value, rng)
        return
    kind, *vals = value
    if kind == "popr":
        end = _hand(d, x, yc, vals[0], rng)
        _strike(d, x, end, yc)
        _hand(d, end + 12, yc, vals[1], rng)
    else:  # nieczytelne
        end = _hand(d, x, yc, vals[0], rng)
        _blot(d, x, end, yc, rng)


def _draw_page(rows: list[tuple], rng: random.Random) -> Image.Image:
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    _printed(d)
    for i, (data, godzina, paliwo, wpisal, uwagi) in enumerate(rows):
        yc = BODY_TOP + i * ROW_H + ROW_H // 2
        _hand(d, COLS[0] + 10, yc, data, rng)
        _hand(d, COLS[1] + 10, yc, godzina, rng)
        _paliwo(d, COLS[2] + 10, yc, paliwo, rng)
        _hand(d, COLS[3] + 10, yc, wpisal, rng)
        if uwagi:
            _hand(d, COLS[4] + 10, yc, uwagi, rng)
    return img


def _ramp(w: int, h: int, vertical: bool) -> Image.Image:
    grad = Image.linear_gradient("L")  # czarny u góry, biały na dole
    if not vertical:
        grad = grad.rotate(90, expand=True)  # czarny z lewej
    return grad.resize((w, h))


def _degrade(img: Image.Image, rng: random.Random) -> Image.Image:
    img = img.rotate(4, resample=Image.BICUBIC, expand=True, fillcolor=DARK)
    w, h = img.size
    t = Image.blend(_ramp(w, h, True), _ramp(w, h, False), 0.5)  # 0 w lewym górnym rogu
    shade = t.point(lambda v: 255 - round(115 * v / 255))  # 255 -> 140
    img = ImageChops.multiply(img, Image.merge("RGB", (shade,) * 3))
    noise = Image.frombytes("L", (w, h), rng.randbytes(w * h))
    img = Image.blend(img, Image.merge("RGB", (noise,) * 3), 0.06)
    img = img.filter(ImageFilter.GaussianBlur(1)).convert("L")
    # Szum słabo się kompresuje: skala szarości i 80% rozdzielczości trzymają PNG poniżej 300 KB.
    return img.resize((round(w * 0.8), round(h * 0.8)), Image.LANCZOS)


def _render(rows: list[tuple], page_index: int, degraded: bool) -> Image.Image:
    rng = random.Random(SEED + page_index)
    img = _draw_page(rows, rng)
    if degraded:
        return _degrade(img, rng)
    return img.filter(ImageFilter.GaussianBlur(0.5))


def _litry(value) -> float | None:
    if isinstance(value, str):
        return float(value.replace(",", "."))
    kind, *vals = value
    if kind == "popr":
        return float(vals[1].replace(",", "."))
    return None  # nieczytelne


def _expected(rows: list[tuple]) -> list[dict]:
    out = []
    for data, godzina, paliwo, wpisal, _uwagi in rows:
        dd, mm, yyyy = data.split(".")
        out.append({
            "data": f"{yyyy}-{mm}-{dd}",
            "godzina": godzina,
            "paliwo_litry": _litry(paliwo),
            "wpisal": wpisal,
            "pewnosc": None,
        })
    return out


def generate(out_dir: Path = REPO) -> list[Path]:
    target = out_dir / OUT_DIR
    target.mkdir(parents=True, exist_ok=True)
    written = []
    truth = {}
    for name, rows, index, degraded in PAGES:
        path = target / name
        _render(rows, index, degraded).save(path, optimize=True)
        written.append(path)
        truth[name] = {"agregat_id": "AGR-DPS", "wiersze": _expected(rows)}
    json_path = target / "oczekiwane.json"
    json_path.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    written.append(json_path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO, help="katalog bazowy (domyślnie korzeń repo)")
    args = parser.parse_args()
    for path in generate(args.out):
        print(path)


if __name__ == "__main__":
    main()
