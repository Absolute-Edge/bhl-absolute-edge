import io
from pathlib import Path

from golab.cli import main
from golab.events.store import EventStore
from golab.schemas import Source
from golab.sync.crypto import generate_keys, trust

PROFILE = str(Path(__file__).parents[2] / "config/profiles/stacja_paliw.yaml")


def _station_db(tmp_path: Path) -> str:
    db = str(tmp_path / "stacja.db")
    store = EventStore(db, "stacja-orlik")
    store.new_event(
        "status",
        "stan_stacji",
        {"paliwo_on_litry": 8000, "dystrybutor_dziala": False, "cena_on": 7.19, "obroty_dzien": 41000},
        Source(file="data/stacja_orlik/stany.xlsx", locator="Stany!A2:C9"),
        "test",
    )
    store.close()
    return db


def test_signed_roundtrip_without_llm(tmp_path, capsys):
    keys, out, gmina_db = str(tmp_path / "keys"), tmp_path / "outbox", str(tmp_path / "gmina.db")
    db = _station_db(tmp_path)
    for node in ("stacja-orlik", "gmina"):
        assert main(["keys", "--node", node, "--keys-dir", keys]) == 0
    # Jeden rejestr zaufanych na test wystarcza: każdy węzeł zna klucz drugiego.
    for node in ("stacja-orlik", "gmina"):
        assert main(["trust", "--node", node, "--pub", f"{keys}/{node}.pub", "--keys-dir", keys]) == 0

    args = ["export", "--db", db, "--profile", PROFILE, "--to", "gmina", "--out", str(out), "--keys-dir", keys]
    assert main([*args, "--yes"]) == 0
    printed = capsys.readouterr().out
    assert "paliwo_on_litry=8000" in printed and "cena_on" not in printed and "obroty_dzien" not in printed
    (bundle,) = out.glob("*.golab")
    assert bundle.read_bytes().startswith(b"GOLAB2")

    imp = ["import", "--db", gmina_db, "--node", "gmina", str(bundle), "--keys-dir", keys]
    assert main(imp) == 0
    assert "dodane 1, duplikaty 0" in capsys.readouterr().out
    assert main(imp) == 0
    assert "dodane 0, duplikaty 1" in capsys.readouterr().out

    store = EventStore(gmina_db, "gmina")
    (ev,) = store.all(node="stacja-orlik")
    store.close()
    assert ev.value["paliwo_on_litry"] == 8000 and "cena_on" not in ev.value


def test_ledger_on_fresh_clone_creates_db_directory(tmp_path):
    db = tmp_path / "nowy" / "katalog" / "g.db"
    assert main(["ledger", "--db", str(db), "--node", "gmina"]) == 0
    assert db.is_file()


def test_sqlite_error_is_readable(tmp_path, capsys):
    # Katalog zamiast pliku bazy: sqlite3 go nie otworzy, CLI ma to powiedzieć bez tracebacku.
    assert main(["ledger", "--db", str(tmp_path), "--node", "gmina"]) == 1
    assert capsys.readouterr().err.startswith("golab ledger: ")


def test_export_without_consent_writes_nothing(tmp_path, monkeypatch, capsys):
    db, out = _station_db(tmp_path), tmp_path / "outbox"
    monkeypatch.setattr("sys.stdin", io.StringIO("n\n"))
    rc = main(["export", "--db", db, "--profile", PROFILE, "--to", "gmina", "--out", str(out), "--keys-dir", str(tmp_path / "k")])
    assert rc == 1
    assert "Anulowano" in capsys.readouterr().out
    assert not out.exists() or not any(out.iterdir())


def test_import_rejects_bad_file_but_keeps_going(tmp_path, capsys):
    db, out, gmina_db = _station_db(tmp_path), tmp_path / "outbox", str(tmp_path / "gmina.db")
    keys = str(tmp_path / "nokeys")
    assert main(["export", "--db", db, "--profile", PROFILE, "--to", "gmina", "--out", str(out), "--keys-dir", keys, "--yes"]) == 0
    (good,) = out.glob("*.golab")
    bad = tmp_path / "zly.golab"
    bad.write_bytes(b"to nie jest pakiet")

    assert main(["import", "--db", gmina_db, "--node", "gmina", str(bad), str(good), "--keys-dir", keys]) == 1
    captured = capsys.readouterr()
    assert "zly.golab: odrzucony" in captured.err
    assert "dodane 1" in captured.out


def test_signed_node_refuses_export_to_unknown_recipient(tmp_path, capsys):
    keys, db = str(tmp_path / "keys"), _station_db(tmp_path)
    assert main(["keys", "--node", "stacja-orlik", "--keys-dir", keys]) == 0
    rc = main(["export", "--db", db, "--profile", PROFILE, "--to", "gmina", "--out", str(tmp_path / "o"), "--keys-dir", keys, "--yes"])
    assert rc == 1
    assert "golab trust --node gmina" in capsys.readouterr().err


def test_ledger_empty(tmp_path, capsys):
    assert main(["ledger", "--db", str(tmp_path / "g.db"), "--node", "gmina"]) == 0
    assert "Brak tankowań" in capsys.readouterr().out


def test_unsigned_cli_roundtrip_prints_niepodpisany(tmp_path, capsys):
    db, out, gmina_db = _station_db(tmp_path), tmp_path / "outbox", str(tmp_path / "gmina.db")
    keys = str(tmp_path / "nokeys")  # brak katalogu kluczy; GOLAB_ALLOW_UNSIGNED=1 z fixture

    assert main(["export", "--db", db, "--profile", PROFILE, "--to", "gmina", "--out", str(out), "--keys-dir", keys, "--yes"]) == 0
    assert "NIEPODPISANY" in capsys.readouterr().out
    (bundle,) = out.glob("*.golab")

    assert main(["import", "--db", gmina_db, "--node", "gmina", str(bundle), "--keys-dir", keys]) == 0
    assert "NIEPODPISANY, dodane 1, duplikaty 0" in capsys.readouterr().out


def test_cli_without_keys_and_env_refuses(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GOLAB_ALLOW_UNSIGNED")
    db, out, gmina_db = _station_db(tmp_path), tmp_path / "outbox", str(tmp_path / "gmina.db")
    keys = str(tmp_path / "nokeys")

    rc = main(["export", "--db", db, "--profile", PROFILE, "--to", "gmina", "--out", str(out), "--keys-dir", keys, "--yes"])
    assert rc == 1
    assert not out.exists() or not any(out.iterdir())
    assert "golab keys --node" in capsys.readouterr().err

    bundle = tmp_path / "pakiet.golab"
    bundle.write_bytes(b"GOLAB2 cokolwiek")
    assert main(["import", "--db", gmina_db, "--node", "gmina", str(bundle), "--keys-dir", keys]) == 1
    assert not Path(gmina_db).exists()


def test_trusted_without_own_key_is_error(tmp_path, capsys):
    # Env ustawiony (fixture): brak własnego klucza przy rejestrze zaufanych nie może być obejściem.
    keys = tmp_path / "keys"
    other = generate_keys("stacja-orlik", tmp_path / "other")
    trust("stacja-orlik", other.public, keys / "trusted.json")
    db, out, gmina_db = _station_db(tmp_path), tmp_path / "outbox", str(tmp_path / "gmina.db")

    assert main(["import", "--db", gmina_db, "--node", "gmina", str(tmp_path / "x.golab"), "--keys-dir", str(keys)]) == 1
    err = capsys.readouterr().err
    assert "trusted.json" in err and "gmina.key" in err

    rc = main(["export", "--db", db, "--profile", PROFILE, "--to", "gmina", "--out", str(out), "--keys-dir", str(keys), "--yes"])
    assert rc == 1
    assert not out.exists() or not any(out.iterdir())
