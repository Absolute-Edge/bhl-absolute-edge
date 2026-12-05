"""Automatyczne kopie zapasowe dziennika węzła: przed krytyczną zmianą, z wersjami, opcjonalnie na pendrive.

Kopia to cała baza węzła, także pola spoza białej listy. To nie jest pakiet eksportowy i nie wychodzi z węzła.
"""

# shortcut: kopie są nieszyfrowane (ceny, obroty, czarna skrzynka w jawnym SQLite), więc GOLAB_BACKUP_DIR
# na pendrivie ujawnia całą bazę po zgubieniu; szyfrować kluczem węzła (SecretBox), gdy kopie wyjdą poza laptop (#63, B11).

from __future__ import annotations

import logging
import os
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from golab.events.store import EventStore

__all__ = ["KEEP", "auto_backup", "backup", "backup_dir", "list_backups", "restore"]

KEEP = 50  # ostatnich kopii na węzeł; starsze są usuwane
log = logging.getLogger(__name__)


def backup_dir(store: EventStore) -> Path:
    # GOLAB_BACKUP_DIR pozwala trzymać kopie na zewnętrznym nośniku, który przeżyje awarię laptopa.
    return Path(os.environ.get("GOLAB_BACKUP_DIR") or store.path.parent / "backup")


def list_backups(node: str, dest: str | Path) -> list[Path]:
    """Kopie węzła od najstarszej do najnowszej (znacznik czasu w nazwie sortuje się leksykalnie)."""
    return sorted(Path(dest).glob(f"{node}__*.db"))


def backup(store: EventStore, reason: str, dest: str | Path | None = None) -> Path:
    dest = Path(dest) if dest is not None else backup_dir(store)
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = dest / f"{store.node}__{stamp}__{re.sub(r'[^\w-]+', '_', reason)[:40]}.db"
    store.backup_to(path)
    for old in list_backups(store.node, dest)[:-KEEP]:
        old.unlink(missing_ok=True)
    return path


def auto_backup(store: EventStore, reason: str) -> Path | None:
    """Kopia przed krytyczną zmianą. Brak nośnika nie może zatrzymać pracy węzła w kryzysie, więc tylko ostrzegamy."""
    if str(store.path) == ":memory:":
        return None
    try:
        return backup(store, reason)
    except (OSError, sqlite3.Error) as exc:
        log.warning("Kopia zapasowa przed %s nie powiodła się: %s", reason, exc)
        return None


def restore(source: str | Path, db: str | Path, node: str, *, force: bool = False) -> Path | None:
    """Przywraca bazę z kopii. Zwraca ścieżkę kopii obecnej bazy zrobionej przed nadpisaniem (albo None)."""
    source, db = Path(source), Path(db)
    if not source.is_file():
        raise ValueError(f"Nie ma pliku kopii {source}")
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        # Uszkodzona kopia nie może nadpisać działającej bazy.
        try:
            ok = src.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            nodes = {n for (n,) in src.execute("SELECT DISTINCT node FROM events")}
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"{source.name} nie jest kopią dziennika GołąbAI: {exc}") from exc
        if not ok:
            raise ValueError(f"Kopia {source.name} jest uszkodzona (integrity_check)")
        # Kopia innego węzła podmieniłaby mu tożsamość i numerację seq.
        if nodes and node not in nodes:
            raise ValueError(f"Kopia {source.name} nie zawiera zdarzeń węzła {node}")
        saved = None
        if db.exists():
            if not force:
                raise ValueError(f"Baza {db} istnieje; użyj --force (obecna baza zostanie najpierw skopiowana)")
            current = EventStore(db, node)
            try:
                saved = backup(current, "przed_przywroceniem")
            finally:
                current.close()
        target = sqlite3.connect(db)
        try:
            src.backup(target)
        finally:
            target.close()
        return saved
    finally:
        src.close()
