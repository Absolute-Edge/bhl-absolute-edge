"""Pochodzenie zdarzenia i sprzęt z właścicielem (#190) do Dziennika i Bazy › Sprzęt i zasoby.

`origin_of` mówi, jak fakt dotarł do gminy: pakiet (z importu: plik, podpis, nadawca), meldunek służby
(kanał, kto przekazał, wiarygodność z meldunku) albo rejestr / wpis na miejscu. `equipment` składa jedną listę
sprzętu: agregaty z rejestru, pojazdy i oferty z pakietów, zasoby służb i patrole z meldunków.
Agregat z rejestru stojący w jednostce, która melduje swój agregat, to jeden wpis (meldunek jest świeższy).
Tylko odczyt: nic nie zapisuje.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import PurePath

from golab.schemas import Event, EventType, ToolResult

REGISTER_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".csv"}
REPORT_SUBJECTS = ("zasoby_sluzby", "stan_szpitala", "kurier")
ITEM_KEYS = ("id", "co", "moc_kw", "ladownosc", "ilosc", "jm", "wlasciciel", "nazwa_wlasciciela", "kategoria",
             "dostepny", "dostepny_od", "dostepny_do", "zajety_w_planie", "gdzie", "skad", "zrodla")


def _ev(eid: str) -> str:
    return "ev:" + eid[:8]


def _at(iso) -> datetime | None:
    if not iso:
        return None
    t = datetime.fromisoformat(str(iso))
    return t if t.tzinfo else t.astimezone()


class Origins:
    """Kontekst liczony raz na magazyn: rejestr placówek i służb, importy pakietów."""

    def __init__(self, store):
        from golab.planning.services import services_registry

        self.store = store
        self.node = store.node
        self.places = {e.value.get("id"): e.value for e in store.all(type=EventType.status, subject="placowka_rejestr")
                       if e.node == store.node}
        self.services = set(services_registry(store)) | {
            e.value.get("jednostka") for s in REPORT_SUBJECTS for e in store.all(subject=s) if e.value.get("jednostka")}
        self.imports: dict[str, list[dict]] = {}
        for e in store.all(type=EventType.status, subject="import_pakietu"):
            if e.node == store.node and e.value.get("od"):
                self.imports.setdefault(e.value["od"], []).append(e.value)
        for rows in self.imports.values():
            rows.sort(key=lambda v: v.get("utworzony") or "")

    def category(self, who: str | None) -> str:
        from golab.planning.services import category

        if not who:
            return "gmina"
        return category(who, (self.places.get(who) or {}).get("typ"), self.node, self.services)

    def package(self, ev: Event) -> dict | None:
        """Import, który przyniósł zdarzenie: najwcześniejszy pakiet od jego węzła utworzony po nim.

        import_pakietu nie zapisuje id zdarzeń, więc dopasowanie jest po węźle i czasie (pakiet zawiera
        zdarzenia sprzed swojego utworzenia). Bez takiego importu: najnowszy pakiet od węzła albo None."""
        rows = self.imports.get(ev.node) or []
        for v in rows:
            created = _at(v.get("utworzony"))
            if created is not None and created >= ev.ts:
                return v
        return rows[-1] if rows else None

    def of(self, ev: Event) -> dict:
        v = ev.value
        if ev.node != self.node:
            imp = self.package(ev)
            signed = bool(imp.get("podpisany")) if imp else bool(ev.sig)
            return {"kategoria": self.category(ev.node), "kto": ev.node, "jak": "pakiet", "podpisany": signed,
                    "przyniosl": imp.get("od") if imp else None, "plik": imp.get("plik") if imp else None,
                    "wiarygodnosc": "wysoka" if signed else "srednia"}
        plik = PurePath(ev.source.file).name if ev.source and ev.source.file else None
        if v.get("jednostka") and v.get("kanal"):
            return {"kategoria": self.category(v["jednostka"]), "kto": v["jednostka"], "jak": v["kanal"],
                    "podpisany": bool(ev.sig), "przyniosl": v.get("przekazal"), "plik": plik,
                    "wiarygodnosc": v.get("wiarygodnosc") or "niska"}
        rejestr = plik is not None and PurePath(plik).suffix.lower() in REGISTER_SUFFIXES
        return {"kategoria": "gmina" if self.node == "gmina" else self.category(self.node), "kto": self.node,
                "jak": "rejestr" if rejestr else "osobiscie", "podpisany": bool(ev.sig), "przyniosl": None,
                "plik": plik, "wiarygodnosc": "wysoka"}


def origin_of(store, event: Event, ctx: Origins | None = None) -> dict:
    """{kategoria, kto, jak, podpisany, przyniosl, plik, wiarygodnosc}. Dla wielu zdarzeń podaj wspólny `ctx`."""
    return (ctx or Origins(store)).of(event)


def _latest(events, key):
    out: dict = {}
    for e in events:
        k = key(e)
        if k and (k not in out or (e.ts, e.seq) >= (out[k].ts, out[k].seq)):
            out[k] = e
    return out


def _item(ctx: Origins, id_: str, co: str, owner: str, events: list[Event], **kw) -> dict:
    newest = max(events, key=lambda e: (e.ts, e.seq))
    row = dict.fromkeys(ITEM_KEYS)
    row.update(id=id_, co=co, wlasciciel=owner, kategoria=ctx.category(owner), gdzie=owner, skad=ctx.of(newest),
               nazwa_wlasciciela=(ctx.places.get(owner) or {}).get("nazwa"))
    row.update(kw)
    row["zrodla"] = list(dict.fromkeys(_ev(e.id) for e in events))
    row["_ids"] = [e.id for e in events]
    return row


def _generators(ctx: Origins, store) -> list[dict]:
    regs = _latest((e for e in store.all(type=EventType.status, subject="agregat") if e.node == store.node),
                   key=lambda e: e.value.get("id"))
    rows = []
    for gid, e in sorted(regs.items()):
        v = e.value
        owner = v.get("node") or store.node
        rows.append(_item(ctx, gid, "agregat", owner, [e], moc_kw=v.get("moc_kw"), jm="kW",
                          nazwa_wlasciciela=v.get("wlasciciel") or (ctx.places.get(owner) or {}).get("nazwa")))
    return rows


def _service_items(ctx: Origins, store, gens: list[dict]) -> list[dict]:
    """Zasoby służb i patrole z meldunków (po złączeniu kanałów). Agregat zgłoszony przez jednostkę,
    która ma agregat w rejestrze, uzupełnia tamten wpis zamiast tworzyć drugi."""
    from golab.ingest.meldunki import merge_reports

    groups: dict[tuple[str, str], list[dict]] = {}
    for f in merge_reports(store).data["fakty"]:
        if f["subject"] == "zasoby_sluzby":
            groups.setdefault((f["jednostka"], f["pole"].split("_")[0]), []).append(f)
        elif f["subject"] == "kurier":
            groups.setdefault((f["jednostka"], "patrol"), []).append(f)
    rows = []
    for (unit, co), facts in sorted(groups.items()):
        events = [e for f in facts for e in map(store.get, f["event_ids"]) if e is not None]
        if not events:
            continue
        vals = {f["pole"]: (None if f["wartosc"] == "?" else f["wartosc"]) for f in facts}
        kw: dict = {}
        if co == "patrol":
            kw = {"dostepny": vals.get("dostepny"), "dostepny_od": vals.get("wyjazd"), "dostepny_do": vals.get("powrot")}
        else:
            for pole, val in vals.items():
                if pole.endswith("_kw"):
                    kw["moc_kw"], kw["jm"] = val, "kW"
                elif pole.endswith("_dostepny"):
                    kw["dostepny"] = val
                elif pole.endswith("_l"):
                    kw["ladownosc"], kw["jm"] = val, "l"
                else:
                    kw["ilosc"] = val
        same = [g for g in gens if g["wlasciciel"] == unit] if co == "agregat" else []
        if same:
            g = next((g for g in same if g["moc_kw"] == kw.get("moc_kw")), same[0])
            g.update({k: v for k, v in kw.items() if v is not None})
            g["skad"] = ctx.of(max(events, key=lambda e: (e.ts, e.seq)))
            g["zrodla"] = list(dict.fromkeys(g["zrodla"] + [_ev(e.id) for e in events]))
            g["_ids"] += [e.id for e in events]
            continue
        rid = f"patrol {unit}" if co == "patrol" else f"{unit}:{co}"
        rows.append(_item(ctx, rid, co, unit, events, **kw))
    return rows


def _package_items(ctx: Origins, store) -> list[dict]:
    rows = []
    cars = _latest(store.all(type=EventType.resource, subject="pojazd"), key=lambda e: e.value.get("id"))
    for vid, e in sorted(cars.items()):
        v = e.value
        row = _item(ctx, vid, v.get("rodzaj") or "pojazd", e.node, [e], ladownosc=v.get("ladownosc"), jm=v.get("jm"),
                    dostepny_od=v.get("dostepny_od"), dostepny_do=v.get("dostepny_do"))
        row["gdzie"] = v.get("baza") or e.node
        rows.append(row)
    offers = _latest(store.all(type=EventType.offer, subject="oferta"),
                     key=lambda e: (e.node, e.value.get("zasob")) if e.value.get("zasob") else None)
    for (node, zasob), e in sorted(offers.items()):
        v = e.value
        rows.append(_item(ctx, f"{node}:{zasob}", zasob, node, [e], moc_kw=v.get("moc_kw"),
                          ilosc=v.get("ilosc_oferowana", v.get("ilosc")), jm=v.get("jm"),
                          dostepny_od=v.get("dostepne_od"), dostepny_do=v.get("dostepne_do")))
    return rows


def _mark_plan(store, rows: list[dict]) -> None:
    from golab.logistics.plan import load_operational_plan

    plan = load_operational_plan(store)
    if not plan or plan.get("status") == "rejected":
        return
    vehicles = {p.get("pojazd") for p in plan.get("przydzialy") or []} | {t.get("pojazd") for t in plan.get("trasy") or []}
    cited = {z for p in plan.get("przydzialy") or [] for z in p.get("zrodla") or []}
    for r in rows:
        if r["id"] in vehicles or cited & set(r["zrodla"]):
            r["zajety_w_planie"] = plan["id"]


def equipment(store, now: datetime | None = None) -> ToolResult:
    """Sprzęt i zasoby z właścicielem, kategorią, dostępnością, planem i pochodzeniem; każdy wpis z ev:."""
    ctx = Origins(store)
    gens = _generators(ctx, store)
    rows = gens + _service_items(ctx, store, gens) + _package_items(ctx, store)
    _mark_plan(store, rows)
    ids = list(dict.fromkeys(i for r in rows for i in r.pop("_ids")))
    by_cat: dict[str, int] = {}
    for r in rows:
        by_cat[r["kategoria"]] = by_cat.get(r["kategoria"], 0) + 1
    busy = sum(1 for r in rows if r["zajety_w_planie"])
    summary = (f"Sprzęt i zasoby: {len(rows)} pozycji (" + ", ".join(f"{k} {v}" for k, v in sorted(by_cat.items()))
               + f"), w planie {busy}.") if rows else "Brak sprzętu w danych gminy."
    return ToolResult(summary=summary, data={"teraz": (now or datetime.now().astimezone()).isoformat(), "sprzet": rows},
                      event_ids=ids)
