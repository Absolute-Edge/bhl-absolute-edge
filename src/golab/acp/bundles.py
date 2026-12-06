"""Narzędzia pakietów .golab w ACP: profil eksportu, klucze węzła, podgląd, eksport i import."""

from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from golab.acp.base import GMINA, Approval, ToolContext, ToolError, inside_root
from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.schemas import FacilityProfile, ToolResult
from golab.sync.bundle import (
    ALLOW_UNSIGNED_ENV,
    BundleError,
    apply_bundle,
    open_bundle,
    preview_export,
    unsigned_allowed,
    write_bundle,
)
from golab.sync.crypto import KEYS_DIR, NodeKeys, PublicKeys, load_keys, load_trusted

if TYPE_CHECKING:
    from golab.acp.tools import BundleInput, NoInput

BUNDLE_DIRS = ("var/inbox", "var/outbox")
# Katalog, do którego export_bundle zapisuje pakiet, np. pendrive (#139). Względna ścieżka liczy się od katalogu projektu.
OUTBOX_ENV = "GOLAB_OUTBOX"


# Polecenia, po których placówka od razu woła export_bundle: qwen3.5:4b sam układał kroki eksportu niestabilnie (#222).
# Tylko tryb rozkazujący i bezokolicznik, żeby „czy wysłaliśmy pakiet?” albo „co wyjdzie w pakiecie?” szły do modelu.
_EXPORT_VERBS = frozenset({
    "przygotuj", "przygotować", "przygotowac", "wyślij", "wyslij", "wysłać", "wyslac", "zapisz", "zapisać", "zapisac",
    "eksportuj", "wyeksportuj", "wyeksportować", "wyeksportowac", "zrób", "zrob", "zrobić", "zrobic", "utwórz", "utworz",
    "spakuj", "wygeneruj",
})
_PREVIEW_WORDS = frozenset({"podgląd", "podglad", "pokaż", "pokaz", "wyjdzie", "wyjdą", "wyjda"})


def wants_export(text: str) -> bool:
    words = set(re.findall(r"\w+", text.lower()))
    return (
        any(w.startswith("pakiet") for w in words) and bool(words & _EXPORT_VERBS) and not words & _PREVIEW_WORDS
    )


def outbox_dir(ctx: ToolContext) -> Path:
    """Katalog pakietów z GOLAB_OUTBOX albo var/outbox. Pendrive musi być wpięty: nie zakładamy go jako folderu."""
    configured = os.environ.get(OUTBOX_ENV, "").strip()
    if not configured:
        return ctx.root / "var/outbox"
    path = ctx.root / Path(configured).expanduser()
    if not path.is_dir():
        raise ToolError(
            f"Nie ma katalogu {path} ({OUTBOX_ENV}): wepnij pendrive albo popraw ścieżkę. Nic nie zapisano."
        )
    return path


def _shown_out(ctx: ToolContext, path: Path) -> str:
    return path.relative_to(ctx.root).as_posix() if path.is_relative_to(ctx.root) else str(path)


def node_profile(ctx: ToolContext) -> FacilityProfile:
    for path in sorted((ctx.root / "config/profiles").glob("*.yaml")):
        profile = load_profile(path)
        if profile.node == ctx.node:
            return profile
    raise ToolError(f"Brak profilu eksportu dla węzła {ctx.node} w config/profiles/")


def keys_dir(ctx: ToolContext) -> Path:
    return ctx.root / (ctx.keys_dir or KEYS_DIR)


def _shown(ctx: ToolContext, path: Path) -> str:
    return path.relative_to(ctx.root).as_posix() if path.is_relative_to(ctx.root) else path.as_posix()


def _node_keys(ctx: ToolContext) -> NodeKeys | None:
    # Ta sama reguła co golab export/import (sync/cli.py): bez kluczy węzeł działa tylko w jawnym trybie testowym.
    kdir = keys_dir(ctx)
    shown = _shown(ctx, kdir)
    if (kdir / f"{ctx.node}.key").exists():
        return load_keys(ctx.node, kdir)
    if (kdir / "trusted.json").exists():
        raise ToolError(
            f"Jest {shown}/trusted.json, ale brak klucza węzła {shown}/{ctx.node}.key, więc pakiet nie zostanie "
            f"ani wysłany, ani przyjęty. Operator musi przywrócić klucz z kopii albo wygenerować nowy: "
            f"golab keys --node {ctx.node} (i golab trust u pozostałych węzłów)."
        )
    if not unsigned_allowed():
        raise ToolError(
            f"Węzeł {ctx.node} nie ma kluczy w {shown}/, a pakiety bez podpisu są wyłączone. Operator musi "
            f"wygenerować klucze: golab keys --node {ctx.node}, potem golab trust --node <inny węzeł> --pub <jego plik .pub>. "
            f"Tylko testy i szybkie demo: {ALLOW_UNSIGNED_ENV}=1."
        )
    return None


def _trusted(ctx: ToolContext) -> dict[str, PublicKeys]:
    return load_trusted(keys_dir(ctx) / "trusted.json")


def _bundle_summary(bundle, store: EventStore) -> ToolResult:
    origins = [e.value.get("_pochodzi_z", e.id) for e in bundle.events]
    keys = sorted({k for e in bundle.events for k in e.value if k != "_pochodzi_z"})
    lines = [f"Pakiet {bundle.from_node} → {bundle.to_node}: {len(bundle.events)} zdarzeń, pola: {', '.join(keys) or 'brak'}."]
    lines += [
        f"- {e.subject}: " + ", ".join(f"{k}={v}" for k, v in e.value.items() if k != "_pochodzi_z") + f" [ev:{o[:8]}]"
        for e, o in zip(bundle.events, origins)
    ]
    # Cytujemy oryginały z naszej bazy: zdarzenia po filtrze mają nowe id, których baza nie zna.
    return ToolResult(
        summary="\n".join(lines),
        data={"bundle_id": bundle.id, "to_node": bundle.to_node, "fields": keys, "events": len(bundle.events)},
        event_ids=[o for o in origins if store.get(o)],
    )


# Odbiorcy nie wybiera model: placówka wysyła tylko do gminy, a zmyślona nazwa węzła
# (np. „gmina-orlik”) dawała pakiet, którego gmina nigdy nie znajdzie.
def preview_tool(ctx: ToolContext, args: NoInput) -> ToolResult:
    return _bundle_summary(preview_export(ctx.store, node_profile(ctx), GMINA), ctx.store)


def export_tool(ctx: ToolContext, args: NoInput) -> Approval:
    # Zapisujemy dokładnie ten pakiet, który właściciel zobaczył w oknie zgody, a nie liczony od nowa.
    bundle = preview_export(ctx.store, node_profile(ctx), GMINA)
    if not bundle.events:
        raise ToolError("Nie ma czego wysłać: najpierw wczytaj Excel placówki (ingest_source).")
    keys = _node_keys(ctx)
    recipient = None
    if keys is not None:
        recipient = _trusted(ctx).get(bundle.to_node)
        if recipient is None:
            raise ToolError(
                f"Brak klucza węzła {bundle.to_node} w {_shown(ctx, keys_dir(ctx))}/trusted.json, więc pakietu nie da się zaszyfrować. "
                f"Operator musi dodać klucz: golab trust --node {bundle.to_node} --pub <plik .pub>."
            )
    out = outbox_dir(ctx)
    preview = _bundle_summary(bundle, ctx.store)
    sent = set(preview.data["fields"]) | {"_pochodzi_z"}
    kept = sorted({k for e in ctx.store.all(node=ctx.node) for k in e.value} - sent)
    text = "\n".join([
        preview.summary,
        f"Zostają w placówce (nie wychodzą): {', '.join(kept) or 'nic więcej'}.",
        f"Podpisany kluczem {ctx.node} i zaszyfrowany dla {bundle.to_node}." if keys
        else f"NIEPODPISANY: bez podpisu i szyfrowania (tryb testowy {ALLOW_UNSIGNED_ENV}=1).",
        f"Pakiet trafi do {_shown_out(ctx, out)}; zanosi go patrol do węzła {bundle.to_node}.",
    ])

    def allow() -> ToolResult:
        path = write_bundle(bundle, out, keys=keys, recipient=recipient)
        return preview.model_copy(update={"summary": f"Zapisano {_shown_out(ctx, path)}.\n{preview.summary}"})

    def reject() -> ToolResult:
        return ToolResult(
            summary=f"Brak zgody na eksport ({ctx.operator}). Pakiet nie został zapisany i nic nie opuściło placówki. "
            "Możesz pokazać podgląd (preview_export) albo poprosić o eksport ponownie.",
            data={"bundle_id": bundle.id, "decision": "rejected"},
            event_ids=[],
        )

    return Approval(
        title="Wysłać pakiet do gminy?",
        text=text,
        details={
            "bundle_id": bundle.id, "to_node": bundle.to_node, "fields": preview.data["fields"], "kept": kept,
            "signed": keys is not None, "encrypted": keys is not None,
        },
        on_allow=allow,
        on_reject=reject,
        allow_label="Wyślij pakiet",
        reject_label="Nie wysyłaj",
    )


def _newest_bundle(ctx: ToolContext) -> str:
    found = [p for d in BUNDLE_DIRS for p in (ctx.root / d).glob(f"*__{ctx.node}__*.golab")]
    if not found:
        raise ToolError(f"Brak pakietów dla węzła {ctx.node} w {' ani '.join(BUNDLE_DIRS)}")
    return max(found, key=lambda p: p.stat().st_mtime).relative_to(ctx.root).as_posix()


def import_tool(ctx: ToolContext, args: BundleInput) -> Approval:
    raw = args.path or _newest_bundle(ctx)
    keys = _node_keys(ctx)
    path = inside_root(ctx, raw)
    try:
        bundle, sender = open_bundle(path, ctx.node, keys=keys, trusted=_trusted(ctx))
    except BundleError as exc:
        raise ToolError(f"{exc}. Pakiet odrzucony, nic nie zostało zaimportowane.") from exc
    new = sum(ctx.store.get(e.id) is None for e in bundle.events)
    kinds = Counter(f"{e.type}/{e.subject}" for e in bundle.events)
    text = "\n".join([
        f"Pakiet od węzła {bundle.from_node}, utworzony {bundle.created:%Y-%m-%d %H:%M} UTC, plik {raw}.",
        f"Podpis węzła {sender} sprawdzony." if sender
        else f"NIEPODPISANY: nadawcy nie da się potwierdzić (tryb testowy {ALLOW_UNSIGNED_ENV}=1).",
        f"Zdarzenia: {len(bundle.events)} (nowe {new}, już w dzienniku {len(bundle.events) - new}).",
        *(f"- {kind}: {n}" for kind, n in sorted(kinds.items())),
    ])

    def allow() -> ToolResult:
        # Zapisujemy obiekt sprawdzony przez open_bundle, a nie plik czytany drugi raz.
        report = apply_bundle(ctx.store, bundle, sender, path.name)
        return ToolResult(
            summary=f"Zaimportowano {raw} ({'podpis sprawdzony' if sender else 'bez podpisu'}): "
            f"nowe zdarzenia {report.added}, duplikaty {report.duplicates}.",
            data={**report.model_dump(), "signed": sender is not None},
            event_ids=report.event_ids,
        )

    def reject() -> ToolResult:
        return ToolResult(
            summary=f"Brak zgody na import ({ctx.operator}). Nic nie zostało zaimportowane; plik {raw} zostaje na miejscu.",
            data={"bundle_id": bundle.id, "decision": "rejected"},
            event_ids=[],
        )

    return Approval(
        title=f"Zaimportować pakiet od {bundle.from_node}?",
        text=text,
        details={
            "bundle_id": bundle.id, "from_node": bundle.from_node, "path": raw, "signed": sender is not None,
            "events": len(bundle.events), "new": new, "kinds": dict(kinds),
        },
        on_allow=allow,
        on_reject=reject,
        allow_label="Importuj pakiet",
        reject_label="Nie importuj",
    )
