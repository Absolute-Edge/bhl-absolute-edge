# Demo: „paliwo jest, prądu nie ma” (3 minuty w Air)

> **Status: szkic.** Prompty i nazwy narzędzi uzgodnić z #14 (Michał), kiedy ACP z prawdziwymi narzędziami będzie na `main`. Liczby poniżej to złota prawda z #3/#19 i sprawdza je `tests/scenarios/test_fuel_unlock.py`.

Demo to środek 5-minutowej prezentacji (#18): problem 30 s → **demo 3 min** → architektura i bezpieczeństwo danych firm → metryki → co dalej.

## Przed wejściem (5 min wcześniej)

- [ ] `scripts/reset_demo.sh` (na Windowsie w Git Bash; bez `uv` w PATH: `UV="python -m uv" scripts/reset_demo.sh`)
- [ ] `uv run pytest tests/scenarios -q`: wszystko zielone (to też dowód dla jury, gdyby LLM się zaciął)
- [ ] `ollama list`: jest `qwen3:4b` (i `qwen3:8b`, jeśli gmina na 8B). Jedno zapytanie na rozgrzewkę, żeby model był w RAM.
- [ ] **Wi-Fi wyłączone.** Pokazujemy to na początku: ikona sieci w rogu ekranu.
- [ ] Air: dwa agenty z `config/acp.json` („GołąbAI – Stacja Orlik” i „GołąbAI – Gmina”), każdy w osobnym oknie lub zakładce
- [ ] Eksplorator plików otwarty na `var/outbox/` i `var/inbox/` (przeniesienie pendrive'a)
- [ ] Czcionka w Air powiększona, powiadomienia systemowe wyłączone

## Scenariusz minuta po minucie

| Czas | Kto / gdzie | Co wpisujemy albo robimy | Co ma się pokazać |
|---|---|---|---|
| 0:00–0:20 | narrator | „Blackout. Stacja Orlik ma 13 tysięcy litrów paliwa, ale bez prądu dystrybutor nie działa. Agregaty w pompowni, sztabie i DPS za kilka godzin staną. Internetu nie ma.” Pokazujemy wyłączone Wi-Fi. | — |
| 0:20–0:50 | Air: **Stacja Orlik** | `Wczytaj stany z data/stacja_orlik/stany.xlsx i powiedz, co mamy.` | ON 8000 l, PB 5000 l, dystrybutor nie działa, przyłącze 20 kW. Źródło: `Stany!A2:C9`. |
| 0:50–1:20 | Air: **Stacja Orlik** | `Przygotuj pakiet dla gminy.` | Okno zgody (`request_permission`) z listą 6 pól, które wyjdą. Ceny, obroty i klienci zostają na stacji. Klikamy **Zezwól**. Plik `stacja-orlik__gmina__xxxxxxxx.golab` w `var/outbox/`. |
| 1:20–1:30 | narrator + eksplorator | „Patrol policji zabiera pendrive.” Przenosimy plik z `var/outbox/` do `var/inbox/`. | Plik ma poniżej 2 KB. |
| 1:30–1:50 | Air: **Gmina** | `Zaimportuj pakiet z var/inbox i wczytaj agregaty z data/gmina/agregaty.xlsx.` | 1 zdarzenie ze stacji, 4 agregaty, każde ze źródłem. |
| 1:50–2:20 | Air: **Gmina** | `Gdzie jest paliwo, którego nie da się wydać, i ile wytrzymają nasze agregaty?` | Zablokowane: stacja-orlik, 8000 l ON i 5000 l PB, przyłącze 20 kW. Prognoza: P3 3,75 h → SZTAB 5,0 h → DPS 6,0 h. |
| 2:20–2:45 | Air: **Gmina** | `Zaproponuj plan.` | Okno zgody z planem: **AGR-ZK → stacja-orlik na 2 h (14 l)**, kolejka **P3 90 l → SZTAB 60 l → DPS 42 l, razem 192 l**. Klikamy **Zezwól**. |
| 2:45–3:00 | Air: **Gmina** | `Zapisz tankowania według planu i pokaż ewidencję.` | 3 tankowania, 192 l, kto zlecił, numer planu. Każda liczba ma `[ev:xxxxxxxx]` i sekcję „Źródła”. |

Zdanie na koniec demo: „Każda liczba, którą widzieliście, ma źródło: plik i komórkę. Rachunki zrobił kod, a człowiek zatwierdził każdą decyzję.”

## Plan B (gdy LLM się zatnie albo odpowie źle)

1. **Odpowiedź bez liczb albo z błędną liczbą.** Mówimy: „Walidator cytatów to oznaczył”, jeśli #15 działa. Jeśli nie działa, powtarzamy prompt krócej, np. samo `Zaproponuj plan.`
2. **Model nie odpowiada dłużej niż 20 s.** Przełączamy się na terminal i uruchamiamy `uv run pytest tests/scenarios -v`. Mówimy: „Te same funkcje, które wołał agent, przechodzą cały scenariusz bez modelu. Rachunki robi kod, nie LLM.”
3. **Air albo ACP nie startuje.** `scripts/reset_demo.sh --preload` wczytuje Excele do obu węzłów bez LLM. Potem pokazujemy pytest jak w punkcie 2 i zrzuty ekranu z próby generalnej (folder do uzgodnienia, np. `docs/demo/`).
4. **Wszystko padło.** Nagranie z próby generalnej (do zrobienia na próbie 2).

## Próby generalne

| Próba | Data i godzina | Czas demo | Co się zacięło | Poprawka |
|---|---|---|---|---|
| 1 | — | — | — | — |
| 2 | — | — | — | — |

Kryterium: obie próby poniżej 3:00 i przy wyłączonym Wi-Fi.
