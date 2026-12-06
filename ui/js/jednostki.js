'use strict';
// Zakładka „Jednostki” (F2): każda placówka gminy w jednej tabeli, od najpilniejszych. Stan liczy ta sama funkcja
// co pinezki na mapie (statusOf z teraz.js). Dane: state.snap (GET /api/snapshot co 5 s): placowki, swiezosc, zasoby.

const ORDER = { red: 0, hit: 1, blocked: 2, amber: 3, unk: 4, ok: 5 };

function statusCell(st) {
  const d = STATUS[st];
  const mark = d.mark ? h('span', { class: `tri tri-${d.mark[0]} small` }, d.mark[1]) : h('span', { class: `ring ring-${d.ring}` }, d.ring === 'unk' ? '?' : '');
  return h('span', { class: 'lvl' }, mark, d.word);
}

function waiting(body) {
  body.replaceChildren(h('p', { class: 'empty' }, state.online === false ? 'Brak połączenia z golab serve.' : 'Wczytuję stan gminy…'));
}

function showOnMap(id) {
  location.hash = '#mapa';
  state.sel = null;
  select(id);
}

function renderJednostki() {
  const s = state.snap, body = $('jednostki-body');
  if (!s) { waiting(body); return; }
  const P = places();
  const fresh = Object.fromEntries((s.swiezosc || []).map((f) => [f.node, f]));
  const res = {};
  for (const z of s.zasoby || []) (res[z.node] ||= []).push(z.id);
  const rows = (s.placowki || []).map((p) => ({ ...p, st: statusOf(p, P), _click: () => showOnMap(p.id) }))
    .sort((a, b) => ORDER[a.st] - ORDER[b.st] || String(a.najwczesniej_min || '~').localeCompare(String(b.najwczesniej_min || '~')));
  const n = (k) => rows.filter((r) => r.st === k).length;
  $('jednostki-summary').textContent =
    `${rows.length} jednostek · ${n('red')} pilne · ${n('hit')} dotknięte skutkiem · ${n('blocked')} zablokowane · ${n('unk')} bez danych`;
  body.replaceChildren(table([
    { label: 'Stan', get: (r) => statusCell(r.st) },
    { label: 'Jednostka', get: (r) => h('span', {}, h('b', {}, r.nazwa || r.id), ' ', originBadge(r.id, r.kategoria), h('br'), h('span', { class: 'muted' }, `${r.typ || '?'} · klasa ${r.klasa || '?'}`)) },
    { label: 'Ludzie', num: true, get: (r) => (r.ludzie_lezacy ? `${r.ludzie} (leżący ${r.ludzie_lezacy})` : r.ludzie ?? '?') },
    { label: 'Działa do', get: (r) => (r.najwczesniej_min
      ? h('span', {}, h('b', {}, span(r.najwczesniej_min, r.najwczesniej_max)), h('br'), h('span', { class: 'muted' }, inTime(r.najwczesniej_min)))
      : '—') },
    { label: 'Przyczyna', get: (r) => (r.przyczyna || []).map((c) => nameOf(c)).join(' → ') || '—' },
    { label: 'Zasoby', get: (r) => (res[r.id] || []).join(', ') || '—' },
    { label: 'Dane', get: (r) => {
      const f = fresh[r.id];
      if (f?.stan === 'nigdy') return h('span', { class: 'bad-txt' }, 'nigdy nie meldowała');
      return f?.stan === 'stare' ? h('span', { class: 'bad-txt' }, `⚠ ${age(f.wiek_min)}`) : age(r.wiek_min);
    } },
    { label: 'Źródło', get: (r) => h('span', { class: 'ev' }, (r.zrodla || []).join(', ')) },
  ], rows, 'Brak jednostek. Wczytaj dane gminy (golab ingest) albo pakiet z pendrive’a.'));
}

VIEWS.jednostki = { title: 'Jednostki', fromSnapshot: true, load: renderJednostki };
onSnapshot.push(() => current === 'jednostki' && renderJednostki());
