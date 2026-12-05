# Gołąb: sieć bez sieci

**Koncepcja zintegrowana – Gołąb | BEST Hacking League 2026**

> Gołąb to rozproszony, wieloagentowy system zarządzania lokalnymi zasobami dla gminy, małych przedsiębiorstw i placówek. Czyta dokumenty, arkusze, notatki głosowe oraz eksporty istniejących systemów, identyfikuje potrzeby i rzeczywiście dostępne zasoby, a następnie pomaga gminie zaplanować ich wykorzystanie. Działa bez chmury i bez stałego połączenia pomiędzy uczestnikami. Przedsiębiorstwa zachowują kontrolę nad danymi i własnymi rezerwami, a sztab kryzysowy zatwierdza plan działania.

**Pitch:** „Nie budujemy kolejnego magazynu kryzysowego. Zamieniamy potencjał lokalnej gospodarki w rozproszoną rezerwę kryzysową gminy, która działa nawet wtedy, gdy znika sieć.”

**Wyróżniki:** lokalni agenci o odrębnych kompetencjach, różne modele AI dobierane do zadań i sprzętu, asynchroniczne negocjowanie zasobów, matematyczna optymalizacja dostaw, przewidywanie efektu domina oraz bezpieczna wymiana pakietów bez stałej sieci.

Dokument opisuje projekt i plan implementacji, nie gotowy ani przetestowany produkt. Scenariusze, liczby i metryki docelowe są przykładowe, o ile nie podano inaczej.

## 1. Problem

Gmina korzysta z istniejących struktur zarządzania kryzysowego i kanałów komunikacji ze służbami oraz instytucjami. Ich dostępność i skuteczność zależą od lokalnej organizacji, infrastruktury i rodzaju awarii. Gołąb ich nie zastępuje.

Hipotezą projektu jest niepełna lub nieaktualna wiedza gminy o potencjale małych podmiotów, od których w kryzysie zależy życie i zdrowie mieszkańców:

- prywatnego DPS-u, w którym agregat ma paliwa na 6 godzin, a czterech mieszkańców jest leżących;
- małego wodociągu, który stracił podgląd na pompownie, bo odczyty szły przez moduły GSM, a stacje bazowe telefonii padły;
- wiejskiej stacji paliw, która ma 8000 litrów oleju napędowego, ale dystrybutor bez prądu nie działa;
- rolnika z beczkowozem, który stoi 3 km od DPS-u, ale nikt o tym nie wie.

Wymiana danych tych placówek może być ograniczona już w zwykłych warunkach. Przy rozległym blackoucie i utracie telefonii oraz internetu gmina może stracić możliwość aktualizowania informacji o potrzebach i zasobach.

Informacji nie brakuje. Leżą w zeszytach, Excelach i starych programach. Brakuje sposobu, żeby dotarły do gminy i z powrotem.

Woda, paliwo, agregaty, beczkowozy i miejsca opieki są rozproszone pomiędzy niezależnymi właścicielami. Bez aktualnej ewidencji, potwierdzania dostępności i koordynacji gmina może dowiedzieć się o nich za późno. Skala problemu wymaga potwierdzenia w rozmowach z gminami i przedsiębiorcami.

## 2. Grupa odbiorcza

**Klient:** gmina i jej osoby odpowiedzialne za ochronę ludności oraz zarządzanie kryzysowe, w tym gminne centrum zarządzania kryzysowego, jeżeli zostało utworzone. Uczestnictwo firm, finansowanie węzłów i zasady udostępniania zasobów wymagają uzgodnień organizacyjnych i prawnych; Gołąb nie tworzy samodzielnie prawa do dysponowania prywatnym majątkiem.

**Co gmina już ma, a czego nie ma:**

| Źródło | Czy gmina dziś ma dane | Rola Gołębia |
|---|---|---|
| Policja, SAR, szpital | Zależnie od istniejących kanałów i procedur | Nie zastępujemy tych kanałów. Operator gminy może wprowadzić ich meldunki do Gołębia, żeby wszystko było na jednym obrazie. |
| Małe jednostki (lista niżej) | Potencjalnie niepełne lub nieaktualne | Gołąb jest instalowany w każdej z nich i to jest główna część projektu. |

**Uczestnicy sieci:** małe placówki i firmy z terenu gminy. W każdej z nich działa węzeł Gołębia.

| Placówka | Czego potrzebuje (ryzyko) | Co może dać (zasób) |
|---|---|---|
| Mały wodociąg, zakład komunalny | prądu do pomp, paliwa do agregatu | stan sieci wodnej, prognoza, kiedy zabraknie wody |
| Prywatny DPS, rodzinny dom opieki | wody, prądu, leków, ewakuacji osób leżących | wolne miejsca |
| Apteka | prądu do lodówki | insulina i inne leki |
| Stacja paliw | prądu do dystrybutora | paliwo |
| Sklep, hurtownia | prądu do chłodni | żywność, woda butelkowana |
| Rolnik, firma transportowa | — | ciągnik, beczkowóz, agregat |

| Firma budowlana | paliwa, części, personelu | koparki, pompy, agregaty, narzędzia |
| Piekarnia, restauracja | prądu, wody, surowców | produkcja pieczywa, posiłki, kuchnie |
| Warsztat samochodowy | prądu, części | naprawy, narzędzia, kompresory |
| Hotel, pensjonat | wody, prądu | noclegi, zaplecze sanitarne |
| Firma elektroniczna | zasilania | akumulatory, zasilacze, urządzenia komunikacyjne |
| Firma dronowa | ładowania, personelu | rozpoznanie, transport i przekaźniki, jeśli dopuszczalne |
| Firma ochroniarska | łączności, paliwa | personel, pojazdy i radiotelefony |

Każdy podmiot może jednocześnie potrzebować pomocy i oferować zasoby. System ewidencjonuje również usługi, kompetencje, wolne moce produkcyjne, kierowców, pojazdy i dostępność czasową. Zadaniem gminy jest koordynacja, a nie przejmowanie kontroli nad majątkiem firm.

## 3. Dlaczego dziś się nie wymieniają i co z tym robimy

| Bariera | Odpowiedź Gołębia |
|---|---|
| **Nie mają systemów.** Mają papier, Excela albo stare oprogramowanie. | Agent czyta to, co już jest: arkusz, eksport CSV, zdjęcie zeszytu, notatkę głosową. Placówka nie zmienia sposobu pracy. |
| **Nie chcą pokazywać danych firmy** (ceny, obroty, klienci, mieszkańcy). | Z placówki wychodzi tylko zakres pól ustalony w profilu placówki. Pilnuje tego kod, nie model. Właściciel widzi pakiet przed wysłaniem i go zatwierdza. |
| **Nie mają ludzi od IT.** | Węzeł może działać na istniejącym laptopie lub na urządzeniu udostępnionym przez gminę, z odpowiednim zasilaniem awaryjnym. Obsługa to pytania zadawane zwykłym językiem. |
| **Nie mają z tego korzyści.** | Dostają informacje z powrotem: przewidywany termin dostawy, dostępne zasoby, ostrzeżenia i możliwość zgłoszenia własnych potrzeb. Zachowują minimalne rezerwy i uzgadniają warunki współpracy. |

## 4. Rozwiązanie

- **Gołąb w każdej małej jednostce:** laptop lub mini PC z zasilaniem awaryjnym, własny albo udostępniony na podstawie porozumienia z gminą, zainstalowany zawczasu. Zamienia dane jednostki na zdarzenia, filtruje je według profilu i przygotowuje pakiet do wysłania.
- **Węzeł gminy, czyli ośrodek kryzysowy:** ten sam silnik z wyspecjalizowanymi agentami i najpełniejszym dostępnym, lecz niekoniecznie aktualnym obrazem sytuacji. Łączy dane z małych jednostek z meldunkami od policji, SAR i szpitala, łączy duplikaty, liczy skutki awarii po mapie zależności, dopasowuje potrzeby do zasobów i proponuje plan.
- **Przesył:** między węzłami nie ma stałej łączności. Pakiety przenoszą ludzie: strażak z OSP, kierowca beczkowozu, pracownik gminy, kurier na rowerze. Kanałem jest pendrive, kod QR na ekranie albo lokalne Wi-Fi, jeśli akurat działa.
- **Powrót informacji:** gmina odsyła do placówek pakiety z tym, co ich dotyczy, oraz ogłoszenia dla mieszkańców do wydrukowania.

### Zasoby, którymi gmina ma zarządzać

Celem jest koordynacja zasobów własnych gminy i dobrowolnie udostępnionego potencjału lokalnych podmiotów:

| Zasób | Gdzie jest dziś | Co gmina z nim robi dzięki Gołębiowi |
|---|---|---|
| Woda | małe wodociągi, sklepy (butelkowana), beczkowozy rolników | wie, gdzie i kiedy jej zabraknie, kieruje beczkowozy |
| Paliwo | stacje paliw, firmy transportowe | wie, ile go jest i komu się kończy, ustala kolejność dostaw do agregatów |
| Agregaty i prąd | firmy, rolnicy, zakłady komunalne | przydziela je tam, gdzie od prądu zależy życie (DPS, pompownie) |
| Transport | rolnicy, firmy transportowe | ma listę pojazdów i układa trasy |
| Miejsca dla osób leżących i wymagających opieki | prywatne DPS-y, domy opieki | wie, kogo trzeba ewakuować i dokąd |
| Leki wymagające chłodzenia | apteki | wie, co trzeba przewieźć do działającej chłodni |

| Żywność i środki higieny | sklepy, hurtownie, piekarnie, restauracje | organizuje dostawy i uruchamia lokalną produkcję |
| Maszyny, pompy i naprawy | firmy budowlane, warsztaty | dopasowuje sprzęt oraz kompetencje do awarii |
| Personel i usługi | firmy transportowe, usługowe, wolontariusze | dopasowuje dostępność i kwalifikacje do zadań |
| Łączność i energia | firmy elektroniczne, OSP, operatorzy dronów | planuje przekaźniki, ładowanie i zasilanie awaryjne |
| Noclegi | hotele, szkoły, placówki | identyfikuje dostępne miejsca i warunki przyjęcia |

Leki, paliwa, ewakuacja i specjalistyczny sprzęt wymagają właściwych procedur, kwalifikacji i potwierdzenia przez uprawniony personel.

Zarządzanie oznacza tu cztery rzeczy: wiedzieć, ile zasobu jest i gdzie; wiedzieć, komu i kiedy go zabraknie; przydzielić go według priorytetów; dać znać jednostkom, co i kiedy dostaną. Ostatnie słowo przy każdym przydziale ma operator gminy.

### 4.1. Dwa tryby działania

| Przed kryzysem – przygotowanie | Podczas kryzysu – koordynacja |
|---|---|
| Rejestracja i aktualizacja zasobów, usług, kompetencji i mocy produkcyjnych | Import meldunków oraz aktualizacja dostępności |
| Określenie minimalnych rezerw i warunków współpracy | Asynchroniczne zapytania, oferty i potwierdzenia |
| Mapa zależności infrastruktury i okresowe ćwiczenia | Prognozowanie niedoborów i awarii kaskadowych |
| Symulacja 24, 48 i 72 godzin blackoutu | Optymalizacja przydziałów i transportu |
| Identyfikacja braków, plan zakupów i porozumień | Ewidencja wydania, dostawy, zwrotu i rozliczenia |

Pytanie testowe gminy: „Czy utrzymamy wodociągi, domy opieki i punkty pomocy przez 72 godziny bez prądu, wykorzystując nasze zasoby i potwierdzone deklaracje firm?”. Symulator wskazuje brakujące zasoby, przedziały niepewności i zależności. Poza kryzysem możliwy jest dobrowolny katalog współdzielenia sprzętu między firmami i gminami, wyszukiwanie wykonawców oraz planowanie wspólnych ćwiczeń. To rozszerzenie biznesowe, nie część obowiązkowego MVP.

### 4.2. Korzyści i sposób wdrożenia

- Gmina: mniej ręcznego telefonowania, lepsza ewidencja i możliwość testowania gotowości przed zdarzeniem.
- Przedsiębiorstwa: kontrola nad udostępnianiem, ochrona ciągłości działalności, możliwość otrzymania pomocy i koordynacji usług.
- Mieszkańcy: czytelne, zatwierdzone komunikaty, sprawniejsze dostawy i lepsze rozpoznanie obszarów bez meldunków.
- Pilotaż: jedna gmina, kilka firm i placówek; uzgodnienie profili danych, osób uprawnionych, zasad rozliczeń, ćwiczenia offline i ocena wyników. Model zakupu/licencji, finansowania sprzętu oraz odpowiedzialności pozostaje do weryfikacji.

## 5. Założenia

1. **Zero sieci zewnętrznej.** Model językowy, embeddingi, rozpoznawanie mowy, odczyt zdjęć i mapa działają lokalnie.
2. **Brak stałej łączności między węzłami.** Synchronizacja jest okazjonalna i może trwać godziny. Każdy węzeł działa w pełni sam, a gmina ma po prostu najpełniejszy obraz.
3. **Kanał przesyłu jest wymienny.** Jeden format pakietu, wiele sposobów przesyłu (LAN, plik, QR).
4. **Surowe dane nigdy nie są nadpisywane.** Zgłoszenia to niezmienne zdarzenia, a łączenie danych to suma zbiorów. Agent nie edytuje plików placówki, tylko je czyta.
5. **Z placówki wychodzi tylko to, na co się zgodziła.** Biała lista pól w profilu placówki, egzekwowana w kodzie, i zgoda właściciela na każdy pakiet.
6. **Rachunki robi kod, nie LLM.** Prognozy zużycia, czas do wyczerpania zasobu, przejście po mapie zależności, dopasowanie zasobów, wektory wiedzy, pakiety i podpisy są deterministyczne. LLM czyta niechlujne źródła, łączy zgłoszenia, tłumaczy plan i pisze komunikaty.
7. **Każdy fakt ma źródło.** Odpowiedź bez wskazania zdarzenia i pliku źródłowego jest odrzucana przez walidator.
8. **Decyzje podejmuje człowiek** przez `session/request_permission` w ACP: wysłanie pakietu z placówki, plan dla gminy, rozstrzygnięcie sprzeczności.
9. **Operator pracuje w JetBrains Air** przez ACP po stdio. Dashboard jest dodatkowym widokiem tego samego silnika.
10. **Ciągłość działania firm jest ograniczeniem optymalizacji.** Własne rezerwy, zobowiązania, dostępność sprzętu i warunki właściciela nie mogą być dowolnie pomijane przez solver.
11. **Agenci mają rozdzielone kompetencje.** Różne konteksty, narzędzia i uprawnienia; model dobierany do roli i sprzętu. Nie każdy agent wymaga osobnego LLM.
12. **Brak danych nie oznacza braku potrzeb ani dostępności.** Zasoby niepotwierdzone nie mogą być traktowane jako gwarantowane, a plan warunkowy musi wyraźnie wskazywać niepewność.

## 6. Architektura

```
  Placówki (mały model)                        Gmina
 ┌──────────────────────┐                ┌──────────────────────────┐
 │ DPS                  │   pakiet .golab │ obraz sytuacji           │
 │  notatka głosowa ────┼──── pendrive ──▶│ mapa zależności          │
 │ Stacja paliw         │      / QR       │ dopasowanie zasobów      │
 │  Excel ze stanami ───┼────────────────▶│ plan + zgoda operatora   │
 │ Wodociąg             │                 │                          │
 │  eksport SCADA, ─────┼────────────────▶│                          │
 │  zdjęcie dziennika   │◀──── pakiety ───┤ komunikaty dla placówek  │
 └──────────────────────┘     zwrotne     │ ogłoszenia do druku      │
                                          └──────────────────────────┘
```

Każdy węzeł używa wspólnego silnika i protokołu, ale posiada odrębny profil, lokalną bazę i zestaw agentów. Stack:

- Python, SDK do ACP, serwer ACP po stdio z konfiguracją w `~/.jetbrains/acp.json`;
- Ollama z lokalnym modelem;
- SQLite jako dziennik zdarzeń;
- serwery MCP wpięte w `acp.json`: Office (`openpyxl`, `python-docx`, praca na plikach bez uruchamiania Office'a) i mowa (whisper.cpp);
- FastAPI dla synchronizacji przez LAN i dla dashboardu.

### 6.1. Heterogeniczny system wieloagentowy

| Agent | Miejsce | Kompetencje i narzędzia |
|---|---|---|
| Business / Facility Agent | przedsiębiorstwo lub placówka | import danych, lokalna ewidencja, prognoza własnych potrzeb, przygotowanie ofert i obsługa zapytań |
| Document Agent | węzeł lokalny | analiza dokumentów, obrazów i mowy, ekstrakcja danych ze wskazaniem źródła |
| Demand / Intelligence Agent | gmina | analiza meldunków, normalizacja jednostek, kategoryzacja potrzeb i duplikatów |
| Resource Agent | gmina | agregacja ofert, kontrola terminów, dostępności, rezerwacji i ograniczeń właścicieli |
| Infrastructure / Forecast Agent | gmina | prognozowanie zużycia, zależności, awarie kaskadowe, scenariusze 24–72 h |
| Allocation Agent | gmina | przygotowanie ograniczeń i wywołanie solvera OR-Tools; porównanie wariantów dystrybucji |
| Logistics Agent | gmina | trasy, pojazdy, ładowność, dostępność kierowców, harmonogram dostaw i obieg pakietów |
| Verification Agent | oba | sprawdzanie cytatów, jednostek, zgodności technicznej, sprzeczności, podwójnych rezerwacji i bezpieczeństwa |
| Blind Spot Agent | gmina | wykrywanie braku aktualnych danych, przygotowanie propozycji kontaktu, wizyt i rozpoznania |
| Knowledge / Procedure Agent | oba | lokalny RAG i cytowanie procedur, bez zastępowania decyzji uprawnionego personelu |
| Simulation Agent | gmina | porównanie konsekwencji wariantów działań i testy odporności |
| Communication / Synchronization Agent | oba | obsługa kolejki, wymiana pakietów, potwierdzenia i wykrywanie konfliktów |
| Municipality / Coordinator Agent | gmina | koordynacja wywołań, zestawienie rekomendacji i przedstawienie planu operatorowi |
| Model Router | oba | wybór lokalnego modelu według typu zadania, RAM, zasilania, opóźnienia i wymaganej jakości |

Role są logiczne. W MVP cztery wyspecjalizowane role gminy (Demand, Resource/Forecast, Allocation/Logistics, Verification) oraz koordynator mogą współdzielić jeden model i proces. Business Agent ma własny kontekst i dostęp jedynie do danych swojej firmy. Synchronizacja, solver, router i walidacja mogą być usługami deterministycznymi, a nie agentami LLM. Docelowo modele i procesy mogą być niezależne.

```
WĘZŁY FIRM / PLACÓWEK (odrębne lokalne dane)
  dokumenty -> Business Agent -> oferta / potrzeba -> filtr -> zgoda
                                 |
                podpisany pakiet .golab (LAN / USB / QR / kurier)
                                 |
GMINA                            v
  import -> Demand + Resource -> Forecast + Blind Spot
                       |                  |
                       +--> Allocation / Logistics (solver)
                                     |
                         Verification + Simulation
                                     |
                            Coordinator -> operator
                                     |
                       zatwierdzony plan / pakiety zwrotne
```

### 6.2. Warstwa wykonawcza

Pydantic do schematów i walidacji; OR-Tools do optymalizacji; NetworkX do grafu zależności i tras; lokalna mapa (np. Leaflet z zapisanymi wcześniej danymi); opcjonalny React jako dashboard; orkiestracja Python lub LangGraph. Wszystkie funkcje krytyczne działają lokalnie. Brak LLM nie wyłącza ewidencji, importu pakietów, formularzy ręcznych ani obliczeń.

Dashboard: mapa potrzeb, dostępnych ofert, miejsc odciętych informacyjnie, prognoz, harmonogramu i stanu dostaw; filtr według aktualności oraz widok decyzji oczekujących na zatwierdzenie. ACP pozostaje obowiązkowym interfejsem konkursowym.

## 7. Model danych

### Zdarzenie

Każda informacja to niezmienne zdarzenie ze wskazaniem źródła:

```json
{
  "id": "sha256(treść + node + ts)",
  "node": "dps-lesna",
  "seq": 23,
  "ts": "2026-12-05T09:42:00Z",
  "type": "need",
  "subject": "woda",
  "value": {"hours_left": 5},
  "people_at_risk": {"lezacy": 4, "razem": 38},
  "source": {"file": "notatka_0942.wav", "span": "00:12-00:19"},
  "author": "opiekunka zmianowa",
  "sig": "podpis węzła"
}
```

Typy zdarzeń:

| Typ | Znaczenie | Przykład |
|---|---|---|
| `status` | stan placówki | „pompownia P3 bez zasilania od 6:40” |
| `need` | potrzeba z terminem | „woda na 5 h, 4 osoby leżące” |
| `resource` | zasób do udostępnienia | „beczkowóz 5000 l, dostępny od 12:00” |
| `plan` | zatwierdzony plan gminy | „beczkowóz do DPS Leśna, wyjazd 11:00” |
| `notice` | komunikat dla placówki lub mieszkańców | „woda z beczkowozu przy szkole od 13:00” |
| `request` | zapytanie gminy o zasoby | „500 l ON do 15:00” |
| `offer` | deklaracja właściciela, warunkowa i czasowa | „400 l ON do 15:00, odbiór po potwierdzeniu” |
| `reserve_request` / `reservation` | prośba o rezerwację / potwierdzenie właściciela | „400 l z oferty X zarezerwowane do 14:30” |
| `decline` / `cancel` | odmowa lub anulowanie | „pojazd niesprawny” |
| `dispatch` / `delivery` / `return` | wydanie, dostarczenie lub zwrot | „400 l odebrano, 400 l dostarczono” |
| `correction` | korekta wcześniejszego zdarzenia | „poprzedni odczyt był błędny” |

- **Łączenie danych = suma zbiorów zdarzeń (G-Set CRDT).** Na poziomie surowych danych konflikty nie mogą się pojawić, a synchronizację można powtarzać bez skutków ubocznych.
- **Stan zasobu wynika z autoryzowanych zdarzeń właściciela**, uporządkowanych według sekwencji i korekt, oraz potwierdzonych rezerwacji i wydań. Czas zegara nie jest jedynym kryterium. Podpis potwierdza pochodzenie, nie prawdziwość danych.
- **Konflikty pojawiają się wyżej, w interpretacji.** Przykład: mieszkaniec zgłasza „nie ma wody na Leśnej”, a wodociąg sprzed 3 godzin podaje, że zbiornik jest pełny. Agent pokazuje oba źródła z wiekiem, a rozstrzyga operator.

### Profil placówki

Każdy typ placówki to plik z szablonem. Dodanie nowego typu (piekarnia, weterynarz, szkoła) to nowy plik, a nie nowy kod.

```yaml
typ: stacja_paliw
eksport:            # tylko te pola mogą opuścić placówkę
  - paliwo_on_litry
  - paliwo_pb_litry
  - dystrybutor_dziala
  - agregat
nigdy:              # odrzucane w kodzie, nawet jeśli model je wyciągnie
  - ceny
  - obroty
  - dane_klientow
zagrozenia:
  - brak_pradu_dystrybutor
zasoby:
  - paliwo
```

### Mapa zależności

Gmina trzyma w bazie, co od czego zależy:

```
pompownia P3 ──▶ zbiornik Z2 ──▶ osiedle Leśne ──▶ DPS Leśna (38 osób, 4 leżące)
                                              └──▶ szkoła nr 2 (punkt pomocy)
stacja paliw Orlik ──▶ agregat DPS Leśna
```

Gdy P3 traci prąd, kod przechodzi po grafie i liczy, kogo to dotknie i kiedy. LLM opisuje wynik i proponuje działania.

### 7.1. Zasoby, potrzeby i oferty

Minimalny schemat zasobu: `resource_id`, właściciel, kategoria, ilość/jednostka, parametry techniczne, stan sprawności, lokalizacja (w uzgodnionym zakresie), dostępność od/do, czas obserwacji, termin ważności i źródło. Dodatkowe pola lokalne: stan całkowity, rezerwa własna, zużycie, zobowiązania i warunki przekazania. Wysyłana jest wyłącznie zatwierdzona oferta, niekoniecznie cały stan magazynowy.

Potrzeba: `need_id`, odbiorca, kategoria, ilość/jednostka, parametry zgodności, termin, priorytet zatwierdzony przez operatora, źródło i świeżość. Dla sprzętu ewidencjonujemy konkretne egzemplarze; dla usług i produkcji także przepustowość, obsadę i przedziały czasu.

Przykładowa oferta (dane syntetyczne):

```json
{
  "type": "offer",
  "offer_id": "OF-001",
  "resource_id": "ON-STACJA-A",
  "owner": "stacja-a",
  "quantity": 400,
  "unit": "l",
  "valid_until": "2026-12-05T15:00:00Z",
  "status": "conditional",
  "conditions": ["potwierdzenie sprawności wydawania", "odbiór przez uprawnionego przewoźnika"],
  "source_event_ids": ["EV-102"]
}
```

W eksporcie obowiązuje ścisły schemat także dla pól zagnieżdżonych; identyfikatory źródeł, opisy i metadane nie mogą ujawniać danych klientów, pacjentów lub cen bez podstawy i zgody. W razie potrzeby źródło jest reprezentowane przez bezpieczny identyfikator i fragment zatwierdzony przez właściciela.

### 7.2. Negocjacje przy zerwanej łączności

1. Gmina tworzy zapytanie z ilością, parametrami i terminem.
2. Business Agent oblicza możliwą ofertę: `max(0, stan - rezerwa własna - wcześniejsze zobowiązania)`, uwzględniając przewidywane zużycie i rzeczywistą możliwość wydania.
3. Właściciel zatwierdza ofertę, a pakiet dociera do gminy dostępnym kanałem.
4. Gmina dopasowuje oferty solverem i zatwierdza propozycję rezerwacji.
5. Właściciel zasobu atomowo sprawdza aktualny stan, potwierdza rezerwację albo odmawia. Potwierdzenie wraca do gminy; dopiero wtedy zasób jest traktowany jako zarezerwowany. Rezerwacja ma termin ważności i unikalny identyfikator.
6. Wydanie, dostawa, zwrot, odmowa i anulowanie tworzą osobne zdarzenia. Gmina aktualizuje plan w razie utraty zasobu lub przekroczenia terminu.

Przykład: stacja ma 8000 l ON, rezerwę 2000 l oraz wcześniejsze zobowiązania 1500 l. Maksymalna ilość do zaoferowania wynosi 4500 l, o ile działa wydawanie paliwa i pozostałe warunki są spełnione. Agent nie wysyła pełnego stanu ani nie zatwierdza przekazania samodzielnie.

Jeżeli gmina potrzebuje 500 l, firma A może zaoferować 400 l po zachowaniu rezerwy na 48 h, a firma B 100 l i pojazd. Gmina otrzymuje plan łączony. W przypadku braku kontaktu plan pozostaje warunkowy; nie ma fikcyjnych potwierdzeń. W warunkach całkowitej izolacji nie można gwarantować globalnej spójności rezerwacji. Właściciel jest jedynym autorytetem potwierdzającym przydział własnego zasobu.

### 7.3. Optymalizacja dystrybucji

OR-Tools (np. CP-SAT dla zasobów dyskretnych, model przepływu/MILP dla ilości, VRP dla tras) otrzymuje zwalidowane potrzeby, oferty, terminy i parametry. Twarde ograniczenia: ilość potwierdzona, rezerwy własne, brak podwójnego przydziału, zgodność sprzętu, dostępność czasowa, ładowność, wymagania przewozu i uprawnienia. Nieznane dane nie są traktowane jak wartości zerowe.

Priorytety optymalizacji: najpierw minimalizacja niezaspokojonych potrzeb krytycznych według polityki zatwierdzonej przez gminę, następnie spóźnień i ryzyka przerwania działania dostawców, a dalej czasu przejazdu, kosztów i liczby kursów. Wagi można konfigurować, lecz nie mogą omijać ograniczeń bezpieczeństwa. Solver zwraca przydziały, niewypełnione potrzeby, przyczyny odrzucenia i status rozwiązania (optymalne / dopuszczalne / brak rozwiązania). LLM objaśnia wynik, nie wylicza go sam.

Przykład demonstracyjny:

| Potrzeba | Dostawca | Plan |
|---|---|---|
| Wodociągi: agregat min. 25 kW w 2 h | firma budowlana | agregat 30 kW po sprawdzeniu mocy, napięcia i przyłącza |
| DPS: agregat min. 6 kW w 4 h | warsztat | agregat 8 kW po weryfikacji technicznej |
| Szpital: 300 l ON w 5 h | stacja paliw | 300 z 500 l zaoferowanych, jeśli legalny i bezpieczny transport możliwy |
| Punkt pomocy: 500 l wody w 3 h | sklep + hurtownia | 300 + 200 l; 200 l pozostaje w ofercie hurtowni |
| Transport | firma transportowa | dwa busy, jeśli odpowiednie do ładunków i potwierdzone |

To wstępny plan na danych syntetycznych, nie dowód wykonalności ani zapewnienie bezpieczeństwa transportu.

### 7.4. Prognozowanie i symulacja decyzji

Czas do wyczerpania zasobu jest obliczany z zapasu użytecznego i tempa zużycia; przy niepewności raport zawiera zakres i założenia. Graf zależności określa, które usługi stracą działanie po awarii pompowni, agregatu lub telekomunikacji. Simulation Agent porównuje scenariusz bez interwencji z planami, np. skierowanie jedynego agregatu do wodociągów albo DPS-u. Model uwzględnia ograniczenia mocy, paliwa, terminy dostaw i rezerwy, a nie tylko samą obecność sprzętu.

Blind Spot Agent wskazuje podmioty, których meldunki są przeterminowane, oraz obszary narażone na awarię bez aktualnego potwierdzenia. Sztab może zlecić wizytę, kontakt radiowy, patrol lub rozpoznanie dronem, o ile jest ono legalne i wykonalne. Brak zgłoszeń nie jest równoznaczny z bezpieczeństwem.

## 8. Synchronizacja

1. Węzeł docelowy ma **wektor wiedzy**: dla każdego węzła najwyższy ciągły potwierdzony numer sekwencji oraz zakresy odebranych zdarzeń poza tym prefiksem (obsługa luk). Przykładowo `{gmina: 12, dps-lesna: 40, wodociag: 3}` opisuje tylko ciągłe prefiksy. Nie wolno pominąć zdarzenia o niższym numerze dostarczonego później.
2. Węzeł źródłowy pakuje tylko brakujące zdarzenia, i to wyłącznie pola z białej listy profilu.
3. Właściciel placówki widzi zawartość pakietu i go zatwierdza (`request_permission`).
4. Pakiet `.golab` to JSON skompresowany zstd, podpisany kluczem nadawcy i zaszyfrowany kluczem odbiorcy. Zgubiony pendrive nie ujawnia danych.
5. Węzeł docelowy weryfikuje podpis, dodaje zdarzenia i przelicza obraz sytuacji.

Gdy wektora odbiorcy nie da się pobrać (pendrive niesiony w ciemno), nadawca używa ostatniego znanego wektora, a w najgorszym razie pakuje wszystko. Suma zbiorów i tak usuwa duplikaty.

### Kanały przesyłu

| Kanał | Kiedy | Implementacja |
|---|---|---|
| LAN / HTTP | Działa Wi-Fi albo hotspot | Endpoint `/sync` w serwerze węzła |
| Plik (USB) | Kurier z pendrive'em | Eksport i import pliku `.golab` |
| QR na ekranie | Nic poza ludźmi i kamerą | Ponumerowane klatki QR w pętli, kamera drugiego laptopa zbiera brakujące |

Szacunek dla QR: jeśli 50 zdarzeń po kompresji zajmuje 10–15 KB, przy użytecznej pojemności około 1 KB na klatkę potrzeba co najmniej 10–15 klatek plus narzut. Rzeczywista pojemność, czas skanowania i skuteczność ponownego odczytu wymagają pomiaru.

### Zaufanie

Każdy węzeł ma parę kluczy wydaną przez gminę przy instalacji. Pakiety z nieznanego węzła agent odrzuca albo oznacza jako niezweryfikowane. To ogranicza ryzyko podszywania się i modyfikacji danych w drodze, ale nie gwarantuje prawdziwości meldunków. Potrzebne są procedury odwołania kluczy, bezpieczna obsługa plików, kontrola uprawnień, limity rozmiaru, izolacja parserów, wyłączenie autorun i kopie zapasowe. Podpis, szyfrowanie i identyfikator pakietu należy implementować przy użyciu sprawdzonych bibliotek kryptograficznych, a nie własnego algorytmu.

### 8.1. Praca przy fragmentacji sieci

W trybie normalnym działa synchronizacja po LAN, a przy braku stałego łącza stosujemy store-and-forward / DTN: plik, QR lub kurier. Pojazdy OSP, transportowe i docelowo drony mogą przenosić pakiety; opcjonalne kanały radiowe, LoRa i satelitarne wymagają odpowiedniego sprzętu, przepustowości i uprawnień. Drony mogą również wspierać transport lub rozpoznanie, lecz nie są wymagane w prototypie.

Węzły działają niezależnie, a po odzyskaniu kontaktu łączą dzienniki i wykrywają nieaktualne plany, rozbieżności stanów, sprzeczne meldunki i rezerwacje. G-Set usuwa duplikaty identycznych zdarzeń, ale nie rozstrzyga konfliktów biznesowych. Rezerwacje weryfikuje właściciel, a rozbieżności rozstrzyga operator. Kopia zapasowa węzła gminy umożliwia odtworzenie pracy; nie oznacza automatycznej ciągłości dowodzenia ani przekazania kompetencji.

## 9. Agent ACP: narzędzia

| Narzędzie | Gdzie | Co robi |
|---|---|---|
| `ingest_source` | placówka | Czyta Excela, CSV, zdjęcie zeszytu albo notatkę głosową i zamienia je na zdarzenia ze wskazaniem źródła (plik, wiersz, fragment nagrania) |
| `export_bundle(target)` | placówka, gmina | Pakuje to, czego odbiorca nie wie, przepuszcza przez białą listę i prosi o zgodę |
| `import_bundle` | wszędzie | Weryfikuje i wczytuje pakiet, przelicza obraz sytuacji |
| `find_duplicates` | gmina | Łączy zgłoszenia o tym samym: embeddingi, bliskość miejsca i czasu, potem potwierdzenie przez LLM |
| `impact_analysis(event)` | gmina | Przechodzi po mapie zależności i liczy, kogo dotknie awaria i za ile godzin |
| `match_resources` | gmina | Dopasowuje potrzeby do zasobów (solver, np. OR-Tools) i zwraca plan z uzasadnieniem |
| `situation_report(area)` | wszędzie | Raport z cytatami: źródło, placówka, wiek informacji, kto ją przyniósł |
| `dispatch_plan(route)` | gmina | Co kurier zabiera, do kogo i w jakiej kolejności |
| `write_notice` | gmina | Ogłoszenie dla mieszkańców w Wordzie do wydrukowania i wywieszenia |
| `resolve_conflict` | gmina | Pokazuje sprzeczne źródła i prosi operatora o decyzję |
| `compute_offer` | placówka | Liczy ilość możliwą do udostępnienia po zachowaniu rezerwy |
| `request_resource` / `confirm_reservation` | gmina / właściciel | Tworzy zapytanie lub potwierdza rezerwację po sprawdzeniu stanu i zgodzie |
| `forecast_stock` | oba | Oblicza czas do niedoboru z zakresem niepewności |
| `simulate_scenario` | gmina | Porównuje skutki scenariuszy i gotowość na 24–72 h |
| `find_blind_spots` | gmina | Identyfikuje nieaktualne meldunki i luki informacyjne |
| `validate_plan` | gmina | Weryfikuje ograniczenia solvera, potwierdzenia i źródła |
| `route_model` | oba | Dobiera model do roli i budżetu zasobów obliczeniowych |
| `record_delivery` | oba | Rejestruje wydanie, odbiór, zwrot lub anulowanie jako zdarzenie |

## 10. Ochrona przed halucynacjami

- Każde zdanie raportu wskazuje ID zdarzeń i plik źródłowy. Walidator odrzuca odpowiedzi bez źródeł.
- Każda informacja ma świeżość: „DPS Leśna, 3 h temu, przyniósł strażak OSP”.
- **Mapa niewiedzy:** agent mówi wprost, czego nie wie, np. „brak danych ze stacji paliw od 6 h”.
- Liczby (godziny do wyczerpania, litry, liczba osób) liczy kod, a LLM je tylko przytacza.
- Biała lista pól działa niezależnie od modelu. Sama nie zapewnia pełnej ochrony: walidujemy typy, pola zagnieżdżone, wartości tekstowe i metadane; operator widzi pakiet przed wysłaniem. Cytat nie wystarcza do dowodu poprawności – sprawdzamy wartości względem źródła i odrzucamy nieuzasadnione twierdzenia. Treść dokumentów traktujemy jako dane, a nie polecenia dla agenta.

## 11. Dopasowanie do kryteriów oceny

| Kryterium | Jak je spełniamy |
|---|---|
| **Innowacyjność (30%)** | Sieć odciętych węzłów, różne role i modele, negocjacje zasobów z ochroną firm, deterministyczna optymalizacja, mapa zależności, mapa niewiedzy, symulacja decyzji i kontrolowany eksport. |
| **Tematyka (20%)** | Brak sieci i telefonii, cyberatak, chaos informacyjny, licznik godzin do wyczerpania zasobu. Pełna praca offline. |
| **Praktyczność (20%)** | Małe modele, wspólne wagi i narzędzia deterministyczne. Mierzymy poprawność, tokeny/s, RAM, czas odpowiedzi, czas synchronizacji i pokrycie potrzeb; opcjonalnie energię na zadanie. |
| **Design w IDE (20%)** | Całe demo w Air: krótkie odpowiedzi, cytaty z plikiem i wierszem, podgląd zmian „przed i po”, zgoda przez `request_permission`. |
| **ACP i architektura (10%)** | ACP po stdio, `acp.json` z serwerami MCP, nowe typy placówek jako pliki profili. |

Wszystkie kierunki rozbudowy z treści zadania są w projekcie:

- **Czarna skrzynka:** dziennik każdego wywołania narzędzia, każdej zgody i każdej synchronizacji (kto, kiedy, którym kanałem, ile zdarzeń).
- **Odporność na halucynacje:** cytaty z plikiem i wierszem plus walidator.
- **Kopia zapasowa:** szyfrowana kopia lokalnego dziennika na kontrolowany nośnik, z testem przywrócenia. Pełna kopia zapasowa nie jest pakietem eksportowym: może zawierać dane nieprzeznaczone dla innych węzłów.
- **Multimedia i MCP:** whisper.cpp do notatek głosowych, lokalny model wizyjny do zdjęć zeszytów, MCP do Office w `acp.json`.
- **Kontrola operatora:** `request_permission` przy wysyłce pakietu, planie i sprzecznościach.

## 12. Modele AI i adaptacyjne zarządzanie obliczeniami

### Dobór do zadania

| Zadanie / agent | Kandydat | Rola |
|---|---|---|
| Business Agent, prosta ekstrakcja | Qwen3 1.7B, ewentualnie 0.6B po testach | normalizacja krótkich meldunków i ofert |
| Demand, dokumenty tekstowe, weryfikacja semantyczna | Qwen3 4B lub odpowiedni Bielik | ekstrakcja, klasyfikacja, wywołania narzędzi |
| Dokumenty obrazowe | Gemma 3 4B lub lokalny OCR/VLM | odczyt zdjęć, weryfikowany przez człowieka |
| Głos | Whisper.cpp | transkrypcja offline |
| Knowledge, duplikaty | BGE-M3 + lokalny RAG | embeddingi i wyszukiwanie źródeł |
| Municipality / Coordinator | Qwen3 8B lub przetestowany Bielik; opcjonalnie 14B | interpretacja wyników, koordynacja i raport |
| Forecast / Infrastructure | Python, NetworkX, modele statystyczne | obliczenia zużycia i propagacja skutków |
| Allocation / Logistics | OR-Tools, NetworkX | przydział i trasy |
| Verification, synchronizacja, eksport | Pydantic, reguły i kod | twarda walidacja, autoryzacja, bezpieczeństwo |

Modele to kandydaci, nie ostateczny wybór. Wymagania pamięci zależą od kwantyzacji, długości kontekstu, sprzętu i równoległości; sprawdzamy licencję i obsługę tool calling każdego wariantu. Bielik jest kandydatem ze względu na język polski, nie ze względu na deklarowaną z góry przewagę. Nie planujemy fine-tuningu podczas hackathonu.

### Model Router

| Tryb | Placówka | Gmina | Polityka |
|---|---|---|---|
| Normalny | 1.7–4B | 8B lub 14B, jeśli sprzęt pozwala | pełna analiza, opcjonalne multimodalne wejścia |
| Oszczędny | 1.7B | 4–8B | krótszy kontekst, sekwencyjne wywołania i mniej zadań pomocniczych |
| Awaryjny | 0.6–1.7B po testach lub formularz | mały model albo tryb ręczny | najważniejsze zadania, obliczenia deterministyczne, obowiązkowa weryfikacja niejednoznacznych meldunków |

Router bierze pod uwagę rodzaj danych, złożoność zadania, stan zasilania, RAM i oczekiwane opóźnienie. Nie obniża standardu bezpieczeństwa wraz z przejściem w tryb awaryjny. Jeśli model nie przechodzi walidacji, agent ponawia wywołanie w ograniczonym zakresie, eskaluje do lepszego lokalnego modelu lub przekazuje sprawę człowiekowi. Wagi współdzielą agenci korzystający z tego samego modelu; przy niewielkim RAM modele mogą być ładowane kolejno. Wstępnie: 8 GB RAM – jeden mały model; 16 GB – 4B lub 8B w zależności od pamięci i kontekstu; 32 GB – kilka małych modeli lub większy koordynator po pomiarach. Nie gwarantujemy płynności bez testu.

### Testy wyboru modeli

Na starcie ten sam zestaw polskich meldunków i dokumentów dla co najmniej dwóch konfiguracji; ocena poprawności pól, jednostek, JSON, wywołania narzędzia, liczby błędów oraz czasu i RAM. Porównujemy także jeden wspólny model z kilkoma wyspecjalizowanymi i mierzymy koszt przełączania. Pięć przypadków wystarczy na test dymny, ale nie na twierdzenie o przewadze modelu. MVP może działać na jednym LLM z odrębnymi rolami; drugi model i router stanowią rozszerzenie po uruchomieniu rdzenia.

## 13. Dane

- **BATADAL:** publiczny zbiór odczytów SCADA z sieci wodociągowej (poziomy zbiorników, praca pomp, odczyty co godzinę) z oznaczonymi okresami cyberataków. Źródło dla węzła wodociągu. Licencję trzeba sprawdzić przed użyciem.
- **`disaster-response-messages`** (Kaggle, z listy jury): zgłoszenia mieszkańców, częściowo przetłumaczone na polski i dopasowane do gminy.
- **Dane syntetyczne:** docelowo 20 przedsiębiorstw, 100 zasobów, 5 instytucji zgłaszających potrzeby, rezerwy firm, oferty i potwierdzenia, Excel stacji paliw, notatki głosowe i zdjęcia zeszytu z DPS-u, mapa zależności gminy, 50 meldunków z duplikatami i sprzecznościami. W dokumentacji oznaczone jako wygenerowane.
- **Metryki:** duplikaty i sprzeczności są oznaczone z góry, więc mierzymy skuteczność ich wykrywania w %. Do tego poprawność wyciągania pól ze źródeł, liczba wycieków pól spoza białej listy (cel: 0), czas od zdarzenia do planu, rozmiar pakietu i czas synchronizacji przez QR.

Opis zbioru danych jest wymagany w dokumentacji projektu.

### Metryki i sposób wykazania przewagi

| Metryka | Sposób pomiaru |
|---|---|
| Ekstrakcja danych i tool calling | poprawność pól, jednostek i skuteczność wywołań |
| Duplikaty / sprzeczności | precision, recall, zestaw oznaczony ręcznie |
| Czas pracy operatora | ten sam scenariusz ręcznie vs Gołąb |
| Dystrybucja | ilość i odsetek pokrytych potrzeb według priorytetu, terminowość |
| Ciągłość firm | liczba naruszeń rezerw własnych i wcześniejszych zobowiązań (cel 0) |
| Konflikty | liczba podwójnych rezerwacji wykrytych / niewykrytych |
| Prognoza | błąd czasu do niedoboru w symulatorze i wyprzedzenie ostrzeżenia |
| Prywatność | liczba nieuprawnionych pól i wartości w eksporcie (cel 0 w testach) |
| Offline | działanie po odłączeniu sieci, liczba wymaganych zapytań zewnętrznych (cel 0) |
| Synchronizacja | ponowny import, zmiana kolejności, luki, czas i wielkość pakietu |
| Model Router | czas, RAM, jakość i opcjonalnie energia dla konfiguracji jedno- i wielomodelowej |

Nie podajemy wyników przed wykonaniem testów. W dokumentacji zapisujemy konfigurację sprzętu, licencje i pochodzenie danych, oczekiwane odpowiedzi oraz rozbieżności.

## 14. Scenariusz demo (5 minut)

Wszystkie liczby i placówki demonstracyjne są syntetyczne. Minimalny zestaw: trzy węzły placówek (DPS, stacja paliw, wodociąg) i węzeł gminy; oferta rolnika może być przygotowana wcześniej jako pakiet testowy. Oddzielne instancje można uruchomić na jednym komputerze, jeśli brakuje laptopów, z wyraźnym oznaczeniem symulacji.

1. **0:00–0:30 – Problem.** Mapa gminy, brak aktualnych meldunków, lokalne zasoby niewidoczne dla operatora. Wyłączamy internet; pokazujemy odrębne instancje i dane.
2. **0:30–1:25 – Placówki.** DPS zgłasza zapotrzebowanie, wodociąg importuje odczyt awarii P3, stacja paliw importuje Excel z pełnym stanem i rezerwą. Business Agent liczy ofertę i pokazuje zatwierdzany pakiet bez cen, obrotów i klientów.
3. **1:25–2:10 – Sieć bez sieci.** Przenosimy pakiet plikowy do gminy; ponowny import nie tworzy duplikatu. QR tylko jeśli gotowy i przetestowany. Nieaktualna oferta otrzymuje ostrzeżenie.
4. **2:10–3:35 – Współpraca agentów w Air.** Demand porządkuje potrzeby, Forecast pokazuje efekt domina po awarii pompowni, Resource i Allocation wywołują solver z twardymi rezerwami firm, Verification odrzuca niepotwierdzony wariant. Coordinator przedstawia plan i źródła, operator zatwierdza zapytanie o rezerwację. Pokazujemy potwierdzenie właściciela (pakiet zwrotny lub przygotowany stan testowy) i dopiero wtedy status rezerwacji.
5. **3:35–4:20 – Powrót informacji.** Zatwierdzony plan i komunikat dla DPS-u, trasa OSP, lokalna czarna skrzynka. Jeśli czas pozwala, porównanie dwóch wariantów przydziału agregatu.
6. **4:20–5:00 – Metryki i wartość przed kryzysem.** Wyniki rzeczywiście wykonanych testów, krótka symulacja 72 h i prezentacja różnych modeli lub planu ich rozszerzenia. Jasno odróżniamy funkcje działające od docelowych.

## 15. Zakres na 24 godziny

| Priorytet | Co |
|---|---|
| **P0 – musi działać** | lokalny LLM i ACP po stdio w Air, tool calling, Business Agent i role gminne, Excel/CSV, SQLite, ścisłe profile, filtr i zgoda, pakiet plikowy import/eksport, źródła i świeżość, czarna skrzynka, `match_resources` z rezerwą własną, zatwierdzenie planu. Minimum trzy placówki + gmina, przynajmniej jeden przepływ od potrzeby do oferty i planu. |
| **P1 – powinno działać** | prosty przepływ zapytanie–oferta–potwierdzenie, `impact_analysis`, prognoza zapasów, mapa niewiedzy, porównanie wariantów, podpisy i szyfrowanie pakietów, drugi model, mapa/dashboard, `write_notice`, rozszerzony zestaw syntetyczny. |
| **P2 – jeśli zostanie czas** | QR, głos, zdjęcia zeszytu, dynamiczny Model Router, zaawansowane VRP, LAN, automatyczne kopie, test 72 h i rozbudowana symulacja konfliktów. |
| **Docelowe wdrożenie** | integracje rzeczywistych systemów magazynowych, SCADA, radio/LoRa, drony jako kurierzy lub rozpoznanie, wielogminna synchronizacja, formalne porozumienia, pełna obsługa rozliczeń i szersze współdzielenie zasobów. |

Uwaga: podpisy, szyfrowanie, bezpieczeństwo importu i potwierdzanie przydziałów są konieczne przed wykorzystaniem rzeczywistych danych; jeżeli zabraknie czasu na implementację, demo pozostaje wyłącznie symulacją na danych syntetycznych. Nie deklarujemy bezpiecznego wdrożenia na podstawie nieukończonych funkcji. P0 oznacza priorytet zespołu, a nie dodatkowe wymagania regulaminowe.

## 16. Role

| Rola | Zakres |
|---|---|
| Agent ACP | Serwer ACP po stdio, `acp.json`, pętla z narzędziami, Ollama, `request_permission`, czarna skrzynka |
| Dane i synchronizacja | Dziennik zdarzeń, profile placówek, biała lista, pakiety, podpisy i szyfrowanie, kanały plik i HTTP |
| Wejścia i gmina | MCP do Office, role agentów, model rezerw i ofert, mapa zależności, `impact_analysis`, solver `match_resources`, ogłoszenia |
| Dane, jakość, prezentacja | Scenariusz i dane syntetyczne, metryki, dokumentacja ze zbiorem danych, slajdy, dashboard |

## 17. Harmonogram

| Do | Cel |
|---|---|
| 14:00 (sob) | Repo i mail do organizatorów: `[BHL][AI][Nazwa drużyny]` |
| 18:00 | Agent odpowiada w Air przez ACP (największe ryzyko, więc najpierw), test modeli, dziennik zdarzeń, `ingest_source` dla Excela |
| 00:00 | Profile z białą listą, pakiety przez plik, raport z cytatami, węzeł gminy, agent firmy i role gminy, podstawowy solver |
| 06:00 | Rezerwy i potwierdzenia, test pełnego przepływu, mapa zależności i prognoza, plan ze zgodą, zabezpieczenia pakietu |
| 10:00 | Metryki, drugi model/router, QR lub głos tylko jeśli rdzeń działa. Scenariusz demo przećwiczony dwa razy |
| 11:45 (ndz) | Wysłana prezentacja |
| 12:00 (ndz) | Koniec pracy nad kodem |

## 18. Ryzyka i pytania jury

| Ryzyko lub pytanie | Odpowiedź |
|---|---|
| „Czemu nie zwykłe radio?” | Radio może przenosić głos i – zależnie od systemu – dane. Gołąb nie konkuruje z radiem: porządkuje, synchronizuje i optymalizuje informacje, a radio może być dodatkowym kanałem lub źródłem meldunków. |
| „Czemu placówki miałyby się zgodzić?” | Same decydują, co wychodzi, i dostają informacje z powrotem. Pilnuje tego kod, nie obietnica. |
| „Kto za to zapłaci?” | Potencjalnym klientem jest gmina; zakup urządzeń, utrzymanie i finansowanie zależą od budżetu, zasad zamówień i porozumień. Węzeł może korzystać ze sprzętu już dostępnego w firmie. |
| Gmina jako jedyny ośrodek | Każdy węzeł działa sam. Wodociąg widzi swoją sieć nawet bez kontaktu z gminą. |
| Mały model słabo wywołuje narzędzia | Mało narzędzi, ścisłe schematy JSON, rachunki w kodzie, test modeli na starcie. |
| QR zawiedzie na scenie | Pakiet na pendrive, ten sam format. Przełączenie na plik bez zmiany formatu; czas należy zmierzyć. |
| „Gdzie tu AI?” | Czytanie nieustrukturyzowanych danych, interpretacja potrzeb, negocjowanie ofert, dobór narzędzi, koordynacja agentów i objaśnienie wyników solvera. |
| „Po co różne modele?” | Dobór jakości i zużycia zasobów do zadania; przewagę należy zmierzyć względem jednego modelu. |
| „Co, jeśli przedsiębiorca nie chce oddać sprzętu?” | Właściciel zatwierdza warunki, rezerwę własną i ofertę. System nie zastępuje podstawy prawnej ani zgody. |
| „Co, jeśli oferta jest nieaktualna?” | Termin ważności i ponowne potwierdzenie; plan warunkowy nie jest poleceniem wysyłki. |
| „Co, jeśli nie ma żadnego kanału?” | Węzeł działa na własnych danych, ale bez fizycznego transferu nie może poznać nowych danych innych węzłów. |
| „Czy system jest unikalny?” | Istnieją ewidencje zasobów, platformy kryzysowe, DTN i systemy wieloagentowe. Wyróżnikiem projektowym jest ich połączenie z ochroną ciągłości małych firm oraz asynchronicznymi potwierdzeniami. Nie twierdzimy, że nie istnieje konkurencja. |

## 19. Otwarte pytania

- Czy prywatne DPS-y i małe wodociągi w naszej okolicy mają jakiekolwiek listy i gdzie je trzymają? Jeśli usłyszymy „w Excelu u kierowniczki” albo „nie mamy”, to gotowy cytat na slajd.
- Jakie porozumienia gmina może dziś zawierać z firmami na wypadek kryzysu i czy wymagają one wymiany danych?
- Kto w placówce zatwierdza wysyłkę pakietu, gdy właściciela nie ma na miejscu?
- Na jakim sprzęcie demonstrujemy i jaki model się na nim zmieści?

- Jak rozliczać zakup, wypożyczenie, paliwo, zwroty, uszkodzenia i koszty transportu? Kto ma uprawnienia do zatwierdzania?
- Jakie są rzeczywiste czasy aktualizacji, dostępność energii oraz wymagania ochrony danych uczestników?
- Czy model wielomodelowy na sprzęcie pilotażowym osiąga mierzalną przewagę nad jednym modelem?

## 20. Wyróżniki względem klasycznej ewidencji zasobów

| Klasyczna ewidencja (uproszczony punkt odniesienia) | Gołąb – projekt |
|---|---|
| Ręczne formularze | Ekstrakcja z istniejących dokumentów, głosu i zdjęć |
| Własny magazyn i zadeklarowane zasoby | Lokalna gospodarka: sprzęt, usługi, kompetencje i produkcja |
| Stan magazynowy | Dostępna oferta po zachowaniu rezerw właściciela |
| Telefonowanie do firm | Asynchroniczna wymiana zapytań, ofert i potwierdzeń |
| Ręczne przydziały | Solver i weryfikacja ograniczeń |
| Reakcja na zgłoszenia | Prognoza, mapa zależności, symulacja i mapa niewiedzy |
| Dostęp do centralnego systemu | Niezależne węzły i wymienne kanały offline |
| Jednolity interfejs | ACP oraz opcjonalny dashboard i lokalne komunikaty |
| Jedna konfiguracja obliczeniowa | Dobór modeli do zadań i dostępnego sprzętu |
| Przygotowanie dokumentów kryzysowych | Okresowa inwentaryzacja i symulacja odporności 24–72 h |

Nie wszystkie istniejące systemy mają wyłącznie funkcje z lewej kolumny. Tabela opisuje punkt odniesienia do demonstracji, nie zweryfikowany benchmarking konkurencji.

**Gołąb łączy dwa poziomy odporności: odporność informacyjną (sieć bez sieci) oraz odporność zasobową (LOCAL RESERVE).** Rdzeń stanowią lokalni agenci, bezpieczne pakiety, fakty z weryfikowalnych źródeł, rezerwy przedsiębiorstw i obliczalny plan działania zatwierdzany przez człowieka.

## Nota redakcyjna

Zintegrowano pierwotny dokument „Gołąb: sieć bez sieci” z wcześniejszą koncepcją LOCAL RESERVE oraz jej rozwinięciem wieloagentowym i wielomodelowym. Zachowano nazwę, model zdarzeń, profile placówek, synchronizację, ACP, dane, role i harmonogram konkursowy. Doprecyzowano niepotwierdzone twierdzenia o raportowaniu, finansowaniu, bezpieczeństwie i dostępności zasobów. Zakres MVP i konfiguracje modeli są propozycją, wymagającą testów. Nie przeprowadzano w ramach tej redakcji odrębnej weryfikacji prawa, rynku, sprzętu ani licencji zbiorów danych.
