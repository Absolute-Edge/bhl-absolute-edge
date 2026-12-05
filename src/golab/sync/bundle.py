"""Pakiety .golab: eksport zdarzeń z węzła do pliku zstd i ich bezpieczny import na drugim węźle.

Opcjonalnie pakiet jest podpisany Ed25519 i zaszyfrowany SealedBox (PyNaCl); patrz golab.sync.crypto.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pydantic
import zstandard
from nacl.exceptions import BadSignatureError, CryptoError
from nacl.public import SealedBox
from pydantic import BaseModel

from golab.events.backup import auto_backup
from golab.events.store import EventStore
from golab.profiles import filter_for_export, load_profiles, offer_breakdown
from golab.schemas import Bundle, FacilityProfile, Source, event_id
from golab.sync.crypto import NodeKeys, PublicKeys

__all__ = [
    "ALLOW_UNSIGNED_ENV",
    "FOREIGN_ALLOWED",
    "MAGIC",
    "MAX_CLOCK_SKEW",
    "MAX_BUNDLE_BYTES",
    "BundleError",
    "ImportReport",
    "apply_bundle",
    "import_bundle",
    "offer_kept",
    "open_bundle",
    "preview_export",
    "unsigned_allowed",
    "write_bundle",
]

# Nagłówek pakietu podpisanego i zaszyfrowanego; zwykły zstd zaczyna się od 28 b5 2f fd.
MAGIC = b"GOLAB2"
MAX_BUNDLE_BYTES = 5 * 1024 * 1024
MAX_JSON_BYTES = 10 * MAX_BUNDLE_BYTES  # limit po dekompresji: ochrona przed zip-bombą
# Niepodpisane pakiety tylko po jawnym włączeniu (testy, szybkie demo); brak kluczy nie może ich po cichu wpuścić.
ALLOW_UNSIGNED_ENV = "GOLAB_ALLOW_UNSIGNED"
# Co obcy węzeł może nam zgłosić, wg typu jego profilu (config/profiles). Podpis mówi tylko, kto nadał pakiet,
# a nie co mu wolno: bez tej listy stacja mogłaby wnieść plan "approved", tankowanie albo nadpisać nasze agregaty.
# Rejestr, zależności, drogi, plany i ewidencja pochodzą wyłącznie z własnego węzła.
_STATION = frozenset({("status", "stan_stacji"), ("status", "odczyt_zeszytu")})  # MVP, bez zmian
_FACILITY = frozenset(
    {
        ("status", "stan_placowki"),
        ("status", "zapas"),
        ("offer", "oferta"),
        ("need", "potrzeba"),
        ("resource", "pojazd"),
        ("status", "odczyt_zeszytu"),
    }
)  # docs/wersja_v2.md §3.3
FOREIGN_ALLOWED: dict[str, frozenset[tuple[str, str]]] = {
    "stacja_paliw": _STATION,
    **dict.fromkeys(("dps", "apteka", "sklep", "wodociag", "firma_sprzet", "rolnik"), _FACILITY),
}
# Zdarzenie z przyszłości wygrywałoby "najnowszy" stan na zawsze; tyle rozjazdu zegarów tolerujemy.
MAX_CLOCK_SKEW = timedelta(minutes=10)


def unsigned_allowed() -> bool:
    return os.environ.get(ALLOW_UNSIGNED_ENV) == "1"


class BundleError(ValueError):
    pass


class ImportReport(BaseModel):
    added: int
    duplicates: int
    event_ids: list[str]  # wszystkie zdarzenia pakietu, także duplikaty, w kolejności z pakietu


def preview_export(
    store: EventStore,
    profile: FacilityProfile,
    to_node: str,
    known: dict[str, int] | None = None,
    *,
    now: datetime | None = None,
) -> Bundle:
    events = [e for e in store.all(node=profile.node) if e.seq > (known or {}).get(profile.node, 0)]
    events = [f for f in (filter_for_export(e, profile, now=now) for e in events) if f is not None]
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


def offer_kept(store: EventStore, bundle: Bundle, now: datetime | None = None) -> list[str]:
    # Co placówka zatrzymuje z oferty (rezerwa, zobowiązania), żeby owner widział, czego nie wysyła.
    lines = []
    for e in bundle.events:
        if e.subject != "oferta":
            continue
        original = store.get(e.value["_pochodzi_z"])
        if original is None:
            continue
        line = offer_breakdown(original.value, now)
        if line is not None:
            lines.append(line)
    return lines


def write_bundle(
    bundle: Bundle,
    out_dir: str | Path = "var/outbox",
    *,
    keys: NodeKeys | None = None,
    recipient: PublicKeys | None = None,
) -> Path:
    # Nazwy węzłów trafiają do nazwy pliku: bez tego to_node="../x" zapisałby plik poza out_dir.
    for node in (bundle.from_node, bundle.to_node):
        if not re.fullmatch(r"[\w-]+", node):
            raise BundleError(f"Niedozwolona nazwa węzła w nazwie pliku: {node!r}")
    if (keys is None) != (recipient is None):
        raise BundleError("Do szyfrowania potrzebne są oba: klucze nadawcy i klucz publiczny odbiorcy")
    if keys is not None and keys.node != bundle.from_node:
        raise BundleError(f"Klucze węzła {keys.node} nie pasują do nadawcy pakietu {bundle.from_node}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{bundle.from_node}__{bundle.to_node}__{bundle.id[:8]}.golab"
    payload = zstandard.ZstdCompressor(level=19).compress(bundle.model_dump_json().encode("utf-8"))
    if keys is not None and recipient is not None:
        # Nadawca jest w podpisanej części, więc odbiorca wie, którym kluczem sprawdzić podpis,
        # zanim cokolwiek sparsuje; całość w SealedBox, więc zgubiony pendrive nic nie ujawnia.
        payload = MAGIC + SealedBox(recipient.box).encrypt(
            keys.signing.sign(bundle.from_node.encode("utf-8") + b"\n" + payload)
        )
    path.write_bytes(payload)
    return path


def open_bundle(
    path: str | Path,
    node: str,
    *,
    keys: NodeKeys | None = None,
    trusted: dict[str, PublicKeys] | None = None,
    profiles: dict[str, FacilityProfile] | None = None,
) -> tuple[Bundle, str | None]:
    """Odczytuje i sprawdza pakiet bez zapisu do bazy; zwraca pakiet i zweryfikowanego nadawcę (None bez podpisu)."""
    path = Path(path)
    # Rozmiar sprawdzamy przed odczytem i deszyfrowaniem, żeby nie wczytywać dowolnie dużego pliku do pamięci.
    size = path.stat().st_size
    if size > MAX_BUNDLE_BYTES:
        raise BundleError(f"Pakiet {path.name} ma {size} B, limit {MAX_BUNDLE_BYTES} B")
    data = path.read_bytes()

    sender = None
    if data.startswith(MAGIC):
        if keys is None:
            raise BundleError(f"Pakiet {path.name} jest zaszyfrowany, a węzeł nie ma kluczy")
        try:
            signed = SealedBox(keys.box).decrypt(data[len(MAGIC) :])
        except CryptoError as exc:
            raise BundleError(
                f"Pakiet {path.name} nie daje się odszyfrować kluczem węzła {keys.node} "
                "(inny odbiorca albo uszkodzony plik)"
            ) from exc
        # Podpis Ed25519 to pierwsze 64 B; nadawca jest w podpisanej treści, ale ufamy mu dopiero po weryfikacji.
        sender_raw, sep, _ = signed[64:].partition(b"\n")
        sender = sender_raw.decode("utf-8", "replace")
        known = (trusted or {}).get(sender)
        if not sep or known is None:
            raise BundleError(
                f"Pakiet {path.name} pochodzi od nieznanego węzła {sender!r} (brak w rejestrze zaufanych)"
            )
        try:
            data = known.verify.verify(signed).partition(b"\n")[2]
        except BadSignatureError as exc:
            raise BundleError(f"Pakiet {path.name} ma nieprawidłowy podpis węzła {sender}") from exc
    elif keys is not None:
        # Węzeł z kluczami nie przyjmuje niepodpisanych pakietów, bo inaczej stary format omijałby podpis.
        raise BundleError(f"Pakiet {path.name} nie jest podpisany, a węzeł {keys.node} przyjmuje tylko podpisane")
    elif not unsigned_allowed():
        # Fail-closed: nowy laptop albo skasowany var/ nie może otworzyć węzła na pakiety od kogokolwiek.
        raise BundleError(
            f"Pakiet {path.name} nie jest podpisany, a węzeł nie ma kluczy. Wygeneruj klucze (golab keys, "
            f"golab trust) albo jawnie włącz tryb bez podpisu: {ALLOW_UNSIGNED_ENV}=1"
        )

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
    if bundle.to_node != node:
        raise BundleError(f"Pakiet {path.name} jest dla węzła {bundle.to_node}, a nasz to {node}")
    # Plik nie może dopisać zdarzeń do naszego własnego dziennika.
    if bundle.from_node == node:
        raise BundleError(f"Pakiet {path.name} pochodzi z własnego węzła {node}")
    if sender is not None and bundle.from_node != sender:
        raise BundleError(f"Pakiet {path.name} podpisał węzeł {sender}, a w treści nadawca to {bundle.from_node}")
    # Fail-closed: nadawca bez profilu nie ma żadnych praw do zgłaszania zdarzeń.
    profile = (profiles if profiles is not None else load_profiles()).get(bundle.from_node)
    if profile is None:
        raise BundleError(
            f"Pakiet {path.name} pochodzi od węzła {bundle.from_node}, który nie ma profilu w config/profiles/ "
            "(nieznany nadawca)"
        )
    allowed = FOREIGN_ALLOWED.get(profile.typ, frozenset())
    limit = datetime.now(UTC) + MAX_CLOCK_SKEW
    for e in bundle.events:
        # shortcut: bez przekazywania cudzych zdarzeń (relay DTN); podpis obejmuje cały pakiet,
        # więc relay wymagałby podpisu każdego zdarzenia (Event.sig)
        if e.node != bundle.from_node:
            raise BundleError(
                f"Pakiet {path.name} zawiera zdarzenie {e.id} z węzła {e.node}, a nadawca to {bundle.from_node}"
            )
        # Id liczymy od nowa: inaczej podrobione id przeszłoby bez podpisu, a kolizja z istniejącym
        # zdarzeniem zostałaby po cichu uznana za duplikat.
        if e.id != event_id(e.node, e.type, e.subject, e.value, e.source):
            raise BundleError(f"Pakiet {path.name} zawiera zdarzenie {e.id}, którego id nie zgadza się z treścią")
        if (e.type, e.subject) not in allowed:
            raise BundleError(
                f"Pakiet {path.name} zawiera zdarzenie {e.id} typu {e.type}/{e.subject}, "
                f"którego węzeł {e.node} (profil {profile.typ}) nie może zgłaszać innym węzłom"
            )
        # Czas bez strefy odrzucamy, a nie zgadujemy: zapisany wywaliłby planowanie (naive - aware → TypeError).
        if e.ts.utcoffset() is None:
            raise BundleError(f"Pakiet {path.name} zawiera zdarzenie {e.id} z czasem bez strefy ({e.ts.isoformat()})")
        if e.ts > limit:
            raise BundleError(
                f"Pakiet {path.name} zawiera zdarzenie {e.id} z czasem z przyszłości ({e.ts.isoformat()}), "
                f"tolerancja zegara to {MAX_CLOCK_SKEW}"
            )

    return bundle, sender


def apply_bundle(store: EventStore, bundle: Bundle, sender: str | None, path_name: str) -> ImportReport:
    """Zapisuje pakiet zwrócony przez open_bundle; innych pakietów nie podawać, bo tu nie ma kontroli zdarzeń.

    Ponowny zapis tego samego pakietu nie dodaje jego zdarzeń (same duplikaty), dopisuje tylko nowe import_pakietu.
    """
    # open_bundle sprawdzał to_node dla podanego węzła; inny store dopisałby cudzy pakiet.
    if bundle.to_node != store.node:
        raise BundleError(f"Pakiet {path_name} jest dla węzła {bundle.to_node}, a nasz to {store.node}")
    auto_backup(store, f"import_{bundle.from_node}")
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
            "plik": path_name,
            "podpisany": sender is not None,
            # id jest oparte na treści, więc bez znacznika czasu powtórny import identyczny
            # zostałby zdeduplikowany i zniknąłby z czarnej skrzynki.
            "zaimportowano": datetime.now(UTC).isoformat(),
        },
        Source(file=path_name, locator=bundle.id),
        "golab-sync",
    )
    return ImportReport(added=added, duplicates=duplicates, event_ids=[e.id for e in bundle.events])


def import_bundle(
    store: EventStore,
    path: str | Path,
    *,
    keys: NodeKeys | None = None,
    trusted: dict[str, PublicKeys] | None = None,
    profiles: dict[str, FacilityProfile] | None = None,
) -> ImportReport:
    path = Path(path)
    bundle, sender = open_bundle(path, store.node, keys=keys, trusted=trusted, profiles=profiles)
    return apply_bundle(store, bundle, sender, path.name)
