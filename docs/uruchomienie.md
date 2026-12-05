# Uruchomienie GołąbAI w JetBrains Air (ACP)

GołąbAI działa jako agent ACP: Air uruchamia `golab acp` jako podproces i rozmawia z nim przez stdin/stdout. Całość działa lokalnie, bez internetu.

## 1. Instalacja

```bash
cd bhl-absolute-edge
uv sync
```

Sprawdzenie, czy agent odpowiada (test uruchamia go po stdio, tak jak Air):

```bash
uv run pytest tests/acp
```

## 2. Konfiguracja Air

Air czyta agentów z `~/.jetbrains/acp.json`. Wzór z dwoma agentami leży w `config/acp.json`. Zamień w nim `/PATH/TO/bhl-absolute-edge` na ścieżkę do repo:

```bash
mkdir -p ~/.jetbrains var
sed "s#/PATH/TO/bhl-absolute-edge#$PWD#g" config/acp.json > ~/.jetbrains/acp.json
```

Jeśli masz już `~/.jetbrains/acp.json` z innymi agentami, nie nadpisuj go. Dopisz oba wpisy z `config/acp.json` do istniejącego obiektu `agent_servers`.

Ścieżki muszą być bezwzględne, bo Air nie uruchamia agenta w katalogu repo.

## 3. Start

1. Zrestartuj IDE (Air wczytuje `acp.json` przy starcie).
2. W czacie wybierz agenta „GołąbAI – Gmina” albo „GołąbAI – Stacja Orlik”.
3. Zadaj pytanie, np. gminie: `Które agregaty skończą się najszybciej?`. Agent sam wczytuje Excel swojego węzła, woła narzędzia i odpowiada z cytatami `[ev:…]`. Wymaga działającej Ollamy z modelem `qwen3.5:4b` (`GOLAB_MODEL`). Pełny scenariusz: `docs/demo.md`.

Test offline: wyłącz Wi-Fi i powtórz krok 3.

## 4. Gdy coś nie działa

- Uruchom komendę z `acp.json` w terminalu, np. `.venv/bin/golab acp --node gmina --db var/gmina.db`. Agent powinien czekać na wejście, a na stderr wypisać linię z węzłem i bazą.
- Logi agenta idą wyłącznie na stderr, bo stdout należy do protokołu. Logi po stronie IDE: menu „more” w czacie, akcja „Get ACP Logs”.
- Po każdej zmianie `acp.json` zrestartuj IDE.
