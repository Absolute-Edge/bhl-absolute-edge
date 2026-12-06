"""Porady z kodu (#144): co zrobić, dlaczego, co jeśli nic, założenia, ryzyko i źródła.

Rachunki robi kod: kolejka z `situation` (przyczyny przed skutkami), przydziały ofert z `match_resources` (#102)
z powodami odrzuceń, przeniesienie zapasów z chłodu, który się kończy, mapa niewiedzy (#100) i blokady bez przyłącza.
Model tylko układa i cytuje te porady. Nic tu nie pisze do dziennika.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from golab.events.blind_spots import find_blind_spots
from golab.logistics import match_resources, road_network
from golab.logistics.plan import load_operational_plan
from golab.planning.fuel import _latest, find_blocked_resources, fmt
from golab.planning.situation import _clock, _ev, _own_rows, _snapshot, _span
from golab.planning.stock import stock_rows
from golab.schemas import EventType, ToolResult

__all__ = ["advise", "needs_and_offers"]

COLD = {"chlod", "chłód"}
# Zapasy, które bez chłodu tracą wartość. Lista w kodzie, bo karta placówki nie mówi, co wymaga lodówki.
CHILLED = {"insulina", "szczepionki", "leki_chlodzone", "leki chłodzone"}
KLASA_ORDER = {"A": 0, "B": 1, "C": 2}
FAR = "9999-12-31T00:00:00+00:00"
# Źródła wyniku = źródła porad w kolejności kolejki, nie cała migawka (#225: 78 pozycji i 72 s na Bieliku).
# Cytaty dalszych porad zostają w tekście, a walidator uznaje id cytowane w wyniku narzędzia.
MAX_SOURCES = 15


def _clean(v: dict) -> dict:
    return {k: x for k, x in v.items() if not k.startswith("_")}


def _number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def needs_and_offers(store, now: datetime | None = None, kolejka: list[dict] | None = None):
    """Wejście do `match_resources` z dziennika: (potrzeby w kolejności priorytetu, oferty, dojazd).

    Potrzeby: przyłącze zablokowanej stacji jako pierwsze (przyczyna, termin z kolejki), potem zdarzenia `potrzeba`
    w kolejności kolejki (pozycja placówki albo zasobu, którego jest właścicielem), terminu i klasy placówki. Oferty: `oferta` z `ilosc_oferowana` (już po `compute_offer`, bez rezerwy; brak pola
    pomijamy, 0 to brak nadwyżki) oraz mobilne agregaty z rejestru gminy. Dojazd: sieć dróg (`road_network`).
    """
    now = now or datetime.now(UTC)
    warnings: list[str] = []
    klasa = {fid: r.value.get("klasa") for fid, r in
             _own_rows(store, "placowka_rejestr", lambda e: e.value.get("id") or None, warnings).items()}
    termin = {it["node"]: it["termin_min"] for it in kolejka or []}
    owner = {r["zasob"].removeprefix("paliwo "): r["node"] for r in stock_rows(store, now)[0]}
    rank: dict[str, int] = {}
    for i, it in enumerate(kolejka or []):
        rank.setdefault(owner.get(it["node"], it["node"]), i)
    first = [{"id": b.event_ids[0], "node": b.node, "kategoria": "agregat", "ilosc": 1.0, "jm": "szt",
              "moc_kw_min": b.moc_przylacza_kw, "termin": termin.get(b.node)}
             for b in find_blocked_resources(store) if b.przylacze_agregatu and b.moc_przylacza_kw]
    raw = _latest(store.all(type=EventType.need, subject="potrzeba"),
                  key=lambda e: f"{e.node}|{e.value.get('kategoria')}")
    needs = [{"id": e.id, "node": e.node, **_clean(e.value)} for e in raw.values()]
    needs.sort(key=lambda n: (rank.get(n["node"], len(rank)), n.get("termin") or FAR, KLASA_ORDER.get(klasa.get(n["node"]), 9), n["node"]))
    offers = [{"id": e.id, "node": e.node, **_clean(e.value)} for e in _latest(
        store.all(type=EventType.offer, subject="oferta"), key=lambda e: f"{e.node}|{e.value.get('zasob')}").values()
        if _number(e.value.get("ilosc_oferowana"))]
    for e in _own_rows(store, "agregat", lambda e: e.value.get("id") or None, warnings).values():
        v = e.value
        if v.get("mobilny") is True and _number(v.get("moc_kw")) and v.get("node"):
            offers.append({"id": e.id, "node": v["node"], "zasob": f"agregat {v['id']}", "ilosc_oferowana": 1.0,
                           "jm": "szt", "moc_kw": v["moc_kw"]})
    return first + needs, offers, road_network(store, now)


def _what(p: dict) -> str:
    """Przydział po ludzku: „agregat AGR-OSP (12 kW), przyjazd 09:10” albo „40 l ON z budowlana, przyjazd 09:25”."""
    if p.get("moc_kw") is not None:
        kto = p["zasob"] if p["zasob"].startswith("agregat ") else f"{p['zasob']} {p['od']}"
        return f"{kto} ({fmt(p['moc_kw'])} kW), przyjazd {_clock(p['przyjazd'])}"
    pojazd = f" ({p['pojazd']})" if p.get("pojazd") else ""
    return f"{fmt(p['ilosc'])} {p.get('jm') or ''} {p['zasob']} z {p['od']}, przyjazd {_clock(p['przyjazd'])}{pojazd}"


def _follow_plan(przydzialy: list[dict], plan: dict | None) -> None:
    """Zatwierdzony plan operacyjny (#104) ma przyjazd z karty trasy pojazdu, więc ten sam przydział bierze go z planu.

    Przydział, którego plan nie ma, zostaje z dopasowania i dostaje znacznik `poza_planem`. Propozycja nic nie zmienia.
    """
    if not plan or plan.get("status") != "approved":
        return
    # Ten sam przydział to ta sama potrzeba i oferta (źródła), bo nazwy zasobów plan i porady piszą inaczej
    # („agregat” z węzłem w planie, „agregat AGR-OSP” tu).
    key = lambda p: (p["do"], tuple(p.get("zrodla") or ()))  # noqa: E731
    w_planie = {key(q): q for q in plan.get("przydzialy", [])}
    for p in przydzialy:  # mutuje p
        q = w_planie.get(key(p))
        gid = p["zasob"].removeprefix("agregat ")
        if q is None and any(w.startswith(f"{gid} zarezerwowany dla {p['do']}") for w in plan.get("ostrzezenia", [])):
            p["rezerwacja"] = plan["id"]  # agregat dla stacji rezerwuje plan paliwowy; godzina zostaje z dróg
            continue
        if q is None:
            p["poza_planem"] = plan["id"]
            continue
        p.update(przyjazd=q.get("przyjazd") or p["przyjazd"], plan=plan["id"])
        if q.get("pojazd"):
            p["pojazd"] = q["pojazd"]


def _by_need(match: dict) -> dict[str, dict]:
    """Wynik dopasowania na potrzebę (etykieta z match_resources): węzeł, przydziały, brak, odrzucone, ostrzeżenia."""
    out: dict[str, dict] = {}

    def slot(label: str, node: str) -> dict:
        return out.setdefault(label, {"node": node, "przydzialy": [], "brak": None, "odrzucone": [], "ryzyko": []})

    for p in match["przydzialy"]:
        s = slot(p["potrzeba"], p["do"])
        s["przydzialy"].append(p)
        who = f"{p['zasob']} {p['od']}"
        s["ryzyko"] += [w for w in match["ostrzezenia"] if w.startswith(who)]
    for u in match["niezaspokojone"]:
        slot(u["potrzeba"], u["node"])["brak"] = u
    for r in match["odrzucone"]:
        if r["potrzeba"] in out:
            out[r["potrzeba"]]["odrzucone"].append(r["powod"])
    return out


def _porada(rodzaj, node, co, dlaczego, jesli_nic, zrodla, termin=(None, None), place=None, zalozenia=None,
            ryzyko=None, **extra) -> dict:
    place = place or {}
    return {"rodzaj": rodzaj, "node": node, "co": co, "dlaczego": dlaczego, "jesli_nic": jesli_nic,
            "zalozenia": zalozenia or [], "ryzyko": list(dict.fromkeys(ryzyko or [])),
            "zrodla": list(dict.fromkeys(zrodla)), "termin_min": termin[0], "termin_max": termin[1],
            "ludzie": place.get("ludzie", 0), "klasa": place.get("klasa"), **extra}


def _matched(slots: list[dict]) -> tuple[list[str], list[str], list[str], list[str], list[str]]:
    """(co, dlaczego, ryzyko, zalozenia, zrodla) z dopasowania potrzeb jednej pozycji."""
    co, why, risk, assume, src = [], [], [], [], []
    for s in slots:
        co += [_what(p) for p in s["przydzialy"]]
        src += [z for p in s["przydzialy"] for z in p["zrodla"]]
        if s["brak"]:
            risk.append(f"brak przydziału: {s['brak']['powod']}")
            src += s["brak"]["zrodla"]
        if s["odrzucone"]:
            why.append("odrzucone: " + "; ".join(s["odrzucone"]))
        risk += s["ryzyko"]
    przydzialy = [p for s in slots for p in s["przydzialy"]]
    risk += [f"{_what(p)}: poza zatwierdzonym planem {p['poza_planem']}" for p in przydzialy if "poza_planem" in p]
    plany = dict.fromkeys(p["plan"] for p in przydzialy if "plan" in p)
    assume += [f"przyjazd i pojazd wg zatwierdzonego planu {i}" for i in plany]
    assume += [f"agregat zarezerwowany w zatwierdzonym planie {i}"
               for i in dict.fromkeys(p["rezerwacja"] for p in przydzialy if "rezerwacja" in p)]
    if any("plan" not in p for p in przydzialy):
        assume.append("przyjazd liczony z czasów przejazdu w drogi.xlsx, bez załadunku")
    return co, why, risk, assume, src


def _rodzaj(it: dict) -> str:
    if it["poziom"] == "BRAK_DANYCH":
        return "brak_danych"
    if it["akcja"] == "zglos_potrzebe":
        return "blokada"
    return "przyczyna" if it["przyczyna"] else "skutek"


def _item_advice(it: dict, place: dict, slots: list[dict], spot: dict | None) -> dict:
    co, why, risk, assume, src = _matched(slots)
    termin = (it["termin_min"], it["termin_max"])
    skutek = it["skutek"]
    dlaczego = [f"termin {_span(termin)}"] if it["termin_min"] else []
    if it["ludzie"]:
        dlaczego.append(f"dotyczy {it['ludzie']} osób, klasa {it['klasa']}")
    if it["odblokowuje"]:
        dlaczego.append("odblokowuje: " + ", ".join(it["odblokowuje"]))
    czynnosc = it["czynnosc"]
    if spot:
        czynnosc += f" → {spot['akcja']}"
        dlaczego.insert(0, spot["opis"])
        src += spot["zrodla"]
        nic = f"decyzje dla {place.get('nazwa') or it['node']} opieramy na starych danych albo „?”"
        skutek = nic + (f"; z grafu funkcję może stracić {_span(termin)}" if it["termin_min"] else "")
    if it["wiek_min"] and it["wiek_min"] > 60:
        risk.append(f"dane sprzed {it['wiek_min'] // 60} h {it['wiek_min'] % 60} min")
    return _porada(_rodzaj(it), it["node"], czynnosc + ("" if not co else " — " + "; ".join(co)),
                   "; ".join(dlaczego + why) or it["skutek"].split("; bez tego")[0], skutek, it["zrodla"] + src, termin,
                   {"ludzie": it["ludzie"], "klasa": it["klasa"]}, assume, risk)


def _cold_moves(store, now, places, fresh, travel, slots_of) -> dict[str, dict]:
    """Przeniesienie zapasów z chłodu, który skończy się wcześniej niż agregat innej placówki (z dojazdem)."""
    rows = stock_rows(store, now)[0]
    gens = [r for r in rows if r["rodzaj"] == "agregat" and r["termin_min"]]
    chilled = _latest(store.all(type=EventType.status, subject="zapas"),
                      key=lambda e: f"{e.node}|{e.value.get('zasob')}" if e.value.get("zasob") in CHILLED else None)
    out = {}
    for cold in (r for r in rows if r["zasob"] in COLD and r["krytyczny"] and r["termin_max"]):
        src_id = cold["node"]
        goods = [e for e in chilled.values() if e.node == src_id]
        if not goods:
            continue
        end = datetime.fromisoformat(cold["termin_max"])
        targets = [(travel(src_id, g["node"]), g) for g in gens
                   if g["node"] != src_id and datetime.fromisoformat(g["termin_min"]) > end]
        targets = sorted(((m, g) for m, g in targets if m is not None), key=lambda t: (t[0], t[1]["node"]))
        if not targets:
            continue
        minutes, gen = targets[0]
        gid, dst = gen["zasob"].removeprefix("paliwo "), gen["node"]
        nazwa = {fid: (places.get(fid) or {}).get("nazwa") or fid for fid in (src_id, dst)}
        what = ", ".join(f"{e.value['zasob']} ({fmt(e.value['ilosc'])} {e.value.get('jm') or ''})".replace(" )", ")")
                         if _number(e.value.get("ilosc")) else f"{e.value['zasob']} (ilość ?)" for e in goods)
        termin = (cold["termin_min"], cold["termin_max"])
        przyjazdy = [p["przyjazd"] for s in slots_of(src_id) for p in s["przydzialy"]]
        if any(datetime.fromisoformat(t) < end for t in przyjazdy):
            dostawa = f"agregat dla {nazwa[src_id]} dojedzie {_clock(min(przyjazdy))}, więc to wariant zapasowy"
        else:
            dostawa = "żaden agregat nie dojedzie przed tym terminem"
        ryzyko = [f"agregat {gid} skończy paliwo {_span((gen['termin_min'], gen['termin_max']))}, potem przenieść dalej"]
        f = fresh.get(dst)
        if f and f["stan"] == "nigdy":
            ryzyko.append(f"{nazwa[dst]} nigdy nie meldował: nie wiemy, czy przyjmie zapasy")
        elif f and f["stan"] != "ok":
            ryzyko.append(f"dane z {nazwa[dst]} sprzed {fmt(f['wiek_min'] / 60)} h")
        out[src_id] = _porada(
            "przeniesienie", src_id, f"Przenieś z {nazwa[src_id]} do {nazwa[dst]} zapasy wymagające chłodu: {what}",
            f"chłód w {nazwa[src_id]} skończy się {_span(termin)}; agregat {gid} w {nazwa[dst]} pracuje dłużej, paliwo "
            f"skończy się {_span((gen['termin_min'], gen['termin_max']))}; {dostawa}",
            f"{what} bez chłodu {_span(termin)}",
            [_ev(i) for i in cold["zrodla"] + [e.id for e in goods] + list(gen["zrodla"])], termin,
            places.get(src_id), [f"{nazwa[dst]} ma sprawną lodówkę zasilaną z {gid}: karta tego nie podaje",
                                 f"dojazd {minutes:.0f} min drogami z rejestru"], ryzyko, cel=dst)
    return out


def advise(store, now: datetime | None = None) -> ToolResult:
    """Narzędzie: porady z kodu w kolejności kolejki. Każda ma co, dlaczego, jeśli nic, założenia, ryzyko, źródła."""
    now = now or datetime.now(UTC)
    snap, warnings, cited = _snapshot(store, now)
    places = {p["id"]: p for p in snap["placowki"]}
    fresh = {w["node"]: w for w in snap["swiezosc"]}
    owner = {r["zasob"].removeprefix("paliwo "): r["node"] for r in stock_rows(store, now)[0]}
    needs, offers, travel = needs_and_offers(store, now, snap["kolejka"])
    match = match_resources(needs, offers, travel, now=now.astimezone())
    _follow_plan(match.data["przydzialy"], load_operational_plan(store))
    by_need = _by_need(match.data)
    used: set[str] = set()

    def slots_of(fid: str) -> list[dict]:
        return [s for s in by_need.values() if s["node"] == fid]

    spots = find_blind_spots(store, now).data["niewiedza"]
    moves = _cold_moves(store, now, places, fresh, travel, slots_of)
    porady = []
    for it in snap["kolejka"]:
        fid = it["node"] if it["node"] in places else owner.get(it["node"], it["node"])
        labels = [k for k, s in by_need.items() if s["node"] == fid and k not in used]
        used.update(labels)
        spot = next((s for s in spots if s["node"] == it["node"]), None) if it["poziom"] == "BRAK_DANYCH" else None
        porady.append(_item_advice(it, places.get(fid, {}), [by_need[k] for k in labels], spot))
        if fid in moves:
            porady.append(moves.pop(fid))
    porady += moves.values()
    for label, s in by_need.items():
        if label in used:
            continue
        co, why, risk, assume, src = _matched([s])
        place = places.get(s["node"], {})
        if co:
            porady.append(_porada("przydzial", s["node"], f"Wyślij do {place.get('nazwa') or s['node']}: "
                                  + "; ".join(co), f"potrzeba {label}", f"{label} bez pokrycia", src,
                                  place=place, zalozenia=assume, ryzyko=risk))
        elif s["brak"]:
            porady.append(_porada("brak_oferty", s["node"], f"Szukaj zasobu: {label}", s["brak"]["powod"],
                                  f"{label} bez pokrycia", s["brak"]["zrodla"], place=place, ryzyko=why))
    covered = {it["node"] for it in snap["kolejka"] if it["poziom"] == "BRAK_DANYCH"}
    for s in spots:
        if s["node"] not in covered:
            nazwa = s.get("nazwa") or s["node"]
            porady.append(_porada("brak_danych", s["node"], f"Zdobądź dane od {nazwa} → {s['akcja']}", s["opis"],
                                  "rachunki dla tej placówki zostają z „?”", s["zrodla"], place=places.get(s["node"])))
    by_short = {_ev(i): i for i in cited + match.event_ids}
    shown = dict.fromkeys(z for p in porady for z in p["zrodla"])
    ids = [by_short[z] for z in shown if z in by_short][:MAX_SOURCES]
    lines = [f"{n}. {p['co']} — {p['dlaczego']}. Jeśli nic: {p['jesli_nic']}. "
             + " ".join(f"[{z}]" for z in p["zrodla"]) for n, p in enumerate(porady, 1)]
    summary = "Porady: " + (" ".join(lines) if lines else "brak, bo w danych nie ma terminów, potrzeb ani luk.")
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    return ToolResult(summary=summary, data={"teraz": snap["teraz"], "porady": porady, "warnings": warnings},
                      event_ids=ids)
