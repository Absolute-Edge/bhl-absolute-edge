"""Trasy pojazdów i patroli: pełny przegląd kolejności przystanków (≤ 7), karta trasy wg §10.2 (#103)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import combinations, permutations
from typing import Any

from golab.logistics.roads import Roads
from golab.planning.fuel import fmt
from golab.schemas import ToolResult

__all__ = ["plan_patrol", "plan_routes"]

# Założenie (edytowalne): załadunek, rozładunek albo odbiór pakietu na przystanku.
POSTOJ_MIN = 10.0
# 7! = 5040 kolejności na pojazd; więcej wymagałoby solvera (OR-Tools).
MAX_STOPS = 7
KLASA_WAGA = {"A": 3, "B": 2, "C": 1}


def _czas(x: Any, now: datetime) -> datetime | None:
    """ISO albo datetime; naiwny czas w strefie `now`. Brak → None, zły format → ValueError, zły typ → TypeError."""
    if x is None:
        return None
    t = datetime.fromisoformat(x) if isinstance(x, str) else x
    if not isinstance(t, datetime):
        raise TypeError(f"nie czas: {x!r}")
    return t if t.tzinfo is not None else t.replace(tzinfo=now.tzinfo)


def _hm(t: datetime, now: datetime) -> str:
    return t.astimezone(now.tzinfo).strftime("%H:%M")


def _zr(zrodla: Sequence[str]) -> str:
    return " ".join(f"[{z}]" for z in zrodla)


def _ladunek(items: Sequence[dict[str, Any]] | None) -> list[tuple[str, str, float]]:
    out = []
    for it in items or ():
        ilosc = it.get("ilosc")
        if not isinstance(ilosc, (int, float)) or isinstance(ilosc, bool) or not math.isfinite(ilosc) or ilosc <= 0:
            raise ValueError(f"nieczytelna ilość {it.get('zasob')}: {ilosc!r}")
        out.append((str(it.get("zasob")), str(it.get("jm", "")), float(ilosc)))
    return out


def _co(stop: dict[str, Any]) -> str:
    parts = [f"pobierz {fmt(q)} {jm} {z}".replace("  ", " ") for z, jm, q in _ladunek(stop.get("zabierz"))]
    parts += [f"zostaw {fmt(q)} {jm} {z}".replace("  ", " ") for z, jm, q in _ladunek(stop.get("zostaw"))]
    if stop.get("co"):
        parts.append(str(stop["co"]))
    return "; ".join(parts)


def _load_problem(order: Sequence[dict[str, Any]], ladownosc: Any, jm: str | None) -> tuple[bool, str] | None:
    """(czy przekroczona ładowność, opis), gdy kolejność nie przewiezie ładunku: zostawia przed pobraniem albo przeładowuje."""
    na_pace: dict[tuple[str, str], float] = {}
    for stop in order:
        for z, j, q in _ladunek(stop.get("zabierz")):
            na_pace[(z, j)] = na_pace.get((z, j), 0.0) + q
        if isinstance(ladownosc, (int, float)) and jm:
            razem = sum(q for (_, j), q in na_pace.items() if j == jm)
            if razem > ladownosc + 1e-9:
                return True, f"ładunek {fmt(razem)} {jm} > ładowność {fmt(ladownosc)} {jm} ({stop['node']})"
        for z, j, q in _ladunek(stop.get("zostaw")):
            if na_pace.get((z, j), 0.0) + 1e-9 < q:
                return False, f"{stop['node']}: nie ma czego zostawić ({fmt(q)} {j} {z} nie pobrane wcześniej)"
            na_pace[(z, j)] -= q
    return None


def _walk(order: Sequence[dict[str, Any]], baza: str, start: datetime, roads: Roads, powrot: bool):
    """Przyjazdy na kolejne przystanki i koniec kursu (powrót do bazy albo odjazd z ostatniego przystanku)."""
    t, pos, przyjazdy = start, baza, []
    for stop in order:
        t += timedelta(minutes=roads(pos, stop["node"]))
        przyjazdy.append(t)
        t += timedelta(minutes=POSTOJ_MIN)
        pos = stop["node"]
    if powrot:
        t += timedelta(minutes=roads(pos, baza))
    return przyjazdy, t


def _late(order, przyjazdy, koniec, terminy, dostepny_do) -> list[tuple[float, str, datetime, datetime]]:
    """Spóźnienia: (minuty, gdzie, termin, przyjazd), najpierw największe."""
    out = []
    for stop, t in zip(order, przyjazdy, strict=True):
        termin = terminy[id(stop)]
        if termin is not None and t > termin:
            out.append(((t - termin).total_seconds() / 60, stop["node"], termin, t))
    if dostepny_do is not None and koniec > dostepny_do:
        out.append(((koniec - dostepny_do).total_seconds() / 60, "koniec dostępności", dostepny_do, koniec))
    return sorted(out, key=lambda x: -x[0])


def _card(pojazd, order, przyjazdy, koniec, baza, start, roads, terminy, powrot, now) -> dict[str, Any]:
    przystanki, pos = [], baza
    for stop, t in zip(order, przyjazdy, strict=True):
        przez = roads.path(pos, stop["node"]) or []
        termin = terminy[id(stop)]
        przystanki.append({
            "node": stop["node"],
            "przyjazd": t.isoformat(),
            "zapas_min": None if termin is None else math.floor((termin - t).total_seconds() / 60),
            "co": _co(stop),
            "przez": przez,
            "odcinki": roads.legs(pos, stop["node"]) or [],
            "zrodla": list(dict.fromkeys(list(stop.get("zrodla") or []) + roads.sources(przez))),
            "event_ids": list(dict.fromkeys(list(stop.get("event_ids") or []) + roads.ids(przez))),
        })
        pos = stop["node"]
    return {
        "pojazd": pojazd,
        "baza": baza,
        "wyjazd": start.isoformat(),
        "przystanki": przystanki,
        "powrot": {"node": baza, "przyjazd": koniec.isoformat(), "przez": roads.path(pos, baza) or [],
                   "odcinki": roads.legs(pos, baza) or []} if powrot else None,
        "czas_min": round((koniec - start).total_seconds() / 60),
    }


def _card_lines(card: dict[str, Any], now: datetime) -> list[str]:
    lines = [f"{card['pojazd']}: wyjazd {_hm(datetime.fromisoformat(card['wyjazd']), now)} z {card['baza']}"]
    for p in card["przystanki"]:
        zapas = "" if p["zapas_min"] is None else f", zapas {p['zapas_min']} min"
        przez = f" przez {', '.join(p['przez'])}" if p["przez"] else ""
        lines.append(f"- {_hm(datetime.fromisoformat(p['przyjazd']), now)} {p['node']}{przez}{zapas}: {p['co']} "
                     f"{_zr(p['zrodla'])}".rstrip())
    if card["powrot"]:
        lines.append(f"- {_hm(datetime.fromisoformat(card['powrot']['przyjazd']), now)} powrót do {card['baza']}")
    return lines


def _start(v: dict[str, Any], now: datetime) -> tuple[datetime, datetime | None]:
    od = _czas(v.get("dostepny_od"), now)
    return max(now, od) if od else now, _czas(v.get("dostepny_do"), now)


def _blocked_line(roads: Roads) -> list[str]:
    if not roads.zablokowane:
        return []
    return ["Zablokowane, trasy je omijają: " + ", ".join(f"{r.odcinek} ({r.od}–{r.do}) {_zr(r.zrodla)}"
                                                          for r in roads.zablokowane)]


def _route_vehicle(v: dict[str, Any], roads: Roads, now: datetime) -> tuple[dict[str, Any] | None, str | None]:
    pojazd, baza = v["id"], v["baza"]
    stops = list(v.get("przystanki") or [])
    if len(stops) > MAX_STOPS:
        return None, f"{pojazd}: {len(stops)} przystanków > {MAX_STOPS}, podziel kurs"
    try:
        start, dostepny_do = _start(v, now)
        terminy = {id(s): _czas(s.get("termin"), now) for s in stops}
        for s in stops:
            _co(s)
    except (TypeError, ValueError) as e:
        return None, f"{pojazd}: {e}"
    if dostepny_do is not None and start >= dostepny_do:
        return None, f"{pojazd}: niedostępny (do {_hm(dostepny_do, now)})"
    for s in stops:
        if roads(baza, s["node"]) is None:
            return None, f"{pojazd}: brak dojazdu z {baza} do {s['node']} (sieć dróg bez połączenia)"
    powrot = v.get("powrot", True)

    best, best_key, least_late, load_issue = None, None, None, None
    for order in permutations(stops):
        problem = _load_problem(order, v.get("ladownosc"), v.get("jm"))
        if problem:
            # Złe kolejności (zostaw przed pobierz) są normalne; ładowność to prawdziwa przyczyna, więc ma pierwszeństwo.
            if load_issue is None or (problem[0] and not load_issue[0]):
                load_issue = problem
            continue
        przyjazdy, koniec = _walk(order, baza, start, roads, powrot)
        late = _late(order, przyjazdy, koniec, terminy, dostepny_do)
        key = (koniec, [s["node"] for s in order])
        if not late:
            if best_key is None or key < best_key:
                best, best_key = (order, przyjazdy, koniec), key
        elif least_late is None or (late[0][0], key) < (least_late[0][0][0], least_late[1]):
            least_late = (late, key)
    if best:
        order, przyjazdy, koniec = best
        return _card(pojazd, order, przyjazdy, koniec, baza, start, roads, terminy, powrot, now), None
    if least_late is None:
        return None, f"{pojazd}: {load_issue[1]}"
    _, gdzie, termin, t = least_late[0][0]
    return None, f"{pojazd}: nie da się do {_hm(termin, now)} – {gdzie} najwcześniej {_hm(t, now)}"


def plan_routes(vehicles: list[dict[str, Any]], roads: Roads, now: datetime | None = None) -> ToolResult:
    """Dla każdego pojazdu najkrótsza kolejność przystanków, w której żaden termin nie jest przekroczony.

    Pojazd: {"id", "baza", "dostepny_od"?, "dostepny_do"?, "ladownosc"?, "jm"?, "powrot"? (domyślnie True),
    "przystanki": [{"node", "termin"?, "zabierz"?, "zostaw"?, "co"?, "zrodla"?, "event_ids"?}]}; zabierz/zostaw to listy
    {"zasob", "ilosc", "jm"}. Kolejność, w której pojazd zostawia coś przed pobraniem, odpada.
    """
    now = datetime.now().astimezone() if now is None else now
    if now.tzinfo is None:
        now = now.astimezone()
    trasy, niewykonalne, lines = [], [], []
    for v in vehicles:
        card, problem = _route_vehicle(v, roads, now)
        if card:
            trasy.append(card)
            lines += _card_lines(card, now)
        else:
            niewykonalne.append({"pojazd": v.get("id"), "powod": problem})
    lines += [f"✗ {n['powod']}" for n in niewykonalne]
    head = f"Trasy: {len(trasy)} wykonalne, {len(niewykonalne)} niewykonalne (postój {fmt(POSTOJ_MIN)} min na przystanek)."
    ids = _event_ids(trasy, roads)
    return ToolResult(
        summary="\n".join([head, *lines, *_blocked_line(roads), *[f"⚠ {w}" for w in roads.ostrzezenia]]),
        data={"trasy": trasy, "niewykonalne": niewykonalne, "ostrzezenia": list(roads.ostrzezenia)},
        event_ids=ids,
    )


def _event_ids(trasy: list[dict[str, Any]], roads: Roads) -> list[str]:
    ids = [i for c in trasy for p in c["przystanki"] for i in p["event_ids"]]
    ids += [i for r in roads.zablokowane for i in r.event_ids]
    return list(dict.fromkeys(ids))


def plan_patrol(patrol: dict[str, Any], niewiedza: list[dict[str, Any]], roads: Roads,
                now: datetime | None = None) -> ToolResult:
    """Kurs patrolu po pakiety z mapy niewiedzy (find_blind_spots): największa suma wag klas, z powrotem przed dostepny_do.

    Patrol: {"id", "baza", "dostepny_od"?, "dostepny_do"?}. Przystanki to placówki z akcją „patrol”; przy równej wadze
    wygrywa krótszy kurs.
    """
    now = datetime.now().astimezone() if now is None else now
    if now.tzinfo is None:
        now = now.astimezone()
    pid, baza = patrol["id"], patrol["baza"]
    start, dostepny_do = _start(patrol, now)
    pominiete: list[dict[str, str]] = []
    candidates: dict[str, dict[str, Any]] = {}
    for item in niewiedza:
        node = item["node"]
        if item.get("akcja_typ", "patrol") != "patrol":
            continue
        if node not in candidates:
            if roads(baza, node) is None:
                pominiete.append({"node": node, "powod": "brak dojazdu"})
                continue
            candidates[node] = {"node": node, "klasa": item.get("klasa"), "opisy": [], "zrodla": []}
        c = candidates[node]
        if (opis := item.get("opis") or node) not in c["opisy"]:
            c["opisy"].append(opis)
        c["zrodla"] += [z for z in item.get("zrodla") or [] if z not in c["zrodla"]]
    nodes = list(candidates.values())
    for c in nodes[MAX_STOPS:]:
        pominiete.append({"node": c["node"], "powod": f"ponad {MAX_STOPS} przystanków"})
    nodes = nodes[:MAX_STOPS]
    stops = [{"node": c["node"], "co": "zabierz pakiet: " + "; ".join(c["opisy"]), "zrodla": c["zrodla"]} for c in nodes]
    waga = {c["node"]: KLASA_WAGA.get(c["klasa"], 1) for c in nodes}

    best, best_key = None, None
    for k in range(len(stops), 0, -1):
        for subset in combinations(stops, k):
            for order in permutations(subset):
                przyjazdy, koniec = _walk(order, baza, start, roads, True)
                if dostepny_do is not None and koniec > dostepny_do:
                    continue
                key = (-sum(waga[s["node"]] for s in order), koniec, [s["node"] for s in order])
                if best_key is None or key < best_key:
                    best, best_key = (order, przyjazdy, koniec), key

    terminy = {id(s): None for s in stops}
    if best is None:
        card = None
        powod = f"{pid}: żadna placówka nie mieści się w kursie do {_hm(dostepny_do, now)}" if stops else \
            f"{pid}: brak placówek do odwiedzenia"
    else:
        order, przyjazdy, koniec = best
        card = _card(pid, order, przyjazdy, koniec, baza, start, roads, terminy, True, now)
        wziete = {s["node"] for s in order}
        pominiete += [{"node": s["node"], "powod": f"nie zdąży wrócić do {_hm(dostepny_do, now)}"}
                      for s in stops if s["node"] not in wziete]
        powod = None
    lines = [f"Kurs patrolu {pid}: przystanki {len(card['przystanki']) if card else 0}, pominięte {len(pominiete)}."]
    lines += _card_lines(card, now) if card else [f"✗ {powod}"]
    lines += [f"- pominięte {p['node']}: {p['powod']}" for p in pominiete]
    trasy = [card] if card else []
    return ToolResult(
        summary="\n".join(lines + _blocked_line(roads) + [f"⚠ {w}" for w in roads.ostrzezenia]),
        data={"trasy": trasy, "pominiete": pominiete, "niewykonalne": [] if card else [{"pojazd": pid, "powod": powod}],
              "ostrzezenia": list(roads.ostrzezenia)},
        event_ids=_event_ids(trasy, roads),
    )
