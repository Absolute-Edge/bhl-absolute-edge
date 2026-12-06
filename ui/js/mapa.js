'use strict';
// Prawdziwa mapa pod pinezkami (#173): podkład z BASEMAP (mapa_chelm.js), przełącznik mapa/satelita, skala.
// Układ współrzędnych mapy zostaje ten sam co w widoku poglądowym (1000×600 jednostek), więc linie powiązań,
// trasy i popup z teraz.js działają bez zmian; zmienia się tylko źródło położenia: lat/lon zamiast x/y z rejestru.

const R_EARTH = 6378137;
const geo = { layer: localStorage.getItem('golab-warstwa') === 'satelita' ? 'satelita' : 'zwykla', crop: null };

function toImage(lat, lon) {
  const [minx, miny, maxx, maxy] = BASEMAP.epsg3857, [w, hgt] = BASEMAP.size;
  const mx = (lon * Math.PI / 180) * R_EARTH;
  const my = Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI / 180) / 2)) * R_EARTH;
  return { x: (mx - minx) / (maxx - minx) * w, y: (maxy - my) / (maxy - miny) * hgt };
}

// Wycinek podkładu z wszystkimi punktami i marginesem, w proporcji ramki mapy (1000:600).
function cropFor() {
  if (geo.crop) return geo.crop;
  const pts = Object.values(BASEMAP.punkty).map((p) => toImage(p.lat, p.lon));
  let x0 = Math.min(...pts.map((p) => p.x)), x1 = Math.max(...pts.map((p) => p.x));
  let y0 = Math.min(...pts.map((p) => p.y)), y1 = Math.max(...pts.map((p) => p.y));
  let w = (x1 - x0) * 1.25, hgt = (y1 - y0) * 1.35;
  if (w / hgt > 1000 / 600) hgt = w * 0.6; else w = hgt / 0.6;
  const [W, H] = BASEMAP.size;
  w = Math.min(w, W); hgt = Math.min(hgt, H);
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  geo.crop = { x: Math.min(Math.max(cx - w / 2, 0), W - w), y: Math.min(Math.max(cy - hgt / 2, 0), H - hgt), w, h: hgt };
  return geo.crop;
}

function geoReady(P) {
  return typeof BASEMAP !== 'undefined' && Object.keys(P).some((id) => BASEMAP.punkty[id]);
}

// Położenie pinezek: prawdziwe miejsce (anchor) i pinezka odsunięta tak, żeby podpisy się nie nakładały.
function geoLayout(P) {
  const c = cropFor(), pos = {}, anchor = {};
  for (const id of Object.keys(P)) {
    const pt = BASEMAP.punkty[id];
    if (!pt) continue;
    const im = toImage(pt.lat, pt.lon);
    anchor[id] = { x: (im.x - c.x) / c.w * 1000, y: (im.y - c.y) / c.h * 600 };
    pos[id] = { ...anchor[id] };
  }
  const ids = Object.keys(pos);
  for (let it = 0; it < 80; it++) {
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const a = pos[ids[i]], b = pos[ids[j]];
        const dx = b.x - a.x, dy = b.y - a.y, ox = 170 - Math.abs(dx), oy = 72 - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        if (ox / 170 < oy / 72) { const m = (dx >= 0 ? 1 : -1) * ox / 2; a.x -= m; b.x += m; }
        else { const m = (dy >= 0 ? 1 : -1) * oy / 2; a.y -= m; b.y += m; }
      }
    }
    for (const id of ids) {
      pos[id].x = Math.min(930, Math.max(70, pos[id].x));
      pos[id].y = Math.min(570, Math.max(70, pos[id].y));
    }
  }
  return { pos, anchor };
}

function renderBasemap(on) {
  const map = $('map'), img = $('basemap'), btn = $('layer-btn');
  map.classList.toggle('geo', on);
  img.hidden = !on;
  btn.hidden = !on;
  $('map-scale').hidden = !on;
  if (!on) { $('map-note').textContent = 'Mapa poglądowa: układ uproszczony, odległości nie w skali'; return; }
  const c = cropFor(), [W, H] = BASEMAP.size, layer = BASEMAP.warstwy[geo.layer];
  if (img.getAttribute('src') !== layer.src) img.setAttribute('src', layer.src);
  img.className = `basemap ${geo.layer}`;
  img.style.cssText = `width:${W / c.w * 100}%;height:${H / c.h * 100}%;left:${-c.x / c.w * 100}%;top:${-c.y / c.h * 100}%`;
  const other = geo.layer === 'zwykla' ? 'satelita' : 'zwykla';
  btn.textContent = `Warstwa: ${BASEMAP.warstwy[other].label}`;
  $('map-note').textContent = `Gmina ${BASEMAP.gmina} · ${layer.note}`;
  // Skala: metry na piksel podkładu w środku wycinka (Web Mercator rozciąga o 1/cos szerokości).
  const [minx, , maxx] = BASEMAP.epsg3857;
  const latC = Object.values(BASEMAP.punkty).reduce((s, p) => s + p.lat, 0) / Object.keys(BASEMAP.punkty).length;
  const mpp = (maxx - minx) / W * Math.cos(latC * Math.PI / 180);
  $('map-scale').style.width = `${2000 / mpp / c.w * 100}%`;
}

$('layer-btn').addEventListener('click', () => {
  geo.layer = geo.layer === 'zwykla' ? 'satelita' : 'zwykla';
  localStorage.setItem('golab-warstwa', geo.layer);
  renderBasemap(true);
});
