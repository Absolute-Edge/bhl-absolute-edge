"""Narzędzie gminy explain_event (#191): jeden wpis dziennika po ludzku – co to jest, skąd wiemy i na ile pewne, co z tego wynika.

Fakty i pochodzenie składa kod; model tłumaczy je w 2–3 zdaniach. Ten sam wynik dostaje „Wyjaśnij” z dashboardu
(/api/zapytaj z "ev") i pytanie w Air.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from golab.acp.base import ToolContext, ToolError
from golab.acp.provenance import Provenance, certainty, show
from golab.planning.fuel import cite
from golab.schemas import Event, ToolResult

EV_REF = re.compile(r"\[?(?:ev:)?([0-9a-fA-F]{8,64})\]?")
# Pola, które opisuje już linia „Skąd”, albo ślad importu: w „Co” byłyby powtórzeniem.
_ORIGIN_KEYS = {"jednostka", "typ", "kanal", "wiarygodnosc", "przekazal", "jm", "czas_pomiaru"}
_MAX_VALUE_CHARS = 300
# Bielik przepisywał przykładowe id z opisu narzędzia jako prawdziwe (#223), więc w opisach jest tylko XXXXXXXX.
FIND_ID_FIRST = (
    "Nie zgaduj id: najpierw wywołaj facilities_status (stan placówki, np. node „apteka”) albo audit_log, "
    "a potem explain_event z id z pola „zrodla” ich wyniku."
)

# Bez liczb: to, co wynika z wpisu, nie może wnosić danych spoza zdarzenia.
MEANING = {
    "stan_szpitala": "Stan szpitala decyduje, czy jego agregat i pacjenci zależni od prądu potrzebują paliwa albo pomocy gminy.",
    "zasoby_sluzby": "To zasób, który służba może oddać gminie do planu operacyjnego (agregat, transport paliwa, pojazdy).",
    "kurier": "Od patrolu zależy, kiedy gmina dostanie pakiety z placówek bez łączności.",
    "droga": "Stan drogi zmienia trasy dowozu paliwa i kurs patrolu.",
    "stan_stacji": "Paliwo na stacji z niedziałającym dystrybutorem to zasób zablokowany: trzeba podłączyć agregat.",
    "stan_placowki": "Stan placówki mówi, czy potrzebuje agregatu, paliwa albo dowozu.",
    "zapas": "Zapas z terminem wyczerpania ustala kolejność pomocy w gminie.",
    "potrzeba": "Zgłoszona potrzeba trafia do planu operacyjnego gminy.",
    "oferta": "Oferta placówki to zasób do wykorzystania w planie operacyjnym gminy.",
    "pojazd": "Pojazd placówki może wieźć paliwo albo wodę w planie operacyjnym.",
    "agregat": "Z paliwa i spalania agregatu kod liczy, kiedy stanie, i ustala kolejkę tankowania.",
    "placowka_rejestr": "Rejestr gminy mówi, ilu ludzi zależy od placówki i jak się z nią kontaktować.",
    "sluzba_rejestr": "Rejestr służb mówi, z kim gmina ma łączność i gdzie jest baza służby.",
    "zaleznosc": "Zależność w grafie mówi, co przestanie działać, gdy ten węzeł straci prąd.",
    "plan_paliwowy": "To decyzja gminy o tankowaniu; liczy się tylko po zatwierdzeniu przez operatora.",
    "plan_operacyjny": "To decyzja gminy o przydziałach i trasach; liczy się tylko po zatwierdzeniu przez operatora.",
    "trasa_patrolu": "To kurs patrolu po pakiety zatwierdzony przez operatora gminy.",
    "import_pakietu": "Import pakietu wnosi do gminy dane placówki z pendrive'a.",
}


class ExplainInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(description="Id wpisu skopiowane z pola „zrodla” wyniku innego narzędzia albo z prośby „Wyjaśnij wpis ev:XXXXXXXX”. "
                                 "Nigdy nie wymyślaj id.")


def find_event(store, ref: str) -> Event:
    """Wpis po pełnym id albo skrócie (co najmniej 8 znaków hex, z „ev:” i nawiasem albo bez)."""
    m = EV_REF.fullmatch(ref.strip())
    if m is None:
        raise ToolError(f"„{ref}” nie jest id wpisu (co najmniej 8 znaków 0-9a-f). {FIND_ID_FIRST}")
    prefix = m.group(1).lower()
    found = [e for e in store.all() if e.id.startswith(prefix)]
    if not found:
        raise ToolError(f"Nie ma wpisu ev:{prefix[:8]} w dzienniku węzła {store.node}. {FIND_ID_FIRST}")
    if len(found) > 1:
        raise ToolError(f"Skrót ev:{prefix} pasuje do {len(found)} wpisów; podaj dłuższe id.")
    return found[0]


def _clock(v: Any) -> str:
    try:
        return datetime.fromisoformat(str(v)).strftime("%H:%M")
    except ValueError:
        return str(v)


def _what(ev: Event) -> str:
    v = ev.value
    jm = f" {v['jm']}" if v.get("jm") else ""
    if "pole" in v and "jednostka" in v:
        value = show(v["wartosc"]) + jm if "wartosc" in v else "? (brak wartości)"
        line = f"{v['jednostka']}, {ev.subject}: {v['pole']} = {value}"
    else:
        shown = {k: x for k, x in v.items() if not k.startswith("_") and k not in _ORIGIN_KEYS}
        text = ", ".join(f"{k}={show(x)}" for k, x in shown.items() if not isinstance(x, (dict, list)))
        if len(text) > _MAX_VALUE_CHARS:
            text = text[: _MAX_VALUE_CHARS - 1] + "…"
        line = f"{ev.subject} ({ev.type}) z węzła {ev.node}: {text or 'brak pól'}"
    when = v.get("czas_pomiaru")
    return line + (f", pomiar {_clock(when)}" if when else f", wpisano {ev.ts.astimezone():%H:%M}")


def explain(store, event: Event) -> ToolResult:
    prov = Provenance(store)
    o = prov.origin(event)
    words = prov.words(event)
    lines = [
        f"Co: {_what(event)} {cite(event.id)}",
        f"Skąd: {words}. Plik {event.source.file}, miejsce {event.source.locator}.",
        f"Pewność: {certainty(o['wiarygodnosc'])}.",
    ]
    ids = [event.id]
    if conflict := prov.conflict(event.id):
        lines.append(conflict)
        ids += [i for i in prov.fact(event.id)["event_ids"] if i not in ids]
    if meaning := MEANING.get(event.subject):
        lines.append(f"Dla gminy: {meaning}")
    origin = {**o, "opis": words}
    return ToolResult(summary="\n".join(lines), data={"wpis": f"ev:{event.id[:8]}", "pochodzenie": origin}, event_ids=ids)


def explain_event(ctx: ToolContext, args: ExplainInput) -> ToolResult:
    return explain(ctx.store, find_event(ctx.store, args.ref))
