"""Prognoza dowolnego zasobu (v2, #94): kiedy się skończy, jako godzina zegarowa z zakresem.

`status/zapas` z kart placówek (#93): godziny = ilosc / zuzycie_na_h, zakres przy zużyciu ±BURN_UNCERTAINTY,
liczone od czasu pomiaru. Sama `autonomia_h` („chłód utrzyma się 4 h”) jest zgłoszona, nie policzona: pokazujemy
ją bez zakresu i bez litrów. Brak danych to „?”, nigdy 0. Agregaty krytyczne liczy dalej `critical_forecast` z MVP.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from golab.planning.fuel import (
    BURN_UNCERTAINTY,
    _latest,
    _trusted,
    cite,
    critical_forecast,
    fmt,
    hours_range,
    measured_at,
    measurement_ids,
)
from golab.schemas import Event, ToolResult

SUBJECT = "zapas"
REPORTED = "zgłoszone, nie policzone"


def _range(ilosc: float, zuzycie: float) -> tuple[float, float]:
    """Jak `hours_range` agregatów: jedno miejsce po przecinku, dolna granica w dół, górna w górę."""
    lo = ilosc / (zuzycie * (1 + BURN_UNCERTAINTY))
    hi = ilosc / (zuzycie * (1 - BURN_UNCERTAINTY))
    return math.floor(round(lo * 10, 6)) / 10, math.ceil(round(hi * 10, 6)) / 10


def _number(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _stock_row(ev: Event, now: datetime) -> dict:
    v = ev.value
    t0, real = measured_at(ev)
    row: dict[str, Any] = {
        "node": ev.node,
        "zasob": str(v.get("zasob")),
        "rodzaj": "zapas",
        "jm": v.get("jm"),
        "krytyczny": v.get("krytyczny"),
        "czas_pomiaru": t0.isoformat(),
        "pomiar": real,
        "termin_min": None,
        "termin_max": None,
        "zrodla": [ev.id],
    }
    ilosc, zuzycie, autonomia = _number(v.get("ilosc")), _number(v.get("zuzycie_na_h")), _number(v.get("autonomia_h"))
    if ilosc is not None and zuzycie and zuzycie > 0:
        lo, hi = _range(ilosc, zuzycie)
        elapsed = max(0.0, (now - t0).total_seconds() / 3600)
        row.update(
            ilosc=ilosc, zuzycie_na_h=zuzycie, policzone=True, godziny=round(ilosc / zuzycie, 2), godziny_min=lo, godziny_max=hi,
            termin_min=(t0 + timedelta(hours=lo)).isoformat(), termin_max=(t0 + timedelta(hours=hi)).isoformat(),
            pozostalo_teraz=round(max(0.0, ilosc - zuzycie * elapsed), 2),
        )
    elif autonomia is not None:
        end = (t0 + timedelta(hours=autonomia)).isoformat()
        row.update(autonomia_h=autonomia, policzone=False, termin_min=end, termin_max=end)
    else:
        missing = "ilości" if ilosc is None else "zużycia na godzinę"
        row.update(policzone=False, brak=f"brak {missing} i autonomii")
        if ilosc is not None:
            row["ilosc"] = ilosc
    return row


def _generator_rows(store, warnings: list[str]) -> list[dict]:
    rows, forecast_warnings, sources = critical_forecast(store)
    warnings.extend(forecast_warnings)
    out = []
    for g, hours in rows:
        t0, real = measured_at(store.get(measurement_ids(store, sources[g.id])[0]))
        lo, hi = hours_range(g)
        out.append({
            "node": g.node, "zasob": f"paliwo {g.id}", "rodzaj": "agregat", "jm": "l", "krytyczny": True,
            "czas_pomiaru": t0.isoformat(), "pomiar": real, "ilosc": g.paliwo_litry, "zuzycie_na_h": g.spalanie_l_h,
            "policzone": True, "godziny": hours, "godziny_min": lo, "godziny_max": hi,
            "termin_min": (t0 + timedelta(hours=lo)).isoformat(), "termin_max": (t0 + timedelta(hours=hi)).isoformat(),
            "zrodla": sources[g.id],
        })
    return out


def _sort_key(row: dict):
    t = row["termin_min"]
    return (t is None, datetime.fromisoformat(t) if t else datetime.max.replace(tzinfo=UTC), row["node"], row["zasob"])


def stock_rows(store, now: datetime | None = None) -> tuple[list[dict], list[str]]:
    """Wszystkie zasoby z terminem wyczerpania (najwcześniejsze najpierw, „?” na końcu) i ostrzeżenia."""
    now = now or datetime.now(UTC)
    warnings: list[str] = []
    # Zapas zgłasza sama placówka (klucz = węzeł zdarzenia + zasób), więc nie mówi za inną placówkę.
    events = _trusted(store.all(subject=SUBJECT), warnings, lambda e: True)
    latest = _latest(events, key=lambda e: (e.node, e.value.get("zasob")) if e.value.get("zasob") else None)
    rows = [_stock_row(ev, now) for ev in latest.values()] + _generator_rows(store, warnings)
    return sorted(rows, key=_sort_key), warnings


def _clock(iso: str, now: datetime) -> str:
    t = datetime.fromisoformat(iso).astimezone()
    return f"{t:%H:%M}" if t.date() == now.astimezone().date() else f"{t:%d.%m %H:%M}"


def _describe(row: dict, now: datetime) -> str:
    who = f"{row['zasob']} ({row['node']})"
    cites = " ".join(cite(e) for e in row["zrodla"])
    if row["termin_min"] is None:
        return f"{who}: ? – {row['brak']} {cites}"
    if not row["policzone"]:
        return f"{who}: wystarczy do {_clock(row['termin_min'], now)} ({REPORTED}, {fmt(row['autonomia_h'])} h) {cites}"
    left = f", teraz ok. {fmt(row['pozostalo_teraz'])} {row['jm'] or ''}".rstrip() if "pozostalo_teraz" in row else ""
    return (
        f"{who}: pusty między {_clock(row['termin_min'], now)} a {_clock(row['termin_max'], now)} "
        f"({fmt(row['godziny_min'])}–{fmt(row['godziny_max'])} h od pomiaru{left}) {cites}"
    )


def forecast_stock(store, now: datetime | None = None) -> ToolResult:
    """Narzędzie: kiedy skończy się każdy zasób (zapasy placówek i agregaty krytyczne), godzina zegarowa z zakresem."""
    now = now or datetime.now(UTC)
    rows, warnings = stock_rows(store, now)
    if rows:
        summary = "Kiedy skończą się zasoby (najwcześniej najpierw): " + "; ".join(_describe(r, now) for r in rows) + "."
        summary += f" Zakres przy zużyciu ±{fmt(BURN_UNCERTAINTY * 100)}% (założenie, nie pomiar)."
    else:
        summary = "Brak danych o zapasach."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    return ToolResult(
        summary=summary,
        data={"teraz": now.isoformat(), "zasoby": rows, "warnings": warnings, "burn_uncertainty": BURN_UNCERTAINTY},
        event_ids=list(dict.fromkeys(eid for r in rows for eid in r["zrodla"])),
    )


def stock_deadlines(store, now: datetime | None = None) -> dict[str, dict]:
    """Najwcześniejsze wyczerpanie zasobu krytycznego w każdej placówce: {node: {termin_min, termin_max, zasob, zrodla}}.

    Terminy jako datetime. Zasób z `krytyczny: False` nie decyduje o placówce; brak flagi traktujemy jak krytyczny.
    """
    out: dict[str, dict] = {}
    for row in stock_rows(store, now)[0]:
        if row["termin_min"] is None or row.get("krytyczny") is False or row["node"] in out:
            continue
        out[row["node"]] = {
            "termin_min": datetime.fromisoformat(row["termin_min"]),
            "termin_max": datetime.fromisoformat(row["termin_max"]),
            "zasob": row["zasob"],
            "zrodla": row["zrodla"],
        }
    return out
