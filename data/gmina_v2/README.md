# Gmina Leśna v2: „doba po nawałnicy” (#105)

**Wszystko w tym folderze jest fikcyjne.** Gmina, placówki, nazwy i liczby wymyśliliśmy. Liczby mają skalę prawdziwych obiektów gminy Chełm, które pokazuje dashboard (#180): stacja 25 000 l ON, szpital wojewódzki z agregatem 600 kW. Paliwo i spalanie skalowaliśmy razem, więc godziny wyczerpania się nie zmieniły. Z nawałnicy z 11/12.08.2017 bierzemy tylko przebieg i rodzaje problemów (`docs/wersja_v2.md` §2.1, źródła w `docs/dane.md`).

Odtworzenie: `uv run python scripts/gen_gmina_v2.py` (opcja `--dzien RRRR-MM-DD`, domyślnie 2026-12-06). Bez sieci i bez bieżącej daty, a pliki są powtarzalne bajt w bajt. Zgodność plików ze skryptem i złotą prawdą sprawdza `uv run pytest tests/scenarios/test_gmina_v2.py`.

## Czas

Prąd zniknął o 23:10 poprzedniego dnia. Odczyty są z 07:30, DPS meldował ostatnio o 01:15, a **„teraz” to 08:15**. Wszystkie godziny w plikach leżą na dniu demo. Test generuje dane na prawdziwym zegarze („teraz” = chwila testu), bo czas pomiaru z przyszłości jest odrzucany (#76). Dlatego test sprawdza odstępy od 08:15, a nie daty.

### Dane na żywo: test na 2 laptopy (#139, #140)

Pliki w repo leżą na dniu demo, więc w inny dzień placówki wyszłyby jako „? nieaktualne” albo „z przyszłości”. Na teście generujemy karty na bieżącą chwilę (`--teraz`: odczyty sprzed 45 min, terminy w tych samych odstępach co w scenariuszu). `--tylko` zapisuje pliki płasko do `--out` (domyślnie bieżący katalog):

```bash
# laptop A (placówka): karta apteki na teraz albo pusta karta do wypełnienia w LibreOffice
uv run python scripts/gen_gmina_v2.py --teraz --tylko apteka-lipowa --out var/karta
uv run python scripts/gen_gmina_v2.py --pusta --tylko apteka-lipowa --out var/karta
# laptop B (gmina): rejestr, zależności, drogi, agregaty, meldunki i służby na teraz
uv run python scripts/gen_gmina_v2.py --teraz --tylko gmina --out var/gmina
```

Pusta karta ma arkusze, nagłówki, nazwy wierszy (`pole`, `zasob`, `kategoria`) i jednostki. Operator wpisuje wartości i `czas_pomiaru` (data i godzina odczytu). Puste komórki dają w gminie „?”, a nie 0. Gdy nie ma wypełnionej żadnej wartości stanu, `golab ingest` to zgłasza.

## Pliki

| Plik | Węzeł, który go wczytuje | Zawartość |
|---|---|---|
| `placowki.xlsx` (`Placowki`) | `gmina` | rejestr: 10 placówek i 3 odbiorców bez węzła (`os-lesne` 700 os., `os-rynek` 1100 os., `szkola-2` punkt pomocy 210 os.). Odbiorcy i szpital mają puste `oczekiwany_meldunek_h`, czyli nie oczekujemy od nich pakietów |
| `zaleznosci.xlsx` (`Zaleznosci`) | `gmina` | graf z §2.3, 17 krawędzi. Węzły grafu to zasoby i odbiorcy: `AGR-*`, `P3`, `Z1`, `Z2`, `SUW-1`, `SIEC`, osiedla, szkoła i placówki |
| `drogi.xlsx` (`Drogi`) | `gmina` | 18 odcinków. Węzły to id placówek z rejestru plus skrzyżowania `W1`–`W3`. **D-12 zablokowana** (KPP, 07:50, drzewo), D-9 ograniczona |
| `agregaty.xlsx` (`Agregaty`) | `gmina` | AGR-P3, SZTAB, DPS i ZK jak w MVP (te same litry i spalanie) oraz `AGR-SZP-POW` i `AGR-OSP`. Kolumna `node` to placówka, przy której stoi agregat, a `wlasciciel` to właściciel. Czas pomiaru 07:30 |
| `meldunki.xlsx` (`Meldunki`) | `gmina` | meldunki szpitala, OSP, KPP, SAR i WOT (#97, #188). Paliwo szpitala przyszło dwoma kanałami (530 l radiem, 600 l telefonem), a D-12 zgłosiły dwie służby. SAR: 1 pojazd, WOT: 2 pojazdy, transport paliwa 2000 l, agregat 20 kW |
| `sluzby.xlsx` (`Sluzby`) | `gmina` | rejestr 6 służb (#188): `kpp` policja, `psp` JRG PSP, `osp-lesna` OSP, `sar` grupa SAR PSP, `wot` wojsko, `szpital-pow` szpital (zostaje też w rejestrze placówek). Kolumny `id, nazwa, rodzaj, baza, kanal_kontaktu`, `rodzaj` z zamkniętej listy `policja \| psp \| osp \| sar \| wojsko \| szpital` |
| `placowki/<id>.xlsx` | `<id>` | karty 8 placówek (§3.1): `Stany`, `Zapasy`, `Oferta`, `Potrzeby`, `Pojazdy`. Każda wysyła jeden pakiet do gminy |

**Przynęty prywatności:** ceny i obroty stacji, arkusz `Klienci` (NIP z prefiksem `000`), `cena_m3` wodociągu, liczba `opiekunowie` w DPS, `sprzedaz` apteki, rezerwa własna w ofertach i uzasadnienia potrzeb z danymi osób („pani Zofia z pokoju 4”). Biała lista profilu nie wypuszcza żadnej z nich. Test sprawdza wszystkie 8 pakietów.

## Złota prawda

Godziny „najwcześniej–najpóźniej” liczy kod: zużycie ±20% (`BURN_UNCERTAINTY`), godziny zaokrąglone do 0,1 h (dolna granica w dół, górna w górę), liczone od pomiaru o 07:30.

### Kiedy kończą się zasoby (`forecast_stock`, #94)

| Zasób | Placówka | Wyczerpanie | Skąd |
|---|---|---|---|
| paliwo AGR-P3 | wodociąg (pompownia P3) | **10:36**–12:12 | 30 l / 8 l/h |
| paliwo AGR-SZTAB | sztab gminy | 11:36–13:48 | 20 l / 4 l/h |
| paliwo AGR-SZP-POW | szpital | **11:54–14:12** | 530 l / 100 l/h (pesymistycznie z meldunków) |
| chłód lodówki | apteka | 12:00 | zgłoszone 4,5 h, nie policzone |
| paliwo AGR-DPS | DPS | 12:30–15:00 | 18 l / 3 l/h |
| woda Z1 | wodociąg (SUW-1 stoi) | **12:06**–14:30 | 168 m³ / 30 m³/h |
| woda Z2 | wodociąg | **?** | poziom nieznany, bo czujnik jest bez prądu. „?”, nigdy 0 |

### Skutki w grafie (`impact_analysis`, #95)

Najwcześniejsza utrata funkcji, czyli min(własny termin, termin poprzednika + bufor):

- **DPS: 12:30 przez AGR-DPS** (prąd). Woda przez P3 → Z2 dopiero o 15:36 (10:36 + 5 h), więc wcześniejszy jest prąd.
- **os-rynek, szkoła nr 2: 12:06 przez Z1.** Apteka ma własny termin 12:00 (chłód), wcześniejszy niż Z1.
- **os-lesne: 15:36 przez AGR-P3 → P3 → Z2** (700 osób).
- „Co jeśli SUW-1 nie dostanie prądu?”: 1100 osób z os. Rynek, szkoła nr 2 (punkt pomocy) i apteka bez wody od 12:06. Cytaty wskazują Z1 z karty wodociągu.

### Kolejka po 30 sekundach (`situation_overview`, #96, cel z §2.4)

| # | Poziom | Działanie | Termin | Dlaczego |
|---|---|---|---|---|
| 1 | ▲ | Uruchom dystrybutor na stacji Orlik (AGR-ZK → przyłącze 20 kW) | 10:36 | przyczyna, odblokowuje AGR-P3, SZTAB, DPS i SZP-POW. Dziedziczy najwcześniejszy termin (P3) |
| 2 | ▲ | Agregat firmy budowlanej (30 kW) → SUW-1 (w kolejce: „Uruchom SUW-1 (zasila Z1)”) | 12:06 | Z1: 1100 os., szkoła i apteka (1450 osób, klasa A przez aptekę). Agregat OSP 12 kW odrzucony z powodem „12 kW < 25 kW”. Ostrzeżenie: agregat firmy dostępny do 16:00 |
| 3 | ▲ | 1000 l ON do szpitala przez OSP, objazdem D-7 | 11:54–14:12 | D-12 zablokowana: 48 min zamiast 23 min |
| 4 | ▲ | Agregat OSP (12 kW) → apteka albo insulina do lodówki w DPS | 12:00 | zapas 12:00 − 08:15 − 1 h = 2 h 45 min < 3 h, więc według reguły ▲ (w §2.4 było ◆) |
| 5 | ? | DPS: brak danych od 7 h, Z2 nieznany | — | akcja: patrol KPP-1 (wyjazd 09:00, powrót 11:00) przez DPS i wodociąg |
| 6 | ● | Stacja Bór: 12 000 l ON zablokowane, brak przyłącza | — | „potrzebny elektryk lub agregat z rozdzielnią”, domyślnie zwinięte |

Pozycje 1 i 2 to przyczyny. Odbiorcy bez własnych danych (osiedla, szkoła) nie mają osobnych pozycji, tylko wchodzą do przyczyny na początku swojej ścieżki: os. Leśne do stacji Orlik (przez AGR-P3), os. Rynek i szkoła do Z1. Ludzie przyczyny to wszyscy zależni od niej w grafie. Dalej w kolejce: ▲ sztab (11:36) i ▲ wodociąg (paliwo AGR-P3, 10:36), czyli skutki z własnym terminem.

### Dopasowanie i trasy (`match_resources` #102, `plan_routes` #103)

- **Potrzeby:** wodociąg chce agregatu ≥ 25 kW do 12:00, apteka agregatu ≥ 1 kW do 12:00, DPS 40 l ON do 12:00, gospodarstwo 50 l ON do 18:00.
- **Oferty:** agregat 30 kW firmy budowlanej (08:00–16:00), 80 l ON tej firmy, woda butelkowana ze sklepu 4500 l (6000 − 1500 rezerwy). Z agregatów gminy są mobilne AGR-ZK (30 kW) i AGR-OSP (12 kW).
- **Pojazdy:** beczkowóz BECZ-1 (5000 l) i ciągnik CIAG-1 z gospodarstwa, od 08:30.
- **Drogi:** gmina → szpital to 48 min objazdem D-7 (D-12 zablokowana; przez D-12 byłoby 23 min). Każda placówka z rejestru ma dojazd z gminy.

### Meldunki służb (`merge_reports`, #97)

- Paliwo szpitala ma status „sprzeczne” (530 l radiem, 600 l telefonem). Do rachunku idzie wariant pesymistyczny, czyli 530 l, a ostrzeżenie cytuje obie wersje.
- D-12 ma status „potwierdzone 2 kanałami”: patrol KPP i radio OSP.
- Kurier KPP-1: wyjazd 09:00, powrót 11:00.
- SAR i WOT meldują tylko zasoby (`zasoby_sluzby`). Agregat WOT 20 kW nie zmienia planu: wodociąg potrzebuje ≥ 25 kW, a aptekę obsługuje agregat OSP.

### Mapa niewiedzy (`find_blind_spots`, #100)

- DPS ma dane stare: ostatni meldunek o 01:15, czyli 7,0 h przy progu 4 h. Akcja: kurs patrolu.
- Wodociąg zgłasza Z2 z poziomem „?”.
- Osiedla, szkoła i szpital nie trafiają do mapy, bo nie oczekujemy od nich pakietów.
