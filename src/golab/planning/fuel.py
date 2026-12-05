"""Zablokowane paliwo i czas do wyczerpania agregatów. Rachunki robi kod, LLM tylko je przytacza."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime

from golab.schemas import BlockedResource, Event, EventType, Generator, ToolResult

STALE_AFTER_H = 6.0
# Założenie, nie pomiar: rzeczywiste spalanie zależy od obciążenia agregatu, więc prognoza ma zakres.
BURN_UNCERTAINTY = 0.2
NO_BURN_RATE = "brak danych o spalaniu"
READING_SUBJECT = "odczyt_zeszytu"
# Ewidencja tankowań (events/ledger.py): agregaty w MVP tankują olej napędowy ze stacji z planu.
DELIVERY_SUBJECT = "tankowanie"
DELIVERY_FUEL = "on"
# Opcjonalny czas pomiaru z arkusza (ingest/excel.py). Bez niego zdarzenie ma tylko czas wczytania pliku.
MEASURED_AT = "czas_pomiaru"
UNMEASURED = "czas wczytania, nie pomiaru"

_FUEL_KEY = re.compile(r"^paliwo_(?P<kind>[a-z0-9]+)_litry$")
_GENERATOR_FIELDS = ("id", "obiekt", "moc_kw", "paliwo_litry", "pojemnosc_zbiornika_l", "spalanie_l_h", "krytyczny", "mobilny")


def fmt(x: float) -> str:
    """8000.0 → "8000", 3.75 → "3.75" – liczby w tekście mają się zgadzać z danymi narzędzia."""
    x = round(float(x), 2)
    return str(int(x)) if x.is_integer() else str(x)


def cite(event_id: str) -> str:
    return f"[ev:{event_id[:8]}]"


def _latest(events: list[Event], key) -> dict[str, Event]:
    latest: dict[str, Event] = {}
    for ev in events:
        k = key(ev)
        if k is None:
            continue
        if k not in latest or (ev.ts, ev.seq) >= (latest[k].ts, latest[k].seq):
            latest[k] = ev
    return latest


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _station_fuel(value: dict) -> dict[str, float]:
    return {m["kind"]: float(v) for k, v in value.items() if (m := _FUEL_KEY.match(k)) and _is_number(v)}


def _reason(fuel: dict[str, float], connector: bool, power_kw: float | None) -> str:
    stock = " i ".join(f"{fmt(liters)} l {kind.upper()}" for kind, liters in fuel.items() if liters > 0)
    if connector:
        tail = f"przyłącze {fmt(power_kw)} kW" if power_kw is not None else "przyłącze o nieznanej mocy"
    else:
        tail = "brak przyłącza agregatu"
    return f"{stock}, dystrybutor bez zasilania, {tail}"


def _deliveries(store) -> list[Event]:
    return [e for e in store.all(type=EventType.delivery, subject=DELIVERY_SUBJECT) if _is_number(e.value.get("liters"))]


def _latest_stations(store) -> list[Event]:
    return list(_latest(store.all(subject="stan_stacji"), key=lambda e: e.node).values())


def find_blocked_resources(store) -> list[BlockedResource]:
    """Stacje, które mają paliwo, ale dystrybutor nie działa (wg najnowszego stanu każdej stacji).

    Brak informacji o dystrybutorze to nie blokada: nie twierdzimy niczego bez źródła.
    """
    blocked = []
    deliveries = _deliveries(store)
    for ev in _latest_stations(store):
        v = ev.value
        fuel = _station_fuel(v)
        # Tankowania po tym stanie stacji już wyjechały z jej zbiornika (nowszy stan stacji je zawiera).
        given = [d for d in deliveries if d.value.get("stacja") == ev.node and d.ts > measured_at(ev)[0]]
        if given and DELIVERY_FUEL in fuel:
            fuel[DELIVERY_FUEL] = round(max(0.0, fuel[DELIVERY_FUEL] - sum(d.value["liters"] for d in given)), 2)
        if v.get("dystrybutor_dziala") is not False or not any(liters > 0 for liters in fuel.values()):
            continue
        connector = v.get("przylacze_agregatu") is True
        power = float(v["moc_przylacza_kw"]) if _is_number(v.get("moc_przylacza_kw")) else None
        blocked.append(
            BlockedResource(
                node=ev.node,
                fuel=fuel,
                przylacze_agregatu=connector,
                moc_przylacza_kw=power,
                reason=_reason(fuel, connector, power),
                event_ids=[ev.id, *(d.id for d in given)],
            )
        )
    return blocked


def measured_at(ev: Event) -> tuple[datetime, bool]:
    """Kiedy zmierzono stan: wpis w zeszycie, `czas_pomiaru` z arkusza, a w ostateczności czas wczytania (False)."""
    if ev.subject == READING_SUBJECT and (written := _reading_time(ev)) is not None:
        return written, True
    raw = ev.value.get(MEASURED_AT)
    if isinstance(raw, str):
        try:
            t = datetime.fromisoformat(raw)
            return (t if t.tzinfo else t.astimezone()), True
        except ValueError:
            pass
    return ev.ts, False


def freshness_warnings(store, event_ids: list[str], now: datetime | None = None) -> list[str]:
    now = now or datetime.now(UTC)
    warnings = []
    for eid in event_ids:
        ev = store.get(eid)
        if ev is None:
            continue
        t, real = measured_at(ev)
        if (age := (now - t).total_seconds() / 3600) > STALE_AFTER_H:
            label = ev.value.get("id") or ev.value.get("agregat_id") or ev.node
            when = f"sprzed {age:.1f} h" if real else f"wczytany {age:.1f} h temu ({UNMEASURED})"
            warnings.append(f"stan {label} {when} {cite(ev.id)} – może być nieaktualny, potwierdź przed wysłaniem ludzi")
    return warnings


def blocked_resources_report(store, now: datetime | None = None) -> ToolResult:
    """Narzędzie agenta: zablokowane zasoby z ostrzeżeniem o świeżości danych."""
    blocked = find_blocked_resources(store)
    event_ids = [eid for b in blocked for eid in b.event_ids]
    warnings = freshness_warnings(store, event_ids, now)
    if blocked:
        summary = "Zablokowane paliwo: " + "; ".join(f"{b.node}: {b.reason} {' '.join(cite(e) for e in b.event_ids)}" for b in blocked) + "."
    else:
        summary = "Brak zablokowanego paliwa w znanych stanach stacji."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    return ToolResult(
        summary=summary,
        data={"blocked": [b.model_dump() for b in blocked], "warnings": warnings},
        event_ids=event_ids,
    )


def _load_generators(store) -> tuple[list[Generator], list[str]]:
    latest = _latest(store.all(subject="agregat"), key=lambda e: e.value.get("id"))
    generators, warnings = [], []
    for gen_id, ev in sorted(latest.items()):
        missing = [f for f in _GENERATOR_FIELDS if f not in ev.value]
        if missing:
            what = NO_BURN_RATE if missing == ["spalanie_l_h"] else f"niepełne dane (brak: {', '.join(missing)})"
            warnings.append(f"{gen_id}: {what} {cite(ev.id)}, pominięty w obliczeniach")
            continue
        fields = {f: ev.value[f] for f in _GENERATOR_FIELDS}
        generators.append(Generator(**fields, node=ev.value.get("node", ev.node), event_id=ev.id))
    return generators, warnings


def load_generators(store) -> list[Generator]:
    """Najnowsze kompletne dane każdego agregatu (po `id`)."""
    return _load_generators(store)[0]


def hours_to_empty(g: Generator) -> float:
    if g.spalanie_l_h <= 0:
        raise ValueError(f"{g.id}: {NO_BURN_RATE}")
    return round(g.paliwo_litry / g.spalanie_l_h, 2)


def hours_range(g: Generator) -> tuple[float, float]:
    """Czas do wyczerpania przy spalaniu wyższym i niższym o BURN_UNCERTAINTY.

    Jedno miejsce po przecinku, bo walidator cytatów porównuje liczby dokładnie, a model sam skraca 3.125 do 3.1.
    Dolna granica w dół, górna w górę: zaokrąglenie nie może zawęzić zakresu.
    """
    lo = g.paliwo_litry / (g.spalanie_l_h * (1 + BURN_UNCERTAINTY))
    hi = g.paliwo_litry / (g.spalanie_l_h * (1 - BURN_UNCERTAINTY))
    # round(x, 6) przed floor/ceil: 0.1 * 50 to w float 5.000000000000001, a nie 5
    return math.floor(round(lo * 10, 6)) / 10, math.ceil(round(hi * 10, 6)) / 10


def confirmed_readings(store) -> dict[str, Event]:
    """Najnowszy potwierdzony odczyt zeszytu każdego agregatu (po dacie i godzinie wpisu, potem seq).

    Niepotwierdzone odczyty i odczyty bez stanu paliwa nie wchodzą do rachunków.
    """
    readings = [
        e
        for e in store.all(subject=READING_SUBJECT)
        if e.value.get("potwierdzone") is True and _is_number(e.value.get("paliwo_litry"))
    ]
    latest: dict[str, Event] = {}
    for ev in sorted(readings, key=lambda e: (e.value.get("data") or "", e.value.get("godzina") or "", e.seq)):
        latest[ev.value.get("agregat_id")] = ev
    return latest


def _reading_time(ev: Event) -> datetime | None:
    """Data i godzina wpisu w zeszycie jako czas lokalny węzła (zeszyt nie zna stref)."""
    try:
        return datetime.fromisoformat(f"{ev.value['data']}T{ev.value['godzina']}").astimezone()
    except (KeyError, TypeError, ValueError):
        return None


def _add_deliveries(g: Generator, after: list[Event], ids: list[str], warnings: list[str]) -> Generator:
    """Dolicza tankowania zapisane po ostatnim pomiarze; nowszy pomiar już je zawiera, więc nie liczy się ich dwa razy."""
    if not after:
        return g
    total = g.paliwo_litry + sum(d.value["liters"] for d in after)
    ids.extend(d.id for d in after)
    if total > g.pojemnosc_zbiornika_l:
        warnings.append(
            f"{g.id}: po tankowaniach wychodzi {fmt(total)} l, a pojemność zbiornika to {fmt(g.pojemnosc_zbiornika_l)} l "
            f"{' '.join(cite(d.id) for d in after)} – przyjęto pełny zbiornik, sprawdź ewidencję"
        )
        total = g.pojemnosc_zbiornika_l
    return g.model_copy(update={"paliwo_litry": round(total, 2)})


def critical_forecast(store) -> tuple[list[tuple[Generator, float]], list[str], dict[str, list[str]]]:
    """Agregaty krytyczne z czasem do wyczerpania, rosnąco; ostrzeżenia o brakach danych i źródła wierszy.

    Potwierdzony odczyt zeszytu zastępuje stan z arkusza, tylko jeśli jest nowszy od zdarzenia agregatu.
    Tankowania z ewidencji zapisane po ostatnim pomiarze są doliczane (najwyżej do pojemności zbiornika).
    `sources` mapuje id agregatu na cytowane zdarzenia: zdarzenie agregatu, ewentualny odczyt i tankowania.
    """
    generators, warnings = _load_generators(store)
    readings = confirmed_readings(store)
    deliveries = _deliveries(store)
    rows, sources = [], {}
    for g in generators:
        if not g.krytyczny:
            continue
        if g.spalanie_l_h <= 0:
            warnings.append(f"{g.id}: {NO_BURN_RATE} {cite(g.event_id)}, pominięty w obliczeniach")
            continue
        ids = [g.event_id]
        measured = measured_at(store.get(g.event_id))[0]
        reading = readings.get(g.id)
        if reading is not None:
            # Liczy się data wpisu w zeszycie, nie chwila potwierdzenia: stara kartka potwierdzona dziś nie może
            # nadpisać nowszego stanu (DPS 6 h → 19 h zepchnąłby go na koniec kolejki). Porównujemy z czasem pomiaru
            # z arkusza, a gdy go brak – z czasem wczytania arkusza; wpis wcześniejszy jest pomijany.
            written = _reading_time(reading)
            if written is not None and written > measured:
                g = g.model_copy(update={"paliwo_litry": float(reading.value["paliwo_litry"])})
                ids.append(reading.id)
                measured = written
            else:
                when = f"{reading.value.get('data')} {reading.value.get('godzina')}"
                warnings.append(f"{g.id}: odczyt zeszytu z {when} {cite(reading.id)} jest starszy niż dane arkusza, pominięty")
        g = _add_deliveries(g, [d for d in deliveries if d.value.get("generator_id") == g.id and d.ts > measured], ids, warnings)
        sources[g.id] = ids
        rows.append((g, hours_to_empty(g)))
    rows.sort(key=lambda r: (r[1], r[0].id))
    return rows, warnings, sources


def measurement_ids(store, ids: list[str]) -> list[str]:
    """Zdarzenia, z których pochodzi stan: stacje, a z grupy agregat → odczyt zeszytu tylko ostatni pomiar."""
    out, last_gen = [], None
    for eid in ids:
        subject = (ev := store.get(eid)) and ev.subject
        if subject == "stan_stacji":
            out.append(eid)
        elif subject == "agregat":
            out.append(last_gen := eid)
        elif subject == READING_SUBJECT and last_gen in out:
            out[out.index(last_gen)] = eid
    return out


def _freshness(store, rows, sources, now: datetime | None) -> list[str]:
    ids = [measurement_ids(store, sources[g.id])[0] for g, _ in rows]
    warnings = freshness_warnings(store, ids, now)
    unmeasured = [g.id for (g, _), eid in zip(rows, ids) if not measured_at(store.get(eid))[1]]
    if unmeasured:
        warnings.append(f"{', '.join(unmeasured)}: arkusz bez czasu pomiaru, wiek danych to {UNMEASURED} – potwierdź stan zbiorników")
    return warnings


def forecast_generators(store, now: datetime | None = None) -> ToolResult:
    """Narzędzie agenta: agregaty krytyczne według czasu do wyczerpania paliwa."""
    rows, warnings, sources = critical_forecast(store)
    freshness = _freshness(store, rows, sources, now)
    ranges = [hours_range(g) for g, _ in rows]
    items = [
        f"{i}. {g.id} ({g.obiekt}): {fmt(h)} h, zakres {fmt(lo)}–{fmt(hi)} h ({fmt(g.paliwo_litry)} l / {fmt(g.spalanie_l_h)} l/h) {' '.join(cite(e) for e in sources[g.id])}"
        for i, ((g, h), (lo, hi)) in enumerate(zip(rows, ranges), start=1)
    ]
    pct = fmt(BURN_UNCERTAINTY * 100)
    summary = (
        "Agregaty krytyczne według czasu do wyczerpania paliwa: " + "; ".join(items) + f". Zakres przy spalaniu ±{pct}% (założenie, nie pomiar)."
        if items
        else "Brak agregatów krytycznych z kompletnymi danymi."
    )
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    if freshness:
        summary += " Świeżość danych: " + "; ".join(freshness) + "."
    return ToolResult(
        summary=summary,
        data={
            "generators": [
                {
                    "id": g.id,
                    "obiekt": g.obiekt,
                    "node": g.node,
                    "hours_left": h,
                    "hours_min": lo,
                    "hours_max": hi,
                    "paliwo_litry": g.paliwo_litry,
                    "spalanie_l_h": g.spalanie_l_h,
                    "event_id": g.event_id,
                    "event_ids": sources[g.id],
                }
                for (g, h), (lo, hi) in zip(rows, ranges)
            ],
            "burn_uncertainty": BURN_UNCERTAINTY,
            "warnings": warnings,
            "freshness_warnings": freshness,
        },
        event_ids=[eid for g, _ in rows for eid in sources[g.id]],
    )
