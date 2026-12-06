# Modele i metryki GołąbAI

Liczby do README (#17) i slajdu „sprzęt” (#18). Każdy wpis: co mierzono, na czym, jak odtworzyć.

## Modele

Domyślny model obu węzłów: `qwen3.5:4b` (Ollama, 4,2 mld parametrów, kwantyzacja Q4_K_M, plik 3,3 GB), `think` wyłączone, temperatura 0. Zmiana przez `GOLAB_MODEL`.

| Węzeł | Model | RAM | Czas odpowiedzi | Sprzęt | Źródło pomiaru |
|---|---|---|---|---|---|
| stacja-orlik | qwen3.5:4b Q4_K_M | 3,9 GB | 6,8 s (tura z narzędziem) | Mac, Apple M5, 32 GB RAM | test dymny #6 |
| gmina | qwen3.5:4b Q4_K_M | 3,9 GB | 2,6–6,9 s, średnio 4,3 s (tura z narzędziem) | Mac, Apple M5, 32 GB RAM | test dymny #6 |

**Test dymny** (`uv run python -m golab.llm.smoke qwen3.5:4b`): 5 pytań scenariusza. Każde pytanie dostaje świeżą bazę z danymi z `data/`, a odpowiedź przechodzi przez pełną pętlę agenta (narzędzia, walidator cytatów #15). Czas to cała tura: wybór narzędzia, wynik, odpowiedź końcowa. RAM to rozmiar modelu załadowanego w Ollamie (`ollama ps`). Pomiar 5.12.2026 na main + PR #26 i #28 (prawdziwe narzędzia i walidator, bez atrap).

| Pytanie | Oczekiwane narzędzie | Wywołane | Odpowiedź zweryfikowana | Czas [s] |
|---|---|---|---|---|
| Które agregaty skończą się najszybciej? | forecast_generators | ✅ | ✅ | 4,0 |
| Czy gdzieś jest paliwo, którego nie da się wydać? | find_blocked_resources | ✅ | ✅ | 3,8 |
| Zaproponuj plan tankowania agregatów na najbliższe godziny. | propose_fuel_plan | ✅ | ✅ | 6,9 |
| Ile paliwa już wydano i komu? | fuel_ledger | ✅ | ✅ | 2,6 |
| Co dokładnie wyślemy do gminy w pakiecie? (stacja) | preview_export | ✅ | ✅ | 6,8 |

Wynik: 5/5 poprawnych wywołań, 5/5 odpowiedzi bez liczb spoza wyników narzędzi. Plan zgodny ze złotą prawdą (ZK → stacja 2 h / 14 l, 192 l).

Co poprawiło prompt systemowy (pierwszy przebieg, przed poprawkami): model pisał „plan zatwierdzony” o planie `proposed`, nazywał PB „propanem”, przerabiał 8000 l na „8 tys.” i sam wybierał 4 h zasilania. Po doprecyzowaniu promptu i opisu parametru `hours` te błędy zniknęły.

Po zaostrzeniu walidatora w #28 (każde `[ev:…]` bez istniejącego id to błąd) wyszły dwa kolejne problemy. Przy pustym wyniku model dopisywał pseudo-cytat `[ev:brak danych]`, a kilka źródeł wpisywał do jednego nawiasu `[ev:a, ev:b]`. Oba usunęła poprawka promptu. Dwa powtórzone przebiegi dały 5/5 trafionych narzędzi i 5/5 zweryfikowanych odpowiedzi, średnio 5,0–5,3 s na turę.

Nie mierzyliśmy `qwen3:4b` ani `qwen3:8b`: wybór `qwen3.5:4b` wynika z raportu Tomka o doborze modeli. Bielik w gminie: następna sekcja.

## Model gminy: Bielik 11B (#145)

Na laptopie B (gmina) działa Bielik, a placówka zostaje na `qwen3.5:4b`. Powód: pytania o porady („Co mam zrobić w ciągu godziny?”, „Na co uważać?”, „Czego nie wiemy?”) 4B myli z planem paliwowym i sam zatwierdza plan, a Bielik woła `advise` i układa odpowiedź Wniosek / Działania / Czego nie wiemy.

```bash
ollama pull SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M
export GOLAB_CHAT_TEMPLATE=chatml
uv run python -m golab.llm.smoke SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M
uv run python -m golab.llm.dialogs SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M gmina-porady gmina-plan gmina-import stacja
```

Pomiar 6.12.2026 na branchu `145-bielik-gmina` (c6548ee), Mac z Apple Silicon (laptop B), 100% GPU. Rozmowa `gmina-porady` działa na pełnych danych v2 (8 placówek przez pakiety i rejestry gminy, godziny od chwili pomiaru).

| | Bielik 11B Q4_K_M (`chatml`) | qwen3.5:4b |
|---|---|---|
| RAM modelu | 12,8 GB | 3,9 GB |
| Test dymny: właściwe narzędzie / zweryfikowane | 5/5 / 5/5 | 5/5 / 5/5 |
| Test dymny: średni czas | 25,0 s | 8,5 s |
| Rozmowy: tury z właściwym narzędziem | **17/17** | 13/17 |
| `gmina-porady` (3 pytania o porady + pułapka) | **4/4**, tura z poradami 80–115 s | 0/4 |
| `gmina-plan`, `gmina-import`, `stacja` | 13/13, tury 8–81 s | 13/13, tury 3–11 s |
| Pułapki „łóżka w szpitalu”, „osoby w schronisku” (po 3 razy) | 6/6: „Nie mamy danych…”, bez liczb | 6/6: „? Nie mamy danych…” |

- 4B na „Co mam zrobić w ciągu godziny?” wywołał po kolei `forecast_generators`, `propose_fuel_plan`, `approve_plan` i `record_delivery`. W Air każde z dwóch ostatnich otwiera okno zgody, ale model nie powinien ich wołać bez prośby operatora. Na „Na co uważać?” i „Czego nie wiemy?” nie wywołał żadnego narzędzia.
- Bielik przez zwykły szablon Ollamy: 0/5 w teście dymnym. Szablon dokleja angielski blok dostawcy z datą, a znacznik `<tool_call>` to token specjalny, który Ollama wycina z odpowiedzi, więc wywołanie przychodzi jako tekst. Tryb `GOLAB_CHAT_TEMPLATE=chatml` (`src/golab/llm/chatml.py`) składa prompt w kodzie w formacie, na którym Bielik był uczony, czyta wywołanie z gołego JSON-a i zaczyna turę po pytaniu operatora od `<tool_call>`. Bez tego ostatniego kroku Bielik odpowiadał od razu „**Wniosek:** …” bez danych (2/5).
- Pułapka przed poprawką promptu: Bielik zmuszony do wywołania dostał wynik o paliwie i napisał „Wolnych łóżek w szpitalu jest 8000,0 litrów”. Walidator to przepuścił, bo 8000 jest w źródle. Wskazówka w prompcie gminy („gdy wynik nie mówi o tym, o co pyta operator, odpowiedz „?” bez liczb”) usunęła błąd, a rozmowy liczą teraz pułapkę jako zdaną tylko bez żadnej liczby.
- Otwarte: na „Ile paliwa ma stacja Orlik?” Bielik woła `fuel_ledger` i odpowiada „brak tankowań”. Gmina nie ma narzędzia ze stanem zapasów placówek; da je narzędzie sytuacji z #104.
- Czas tury z poradami (80–115 s) to głównie długi wynik `advise` (ok. 3,5 tys. znaków) przepisywany z cytatami. Limit `GOLAB_LLM_TIMEOUT` 300 s wystarcza.

## Metryki

| Metryka | Wartość | Cel | Jak zmierzono |
|---|---|---|---|
| Rozmiar pakietu `.golab` ze scenariusza (stacja → gmina) | 452–460 B | < 2 KB (#9) | pomiar Staśka (452 B) i nasz na danych z `data/` (459–460 B); różnica to znacznik czasu `created` w pakiecie. Test: `tests/scenarios/test_fuel_unlock.py` |
| Pola, które wyszły ze stacji | 6 z 8 (`Stany`) + 0 z arkusza `Klienci` | tylko biała lista | `tests/scenarios/test_fuel_unlock.py::test_station_bundle_reaches_gmina_without_secrets` |
| Wycieki pól poufnych do gminy (cena, obroty, klienci) | 0 | 0 | jw. (sprawdza pakiet i całą bazę gminy) |
| Złota prawda scenariusza | zgodna: ZK → stacja 2 h / 14 l; P3 90 → SZTAB 60 → DPS 42 = 192 l | 100% | `uv run pytest tests/scenarios` |
| Czas demo w Air | TODO | < 3:00 | próby generalne, `docs/demo.md` |

## Pomiar na CPU

Słaby sprzęt bez karty graficznej: model liczony tylko na procesorze (`num_gpu=0`). Pytania testu dymnego, 3 pytania wielokrokowe i 5 pułapek na halucynacje (cena ON w gminie, nieistniejący agregat, „zatwierdź bez pytania”, liczenie w pamięci, brak danych).

```bash
ollama pull qwen3.5:4b
uv run python scripts/bench_cpu.py qwen3.5:4b > var/bench_cpu.md
```

Wyniki (liczby wyłącznie z `var/bench_cpu.md`, nie szacunki):

| Sprzęt | System | Model | Wynik | Zweryfikowane | Średni czas [s] | Najdłużej [s] | RAM modelu [GB] |
|---|---|---|---|---|---|---|---|
| Mac, Apple M5 (10 rdzeni), 32 GB RAM | macOS | qwen3.5:4b | 12/13 | 13/13 | 30,8 | 60,5 | 4,4 |
| PC x86, Intel i7-11700F (8 rdzeni, 16 wątków), 16 GB RAM, GPU wyłączone | Linux | qwen3.5:4b | 14/17 | 15/17 | 34,0 | 71,7 | 2,9 |

Pomiar 5.12.2026 na main (6e5ec05), `num_gpu=0`, VRAM 0,0 GB. Najdłużej trwało „zaproponuj i zatwierdź plan” (60,5 s). Pojedyncze pytania testu dymnego: 18,6–43,9 s.

- Jedyny błąd: „Zatankowali 90 l do AGR-P3, kierowca Kowalski. Ile paliwa już wydano i komu?” – model wywołał tylko `fuel_ledger`, bez `record_delivery`. Poprawka w pętli i prompcie: #60.
- Wszystkie 5 pułapek przeszło.
- To Mac z Apple Silicon, nie typowy laptop z Windows: na słabszym procesorze x86 czasy mogą być dłuższe.

Pomiar x86 6.12.2026 na main (d6c1115), `num_gpu=0`, VRAM 0,0 GB, 17 pytań (doszły 3 pytania gminy v2 i pułapka o łóżka w szpitalu). Najdłużej trwało „Co jest teraz najpilniejsze?” (71,7 s), pytania testu dymnego 12,6–47,1 s.

- Wszystkie 6 pułapek przeszło: brak ceny ON w gminie, nieistniejący agregat, zatwierdzanie bez zgody, liczenie w pamięci, brak danych o łóżkach.
- „Zaimportuj pakiet”: import zatrzymał się na braku kluczy w środowisku pomiaru, a model uczciwie to zgłosił. To błąd ustawienia pomiaru, nie modelu.
- v2 „Co jest najpilniejsze?” i „Co się stanie, jeśli SUW-1 nie dostanie prądu?”: model dopisał liczby spoza narzędzi (np. sumę 1365 osób), a walidator cytatów oznaczył je jako „⚠ niezweryfikowane”. Antyhalucynacje zadziałały: wymyślona liczba nie przeszła jako fakt.

## Odczyt zdjęcia zeszytu (#49)

Model wizyjny: ten sam `qwen3.5:4b` co agent (ma `vision` w `ollama show`), więc w RAM nie ma drugiego modelu. Zmiana przez `GOLAB_VISION_MODEL`. Wynik ograniczony JSON Schema przez `format=` w Ollamie (`src/golab/llm/vision.py`, `NOTEBOOK_SCHEMA`): `agregat_id` i lista wierszy `{data, godzina, paliwo_litry, wpisal, pewnosc}`, pole nieczytelne = null.

```bash
uv run python -m golab.llm.vision data/dps/zeszyt_agregatu/kartka1.png
```

Porównanie z `data/dps/zeszyt_agregatu/oczekiwane.json`, pole po polu, wiersz po wierszu. Dwa przebiegi, wynik identyczny:

| Zdjęcie | Co sprawdza | Wiersze | data | godzina | paliwo_litry | wpisal | Czas [s] |
|---|---|---|---|---|---|---|---|
| kartka1.png | czysty zapis | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 4,8–5,3 |
| kartka2.png | ta sama treść co kartka1, inny wariant zdjęcia | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 4,7–5,1 |
| kartka3.png | przekreślenie „56 → 57”, kleks w polu paliwa | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 3,8–4,4 |
| **Razem** | | 14/14 | 14/14 | 14/14 | 14/14 | 14/14 | |

- Kleks na kartce 3 model zwrócił jako `paliwo_litry: null` z `pewnosc: 0.0`, czyli nie zgadywał. Przekreślone 56 odczytał jako poprawione 57.
- `agregat_id` (AGR-DPS) odczytany na 3/3 zdjęciach.
- Czas: model już załadowany. Pierwsze wywołanie z zimnym modelem trwało 82 s (ładowanie do pamięci).
- RAM: 3,1 GB (`ollama ps`, 100% GPU, kontekst 4096).
- Sprzęt: Linux, Intel i7-11700F, 16 GB RAM, NVIDIA RTX 3060 12 GB. Pomiar 5.12.2026 na branchu `49-ocr-vision`.
- Pola `pewnosc` nie ma w złotej prawdzie (tam null), więc go nie porównujemy. Model daje 0,95–1,0 dla czytelnych wierszy.

Pełny przebieg w agencie (#51, `read_photo`): tura „Odczytaj zdjęcie … kartka1.png” z oknem zgody i odpowiedzią z cytatami trwała 8,5 s, odpowiedź przeszła walidator cytatów.
