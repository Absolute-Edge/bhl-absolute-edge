'use strict';
// Zakładka „Czarna skrzynka”: co asystent i operator robili, po polsku; szczegóły dla technika są zwinięte.
// Dane: GET /api/skrzynka?n=200 → {"entries": [{id, ts, node, session, kind, name, payload}]}, od najnowszych.

const KIND = {
  prompt: 'Pytanie', tool_call: 'Narzędzie', permission_request: 'Prośba o zgodę',
  permission_decision: 'Decyzja', response: 'Odpowiedź', sync: 'Synchronizacja',
};
const NARZEDZIA = {
  situation_overview: 'sytuacja w gminie', impact_analysis: 'skutki w grafie zależności', propose_operational_plan: 'plan operacyjny',
  approve_plan: 'zatwierdzenie planu', read_photo: 'odczyt zdjęcia zeszytu', import_bundle: 'import pakietu',
  find_blocked_resources: 'zablokowane zasoby', forecast_generators: 'prognoza agregatów', facilities_status: 'stan placówek',
  facility_status: 'stan placówki', advise: 'porady na teraz', propose_fuel_plan: 'plan tankowania', record_delivery: 'zapis tankowania',
  fuel_ledger: 'ewidencja tankowań', ingest_source: 'wczytanie Excela', export_bundle: 'zapis pakietu', preview_export: 'podgląd pakietu',
  audit_log: 'czarna skrzynka', show_source: 'źródło wpisu',
};
const DECYZJA = { allow: 'zatwierdził', reject: 'odrzucił', cancelled: 'zamknął bez decyzji' };
const skrzynka = { kind: '', entries: [], key: '' };

function short(text, n = 160) {
  const t = String(text ?? '').replace(/\s+/g, ' ').trim();
  return t.length > n ? `${t.slice(0, n - 1)}…` : t;
}

function skrzynkaKto(e) {
  if (e.kind === 'permission_decision') return e.payload?.operator || 'Operator';
  if (e.kind === 'prompt') return 'Operator';
  if (e.kind === 'sync') return 'System';
  return 'Asystent';
}

function skrzynkaCo(e) {
  const p = e.payload || {};
  switch (e.kind) {
    case 'prompt': return `zapytał: „${short(p.text)}”`;
    case 'tool_call': return [`sprawdził: ${NARZEDZIA[e.name] || 'inne narzędzie'}`,
      p.error ? h('span', { class: 'bad-txt' }, ' (błąd)') : `, ${plural((p.event_ids || []).length, 'wpis', 'wpisy', 'wpisów')} z dziennika`];
    case 'permission_request': return `poprosił o zgodę: ${e.name}`;
    case 'permission_decision': return `${DECYZJA[p.decision] || p.decision}: ${e.name}`;
    case 'response': return [p.verified ? h('span', { class: 'ok-txt' }, '✓ ') : h('span', { class: 'bad-txt' }, '⚠ '), `odpowiedział: „${short(p.text)}”`];
    default: return e.name;
  }
}

// Surowe argumenty i pola wpisu są dla technika: zwinięte pod „Szczegóły dla technika”.
function skrzynkaDetails(e) {
  const p = e.payload || {};
  const kids = [h('div', {}, `sesja ${e.session}`)];
  if (e.kind === 'tool_call') {
    kids.push(h('code', {}, `${e.name}(${JSON.stringify(p.args || {})})`));
    if (p.duration_ms != null) kids.push(h('div', {}, `czas ${p.duration_ms} ms`));
    if (p.error) kids.push(h('div', { class: 'bad-txt' }, p.error));
    if (p.summary) kids.push(h('div', {}, p.summary));
  } else kids.push(h('pre', {}, JSON.stringify(p, null, 1)));
  return techDetails(...kids);
}

function renderSkrzynka() {
  const rows = skrzynka.entries.filter((e) => !skrzynka.kind || e.kind === skrzynka.kind);
  fill($('skrzynka-body'), table([
    { label: 'Kiedy', get: (e) => dayTime(e.ts) },
    { label: 'Kto', get: skrzynkaKto },
    { label: 'Co', get: (e) => h('span', {}, skrzynkaCo(e), skrzynkaDetails(e)) },
    { label: 'Rodzaj', get: (e) => h('span', { class: `kind kind-${e.kind}` }, KIND[e.kind] || e.kind) },
  ], rows, skrzynka.entries.length ? 'Brak wpisów tego rodzaju.' : 'Czarna skrzynka jest pusta: nikt jeszcze nie pytał agenta ani nie zatwierdzał.'));
}

VIEWS.skrzynka = {
  title: 'Czarna skrzynka',
  group: 'baza',
  async load() {
    const res = await getJson('/api/skrzynka?n=200');
    if (!res.ok) { skrzynka.key = ''; fill($('skrzynka-body'), apiProblem(res, '/api/skrzynka')); return; }
    const entries = res.data.entries || [];
    const key = `${entries[0]?.id}|${entries.length}`;
    if (key === skrzynka.key) return; // bez nowych wpisów nie przerysowujemy, żeby otwarte szczegóły zostały otwarte
    skrzynka.key = key;
    skrzynka.entries = entries;
    const count = (k) => entries.filter((e) => e.kind === k).length;
    $('skrzynka-summary').textContent =
      `${plural(entries.length, 'ostatni wpis', 'ostatnie wpisy', 'ostatnich wpisów')} · ${plural(count('tool_call'), 'wywołanie narzędzia', 'wywołania narzędzi', 'wywołań narzędzi')} · ${plural(count('permission_decision'), 'decyzja', 'decyzje', 'decyzji')} · zapis tylko do dopisywania`;
    renderSkrzynka();
  },
};

fill($('skrzynka-filter'),
  h('option', { value: '' }, 'Wszystkie rodzaje'),
  ...Object.entries(KIND).map(([k, v]) => h('option', { value: k }, v)));
$('skrzynka-filter').addEventListener('change', (e) => { skrzynka.kind = e.target.value; renderSkrzynka(); });
