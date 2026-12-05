"""Dane scenariusza „paliwo jest, prądu nie ma” (liczby z #3) i helpery dopisujące je jako zdarzenia."""

from __future__ import annotations

from golab.events.store import EventStore
from golab.schemas import Source, make_event

STATION_VALUE = {
    "paliwo_on_litry": 8000.0,
    "paliwo_pb_litry": 5000.0,
    "dystrybutor_dziala": False,
    "terminal_platniczy_dziala": False,
    "przylacze_agregatu": True,
    "moc_przylacza_kw": 20.0,
}

GENERATORS = [
    {"id": "AGR-P3", "obiekt": "Pompownia P3", "node": "wodociag", "moc_kw": 25.0, "paliwo_litry": 30.0,
     "pojemnosc_zbiornika_l": 120.0, "spalanie_l_h": 8.0, "krytyczny": True, "mobilny": False},
    {"id": "AGR-SZTAB", "obiekt": "Sztab gminy", "node": "gmina", "moc_kw": 10.0, "paliwo_litry": 20.0,
     "pojemnosc_zbiornika_l": 80.0, "spalanie_l_h": 4.0, "krytyczny": True, "mobilny": False},
    {"id": "AGR-DPS", "obiekt": "DPS Leśna", "node": "dps-lesna", "moc_kw": 8.0, "paliwo_litry": 18.0,
     "pojemnosc_zbiornika_l": 60.0, "spalanie_l_h": 3.0, "krytyczny": True, "mobilny": False},
    {"id": "AGR-ZK", "obiekt": "Zakład komunalny", "node": "gmina", "moc_kw": 30.0, "paliwo_litry": 60.0,
     "pojemnosc_zbiornika_l": 100.0, "spalanie_l_h": 7.0, "krytyczny": False, "mobilny": True},
]

STATION_SRC = Source(file="data/stacja_orlik/stany.xlsx", locator="Stany!A2:C9")


STATION_NODE = "stacja-orlik"


def add_station(store: EventStore, value: dict | None = None, locator: str = "Stany!A2:C9", node: str = STATION_NODE):
    """Stan stacji tak, jak przychodzi w pakiecie: zdarzenie węzła stacji, nie gminy."""
    seq = len(store.all(node=node)) + 1
    ev = make_event(node, seq, "status", "stan_stacji", value or STATION_VALUE, Source(file=STATION_SRC.file, locator=locator), "kierownik stacji")
    store.append(ev)
    return ev


def add_generator(store: EventStore, value: dict, row: int):
    return store.new_event("status", "agregat", value, Source(file="data/gmina/agregaty.xlsx", locator=f"Agregaty!A{row}:I{row}"), "test")
