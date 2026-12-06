'use strict';
// Prawdziwa mapa pod pinezkami (#173): podkład z BASEMAP (mapa_chelm.js), przełącznik mapa/satelita, skala, zoom
// (kółko myszy, przyciski +/−, przeciąganie). Układ współrzędnych mapy zostaje ten sam co w widoku poglądowym
// (1000×600 jednostek), więc linie powiązań, trasy i popup z teraz.js działają bez zmian; zmienia się źródło
// położenia: lat/lon zamiast x/y z rejestru. Zoom zmienia wycinek podkładu, pinezki zostają tej samej wielkości.

const R_EARTH = 6378137;
const ZOOM_MAX = 6;
const geo = { layer: localStorage.getItem('golab-warstwa') === 'satelita' ? 'satelita' : 'zwykla', base: null, view: null };

function toImage(lat, lon) {
  const [minx, miny, maxx, maxy] = BASEMAP.epsg3857, [w, hgt] = BASEMAP.size;
  const mx = (lon * Math.PI / 180) * R_EARTH;
  const my = Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI / 180) / 2)) * R_EARTH;
  return { x: (mx - minx) / (maxx - minx) * w, y: (maxy - my) / (maxy - miny) * hgt };
}

// Wycinek startowy: wszystkie punkty z marginesem, w proporcji ramki mapy (1000:600).
function baseCrop() {
  if (geo.base) return geo.base;
  const pts = Object.values(BASEMAP.punkty).map((p) => toImage(p.lat, p.lon));
  const x0 = Math.min(...pts.map((p) => p.x)), x1 = Math.max(...pts.map((p) => p.x));
  const y0 = Math.min(...pts.map((p) => p.y)), y1 = Math.max(...pts.map((p) => p.y));
  let w = (x1 - x0) * 1.25, hgt = (y1 - y0) * 1.35;
  if (w / hgt > 1000 / 600) hgt = w * 0.6; else w = hgt / 0.6;
  geo.base = { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, w, h: hgt };
  return geo.base;
}

// Aktualny wycinek: środek i powiększenie względem startowego, zawsze w granicach podkładu.
function cropFor() {
  const b = baseCrop(), v = geo.view || { cx: b.cx, cy: b.cy, z: 1 }, [W, H] = BASEMAP.size;
  const zMin = Math.max(b.w / W, b.h / H);
  v.z = Math.min(ZOOM_MAX, Math.max(zMin, v.z));
  const w = b.w / v.z, hgt = b.h / v.z;
  v.cx = Math.min(Math.max(v.cx, w / 2), W - w / 2);
  v.cy = Math.min(Math.max(v.cy, hgt / 2), H - hgt / 2);
  geo.view = v;
  return { x: v.cx - w / 2, y: v.cy - hgt / 2, w, h: hgt };
}

// Punkt lat/lon w jednostkach ramki mapy (1000×600) przy bieżącym wycinku; tak samo liczy geoLayout.
function toMap(lat, lon) {
  const c = cropFor(), im = toImage(lat, lon);
  return { x: (im.x - c.x) / c.w * 1000, y: (im.y - c.y) / c.h * 600 };
}

function geoReady(P) {
  return typeof BASEMAP !== 'undefined' && Object.keys(P).some((id) => BASEMAP.punkty[id]);
}

// Prawdziwe nazwy obiektów zamiast nazw ze scenariusza: w placówkach i w każdym tekście migawki (kolejka, skutki,
// niewiedza). Identyfikatory zostają, więc powiązania i źródła ev: działają jak wcześniej.
function renameSnapshot(snap) {
  if (typeof BASEMAP === 'undefined' || !snap?.placowki) return snap;
  const pairs = [];
  for (const p of snap.placowki) {
    const pt = BASEMAP.punkty[p.id];
    if (!pt?.nazwa || p.nazwa === pt.nazwa) continue;
    if (p.nazwa) pairs.push([p.nazwa, pt.nazwa]);
    if (p.id.includes('-')) pairs.push([p.id, pt.nazwa]); // „gmina” jako słowo zostaje w tekstach
    p.nazwa_scenariusz = p.nazwa;
    p.nazwa = pt.nazwa;
  }
  pairs.sort((a, b) => b[0].length - a[0].length);
  const fix = (s) => pairs.reduce((t, [a, b]) => t.split(a).join(b), s);
  const walk = (x, key) => {
    if (typeof x === 'string') return ['id', 'node', 'od', 'do', 'nazwa_scenariusz'].includes(key) || x.startsWith('ev:') ? x : fix(x);
    if (Array.isArray(x)) return ['zrodla', 'odblokowuje', 'przyczyna', 'przez', 'event_ids'].includes(key) ? x : x.map((v) => walk(v, ''));
    if (x && typeof x === 'object') for (const k of Object.keys(x)) if (k !== 'nazwa') x[k] = walk(x[k], k);
    return x;
  };
  for (const k of ['kolejka', 'niewiedza', 'placowki', 'plan', 'trasy']) if (snap[k]) snap[k] = walk(snap[k], k);
  return snap;
}

// Położenie pinezek: prawdziwe miejsce (anchor) i pinezka odsunięta tak, żeby podpisy się nie nakładały.
// Odsunięcie liczymy raz na poziom zoomu (dla wszystkich pinezek, bez dociskania do ramki) i trzymamy je stałe
// przy przesuwaniu, więc pinezki jadą razem z mapą zamiast przeskakiwać przy każdym ruchu.
function geoLayout(P) {
  const c = cropFor(), pos = {}, anchor = {};
  for (const id of Object.keys(P)) {
    const pt = BASEMAP.punkty[id];
    if (!pt) continue;
    const im = toImage(pt.lat, pt.lon);
    anchor[id] = { x: (im.x - c.x) / c.w * 1000, y: (im.y - c.y) / c.h * 600 };
  }
  const ids = Object.keys(anchor);
  const key = `${geo.view.z.toFixed(4)}|${ids.map((id) => `${id}:${P[id].nazwa}`).join(',')}`;
  if (geo.offsets?.key !== key) geo.offsets = { key, off: spreadPins(ids, anchor, P) };
  for (const id of ids) {
    const o = geo.offsets.off[id];
    pos[id] = { x: anchor[id].x + o.dx, y: anchor[id].y + o.dy };
  }
  return { pos, anchor };
}

// Rozpychanie podpisów: szerokość w jednostkach mapy (~8 na znak pogrubionej nazwy), wysokość pinezki z podpisem ~72.
function spreadPins(ids, anchor, P) {
  const pos = Object.fromEntries(ids.map((id) => [id, { ...anchor[id] }]));
  const half = Object.fromEntries(ids.map((id) => [id, Math.max(50, (P[id].nazwa || id).length * 4 + 10)]));
  for (let it = 0; it < 120; it++) {
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const a = pos[ids[i]], b = pos[ids[j]], need = half[ids[i]] + half[ids[j]];
        const dx = b.x - a.x, dy = b.y - a.y, ox = need - Math.abs(dx), oy = 72 - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        if (ox / need < oy / 72) { const m = (dx >= 0 ? 1 : -1) * ox / 2; a.x -= m; b.x += m; }
        else { const m = (dy >= 0 ? 1 : -1) * oy / 2; a.y -= m; b.y += m; }
      }
    }
  }
  return Object.fromEntries(ids.map((id) => [id, { dx: pos[id].x - anchor[id].x, dy: pos[id].y - anchor[id].y }]));
}

function renderBasemap(on) {
  const map = $('map'), img = $('basemap');
  map.classList.toggle('geo', on);
  for (const id of ['basemap', 'basemap-detal', 'layer-btn', 'map-scale', 'map-zoom']) $(id).hidden = !on;
  if (!on) { $('map-note').textContent = 'Mapa poglądowa: układ uproszczony, odległości nie w skali'; return; }
  const c = cropFor(), [W, H] = BASEMAP.size, layer = BASEMAP.warstwy[geo.layer];
  if (img.getAttribute('src') !== layer.src) img.setAttribute('src', layer.src);
  img.className = `basemap ${geo.layer}`;
  img.style.cssText = `width:${W / c.w * 100}%;height:${H / c.h * 100}%;left:${-c.x / c.w * 100}%;top:${-c.y / c.h * 100}%`;
  renderDetail(layer.detal, c);
  const other = geo.layer === 'zwykla' ? 'satelita' : 'zwykla';
  $('layer-btn').textContent = `Warstwa: ${BASEMAP.warstwy[other].label}`;
  $('map-note').textContent = `Gmina ${BASEMAP.gmina} · ${layer.note} · stany ćwiczeniowe`;
  // Skala: metry na piksel podkładu w środku wycinka (Web Mercator rozciąga o 1/cos szerokości).
  const [minx, , maxx] = BASEMAP.epsg3857;
  const latC = Object.values(BASEMAP.punkty).reduce((s, p) => s + p.lat, 0) / Object.keys(BASEMAP.punkty).length;
  const mpp = (maxx - minx) / W * Math.cos(latC * Math.PI / 180);
  const km = [0.5, 1, 2, 5, 10].find((k) => (k * 1000 / mpp) / c.w > 0.08) || 10;
  $('map-scale').style.width = `${km * 1000 / mpp / c.w * 100}%`;
  $('map-scale-txt').textContent = km < 1 ? `${km * 1000} m` : `${km} km`;
}

// Ostrzejszy wycinek warstwy (detal) nad podkładem całej gminy: przeliczamy jego zasięg EPSG:3857 na piksele podkładu.
function renderDetail(detal, c) {
  const img = $('basemap-detal');
  img.hidden = !detal;
  if (!detal) return;
  const [minx, miny, maxx, maxy] = BASEMAP.epsg3857, [W, H] = BASEMAP.size, [ex0, ey0, ex1, ey1] = detal.epsg3857;
  const x = (ex0 - minx) / (maxx - minx) * W, y = (maxy - ey1) / (maxy - miny) * H;
  const w = (ex1 - ex0) / (maxx - minx) * W, hgt = (ey1 - ey0) / (maxy - miny) * H;
  if (img.getAttribute('src') !== detal.src) img.setAttribute('src', detal.src);
  img.className = `basemap ${geo.layer}`;
  img.style.cssText = `width:${w / c.w * 100}%;height:${hgt / c.h * 100}%;left:${(x - c.x) / c.w * 100}%;top:${(y - c.y) / c.h * 100}%`;
}

// Baza służby (#192), tylko po kliknięciu karty w Jednostki › Służby: kwadrat z literą rodzaju (P, S, R, W). Służba, która jest też
// placówką rejestru (szpital), ma już pinezkę. Położenie: punkt bazy z podkładu, bez podkładu pinezka placówki-bazy.
function servicePoint(r, pos, onMap) {
  if (!onMap) return pos[r.baza] || null;
  const g = geoNode(r.baza) || geoNode(r.id);
  return g ? toMap(g.lat, g.lon) : null;
}

function drawServices(pins, s, P, pos, onMap) {
  for (const r of s.sluzby || []) {
    if (state.svc !== r.id) continue; // bazy służb nie zaśmiecają mapy: tylko wybrana z karty Jednostki › Służby
    const xy = !P[r.id] && servicePoint(r, pos, onMap);
    if (!xy) continue;
    const o = ORIGIN[originKind(r.id)] || ORIGIN.sluzba, sel = state.svc === r.id;
    pins.append(h('button', {
      class: `svc${sel ? ' sel' : ''}`, type: 'button', style: `left:${xy.x / 10}%;top:${xy.y / 6}%`,
      'aria-label': `${o.label}: ${nameOf(r.id)}`, title: `${nameOf(r.id)} (${o.label})`,
      onclick: () => { state.svc = sel ? null : r.id; renderMap(); },
    }, h('span', { class: `svc-sq ob-${o.cls}` }, o.letter || '?'),
    sel ? h('span', { class: 'name' }, nameOf(r.id)) : null)); // podpis tylko po wybraniu: kwadrat stoi między pinezkami
  }
}

// Jednostki › Służby: klik w kartę pokazuje bazę na mapie i przybliża do niej (służba-placówka: jej pinezka).
function showService(id) {
  if (places()[id]) { showOnMap(id); return; }
  const r = (state.snap?.sluzby || []).find((x) => x.id === id), g = r && (geoNode(r.baza) || geoNode(r.id));
  location.hash = '#mapa';
  state.svc = id;
  if (g && geoReady(places())) {
    const im = toImage(g.lat, g.lon);
    geo.view = { cx: im.x, cy: im.y, z: Math.max(geo.view?.z || 1, 2) };
  } else if (!places()[r?.baza]) toast(`${nameOf(id)}: baza nie ma położenia na mapie (brak w rejestrze służb).`);
  renderMap();
}

// Zoom wokół punktu (fx, fy: ułamek szerokości i wysokości ramki), przesuwanie o ułamek kadru.
function zoomAt(factor, fx = 0.5, fy = 0.5) {
  const before = cropFor(), v = geo.view;
  const px = before.x + fx * before.w, py = before.y + fy * before.h;
  v.z *= factor;
  const after = cropFor();
  v.cx = px - (fx - 0.5) * after.w;
  v.cy = py - (fy - 0.5) * after.h;
  renderMap();
}

function panBy(dfx, dfy) {
  const c = cropFor();
  geo.view.cx -= dfx * c.w;
  geo.view.cy -= dfy * c.h;
  renderMap();
}

$('layer-btn').addEventListener('click', () => {
  geo.layer = geo.layer === 'zwykla' ? 'satelita' : 'zwykla';
  localStorage.setItem('golab-warstwa', geo.layer);
  renderBasemap(true);
});
$('zoom-in').addEventListener('click', () => zoomAt(1.5));
$('zoom-out').addEventListener('click', () => zoomAt(1 / 1.5));
$('zoom-fit').addEventListener('click', () => { geo.view = null; renderMap(); });
$('map').addEventListener('wheel', (e) => {
  if (!$('map').classList.contains('geo')) return;
  e.preventDefault();
  const r = $('map').getBoundingClientRect();
  zoomAt(e.deltaY < 0 ? 1.25 : 0.8, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
}, { passive: false });
(() => {
  let drag = null;
  $('map').addEventListener('pointerdown', (e) => {
    if (!$('map').classList.contains('geo') || e.target.closest('button, .popup')) return;
    drag = { x: e.clientX, y: e.clientY, moved: false };
  });
  window.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const r = $('map').getBoundingClientRect(), dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    drag.moved = true;
    $('map').classList.add('dragging');
    drag.x = e.clientX; drag.y = e.clientY;
    panBy(dx / r.width, dy / r.height);
  });
  window.addEventListener('pointerup', () => { drag = null; $('map').classList.remove('dragging'); });
})();
