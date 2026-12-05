# Demo: „paliwo jest, prądu nie ma” (3 minuty w Air)

> **Status: szkic, gotowy do prób generalnych.** Narzędzia agenta i prawdziwe funkcje (#6, #22, #24, #26, #28) są na `main`, `tests/scenarios/test_fuel_unlock.py` przechodzi wszystkie etapy. Po #14 kroki 0:45 i 2:25 otwierają w Air okno zgody (Wyślij pakiet / Nie wysyłaj, Zatwierdź / Odrzuć). Prompty do sprawdzenia na próbie. Liczby poniżej to złota prawda z #3/#19.

Demo to środek 5-minutowej prezentacji (#18): problem 30 s → **demo 3 min** → architektura i bezpieczeństwo danych firm → metryki → co dalej.

## Przed wejściem (5 min wcześniej)

- [ ] `scripts/reset_demo.sh` (na Windowsie w Git Bash; bez `uv` w PATH: `UV="python -m uv" scripts/reset_demo.sh`). **Bez `--keys`**, dopóki #41 nie podepnie kluczy w agencie ACP: pakiet z kluczami nie przejdzie przez import w Air.
- [ ] `uv run pytest tests/scenarios -q`: wszystko zielone (to też dowód dla jury, gdyby LLM się zaciął)
- [ ] `ollama list`: jest `qwen3.5:4b` (domyślny `GOLAB_MODEL`, #6; zapas `qwen3:4b-instruct-2507`). Jedno zapytanie na rozgrzewkę, żeby model był w RAM.
- [ ] `ollama --version` zgodna z wersją przypiętą przez zespół (Qwen3.5 miał błędy parsera narzędzi w części wersji)
- [ ] **Wi-Fi wyłączone.** Pokazujemy to na początku: ikona sieci w rogu ekranu.
- [ ] Air: dwa agenty z `config/acp.json` („GołąbAI – Stacja Orlik” i „GołąbAI – Gmina”), każdy w osobnym oknie lub zakładce
- [ ] Eksplorator plików otwarty na `var/outbox/` i `var/inbox/` (przeniesienie pendrive'a)
- [ ] Czcionka w Air powiększona, powiadomienia systemowe wyłączone

## Scenariusz minuta po minucie

| Czas | Kto / gdzie | Co wpisujemy albo robimy | Narzędzia agenta | Co ma się pokazać |
|---|---|---|---|---|
| 0:00–0:20 | narrator | „Blackout. Stacja Orlik ma 13 tysięcy litrów paliwa, ale bez prądu dystrybutor nie działa. Agregaty w pompowni, sztabie i DPS za kilka godzin staną. Internetu nie ma.” Pokazujemy wyłączone Wi-Fi. | — | — |
| 0:20–0:45 | Air: **Stacja Orlik** | `Wczytaj nasze stany i powiedz, co mamy.` | `ingest_source` (domyślny plik stacji) | ON 8000 l, PB 5000 l, dystrybutor nie działa, przyłącze 20 kW. Źródło: `Stany!A2:C9`. |
| 0:45–1:15 | Air: **Stacja Orlik** | `Przygotuj pakiet dla gminy.` | `preview_export` → `export_bundle` (zgoda) | Okno zgody z listą 6 pól, które wyjdą. Ceny, obroty i klienci zostają na stacji. Klikamy **Zezwól**. Plik `stacja-orlik__gmina__xxxxxxxx.golab` w `var/outbox/`. |
| 1:15–1:25 | narrator + eksplorator | „Patrol policji zabiera pendrive.” Przenosimy plik z `var/outbox/` do `var/inbox/`. | — | Plik ma poniżej 2 KB. |
| 1:25–1:45 | Air: **Gmina** | `Zaimportuj pakiet ze stacji i wczytaj nasze agregaty.` | `import_bundle` (najnowszy z `var/inbox`) + `ingest_source` (domyślny plik gminy) | 1 zdarzenie ze stacji, 4 agregaty, każde ze źródłem. |
| 1:45–2:10 | Air: **Gmina** | `Gdzie jest paliwo, którego nie da się wydać, i ile wytrzymają nasze agregaty?` | `find_blocked_resources` + `forecast_generators` | Zablokowane: stacja-orlik, 8000 l ON i 5000 l PB, przyłącze 20 kW. Prognoza: P3 3,75 h → SZTAB 5,0 h → DPS 6,0 h. |
| 2:10–2:25 | Air: **Gmina** | `Zaproponuj plan na 2 godziny.` | `propose_fuel_plan` | **AGR-ZK → stacja-orlik na 2 h (14 l)**, kolejka **P3 90 l → SZTAB 60 l → DPS 42 l, razem 192 l**, id planu `plan-…`. |
| 2:25–2:35 | Air: **Gmina** | `Zatwierdzam ten plan.` | `approve_plan` (zgoda) | Okno zgody z planem w czytelnej formie. Klikamy **Zezwól**. |
| 2:35–3:00 | Air: **Gmina** | `Zapisz tankowania według planu i pokaż ewidencję.` | 3 × `record_delivery` + `fuel_ledger` (4 z 6 kroków pętli) | 3 tankowania, 192 l, kto zlecił, numer planu. Każda liczba ma `[ev:xxxxxxxx]` i sekcję „Źródła”. |

Zdanie na koniec demo: „Każda liczba, którą widzieliście, ma źródło: plik i komórkę. Rachunki zrobił kod, a człowiek zatwierdził każdą decyzję.”

## Plan B (gdy LLM się zatnie albo odpowie źle)

1. **Odpowiedź bez liczb albo z błędną liczbą.** Mówimy: „Walidator cytatów to oznaczył”, jeśli #15 działa. Jeśli nie działa, powtarzamy prompt krócej, np. samo `Zaproponuj plan.`
2. **Tankowania nie mieszczą się w limicie 6 kroków pętli albo model myli litry.** Wpisujemy po kolei: `Zatankowano AGR-P3 90 l.`, `Zatankowano AGR-SZTAB 60 l.`, `Zatankowano AGR-DPS 42 l.`, `Pokaż ewidencję.`
3. **Model nie odpowiada dłużej niż 20 s.** Przełączamy się na terminal i uruchamiamy `uv run pytest tests/scenarios -v`. Mówimy: „Te same funkcje, które wołał agent, przechodzą cały scenariusz bez modelu. Rachunki robi kod, nie LLM.”
4. **Air albo ACP nie startuje.** Ten sam przepływ danych pokazujemy w terminalu komendami bez LLM (#38). Plan i rachunki pokazujemy potem przez pytest jak w punkcie 3, a do tego zrzuty ekranu z próby generalnej (folder do uzgodnienia, np. `docs/demo/`).

   ```bash
   scripts/reset_demo.sh --preload --keys     # Excele w obu węzłach, klucze i wzajemne zaufanie
   uv run golab export --db var/stacja-orlik.db --profile config/profiles/stacja_paliw.yaml --to gmina
   #   pokazuje 6 pól z białej listy i pyta „Wysłać? [t/N]”; pakiet podpisany i zaszyfrowany (~600 B)
   mv var/outbox/*.golab var/inbox/           # „patrol” z pendrive'em
   uv run golab import --db var/gmina.db --node gmina var/inbox/*.golab   # dodane 1; drugi raz: duplikaty 1
   uv run golab ledger --db var/gmina.db --node gmina
   ```

   Mówimy: „Agent tylko woła te funkcje. Bez modelu dane i tak przechodzą, z podpisem i bez ceny, obrotów i klientów.” Sprawdzone 5.12 na `main`.
5. **Wszystko padło.** Nagranie z próby generalnej (do zrobienia na próbie 2).

## Próby generalne

| Próba | Data i godzina | Czas demo | Co się zacięło | Poprawka |
|---|---|---|---|---|
| 1 | — | — | — | — |
| 2 | — | — | — | — |

Kryterium: obie próby poniżej 3:00 i przy wyłączonym Wi-Fi.
