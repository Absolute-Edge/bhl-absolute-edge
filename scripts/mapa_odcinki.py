"""Odcinki dróg scenariusza po prawdziwych ulicach gminy Chełm (#179): ui/js/mapa_odcinki.js dla mapy dashboardu.

Dla każdego odcinka z data/gmina_v2/drogi.xlsx (od, do, odcinek) szuka najkrótszej drogi po sieci dróg OpenStreetMap
między końcami. Końce to placówki (BASEMAP.punkty) i węzły bez pinezki (BASEMAP.wezly) z ui/js/mapa_chelm.js; każdy
koniec przyciąga do najbliższego węzła drogi. Koszt to długość razy kara za klasę drogi, więc trasa woli drogi
główne. VIA wymusza objazd tam, gdzie scenariusz ma dwa odcinki między tymi samymi węzłami (D-7 obok D-12).
Linia jest upraszczana (Douglas-Peucker ~10 m). Czasy przejazdu zostają ze scenariusza (czas_min), są ćwiczeniowe.

    uv run python scripts/mapa_odcinki.py                    # pobiera drogi z Overpass API
    uv run python scripts/mapa_odcinki.py --osm drogi.json   # albo z zapisanej odpowiedzi Overpass (out geom)

Dane: © OpenStreetMap contributors (ODbL).
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import urllib.parse
import urllib.request
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
MAPA = ROOT / "ui" / "js" / "mapa_chelm.js"
DROGI = ROOT / "data" / "gmina_v2" / "drogi.xlsx"
OUT = ROOT / "ui" / "js" / "mapa_odcinki.js"
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
CLASSES = "trunk|primary|secondary|tertiary|unclassified|residential|living_street|service|track"
# Kara za klasę drogi (mnożnik długości): trasa woli drogi główne, ale dojedzie osiedlową do placówki.
PENALTY = {"trunk": 1.0, "primary": 1.0, "secondary": 1.1, "tertiary": 1.2, "unclassified": 1.4, "residential": 1.6,
           "living_street": 2.0, "service": 3.0, "track": 6.0}
# Objazd: D-7 to dłuższa droga do szpitala (37 min) obok zablokowanej D-12 (12 min), więc jedzie przez północ miasta.
VIA = {"D-7": (51.1655, 23.4930)}
EPS_DEG = 0.0001  # ~10 m


def points() -> dict[str, tuple[float, float]]:
    text = MAPA.read_text(encoding="utf-8")
    pat = re.compile(r"'?([\w-]+)'?\s*:\s*\{[^{}]*?\blat:\s*([\d.]+),\s*lon:\s*([\d.]+)")
    return {m[1]: (float(m[2]), float(m[3])) for m in pat.finditer(text)}


def segments() -> list[tuple[str, str, str]]:
    ws = load_workbook(DROGI, read_only=True).active
    rows = ws.iter_rows(values_only=True)
    head = [str(c) for c in next(rows)]
    i_od, i_do, i_odc = head.index("od"), head.index("do"), head.index("odcinek")
    return [(r[i_odc], r[i_od], r[i_do]) for r in rows if r[i_odc]]


def fetch(bbox: tuple[float, float, float, float]) -> dict:
    s, w, n, e = bbox
    q = f'[out:json][timeout:180];way["highway"~"^({CLASSES})$"]["access"!~"private|no"]({s},{w},{n},{e});out geom;'
    err = None
    for url in OVERPASS:  # drugi serwer, gdy pierwszy jest przeciążony (502/504)
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": "golab-demo"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                return json.loads(r.read())
        except (OSError, ValueError) as e:  # błąd sieci albo odpowiedź HTML zamiast JSON
            err = e
            print(f"{url}: {e}")
    raise SystemExit(f"Overpass niedostępny: {err}")


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((a[0] - b[0]) * 111_320, (a[1] - b[1]) * 111_320 * k)


def graph(osm: dict):
    coord: dict[int, tuple[float, float]] = {}
    adj: dict[int, list[tuple[int, float]]] = {}
    for el in osm["elements"]:
        if el.get("type") != "way" or "nodes" not in el or "geometry" not in el:
            continue
        pen = PENALTY.get(el.get("tags", {}).get("highway"))
        if pen is None:
            continue
        ids, geo = el["nodes"], el["geometry"]
        for nid, g in zip(ids, geo):
            if g:
                coord[nid] = (g["lat"], g["lon"])
        for a, b in zip(ids, ids[1:]):
            if a in coord and b in coord:
                c = dist(coord[a], coord[b]) * pen
                adj.setdefault(a, []).append((b, c))
                adj.setdefault(b, []).append((a, c))
    return coord, adj


def nearest(coord, adj, p) -> int:
    return min((n for n in adj), key=lambda n: dist(coord[n], p))


def dijkstra(adj, a: int, b: int) -> list[int]:
    best, prev, todo = {a: 0.0}, {}, [(0.0, a)]
    while todo:
        d, n = heapq.heappop(todo)
        if n == b:
            break
        if d > best[n]:
            continue
        for m, c in adj[n]:
            if d + c < best.get(m, math.inf):
                best[m], prev[m] = d + c, n
                heapq.heappush(todo, (d + c, m))
    if b not in best:
        raise SystemExit("brak połączenia w sieci dróg")
    path = [b]
    while path[-1] != a:
        path.append(prev[path[-1]])
    return path[::-1]


def simplify(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(pts) < 3:
        return pts
    (y0, x0), (y1, x1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    norm = math.hypot(dx, dy) or 1e-12
    i, dmax = 0, 0.0
    for k, (y, x) in enumerate(pts[1:-1], 1):
        d = abs(dy * (x - x0) - dx * (y - y0)) / norm
        if d > dmax:
            i, dmax = k, d
    if dmax <= EPS_DEG:
        return [pts[0], pts[-1]]
    return simplify(pts[: i + 1])[:-1] + simplify(pts[i:])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--osm", type=Path, help="zapisana odpowiedź Overpass (out geom) zamiast pobierania")
    args = ap.parse_args()
    pts, segs = points(), segments()
    missing = sorted({x for _, a, b in segs for x in (a, b)} - set(pts))
    if missing:
        raise SystemExit(f"bez współrzędnych w {MAPA.name}: {', '.join(missing)}")
    lats = [p[0] for p in pts.values()] + [v[0] for v in VIA.values()]
    lons = [p[1] for p in pts.values()] + [v[1] for v in VIA.values()]
    bbox = (min(lats) - 0.01, min(lons) - 0.015, max(lats) + 0.01, max(lons) + 0.015)
    osm = json.loads(args.osm.read_text(encoding="utf-8")) if args.osm else fetch(bbox)
    coord, adj = graph(osm)
    snap = {k: nearest(coord, adj, p) for k, p in pts.items()}
    out = {}
    for odc, a, b in segs:
        stops = [snap[a], *(nearest(coord, adj, v) for v in ([VIA[odc]] if odc in VIA else [])), snap[b]]
        path = [stops[0]]
        for x, y in zip(stops, stops[1:]):
            path += dijkstra(adj, x, y)[1:]
        line = [pts[a], *(coord[n] for n in path), pts[b]]
        out[odc] = [[round(la, 5), round(lo, 5)] for la, lo in simplify(line)]
        km = sum(dist(p, q) for p, q in zip(line, line[1:])) / 1000
        print(f"{odc}: {a} → {b}, {km:.1f} km, {len(out[odc])} punktów")
    body = json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace('],"', '],\n  "')
    OUT.write_text(
        "'use strict';\n"
        "// Odcinki dróg scenariusza (data/gmina_v2/drogi.xlsx) po prawdziwych ulicach gminy Chełm: [lat, lon] od `od` do `do`.\n"
        "// Generuje scripts/mapa_odcinki.py z sieci dróg OpenStreetMap (© OpenStreetMap contributors, ODbL). Nie edytować ręcznie.\n"
        f"const ODCINKI = {body};\n",
        encoding="utf-8",
    )
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
