"""Ekran TERAZ: stan gminy z migawki. Czysta funkcja renderująca, bez LLM i bez bazy."""

from __future__ import annotations

from datetime import datetime

KOLEJKA_LIMIT = 7
BAR_MIN = 30  # jeden znak paska = 30 min
BAR_MAX = 48  # 48 znaków = 24 h
ETYKIETA = 20
STATUS_PL = {"proposed": "czeka na decyzję", "approved": "zatwierdzony", "rejected": "odrzucony"}
ZNAK_SWIEZOSCI = {"ok": "✓", "stare": "⚠", "nigdy": "?"}


def load_snapshot(store, now) -> dict:
    # Import leniwy: render_status i jego testy nie ładują planowania.
    from golab.planning.situation import situation_snapshot

    return situation_snapshot(store, now)


def load_expected(store, now) -> set[str]:
    """Placówki z rejestru, od których oczekujemy meldunków: tylko one idą do linii „Świeżość”."""
    from golab.events.blind_spots import _registry, expects_reports

    return {fid for fid, reg in _registry(store, now, []).items() if expects_reports(reg)}


def render_status(snapshot: dict, w_terenie: list[dict] | None = None, oczekiwane: set[str] | None = None) -> str:
    teraz = snapshot.get("teraz")
    lines = [
        f"TERAZ {_hhmm(teraz)}",
        *_swiezosc(snapshot, oczekiwane),
        "",
        "KOLEJKA",
        *_kolejka(snapshot.get("kolejka") or []),
        "",
        "CZAS DO WYCZERPANIA",
        *_czas(snapshot.get("placowki") or [], teraz),
        "",
        "PLAN",
        *_plan(snapshot.get("plan")),
        "",
        "W TERENIE",
        *_teren(w_terenie or [], teraz),
    ]
    return "\n".join(lines)


def _swiezosc(snap: dict, oczekiwane: set[str] | None = None) -> list[str]:
    znaki = []
    for w in snap.get("swiezosc") or []:
        if oczekiwane is not None and w.get("node") not in oczekiwane:
            continue
        stan, wiek = w.get("stan"), w.get("wiek_min")
        if stan == "nigdy":
            opis = "nigdy"
        elif wiek is None:
            opis = "?"
        else:
            opis = f"{wiek} min" if wiek < 120 else f"{wiek // 60} h"
        znaki.append(f"{ZNAK_SWIEZOSCI.get(stan, '?')} {_s(w.get('node'))} {opis}")
    lines = [f"Świeżość: {' · '.join(znaki) or 'brak danych'}"]
    nazwy = {p.get("id"): p.get("nazwa") for p in snap.get("placowki") or []}
    for n in snap.get("niewiedza") or []:
        kto = _s(nazwy.get(n.get("node")) or n.get("node"))
        wiek = n.get("wiek_h")
        ile = "nigdy nie meldował" if wiek is None else f"brak od {_liczba(wiek)} h"
        lines.append(f"  ? {kto}: {ile} → {_s(n.get('akcja'))}")
    return lines


def _kolejka(pozycje: list[dict]) -> list[str]:
    if not pozycje:
        return ["  (pusta)"]
    lines = []
    for n, p in enumerate(pozycje[:KOLEJKA_LIMIT], 1):
        lines.append(f"{n}. {_symbol(p.get('poziom'))} {_s(p.get('czynnosc'))} — {_termin(p)}")
        lines.append(f"   {_s(p.get('skutek'))} [{', '.join(p.get('zrodla') or []) or '?'}]")
    if len(pozycje) > KOLEJKA_LIMIT:
        lines.append(f"  … i {len(pozycje) - KOLEJKA_LIMIT} więcej")
    return lines


def _symbol(poziom: str | None) -> str:
    if poziom == "PILNE":
        return "▲"
    if poziom == "UWAGA":
        return "◆"
    if (poziom or "").startswith("BRAK"):
        return "?"
    return "●"


def _termin(p: dict) -> str:
    a, b = p.get("termin_min"), p.get("termin_max")
    if not a:
        return "termin ?"
    return f"termin {_hhmm(a)}–{_hhmm(b)}" if b and _hhmm(b) != _hhmm(a) else f"termin {_hhmm(a)}"


def _czas(placowki: list[dict], teraz: str | None) -> list[str]:
    rows = [(_delta(p.get("najwczesniej_min"), teraz), p) for p in placowki]
    # Nieznane czasy na końcu; sortowanie po czasie od teraz.
    rows.sort(key=lambda r: (r[0] is None, r[0] or 0))
    lines = []
    for start, p in rows:
        etykieta = _s(p.get("nazwa") or p.get("id"))[:ETYKIETA].ljust(ETYKIETA)
        if start is None:
            lines.append(f"  {etykieta} ? brak danych")
            continue
        mx = p.get("najwczesniej_max")
        koniec = _delta(mx, teraz)
        bar, capped = _bar(start, start if koniec is None else koniec)
        od = _hhmm(p.get("najwczesniej_min"))
        zakres = f"{od}–{_hhmm(mx)}" if mx and _hhmm(mx) != od else od
        lines.append(f"  {etykieta} {bar} {zakres}{' →' if capped else ''}")
    return lines


def _bar(start: float, koniec: float) -> tuple[str, bool]:
    a = int(max(start, 0) // BAR_MIN)
    b = int(max(koniec, 0) // BAR_MIN)
    capped = b > BAR_MAX
    a, b = min(a, BAR_MAX), min(b, BAR_MAX)
    return "█" * a + "░" * (b - a), capped


def _plan(plan: dict | None) -> list[str]:
    if not plan:
        return ["  plan nie został jeszcze policzony"]
    st = plan.get("status")
    lines = [f"  {_s(plan.get('id'))}: {STATUS_PL.get(st, _s(st))}"]
    for p in plan.get("przydzialy") or []:
        lines.append(f"  + {_s(p.get('potrzeba'))} ← {_s(p.get('zasob'))} (przyjazd {_hhmm(p.get('przyjazd'))})")
    for n in plan.get("niezaspokojone") or []:
        lines.append(f"  − {_s(n.get('potrzeba'))}: {_s(n.get('powod'))}")
    for t in plan.get("ostrzezenia") or []:
        lines.append(f"  ⚠ {_s(t)}")
    return lines


def _teren(wpisy: list[dict], teraz: str | None) -> list[str]:
    if not wpisy:
        return ["  nikt"]
    # Ewidencja zapisuje czas w UTC, a ekran pokazuje godziny w strefie migawki.
    tz = (_dt(teraz) or datetime.now().astimezone()).tzinfo
    return [
        f"  {_s(w.get('pojazd'))}: {_liczba(w.get('ilosc'))} {_s(w.get('jm'))} {_s(w.get('zasob'))} → {_s(w.get('do'))}"
        f" (wyjazd {_hhmm(_local(w.get('wyjazd'), tz))}, {_s(w.get('plan'))})"
        for w in wpisy
    ]


def _s(v) -> str:
    return "?" if v is None or v == "" else str(v)


def _liczba(v) -> str:
    if v is None:
        return "?"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _dt(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def _local(iso: str | None, tz) -> str | None:
    dt = _dt(iso)
    return dt.astimezone(tz).isoformat() if dt and dt.tzinfo and tz else iso


def _hhmm(iso: str | None) -> str:
    dt = _dt(iso)
    return dt.strftime("%H:%M") if dt else "?"


def _delta(iso: str | None, teraz: str | None) -> float | None:
    a, b = _dt(iso), _dt(teraz)
    if a is None or b is None:
        return None
    try:
        return (a - b).total_seconds() / 60
    except TypeError:  # jedna data z strefą, druga bez
        return None
