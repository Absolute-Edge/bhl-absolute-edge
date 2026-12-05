"""Typy wspólne dla narzędzi agenta: kontekst węzła, błąd dla modelu i okno zgody."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.schemas import ToolResult

GMINA = "gmina"


class ToolError(Exception):
    """Błąd, który model może naprawić (zła ścieżka, nieznany plan): trafia do niego jako wynik narzędzia."""


@dataclass
class ToolContext:
    store: EventStore
    node: str
    root: Path
    operator: str
    box: BlackBox | None = None
    keys_dir: Path | None = None
    source: str | None = None


@dataclass(frozen=True)
class Approval:
    """Wynik narzędzia, które wymaga zgody: co pokazać w oknie session/request_permission i co zrobić po decyzji."""

    title: str
    text: str
    details: dict[str, Any]
    on_allow: Callable[[], ToolResult]
    on_reject: Callable[[], ToolResult]
    allow_label: str = "Zatwierdź"
    reject_label: str = "Odrzuć"


def inside_root(ctx: ToolContext, raw: str) -> Path:
    path = (ctx.root / raw).resolve()
    if not path.is_relative_to(ctx.root.resolve()):
        raise ToolError(f"Ścieżka {raw} wychodzi poza katalog projektu")
    if not path.is_file():
        raise ToolError(f"Nie ma pliku {raw}")
    return path
