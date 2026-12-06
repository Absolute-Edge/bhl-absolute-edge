'use strict';
// Baza › „Sprzęt i zasoby”: co jest w gminie, czyje to, skąd o tym wiemy i czy jest dostępne teraz.
// Dane: GET /api/sprzet → {teraz, podsumowanie, sprzet: [...]}. Widok nic nie liczy, tylko pokazuje wpisy z API.

const sprzet = { filtr: '', rows: [], key: '' };

// Ilość przy nazwie: moc, potem ładowność (zero to brak danych), potem ilość.
function sprzetAmount(r) {
  if (r.moc_kw != null) return ` ${num(r.moc_kw, 'kW')}`;
  if (r.ladownosc) return ` ${num(r.ladownosc, r.jm)}`;
  if (r.ilosc != null) return ` ${num(r.ilosc, r.jm)}`;
  return '';
}

// Prawdziwe id sprzętu (agregat, beczkowóz); „budowlana-polna:ON” i „patrol kpp” to nazwy wewnętrzne.
const eqRealId = (id) => !!id && !id.includes(':') && !id.startsWith('patrol ');

function sprzetAvail(r) {
  if (r.dostepny === false) return h('span', { class: 'bad-txt' }, 'niedostępny');
  const okno = [r.dostepny_od && `od ${hhmm(r.dostepny_od)}`, r.dostepny_do && `do ${hhmm(r.dostepny_do)}`].filter(Boolean).join(' ');
  return okno || (r.dostepny === true ? 'tak' : h('span', { class: 'muted' }, 'brak danych'));
}

const sprzetCols = [
  { label: 'Co', get: (r) => h('span', {}, h('b', {}, resName(r.co)), sprzetAmount(r), eqRealId(r.id) ? h('div', { class: 'muted' }, r.id) : null) },
  { label: 'Czyje', get: (r) => h('span', {}, `${nameOf(r.wlasciciel) !== r.wlasciciel ? nameOf(r.wlasciciel) : r.nazwa_wlasciciela || r.wlasciciel} `, originBadge(r.wlasciciel, r.kategoria)) },
  { label: 'Skąd wiemy', get: (r) => h('span', {}, howText(r.skad), h('br'), 'pewność: ', certainty(r.skad?.wiarygodnosc)) },
  { label: 'Dostępny', get: (r) => h('span', {}, sprzetAvail(r), r.zajety_w_planie ? [h('br'), h('b', {}, `zajęty w planie ${r.zajety_w_planie}`)] : null) },
  { label: 'Gdzie teraz', get: (r) => nameOf(r.gdzie) },
  { label: 'Źródło', get: (r) => h('span', {}, h('span', { class: 'ev' }, (r.zrodla || []).join(', ')), explainBtn(r.zrodla?.[0]),
    techDetails(h('div', {}, `id ${r.id} · właściciel ${r.wlasciciel} · gdzie ${r.gdzie}`), h('div', {}, `plik ${r.skad?.plik || '?'}`))) },
];

function sprzetRender() {
  const all = sprzet.rows;
  const busy = all.filter((r) => r.zajety_w_planie).length, off = all.filter((r) => r.dostepny === false).length;
  $('sprzet-summary').textContent = `${plural(all.length, 'pozycja', 'pozycje', 'pozycji')} · ${plural(busy, 'zajęta', 'zajęte', 'zajętych')} w planie · ${plural(off, 'niedostępna', 'niedostępne', 'niedostępnych')}`;
  const rows = sprzet.filtr ? all.filter((r) => r.kategoria === sprzet.filtr) : all;
  fill($('sprzet-body'), table(sprzetCols, rows,
    'Brak sprzętu w danych gminy. Wczytaj agregaty (agregaty.xlsx), meldunki służb albo pakiety placówek.'));
}

async function loadSprzet() {
  const res = await getJson('/api/sprzet');
  if (!res.ok) { sprzet.key = ''; fill($('sprzet-body'), apiProblem(res, '/api/sprzet')); return; }
  const rows = res.data.sprzet || [];
  const key = `${!!state.snap}|${JSON.stringify(rows)}`;
  if (key === sprzet.key) return; // bez zmian nie przerysowujemy, żeby otwarte „Szczegóły dla technika” zostały otwarte
  sprzet.key = key;
  sprzet.rows = rows;
  sprzetRender();
}

fill($('sprzet-filtr'), h('option', { value: '' }, 'Sprzęt wszystkich'),
  ...[['placowka', 'Sprzęt placówek'], ['sluzba', 'Sprzęt służb'], ['gmina', 'Sprzęt gminy']].map(([v, t]) => h('option', { value: v }, t)));
$('sprzet-filtr').addEventListener('change', (e) => { sprzet.filtr = e.target.value; sprzetRender(); });

VIEWS.sprzet = { title: 'Sprzęt i zasoby', group: 'baza', load: loadSprzet };
onSnapshot.push(() => current === 'sprzet' && loadSprzet()); // pierwsza migawka daje rodzaje służb do plakietek
