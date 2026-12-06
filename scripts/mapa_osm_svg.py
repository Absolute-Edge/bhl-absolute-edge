"""Mapa zwykła gminy Chełm (data/mapy/chelm/osm.svg) z danych OpenStreetMap, bez punktów (#173).

Wejście: JSON z Overpass API (`out geom`) dla bboxa (51.013755, 23.291016, 51.289406, 23.642578): highway (motorway…track),
railway=rail, waterway (river|stream|canal|ditch), natural=water|wood|wetland, landuse (forest|residential|industrial|
farmyard|meadow|cemetery), node place (city…hamlet) i relation 2654076 (granica gminy). Budynki pominięte (przy tej skali ~1 px).
Zasięg EPSG:3857 jest ten sam co ortofotomapy `satelita.jpg` (WMS GUGiK PZGIK/ORTO/StandardResolution, LAYERS=Raster,
CRS=EPSG:3857, BBOX jak MINX…MAXY niżej, 2048×2560, image/jpeg), więc warstwy się pokrywają.

Użycie: python scripts/mapa_osm_svg.py overpass.json data/mapy/chelm/osm.svg
"""
import json
import math
import sys
from html import escape
from pathlib import Path

src, dest = Path(sys.argv[1]), Path(sys.argv[2])
W_PX, H_PX = 2048, 2560
MINX, MINY, MAXX, MAXY = 2592743.999, 6623727.123, 2631879.758, 6672646.821
R = 6378137.0


def px(lon, lat):
    mx = math.radians(lon) * R
    my = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
    return (mx - MINX) / (MAXX - MINX) * W_PX, (MAXY - my) / (MAXY - MINY) * H_PX


def path(geom, close=False):
    pts, last = [], None
    for g in geom:
        x, y = px(g["lon"], g["lat"])
        p = (round(x, 1), round(y, 1))
        if p != last:
            pts.append(p)
            last = p
    if len(pts) < 2:
        return ""
    d = "M" + " L".join(f"{x} {y}" for x, y in pts)
    return d + ("Z" if close else "")


AREA = {  # kolejność rysowania: od spodu
    "meadow": "#cdebb0", "farmyard": "#f5dcba", "residential": "#e0dfdf", "industrial": "#ebdbe8",
    "cemetery": "#aacbaf", "wetland": "#d6e5d6", "forest": "#add19e", "wood": "#add19e", "water": "#aad3df",
}
ROAD = {  # (szerokość, kolor wypełnienia, obwódka)
    "track": (1.2, "#ac8327", None), "service": (1.4, "#ffffff", "#c8c3bb"),
    "residential": (2.2, "#ffffff", "#c8c3bb"), "living_street": (2.2, "#ffffff", "#c8c3bb"),
    "unclassified": (2.4, "#ffffff", "#c8c3bb"), "tertiary": (3.2, "#ffffff", "#b5ab8c"),
    "secondary": (4.2, "#f7fabf", "#a5a26b"), "primary": (5.0, "#fcd6a4", "#b08a52"),
    "trunk": (6.0, "#f9b29c", "#b56a55"), "motorway": (6.5, "#e892a2", "#b0606f"),
}
WATERWAY = {"ditch": 0.8, "stream": 1.4, "canal": 2.5, "river": 4.0}

data = json.loads(src.read_text(encoding="utf-8"))["elements"]
areas = {k: [] for k in AREA}
roads = {k: [] for k in ROAD}
waters, rails, places, boundary = [], [], [], []

for e in data:
    t = e.get("tags", {})
    if e["type"] == "node":
        if t.get("place") and t.get("name"):
            x, y = px(e["lon"], e["lat"])
            if 0 <= x <= W_PX and 0 <= y <= H_PX:
                places.append((t["place"], t["name"], x, y))
        continue
    if e["type"] == "relation":
        members = [m for m in e.get("members", []) if m.get("type") == "way" and m.get("geometry")]
        if t.get("boundary") == "administrative":
            boundary += [path(m["geometry"]) for m in members if m.get("role") == "outer"]
        elif t.get("natural") == "water":
            areas["water"] += [path(m["geometry"], True) for m in members if m.get("role") == "outer"]
        continue
    geom = e.get("geometry") or []
    if "highway" in t and t["highway"] in ROAD:
        roads[t["highway"]].append(path(geom))
    elif t.get("railway") == "rail":
        rails.append(path(geom))
    elif t.get("waterway") in WATERWAY:
        waters.append((WATERWAY[t["waterway"]], path(geom)))
    else:
        kind = t.get("landuse") or t.get("natural")
        if kind in areas and len(geom) > 2:
            areas[kind].append(path(geom, True))

out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W_PX} {H_PX}" width="{W_PX}" height="{H_PX}">',
       f'<!-- Gmina Chełm, podkład z danych OpenStreetMap (ODbL, © OpenStreetMap contributors). Zasięg EPSG:3857 {MINX},{MINY},{MAXX},{MAXY}; bez punktów. -->',
       '<rect width="100%" height="100%" fill="#f2efe9"/>']
for kind, color in AREA.items():
    ds = [d for d in areas[kind] if d]
    if ds:
        out.append(f'<path fill="{color}" fill-rule="evenodd" d="{" ".join(ds)}"/>')
for w in sorted({w for w, _ in waters}):
    ds = [d for ww, d in waters if ww == w and d]
    out.append(f'<path fill="none" stroke="#aad3df" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" d="{" ".join(ds)}"/>')
order = list(ROAD)
for k in order:  # obwódki pod spodem, od najmniejszych
    w, _, casing = ROAD[k]
    ds = [d for d in roads[k] if d]
    if casing and ds:
        out.append(f'<path fill="none" stroke="{casing}" stroke-width="{w + 1.6}" stroke-linecap="round" stroke-linejoin="round" d="{" ".join(ds)}"/>')
for k in order:
    w, fill, casing = ROAD[k]
    ds = [d for d in roads[k] if d]
    if ds:
        dash = ' stroke-dasharray="4 3"' if k == "track" else ""
        out.append(f'<path fill="none" stroke="{fill}" stroke-width="{w}"{dash} stroke-linecap="round" stroke-linejoin="round" d="{" ".join(ds)}"/>')
if rails:
    d = " ".join(r for r in rails if r)
    out.append(f'<path fill="none" stroke="#707070" stroke-width="3" d="{d}"/>')
    out.append(f'<path fill="none" stroke="#ffffff" stroke-width="1.6" stroke-dasharray="8 8" d="{d}"/>')
if boundary:
    out.append(f'<path fill="none" stroke="#7a2e8e" stroke-width="4" stroke-dasharray="14 6 3 6" opacity=".8" d="{" ".join(b for b in boundary if b)}"/>')
SIZE = {"city": (34, 700), "town": (24, 700), "village": (15, 600), "suburb": (13, 500), "hamlet": (11, 400)}
COLOR = {"city": "#222", "town": "#222", "village": "#333", "suburb": "#555", "hamlet": "#666"}
out.append('<g font-family="Segoe UI, system-ui, sans-serif" text-anchor="middle" paint-order="stroke" stroke="#f2efe9" stroke-width="3.5" stroke-linejoin="round">')
for kind, name, x, y in sorted(places, key=lambda p: -SIZE.get(p[0], (10, 400))[0]):
    size, weight = SIZE.get(kind, (10, 400))
    out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{COLOR.get(kind, "#666")}">{escape(name)}</text>')
out.append("</g>")
out.append(f'<text x="{W_PX - 8}" y="{H_PX - 8}" text-anchor="end" font-family="Segoe UI, sans-serif" font-size="14" fill="#444" paint-order="stroke" stroke="#fff" stroke-width="3">© OpenStreetMap contributors (ODbL)</text>')
out.append("</svg>")
dest.write_text("\n".join(out) + "\n", encoding="utf-8")
print(dest, dest.stat().st_size, {k: len(v) for k, v in roads.items()}, len(places), len(boundary))
