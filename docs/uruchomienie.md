# Uruchomienie GołąbAI od zera (Linux, macOS, Windows)

GołąbAI działa jako agent ACP: JetBrains Air uruchamia `golab acp` jako podproces i rozmawia z nim przez stdin/stdout. Model językowy działa lokalnie w Ollamie. Internet jest potrzebny tylko w krokach 1–2. Potem całość działa bez sieci.

Komendy są w dwóch wariantach: **Linux/macOS** (bash/zsh) i **Windows** (PowerShell). Wszystkie uruchamiaj w katalogu repo.

Potrzebne: git, JetBrains Air, ok. 5 GB wolnego dysku (model ma 3,3 GB), co najmniej 8 GB RAM (model zajmuje ok. 3,9 GB).

## 1. Repo i Python (uv)

Linux/macOS:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone https://github.com/Absolute-Edge/bhl-absolute-edge.git
cd bhl-absolute-edge
uv sync
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
git clone https://github.com/Absolute-Edge/bhl-absolute-edge.git
cd bhl-absolute-edge
uv sync
```

Po instalacji uv otwórz nowy terminal, żeby `uv` był w PATH. `uv sync` sam pobierze Pythona 3.12, jeśli go nie ma, i utworzy `.venv` z komendą `golab`: `.venv/bin/golab` na Linux/macOS, `.venv\Scripts\golab.exe` na Windows.

Sprawdzenie (bez modelu, ok. 5 s): `uv run pytest -q`. Wszystkie testy mają przejść.

## 2. Ollama i model

- Linux: `curl -fsSL https://ollama.com/install.sh | sh` (instaluje też usługę, która startuje serwer).
- macOS i Windows: instalator z https://ollama.com/download. Aplikacja Ollama sama uruchamia serwer (ikona w pasku menu albo w zasobniku).

Potem, jeszcze z internetem:

```bash
ollama pull qwen3.5:4b
ollama list
```

`qwen3.5:4b` to domyślny model obu węzłów (pomiary w `docs/modele.md`). Inny model ustawiasz zmienną `GOLAB_MODEL`, a inny adres Ollamy zmienną `OLLAMA_HOST` (domyślnie `http://localhost:11434`). Air musi widzieć te zmienne, więc ustaw je w systemie przed startem Air:

- Linux/macOS: `export GOLAB_MODEL=qwen3:4b-instruct-2507` w `~/.bashrc` / `~/.zshrc`, potem uruchom Air z tego terminala albo wyloguj się i zaloguj.
- Windows: `setx GOLAB_MODEL qwen3:4b-instruct-2507`, potem zrestartuj Air.

Zmienne można też podać jednemu wpisowi w `~/.jetbrains/acp.json` (pole `"env"`, wzór w `config/acp.json`). Tak działa gmina z Bielikiem na laptopie B (#145):

| Zmienna | Co robi | Gmina z Bielikiem |
|---|---|---|
| `GOLAB_MODEL` | model z `ollama list` | `SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M` |
| `GOLAB_CHAT_TEMPLATE` | `chatml`: prompt składa kod zamiast szablonu modelu w Ollamie | `chatml` (bez tego Bielik nie wywołuje narzędzi) |
| `GOLAB_NUM_CTX` | długość kontekstu; domyślnie ustawienie Ollamy | `16384`. Bez tego niektóre instalacje Ollamy biorą 4096 i przycinają rozmowę (w logu „truncating input prompt”), a porady tracą trafność. Sprawdzisz w kolumnie CONTEXT w `ollama ps` |
| `GOLAB_V2_TOOLS` | `1` włącza narzędzia gminy v2 z #104: `situation_overview`, `impact_analysis`, `propose_operational_plan` | `1` (na Bieliku bez spadku trafności, 4B dostaje je tylko po zielonym benchu) |
| `GOLAB_LLM_TIMEOUT` | limit jednej odpowiedzi modelu w sekundach, domyślnie 300 | zostaw 300 (najdłuższa tura z poradami ok. 115 s) |
| `GOLAB_KEEP_ALIVE` | jak długo model zostaje w pamięci po pytaniu, domyślnie `30m` | domyślne |

```bash
ollama pull SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M   # 6,7 GB, w RAM ok. 13 GB
```

Szablon Bielika w Ollamie dokleja do każdej rozmowy angielski blok dostawcy (kim jest model, data z zegara), a jego wywołań narzędzi Ollama nie rozpoznaje. W trybie `chatml` prompt ma tylko narzędzia i nasze zasady, a wywołania czyta kod (`src/golab/llm/chatml.py`). Pomiar w `docs/modele.md`.

Jeśli serwer Ollamy nie działa (np. Linux bez usługi), uruchom go w osobnym terminalu: `ollama serve`.

## 3. Praca bez internetu

Z sieci korzystają tylko `uv sync` (pakiety i Python) i `ollama pull` (model). Zrób je wcześniej. Potem:

- Air uruchamia `.venv/.../golab` bezpośrednio, bez uv i bez sieci.
- Ollama słucha na `localhost`, a GołąbAI nie łączy się z niczym poza nią.
- Jeśli `uv run` bez sieci próbuje coś pobrać, dodaj `--offline`, np. `uv run --offline golab doctor`.

Test: wyłącz Wi-Fi i wykonaj kroki 4 i 7.

## 4. Sprawdzenie instalacji: `golab doctor`

```bash
uv run golab doctor
```

Sprawdza po kolei: wersję Pythona, zależności, zapis do `var/`, profile w `config/profiles/`, pliki danych demo, klucze w `var/keys/` (brak kluczy to ❌, bo od #78 węzeł bez kluczy odrzuca pakiety), czy Ollama odpowiada i czy jest pobrany model z `GOLAB_MODEL`. Każdy problem ma ❌ i linię `→` z poprawką. Kod wyjścia 0 oznacza, że wszystko jest gotowe. Bez Ollamy dostajesz ❌, bo agent w Air jej potrzebuje, ale plan B z kroku 8 działa i bez niej.

## 5. Dane demo i klucze

```bash
scripts/reset_demo.sh --keys
```

Skrypt czyści `var/`, generuje dane syntetyczne, tworzy puste bazy węzłów (`var/stacja-orlik.db`, `var/gmina.db`), skrzynki `var/outbox/` i `var/inbox/`, klucze obu węzłów i wzajemne zaufanie. Na Windowsie uruchom go w Git Bash (instaluje się z Gitem). Gdy `uv` nie jest w PATH Git Basha: `UV="python -m uv" scripts/reset_demo.sh --keys`.

To samo z kluczami ręcznie (każdy system):

```bash
uv run golab keys --node stacja-orlik
uv run golab keys --node gmina
uv run golab trust --node gmina --pub var/keys/gmina.pub
uv run golab trust --node stacja-orlik --pub var/keys/stacja-orlik.pub
```

`golab keys` zapisuje klucz tajny `var/keys/<węzeł>.key` i publiczny `var/keys/<węzeł>.pub`. `golab trust` dopisuje cudzy klucz publiczny do `var/keys/trusted.json`. W demo oba węzły są na jednym komputerze i dzielą `var/keys/`. W terenie każdy węzeł ma swój katalog, a plik `.pub` przenosi się na pendrivie. Węzeł z kluczami przyjmuje tylko podpisane pakiety. Węzeł bez kluczy odrzuca każdy pakiet: `golab export` i `golab import` (także w Air) kończą się błędem „pakiety bez podpisu są wyłączone” (#78). Tylko do testów i szybkiej próby można to wyłączyć: `export GOLAB_ALLOW_UNSIGNED=1` (PowerShell: `$env:GOLAB_ALLOW_UNSIGNED = "1"`) przed uruchomieniem Air i CLI; wtedy CLI pisze NIEPODPISANY. Plików `.key` nie wysyłaj nikomu (`var/` jest w `.gitignore`).

## 6. Konfiguracja Air (`acp.json`)

Air czyta agentów z pliku `acp.json` w katalogu `.jetbrains` w katalogu domowym. Wzór z dwoma agentami leży w `config/acp.json`. Komendy niżej podstawiają w nim ścieżkę do repo. Ścieżki muszą być bezwzględne, bo Air nie uruchamia agenta w katalogu repo.

Linux/macOS:

```bash
mkdir -p ~/.jetbrains var
sed "s#/PATH/TO/bhl-absolute-edge#$PWD#g" config/acp.json > ~/.jetbrains/acp.json
```

Windows (PowerShell): plik trafia do `%USERPROFILE%\.jetbrains\acp.json`. Zakładamy, że Air na Windows czyta ten sam plik co na Linuksie i macOS (`~` to `%USERPROFILE%`); nie sprawdziliśmy tego na Windowsie. Komenda zamienia `.venv/bin/golab` na `.venv\Scripts\golab.exe` i podwaja każdy `\`, bo w JSON-ie `\` trzeba zapisać jako `\\`:

```powershell
New-Item -ItemType Directory -Force "$HOME\.jetbrains", var | Out-Null
$repo = (Get-Location).Path.Replace('\', '\\')
$json = (Get-Content config\acp.json -Raw -Encoding UTF8).Replace('/.venv/bin/golab', '\\.venv\\Scripts\\golab.exe').Replace('/var/', '\\var\\').Replace('/PATH/TO/bhl-absolute-edge', $repo)
[IO.File]::WriteAllText("$HOME\.jetbrains\acp.json", $json)
```

Wynik powinien wyglądać tak: `"command": "C:\\Users\\ty\\bhl-absolute-edge\\.venv\\Scripts\\golab.exe"`. `WriteAllText` zapisuje UTF-8 bez BOM. Nie zapisuj pliku przez `Set-Content` ani `Out-File` w Windows PowerShell 5.1, bo dodają BOM albo psują polskie znaki w nazwach agentów.

Jeśli masz już `acp.json` z innymi agentami, nie nadpisuj go. Dopisz oba wpisy z wygenerowanego pliku do istniejącego obiektu `agent_servers`.

Po każdym `git pull`, który zmienia `config/acp.json`, wygeneruj plik ponownie i zrestartuj Air.

## 7. Start i pierwsza odpowiedź

1. Otwórz w Air **katalog repo** jako projekt. Agent czyta `data/`, `config/` i `var/` względem katalogu sesji.
2. Zrestartuj Air (wczytuje `acp.json` przy starcie).
3. W czacie wybierz agenta „GołąbAI – Gmina”.
4. Zapytaj: `Które agregaty skończą się najszybciej?`. Odpowiedź ma liczby ze źródłami `[ev:xxxxxxxx]`. Pierwsze pytanie trwa dłużej, bo Ollama ładuje model do RAM.
5. Agent „GołąbAI – Stacja Orlik”: `Co dokładnie wyślemy do gminy w pakiecie?`.

Cały scenariusz demo krok po kroku: `docs/demo.md`.

## 8. Plan B bez LLM

Gdy Ollama albo Air nie działają, przepływ danych pokazujesz w terminalu (na Windowsie `reset_demo.sh` w Git Bash, a `mv` zastąp przeniesieniem pliku w eksploratorze):

```bash
scripts/reset_demo.sh --preload --keys
uv run golab export --db var/stacja-orlik.db --profile config/profiles/stacja_paliw.yaml --to gmina
mv var/outbox/*.golab var/inbox/
uv run golab import --db var/gmina.db --node gmina var/inbox/*.golab
uv run golab blocked  --db var/gmina.db --node gmina
uv run golab forecast --db var/gmina.db --node gmina
uv run golab plan     --db var/gmina.db --node gmina
uv run golab approve  --db var/gmina.db --node gmina --operator wójt
uv run golab deliver  --db var/gmina.db --node gmina --generator AGR-P3 --liters 90 --operator wójt --kierowca Kowalski
uv run golab ledger   --db var/gmina.db --node gmina
```

`export` pokazuje pola z białej listy i pyta „Wysłać? [t/N]”, a `approve` pokazuje plan i pyta „Zatwierdzić? [t/N]”. Każda liczba ma cytat `[ev:…]`, tak jak w Air. Te same rachunki sprawdza też `uv run pytest tests/scenarios -v`.

## 9. Gdy coś nie działa

Zacznij od `uv run golab doctor`.

| Objaw | Przyczyna | Co zrobić |
|---|---|---|
| Agent odpowiada „Ollama nie odpowiada pod http://localhost:11434” | serwer Ollamy nie działa | Uruchom aplikację Ollama albo `ollama serve`. Sprawdź `OLLAMA_HOST`. |
| „Brak modelu qwen3.5:4b w Ollamie” | model niepobrany albo inna nazwa w `GOLAB_MODEL` | `ollama pull qwen3.5:4b` (z internetem) albo ustaw `GOLAB_MODEL` na model z `ollama list`. |
| Air nie pokazuje agentów GołąbAI | `acp.json` w złym miejscu, błędny JSON albo Air nie był restartowany | Sprawdź plik: `uv run python -m json.tool ~/.jetbrains/acp.json` (Windows: `uv run python -m json.tool $HOME\.jetbrains\acp.json`). Zrestartuj Air. |
| Agent jest na liście, ale nie startuje | zła ścieżka do `golab` w `acp.json` | Uruchom komendę z `acp.json` w terminalu: `.venv/bin/golab acp --node gmina --db var/gmina.db` (Windows: `.venv\Scripts\golab.exe acp --node gmina --db var\gmina.db`). Agent ma czekać na wejście i wypisać na stderr linię z węzłem i bazą. Logi Air: menu „more” w czacie, „Get ACP Logs”. |
| Windows: Air zgłasza błąd JSON (np. „invalid escape”) | pojedyncze `\` w ścieżkach | Wygeneruj plik komendą PowerShell z kroku 6. Każdy `\` w `acp.json` musi być zapisany jako `\\`. |
| Windows: nie ma `golab.exe` | `uv sync` nie przeszedł albo ścieżka wskazuje `.venv/bin/golab` | `uv sync` w katalogu repo. W `acp.json` ma być `.venv\\Scripts\\golab.exe`. |
| „Nie ma pliku data/…” albo „Brak pakietów dla węzła gmina w var/inbox ani var/outbox” | projekt w Air otwarty w innym katalogu niż repo albo pakiet nie trafił do `var/inbox/` | Otwórz w Air katalog repo. Przenieś plik `.golab` z `var/outbox/` do `var/inbox/`. |
| „Węzeł … nie ma kluczy w var/keys/, a pakiety bez podpisu są wyłączone” | brak kluczy węzła (od #78 to błąd, nie tryb bez podpisu) | `scripts/reset_demo.sh --keys` albo `golab keys` i `golab trust` z kroku 5. Tylko na próbę: `GOLAB_ALLOW_UNSIGNED=1`. |
| „Brak klucza węzła gmina w var/keys/trusted.json” albo import odrzuca podpis | klucze ma tylko jeden węzeł albo brak wzajemnego zaufania | `scripts/reset_demo.sh --keys` albo `golab trust` z kroku 5. Oba węzły muszą mieć klucze i ufać sobie nawzajem. |
| Odpowiedź trwa ponad minutę | model liczy na CPU | Zamknij inne programy. Pierwsze pytanie ładuje model. Czasy na CPU: `docs/modele.md`, „Pomiar na CPU”. |
| `uv` albo `ollama` nieznane po instalacji | stary PATH w terminalu | Otwórz nowy terminal. |
| `scripts/reset_demo.sh` nie działa na Windowsie | PowerShell nie uruchamia skryptów bash | Uruchom go w Git Bash. |
