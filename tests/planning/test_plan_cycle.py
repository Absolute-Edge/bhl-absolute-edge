"""Cykl planu (#58 B1): odrzuć → przelicz → zatwierdź; zatwierdzonego planu nie da się zatwierdzić drugi raz."""

import pytest

from golab.planning.plan import approve_plan, fuel_plan_report, load_plan, propose_fuel_plan, reject_plan

# Id planu z demo przed #58: bez żadnej decyzji nie może się zmienić (docs, nagrania, test dymny).
DEMO_PLAN_ID = "PLAN-74ce09d5b477"


def test_plan_id_without_decisions_is_unchanged(store):
    assert propose_fuel_plan(store).id == DEMO_PLAN_ID


def test_after_reject_recomputed_plan_is_new_and_can_be_approved(store):
    rejected = propose_fuel_plan(store)
    reject_plan(store, rejected.id, "wójt", "najpierw sprawdzić drogę")

    again = propose_fuel_plan(store)

    assert again.id != rejected.id
    assert again.status == "proposed"
    assert again.queue == rejected.queue
    approve_plan(store, again.id, "wójt")
    assert load_plan(store, again.id)[0].status == "approved"
    assert load_plan(store, rejected.id)[0].status == "rejected"


def test_two_rejections_in_a_row_still_give_a_proposable_plan(store):
    first = propose_fuel_plan(store)
    reject_plan(store, first.id, "wójt")
    second = propose_fuel_plan(store)
    reject_plan(store, second.id, "wójt")

    third = propose_fuel_plan(store)

    assert third.status == "proposed"
    assert len({first.id, second.id, third.id}) == 3


def test_recompute_after_approval_returns_the_approved_plan(store):
    """Ta sama treść po zatwierdzeniu to ten sam plan: nie wolno go podsunąć do zatwierdzenia drugi raz."""
    plan = propose_fuel_plan(store)
    approve_plan(store, plan.id, "wójt")

    again = propose_fuel_plan(store)

    assert again.id == plan.id
    assert again.status == "approved"
    with pytest.raises(ValueError, match="approved"):
        approve_plan(store, again.id, "wójt")


def test_report_after_approval_shows_status_and_decision_event(store):
    plan = propose_fuel_plan(store)
    approval = approve_plan(store, plan.id, "wójt")

    report = fuel_plan_report(store)

    assert report.data["plan"]["status"] == "approved"
    assert report.data["plan_event_id"] == approval.id
    assert f"Plan {plan.id} (approved)" in report.summary
    assert approval.id in report.event_ids


def test_report_twice_without_decision_does_not_duplicate_plan(store):
    a = fuel_plan_report(store)
    b = fuel_plan_report(store)

    assert a.data["plan_event_id"] == b.data["plan_event_id"]
    assert len(store.all(subject="plan_paliwowy")) == 1
