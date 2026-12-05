"""Dopasowanie potrzeb do ofert: kto pojedzie, z czym i zanim wygaśnie oferta. Rachunki robi kod, nie LLM."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from golab.planning.fuel import cite, fmt
from golab.schemas import ToolResult

__all__ = ["match_resources"]


def _liczba(x: Any) -> bool:
    # bool to podklasa int; NaN i inf odrzucamy, bo porównania by po cichu kłamały.
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _txt(x: Any) -> str:
    return fmt(x) if _liczba(x) else repr(x)


def _czas(x: Any) -> datetime:
    """ISO albo datetime; naiwny czas to czas lokalny, jak w profiles/offer.py. Zły format → ValueError, zły typ → TypeError."""
    t = datetime.fromisoformat(x) if isinstance(x, str) else x
    if not isinstance(t, datetime):
        raise TypeError(f"nie czas: {x!r}")
    return t if t.tzinfo is not None else t.astimezone()


def _czas_opt(x: Any) -> tuple[datetime | None, bool]:
    """(czas albo None, czy czytelne). None to brak terminu lub końca, nie błąd."""
    if x is None:
        return None, True
    try:
        return _czas(x), True
    except (TypeError, ValueError):
        return None, False


def _hm(t: datetime) -> str:
    return t.strftime("%H:%M")


def _zr(*ids: str | None) -> list[str]:
    return [f"ev:{i[:8]}" for i in ids if i]


def _cytaty(*ids: str | None) -> str:
    return " ".join(cite(i) for i in ids if i)


def _podroz(travel: Any, od: str, do: str) -> float | None:
    if od == do:
        return 0.0
    m = travel(od, do) if callable(travel) else travel.get((od, do))
    return m if _liczba(m) else None


def _potrzeba(need: dict[str, Any]) -> str:
    if need.get("moc_kw_min") is not None:
        return f"{need['node']} ≥ {_txt(need['moc_kw_min'])} kW"
    return f"{need['node']}: {need.get('kategoria')} {_txt(need.get('ilosc'))} {need.get('jm', '')}"


def _sprawdz(need: dict[str, Any], o: dict[str, Any], pozostalo: float, wzieli: list[str],
             przyjazd: datetime | None, now: datetime, termin: datetime | None) -> str | None:
    """Pierwszy powód odrzucenia kandydata (kolejność jak w specu) albo None, gdy pasuje."""
    who = f"{o['zasob']} {o['node']}"
    koniec, czytelne = _czas_opt(o.get("dostepne_do"))
    if not czytelne:
        return f"{who}: nieczytelne dostepne_do"
    # Za mała moc przed „już przydzielony”: operator ma zobaczyć powód stały, a nie wynik kolejności.
    if need.get("moc_kw_min") is not None:
        moc = o["moc_kw"]
        if not _liczba(moc):
            return f"{who} nieczytelna moc: {moc!r}"
        if moc < need["moc_kw_min"]:
            return f"{who} {fmt(moc)} kW < {fmt(need['moc_kw_min'])} kW"
    if pozostalo <= 0:
        if wzieli:
            return f"{who} już przydzielony: {', '.join(wzieli)}"
        return f"{who}: oferta 0 {o.get('jm', '')}"
    if koniec is not None and koniec <= now:
        return f"{who}: oferta wygasła {_hm(koniec)}"
    if przyjazd is None:
        return f"{who}: brak dojazdu"
    if koniec is not None and przyjazd > koniec:
        return f"{who}: oferta wygasa {_hm(koniec)}, przyjazd {_hm(przyjazd.astimezone(koniec.tzinfo))}"
    if termin is not None and przyjazd > termin:
        return f"{who}: przyjazd {_hm(przyjazd.astimezone(termin.tzinfo))} po terminie {_hm(termin)}"
    return None


def match_resources(
    needs: list[dict[str, Any]],
    offers: list[dict[str, Any]],
    travel: dict[tuple[str, str], float] | Callable[[str, str], float | None],
    now: datetime | None = None,
) -> ToolResult:
    """Dopasowuje potrzeby (w kolejności priorytetu) do ofert. Zwraca przydziały, niezaspokojone i powody odrzuceń.

    Potrzeba: {"id"?, "node", "kategoria", "ilosc", "jm", "moc_kw_min", "termin", "przylacze"?}. Z moc_kw_min chce
    jednego agregatu (oferty z moc_kw), bez niej bierze z ofert o zasob == kategoria i tej samej jm, także z kilku.
    Oferta: {"id"?, "node", "zasob", "ilosc_oferowana", "jm", "moc_kw", "dostepne_do", "potwierdzona"?}; agregat
    mobilny z rejestru podaje się jako ofertę z ilosc_oferowana 1. Tylko przylacze=False blokuje, a potwierdzona=False
    daje plan warunkowy. travel: dict {(od, do): min} albo funkcja (od, do) -> min | None; None to brak dojazdu.
    """
    # shortcut: brak modelu pojazdów (ładowność, dostępność), dojazd liczony wprost z węzła oferty; zmienić, gdy będzie plan_routes (#103).
    # Czas lokalny, bo godziny HH:MM w tekście czyta operator (jak w sync/status.py).
    now = datetime.now().astimezone() if now is None else now
    if now.tzinfo is None:
        now = now.astimezone()
    pozostalo = [o["ilosc_oferowana"] if _liczba(o.get("ilosc_oferowana")) else 0 for o in offers]
    wzieli: list[list[str]] = [[] for _ in offers]
    przydzialy: list[dict[str, Any]] = []
    niezaspokojone: list[dict[str, Any]] = []
    odrzucone: list[dict[str, str]] = []
    ostrzezenia: list[str] = []
    linie_przydzialow: list[str] = []
    ids: list[str] = []
    warunkowy = False

    for need in needs:
        label = _potrzeba(need)
        nid = need.get("id")
        if nid:
            ids.append(nid)
        power = need.get("moc_kw_min") is not None
        ilosc = need.get("ilosc")
        brakuje = 1 if power else (ilosc if _liczba(ilosc) and ilosc > 0 else 0)
        termin, termin_ok = _czas_opt(need.get("termin"))
        if power and need.get("przylacze") is False:
            blad = f"{need['node']}: brak przyłącza agregatu"
        elif power and not _liczba(need["moc_kw_min"]):
            blad = f"nieczytelna moc: {need['moc_kw_min']!r}"
        elif not power and brakuje == 0:
            blad = f"nieczytelna ilość: {ilosc!r}"
        elif not termin_ok:
            blad = f"nieczytelny termin: {need.get('termin')!r}"
        else:
            blad = None
        if blad:
            niezaspokojone.append({"potrzeba": label, "powod": blad, "node": need["node"],
                                   "brakuje": brakuje, "zrodla": _zr(nid)})
            continue

        if power:
            kandydaci = [i for i, o in enumerate(offers) if o.get("moc_kw") is not None]
        else:
            kandydaci = [i for i, o in enumerate(offers)
                         if o.get("zasob") == need.get("kategoria") and o.get("jm") == need.get("jm")]
        przyjazdy: dict[int, datetime | None] = {}
        for i in kandydaci:
            t = _podroz(travel, offers[i]["node"], need["node"])
            przyjazdy[i] = None if t is None else now + timedelta(minutes=t)
        kandydaci.sort(key=lambda i: (przyjazdy[i] is None, przyjazdy[i] or now,
                                      offers[i]["node"], offers[i]["zasob"], i))

        left = brakuje
        powody: list[str] = []
        for i in kandydaci:
            o = offers[i]
            who = f"{o['zasob']} {o['node']}"
            powod = _sprawdz(need, o, pozostalo[i], wzieli[i], przyjazdy[i], now, termin)
            # Każdy kandydat dostaje ocenę, nawet gdy potrzeba już zaspokojona, żeby było widać, czemu nie inni.
            if powod:
                powody.append(powod)
                odrzucone.append({"potrzeba": label, "powod": powod})
                continue
            if left <= 0:
                continue
            wziete = min(left, pozostalo[i])
            pozostalo[i] -= wziete
            left -= wziete
            wzieli[i].append(label)
            przyjazd = przyjazdy[i]
            ids += [x for x in (o.get("id"),) if x]
            przydzialy.append({"zasob": o["zasob"], "do": need["node"], "ilosc": wziete, "jm": o.get("jm"),
                               "od": o["node"], "potrzeba": label, "przyjazd": przyjazd.isoformat(),
                               "moc_kw": o.get("moc_kw"), "zrodla": _zr(nid, o.get("id"))})
            linie_przydzialow.append(f"- {who} → {need['node']}: {fmt(wziete)} {o.get('jm', '')}, "
                                     f"przyjazd {_hm(przyjazd)} {_cytaty(nid, o.get('id'))}".rstrip())
            koniec = _czas_opt(o.get("dostepne_do"))[0]
            if koniec is not None:
                ostrzezenia.append(f"{who} dostępny do {_hm(koniec)}, potem potrzebne zastępstwo: {label}")
            if o.get("potwierdzona") is False:
                warunkowy = True
                ostrzezenia.append(f"{who} niepotwierdzony – plan warunkowy")

        if left > 0:
            if not kandydaci:
                powod = (f"brak ofert: agregat ≥ {fmt(need['moc_kw_min'])} kW" if power
                         else f"brak ofert: {need.get('kategoria')} ({need.get('jm', '')})")
            elif left == brakuje:
                powod = "; ".join(powody)
            else:
                reszta = "; ".join(powody)
                powod = f"brakuje {fmt(left)} {need.get('jm', '')}" + (f"; {reszta}" if reszta else "")
            niezaspokojone.append({"potrzeba": label, "powod": powod, "node": need["node"],
                                   "brakuje": left, "zrodla": _zr(nid)})

    linie = [f"Dopasowanie: przydziały {len(przydzialy)}, niezaspokojone {len(niezaspokojone)}."]
    linie += linie_przydzialow
    if niezaspokojone:
        linie.append("Niezaspokojone:")
        linie += [f"- {u['potrzeba']}: {u['powod']} {' '.join('[' + z + ']' for z in u['zrodla'])}".rstrip()
                  for u in niezaspokojone]
    linie += [f"⚠ {w}" for w in ostrzezenia]
    if warunkowy:
        linie.append("Plan warunkowy.")
    return ToolResult(
        summary="\n".join(linie),
        data={"przydzialy": przydzialy, "niezaspokojone": niezaspokojone, "odrzucone": odrzucone,
              "ostrzezenia": ostrzezenia, "warunkowy": warunkowy},
        event_ids=list(dict.fromkeys(ids)),
    )
