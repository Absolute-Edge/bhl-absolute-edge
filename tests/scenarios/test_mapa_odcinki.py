"""ui/js/mapa_odcinki.js (#179): każdy odcinek z drogi.xlsx ma linię po ulicach od `od` do `do`."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("mapa_odcinki", ROOT / "scripts" / "mapa_odcinki.py")
odc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(odc)


def _lines() -> dict[str, list[list[float]]]:
    text = (ROOT / "ui" / "js" / "mapa_odcinki.js").read_text(encoding="utf-8")
    return json.loads(text.split("const ODCINKI = ", 1)[1].rstrip().rstrip(";"))


def test_every_road_segment_has_a_line_between_its_ends():
    lines, pts = _lines(), odc.points()
    for code, a, b in odc.segments():
        line = lines[code]
        assert len(line) >= 2, code
        assert odc.dist(tuple(line[0]), pts[a]) < 5 and odc.dist(tuple(line[-1]), pts[b]) < 5, code


def test_detour_is_longer_than_blocked_road():
    lines = _lines()
    km = {c: sum(odc.dist(tuple(p), tuple(q)) for p, q in zip(lines[c], lines[c][1:])) for c in ("D-7", "D-12")}
    assert km["D-7"] > 1.5 * km["D-12"]  # D-7 to objazd zablokowanej D-12 (37 min zamiast 12)
