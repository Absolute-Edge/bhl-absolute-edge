"""Oferta placówki: wychodzi tylko ilość do oddania, a stan, rezerwa i zobowiązania zostają na miejscu."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

__all__ = ["compute_offer", "offer_breakdown"]

# Zapas i rezerwa placówki to jej sprawy; gmina dostaje tylko wynik.
_PRIVATE = ("stan", "rezerwa_wlasna", "zobowiazania")


def _liczba(x: Any) -> bool:
    # bool to podklasa int: stan=True nie może przejść jako 1. NaN i inf też odrzucamy.
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _ok(x: Any) -> bool:
    return _liczba(x) and x >= 0


def _ocen(value: dict[str, Any], now: datetime | None) -> dict[str, Any] | None:
    stan = value.get("stan")
    rezerwa = 0 if value.get("rezerwa_wlasna") is None else value["rezerwa_wlasna"]
    zob = 0 if value.get("zobowiazania") is None else value["zobowiazania"]
    # Fail closed: niepoprawna liczba znaczy, że ta oferta nie wychodzi.
    if not (_ok(stan) and _ok(rezerwa) and _ok(zob)):
        return None
    do = value.get("dostepne_do")
    wygasla = False
    if do is not None:
        try:
            koniec = do if isinstance(do, datetime) else datetime.fromisoformat(do)
        except (TypeError, ValueError):
            return None
        if koniec.tzinfo is None:
            koniec = koniec.astimezone()  # naiwny czas to czas lokalny placówki
        wygasla = (now or datetime.now(UTC)) > koniec
    # Wygasła oferta idzie jako 0, żeby poprzednia oferta w gminie została wycofana.
    ilosc = 0 if wygasla else max(0, stan - rezerwa - zob)
    return {"stan": stan, "rezerwa": rezerwa, "zob": zob, "ilosc": ilosc, "wygasla": wygasla}


def compute_offer(value: dict[str, Any], now: datetime | None = None) -> dict[str, Any] | None:
    ocena = _ocen(value, now)
    if ocena is None:
        return None
    out = {k: v for k, v in value.items() if k not in _PRIVATE}
    out["ilosc_oferowana"] = ocena["ilosc"]
    return out


def _ilosc(x: Any, jm: str) -> str:
    return f"{x:g} {jm}".rstrip()


def offer_breakdown(value: dict[str, Any], now: datetime | None = None) -> str | None:
    ocena = _ocen(value, now)
    if ocena is None:
        return None
    jm = value.get("jm") or ""
    zasob = value.get("zasob")
    prefix = f"{zasob}: " if zasob else ""
    tekst = (
        f"{prefix}wychodzi {_ilosc(ocena['ilosc'], jm)}, zostaje w placówce: rezerwa {_ilosc(ocena['rezerwa'], jm)}, "
        f"zobowiązania {_ilosc(ocena['zob'], jm)} (stan {_ilosc(ocena['stan'], jm)})"
    )
    if ocena["wygasla"]:
        tekst += f", oferta wygasła {value['dostepne_do']}"
    return tekst
