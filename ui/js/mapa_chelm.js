'use strict';
// Gmina Chełm (#173): podkład offline i prawdziwe obiekty z OpenStreetMap, pod które podpinamy placówki scenariusza.
// Identyfikatory i liczby zostają ze scenariusza (migawka /api/snapshot); dashboard pokazuje nazwę prawdziwego obiektu
// (renameSnapshot w mapa.js). Stany i terminy są ćwiczeniowe, nie opisują tych obiektów naprawdę.
// Gospodarstwo bez nazwy: prywatnych gospodarstw nie nazywamy. Podkład: mapa/chelm/ (licencje w mapa/chelm/mapa.json).

const BASEMAP = {
  gmina: 'Chełm',
  size: [2048, 2560],
  epsg3857: [2592743.999, 6623727.123, 2631879.758, 6672646.821],
  warstwy: {
    zwykla: { label: 'Mapa', src: 'mapa/chelm/osm.svg', note: '© OpenStreetMap contributors (ODbL)' },
    // detal: ostrzejsza ortofotomapa (~3 m/px) obszaru z punktami, nakładana na całą gminę (~12 m/px).
    satelita: { label: 'Satelita', src: 'mapa/chelm/satelita.jpg', note: 'Ortofotomapa: GUGiK',
      detal: { src: 'mapa/chelm/satelita_detal.jpg', epsg3857: [2595970, 6635457, 2620465, 6656752] } },
  },
  punkty: {
    gmina: { nazwa: 'Urząd Gminy Chełm (sztab)', lat: 51.11333, lon: 23.45911, miejsce: 'Pokrówka' },
    'stacja-orlik': { nazwa: 'Orlen Strupin Mały', lat: 51.1141, lon: 23.52092, miejsce: 'Strupin Mały, stacja paliw Orlen' },
    'stacja-bor': { nazwa: 'Petrodom Stołpie', lat: 51.16829, lon: 23.33907, miejsce: 'Stołpie, stacja paliw Petrodom' },
    wodociag: { nazwa: 'Wodociągi MPGK Chełm', lat: 51.1498, lon: 23.47569, miejsce: 'Chełm, Zakład Wodociągów i Kanalizacji MPGK' },
    'dps-lesna': { nazwa: 'DPS w Nowinach', lat: 51.18475, lon: 23.51564, miejsce: 'Nowiny, Dom Pomocy Społecznej' },
    'apteka-lipowa': { nazwa: 'Apteka Neptun', lat: 51.14548, lon: 23.43857, miejsce: 'Chełm, Apteka Neptun' },
    'sklep-rynek': { nazwa: 'Dino Pokrówka', lat: 51.10566, lon: 23.45637, miejsce: 'Pokrówka, sklep Dino' },
    'budowlana-polna': { nazwa: 'PSB Mrówka Chełm', lat: 51.139, lon: 23.47236, miejsce: 'Chełm, market budowlany PSB Mrówka' },
    'gosp-brzozowa': { nazwa: 'Gospodarstwo w Ludwinowie', lat: 51.0955, lon: 23.3718, miejsce: 'Ludwinów' },
    'szpital-pow': { nazwa: 'Szpital Wojewódzki w Chełmie', lat: 51.15035, lon: 23.45544, miejsce: 'Chełm (miasto, poza gminą), Samodzielny Publiczny Wojewódzki Szpital Specjalistyczny' },
    'os-lesne': { nazwa: 'Horodyszcze (mieszkańcy)', lat: 51.1697, lon: 23.4458, miejsce: 'Horodyszcze' },
    'os-rynek': { nazwa: 'Żółtańce (mieszkańcy)', lat: 51.1070, lon: 23.4280, miejsce: 'Żółtańce' },
    'szkola-2': { nazwa: 'SP w Żółtańcach (punkt pomocy)', lat: 51.12067, lon: 23.44294, miejsce: 'Żółtańce-Kolonia, Szkoła Podstawowa im. ks. J. Dąbrowskiego' },
  },
  // Węzły dróg bez pinezki placówki (#179): bazy służb i skrzyżowania W1–W3 z data/gmina_v2/drogi.xlsx.
  // Na nich zaczynają się i kończą odcinki (scripts/mapa_odcinki.py → mapa_odcinki.js) i trasy patroli.
  wezly: {
    kpp: { nazwa: 'Komenda Miejska Policji w Chełmie', skrot: 'KPP', lat: 51.1304, lon: 23.48533 },
    'osp-lesna': { nazwa: 'OSP Krzywice', skrot: 'OSP', lat: 51.07343, lon: 23.48054 },
    W1: { nazwa: 'skrzyżowanie Metalowa / Ogrodowa (Chełm)', lat: 51.12845, lon: 23.44577 },
    W2: { nazwa: 'skrzyżowanie Jagiellońska / Rolnicza (Chełm)', lat: 51.13128, lon: 23.50515 },
    W3: { nazwa: 'skrzyżowanie na DW812 (Ludwinów)', lat: 51.12795, lon: 23.37125 },
  },
};
