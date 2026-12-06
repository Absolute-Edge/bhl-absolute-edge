'use strict';
// Wspólne dla wszystkich zakładek: adres API, budowanie DOM, czas, komunikaty, zakładki pod #hash, tryb nocny.
// Dashboard nic nie liczy i niczego nie zatwierdza: dane daje `golab serve`, decyzje zostają w Air.

const API = new URLSearchParams(location.search).get('api') || 'http://127.0.0.1:8765';
const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style') el.style.cssText = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}

// Czas: zawsze godzina zegarowa, brak danych to „?”, nigdy 0.
const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit' }) : '?');
const dayTime = (iso) => (iso ? new Date(iso).toLocaleString('pl-PL', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' }) : '?');
const span = (a, b) => (!a ? '—' : hhmm(a) === hhmm(b) || !b ? hhmm(a) : `${hhmm(a)}–${hhmm(b)}`);
function inTime(iso) {
  if (!iso) return '';
  const min = Math.round((new Date(iso) - Date.now()) / 60000);
  if (min <= 0) return 'już minął';
  return min < 60 ? `za ${min} min` : `za ${Math.floor(min / 60)} h ${min % 60} min`;
}
const age = (min) => (min == null ? 'nigdy' : min < 60 ? `${min} min temu` : `${(min / 60).toFixed(1).replace('.', ',')} h temu`);
const num = (x, jm) => (x == null ? '?' : `${String(Math.round(x * 100) / 100).replace('.', ',')}${jm ? ' ' + jm : ''}`);
const evRef = (id) => (id ? h('span', { class: 'ev', title: id }, `ev:${id.slice(0, 8)}`) : null);
// „07:40, 2 h temu”: godzina zegarowa i wiek.
// Odmiana po liczbie: „1 nowy wpis”, „3 nowe wpisy”, „5 nowych wpisów” (12–14 i 0 jak 5).
const plural = (n, one, few, many) => `${n} ${n === 1 ? one : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? few : many}`;
const when = (iso) => (iso ? `${hhmm(iso)}, ${age(Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000)))}` : '?');

// Pochodzenie faktu (#187): placówka, gmina albo służba według rodzaju. Litera to znacznik bazy służby na mapie,
// a klasa ob-* daje ten sam kolor plakietce i znacznikowi (style.css), więc legenda mapy tłumaczy oba.
const ORIGIN = {
  placowka: { label: 'Placówka', cls: 'placowka' }, gmina: { label: 'Gmina', cls: 'gmina' },
  sluzba: { label: 'Służba', cls: 'sluzba', letter: '?' },
  policja: { label: 'Policja', cls: 'policja', letter: 'P' }, psp: { label: 'Straż', cls: 'straz', letter: 'S' },
  osp: { label: 'Straż', cls: 'straz', letter: 'S' }, sar: { label: 'SAR', cls: 'sar', letter: 'R' },
  wojsko: { label: 'Wojsko', cls: 'wojsko', letter: 'W' }, szpital: { label: 'Szpital', cls: 'szpital' },
};

// Rodzaj z migawki (sluzby[].rodzaj, placowki[].kategoria) jest dokładniejszy niż kategoria z API; bez migawki kategoria.
function originKind(id, kategoria) {
  const s = typeof state === 'undefined' ? null : state.snap;
  const svc = (s?.sluzby || []).find((r) => r.id === id), p = (s?.placowki || []).find((r) => r.id === id);
  if (svc?.rodzaj) return svc.rodzaj;
  if (p?.typ === 'szpital') return 'szpital';
  if (svc) return 'sluzba';
  return p?.kategoria || kategoria || null;
}

function originBadge(id, kategoria) {
  const o = ORIGIN[originKind(id, kategoria)];
  return o ? h('span', { class: `ob ob-${o.cls}` }, o.label) : null;
}

// Nazwa dla człowieka: placówka, służba, punkt z podkładu mapy; id tylko, gdy nic nie wiemy.
function nameOf(id) {
  const s = typeof state === 'undefined' ? null : state.snap;
  const svc = (s?.sluzby || []).find((r) => r.id === id);
  return (s?.placowki || []).find((p) => p.id === id)?.nazwa || (svc && svc.nazwa !== id ? svc.nazwa : null)
    || (typeof geoNode === 'function' ? geoNode(id)?.nazwa : null) || id || '?';
}

// „Wyjaśnij” (#191): pytanie o wpis trafia do czatu na mapie (ask z teraz.js); pochodzenie w odpowiedzi daje backend.
function explain(id) {
  location.hash = '#mapa';
  ask(`Wyjaśnij wpis ev:${String(id).replace(/^ev:/, '').slice(0, 8)}`);
}
const explainBtn = (id) => (id ? h('button', { class: 'btn mini', type: 'button', onclick: () => explain(id) }, 'Wyjaśnij') : null);

// Surowe pola (JSON, subject, id węzłów, seq) są dla technika: zwinięte pod jednym przyciskiem.
const techDetails = (...kids) => h('details', { class: 'tech' }, h('summary', {}, 'Szczegóły dla technika'), ...kids);

// GET z API. Zwraca {ok, status, data}; brak połączenia to status 0. Nie rzuca wyjątków.
async function getJson(path) {
  try {
    const r = await fetch(`${API}${path}`, { cache: 'no-store' });
    return { ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) };
  } catch {
    return { ok: false, status: 0, data: {} };
  }
}

// Wspólny stan, gdy adres jeszcze nie istnieje albo serwer nie odpowiada.
function apiProblem(res, path) {
  if (res.status === 404) return h('p', { class: 'empty' }, `Ten widok czeka na adres GET ${path} w golab serve (nowsza wersja API).`);
  if (res.status === 0) return h('p', { class: 'empty bad-txt' }, 'Brak połączenia z golab serve. Uruchom serwer i odśwież.');
  return h('p', { class: 'empty bad-txt' }, `Błąd ${res.status}: ${res.data.blad || 'nieznany'}`);
}

// replaceChildren zamienia null na tekst „null”, więc puste części widoku pomijamy tutaj.
function fill(el, ...kids) { el.replaceChildren(...kids.flat().filter((k) => k != null && k !== false)); }

function table(cols, rows, empty) {
  if (!rows.length) return h('p', { class: 'empty' }, empty);
  return h('table', { class: 'tbl' },
    h('thead', {}, h('tr', {}, cols.map((c) => h('th', { class: c.num ? 'num' : null }, c.label)))),
    h('tbody', {}, rows.map((r) => h('tr', { class: [r._class, r._click && 'click'].filter(Boolean).join(' ') || null, onclick: r._click }, cols.map((c) => h('td', { class: c.num ? 'num' : null }, c.get(r)))))));
}

function toast(text, err) {
  const t = $('toast');
  t.textContent = text;
  t.className = `toast${err ? ' err' : ''}`;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, err ? 12000 : 7000);
}

// Import pakietu jest na „Teraz” i na „Pakiety”; po udanym imporcie odświeżamy wszystko.
const onImported = [];
async function upload(file) {
  if (!file) return;
  try {
    const r = await fetch(`${API}/api/import?plik=${encodeURIComponent(file.name)}`, {
      method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
    });
    const j = await r.json().catch(() => ({}));
    if (r.ok) {
      toast(`Wczytano ${j.plik} od ${j.od}: nowe ${j.dodane}, duplikaty ${j.duplikaty}, ${j.podpisany ? 'podpisany' : 'bez podpisu'}.`);
      onImported.forEach((fn) => fn());
    } else toast(`Odrzucony: ${j.blad || `HTTP ${r.status}`}`, true);
  } catch {
    toast('Brak połączenia z golab serve: pakiet nie został wczytany.', true);
  }
}

// Zakładki: każdy widok rejestruje się w VIEWS z funkcją load(); aktywny widok odświeża się co REFRESH_MS.
// Widok z group: '<zakładka>' to podzakładka tej zakładki górnej (w pasku górnym podświetla się wtedy ona).
// onSnapshot: widoki zbudowane na migawce (Jednostki, Decyzje, Misja) i licznik przy „Decyzjach” odświeża poll() z teraz.js.
const VIEWS = {};
const REFRESH_MS = 10000;
const KEYS = { F1: 'mapa', F2: 'jednostki', F3: 'baza', F4: 'decyzje', F5: 'misja' };
const onSnapshot = [];
let current = null;

// Podzakładki według kroków pracy sztabu (#178): jednostka → audyt → decyzja i jej skutek → misja i jej wynik.
// Nowy widok: plik ui/js/<widok>.js z VIEWS.<widok> = { title, group, load }, sekcja <main id="view-<widok>">
// w index.html i para [widok, etykieta] tutaj. Pierwsza para to widok samej zakładki górnej.
const SUBTABS = {
  jednostki: [['jednostki', 'Placówki'], ['sluzby', 'Służby'], ['placowka', 'Przekazania']],
  baza: [['baza', 'Dziennik'], ['sprzet', 'Sprzęt i zasoby'], ['skrzynka', 'Czarna skrzynka']],
  decyzje: [['decyzje', 'Do decyzji'], ['ewidencja', 'Ewidencja wydań']],
  misja: [['misja', 'Trasy i patrole'], ['pakiety', 'Pakiety']],
};

function renderSubtabs(top, name) {
  const nav = $('subtabs'), tabs = (SUBTABS[top] || []).filter(([v]) => VIEWS[v]);
  nav.hidden = tabs.length < 2;
  if (nav.hidden) return;
  nav.setAttribute('aria-label', VIEWS[top]?.title || top);
  fill(nav, ...tabs.map(([v, label]) => h('a', { href: `#${v}`, 'aria-current': v === name ? 'page' : 'false' }, label)));
}

function showView(name) {
  if (name === 'teraz') name = 'mapa'; // stary adres z PR #157
  if (!VIEWS[name]) name = 'mapa';
  current = name;
  const top = VIEWS[name].group || name;
  document.body.dataset.view = top; // kolor podstrony (style.css)
  for (const [key, v] of Object.entries(VIEWS)) {
    $(`view-${key}`).hidden = key !== name;
    if (key === name) document.title = `gołąb.ai · ${v.title}`;
  }
  document.querySelectorAll('.tabs a').forEach((a) => a.setAttribute('aria-current', a.dataset.view === top ? 'page' : 'false'));
  renderSubtabs(top, name);
  VIEWS[name].load?.();
}

const live = () => current && !VIEWS[current].fromSnapshot;

function startApp() {
  $('night').addEventListener('click', () => {
    const on = document.body.classList.toggle('night');
    $('night').setAttribute('aria-pressed', String(on));
    localStorage.setItem('golab-night', on ? '1' : '');
  });
  if (localStorage.getItem('golab-night')) { document.body.classList.add('night'); $('night').setAttribute('aria-pressed', 'true'); }
  window.addEventListener('dragover', (e) => { e.preventDefault(); document.body.classList.add('drag'); });
  window.addEventListener('dragleave', () => document.body.classList.remove('drag'));
  window.addEventListener('drop', (e) => { e.preventDefault(); document.body.classList.remove('drag'); upload(e.dataTransfer.files[0]); });
  onImported.push(() => live() && VIEWS[current].load?.());
  window.addEventListener('keydown', (e) => {
    if (!KEYS[e.key] || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault(); // F1 (pomoc) i F5 (przeładowanie) przełączają zakładki, jak w makiecie
    location.hash = KEYS[e.key];
  });
  window.addEventListener('hashchange', () => showView(location.hash.slice(1)));
  showView(location.hash.slice(1));
  setInterval(() => live() && VIEWS[current].load?.(), REFRESH_MS);
}
