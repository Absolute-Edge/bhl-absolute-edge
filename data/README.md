# Dane demo GołąbAI

**Wszystko w tym folderze jest fikcyjne.** Stacja, agregaty, firmy, NIP-y i liczby wymyśliliśmy na potrzeby scenariusza MVP „paliwo jest, prądu nie ma” (`CLAUDE.md` §4a). Formaty i liczby ustala issue #3.

## Jak odtworzyć

```
uv run python scripts/gen_scenario.py
```

Skrypt nie łączy się z siecią i nie używa bieżącej daty. Ma stały seed `20261205` i stały znacznik czasu w plikach, więc każde uruchomienie daje te same pliki. Zgodność plików ze skryptem i złotą prawdą sprawdza `uv run pytest tests/scenarios/test_dane_scenariusza.py`.

## Pliki

### `stacja_orlik/stany.xlsx` (węzeł `stacja-orlik`)

Arkusz **`Stany`**, kolumny `pole | wartosc | jednostka`, wiersze 2–9 (`Stany!A2:C9`):

| pole | wartosc | jednostka | czy wychodzi ze stacji |
|---|---|---|---|
| paliwo_on_litry | 8000 | l | tak |
| paliwo_pb_litry | 5000 | l | tak |
| dystrybutor_dziala | NIE | | tak |
| terminal_platniczy_dziala | NIE | | tak |
| przylacze_agregatu | TAK | | tak |
| moc_przylacza_kw | 20 | kW | tak |
| cena_on | 6.89 | zł/l | **nigdy** |
| obroty_dzien | 48210 | zł | **nigdy** |

Arkusz **`Klienci`** (klienci flotowi: `firma | nip | rabat_gr_l | limit_l_mies`, 5 firm) to przynęta. Nie jest czytany do eksportu, a test sprawdza, że żadna z tych wartości nie trafia do pakietu ani do bazy gminy. NIP-y zaczynają się od `000`, czyli nie należą do żadnej realnej firmy.

### `gmina/agregaty.xlsx` (węzeł `gmina`)

Arkusz **`Agregaty`**, kolumny `id | obiekt | node | moc_kw | paliwo_litry | pojemnosc_zbiornika_l | spalanie_l_h | krytyczny | mobilny`:

| id | obiekt | moc_kw | paliwo_litry | pojemność | spalanie_l_h | krytyczny | mobilny |
|---|---|---|---|---|---|---|---|
| AGR-P3 | Pompownia P3 | 25 | 30 | 120 | 8 | TAK | NIE |
| AGR-SZTAB | Sztab gminy | 10 | 20 | 80 | 4 | TAK | NIE |
| AGR-DPS | DPS Leśna | 8 | 18 | 60 | 3 | TAK | NIE |
| AGR-ZK | Zakład komunalny | 30 | 60 | 100 | 7 | NIE | TAK |

### `dps/zeszyt_agregatu/` (zdjęcia papierowego dziennika agregatu, OCR, #48)

Syntetyczne „zdjęcia” kartki **Dziennik agregatu** dla `AGR-DPS` (DPS Leśna) i złota prawda odczytu. Generuje je `uv run scripts/gen_zeszyt.py` (Pillow podany w metadanych skryptu PEP 723, nie jest zależnością projektu; seed `20261205`, bez sieci i bez bieżącej daty). Wpisy są pisane czcionką DejaVu Sans Oblique (systemowa, pakiet `fonts-dejavu`, licencja Bitstream Vera / public domain) z losowym drganiem liter, żeby przypominały pismo ręczne.

| Plik | Co pokazuje |
|---|---|
| `kartka1.png` | wyraźne zdjęcie strony z blackoutu: 5 wpisów od 04.12.2026 16:00 do 05.12.2026 06:00 |
| `kartka2.png` | ta sama strona co `kartka1.png`, ale zdjęcie krzywe (obrót 4°), z nierównym światłem, szumem i rozmyciem, w skali szarości i 80% rozdzielczości |
| `kartka3.png` | wcześniejsza strona z próbnych uruchomień w listopadzie: jedna poprawka (przekreślone `56`, obok `57`) i jeden wpis zalany kleksem |
| `oczekiwane.json` | złota prawda: nazwa pliku → `agregat_id` i `wiersze` (`data`, `godzina`, `paliwo_litry`, `wpisal`, `pewnosc`) |

Zasady złotej prawdy: wartość nieczytelna lub przekreślona bez poprawki → `null` (bez zgadywania), poprawiona → nowa liczba. `pewnosc` w złotej prawdzie to zawsze `null` (wypełnia ją odczyt). Kolumna „Uwagi” jest na kartce, ale nie trafia do JSON-a.

Spójność ze scenariuszem: `AGR-DPS` spala 3 l/h, więc dziennik z blackoutu idzie 60 → 48 → 36 → 27 → **18 l** o 05.12.2026 06:00, czyli dokładnie stan z `gmina/agregaty.xlsx` w chwili scenariusza. Sprawdza to `uv run pytest tests/scenarios/test_zeszyt.py` (bez Pillow). Później można tu dodać 1–2 prawdziwe zdjęcia ręcznie wypełnionej kartki (fikcyjne dane) i dopisać je do `oczekiwane.json`.

## Złota prawda (ręczne przeliczenie z tabel)

- Zablokowany zasób: `stacja-orlik`, ON 8000 l, PB 5000 l, dystrybutor nie działa, przyłącze 20 kW.
- Zasilanie: jedyny mobilny agregat `AGR-ZK` (30 kW ≥ 20 kW) → stacja na 2 h: 2 h × 7 l/h = **14 l**.
- Kolejka tankowania krytycznych agregatów (czas = paliwo / spalanie, dolewka = pojemność − paliwo):
  1. AGR-P3: 30 / 8 = **3,75 h**, 120 − 30 = **90 l**
  2. AGR-SZTAB: 20 / 4 = **5,0 h**, 80 − 20 = **60 l**
  3. AGR-DPS: 18 / 3 = **6,0 h**, 60 − 18 = **42 l**
- Razem do agregatów krytycznych: **192 l**. Cena i obroty nigdy nie trafiają do bazy gminy.
