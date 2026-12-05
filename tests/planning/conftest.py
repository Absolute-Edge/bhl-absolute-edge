"""EventStore gminy po imporcie pakietu stacji i Excela agregatów (scenariusz z #3)."""

from __future__ import annotations

import pytest
from fuel_scenario import GENERATORS, add_generator, add_station

from golab.events.store import EventStore


@pytest.fixture
def empty_store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    yield s
    s.close()


@pytest.fixture
def store(empty_store):
    """Gmina po imporcie pakietu stacji i własnego Excela agregatów."""
    add_station(empty_store)
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, gen, row)
    return empty_store
