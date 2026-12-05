# Zbiory danych GołąbAI

Wymagane przez regulamin: opis każdego zbioru danych użytego w projekcie. Dopisuj nowy wiersz od razu po dodaniu danych do repo.

| Zbiór | Źródło | Licencja | Do czego używamy | Gdzie w repo | Syntetyczny? | Status |
|---|---|---|---|---|---|---|
| BATADAL (odczyty SCADA sieci wodociągowej z okresami cyberataków) | https://www.batadal.net/data.html | TODO: sprawdzić | węzeł wodociągu: stany zbiorników, praca pomp, awaria P3 | TODO | nie | planowany |
| disaster-response-messages | https://www.kaggle.com/datasets/sidharth178/disaster-response-messages | TODO: sprawdzić | meldunki mieszkańców (część przetłumaczona na polski), duplikaty i kategorie | TODO | nie (tłumaczenie: tak) | planowany |
| Gmina syntetyczna (MVP): stany stacji paliw Orlik z arkuszem-przynętą klientów flotowych, agregaty gminy | wygenerowane przez zespół (`scripts/gen_scenario.py`, seed 20261205) | własne | scenariusz MVP „paliwo jest, prądu nie ma”, test braku wycieku pól, złota prawda testów | `data/stacja_orlik/stany.xlsx`, `data/gmina/agregaty.xlsx`, opis w `data/README.md` | tak | gotowy |
| Gmina syntetyczna (P1): firmy, rezerwy, oferty, mapa zależności, meldunki z duplikatami i sprzecznościami | wygenerowane przez zespół | własne | metryki wykrywania duplikatów i wycieków pól | TODO | tak | planowany |

## Dane syntetyczne

Wszystkie placówki, liczby i osoby w demo są fikcyjne. Dla każdego pliku podaj skrypt, który go generuje, i seed.

| Plik | Skrypt | Seed | Uwagi |
|---|---|---|---|
| `data/stacja_orlik/stany.xlsx` | `scripts/gen_scenario.py` | 20261205 | arkusze `Stany` (8 pól z #3) i `Klienci` (5 fikcyjnych firm, NIP z prefiksem `000`) |
| `data/gmina/agregaty.xlsx` | `scripts/gen_scenario.py` | 20261205 | arkusz `Agregaty` (4 agregaty z #3) |

Odtworzenie: `uv run python scripts/gen_scenario.py`. Pliki są powtarzalne (bez dat „teraz”), co sprawdza `tests/scenarios/test_dane_scenariusza.py`.
