import json

from golab.cli import main
from golab.events.store import EventStore
from golab.schemas import Source
from golab.sync.status import render_status

TERAZ = "2026-12-06T08:15:00+01:00"
W_TERENIE = [{
    "plan": "PLAN-ab12", "zasob": "ON", "do": "szpital-pow", "ilosc": 300.0, "jm": "l",
    "pojazd": "OSP-1", "wyjazd": "2026-12-06T09:00:00+01:00", "event_ids": ["ev:1"],
}]
SNAP = {
    "teraz": TERAZ,
    "swiezosc": [
        {"node": "stacja-orlik", "wiek_min": 45, "stan": "ok"},
        {"node": "dps-lesna", "wiek_min": 420, "stan": "stare"},
        {"node": "kpp", "wiek_min": None, "stan": "nigdy"},
    ],
    "kolejka": [
        {"poziom": "PILNE", "czynnosc": "Uruchom dystrybutor na stacji Orlik",
         "termin_min": "2026-12-06T10:37:00+01:00", "termin_max": "2026-12-06T12:11:00+01:00",
         "skutek": "bez tego nie zatankujesz 4 agregatów", "klasa": "B", "ludzie": 1240,
         "odblokowuje": ["AGR-P3"], "zrodla": ["ev:3f2a9c1e"], "akcja": "otworz_plan"},
        {"poziom": "UWAGA", "czynnosc": "Sprawdź agregat w DPS",
         "termin_min": "2026-12-06T11:00:00+01:00", "termin_max": "2026-12-06T13:00:00+01:00",
         "skutek": "DPS może stanąć", "zrodla": ["ev:7d1e"]},
        {"poziom": "BRAK danych", "czynnosc": "Brak odczytu z KPP", "termin_min": None,
         "skutek": "nie wiadomo, co dzieje się w KPP", "zrodla": []},
    ],
    "placowki": [
        {"id": "wodociag", "nazwa": "Wodociąg gminny", "klasa": "B", "ludzie": 2000, "stan": "nie_dziala",
         "najwczesniej_min": "2026-12-06T12:40:00+01:00", "najwczesniej_max": "2026-12-06T14:10:00+01:00",
         "przyczyna": ["prąd ✗", "SUW-1", "Z1"], "wiek_min": 45, "zrodla": ["ev:wod"]},
        {"id": "apteka", "nazwa": "Apteka", "klasa": "A", "ludzie": 50, "stan": "nie_dziala",
         "najwczesniej_min": None, "najwczesniej_max": None, "przyczyna": [], "wiek_min": None, "zrodla": []},
    ],
    "niewiedza": [{"node": "dps-lesna", "ostatni": "2026-12-06T01:15:00+01:00", "wiek_h": 7.0,
                   "akcja": "patrol KPP-1 (wraca 11:00)"}],
    "plan": {
        "id": "PLAN-ab12", "status": "proposed",
        "przydzialy": [{"potrzeba": "SUW-1 ≥ 25 kW", "zasob": "agregat 30 kW (budowlana-polna)",
                        "przyjazd": "2026-12-06T09:40:00+01:00"}],
        "niezaspokojone": [{"potrzeba": "apteka ≥ 5 kW", "powod": "agregat OSP 12 kW < 25 kW"}],
        "ostrzezenia": ["agregat firmy dostępny do 16:00"],
    },
    "trasy": [],
}
EMPTY = {"teraz": TERAZ, "swiezosc": [], "kolejka": [], "placowki": [], "plan": None, "trasy": []}


def test_render_full_snapshot_sections():
    out = render_status(SNAP, W_TERENIE)
    lines = out.splitlines()
    assert lines[0] == "TERAZ 08:15"
    assert "✓ stacja-orlik 45 min" in out and "⚠ dps-lesna 7 h" in out and "? kpp nigdy" in out
    assert "  ? dps-lesna: brak od 7 h → patrol KPP-1 (wraca 11:00)" in out
    assert out.index("▲ Uruchom") < out.index("◆ Sprawdź") < out.index("? Brak odczytu")
    assert "termin 10:37–12:11" in out and "termin ?" in out
    assert "bez tego nie zatankujesz 4 agregatów [ev:3f2a9c1e]" in out
    wodociag = next(line for line in lines if line.startswith("  Wodociąg gminny"))
    assert "█" in wodociag and "░" in wodociag and "12:40–14:10" in wodociag
    assert any(line.startswith("  Apteka") and line.endswith("? brak danych") for line in lines)
    assert "  PLAN-ab12: czeka na decyzję" in out
    assert "  + SUW-1 ≥ 25 kW ← agregat 30 kW (budowlana-polna) (przyjazd 09:40)" in out
    assert "  − apteka ≥ 5 kW: agregat OSP 12 kW < 25 kW" in out
    assert "  ⚠ agregat firmy dostępny do 16:00" in out
    assert "  OSP-1: 300 l ON → szpital-pow (wyjazd 09:00, PLAN-ab12)" in out


def test_kolejka_capped_at_seven():
    item = SNAP["kolejka"][0]
    out = render_status(dict(SNAP, kolejka=[item] * 8))
    assert "7. ▲" in out
    assert not any(line.startswith("8. ") for line in out.splitlines())
    assert "  … i 1 więcej" in out


def test_empty_snapshot_does_not_crash():
    out = render_status(EMPTY)
    assert "plan nie został jeszcze policzony" in out
    assert "  nikt" in out
    assert "(pusta)" in out


def test_status_cli_with_provider(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("golab.sync.status.load_snapshot", lambda store, now: SNAP)
    db = str(tmp_path / "g.db")
    assert main(["status", "--db", db, "--node", "gmina"]) == 0
    assert "TERAZ" in capsys.readouterr().out

    assert main(["status", "--db", db, "--node", "gmina", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == SNAP


def test_dispatch_time_in_utc_is_shown_in_snapshot_zone():
    wpis = {**W_TERENIE[0], "wyjazd": "2026-12-06T08:12:00+00:00"}
    assert "(wyjazd 09:12, PLAN-ab12)" in render_status(SNAP, [wpis])


def test_never_reported_shows_name_and_only_expected_freshness():
    snap = dict(
        EMPTY,
        swiezosc=[{"node": "dps-lesna", "wiek_min": None, "stan": "nigdy"},
                  {"node": "os-lesne", "wiek_min": None, "stan": "nigdy"}],
        placowki=[{"id": "dps-lesna", "nazwa": "DPS Leśna"}],
        niewiedza=[{"node": "dps-lesna", "ostatni": None, "wiek_h": None,
                    "akcja": "kurs patrolu: zabierz pakiet", "rodzaj": "nigdy"}],
    )
    out = render_status(snap, oczekiwane={"dps-lesna"})
    assert "  ? DPS Leśna: nigdy nie meldował → kurs patrolu: zabierz pakiet" in out.splitlines()
    assert "brak od ? h" not in out
    swiezosc = next(line for line in out.splitlines() if line.startswith("Świeżość:"))
    assert "dps-lesna" in swiezosc and "os-lesne" not in swiezosc


def test_status_cli_freshness_skips_unexpected(tmp_path, capsys):
    db = str(tmp_path / "gmina.db")
    store = EventStore(db, "gmina")
    for fid, extra in (("dps-lesna", {"oczekiwany_meldunek_h": 6}), ("os-lesne", {})):
        value = {"id": fid, "nazwa": "DPS Leśna" if fid == "dps-lesna" else fid, "typ": "inna", "x": 1, "y": 2,
                 "klasa": "B", "ludzie": 10, "ludzie_lezacy": 0, "kanal_kontaktu": "patrol", **extra}
        store.new_event("status", "placowka_rejestr", value, Source(file="rejestr.xlsx", locator="A2"), "test")
    store.close()

    assert main(["status", "--db", db, "--node", "gmina"]) == 0
    out = capsys.readouterr().out
    swiezosc = next(line for line in out.splitlines() if line.startswith("Świeżość:"))
    assert "dps-lesna" in swiezosc and "os-lesne" not in swiezosc
    assert "  ? DPS Leśna: nigdy nie meldował → kurs patrolu: zabierz pakiet" in out.splitlines()

    assert main(["status", "--db", db, "--node", "gmina", "--json"]) == 0
    assert "os-lesne" not in [w["node"] for w in json.loads(capsys.readouterr().out)["swiezosc"]]  # #141: snapshot też


def test_equal_term_bounds_show_one_hour():
    p = {**SNAP["kolejka"][0], "termin_max": SNAP["kolejka"][0]["termin_min"]}
    out = render_status({**SNAP, "kolejka": [p]})
    assert "termin 10:37" in out and "10:37–10:37" not in out
