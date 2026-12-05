import io
from pathlib import Path

from golab.cli import main
from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.schemas import Source
from golab.sync.bundle import import_bundle, offer_kept, preview_export, write_bundle

SKLEP = Path(__file__).parents[2] / "config/profiles/sklep.yaml"
SRC = Source(file="data/sklep_rynek/oferta.xlsx", locator="Oferta!A2:I2")
OFFER = {
    "zasob": "woda butelkowana",
    "stan": 2400,
    "rezerwa_wlasna": 900,
    "zobowiazania": 0,
    "jm": "l",
    "dostepne_do": "2099-01-01T00:00:00+00:00",
    "warunki": "odbiór własny",
}
NEED = {"kategoria": "prad", "moc_kw_min": 5, "termin": "2026-12-06T12:00:00+01:00", "uzasadnienie": "chłodnia"}


def _sklep(tmp_path, offer=OFFER):
    store = EventStore(str(tmp_path / "sklep.db"), "sklep-rynek")
    store.new_event("offer", "oferta", offer, SRC, "import")
    store.new_event("need", "potrzeba", NEED, SRC, "import")
    return store


def test_offer_leaves_only_offer_and_imports(tmp_path):
    store = _sklep(tmp_path)
    bundle = preview_export(store, load_profile(SKLEP), "gmina")
    store.close()

    assert len(bundle.events) == 2
    (offer,) = [e for e in bundle.events if e.subject == "oferta"]
    assert offer.value["ilosc_oferowana"] == 1500
    dump = bundle.model_dump_json()
    for leak in ["rezerwa_wlasna", "zobowiazania", '"stan"', "uzasadnienie", "2400"]:
        assert leak not in dump

    path = write_bundle(bundle, tmp_path / "outbox")
    report = import_bundle(EventStore(str(tmp_path / "gmina.db"), "gmina"), path)
    assert report.added == 2


def test_offer_kept_reports_reserve(tmp_path):
    store = _sklep(tmp_path)
    bundle = preview_export(store, load_profile(SKLEP), "gmina")
    kept = offer_kept(store, bundle)
    store.close()

    assert len(kept) == 1
    assert "rezerwa 900 l" in kept[0]


def test_expired_offer_exports_zero(tmp_path):
    store = _sklep(tmp_path, {**OFFER, "dostepne_do": "2020-01-01T00:00:00+00:00"})
    bundle = preview_export(store, load_profile(SKLEP), "gmina")
    store.close()

    (offer,) = [e for e in bundle.events if e.subject == "oferta"]
    assert offer.value["ilosc_oferowana"] == 0


def test_cli_export_prints_kept_reserve(tmp_path, capsys):
    _sklep(tmp_path).close()
    rc = main([
        "export", "--db", str(tmp_path / "sklep.db"), "--profile", str(SKLEP), "--to", "gmina",
        "--out", str(tmp_path / "outbox"), "--keys-dir", str(tmp_path / "keys"), "--yes",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "ilosc_oferowana=1500" in out
    assert "Zostaje w placówce" in out
    assert "rezerwa 900 l" in out
