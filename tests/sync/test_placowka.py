"""golab placowka: agent w terminalu, zgoda operatora i pakiet na pendrive, bez JetBrains Air."""

import json
import shutil
import threading
import urllib.request
from pathlib import Path

import pytest

import golab.sync.placowka as placowka
from golab.acp.bundles import OUTBOX_ENV
from golab.cli import main
from golab.llm.client import Reply, ScriptedLLM
from golab.sync.bundle import ALLOW_UNSIGNED_ENV
from golab.sync.crypto import generate_keys, trust

REPO = Path(__file__).resolve().parents[2]
NODE = "apteka-lipowa"
CARD = f"data/gmina_v2/placowki/{NODE}.xlsx"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv(ALLOW_UNSIGNED_ENV, raising=False)
    # Ustawiamy przed delenv: monkeypatch przywraca stan tylko wtedy, gdy zmienna była zapisana przez niego.
    monkeypatch.setenv(OUTBOX_ENV, "")
    monkeypatch.delenv(OUTBOX_ENV)
    project = tmp_path / "apteka"
    shutil.copytree(REPO / "config/profiles", project / "config/profiles")
    (project / CARD).parent.mkdir(parents=True)
    shutil.copy(REPO / CARD, project / CARD)
    keys = project / "keys"
    generate_keys(NODE, keys)
    gmina = generate_keys("gmina", tmp_path / "gmina_keys")
    trust("gmina", gmina.public, keys / "trusted.json")
    monkeypatch.chdir(project)
    return project


def _llm(monkeypatch, replies):
    llm = ScriptedLLM(replies)
    monkeypatch.setattr(placowka, "llm_from_env", lambda: llm)
    return llm


def _run(tmp_path, pendrive):
    return main([
        "placowka", "--node", NODE, "--db", str(tmp_path / "a.db"), "--keys-dir", "keys",
        "--source", CARD, "--outbox", str(pendrive),
    ])


def test_zgoda_t_zapisuje_pakiet_na_pendrive(root, tmp_path, monkeypatch, capsys):
    pendrive = tmp_path / "pendrive"
    pendrive.mkdir()
    llm = _llm(monkeypatch, [Reply("**Wniosek:** Pakiet zapisany na pendrive.")])
    monkeypatch.setattr("builtins.input", lambda prompt="": "t")

    assert _run(tmp_path, pendrive) == 0

    assert len(list(pendrive.glob(f"{NODE}__gmina__*.golab"))) == 1
    out = capsys.readouterr().out
    assert "Zapisano na pendrive" in out
    assert "podpisany, zaszyfrowany" in out
    assert "Czas tury" in out
    # Kod wczytuje Excel i otwiera okno zgody z pełnym podglądem, zanim model w ogóle ruszy.
    assert out.index("Wczytuję Excel") < out.index("Pakiet do gminy") < out.index("Zostają w placówce") < out.index("Zgoda: TAK")
    assert len(llm.requests) == 1


def test_brak_zgody_nic_nie_zapisuje(root, tmp_path, monkeypatch, capsys):
    pendrive = tmp_path / "pendrive"
    pendrive.mkdir()
    _llm(monkeypatch, [Reply("**Wniosek:** Nie wysłano.")])
    monkeypatch.setattr("builtins.input", lambda prompt="": "")

    assert _run(tmp_path, pendrive) == 0

    assert list(pendrive.glob("*.golab")) == []
    assert "Zgoda: NIE" in capsys.readouterr().out


def test_brak_katalogu_outbox_zatrzymuje_przed_modelem_i_zgoda(root, tmp_path, monkeypatch, capsys):
    def no_input(prompt=""):
        raise AssertionError("nie powinno być pytania o zgodę")

    def no_llm():
        raise AssertionError("model nie powinien się uruchomić")

    monkeypatch.setattr("builtins.input", no_input)
    monkeypatch.setattr(placowka, "llm_from_env", no_llm)

    assert _run(tmp_path, tmp_path / "brak") == 2
    assert "Nic nie zapisano" in capsys.readouterr().err


def test_karta_spoza_katalogu_projektu_jest_odrzucona(root, tmp_path, monkeypatch, capsys):
    outside = tmp_path / "poza.xlsx"
    shutil.copy(REPO / CARD, outside)
    monkeypatch.setattr(placowka, "llm_from_env", lambda: pytest.fail("model nie powinien się uruchomić"))

    assert main(["placowka", "--node", NODE, "--db", str(tmp_path / "a.db"), "--keys-dir", "keys", "--source", str(outside)]) == 2
    assert "katalogu projektu" in capsys.readouterr().err


def test_okno_zgoda_z_przegladarki(root, tmp_path, monkeypatch, capsys):
    pendrive = tmp_path / "pendrive"
    pendrive.mkdir()
    _llm(monkeypatch, [Reply("**Wniosek:** Pakiet zapisany na pendrive.")])
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError))
    seen = {}

    def browser(url):
        def click():
            for _ in range(100):
                stan = json.load(urllib.request.urlopen(url + "/stan"))
                if stan["zgoda"]:
                    body = json.dumps({"decyzja": "allow"}).encode()
                    urllib.request.urlopen(urllib.request.Request(url + "/zgoda", body, {"Content-Type": "application/json"}))
                    return
                threading.Event().wait(0.05)

        seen["url"] = url
        threading.Thread(target=click, daemon=True).start()

    def stop(_):  # po turze okno czeka na Ctrl+C; sprawdzamy stan i kończymy
        seen["stan"] = json.load(urllib.request.urlopen(seen["url"] + "/stan"))
        raise KeyboardInterrupt

    monkeypatch.setattr(placowka.webbrowser, "open", browser)
    monkeypatch.setattr(placowka.time, "sleep", stop)

    assert main(["placowka", "--node", NODE, "--db", str(tmp_path / "a.db"), "--keys-dir", "keys",
                 "--source", CARD, "--outbox", str(pendrive), "--okno"]) == 0

    [path] = pendrive.glob(f"{NODE}__gmina__*.golab")
    assert "(odpowiedź z okna)" in capsys.readouterr().out
    stan = seen["stan"]
    assert stan["faza"] == "zapisano" and stan["zgoda"]["decyzja"] == "allow"
    assert stan["zapis"]["plik"] == path.name and stan["zapis"]["podpisany"]
    assert {z["arkusz"] for z in stan["zdarzenia"]} == {"Stany", "Zapasy", "Potrzeby"}


def test_registry_name_z_rejestru_gminy(tmp_path):
    import openpyxl

    path = tmp_path / "data/gmina_v2/placowki.xlsx"
    path.parent.mkdir(parents=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Placowki"
    ws.append(["id", "nazwa"])
    ws.append(["stacja-orlik", "Orlen Strupin Mały"])
    wb.save(path)

    assert placowka.registry_name(tmp_path, "stacja-orlik") == "Orlen Strupin Mały"
    assert placowka.registry_name(tmp_path, "nieznana") is None


def test_registry_name_bez_pliku_i_uszkodzony_plik_daja_none(tmp_path):
    assert placowka.registry_name(tmp_path, "stacja-orlik") is None

    path = tmp_path / "data/gmina_v2/placowki.xlsx"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a zip")
    assert placowka.registry_name(tmp_path, "stacja-orlik") is None
