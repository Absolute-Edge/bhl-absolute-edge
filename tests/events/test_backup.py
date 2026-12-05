import sqlite3

import pytest

from golab.cli import main
from golab.events import backup as bk
from golab.events.store import EventStore
from golab.schemas import Source

SRC = Source(file="data/gmina/agregaty.xlsx", locator="Agregaty!A2:I5")


def _store(tmp_path, node="gmina", n=1):
    store = EventStore(tmp_path / f"{node}.db", node)
    for i in range(n):
        store.new_event("status", "agregat", {"id": f"AGR-{i}", "paliwo_litry": 30.0 + i}, SRC, "test")
    return store


def test_backup_is_full_copy_and_restore_brings_events_back(tmp_path):
    store = _store(tmp_path, n=2)
    copy = bk.backup(store, "test", tmp_path / "kopie")
    store.new_event("status", "agregat", {"id": "AGR-PO-KOPII", "paliwo_litry": 1.0}, SRC, "test")
    store.close()

    saved = bk.restore(copy, tmp_path / "gmina.db", "gmina", force=True)

    restored = EventStore(tmp_path / "gmina.db", "gmina")
    assert [e.value["id"] for e in restored.all()] == ["AGR-0", "AGR-1"]
    restored.close()
    # Stan sprzed przywrócenia nie ginie: ma własną kopię z trzema zdarzeniami.
    assert saved is not None and "przed_przywroceniem" in saved.name
    assert sqlite3.connect(saved).execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3


def test_restore_refuses_existing_db_without_force(tmp_path):
    store = _store(tmp_path)
    copy = bk.backup(store, "test", tmp_path / "kopie")
    store.close()
    with pytest.raises(ValueError, match="--force"):
        bk.restore(copy, tmp_path / "gmina.db", "gmina")


def test_restore_rejects_corrupt_or_foreign_copy(tmp_path):
    bad = tmp_path / "zla.db"
    bad.write_bytes(b"to nie jest baza" * 100)
    with pytest.raises(ValueError, match="nie jest kopią"):
        bk.restore(bad, tmp_path / "nowa.db", "gmina")

    stacja = _store(tmp_path, node="stacja-orlik")
    copy = bk.backup(stacja, "test", tmp_path / "kopie")
    stacja.close()
    with pytest.raises(ValueError, match="nie zawiera zdarzeń węzła gmina"):
        bk.restore(copy, tmp_path / "nowa.db", "gmina")
    assert not (tmp_path / "nowa.db").exists()


def test_rotation_keeps_last_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "KEEP", 3)
    store = _store(tmp_path)
    paths = [bk.backup(store, f"v{i}", tmp_path / "kopie") for i in range(5)]
    store.close()
    assert bk.list_backups("gmina", tmp_path / "kopie") == paths[-3:]


def test_auto_backup_goes_to_env_dir_and_never_raises(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setenv("GOLAB_BACKUP_DIR", str(tmp_path / "pendrive"))
    assert bk.auto_backup(store, "import_stacja-orlik").parent == tmp_path / "pendrive"

    # Pendrive wyjęty: plik w miejscu katalogu, kopia się nie uda, ale praca węzła idzie dalej.
    blocked = tmp_path / "wyjety"
    blocked.write_text("")
    monkeypatch.setenv("GOLAB_BACKUP_DIR", str(blocked))
    assert bk.auto_backup(store, "record_delivery") is None
    store.close()


def test_cli_backup_and_restore(tmp_path, capsys):
    _store(tmp_path).close()
    db, kopie = str(tmp_path / "gmina.db"), tmp_path / "kopie"
    assert main(["backup", "--db", db, "--node", "gmina", "--to", str(kopie)]) == 0
    (copy,) = kopie.glob("gmina__*.db")
    assert main(["restore", "--db", db, "--node", "gmina", "--from", str(copy)]) == 1
    assert "--force" in capsys.readouterr().err
    assert main(["restore", "--db", db, "--node", "gmina", "--from", str(copy), "--force"]) == 0


def test_import_bundle_backs_up_before_writing(tmp_path, monkeypatch):
    from pathlib import Path

    from golab.profiles import load_profile
    from golab.sync.bundle import import_bundle, preview_export, write_bundle

    monkeypatch.delenv("GOLAB_BACKUP_DIR", raising=False)
    profile = load_profile(Path(__file__).parents[2] / "config/profiles/stacja_paliw.yaml")
    stacja = EventStore(tmp_path / "stacja.db", "stacja-orlik")
    stacja.new_event("status", "stan_stacji", {"paliwo_on_litry": 8000}, Source(file="x.xlsx", locator="Stany!A2"), "t")
    path = write_bundle(preview_export(stacja, profile, "gmina"), tmp_path / "out")
    gmina = _store(tmp_path)

    import_bundle(gmina, path)

    (copy,) = bk.list_backups("gmina", tmp_path / "backup")
    assert "import_stacja-orlik" in copy.name
    # Kopia jest sprzed importu: ma tylko własne zdarzenie gminy.
    assert sqlite3.connect(copy).execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    stacja.close()
    gmina.close()
