'use strict';
// Co pokazuje mapa (#201, pomysł Tomka): pozycje legendy są przełącznikami. Domyślnie placówki z alertami
// i powiązania (jak przed trasami); trasy i drogi zablokowane operatorka włącza sama. Wybór zostaje w przeglądarce.

const LAYERS_DEFAULT = {
  red: true, amber: true, ok: true, blocked: true, hit: true, unk: true, // stany placówek
  paliwo: true, woda: true, prad: true, chlod: true, // powiązania
  patrol: false, pojazd: false, drogi: false, // trasy.js
};
const LAYERS = { ...LAYERS_DEFAULT, ...JSON.parse(localStorage.getItem('golab-mapa-warstwy') || '{}') };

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
