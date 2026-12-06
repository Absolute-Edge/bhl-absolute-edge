# Zbiory danych GołąbAI

Wymagane przez regulamin: opis każdego zbioru danych użytego w projekcie. Dopisuj nowy wiersz od razu po dodaniu danych do repo.

**Używamy wyłącznie danych syntetycznych wygenerowanych przez zespół** (scenariusz MVP, rozszerzenie o odczyt zdjęć zeszytu, #53, i gmina Leśna v2, #105). W repo nie ma żadnych danych pobranych z zewnątrz ani danych osobowych.

| Zbiór | Źródło | Licencja | Do czego używamy | Gdzie w repo | Syntetyczny? | Status |
|---|---|---|---|---|---|---|
| Gmina syntetyczna (MVP): stany stacji paliw Orlik z arkuszem-przynętą klientów flotowych, agregaty gminy | wygenerowane przez zespół (`scripts/gen_scenario.py`, seed 20261205) | własne | scenariusz MVP „paliwo jest, prądu nie ma”, test braku wycieku pól, złota prawda testów | `data/stacja_orlik/stany.xlsx`, `data/gmina/agregaty.xlsx`, opis w `data/README.md` | tak | gotowy |
| Zeszyt agregatu DPS (OCR): syntetyczne zdjęcia kartki „Dziennik agregatu” AGR-DPS z poprawką i nieczytelnym wpisem, złota prawda odczytu | wygenerowane przez zespół (`scripts/gen_zeszyt.py`, seed 20261205); czcionka DejaVu Sans z systemu | własne; czcionka DejaVu: licencja Bitstream Vera / public domain | testy odczytu zeszytu (OCR) i spójność z `AGR-DPS` | `data/dps/zeszyt_agregatu/`, opis w `data/README.md` | tak | gotowy |
| Gmina Leśna v2 „doba po nawałnicy”: rejestr 13 placówek i odbiorców, graf zależności, 18 odcinków dróg (D-12 zablokowana), 6 agregatów, meldunki i rejestr służb, karty 8 placówek z przynętami prywatności | wygenerowane przez zespół (`scripts/gen_gmina_v2.py`, seed 20170812); przebieg i rodzaje problemów **wzorowane** na nawałnicy 11–12.08.2017: NIK „Polska nie ma skutecznego systemu ochrony ludności” (21.01.2019, https://www.nik.gov.pl/aktualnosci/polska-nie-ma-skutecznego-systemu-ochrony-ludnosci.html) i „Pałuki” nr 33/2017 (https://palukiznin.pl/artykul/znin-nie-bedzie-juz-taki-sam-n1105294) | własne; z artykułów bierzemy tylko fakty opisane w `docs/wersja_v2.md` §2.1, nie liczby | scenariusz v2, złota prawda kolejki, terminów, tras i niewiedzy | `data/gmina_v2/`, opis i złota prawda w `data/gmina_v2/README.md` | tak | gotowy |
| Podkład mapy gminy Chełm (powiat chełmski, lubelskie): mapa zwykła i ortofotomapa, ten sam zasięg EPSG:3857, bez punktów | OpenStreetMap przez Overpass API (https://overpass-api.de); ortofotomapa GUGiK, WMS https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/StandardResolution, pobrane 2026-12-06 | OSM: ODbL, © OpenStreetMap contributors; ortofotomapa: dane otwarte PZGiK, źródło GUGiK | podkład mapy F1 w dashboardzie (offline), przełącznik zwykła/satelita; punkty i powiązania rysuje UI (#173) | `ui/mapa/chelm/osm.svg`, `satelita.jpg`, `satelita_detal.jpg` (ostrzejsza ortofotomapa obszaru z punktami, ~3 m/px), `mapa.json` (zasięg i licencje); położenie placówek scenariusza w `ui/js/mapa_chelm.js` | nie (prawdziwa geografia); SVG renderowany skryptem `scripts/mapa_osm_svg.py` | gotowy |
| Magazyn apteki dla integracji MCP: 4 leki (insulina, szczepionki, paracetamol, sól fizjologiczna) z ilością, jednostką, wymogiem chłodu i ceną | wygenerowane przez zespół (stała `SEED` w `src/golab/ingest/system_apteki_mcp.py`, bez losowości) | własne | przykładowy „system klienta” dla agenta placówki przez MCP (#249); cena jest przynętą: nie może trafić do pakietu | baza SQLite tworzona przy pierwszym uruchomieniu serwera w `var/` (poza repo); dane w kodzie serwera | tak | gotowy |
| Odcinki dróg scenariusza po prawdziwych ulicach gminy Chełm (D-1…D-18 z `drogi.xlsx`) oraz bazy służb i skrzyżowania W1–W3 | OpenStreetMap przez Overpass API (https://overpass-api.de), drogi publiczne `highway=*`, pobrane 2026-12-06 | ODbL, © OpenStreetMap contributors | trasy patroli i pojazdów na mapie F1 oraz drogi zablokowane (#179); czasy przejazdu zostają ze scenariusza, są ćwiczeniowe | `ui/js/mapa_odcinki.js`; KPP (Komenda Miejska Policji w Chełmie), OSP Krzywice i W1–W3 w `ui/js/mapa_chelm.js` (`BASEMAP.wezly`) | nie (prawdziwa sieć dróg); generuje `scripts/mapa_odcinki.py` (najkrótsza droga po klasach dróg, objazd D-7 przez punkt VIA) | gotowy |

## Rozważane, poza MVP (nie używamy)

Te zbiory są w koncepcji (`docs/Golab_better.md` §13), ale MVP ich nie potrzebuje: scenariusz „paliwo jest, prądu nie ma” dotyczy stacji paliw i agregatów gminy. Nie ma ich w repo i kod ich nie czyta. Licencji nie sprawdzaliśmy, bo zbiorów nie użyliśmy. Przed ewentualnym użyciem trzeba ją sprawdzić i dopisać zbiór do tabeli wyżej.

| Zbiór | Źródło | Do czego mógłby służyć | Dlaczego nie w MVP |
|---|---|---|---|
| BATADAL (odczyty SCADA sieci wodociągowej z okresami cyberataków) | https://www.batadal.net/data.html | węzeł wodociągu: stany zbiorników, praca pomp | wodociąg to P1; do prognozy z historii odczytów (§7.4) |
| disaster-response-messages | https://www.kaggle.com/datasets/sidharth178/disaster-response-messages | meldunki mieszkańców, duplikaty i kategorie | meldunki i wykrywanie duplikatów to P1 |
| Meldunki mieszkańców z duplikatami i sprzecznościami (syntetyczne) | do wygenerowania przez zespół | metryki wykrywania duplikatów | firmy, rezerwy, oferty i mapa zależności są już w gminie Leśna v2 (tabela wyżej); meldunków mieszkańców nie generowaliśmy |

## Dane syntetyczne

Wszystkie placówki, liczby i osoby w demo są fikcyjne. Dla każdego pliku podaj skrypt, który go generuje, i seed.

| Plik | Skrypt | Seed | Uwagi |
|---|---|---|---|
| `data/stacja_orlik/stany.xlsx` | `scripts/gen_scenario.py` | 20261205 | arkusze `Stany` (8 pól z #3) i `Klienci` (5 fikcyjnych firm, NIP z prefiksem `000`) |
| `data/gmina/agregaty.xlsx` | `scripts/gen_scenario.py` | 20261205 | arkusz `Agregaty` (4 agregaty z #3) |
| `data/dps/zeszyt_agregatu/kartka1.png`, `kartka2.png`, `kartka3.png` | `scripts/gen_zeszyt.py` | 20261205 | kartka1 wyraźna, kartka2 to samo zdjęcie krzywe i ciemne, kartka3 z poprawką i kleksem; osoby fikcyjne |
| `data/dps/zeszyt_agregatu/oczekiwane.json` | `scripts/gen_zeszyt.py` | 20261205 | złota prawda odczytu; nieczytelne → `null`, poprawione → nowa liczba |
| `data/gmina_v2/placowki.xlsx`, `zaleznosci.xlsx`, `drogi.xlsx`, `agregaty.xlsx`, `meldunki.xlsx`, `sluzby.xlsx` | `scripts/gen_gmina_v2.py` | 20170812 | dane gminy Leśna (§3.2): rejestr, graf, drogi, agregaty z `wlasciciel`, meldunki służb bez nazwisk (szpital, OSP, KPP, SAR, WOT), rejestr 6 służb (#188) |
| `data/gmina_v2/placowki/<id>.xlsx` (8 kart) | `scripts/gen_gmina_v2.py` | 20170812 | karty placówek (§3.1); przynęty: ceny, obroty, klienci (NIP `000…`), uzasadnienia z danymi osób; godziny na dniu demo 2026-12-06 |

Odtworzenie v2: `uv run python scripts/gen_gmina_v2.py` (zgodność i złota prawda: `tests/scenarios/test_gmina_v2.py`). Gmina Leśna, placówki, nazwy i liczby v2 są syntetyczne. Od #180 liczby mają skalę prawdziwych obiektów gminy Chełm z mapy dashboardu (stacja Orlen, szpital wojewódzki, DPS, wsie). To nasze szacunki, a nie dane z tych obiektów. Z nawałnicy 2017 bierzemy tylko przebieg i rodzaje problemów: brak prądu, stojące dystrybutory, stacja uzdatniania bez zasilania, zablokowane drogi, przerwy w łączności, spóźnione raporty, niewykorzystany sprzęt i osoby leżące. Od #227 rejestr v2 używa nazw prawdziwych obiektów z mapy gminy Chełm (te same co na dashboardzie, `ui/js/mapa_chelm.js`); identyfikatory węzłów się nie zmieniły.

Odtworzenie: `uv run python scripts/gen_scenario.py`. Pliki są powtarzalne (bez dat „teraz”), co sprawdza `tests/scenarios/test_dane_scenariusza.py`. Zeszyt: `uv run scripts/gen_zeszyt.py` (Pillow z metadanych skryptu PEP 723).
