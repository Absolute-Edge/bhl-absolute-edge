# Laptop A (apteka-lipowa): tworzy klucze, wymienia klucze przez pendrive i eksportuje pakiet dla gminy.
# Użycie: scripts/laptop_a.ps1 -Pendrive <katalog_pendrive> [-Yes]
# Kolejność: B (klucz gminy na pendrive), A (eksport), B (import). Opis: docs/test_2_laptopy.md
param([Parameter(Mandatory)][string]$Pendrive, [switch]$Yes)

$ErrorActionPreference = 'Stop'

function Test-Uv {
    if ($LASTEXITCODE -ne 0) { throw "Polecenie uv zakończyło się kodem $LASTEXITCODE." }
}

if (-not (Test-Path -LiteralPath $Pendrive -PathType Container)) {
    [Console]::Error.WriteLine('Użycie: scripts/laptop_a.ps1 -Pendrive <katalog_pendrive> [-Yes]')
    exit 2
}
$PEN = (Resolve-Path -LiteralPath $Pendrive).Path
Set-Location (Join-Path $PSScriptRoot '..')

$NODE = 'apteka-lipowa'
$BASE = 'var/laptop_a'
$KEYS = "$BASE/keys"
$DB = "$BASE/golab.db"
New-Item -ItemType Directory -Force -Path $BASE | Out-Null

# golab keys kończy się błędem, gdy klucz już istnieje, więc wołamy tylko przy braku
if (-not (Test-Path "$KEYS/$NODE.key")) {
    uv run golab keys --node $NODE --keys-dir $KEYS
    Test-Uv
}
Copy-Item "$KEYS/$NODE.pub" $PEN

if (-not (Test-Path "$PEN/gmina.pub")) {
    Write-Host 'Na pendrivie nie ma gmina.pub. Zanieś pendrive na laptop B, uruchom scripts/laptop_b.ps1 i wróć tutaj.'
    exit 0
}
uv run golab trust --node gmina --pub "$PEN/gmina.pub" --keys-dir $KEYS
Test-Uv

# Dane z godzinami od teraz: pliki z repo mają czas dnia demo, więc w inny dzień byłyby „nieaktualne” albo „z przyszłości”.
uv run python scripts/gen_gmina_v2.py --teraz --tylko $NODE --out "$BASE/karta"
Test-Uv
uv run golab ingest --db $DB --node $NODE "$BASE/karta/$NODE.xlsx"
Test-Uv

$exportArgs = @('export', '--db', $DB, '--profile', 'config/profiles/apteka.yaml', '--to', 'gmina', '--out', $PEN, '--keys-dir', $KEYS)
if ($Yes) { $exportArgs += '--yes' }
uv run golab @exportArgs
Test-Uv

Write-Host 'Gotowe: zanieś pendrive na laptop B i uruchom scripts/laptop_b.ps1 <pendrive>.'
