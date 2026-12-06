#!/usr/bin/env bash
# Laptop B (gmina): tworzy klucze, ufa aptece, importuje rejestr gminy (tylko w pierwszym przebiegu) i pakiety z pendrive'a, pokazuje status.
# Użycie: scripts/laptop_b.sh <katalog_pendrive>
# Kolejność: B (klucz gminy na pendrive), A (eksport), B (import). Opis: docs/test_2_laptopy.md
set -euo pipefail

if [[ $# -lt 1 || ! -d "$1" ]]; then
  echo "Użycie: scripts/laptop_b.sh <katalog_pendrive>" >&2
  exit 2
fi

PEN="$(cd "$1" && pwd)"
cd "$(dirname "$0")/.."

NODE=gmina
BASE=var/laptop_b
KEYS=$BASE/keys
DB=$BASE/golab.db
PORT=8765
mkdir -p "$BASE"

# golab keys kończy się błędem, gdy klucz już istnieje, więc wołamy tylko przy braku
if [[ ! -f "$KEYS/$NODE.key" ]]; then
  uv run golab keys --node "$NODE" --keys-dir "$KEYS"
fi
cp "$KEYS/$NODE.pub" "$PEN/"

# Rejestr gminy wczytujemy raz: --teraz daje nowe godziny, więc ponowne wczytanie dopisałoby te same rejestry jako nowe zdarzenia (#226).
# Kod 0: rejestr jest, 3: brak rejestru. Każdy inny kod (np. uszkodzona baza) przerywa, żeby nie zdublować rejestru.
REJESTR=3
if [[ -f "$DB" ]]; then
  set +e
  uv run python -c "import sys; from golab.events.store import EventStore; sys.exit(0 if EventStore(sys.argv[1], 'gmina').all(subject='placowka_rejestr') else 3)" "$DB"
  REJESTR=$?
  set -e
fi
case $REJESTR in
  0)
    echo "Rejestr gminy jest już w $DB: pomijam generowanie i wczytanie, tylko trust i import pakietów."
    ;;
  3)
    echo "Pierwszy przebieg: generuję rejestr gminy i wczytuję go do $DB."
    # Dane z godzinami od teraz: pliki z repo mają czas dnia demo, więc w inny dzień byłyby „nieaktualne” albo „z przyszłości”.
    uv run python scripts/gen_gmina_v2.py --teraz --tylko gmina --out "$BASE/gmina"
    for PLIK in placowki agregaty zaleznosci drogi meldunki sluzby; do
      uv run golab ingest --db "$DB" --node "$NODE" "$BASE/gmina/$PLIK.xlsx"
    done
    ;;
  *)
    echo "Nie udało się sprawdzić bazy $DB (kod $REJESTR). Przerywam, żeby nie zdublować rejestru gminy." >&2
    exit 1
    ;;
esac

if [[ -f "$PEN/apteka-lipowa.pub" ]]; then
  uv run golab trust --node apteka-lipowa --pub "$PEN/apteka-lipowa.pub" --keys-dir "$KEYS"
else
  echo "Na pendrivie nie ma apteka-lipowa.pub: najpierw uruchom scripts/laptop_a.sh na laptopie A."
fi

shopt -s nullglob
PAKIETY=("$PEN"/*__gmina__*.golab)
shopt -u nullglob
if (( ${#PAKIETY[@]} > 0 )); then
  if ! uv run golab import --db "$DB" --node "$NODE" --keys-dir "$KEYS" "${PAKIETY[@]}"; then
    echo "Część pakietów odrzucono, patrz komunikaty wyżej." >&2
  fi
else
  echo "Na pendrivie nie ma pakietów dla gminy (*__gmina__*.golab)."
fi

uv run golab status --db "$DB" --node "$NODE"

echo "Dashboard: uv run golab serve --db $DB --node $NODE --port $PORT --keys-dir $KEYS, potem API: http://127.0.0.1:$PORT/api/snapshot (dashboard czyta to API)"
echo "Pytania do AI wymagają modelu (Ollama) – patrz docs/test_2_laptopy.md."
