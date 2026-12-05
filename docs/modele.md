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

Nie mierzyliśmy `qwen3:4b`, `qwen3:8b` ani Bielika: wybór `qwen3.5:4b` wynika z raportu Tomka o doborze modeli.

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

Pomiar 5.12.2026 na main (6e5ec05), `num_gpu=0`, VRAM 0,0 GB. Najdłużej trwało „zaproponuj i zatwierdź plan” (60,5 s). Pojedyncze pytania testu dymnego: 18,6–43,9 s.

- Jedyny błąd: „Zatankowali 90 l do AGR-P3, kierowca Kowalski. Ile paliwa już wydano i komu?” – model wywołał tylko `fuel_ledger`, bez `record_delivery`. Poprawka w pętli i prompcie: #60.
- Wszystkie 5 pułapek przeszło.
- To Mac z Apple Silicon, nie typowy laptop z Windows: na słabszym procesorze x86 czasy mogą być dłuższe. Pomiar na takim sprzęcie jeszcze do zrobienia.
