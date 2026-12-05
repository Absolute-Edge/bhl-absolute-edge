'use strict';
// Dashboard sztabu: czyta lokalne API `golab serve` (127.0.0.1). Nic nie liczy: terminy, kolejkę i stany daje kod
// GołąbAI w snapshocie (docs/wersja_v2.md §10.2). UI niczego nie zatwierdza; decyzje zostają w Air.

const API = new URLSearchParams(location.search).get('api') || 'http://127.0.0.1:8765';
const POLL_MS = 5000;
const CHIPS = ['Co jest najpilniejsze?', 'Który agregat zgaśnie pierwszy?', 'Co zależy od stacji Orlik?'];

// Do czasu pola „zasoby” w snapshocie (prośba w #143): do której placówki należy węzeł-zasób z grafu zależności.
const ZASOBY_V2 = {
  'AGR-ZK': 'gmina', 'AGR-SZTAB': 'gmina', 'AGR-P3': 'wodociag', 'P3': 'wodociag', 'Z2': 'wodociag',
  'SUW-1': 'wodociag', 'Z1': 'wodociag', 'AGR-DPS': 'dps-lesna', 'AGR-SZP-POW': 'szpital-pow',
};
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

const state = { snap: null, wersja: null, sel: null, online: null, rendered: 0, chat: [] };
const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style') el.style.cssText = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}

// Czas: zawsze godzina zegarowa, brak danych to „?”, nigdy 0.
const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit' }) : '?');
const span = (a, b) => (!a ? '—' : hhmm(a) === hhmm(b) || !b ? hhmm(a) : `${hhmm(a)}–${hhmm(b)}`);
function inTime(iso) {
  if (!iso) return '';
  const min = Math.round((new Date(iso) - Date.now()) / 60000);
  if (min <= 0) return 'już minął';
  return min < 60 ? `za ${min} min` : `za ${Math.floor(min / 60)} h ${min % 60} min`;
}
const age = (min) => (min == null ? 'nigdy' : min < 60 ? `${min} min temu` : `${(min / 60).toFixed(1).replace('.', ',')} h temu`);

// --- Dane ze snapshotu -------------------------------------------------------------------------------------

function places() { return Object.fromEntries((state.snap?.placowki || []).map((p) => [p.id, p])); }

function owner(id, P) {
  if (P[id]) return id;
  const z = state.snap?.zasoby;
  const fromApi = Array.isArray(z) ? z.find((r) => r.id === id)?.node : z?.[id];
  const node = fromApi || ZASOBY_V2[id];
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
  const s = state.snap, P = places(), pos = layout(P);
  const svg = $('links'), pins = $('pins');
  svg.replaceChildren();
  pins.replaceChildren();
  $('map-empty').hidden = Object.keys(pos).length > 0;
  $('map-empty').textContent = 'Brak placówek z położeniem. Wczytaj rejestr gminy (placowki.xlsx) albo pakiet z pendrive\'a.';
  const NS = 'http://www.w3.org/2000/svg';
  for (const l of links(P)) {
    const A = pos[l.a], B = pos[l.b];
    if (!A || !B) continue;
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
  for (const t of s.trasy || []) {
    const pts = (t.przystanki || []).map((p) => pos[owner(p.node, P)]).filter(Boolean);
    if (pts.length < 2) continue;
    const pl = document.createElementNS(NS, 'polyline');
    pl.setAttribute('points', pts.map((p) => `${p.x},${p.y}`).join(' '));
    pl.setAttribute('fill', 'none');
    pl.setAttribute('stroke', '#c2185b');
    pl.setAttribute('stroke-width', 3);
    pl.setAttribute('stroke-dasharray', '1 8');
    pl.setAttribute('stroke-linecap', 'round');
    pl.setAttribute('vector-effect', 'non-scaling-stroke');
    svg.append(pl);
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
  rows.push(['Dane', age(p.wiek_min)]);
  if ((p.zrodla || []).length) rows.push(['Źródła', p.zrodla.join(', ')]);
  const items = (s.kolejka || []).filter((k) => owner(k.node, P) === id);
  const badgeStyle = d.mark ? `background:var(--${{ red: 'red', amber: 'amber', grey: 'grey', green: 'green' }[d.mark[0]]});color:${d.mark[0] === 'red' || d.mark[0] === 'grey' ? '#fff' : '#17191b'}`
    : `border:2px ${st === 'unk' ? 'dashed #777' : 'solid var(--red)'}`;
  box.replaceChildren(
    h('button', { class: 'x', 'aria-label': 'Zamknij', onclick: () => select(null) }, '×'),
    h('span', { class: 'badge', style: badgeStyle }, d.word),
    h('h3', {}, p.nazwa),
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
        h('span', { class: 'src' }, `${(k.zrodla || []).join(', ')} · dane ${age(k.wiek_min)}`))));
  }
  const inQueue = new Set(kol.filter((k) => k.poziom === 'BRAK_DANYCH').map((k) => k.node));
  const nie = (s.niewiedza || []).filter((n) => !inQueue.has(n.node));
  if (nie.length) out.push(h('p', { class: 'qh' }, 'Czego nie wiemy'));
  for (const n of nie) {
    out.push(h('button', { class: `qi${n.node === state.sel ? ' sel' : ''}`, onclick: () => P[n.node] && select(n.node) },
      h('span', { class: 'ring ring-unk' }, '?'), h('span', {}, h('b', {}, P[n.node]?.nazwa || n.node), h('span', { class: 's' }, `${n.opis}. ${n.akcja}`))));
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
    const snap = await r.json();
    const changed = snap.wersja !== state.wersja || Date.now() - state.rendered > 60000 || state.online !== true;
    state.online = true;
    if (changed) { state.snap = snap; state.wersja = snap.wersja; render(); } else renderFooter();
  } catch {
    state.online = false;
    renderFooter();
  }
}

function toast(text, err) {
  const t = $('toast');
  t.textContent = text;
  t.className = `toast${err ? ' err' : ''}`;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, err ? 12000 : 7000);
}

async function upload(file) {
  if (!file) return;
  try {
    const r = await fetch(`${API}/api/import?plik=${encodeURIComponent(file.name)}`, {
      method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
    });
    const j = await r.json().catch(() => ({}));
    if (r.ok) {
      toast(`Wczytano ${j.plik} od ${j.od}: nowe ${j.dodane}, duplikaty ${j.duplikaty}, ${j.podpisany ? 'podpisany' : 'bez podpisu'}.`);
      state.wersja = null;
      poll();
    } else toast(`Odrzucony: ${j.blad || `HTTP ${r.status}`}`, true);
  } catch {
    toast('Brak połączenia z golab serve: pakiet nie został wczytany.', true);
  }
}

function inline(text) {
  // Tylko **pogrubienie** z odpowiedzi modelu; reszta jako zwykły tekst.
  return String(text).split('**').map((part, i) => (i % 2 ? h('b', {}, part) : part));
}

function renderChat() {
  $('chat').replaceChildren(...state.chat.map((m) => {
    if (m.q) return h('p', { class: 'msg q' }, m.q);
    const src = (m.cytaty || []).map((c) => `${c.plik.split('/').pop()}, ${c.miejsce}`);
    return h('p', { class: 'msg a' }, ...inline(m.a),
      m.verified == null ? null : h('span', { class: 'src' }, m.verified ? h('span', { class: 'ok' }, '✓ sprawdzona z dziennikiem') : h('span', { class: 'warn' }, '⚠ niezweryfikowana')),
      src.length ? h('span', { class: 'src' }, `Źródła: ${[...new Set(src)].join('; ')}`) : null);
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
    if (r.ok) Object.assign(answer, { a: j.odpowiedz, verified: j.zweryfikowana, cytaty: j.cytaty });
    else if (r.status === 503) answer.a = 'Model językowy niedostępny. Mapa, kolejka i wczytywanie pakietów działają bez niego.';
    else answer.a = `Nie udało się: ${j.blad || `HTTP ${r.status}`}`;
  } catch {
    answer.a = 'Brak połączenia z golab serve.';
  }
  renderChat();
}

// --- Start -------------------------------------------------------------------------------------------------

$('chips').replaceChildren(...CHIPS.map((c) => h('button', { class: 'chip', type: 'button', onclick: () => ask(c) }, c)));
$('ask-form').addEventListener('submit', (e) => { e.preventDefault(); ask($('ask').value); $('ask').value = ''; });
$('pkg-file').addEventListener('change', (e) => { upload(e.target.files[0]); e.target.value = ''; });
$('urgent').addEventListener('click', () => { const u = urgentItem(); const id = u && owner(u.node, places()); if (id) select(id); });
$('night').addEventListener('click', () => {
  const on = document.body.classList.toggle('night');
  $('night').setAttribute('aria-pressed', String(on));
  localStorage.setItem('golab-night', on ? '1' : '');
});
if (localStorage.getItem('golab-night')) { document.body.classList.add('night'); $('night').setAttribute('aria-pressed', 'true'); }
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && state.sel) select(null); });
window.addEventListener('dragover', (e) => { e.preventDefault(); document.body.classList.add('drag'); });
window.addEventListener('dragleave', () => document.body.classList.remove('drag'));
window.addEventListener('drop', (e) => { e.preventDefault(); document.body.classList.remove('drag'); upload(e.dataTransfer.files[0]); });

renderHeader();
renderFooter();
poll();
setInterval(poll, POLL_MS);
setInterval(renderHeader, 15000);
