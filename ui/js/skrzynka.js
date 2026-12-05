'use strict';
// Zakładka „Czarna skrzynka”: każde pytanie, wywołanie narzędzia, prośba o zgodę i decyzja (audit/blackbox.py).
// Dane: GET /api/skrzynka?n=200 → {"entries": [{id, ts, node, session, kind, name, payload}]}, od najnowszych.

const KIND = {
  prompt: 'Pytanie', tool_call: 'Narzędzie', permission_request: 'Prośba o zgodę',
  permission_decision: 'Decyzja', response: 'Odpowiedź', sync: 'Synchronizacja',
};
const skrzynka = { kind: '', entries: [] };

function short(text, n = 160) {
  const t = String(text ?? '').replace(/\s+/g, ' ').trim();
  return t.length > n ? `${t.slice(0, n - 1)}…` : t;
}

function describe(e) {
  const p = e.payload || {};
  if (e.kind === 'prompt') return [h('b', {}, 'Operator: '), `„${short(p.text)}”`];
  if (e.kind === 'tool_call') {
    const args = Object.entries(p.args || {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(', ');
    const tail = p.error ? h('span', { class: 'bad-txt' }, ` BŁĄD ${p.error}`) : ` → ${(p.event_ids || []).length} zdarzeń`;
    return [h('code', {}, `${e.name}(${short(args, 90)})`), tail, p.duration_ms != null ? ` · ${p.duration_ms} ms` : ''];
  }
  if (e.kind === 'permission_request') return [h('b', {}, e.name)];
  if (e.kind === 'permission_decision') return [h('b', {}, `${p.operator}: ${p.decision}`), ` · ${e.name}`];
  if (e.kind === 'response') {
    return [p.verified ? h('span', { class: 'ok-txt' }, '✓ sprawdzona ') : h('span', { class: 'bad-txt' }, '⚠ niezweryfikowana '), `„${short(p.text)}”`];
  }
  return [`${e.name}: ${short(JSON.stringify(p))}`];
}

function renderSkrzynka() {
  const rows = skrzynka.entries.filter((e) => !skrzynka.kind || e.kind === skrzynka.kind);
  $('skrzynka-body').replaceChildren(table([
    { label: 'Czas', get: (e) => dayTime(e.ts) },
    { label: 'Rodzaj', get: (e) => h('span', { class: `kind kind-${e.kind}` }, KIND[e.kind] || e.kind) },
    { label: 'Co', get: describe },
    { label: 'Sesja', get: (e) => h('span', { class: 'muted' }, e.session) },
  ], rows, skrzynka.entries.length ? 'Brak wpisów tego rodzaju.' : 'Czarna skrzynka jest pusta: nikt jeszcze nie pytał agenta ani nie zatwierdzał.'));
}

VIEWS.skrzynka = {
  title: 'Czarna skrzynka',
  group: 'baza',
  async load() {
    const res = await getJson('/api/skrzynka?n=200');
    if (!res.ok) { $('skrzynka-body').replaceChildren(apiProblem(res, '/api/skrzynka')); return; }
    skrzynka.entries = res.data.entries || [];
    const count = (k) => skrzynka.entries.filter((e) => e.kind === k).length;
    $('skrzynka-summary').textContent =
      `${skrzynka.entries.length} ostatnich wpisów · ${count('tool_call')} wywołań narzędzi · ${count('permission_decision')} decyzji · zapis tylko do dopisywania`;
    renderSkrzynka();
  },
};

$('skrzynka-filter').replaceChildren(
  h('option', { value: '' }, 'Wszystkie rodzaje'),
  ...Object.entries(KIND).map(([k, v]) => h('option', { value: k }, v)),
);
$('skrzynka-filter').addEventListener('change', (e) => { skrzynka.kind = e.target.value; renderSkrzynka(); });
