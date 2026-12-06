'use strict';
// Zakładka „Ewidencja”: kto ile wydał i zatankował, na czyje polecenie (krok 5 MVP). Dane: GET /api/ewidencja
// → {"wydania": issue_ledger().data, "paliwo": fuel_ledger().data}. Wpisy dopisuje Air (zatwierdzenie i wydanie), nie ta strona.

VIEWS.ewidencja = {
  title: 'Ewidencja wydań',
  group: 'decyzje',
  async load() {
    const res = await getJson('/api/ewidencja');
    const body = $('ewidencja-body');
    if (!res.ok) { body.replaceChildren(apiProblem(res, '/api/ewidencja')); return; }
    const w = res.data.wydania || {}, p = res.data.paliwo || {};
    const warn = [...(w.ostrzezenia || []), ...(p.ostrzezenia || [])];
    $('ewidencja-summary').textContent =
      `${(w.wydania || []).length} wyjazdów i dostaw · ${(p.tankowania || []).length} tankowań · paliwo ${num(p.razem_wydane_l, 'l')} z planu ${num(p.razem_zaplanowane_l, 'l')}`;
    fill(body,
      warn.length ? h('div', { class: 'alert' }, h('b', {}, 'Przekroczenia planu'), ...warn.map((x) => h('div', {}, `⚠ ${x}`))) : null,
      h('h3', { class: 'sec' }, 'Tankowania agregatów: plan a zatankowane'),
      table([
        { label: 'Plan', get: (r) => r.plan },
        { label: 'Agregat', get: (r) => r.agregat },
        { label: 'Zaplanowane', num: true, get: (r) => num(r.zaplanowane_l, 'l') },
        { label: 'Zatankowane', num: true, get: (r) => num(r.wydane_l, 'l') },
        { label: 'Różnica', num: true, get: (r) => num(r.roznica_l, 'l') },
      ], (p.agregaty || []).map((r) => ({ ...r, _class: r.wydane_l > r.zaplanowane_l ? 'over' : null })), 'Brak zatwierdzonego planu tankowania.'),
      h('h3', { class: 'sec' }, 'Tankowania agregatów: wpisy'),
      table([
        { label: 'Czas', get: (r) => dayTime(r.czas) },
        { label: 'Agregat', get: (r) => r.agregat },
        { label: 'Litry', num: true, get: (r) => num(r.litry, 'l') },
        { label: 'Stacja', get: (r) => r.stacja || '—' },
        { label: 'Kierowca', get: (r) => r.kierowca || '—' },
        { label: 'Zlecił', get: (r) => r.zlecil },
        { label: 'Źródło', get: (r) => evRef(r.event_id) },
      ], [...(p.tankowania || [])].reverse(), 'Brak tankowań w ewidencji.'),
      h('h3', { class: 'sec' }, 'W terenie teraz'),
      table([
        { label: 'Wyjazd', get: (r) => hhmm(r.wyjazd) },
        { label: 'Zasób', get: (r) => r.zasob },
        { label: 'Dokąd', get: (r) => r.do },
        { label: 'W drodze', num: true, get: (r) => num(r.ilosc, r.jm) },
        { label: 'Pojazd', get: (r) => r.pojazd || '—' },
        { label: 'Plan', get: (r) => r.plan },
        { label: 'Źródło', get: (r) => (r.event_ids || []).map(evRef) },
      ], w.w_terenie || [], 'Nic nie jest teraz w drodze.'),
      h('h3', { class: 'sec' }, 'Plan a wydane'),
      table([
        { label: 'Plan', get: (r) => r.plan },
        { label: 'Zasób', get: (r) => r.zasob },
        { label: 'Dokąd', get: (r) => r.do },
        { label: 'Zaplanowane', num: true, get: (r) => num(r.zaplanowane, r.jm) },
        { label: 'Wyjechało', num: true, get: (r) => num(r.wyjechalo, r.jm) },
        { label: 'Dostarczono', num: true, get: (r) => num(r.dostarczono, r.jm) },
      ], (w.pozycje || []).map((r) => ({ ...r, _class: r.dostarczono > r.zaplanowane ? 'over' : null })),
      'Brak zatwierdzonego planu z wydaniami. Plan zatwierdzasz w Air, wydania wpisuje Air albo golab deliver.'),
      h('h3', { class: 'sec' }, 'Wyjazdy i dostawy'),
      table([
        { label: 'Czas', get: (r) => dayTime(r.czas) },
        { label: 'Typ', get: (r) => r.typ },
        { label: 'Zasób', get: (r) => r.zasob },
        { label: 'Skąd', get: (r) => r.od || '—' },
        { label: 'Dokąd', get: (r) => r.do },
        { label: 'Ilość', num: true, get: (r) => num(r.ilosc, r.jm) },
        { label: 'Zlecił', get: (r) => r.zlecil },
        { label: 'Pojazd', get: (r) => r.pojazd || '—' },
        { label: 'Źródło', get: (r) => evRef(r.event_id) },
      ], [...(w.wydania || [])].reverse(), 'Brak wyjazdów i dostaw w ewidencji.'),
    );
  },
};
