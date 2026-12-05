# Architektura GołąbAI

Jak zbudowany jest system, który działa bez internetu, a każda liczba ma źródło. Krótki przegląd jest w [`README.md`](../README.md), tutaj są szczegóły. Stan opisu: `main` po #134 (5.12.2026).

## 1. Cztery zasady, z których wynika reszta

1. **Rachunki robi kod, nie LLM.** Model wybiera narzędzie i przytacza wynik. Terminy, kolejki, litry i trasy liczą funkcje Pythona z testami.
2. **Każdy fakt ma źródło.** Fakt to zdarzenie w dzienniku z plikiem i komórką, z której pochodzi. Odpowiedź agenta cytuje zdarzenia (`[ev:…]`).
3. **Z placówki wychodzi tylko to, co jest na białej liście.** Filtr jest w kodzie, działa niezależnie od modelu, a właściciel widzi pakiet przed wysłaniem.
4. **Decyzje zatwierdza człowiek.** Każda zmiana stanu (eksport, import, plan, tankowanie, odczyt zdjęcia) przechodzi przez okno zgody w Air.

Do tego jedno ograniczenie techniczne: **zero wywołań sieci w runtime.** Model działa w lokalnej Ollamie, dane przenoszą ludzie.

## 2. Węzły i przepływ danych

Każda placówka i sztab gminy to osobny **węzeł**: ten sam program, inny profil i własna baza SQLite. Węzły nie mają ze sobą połączenia. Dane przenosi patrol policji, wojska albo OSP jako plik `.golab` na pendrivie.

```mermaid
flowchart LR
    subgraph S["Węzeł stacji (np. stacja-orlik)"]
        XS["Excel stacji<br/>stany.xlsx"] --> ES[("dziennik<br/>SQLite")]
        ES --> WL{{"biała lista<br/>profilu"}}
        WL --> OK1["okno zgody<br/>właściciela"]
    end
    OK1 -->|"plik .golab<br/>podpis + szyfrowanie"| P["patrol<br/>(pendrive)"]
    P --> IMP
    subgraph G["Węzeł gminy"]
        IMP["import<br/>(sprawdzenie nadawcy)"] --> EG[("dziennik<br/>SQLite")]
        XG["Excel gminy<br/>agregaty, rejestr, drogi"] --> EG
        EG --> PL["planowanie<br/>(kod)"]
        PL --> OK2["okno zgody<br/>wójta"]
        OK2 --> EG
    end
```

W MVP są dwa węzły: `stacja-orlik` i `gmina`. W v2 (gmina Leśna, [`docs/wersja_v2.md`](wersja_v2.md)) dochodzi 7 placówek innego typu (wodociąg, DPS, apteka, sklep, firma budowlana, rolnik, druga stacja) i meldunki trzech służb. Nowy typ placówki to nowy profil YAML w `config/profiles/`, bez nowego kodu.

Pakiety płyną tylko od placówki do gminy. Węzeł nie przekazuje dalej cudzych zdarzeń (bez przekaźnika DTN): podpis obejmuje cały pakiet, więc przekazywanie wymagałoby podpisu każdego zdarzenia osobno.

## 3. Co jest w jednym węźle

```
 JetBrains Air (czat, okna zgody)
        │  ACP po stdio (agent-client-protocol)
        ▼
 ┌─────────────────────────── golab acp --node <węzeł> ───────────────────────────┐
 │ acp/server.py   sesje, historia rozmowy, session/request_permission              │
 │ acp/loop.py     prompt → LLM → narzędzia → … (najwyżej 6 kroków) → odpowiedź     │
 │ acp/tools.py    narzędzia węzła (inne dla stacji, inne dla gminy)                │
 │      │                                    │                                     │
 │      ▼                                    ▼                                     │
 │ ingest/ planning/ logistics/        audit/citations.py  walidator cytatów        │
 │ events/ profiles/ sync/             audit/blackbox.py   czarna skrzynka          │
 │      │                                                                          │
 │      ▼                                                                          │
 │ events/store.py  dziennik zdarzeń (SQLite, tylko dopisywanie)                    │
 └──────────────────────────────────────────────────────────────────────────────────┘
        │ HTTP na localhost
        ▼
 Ollama (qwen3.5:4b domyślnie)
```

- **Air** to tylko interfejs: wyświetla rozmowę i okna zgody. Konfiguracja agentów: `config/acp.json`.
- **Narzędzia agenta** to cienkie opakowania na funkcje z `planning/`, `events/`, `sync/`. Te same funkcje woła CLI (`golab blocked`, `golab plan`, `golab status`…), więc demo działa też bez modelu.
- **Model** dostaje listę narzędzi w formacie tool calling i wyniki narzędzi jako JSON (przycięte do 2000 znaków na wynik).

Narzędzia w MVP:

| Węzeł | Narzędzie | Zgoda człowieka |
|---|---|---|
| stacja | `ingest_source`, `preview_export`, `audit_log`, `show_source` | nie (tylko odczyt) |
| stacja | `export_bundle` | tak, właściciel |
| gmina | `ingest_source`, `find_blocked_resources`, `forecast_generators`, `propose_fuel_plan`, `fuel_ledger`, `audit_log`, `show_source` | nie (odczyt i rachunki) |
| gmina | `import_bundle`, `approve_plan`, `record_delivery`, `read_photo` | tak, operator gminy |

Narzędzia v2 (`situation_overview`, `impact_analysis`, `match_resources`, `plan_routes`, plan operacyjny) są w kodzie i w `golab status`. Wpięcie ich do agenta w Air to #104 (w toku).

## 4. Model zdarzeń

Wszystko, co węzeł wie, jest zdarzeniem w tabeli `events`. Kontrakt jest w `src/golab/schemas/__init__.py`.

| Pole | Znaczenie |
|---|---|
| `id` | skrót SHA-256 z `node`, `type`, `subject`, `value` i źródła (bez czasu i numeru) |
| `node` | węzeł, który zdarzenie zapisał, np. `stacja-orlik` |
| `seq` | kolejny numer w węźle, od 1 |
| `ts` | czas ze strefą |
| `type` | `status`, `need`, `resource`, `plan`, `request`, `offer`, `dispatch`, `delivery`, `correction`, `notice` |
| `subject` | o czym jest fakt, np. `stan_stacji`, `agregat`, `plan_paliwowy`, `tankowanie`, `zapas`, `oferta` |
| `value` | treść faktu (słownik) |
| `source` | `file` (ścieżka względna do repo) i `locator` (np. `Stany!A2:C9`) |
| `author` | kto zapisał: operator, import, agent |

Właściwości, na których stoi reszta:

- **Tylko dopisywanie.** Faktów nie zmieniamy ani nie usuwamy. Pomyłka to nowe zdarzenie (`correction`, np. odrzucony odczyt zdjęcia), a „aktualny stan” to najnowsze zdarzenie danego `subject`.
- **Id z treści.** Ponowny import tego samego Excela albo pakietu niczego nie dubluje. Dwa różne fakty o tej samej treści muszą się różnić znacznikiem czasu w `value` albo `locator`.
- **Cytat = id.** Agent cytuje `[ev:<pierwsze 8 znaków id>]`. Narzędzie `show_source` prowadzi od cytatu do pliku i komórki, także przez pakiet aż do Excela stacji.
- **Plan też jest zdarzeniem.** Id planu to skrót jego treści, więc po zmianie danych powstaje nowy plan, a zatwierdzenie dotyczy dokładnie tej wersji, którą operator widział.

Obok zdarzeń jest tabela `audit` (czarna skrzynka): prompty, wywołania narzędzi z czasem, prośby o zgodę, decyzje operatora i odpowiedzi z wynikiem walidacji. Też tylko dopisywanie, UPDATE i DELETE blokują triggery.

## 5. Granica prywatności: biała lista i import

Firma udostępnia gminie stan zasobów, a nie dane handlowe. Pilnują tego dwie niezależne bramki.

**Wyjście z placówki** (`profiles/`, `sync/bundle.py`):

- Profil (`config/profiles/stacja_paliw.yaml`) ma listę `export` (pola, które mogą wyjść) i `never` (pola odrzucane zawsze, nawet gdy ktoś dopisze je do `export`). Ze stacji Orlik wychodzi 6 z 8 pól arkusza `Stany` i nic z arkusza `Klienci`. Cena, obroty, klienci, NIP i rabat zostają na miejscu.
- `preview_export` pokazuje dokładnie to, co będzie w pakiecie. `export_bundle` zapisuje plik dopiero po zgodzie właściciela.
- Oferta (v2) wysyła tylko ilość do oddania. Stan, rezerwa właściciela i zobowiązania zostają w placówce (`profiles/offer.py`).
- Niepotwierdzony odczyt zdjęcia zeszytu nie wychodzi w pakiecie.

**Wejście do gminy** (`sync/bundle.py`, odrzuca cały pakiet przy pierwszym błędzie):

- Nadawca musi mieć profil w `config/profiles/`. Nieznany węzeł nie ma żadnych praw.
- Węzeł z kluczami przyjmuje tylko pakiety podpisane przez zaufany węzeł, a podpis musi pasować do nadawcy w treści.
- Każde zdarzenie musi pochodzić od nadawcy, a jego id liczymy od nowa i porównujemy z treścią.
- Para `type/subject` musi być dozwolona dla typu nadawcy (`FOREIGN_ALLOWED`). Stacja nie może przysłać planu ani agregatu gminy. Rejestr, zależności i drogi przyjmujemy tylko z węzła gminy.
- Czas bez strefy albo z przyszłości (ponad 10 min rozjazdu zegarów) odrzucamy.
- Pakiet nie może dopisać zdarzeń do dziennika węzła, który go importuje.

## 6. Pakiet `.golab`

- Zawartość: JSON z listą zdarzeń (`Bundle`: id, nadawca, odbiorca, czas, zdarzenia), skompresowany zstd.
- Z kluczami: podpis Ed25519 nadawcy, a całość zaszyfrowana kluczem X25519 odbiorcy (`SealedBox`, PyNaCl). Zgubiony pendrive niczego nie ujawnia.
- Rozmiar w MVP: 452–460 B bez kluczy, ok. 595 B podpisany i zaszyfrowany. Twardy limit rozpakowanego rozmiaru chroni przed „bombą zstd”.
- Klucze i rejestr zaufanych węzłów: `var/keys/`, komendy `golab keys` i `golab trust`. Na szybkie próby `GOLAB_ALLOW_UNSIGNED=1`, na demo zawsze z kluczami.

## 7. Dlaczego rachunki robi kod

Mały model lokalny (4B) myli się w arytmetyce i potrafi wymyślić liczbę, która brzmi wiarygodnie. W sztabie kryzysowym błędna godzina wyczerpania paliwa jest gorsza niż brak odpowiedzi. Dlatego:

- **Liczy kod.** `planning/fuel.py` (zablokowane paliwo, czas do wyczerpania agregatów z zakresem ±20% spalania), `planning/plan.py` (agregat mobilny na stację, kolejka tankowania), `planning/stock.py` (prognoza dowolnego zasobu), `planning/impact.py` (graf zależności), `logistics/` (dopasowanie i trasy). Wszystko deterministyczne i pokryte testami ze złotą prawdą z `data/README.md` i `data/gmina_v2/README.md`.
- **Model tylko wybiera i przytacza.** Dostaje wynik narzędzia z gotowymi liczbami i id zdarzeń.
- **Walidator cytatów sprawdza odpowiedź** (`audit/citations.py`). Każda liczba musi pochodzić z wyniku narzędzia z tej tury, każde `[ev:…]` musi wskazywać zdarzenie zwrócone w tej turze, a w zdaniu z cytatem liczba musi pochodzić z cytowanego zdarzenia. Przy błędzie model dostaje jedną szansę na poprawę, potem odpowiedź dostaje dopisek „⚠ niezweryfikowane”.
- **Model może paść, a system dalej działa.** Te same funkcje są w CLI (`golab export/import/plan/approve/deliver/ledger/status`).

Ta sama zasada obowiązuje w v2: kolejkę priorytetów, „co jeśli?”, dopasowanie z odrzuceniem z powodem („12 kW < 25 kW”) i trasy z objazdem zablokowanej drogi liczy kod. Graf i trasy to Dijkstra i pełny przegląd kolejności przystanków (≤ 7), bez NetworkX i OR-Tools: przy ~20 węzłach to wystarcza, a wynik jest dokładny.

## 8. Przebieg MVP w zdarzeniach

| Krok | Węzeł | Narzędzie | Zdarzenia |
|---|---|---|---|
| 1. Wczytanie Excela stacji | stacja | `ingest_source` | `status/stan_stacji` ze źródłem `stany.xlsx!Stany` |
| 2. Pakiet do gminy | stacja | `preview_export`, `export_bundle` (zgoda) | plik `var/outbox/*.golab`, wpis w czarnej skrzynce |
| 3. Import | gmina | `import_bundle` (zgoda) | to samo `status/stan_stacji` z id stacji |
| 4. Agregaty gminy | gmina | `ingest_source` | `status/agregat` × 4 z `agregaty.xlsx` |
| 5. Wykrycie i prognoza | gmina | `find_blocked_resources`, `forecast_generators` | brak (tylko rachunki na zdarzeniach) |
| 6. Plan | gmina | `propose_fuel_plan`, `approve_plan` (zgoda) | `plan/plan_paliwowy` (proponowany, potem zatwierdzony albo odrzucony) |
| 7. Ewidencja | gmina | `record_delivery` (zgoda), `fuel_ledger` | `delivery/tankowanie` z planem, kierowcą i operatorem |

Przed importem, zatwierdzeniem planu i tankowaniem `events/backup.py` robi kopię bazy (też na pendrive, `GOLAB_BACKUP_DIR`). Cały przebieg bez modelu sprawdza `tests/scenarios/test_fuel_unlock.py`.

## 9. Mapa modułów

| Katalog | Co robi | Obszar |
|---|---|---|
| `acp/` | serwer ACP, pętla agenta, narzędzia, okna zgody | Michał |
| `llm/` | klient Ollamy, test dymny, rozmowy testowe, odczyt zdjęć modelem wizyjnym | Michał |
| `events/` | dziennik, ewidencja tankowań i wydań, kopie zapasowe, mapa niewiedzy | Stasiek |
| `profiles/` | profile węzłów, oferty z rezerwą właściciela | Stasiek |
| `sync/` | pakiety, klucze, komendy bez LLM, ekran TERAZ w terminalu (`golab status`) | Stasiek |
| `ingest/` | Excel, karta placówki i rejestr gminy (v2), meldunki służb (Stasiek), zdjęcia zeszytu | Tomek |
| `planning/` | zablokowane paliwo, prognozy, plan paliwowy, graf skutków, kolejka priorytetów | Tomek |
| `logistics/` | dopasowanie potrzeb do ofert (Stasiek), sieć dróg i trasy pojazdów i patroli (Michał) | Michał, Stasiek |
| `audit/` | czarna skrzynka, walidator cytatów | Tomek |
| `schemas/` | wspólne kontrakty (Pydantic) | Michał |

## 10. Czego świadomie nie robimy

- **Prawdziwe dane.** Demo działa wyłącznie na danych syntetycznych ([`docs/dane.md`](dane.md)). Podpisy i szyfrowanie są w kodzie, ale nie deklarujemy gotowości do wdrożenia na prawdziwych danych.
- **Przekazywanie pakietów przez kolejne węzły.** Patrol niesie pakiet bezpośrednio do gminy.
- **Zatwierdzanie w przeglądarce.** Dashboard sztabu w `ui/` (na `golab serve`) tylko pokazuje: mapę, kolejkę, ewidencję, czarną skrzynkę, pakiety i podgląd eksportu placówki. Plan i eksport pakietu zatwierdza człowiek w Air (`session/request_permission`), a API każdą prośbę o zgodę zamyka bez decyzji.
- **Model decyduje.** Model nie ma narzędzia, które coś zmienia bez zgody człowieka.
