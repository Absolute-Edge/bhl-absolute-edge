import io
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import zstandard

from golab.events.backup import backup_dir
from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.schemas import Source, make_event
from golab.sync.bundle import (
    MAX_BUNDLE_BYTES,
    BundleError,
    apply_bundle,
    import_bundle,
    open_bundle,
    preview_export,
    write_bundle,
)

PROFILE = load_profile(Path(__file__).parents[2] / "config/profiles/stacja_paliw.yaml")
FILE = "data/stacja_orlik/stany.xlsx"
LOCATOR = "Stany!A2:C9"

KLIENCI = [
    {"nazwa": "Transpol Wiśniewski Sp. z o.o.", "nip": "7251234567", "rabat": 0.07, "limit_l": 3000},
    {"nazwa": "Bursztyn Logistyka Sp. k.", "nip": "5832109876", "rabat": 0.05, "limit_l": 1500},
    {"nazwa": "Kormoran Przewozy S.A.", "nip": "9472650813", "rabat": 0.09, "limit_l": 5000},
    {"nazwa": "Zielony Dystrybutor Sp. z o.o.", "nip": "1182743095", "rabat": 0.04, "limit_l": 800},
    {"nazwa": "Jodła Transport Kowalczyk", "nip": "6013378842", "rabat": 0.06, "limit_l": 2200},
]

FULL_VALUE = {
    "paliwo_on_litry": 8000,
    "paliwo_pb_litry": 5000,
    "dystrybutor_dziala": False,
    "terminal_platniczy_dziala": False,
    "przylacze_agregatu": True,
    "moc_przylacza_kw": 20,
    "cena_on": 6.89,
    "cena_pb": 6.59,
    "obroty_dzien": 48210,
    "nip": "5260001111",
    "rabat": 0.05,
    "klienci": KLIENCI,
    "uwagi": "kierownik: Jan Kowalski, tel 600123456",
    "szczegoly": {"cena_on": 6.89, "paliwo_on_litry": 8000},
}


def _setup(tmp_path):
    stacja = EventStore(tmp_path / "stacja.db", "stacja-orlik")
    gmina = EventStore(tmp_path / "gmina.db", "gmina")
    original = stacja.new_event("status", "stan_stacji", FULL_VALUE, Source(file=FILE, locator=LOCATOR), "import")
    return stacja, gmina, original


def _export(stacja, tmp_path, to_node="gmina", known=None):
    bundle = preview_export(stacja, PROFILE, to_node, known)
    return bundle, write_bundle(bundle, tmp_path / "outbox")


def _zstd(data: bytes) -> bytes:
    return zstandard.ZstdCompressor().compress(data)


def test_stacja_to_gmina_roundtrip(tmp_path):
    stacja, gmina, original = _setup(tmp_path)
    bundle, path = _export(stacja, tmp_path)

    report = import_bundle(gmina, path)
    assert report.added == 1
    assert report.duplicates == 0

    events = gmina.all(subject="stan_stacji")
    assert len(events) == 1
    assert events[0].node == "stacja-orlik"
    assert set(events[0].value) == (set(PROFILE.export) & set(FULL_VALUE)) | {"_pochodzi_z"}
    assert events[0].value["_pochodzi_z"] == original.id

    text = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(path.read_bytes())).read().decode("utf-8")
    for leak in ["cena", "6.89", "obroty", "48210", "nip", "5260001111", "Transpol", "Kowalski"]:
        assert leak not in text

    assert path.name.startswith("stacja-orlik__gmina__")
    assert path.name.endswith(".golab")
    assert path.stat().st_size < 2048
    print(f"rozmiar pakietu: {path.stat().st_size} B")


def test_dps_photo_reading_roundtrip(tmp_path):
    dps_profile = load_profile(Path(__file__).parents[2] / "config/profiles/dps.yaml")
    dps = EventStore(tmp_path / "dps.db", "dps-lesna")
    gmina = EventStore(tmp_path / "gmina.db", "gmina")
    photo = "data/dps_lesna/zeszyt_2026-12-05.jpg"
    reading = {
        "agregat_id": "AG-DPS-1",
        "data": "2026-12-05",
        "godzina": "06:00",
        "paliwo_litry": 142.0,
        "wpisal": "Anna Nowak",
        "pewnosc": 0.82,
        "odczyt": "zdjecie",
        "potwierdzone": False,
    }
    unconfirmed = dps.new_event("status", "odczyt_zeszytu", reading, Source(file=photo, locator="wiersz 3"), "ocr")
    confirmed = dps.new_event(
        "status",
        "odczyt_zeszytu",
        {**reading, "potwierdzone": True, "potwierdzil": "Marek Zieliński", "potwierdza": unconfirmed.id},
        Source(file=photo, locator="wiersz 3"),
        "ocr",
    )

    bundle = preview_export(dps, dps_profile, "gmina")
    assert len(bundle.events) == 1
    path = write_bundle(bundle, tmp_path / "outbox")

    report = import_bundle(gmina, path)
    assert report.added == 1

    events = gmina.all(subject="odczyt_zeszytu")
    assert len(events) == 1
    value = events[0].value
    assert value["paliwo_litry"] == 142.0
    assert value["odczyt"] == "zdjecie"
    assert value["potwierdzone"] is True
    assert value["potwierdza"] == unconfirmed.id
    assert value["_pochodzi_z"] == confirmed.id

    text = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(path.read_bytes())).read().decode("utf-8")
    for leak in ["Anna Nowak", "Marek", "wpisal", "potwierdzil", "pewnosc"]:
        assert leak not in text


def test_import_logs_black_box_event(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    bundle, path = _export(stacja, tmp_path)
    import_bundle(gmina, path)

    logs = gmina.all(subject="import_pakietu")
    assert len(logs) == 1
    log = logs[0]
    assert log.node == "gmina"
    assert log.value["od"] == "stacja-orlik"
    assert log.value["dodane"] == 1
    assert log.value["plik"] == path.name
    assert log.source.locator == bundle.id


def test_unsigned_rejected_without_keys_and_env(tmp_path, monkeypatch):
    monkeypatch.delenv("GOLAB_ALLOW_UNSIGNED")
    monkeypatch.delenv("GOLAB_BACKUP_DIR", raising=False)
    stacja, gmina, _ = _setup(tmp_path)
    _, path = _export(stacja, tmp_path)

    with pytest.raises(BundleError, match="GOLAB_ALLOW_UNSIGNED"):
        import_bundle(gmina, path)
    assert gmina.all() == []
    # Odrzucenie przed zapisem: nie ma nawet automatycznej kopii.
    assert not backup_dir(gmina).exists()


def test_unsigned_accepted_with_env_is_marked(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    _, path = _export(stacja, tmp_path)

    report = import_bundle(gmina, path)
    assert report.added == 1
    (log,) = gmina.all(subject="import_pakietu")
    assert log.value["podpisany"] is False


def test_double_import_is_idempotent(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    bundle, path = _export(stacja, tmp_path)
    n = len(bundle.events)

    first = import_bundle(gmina, path)
    second = import_bundle(gmina, path)

    assert first.added == n
    assert second.added == 0
    assert second.duplicates == n
    assert len(gmina.all(subject="stan_stacji")) == 1


def test_known_skips_seen_events(tmp_path):
    stacja, _, _ = _setup(tmp_path)
    stacja.new_event("status", "stan_stacji", {"paliwo_on_litry": 7000}, Source(file=FILE, locator=LOCATOR), "import")

    one = preview_export(stacja, PROFILE, "gmina", {"stacja-orlik": 1})
    assert len(one.events) == 1
    assert one.events[0].value["paliwo_on_litry"] == 7000

    assert preview_export(stacja, PROFILE, "gmina", {"stacja-orlik": 2}).events == []
    assert len(preview_export(stacja, PROFILE, "gmina", None).events) == 2


def test_preview_only_own_node_and_deterministic_id(tmp_path):
    stacja, _, _ = _setup(tmp_path)
    foreign = make_event(
        node="gmina",
        seq=1,
        type="status",
        subject="stan_gminy",
        value={"paliwo_on_litry": 1},
        source=Source(file=FILE, locator=LOCATOR),
        author="import",
    )
    stacja.append(foreign)
    count_before = len(stacja.all())

    first = preview_export(stacja, PROFILE, "gmina")
    second = preview_export(stacja, PROFILE, "gmina")

    assert all(e.node == "stacja-orlik" for e in first.events)
    assert first.id == second.id
    assert len(stacja.all()) == count_before


def test_corrupt_file_rejected(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    broken = preview_export(stacja, PROFILE, "gmina").model_dump(mode="json")
    del broken["events"][0]["id"]

    cases = {
        "nie_zstd.golab": b"not zstd",
        "zstd_zly_json.golab": _zstd(b"{not json"),
        "zstd_brak_id.golab": _zstd(json.dumps(broken).encode("utf-8")),
    }
    for name, data in cases.items():
        path = tmp_path / name
        path.write_bytes(data)
        with pytest.raises(BundleError):
            import_bundle(gmina, path)

    assert gmina.all() == []


def test_too_large_file_rejected(tmp_path):
    _, gmina, _ = _setup(tmp_path)
    path = tmp_path / "duzy.golab"
    path.write_bytes(os.urandom(MAX_BUNDLE_BYTES + 1))

    with pytest.raises(BundleError) as exc:
        import_bundle(gmina, path)
    assert "limit" in str(exc.value).lower()
    assert gmina.all() == []


def test_zip_bomb_rejected(tmp_path):
    _, gmina, _ = _setup(tmp_path)
    path = tmp_path / "bomba.golab"
    path.write_bytes(_zstd(b" " * (60 * 1024 * 1024)))
    assert path.stat().st_size < MAX_BUNDLE_BYTES  # mały plik, duży po rozpakowaniu

    with pytest.raises(BundleError):
        import_bundle(gmina, path)
    assert gmina.all() == []


def test_wrong_recipient_rejected(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    _, path = _export(stacja, tmp_path, to_node="dps-lesna")
    with pytest.raises(BundleError):
        import_bundle(gmina, path)
    assert gmina.all() == []

    # Pakiet, który wraca do nadawcy (from == to == własny węzeł), też odrzucamy.
    _, self_path = _export(stacja, tmp_path, to_node="stacja-orlik")
    with pytest.raises(BundleError):
        import_bundle(stacja, self_path)


def test_event_from_other_node_rejected(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    bundle = preview_export(stacja, PROFILE, "gmina")
    forged = bundle.events[0].model_copy(update={"node": "dps-lesna"})
    path = write_bundle(bundle.model_copy(update={"events": [*bundle.events, forged]}), tmp_path / "outbox")

    with pytest.raises(BundleError):
        import_bundle(gmina, path)
    assert gmina.all() == []  # wszystko albo nic: poprawne zdarzenie też nie weszło


@pytest.mark.parametrize(
    "change",
    [
        {"id": "0" * 64},  # podrobione id
        {"value": {"paliwo_on_litry": 99999}},  # zmieniona treść, stare id
    ],
)
def test_event_with_mismatched_id_rejected(tmp_path, change):
    stacja, gmina, _ = _setup(tmp_path)
    bundle = preview_export(stacja, PROFILE, "gmina")
    forged = bundle.events[0].model_copy(update=change)
    path = write_bundle(bundle.model_copy(update={"events": [*bundle.events, forged]}), tmp_path / "outbox")

    with pytest.raises(BundleError, match="id nie zgadza się"):
        import_bundle(gmina, path)
    assert gmina.all() == []  # wszystko albo nic: poprawne zdarzenie też nie weszło


def test_write_bundle_rejects_path_in_node_name(tmp_path):
    stacja, _, _ = _setup(tmp_path)
    with pytest.raises(BundleError):
        _export(stacja, tmp_path, to_node="../poza")
    assert not (tmp_path / "poza").exists()


def _bundle_with(stacja, tmp_path, *extra):
    # Pakiet z legalnym zdarzeniem stacji plus podrzucone zdarzenia (id poprawne).
    bundle = preview_export(stacja, PROFILE, "gmina")
    return write_bundle(bundle.model_copy(update={"events": [*bundle.events, *extra]}), tmp_path / "outbox")


def _evil(seq, type, subject, value, ts=None):
    return make_event(
        node="stacja-orlik",
        seq=seq,
        type=type,
        subject=subject,
        value=value,
        source=Source(file=FILE, locator=LOCATOR),
        author="import",
        ts=ts,
    )


@pytest.mark.parametrize(
    "type, subject, value",
    [
        ("plan", "plan_paliwowy", {"id": "PLAN-x", "status": "approved", "queue": [{"generator_id": "AGR-SZTAB", "liters": 999}]}),
        ("status", "agregat", {"id": "AGR-SZTAB", "obiekt": "Sztab gminy", "node": "gmina", "krytyczny": False, "paliwo_litry": 0}),
        ("delivery", "tankowanie", {"plan_id": "PLAN-x", "liters": 50}),
        ("dispatch", "tankowanie", {"x": 1}),
    ],
)
def test_foreign_event_type_rejected(tmp_path, type, subject, value):
    stacja, gmina, _ = _setup(tmp_path)
    path = _bundle_with(stacja, tmp_path, _evil(100, type, subject, value))

    with pytest.raises(BundleError, match="nie może zgłaszać"):
        import_bundle(gmina, path)
    assert gmina.all() == []  # wszystko albo nic: legalne zdarzenie też nie weszło


def test_future_event_rejected(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    future = datetime.now(UTC) + timedelta(days=365)
    path = _bundle_with(stacja, tmp_path, _evil(100, "status", "stan_stacji", {"paliwo_on_litry": 1}, future))

    with pytest.raises(BundleError, match="z przyszłości"):
        import_bundle(gmina, path)
    assert gmina.all() == []


@pytest.mark.parametrize("delta", [timedelta(days=365), timedelta(days=-365)])
def test_naive_ts_rejected(tmp_path, delta):
    # Czas bez strefy w dzienniku psułby porównania w planowaniu, także gdy jest z przeszłości.
    stacja, gmina, _ = _setup(tmp_path)
    naive = datetime.now(UTC).replace(tzinfo=None) + delta
    path = _bundle_with(stacja, tmp_path, _evil(100, "status", "stan_stacji", {"paliwo_on_litry": 1}, naive))

    with pytest.raises(BundleError, match="bez strefy"):
        import_bundle(gmina, path)
    assert gmina.all() == []


def test_event_within_clock_skew_tolerance_imported(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    ahead = datetime.now(UTC) + timedelta(minutes=5)
    path = _bundle_with(stacja, tmp_path, _evil(100, "status", "stan_stacji", {"paliwo_on_litry": 7000}, ahead))

    report = import_bundle(gmina, path)
    assert report.added == 2


def test_open_bundle_rejects_bad_without_writing(tmp_path, monkeypatch):
    monkeypatch.delenv("GOLAB_BACKUP_DIR", raising=False)
    _, gmina, _ = _setup(tmp_path)
    path = tmp_path / "zly.golab"
    path.write_bytes(_zstd(b"not json"))
    before = len(gmina.all())

    with pytest.raises(BundleError):
        open_bundle(path, gmina.node)
    assert len(gmina.all()) == before
    assert not backup_dir(gmina).exists()


def test_open_bundle_reads_without_writing(tmp_path, monkeypatch):
    monkeypatch.delenv("GOLAB_BACKUP_DIR", raising=False)
    stacja, gmina, _ = _setup(tmp_path)
    exported, path = _export(stacja, tmp_path)

    bundle, sender = open_bundle(path, "gmina")
    assert sender is None
    assert [e.id for e in bundle.events] == [e.id for e in exported.events]
    assert gmina.all() == []
    assert not backup_dir(gmina).exists()


def test_apply_after_open_matches_import_bundle(tmp_path, monkeypatch):
    monkeypatch.delenv("GOLAB_BACKUP_DIR", raising=False)
    stacja, _, _ = _setup(tmp_path)
    _, path = _export(stacja, tmp_path)
    g1 = EventStore(tmp_path / "g1.db", "gmina")
    g2 = EventStore(tmp_path / "g2.db", "gmina")

    r1 = import_bundle(g1, path)
    b, s = open_bundle(path, g2.node)
    r2 = apply_bundle(g2, b, s, path.name)
    assert r1 == r2
    assert r1.added == 1
    assert apply_bundle(g2, b, s, path.name).added == 0

    other = EventStore(tmp_path / "x.db", "inny")
    with pytest.raises(BundleError):
        apply_bundle(other, b, s, path.name)
