"""Wspólne kontrakty GołąbAI. Zmiany ogłaszamy na tablicy (issue #1) – zależą od nich wszystkie obszary."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "BlockedResource",
    "Bundle",
    "Event",
    "EventType",
    "FacilityProfile",
    "FuelingSlot",
    "Generator",
    "Plan",
    "PowerAssignment",
    "Source",
    "ToolResult",
    "event_id",
    "make_event",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(_Model):
    file: str = Field(description='Ścieżka względna do repo, np. "data/stacja_orlik/stany.xlsx"')
    locator: str = Field(description='Miejsce w pliku, np. "Stany!A2:C9" albo "00:12-00:19"')


class EventType(StrEnum):
    status = "status"
    need = "need"
    resource = "resource"
    plan = "plan"
    request = "request"
    offer = "offer"
    dispatch = "dispatch"
    delivery = "delivery"
    correction = "correction"
    notice = "notice"


class Event(_Model):
    id: str
    node: str = Field(description='"stacja-orlik" | "gmina"')
    seq: int = Field(ge=1, description="Kolejny numer zdarzenia w węźle, od 1")
    ts: datetime
    type: EventType
    subject: str = Field(description='"stan_stacji" | "agregat" | "plan_paliwowy" | "tankowanie" | ...')
    value: dict[str, Any]
    source: Source
    author: str
    sig: str | None = None


class FacilityProfile(_Model):
    typ: str
    node: str
    export: list[str] = Field(description="Biała lista kluczy value, które mogą wyjść z węzła")
    never: list[str] = Field(description="Klucze odrzucane zawsze, nawet jeśli trafią do export")
    resources: list[str] = []
    risks: list[str] = []


class Generator(_Model):
    id: str
    obiekt: str
    node: str
    moc_kw: float
    paliwo_litry: float
    pojemnosc_zbiornika_l: float
    spalanie_l_h: float
    krytyczny: bool
    mobilny: bool
    event_id: str = Field(description="Zdarzenie, z którego pochodzą te dane")


class BlockedResource(_Model):
    node: str
    fuel: dict[str, float] = Field(description='Np. {"on": 8000, "pb": 5000}')
    przylacze_agregatu: bool
    moc_przylacza_kw: float | None
    reason: str
    event_ids: list[str]


class PowerAssignment(_Model):
    generator_id: str
    to_node: str
    hours: float
    fuel_needed_l: float


class FuelingSlot(_Model):
    order: int
    generator_id: str
    obiekt: str
    hours_left: float
    liters: float
    event_ids: list[str]


class Plan(_Model):
    id: str
    status: Literal["proposed", "approved", "rejected"]
    power: PowerAssignment | None
    queue: list[FuelingSlot]
    warnings: list[str]
    source_event_ids: list[str]


class Bundle(_Model):
    id: str
    from_node: str
    to_node: str
    created: datetime
    events: list[Event]


class ToolResult(_Model):
    summary: str
    data: dict[str, Any]
    event_ids: list[str]


def event_id(node: str, type: EventType | str, subject: str, value: dict[str, Any], source: Source) -> str:
    """Id zależy od treści i źródła, nie od seq ani czasu, żeby ponowny import tego samego pliku nie dublował faktów.

    Dwa różne fakty o identycznej treści i źródle (np. dwa takie same tankowania) muszą się różnić
    w value (np. znacznik czasu) albo w source.locator.
    """
    payload = json.dumps(
        [node, str(type), subject, value, source.file, source.locator],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def make_event(
    node: str,
    seq: int,
    type: EventType | str,
    subject: str,
    value: dict[str, Any],
    source: Source,
    author: str,
    ts: datetime | None = None,
) -> Event:
    return Event(
        id=event_id(node, type, subject, value, source),
        node=node,
        seq=seq,
        ts=ts or datetime.now(UTC),
        type=EventType(type),
        subject=subject,
        value=value,
        source=source,
        author=author,
    )
