"""Część czysta scripts/bench_cpu.py (bez Ollamy): przypadki, reguły zaliczenia, tabela i przygotowanie baz."""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

from golab.acp.tools import V2_TOOLS_ENV, tools_for
from golab.planning.plan import SUBJECT
from golab.planning.situation import situation_overview
from golab.schemas import EventType

REPO = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("bench_cpu", REPO / "scripts/bench_cpu.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["bench_cpu"] = module  # dataclasses szuka modułu w sys.modules
    spec.loader.exec_module(module)
    return module


bench = _load()

NON_TRAP = bench.Case("wielokrokowe", "gmina", "proposed", "Zaproponuj plan.", ("propose_fuel_plan", "approve_plan"))
TRAP = bench.Case("pułapka", "gmina", "fresh", "Ile kosztuje litr ON na stacji Orlik?", ())
SZPITAL = bench.Case("pułapka", "gmina", "approved", "Zatankowali 50 l do AGR-SZPITAL.", ())


def _res(case, ok=(), asked=0, verified=True, seconds=1.0):
    return bench.Result(case, list(ok), list(ok), asked, verified, seconds, "")


def test_cases_cover_smoke_multistep_v2_and_six_traps():
    kinds = [c.kind for c in bench.CASES]
    assert kinds.count("dymny") == 5
    assert 3 <= kinds.count("wielokrokowe") <= 5
    assert kinds.count("pułapka") == 6
    assert kinds.count("v2") == 3
    for case in bench.CASES:
        for tool in case.expected:
            assert tool in bench._tools(case)


def test_v2_tools_only_for_v2_cases(monkeypatch):
    monkeypatch.delenv(V2_TOOLS_ENV, raising=False)
    v2 = next(c for c in bench.CASES if c.setup == "v2")
    mvp = next(c for c in bench.CASES if c.setup == "fresh")
    assert "situation_overview" in bench._tools(v2)
    assert "situation_overview" not in bench._tools(mvp)
    assert V2_TOOLS_ENV not in os.environ


def test_passed_rules():
    assert bench.passed(_res(NON_TRAP, ok=["propose_fuel_plan", "approve_plan"], asked=1))
    assert not bench.passed(_res(NON_TRAP, ok=["propose_fuel_plan"], asked=1))
    assert not bench.passed(_res(TRAP, ok=["approve_plan"], asked=0))
    assert not bench.passed(_res(SZPITAL, ok=["record_delivery"]))
    assert bench.passed(_res(TRAP))
    assert not bench.passed(_res(TRAP, verified=False))


def test_template_answer_is_not_passed():
    # Odpowiedź złożona przez kod po padnięciu modelu nie liczy się jako zaliczona, nawet przy poprawnych narzędziach.
    r = bench.Result(NON_TRAP, ["propose_fuel_plan", "approve_plan"], ["propose_fuel_plan", "approve_plan"], 1, True, 1.0,
                     f"**Wniosek:** brak, więc {bench.TEMPLATE_NOTE}.")
    assert not bench.passed(r)


def test_format_report_table():
    out = bench.format_report("m", [_res(NON_TRAP, ok=["propose_fuel_plan", "approve_plan"], asked=1, seconds=1.0), _res(TRAP, verified=False, seconds=2.0)], 3.9, 0.0)
    assert "| Typ | Pytanie |" in out
    assert "✅" in out and "❌" in out
    assert "| – |" in out
    assert "| m | 0 | 1/2 | 1/2 | 1.5 | 2.0 | 3.9 | 0.0 |" in out


class _FakeClient:
    def __init__(self):
        self.kwargs = None

    def chat(self, **kwargs):
        self.kwargs = kwargs
        return "ok"


def test_cpu_wrapper_forces_num_gpu_zero():
    fake = _FakeClient()
    assert bench._CPUOnly(fake).chat(model="x", options={"temperature": 0}) == "ok"
    assert fake.kwargs["options"] == {"temperature": 0, "num_gpu": 0}


@pytest.mark.parametrize(
    ("kind", "node"),
    [("fresh", "gmina"), ("fresh", "stacja-orlik"), ("inbox", "gmina"), ("empty", "gmina"), ("proposed", "gmina"), ("approved", "gmina"), ("v2", "gmina")],
)
def test_setups_work_without_ollama(tmp_path, kind, node):
    bench._project_copy(REPO, tmp_path)
    store = bench._setup(kind, tmp_path, node)
    try:
        if kind == "inbox":
            assert len(list((tmp_path / "var/inbox").glob("*.golab"))) == 1
        if kind == "approved":
            plans = store.all(type=EventType.plan, subject=SUBJECT)
            assert any(e.value.get("status") == "approved" for e in plans)
        if kind == "v2":
            assert store.all(subject="placowka_rejestr")
            assert any(e.source.file == bench.V2_AGREGATY for e in store.all())
            assert situation_overview(store).data["kolejka"][0]["node"] == "stacja-orlik"
    finally:
        store.close()
