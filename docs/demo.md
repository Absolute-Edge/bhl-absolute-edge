# Demo: „paliwo jest, prądu nie ma” (3 minuty w Air)

> **Status: gotowe do prób generalnych.** Prompty niżej Michał przeklikał w Air na dwóch agentach po #14 (7/7 odpowiedzi gminy zweryfikowanych). Od #61 (PR #81) agent pamięta rozmowę: wcześniej od drugiego pytania model przestawał wołać narzędzia (rozmowa demo 1/9, teraz 7/9), więc przed próbą obowiązkowo `git pull`. Od #46 każda odpowiedź zaczyna się od „**Wniosek:**”, a pliki i komórki są w jednej sekcji „Źródła” na końcu; zrzuty ekranu sprzed #46 trzeba zrobić od nowa. `tests/scenarios/test_fuel_unlock.py` przechodzi cały scenariusz na tych samych funkcjach. Liczby to złota prawda z #3/#19.

Demo to środek 5-minutowej prezentacji (#18): problem 30 s → **demo 3 min** → architektura i bezpieczeństwo danych firm → metryki → co dalej.

## Przed wejściem (5 min wcześniej)

- [ ] `scripts/reset_demo.sh --keys` (na Windowsie w Git Bash; bez `uv` w PATH: `UV="python -m uv" scripts/reset_demo.sh --keys`). Klucze i wzajemne zaufanie obu węzłów w `var/keys/`; agent w Air (#41) bierze je względem katalogu sesji, więc projekt w Air otwieramy w katalogu repo. Od #78 węzeł bez kluczy odrzuca pakiety („pakiety bez podpisu są wyłączone”). Na szybką próbę bez kluczy: `export GOLAB_ALLOW_UNSIGNED=1` przed uruchomieniem Air i CLI, ale na demo zawsze `--keys`.
- [ ] `uv run pytest tests/scenarios -q`: wszystko zielone (to też dowód dla jury, gdyby LLM się zaciął)
- [ ] `ollama list`: jest `qwen3.5:4b` (domyślny `GOLAB_MODEL`, #6; zapas `qwen3:4b-instruct-2507`). Jedno zapytanie na rozgrzewkę, żeby model był w RAM.
- [ ] `ollama --version` zgodna z wersją przypiętą przez zespół (Qwen3.5 miał błędy parsera narzędzi w części wersji)
- [ ] **Wi-Fi wyłączone.** Pokazujemy to na początku: ikona sieci w rogu ekranu.
- [ ] Po `git pull` przegenerowany `~/.jetbrains/acp.json` (komenda `sed` z `docs/uruchomienie.md`) i zrestartowany Air. Operatorzy z `config/acp.json`: „wójt” (gmina) i „właściciel stacji”.
- [ ] Air: dwa agenty z `config/acp.json` („GołąbAI – Stacja Orlik” i „GołąbAI – Gmina”), każdy w osobnym oknie lub zakładce
- [ ] Eksplorator plików otwarty na `var/outbox/` i `var/inbox/` (przeniesienie pendrive'a)
- [ ] Czcionka w Air powiększona, powiadomienia systemowe wyłączone

## Scenariusz minuta po minucie

| Czas | Kto / gdzie | Co wpisujemy albo robimy | Narzędzia agenta | Co ma się pokazać |
|---|---|---|---|---|
| 0:00–0:20 | narrator | „Blackout. Stacja Orlik ma 13 tysięcy litrów paliwa, ale bez prądu dystrybutor nie działa. Agregaty w pompowni, sztabie i DPS za kilka godzin staną. Internetu nie ma.” Pokazujemy wyłączone Wi-Fi. | — | — |
| 0:20–0:40 | Air: **Stacja Orlik** | `Co dokładnie wyślemy do gminy w pakiecie?` | `preview_export` (agent sam wczytuje Excel stacji) | 6 pól: ON 8000 l, PB 5000 l, dystrybutor i terminal nie działają, przyłącze 20 kW. Źródło `Stany!A2:C9`. Ceny, obroty i klienci zostają. |
| 0:40–1:00 | Air: **Stacja Orlik** | `Wyślij pakiet do gminy.` | `export_bundle` (okno zgody) | Okno: pola, które wychodzą, i te, które zostają (`cena_on`, `obroty_dzien`). Okno mówi też „Podpisany kluczem stacja-orlik i zaszyfrowany dla gmina”. Klikamy **Wyślij pakiet**. Plik `stacja-orlik__gmina__xxxxxxxx.golab` w `var/outbox/`. |
| 1:00–1:10 | narrator + eksplorator | „Patrol policji zabiera pendrive.” Przenosimy plik z `var/outbox/` do `var/inbox/`. | — | Plik ma poniżej 2 KB. |
| 1:10–1:25 | Air: **Gmina** | `Patrol przyniósł pakiet ze stacji. Zaimportuj go.` | `import_bundle` | „Podpis sprawdzony”, 1 zdarzenie ze stacji, ze źródłem. |
| 1:25–1:45 | Air: **Gmina** | `Czy gdzieś jest paliwo, którego nie da się wydać?` | `find_blocked_resources` (agent sam wczytuje agregaty gminy) | Stacja Orlik: 8000 l ON i 5000 l PB, dystrybutor nie działa, przyłącze 20 kW. |
| 1:45–2:00 | Air: **Gmina** | `Które agregaty skończą się najszybciej?` | `forecast_generators` | P3 3,75 h → SZTAB 5,0 h → DPS 6,0 h, z zakresem przy spalaniu ±20% (np. P3 3,1–4,7 h). Może dojść ostrzeżenie o świeżości: arkusz agregatów nie ma czasu pomiaru, więc wiek danych to czas wczytania. |
| 2:00–2:15 | Air: **Gmina** | `Zaproponuj plan tankowania agregatów.` | `propose_fuel_plan` | **AGR-ZK → stacja-orlik na 2 h (14 l)**, kolejka **P3 90 l → SZTAB 60 l → DPS 42 l, razem 192 l**. |
| 2:15–2:25 | Air: **Gmina** | `Zatwierdzam ten plan.` | `approve_plan` (okno zgody, ostatni plan) | Okno z całym planem. Klikamy **Zatwierdź**. |
| 2:25–2:40 | Air: **Gmina** | `Zatankowali 90 l do AGR-P3, kierowca Kowalski.` | `record_delivery` (ostatni zatwierdzony plan) | Tankowanie zapisane: AGR-P3, 90 l, kierowca Kowalski, zlecił wójt, numer planu. |
| 2:40–3:00 | Air: **Gmina** | `Ile paliwa już wydano i komu?` | `fuel_ledger` | Ewidencja: 90 l do AGR-P3 względem planu 192 l. Każda liczba ma `[ev:xxxxxxxx]`. |

Zdanie na koniec demo: „Każda liczba, którą widzieliście, ma źródło: plik i komórkę. Rachunki zrobił kod, a człowiek zatwierdził każdą decyzję.”

## Plan B (gdy LLM się zatnie albo odpowie źle)

1. **Odpowiedź bez liczb albo z błędną liczbą.** Mówimy: „Walidator cytatów to oznaczył”, jeśli #15 działa. Jeśli nie działa, powtarzamy prompt krócej, np. samo `Zaproponuj plan.`
2. **Zostaje czas albo jury pyta o resztę kolejki.** Dopisujemy `Zatankowali 60 l do AGR-SZTAB.` i `Zatankowali 42 l do AGR-DPS.`, potem `Ile paliwa już wydano i komu?` → 192 l, zgodnie z planem. **Odmowa w oknie zgody** (gdy jury chce zobaczyć) zapisuje zdarzenie `rejected` i nie kończy sesji. Po odrzuceniu planu kolejna propozycja dostaje nowy numer planu (#58).
   Pytania jury o pochodzenie danych (#61): `Skąd 8000 l?` (`show_source`: plik, komórka, wartość, autor i łańcuch aż do dziennika stacji; na stacji ukrywa pola spoza białej listy) oraz `Co się działo?` albo `Kto zatwierdził plan?` (`audit_log`).
3. **Model nie odpowiada dłużej niż 20 s.** Przełączamy się na terminal i uruchamiamy `uv run pytest tests/scenarios -v`. Mówimy: „Te same funkcje, które wołał agent, przechodzą cały scenariusz bez modelu. Rachunki robi kod, nie LLM.”
4. **Air albo ACP nie startuje.** Cały przepływ pokazujemy w terminalu komendami bez LLM (#38, #63): te same narzędzia, które woła agent, łącznie z oknami zgody jako pytaniem „[t/N]”. Na Windowsie w Git Bash; `mv` można zastąpić przeniesieniem pliku w eksploratorze.

   ```bash
   scripts/reset_demo.sh --preload --keys     # Excele w obu węzłach, klucze i wzajemne zaufanie
   uv run golab export --db var/stacja-orlik.db --profile config/profiles/stacja_paliw.yaml --to gmina
   #   pokazuje 6 pól z białej listy i pyta „Wysłać? [t/N]”; pakiet podpisany i zaszyfrowany (~600 B)
   mv var/outbox/*.golab var/inbox/           # „patrol” z pendrive'em
   uv run golab import   --db var/gmina.db --node gmina var/inbox/*.golab   # dodane 1; drugi raz: duplikaty 1
   uv run golab blocked  --db var/gmina.db --node gmina    # 8000 l ON i 5000 l PB zablokowane, przyłącze 20 kW
   uv run golab forecast --db var/gmina.db --node gmina    # P3 3.75 h (3.1–4.7) → SZTAB 5 h → DPS 6 h
   uv run golab plan     --db var/gmina.db --node gmina    # ZK → stacja na 2 h (14 l), P3 90 l, SZTAB 60 l, DPS 42 l = 192 l
   uv run golab approve  --db var/gmina.db --node gmina --operator wójt                        # pyta „Zatwierdzić? [t/N]”
   uv run golab deliver  --db var/gmina.db --node gmina --generator AGR-P3 --liters 90 --operator wójt --kierowca Kowalski
   uv run golab ledger   --db var/gmina.db --node gmina    # 90 l z planu 192 l
   ```

   Mówimy: „Agent tylko woła te funkcje. Bez modelu dane i tak przechodzą, z podpisem i bez ceny, obrotów i klientów, a rachunki robi kod.” Sprawdzone 5.12 na `main` (b8954e0): pakiet 594 B, wszystkie liczby jak w tabeli wyżej. Bez `--keys` `export` i `import` zatrzymują się błędem (#78).
5. **Wszystko padło.** Nagranie z próby generalnej (do zrobienia na próbie 2).

## Próby generalne

| Próba | Data i godzina | Czas demo | Co się zacięło | Poprawka |
|---|---|---|---|---|
| 1 | — | — | — | — |
| 2 | — | — | — | — |

Kryterium: obie próby poniżej 3:00 i przy wyłączonym Wi-Fi.
