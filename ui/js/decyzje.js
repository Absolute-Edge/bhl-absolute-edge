'use strict';
// Zakładka „Decyzje” (F4): co czeka na człowieka. Plan operacyjny i kolejka z migawki (state.snap), historia planów
// z dziennika (GET /api/zdarzenia?typ=plan). Zatwierdza się w Air (okno zgody) albo `golab approve`, nie na tej stronie.
// Licznik przy zakładce: pilne pozycje kolejki plus plan czekający na decyzję.

const PLAN_ST = { proposed: 'czeka na decyzję', approved: 'zatwierdzony', rejected: 'odrzucony' };
const POZIOM_PL = { PILNE: 'Pilne', UWAGA: 'Uwaga', BRAK_DANYCH: 'Brak danych', NORMALNE: 'Normalne' };

function updateBadge(s) {
  const n = (s?.kolejka || []).filter((k) => k.poziom === 'PILNE').length + (s?.plan?.status === 'proposed' ? 1 : 0);
  const b = $('decyzje-badge');
  b.hidden = !n;
  b.textContent = n;
}

function planCard(plan) {
  if (!plan) return h('p', { class: 'empty' }, 'Plan operacyjny nie jest jeszcze policzony. Kolejka niżej pokazuje, co jest pilne.');
  return h('div', { class: 'card' },
    h('h3', {}, `${plan.id}: ${PLAN_ST[plan.status] || plan.status}${plan.operator ? ` (${plan.operator})` : ''}`),
    table([
      { label: 'Potrzeba', get: (x) => h('b', {}, x.potrzeba) },
      { label: 'Zasób', get: (x) => x.zasob },
      { label: 'Skąd', get: (x) => x.od || '—' },
      { label: 'Dokąd', get: (x) => x.do || '—' },
      { label: 'Ilość', num: true, get: (x) => num(x.ilosc, x.jm) },
      { label: 'Pojazd', get: (x) => x.pojazd || '—' },
      { label: 'Przyjazd', get: (x) => hhmm(x.przyjazd) },
    ], plan.przydzialy || [], 'Plan nie ma przydziałów.'),
    ...(plan.niezaspokojone || []).map((x) => h('div', { class: 'bad-txt' }, `✗ ${x.potrzeba}: ${x.powod}`)),
    ...(plan.ostrzezenia || []).map((x) => h('div', {}, `⚠ ${x}`)),
    plan.status === 'proposed' ? h('p', { class: 'note' }, 'Zatwierdź w Air (okno zgody). Dopiero po zgodzie pojazdy dostają karty tras.') : null);
}

function queueTable(kol) {
  return table([
    { label: 'Poziom', get: (k) => h('span', { class: 'lvl' }, qSym(k.poziom), POZIOM_PL[k.poziom] || k.poziom) },
    { label: 'Co zdecydować', get: (k) => h('span', {}, h('b', {}, k.czynnosc), h('br'), h('span', { class: 'muted' }, k.skutek)) },
    { label: 'Termin', get: (k) => (k.termin_min
      ? h('span', {}, h('b', {}, span(k.termin_min, k.termin_max)), h('br'), h('span', { class: 'muted' }, inTime(k.termin_min)))
      : '—') },
    { label: 'Ludzie', num: true, get: (k) => k.ludzie ?? '—' },
    { label: 'Odblokowuje', get: (k) => (k.odblokowuje || []).join(', ') || '—' },
    { label: 'Dane', get: (k) => age(k.wiek_min) },
    { label: 'Źródło', get: (k) => h('span', { class: 'ev' }, (k.zrodla || []).join(', ')) },
  ], kol.map((k) => ({ ...k, _class: k.poziom === 'PILNE' ? 'over' : null })), 'Nic nie czeka: kolejka jest pusta.');
}

function historyTable(res) {
  if (!res.ok) return apiProblem(res, '/api/zdarzenia');
  return table([
    { label: 'Czas', get: (e) => dayTime(e.ts) },
    { label: 'Plan', get: (e) => h('b', {}, e.value.id || '?') },
    { label: 'Rodzaj', get: (e) => (e.subject === 'plan_paliwowy' ? 'tankowanie' : e.subject) },
    { label: 'Status', get: (e) => {
      const st = e.value.status || 'proposed';
      return h('span', { class: st === 'approved' ? 'ok-txt' : st === 'rejected' ? 'bad-txt' : null }, PLAN_ST[st] || st);
    } },
    { label: 'Kto', get: (e) => e.value.operator || e.author },
    { label: 'Źródło', get: (e) => evRef(e.id) },
  ], res.data.zdarzenia || [], 'Nikt jeszcze nie proponował ani nie zatwierdzał planów.');
}

async function loadDecyzje() {
  const s = state.snap, body = $('decyzje-body');
  if (!s) { waiting(body); return; }
  const kol = s.kolejka || [];
  const res = await getJson('/api/zdarzenia?typ=plan&n=50');
  const red = kol.filter((k) => k.poziom === 'PILNE').length;
  $('decyzje-summary').textContent = `${red} pilne · ${kol.length} w kolejce · plan: ${s.plan ? PLAN_ST[s.plan.status] || s.plan.status : 'nie policzony'}`;
  fill(body,
    h('h3', { class: 'sec' }, 'Plan do zatwierdzenia'), planCard(s.plan),
    h('h3', { class: 'sec' }, 'Kolejka (liczy kod, przyczyny przed skutkami)'), queueTable(kol),
    h('h3', { class: 'sec' }, 'Historia decyzji o planach'), historyTable(res));
}

VIEWS.decyzje = { title: 'Decyzje', fromSnapshot: true, load: loadDecyzje };
onSnapshot.push((s) => { updateBadge(s); if (current === 'decyzje') loadDecyzje(); });
