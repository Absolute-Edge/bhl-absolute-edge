'use strict';
// Gmina Chełm (#173): podkład offline i położenie placówek scenariusza w prawdziwych miejscowościach gminy.
// Tylko prezentacja: stany, terminy i powiązania nadal liczy kod (migawka /api/snapshot). Nazwy placówek są fikcyjne,
// współrzędne to miejsca z OpenStreetMap wewnątrz granicy gminy (relacja 2654076); szpital leży w mieście, poza gminą.
// Podkład: mapa/chelm/osm.svg i satelita.jpg, ten sam zasięg EPSG:3857 (opis i licencje w mapa/chelm/mapa.json).

const BASEMAP = {
  gmina: 'Chełm',
  size: [2048, 2560],
  epsg3857: [2592743.999, 6623727.123, 2631879.758, 6672646.821],
  warstwy: {
    zwykla: { label: 'Mapa', src: 'mapa/chelm/osm.svg', note: '© OpenStreetMap contributors (ODbL)' },
    satelita: { label: 'Satelita', src: 'mapa/chelm/satelita.jpg', note: 'Ortofotomapa: GUGiK' },
  },
  punkty: {
    gmina: { lat: 51.11333, lon: 23.45911, miejsce: 'Pokrówka, przy Urzędzie Gminy Chełm' },
    'sklep-rynek': { lat: 51.10566, lon: 23.45637, miejsce: 'Pokrówka' },
    'os-rynek': { lat: 51.1070, lon: 23.4280, miejsce: 'Żółtańce' },
    'szkola-2': { lat: 51.12067, lon: 23.44294, miejsce: 'Żółtańce-Kolonia, szkoła podstawowa' },
    'apteka-lipowa': { lat: 51.1006, lon: 23.4805, miejsce: 'Strupin Łanowy' },
    wodociag: { lat: 51.1623, lon: 23.4910, miejsce: 'Okszów' },
    'os-lesne': { lat: 51.1697, lon: 23.4458, miejsce: 'Horodyszcze, przy lesie' },
    'dps-lesna': { lat: 51.18475, lon: 23.51564, miejsce: 'Nowiny, dom pomocy społecznej' },
    'stacja-orlik': { lat: 51.1141, lon: 23.52092, miejsce: 'Strupin Mały, stacja paliw' },
    'stacja-bor': { lat: 51.08199, lon: 23.43575, miejsce: 'Weremowice, baza paliw' },
    'gosp-brzozowa': { lat: 51.0955, lon: 23.3718, miejsce: 'Ludwinów' },
    'budowlana-polna': { lat: 51.1328, lon: 23.4116, miejsce: 'Rudka' },
    'szpital-pow': { lat: 51.15035, lon: 23.45544, miejsce: 'Chełm (miasto), szpital wojewódzki' },
  },
};
