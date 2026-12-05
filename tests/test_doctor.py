from __future__ import annotations

import io
import json
import shutil
import urllib.error
from pathlib import Path

import pytest

from golab import doctor
from golab.cli import build_parser
from golab.doctor import run_doctor
from golab.sync.crypto import generate_keys, trust

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def root(tmp_path, monkeypatch):
    shutil.copytree(REPO / "config", tmp_path / "config")
    shutil.copytree(REPO / "data", tmp_path / "data")
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.delenv("GOLAB_MODEL", raising=False)
    return tmp_path


def fake_ollama(monkeypatch, models=("qwen3.5:4b",)):
    """Podmienia urlopen; zwraca listę zapytanych URL-i."""
    urls = []

    def _urlopen(url, timeout=None):
        urls.append(url)
        return io.BytesIO(json.dumps({"models": [{"name": m} for m in models]}).encode())

    monkeypatch.setattr(doctor, "urlopen", _urlopen)
    return urls


def test_ollama_down_fails_but_points_to_plan_b(root, monkeypatch, capsys):
    urls = []

    def _refused(url, timeout=None):
        urls.append(url)
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(doctor, "urlopen", _refused)

    assert run_doctor(root) == 1
    out = capsys.readouterr().out
    assert "❌ Ollama nie odpowiada" in out
    assert "plan B" in out
    assert "Model " not in out  # sprawdzenie modelu jest pomijane
    assert urls[0].endswith("/api/tags")
    assert urls[0].startswith("http://localhost:11434")


def test_all_ok_with_model_present(root, monkeypatch, capsys):
    monkeypatch.delenv("GOLAB_ALLOW_UNSIGNED")
    keys = generate_keys("gmina", root / "var/keys")
    trust("gmina", keys.public, root / "var/keys/trusted.json")
    fake_ollama(monkeypatch)

    assert run_doctor(root) == 0
    out = capsys.readouterr().out
    assert "❌" not in out
    assert "tryb bez podpisu" not in out
    assert "Wszystko gotowe." in out
    assert (root / "var").is_dir()


def test_missing_keys_is_critical(root, monkeypatch, capsys):
    monkeypatch.delenv("GOLAB_ALLOW_UNSIGNED")
    fake_ollama(monkeypatch)

    assert run_doctor(root) == 1
    out = capsys.readouterr().out
    assert "❌ Klucze węzłów" in out
    assert "golab keys --node" in out
    assert "golab trust --node" in out


def test_missing_keys_with_unsigned_env_warns(root, monkeypatch, capsys):
    fake_ollama(monkeypatch)  # GOLAB_ALLOW_UNSIGNED=1 z fixture conftest

    assert run_doctor(root) == 1
    assert "GOLAB_ALLOW_UNSIGNED=1: tryb bez podpisu włączony" in capsys.readouterr().out


def test_missing_model_tells_how_to_pull(root, monkeypatch, capsys):
    monkeypatch.setenv("GOLAB_MODEL", "qwen3:8b")
    fake_ollama(monkeypatch)

    assert run_doctor(root) == 1
    assert "ollama pull qwen3:8b" in capsys.readouterr().out


def test_missing_data_is_critical(root, monkeypatch, capsys):
    (root / "data/gmina/agregaty.xlsx").unlink()
    fake_ollama(monkeypatch)

    assert run_doctor(root) == 1
    assert "gen_scenario.py" in capsys.readouterr().out


def test_ollama_host_without_scheme(root, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:11434")
    urls = fake_ollama(monkeypatch)

    run_doctor(root)
    assert urls[0] == "http://127.0.0.1:11434/api/tags"


def test_cli_registers_doctor():
    assert build_parser().parse_args(["doctor"]).command == "doctor"
