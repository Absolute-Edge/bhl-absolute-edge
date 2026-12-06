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
    const st = ROAD_BAD[d.stan], line = ODCINKI[d.odcinek];
    if (!st || !line) continue;
    const pts = line.map(([la, lo]) => toMap(la, lo));
    svgLine(svg, pts, { stroke: st.color, 'stroke-width': 3, 'stroke-dasharray': st.dash, opacity: 0.9 }, `${d.odcinek}: ${d.stan}`);
    const mid = pts[Math.floor(pts.length / 2)];
    pins.append(h('span', { class: `road-x ${d.stan}`, style: `left:${mid.x / 10}%;top:${mid.y / 6}%`, title: `${d.odcinek} ${d.stan}` },
      d.stan === 'zablokowana' ? '×' : '!', h('small', {}, `${d.odcinek} ${d.stan}`)));
  }
}

// Patrol zatwierdzony w Air (#184): narzędzie zaproponuj_trase_patrolu zapisuje po „Wyślij patrol” zdarzenie
// plan/trasa_patrolu z kartami tras (te same pola co snapshot.trasy, z odcinkami). Czytamy najnowsze przy każdej
// zmianie migawki. Nowy patrol z Air od razu podświetla się na mapie, nawet przy wyłączonej warstwie tras.
const air = { id: null, plan: null, seen: false };

async function loadAirPatrol() {
  try {
    const r = await fetch(`${API}/api/zdarzenia?typ=plan&temat=trasa_patrolu&n=1`, { cache: 'no-store' });
    if (!r.ok) return;
    const e = (await r.json()).zdarzenia?.[0], v = e?.value;
    const plan = v && v.status === 'approved' && Array.isArray(v.trasy) && v.trasy.length ? { ...v, event_id: e.id } : null;
    // Podświetl nowy patrol: zatwierdzony przy otwartym dashboardzie albo w ciągu ostatnich 3 h przed otwarciem.
    const recent = plan && Date.now() - new Date(plan.zatwierdzono || 0) < 3 * 3600e3;
    const fresh = plan && plan.id !== air.id && (air.seen || recent);
    Object.assign(air, { plan, id: plan?.id ?? null, seen: true });
    if (fresh) state.route = plan.trasy[0].pojazd;
  } catch { /* bez API zostaje to, co było */ }
}

// Trasy do pokazania: z planu w migawce, a patrol zatwierdzony w Air zastępuje propozycję tego samego pojazdu.
function allRoutes(s) {
  const p = air.plan;
  const fromAir = (p?.trasy || []).map((t) => ({ ...t, air: { id: p.id, operator: p.operator, zatwierdzono: p.zatwierdzono, event_id: p.event_id } }));
  const taken = new Set(fromAir.map((t) => t.pojazd));
  return [...(s.trasy || []).filter((t) => !taken.has(t.pojazd)), ...fromAir];
}

// Wywoływane z renderMap (teraz.js) po liniach powiązań, przed pinezkami.
function drawRoutes(svg, pins, s, P, pos, onMap) {
  if (onMap && LAYERS.drogi) drawBadRoads(svg, pins, s);
  const trasy = allRoutes(s);
  if (state.route && !trasy.some((t) => t.pojazd === state.route)) state.route = null;
  for (const t of trasy) {
    if (state.route !== t.pojazd && !LAYERS[isPatrol(t) ? 'patrol' : 'pojazd']) continue; // warstwy.js
    const { pts, stops, base } = routeGeometry(t, s, P, pos, onMap);
    if (pts.length < 2) continue;
    const st = ROUTE[isPatrol(t) ? 'patrol' : 'pojazd'], dim = state.route && state.route !== t.pojazd;
    const bold = state.route === t.pojazd ? 1.5 : 0;
    const name = `${routeName(t)}: wyjazd ${hhmm(t.wyjazd)}, ${t.czas_min} min`;
    svgLine(svg, pts, { stroke: '#fff', 'stroke-width': st.width + bold + 3, opacity: dim ? 0.15 : 0.9 });
    svgLine(svg, pts, { stroke: st.color, 'stroke-width': st.width + bold, 'stroke-dasharray': st.dash, opacity: dim ? 0.25 : 1 }, name);
    if (dim) continue;
    const g = geoNode(t.baza);
    if (base && g?.skrot && !P[t.baza] && !(LAYERS.sluzby && (s.sluzby || []).some((r) => r.id === t.baza))) { // bazę służby rysuje drawServices
      pins.append(h('span', { class: 'route-base', style: `left:${base.x / 10}%;top:${base.y / 6}%;--c:${st.color}`, title: g.nazwa }, g.skrot));
    }
    for (const p of stops) {
      pins.append(h('span', { class: 'route-stop', style: `left:${p.x / 10}%;top:${p.y / 6}%;--c:${st.color}`, title: `${routeName(t)}, przystanek ${p.n}: ${p.co || ''}` },
        h('b', {}, String(p.n)), h('small', {}, hhmm(p.czas))));
    }
  }
  if (state.route) {
    const t = trasy.find((x) => x.pojazd === state.route);
    pins.append(h('button', { class: 'route-chip', onclick: () => { state.route = null; renderMap(); } }, `${t.air ? 'Zatwierdzony w Air: ' : 'Trasa: '}${routeName(t)} · zamknij ✕`));
  }
}

// Misja › „Pokaż na mapie”: podświetla jedną trasę i przechodzi na mapę.
function showRoute(t) {
  state.route = t.pojazd;
  location.hash = 'mapa';
  renderMap();
}
