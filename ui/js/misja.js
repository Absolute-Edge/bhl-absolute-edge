'use strict';
// Zakładka „Misja” (F5): dokąd jadą patrole i pojazdy. Karty tras z zatwierdzonego planu i mapa niewiedzy
// (gdzie trzeba odebrać pakiet) z migawki; dostępne pojazdy i patrole z dziennika (GET /api/zdarzenia?typ=resource).
// Trasy liczy kod (logistics/routes.py), nie przeglądarka.

const nazwa = (id) => places()[id]?.nazwa || geoNode(id)?.nazwa || id;

function routeCard(t) {
  return h('div', { class: 'card' },
    h('h3', {}, `${routeName(t)}: wyjazd ${hhmm(t.wyjazd)} z ${nazwa(t.baza)} `, originBadge(t.baza), ` · ${t.czas_min} min `,
      h('button', { class: 'btn', onclick: () => showRoute(t) }, 'Pokaż na mapie')),
    table([
      { label: 'Przyjazd', get: (p) => h('b', {}, hhmm(p.przyjazd)) },
      { label: 'Dokąd', get: (p) => nazwa(p.node) },
      { label: 'Co', get: (p) => p.co },
      { label: 'Zapas', num: true, get: (p) => (p.zapas_min == null ? '—' : h('span', { class: p.zapas_min < 15 ? 'bad-txt' : null }, `${p.zapas_min} min`)) },
      { label: 'Przez', get: (p) => (p.przez || []).join(' → ') || '—' },
      { label: 'Źródło', get: (p) => h('span', { class: 'ev' }, (p.zrodla || []).join(', ')) },
    ], t.przystanki || [], 'Brak przystanków.'),
    t.powrot ? h('p', { class: 'muted' }, `Powrót do ${nazwa(t.powrot.node)} o ${hhmm(t.powrot.przyjazd)}`) : null,
    t.air ? h('p', { class: 'st ok' }, `✓ Zatwierdzony w Air: ${t.air.operator || 'operator'}${t.air.zatwierdzono ? `, ${hhmm(t.air.zatwierdzono)}` : ''} `,
      h('span', { class: 'ev' }, `ev:${String(t.air.event_id).slice(0, 8)}`)) : null);
}

// Patrol to kilka zdarzeń „kurier” (pole/wartosc) jednej jednostki; pojazd to jedno zdarzenie „pojazd” z id.
function crews(events) {
  const out = {};
  for (const e of [...events].reverse()) {
    const v = e.value;
    if (e.subject === 'pojazd') out[`p:${v.id}`] = { kto: v.id, rodzaj: v.rodzaj, baza: v.baza, od: v.dostepny_od, ladownosc: num(v.ladownosc, v.jm), id: e.id };
    else if (e.subject === 'kurier') {
      const c = (out[`k:${v.jednostka}`] ||= { kto: v.jednostka, rodzaj: 'patrol', baza: v.jednostka, id: e.id });
      if (v.pole === 'wyjazd') c.od = v.wartosc;
      if (v.pole === 'powrot') c.do = v.wartosc;
      if (v.pole === 'dostepny') c.dostepny = v.wartosc;
    }
  }
  return Object.values(out);
}

async function loadMisja() {
  const s = state.snap, body = $('misja-body');
  if (!s) { waiting(body); return; }
  const trasy = allRoutes(s), nie = s.niewiedza || [];
  const roads = (s.drogi || []).filter((d) => d.stan && d.stan !== 'przejezdna');
  const res = await getJson('/api/zdarzenia?typ=resource&n=200');
  $('misja-summary').textContent = `${trasy.length} kursów w planie · ${nie.length} miejsc bez świeżych danych · ${roads.length} dróg nieprzejezdnych`;
  fill(body,
    h('h3', { class: 'sec' }, 'Kursy z zatwierdzonego planu'),
    trasy.length ? trasy.map(routeCard) : h('p', { class: 'empty' }, 'Brak kursów: karty tras powstają, gdy asystent zaproponuje plan (zatwierdza się go w Air).'),
    h('h3', { class: 'sec' }, 'Po pakiety: gdzie brakuje danych'),
    table([
      { label: 'Jednostka', get: (n) => h('span', {}, h('b', {}, nazwa(n.node)), ' ', originBadge(n.node)) },
      { label: 'Ostatni pakiet', get: (n) => dayTime(n.ostatni) },
      { label: 'Brak od', num: true, get: (n) => (n.wiek_h == null ? 'nigdy' : num(n.wiek_h, 'h')) },
      { label: 'Co zrobić', get: (n) => n.akcja },
      { label: 'Dlaczego', get: (n) => h('span', { class: 'muted' }, n.opis) },
    ], nie.map((n) => ({ ...n, _click: () => places()[n.node] && showOnMap(n.node) })), 'Wszystkie jednostki mają świeże dane.'),
    h('h3', { class: 'sec' }, 'Patrole i pojazdy'),
    res.ok ? table([
      { label: 'Kto', get: (c) => h('b', {}, c.kto) },
      { label: 'Rodzaj', get: (c) => c.rodzaj || '?' },
      { label: 'Baza', get: (c) => h('span', {}, nazwa(c.baza), ' ', originBadge(c.baza)) },
      { label: 'Dostępny', get: (c) => (c.dostepny === false ? h('span', { class: 'bad-txt' }, 'nie') : c.od ? `od ${hhmm(c.od)}${c.do ? ` do ${hhmm(c.do)}` : ''}` : 'tak') },
      { label: 'Ładowność', num: true, get: (c) => c.ladownosc || '—' },
      { label: 'Źródło', get: (c) => evRef(c.id) },
    ], crews(res.data.zdarzenia || []), 'W dzienniku nie ma patroli ani pojazdów.') : apiProblem(res, '/api/zdarzenia'),
    roads.length ? h('h3', { class: 'sec' }, 'Drogi nieprzejezdne') : null,
    roads.length ? table([
      { label: 'Odcinek', get: (d) => h('b', {}, d.odcinek) },
      { label: 'Stan', get: (d) => h('span', { class: 'bad-txt' }, d.stan) },
      { label: 'Skąd → dokąd', get: (d) => `${nazwa(d.od)} → ${nazwa(d.do)}` },
      { label: 'Źródło', get: (d) => h('span', { class: 'ev' }, (d.zrodla || []).join(', ')) },
    ], roads, '') : null);
}

VIEWS.misja = { title: 'Misja', fromSnapshot: true, load: loadMisja };
onSnapshot.push(() => current === 'misja' && loadMisja());
