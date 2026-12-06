'use strict';
// Trasy patroli i pojazdów na mapie (#179). Trasę liczy kod (logistics/routes.py, snapshot.trasy):
// baza → przystanki (każdy z odcinkami `przez`) → powrót. Na podkładzie Chełm linia jedzie po prawdziwych ulicach
// (ODCINKI z mapa_odcinki.js, kierunek odcinka z snapshot.drogi albo z `odcinki` karty trasy); bez podkładu
// to linie proste między pinezkami. Drogi zablokowane i ograniczone są czerwone, żeby było widać, czemu trasa
// jedzie objazdem. Numery przystanków i znacznik bazy to HTML nad mapą, więc tekst się nie rozciąga.

const ROUTE = {
  patrol: { color: '#c2185b', width: 4, dash: '' },
  pojazd: { color: '#1a3c8f', width: 3.5, dash: '10 6' },
};
const ROAD_BAD = { zablokowana: { color: '#d50000', dash: '6 5' }, ograniczona: { color: '#ff8f00', dash: '6 5' } };

// Warstwy mapy włączane przyciskami nad mapą (zapamiętane w przeglądarce). Domyślnie trasy tak, sieć powiązań nie.
const LAYERS = { powiazania: false, trasy: true, ...JSON.parse(localStorage.getItem('golab-mapa-warstwy') || '{}') };

const isPatrol = (t) => String(t.pojazd || '').startsWith('patrol');
const geoNode = (id) => (typeof BASEMAP === 'undefined' ? null : BASEMAP.punkty[id] || BASEMAP.wezly?.[id] || null);

function routeName(t) {
  if (!isPatrol(t)) return t.pojazd;
  return `Patrol ${geoNode(t.baza)?.skrot || t.baza}`;
}

// Odcinki jednego dojazdu w kolejności jazdy, z kierunkiem: z karty trasy (`odcinki`) albo z snapshot.drogi.
function legSegments(from, step, roads) {
  if (Array.isArray(step.odcinki) && step.odcinki.length) return step.odcinki;
  let cur = from;
  return (step.przez || []).map((code) => {
    const r = roads[code] || { od: cur, do: null };
    const seg = r.od === cur ? { odcinek: code, od: r.od, do: r.do } : { odcinek: code, od: r.do, do: r.od };
    cur = seg.do;
    return seg;
  });
}

// Punkty trasy w jednostkach mapy (1000×600) i przystanki do podpisania.
function routeGeometry(t, s, P, pos, onMap) {
  const roads = Object.fromEntries((s.drogi || []).map((d) => [d.odcinek, d]));
  const at = (id) => {
    if (onMap) { const g = geoNode(id); return g ? toMap(g.lat, g.lon) : null; }
    return pos[owner(id, P)] || null;
  };
  const pts = [], stops = [];
  const push = (p) => p && pts.push(p);
  const leg = (from, step, to) => {
    const segs = onMap && typeof ODCINKI !== 'undefined' ? legSegments(from, step, roads) : [];
    if (!segs.length || segs.some((g) => !ODCINKI[g.odcinek])) { push(at(from)); push(at(to)); return; }
    for (const g of segs) {
      const line = ODCINKI[g.odcinek], forward = (roads[g.odcinek]?.od ?? g.od) === g.od;
      for (const [la, lo] of forward ? line : [...line].reverse()) push(toMap(la, lo));
    }
  };
  let cur = t.baza;
  (t.przystanki || []).forEach((p, i) => {
    leg(cur, p, p.node);
    const xy = at(p.node);
    if (xy) stops.push({ ...xy, n: i + 1, czas: p.przyjazd, node: p.node, co: p.co });
    cur = p.node;
  });
  if (t.powrot) leg(cur, t.powrot, t.powrot.node);
  return { pts, stops, base: at(t.baza) };
}

function svgLine(svg, pts, attrs, title) {
  const NS = 'http://www.w3.org/2000/svg', pl = document.createElementNS(NS, 'polyline');
  pl.setAttribute('points', pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '));
  pl.setAttribute('fill', 'none');
  pl.setAttribute('stroke-linecap', 'round');
  pl.setAttribute('stroke-linejoin', 'round');
  pl.setAttribute('vector-effect', 'non-scaling-stroke');
  for (const [k, v] of Object.entries(attrs)) if (v !== '' && v != null) pl.setAttribute(k, v);
  if (title) { const tt = document.createElementNS(NS, 'title'); tt.textContent = title; pl.append(tt); }
  svg.append(pl);
}

function drawBadRoads(svg, pins, s) {
  if (typeof ODCINKI === 'undefined') return;
  for (const d of s.drogi || []) {
    const st = d.stan === 'zablokowana' ? ROAD_BAD.zablokowana : null, line = ODCINKI[d.odcinek]; // ograniczone tylko w popupie trasy
    if (!st || !line) continue;
    const pts = line.map(([la, lo]) => toMap(la, lo));
    svgLine(svg, pts, { stroke: st.color, 'stroke-width': 3, 'stroke-dasharray': st.dash, opacity: 0.9 }, `${d.odcinek}: ${d.stan}`);
    const mid = pts[Math.floor(pts.length / 2)];
    pins.append(h('span', { class: `road-x ${d.stan}`, style: `left:${mid.x / 10}%;top:${mid.y / 6}%`, title: `${d.odcinek} ${d.stan}` },
      '×', h('small', {}, d.odcinek)));
  }
}

// Wywoływane z renderMap (teraz.js) po liniach powiązań, przed pinezkami.
function drawRoutes(svg, pins, s, P, pos, onMap) {
  const trasy = s.trasy || [];
  if (state.route && !trasy.some((t) => t.pojazd === state.route)) state.route = null;
  if (!LAYERS.trasy && !state.route) return;
  if (onMap) drawBadRoads(svg, pins, s);
  for (const t of trasy) {
    if (state.route && state.route !== t.pojazd) continue; // wybrana trasa z Misji: pozostałe znikają
    const { pts, stops, base } = routeGeometry(t, s, P, pos, onMap);
    if (pts.length < 2) continue;
    const st = ROUTE[isPatrol(t) ? 'patrol' : 'pojazd'];
    const bold = state.route === t.pojazd ? 1.5 : 0;
    const name = `${routeName(t)}: wyjazd ${hhmm(t.wyjazd)}, ${t.czas_min} min`;
    svgLine(svg, pts, { stroke: '#fff', 'stroke-width': st.width + bold + 3, opacity: 0.9 });
    svgLine(svg, pts, { stroke: st.color, 'stroke-width': st.width + bold, 'stroke-dasharray': st.dash }, name);
    const g = geoNode(t.baza);
    if (base && g?.skrot && !P[t.baza]) {
      pins.append(h('span', { class: 'route-base', style: `left:${base.x / 10}%;top:${base.y / 6}%;--c:${st.color}`, title: g.nazwa }, g.skrot));
    }
    for (const p of stops) {
      pins.append(h('span', { class: 'route-stop', style: `left:${p.x / 10}%;top:${p.y / 6}%;--c:${st.color}`, title: `${routeName(t)}, przystanek ${p.n}: ${p.co || ''}` },
        h('b', {}, String(p.n)), state.route ? h('small', {}, hhmm(p.czas)) : null));
    }
  }
  if (state.route) {
    const t = trasy.find((x) => x.pojazd === state.route);
    pins.append(h('button', { class: 'route-chip', onclick: () => { state.route = null; renderMap(); } }, `Trasa: ${routeName(t)} · pokaż wszystkie ✕`));
  }
}

// Misja › „Pokaż na mapie”: podświetla jedną trasę i przechodzi na mapę.
function showRoute(t) {
  state.route = t.pojazd;
  location.hash = 'mapa';
  renderMap();
}

// Przyciski „Powiązania” i „Trasy” nad mapą.
for (const key of Object.keys(LAYERS)) {
  const btn = document.getElementById(`lyr-${key}`);
  if (!btn) continue;
  btn.setAttribute('aria-pressed', String(LAYERS[key]));
  btn.addEventListener('click', () => {
    LAYERS[key] = !LAYERS[key];
    btn.setAttribute('aria-pressed', String(LAYERS[key]));
    localStorage.setItem('golab-mapa-warstwy', JSON.stringify(LAYERS));
    renderMap();
  });
}
