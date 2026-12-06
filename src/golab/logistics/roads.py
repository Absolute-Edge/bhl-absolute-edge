"""Sieć dróg gminy z `status/droga` i najkrótsze dojazdy z pominięciem odcinków zablokowanych (#103)."""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from golab.ingest.meldunki import AUTHOR as REPORTS_AUTHOR
from golab.ingest.meldunki import merge_reports
from golab.planning.fuel import in_future, measured_at
from golab.schemas import Event, EventType

__all__ = ["Road", "Roads", "effective_roads", "road_network"]

ROAD_SUBJECT = "droga"
BLOCKED = "zablokowana"


@dataclass(frozen=True)
class Road:
    od: str
    do: str
    odcinek: str
    czas_min: float
    stan: str
    event_ids: tuple[str, ...]

    @property
    def zrodla(self) -> list[str]:
        return [_cite(i) for i in self.event_ids]


@dataclass
class Roads:
    """Graf nieskierowany. Wywołanie `roads(od, do)` zwraca minuty albo None, więc pasuje jako `travel` do match_resources."""

    roads: list[Road]
    ostrzezenia: list[str] = field(default_factory=list)
    _adj: dict[str, list[tuple[str, float, str]]] = field(init=False, repr=False)
    _cache: dict[str, tuple[dict[str, float], dict[str, tuple[str, str]]]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._adj = {}
        self._cache = {}
        for r in self.roads:
            if r.stan == BLOCKED:
                continue
            self._adj.setdefault(r.od, []).append((r.do, r.czas_min, r.odcinek))
            self._adj.setdefault(r.do, []).append((r.od, r.czas_min, r.odcinek))

    def sources(self, odcinki: list[str]) -> list[str]:
        by_code = {r.odcinek: r for r in self.roads}
        return [z for o in odcinki for z in by_code[o].zrodla]

    def ids(self, odcinki: list[str]) -> list[str]:
        by_code = {r.odcinek: r for r in self.roads}
        return [i for o in odcinki for i in by_code[o].event_ids]

    @property
    def zablokowane(self) -> list[Road]:
        return [r for r in self.roads if r.stan == BLOCKED]

    def _dijkstra(self, od: str) -> tuple[dict[str, float], dict[str, tuple[str, str]]]:
        if od not in self._cache:
            dist, prev = {od: 0.0}, {}
            heap = [(0.0, od)]
            while heap:
                d, u = heapq.heappop(heap)
                if d > dist[u]:
                    continue
                for v, w, odcinek in self._adj.get(u, ()):
                    if d + w < dist.get(v, math.inf):
                        dist[v] = d + w
                        prev[v] = (u, odcinek)
                        heapq.heappush(heap, (d + w, v))
            self._cache[od] = (dist, prev)
        return self._cache[od]

    def __call__(self, od: str, do: str) -> float | None:
        return self._dijkstra(od)[0].get(do)

    def path(self, od: str, do: str) -> list[str] | None:
        """Kolejne odcinki najkrótszej drogi (pusta lista, gdy od == do) albo None bez dojazdu."""
        dist, prev = self._dijkstra(od)
        if do not in dist:
            return None
        odcinki, node = [], do
        while node != od:
            node, odcinek = prev[node]
            odcinki.append(odcinek)
        return odcinki[::-1]

    def legs(self, od: str, do: str) -> list[dict[str, str]] | None:
        """Odcinki najkrótszej drogi w kolejności jazdy z kierunkiem: [{"odcinek", "od", "do"}]; None bez dojazdu."""
        dist, prev = self._dijkstra(od)
        if do not in dist:
            return None
        legs, node = [], do
        while node != od:
            u, odcinek = prev[node]
            legs.append({"odcinek": odcinek, "od": u, "do": node})
            node = u
        return legs[::-1]


def _cite(event_id: str) -> str:
    return "ev:" + event_id[:8]


def _number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _registry_rows(store, now: datetime, warnings: list[str]) -> dict[str, Event]:
    """Najnowszy wiersz drogi.xlsx na odcinek. Sieć dróg prowadzi gmina, więc obce węzły odpadają."""
    latest: dict[str, Event] = {}
    for ev in store.all(type=EventType.status, subject=ROAD_SUBJECT):
        if ev.author == REPORTS_AUTHOR:
            continue
        odcinek = ev.value.get("odcinek")
        if ev.node != store.node:
            warnings.append(f"droga z węzła {ev.node} [{_cite(ev.id)}] pominięta – sieć dróg prowadzi gmina")
        elif in_future(measured_at(ev)[0], now):
            warnings.append(f"droga [{_cite(ev.id)}] ma czas z przyszłości, pominięta – sprawdź zegar")
        elif not odcinek:
            warnings.append(f"droga [{_cite(ev.id)}] bez kodu odcinka, pominięta")
        elif odcinek not in latest or (measured_at(ev)[0], ev.seq) >= (measured_at(latest[odcinek])[0], latest[odcinek].seq):
            latest[odcinek] = ev
    return latest


def _report_states(store, now: datetime) -> dict[str, tuple[str, datetime, list[str], str | None]]:
    """Stan odcinka z meldunków służb: (stan, czas najnowszego meldunku, zdarzenia, ostrzeżenie o sprzeczności)."""
    times = {
        ev.id: measured_at(ev)[0]
        for ev in store.all(type=EventType.status, subject=ROAD_SUBJECT)
        if ev.author == REPORTS_AUTHOR and not in_future(measured_at(ev)[0], now)
    }
    states = {}
    for fact in merge_reports(store).data["fakty"]:
        ids = [i for i in fact["event_ids"] if i in times]
        if fact["subject"] != ROAD_SUBJECT or fact["wartosc"] == "?" or not ids:
            continue
        states[fact["pole"]] = (fact["wartosc"], max(times[i] for i in ids), ids, fact["ostrzezenie"])
    return states


def road_network(store, now: datetime | None = None) -> Roads:
    """Sieć z drogi.xlsx (`od, do, odcinek, czas_min, stan`). Nowszy meldunek służby o odcinku zmienia jego stan.

    Węzłami grafu są wartości `od` i `do`, więc placówka jest osiągalna tylko wtedy, gdy któryś odcinek ją wymienia.
    """
    now = now or datetime.now(UTC)
    warnings: list[str] = []
    rows = _registry_rows(store, now, warnings)
    reports = _report_states(store, now)
    roads = []
    for odcinek in sorted(rows):
        ev = rows[odcinek]
        v = ev.value
        if not v.get("od") or not v.get("do"):
            warnings.append(f"{odcinek} [{_cite(ev.id)}]: brak od/do, odcinek pominięty")
            continue
        if not _number(v.get("czas_min")) or v["czas_min"] < 0:
            warnings.append(f"{odcinek} [{_cite(ev.id)}]: czas_min {v.get('czas_min')!r} nieczytelny, odcinek pominięty")
            continue
        stan, ids = v.get("stan") or "?", [ev.id]
        if odcinek in reports:
            r_stan, r_time, r_ids, r_warn = reports[odcinek]
            if r_time >= measured_at(ev)[0]:
                stan, ids = r_stan, ids + r_ids
            if r_warn:
                warnings.append(r_warn)
        if stan == "?":
            warnings.append(f"{odcinek} [{_cite(ev.id)}]: stan nieznany, liczę jak przejezdną")
        roads.append(Road(v["od"], v["do"], odcinek, float(v["czas_min"]), stan, tuple(ids)))
    for odcinek in sorted(set(reports) - set(rows)):
        warnings.append(f"meldunek o {odcinek} bez odcinka w drogi.xlsx – nie wiem, które węzły łączy")
    return Roads(roads, warnings)


def effective_roads(store, now: datetime | None = None) -> list[dict[str, Any]]:
    """Odcinki ze stanem po meldunkach służb, ta sama reguła co road_network (#182).

    czas_pomiaru to czas zdarzenia, które ustaliło stan: wygrany meldunek ma czas ≥ wiersza drogi.xlsx,
    więc to najpóźniejszy pomiar wśród event_ids odcinka.
    """
    events = {ev.id: ev for ev in store.all(type=EventType.status, subject=ROAD_SUBJECT)}
    return [{"od": r.od, "do": r.do, "odcinek": r.odcinek, "czas_min": r.czas_min, "stan": r.stan,
             "czas_pomiaru": max(measured_at(events[i])[0] for i in r.event_ids).isoformat(), "zrodla": r.zrodla}
            for r in road_network(store, now).roads]
