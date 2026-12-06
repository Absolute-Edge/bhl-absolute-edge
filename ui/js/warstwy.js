'use strict';
// Co pokazuje mapa (#201, pomysł Tomka): linie w legendzie są przełącznikami. Placówki z alertami są zawsze,
// powiązania domyślnie włączone (jak przed trasami); trasy i drogi zablokowane operatorka włącza sama. Wybór zostaje w przeglądarce.

// Placówek nie da się ukryć: zawsze są na mapie.
const LAYERS_DEFAULT = {
  paliwo: true, woda: true, prad: true, chlod: true, // powiązania
  patrol: false, pojazd: false, drogi: false, // trasy.js
  sluzby: true, // mapa.js: bazy służb (#192)
};
const LAYERS = { ...LAYERS_DEFAULT };
for (const [k, v] of Object.entries(JSON.parse(localStorage.getItem('golab-mapa-warstwy') || '{}'))) if (k in LAYERS) LAYERS[k] = !!v;

// Rodzaj powiązania → przełącznik (leki jadą w chłodzie; transport bez przełącznika, zawsze widoczny).
const linkLayer = (rodzaj) => (rodzaj === 'leki' ? 'chlod' : rodzaj);
const linkShown = (rodzaj) => LAYERS[linkLayer(rodzaj)] !== false;

for (const btn of document.querySelectorAll('.legend [data-layer]')) {
  const key = btn.dataset.layer;
  btn.setAttribute('aria-pressed', String(LAYERS[key]));
  btn.title = 'Kliknij, żeby pokazać albo ukryć na mapie';
  btn.addEventListener('click', () => {
    LAYERS[key] = !LAYERS[key];
    btn.setAttribute('aria-pressed', String(LAYERS[key]));
    localStorage.setItem('golab-mapa-warstwy', JSON.stringify(LAYERS));
    renderMap();
  });
}
