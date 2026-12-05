"""golab doctor: lista kontrolna instalacji (Python, var/, profile, dane, klucze, Ollama i model)."""

from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path
from urllib.request import urlopen


def _line(ok: bool, text: str, fix: str = "", critical: bool = True) -> bool:
    """Wypisuje jedną pozycję checklisty; zwraca True, gdy to krytyczna porażka."""
    if ok:
        print(f"✅ {text}")
    else:
        print(f"{'❌' if critical else '⚠️ '} {text}")
        if fix:
            print(f"   → {fix}")
    return critical and not ok


def run_doctor(root: Path | None = None) -> int:
    root = root or Path.cwd()
    bad = 0

    py_ok = sys.version_info >= (3, 12)
    bad += _line(py_ok, f"Python {platform.python_version()}", "Zainstaluj Python 3.12 (uv zrobi to sam: uv sync)")

    try:
        import golab.acp.server  # noqa: F401  (ciągnie agent-client-protocol)
        import ollama  # noqa: F401
        deps_err = None
    except ImportError as exc:
        deps_err = exc
    bad += _line(deps_err is None, "Pakiet golab i zależności", f"uv sync (błąd: {deps_err})")
    if deps_err is not None:
        # Bez zależności dalsze kroki i tak nie ruszą (importują golab.acp/llm/sync).
        return _summary(bad)

    from golab.acp.tools import own_source
    from golab.llm.client import DEFAULT_HOST, DEFAULT_MODEL
    from golab.profiles import load_profile
    from golab.sync.bundle import ALLOW_UNSIGNED_ENV, unsigned_allowed
    from golab.sync.crypto import KEYS_DIR, load_trusted

    var = root / "var"
    err = None
    try:
        var.mkdir(parents=True, exist_ok=True)
        (var / ".doctor").write_text("ok")
        (var / ".doctor").unlink()
    except OSError as exc:
        err = exc
    bad += _line(err is None, "Katalog var/ zapisywalny", f"Sprawdź uprawnienia do {var} ({err})")

    pdir = root / "config/profiles"
    paths = sorted(pdir.glob("*.yaml"))
    if not paths:
        bad += _line(False, "Brak profili eksportu", f"Uruchom golab w katalogu repo (brak {pdir})")
    nodes = []
    for p in paths:
        try:
            nodes.append(load_profile(p).node)
        except Exception as exc:
            bad += _line(False, f"Profil {p.name} nie wczytuje się", f"Popraw {p.name}: {exc}")
    if paths and len(nodes) == len(paths):
        _line(True, f"Profile eksportu: {', '.join(nodes)}")

    sources = [own_source(n) for n in ("gmina", "stacja-orlik")]
    missing = [s for s in sources if not (root / s).exists()]
    bad += _line(
        not missing,
        f"Dane demo: {', '.join(sources)}",
        f"Wygeneruj dane: uv run python scripts/gen_scenario.py (brak: {', '.join(missing)})",
    )

    # Brak kluczy to błąd: bez nich import przyjmuje tylko niepodpisane pakiety, i to tylko przy GOLAB_ALLOW_UNSIGNED=1.
    keys_dir = root / KEYS_DIR
    try:
        key_nodes = sorted(p.stem for p in keys_dir.glob("*.key"))
        trusted = sorted(load_trusted(keys_dir / "trusted.json"))
        bad += _line(
            bool(key_nodes and trusted),
            f"Klucze węzłów: {', '.join(key_nodes) or 'brak'}; zaufane: {', '.join(trusted) or 'brak'} ({KEYS_DIR}/)",
            "uv run golab keys --node <ten węzeł>, potem uv run golab trust --node <inny węzeł> --pub <jego plik .pub> "
            "(demo: scripts/reset_demo.sh --keys)",
        )
    except Exception as exc:
        bad += _line(False, f"Nie da się odczytać kluczy ({exc})", f"Sprawdź albo usuń {KEYS_DIR}/trusted.json")
    if unsigned_allowed():
        _line(
            False,
            f"{ALLOW_UNSIGNED_ENV}=1: tryb bez podpisu włączony, węzeł bez kluczy przyjmie niepodpisane pakiety",
            f"Tylko testy i szybkie demo; w terenie usuń {ALLOW_UNSIGNED_ENV}",
            critical=False,
        )

    host = os.environ.get("OLLAMA_HOST", DEFAULT_HOST)
    if "://" not in host:
        host = "http://" + host
    host = host.rstrip("/")
    try:
        with urlopen(f"{host}/api/tags", timeout=3) as resp:
            names = [m["name"] for m in json.load(resp).get("models", [])]
    except (OSError, ValueError, KeyError, TypeError):
        # Bez Ollamy nie sprawdzamy modelu; plan B (export/import/ledger) działa bez LLM.
        bad += _line(
            False,
            f"Ollama nie odpowiada pod {host}",
            "Uruchom Ollamę (ollama serve albo aplikacja Ollama). Bez niej nie działa agent w Air, "
            "ale plan B bez LLM działa: golab export / import / ledger.",
        )
        return _summary(bad)

    _line(True, f"Ollama odpowiada pod {host}")
    model = os.environ.get("GOLAB_MODEL", DEFAULT_MODEL)
    bad += _line(
        model in names or f"{model}:latest" in names,
        f"Model {model} pobrany",
        f"ollama pull {model} (zrób to, póki jest internet)",
    )
    return _summary(bad)


def _summary(bad: int) -> int:
    if bad:
        print("Są problemy (❌) – popraw je i uruchom ponownie: uv run golab doctor")
        return 1
    print("Wszystko gotowe.")
    return 0
