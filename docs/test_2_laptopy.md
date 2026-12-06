# Test na dwóch laptopach: apteka → pendrive → gmina

Część epiku #139, zadanie #146. Laptop A to apteka (węzeł `apteka-lipowa`), laptop B to gmina (węzeł `gmina`). Oba działają bez sieci. Jedyny kanał wymiany to pendrive.

Skrypty: `scripts/laptop_a.sh` i `scripts/laptop_b.sh` (Linux, macOS), `scripts/laptop_a.ps1` i `scripts/laptop_b.ps1` (Windows). Wersja PowerShell **nieprzetestowana – do dokończenia na Windowsie** (pwsh nie był dostępny).

## 1. Przygotowanie (z internetem, przed testem)

Na obu laptopach:

1. Sklonuj repo i wejdź do katalogu.
2. `uv sync`
3. Zainstaluj Ollamę i pobierz model: na placówce `ollama pull qwen3.5:4b`, w gminie Bielik 11B (`SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M`, przy małej pamięci `GOLAB_NUM_CTX=16384`). Zrób to przed wyłączeniem Wi-Fi.

```bash
ollama pull qwen3.5:4b          # laptop A (placówka)
ollama pull <model gminy>       # laptop B, 8B lub większy; wybór przez GOLAB_MODEL
ollama list
```

Przed odcięciem sieci uruchom `uv run pytest -q` na obu laptopach. Wszystkie testy mają przejść (bez modelu, ok. 12 s).

Potem wyłącz Wi-Fi i odłącz kabel. Sprawdź, że nic nie łączy się z siecią. Ustaw zegary obu laptopów na tę samą datę i godzinę (szczegóły w sekcji 7), bo bez internetu nie ma NTP.

Pendrive: dowolny katalog, np. `/media/pendrive/golab` albo `E:\golab`.

Ważne: skrypty trzymają dane w `var/laptop_a` i `var/laptop_b` (osobna baza i osobne klucze na laptop). Dzięki temu przebieg na sucho da się zrobić na jednym komputerze. Katalog `var/` jest w `.gitignore`.

## 2. Kolejność (wymiana kluczy przez pendrive)

Wymiana kluczy wymaga dwóch rund. Apteka szyfruje pakiet kluczem publicznym gminy, więc najpierw musi mieć `gmina.pub`. Najkrótsza kolejność to **B → A → B**:

1. **Laptop B:** `scripts/laptop_b.sh <pendrive>`. Skrypt tworzy klucze gminy (tylko gdy ich brak), kopiuje `gmina.pub` na pendrive, generuje rejestr gminy z godzinami od bieżącej chwili (`gen_gmina_v2.py --teraz --tylko gmina` do `var/laptop_b/gmina/`) i wczytuje `{placowki,agregaty,zaleznosci,drogi,meldunki,sluzby}.xlsx` (meldunki dają kuriera KPP do trasy patrolu, a `sluzby` rejestr służb). Rejestr wczytuje się tylko w pierwszym przebiegu (gdy w bazie nie ma jeszcze `placowka_rejestr`). Pakietów jeszcze nie ma.
2. **Laptop A:** `scripts/laptop_a.sh <pendrive>`. Skrypt tworzy klucze apteki, kopiuje `apteka-lipowa.pub` na pendrive, ufa `gmina.pub` (`golab trust`), generuje kartę apteki z godzinami od bieżącej chwili (`gen_gmina_v2.py --teraz --tylko apteka-lipowa` do `var/laptop_a/karta/`), wczytuje ją i eksportuje pakiet dla gminy. Właściciel apteki widzi, co wyjdzie, i odpowiada na pytanie „Wysłać? [t/N]”. Opcja `--yes` pomija pytanie. Używaj jej tylko w automatycznych przebiegach na sucho. W prawdziwym teście zgoda zostaje.
3. **Laptop B:** `scripts/laptop_b.sh <pendrive>` drugi raz. Skrypt widzi rejestr w bazie i pisze „Rejestr gminy jest już w …: pomijam generowanie i wczytanie”, więc liczba zdarzeń gminy się nie zmienia. Ufa `apteka-lipowa.pub`, importuje `*__gmina__*.golab` z pendrive'a (pierwszy import: „duplikaty 0”) i pokazuje `golab status`.

Jeśli zaczniesz od A: pierwsza runda A kończy się komunikatem „Na pendrivie nie ma gmina.pub. Zanieś pendrive na laptop B, uruchom scripts/laptop_b.sh i wróć tutaj.” (kod 0). Wtedy kolejność to A → B → A → B.

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\laptop_a.ps1 -Pendrive E:\golab [-Yes]
powershell -ExecutionPolicy Bypass -File scripts\laptop_b.ps1 -Pendrive E:\golab
```

Ponowne uruchomienie jest bezpieczne:

- Klucze nie są generowane od nowa. `golab keys` przy istniejącym kluczu kończy się błędem `[Errno 17] File exists`, więc skrypt woła go tylko przy braku klucza.
- Każde uruchomienie generuje dane od nowa z bieżącą godziną, więc ingest dopisuje świeży odczyt, a w stanie liczy się najnowszy. Pliki z repo (`data/gmina_v2/`) mają godziny dnia demo i w inny dzień wyszłyby jako „nieaktualne” albo „z przyszłości”.
- Powtórny import daje duplikaty, nie nowe zdarzenia.

## 3. Te same kroki ręcznie

Blok z komendami, które wykonują skrypty. `<pendrive>` to katalog na pendrive'ie.

```bash
# A (apteka)
uv run golab keys --node apteka-lipowa --keys-dir var/laptop_a/keys
cp var/laptop_a/keys/apteka-lipowa.pub <pendrive>/
uv run golab trust --node gmina --pub <pendrive>/gmina.pub --keys-dir var/laptop_a/keys
uv run python scripts/gen_gmina_v2.py --teraz --tylko apteka-lipowa --out var/laptop_a/karta
uv run golab ingest --db var/laptop_a/golab.db --node apteka-lipowa var/laptop_a/karta/apteka-lipowa.xlsx
uv run golab export --db var/laptop_a/golab.db --profile config/profiles/apteka.yaml --to gmina --out <pendrive> --keys-dir var/laptop_a/keys

# B (gmina)
uv run golab keys --node gmina --keys-dir var/laptop_b/keys
cp var/laptop_b/keys/gmina.pub <pendrive>/
uv run python scripts/gen_gmina_v2.py --teraz --tylko gmina --out var/laptop_b/gmina    # ten i ingest tylko przy pustej bazie, ponowne wczytanie dubluje rejestr
uv run golab ingest --db var/laptop_b/golab.db --node gmina var/laptop_b/gmina/placowki.xlsx    # i agregaty, zaleznosci, drogi, meldunki, sluzby
uv run golab trust --node apteka-lipowa --pub <pendrive>/apteka-lipowa.pub --keys-dir var/laptop_b/keys
uv run golab import --db var/laptop_b/golab.db --node gmina --keys-dir var/laptop_b/keys <pendrive>/apteka-lipowa__gmina__*.golab
uv run golab status --db var/laptop_b/golab.db --node gmina
```

Blok grupuje komendy według laptopa. Uruchamiaj je w kolejności z sekcji 2: najpierw na B `keys`, `cp gmina.pub` i `ingest`, potem całe A, na końcu na B `trust`, `import` i `status`. Komendę `golab keys` uruchamiaj tylko raz, bo przy istniejącym kluczu kończy się błędem.

## 4. Gmina: dashboard i pytania do AI

- Serwer: `uv run golab serve --db var/laptop_b/golab.db --node gmina --port 8765 --keys-dir var/laptop_b/keys`. Słucha tylko na 127.0.0.1.
- Dashboard: otwórz `ui/index.html` w przeglądarce (działa z dysku, bez internetu) albo podaj go przez `python -m http.server 8080 --bind 127.0.0.1 --directory ui` i wejdź na http://localhost:8080. Inny adres API: `?api=http://127.0.0.1:PORT`. Kontrakt jest w docstringu `src/golab/sync/api.py`.
- Zakładki w pasku górnym, jak w makiecie (klawisze F1–F5); podzakładki według kroków pracy sztabu (#178):
  - **Mapa:** mapa, kolejka, pytania; co 5 s `GET /api/snapshot`.
  - **Jednostki:** **Lista** to wszystkie placówki od najpilniejszych (stan, do kiedy działa, przyczyna, świeżość danych; klik pokazuje na mapie). **Przekazania** (`/api/ewidencja`): co placówka A wysłała placówce B, na czyje polecenie, którym pojazdem i czy dotarło, z filtrem po placówce. Na laptopie placówki pod spodem jest podgląd `/api/placowka`: co wychodzi do gminy, a co zostaje. Do pokazu bez modelu: `uv run python scripts/demo_przekazania.py --db <baza gminy>` zatwierdza plan i zapisuje przykładowe przekazania (3 dostarczone, 1 w drodze).
  - **Baza danych** (audyt): **Dziennik zdarzeń** (`/api/zdarzenia`, z filtrem typu i węzła) i **Czarna skrzynka** (`/api/skrzynka`).
  - **Decyzje:** **Do decyzji** to licznik (pilne pozycje i plan czekający na zgodę), plan, kolejka i historia planów; zatwierdza się w Air. **Ewidencja wydań** (`/api/ewidencja`) to kto ile wydał i na czyje polecenie. Zapełnia ją zatwierdzenie planu i tankowania w Air albo `golab approve` / `golab deliver`.
  - **Misja:** **Trasy i patrole** to karty tras z planu, gdzie patrol ma odebrać pakiet, dostępne patrole i pojazdy, drogi nieprzejezdne. **Pakiety** (`/api/pakiety`) to historia importów z pendrive'a.
- Na dashboardzie: przycisk „Wczytaj pakiet z pendrive'a” (albo przeciągnij plik `.golab` na mapę) robi to samo co curl niżej. Po imporcie apteka zmienia się z „brak danych” na stan z pakietu, a świeże dane rosną do 9 z 9.
- Ostatni pakiet, kopię zapasową i dyżur dashboard bierze z `meta` w snapshocie (#158). `?` oznacza, że importu albo kopii jeszcze nie było.
- Import przez API zamiast `golab import`:

```bash
curl -s -H 'Content-Type: application/octet-stream' --data-binary @<pendrive>/apteka-lipowa__gmina__XXXX.golab 'http://127.0.0.1:8765/api/import?plik=apteka.golab'
```

  Pakiet poprawny daje 200 `{"plik": ..., "dodane": 4, "duplikaty": 0, "podpisany": true, "od": "apteka-lipowa"}`. Zły pakiet daje 400 `{"blad": "...", "odrzucony": true}`.

- Pytania do AI: `POST /api/zapytaj` albo Air (`golab acp --node gmina --db ...`, wzór `config/acp.json`). Sprawdzone w rundzie 3 na Bieliku 11B (§9, #139).
- Pytania do sprawdzenia, gdy model będzie gotowy:
  - „Która placówka straci chłodzenie leków najwcześniej?”
  - „Skąd wiadomo, że lodówka w aptece nie działa?”
  - „Co dostaliśmy od apteki?”
- Oczekiwany wynik: każda liczba ma cytat `[ev:...]` i plik `apteka-lipowa.xlsx`.
- Czas odpowiedzi większego modelu: Bielik 11B na Macu z Apple GPU 11,7–71,9 s na pytanie (runda 3, §9).

Uwaga dla Air: `golab acp --keys-dir var/laptop_X/keys --source <karta>` używa kluczy i karty ze skryptu bez kopiowania (#161). Wzór apteki to wpis „GołąbAI – Apteka Lipowa” w `config/acp.json`. Pakiety z Air trafiają do katalogu z `GOLAB_OUTBOX` (#214), więc dopisz w `env` agenta placówki `"GOLAB_OUTBOX": "<pendrive>"`. Bez tej zmiennej pakiet ląduje w `var/outbox` i trzeba go przenieść ręcznie. Gdy pendrive nie jest wpięty, narzędzie zgłasza błąd jeszcze przed oknem zgody i nie tworzy katalogu. Apteka ma własne narzędzia (`facility_status`: prąd, lodówka, chłód, potrzeby) zamiast narzędzi stacji. Polecenie „Przygotuj pakiet dla gminy” od razu woła `export_bundle` z kodu (#222).

Laptop A bez Air (#218): `golab placowka --node apteka-lipowa --db var/laptop_a/golab.db --keys-dir var/laptop_a/keys --source var/laptop_a/karta/apteka-lipowa.xlsx --outbox <pendrive>` wczytuje kartę, pokazuje okno zgody w terminalu (`Zgoda? [t/N]`) i zapisuje pakiet na pendrive. `--okno` pokazuje to samo w przeglądarce (127.0.0.1): Excel placówki, co wychodzi, co zostaje i przycisk zgody.

### Demo na kilku laptopach z modelem na innej maszynie

Każdy laptop uruchamia własne `golab serve` (API słucha tylko na 127.0.0.1) i otwiera dashboard u siebie. Model językowy może stać na mocniejszej maszynie w sieci lokalnej (Mac Michała, Linux Tomka z 32 GB):

- Na maszynie z modelem: `OLLAMA_HOST=0.0.0.0 ollama serve`, żeby Ollama przyjmowała połączenia z sieci lokalnej, i pobrany model.
- Na laptopie z dashboardem: przed `golab serve` ustaw `OLLAMA_HOST=http://<IP maszyny z modelem>:11434` i `GOLAB_MODEL=<nazwa modelu>`. Czat w zakładce „Mapa” i Air pytają wtedy tamten model. Ruch idzie tylko po sieci lokalnej, bez internetu.
- Na CPU jedno pytanie trwa do ok. 3 min (pomiar Tomka, #145). Ustaw `GOLAB_LLM_TIMEOUT` z zapasem i `GOLAB_KEEP_ALIVE=2m`.

## 5. Co sprawdzić (oczekiwane wyniki)

| Krok | Oczekiwany wynik |
|---|---|
| Ingest apteki | `Wczytano var/laptop_a/karta/apteka-lipowa.xlsx: 1× stan_placowki, 2× zapas, 1× potrzeba.` |
| Podgląd eksportu | 4 zdarzenia. Wychodzą tylko pola z białej listy `apteka.yaml`: `prad_z_sieci=False`, `lodowka_dziala=False`, `temperatura_lodowki_c=6.0`, zapas chłodu `autonomia_h=4.5`, insulina `ilosc=60.0 op.`, potrzeba agregatu `moc_kw_min=1.0`. Nie wychodzą pacjenci, recepty, sprzedaż ani ceny (lista `never`). Linia `Podpisany i zaszyfrowany.` |
| Eksport | `Zapisano <pendrive>/apteka-lipowa__gmina__<hash>.golab (~1 KB)` |
| Odmowa zgody (`n`) | `Wysłać? [t/N] Anulowano, nic nie zapisano.`, kod 1. Na pendrivie nie ma pakietu. |
| Ingest rejestru gminy | `13× placowka_rejestr`, `6× agregat`, `17× zaleznosc`, `18× droga` |
| Import | `apteka-lipowa__gmina__<hash>.golab: dodane 4, duplikaty 0` |
| Status | W sekcji Świeżość apteka-lipowa jest oznaczona jako świeża. W sekcji KOLEJKA jest pozycja „Zabezpiecz chlod dla Apteka Neptun” z cytatami `[ev:...]`. W CZAS DO WYCZERPANIA jest wiersz „Apteka Neptun”. Pozostałe placówki mają „nigdy” (nie wysłały pakietu). |
| `GET /api/snapshot` | 200, JSON jak `golab status --json`, plus pole `"wersja"` |

## 6. Błędy i ich komunikaty (sprawdzone na sucho)

| Sytuacja | Jak wywołać | Komunikat | Kod |
|---|---|---|---|
| Gmina nie ufa aptece | Pomiń `golab trust` apteki na B | `<plik>: odrzucony: Pakiet <plik> pochodzi od nieznanego węzła 'apteka-lipowa' (brak w rejestrze zaufanych)` | 1 |
| Zły podpis | Apteka wygenerowała nowy klucz, gmina ufa staremu | `odrzucony: Pakiet apteka-lipowa__gmina__<hash>.golab ma nieprawidłowy podpis węzła apteka-lipowa` | 1 |
| Uszkodzony plik | Zmień jeden bajt pakietu | `odrzucony: Pakiet <plik> nie daje się odszyfrować kluczem węzła gmina (inny odbiorca albo uszkodzony plik)` | 1 |
| Pakiet do innego węzła | `--to wodociag` | Ten sam komunikat co przy uszkodzonym pliku | 1 |
| Pakiet zaszyfrowany dla innej gminy | Gmina wygenerowała nowe klucze po eksporcie | Ten sam komunikat co przy uszkodzonym pliku | 1 |
| Plik, który nie jest pakietem | Plik `smiec.golab` | `odrzucony: Pakiet smiec.golab nie jest podpisany, a węzeł gmina przyjmuje tylko podpisane` | 1 |
| Gmina bez kluczy | `golab import` bez `golab keys --node gmina` | `golab import: Węzeł gmina nie ma kluczy w <katalog>/, a pakiety bez podpisu są wyłączone. Wygeneruj klucze: golab keys --node gmina, potem golab trust --node <inny węzeł> --pub <jego plik .pub>. Tylko testy i szybkie demo: GOLAB_ALLOW_UNSIGNED=1` | 1 |
| Powtórzony pakiet | Import tego samego pliku drugi raz | `dodane 0, duplikaty 4` | 0 |

Powtórzony pakiet to nie błąd. Dziennik nie dubluje zdarzeń.

Stary pakiet po nowym: zdarzenia mają identyfikatory z treści, więc stary pakiet nie nadpisuje nowego. Status po imporcie starego pakietu po nowym był identyczny jak przed importem (cytuje nowsze zdarzenie). Uwaga: ponowny eksport zawiera wszystkie zdarzenia węzła, także już wysłane. W przebiegu było to 8 zdarzeń: 4 stare i 4 nowe.

Przez API (`POST /api/import`) każdy błąd pakietu daje 400 `{"blad": "<ten sam komunikat>", "odrzucony": true}`. Baza nie jest wtedy zmieniana.

W przebiegu odrzucenie jednego pakietu nie przerywa `laptop_b.sh`. Status i tak się pokazuje, a na stderr pojawia się „Część pakietów odrzucono, patrz komunikaty wyżej.”

## 7. Uwagi z przebiegu na sucho

- Dane syntetyczne mają `czas_pomiaru` 2026-12-06 07:30. Jeśli zegar laptopa jest wcześniej, świeżość pokazuje „0 min”, a czas do wyczerpania liczy się od „teraz”. Ustaw zegary obu laptopów zgodnie przed testem. Bez internetu nie ma NTP.
- `golab status` nie pokazuje temperatury lodówki. Jest w pakiecie i w dzienniku.
- Komunikat dla złego odbiorcy i dla uszkodzonego pliku jest ten sam. Nie da się ich odróżnić po treści.

## 8. Do dokończenia

- Skrypty `.ps1` na Windowsie: nieprzetestowane (brak pwsh na laptopach testowych).
- Zrobione w rundach 2 i 3 (§9): modele na obu laptopach, pytania do AI przez `/api/zapytaj` (Bielik), placówka na qwen3.5:4b (prototyp terminalowy, dziś `golab placowka`), dwa fizyczne laptopy z prawdziwym pendrive'em.

## 9. Przebiegi

| Data | Laptopy | Model | Czas | Wynik |
|---|---|---|---|---|
| 2026-12-05 | 1 komputer (Linux), przebieg na sucho, pendrive = katalog tymczasowy | brak (bez modelu) | B→A→B ok. 3 s | OK: klucze, eksport z pytaniem i z `--yes`, import, duplikaty, status, API snapshot/import, 7 przypadków błędów. Pytania do AI: w rundzie 3. |

| 2026-12-06 | Runda 2, laptop A (Linux, CPU, bez GPU), pendrive FAT | qwen3.5:4b | apteka 267 s od polecenia do pakietu | OK: jedno polecenie „Przygotuj pakiet dla gminy”, pakiety apteki (4 zdarzenia) i stacji (1) zapisane na pendrive przez `GOLAB_OUTBOX`, nic spoza białej listy. Model stacji drugi raz wołał `ingest_source` i pominął podgląd, poprawione w #221 i #222. Szczegóły: #217 |
| 2026-12-06 | Runda 3, laptop B (Mac, Apple GPU), pendrive z rundy 2 | Bielik 11B Q4_K_M | pytania 11,7–71,9 s | OK: import „dodane 4 / 1, duplikaty 0”, dashboard, prywatność (`PRZYNĘTY: brak`), 3 testy błędów. 7 z 8 pytań poprawnych, wszystkie zweryfikowane. „Skąd wiadomo…” brało ID z przykładu, poprawione w #229. Szczegóły: #139 |
| 2026-12-06 | 1 komputer (Linux), `laptop_b.sh` dwa razy pod rząd | brak | — | OK po #226: drugi przebieg pomija rejestr gminy, import „dodane 4, duplikaty 0”, zepsuta baza przerywa skrypt |
| 2026-12-06 | 1 komputer (Linux, CPU, `num_gpu=0`) | qwen3.5:4b | ok. 45 s na turę | OK: `golab placowka` (#221), pakiet na pendrive zaraz po zgodzie, model tylko streszcza |

Dopisz wiersz po każdym przebiegu.
