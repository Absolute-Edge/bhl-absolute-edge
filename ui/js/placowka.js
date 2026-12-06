'use strict';
// Jednostki › „Przekazania” (#178): co placówka A wysłała placówce B, na czyje polecenie i czy dotarło.
// Dane: GET /api/ewidencja → wydania.wydania [{czas, typ: wyjazd|dostawa, zasob, od, do, ilosc, jm, zlecil, pojazd, plan,
// event_id}]. Wpisy powstają po zgodzie na plan (Air, golab approve / deliver; do pokazu scripts/demo_przekazania.py).
// Na laptopie placówki pod spodem zostaje podgląd eksportu: GET /api/placowka?do=gmina (biała lista profilu);
// na węźle bez profilu (gmina) API zwraca 400 i ta część znika.

const show = (v) => (v == null ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v));
// Służby nie są placówkami rejestru, więc nie ma ich w migawce.
const SLUZBY = { 'osp-lesna': 'OSP (jednostka gminy)', kpp: 'Policja, patrol KPP' };
const kto = (id) => places()[id]?.nazwa || SLUZBY[id] || id || '?';
const przek = { filtr: '' };
// 1 przekazanie, 2–4 przekazania, 5+ (i 12–14) przekazań
const odm = (n, one, few, many) => `${n} ${n === 1 ? one : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? few : many}`;

function fieldList(obj) {
  const entries = Object.entries(obj || {}).filter(([k]) => !k.startsWith('_'));
  if (!entries.length) return h('span', { class: 'muted' }, 'nic');
  return h('span', { class: 'fields' }, entries.map(([k, v]) => h('span', { class: 'field out' }, `${k}: ${show(v)}`)));
}

// Wyjazd i dostawa tej samej pozycji planu to jedno przekazanie; bez dostawy jest „w drodze”.
function transfers(wydania) {
  const out = {};
  for (const w of wydania) {
    const t = (out[`${w.plan}|${w.zasob}|${w.od}|${w.do}`] ||= { ...w, wyjazd: null, dostawa: null, ids: [] });
    t[w.typ] = w.czas;
    t.ids.push(w.event_id);
    if (w.typ === 'wyjazd') { t.pojazd = w.pojazd; t.zlecil = w.zlecil; }
  }
  return Object.values(out).sort((a, b) => String(b.wyjazd || b.dostawa).localeCompare(String(a.wyjazd || a.dostawa)));
}

function transferTable(rows) {
  return table([
    { label: 'Stan', get: (t) => (t.dostawa ? h('span', { class: 'st ok' }, 'dostarczono') : h('span', { class: 'st road' }, 'w drodze')) },
    { label: 'Co', get: (t) => h('b', {}, `${t.zasob} · ${num(t.ilosc, t.jm)}`) },
    { label: 'Skąd → dokąd', get: (t) => h('span', {}, kto(t.od), h('span', { class: 'muted' }, ' → '), h('b', {}, kto(t.do))) },
    { label: 'Pojazd', get: (t) => t.pojazd || 'odbiór własny' },
    { label: 'Na polecenie', get: (t) => t.zlecil },
    { label: 'Wyjazd', get: (t) => (t.wyjazd ? hhmm(t.wyjazd) : '—') },
    { label: 'Dostawa', get: (t) => (t.dostawa ? hhmm(t.dostawa) : '—') },
    { label: 'Źródło', get: (t) => h('span', {}, ...t.ids.map((id) => [evRef(id), ' '])) },
  ], rows, przek.filtr ? 'Ta placówka niczego nie wysłała ani nie dostała.' : 'Brak przekazań: pojawią się po zgodzie na plan i pierwszym wyjeździe.');
}

function filterSelect(all) {
  const ids = [...new Set(all.flatMap((t) => [t.od, t.do]))].sort((a, b) => kto(a).localeCompare(kto(b), 'pl'));
  const sel = $('placowka-filtr');
  fill(sel, h('option', { value: '' }, 'Wszystkie placówki'), ...ids.map((id) => h('option', { value: id }, kto(id))));
  sel.value = ids.includes(przek.filtr) ? przek.filtr : '';
  sel.hidden = !ids.length;
}

async function exportPreview() {
  const res = await getJson('/api/placowka?do=gmina');
  if (res.status === 400) return null; // węzeł gminy: nie eksportuje, więc nie ma czego podglądać
  if (!res.ok) return apiProblem(res, '/api/placowka');
  const d = res.data, rows = d.zdarzenia || [];
  return [
    h('h3', { class: 'sec' }, `Co wychodzi z tej placówki do gminy (${d.node} → ${d.do})`),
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
  ];
}

async function loadPrzekazania() {
  const [res, preview] = await Promise.all([getJson('/api/ewidencja'), exportPreview()]);
  const body = $('placowka-body');
  if (!res.ok) { fill(body, apiProblem(res, '/api/ewidencja'), preview); return; }
  const all = transfers(res.data.wydania?.wydania || []);
  filterSelect(all);
  const f = przek.filtr, rows = f ? all.filter((t) => t.od === f || t.do === f) : all;
  const road = all.filter((t) => !t.dostawa).length;
  const n = all.length - road;
  $('placowka-summary').textContent = `${odm(all.length, 'przekazanie', 'przekazania', 'przekazań')} · ${odm(n, 'dostarczone', 'dostarczone', 'dostarczonych')} · ${road} w drodze`;
  fill(body,
    f ? h('p', { class: 'note' }, h('b', {}, kto(f)), `: wysłała ${rows.filter((t) => t.od === f).length}, dostała ${rows.filter((t) => t.do === f).length}.`) : null,
    transferTable(rows),
    preview);
}

$('placowka-filtr').addEventListener('change', (e) => { przek.filtr = e.target.value; loadPrzekazania(); });

VIEWS.placowka = { title: 'Przekazania', group: 'jednostki', load: loadPrzekazania };
