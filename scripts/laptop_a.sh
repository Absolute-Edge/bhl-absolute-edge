#!/usr/bin/env bash
# Laptop A (apteka-lipowa): tworzy klucze, wymienia klucze przez pendrive i eksportuje pakiet dla gminy.
# Użycie: scripts/laptop_a.sh <katalog_pendrive> [--yes]
# Kolejność: B (klucz gminy na pendrive), A (eksport), B (import). Opis: docs/test_2_laptopy.md
set -euo pipefail

if [[ $# -lt 1 || ! -d "$1" ]]; then
  echo "Użycie: scripts/laptop_a.sh <katalog_pendrive> [--yes]" >&2
  exit 2
fi
YES=0
if [[ $# -ge 2 ]]; then
  if [[ $# -gt 2 || "$2" != "--yes" ]]; then
    echo "Użycie: scripts/laptop_a.sh <katalog_pendrive> [--yes]" >&2
    exit 2
  fi
  YES=1
fi

PEN="$(cd "$1" && pwd)"
cd "$(dirname "$0")/.."

NODE=apteka-lipowa
BASE=var/laptop_a
KEYS=$BASE/keys
DB=$BASE/golab.db
mkdir -p "$BASE"

# golab keys kończy się błędem, gdy klucz już istnieje, więc wołamy tylko przy braku
if [[ ! -f "$KEYS/$NODE.key" ]]; then
  uv run golab keys --node "$NODE" --keys-dir "$KEYS"
fi
cp "$KEYS/$NODE.pub" "$PEN/"

if [[ ! -f "$PEN/gmina.pub" ]]; then
  echo "Na pendrivie nie ma gmina.pub. Zanieś pendrive na laptop B, uruchom scripts/laptop_b.sh i wróć tutaj."
  exit 0
fi
uv run golab trust --node gmina --pub "$PEN/gmina.pub" --keys-dir "$KEYS"

# Dane z godzinami od teraz: pliki z repo mają czas dnia demo, więc w inny dzień byłyby „nieaktualne” albo „z przyszłości”.
uv run python scripts/gen_gmina_v2.py --teraz --tylko "$NODE" --out "$BASE/karta"
uv run golab ingest --db "$DB" --node "$NODE" "$BASE/karta/$NODE.xlsx"

EXPORT_ARGS=(export --db "$DB" --profile config/profiles/apteka.yaml --to gmina --out "$PEN" --keys-dir "$KEYS")
if [[ $YES -eq 1 ]]; then
  EXPORT_ARGS+=(--yes)
fi
uv run golab "${EXPORT_ARGS[@]}"

echo "Gotowe: zanieś pendrive na laptop B i uruchom scripts/laptop_b.sh <pendrive>."
