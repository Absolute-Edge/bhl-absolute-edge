'use strict';
// Zakładka „Pakiety”: historia importów z pendrive'a (zdarzenia import_pakietu zapisywane przez apply_bundle).
// Dane: GET /api/pakiety → {"importy": [{od, plik, pakiet, utworzony, zaimportowano, zdarzen, dodane, duplikaty, podpisany, event_id}]}.

VIEWS.pakiety = {
  title: 'Pakiety',
  group: 'misja',
  async load() {
    const res = await getJson('/api/pakiety');
    const body = $('pakiety-body');
    if (!res.ok) { body.replaceChildren(apiProblem(res, '/api/pakiety')); return; }
    const rows = res.data.importy || [];
    const senders = new Set(rows.map((r) => r.od));
    const unsigned = rows.filter((r) => !r.podpisany).length;
    $('pakiety-summary').textContent = `${rows.length} importów od ${senders.size} placówek${unsigned ? ` · ${unsigned} bez podpisu` : ''}`;
    body.replaceChildren(table([
      { label: 'Wczytano', get: (r) => dayTime(r.zaimportowano) },
      { label: 'Od', get: (r) => h('b', {}, r.od) },
      { label: 'Plik', get: (r) => h('code', {}, r.plik) },
      { label: 'Utworzony', get: (r) => dayTime(r.utworzony) },
      { label: 'Zdarzeń', num: true, get: (r) => r.zdarzen },
      { label: 'Nowe', num: true, get: (r) => r.dodane },
      { label: 'Duplikaty', num: true, get: (r) => r.duplikaty },
      { label: 'Podpis', get: (r) => (r.podpisany ? h('span', { class: 'ok-txt' }, '✓ podpisany') : h('span', { class: 'bad-txt' }, '⚠ bez podpisu')) },
      { label: 'Źródło', get: (r) => evRef(r.event_id) },
    ], rows, 'Nie wczytano jeszcze żadnego pakietu. Wczytaj plik .golab przyciskiem obok albo przeciągnij go na stronę.'));
  },
};

$('pkg-file-2').addEventListener('change', (e) => { upload(e.target.files[0]); e.target.value = ''; });
