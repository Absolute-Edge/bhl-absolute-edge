#!/usr/bin/env bash
# Czysty start demo „paliwo jest, prądu nie ma” (#16).
#
#   scripts/reset_demo.sh            # czyści var/, generuje dane, tworzy puste węzły i skrzynki
#   scripts/reset_demo.sh --preload  # plan B: dodatkowo wczytuje Excele do obu węzłów bez LLM
#   scripts/reset_demo.sh --keys     # klucze obu węzłów w var/keys/ i wzajemne zaufanie (podpis + szyfrowanie)
#
# Uwaga do --keys: węzeł z kluczami odrzuca niepodpisane pakiety. Dopóki export/import w agencie ACP
# nie używa kluczy (#41), --keys jest tylko do planu B z komendami golab export/import.
#
# Bazy węzłów są te same co w config/acp.json (#5): var/stacja-orlik.db i var/gmina.db.
# Pakiety: stacja zapisuje do var/outbox/, „patrol” przenosi plik do var/inbox/.
# Bez sieci. Na Windowsie uruchamiaj w Git Bash; gdy uv nie jest w PATH: UV="python -m uv" scripts/reset_demo.sh
set -euo pipefail

cd "$(dirname "$0")/.."
UV="${UV:-uv}"
PRELOAD=0
KEYS=0
for arg in "$@"; do
  case "$arg" in
    --preload) PRELOAD=1 ;;
    --keys) KEYS=1 ;;
    -h|--help) sed -n '2,/^set /{/^#/p}' "$0"; exit 0 ;;
    *) echo "reset_demo: nieznana opcja $arg" >&2; exit 2 ;;
  esac
done

echo "1/4 Czyszczę var/"
rm -rf var
mkdir -p var/outbox var/inbox

echo "2/4 Generuję dane syntetyczne"
$UV run python scripts/gen_scenario.py >/dev/null

echo "3/4 Tworzę puste węzły"
$UV run python - <<'EOF'
from golab.events.store import EventStore
for node in ("stacja-orlik", "gmina"):
    EventStore(f"var/{node}.db", node).close()
EOF

if [ "$PRELOAD" -eq 1 ]; then
  echo "4/4 Plan B: wczytuję Excele do węzłów (bez LLM)"
  $UV run python - <<'EOF'
from golab.events.store import EventStore
try:
    from golab.ingest.excel import ingest_source
except ImportError:
    raise SystemExit("reset_demo: brak golab.ingest.excel (#10) na tym branchu, --preload niedostępny")
for node, path in (("stacja-orlik", "data/stacja_orlik/stany.xlsx"), ("gmina", "data/gmina/agregaty.xlsx")):
    store = EventStore(f"var/{node}.db", node)
    print(f"   {node}: {ingest_source(store, path).summary}")
    store.close()
EOF
else
  echo "4/4 Węzły puste: Excele wczytuje agent na scenie"
fi

if [ "$KEYS" -eq 1 ]; then
  echo "+   Klucze węzłów i wzajemne zaufanie (var/keys/)"
  for node in stacja-orlik gmina; do
    $UV run golab keys --node "$node" >/dev/null
  done
  $UV run golab trust --node gmina --pub var/keys/gmina.pub >/dev/null
  $UV run golab trust --node stacja-orlik --pub var/keys/stacja-orlik.pub >/dev/null
fi

echo
echo "Gotowe. Węzły: var/stacja-orlik.db, var/gmina.db · pakiety: var/outbox/ → var/inbox/"
echo "Sprawdź przed wejściem: ollama list (qwen3.5:4b), Wi-Fi wyłączone, Air z dwoma agentami GołąbAI."
