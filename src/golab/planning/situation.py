"""Obraz sytuacji gminy (v2, #96): kolejka priorytetów i jeden JSON dla panelu i `golab status` (§4.3, §10.2).

Rachunki robi kod. Termin placówki to najwcześniejsze wyczerpanie jej zasobu krytycznego (`stock_deadlines`, #94),
a jeśli graf zależności (#95, `impact_analysis`) daje wcześniejszy, to ten, ze ścieżką przyczyny. Działanie odblokowujące (stacja bez prądu) dziedziczy
najwcześniejszy termin swoich skutków i stoi w kolejce przed nimi. Brak danych to „?”, nigdy „w porządku”.
"""

from __future__ import annotations

from datetime import UTC, datetime

from golab.events.blind_spots import expects_reports, find_blind_spots
from golab.planning.fuel import STALE_AFTER_H, _latest, _trusted, find_blocked_resources, in_future, measured_at
from golab.planning.impact import impact_analysis
from golab.planning.services import category, services_snapshot
from golab.planning.stock import stock_deadlines, stock_rows
from golab.schemas import BlockedResource, Event, EventType, ToolResult

# Założenie (edytowalne): podłączenie i dojazd, dopóki trasy (#103) nie dają prawdziwego dojazdu.
CZAS_WYKONANIA_H = 1.0
PILNE_H, UWAGA_H = 3.0, 8.0
POZIOM_ORDER = {"PILNE": 0, "UWAGA": 1, "BRAK_DANYCH": 2, "NORMALNE": 3}
KLASA_ORDER = {"A": 0, "B": 1, "C": 2}
SYMBOL = {"PILNE": "▲", "UWAGA": "◆", "BRAK_DANYCH": "?", "NORMALNE": "●"}
NOT_OWN = "rejestr gminy prowadzi gmina"
# Misja (#183) sortuje po klasie, dzieli patrol/radio i pokazuje ev:, więc tych pól nie wycinamy.
NIEWIEDZA_KEYS = ("node", "nazwa", "klasa", "ostatni", "wiek_h", "akcja", "akcja_typ", "opis", "rodzaj", "zrodla")
# Klucze zasobów z kart są bez polskich znaków; w zdaniach dla człowieka piszemy je po polsku.
ZASOB_NAZWA = {"chlod": "chłód"}


def _ev(eid: str) -> str:
    return "ev:" + eid[:8]


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _people(n) -> int:
    return int(n) if isinstance(n, (int, float)) and not isinstance(n, bool) else 0


def _osob(n) -> str:
    """„, dotyczy 60 osób” albo nic: placówka bez ludzi (stacja, magazyn) nie „dotyczy 0 osób”."""
    return f", dotyczy {_people(n)} osób" if _people(n) else ""


def _zasob(z: str) -> str:
    return " ".join(ZASOB_NAZWA.get(w, w) for w in z.split(" "))


def _minutes(now: datetime, t: datetime) -> int:
    return int((now - t).total_seconds() // 60)


def _own_rows(store, subject: str, key, warnings: list[str]) -> dict:
    """Najnowszy wiersz rejestru gminy (§3.2) na klucz. Obce węzły i czas z przyszłości odpadają."""
    events = _trusted(store.all(type=EventType.status, subject=subject), warnings, lambda e: e.node == store.node, NOT_OWN)
    return _latest(events, key=key)


def _level(termin: datetime | None, now: datetime) -> tuple[str, float | None]:
    if termin is None:
        return "NORMALNE", None
    zapas_h = (termin - now).total_seconds() / 3600 - CZAS_WYKONANIA_H
    if zapas_h < PILNE_H:
        return "PILNE", zapas_h
    return ("UWAGA" if zapas_h < UWAGA_H else "NORMALNE"), zapas_h


def _freshness(store, registry: dict[str, Event], now: datetime) -> tuple[list[dict], dict[str, Event]]:
    """Wiek najnowszego pomiaru każdej placówki z rejestru: ok / stare (po oczekiwanym meldunku) / nigdy."""
    rows, newest = [], {}
    for fid in sorted(registry):
        reports = [ev for ev in store.all(node=fid) if not in_future(ev.ts, now)]
        if not reports:
            if not expects_reports(registry[fid]):  # osiedla, szkoła (#142)
                continue
            rows.append({"node": fid, "wiek_min": None, "stan": "nigdy"})
            continue
        # Potrzeba i oferta z pakietu nie mają czasu pomiaru: liczyłyby wiek od importu, a 7 h stare dane by „odmłodniały”.
        measured = [ev for ev in reports if measured_at(ev)[1]] or reports
        newest[fid] = max(measured, key=lambda ev: (measured_at(ev)[0], ev.seq))
        wiek = _minutes(now, measured_at(newest[fid])[0])
        o = registry[fid].value.get("oczekiwany_meldunek_h")
        limit_h = o if isinstance(o, (int, float)) and not isinstance(o, bool) else STALE_AFTER_H
        rows.append({"node": fid, "wiek_min": wiek, "stan": "stare" if wiek > limit_h * 60 else "ok"})
    return rows, newest


def _facility(fid: str, reg: Event | None, deadline: dict | None, blocked: bool, fresh: dict | None, now) -> dict:
    v = reg.value if reg else {}
    if blocked:
        stan = "zablokowana"
    elif (fresh or {}).get("stan") == "nigdy" or (fresh is None and deadline is None):
        stan = "?"
    elif deadline and deadline["termin_min"] <= now:
        stan = "nie_dziala"
    else:
        stan = "dziala"
    zrodla = list(dict.fromkeys(([_ev(reg.id)] if reg else []) + (deadline or {}).get("cites", [])))
    return {
        "id": fid, "nazwa": v.get("nazwa") or fid, "typ": v.get("typ"), "x": v.get("x"), "y": v.get("y"),
        "klasa": v.get("klasa"), "ludzie": _people(v.get("ludzie")), "ludzie_lezacy": _people(v.get("ludzie_lezacy")),
        "stan": stan,
        "najwczesniej_min": _iso(deadline and deadline["termin_min"]),
        "najwczesniej_max": _iso(deadline and deadline["termin_max"]),
        "przyczyna": (deadline.get("przyczyna") or [deadline["zasob"]]) if deadline else [],
        "wiek_min": fresh["wiek_min"] if fresh else None, "zrodla": zrodla,
    }


def _item(node, poziom, czynnosc, termin, skutek, place, zrodla, wiek_min, akcja, odblokowuje=None, cause=False):
    return {
        "node": node, "poziom": poziom, "czynnosc": czynnosc,
        "termin_min": termin[0], "termin_max": termin[1], "skutek": skutek,
        "klasa": place.get("klasa"), "ludzie": _people(place.get("ludzie")), "odblokowuje": odblokowuje or [],
        "zrodla": zrodla, "wiek_min": wiek_min, "akcja": akcja, "przyczyna": cause,
    }


def _clock(iso: str | None) -> str:
    return f"{datetime.fromisoformat(iso).astimezone():%H:%M}" if iso else "?"


def _span(termin: tuple) -> str:
    """„o 12:00” bez rozrzutu, „między 11:00 a 12:30” z rozrzutem."""
    a, b = _clock(termin[0]), _clock(termin[1])
    return f"o {a}" if a == b else f"między {a} a {b}"


def _effect_item(place: dict, deadline: dict, now: datetime) -> dict:
    poziom, _ = _level(deadline["termin_min"], now)
    termin = (_iso(deadline["termin_min"]), _iso(deadline["termin_max"]))
    path = deadline.get("przyczyna") or []
    if len(path) > 1:  # termin z grafu: placówka traci funkcję, bo padnie źródło
        what = _zasob(path[0])
        skutek = f"{place['nazwa']} traci funkcję {_span(termin)} przez {' → '.join(path)}{_osob(place.get('ludzie'))}"
    else:
        what = _zasob(deadline["zasob"])
        skutek = f"{place['nazwa']}: {what} skończy się {_span(termin)}{_osob(place.get('ludzie'))}"
    return _item(place["id"], poziom, f"Zabezpiecz {what} dla {place['nazwa']}", termin, skutek,
                 place, place["zrodla"], place["wiek_min"] or 0, "dopasuj_zasob")


def _unknown_item(place: dict, spots: list[dict]) -> dict:
    spot = max(spots, key=lambda s: s["wiek_h"] or 0)
    akcja = "zapytaj_radio" if spot["akcja_typ"] == "radio" else "wyslij_patrol"
    skutek = "; ".join(s["opis"] for s in spots) + f" → {spot['akcja']}"
    termin = (place["najwczesniej_min"], place["najwczesniej_max"])
    wiek = int(spot["wiek_h"] * 60) if spot["wiek_h"] is not None else 0
    zrodla = list(dict.fromkeys(z for s in spots for z in s["zrodla"]))
    return _item(place["id"], "BRAK_DANYCH", f"Zdobądź aktualne dane z {place['nazwa']}", termin, skutek,
                 place, zrodla, wiek, akcja)


def _cause_item(b: BlockedResource, place: dict, targets: list[str], effects: list[dict], fresh, now) -> dict:
    """Stacja z paliwem bez prądu: odblokowuje odbiorców z zależności i dziedziczy ich najwcześniejszy termin."""
    termin, poziom = _inherit(effects, now)
    if b.przylacze_agregatu:
        czynnosc, akcja = f"Uruchom dystrybutor na stacji {place['nazwa']} (agregat → stacja)", "otworz_plan"
    else:
        czynnosc, akcja = f"Sprowadź elektryka lub agregat z rozdzielnią na stację {place['nazwa']}", "zglos_potrzebe"
    skutek = f"{b.reason}; bez tego nie zatankujesz: {', '.join(targets) or 'brak znanych odbiorców'}"
    klasy = [e["klasa"] for e in effects if e["klasa"] in KLASA_ORDER] + [place.get("klasa")]
    item = _item(b.node, poziom, czynnosc, termin, skutek, place, [_ev(e) for e in b.event_ids],
                 fresh["wiek_min"] if fresh and fresh["wiek_min"] is not None else 0, akcja, targets, cause=True)
    item["klasa"] = min((k for k in klasy if k in KLASA_ORDER), key=KLASA_ORDER.get, default=place.get("klasa"))
    item["ludzie"] = sum(e["ludzie"] for e in effects) or item["ludzie"]
    return item


def _inherit(effects: list[dict], now: datetime) -> tuple[tuple, str]:
    """Najwcześniejszy znany termin skutków (bez „?”) i poziom, który z niego wynika."""
    known = [e for e in effects if e["poziom"] != "BRAK_DANYCH" and e["termin_min"]]
    first = min(known, key=lambda e: datetime.fromisoformat(e["termin_min"]), default=None)
    termin = (first["termin_min"], first["termin_max"]) if first else (None, None)
    return termin, _level(datetime.fromisoformat(termin[0]) if termin[0] else None, now)[0]


def _below(children: dict[str, list[str]], roots) -> set[str]:
    """Wszystkie węzły grafu zależne od `roots` (bez nich samych)."""
    seen, stack = set(), list(roots)
    while stack:
        for nxt in children.get(stack.pop(), []):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen - set(roots)


def _beneficiaries(nodes, places: dict, res_node: dict) -> list[str]:
    """Placówki, które zyskują czas: węzły grafu w rejestrze albo zasoby przypisane placówce (AGR-P3 → wodociag)."""
    return sorted({res_node.get(n, n) for n in nodes} & set(places))


def _upstream(root: str, places: dict, deps, dla: str = "") -> str:
    """Działanie na źródle `root` z grafu: dowóz paliwa albo uruchomienie zasilania (nazwy z rejestru)."""
    edges = [d.value for d in deps if d.value.get("do") == root]
    names = ", ".join((places.get(e["od"]) or {}).get("nazwa") or e["od"] for e in edges)
    if edges and all(e.get("rodzaj") == "paliwo" for e in edges):
        return f"Dowieź paliwo do {root}{dla} (skąd: {names})"
    return f"Uruchom {names} (zasila {root}{dla})" if edges else f"Zabezpiecz {root}{dla}"


def _class(places: dict, nodes) -> str | None:
    return min((places[n].get("klasa") for n in nodes if places[n].get("klasa") in KLASA_ORDER),
               key=KLASA_ORDER.get, default=None)


def _depend_on(root: str, benef: list[str], places: dict) -> tuple[str, int]:
    ludzie = sum(_people(places[b].get("ludzie")) for b in benef)
    return f"bez {root} funkcję tracą: {', '.join(places[b]['nazwa'] for b in benef)} ({ludzie} osób)", ludzie


def _graph_cause(root: str, receivers: list[dict], benef: list[str], places, deps, fresh, now) -> dict:
    """Przyczyna z grafu: zasób `root`, od którego zależą odbiorcy bez własnych danych (osiedle, szkoła)."""
    termin, poziom = _inherit(receivers, now)
    kto, ludzie = _depend_on(root, benef, places)
    skutek = f"{kto} {_span(termin)}"
    klasa = _class(places, benef)
    zrodla = list(dict.fromkeys(z for r in receivers for z in r["zrodla"]))
    wiek = min((f["wiek_min"] for f in fresh if f and f["wiek_min"] is not None), default=0)
    return _item(root, poziom, _upstream(root, places, deps), termin, skutek, {"klasa": klasa, "ludzie": ludzie},
                 zrodla, wiek, "dopasuj_zasob", benef, cause=True)


def _fold_into_owner(item: dict, root: str, receivers: list[dict], benef: list[str], places, deps, now) -> dict:
    """Agregat placówki sam się kończy i zasila odbiorców bez danych: jedna pozycja właściciela, a nie dwie."""
    terminy = [item] + [r for r in receivers if r["termin_min"]]
    first = min(terminy, key=lambda r: datetime.fromisoformat(r["termin_min"]))
    kto, ludzie = _depend_on(root, benef, places)
    item.update(
        termin_min=first["termin_min"], termin_max=first["termin_max"],
        poziom=_level(datetime.fromisoformat(first["termin_min"]), now)[0],
        czynnosc=_upstream(root, places, deps, f" dla {places[item['node']]['nazwa']}"),
        skutek=f"{item['skutek']}; {kto}", ludzie=item["ludzie"] + ludzie,
        klasa=_class(places, benef + [item["node"]]) or item["klasa"],
        odblokowuje=[r["node"] for r in receivers], przyczyna=True,
        zrodla=list(dict.fromkeys(item["zrodla"] + [z for r in receivers for z in r["zrodla"]])),
    )
    return item


def _sort_key(it: dict) -> tuple:
    return (POZIOM_ORDER[it["poziom"]], KLASA_ORDER.get(it["klasa"], 3), -it["ludzie"], not it["przyczyna"], it["node"])


def _queue(now, registry, deadlines, blocked, fresh, spots, deps, gen_node, res_node) -> tuple[list[dict], dict]:
    places = {fid: _facility(fid, registry.get(fid), deadlines.get(fid), fid in blocked, fresh.get(fid), now)
              for fid in set(registry) | set(deadlines) | set(blocked)}
    by_node: dict[str, list[dict]] = {}
    for s in spots:
        # „Nigdy nie meldował” przy terminie znanym z danych gminy (agregat w rejestrze) to nie „?”.
        if s["rodzaj"] == "stare" or (s["rodzaj"] == "nigdy" and s["node"] not in deadlines):
            by_node.setdefault(s["node"], []).append(s)
    items: dict[str, dict] = {}
    for fid, place in places.items():
        if fid in by_node:
            items[fid] = _unknown_item(place, by_node[fid])
        elif fid in deadlines and fid not in blocked:
            items[fid] = _effect_item(place, deadlines[fid], now)
    children: dict[str, list[str]] = {}
    for d in deps:
        children.setdefault(d.value.get("od"), []).append(d.value.get("do"))
    # Odbiorca bez własnych danych (osiedle, szkoła) nie ma własnej akcji: idzie do przyczyny na początku ścieżki.
    receivers = {fid: deadlines[fid]["przyczyna"][0] for fid, it in items.items()
                 if it["poziom"] != "BRAK_DANYCH" and not deadlines[fid].get("own", True)}
    for fid, b in blocked.items():
        targets = [d.value["do"] for d in deps if d.value.get("od") == fid and d.value.get("rodzaj") == "paliwo"]
        # Bez grafu zależności (dane MVP) stacja tankuje wszystkie agregaty krytyczne; z grafem tylko swoich odbiorców.
        targets = targets or ([] if deps else sorted(gen_node))
        reach = _below(children, [fid])
        folded = [r for r, root in receivers.items() if root in reach]
        nodes = list(dict.fromkeys(gen_node.get(t, t) for t in targets))
        effects = [items[n] for n in nodes if n in items] + [items.pop(r) for r in folded]
        for r in folded:
            receivers.pop(r)
        items[fid] = _cause_item(b, places[fid], targets + folded, effects, fresh.get(fid), now)
        if reach:  # ludzie i klasa: wszyscy, którzy zależą od stacji, nie tylko pierwsi odbiorcy paliwa
            benef = _beneficiaries(reach, places, res_node)
            items[fid]["ludzie"] = sum(places[n].get("ludzie") or 0 for n in benef) or items[fid]["ludzie"]
    by_root: dict[str, list[str]] = {}
    for r, root in receivers.items():
        by_root.setdefault(root, []).append(r)
    for root, recs in by_root.items():
        benef = _beneficiaries(_below(children, [root]), places, res_node)
        owner = res_node.get(root)
        mine = items.get(owner)
        if (root in gen_node and mine and not mine["przyczyna"] and mine["poziom"] != "BRAK_DANYCH"
                and deadlines[owner]["zasob"].removeprefix("paliwo ") == root):
            items[owner] = _fold_into_owner(mine, root, [items.pop(r) for r in recs], benef, places, deps, now)
            continue
        items[root] = _graph_cause(root, [items.pop(r) for r in recs], benef, places, deps,
                                   [fresh.get(owner)], now)
    return sorted(items.values(), key=_sort_key), places


def _deadlines(store, now: datetime, registry: dict, warnings: list[str]) -> tuple[dict[str, dict], list[str]]:
    """Termin każdej placówki: własny (`stock_deadlines`) albo wcześniejszy z grafu zależności (`impact_analysis`)."""
    own = stock_deadlines(store, now)
    out = {fid: {**d, "cites": [_ev(e) for e in d["zrodla"]], "own": True} for fid, d in own.items()}
    impact = impact_analysis(store, now)  # own=None: terminy per węzeł grafu (zasób, agregat), #133
    warnings += impact.data.get("ostrzezenia", [])
    for p in impact.data["placowki"]:
        fid, path = p["id"], p["przyczyna"]
        # Węzły infrastruktury grafu (SUW-1, Z1) nie są placówkami: tylko rejestr albo własny termin.
        if not p["termin_min"] or len(path) < 2 or (fid not in registry and fid not in own):
            continue
        t_min, t_max = datetime.fromisoformat(p["termin_min"]), datetime.fromisoformat(p["termin_max"])
        if fid not in out or t_min < out[fid]["termin_min"]:
            out[fid] = {"termin_min": t_min, "termin_max": t_max, "zasob": path[0], "zrodla": [],
                        "przyczyna": path, "cites": p["zrodla"], "own": fid in own}
    return out, impact.event_ids


def _plan(store) -> dict:
    """Plan operacyjny (#104) i jego trasy; bez modułu albo bez planu: `plan` None, `trasy` [] (§10.2)."""
    try:
        from golab.logistics.plan import load_operational_plan
    except ImportError:
        return {"plan": None, "trasy": []}
    plan = load_operational_plan(store)
    if not plan:
        return {"plan": None, "trasy": []}
    plan = dict(plan)
    return {"plan": plan, "trasy": plan.pop("trasy", None) or []}


def _roads(store, now: datetime) -> tuple[list[dict], list[str]]:
    """Drogi po meldunkach służb (`effective_roads`, #182/#183): stan, czas pomiaru i ev: wiersza albo meldunku."""
    from golab.logistics.roads import effective_roads  # logistics importuje planning: import w funkcji

    drogi = sorted(effective_roads(store, now), key=lambda r: r["odcinek"])
    full = {_ev(ev.id): ev.id for ev in store.all(type=EventType.status, subject="droga")}
    return drogi, [full[z] for d in drogi for z in d["zrodla"] if z in full]


def _snapshot(store, now: datetime) -> tuple[dict, list[str], list[str]]:
    warnings: list[str] = []
    registry = _own_rows(store, "placowka_rejestr", lambda e: e.value.get("id") or None, warnings)
    deps = list(_own_rows(store, "zaleznosc", lambda e: (e.value.get("od"), e.value.get("do")), warnings).values())
    drogi, road_ids = _roads(store, now)
    swiezosc_rows, _ = _freshness(store, registry, now)
    fresh = {w["node"]: w for w in swiezosc_rows}
    deadlines, impact_ids = _deadlines(store, now, registry, warnings)
    rows = stock_rows(store, now)[0]
    gen_node = {r["zasob"].removeprefix("paliwo "): r["node"] for r in rows if r["rodzaj"] == "agregat"}
    res_node = {r["zasob"].removeprefix("paliwo "): r["node"] for r in rows}  # węzeł grafu (Z1, AGR-P3) → placówka
    blocked = {b.node: b for b in find_blocked_resources(store, warnings)}
    spots = find_blind_spots(store, now)
    kolejka, places = _queue(now, registry, deadlines, blocked, fresh, spots.data["niewiedza"], deps, gen_node, res_node)
    sluzby, service_ids = services_snapshot(store, now, warnings)
    for r in sluzby:  # szpital bez wiersza w sluzby.xlsx: nazwa z rejestru placówek
        if r["nazwa"] == r["id"] and r["id"] in places:
            r["nazwa"] = places[r["id"]]["nazwa"]
    for p in places.values():
        p["kategoria"] = category(p["id"], p.get("typ"), store.node, {r["id"] for r in sluzby if r["rodzaj"]})
    zaleznosci = []
    for d in deps:
        src = places.get(d.value.get("od"))
        zaleznosci.append({
            "od": d.value.get("od"), "do": d.value.get("do"), "rodzaj": d.value.get("rodzaj"),
            "bufor_h": d.value.get("bufor_h"), "stan": src["stan"] if src else "?",
            "termin_min": src["najwczesniej_min"] if src else None, "zrodla": [_ev(d.id)],
        })
    snapshot = {
        "teraz": now.isoformat(),
        "swiezosc": swiezosc_rows,
        "kolejka": kolejka,
        "placowki": sorted(places.values(), key=lambda p: p["id"]),
        "zaleznosci": zaleznosci,
        "sluzby": sluzby,
        "drogi": drogi,
        "niewiedza": [
            {k: s.get(k) for k in NIEWIEDZA_KEYS} for s in spots.data["niewiedza"]
        ],
        **_plan(store),
    }
    warnings += spots.data["ostrzezenia"]
    cited = [r.id for r in registry.values()] + [d.id for d in deps] + road_ids + spots.event_ids
    cited += [eid for b in blocked.values() for eid in b.event_ids] + [e for d in deadlines.values() for e in d["zrodla"]]
    cited += impact_ids + service_ids
    return snapshot, list(dict.fromkeys(warnings)), list(dict.fromkeys(cited))


def situation_snapshot(store, now: datetime | None = None) -> dict:
    """Cały obraz gminy jako JSON wg kontraktu §10.2 (panel P2/P3, `golab status`)."""
    return _snapshot(store, now or datetime.now(UTC))[0]


def situation_overview(store, now: datetime | None = None) -> ToolResult:
    """Narzędzie: kolejka priorytetów (przyczyny przed skutkami) z terminem, skutkiem zaniechania i źródłem."""
    now = now or datetime.now(UTC)
    snap, warnings, cited = _snapshot(store, now)
    lines = []
    for n, it in enumerate(snap["kolejka"], 1):
        a, b = _clock(it["termin_min"]), _clock(it["termin_max"])
        termin = ("termin ?" if not it["termin_min"] else f"termin {a}" if a == b else f"termin {a}–{b}")
        cites = " ".join(f"[{z}]" for z in it["zrodla"])
        lines.append(f"{n}. {SYMBOL[it['poziom']]} {it['czynnosc']} — {termin}; {it['skutek']} {cites} "
                     f"(dane sprzed {it['wiek_min']} min)")
    summary = ("Kolejka: " + "; ".join(lines) + ".") if lines else "Kolejka pusta: brak terminów i blokad w danych."
    summary += f" Czas wykonania przyjęty {CZAS_WYKONANIA_H:g} h (założenie, dopóki nie ma tras)."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    data = {"teraz": snap["teraz"], "kolejka": snap["kolejka"], "warnings": warnings,
            "czas_wykonania_h": CZAS_WYKONANIA_H}
    return ToolResult(summary=summary, data=data, event_ids=cited)

