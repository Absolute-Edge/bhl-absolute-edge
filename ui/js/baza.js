'use strict';
// Zakładka „Baza danych” (F3), podzakładka „Dziennik”: wpisy od najnowszych, zdanie po polsku zamiast kodów.
// Surowe pola (JSON, id, seq) są w „Szczegółach dla technika”. Dziennik tylko dopisuje: poprawka to nowy wpis.
// Dane: GET /api/zdarzenia?n=1000 → {razem, zdarzenia}. Filtry działają na pobranych wierszach, bez nowego zapytania.

const BAZA_STALE_H = 3; // pomiar starszy niż 3 h wyświetlamy na czerwono: stan na miejscu mógł się już zmienić
const BAZA_MAX = 300;
const BAZA_FILTRY = {
  kto: [['', 'Wszyscy'], ['placowka', 'Placówki'], ['sluzba', 'Służby'], ['gmina', 'Gmina']],
  co: [['', 'Wszystkie wpisy'], ['stan', 'Stan'], ['potrzeba', 'Potrzeba'], ['oferta', 'Oferta'], ['plan', 'Plan'], ['wydanie', 'Wydanie']],
  kiedy: [['', 'Cały dziennik'], ['1h', 'Ostatnia godzina'], ['dzis', 'Dziś']],
};
const baza = { rows: [], razem: 0, key: null, at: 0, kto: '', co: '', kiedy: '' };

// Sprzeczne meldunki z migawki (teraz.js): wpis, który jest jedną z wersji, dostaje ostrzeżenie pod zdaniem.
function bazaConflict(e) {
  const ref = `ev:${e.id.slice(0, 8)}`;
  for (const s of state.snap?.sluzby || []) {
    for (const sp of s.sprzecznosci || []) {
      if (!sp.wersje.some((w) => w.ev === ref)) continue;
      const wersje = sp.wersje.map((w) => `${KANAL[w.kanal] || w.kanal} ${valueText(sp.pole, w.wartosc)}`).join(', ');
      return h('div', { class: 'conflict' }, `⚠ Sprzeczne meldunki, ${fieldLabel(sp.pole)}: ${wersje}; liczymy ${valueText(sp.pole, sp.przyjeta)}`);
    }
  }
  return null;
}

const bazaCols = [
  { label: 'Kiedy', get: (e) => {
    const v = e.value || {};
    const stale = v.czas_pomiaru && Date.now() - new Date(v.czas_pomiaru) > BAZA_STALE_H * 3600000;
    const txt = when(v.czas_pomiaru || e.ts);
    return stale ? h('span', { class: 'bad-txt' }, txt) : txt;
  } },
  { label: 'Kto', get: (e) => [h('b', {}, nameOf(e.skad?.kto || e.node)), ' ', originBadge(e.skad?.kto || e.node, e.skad?.kategoria)] },
  { label: 'Co', get: (e) => [sentence(e), bazaConflict(e)] },
  { label: 'Jak dotarło', get: (e) => howText(e.skad) },
  { label: 'Pewność', get: (e) => certainty(e.skad?.wiarygodnosc) },
  { label: 'Źródło', get: (e) => [evRef(e.id), explainBtn(e.id), techDetails(
    h('p', { class: 'muted' }, `${e.type} · ${e.subject} · węzeł ${e.node} #${e.seq} · autor ${e.author}${e.podpisany ? ' · podpis ✓' : ''}`),
    h('p', {}, h('code', {}, e.source?.file), e.source?.locator ? `, ${e.source.locator}` : ''),
    h('pre', {}, JSON.stringify(e.value, null, 1)))] },
];

function bazaFiltered() {
  const now = new Date();
  return baza.rows.filter((e) => {
    if (baza.kto && e.skad?.kategoria !== baza.kto) return false;
    if (baza.co && CO_TYP[e.type] !== baza.co) return false;
    if (baza.kiedy === '1h' && now - new Date(e.ts) > 3600000) return false;
    if (baza.kiedy === 'dzis' && new Date(e.ts).toDateString() !== now.toDateString()) return false;
    return true;
  });
}

function bazaRender() {
  const shown = bazaFiltered().slice(0, BAZA_MAX);
  $('baza-summary').textContent = `${plural(baza.razem, 'wpis', 'wpisy', 'wpisów')} w dzienniku · pokazuję ${shown.length} · tylko dopisywanie`;
  fill($('baza-body'), table(bazaCols, shown, baza.rows.length
    ? 'Nic nie pasuje do filtra.'
    : 'Dziennik jest pusty: wczytaj dane gminy (golab ingest) albo pakiet z pendrive’a.'));
}

async function loadBaza() {
  const res = await getJson('/api/zdarzenia?n=1000');
  if (!res.ok) { baza.key = null; fill($('baza-body'), apiProblem(res, '/api/zdarzenia')); return; }
  const rows = res.data.zdarzenia || [];
  // Bez zmian w dzienniku nie przerysowujemy, żeby nie zwijać otwartych „Szczegółów dla technika”;
  // co 5 min i tak, bo „2 h temu” w kolumnie Kiedy się starzeje.
  const key = `${res.data.razem}|${rows[0]?.id}|${!!state.snap}`;
  if (key === baza.key && Date.now() - baza.at < 300000) return;
  baza.key = key;
  baza.at = Date.now();
  baza.rows = rows;
  baza.razem = res.data.razem;
  bazaRender();
}

VIEWS.baza = { title: 'Baza danych', load: loadBaza };
onSnapshot.push(() => current === 'baza' && loadBaza()); // pierwsza migawka daje rodzaje służb do plakietek
for (const [key, opcje] of Object.entries(BAZA_FILTRY)) {
  $(`baza-${key}`).replaceChildren(...opcje.map(([v, label]) => h('option', { value: v }, label)));
  $(`baza-${key}`).addEventListener('change', (e) => { baza[key] = e.target.value; bazaRender(); });
}
