'use strict';
// Zakładka „Baza danych” (F3), podzakładka „Dziennik zdarzeń”: surowy dziennik węzła, od najnowszych, z filtrem
// po typie i węźle. Dziennik jest tylko dopisywany: poprawka to nowe zdarzenie typu correction, nie zmiana starego.
// Dane: GET /api/zdarzenia?n=300&typ=&wezel= → {"razem", "zdarzenia": [{id, node, seq, ts, type, subject, value, source, author, podpisany}]}.

const TYPY = ['status', 'need', 'resource', 'plan', 'request', 'offer', 'dispatch', 'delivery', 'correction', 'notice'];
const baza = { typ: '', wezel: '', wezly: new Set() };

function shortValue(v) {
  const entries = Object.entries(v || {}).filter(([k]) => !k.startsWith('_'));
  const text = entries.map(([k, x]) => `${k}: ${typeof x === 'object' ? JSON.stringify(x) : x}`).join(' · ');
  return text.length > 220 ? `${text.slice(0, 219)}…` : text;
}

async function loadBaza() {
  const q = new URLSearchParams({ n: '300' });
  if (baza.typ) q.set('typ', baza.typ);
  if (baza.wezel) q.set('wezel', baza.wezel);
  const res = await getJson(`/api/zdarzenia?${q}`);
  const body = $('baza-body');
  if (!res.ok) { body.replaceChildren(apiProblem(res, '/api/zdarzenia')); return; }
  const rows = res.data.zdarzenia || [];
  const before = baza.wezly.size;
  rows.forEach((e) => baza.wezly.add(e.node));
  if (baza.wezly.size !== before) {
    $('baza-wezel').replaceChildren(h('option', { value: '' }, 'Wszystkie węzły'),
      ...[...baza.wezly].sort().map((n) => h('option', { value: n, selected: n === baza.wezel ? 'selected' : null }, n)));
  }
  $('baza-summary').textContent = `${res.data.razem} zdarzeń${rows.length < res.data.razem ? `, pokazuję ${rows.length} najnowszych` : ''} · tylko dopisywanie`;
  body.replaceChildren(table([
    { label: 'Czas', get: (e) => dayTime(e.ts) },
    { label: 'Węzeł', get: (e) => h('span', {}, h('b', {}, e.node), h('span', { class: 'muted' }, ` #${e.seq}`)) },
    { label: 'Typ', get: (e) => h('span', { class: 'kind' }, e.type) },
    { label: 'Temat', get: (e) => e.subject },
    { label: 'Wartość', get: (e) => h('span', { class: 'muted' }, shortValue(e.value)) },
    { label: 'Plik', get: (e) => h('span', {}, h('code', {}, e.source.file), e.source.locator ? h('span', { class: 'muted' }, `, ${e.source.locator}`) : null) },
    { label: 'Autor', get: (e) => e.author },
    { label: 'Podpis', get: (e) => (e.podpisany ? h('span', { class: 'ok-txt' }, '✓') : '—') },
    { label: 'ID', get: (e) => evRef(e.id) },
  ], rows, 'Dziennik jest pusty albo nic nie pasuje do filtra.'));
}

VIEWS.baza = { title: 'Baza danych', load: loadBaza };
$('baza-typ').replaceChildren(h('option', { value: '' }, 'Wszystkie typy'), ...TYPY.map((t) => h('option', { value: t }, t)));
$('baza-typ').addEventListener('change', (e) => { baza.typ = e.target.value; loadBaza(); });
$('baza-wezel').replaceChildren(h('option', { value: '' }, 'Wszystkie węzły'));
$('baza-wezel').addEventListener('change', (e) => { baza.wezel = e.target.value; loadBaza(); });
