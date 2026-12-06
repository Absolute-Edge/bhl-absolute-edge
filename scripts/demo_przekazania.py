"""Przekazania między placówkami do pokazu dashboardu (#178): plan → zgoda → wyjazdy i dostawy.

Dla bazy gminy z wczytanym scenariuszem (np. v2): proponuje plan operacyjny (jeśli żaden nie czeka), zatwierdza go
jako operator i zapisuje wydania z ewidencji (events/wydania.py) dla przydziałów planu: wszystkie wyjeżdżają,
wszystkie poza ostatnim dojeżdżają, więc ostatni jest „w drodze”. Dashboard pokazuje je w Jednostki › Przekazania
i w Decyzje › Ewidencja wydań.

To skrót do pokazu bez modelu (plan B) i do pracy nad UI. W prawdziwym demo plan zatwierdza operator w Air,
a wydania zapisuje `golab approve` / `golab deliver`.

    uv run python scripts/demo_przekazania.py --db var/dash/gmina.db
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from golab.events.store import EventStore
from golab.events.wydania import issue_ledger, record_dispatch, record_handover
from golab.logistics.plan import approve_operational_plan, load_operational_plan, propose_operational_plan

OPERATOR = "operator gminy (pokaz)"


def seed(store: EventStore, now: datetime | None = None, operator: str = OPERATOR) -> dict:
    """Zatwierdza plan i zapisuje wydania. Zwraca {"plan": id, "dostarczone": n, "w_drodze": n}."""
    plan = load_operational_plan(store)
    if plan is None or plan["status"] != "proposed":
        propose_operational_plan(store, now or datetime.now().astimezone())
        plan = load_operational_plan(store)
    if plan is None or plan["status"] != "proposed":
        raise SystemExit("Nie udało się zaproponować planu: czy baza ma wczytany scenariusz?")
    przydzialy = plan.get("przydzialy") or []
    if not przydzialy:
        raise SystemExit(f"Plan {plan['id']} nie ma przydziałów, więc nie ma czego przekazać.")
    approve_operational_plan(store, plan["id"], operator)
    for i, p in enumerate(przydzialy):
        args = (store, plan["id"], p["zasob"], p["do"], p["ilosc"], operator, p.get("pojazd"), p.get("od"))
        record_dispatch(*args)
        if i < len(przydzialy) - 1:
            record_handover(*args)
    return {"plan": plan["id"], "dostarczone": len(przydzialy) - 1, "w_drodze": 1}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, required=True, help="baza gminy, np. var/dash/gmina.db")
    ap.add_argument("--node", default="gmina")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # strzałki i polskie znaki w konsoli Windows
    if not args.db.exists():
        raise SystemExit(f"Nie ma bazy {args.db}")
    store = EventStore(args.db, args.node)
    try:
        out = seed(store)
        print(f"Plan {out['plan']} zatwierdzony. Przekazania dostarczone: {out['dostarczone']}, w drodze: {out['w_drodze']}.")
        print(issue_ledger(store).summary)
    finally:
        store.close()


if __name__ == "__main__":
    main()
