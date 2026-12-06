"""Karta placówki i rejestr gminy (v2, #93): arkusz tabelaryczny → jedno zdarzenie na wiersz, ze źródłem.

Formaty z docs/wersja_v2.md §3.1–§3.2. Parser wybiera arkusz po nagłówkach, nie po nazwie.
Pusta komórka to brak klucza („?”), nigdy 0. Nieczytelna komórka: pole pominięte z ostrzeżeniem.
Rejestr (placówki, zależności, drogi) przyjmuje tylko węzeł gminy.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from golab.schemas import EventType, Source

GMINA_NODE = "gmina"
STATION_TYPE = "stacja_paliw"

TEXT, NUMBER, BOOL, TIME = "text", "number", "bool", "time"


@dataclass(frozen=True)
class Table:
    """Arkusz tabelaryczny: rozpoznawany po `detect`, `key` musi być w każdym wierszu."""

    name: str
    type: EventType
    subject: str
    detect: tuple[str, ...]
    key: str
    columns: dict[str, str]
    gmina_only: bool = False
    # Kolumna z zamkniętej listy: (kolumna, dozwolone wartości). Wartość spoza listy = wiersz pominięty z ostrzeżeniem.
    choices: tuple[str, tuple[str, ...]] | None = None


SERVICE_KINDS = ("policja", "psp", "osp", "sar", "wojsko", "szpital")


TABLES = (
    Table("Zapasy", EventType.status, "zapas", ("zasob", "zuzycie_na_h"), "zasob",
          {"zasob": TEXT, "ilosc": NUMBER, "jm": TEXT, "zuzycie_na_h": NUMBER, "autonomia_h": NUMBER,
           "krytyczny": BOOL, "czas_pomiaru": TIME}),
    Table("Oferta", EventType.offer, "oferta", ("zasob", "rezerwa_wlasna"), "zasob",
          {"zasob": TEXT, "stan": NUMBER, "rezerwa_wlasna": NUMBER, "zobowiazania": NUMBER, "jm": TEXT,
           "moc_kw": NUMBER, "dostepne_od": TIME, "dostepne_do": TIME, "warunki": TEXT}),
    Table("Potrzeby", EventType.need, "potrzeba", ("kategoria", "moc_kw_min"), "kategoria",
          {"kategoria": TEXT, "ilosc": NUMBER, "jm": TEXT, "moc_kw_min": NUMBER, "termin": TIME, "uzasadnienie": TEXT,
           "czas_pomiaru": TIME}),
    Table("Pojazdy", EventType.resource, "pojazd", ("id", "ladownosc"), "id",
          {"id": TEXT, "rodzaj": TEXT, "ladownosc": NUMBER, "jm": TEXT, "dostepny_od": TIME, "dostepny_do": TIME,
           "baza": TEXT}),
    Table("Placowki", EventType.status, "placowka_rejestr", ("id", "oczekiwany_meldunek_h"), "id",
          {"id": TEXT, "nazwa": TEXT, "typ": TEXT, "x": NUMBER, "y": NUMBER, "klasa": TEXT, "ludzie": NUMBER,
           "ludzie_lezacy": NUMBER, "oczekiwany_meldunek_h": NUMBER, "kanal_kontaktu": TEXT}, gmina_only=True),
    Table("Zaleznosci", EventType.status, "zaleznosc", ("od", "do", "bufor_h"), "od",
          {"od": TEXT, "do": TEXT, "rodzaj": TEXT, "bufor_h": NUMBER, "opis": TEXT}, gmina_only=True),
    Table("Drogi", EventType.status, "droga", ("od", "do", "odcinek"), "odcinek",
          {"od": TEXT, "do": TEXT, "odcinek": TEXT, "czas_min": NUMBER, "stan": TEXT, "czas_pomiaru": TIME,
           "zrodlo": TEXT}, gmina_only=True),
    # Rejestr służb (#189): kanał kontaktu odróżnia go od arkusza Pojazdy (też id, rodzaj, baza).
    Table("Sluzby", EventType.status, "sluzba_rejestr", ("id", "rodzaj", "baza", "kanal_kontaktu"), "id",
          {"id": TEXT, "nazwa": TEXT, "rodzaj": TEXT, "baza": TEXT, "kanal_kontaktu": TEXT}, gmina_only=True,
          choices=("rodzaj", SERVICE_KINDS)),
)


@lru_cache(maxsize=1)
def _profiles():
    from golab.profiles import load_profiles

    return load_profiles()


def profile_for(node: str):
    """Profil węzła z config/profiles albo None (gmina i węzły testowe nie mają profilu)."""
    return _profiles().get(node)


def state_subject(node: str) -> str:
    """Stany stacji paliw zostają `stan_stacji` (zgodność z MVP); pozostałe placówki dają `stan_placowki`."""
    profile = profile_for(node)
    return "stan_stacji" if profile is None or profile.typ == STATION_TYPE else "stan_placowki"


def outside_whitelist(node: str, value: dict[str, Any], where: str) -> list[str]:
    """Ostrzeżenie o polach, których biała lista profilu nie wypuści (literówka = pole zniknie po cichu w pakiecie).

    Pola z `never` są celowo lokalne (np. rezerwa własna do liczenia oferty), więc o nich nie ostrzegamy.
    """
    profile = profile_for(node)
    if profile is None:
        return []
    unknown = [k for k in value if k not in profile.export and k not in profile.never]
    if not unknown:
        return []
    return [f"{where}: pola {', '.join(unknown)} spoza białej listy profilu {profile.typ} – zostają w placówce, nie wyjdą w pakiecie"]


def _convert(kind: str, raw: Any):
    from golab.ingest.excel import to_bool, to_float, to_time

    if kind == NUMBER:
        return to_float(raw)
    if kind == BOOL:
        return to_bool(raw)
    if kind == TIME:
        return to_time(raw)
    return str(raw).strip()


def parse_table(table: Table, store, ws, file: str, header_row: int, header: list[str], out) -> None:
    from golab.ingest.excel import Unreadable, _cell, _data_rows, _is_empty, _last_col

    if table.gmina_only and store.node != GMINA_NODE:
        out.warnings.append(f"{ws.title}: rejestr {table.name} wczytuje tylko węzeł gminy, a to węzeł {store.node} – arkusz pominięty")
        return
    last_col = _last_col(header)
    for row_no, row in _data_rows(ws, header_row):
        locator = f"{ws.title}!A{row_no}:{last_col}{row_no}"
        key = _cell(row, header, table.key)
        if _is_empty(key):
            out.warnings.append(f"{locator}: brak {table.key}, wiersz pominięty")
            continue
        label = str(key).strip()
        value: dict[str, Any] = {}
        for name, kind in table.columns.items():
            raw = _cell(row, header, name)
            if _is_empty(raw):
                continue
            try:
                value[name] = _convert(kind, raw)
            except Unreadable as e:
                out.warnings.append(f"{locator} ({label}.{name}): {e}, pole pominięte")
        if table.choices:
            col, allowed = table.choices
            if col in value:
                value[col] = value[col].lower()
            if value.get(col) not in allowed:
                out.warnings.append(f"{locator} ({label}): {col} {value.get(col, 'pusty')!r} spoza listy "
                                    f"{' | '.join(allowed)}, wiersz pominięty")
                continue
        out.warnings.extend(outside_whitelist(store.node, value, locator))
        out.events.append(store.new_event(table.type, table.subject, value, Source(file=file, locator=locator), "ingest_source"))


def table_parsers():
    """Pary (nagłówki rozpoznające arkusz, parser) do `excel._PARSERS`."""
    from functools import partial

    return tuple((t.detect, partial(parse_table, t)) for t in TABLES)
