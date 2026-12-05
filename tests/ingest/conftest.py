"""Świeży EventStore i mini-Excele w tmp_path (do czasu danych z #4)."""

from __future__ import annotations

from pathlib import Path

import pytest
from excel_builders import write_generators_xlsx, write_station_xlsx

from golab.events.store import EventStore


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    yield s
    s.close()


@pytest.fixture
def station_xlsx(tmp_path) -> Path:
    return write_station_xlsx(tmp_path / "stany.xlsx")


@pytest.fixture
def generators_xlsx(tmp_path) -> Path:
    return write_generators_xlsx(tmp_path / "agregaty.xlsx")
