'use strict';
// Gmina Chełm (#173): podkład offline i prawdziwe obiekty z OpenStreetMap, pod które podpinamy placówki scenariusza.
// Identyfikatory i liczby zostają ze scenariusza (migawka /api/snapshot); dashboard pokazuje nazwę prawdziwego obiektu
// (renameSnapshot w mapa.js). Stany i terminy są ćwiczeniowe, nie opisują tych obiektów naprawdę.
// opis: co to za obiekt (prawdziwy); zasoby: co ma i czego potrzebuje w scenariuszu (ćwiczeniowe, z data/gmina_v2).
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
    gmina: { nazwa: 'Urząd Gminy Chełm (sztab)', lat: 51.11333, lon: 23.45911, miejsce: 'Pokrówka',
      opis: 'Urząd Gminy Chełm w Pokrówce. Tu działa sztab kryzysowy i zakład komunalny gminy.',
      zasoby: 'agregat sztabu AGR-SZTAB (20 l ON, pali 4 l/h) i mobilny agregat zakładu komunalnego AGR-ZK 30 kW, który może zasilić stację paliw' },
    'stacja-orlik': { nazwa: 'Orlen Strupin Mały', lat: 51.1141, lon: 23.52092, miejsce: 'Strupin Mały, stacja paliw Orlen',
      opis: 'Stacja paliw Orlen w Strupinie Małym.',
      zasoby: '25 000 l ON i 18 000 l PB w zbiornikach podziemnych, ale dystrybutory stoją bez prądu; ma przyłącze agregatu 20 kW, więc da się ją uruchomić' },
    'stacja-bor': { nazwa: 'Petrodom Stołpie', lat: 51.16829, lon: 23.33907, miejsce: 'Stołpie, stacja paliw Petrodom',
      opis: 'Stacja paliw Petrodom w Stołpiu, w zachodniej części gminy.',
      zasoby: '12 000 l ON w zbiorniku, dystrybutor bez prądu i bez przyłącza agregatu; potrzebny elektryk albo agregat z rozdzielnią' },
    wodociag: { nazwa: 'Wodociągi MPGK Chełm', lat: 51.1498, lon: 23.47569, miejsce: 'Chełm, Zakład Wodociągów i Kanalizacji MPGK',
      opis: 'Zakład Wodociągów i Kanalizacji MPGK Chełm: stacja uzdatniania SUW-1, pompownia P3 i zbiorniki Z1, Z2.',
      zasoby: 'agregat pompowni AGR-P3 (30 l ON, pali 8 l/h); zbiornik Z1 168 m³ przy poborze 30 m³/h; poziom Z2 nieznany (czujnik bez prądu); potrzebuje agregatu ≥ 25 kW dla SUW-1' },
    'dps-lesna': { nazwa: 'DPS w Nowinach', lat: 51.18475, lon: 23.51564, miejsce: 'Nowiny, Dom Pomocy Społecznej',
      opis: 'Dom Pomocy Społecznej w Nowinach: całodobowa opieka nad starszymi i chorymi mieszkańcami.',
      zasoby: 'agregat AGR-DPS (18 l ON, pali 3 l/h); potrzebuje 40 l ON; od wielu godzin brak meldunku, więc patrol ma zabrać pakiet' },
    'apteka-lipowa': { nazwa: 'Apteka Neptun', lat: 51.14548, lon: 23.43857, miejsce: 'Chełm, Apteka Neptun',
      opis: 'Apteka Neptun w Chełmie.',
      zasoby: 'lodówka z insuliną (140 opakowań) trzyma chłód ok. 4,5 h bez prądu; potrzebuje agregatu ≥ 1 kW albo przewiezienia insuliny' },
    'sklep-rynek': { nazwa: 'Dino Pokrówka', lat: 51.10566, lon: 23.45637, miejsce: 'Pokrówka, sklep Dino',
      opis: 'Sklep Dino w Pokrówce.',
      zasoby: 'oferuje gminie 4500 l wody butelkowanej' },
    'budowlana-polna': { nazwa: 'PSB Mrówka Chełm', lat: 51.139, lon: 23.47236, miejsce: 'Chełm, market budowlany PSB Mrówka',
      opis: 'Market budowlany PSB Mrówka w Chełmie.',
      zasoby: 'oferuje agregat 30 kW (wystarczy dla SUW-1 wodociągu) i 80 l ON' },
    'gosp-brzozowa': { nazwa: 'Gospodarstwo w Ludwinowie', lat: 51.0955, lon: 23.3718, miejsce: 'Ludwinów',
      opis: 'Prywatne gospodarstwo rolne w Ludwinowie (prywatnych gospodarstw nie nazywamy).',
      zasoby: 'beczkowóz BECZ-1 (5000 l) i ciągnik CIAG-1 do przewozu paliwa; potrzebuje 50 l ON' },
    'szpital-pow': { nazwa: 'Szpital Wojewódzki w Chełmie', lat: 51.15035, lon: 23.45544, miejsce: 'Chełm (miasto, poza gminą), Samodzielny Publiczny Wojewódzki Szpital Specjalistyczny',
      opis: 'Wojewódzki Szpital Specjalistyczny w Chełmie (miasto, poza gminą). Nie wysyła pakietów, meldunki przychodzą radiem i telefonem.',
      zasoby: 'agregat AGR-SZP-POW 600 kW: paliwa 530 l według radia i 600 l według telefonu (liczymy ostrożnie 530 l, pali 100 l/h); droga D-12 zablokowana, dojazd objazdem' },
    'os-lesne': { nazwa: 'Horodyszcze (mieszkańcy)', lat: 51.1697, lon: 23.4458, miejsce: 'Horodyszcze',
      opis: 'Mieszkańcy wsi Horodyszcze, bez własnego węzła GołąbAI.',
      zasoby: '700 osób; woda z wodociągu przez pompownię P3 i zbiornik Z2' },
    'os-rynek': { nazwa: 'Żółtańce (mieszkańcy)', lat: 51.1070, lon: 23.4280, miejsce: 'Żółtańce',
      opis: 'Mieszkańcy wsi Żółtańce, bez własnego węzła GołąbAI.',
      zasoby: '1100 osób; woda ze zbiornika Z1' },
    'szkola-2': { nazwa: 'SP w Żółtańcach (punkt pomocy)', lat: 51.12067, lon: 23.44294, miejsce: 'Żółtańce-Kolonia, Szkoła Podstawowa im. ks. J. Dąbrowskiego',
      opis: 'Szkoła Podstawowa w Żółtańcach-Kolonii, w kryzysie punkt pomocy dla mieszkańców.',
      zasoby: 'do 210 osób; woda ze zbiornika Z1' },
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
