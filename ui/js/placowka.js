'use strict';
// Zakładka „Placówka”: na węźle placówki pokazuje właścicielowi, co pójdzie do gminy, a co zostaje u niego
// (biała lista profilu, preview_export + offer_kept). Tylko podgląd: pakiet zapisuje się po zgodzie w Air albo golab export.
// Dane: GET /api/placowka?do=gmina → {"node", "do", "zdarzenia": [{id, subject, plik, miejsce, wychodzi: {...}, zostaje: [...]}],
//                                     "oferta_zostaje": ["..."]}; 400, gdy węzeł nie ma profilu placówki (np. gmina).

const show = (v) => (v == null ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v));

function fieldList(obj) {
  const entries = Object.entries(obj || {}).filter(([k]) => !k.startsWith('_'));
  if (!entries.length) return h('span', { class: 'muted' }, 'nic');
  return h('span', { class: 'fields' }, entries.map(([k, v]) => h('span', { class: 'field out' }, `${k}: ${show(v)}`)));
}

VIEWS.placowka = {
  title: 'Placówka',
  group: 'jednostki',
  async load() {
    const res = await getJson('/api/placowka?do=gmina');
    const body = $('placowka-body');
    if (res.status === 400) {
      $('placowka-summary').textContent = '';
      body.replaceChildren(h('p', { class: 'empty' },
        `${res.data.blad || 'Ten węzeł nie ma profilu placówki.'} Ten widok jest dla laptopa placówki: uruchom tam golab serve --node <placówka> (np. apteka-lipowa).`));
      return;
    }
    if (!res.ok) { body.replaceChildren(apiProblem(res, '/api/placowka')); return; }
    const d = res.data, rows = d.zdarzenia || [];
    const out = rows.filter((r) => Object.keys(r.wychodzi || {}).length);
    $('placowka-summary').textContent = `${d.node} → ${d.do} · ${out.length} z ${rows.length} wpisów wychodzi (tylko pola z białej listy)`;
    fill(body,
      h('p', { class: 'note' }, 'Podgląd. Pakiet na pendrive powstaje dopiero po Twojej zgodzie w Air albo przez golab export. Ceny, obroty, dane klientów i nazwiska nigdy nie opuszczają placówki.'),
      (d.oferta_zostaje || []).length
        ? h('div', { class: 'keep' }, h('b', {}, 'Z oferty zostaje u Ciebie'), ...(d.oferta_zostaje || []).map((x) => h('div', {}, x)))
        : null,
      table([
        { label: 'Wpis', get: (r) => h('span', {}, h('b', {}, r.subject), h('br'), h('span', { class: 'muted' }, `${r.plik}, ${r.miejsce}`)) },
        { label: 'Wychodzi do gminy', get: (r) => fieldList(r.wychodzi) },
        { label: 'Zostaje w placówce', get: (r) => ((r.zostaje || []).length
          ? h('span', { class: 'fields' }, r.zostaje.map((k) => h('span', { class: 'field keep' }, k)))
          : h('span', { class: 'muted' }, 'nic')) },
        { label: 'Źródło', get: (r) => evRef(r.id) },
      ], rows, 'W dzienniku placówki nie ma jeszcze wpisów. Wczytaj kartę placówki (golab ingest).'),
    );
  },
};
