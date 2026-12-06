'use strict';
// Jednostki › Służby (#192): jedna karta na służbę (policja, straż, SAR, wojsko, szpital): co oferuje, co zgłosiła
// i czy jej meldunki się zgadzają. Dane: state.snap.sluzby z GET /api/snapshot co 5 s; liczy tylko backend.

const SVC_STALE_H = 3; // meldunek starszy niż tyle godzin jest czerwony i liczy się jako „bez świeżego”

function svcOffer(r) {
  const items = [
    ...Object.entries(r.zasoby || {}).map(([pole, v]) => fieldText(pole, v) || 'inne dane'),
    r.kurier && `${r.kurier.dostepny ? 'patrol dostępny' : 'patrol niedostępny'}${r.kurier.wyjazd || r.kurier.powrot
      ? ` od ${hhmm(r.kurier.wyjazd)} do ${hhmm(r.kurier.powrot)}` : ''}`,
  ].filter(Boolean);
  return items.length ? h('ul', {}, items.map((t) => h('li', {}, t)))
    : h('p', { class: 'muted' }, 'nic nie zgłosiła');
}

function svcCard(r) {
  const name = nameOf(r.id); // ta sama nazwa co na mapie
  const stan = Object.entries(r.stan || {});
  return h('div', { class: 'card', onclick: () => showService(r.id), title: 'Pokaż bazę na mapie' },
    h('h3', {}, name, originBadge(r.id)),
    h('p', {},
      h('span', { class: r.wiek_h > SVC_STALE_H ? 'bad-txt' : null }, `Ostatni meldunek: ${r.ostatni_meldunek ? when(r.ostatni_meldunek) : 'nigdy'}`),
      ` · kanał: ${(r.kanaly || []).map((k) => KANAL[k] || 'inny kanał').join(', ') || '?'} · pewność: `, certainty(r.wiarygodnosc)),
    h('b', {}, 'Co oferuje:'), svcOffer(r),
    stan.length > 0 && h('div', {}, h('b', {}, 'Stan:'), h('ul', {}, stan.map(([pole, v]) => h('li', {}, fieldText(pole, v) || 'inne dane')))),
    (r.sprzecznosci || []).map(({ pole, przyjeta, wersje }) => h('div', { class: 'conflict' },
      `⚠ Sprzeczne meldunki, ${fieldLabel(pole)}: ${wersje.map((w) => `${KANAL[w.kanal] || w.kanal} ${valueText(pole, w.wartosc)}`).join(', ')}; liczymy ${valueText(pole, przyjeta)}`)),
    h('div', { class: 'ev' }, (r.zrodla || []).join(', ')));
}

function renderSluzby() {
  const s = state.snap, body = $('sluzby-body');
  if (!s) { waiting(body); return; }
  if (!s.sluzby) {
    $('sluzby-summary').textContent = '';
    fill(body, h('p', { class: 'empty' }, 'Ten widok czeka na listę służb w migawce (snapshot.sluzby). Uruchom nowszy golab serve.'));
    return;
  }
  const rows = s.sluzby;
  const sprzeczne = rows.reduce((n, r) => n + (r.sprzecznosci || []).length, 0);
  const stare = rows.filter((r) => r.wiek_h == null || r.wiek_h > SVC_STALE_H).length;
  $('sluzby-summary').textContent = `${plural(rows.length, 'służba', 'służby', 'służb')} · ${plural(sprzeczne, 'sprzeczny meldunek', 'sprzeczne meldunki', 'sprzecznych meldunków')} · ${stare} bez świeżego meldunku`;
  fill(body, rows.length
    ? h('div', { class: 'svc-cards' }, rows.map(svcCard))
    : h('p', { class: 'empty' }, 'Brak służb w danych gminy. Wczytaj rejestr służb (sluzby.xlsx) i meldunki (meldunki.xlsx).'));
}

VIEWS.sluzby = { title: 'Służby', group: 'jednostki', fromSnapshot: true, load: renderSluzby };
onSnapshot.push(() => current === 'sluzby' && renderSluzby());
