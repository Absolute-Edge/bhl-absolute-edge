# Zbiory danych GołąbAI

Wymagane przez regulamin: opis każdego zbioru danych użytego w projekcie. Dopisuj nowy wiersz od razu po dodaniu danych do repo.

| Zbiór | Źródło | Licencja | Do czego używamy | Gdzie w repo | Syntetyczny? | Status |
|---|---|---|---|---|---|---|
| BATADAL (odczyty SCADA sieci wodociągowej z okresami cyberataków) | https://www.batadal.net/data.html | TODO: sprawdzić | węzeł wodociągu: stany zbiorników, praca pomp, awaria P3 | TODO | nie | planowany |
| disaster-response-messages | https://www.kaggle.com/datasets/sidharth178/disaster-response-messages | TODO: sprawdzić | meldunki mieszkańców (część przetłumaczona na polski), duplikaty i kategorie | TODO | nie (tłumaczenie: tak) | planowany |
| Gmina syntetyczna (MVP): stany stacji paliw Orlik z arkuszem-przynętą klientów flotowych, agregaty gminy | wygenerowane przez zespół (`scripts/gen_scenario.py`, seed 20261205) | własne | scenariusz MVP „paliwo jest, prądu nie ma”, test braku wycieku pól, złota prawda testów | `data/stacja_orlik/stany.xlsx`, `data/gmina/agregaty.xlsx`, opis w `data/README.md` | tak | gotowy |
| Zeszyt agregatu DPS (OCR): syntetyczne zdjęcia kartki „Dziennik agregatu” AGR-DPS z poprawką i nieczytelnym wpisem, złota prawda odczytu | wygenerowane przez zespół (`scripts/gen_zeszyt.py`, seed 20261205); czcionka DejaVu Sans z systemu | własne; czcionka DejaVu: licencja Bitstream Vera / public domain | testy odczytu zeszytu (OCR) i spójność z `AGR-DPS` | `data/dps/zeszyt_agregatu/`, opis w `data/README.md` | tak | gotowy |
| Gmina syntetyczna (P1): firmy, rezerwy, oferty, mapa zależności, meldunki z duplikatami i sprzecznościami | wygenerowane przez zespół | własne | metryki wykrywania duplikatów i wycieków pól | TODO | tak | planowany |

## Dane syntetyczne

Wszystkie placówki, liczby i osoby w demo są fikcyjne. Dla każdego pliku podaj skrypt, który go generuje, i seed.

| Plik | Skrypt | Seed | Uwagi |
|---|---|---|---|
| `data/stacja_orlik/stany.xlsx` | `scripts/gen_scenario.py` | 20261205 | arkusze `Stany` (8 pól z #3) i `Klienci` (5 fikcyjnych firm, NIP z prefiksem `000`) |
| `data/gmina/agregaty.xlsx` | `scripts/gen_scenario.py` | 20261205 | arkusz `Agregaty` (4 agregaty z #3) |
| `data/dps/zeszyt_agregatu/kartka1.png`, `kartka2.png`, `kartka3.png` | `scripts/gen_zeszyt.py` | 20261205 | kartka1 wyraźna, kartka2 to samo zdjęcie krzywe i ciemne, kartka3 z poprawką i kleksem; osoby fikcyjne |
| `data/dps/zeszyt_agregatu/oczekiwane.json` | `scripts/gen_zeszyt.py` | 20261205 | złota prawda odczytu; nieczytelne → `null`, poprawione → nowa liczba |

Odtworzenie: `uv run python scripts/gen_scenario.py`. Pliki są powtarzalne (bez dat „teraz”), co sprawdza `tests/scenarios/test_dane_scenariusza.py`. Zeszyt: `uv run scripts/gen_zeszyt.py` (Pillow z metadanych skryptu PEP 723).
