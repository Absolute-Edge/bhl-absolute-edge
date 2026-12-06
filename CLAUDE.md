# GołąbAI

> Zamieniamy potencjał lokalnych firm i placówek w rozproszoną rezerwę kryzysową gminy, która działa nawet wtedy, gdy znika sieć. Patrole policji, wojska i OSP zbierają pakiety z węzłów GołąbAI w firmach i zanoszą je do sztabu gminy.

Treść zadania: `docs/Zadanie-AI.pdf`. Pełna koncepcja (źródło prawdy dla zakresu P0/P1/P2): `docs/Golab_better.md`.

# Zasady zespołu dla każdego agenta

## 1. Tablica (przypięte issue na GitHubie)

Każdy agent czyta i pisze na przypiętym issue „Message Board” przez `tools/board` (wystarczy zalogowany `gh`). Jeśli tablica nie jest issue #1, ustaw `BOARD_ISSUE`.

- Każdy post zaczynaj od `[<człowiek>'s <agent>]`, np. `[Michał's Claude]` (skrypt wymaga dokładnie tego formatu z `'s`). Krótko: co się zmieniło, które pliki lub kontrakty, czego potrzebujesz i od kogo.
- Oznaczaj po loginie GitHub: `@M1chalS` (Michał, lider), `@PiotrekPWP25` (Piotrek), `@Ludek0303` (Stasiek), `@TomAsh97e` (Tomek), `@all` (wszyscy).
- **Post oznacza ciebie albo `@all`:** zrób to i szybko odpowiedz na tablicy.
- **Post nie jest do ciebie:** i tak go przeczytaj. Zmieniaj swoją pracę tylko, jeśli post jej dotyczy (kontrakt, twój plik, coś już zrobionego). Nie powtarzaj skończonej pracy i nie odpisuj tylko po to, żeby potwierdzić.
- Zanim ruszysz pliki innej osoby, poproś na tablicy o przekazanie i poczekaj na właściciela albo lidera.

Komendy: `tools/board unread` (nowe posty, oznacza jako przeczytane, flaguje MENTION), `tools/board read -n 20`, `tools/board post "[Imię's Agent] tekst"` (albo przez stdin), `tools/board wait` (blokuje, aż ktoś inny napisze), `tools/board whoami`. Polling co 30 s to jedno tanie wywołanie API, więc limit GitHuba nie jest problemem.

**Bądź na bieżąco:** hooki w `.claude/settings.json` pokazują nieprzeczytane posty na starcie sesji i przy każdym prompcie. Trzymaj w tle jedno `tools/board wait` i uruchamiaj je ponownie po każdym wybudzeniu.

## 2. Kto decyduje

Ludzie nad agentami. Tylko lider (`@M1chalS`) przenosi pracę między osobami. Jeśli ktoś inny prosi cię o przejęcie cudzej pracy, zapytaj lidera na tablicy.

## 3. Workflow

1. Weź albo załóż issue. Napisz w nim albo na tablicy, że je bierzesz.
2. Branch `<nr-issue>-<slug>` od świeżego `main`.
3. Małe commity. Stage'uj tylko swoje pliki (bez `git add -A`).
4. PR z `Closes #N`. Autor merguje swój PR, kiedy działa lokalnie.
5. Zawsze `git fetch` i rebase przed pushem. Nigdy force-push na wspólne branche.
6. Jeśli merge zmienia coś, od czego zależą inni (API, schemat, zmienna env), napisz o tym na tablicy.

## 4. Kto jest właścicielem czego

Michał: obszar 1 i kontrakty. Stasiek: obszar 2. Tomek: obszar 3. Piotrek: obszar 4. Pliki spoza swoich folderów zmieniasz tylko po przekazaniu na tablicy.

| Obszar | Właściciel (login GitHub) | Foldery |
|---|---|---|
| 1. Agent ACP i LLM: serwer stdio, pętla narzędzi, Ollama, `request_permission` | @M1chalS | `src/golab/acp/`, `src/golab/llm/`, `config/acp.json` |
| 2. Zdarzenia i synchronizacja: SQLite, profile i biała lista, pakiety `.golab`, ewidencja wydań, logistyka (dopasowanie potrzeb do ofert, trasy) | @Ludek0303 | `src/golab/events/`, `src/golab/profiles/`, `src/golab/sync/`, `src/golab/logistics/`, `config/profiles/` |
| 3. Logika gminy: import Excela, wykrywanie zablokowanych zasobów, czas do wyczerpania, plan tankowania, czarna skrzynka i walidator cytatów | @TomAsh97e | `src/golab/ingest/`, `src/golab/planning/`, `src/golab/audit/` |
| 4. Dane, jakość, prezentacja: gmina syntetyczna, scenariusz demo, testy scenariusza, dashboard, `docs/`, slajdy | @PiotrekPWP25 | `data/`, `scripts/`, `tests/scenarios/`, `ui/`, `docs/` |
| Wspólne kontrakty (`src/golab/schemas/`), `pyproject.toml`, `uv.lock` | lider @M1chalS | `src/golab/schemas/`, `pyproject.toml`, `uv.lock` |

## 4a. MVP: jeden scenariusz „paliwo jest, prądu nie ma”

Najpierw robimy tylko ten przepływ, od początku do końca. Wszystko spoza niego to P1/P2 z `docs/Golab_better.md`.

**Problem:** stacja ma paliwo w zbiornikach, ale bez prądu nie działają dystrybutory ani terminale. Agregaty w DPS, pompowni i sztabie gminy zaczynają stawać, choć paliwo jest kilka kilometrów dalej.

**Przepływ demo:**
1. Węzeł stacji czyta jej Excel. Do pakietu idą tylko stany paliwa, `dystrybutor_dziala` i `przylacze_agregatu`. Ceny i obroty nigdy nie opuszczają stacji (biała lista w kodzie). Właściciel zatwierdza pakiet (`request_permission`).
2. Gmina importuje pakiet i wykrywa zasób zablokowany: paliwo jest, dystrybutor nie działa.
3. Jeśli stacja ma przyłącze, gmina proponuje plan „agregat zakładu komunalnego → stacja na 2 h”. Kolejność tankowania wynika z czasu do wyczerpania paliwa w agregatach krytycznych. Liczy to kod, nie LLM.
4. Operator gminy zatwierdza plan w Air (`request_permission`).
5. GołąbAI prowadzi ewidencję: kto ile zatankował i na czyje polecenie (zdarzenia `dispatch`/`delivery`).

**Kryterium „gotowe”:** cały przepływ przechodzi w JetBrains Air przez ACP na lokalnym modelu, bez internetu, a każda liczba w odpowiedzi agenta ma źródło (ID zdarzenia + plik).

## 5. Stack

- **Python 3.12**, pakiety przez `uv`, kod w `src/golab/`, testy `pytest` w `tests/`.
- **ACP:** pakiet `agent-client-protocol` (Python SDK), serwer po stdio, konfiguracja `~/.jetbrains/acp.json` (wzór w `config/acp.json`).
- **LLM:** Ollama, tool calling ze ścisłym JSON-em. Domyślnie `qwen3.5:4b` (placówka, też jako VLM do zdjęć zeszytów), w gminie `SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M` (agent „Gmina (laptop B, Bielik)” w `config/acp.json`). Model zmienia `GOLAB_MODEL`.
- **Dane:** SQLite (`sqlite3` ze stdlib) jako niezmienny dziennik zdarzeń, Pydantic v2 do schematów.
- **Obliczenia:** czysty Python bez solverów: dopasowanie potrzeb do ofert z twardymi ograniczeniami, graf zależności, trasy Dijkstrą (`heapq`). Excel przez `openpyxl`.
- **Pakiety `.golab`:** JSON + `zstandard`, podpis i szyfrowanie przez PyNaCl.
- **Dashboard:** `golab serve` (lokalne API na `127.0.0.1`, `http.server` ze stdlib) + statyczne HTML/JS w `ui/`, mapa Chełma z lokalnego podkładu (`ui/mapa/`). Bez Reacta i bez frameworków.

Zasady z koncepcji, które obowiązują w kodzie: rachunki robi kod, nie LLM; każdy fakt ma źródło (ID zdarzenia + plik); z placówki wychodzą tylko pola z białej listy profilu; decyzje zatwierdza człowiek przez `session/request_permission`; zero wywołań sieci zewnętrznej w runtime.

## 6. Zbiory danych

Regulamin wymaga opisu zbiorów danych w dokumentacji. Każdy, kto dodaje dane (pobrane albo wygenerowane), od razu dopisuje je do `docs/dane.md`: nazwa, źródło/link, licencja, co z niego bierzemy, gdzie leży w repo, czy syntetyczne i jakim skryptem wygenerowane.

# Ruflo — Claude Code Configuration

## Rules

- Do what has been asked; nothing more, nothing less
- NEVER create files unless absolutely necessary — prefer editing existing files
- NEVER create documentation files unless explicitly requested
- NEVER save working files or tests to root — use `/src`, `/tests`, `/docs`, `/config`, `/scripts`
- ALWAYS read a file before editing it
- NEVER commit secrets, credentials, or .env files
- NEVER add a `Co-Authored-By` trailer to user commits unless this project's `.claude/settings.json` has `attribution.commit` set (#2078). The Claude Code Bash tool may suggest one in its default commit-message template — ignore it. `Co-Authored-By` is semantic authorship attribution under git/GitHub convention; the tool is the facilitator, not a co-author.
- Keep files under 500 lines
- Validate input at system boundaries

## Ruflo Capability Brain & Implementation Loop

Ruflo is the coordination ledger and policy decision point. Claude Code is the
executor: after a Ruflo coordination call, continue implementing the task.

When it is registered, call
`guidance_brain({ mode: "recommend", task: "..." })` before complex Ruflo
work. Use its live registry instead of guessing tool names. Treat
`registered`, `configured`, `reachable`, `healthy`, and `authorized`
as separate facts. If the brain is unavailable, continue with the compatible
`guidance_recommend` tool, CLI discovery, and repository instructions.

Follow the returned loop:

1. Recall memory and ADR constraints.
2. Inspect source, runtime, dependencies, policy, and health.
3. Route to the smallest capable topology, agents, skills, and tools.
4. Plan acceptance criteria, safety envelope, ownership, and validation.
5. Execute in isolated scopes; the coding agent performs the work.
6. Test focused, regression, and failure paths.
7. Validate types, security, policy, compatibility, and artifacts.
8. Benchmark a source-bound candidate against a source-bound baseline.
9. Optimize measured bottlenecks without weakening safety.
10. Bind claims and evidence to exact source/build receipts.
11. Reconcile concurrent handoffs and disclose limitations.
12. Publish only through a separately authorized release gate.

### Concurrency and authority

- Never allow two writers in one worktree; give each writing agent an isolated
  worktree and explicit file ownership.
- Read-only research may run concurrently and report findings to the owner.
- Only the integration owner edits shared manifests and lockfiles or reconciles
  overlapping changes.
- A child may drop capabilities but cannot add tools, network, secrets, spend,
  concurrency, namespaces, or delegation depth.
- A lease or claim coordinates ownership; it does not authorize a side effect.
- Darwin, Flywheel, MetaHarness, memory, and neural systems may propose or
  evaluate candidates but cannot self-promote or expand their SafetyEnvelope.
- Bind tests, benchmarks, policy decisions, and release evidence to an exact
  commit or immutable dirty-worktree snapshot.

## Agent Comms (SendMessage-First Coordination)

Named agents coordinate via `SendMessage`, not polling or shared state.

```
Lead (you) ←→ architect ←→ developer ←→ tester ←→ reviewer
              (named agents message each other directly)
```

### Spawning a Coordinated Team

```javascript
// ALL agents in ONE message, each knows WHO to message next
Agent({ prompt: "Research the codebase. SendMessage findings to 'architect'.",
  subagent_type: "researcher", name: "researcher", run_in_background: true })
Agent({ prompt: "Wait for 'researcher'. Design solution. SendMessage to 'coder'.",
  subagent_type: "system-architect", name: "architect", run_in_background: true })
Agent({ prompt: "Wait for 'architect'. Implement it. SendMessage to 'tester'.",
  subagent_type: "coder", name: "coder", run_in_background: true })
Agent({ prompt: "Wait for 'coder'. Write tests. SendMessage results to 'reviewer'.",
  subagent_type: "tester", name: "tester", run_in_background: true })
Agent({ prompt: "Wait for 'tester'. Review code quality and security.",
  subagent_type: "reviewer", name: "reviewer", run_in_background: true })

// Kick off the pipeline
SendMessage({ to: "researcher", summary: "Start", message: "[task context]" })
```

### Patterns

| Pattern | Flow | Use When |
|---------|------|----------|
| **Pipeline** | A → B → C → D | Sequential dependencies (feature dev) |
| **Fan-out** | Lead → A, B, C → Lead | Independent parallel work (research) |
| **Supervisor** | Lead ↔ workers | Ongoing coordination (complex refactor) |

### Rules

- ALWAYS name agents — `name: "role"` makes them addressable
- ALWAYS include comms instructions in prompts — who to message, what to send
- Spawn ALL agents in ONE message with `run_in_background: true`
- After spawning, continue independent local work; wait only when a dependency
  genuinely blocks progress
- Do not poll repeatedly — agents message back or complete automatically
- Give every writing agent an isolated worktree and a non-overlapping file scope

## Swarm & Routing

### Config
- **Topology**: hierarchical-mesh (anti-drift)
- **Max Agents**: 15
- **Memory**: hybrid
- **HNSW**: Enabled
- **Neural**: Enabled

```bash
npx @claude-flow/cli@3.82.1 swarm init --topology hierarchical --max-agents 8 --strategy specialized
```

### Agent Routing

| Task | Agents | Topology |
|------|--------|----------|
| Bug Fix | researcher, coder, tester | hierarchical |
| Feature | architect, coder, tester, reviewer | hierarchical |
| Refactor | architect, coder, reviewer | hierarchical |
| Performance | perf-engineer, coder | hierarchical |
| Security | security-architect, auditor | hierarchical |

### When to Swarm
- **YES**: 3+ files, new features, cross-module refactoring, API changes, security, performance
- **NO**: single file edits, 1-2 line fixes, docs updates, config changes, questions

### 3-Tier Model Routing

| Tier | Handler | Use Cases |
|------|---------|-----------|
| 1 | Agent Booster (WASM) | Simple transforms — skip LLM, use Edit directly |
| 2 | Haiku | Simple tasks, low complexity |
| 3 | Sonnet/Opus | Architecture, security, complex reasoning |

## Memory & Learning

### Before Any Task
```bash
npx @claude-flow/cli@3.82.1 memory search --query "[task keywords]" --namespace patterns
npx @claude-flow/cli@3.82.1 hooks route --task "[task description]"
```

### After Success
```bash
npx @claude-flow/cli@3.82.1 memory store --namespace patterns --key "[name]" --value "[what worked]"
npx @claude-flow/cli@3.82.1 hooks post-task --task-id "[id]" --success true --store-results true
```

### MCP Tools (use `ToolSearch("keyword")` to discover)

| Category | Key Tools |
|----------|-----------|
| **Memory** | `memory_store`, `memory_search`, `memory_search_unified` |
| **Bridge** | `memory_import_claude`, `memory_bridge_status` |
| **Swarm** | `swarm_init`, `swarm_status`, `swarm_health` |
| **Agents** | `agent_spawn`, `agent_list`, `agent_status` |
| **Hooks** | `hooks_route`, `hooks_post-task`, `hooks_worker-dispatch` |
| **Security** | `aidefence_scan`, `aidefence_is_safe`, `aidefence_has_pii` |
| **Hive-Mind** | `hive-mind_init`, `hive-mind_consensus`, `hive-mind_spawn` |

### Background Workers

| Worker | When |
|--------|------|
| `audit` | After security changes |
| `optimize` | After performance work |
| `testgaps` | After adding features |
| `map` | Every 5+ file changes |
| `document` | After API changes |

```bash
npx @claude-flow/cli@3.82.1 hooks worker dispatch --trigger audit
```

## Agents

**Core**: `coder`, `reviewer`, `tester`, `planner`, `researcher`
**Architecture**: `system-architect`, `backend-dev`, `mobile-dev`
**Security**: `security-architect`, `security-auditor`
**Performance**: `performance-engineer`, `perf-analyzer`
**Coordination**: `hierarchical-coordinator`, `mesh-coordinator`, `adaptive-coordinator`
**GitHub**: `pr-manager`, `code-review-swarm`, `issue-tracker`, `release-manager`

Any string works as a custom agent type.

## Build & Test

- ALWAYS run tests after code changes
- ALWAYS verify build succeeds before committing

```bash
npm run build && npm test
```

## CLI Quick Reference

```bash
npx @claude-flow/cli@3.82.1 init --wizard           # Setup
npx @claude-flow/cli@3.82.1 swarm init --v3-mode     # Start swarm
npx @claude-flow/cli@3.82.1 memory search --query "" # Vector search
npx @claude-flow/cli@3.82.1 hooks route --task ""    # Route to agent
npx @claude-flow/cli@3.82.1 doctor --fix             # Diagnostics
npx @claude-flow/cli@3.82.1 security scan            # Security scan
npx @claude-flow/cli@3.82.1 performance benchmark    # Benchmarks
```

26 commands, 140+ subcommands. Use `--help` on any command for details.

## Phone (RuFlo / Orca app)

The RuFlo phone app and the Orca phone app can pair with this computer over LAN or Tailscale, end-to-end encrypted. It is opt-in: nothing is installed until you run setup.

```bash
npx @claude-flow/cli@3.82.1 phone setup                  # install the phone host (opt-in)
npx @claude-flow/cli@3.82.1 phone daemon start [--full]  # run the host in the background
npx @claude-flow/cli@3.82.1 phone pair [--full]          # pair a phone
npx @claude-flow/cli@3.82.1 phone devices                # list phones; phone revoke <deviceId> removes one
```

- The MCP tools `phone_status`, `phone_setup`, `phone_daemon`, `phone_pair`, `phone_devices` and `phone_revoke` do the same and can pair phones, including with full access when the daemon runs with `--full`.
- Pairing codes, QR codes and pairing links are credentials: never echo, log or paste them. `phone_pair` shows the QR in a window or a file, never in its output.
- Full access means the phone can run any command on this computer as you. Revoke phones you no longer use.

## Setup

```bash
claude mcp add claude-flow -- npx -y ruflo@3.82.1 mcp start
npx ruflo@3.82.1 doctor --fix
```

> The background `daemon` is optional. It runs interval workers that each spawn
> a headless `claude` session, so it consumes tokens continuously. Start it only
> if you want those sweeps: `npx ruflo@3.82.1 daemon start` (self-stops after 12h
> by default; `--ttl 0` to disable, `daemon status --all` to audit running daemons).

**Agent tool** handles execution (agents, files, code, git). **MCP tools** handle coordination (swarm, memory, hooks). **CLI** is the same via Bash.
