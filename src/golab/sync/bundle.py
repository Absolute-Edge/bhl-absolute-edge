"""Pakiety .golab: eksport zdarzeń z węzła do pliku zstd i ich bezpieczny import na drugim węźle."""

from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pydantic
import zstandard
from pydantic import BaseModel

from golab.events.store import EventStore
from golab.profiles import filter_for_export
from golab.schemas import Bundle, FacilityProfile, Source

__all__ = ["BundleError", "ImportReport", "MAX_BUNDLE_BYTES", "import_bundle", "preview_export", "write_bundle"]

MAX_BUNDLE_BYTES = 5 * 1024 * 1024
MAX_JSON_BYTES = 10 * MAX_BUNDLE_BYTES  # limit po dekompresji: ochrona przed zip-bombą


class BundleError(ValueError):
    pass


class ImportReport(BaseModel):
    added: int
    duplicates: int
    event_ids: list[str]  # wszystkie zdarzenia pakietu, także duplikaty, w kolejności z pakietu


def preview_export(
    store: EventStore, profile: FacilityProfile, to_node: str, known: dict[str, int] | None = None
) -> Bundle:
    events = [e for e in store.all(node=profile.node) if e.seq > (known or {}).get(profile.node, 0)]
    events = [f for f in (filter_for_export(e, profile) for e in events) if f is not None]
    # Ten sam zbiór zdarzeń dla tego samego odbiorcy daje ten sam id i nazwę pliku,
    # więc odbiorca widzi, że to ten sam pakiet, a nie nowy.
    bundle_id = hashlib.sha256(
        json.dumps([profile.node, to_node, [e.id for e in events]]).encode("utf-8")
    ).hexdigest()
    return Bundle(
        id=bundle_id,
        from_node=profile.node,
        to_node=to_node,
        created=datetime.now(UTC),
        events=events,
    )


def write_bundle(bundle: Bundle, out_dir: str | Path = "var/outbox") -> Path:
    # Nazwy węzłów trafiają do nazwy pliku: bez tego to_node="../x" zapisałby plik poza out_dir.
    for node in (bundle.from_node, bundle.to_node):
        if not re.fullmatch(r"[\w-]+", node):
            raise BundleError(f"Niedozwolona nazwa węzła w nazwie pliku: {node!r}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{bundle.from_node}__{bundle.to_node}__{bundle.id[:8]}.golab"
    path.write_bytes(zstandard.ZstdCompressor(level=19).compress(bundle.model_dump_json().encode("utf-8")))
    return path


def import_bundle(store: EventStore, path: str | Path) -> ImportReport:
    path = Path(path)
    # Rozmiar sprawdzamy przed odczytem, żeby nie wczytywać dowolnie dużego pliku do pamięci.
    size = path.stat().st_size
    if size > MAX_BUNDLE_BYTES:
        raise BundleError(f"Pakiet {path.name} ma {size} B, limit {MAX_BUNDLE_BYTES} B")
    data = path.read_bytes()

    # Twardy limit działa niezależnie od tego, co deklaruje nagłówek ramki zstd.
    try:
        raw = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data)).read(MAX_JSON_BYTES + 1)
    except zstandard.ZstdError as exc:
        raise BundleError(f"Pakiet {path.name} nie jest poprawnym plikiem .golab (zstd): {exc}") from exc
    if len(raw) > MAX_JSON_BYTES:
        raise BundleError(f"Pakiet {path.name} jest za duży po dekompresji (limit {MAX_JSON_BYTES} B)")
    if not raw:
        raise BundleError(f"Pakiet {path.name} jest pusty")

    # ValidationError obejmuje też uszkodzony JSON.
    try:
        bundle = Bundle.model_validate_json(raw)
    except pydantic.ValidationError as exc:
        raise BundleError(
            f"Pakiet {path.name} ma niepoprawną treść ({exc.error_count()} błędów): {exc.errors()[0]['msg']}"
        ) from exc

    # Wszystkie kontrole przed pierwszym zapisem: częściowy import byłby gorszy niż odrzucenie pliku.
    if bundle.to_node != store.node:
        raise BundleError(f"Pakiet {path.name} jest dla węzła {bundle.to_node}, a nasz to {store.node}")
    # Plik nie może dopisać zdarzeń do naszego własnego dziennika.
    if bundle.from_node == store.node:
        raise BundleError(f"Pakiet {path.name} pochodzi z własnego węzła {store.node}")
    for e in bundle.events:
        # shortcut: bez przekazywania cudzych zdarzeń (relay DTN), zmienić razem z podpisem PyNaCl (P1)
        if e.node != bundle.from_node:
            raise BundleError(
                f"Pakiet {path.name} zawiera zdarzenie {e.id} z węzła {e.node}, a nadawca to {bundle.from_node}"
            )

    added = sum(store.append(e) for e in bundle.events)
    duplicates = len(bundle.events) - added
    store.new_event(
        "status",
        "import_pakietu",
        {
            "od": bundle.from_node,
            "pakiet": bundle.id,
            "utworzony": bundle.created.isoformat(),
            "zdarzen": len(bundle.events),
            "dodane": added,
            "duplikaty": duplicates,
            "plik": path.name,
            # id jest oparte na treści, więc bez znacznika czasu powtórny import identyczny
            # zostałby zdeduplikowany i zniknąłby z czarnej skrzynki.
            "zaimportowano": datetime.now(UTC).isoformat(),
        },
        Source(file=path.name, locator=bundle.id),
        "golab-sync",
    )
    return ImportReport(added=added, duplicates=duplicates, event_ids=[e.id for e in bundle.events])
