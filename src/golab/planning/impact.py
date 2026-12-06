"""Analiza skutków: kto kogo zasila, kiedy placówka traci funkcję i co odblokowałoby najwięcej. Rachunki robi kod, nie LLM."""

from __future__ import annotations

import heapq
import math
from datetime import datetime, timedelta
from typing import NamedTuple

from golab.events.blind_spots import _registry
from golab.planning.fuel import cite, fmt, in_future, measured_at
from golab.planning.stock import stock_rows
from golab.schemas import Event, EventType, ToolResult

DEP_SUBJECT = "zaleznosc"
TOP_CLASSES = ("A", "B")
MAX_BUFFER_H = 24 * 365


class Edge(NamedTuple):
    od: str
    do: str
    rodzaj: str | None
    bufor_h: float
    ev: Event


def _now(now: datetime | None) -> datetime:
    # Godziny w summary w czasie lokalnym, jak w fuel.py.
    now = now or datetime.now().astimezone()
    return now if now.tzinfo else now.astimezone()


def _ref(event_id: str) -> str:
    return "ev:" + event_id[:8]


def _cites(refs: list[str]) -> str:
    return "".join(f"[{r}]" for r in refs)


def _full(z: str) -> str:
    # Źródła z own mogą mieć prefiks „ev:”; w wyniku trzymamy pełne id.
    return z[3:] if z.startswith("ev:") else z


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t is not None else None


def _hm(t: datetime | str, now: datetime) -> str:
    t = datetime.fromisoformat(t) if isinstance(t, str) else t
    return t.astimezone(now.tzinfo).strftime("%H:%M")


def _val(reg: dict[str, Event], n: str) -> dict:
    return reg[n].value if n in reg else {}


def _when(raw, node: str, warnings: list[str]) -> datetime | None:
    """Termin z aware-strefą. Zły zapis to brak terminu z ostrzeżeniem, nie wyjątek."""
    if raw is None:
        return None
    try:
        t = raw if isinstance(raw, datetime) else datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        warnings.append(f"termin {node}: zły czas {raw!r}, pominięty")
        return None
    return t if t.tzinfo else t.astimezone()


def _edges(store, now: datetime, warnings: list[str]) -> list[Edge]:
    """Najnowsza krawędź każdej pary (od, do). Graf prowadzi gmina, więc obce węzły i czas z przyszłości odpadają."""
    latest: dict[tuple[str, str], Event] = {}
    for ev in store.all(type=EventType.status, subject=DEP_SUBJECT):
        v = ev.value
        if ev.node != store.node:
            warnings.append(f"zależność {cite(ev.id)} z węzła {ev.node} pominięta – graf prowadzi gmina")
        elif in_future(ev.ts, now):
            warnings.append(f"zależność {cite(ev.id)} ma czas z przyszłości, pominięta – sprawdź zegar")
        elif not (isinstance(v.get("od"), str) and isinstance(v.get("do"), str)):
            warnings.append(f"zależność {cite(ev.id)} bez pola od/do, pominięta")
        else:
            key = (v["od"], v["do"])
            if key not in latest or (ev.ts, ev.seq) >= (latest[key].ts, latest[key].seq):
                latest[key] = ev
    edges = []
    for (od, do), ev in latest.items():
        bufor = _num(ev.value.get("bufor_h"))
        if bufor is None or not math.isfinite(bufor) or not 0 <= bufor <= MAX_BUFFER_H:
            warnings.append(f"zależność {cite(ev.id)} {od}→{do}: bufor_h brak albo zły, liczę 0 h")
            bufor = 0
        edges.append(Edge(od, do, ev.value.get("rodzaj"), float(bufor), ev))
    return edges


def _stock_terms(store, now: datetime, graph: set[str], adjust=None) -> dict[str, dict]:
    """Terminy z prognozy zapasów (#94). Zasób będący węzłem grafu (Z1, AGR-P3) ma termin pod swoją nazwą, reszta idzie na placówkę.
    `adjust(row)` (podgląd planu, #183) zwraca wiersz z przesuniętym terminem albo None, gdy zasób przestaje schodzić."""
    terms: dict[str, dict] = {}
    rows = stock_rows(store, now)[0]
    if adjust:
        rows = sorted((r for r in map(adjust, rows) if r), key=lambda r: (r["termin_min"] is None, _when(r["termin_min"], r["node"], []) or now))
    for row in rows:  # najwcześniejsze najpierw, więc setdefault bierze najwcześniejszy termin
        if row["termin_min"] is None or row.get("krytyczny") is False:
            continue
        name = row["zasob"].removeprefix("paliwo ") if row["rodzaj"] == "agregat" else row["zasob"]
        terms.setdefault(name if name in graph else row["node"],
                         {k: row[k] for k in ("termin_min", "termin_max", "zrodla")})
    return terms


def _own_terms(store, now: datetime, own, graph: set[str], warnings: list[str], adjust=None) -> dict[str, dict]:
    """Własne terminy od wołającego albo z prognozy zapasów per węzeł grafu (#94)."""
    if own is None:
        own = _stock_terms(store, now, graph, adjust)
    terms = {}
    for n, d in (own or {}).items():
        if not isinstance(d, dict):
            warnings.append(f"termin {n}: zły zapis {d!r}, pominięty")
            continue
        zrodla = []
        for z in map(_full, map(str, d.get("zrodla") or [])):
            # Zmyślone id nie może trafić do event_ids, bo walidator cytatów uznałby je za źródło.
            if store.get(z) is None:
                warnings.append(f"źródło {z[:8]} terminu {n} nie istnieje w dzienniku, pominięte")
            else:
                zrodla.append(z)
        terms[n] = {"min": _when(d.get("termin_min"), n, warnings), "max": _when(d.get("termin_max"), n, warnings),
                    "zrodla": zrodla}
    return terms


def _scene(store, now: datetime, own, warnings: list[str], adjust=None):
    edges = _edges(store, now, warnings)
    out: dict[str, list[Edge]] = {}
    for e in edges:
        out.setdefault(e.od, []).append(e)
    terms = _own_terms(store, now, own, {n for e in edges for n in (e.od, e.do)}, warnings, adjust)
    # Pomiar już uwzględnia awarię: propagacja nie cofa terminu węzła, który ma późniejszy pomiar (pomiar > T[u]).
    # Liczy się tylko prawdziwy czas pomiaru; czas wczytania pliku nic nie mówi o awarii.
    meas = {n: [m for z in d["zrodla"] if (m := measured_at(store.get(z)))[1]] for n, d in terms.items()}
    pomiar = {n: max(t for t, _ in ms) for n, ms in meas.items() if ms}
    return edges, out, _registry(store, now, warnings), terms, pomiar


def _starts(terms, key: str, now: datetime, drop=(), hyp=()) -> dict[str, datetime]:
    """Własne terminy startu. Hipotetyczny węzeł pada teraz, ale nie później niż znany już termin."""
    s = {n: d[key] for n, d in terms.items() if d[key] is not None and n not in drop}
    for n in hyp:
        s[n] = min(s.get(n, now), now)
    return s


def _solve(out: dict[str, list[Edge]], own: dict[str, datetime], pomiar: dict[str, datetime]):
    """Dijkstra od własnych terminów: T[f] = min(własny, T[u] + bufor). Bufory są nieujemne, więc cykle się kończą."""
    dist, src = dict(own), dict.fromkeys(own)
    heap = [(t, n) for n, t in own.items()]
    heapq.heapify(heap)
    done: set[str] = set()
    while heap:
        t, u = heapq.heappop(heap)
        if u in done:
            continue
        done.add(u)
        for e in out.get(u, []):
            if e.do in pomiar and t <= pomiar[e.do]:
                continue
            nt = t + timedelta(hours=e.bufor_h)
            if e.do not in dist or nt < dist[e.do]:
                dist[e.do], src[e.do] = nt, e
                heapq.heappush(heap, (nt, e.do))
    return dist, src


def dependents(out: dict[str, list[Edge]], roots) -> set[str]:
    """Wszystkie węzły osiągalne krawędziami zależności z `roots` (bez nich samych)."""
    seen, stack = set(), list(roots)
    while stack:
        for e in out.get(stack.pop(), []):
            if e.do not in seen:
                seen.add(e.do)
                stack.append(e.do)
    return seen - set(roots)


def _chain(src: dict, n: str) -> tuple[list[str], list[Edge]]:
    """Ścieżka przyczyny od korzenia do n wraz z krawędziami (wzdłuż poprzedników)."""
    nodes, edges = [n], []
    while src.get(n) is not None:
        edges.append(src[n])
        n = src[n].od
        nodes.append(n)
    return nodes[::-1], edges[::-1]


def _path_ids(terms: dict, reg: dict[str, Event], nodes: list[str], edges: list[Edge]) -> list[str]:
    """Pełne id zdarzeń uzasadniających ścieżkę: źródło terminu korzenia, krawędzie, wpis rejestru celu."""
    ids = [*terms.get(nodes[0], {}).get("zrodla", []), *(e.ev.id for e in edges)]
    if nodes[-1] in reg:
        ids.append(reg[nodes[-1]].id)
    return list(dict.fromkeys(ids))


def _all_ids(edges: list[Edge], reg: dict[str, Event], terms: dict) -> list[str]:
    return [e.ev.id for e in edges] + [ev.id for ev in reg.values()] + [z for d in terms.values() for z in d["zrodla"]]


def _tail(summary: str, warnings: list[str]) -> str:
    return summary + (" Ostrzeżenia: " + "; ".join(warnings) + "." if warnings else "")


def impact_analysis(store, now: datetime | None = None, own=None, co_jesli=()) -> ToolResult:
    """Kiedy każda placówka traci funkcję i przez co. Z co_jesli: co dodatkowo odpadnie, gdy te węzły padną teraz."""
    now = _now(now)
    warnings: list[str] = []
    edges, out, reg, terms, pomiar = _scene(store, now, own, warnings)
    nodes = {n for e in edges for n in (e.od, e.do)} | set(terms) | set(reg)
    base, src = _solve(out, _starts(terms, "min", now), pomiar)
    late, _ = _solve(out, _starts(terms, "max", now), pomiar)
    hyp = tuple(dict.fromkeys(co_jesli))
    warnings += [f"{n} nie ma w grafie ani w terminach, nie wiem, co by odpadło" for n in hyp if n not in nodes]
    hyp = tuple(n for n in hyp if n in nodes)
    # Bez co_jesli start hipotetyczny jest pusty, więc nic nie wypada wcześniej niż w bazie.
    after, after_src = _solve(out, _starts(terms, "min", now, hyp=hyp), pomiar)
    earlier = {n for n in after if n not in base or after[n] < base[n]}
    # Zależni od hipotetycznych węzłów też są dotknięci, nawet gdy własny termin (Z1 już schodzi) jest wcześniejszy.
    hit = earlier | set(hyp) | dependents(out, hyp)
    changed = sorted(hit, key=lambda n: (n not in after, after.get(n, now), n))

    rows, segs = [], []
    for n in changed:
        nodes_p, es = _chain(after_src, n) if n in after else ([n], [])
        v = _val(reg, n)
        rows.append({"id": n, "nazwa": v.get("nazwa"), "klasa": v.get("klasa"), "ludzie": _num(v.get("ludzie")),
                     "termin_przed": _iso(base.get(n)), "termin_po": _iso(after.get(n)), "przyczyna": nodes_p,
                     "wczesniej": n in earlier})
        if n not in after:
            was = "termin ?"
        elif n in earlier:
            was = "było " + (_hm(base[n], now) if n in base else "nigdy")
        else:
            was = "bez zmian"
        cites = _cites([_ref(i) for i in _path_ids(terms, reg, nodes_p, es)])
        segs.append(f"{n} o {_hm(after[n], now) if n in after else '?'} ({was}) {cites}")
    total = sum(r["ludzie"] or 0 for r in rows)

    placowki = []
    for n in sorted(nodes, key=lambda n: (n not in base, base.get(n, now), n)):
        reached = n in base
        nodes_p, es = _chain(src, n) if reached else ([n], [])
        v = _val(reg, n)
        placowki.append({"id": n, "nazwa": v.get("nazwa"), "klasa": v.get("klasa"), "ludzie": _num(v.get("ludzie")),
                         "termin_min": _iso(base.get(n)), "termin_max": _iso(late.get(n)),
                         "przyczyna": nodes_p if reached else [],
                         "zrodla": [_ref(i) for i in _path_ids(terms, reg, nodes_p, es)]})

    if not edges and not terms:
        summary = "Brak grafu zależności (status/zaleznosc) i terminów."
    else:
        head = [f"{p['id']} o {_hm(p['termin_min'], now)}"
                + (f"–{_hm(p['termin_max'], now)}" if p["termin_max"] and p["termin_max"] != p["termin_min"] else "")
                + (f" przez {' → '.join(p['przyczyna'])}" if len(p["przyczyna"]) > 1 else " (własny termin)" if p["zrodla"] else " (własny termin, bez źródła)")
                + f" {_cites(p['zrodla'])}"
                for p in placowki if p["termin_min"]]
        summary = "Najwcześniejsza utrata funkcji: " + ("; ".join(head) or "brak znanego terminu") + "."
        if hyp:
            summary += f" Jeśli {', '.join(hyp)} padnie teraz: dotknięte {len(rows)}, ludzi {fmt(total)}"
            summary += f": {'; '.join(segs)}." if segs else ", nie widzę dotkniętych węzłów."
    return ToolResult(
        summary=_tail(summary, warnings),
        data={"teraz": now.isoformat(), "co_jesli": list(hyp), "placowki": placowki, "dotkniete": rows, "liczba_dotknietych": len(rows),
              "ludzie_dotknieci": total, "ostrzezenia": warnings},
        event_ids=list(dict.fromkeys(_all_ids(edges, reg, terms))),
    )


def what_unblocks(store, now: datetime | None = None, own=None, actions: dict[str, list[str]] | None = None) -> ToolResult:
    """Które działanie (zdjęcie własnego terminu węzłów) daje czas największej liczbie ludzi i placówek A/B."""
    now = _now(now)
    warnings: list[str] = []
    edges, out, reg, terms, pomiar = _scene(store, now, own, warnings)
    base, src = _solve(out, _starts(terms, "min", now), pomiar)
    if actions is None:
        actions = {f"odblokuj {n}": [n] for n, d in terms.items() if d["min"] is not None}
    positions, ids = [], _all_ids(edges, reg, terms)
    for name, drop in actions.items():
        after, _ = _solve(out, _starts(terms, "min", now, drop=drop), pomiar)
        gained = sorted((n for n in base if n not in after or after[n] > base[n]), key=lambda n: (base[n], n))
        aid = [z for n in drop for z in terms.get(n, {}).get("zrodla", [])]
        rows = []
        for n in gained:
            nodes_p, es = _chain(src, n)
            aid += _path_ids(terms, reg, nodes_p, es)
            v = _val(reg, n)
            rows.append({"id": n, "klasa": v.get("klasa"), "ludzie": _num(v.get("ludzie")),
                         "termin_przed": _iso(base[n]), "termin_po": _iso(after.get(n))})
        ids += aid
        positions.append({"dzialanie": name, "wezly": list(drop), "ludzie": sum(r["ludzie"] or 0 for r in rows),
                          "placowki_ab": sum(r["klasa"] in TOP_CLASSES for r in rows), "zyskuja": rows,
                          "zrodla": [_ref(i) for i in dict.fromkeys(aid)]})
    positions.sort(key=lambda p: (-p["ludzie"], -p["placowki_ab"], p["dzialanie"]))
    if positions:
        parts = [f"{p['dzialanie']} → zyskuje {', '.join(r['id'] for r in p['zyskuja']) or 'nikt'}: "
                 f"ludzi {fmt(p['ludzie'])}, placówek A/B: {p['placowki_ab']} {_cites(p['zrodla'])}"
                 for p in positions]
        summary = "Co odblokowuje najwięcej: " + "; ".join(parts) + "."
    else:
        summary = "Brak działań do oceny (brak terminów w own)."
    return ToolResult(
        summary=_tail(summary, warnings),
        data={"teraz": now.isoformat(), "dzialania": positions, "ostrzezenia": warnings},
        event_ids=list(dict.fromkeys(ids)),
    )


def compare_terms(store, now: datetime | None = None, adjust=None) -> dict:
    """Terminy węzłów przed i po korekcie wierszy zapasu (`adjust`, jak w `_stock_terms`): kto zyskuje albo traci czas.
    Wiersz zmiany: id, nazwa, klasa, ludzie, termin_przed, termin_po (None = brak terminu w danych), przyczyna, zrodla."""
    now = _now(now)
    warnings: list[str] = []
    edges, out, reg, terms, pomiar = _scene(store, now, None, warnings)
    base, src = _solve(out, _starts(terms, "min", now), pomiar)
    terms_po = _scene(store, now, None, [], adjust)[3]
    after, after_src = _solve(out, _starts(terms_po, "min", now), pomiar)
    moved = sorted((n for n in set(base) | set(after) if base.get(n) != after.get(n)),
                   key=lambda n: (n not in base, base.get(n, now), n))
    rows = []
    for n in moved:
        nodes_p, es = _chain(src if n in base else after_src, n)
        po, es_po = _chain(after_src, n) if n in after else ([], [])
        ids = _path_ids(terms, reg, nodes_p, es) + (_path_ids(terms_po, reg, po, es_po) if po else [])
        v = _val(reg, n)
        rows.append({"id": n, "nazwa": v.get("nazwa"), "klasa": v.get("klasa"), "ludzie": _num(v.get("ludzie")),
                     "termin_przed": _iso(base.get(n)), "termin_po": _iso(after.get(n)), "przyczyna": nodes_p,
                     "przyczyna_po": po, "zrodla": [_ref(i) for i in dict.fromkeys(ids)]})
    return {"zmiany": rows, "ostrzezenia": warnings, "event_ids": list(dict.fromkeys(_all_ids(edges, reg, terms)))}
