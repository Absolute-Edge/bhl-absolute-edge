# GołąbAI: sieć bez sieci

> Zamieniamy potencjał lokalnych firm i placówek w rozproszoną rezerwę kryzysową gminy, która działa nawet wtedy, gdy znika sieć.

GołąbAI to lokalni agenci AI dla gminy i firm z jej terenu. Każdy węzeł (stacja paliw, sztab gminy) ma własny agent z lokalnym modelem w Ollamie i własny dziennik zdarzeń w SQLite. Węzły nie potrzebują internetu. Dane przenoszą patrole policji, wojska albo OSP jako małe pliki `.golab`, np. na pendrive. Firma decyduje, co wysyła, a sztab gminy zatwierdza każdy plan.

Projekt na BEST Hacking League 2026. Treść zadania: [`docs/Zadanie-AI.pdf`](docs/Zadanie-AI.pdf). Pełna koncepcja: [`docs/Golab_better.md`](docs/Golab_better.md).

## Scenariusz MVP: „paliwo jest, prądu nie ma”

Blackout. Stacja Orlik ma w zbiornikach 8000 l ON i 5000 l PB, ale bez prądu nie działa dystrybutor. Agregaty w pompowni, sztabie i DPS za kilka godzin staną.

1. **Stacja.** Agent czyta Excel stacji i pokazuje, co wyśle do gminy: tylko 6 pól z białej listy (stany paliwa, dystrybutor, terminal, przyłącze agregatu). Cena, obroty i klienci flotowi nigdy nie opuszczają stacji. Właściciel zatwierdza pakiet w oknie zgody.
2. **Patrol.** Plik `.golab` (poniżej 1 KB) trafia na pendrive i do sztabu.
3. **Gmina.** Agent importuje pakiet i wykrywa zablokowany zasób: paliwo jest, dystrybutor nie działa, ale stacja ma przyłącze 20 kW.
4. **Plan.** Kod liczy plan: agregat zakładu komunalnego AGR-ZK jedzie na stację na 2 h (14 l), a potem tankowanie agregatów krytycznych według czasu do wyczerpania paliwa: pompownia P3 90 l, sztab 60 l, DPS 42 l, razem 192 l. Wójt zatwierdza plan w oknie zgody.
5. **Ewidencja.** Każde tankowanie trafia do dziennika: kto, ile, na czyje polecenie i według którego planu.

Każda liczba w odpowiedzi agenta ma cytat `[ev:…]`, czyli ID zdarzenia z dziennika, a za nim plik i komórkę źródła. Scenariusz minuta po minucie: [`docs/demo.md`](docs/demo.md).

## Szybki start

Potrzebne: Python 3.12, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) i JetBrains Air (do części z agentem). Cała reszta działa offline.

```bash
git clone https://github.com/Absolute-Edge/bhl-absolute-edge.git
cd bhl-absolute-edge
uv sync
ollama pull qwen3.5:4b          # domyślny model obu węzłów, zapas: qwen3:4b-instruct-2507
scripts/reset_demo.sh --keys    # czysty var/, dane z data/, puste bazy i klucze obu węzłów
uv run pytest                   # cały scenariusz na funkcjach, bez modelu
```

Agent w Air (szczegóły i rozwiązywanie problemów: [`docs/uruchomienie.md`](docs/uruchomienie.md)):

```bash
mkdir -p ~/.jetbrains
sed "s#/PATH/TO/bhl-absolute-edge#$PWD#g" config/acp.json > ~/.jetbrains/acp.json
```

Potem zrestartuj Air, otwórz w nim katalog repo (agent szuka kluczy w `var/keys/` względem katalogu sesji) i wybierz w czacie agenta „GołąbAI – Stacja Orlik” albo „GołąbAI – Gmina”. Prompty do wpisania są w [`docs/demo.md`](docs/demo.md), np. dla gminy: `Czy gdzieś jest paliwo, którego nie da się wydać?`

Na Windowsie skrypty uruchamiaj w Git Bash, a w `~/.jetbrains/acp.json` zamień `.venv/bin/golab` na `.venv/Scripts/golab.exe`. Gdy `uv` nie jest w `PATH`: `UV="python -m uv" scripts/reset_demo.sh`.

### Bez modelu językowego

Agent tylko woła funkcje. Te same funkcje działają z terminala, więc pakiety, import i ewidencja nie zależą od LLM:

```bash
scripts/reset_demo.sh --preload --keys    # Excele w obu węzłach, klucze i wzajemne zaufanie
uv run golab export --db var/stacja-orlik.db --profile config/profiles/stacja_paliw.yaml --to gmina
mv var/outbox/*.golab var/inbox/
uv run golab import --db var/gmina.db --node gmina var/inbox/*.golab
uv run golab ledger --db var/gmina.db --node gmina
uv run golab backup --help                # kopie zapasowe dziennika, też na pendrive (GOLAB_BACKUP_DIR)
```

Zmienne środowiskowe: `GOLAB_MODEL` (model Ollamy), `GOLAB_OPERATOR` (kto zatwierdza), `GOLAB_BACKUP_DIR` (gdzie trafiają kopie dziennika).

## Jak to działa

```
 Stacja Orlik                     patrol (pendrive)                Gmina
 ┌──────────────────────┐        ┌───────────────┐        ┌──────────────────────────┐
 │ Excel stany.xlsx     │        │  plik .golab  │        │ import pakietu           │
 │  → dziennik SQLite   │ ─────▶ │  < 1 KB       │ ─────▶ │  → dziennik SQLite       │
 │ biała lista profilu  │        │  podpis +     │        │ zablokowane zasoby,      │
 │ okno zgody właściciela│       │  szyfrowanie  │        │ prognoza, plan (kod)     │
 │ agent ACP + Ollama   │        └───────────────┘        │ okno zgody wójta         │
 └──────────────────────┘                                 │ ewidencja tankowań       │
                                                          │ agent ACP + Ollama       │
                                                          └──────────────────────────┘
```

- **Dziennik zdarzeń.** Każdy fakt (stan stacji, agregat, plan, tankowanie) to niezmienne zdarzenie w SQLite ze źródłem: plik, komórka, kto i kiedy. ID zdarzenia to skrót treści, więc ponowny import tego samego pakietu niczego nie dubluje.
- **Biała lista w kodzie.** Profil stacji (`config/profiles/stacja_paliw.yaml`) wymienia pola, które mogą wyjść. Filtr działa niezależnie od modelu, a operator widzi pakiet przed wysłaniem.
- **Rachunki robi kod, nie LLM.** Czas do wyczerpania paliwa, kolejkę i litry liczy `golab.planning`. Model tylko wybiera narzędzie i przytacza wynik.
- **Walidator cytatów.** Każda liczba w odpowiedzi musi pochodzić z wyniku narzędzia i mieć cytat istniejącego zdarzenia. Odpowiedź bez pokrycia wraca do modelu do poprawy, a po drugiej porażce dostaje oznaczenie „niezweryfikowane”.
- **Zgoda człowieka.** Eksport pakietu i zatwierdzenie planu wymagają kliknięcia w oknie `session/request_permission` w Air. Odmowa też zostaje zapisana w dzienniku.
- **Pakiety `.golab`.** JSON skompresowany zstd, z podpisem i szyfrowaniem PyNaCl, gdy węzły mają klucze. Węzeł z kluczami odrzuca niepodpisane pakiety.
- **Zero sieci w runtime.** Model działa w lokalnej Ollamie, dane przenosi patrol.

## Co działa, a co jest docelowe

| | Zakres | Stan |
|---|---|---|
| **P0 (MVP)** | Agent ACP w Air z lokalnym modelem i narzędziami, import Excela, dziennik zdarzeń, biała lista i zgoda na eksport, pakiet plikowy, wykrywanie zablokowanego paliwa, prognoza agregatów, plan liczony kodem, zatwierdzenie planu, ewidencja tankowań, walidator cytatów, czarna skrzynka | działa, test scenariusza przechodzi wszystkie etapy |
| **P1** | Podpis i szyfrowanie pakietów (też w agencie w Air, #41), komendy bez LLM, zakres niepewności prognozy (spalanie ±20%) | działa |
| **P1** | Przepływ zapytanie–oferta między firmami, analiza efektu domina, mapa niewiedzy, dashboard z mapą, więcej placówek i meldunki mieszkańców | docelowe, niezrobione |
| **P2** | Automatyczne kopie dziennika przed importem, zatwierdzeniem planu i tankowaniem | działa (#45) |
| **P2** | Odczyt zdjęć zeszytu agregatu lokalnym modelem wizyjnym (#53) | dane ze złotą prawdą (#48) i filtr pakietu (#52) gotowe; odczyt modelem i import (#49–#51) w toku |
| **P2** | QR, głos, dynamiczny dobór modeli, trasy patroli | docelowe, niezrobione |

Demo pokazuje dwa węzły: stację i gminę. Docelowo w gminie jest wiele placówek, a koncepcja ([`docs/Golab_better.md`](docs/Golab_better.md) §15) opisuje cały zakres. Podpisy i szyfrowanie są gotowe w kodzie, ale MVP działa wyłącznie na danych syntetycznych i nie deklarujemy bezpiecznego wdrożenia na prawdziwych danych.

## Metryki

| Metryka | Wynik | Jak sprawdzić |
|---|---|---|
| Rozmiar pakietu stacja → gmina | 452–460 B bez kluczy, ok. 595 B podpisany i zaszyfrowany (cel < 2 KB) | `tests/scenarios/test_fuel_unlock.py`, `golab export` |
| Pola, które wyszły ze stacji | 6 z 8 z arkusza `Stany`, 0 z arkusza `Klienci` | `test_station_bundle_reaches_gmina_without_secrets` |
| Wycieki ceny, obrotów i danych klientów do gminy | 0 (w pakiecie i w całej bazie gminy) | jw. |
| Plan zgodny ze złotą prawdą | ZK → stacja 2 h / 14 l; P3 90 → SZTAB 60 → DPS 42 = 192 l | `uv run pytest tests/scenarios` |
| Trafność narzędzi i weryfikacja odpowiedzi (`qwen3.5:4b`) | 5/5 trafionych narzędzi, 5/5 zweryfikowanych odpowiedzi, średnio ok. 5 s na turę z narzędziem, 3,9 GB RAM (Apple M5, 32 GB) | `uv run python -m golab.llm.smoke qwen3.5:4b` |
| Czas demo w Air | próby generalne w toku (cel < 3:00) | [`docs/demo.md`](docs/demo.md) |

Szczegóły pomiarów modeli: [`docs/modele.md`](docs/modele.md).

## Dane

Używamy wyłącznie **danych syntetycznych** wygenerowanych przez zespół. Stacja, agregaty, firmy, NIP-y i osoby są fikcyjne. Skrypt `scripts/gen_scenario.py` (seed 20261205) generuje je powtarzalnie, bez sieci i bez bieżącej daty. Arkusz `Klienci` w Excelu stacji to celowa przynęta: test sprawdza, że żadna jego wartość nie trafia do gminy. Do rozszerzenia o odczyt zdjęć `scripts/gen_zeszyt.py` generuje zdjęcia kartek z zeszytu agregatu DPS (wyraźne, krzywe, z poprawką i kleksem) i oczekiwany odczyt.

Opis zbiorów (źródło, licencja, skrypt, seed) i zbiory rozważane poza MVP: [`docs/dane.md`](docs/dane.md). Formaty plików: [`data/README.md`](data/README.md).

## Struktura repo

```
src/golab/
  acp/         serwer ACP po stdio, pętla narzędzi, okna zgody
  llm/         klient Ollamy, test dymny modeli
  events/      dziennik zdarzeń SQLite, ewidencja tankowań, kopie zapasowe
  profiles/    profile węzłów i biała lista pól
  sync/        pakiety .golab, podpis i szyfrowanie, komendy bez LLM
  ingest/      import Excela do zdarzeń
  planning/    zablokowane zasoby, prognoza agregatów, plan tankowania
  audit/       czarna skrzynka i walidator cytatów
  schemas/     wspólne kontrakty (Pydantic)
config/        acp.json (wzór dla Air), profile węzłów
data/          dane syntetyczne scenariusza
scripts/       generator danych, reset demo
tests/         testy modułów i test całego scenariusza (tests/scenarios)
docs/          demo, uruchomienie, dane, modele, koncepcja, treść zadania
tools/board    tablica zespołu (issue #1)
```

## Zespół Absolute Edge

| Kto | Obszar |
|---|---|
| Michał ([@M1chalS](https://github.com/M1chalS)), lider | agent ACP, LLM, kontrakty |
| Stasiek ([@Ludek0303](https://github.com/Ludek0303)) | zdarzenia, profile, pakiety i synchronizacja |
| Tomek ([@TomAsh97e](https://github.com/TomAsh97e)) | import Excela, logika gminy, walidator cytatów |
| Piotrek ([@PiotrekPWP25](https://github.com/PiotrekPWP25)) | dane syntetyczne, scenariusz demo, testy scenariusza, dokumentacja |
