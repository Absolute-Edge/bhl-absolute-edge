# GołąbAI v2: sieć wielu placówek

Opis wersji rozszerzonej, zatwierdzony przez Tomka 5.12.2026. Decyzje podziału zatwierdził lider (Michał).
Stan repo w chwili pisania: `origin/main` @ `e53f409`.
Podstawa: `docs/Golab_better.md` (§2, §4, §7, §9), raport Tomka o UI sztabu (ten sam, na którym stoi #67) i raport o danych ze szpitali i służb.
Oznaczenia: **[JEST]** działa na `main`, **[NOWE]** do zrobienia. Identyfikatory zadań (T1, S2, M3, P4…) odpowiadają issues z etykietą `v2` (lista w §9.2). Issue zbiorcze: #91. Tablica: #1 (wspólna dla MVP i v2).

---

## 0. W skrócie

1. **MVP pokazuje jeden łańcuch:** stacja ma paliwo, ale nie ma prądu, więc agregaty staną. **v2 pokazuje sieć:** 9 placówek różnego typu (stacje, wodociąg, DPS, apteka, sklep, firma budowlana, rolnik, sztab) oraz 3 służby (szpital, OSP, policja). Każda placówka czegoś potrzebuje albo coś może dać, a wszystkie zależą od siebie nawzajem.
2. **Scenariusz opiera się na prawdziwym zdarzeniu:** nawałnicy z 11–12 sierpnia 2017 r. NIK napisała o niej, że raporty o skutkach były kompletne „dopiero po sześciu dniach” i „nie zawierały bardzo istotnych informacji dla procesu podejmowania decyzji”. Placówki i liczby są syntetyczne, ale rodzaje problemów pochodzą z artykułów (§2.1).
3. **Każdy zasób liczymy jednym silnikiem.** Czas do wyczerpania liczy się tak samo dla paliwa w agregacie, wody w zbiorniku, chłodu w lodówce apteki i autonomii szpitala. Nowy typ placówki to nowy profil YAML i wiersz w rejestrze, bez nowego kodu.
4. **Pięć narzędzi dla decydenta, wszystkie deterministyczne:** mapa zależności z analizą skutków, kolejka priorytetów, dopasowanie potrzeb do ofert, trasy pojazdów i patroli oraz mapa niewiedzy.
5. **Panel decydenta robi Piotrek.** Na start proponujemy statyczny HTML. Decyzje zatwierdza się w Air (`request_permission`). **Dopasowanie, trasy i mapa wchodzą do demo.**
6. **Dane służb uzupełniają obraz**, który budujemy z danych placówek i firm. Ich implementacja jest najprostsza możliwa i idzie na koniec, ale waga spraw w kolejce się nie zmienia: szpital to klasa A.
7. **MVP zostaje nietknięte, a `main` działa przez cały czas** (zasady w §9.1).

---

## 1. Po co ta wersja

MVP odpowiada na kryterium „działa end-to-end w Air”. Jury oceni jednak także **innowacyjność (30%)** i **praktyczność (20%)**. Pytanie „a co, jeśli placówek jest 15, a nie 1?” padnie na pewno. v2 ma pokazać, że:

- rdzeń MVP (zdarzenia ze źródłem, biała lista, pakiety, zgoda, walidator cytatów) **skaluje się na wiele typów placówek** bez przepisywania;
- gmina widzi **całą sieć**, a nie samą listę agregatów: kto od kogo zależy, co jest przyczyną, a co tylko skutkiem;
- decydent pod presją dostaje **jedną kolejkę działań z uzasadnieniem**, a nie tabelę do samodzielnej analizy;
- system mówi wprost, **czego nie wie**, i planuje, jak się tego dowiedzieć (trasa patrolu, który zbiera pakiety).

---

## 2. Scenariusz: „Doba po nawałnicy w gminie Leśna”

### 2.1. Prawdziwe zdarzenie, na którym się opieramy

**Nawałnica z nocy 11/12 sierpnia 2017 r.** (Pomorze, Kujawy, Wielkopolska). Poniżej tylko fakty, które przeczytaliśmy w źródle. Cytaty są dosłowne.

| Fakt | Cytat | Źródło |
|---|---|---|
| Skala zniszczeń | „zniszczenie lub uszkodzenie prawie 12,5 tys. budynków lub lokali mieszkalnych”; zniszczone m.in. „49 stacji uzdatniania wody i oczyszczalni ścieków” | NIK, „Polska nie ma skutecznego systemu ochrony ludności”, 21.01.2019, studium przypadku nawałnicy 2017 |
| Raporty spóźnione i niepełne | pełne raporty do MSWiA „dopiero po sześciu dniach od wystąpienia nawałnicy”; „nie zawierały bardzo istotnych informacji dla procesu podejmowania decyzji” | NIK, j.w. |
| Łączność | „okresowych przerw w łączności telefonicznej”; „nie wykorzystano […] rezerwowego systemu łączności radiowej”, co dało „znaczne utrudnienia w szybkiej wymianie informacji o skutkach nawałnicy” | NIK, j.w. (powiat chojnicki) |
| Ostrzeżenie nie dotarło | ostrzeżenie IMGW trafiło „do sekretariatu”; „miasto i gmina Gniezno nie otrzymały w ogóle ostrzeżenia meteorologicznego” | NIK, j.w. |
| Zasoby niewykorzystane | zaplecze sprzętowo-techniczne starostwa: „w trakcie nawałnicy nie zostało ono w ogóle wykorzystane” | NIK, j.w. |
| Wojsko za późno | wojewoda „stanowczo za późno (tj. 14 sierpnia 2017 r.) wystąpił o pomoc do Sił Zbrojnych RP”; 15 sierpnia wojsko zajęło się „przywracaniem dojazdów do miejscowości” | NIK, j.w. |
| Nie wiadomo, gdzie są ludzie | „trudności w dokładnym zlokalizowaniu obozu harcerskiego na terenie powiatu chojnickiego” | NIK, j.w. |
| Woda | „Nie działała bowiem stacja uzdatniania wody w Białożewinie. Miało tak być nawet do środy.”; wodę „woził […] samochód ze zbiornikiem zadysponowany przez spółkę WiK” | „Pałuki” (Żnin), D. Księski, „Żnin nie będzie już taki sam”, nr 33/2017 |
| **Paliwo jest, prądu nie ma** | „z powodu braku prądu na ul. Spokojnej nie działały też dystrybutory paliwa należące do K-PTS”; „W zbiornikach autobusów pasażerskich kończyło się paliwo.” | „Pałuki”, j.w. |
| Osoby leżące | „Pani Zofia przykuta do łóżka nie mogła uciekać.” | „Pałuki”, j.w. |
| Służby ograniczone | PSP: „straż siły ma ograniczone, ale robi, co może”; „w pierwszej kolejności zajmujemy się obiektami mieszkalnymi” | „Pałuki”, j.w. |

Linki:
- NIK: https://www.nik.gov.pl/aktualnosci/polska-nie-ma-skutecznego-systemu-ochrony-ludnosci.html (pełny raport z kontroli P/17/039: https://www.nik.gov.pl/kontrole/wyniki-kontroli-nik/pobierz,kpb~p_17_039_201801041249341515070174~01,typ,kk.pdf)
- „Pałuki”: https://palukiznin.pl/artykul/znin-nie-bedzie-juz-taki-sam-n1105294
- Uzupełniająco, na slajd, bez użycia w danych: blackout w Szczecinie 7–8.04.2008 (stacje paliw zamknięte, pompownie wody stanęły, szpitale na agregatach). https://portalkomunalny.pl/szczecin-blackout-10-lat-372790/

**Zasada uczciwości:** gmina Leśna, placówki, nazwy i liczby są **syntetyczne**. Z prawdziwego zdarzenia bierzemy przebieg i rodzaje problemów: brak prądu przez wiele dni, stojące dystrybutory, stacja uzdatniania wody bez zasilania, drogi zablokowane drzewami, przerwy w łączności, raporty spóźnione i niepełne, sprzęt, o którym nikt nie wiedział albo którego nie wykorzystano, oraz osoby leżące. Tak to mówimy jury i tak opisujemy w `docs/dane.md`.

**Czas w danych:** odtwarzamy kolejne godziny po nawałnicy, ale znaczniki czasu w plikach ustawiamy na dzień demo. Inaczej każdy odczyt miałby 9 lat i wszystko byłoby „? nieaktualne”. Prąd zniknął o 23:10, odczyty są z 07:30, a teraz jest 08:15.

### 2.2. Uczestnicy sieci

| Id węzła | Placówka | Typ (profil) | Czego potrzebuje | Co może dać | Wzór z 2017 |
|---|---|---|---|---|---|
| `stacja-orlik` | Stacja Orlik (z MVP) | `stacja_paliw` [JEST] | prąd do dystrybutora (przyłącze 20 kW) | ON 8000 l, PB 5000 l | dystrybutory K-PTS bez prądu |
| `stacja-bor` | Stacja Bór | `stacja_paliw` [JEST] | prąd, ale **brak przyłącza** | ON 3000 l, na razie nie do wydania | j.w. |
| `wodociag` | Wodociąg gminny: pompownia P3 + zbiornik Z2, **stacja uzdatniania SUW-1** + zbiornik Z1 | `wodociag` [NOWE] | P3: paliwo do AGR-P3 (z MVP); SUW-1: **brak agregatu**, potrzeba ≥ 25 kW | stan zbiorników, czas do braku wody | SUW Białożewin nie działała |
| `dps-lesna` | DPS Leśna, 38 osób, 4 leżące | `dps` [JEST, rozszerzyć] | paliwo do AGR-DPS, woda z Z2 | wolne miejsca (2) | osoba „przykuta do łóżka” |
| `apteka-lipowa` | Apteka przy ul. Lipowej | `apteka` [NOWE] | prąd do lodówki ≥ 1 kW; chłód utrzyma się ~4 h | insulina 60 op. (do przewiezienia do działającej chłodni) | — (typowy problem blackoutu) |
| `sklep-rynek` | Sklep i hurtownia przy rynku | `sklep` [NOWE] | prąd do chłodni (klasa C) | woda butelkowana 2400 l, oferta 1500 l (rezerwa 900 l) | — |
| `budowlana-polna` | Firma budowlana | `firma_sprzet` [NOWE] | — | agregat 30 kW, 80 l ON, dostępny **do 16:00** (potem potrzebny firmie) | sprzęt „w ogóle nie wykorzystany” |
| `gosp-brzozowa` | Gospodarstwo rolne | `rolnik` [NOWE] | paliwo do ciągnika | beczkowóz 5000 l, ciągnik | woda dowożona „samochodem ze zbiornikiem” |
| `gmina` | Sztab gminy + zakład komunalny | węzeł gminy [JEST] | paliwo do AGR-SZTAB | AGR-ZK 30 kW mobilny | gminne centrum ZK |
| `szpital-pow` | Szpital powiatowy (poza gminą, dojazd D-12) | służba (dane uzupełniające) | 300 l ON do ~11:55; 6 pacjentów zależnych od prądu | — | — |
| `osp-lesna` | OSP Leśna | służba (dane uzupełniające) | — | agregat 12 kW mobilny, transport paliwa ≤ 300 l (wymogi przewozu do sprawdzenia), kurier | „straż siły ma ograniczone” |
| `kpp` | Policja (KPP) | służba (dane uzupełniające) | — | stan dróg: **D-12 zablokowana** (powalone drzewo, 07:50); patrol KPP-1 jako kurier (wyjazd 09:00, powrót 11:00) | drogi zablokowane, dojazdy przywracane dopiero 15.08 |

### 2.3. Zależności

```
 PRĄD (sieć ✗ od 23:10)
   ├─ AGR-ZK ──(przyłącze 20 kW)──▶ Stacja Orlik ──ON──▶ AGR-P3 ──▶ Pompownia P3 ──▶ Z2 (bufor 5 h) ──▶ os. Leśne (1200 os.)
   │                                     │                                                └──▶ DPS Leśna (woda)
   │                                     ├──ON──▶ AGR-SZTAB ──▶ Sztab gminy
   │                                     ├──ON──▶ AGR-DPS ──▶ DPS Leśna (prąd)
   │                                     └──ON──(OSP, objazd D-7)──▶ AGR-SZP-POW ──▶ Szpital (6 pacjentów zależnych od prądu)
   ├─ (brak agregatu) ──▶ SUW-1 ──▶ Z1 (bufor 6 h) ──▶ os. Rynek (800 os.), Apteka, Szkoła nr 2 (punkt pomocy)
   ├─ (brak) ──▶ Apteka: lodówka (chłód ~4 h) ──▶ insulina 60 op.
   └─ Stacja Bór: ON 3000 l, brak przyłącza ✗ (bez elektryka nie do odblokowania)
 DROGI: D-12 ✗ (KPP 07:50, drzewo) → do szpitala tylko objazdem D-7 (+25 min)
```

### 2.4. Co decydent ma wiedzieć po 30 sekundach (cel złotej prawdy)

Kolejność wylicza kod. Ostateczne liczby ustali złota prawda w `data/gmina_v2/README.md` (P1).

1. **▲ Uruchom dystrybutor na stacji Orlik (AGR-ZK → stacja, 2 h).** To przyczyna, nie skutek: odblokowuje paliwo dla 4 odbiorców (P3, sztab, DPS, szpital) i dziedziczy ich najwcześniejszy termin, czyli P3 o 10:37.
2. **▲ Agregat firmy budowlanej (30 kW) → SUW-1.** Z1 skończy się ok. 12:40, a od tej wody zależą 800 osób, apteka i punkt pomocy. Agregat OSP (12 kW) jest **odrzucony z powodem** „12 kW < 25 kW”. Ostrzeżenie: „agregat firmy dostępny do 16:00, potem potrzebny inny”.
3. **▲ 300 l ON do szpitala przez OSP, objazdem D-7.** Szpitalowi skończy się paliwo między 11:55 a 14:00. Trasa omija D-12, a przyjazd jest liczony z zapasem.
4. **◆ Agregat OSP (12 kW) → apteka** albo przewiezienie insuliny do lodówki w DPS. Termin ok. 12:00.
5. **? Brak danych:** DPS nie meldował od 7 h, a poziom Z2 jest nieznany. **Akcja:** patrol KPP-1 (wyjazd 09:00) dostaje trasę przez DPS i wodociąg, żeby zabrać pakiety.
6. **● Stacja Bór: 3000 l ON zablokowane, bo nie ma przyłącza.** System nie wymyśla rozwiązania, tylko pisze „potrzebny elektryk lub agregat z rozdzielnią”. Pozycja domyślnie zwinięta.

Test v2: osoba spoza zespołu po 5 s patrzenia na ekran mówi „najpierw stacja Orlik, potem stacja uzdatniania, potem paliwo do szpitala”.

---

## 3. Model danych

**Kontrakt `Event` się nie zmienia** (`type` + `subject` + `value`). Nowe są tylko subjecty, pliki gminy i profile.

### 3.1. Dane placówki: jeden szablon „Karta placówki” (xlsx) — T1

| Arkusz | Kolumny | Zdarzenie | Uwagi |
|---|---|---|---|
| `Stany` | `pole, wartosc, jednostka, czas_pomiaru` | `status/stan_placowki` | format stacji (`pole/wartosc`) [JEST] uogólniony na każdy profil. Stacja dalej daje `stan_stacji` (zgodność z MVP) |
| `Zapasy` | `zasob, ilosc, jm, zuzycie_na_h, autonomia_h, krytyczny, czas_pomiaru` | `status/zapas` | woda w zbiorniku, chłód lodówki (`autonomia_h` zgłoszona, gdy nie ma zużycia), paliwo |
| `Oferta` | `zasob, stan, rezerwa_wlasna, zobowiazania, jm, moc_kw, dostepne_od, dostepne_do, warunki` | `offer/oferta` | oferta = `max(0, stan − rezerwa − zobowiązania)` liczy kod (S2). Wychodzi oferta, a nie cały magazyn |
| `Potrzeby` | `kategoria, ilosc, jm, moc_kw_min, termin, uzasadnienie` | `need/potrzeba` | priorytet nadaje gmina, nie placówka |
| `Pojazdy` (opcjonalny) | `id, rodzaj, ladownosc, jm, dostepny_od, dostepny_do, baza` | `resource/pojazd` | beczkowóz, ciągnik, bus |

Pola zakazane (ceny, obroty, klienci, PESEL, nazwiska) odrzuca **biała lista profilu w kodzie** [JEST]. Nowe profile: `apteka`, `sklep`, `wodociag`, `firma_sprzet` i `rolnik`, do tego rozszerzony `dps` (S1).

### 3.2. Dane gminy (przygotowane przed kryzysem) — P1 tworzy, T1 wczytuje

| Plik | Arkusz | Kolumny | Po co |
|---|---|---|---|
| `data/gmina_v2/placowki.xlsx` | `Placowki` | `id, nazwa, typ, x, y, klasa, ludzie, ludzie_lezacy, oczekiwany_meldunek_h, kanal_kontaktu` | rejestr: klasa priorytetu, ludzie, punkt na mapie, kto i jak często powinien meldować |
| `data/gmina_v2/zaleznosci.xlsx` | `Zaleznosci` | `od, do, rodzaj, bufor_h, opis` | graf. `rodzaj`: prąd, paliwo, woda, chłód lub transport. `bufor_h`: ile `do` wytrzyma po upadku `od` (np. Z2 = 5 h) |
| `data/gmina_v2/drogi.xlsx` | `Drogi` | `od, do, odcinek, czas_min, stan, czas_pomiaru, zrodlo` | sieć dróg (~10 węzłów). `stan`: przejezdna / ograniczona / zablokowana (meldunek policji jako zwykły wiersz) |
| `data/gmina_v2/agregaty.xlsx` | `Agregaty` | jak w MVP [JEST] + `wlasciciel` | AGR-P3/SZTAB/DPS/ZK z MVP, AGR-OSP, AGR-SZP-POW (**nie** `AGR-SZPITAL`, bo to pułapka w `bench_cpu.py`) |
| `data/gmina_v2/placowki/<id>.xlsx` | karta placówki (§3.1) | — | po jednej na każdą z 8 placówek spoza gminy |
| `data/gmina_v2/meldunki.xlsx` | `Meldunki` | `czas_pomiaru, jednostka, typ, kanal, przekazal, pole, wartosc, jm` | meldunki służb w pełnym formacie (T5, na koniec) |

Klasy priorytetu (polityka sztabu, trzymana w rejestrze; zmianę zapisujemy w czarnej skrzynce):

| Klasa | Kto | Przykład |
|---|---|---|
| **A** | życie zależne od prądu albo opieki | szpital, DPS z osobami leżącymi, apteka z insuliną |
| **B** | usługi dla wielu ludzi | pompownie i SUW, sztab gminy, punkt pomocy |
| **C** | reszta | sklep (chłodnia), firmy |

### 3.3. Nowe subjecty

| `type/subject` | Klucz | Najważniejsze pola `value` |
|---|---|---|
| `status/stan_placowki` | `node` | pola profilu + `czas_pomiaru` |
| `status/zapas` | `node + zasob` | `ilosc, jm, zuzycie_na_h` albo `autonomia_h`, `krytyczny` |
| `offer/oferta` | `node + zasob` | `ilosc_oferowana, jm, moc_kw, dostepne_do, warunki` |
| `need/potrzeba` | `node + kategoria + termin` | `ilosc, jm, moc_kw_min, termin` |
| `resource/pojazd` | `id` | `rodzaj, ladownosc, baza, dostepny_do` |
| `status/placowka_rejestr`, `status/zaleznosc`, `status/droga` | `id` / `od+do` / `odcinek` | wiersze rejestru gminy (węzeł `gmina`) |
| `plan/plan_operacyjny` | `PLAN-<hash>` | przydziały i trasy (rozszerzenie `plan_paliwowy`) |

Import od obcych węzłów (`FOREIGN_ALLOWED` w `sync/bundle.py`) dostaje nowe pary `(type, subject)` wynikające z profilu nadawcy (S1). Rejestr, zależności i drogi przyjmujemy tylko z węzła gminy, tak jak dziś agregaty.

---

## 4. Narzędzia (rachunki robi kod)

**Nie potrzebujemy NetworkX ani OR-Tools, więc nie ma dla nich issue.** Przy ~20 węzłach Dijkstra to ok. 40 linii, a przy ≤ 7 przystankach na pojazd wystarczy przejrzeć wszystkie kolejności (7! = 5040). Rachunek jest dokładny, `pyproject.toml` zostaje bez zmian, a testy są proste.

### 4.1. Prognoza dla każdego zasobu: `forecast_stock` — T2

- `godziny = ilosc / zuzycie_na_h`, zakres ±20% (`BURN_UNCERTAINTY` [JEST]), wiek liczony od `czas_pomiaru` [JEST].
- Jeśli jest tylko `autonomia_h` („chłód utrzyma się 4 h”), pokazujemy ją z dopiskiem „zgłoszone, nie policzone” i nie liczymy z niej litrów.
- Wynik to **godzina zegarowa z zakresem**, np. „Z1 pusty między 11:40 a 13:50”, a nie „4,2 h”.
- Agregaty z MVP liczy dalej `critical_forecast` [JEST], bez zmian.

### 4.2. Mapa zależności i analiza skutków: `impact_analysis` — T3

- Graf z `zaleznosci.xlsx` plus stany z dziennika (✗ / ✓ / ?).
- **Najwcześniejsza utrata funkcji:** `T[f] = min(własne wyczerpanie, min po poprzednikach u: T[u] + bufor(u→f))`. To Dijkstra od korzeni. Do wyniku dołączamy **ścieżkę przyczyny**, np. „DPS: prąd o 12:30 przez własny agregat, woda o 15:37 przez P3 → Z2, wcześniejszy jest prąd”.
- **„Co jeśli?”:** ustawiamy `T[X] = teraz` i liczymy jeszcze raz. Różnica daje listę dotkniętych placówek z godziną i liczbą ludzi.
- **„Co odblokowuje najwięcej?”:** dla każdego działania liczymy, ile ludzi i placówek klasy A/B zyskuje czas. Z tego powstają pozycje-przyczyny w kolejce.

### 4.3. Kolejka priorytetów: `situation_overview` — T4

```
termin      = T_pesymistyczny(placówka)                    # z impact_analysis
zapas       = termin − teraz − czas_wykonania              # dojazd (z tras, M2) + podłączenie (założenie, edytowalne)
poziom      = ▲ PILNE (zapas < 3 h) | ◆ UWAGA (< 8 h) | ● reszta | ? BRAK DANYCH
sortuj po:  poziom, klasa (A > B > C), ludzie dotknięci (z grafu), id
przyczyny przed skutkami: działanie odblokowujące dziedziczy najwcześniejszy termin swoich skutków
```

Każda pozycja ma czasownik, termin, skutek zaniechania, źródło z wiekiem i jedną akcję. Model niczego tu nie ustala. Może tylko objaśnić „dlaczego SUW-1 przed apteką?” na podstawie `data`, z cytatami `[ev:…]`.

T4 daje też `situation_snapshot(store, now) -> dict`: jeden JSON z całym obrazem (§10.2). Z niego korzystają panel (P2, P3) i `golab status` (S4).

### 4.4. Dopasowanie potrzeb do zasobów: `match_resources` — M1

- **Wejście:** potrzeby w kolejności z T4, oferty (S2), agregaty mobilne, pojazdy i czasy dojazdu (M2).
- **Algorytm:** zachłannie po priorytecie. Dla każdej potrzeby wybieramy wykonalną ofertę z najwcześniejszym przyjazdem.
- **Twarde ograniczenia:**
  - moc ≥ wymagana;
  - przyłącze istnieje;
  - ilość ≤ oferta (rezerwa właściciela nienaruszona);
  - zasób dostępny w danym czasie (`dostepne_do`);
  - jeden zasób nie trafia do dwóch potrzeb;
  - przyjazd przed terminem.
- **Wynik:** przydziały, niezaspokojone potrzeby **z powodem** („OSP 12 kW < 25 kW”, „oferta wygasa 16:00”) i ostrzeżenia. Zasób niepotwierdzony oznacza plan **warunkowy**.

### 4.5. Planowanie tras: `plan_routes` — M2

- Macierz czasów: Dijkstra po `drogi.xlsx` **z pominięciem odcinków zablokowanych** (D-12).
- Dla każdego pojazdu (AGR-ZK na przyczepie, OSP, firma budowlana, beczkowóz, patrol KPP-1) sprawdzamy wszystkie kolejności przystanków. Odpadają te, w których któryś przystanek przekracza termin. Z pozostałych bierzemy najkrótszą.
- Wynik to **karta trasy**: przystanek, godzina przyjazdu, zapas do terminu, co zabrać i co zostawić.
- **Trasa patrolu = zbieranie pakietów.** Przystankami są placówki z mapy niewiedzy (S3) ważone klasą. Patrol jedzie tam, gdzie gmina najmniej wie, a najwięcej ryzykuje.

### 4.6. Mapa niewiedzy: `find_blind_spots` — S3

- Rejestr oczekiwanych źródeł (`oczekiwany_meldunek_h` z `placowki.xlsx`) i progi świeżości osobne dla każdego subjectu zamiast jednego `STALE_AFTER_H`.
- Wynik: „DPS: brak od 7 h”, „KPP: nigdy”, „Z2: poziom ?”. Każda pozycja ma akcję: „zapytaj radiem” albo „daj kartę patrolowi KPP-1, wraca 11:00”.
- Brak meldunku to „?”, nigdy „w porządku” ani 0.

### 4.7. Plan operacyjny i ewidencja — M3, S4

- `propose_operational_plan` (M3) łączy kolejkę, dopasowanie i trasy w jeden plan. Id to hash treści (jak `_plan_id` [JEST]). Zatwierdzenie w Air przez `request_permission` z treścią z kodu. Działa cykl odrzuć → przelicz → zatwierdź [JEST, #58].
- Po zatwierdzeniu zapisujemy zdarzenia `dispatch` („OSP wyjechało z 300 l”) i `delivery` („szpital: 300 l”). Ewidencja [JEST] obejmuje wydania dowolnego zasobu (S4).

---

## 5. Szpital, OSP i policja: dane uzupełniające

Projekt nie kręci się wokół służb. Mają własne, znacznie lepsze kanały łączności i dowodzenia. Ich dane **uzupełniają** obraz zbudowany z danych placówek i firm. Dlatego:

- **Waga w decyzjach się nie zmienia.** Szpital w kolejce ma klasę A, a zablokowana droga wyłącza odcinek z tras.
- **Implementacja jest najprostsza możliwa:**
  - w demo szpital to wiersz w rejestrze gminy i agregat `AGR-SZP-POW`;
  - OSP to wiersz z agregatem i pojazdem;
  - stan dróg od policji to kolumna `stan` w `drogi.xlsx`;
  - nie potrzeba nowego parsera.
- **Pełny meldunek służb** (arkusz „Meldunki”: kanał, wiarygodność, łączenie tego samego faktu z dwóch kanałów, sprzeczności) to **jedno zadanie na koniec (T5)**. Jeśli zabraknie czasu, wypada bez szkody dla demo.
- Zasady: tylko liczby i TAK/NIE; żadnych danych pacjentów ani nazwisk; zamknięta lista pól; brak wartości = „?”. Z SWD PRM, PSP ani systemami policji się nie łączymy. Nie dysponujemy karetkami ani zastępami.

---

## 6. Panel decydenta — Piotrek (P2, P3)

### 6.1. Zasada

**Decyzje zapadają w Air** (kryterium konkursowe, `request_permission`), a **panel służy do patrzenia i druku**. Każdy element panelu powstaje z `situation_snapshot` (T4) bez LLM. Jeśli AI nie działa, panel działa dalej.

### 6.2. Forma techniczna: propozycja dla Piotrka

- **Na start statyczny HTML:** `golab panel` generuje jeden plik `var/panel.html` z SVG i CSS w środku, bez JS i fontów z internetu. Plik odświeża się co 30 s (`<meta refresh>`), a generator działa po każdym imporcie i decyzji. Nie trzeba serwera ani nowej zależności. Działa offline i drukuje się na A4.
- Piotrek może zacząć od przykładowego JSON-a z §10.2, zanim T4 będzie gotowe.
- Później, jeśli zostanie czas: FastAPI + Jinja/HTMX na tych samych szablonach.
- **Tekstowy bliźniak:** `golab status` (S4) w terminalu Air, czyli ten sam ekran TERAZ w ASCII. To też plan B.

### 6.3. Widoki

| # | Widok | Co pokazuje | Zadanie |
|---|---|---|---|
| F1 | **TERAZ** | pasek świeżości; kolejka (≤ 7 pozycji, ▲ ◆ ? ●); „czeka na decyzję”; paski czasu do wyczerpania z zakresem | P2 #106 |
| F2 | **Tablica placówek** | jeden wiersz na placówkę: stan, najwcześniejszy problem (godzina) i jego przyczyna, ludzie (w tym leżący), oferta, wiek danych, akcja | P2 #106 |
| F3 | **Tablica połączeń** | graf warstwowy od lewej do prawej: PRĄD → PALIWO/AGREGATY → INFRASTRUKTURA → PLACÓWKI → LUDZIE. Krawędzie podpisane terminem, węzły ✗ / ✓ / ?. Obok macierz „kto od kogo zależy”, pod spodem zdanie „Jeśli stacja Orlik nie ruszy: …” | P3 #107 |
| F4 | **Mapa gminy** | schemat SVG z placówkami (`x, y`), drogami (D-12 przekreślona), trasami z planu i placówkami bez danych wyszarzonymi („mapa niewiedzy”) | P3 #107 |
| F5 | **Plan i trasy** | karta decyzji (CO / DLACZEGO / JEŚLI NIC / ZAŁOŻENIA / ŹRÓDŁA) i karty tras do druku dla kierowców i patroli | P3 #107 |

Zasady wyglądu bierzemy z raportu UI (§5) i #67:

- kolor tylko dla stanów nienormalnych, zawsze razem z kształtem i słowem;
- przy każdej liczbie źródło i wiek;
- „?” zamiast 0;
- godziny zegarowe z zakresem;
- układ mieści się na 1366×768;
- bez żargonu.

Mapa i graf **nigdy nie są ekranem głównym**.

### 6.4. W Air (rozmowa) — M3

Nowe narzędzia gminy (najwyżej 4, bo mały model gorzej wybiera z długiej listy):

| Narzędzie | Pytanie operatora | Zgoda |
|---|---|---|
| `situation_overview` | „Co jest teraz najpilniejsze w gminie?”, „Czego nie wiemy?” | — |
| `impact_analysis(placowka)` | „Co się stanie, jeśli stacja uzdatniania nie dostanie prądu?” | — |
| `propose_operational_plan` | „Zaproponuj plan dla całej gminy” (dopasowanie + trasy) | — |
| `approve_plan` [JEST, uogólnić] | „Zatwierdzam” | `request_permission` |

Przed włączeniem do demo: pomiar `scripts/bench_cpu.py` z nowymi pytaniami i jedną pułapką („Ile wolnych łóżek ma szpital?” → „?”).

---

## 7. Demo v2 (dokładka do demo MVP, ok. 1:30)

Demo MVP (3 min, `docs/demo.md`) zostaje bez zmian. v2 zastępuje slajd „co dalej” działającym pokazem:

| Czas | Gdzie | Co | Co widać |
|---|---|---|---|
| 0:00–0:15 | narrator | „Sierpień 2017: po nawałnicy NIK pisze, że pełne raporty dotarły po sześciu dniach. U nas: 9 placówek i 3 służby, pakiety przyniósł patrol.” `golab import` paczki pakietów | 8 pakietów, podpisy sprawdzone |
| 0:15–0:35 | panel F1 | ekran TERAZ | kolejka: Orlik → SUW-1 → szpital → apteka → ? DPS |
| 0:35–0:55 | Air | „Co się stanie, jeśli stacja uzdatniania nie dostanie prądu?” | 800 osób, apteka i punkt pomocy bez wody od 12:40, z cytatami |
| 0:55–1:15 | Air | „Zaproponuj plan dla całej gminy.” → okno zgody → Zatwierdź | przydziały, trasa OSP objazdem D-7, agregat OSP 12 kW odrzucony z powodem |
| 1:15–1:30 | panel F4 / F3 | mapa z trasami i tablica połączeń | patrol KPP-1 jedzie do DPS i wodociągu po brakujące pakiety |

Zdanie na koniec: „W 2017 raporty szły sześć dni. Tu obraz sieci jest po imporcie pakietów, każda liczba ma źródło, a każdą decyzję zatwierdza człowiek.”

---

## 8. Co się NIE zmienia

- Dane, złota prawda, testy i skrypt demo MVP. v2 ma własne miejsca: `data/gmina_v2/`, `tests/scenarios/test_gmina_v2.py` i osobną bazę węzła.
- Kontrakt `Event`, format pakietu `.golab`, podpisy i szyfrowanie.
- Zasady: rachunki w kodzie, źródło przy każdej liczbie, biała lista w kodzie, zgoda człowieka, zero sieci w runtime.
- Pułapka `AGR-SZPITAL` w benchu.
- `pyproject.toml` i `uv.lock` (bez nowych zależności).

---

## 9. Podział i kolejność

### 9.1. Zasady (main działa przez cały czas)

1. **Każde zadanie v2 czeka na otwarte issues techniczne swojego właściciela** (bez #16–#19 i #53, które trwają do końca). Blokada to etykieta `zablokowane` i relacja „blocked by” na GitHubie. Zdejmuje ją właściciel, gdy blokery się zamkną.
2. **Przed każdym merge:**
   - `git fetch` i rebase na świeżym `main`;
   - pełne `uv run pytest` zielone na tym rebase;
   - liczby MVP bez zmian (3,75 / 5 / 6 h, 192 l, `tests/scenarios/test_fuel_unlock.py`).
3. **Kod v2 nie zmienia zachowania MVP.** Nowe funkcje są w nowych plikach albo za nowymi argumentami. Dane v2 tylko w `data/gmina_v2/`. Nowe narzędzia w Air pojawiają się dopiero po zielonym benchu (M3).
4. **Każde zadanie ma testy na małych danych testowych (fixtures)** i nie czeka na dane Piotrka (P1). Integracja z P1 to osobny, ostatni krok w każdym zadaniu.
5. Zmiana formatu z §3 albo §10 → wpis na tablicy #1 i oznaczenie osób, których dotyczy.

### 9.2. Kto co robi (~6–7 h na osobę)

| Id | Zadanie | Właściciel | Gdzie | Zależy od (v2) |
|---|---|---|---|---|
| D0 #92 | Opis v2 w `docs/wersja_v2.md` (zatwierdza Piotrek) | Tomek | `docs/` | — |
| **T1** #93 | Import karty placówki i rejestru gminy (placówki, zależności, drogi) | Tomek | `ingest/` | — |
| **T2** #94 | `forecast_stock`: prognoza dowolnego zasobu, godzina zegarowa z zakresem | Tomek | `planning/` | — |
| **T3** #95 | Graf zależności, `impact_analysis`, „co jeśli”, „co odblokowuje najwięcej” | Tomek | `planning/` | T1, T2 |
| **T4** #96 | `situation_overview` (kolejka) i `situation_snapshot` (JSON dla panelu i CLI) | Tomek | `planning/` | T3 #95 |
| T5 #97 | Meldunki służb (arkusz „Meldunki”, kanał, wiarygodność, łączenie kanałów); **implementacja na koniec** | Tomek | `ingest/` | T1 #93 |
| **S1** #98 | Profile `apteka`, `sklep`, `wodociag`, `firma_sprzet`, `rolnik`, rozszerzony `dps`; `FOREIGN_ALLOWED` z profilu | Stasiek | `config/profiles/`, `profiles/`, `sync/` | — |
| **S2** #99 | Oferty i potrzeby w pakietach: `compute_offer` (rezerwa właściciela), podgląd i eksport | Stasiek | `profiles/`, `sync/` | S1 #98 |
| **S3** #100 | `find_blind_spots`: rejestr oczekiwanych źródeł, progi osobne dla subjectów, stan „nigdy” | Stasiek | `events/` | T1 #93 |
| **S4** #101 | Ewidencja wydań dowolnego zasobu (`dispatch`/`delivery` wg planu operacyjnego) i `golab status` | Stasiek | `events/`, `sync/cli.py` | T4, M3 |
| **M1** #102 | `match_resources`: zachłanne dopasowanie z twardymi ograniczeniami i powodami odrzuceń | Michał | `logistics/` (nowy) | T2, S2 |
| **M2** #103 | `plan_routes`: Dijkstra po drogach, przegląd kolejności, karty tras, trasa patrolu | Michał | `logistics/` | T1 #93 |
| **M3** #104 | Plan operacyjny (`propose`/`approve`, `request_permission`) i 4 narzędzia w Air, bench | Michał | `logistics/`, `acp/`, `scripts/bench_cpu.py` (za zgodą Piotrka) | M1, M2, T4 |
| **P1** #105 | Dane `data/gmina_v2/` z generatorem, złotą prawdą i `docs/dane.md` (z prawdziwym zdarzeniem jako źródłem) | Piotrek | `data/`, `scripts/`, `docs/` | — |
| **P2** #106 | Panel statyczny: `golab panel`, F1 TERAZ i F2 tablica placówek | Piotrek | `panel/` (nowy) | P1 (+ T4 do integracji) |
| **P3** #107 | Panel: F3 tablica połączeń, F4 mapa gminy, F5 karty planu i tras, druk A4 | Piotrek | `panel/` | P1 (+ T4, M2 do integracji) |
| **P4** #108 | Test scenariusza v2 bez LLM, demo v2 w `docs/demo.md`, slajd z prawdziwym zdarzeniem | Piotrek | `tests/scenarios/`, `docs/` | T4, M3, S4, P2, P3 |

**Ścieżka krytyczna:** T1 → T3 → T4 → M3 → P4. Michał dochodzi do niej z najdłuższą listą własnych otwartych issues, więc M1 i M2 można pisać i testować na fixtures, zanim T4 będzie gotowe.

### 9.3. Linia cięcia

- **Do ~02:00:** T1–T4, S1, S3, P1. Wtedy v2 jest już pokazywalne w `golab status` i przez `impact_analysis`.
- **Do ~07:00:** M1–M3, S2, S4. Plan dla całej gminy w Air.
- **Do ~10:30:** P2–P4. Panel i próby demo.
- Jeśli o 07:00 M3 nie działa, demo v2 pokazuje kolejkę, analizę skutków i panel (bez zatwierdzania planu w Air). T5 wypada pierwsze.

---

## 10. Kontrakty między zadaniami

### 10.1. Formaty plików

Formaty z §3.1 i §3.2. Właściciel formatu to P1 (dane), a T1 musi je czytać. Zmianę ogłaszamy na tablicy #1.

### 10.2. `situation_snapshot` (T4 → P2, P3, S4)

Przykład skrócony. Wartości są ilustracyjne, a pola obowiązujące. Godziny w ISO 8601, czasy trwania w minutach.

```json
{
  "teraz": "2026-12-06T08:15:00+01:00",
  "swiezosc": [{"node": "stacja-orlik", "wiek_min": 45, "stan": "ok"},
               {"node": "dps-lesna", "wiek_min": 420, "stan": "stare"},
               {"node": "kpp", "wiek_min": null, "stan": "nigdy"}],
  "kolejka": [{"poziom": "PILNE", "czynnosc": "Uruchom dystrybutor na stacji Orlik",
               "termin_min": "…T10:37", "termin_max": "…T12:11", "skutek": "bez tego nie zatankujesz 4 agregatów",
               "klasa": "B", "ludzie": 1240, "odblokowuje": ["AGR-P3", "AGR-SZTAB", "AGR-DPS", "AGR-SZP-POW"],
               "zrodla": ["ev:3f2a9c1e"], "akcja": "otworz_plan"}],
  "placowki": [{"id": "wodociag", "nazwa": "Wodociąg gminny", "typ": "wodociag", "x": 120, "y": 80,
                "klasa": "B", "ludzie": 2000, "ludzie_lezacy": 0, "stan": "nie_dziala",
                "najwczesniej_min": "…T12:40", "najwczesniej_max": "…T14:10",
                "przyczyna": ["prąd ✗", "SUW-1", "Z1"], "wiek_min": 45, "zrodla": ["ev:…"]}],
  "zaleznosci": [{"od": "SUW-1", "do": "Z1", "rodzaj": "woda", "bufor_h": 6, "stan": "nie_dziala", "termin_min": "…"}],
  "drogi": [{"od": "W3", "do": "W7", "odcinek": "D-12", "czas_min": 12, "stan": "zablokowana", "zrodla": ["ev:…"]}],
  "niewiedza": [{"node": "dps-lesna", "ostatni": "…T01:15", "wiek_h": 7.0, "akcja": "patrol KPP-1 (wraca 11:00)"}],
  "plan": {"id": "PLAN-…", "status": "proposed",
           "przydzialy": [{"potrzeba": "SUW-1 ≥ 25 kW", "zasob": "agregat 30 kW (budowlana-polna)", "przyjazd": "…T09:40"}],
           "niezaspokojone": [{"potrzeba": "…", "powod": "agregat OSP 12 kW < 25 kW"}],
           "ostrzezenia": ["agregat firmy dostępny do 16:00"]},
  "trasy": [{"pojazd": "OSP-1", "przystanki": [{"node": "stacja-orlik", "przyjazd": "…", "zapas_min": 95, "co": "pobierz 300 l ON"},
                                                {"node": "szpital-pow", "przyjazd": "…", "zapas_min": 70, "co": "zostaw 300 l ON"}]}]
}
```

Klucze `plan` i `trasy` są puste (`null` / `[]`), dopóki M1–M3 nie są gotowe. Panel ma to obsłużyć napisem „plan nie został jeszcze policzony”, a nie błędem.

---

## 11. Ryzyka

| Ryzyko | Co robimy |
|---|---|
| Brak czasu, v2 zjada próby demo MVP | MVP ma pierwszeństwo; v2 w osobnych plikach; linia cięcia o 07:00 |
| Blokady per osoba opóźnią start (Michał ma najwięcej otwartych issues) | fixtures zamiast czekania na dane; M1/M2 niezależne od T4 do etapu integracji |
| Mały model gubi się przy większej liczbie narzędzi | najwyżej 4 nowe; bench przed włączeniem; panel działa bez modelu |
| Za dużo liczb na ekranie | kolejka ≤ 7 pozycji, reszta zwinięta; test 5 sekund |
| Graf „wygląda mądrze”, ale ma złe dane | każda krawędź i bufor ma źródło w `zaleznosci.xlsx` (plik i wiersz); brak = „?” |
| Jury: „czy to prawdziwy problem?” | §2.1: NIK i prasa lokalna, cytaty dosłowne; jasno mówimy, co jest syntetyczne |
| Jury: „czy firmy i szpital to udostępnią?” | tylko dobrowolnie i na podstawie porozumień; z placówki wychodzi oferta, nie magazyn; biała lista w kodzie |

---

## 12. Podjęte decyzje

| Decyzja | Kto |
|---|---|
| Pełny zakres: 9 placówek + 3 służby | Tomek |
| Służby to dane uzupełniające: proste wiersze w demo, pełne meldunki (T5) na koniec, waga w kolejce bez zmian | Tomek |
| Dopasowanie, trasy i mapa wchodzą do demo | Tomek |
| Panel i całe UI robi Piotrek; propozycja na start: statyczny HTML | Tomek |
| Bez NetworkX i OR-Tools (niepotrzebne, więc bez issue) | Tomek |
| Podział zadań jak w §9.2, w tym nowy folder `logistics/` dla Michała | Michał (lider) |
| Blokady per osoba; main ma działać przez cały czas; bez CI, zasady w każdym issue | Tomek |
| Scenariusz oparty na nawałnicy z sierpnia 2017 | Tomek |
| Opis v2 w `docs/wersja_v2.md` wstawia Tomek, zatwierdza Piotrek | Tomek |
| Jedna wspólna tablica #1 dla MVP i v2 | Tomek |
