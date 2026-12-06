"""Pochodzenie faktu słowami (#191): kod składa tekst z origin_of (#190) i z łączenia kanałów meldunków, model go przepisuje.

Przykłady: „według meldunku szpitala szpital-pow przez radio, przekazał dyżurny, pewność średnia”,
„z pakietu placówki apteka-lipowa (apteka-lipowa.golab), podpisanego, pewność wysoka”.
Przy sprzecznych meldunkach linia z obiema wartościami i tą, którą przyjęliśmy do rachunku.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from golab.events.origin import Origins
from golab.ingest.meldunki import merge_reports
from golab.planning.fuel import cite, fmt
from golab.planning.services import services_registry
from golab.schemas import Event, ToolResult

CHANNEL = {"radio": "przez radio", "telefon": "telefonicznie", "patrol": "od patrolu", "osobiscie": "osobiście",
           "kurier": "przez kuriera", "pakiet": "w pakiecie", "posrednio": "z drugiej ręki"}
CERTAINTY = {"wysoka": "wysoka", "srednia": "średnia", "niska": "niska"}
# Rodzaj służby (SERVICE_KINDS) albo typ placówki → dopełniacz do „według meldunku …”.
KIND = {"policja": "policji", "psp": "straży PSP", "osp": "straży OSP", "sar": "grupy SAR", "wojsko": "wojska",
        "szpital": "szpitala"}
CATEGORY = {"placowka": "placówki", "sluzba": "służby", "gmina": "gminy"}
MAX_CITES = 3
MAX_NOTES = 8


def show(v: Any) -> str:
    if isinstance(v, bool):
        return "TAK" if v else "NIE"
    if isinstance(v, (int, float)):
        return fmt(v)
    return str(v)


def certainty(level: str | None) -> str:
    return CERTAINTY.get(level or "niska", level or "niska")


class Provenance:
    """Liczone raz na wynik narzędzia: kontekst origin_of, rodzaje służb i połączone meldunki."""

    def __init__(self, store) -> None:
        self.store = store
        self.origins = Origins(store)
        self.kinds = {sid: e.value.get("rodzaj") for sid, e in services_registry(store).items()}
        self._facts: list[dict] | None = None

    def origin(self, ev: Event) -> dict:
        return self.origins.of(ev)

    def is_report(self, ev: Event) -> bool:
        return ev.node == self.store.node and bool(ev.value.get("jednostka")) and bool(ev.value.get("kanal"))

    def unit(self, who: str, kategoria: str) -> str:
        kind = KIND.get(self.kinds.get(who) or (self.origins.places.get(who) or {}).get("typ"))
        return f"{kind or CATEGORY.get(kategoria, 'węzła')} {who}"

    def words(self, ev: Event) -> str:
        o = self.origin(ev)
        if o["jak"] == "pakiet":
            parts = [f"z pakietu {self.unit(o['kto'], o['kategoria'])}" + (f" ({o['plik']})" if o["plik"] else ""),
                     "podpisanego" if o["podpisany"] else "bez podpisu"]
            if o["przyniosl"] and o["przyniosl"] != o["kto"]:
                parts.append(f"przyniósł {o['przyniosl']}")
        elif self.is_report(ev):
            parts = [f"według meldunku {self.unit(o['kto'], o['kategoria'])} {CHANNEL.get(o['jak'], o['jak'])}"]
            if o["przyniosl"]:
                parts.append(f"przekazał {o['przyniosl']}")
        elif o["jak"] == "rejestr":
            where = "z rejestru gminy" if o["kategoria"] == "gmina" else f"z arkusza węzła {o['kto']}"
            parts = [where + (f" ({o['plik']})" if o["plik"] else "")]
        else:
            parts = [f"wpis w dzienniku węzła {o['kto']}" + (f" ({o['plik']})" if o["plik"] else "")]
        return ", ".join(parts + [f"pewność {certainty(o['wiarygodnosc'])}"])

    def facts(self) -> list[dict]:
        """Połączone meldunki: jeden fakt na pole jednostki, ze wszystkimi kanałami (merge_reports)."""
        if self._facts is None:
            self._facts = merge_reports(self.store).data["fakty"]
        return self._facts

    def fact(self, event_id: str) -> dict | None:
        return next((f for f in self.facts() if event_id in f["event_ids"]), None)

    def _version(self, w: dict, jm: str) -> str:
        ev = self.store.get(w["event_id"])
        who = ev.value.get("przekazal") if ev is not None else None
        return (f"{w['kanal']} {show(w['wartosc'])}{jm} (" + (f"{who}, " if who else "")
                + f"pewność {certainty(w['wiarygodnosc'])}) {cite(w['event_id'])}")

    def conflict(self, event_id: str) -> str | None:
        f = self.fact(event_id)
        if f is None or f["status"] != "sprzeczne":
            return None
        jm = f" {f['jm']}" if f.get("jm") else ""
        versions = ", ".join(self._version(w, jm) for w in f["wersje"])
        return (f"Sprzeczne meldunki {f['jednostka']} o {f['pole']}: {versions}; "
                f"przyjęliśmy {show(f['wartosc'])}{jm} (wariant ostrożniejszy).")

    def notes(self, event_ids: Iterable[str]) -> list[str]:
        """„Skąd: …” na każde inne pochodzenie (cytaty pogrupowane) i linie sprzecznych meldunków."""
        groups: dict[str, list[str]] = {}
        conflicts: list[str] = []
        for eid in dict.fromkeys(event_ids):
            ev = self.store.get(eid)
            if ev is None:
                continue
            groups.setdefault(self.words(ev), []).append(eid)
            if (c := self.conflict(eid)) and c not in conflicts:
                conflicts.append(c)
        lines = []
        for what, ids in list(groups.items())[:MAX_NOTES]:
            more = f" (i jeszcze {len(ids) - MAX_CITES})" if len(ids) > MAX_CITES else ""
            lines.append(f"Skąd: {what} " + " ".join(cite(i) for i in ids[:MAX_CITES]) + more)
        return lines + conflicts


def with_origin(store, result: ToolResult) -> ToolResult:
    """Ten sam wynik z dopisanym pochodzeniem cytowanych zdarzeń."""
    if not result.event_ids:
        return result
    lines = Provenance(store).notes(result.event_ids)
    summary = "\n".join([result.summary, *lines]) if lines else result.summary
    return ToolResult(summary=summary, data=result.data, event_ids=result.event_ids)
