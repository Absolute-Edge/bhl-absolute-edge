# GołąbAI: sieć bez sieci

> Zamieniamy potencjał lokalnych firm i placówek w rozproszoną rezerwę kryzysową gminy, która działa nawet wtedy, gdy znika sieć.

GołąbAI to lokalni agenci AI dla gminy i placówek z jej terenu: stacji paliw, wodociągu, DPS, apteki, sklepu, firm i gospodarstw. Każdy węzeł ma ten sam program, własny profil, własny dziennik zdarzeń w SQLite i lokalny model w Ollamie. Węzły nie potrzebują internetu ani połączenia ze sobą. Dane przenoszą patrole policji, wojska albo OSP jako małe pliki `.golab`, np. na pendrive. Placówka decyduje, co wysyła, a sztab gminy zatwierdza każdy plan.

**Problem.** W blackoucie gmina traci aktualną wiedzę o zasobach i potrzebach małych podmiotów. Stacja ma 8000 l oleju, ale dystrybutor bez prądu nie działa. Agregat w DPS ma paliwo na kilka godzin. Rolnik z beczkowozem stoi 3 km dalej, ale nikt o tym nie wie. Informacje są w zeszytach i Excelach, tylko nie docierają do sztabu. GołąbAI przenosi je bez sieci, liczy kolejkę działań i plan, a człowiek je zatwierdza.

**Rozwiązanie.** Każda placówka ma lokalnego agenta AI. Agent czyta Excel, kartę placówki albo system klienta (przez MCP) i przygotowuje mały, podpisany pakiet. Do pakietu trafiają tylko pola z białej listy, a wychodzi on dopiero po zgodzie właściciela. Patrol przenosi pakiet na pendrive do sztabu gminy. Tam drugi agent wczytuje pakiety i pokazuje, co jest zablokowane i kto pierwszy straci prąd, paliwo albo chłód. Kod liczy kolejkę działań i plan, a model tłumaczy je wójtowi i przy każdym fakcie podaje źródło. Wszystko działa bez internetu.

| Wymaganie zgłoszenia | Gdzie w README |
|---|---|
| Opis problemu i rozwiązania | ten wstęp, [Scenariusz MVP](#scenariusz-mvp-paliwo-jest-prądu-nie-ma) |
| Stack technologiczny | [Stack technologiczny](#stack-technologiczny) |
| Instrukcja uruchomienia | [Wymagania i instalacja](#wymagania-i-instalacja), [Szybki start](#szybki-start) |
| Modele i API | [Modele AI i API](#modele-ai-i-api) |
| Zbiory danych | [Dane](#dane) |
| Pipeline i architektura | [Architektura w skrócie](#architektura-w-skrócie), [Pipeline AI](#pipeline-ai) |

Projekt na BEST Hacking League 2026. Treść zadania: [`docs/Zadanie-AI.pdf`](docs/Zadanie-AI.pdf). Pełna koncepcja i zakres P0/P1/P2: [`docs/Golab_better.md`](docs/Golab_better.md).

## Architektura w skrócie

```
 Placówka (np. apteka, stacja)        patrol (pendrive)          Gmina (sztab)
 ┌──────────────────────────┐        ┌──────────────┐        ┌────────────────────────────┐
 │ Excel / karta placówki   │        │ plik .golab  │        │ import pakietu             │
 │  → dziennik SQLite       │ ─────▶ │ ok. 0,5–1 KB │ ─────▶ │  → dziennik SQLite         │
 │ biała lista profilu      │        │ podpis +     │        │ kolejka, prognozy, plan    │
 │ okno zgody właściciela   │        │ szyfrowanie  │        │ (liczy kod)                │
 │ mały model: qwen3.5:4b   │        └──────────────┘        │ okno zgody wójta           │
 └──────────────────────────┘                                │ ewidencja wydań            │
                                                             │ dashboard (golab serve)    │
                                                             │ model: qwen3.5:4b / Bielik │
                                                             └────────────────────────────┘
```

- **Placówka.** Agent wczytuje Excel albo kartę placówki, pokazuje podgląd pakietu i zapisuje go po zgodzie właściciela. Działa w JetBrains Air (ACP) albo w terminalu (`golab placowka`).
- **Patrol.** Plik `.golab` to JSON skompresowany zstd, podpisany i zaszyfrowany PyNaCl, gdy węzły mają klucze. Pakiety płyną tylko od placówki do gminy.
- **Gmina.** Agent importuje pakiety, wykrywa zablokowane zasoby, liczy czas do wyczerpania, kolejkę priorytetów i plan. Wójt zatwierdza plan w Air. Dashboard sztabu w przeglądarce czyta lokalne API `golab serve`.
- **Air i ACP.** Air uruchamia `golab acp` jako podproces i rozmawia z nim po stdio. Każda zmiana stanu otwiera okno `session/request_permission`.
- **Modele.** Domyślnie `qwen3.5:4b` na obu węzłach. Gmina na mocniejszym laptopie może używać Bielika 11B (`SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M`, wpis „GołąbAI – Gmina (laptop B, Bielik)” w `config/acp.json`).

- **System klienta przez MCP.** Agent placówki może wołać narzędzia z systemu klienta przez Model Context Protocol (stdio, JSON-RPC 2.0). Przykładowy serwer udaje magazyn apteki w SQLite. Odczyt trafia do dziennika ze źródłem `mcp:<serwer>` i nie wychodzi z placówki. Zob. [Integracja z systemem klienta (MCP)](#integracja-z-systemem-klienta-mcp).

Szczegóły (model zdarzeń, bramki prywatności, format pakietu, mapa modułów): [`docs/architektura.md`](docs/architektura.md).

## Pipeline AI

1. **Wejście.** Excel lub karta placówki (`openpyxl`), zdjęcie kartki z zeszytu (model wizyjny, odczyt zatwierdza człowiek) albo narzędzie systemu klienta przez MCP.
2. **Dziennik.** Każdy odczyt staje się niezmiennym zdarzeniem w SQLite: wartość, plik, komórka, czas pomiaru i autor.
3. **Pakiet.** Kod filtruje zdarzenia białą listą profilu. Właściciel widzi podgląd i daje zgodę, potem pakiet jest podpisywany i szyfrowany (`.golab`).
4. **Gmina.** Import sprawdza podpis i odrzuca duplikaty. Kod liczy zablokowane zasoby, czas do wyczerpania paliwa i chłodu, skutki w grafie zależności, kolejkę działań, przydziały i plan.
5. **Agent (LLM).** Lokalny model w Ollamie dostaje pytanie i listę narzędzi. Woła narzędzia przez tool calling i układa odpowiedź z wyników, cytując `[ev:…]`.
6. **Walidator cytatów.** Każda liczba musi pochodzić z wyniku narzędzia, a cytat z istniejącego zdarzenia. Jeśli tak nie jest, model ma jedną poprawkę, potem odpowiedź dostaje „⚠ niezweryfikowane”.
7. **Decyzja.** Plan zatwierdza człowiek w oknie zgody (`session/request_permission` w Air albo `golab approve`). Zgoda, odmowa i wydania trafiają do dziennika i czarnej skrzynki.

## Stack technologiczny

| Warstwa | Technologia |
|---|---|
| Język i pakiety | Python 3.12, `uv`, testy `pytest` |
| Dane | SQLite (`sqlite3` ze stdlib) jako niezmienny dziennik zdarzeń, Pydantic v2 (schematy), `openpyxl` (Excel), PyYAML (profile) |
| Pakiety `.golab` | JSON + `zstandard`, podpis i szyfrowanie PyNaCl |
| LLM | Ollama (klient `ollama`), tool calling ze ścisłym JSON-em |
| Agent w IDE | Agent Client Protocol (`agent-client-protocol`), serwer stdio dla JetBrains Air |
| Integracja z systemem klienta | Model Context Protocol (stdio, JSON-RPC 2.0), własny klient bez dodatkowych bibliotek |
| Obliczenia | czysty Python: dopasowanie potrzeb do ofert, graf zależności, trasy Dijkstrą (`heapq`) |
| Dashboard | `golab serve` (`http.server` ze stdlib, tylko 127.0.0.1) + statyczny HTML/JS, mapa z lokalnego podkładu |

## Modele AI i API

| Model | Gdzie | Do czego |
|---|---|---|
| `qwen3.5:4b` (Ollama) | placówka i gmina (domyślnie) | agent z narzędziami; też model wizyjny do zdjęć zeszytu |
| `SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M` (Ollama) | gmina na mocniejszym laptopie | agent sztabu po polsku; wymaga `GOLAB_CHAT_TEMPLATE=chatml` |
| `qwen3:4b-instruct-2507` | zapas | gdy `qwen3.5:4b` nie jest dostępny |

- **Żadnych zewnętrznych API w runtime.** Model działa w lokalnej Ollamie, a internet jest potrzebny tylko do instalacji.
- **API lokalne:**
  - ACP (stdio) dla JetBrains Air;
  - HTTP `golab serve` na 127.0.0.1 dla dashboardu;
  - MCP (stdio) do systemu klienta.
- **Rola modelu.** Model wybiera narzędzia i opisuje wyniki. Liczby, kolejkę i plan liczy kod.
- **Pomiary.** Trafność narzędzi, czas odpowiedzi i RAM na CPU i GPU są w [`docs/modele.md`](docs/modele.md).

## Zasady, które obowiązują w kodzie

| Zasada | Jak działa |
|---|---|
| Biała lista pól | Profil placówki (`config/profiles/*.yaml`) wymienia pola, które mogą wyjść. Filtr działa w kodzie, niezależnie od modelu. Ceny, obroty, klienci i dane osób zostają w placówce. |
| Rachunki robi kod | Czas do wyczerpania, kolejkę, litry, przydziały i trasy liczą `golab.planning` i `golab.logistics`. Model wybiera narzędzie i przytacza wynik. |
| Każdy fakt ma źródło | Fakt to niezmienne zdarzenie w dzienniku z plikiem i komórką. ID zdarzenia to skrót treści, więc ponowny import niczego nie dubluje. Odpowiedź agenta cytuje zdarzenia jako `[ev:…]`. |
| Walidator cytatów | Każda liczba w odpowiedzi musi pochodzić z wyniku narzędzia i mieć cytat istniejącego zdarzenia. Odpowiedź bez pokrycia wraca do modelu, a po drugiej porażce dostaje oznaczenie „niezweryfikowane”. |
| Zgoda człowieka | Eksport i import pakietu, zatwierdzenie planu, zapis tankowania, odczyt zdjęcia i wysłanie patrolu wymagają zgody. Odmowa też trafia do dziennika i czarnej skrzynki. |
| Offline | Model działa w lokalnej Ollamie. API dashboardu słucha tylko na 127.0.0.1. Węzeł z kluczami odrzuca niepodpisane pakiety. |

## Wymagania i instalacja

Potrzebne: Python 3.12, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com), ok. 8 GB RAM i 5 GB dysku na model 4B. Do części z agentem: JetBrains Air. Internet jest potrzebny tylko do `uv sync` i `ollama pull`.

```bash
git clone https://github.com/Absolute-Edge/bhl-absolute-edge.git
cd bhl-absolute-edge
uv sync                     # pobiera Pythona 3.12, jeśli go nie ma, i tworzy .venv z komendą golab
ollama pull qwen3.5:4b      # domyślny model obu węzłów; zapas: qwen3:4b-instruct-2507
uv run golab doctor         # sprawdza Pythona, var/, profile, dane, klucze i Ollamę z modelem
```

Opcjonalnie model gminy (ok. 13 GB w RAM):

```bash
ollama pull SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M
```

Bielik wymaga `GOLAB_CHAT_TEMPLATE=chatml`, inaczej nie wywołuje narzędzi. Instrukcja krok po kroku dla Linuxa, macOS i Windows: [`docs/uruchomienie.md`](docs/uruchomienie.md). Pomiary modeli: [`docs/modele.md`](docs/modele.md).

## Szybki start

### Bez modelu językowego

Agent tylko woła funkcje. Te same funkcje działają z terminala, więc pakiety, import, plan i ewidencja nie zależą od LLM:

```bash
scripts/reset_demo.sh --preload --keys   # czysty var/, dane MVP w obu węzłach, klucze i wzajemne zaufanie
uv run golab export --db var/stacja-orlik.db --profile config/profiles/stacja_paliw.yaml --to gmina
mv var/outbox/*.golab var/inbox/         # „patrol”
uv run golab import --db var/gmina.db --node gmina var/inbox/*.golab
uv run golab blocked --db var/gmina.db --node gmina
uv run golab plan --db var/gmina.db --node gmina
uv run golab approve --db var/gmina.db --node gmina --operator wójt
uv run golab status --db var/gmina.db --node gmina
```

`reset_demo.sh` bez opcji zostawia puste węzły, żeby Excele wczytał agent na scenie. `--preload` wczytuje je od razu, `--keys` tworzy klucze w `var/keys/`.

### Agent w JetBrains Air

```bash
scripts/reset_demo.sh --keys
mkdir -p ~/.jetbrains
sed "s#/PATH/TO/bhl-absolute-edge#$PWD#g" config/acp.json > ~/.jetbrains/acp.json
```

Zrestartuj Air i otwórz w nim katalog repo. Względne ścieżki (klucze, `--source`, `GOLAB_OUTBOX`) liczą się od katalogu sesji. Wybierz w czacie agenta, np. „GołąbAI – Stacja Orlik” albo „GołąbAI – Gmina”, i zapytaj gminę: `Czy gdzieś jest paliwo, którego nie da się wydać?` Prompty do demo: [`docs/demo.md`](docs/demo.md).

Na Windowsie skrypty `.sh` uruchamiaj w Git Bash, a w `~/.jetbrains/acp.json` zamień `.venv/bin/golab` na `.venv/Scripts/golab.exe`. Gdy `uv` nie jest w `PATH`: `UV="python -m uv" scripts/reset_demo.sh`.

### Placówka bez Air

`golab placowka` uruchamia tego samego agenta w terminalu. Agent wczytuje kartę, pokazuje pakiet, pyta „Zgoda? [t/N]” i zapisuje pakiet na pendrive:

```bash
uv run golab placowka --node apteka-lipowa --db var/apteka.db --outbox /media/pendrive/golab --okno
```

`--okno` pokazuje przebieg w przeglądarce na 127.0.0.1. Bez `--outbox` pakiet trafia do `var/outbox`. Ta komenda wymaga działającej Ollamy.

### Integracja z systemem klienta (MCP)

Agent placówki może czytać dane z programu klienta przez Model Context Protocol. Zmienna `GOLAB_MCP` podaje komendę serwera MCP (stdio). Narzędzia tego serwera dochodzą do narzędzi placówki jako `mcp_<nazwa>`, a gmina ich nie dostaje. Przykładowy serwer `golab.ingest.system_apteki_mcp` udaje magazyn apteki w SQLite (dane syntetyczne, tylko odczyt):

```bash
GOLAB_MCP="uv run python -m golab.ingest.system_apteki_mcp var/system_apteki.db" \
  uv run golab placowka --node apteka-lipowa --db var/apteka.db --pytanie "Ile insuliny mamy na stanie?"
```

Model sam woła `mcp_stan_magazynu` i odpowiada np. „140 opakowań insuliny [ev:…]”, ze źródłem `mcp:system-apteki, stan_magazynu {"nazwa": "insulina"}`. Odczyt trafia do dziennika jako `odczyt_systemu`. Tego tematu nie ma na białej liście, więc dane z systemu klienta (np. ceny) nie trafiają do pakietu dla gminy. To minimalna integracja: tylko odczyt i tylko serwery stdio. Serwery MCP podane przez Air nie są jeszcze podpinane.

## Scenariusz MVP: „paliwo jest, prądu nie ma”

Blackout. Stacja Orlik ma 8000 l ON i 5000 l PB, ale bez prądu nie działa dystrybutor. Agregaty w pompowni, sztabie i DPS za kilka godzin staną.

1. **Stacja.** Agent czyta Excel stacji i pokazuje, co wyśle: 6 pól z białej listy (stany paliwa, dystrybutor, terminal, przyłącze agregatu). Właściciel zatwierdza pakiet.
2. **Patrol.** Plik `.golab` (poniżej 1 KB) trafia na pendrive i do sztabu.
3. **Gmina.** Agent importuje pakiet i wykrywa zablokowany zasób: paliwo jest, dystrybutor nie działa, ale stacja ma przyłącze 20 kW.
4. **Plan.** Kod liczy plan: agregat zakładu komunalnego AGR-ZK jedzie na stację na 2 h (14 l), potem tankowanie według czasu do wyczerpania: pompownia P3 90 l, sztab 60 l, DPS 42 l, razem 192 l. Wójt zatwierdza plan.
5. **Ewidencja.** Każde tankowanie trafia do dziennika: kto, ile, na czyje polecenie i według którego planu (`golab deliver`, `golab ledger`).

Scenariusz minuta po minucie i plan B: [`docs/demo.md`](docs/demo.md).

## Wersja v2: gmina Leśna po nawałnicy

Syntetyczna gmina „dobę po nawałnicy”: 9 placówek (dwie stacje, wodociąg, DPS, apteka, sklep, firma budowlana, rolnik, sztab) i meldunki służb (szpital, OSP, policja). Przebieg wzorowany na nawałnicy z 11–12 sierpnia 2017 r., ale placówki i liczby są wymyślone. Od #227 rejestr używa nazw prawdziwych obiektów z mapy gminy Chełm na dashboardzie.

Co działa w kodzie: profile nowych typów placówek, oferty z rezerwą właściciela, prognoza dowolnego zasobu jednym silnikiem, graf zależności i analiza skutków, kolejka priorytetów, mapa niewiedzy, dopasowanie potrzeb do ofert, trasy z objazdem zablokowanej drogi, meldunki służb, ewidencja wydań i trasa patrolu po pakiety. Narzędzia v2 w agencie gminy włącza `GOLAB_V2_TOOLS=1`. Opis: [`docs/wersja_v2.md`](docs/wersja_v2.md).

## Test na dwóch laptopach z pendrive

Laptop A to apteka (`apteka-lipowa`), laptop B to gmina (`gmina`). Jedyny kanał wymiany to pendrive. Skrypty trzymają dane w `var/laptop_a` i `var/laptop_b`, więc przebieg na sucho da się zrobić na jednym komputerze.

Kolejność B → A → B (apteka potrzebuje najpierw klucza publicznego gminy):

```bash
scripts/laptop_b.sh /media/pendrive/golab   # B: klucze gminy, gmina.pub na pendrive, rejestr gminy z godzinami od teraz
scripts/laptop_a.sh /media/pendrive/golab   # A: klucze apteki, zaufanie do gminy, karta apteki, eksport po zgodzie [t/N]
scripts/laptop_b.sh /media/pendrive/golab   # B: zaufanie do apteki, import pakietów, golab status
```

- `laptop_a.sh ... --yes` pomija pytanie o zgodę. Używaj tylko w przebiegach automatycznych.
- Ponowne uruchomienie jest bezpieczne: klucze nie są nadpisywane, rejestr gminy wczytuje się tylko raz, a powtórny import daje duplikaty, nie nowe zdarzenia.
- Na Windowsie: `scripts\laptop_a.ps1 -Pendrive E:\golab [-Yes]` i `scripts\laptop_b.ps1 -Pendrive E:\golab` (nieprzetestowane).
- Ustaw zegary obu laptopów zgodnie. Bez internetu nie ma NTP, a świeżość danych liczy się od zegara.

Dashboard gminy na laptopie B:

```bash
uv run golab serve --db var/laptop_b/golab.db --node gmina --port 8765 --keys-dir var/laptop_b/keys
```

Potem otwórz `ui/index.html` w przeglądarce (działa z dysku, bez internetu). Inny adres API: `ui/index.html?api=http://127.0.0.1:PORT`. Pakiet można wczytać przyciskiem „Wczytaj pakiet z pendrive'a” albo przeciągnąć plik `.golab` na mapę. Endpointy API są opisane w docstringu `src/golab/sync/api.py`.

Komendy ręczne, oczekiwane wyniki, komunikaty błędów i model na innej maszynie w sieci lokalnej: [`docs/test_2_laptopy.md`](docs/test_2_laptopy.md).

## Komendy CLI

Pełna lista: `uv run golab --help`, opcje: `uv run golab <komenda> --help`. Większość komend wymaga `--db <baza>` i `--node <węzeł>`.

| Komenda | Co robi |
|---|---|
| `golab acp` | Serwer ACP po stdio dla Air (`--node`, `--db`, `--operator`, `--keys-dir`, `--source`) |
| `golab placowka` | Placówka bez Air: agent w terminalu, zgoda, pakiet na pendrive (`--outbox`, `--okno`) |
| `golab doctor` | Sprawdzenie instalacji: Python, `var/`, profile, dane, klucze, Ollama i model |
| `golab keys` | Klucze węzła do podpisu i szyfrowania (`--node`, `--keys-dir`); przy istniejącym kluczu kończy się błędem |
| `golab trust` | Dopisanie klucza publicznego innego węzła do zaufanych (`--node`, `--pub`) |
| `golab ingest` | Wczytanie Excela albo zdjęcia węzła do dziennika |
| `golab export` | Podgląd pakietu, pytanie o zgodę i zapis (`--profile`, `--to`, `--out`, `--yes`) |
| `golab import` | Wczytanie pakietów `.golab` do dziennika |
| `golab blocked` | Zablokowane zasoby: paliwo jest, prądu nie ma |
| `golab forecast` | Agregaty krytyczne według czasu do wyczerpania paliwa |
| `golab plan` | Plan zasilania i tankowania bez zatwierdzenia (`--hours`) |
| `golab approve` | Zatwierdzenie planu po zgodzie (`--operator`, `--plan-id`, `--yes`) |
| `golab deliver` | Zapis tankowania według zatwierdzonego planu (`--generator`, `--liters`, `--operator`, `--kierowca`) |
| `golab ledger` | Ewidencja wydań paliwa |
| `golab status` | Ekran TERAZ bez LLM: kolejka, czasy, plan i wydania w terenie (`--json`) |
| `golab serve` | Lokalne API dla dashboardu na 127.0.0.1, domyślnie port 8765 |
| `golab backup` | Kopia zapasowa bazy (`--to`, np. pendrive; domyślnie `GOLAB_BACKUP_DIR` albo `var/backup`) |
| `golab restore` | Przywrócenie bazy z kopii (`--from`, `--force`) |

Kopie zapasowe dziennika powstają też automatycznie przed importem, zatwierdzeniem planu i tankowaniem.

Skrypty w `scripts/`:

| Skrypt | Co robi |
|---|---|
| `reset_demo.sh` | Czysty `var/`, dane MVP, puste węzły (`--preload`, `--keys`) |
| `laptop_a.sh`, `laptop_b.sh` (i `.ps1`) | Test na dwóch laptopach z pendrive |
| `gen_scenario.py` | Dane MVP (seed 20261205) |
| `gen_gmina_v2.py` | Gmina Leśna v2 (seed 20170812); `--teraz` daje godziny od bieżącej chwili, `--tylko <węzeł>` jedną kartę albo pliki gminy, `--dzien`, `--pusta`, `--out` |
| `gen_zeszyt.py` | Zdjęcia zeszytu agregatu DPS i oczekiwany odczyt |
| `demo_przekazania.py` | Przykładowe przekazania do pokazu dashboardu bez modelu (`--db`) |
| `bench_cpu.py` | Pomiar modelu na samym CPU |
| `mapa_osm_svg.py`, `mapa_odcinki.py` | Podkład mapy i odcinki dróg dla dashboardu |

Testy modeli z Ollamą: `uv run python -m golab.llm.smoke <model>` (5 pytań scenariusza) i `uv run python -m golab.llm.dialogs <model> <rozmowy…>`.

## Narzędzia agenta

| Węzeł | Narzędzia |
|---|---|
| Stacja paliw | `ingest_source`, `preview_export`, `export_bundle`, `audit_log`, `show_source` |
| Inna placówka (np. apteka) | jak stacja, plus `facility_status` (prąd, lodówka, zapasy, potrzeby) |
| Placówka z `GOLAB_MCP` | dodatkowo narzędzia serwera MCP systemu klienta jako `mcp_<nazwa>`, np. `mcp_stan_magazynu` |
| Gmina | `ingest_source`, `read_photo`, `import_bundle`, `find_blocked_resources`, `forecast_generators`, `facilities_status`, `advise`, `propose_fuel_plan`, `approve_plan`, `record_delivery`, `fuel_ledger`, `audit_log`, `show_source`, `explain_event` |
| Gmina z `GOLAB_V2_TOOLS=1` | dodatkowo `situation_overview`, `impact_analysis`, `propose_operational_plan`, `zaproponuj_trase_patrolu`; `approve_plan` zatwierdza też plan operacyjny |

## Zmienne środowiskowe

Ustaw je przed startem Air albo w polu `"env"` wpisu w `~/.jetbrains/acp.json` (wzór w `config/acp.json`).

| Zmienna | Domyślnie | Co robi |
|---|---|---|
| `GOLAB_MODEL` | `qwen3.5:4b` | Model z `ollama list` |
| `OLLAMA_HOST` | `http://localhost:11434` | Adres Ollamy, np. maszyna z modelem w sieci lokalnej |
| `GOLAB_CHAT_TEMPLATE` | brak | `chatml`: prompt składa kod zamiast szablonu modelu (wymagane dla Bielika) |
| `GOLAB_NUM_CTX` | ustawienie Ollamy | Długość kontekstu, dla Bielika `16384` |
| `GOLAB_V2_TOOLS` | brak | `1` włącza narzędzia gminy v2 |
| `GOLAB_LLM_TIMEOUT` | `300` | Limit jednej odpowiedzi modelu w sekundach |
| `GOLAB_KEEP_ALIVE` | `30m` | Jak długo model zostaje w pamięci po pytaniu |
| `GOLAB_VISION_MODEL` | jak `GOLAB_MODEL` (`qwen3.5:4b`) | Model do odczytu zdjęć zeszytu |
| `GOLAB_OPERATOR` | `operator` | Kto zatwierdza, gdy nie podano `--operator` |
| `GOLAB_MCP` | brak | Komenda serwera MCP systemu klienta (stdio), np. `uv run python -m golab.ingest.system_apteki_mcp`; jego narzędzia dostaje agent placówki |
| `GOLAB_OUTBOX` | `var/outbox` | Katalog na pakiety z `export_bundle`, np. pendrive; gdy katalogu nie ma, narzędzie zgłasza błąd i nic nie zapisuje |
| `GOLAB_BACKUP_DIR` | `var/backup` obok bazy | Katalog kopii zapasowych dziennika |
| `GOLAB_ALLOW_UNSIGNED` | brak | `1` dopuszcza pakiety bez podpisu; tylko testy i szybkie demo |
| `GOLAB_LLM_SCRIPT` | brak | Plik z gotowymi odpowiedziami zamiast Ollamy; do testów serwera ACP |

## Dane

Używamy wyłącznie **danych syntetycznych** wygenerowanych przez zespół. Placówki, firmy, NIP-y i osoby są fikcyjne. Generatory działają bez sieci i z ustalonym seedem.

- **MVP** (`scripts/gen_scenario.py`): `data/stacja_orlik/stany.xlsx` i `data/gmina/agregaty.xlsx`. Arkusz `Klienci` w Excelu stacji to celowa przynęta: test sprawdza, że żadna jego wartość nie trafia do gminy.
- **Zeszyt agregatu DPS** (`scripts/gen_zeszyt.py`): zdjęcia kartek (wyraźna, krzywa, z poprawką i kleksem) i oczekiwany odczyt w `data/dps/zeszyt_agregatu/`.
- **Gmina Leśna v2** (`scripts/gen_gmina_v2.py`): rejestr placówek, zależności, drogi, agregaty, meldunki i służby w `data/gmina_v2/` oraz 8 kart placówek w `data/gmina_v2/placowki/`. Karty mają przynęty (ceny, obroty, klienci), których testy szukają w pakietach.
- **Magazyn apteki dla MCP** (`src/golab/ingest/system_apteki_mcp.py`): 4 leki (ilość, chłód, cena). Serwer zakłada bazę SQLite przy pierwszym uruchomieniu, w `var/`, czyli poza repo.
- **Podkład mapy dashboardu**: OpenStreetMap (ODbL) i ortofotomapa GUGiK dla gminy Chełm w `ui/mapa/chelm/`. To jedyne prawdziwe dane geograficzne w repo.

Opis zbiorów (źródło, licencja, skrypt, seed): [`docs/dane.md`](docs/dane.md). Formaty plików: [`data/README.md`](data/README.md) i [`data/gmina_v2/README.md`](data/gmina_v2/README.md).

MVP działa wyłącznie na danych syntetycznych. Podpisy i szyfrowanie są w kodzie, ale nie deklarujemy bezpiecznego wdrożenia na prawdziwych danych.

## Metryki

| Metryka | Wynik | Jak sprawdzić |
|---|---|---|
| Rozmiar pakietu stacja → gmina | 452–460 B bez kluczy, ok. 595 B podpisany i zaszyfrowany (cel < 2 KB) | `tests/scenarios/test_fuel_unlock.py` |
| Pola, które wyszły ze stacji | 6 z 8 z arkusza `Stany`, 0 z arkusza `Klienci` | `test_station_bundle_reaches_gmina_without_secrets` |
| Wycieki ceny, obrotów i klientów do gminy | 0 (w pakiecie i w całej bazie gminy) | jw. |
| Plan zgodny ze złotą prawdą | ZK → stacja 2 h / 14 l; P3 90 → SZTAB 60 → DPS 42 = 192 l | `uv run pytest tests/scenarios` |
| Test dymny `qwen3.5:4b` | 5/5 trafionych narzędzi, 5/5 zweryfikowanych odpowiedzi, 3,9 GB RAM (Apple M5) | `uv run python -m golab.llm.smoke qwen3.5:4b` |
| Rozmowy gminy, Bielik 11B vs `qwen3.5:4b` | 17/17 vs 13/17 tur z właściwym narzędziem | [`docs/modele.md`](docs/modele.md) |

## Testy

```bash
uv run pytest -q              # wszystkie testy, bez modelu i bez sieci
uv run pytest tests/scenarios # scenariusze MVP i v2 ze złotą prawdą
```

Testy modułów leżą w `tests/<moduł>/`, testy scenariuszy w `tests/scenarios/`. Testy z modelem (`golab.llm.smoke`, `golab.llm.dialogs`, `scripts/bench_cpu.py`) uruchamia się osobno i wymagają Ollamy.

## Struktura repo i właściciele

Pliki spoza swojego obszaru zmieniamy tylko po przekazaniu na tablicy zespołu (zasady w [`CLAUDE.md`](CLAUDE.md)).

| Katalog | Zawartość | Właściciel |
|---|---|---|
| `src/golab/acp/` | serwer ACP po stdio, pętla narzędzi, okna zgody, narzędzia węzłów | Michał |
| `src/golab/llm/` | klient Ollamy, tryb `chatml`, test dymny, rozmowy testowe, odczyt zdjęć | Michał |
| `src/golab/schemas/`, `pyproject.toml`, `uv.lock` | wspólne kontrakty (Pydantic), zależności | Michał |
| `config/acp.json` | wzór konfiguracji Air | Michał |
| `src/golab/events/` | dziennik zdarzeń SQLite, ewidencja tankowań i wydań, kopie zapasowe, mapa niewiedzy | Stasiek |
| `src/golab/profiles/`, `config/profiles/` | profile węzłów, biała lista pól, oferty z rezerwą | Stasiek |
| `src/golab/sync/` | pakiety `.golab`, podpis i szyfrowanie, CLI, `golab status`, `golab serve`, `golab placowka` | Stasiek |
| `src/golab/ingest/` | import Excela, karty placówek, rejestr gminy, meldunki służb, zdjęcia zeszytu | Tomek |
| `src/golab/planning/` | zablokowane zasoby, prognozy, plan tankowania, graf skutków, kolejka, porady | Tomek |
| `src/golab/audit/` | czarna skrzynka i walidator cytatów | Tomek |
| `src/golab/logistics/` | dopasowanie potrzeb do ofert, sieć dróg, trasy pojazdów i patroli | Stasiek |
| `data/`, `scripts/`, `tests/scenarios/`, `docs/` | dane syntetyczne, skrypty, testy scenariuszy, dokumentacja | Piotrek |
| `ui/` | dashboard sztabu (HTML/JS, mapa offline) na API `golab serve` | Piotrek |
| `tools/board` | tablica zespołu (przypięte issue #1) | zespół |

## Dokumentacja

| Dokument | Treść |
|---|---|
| [`docs/Golab_better.md`](docs/Golab_better.md) | Pełna koncepcja, zakres P0/P1/P2, ryzyka |
| [`docs/architektura.md`](docs/architektura.md) | Model zdarzeń, granica prywatności, format pakietu, mapa modułów |
| [`docs/uruchomienie.md`](docs/uruchomienie.md) | Instalacja od zera na Linuxie, macOS i Windows, konfiguracja Air, rozwiązywanie problemów |
| [`docs/demo.md`](docs/demo.md) | Scenariusz demo MVP minuta po minucie i plan B |
| [`docs/test_2_laptopy.md`](docs/test_2_laptopy.md) | Test apteka → pendrive → gmina, oczekiwane wyniki i błędy |
| [`docs/wersja_v2.md`](docs/wersja_v2.md) | Gmina Leśna v2: scenariusz, model danych, narzędzia decydenta |
| [`docs/modele.md`](docs/modele.md) | Dobór modeli i pomiary (Qwen, Bielik, CPU, model wizyjny) |
| [`docs/dane.md`](docs/dane.md) | Opis zbiorów danych wymagany przez regulamin |

## Zespół Absolute Edge

| Kto | Obszar |
|---|---|
| Michał ([@M1chalS](https://github.com/M1chalS)), lider | agent ACP, LLM, kontrakty |
| Stasiek ([@Ludek0303](https://github.com/Ludek0303)) | zdarzenia, profile, pakiety i synchronizacja |
| Tomek ([@TomAsh97e](https://github.com/TomAsh97e)) | import Excela, logika gminy, walidator cytatów |
| Piotrek ([@PiotrekPWP25](https://github.com/PiotrekPWP25)) | dane syntetyczne, scenariusz demo, testy scenariusza, dokumentacja |
