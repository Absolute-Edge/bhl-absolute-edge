"""Uprawnienia obcego nadawcy wynikają z typu jego profilu, nie z jednej sztywnej listy."""

import pytest

from golab.events.store import EventStore
from golab.profiles import load_profiles
from golab.schemas import FacilityProfile, Source, make_event
from golab.sync.bundle import BundleError, import_bundle, preview_export, write_bundle

SRC = Source(file="apteka.xlsx", locator="Arkusz1!A2")
APTEKA = FacilityProfile(
    typ="apteka",
    node="apteka-lipowa",
    export=["lek", "ilosc", "towar", "otwarta", "typ", "miejsca"],
    never=[],
)
PROFILES = {APTEKA.node: APTEKA}


def _gmina(tmp_path):
    return EventStore(tmp_path / "gmina.db", "gmina")


def _foreign(node, type, subject, value):
    return make_event(node=node, seq=100, type=type, subject=subject, value=value, source=SRC, author="import")


def _send(sender, profile, tmp_path, *extra):
    # Legalne zdarzenia nadawcy plus podrzucone (node == nadawca, id poprawne).
    bundle = preview_export(sender, profile, "gmina")
    return write_bundle(bundle.model_copy(update={"events": [*bundle.events, *extra]}), tmp_path / "outbox")


def _seeded_apteka(tmp_path):
    apteka = EventStore(tmp_path / "apteka.db", APTEKA.node)
    apteka.new_event("status", "zapas", {"lek": "paracetamol", "ilosc": 40}, SRC, "import")
    return apteka


def test_apteka_may_send_its_allowed_pairs(tmp_path):
    apteka = EventStore(tmp_path / "apteka.db", APTEKA.node)
    gmina = _gmina(tmp_path)
    apteka.new_event("status", "zapas", {"lek": "paracetamol", "ilosc": 40}, SRC, "import")
    apteka.new_event("offer", "oferta", {"lek": "paracetamol", "stan": 10}, SRC, "import")  # oferta bez stan nie wychodzi
    apteka.new_event("need", "potrzeba", {"towar": "insulina", "ilosc": 2}, SRC, "import")
    apteka.new_event("status", "stan_placowki", {"otwarta": True}, SRC, "import")
    apteka.new_event("resource", "pojazd", {"typ": "bus", "miejsca": 8}, SRC, "import")
    path = write_bundle(preview_export(apteka, APTEKA, "gmina"), tmp_path / "outbox")

    report = import_bundle(gmina, path, profiles=PROFILES)

    assert report.added == 5
    assert len(gmina.all(node=APTEKA.node)) == 5


def test_apteka_cannot_send_station_pair(tmp_path):
    apteka = EventStore(tmp_path / "apteka.db", APTEKA.node)
    gmina = _gmina(tmp_path)
    apteka.new_event("status", "stan_stacji", {"otwarta": True}, SRC, "import")
    path = write_bundle(preview_export(apteka, APTEKA, "gmina"), tmp_path / "outbox")

    with pytest.raises(BundleError, match="nie może zgłaszać"):
        import_bundle(gmina, path, profiles=PROFILES)
    assert gmina.all() == []


GMINA_ONLY = [
    ("status", "placowka_rejestr"),
    ("status", "zaleznosc"),
    ("status", "droga"),
    ("status", "agregat"),
    ("plan", "plan_operacyjny"),
    ("plan", "plan_paliwowy"),
    ("delivery", "tankowanie"),
    ("dispatch", "tankowanie"),
]


@pytest.mark.parametrize("type, subject", GMINA_ONLY)
def test_facility_cannot_send_gmina_only_pairs(tmp_path, type, subject):
    apteka = _seeded_apteka(tmp_path)
    gmina = _gmina(tmp_path)
    path = _send(apteka, APTEKA, tmp_path, _foreign(APTEKA.node, type, subject, {"x": 1}))

    with pytest.raises(BundleError, match="nie może zgłaszać"):
        import_bundle(gmina, path, profiles=PROFILES)
    assert gmina.all() == []


def test_sender_without_profile_is_rejected(tmp_path):
    obcy = EventStore(tmp_path / "obcy.db", "obcy-wezel")
    gmina = _gmina(tmp_path)
    obcy_profile = FacilityProfile(typ="apteka", node="obcy-wezel", export=["lek", "ilosc"], never=[])
    obcy.new_event("status", "zapas", {"lek": "paracetamol", "ilosc": 40}, SRC, "import")
    path = write_bundle(preview_export(obcy, obcy_profile, "gmina"), tmp_path / "outbox")

    with pytest.raises(BundleError, match="nieznany nadawca"):
        import_bundle(gmina, path, profiles=PROFILES)
    assert gmina.all() == []


def test_unknown_typ_allows_nothing(tmp_path):
    kosmos_profile = FacilityProfile(typ="kosmos", node="kosmiczny-wezel", export=["lek", "ilosc"], never=[])
    kosmos = EventStore(tmp_path / "kosmos.db", kosmos_profile.node)
    gmina = _gmina(tmp_path)
    kosmos.new_event("status", "zapas", {"lek": "paracetamol", "ilosc": 40}, SRC, "import")
    path = write_bundle(preview_export(kosmos, kosmos_profile, "gmina"), tmp_path / "outbox")

    with pytest.raises(BundleError, match="nie może zgłaszać"):
        import_bundle(gmina, path, profiles={kosmos_profile.node: kosmos_profile})
    assert gmina.all() == []


def test_load_profiles_rejects_duplicate_node(tmp_path):
    body = "typ: apteka\nnode: ta-sama\nexport: []\nnever: []\n"
    (tmp_path / "a.yaml").write_text(body, encoding="utf-8")
    (tmp_path / "b.yaml").write_text(body, encoding="utf-8")

    with pytest.raises(ValueError, match="Dwa profile dla węzła ta-sama"):
        load_profiles(tmp_path)


def test_load_profiles_default_dir_has_repo_profiles():
    profiles = load_profiles()

    assert profiles["stacja-orlik"].typ == "stacja_paliw"
    assert profiles["dps-lesna"].typ == "dps"
