"""Narzędzia pakietów .golab w ACP: profil eksportu, klucze węzła, podgląd, eksport i import."""

from __future__ import annotations

from typing import TYPE_CHECKING

from golab.acp.base import GMINA, Approval, ToolContext, ToolError, inside_root
from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.schemas import FacilityProfile, ToolResult
from golab.sync.bundle import (
    ALLOW_UNSIGNED_ENV,
    BundleError,
    import_bundle,
    preview_export,
    unsigned_allowed,
    write_bundle,
)
from golab.sync.crypto import KEYS_DIR, NodeKeys, PublicKeys, load_keys, load_trusted

if TYPE_CHECKING:
    from golab.acp.tools import BundleInput, NoInput

BUNDLE_DIRS = ("var/inbox", "var/outbox")


def node_profile(ctx: ToolContext) -> FacilityProfile:
    for path in sorted((ctx.root / "config/profiles").glob("*.yaml")):
        profile = load_profile(path)
        if profile.node == ctx.node:
            return profile
    raise ToolError(f"Brak profilu eksportu dla węzła {ctx.node} w config/profiles/")


def _node_keys(ctx: ToolContext) -> NodeKeys | None:
    # Ta sama reguła co golab export/import (sync/cli.py): bez kluczy węzeł działa tylko w jawnym trybie testowym.
    keys_dir = ctx.root / KEYS_DIR
    if (keys_dir / f"{ctx.node}.key").exists():
        return load_keys(ctx.node, keys_dir)
    if (keys_dir / "trusted.json").exists():
        raise ToolError(
            f"Jest {KEYS_DIR}/trusted.json, ale brak klucza węzła {KEYS_DIR}/{ctx.node}.key, więc pakiet nie zostanie "
            f"ani wysłany, ani przyjęty. Operator musi przywrócić klucz z kopii albo wygenerować nowy: "
            f"golab keys --node {ctx.node} (i golab trust u pozostałych węzłów)."
        )
    if not unsigned_allowed():
        raise ToolError(
            f"Węzeł {ctx.node} nie ma kluczy w {KEYS_DIR}/, a pakiety bez podpisu są wyłączone. Operator musi "
            f"wygenerować klucze: golab keys --node {ctx.node}, potem golab trust --node <inny węzeł> --pub <jego plik .pub>. "
            f"Tylko testy i szybkie demo: {ALLOW_UNSIGNED_ENV}=1."
        )
    return None


def _trusted(ctx: ToolContext) -> dict[str, PublicKeys]:
    return load_trusted(ctx.root / KEYS_DIR / "trusted.json")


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


# Odbiorcy nie wybiera model: w MVP stacja wysyła tylko do gminy, a zmyślona nazwa węzła
# (np. „gmina-orlik”) dawała pakiet, którego gmina nigdy nie znajdzie.
def preview_tool(ctx: ToolContext, args: NoInput) -> ToolResult:
    return _bundle_summary(preview_export(ctx.store, node_profile(ctx), GMINA), ctx.store)


def export_tool(ctx: ToolContext, args: NoInput) -> Approval:
    # Zapisujemy dokładnie ten pakiet, który właściciel zobaczył w oknie zgody, a nie liczony od nowa.
    bundle = preview_export(ctx.store, node_profile(ctx), GMINA)
    if not bundle.events:
        raise ToolError("Nie ma czego wysłać: najpierw wczytaj Excel stacji (ingest_source).")
    keys = _node_keys(ctx)
    recipient = None
    if keys is not None:
        recipient = _trusted(ctx).get(bundle.to_node)
        if recipient is None:
            raise ToolError(
                f"Brak klucza węzła {bundle.to_node} w {KEYS_DIR}/trusted.json, więc pakietu nie da się zaszyfrować. "
                f"Operator musi dodać klucz: golab trust --node {bundle.to_node} --pub <plik .pub>."
            )
    preview = _bundle_summary(bundle, ctx.store)
    sent = set(preview.data["fields"]) | {"_pochodzi_z"}
    kept = sorted({k for e in ctx.store.all(node=ctx.node) for k in e.value} - sent)
    text = "\n".join([
        preview.summary,
        f"Zostają na stacji (nie wychodzą): {', '.join(kept) or 'nic więcej'}.",
        f"Podpisany kluczem {ctx.node} i zaszyfrowany dla {bundle.to_node}." if keys
        else f"NIEPODPISANY: bez podpisu i szyfrowania (tryb testowy {ALLOW_UNSIGNED_ENV}=1).",
        f"Pakiet trafi do var/outbox; zanosi go patrol do węzła {bundle.to_node}.",
    ])

    def allow() -> ToolResult:
        path = write_bundle(bundle, ctx.root / "var/outbox", keys=keys, recipient=recipient)
        return preview.model_copy(update={"summary": f"Zapisano {path.relative_to(ctx.root)}.\n{preview.summary}"})

    def reject() -> ToolResult:
        return ToolResult(
            summary=f"Brak zgody na eksport ({ctx.operator}). Pakiet nie został zapisany i nic nie opuściło stacji. "
            "Możesz pokazać podgląd (preview_export) albo poprosić o eksport ponownie.",
            data={"bundle_id": bundle.id, "decision": "rejected"},
            event_ids=[],
        )

    return Approval(
        title=f"Wysłać pakiet do {bundle.to_node}?",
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
    return str(max(found, key=lambda p: p.stat().st_mtime).relative_to(ctx.root))


def import_tool(ctx: ToolContext, args: BundleInput) -> ToolResult:
    raw = args.path or _newest_bundle(ctx)
    keys = _node_keys(ctx)
    try:
        report = import_bundle(ctx.store, inside_root(ctx, raw), keys=keys, trusted=_trusted(ctx))
    except BundleError as exc:
        raise ToolError(f"{exc}. Pakiet odrzucony, nic nie zostało zaimportowane.") from exc
    # Węzeł z kluczami przyjmuje tylko podpisane pakiety, a bez kluczy tylko niepodpisane.
    signed = keys is not None
    return ToolResult(
        summary=f"Zaimportowano {raw} ({'podpis sprawdzony' if signed else 'bez podpisu'}): "
        f"nowe zdarzenia {report.added}, duplikaty {report.duplicates}.",
        data={**report.model_dump(), "signed": signed},
        event_ids=report.event_ids,
    )
