"""Profil obiektu i filtr eksportu: z węzła wychodzą tylko klucze z białej listy profilu."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from golab.profiles.offer import compute_offer, offer_breakdown
from golab.schemas import Event, FacilityProfile, event_id

__all__ = [
    "PROFILES_DIR",
    "compute_offer",
    "filter_for_export",
    "load_profile",
    "load_profiles",
    "offer_breakdown",
]

PROFILES_DIR = Path(__file__).resolve().parents[3] / "config" / "profiles"  # katalog konfiguracji w repo

_EVENT_ID = re.compile(r"[0-9a-f]{64}")  # format event_id (sha256 hex)


def load_profile(path: str | Path) -> FacilityProfile:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return FacilityProfile.model_validate(data)


def load_profiles(directory: str | Path = PROFILES_DIR) -> dict[str, FacilityProfile]:
    profiles: dict[str, FacilityProfile] = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        profile = load_profile(path)
        if profile.node in profiles:
            raise ValueError(f"Dwa profile dla węzła {profile.node}: {path.name}")
        profiles[profile.node] = profile
    return profiles


def _filter(obj: Any, allowed: set[str], banned: set[str]) -> Any:
    # Ta sama biała lista na każdym poziomie zagnieżdżenia: celowo, nieznany klucz nigdy nie wycieknie.
    if isinstance(obj, dict):
        return {k: _filter(v, allowed, banned) for k, v in obj.items() if k in allowed and k not in banned}
    if isinstance(obj, list):
        return [_filter(x, allowed, banned) for x in obj]
    return obj


def filter_for_export(event: Event, profile: FacilityProfile, *, now: datetime | None = None) -> Event | None:
    # Arkusz klientów nie może opuścić węzła, a sama lokalizacja by o nim mówiła.
    if "klienci" in event.source.locator.casefold():
        return None
    raw = event.value
    # Surowy wiersz oferty nie wychodzi; wychodzi tylko wynik (ilość do oddania), a niepoprawny nie wychodzi wcale.
    if (event.type, event.subject) == ("offer", "oferta"):
        raw = compute_offer(raw, now)
        if raw is None:
            return None
    # Niepotwierdzony odczyt (każdego rodzaju, też z literówką w "zdjecie") zostaje w placówce, dopóki człowiek go nie sprawdzi.
    if "odczyt" in event.value and event.value.get("potwierdzone") is not True:
        return None
    value = _filter(raw, set(profile.export), set(profile.never))
    if not value:
        return None
    # Gmina musi wiedzieć, że liczba pochodzi ze zdjęcia. Wartości sprawdzane, nie kopiowane, żeby nie przemycić nazwiska;
    # potwierdzil/wpisal (osoby) wychodzą tylko przez białą listę profilu.
    if event.value.get("odczyt") == "zdjecie":
        value.update(odczyt="zdjecie", potwierdzone=True)
        potwierdza = event.value.get("potwierdza")
        if isinstance(potwierdza, str) and _EVENT_ID.fullmatch(potwierdza):
            value["potwierdza"] = potwierdza
    # Dopiero po filtrze: filtr nie usunie znacznika, a podrobiony _pochodzi_z z oryginału zostanie wycięty.
    value["_pochodzi_z"] = event.id
    return event.model_copy(
        update={
            "id": event_id(event.node, event.type, event.subject, value, event.source),
            "value": value,
            "sig": None,  # podpis oryginału nie obejmuje nowej treści
        }
    )
