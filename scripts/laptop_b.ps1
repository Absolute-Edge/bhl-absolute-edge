# Laptop B (gmina): tworzy klucze, ufa aptece, importuje rejestr gminy (tylko w pierwszym przebiegu) i pakiety z pendrive'a, pokazuje status.
# Użycie: scripts/laptop_b.ps1 -Pendrive <katalog_pendrive>
# Kolejność: B (klucz gminy na pendrive), A (eksport), B (import). Opis: docs/test_2_laptopy.md
param([Parameter(Mandatory)][string]$Pendrive)

$ErrorActionPreference = 'Stop'

function Test-Uv {
    if ($LASTEXITCODE -ne 0) { throw "Polecenie uv zakończyło się kodem $LASTEXITCODE." }
}

if (-not (Test-Path -LiteralPath $Pendrive -PathType Container)) {
    [Console]::Error.WriteLine('Użycie: scripts/laptop_b.ps1 -Pendrive <katalog_pendrive>')
    exit 2
}
$PEN = (Resolve-Path -LiteralPath $Pendrive).Path
Set-Location (Join-Path $PSScriptRoot '..')

$NODE = 'gmina'
$BASE = 'var/laptop_b'
$KEYS = "$BASE/keys"
$DB = "$BASE/golab.db"
$PORT = 8765
New-Item -ItemType Directory -Force -Path $BASE | Out-Null

# golab keys kończy się błędem, gdy klucz już istnieje, więc wołamy tylko przy braku
if (-not (Test-Path "$KEYS/$NODE.key")) {
    uv run golab keys --node $NODE --keys-dir $KEYS
    Test-Uv
}
Copy-Item "$KEYS/$NODE.pub" $PEN

# Rejestr gminy wczytujemy raz: --teraz daje nowe godziny, więc ponowne wczytanie dopisałoby te same rejestry jako nowe zdarzenia (#226).
# Kod 0: rejestr jest, 3: brak rejestru. Każdy inny kod (np. uszkodzona baza) przerywa, żeby nie zdublować rejestru.
$rejestr = 3
if (Test-Path $DB) {
    uv run python -c "import sys; from golab.events.store import EventStore; sys.exit(0 if EventStore(sys.argv[1], 'gmina').all(subject='placowka_rejestr') else 3)" $DB
    $rejestr = $LASTEXITCODE
}
if ($rejestr -eq 0) {
    Write-Host "Rejestr gminy jest już w ${DB}: pomijam generowanie i wczytanie, tylko trust i import pakietów."
} elseif ($rejestr -eq 3) {
    Write-Host "Pierwszy przebieg: generuję rejestr gminy i wczytuję go do $DB."
    # Dane z godzinami od teraz: pliki z repo mają czas dnia demo, więc w inny dzień byłyby „nieaktualne” albo „z przyszłości”.
    uv run python scripts/gen_gmina_v2.py --teraz --tylko gmina --out "$BASE/gmina"
    Test-Uv
    foreach ($plik in 'placowki', 'agregaty', 'zaleznosci', 'drogi', 'meldunki', 'sluzby') {
        uv run golab ingest --db $DB --node $NODE "$BASE/gmina/$plik.xlsx"
        Test-Uv
    }
} else {
    [Console]::Error.WriteLine("Nie udało się sprawdzić bazy $DB (kod $rejestr). Przerywam, żeby nie zdublować rejestru gminy.")
    exit 1
}

if (Test-Path "$PEN/apteka-lipowa.pub") {
    uv run golab trust --node apteka-lipowa --pub "$PEN/apteka-lipowa.pub" --keys-dir $KEYS
    Test-Uv
} else {
    Write-Host 'Na pendrivie nie ma apteka-lipowa.pub: najpierw uruchom scripts/laptop_a.ps1 na laptopie A.'
}

$pakiety = @(Get-ChildItem -Path $PEN -Filter '*__gmina__*.golab' | ForEach-Object { $_.FullName })
if ($pakiety.Count -gt 0) {
    uv run golab import --db $DB --node $NODE --keys-dir $KEYS $pakiety
    if ($LASTEXITCODE -ne 0) {
        [Console]::Error.WriteLine('Część pakietów odrzucono, patrz komunikaty wyżej.')
    }
} else {
    Write-Host 'Na pendrivie nie ma pakietów dla gminy (*__gmina__*.golab).'
}

uv run golab status --db $DB --node $NODE
Test-Uv

Write-Host "Dashboard: uv run golab serve --db $DB --node $NODE --port $PORT --keys-dir $KEYS, potem API: http://127.0.0.1:$PORT/api/snapshot (dashboard czyta to API)"
Write-Host 'Pytania do AI wymagają modelu (Ollama) – patrz docs/test_2_laptopy.md.'
