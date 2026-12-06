"""Podgląd skutku planu (#183): które terminy przesuwa każde działanie planu operacyjnego, zanim sztab zatwierdzi go w Air.

Rachunki robi kod, nie LLM. Działanie zmienia wiersze prognozy zapasów (`stock_rows`), a graf zależności
(`compare_terms`) mówi, które węzły zyskują czas. Reguły są jawnymi założeniami (pole `opis`):
- agregat do placówki: jej zapasy krytyczne, które schodzą (zbiornik bez pompy, chłód), przestają schodzić;
  własne agregaty placówki (paliwo AGR-…) dalej palą swoje paliwo;
- paliwo w litrach do placówki: jej najwcześniej kończący się agregat zyskuje litry / spalanie godzin
  (z rozrzutem spalania jak w prognozie);
- dojazd po terminie zasobu: termin zostaje, działanie oznaczone jako spóźnione.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from golab.planning.fuel import fmt
from golab.planning.impact import _hm, _now, compare_terms
from golab.planning.stock import _range, stock_rows
from golab.schemas import ToolResult

PALIWA = {"on", "olej napędowy", "paliwo", "pb", "benzyna"}
NO_DATA = "brak terminu w danych dla tej placówki, nie wiem, ile czasu daje"


def _at(iso) -> datetime | None:
    if not iso:
        return None
    t = datetime.fromisoformat(iso)
    return t if t.tzinfo else t.astimezone()


def _key(row: dict) -> tuple[str, str]:
    return row["node"], row["zasob"]


def _changes(p: dict, rows: list[dict]) -> tuple[dict[tuple, dict | None], list[dict], str]:
    """Wiersze zapasu, które zmienia działanie: klucz (węzeł, zasób) → nowy wiersz albo None (przestaje schodzić)."""
    do, przyjazd = p.get("do"), _at(p.get("przyjazd"))
    mine = [r for r in rows if r["node"] == do and r["termin_min"] and r.get("krytyczny") is not False]
    if p.get("moc_kw") is not None:
        hit = [r for r in mine if r["rodzaj"] == "zapas"]
        opis = f"agregat {fmt(p['moc_kw'])} kW daje prąd {do}: zapasy, które schodzą bez prądu, przestają schodzić"
        fix = {_key(r): None for r in hit}
    elif str(p.get("zasob", "")).lower() in PALIWA and p.get("jm") == "l" and p.get("ilosc"):
        gens = [r for r in mine if r["rodzaj"] == "agregat" and r.get("zuzycie_na_h")]
        hit = gens[:1]  # stock_rows: najwcześniejsze najpierw
        opis = f"{fmt(p['ilosc'])} l do {do}: agregat zyskuje litry / spalanie godzin"
        fix = {}
        for r in hit:
            lo, hi = _range(p["ilosc"], r["zuzycie_na_h"])
            fix[_key(r)] = {**r, "termin_min": (_at(r["termin_min"]) + timedelta(hours=lo)).isoformat(),
                            "termin_max": (_at(r["termin_max"]) + timedelta(hours=hi)).isoformat()}
    else:
        return {}, [], f"{p.get('zasob')} do {do}: reguła nie obejmuje tego zasobu, terminów nie przesuwam"
    if not hit:
        return {}, [], f"{opis}; {NO_DATA}"
    zasoby = []
    for r in hit:
        late = przyjazd is not None and przyjazd > _at(r["termin_min"])
        if late:
            fix.pop(_key(r))
        new = fix.get(_key(r))
        zasoby.append({"node": r["node"], "zasob": r["zasob"], "termin_przed": r["termin_min"],
                       "termin_po": r["termin_min"] if late else (new["termin_min"] if new else None),
                       "spozniony": late, "zrodla": ["ev:" + z[:8] for z in r["zrodla"]]})
    return fix, zasoby, opis


def _effect(store, now: datetime, fix: dict) -> dict:
    if not fix:
        return {"zmiany": [], "event_ids": [], "ostrzezenia": []}
    return compare_terms(store, now, lambda r: fix.get(_key(r), r) if _key(r) in fix else r)


def _people(rows: list[dict]) -> int:
    """Ludzie z rejestru placówek, które zyskują czas (węzły infrastruktury jak Z1 nie mają ludzi)."""
    return int(sum(r["ludzie"] or 0 for r in rows if _gains(r)))


def _gains(r: dict) -> bool:
    return r["termin_po"] is None or (r["termin_przed"] is not None and _at(r["termin_po"]) > _at(r["termin_przed"]))


def _line(name: str, d: dict, now: datetime) -> str:
    if any(z["spozniony"] for z in d["zasoby"]):
        late = ", ".join(f"{z['zasob']} kończy się o {_hm(z['termin_przed'], now)}" for z in d["zasoby"] if z["spozniony"])
        return f"{name}: przyjazd {_hm(d['przyjazd'], now)} po terminie ({late}), nic nie zyskuje"
    if not d["wezly"]:
        return f"{name}: {d['opis']}"
    segs = [f"{r['id']} {_hm(r['termin_przed'], now) if r['termin_przed'] else '?'} → "
            f"{_hm(r['termin_po'], now) if r['termin_po'] else 'brak terminu'} {''.join(f'[{z}]' for z in r['zrodla'])}"
            for r in d["wezly"]]
    return f"{name}: ludzi {d['ludzie']}; " + "; ".join(segs)


def plan_effect(store, plan: dict | None = None, now: datetime | None = None) -> ToolResult:
    """Dla każdego przydziału planu (i całego planu naraz) węzły, których termin się przesuwa, z ludźmi i ev:.
    Tylko odczyt: nic nie zapisuje. Bez `plan` bierze najnowszy plan operacyjny z dziennika."""
    now = _now(now)
    if plan is None:
        from golab.logistics.plan import load_operational_plan
        plan = load_operational_plan(store)
    if not plan:
        return ToolResult(summary="Brak planu operacyjnego do oceny.",
                          data={"teraz": now.isoformat(), "plan": None, "dzialania": [], "razem": None}, event_ids=[])
    rows = stock_rows(store, now)[0]
    dzialania, every, ids, warnings = [], {}, [], []
    for p in plan.get("przydzialy") or []:
        fix, zasoby, opis = _changes(p, rows)
        every.update(fix)
        eff = _effect(store, now, fix)
        ids += eff["event_ids"] + [z for r in rows if _key(r) in fix for z in r["zrodla"]]
        warnings += eff["ostrzezenia"]
        name = f"{p.get('zasob')} {p.get('od')} → {p.get('do')}"
        wezly = [r for r in eff["zmiany"] if _gains(r)]
        dzialania.append({"dzialanie": name, "od": p.get("od"), "do": p.get("do"), "zasob": p.get("zasob"),
                          "przyjazd": p.get("przyjazd"), "opis": opis, "zasoby": zasoby, "wezly": wezly,
                          "ludzie": _people(wezly),
                          "zrodla": list(dict.fromkeys(list(p.get("zrodla") or [])
                                                       + [z for x in zasoby + wezly for z in x["zrodla"]]))})
    eff = _effect(store, now, every)
    wezly = [r for r in eff["zmiany"] if _gains(r)]
    razem = {"wezly": wezly, "ludzie": _people(wezly),
             "zrodla": list(dict.fromkeys(z for r in wezly for z in r["zrodla"]))}
    lines = [_line(d["dzialanie"], d, now) for d in dzialania]
    summary = (f"Skutek planu {plan.get('id')}: " + " | ".join(lines) + f". Cały plan: ludzi {razem['ludzie']}, "
               f"węzłów z dłuższym terminem {len(wezly)}. Reguły to założenia, nie pomiar.") if lines \
        else f"Plan {plan.get('id')} nie ma przydziałów, nic nie przesuwa terminów."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(dict.fromkeys(warnings)) + "."
    return ToolResult(summary=summary,
                      data={"teraz": now.isoformat(), "plan": plan.get("id"), "dzialania": dzialania, "razem": razem},
                      event_ids=list(dict.fromkeys(ids + eff["event_ids"] + list(plan.get("event_ids") or []))))
