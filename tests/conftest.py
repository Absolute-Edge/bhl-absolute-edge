import pytest


@pytest.fixture(autouse=True)
def _allow_unsigned(monkeypatch):
    # Istniejące testy używają niepodpisanych pakietów; testy fail-closed kasują tę zmienną.
    monkeypatch.setenv("GOLAB_ALLOW_UNSIGNED", "1")
