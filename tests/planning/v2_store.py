"""Gmina v2 (data/gmina_v2) na bieżącym zegarze: rejestr, graf, agregaty, meldunki i pakiety placówek (#183)."""

from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from golab.profiles import load_profiles
from golab.sync.bundle import apply_bundle, preview_export

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("gen_gmina_v2", REPO / "scripts" / "gen_gmina_v2.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)
GMINA_FILES = ("placowki", "zaleznosci", "drogi", "agregaty", "meldunki")


def build_v2(tmp_path) -> tuple[EventStore, datetime]:
    """Godziny README v2 liczone od „teraz”; czas z przyszłości jest odrzucany (#76), więc teraz = zegar."""
    teraz = datetime.now().replace(second=0, microsecond=0).astimezone()
    gen.generate(tmp_path, teraz.replace(tzinfo=None))
    gmina = EventStore(tmp_path / "gmina.db", "gmina")
    for name in GMINA_FILES + ("sluzby",):
        if (path := tmp_path / gen.BASE / f"{name}.xlsx").exists():  # sluzby.xlsx od #188
            ingest_source(gmina, path, root=tmp_path)
    profiles = load_profiles()
    for node in gen.FACILITIES:
        store = EventStore(tmp_path / f"{node}.db", node)
        ingest_source(store, tmp_path / gen.BASE / "placowki" / f"{node}.xlsx", root=tmp_path)
        apply_bundle(gmina, preview_export(store, profiles[node], "gmina"), None, f"{node}.golab")
        store.close()
    return gmina, teraz
