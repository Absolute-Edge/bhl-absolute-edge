"""Scenariusz „paliwo jest, prądu nie ma” przez komendy terminala (golab.cli.main), bez ACP i bez LLM."""

from __future__ import annotations

import io
from pathlib import Path

from golab.cli import main

ROOT = Path(__file__).parents[2]
STANY = str(ROOT / "data/stacja_orlik/stany.xlsx")
AGREGATY = str(ROOT / "data/gmina/agregaty.xlsx")
PROFILE = str(ROOT / "config/profiles/stacja_paliw.yaml")


def _run_to_plan(tmp_path: Path, capsys) -> tuple[str, str]:
    """Kroki 1-7: stacja → pakiet → gmina → blokada, prognoza i plan. Zwraca (katalog kluczy, baza gminy)."""
    keys, out, st_db, gmina_db = str(tmp_path / "keys"), tmp_path / "outbox", str(tmp_path / "st.db"), str(tmp_path / "g.db")
    for node in ("stacja-orlik", "gmina"):
        assert main(["keys", "--node", node, "--keys-dir", keys]) == 0
    for node in ("stacja-orlik", "gmina"):
        assert main(["trust", "--node", node, "--pub", f"{keys}/{node}.pub", "--keys-dir", keys]) == 0
    capsys.readouterr()

    assert main(["ingest", "--db", st_db, "--node", "stacja-orlik", STANY]) == 0
    assert main(["export", "--db", st_db, "--profile", PROFILE, "--to", "gmina", "--out", str(out), "--keys-dir", keys, "--yes"]) == 0
    (bundle,) = out.glob("*.golab")
    assert main(["import", "--db", gmina_db, "--node", "gmina", str(bundle), "--keys-dir", keys]) == 0
    assert main(["ingest", "--db", gmina_db, "--node", "gmina", AGREGATY]) == 0
    capsys.readouterr()

    assert main(["blocked", "--db", gmina_db, "--node", "gmina"]) == 0
    printed = capsys.readouterr().out
    assert "8000" in printed and "[ev:" in printed

    assert main(["forecast", "--db", gmina_db, "--node", "gmina"]) == 0
    printed = capsys.readouterr().out
    assert "AGR-P3" in printed and "3.75" in printed

    assert main(["plan", "--db", gmina_db, "--node", "gmina"]) == 0
    assert "192" in capsys.readouterr().out
    return keys, gmina_db


def test_mvp_flow_from_terminal(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    keys, gmina_db = _run_to_plan(tmp_path, capsys)

    assert main(["approve", "--db", gmina_db, "--node", "gmina", "--operator", "wojt", "--yes"]) == 0
    assert "zatwierdzony" in capsys.readouterr().out

    assert main(["deliver", "--db", gmina_db, "--node", "gmina", "--generator", "AGR-P3", "--liters", "90",
                 "--operator", "wojt", "--kierowca", "Jan", "--yes"]) == 0
    assert "AGR-P3" in capsys.readouterr().out

    assert main(["ledger", "--db", gmina_db, "--node", "gmina"]) == 0
    printed = capsys.readouterr().out
    assert "AGR-P3" in printed and "90" in printed


def test_approve_without_plan_is_readable_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    rc = main(["approve", "--db", str(tmp_path / "g.db"), "--node", "gmina", "--operator", "wojt", "--yes"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "golab approve: Nie ma planu" in captured.err
    assert "Traceback" not in captured.err


def test_approve_refusal_then_deliver_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _, gmina_db = _run_to_plan(tmp_path, capsys)

    monkeypatch.setattr("sys.stdin", io.StringIO("n\n"))
    assert main(["approve", "--db", gmina_db, "--node", "gmina", "--operator", "wojt"]) == 1
    assert "odrzucony" in capsys.readouterr().out

    assert main(["deliver", "--db", gmina_db, "--node", "gmina", "--generator", "AGR-P3", "--liters", "90",
                 "--operator", "wojt"]) == 1
    assert "zatwierdzonego" in capsys.readouterr().err


def test_deliver_asks_and_refusal_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _, gmina_db = _run_to_plan(tmp_path, capsys)
    assert main(["approve", "--db", gmina_db, "--node", "gmina", "--operator", "wojt", "--yes"]) == 0
    capsys.readouterr()

    monkeypatch.setattr("sys.stdin", io.StringIO("n\n"))
    assert main(["deliver", "--db", gmina_db, "--node", "gmina", "--generator", "AGR-P3", "--liters", "90",
                 "--operator", "wojt"]) == 1
    out = capsys.readouterr().out
    assert "Zapisać tankowanie AGR-P3: 90 l?" in out and "Brak zgody" in out

    assert main(["ledger", "--db", gmina_db, "--node", "gmina"]) == 0
    assert "Brak tankowań" in capsys.readouterr().out
