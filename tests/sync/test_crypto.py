import os
import stat
from pathlib import Path

import pytest
import zstandard
from nacl.public import SealedBox

from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.schemas import Source, make_event
from golab.sync.bundle import MAGIC, MAX_BUNDLE_BYTES, BundleError, import_bundle, preview_export, write_bundle
from golab.sync.crypto import NodeKeys, PublicKeys, generate_keys, load_keys, load_public, load_trusted, trust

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


def _keys(tmp_path):
    d = tmp_path / "keys"
    stacja_k, gmina_k = generate_keys("stacja-orlik", d), generate_keys("gmina", d)
    trusted = tmp_path / "trusted.json"
    trust("stacja-orlik", stacja_k.public, trusted)
    return stacja_k, gmina_k, load_trusted(trusted)


def _sealed_export(stacja, tmp_path, stacja_k, recipient_pub):
    bundle = preview_export(stacja, PROFILE, "gmina")
    return bundle, write_bundle(bundle, tmp_path / "outbox", keys=stacja_k, recipient=recipient_pub)


def _zstd(data: bytes) -> bytes:
    return zstandard.ZstdCompressor().compress(data)


def _write(tmp_path, name, data: bytes):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_signed_encrypted_roundtrip(tmp_path):
    stacja, gmina, original = _setup(tmp_path)
    stacja_k, gmina_k, trusted = _keys(tmp_path)
    _, path = _sealed_export(stacja, tmp_path, stacja_k, gmina_k.public)

    report = import_bundle(gmina, path, keys=gmina_k, trusted=trusted)
    assert report.added == 1

    events = gmina.all(subject="stan_stacji")
    assert len(events) == 1
    assert events[0].node == "stacja-orlik"
    assert len(PROFILE.export) == 6
    assert set(events[0].value) == set(PROFILE.export) | {"_pochodzi_z"}
    assert "cena_on" not in events[0].value

    logs = gmina.all(subject="import_pakietu")
    assert len(logs) == 1
    assert logs[0].value["podpisany"] is True


def test_old_format_logs_unsigned(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    bundle = preview_export(stacja, PROFILE, "gmina")
    path = write_bundle(bundle, tmp_path / "outbox")

    report = import_bundle(gmina, path)
    assert report.added == 1

    logs = gmina.all(subject="import_pakietu")
    assert len(logs) == 1
    assert logs[0].value["podpisany"] is False


def test_file_bytes_leak_nothing(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, _ = _keys(tmp_path)
    _, path = _sealed_export(stacja, tmp_path, stacja_k, gmina_k.public)

    raw = path.read_bytes()
    assert raw.startswith(MAGIC)
    assert not raw.startswith(b"\x28\xb5\x2f\xfd")  # magic zstd nie może być na początku
    for leak in [
        b"paliwo_on_litry",
        b"stan_stacji",
        b"stacja-orlik",
        b"gmina",
        b"8000",
        b"5000",
        b"dystrybutor",
        b"przylacze",
    ]:
        assert leak not in raw, leak


@pytest.mark.parametrize("where", ["start", "after_magic", "middle", "last"])
def test_flipped_byte_rejected(tmp_path, where):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, trusted = _keys(tmp_path)
    _, path = _sealed_export(stacja, tmp_path, stacja_k, gmina_k.public)

    data = bytearray(path.read_bytes())
    offset = {
        "start": 0,
        "after_magic": len(MAGIC),
        "middle": len(data) // 2,
        "last": len(data) - 1,
    }[where]
    data[offset] ^= 1
    broken = _write(tmp_path, f"flip_{where}.golab", bytes(data))

    with pytest.raises(BundleError):
        import_bundle(gmina, broken, keys=gmina_k, trusted=trusted)
    assert gmina.all() == []


def test_foreign_recipient_cannot_decrypt(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, trusted = _keys(tmp_path)
    obcy = generate_keys("obcy", tmp_path / "keys2")

    # Pakiet dla gminy nie otwiera się kluczem obcego węzła.
    _, path = _sealed_export(stacja, tmp_path, stacja_k, gmina_k.public)
    obcy_store = EventStore(tmp_path / "obcy.db", "obcy")
    with pytest.raises(BundleError):
        import_bundle(obcy_store, path, keys=obcy, trusted=trusted)
    assert obcy_store.all() == []

    # Pakiet zaszyfrowany dla obcego nie otwiera się kluczem gminy.
    _, obcy_path = _sealed_export(stacja, tmp_path, stacja_k, obcy.public)
    with pytest.raises(BundleError):
        import_bundle(gmina, obcy_path, keys=gmina_k, trusted=trusted)
    assert gmina.all() == []


@pytest.mark.parametrize("trusted_arg", [{}, None], ids=["pusty", "brak"])
def test_unknown_sender_rejected(tmp_path, trusted_arg):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, _ = _keys(tmp_path)
    _, path = _sealed_export(stacja, tmp_path, stacja_k, gmina_k.public)

    with pytest.raises(BundleError, match="nieznan"):
        import_bundle(gmina, path, keys=gmina_k, trusted=trusted_arg)
    assert gmina.all() == []


def test_forged_signature_rejected(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, trusted = _keys(tmp_path)
    intruz = generate_keys("intruz", tmp_path / "keys3")
    bundle = preview_export(stacja, PROFILE, "gmina")

    # Podpis intruza, ale nadawca w zaufanych to stacja-orlik.
    inner = intruz.signing.sign(b"stacja-orlik\n" + _zstd(bundle.model_dump_json().encode()))
    data = MAGIC + SealedBox(gmina_k.public.box).encrypt(bytes(inner))
    path = _write(tmp_path, "podrobiony.golab", data)

    with pytest.raises(BundleError, match="podpis"):
        import_bundle(gmina, path, keys=gmina_k, trusted=trusted)
    assert gmina.all() == []


def test_signed_sender_must_match_bundle(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, _ = _keys(tmp_path)
    dps_k = generate_keys("dps-lesna", tmp_path / "keys4")
    trusted = tmp_path / "trusted2.json"
    trust("stacja-orlik", stacja_k.public, trusted)
    trust("dps-lesna", dps_k.public, trusted)
    bundle = preview_export(stacja, PROFILE, "gmina")

    # Podpis poprawny dla dps-lesna, a treść deklaruje stacja-orlik.
    inner = dps_k.signing.sign(b"dps-lesna\n" + _zstd(bundle.model_dump_json().encode()))
    data = MAGIC + SealedBox(gmina_k.public.box).encrypt(bytes(inner))
    path = _write(tmp_path, "zamieniony.golab", data)

    with pytest.raises(BundleError, match="podpisał węzeł dps-lesna"):
        import_bundle(gmina, path, keys=gmina_k, trusted=load_trusted(trusted))
    assert gmina.all() == []


def test_unsigned_rejected_when_node_has_keys(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, trusted = _keys(tmp_path)
    path = write_bundle(preview_export(stacja, PROFILE, "gmina"), tmp_path / "outbox")

    with pytest.raises(BundleError):
        import_bundle(gmina, path, keys=gmina_k, trusted=trusted)
    assert gmina.all() == []


def test_encrypted_without_keys_rejected(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, _ = _keys(tmp_path)
    _, path = _sealed_export(stacja, tmp_path, stacja_k, gmina_k.public)

    with pytest.raises(BundleError):
        import_bundle(gmina, path)
    assert gmina.all() == []


def test_write_requires_both_keys_and_recipient(tmp_path):
    stacja, _, _ = _setup(tmp_path)
    stacja_k, gmina_k, _ = _keys(tmp_path)
    bundle = preview_export(stacja, PROFILE, "gmina")
    out = tmp_path / "outbox"

    with pytest.raises(BundleError):
        write_bundle(bundle, out, keys=stacja_k)
    with pytest.raises(BundleError):
        write_bundle(bundle, out, recipient=gmina_k.public)
    # Klucz gminy nie podpisze pakietu węzła stacja-orlik.
    with pytest.raises(BundleError):
        write_bundle(bundle, out, keys=gmina_k, recipient=gmina_k.public)


def test_private_key_permissions(tmp_path):
    d = tmp_path / "keys"
    keys = generate_keys("stacja-orlik", d)

    if os.name != "nt":  # Windows nie ma uprawnień POSIX: chmod ustawia tam tylko read-only
        assert stat.S_IMODE(os.stat(d / "stacja-orlik.key").st_mode) == 0o600
    with pytest.raises(FileExistsError):
        generate_keys("stacja-orlik", d)

    loaded = load_keys("stacja-orlik", d)
    assert isinstance(loaded, NodeKeys)
    assert bytes(loaded.signing) == bytes(keys.signing)
    assert bytes(loaded.box) == bytes(keys.box)

    pub = load_public(d / "stacja-orlik.pub")
    assert isinstance(pub, PublicKeys)
    assert bytes(pub.verify) == bytes(keys.public.verify)
    assert bytes(pub.box) == bytes(keys.public.box)


def test_too_large_encrypted_file_rejected(tmp_path):
    _, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, trusted = _keys(tmp_path)
    path = _write(tmp_path, "duzy.golab", MAGIC + os.urandom(MAX_BUNDLE_BYTES))

    with pytest.raises(BundleError) as exc:
        import_bundle(gmina, path, keys=gmina_k, trusted=trusted)
    assert "limit" in str(exc.value).lower()
    assert gmina.all() == []


def test_signed_foreign_plan_rejected(tmp_path):
    stacja, gmina, _ = _setup(tmp_path)
    stacja_k, gmina_k, trusted = _keys(tmp_path)
    bundle = preview_export(stacja, PROFILE, "gmina")
    # Zaufany nadawca, ale węzeł nie może zatwierdzać planu gminy.
    evil = make_event(
        node="stacja-orlik",
        seq=100,
        type="plan",
        subject="plan_paliwowy",
        value={"id": "PLAN-x", "status": "approved", "queue": [{"generator_id": "AGR-SZTAB", "liters": 999}]},
        source=Source(file=FILE, locator=LOCATOR),
        author="import",
    )
    path = write_bundle(
        bundle.model_copy(update={"events": [*bundle.events, evil]}),
        tmp_path / "outbox",
        keys=stacja_k,
        recipient=gmina_k.public,
    )

    with pytest.raises(BundleError, match="nie może zgłaszać"):
        import_bundle(gmina, path, keys=gmina_k, trusted=trusted)
    assert gmina.all() == []  # wszystko albo nic: legalne zdarzenie też nie weszło
