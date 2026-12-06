'use strict';
// Zakładka „Mapa” (F1): mapa, kolejka, czat. Czyta /api/snapshot co 5 s (także na innych zakładkach, bo pasek górny
// i stopka są wspólne). Terminy, kolejkę i stany liczy kod GołąbAI (docs/wersja_v2.md §10.2), nie przeglądarka.

const POLL_MS = 5000;
const CHIPS = ['Co jest najpilniejsze?', 'Który agregat zgaśnie pierwszy?', 'Co zależy od stacji Orlik?'];

const LINE = {
  paliwo: { color: 'var(--paliwo)', dash: '' }, woda: { color: 'var(--woda)', dash: '' },
  prad: { color: 'var(--prad)', dash: '9 6' }, chlod: { color: 'var(--chlod)', dash: '2 6' },
  leki: { color: 'var(--chlod)', dash: '2 6' }, transport: { color: 'var(--grey)', dash: '4 4' },
};
const STATUS = {
  red: { mark: ['red', '!'], word: 'Pilne' }, amber: { mark: ['amber', '!'], word: 'Uwaga' },
  blocked: { mark: ['grey', '×'], word: 'Zablokowana' }, ok: { mark: ['green', '✓'], word: 'Działa' },
  hit: { ring: 'hit', word: 'Dotknięta skutkiem' }, unk: { ring: 'unk', word: 'Brak danych' },
};
const POZIOM = { PILNE: 'red', UWAGA: 'amber', BRAK_DANYCH: 'unk', NORMALNE: 'none' };

const state = { snap: null, wersja: null, sel: null, svc: null, route: null, online: null, rendered: 0, chat: [] };

// --- Dane ze snapshotu -------------------------------------------------------------------------------------

function places() { return Object.fromEntries((state.snap?.placowki || []).map((p) => [p.id, p])); }

function owner(id, P) {
  if (P[id]) return id;
  // Węzeł-zasób z grafu zależności (np. AGR-P3) należy do placówki; mapowanie daje API w snapshot.zasoby.
  const node = (state.snap?.zasoby || []).find((r) => r.id === id)?.node;
  return node && P[node] ? node : null;
}

function statusOf(p, P) {
  const s = state.snap;
  const items = (s.kolejka || []).filter((k) => owner(k.node, P) === p.id);
  const fresh = (s.swiezosc || []).find((f) => f.node === p.id);
  const unknown = (s.niewiedza || []).some((n) => n.node === p.id) || ['nigdy', 'stare'].includes(fresh?.stan) || p.stan === '?';
  if (items.some((k) => k.poziom === 'PILNE')) return 'red';
  if (p.stan === 'zablokowana') return 'blocked';
  if (p.najwczesniej_min && (p.przyczyna || []).some((c) => c !== p.id && !c.startsWith('paliwo '))) return 'hit';
  if (items.some((k) => k.poziom === 'UWAGA')) return 'amber';
  if (unknown || items.some((k) => k.poziom === 'BRAK_DANYCH')) return 'unk';
  return p.stan === 'dziala' ? 'ok' : 'unk';
}

function tagOf(p, st, P) {
  const s = state.snap;
  const item = (s.kolejka || []).find((k) => owner(k.node, P) === p.id && k.termin_min);
  if (st === 'red' || st === 'amber') return item ? `do ${hhmm(item.termin_min)}` : 'pilne';
  if (st === 'blocked') return p.typ === 'stacja_paliw' ? 'paliwo zablokowane' : 'zablokowana';
  if (st === 'hit') return `skutek od ${hhmm(p.najwczesniej_min)}`;
  if (st === 'unk') {
    const f = (s.swiezosc || []).find((x) => x.node === p.id);
    const n = (s.niewiedza || []).find((x) => x.node === p.id);
    if (f?.stan === 'nigdy' || n?.rodzaj === 'nigdy') return 'nigdy nie meldował';
    if (n?.wiek_h != null) return `brak danych ${String(n.wiek_h).replace('.', ',')} h`;
    return 'brak danych';
  }
  return p.najwczesniej_min ? `do ${hhmm(p.najwczesniej_min)}` : '';
}

// Rozkład: część liniowa z rejestru i część „po kolei”, żeby gęste centrum gminy dało się przeczytać.
function layout(P) {
  const ids = Object.keys(P).filter((id) => P[id].x != null && P[id].y != null);
  const pos = {};
  if (!ids.length) return pos;
  const axis = (key, from, to) => {
    const vals = ids.map((id) => P[id][key]);
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const order = [...ids].sort((a, b) => P[a][key] - P[b][key] || (a < b ? -1 : 1));
    const out = {};
    order.forEach((id, i) => {
      const lin = hi > lo ? (P[id][key] - lo) / (hi - lo) : 0.5;
      const rank = ids.length > 1 ? i / (ids.length - 1) : 0.5;
      out[id] = from + (0.4 * lin + 0.6 * rank) * (to - from);
    });
    return out;
  };
  const xs = axis('x', 80, 920), ys = axis('y', 80, 545);
  for (const id of ids) pos[id] = { x: xs[id], y: ys[id] };
  // Rozpychanie: podpis pinezki ma ok. 180×70 jednostek mapy, więc sąsiednie pinezki odsuwamy, aż się nie nakładają.
  for (let it = 0; it < 80; it++) {
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const a = pos[ids[i]], b = pos[ids[j]];
        const dx = b.x - a.x, dy = b.y - a.y;
        const ox = 180 - Math.abs(dx), oy = 75 - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        if (ox / 180 < oy / 75) { const m = (dx >= 0 ? 1 : -1) * ox / 2; a.x -= m; b.x += m; }
        else { const m = (dy >= 0 ? 1 : -1) * oy / 2; a.y -= m; b.y += m; }
      }
    }
    for (const id of ids) {
      pos[id].x = Math.min(900, Math.max(100, pos[id].x));
      pos[id].y = Math.min(550, Math.max(80, pos[id].y));
    }
  }
  return pos;
}

function links(P) {
  const seen = new Map();
  for (const z of state.snap.zaleznosci || []) {
    const a = owner(z.od, P), b = owner(z.do, P);
    if (!a || !b || a === b) continue;
    const key = `${a}|${b}|${z.rodzaj}`;
    if (!seen.has(key)) seen.set(key, { a, b, rodzaj: z.rodzaj, stan: z.stan, via: [] });
    seen.get(key).via.push(`${z.od} → ${z.do}`);
  }
  return [...seen.values()];
}

// --- Rysowanie -------------------------------------------------------------------------------------------

function render() {
  state.rendered = Date.now();
  renderHeader();
  renderMap();
  renderQueue();
  renderFooter();
  onSnapshot.forEach((fn) => fn(state.snap));
}

function urgentItem() {
  return (state.snap?.kolejka || []).find((k) => k.poziom === 'PILNE' && k.termin_min);
}

function renderHeader() {
  const now = new Date();
  $('clock').textContent = now.toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit' });
  $('date').textContent = now.toLocaleDateString('pl-PL', { weekday: 'short', day: 'numeric', month: 'numeric' });
  const s = state.snap;
  if (!s) return;
  const u = urgentItem();
  $('urgent').hidden = !u;
  if (u) $('urgent-txt').textContent = `${u.czynnosc} · do ${hhmm(u.termin_min)} (${inTime(u.termin_min)})`;
  const f = s.swiezosc || [];
  $('fresh').textContent = f.length ? `${f.filter((x) => x.stan === 'ok').length} z ${f.length} placówek` : '?';
  const imp = s.meta?.ostatni_import;
  $('last-pkg').textContent = imp ? `${hhmm(imp.czas)} · ${imp.nadawca}` : '?';
}

function mark(st, big) {
  const d = STATUS[st];
  if (d.mark) return h('span', { class: 'mark' }, h('span', { class: `tri tri-${d.mark[0]}${big ? '' : ' small'}` }, d.mark[1]));
  return null;
}

function renderMap() {
  const s = state.snap, P = places(), onMap = geoReady(P);
  const { pos, anchor } = onMap ? geoLayout(P) : { pos: layout(P), anchor: {} };
  renderBasemap(onMap);
  $('map-title').textContent = onMap ? `Mapa gminy ${BASEMAP.gmina}` : 'Mapa gminy';
  const svg = $('links'), pins = $('pins');
  svg.replaceChildren();
  pins.replaceChildren();
  $('map-empty').hidden = Object.keys(pos).length > 0;
  $('map-empty').textContent = 'Brak placówek z położeniem. Wczytaj rejestr gminy (placowki.xlsx) albo pakiet z pendrive\'a.';
  const NS = 'http://www.w3.org/2000/svg';
  for (const l of links(P)) {
    const A = pos[l.a], B = pos[l.b];
    if (!A || !B || !linkShown(l.rodzaj)) continue; // warstwy.js
    const mx = (A.x + B.x) / 2 - (B.y - A.y) * 0.12, my = (A.y + B.y) / 2 + (B.x - A.x) * 0.12;
    const st = LINE[l.rodzaj] || LINE.transport;
    const path = document.createElementNS(NS, 'path');
    path.setAttribute('d', `M${A.x} ${A.y}Q${mx} ${my} ${B.x} ${B.y}`);
    path.setAttribute('fill', 'none');
    path.setAttribute('stroke', st.color);
    path.setAttribute('stroke-width', l.stan === 'zablokowana' ? 3.5 : 2.5);
    path.setAttribute('stroke-linecap', 'round');
    path.setAttribute('vector-effect', 'non-scaling-stroke');
    if (st.dash) path.setAttribute('stroke-dasharray', st.dash);
    path.setAttribute('opacity', state.sel && ![l.a, l.b].includes(state.sel) ? 0.25 : 0.85);
    svg.append(path);
  }
  drawRoutes(svg, pins, s, P, pos, onMap); // trasy.js: trasy patroli i pojazdów, drogi zablokowane
  drawServices(pins, s, P, pos, onMap); // mapa.js: bazy służb
  // Pinezka odsunięta od prawdziwego miejsca (gęste skupisko): cienka linka i kropka w miejscu na mapie.
  for (const [id, a] of Object.entries(anchor)) {
    const b = pos[id];
    if (Math.hypot(a.x - b.x, (a.y - b.y) * 1.6) < 12) continue;
    const ln = document.createElementNS(NS, 'path');
    ln.setAttribute('d', `M${a.x} ${a.y}L${b.x} ${b.y}`);
    ln.setAttribute('stroke', '#17191b');
    ln.setAttribute('stroke-width', 1.2);
    ln.setAttribute('vector-effect', 'non-scaling-stroke');
    svg.append(ln);
    pins.append(h('span', { class: 'anchor', style: `left:${a.x / 10}%;top:${a.y / 6}%` }));
  }
  const count = { red: 0, unk: 0, hit: 0 };
  for (const [id, xy] of Object.entries(pos)) {
    const p = P[id], st = statusOf(p, P), tag = tagOf(p, st, P);
    if (st in count) count[st]++;
    const ring = STATUS[st].ring;
    pins.append(h('button', {
      class: `pin${state.sel === id ? ' sel' : ''}`, style: `left:${xy.x / 10}%;top:${xy.y / 6}%`,
      'aria-label': `${p.nazwa}: ${STATUS[st].word}${tag ? ', ' + tag : ''}`, onclick: () => select(id),
    },
    mark(st, true),
    h('span', { class: `dot${ring ? ' ' + ring : ''}`, style: STATUS[st].mark ? '' : 'margin-top:32px' }),
    h('span', { class: 'name' }, p.nazwa),
    tag ? h('span', { class: `tag${st === 'red' || st === 'hit' ? ' loud' : ''}` }, tag) : null));
  }
  $('map-summary').textContent = `${Object.keys(pos).length} placówek · ${count.red} pilne · ${count.hit} dotknięte skutkiem · ${count.unk} bez danych`;
  renderPopup(P, pos);
}

const onMapPlace = (id) => (typeof BASEMAP !== 'undefined' ? BASEMAP.punkty[id]?.miejsce : null);
const placeInfo = (id) => (typeof BASEMAP !== 'undefined' ? BASEMAP.punkty[id] || {} : {});

function renderPopup(P, pos) {
  const box = $('popup'), id = state.sel, p = P[id], xy = pos[id];
  box.hidden = !p || !xy;
  if (box.hidden) return;
  const st = statusOf(p, P), s = state.snap, d = STATUS[st];
  const right = xy.x < 560;
  box.style.cssText = `left:${xy.x / 10}%;top:${Math.min(Math.max(xy.y, 170), 430) / 6}%;transform:translate(${right ? '28px' : 'calc(-100% - 28px)'},-50%)`;
  const rows = [];
  if (p.najwczesniej_min) rows.push(['Termin', `traci funkcję ${span(p.najwczesniej_min, p.najwczesniej_max)} (${inTime(p.najwczesniej_min)})`]);
  if ((p.przyczyna || []).length) rows.push(['Przyczyna', p.przyczyna.join(' → ')]);
  for (const l of links(P)) {
    if (l.b === id) rows.push([l.rodzaj, `z: ${P[l.a].nazwa}`]);
    if (l.a === id) rows.push([l.rodzaj, `dla: ${P[l.b].nazwa}`]);
  }
  for (const n of (s.niewiedza || []).filter((x) => x.node === id)) rows.push(['Nie wiemy', `${n.opis}. ${n.akcja}`]);
  if (onMapPlace(id)) rows.push(['Miejsce', onMapPlace(id)]);
  if (p.nazwa_scenariusz) rows.push(['W danych', `${p.nazwa_scenariusz} (${p.id})`]);
  rows.push(['Dane', age(p.wiek_min)]);
  if ((p.zrodla || []).length) rows.push(['Źródła', p.zrodla.join(', ')]);
  const items = (s.kolejka || []).filter((k) => owner(k.node, P) === id);
  const badgeStyle = d.mark ? `background:var(--${{ red: 'red', amber: 'amber', grey: 'grey', green: 'green' }[d.mark[0]]});color:${d.mark[0] === 'red' || d.mark[0] === 'grey' ? '#fff' : '#17191b'}`
    : `border:2px ${st === 'unk' ? 'dashed #777' : 'solid var(--red)'}`;
  box.replaceChildren(
    h('button', { class: 'x', 'aria-label': 'Zamknij', onclick: () => select(null) }, '×'),
    h('span', { class: 'badge', style: badgeStyle }, d.word),
    h('h3', {}, p.nazwa, ' ', originBadge(p.id)),
    placeInfo(id).opis ? h('p', { class: 'opis' }, placeInfo(id).opis) : null,
    placeInfo(id).zasoby ? h('p', { class: 'opis' }, h('b', {}, 'W ćwiczeniu: '), placeInfo(id).zasoby) : null,
    h('p', { class: 'muted' }, [p.typ, p.klasa && `klasa ${p.klasa}`, p.ludzie ? `${p.ludzie} osób${p.ludzie_lezacy ? `, ${p.ludzie_lezacy} leżących` : ''}` : null].filter(Boolean).join(' · ')),
    ...items.map((k) => h('p', {}, h('b', {}, k.czynnosc), h('br'), h('span', { class: 'muted' }, k.skutek))),
    ...rows.map(([a, b]) => h('div', { class: 'row' }, h('span', {}, a), h('span', {}, b))),
    h('button', { class: 'btn dark', style: 'width:100%;margin-top:8px;justify-content:center', onclick: () => { $('ask').value = `Co z placówką ${p.nazwa}?`; $('ask').focus(); } }, 'Zapytaj asystenta o tę placówkę'),
  );
}

function qSym(poziom) {
  const c = POZIOM[poziom];
  if (c === 'red' || c === 'amber') return h('span', { class: `tri tri-${c} small` }, '!');
  if (c === 'unk') return h('span', { class: 'ring ring-unk' }, '?');
  return h('span', { class: 'ring', style: 'border:2px solid var(--grey)' });
}

function renderQueue() {
  const s = state.snap, P = places(), list = $('queue');
  const kol = s.kolejka || [];
  const red = kol.filter((k) => k.poziom === 'PILNE').length;
  $('queue-summary').textContent = `${red} pilne · ${kol.length} razem`;
  const out = [h('p', { class: 'qh' }, 'Kolejka (liczy kod, przyczyny przed skutkami)')];
  if (!kol.length) out.push(h('p', { class: 'qi' }, 'Kolejka pusta: brak terminów i blokad w danych.'));
  for (const k of kol) {
    const id = owner(k.node, P);
    out.push(h('button', { class: `qi${k.poziom === 'PILNE' ? ' red' : ''}${id && id === state.sel ? ' sel' : ''}`, onclick: () => id && select(id) },
      qSym(k.poziom),
      h('span', {}, h('span', { class: 't' }, k.termin_min ? `do ${span(k.termin_min, k.termin_max)}` : 'bez terminu'), ' ', h('b', {}, k.czynnosc),
        h('span', { class: 's' }, k.skutek),
        h('span', { class: 'src' }, id ? [originBadge(id), ` ${nameOf(id)} · `] : null, `${(k.zrodla || []).join(', ')} · dane ${age(k.wiek_min)}`))));
  }
  const inQueue = new Set(kol.filter((k) => k.poziom === 'BRAK_DANYCH').map((k) => k.node));
  const nie = (s.niewiedza || []).filter((n) => !inQueue.has(n.node));
  if (nie.length) out.push(h('p', { class: 'qh' }, 'Czego nie wiemy'));
  for (const n of nie) {
    out.push(h('button', { class: `qi${n.node === state.sel ? ' sel' : ''}`, onclick: () => P[n.node] && select(n.node) },
      h('span', { class: 'ring ring-unk' }, '?'), h('span', {}, h('b', {}, P[n.node]?.nazwa || n.node), ' ', originBadge(n.node), h('span', { class: 's' }, `${n.opis}. ${n.akcja}`))));
  }
  const roads = (s.drogi || []).filter((d) => d.stan && d.stan !== 'przejezdna');
  if (roads.length) out.push(h('p', { class: 'qh' }, 'Drogi'));
  for (const d of roads) {
    out.push(h('p', { class: 'qi' }, h('span', { class: `tri tri-${d.stan === 'zablokowana' ? 'red' : 'amber'} small` }, '!'),
      h('span', {}, h('b', {}, `${d.odcinek}: ${d.stan}`), h('span', { class: 's' }, `${P[d.od]?.nazwa || d.od} → ${P[d.do]?.nazwa || d.do}`))));
  }
  out.push(h('p', { class: 'qh' }, 'Plan'));
  const plan = s.plan;
  if (!plan) out.push(h('p', { class: 'qi' }, 'Plan nie został jeszcze policzony.'));
  else {
    out.push(h('p', { class: 'qi' }, h('span', {}, h('b', {}, `${plan.id} (${plan.status})`),
      ...(plan.przydzialy || []).map((x) => h('span', { class: 's' }, `${x.potrzeba}: ${x.zasob}${x.przyjazd ? `, przyjazd ${hhmm(x.przyjazd)}` : ''}`)),
      ...(plan.niezaspokojone || []).map((x) => h('span', { class: 's' }, `✗ ${x.potrzeba}: ${x.powod}`)),
      ...(plan.ostrzezenia || []).map((x) => h('span', { class: 's' }, `⚠ ${x}`)),
      h('span', { class: 'src' }, 'Plan zatwierdzasz w Air, w oknie zgody.'))));
  }
  list.replaceChildren(...out);
}

function renderFooter() {
  const api = $('api-state');
  api.replaceChildren(`Bez internetu · API ${API.replace(/^https?:\/\//, '')}: `,
    state.online === false ? h('span', { class: 'bad' }, 'brak połączenia (uruchom golab serve)') : h('b', {}, state.online ? 'połączono' : 'łączę…'));
  const s = state.snap;
  $('data-state').textContent = s ? `Dane z ${hhmm(s.teraz)} · wersja ${s.wersja}` : '';
  const kopia = s?.meta?.ostatnia_kopia;
  $('backup').textContent = kopia ? `${hhmm(kopia.czas)}, ${kopia.gdzie}` : '?';
  $('operator').textContent = s?.meta?.operator || '?';
}

function select(id) {
  state.sel = id === state.sel ? null : id;
  renderMap();
  renderQueue();
}

// --- API ---------------------------------------------------------------------------------------------------

async function poll() {
  try {
    const r = await fetch(`${API}/api/snapshot`, { cache: 'no-store' });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const snap = renameSnapshot(await r.json());
    const changed = snap.wersja !== state.wersja || Date.now() - state.rendered > 60000 || state.online !== true;
    state.online = true;
    if (changed) await loadAirPatrol(); // trasy.js: patrol zatwierdzony w Air
    if (changed) { state.snap = snap; state.wersja = snap.wersja; render(); } else renderFooter();
  } catch {
    state.online = false;
    renderFooter();
  }
}

function inline(text) {
  // Tylko **pogrubienie** z odpowiedzi modelu; reszta jako zwykły tekst.
  return String(text).split('**').map((part, i) => (i % 2 ? h('b', {}, part) : part));
}

// Odpowiedź z /api/zapytaj (#184): tekst z [ev:…], walidacja (czy każda liczba ma źródło), kroki narzędzi i źródła.
// Pola zrodla/narzedzia/walidacja dochodzą z #184; bez nich czat działa na starych cytaty/zweryfikowana.
function sourceOf(m, short) {
  const id = short.replace(/^ev:/, '');
  return (m.cytaty || []).find((c) => String(c.id).startsWith(id));
}

function srcLabel(c) {
  return `${String(c.plik || '').split(/[\\/]/).pop()}${c.miejsce ? `, ${c.miejsce}` : ''}`;
}

// Tekst odpowiedzi: **pogrubienie** i [ev:…] jako znaczniki z podpowiedzią, skąd jest liczba.
function answerText(m) {
  return String(m.a).split(/(\[ev:[0-9a-f]{6,64}\])/i).flatMap((part) => {
    const ev = part.match(/^\[(ev:[0-9a-f]+)\]$/i);
    if (!ev) return inline(part);
    const c = sourceOf(m, ev[1]);
    return [h('span', { class: 'evref', title: c ? `${srcLabel(c)} (węzeł ${c.wezel})` : 'źródło w dzienniku zdarzeń' }, ev[1])];
  });
}

function answerMeta(m) {
  const out = [];
  const w = m.walidacja || (m.verified == null ? null : { zweryfikowana: m.verified, problemy: [] });
  if (w) {
    out.push(h('span', { class: 'src' }, w.zweryfikowana
      ? h('span', { class: 'ok' }, '✓ sprawdzona z dziennikiem: każda liczba ma źródło')
      : h('span', { class: 'warn' }, '⚠ niezweryfikowana: sprawdź liczby przed decyzją')));
    for (const p of w.problemy || []) out.push(h('span', { class: 'src warn-line' }, `• ${p}`));
  }
  const tools = m.narzedzia || [];
  if (tools.length) {
    const ms = tools.reduce((a, t) => a + (t.czas_ms || 0), 0);
    out.push(h('details', { class: 'steps' },
      h('summary', {}, `Co sprawdził asystent: ${tools.length} ${odmK(tools.length)}${ms ? ` (${ms} ms)` : ''}`),
      h('ol', {}, ...tools.map((t) => h('li', { class: t.blad ? 'err' : '' }, t.tytul || t.nazwa,
        t.tytul && t.nazwa ? h('small', {}, ` · ${t.nazwa}`) : null, t.blad ? h('small', {}, ` · błąd: ${t.blad}`) : null)))));
  }
  const short = m.zrodla?.length ? m.zrodla : (m.cytaty || []).map((c) => `ev:${String(c.id).slice(0, 8)}`);
  const rows = [...new Map(short.map((s) => [s, sourceOf(m, s)])).entries()];
  if (rows.length) {
    out.push(h('details', { class: 'steps' }, h('summary', {}, `Źródła (${rows.length})`),
      h('ul', {}, ...rows.map(([s, c]) => h('li', {}, h('span', { class: 'evref' }, s), ' ', c ? srcLabel(c) : 'dziennik zdarzeń')))));
  }
  return out;
}

const odmK = (n) => (n === 1 ? 'krok' : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20) ? 'kroki' : 'kroków');

function renderChat() {
  $('chat').replaceChildren(...state.chat.map((m) => {
    if (m.q) return h('p', { class: 'msg q' }, m.q);
    return h('div', { class: 'msg a' }, h('p', {}, ...answerText(m)), ...answerMeta(m));
  }));
  $('chat').scrollTop = $('chat').scrollHeight;
}

async function ask(q) {
  q = q.trim();
  if (!q) return;
  const answer = { a: 'Sprawdzam w dzienniku… (lokalny model, może potrwać do minuty)' };
  state.chat.push({ q }, answer);
  renderChat();
  try {
    const r = await fetch(`${API}/api/zapytaj`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pytanie: q }) });
    const j = await r.json().catch(() => ({}));
    if (r.ok) Object.assign(answer, { a: j.odpowiedz, verified: j.zweryfikowana, cytaty: j.cytaty, zrodla: j.zrodla, narzedzia: j.narzedzia, walidacja: j.walidacja });
    else if (r.status === 503) answer.a = 'Model językowy niedostępny. Mapa, kolejka i wczytywanie pakietów działają bez niego.';
    else answer.a = `Nie udało się: ${j.blad || `HTTP ${r.status}`}`;
  } catch {
    answer.a = 'Brak połączenia z golab serve.';
  }
  renderChat();
}

// --- Start -------------------------------------------------------------------------------------------------

VIEWS.mapa = { title: 'Mapa', fromSnapshot: true };
onImported.push(() => { state.wersja = null; poll(); });
$('chips').replaceChildren(...CHIPS.map((c) => h('button', { class: 'chip', type: 'button', onclick: () => ask(c) }, c)));
$('ask-form').addEventListener('submit', (e) => { e.preventDefault(); ask($('ask').value); $('ask').value = ''; });
$('pkg-file').addEventListener('change', (e) => { upload(e.target.files[0]); e.target.value = ''; });
$('urgent').addEventListener('click', () => {
  const u = urgentItem(); const id = u && owner(u.node, places());
  if (id) { location.hash = '#mapa'; select(id); }
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && state.svc) { state.svc = null; renderMap(); }
  if (e.key === 'Escape' && state.sel) select(null);
});

renderHeader();
renderFooter();
poll();
setInterval(poll, POLL_MS);
setInterval(renderHeader, 15000);
