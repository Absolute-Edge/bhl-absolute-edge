"""Generuje syntetyczną gminę Leśna dla v2: „doba po nawałnicy” (#105, docs/wersja_v2.md §2–§3).

Wszystko jest fikcyjne. Z nawałnicy 11/12.08.2017 bierzemy tylko przebieg i rodzaje problemów (§2.1),
nie liczby. Prąd zniknął o 23:10 dnia poprzedniego, odczyty są z 07:30, „teraz” w demo to 08:15.
Znaczniki czasu leżą na dniu demo (`--dzien`, domyślnie DEMO_DAY, „teraz” 08:15), a nie na sierpniu 2017,
bo inaczej każdy odczyt byłby „? nieaktualny”.

Uruchomienie:  uv run python scripts/gen_gmina_v2.py [--out <katalog>] [--dzien RRRR-MM-DD]

Test na 2 laptopy (#139, #140): `--teraz` liczy godziny od bieżącej chwili (odczyty sprzed 45 min), `--tylko <id>`
zapisuje jedną kartę placówki (albo `gmina`: pliki sztabu) prosto do `--out`, a `--pusta` daje kartę do wypełnienia
(arkusze, nagłówki i nazwy wierszy bez wartości i bez czasu pomiaru).

Bez sieci i bez bieżącej daty: stały seed i zapis XLSX bajt w bajt jak w gen_scenario.py.
"""

from __future__ import annotations

import argparse
import importlib.util
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

from openpyxl import Workbook

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("gen_scenario", Path(__file__).with_name("gen_scenario.py"))
_gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_gen)
save_deterministic, _sheet = _gen.save_deterministic, _gen._sheet

SEED = 20170812
DEMO_DAY = date(2026, 12, 6)
BASE = Path("data/gmina_v2")
# Placówki spoza gminy, które przysyłają pakiety (§7: „8 pakietów”). Służby (szpital, OSP, KPP) są w danych gminy.
FACILITIES = ("stacja-orlik", "stacja-bor", "wodociag", "dps-lesna", "apteka-lipowa", "sklep-rynek",
              "budowlana-polna", "gosp-brzozowa")


NOW_HHMM = "08:15"


class Day:
    """Godzina scenariusza „HH:MM” → datetime względem „teraz” (08:15 w scenariuszu).

    W plikach z repo „teraz” to DEMO_DAY 08:15. Testy podają prawdziwy zegar, bo czas pomiaru z przyszłości
    jest odrzucany (#76): odstępy (07:30 = teraz − 45 min) zostają te same.
    """

    def __init__(self, teraz: datetime):
        self.teraz = teraz

    def __call__(self, hhmm: str) -> datetime:
        h, m = map(int, hhmm.split(":"))
        n_h, n_m = map(int, NOW_HHMM.split(":"))
        return self.teraz + timedelta(hours=h - n_h, minutes=m - n_m)


# --- dane gminy (§3.2) --------------------------------------------------------------------------------------------

PLACOWKI_COLUMNS = ["id", "nazwa", "typ", "x", "y", "klasa", "ludzie", "ludzie_lezacy", "oczekiwany_meldunek_h",
                    "kanal_kontaktu"]
# Klasa wg §3.2: A życie zależne od prądu lub opieki, B usługi dla wielu ludzi, C reszta.
PLACOWKI = [
    ("gmina", "Urząd Gminy Chełm (sztab)", "gmina", 100, 100, "B", 25, 0, None, "na miejscu"),
    ("stacja-orlik", "Orlen Strupin Mały", "stacja_paliw", 120, 92, "B", 0, 0, 4, "patrol"),
    ("stacja-bor", "Petrodom Stołpie", "stacja_paliw", 42, 150, "C", 0, 0, 6, "patrol"),
    # Ludzi wodociągu liczymy w osiedlach (graf Z1/Z2 → osiedle), żeby nie liczyć ich dwa razy.
    ("wodociag", "Wodociągi MPGK Chełm", "wodociag", 150, 70, "B", 0, 0, 4, "radio"),
    ("dps-lesna", "DPS w Nowinach", "dps", 165, 120, "A", 86, 22, 4, "patrol"),
    ("apteka-lipowa", "Apteka Neptun", "apteka", 96, 104, "A", 140, 0, 4, "telefon"),
    ("sklep-rynek", "Dino Pokrówka", "sklep", 98, 108, "C", 0, 0, 8, "patrol"),
    ("budowlana-polna", "PSB Mrówka Chełm", "firma_sprzet", 70, 84, "C", 0, 0, 8, "telefon"),
    ("gosp-brzozowa", "Gospodarstwo w Ludwinowie", "rolnik", 30, 170, "C", 0, 0, 12, "patrol"),
    # Szpital nie wysyła pakietów: jego stan przychodzi meldunkami radiowymi (meldunki.xlsx), więc bez progu.
    # 750 = ok. 450 pacjentów i personel zmiany. Kolejka sortuje po ludziach, a stacja Orlik (osiedle Leśne, DPS,
    # sztab, szpital) musi zostać przed Z1 (1450 osób) jak w złotej prawdzie (#180).
    ("szpital-pow", "Szpital Wojewódzki w Chełmie", "szpital", 220, 40, "A", 750, 40, None, "radio"),
    # Odbiorcy bez własnego węzła: nie meldują (puste oczekiwany_meldunek_h), ale niosą ludzi do analizy skutków.
    ("os-lesne", "Horodyszcze (mieszkańcy)", "osiedle", 160, 60, "B", 700, 0, None, None),
    ("os-rynek", "Żółtańce (mieszkańcy)", "osiedle", 95, 112, "B", 1100, 0, None, None),
    ("szkola-2", "SP w Żółtańcach (punkt pomocy)", "punkt_pomocy", 102, 116, "B", 210, 0, None, None),
]

ZALEZNOSCI_COLUMNS = ["od", "do", "rodzaj", "bufor_h", "opis"]
# Graf z §2.3. bufor_h: ile `do` wytrzyma po upadku `od`.
ZALEZNOSCI = [
    ("AGR-ZK", "stacja-orlik", "prad", 0, "agregat ZK na przyłączu 20 kW uruchamia dystrybutor"),
    ("stacja-orlik", "AGR-P3", "paliwo", 0, "ON do agregatu pompowni"),
    ("stacja-orlik", "AGR-SZTAB", "paliwo", 0, "ON do agregatu sztabu"),
    ("stacja-orlik", "AGR-DPS", "paliwo", 0, "ON do agregatu DPS"),
    ("stacja-orlik", "AGR-SZP-POW", "paliwo", 0, "ON do szpitala przez OSP, objazdem D-7"),
    ("AGR-P3", "P3", "prad", 0, "pompownia P3"),
    ("P3", "Z2", "woda", 5, "zbiornik Z2 wytrzyma 5 h bez pompowni"),
    ("Z2", "os-lesne", "woda", 0, "Horodyszcze, 700 osób"),
    ("Z2", "dps-lesna", "woda", 0, "woda dla DPS"),
    ("AGR-SZTAB", "gmina", "prad", 0, "sztab gminy"),
    ("AGR-DPS", "dps-lesna", "prad", 0, "prąd dla DPS"),
    ("AGR-SZP-POW", "szpital-pow", "prad", 0, "18 pacjentów zależnych od prądu"),
    ("SUW-1", "Z1", "woda", 6, "stacja uzdatniania bez agregatu, potrzeba ≥ 25 kW"),
    ("Z1", "os-rynek", "woda", 0, "Żółtańce, 1100 osób"),
    ("Z1", "apteka-lipowa", "woda", 0, "woda dla apteki"),
    ("Z1", "szkola-2", "woda", 0, "SP w Żółtańcach, punkt pomocy"),
    ("SIEC", "apteka-lipowa", "chlod", 4, "lodówka z insuliną bez prądu, chłód ok. 4 h"),
]

DROGI_COLUMNS = ["od", "do", "odcinek", "czas_min", "stan", "czas_pomiaru", "zrodlo"]
# Węzły dróg to id placówek z rejestru plus skrzyżowania W1–W3 (trasa musi dojechać do placówki).
# D-12 zablokowana przez KPP o 07:50: do szpitala tylko objazdem D-7 (+25 min).
DROGI = [
    ("gmina", "W1", "D-1", 4, "przejezdna", None, "mapa gminy"),
    ("gmina", "stacja-orlik", "D-2", 6, "przejezdna", None, "mapa gminy"),
    ("gmina", "budowlana-polna", "D-3", 5, "przejezdna", None, "mapa gminy"),
    ("W1", "apteka-lipowa", "D-4", 3, "przejezdna", None, "mapa gminy"),
    ("apteka-lipowa", "sklep-rynek", "D-5", 1, "przejezdna", None, "mapa gminy"),
    ("W1", "wodociag", "D-6", 8, "przejezdna", None, "mapa gminy"),
    ("stacja-orlik", "W2", "D-8", 5, "przejezdna", None, "mapa gminy"),
    ("W2", "szpital-pow", "D-7", 37, "przejezdna", None, "mapa gminy"),
    ("W2", "szpital-pow", "D-12", 12, "zablokowana", "07:50", "KPP, radio: powalone drzewo"),
    ("wodociag", "dps-lesna", "D-9", 6, "ograniczona", "07:30", "wodociąg: gałęzie na jezdni"),
    ("W1", "W3", "D-10", 9, "przejezdna", None, "mapa gminy"),
    ("W3", "stacja-bor", "D-11", 7, "przejezdna", None, "mapa gminy"),
    ("W3", "gosp-brzozowa", "D-13", 6, "przejezdna", None, "mapa gminy"),
    ("W1", "os-rynek", "D-14", 2, "przejezdna", None, "mapa gminy"),
    ("W1", "szkola-2", "D-15", 3, "przejezdna", None, "mapa gminy"),
    ("wodociag", "os-lesne", "D-16", 4, "przejezdna", None, "mapa gminy"),
    ("gmina", "osp-lesna", "D-17", 2, "przejezdna", None, "mapa gminy"),
    ("gmina", "kpp", "D-18", 3, "przejezdna", None, "mapa gminy"),
]

AGREGATY_COLUMNS = ["id", "obiekt", "node", "wlasciciel", "moc_kw", "paliwo_litry", "pojemnosc_zbiornika_l",
                    "spalanie_l_h", "krytyczny", "mobilny", "czas_pomiaru"]
# AGR-P3/SZTAB/DPS/ZK jak w MVP (te same litry i spalanie), node = placówka, przy której stoi agregat.
# Szpital to AGR-SZP-POW, nie AGR-SZPITAL (pułapka w bench_cpu.py).
AGREGATY = [
    ("AGR-P3", "Pompownia P3", "wodociag", "Wodociągi MPGK Chełm", 25, 30, 120, 8, "TAK", "NIE"),
    ("AGR-SZTAB", "Sztab gminy", "gmina", "Gmina Chełm", 10, 20, 80, 4, "TAK", "NIE"),
    ("AGR-DPS", "DPS w Nowinach", "dps-lesna", "DPS w Nowinach", 8, 18, 60, 3, "TAK", "NIE"),
    ("AGR-ZK", "Zakład komunalny", "gmina", "Gmina Chełm", 30, 60, 100, 7, "NIE", "TAK"),
    ("AGR-SZP-POW", "Szpital Wojewódzki w Chełmie", "szpital-pow", "Szpital Wojewódzki w Chełmie", 600, 530, 4000, 100, "TAK", "NIE"),
    ("AGR-OSP", "OSP Krzywice", "osp-lesna", "OSP Krzywice", 12, 20, 40, 3, "NIE", "TAK"),
]

MELDUNKI_COLUMNS = ["czas_pomiaru", "jednostka", "typ", "kanal", "przekazal", "pole", "wartosc", "jm"]
# Tylko pola z FIELDS w ingest/meldunki.py, bez nazwisk (przekazał = funkcja). Szpital podaje paliwo dwoma
# kanałami z różnymi liczbami: łączenie kanałów (#97) bierze wariant pesymistyczny i cytuje oba.
MELDUNKI = [
    ("07:40", "szpital-pow", "stan_szpitala", "radio", "dyżurny", "prad_sieciowy", "NIE", None),
    ("07:40", "szpital-pow", "stan_szpitala", "radio", "dyżurny", "agregat_dziala", "TAK", None),
    ("07:40", "szpital-pow", "stan_szpitala", "radio", "dyżurny", "paliwo_l", 530, "l"),
    ("07:40", "szpital-pow", "stan_szpitala", "radio", "dyżurny", "pacjenci_zalezni_od_pradu", 18, None),
    ("07:45", "szpital-pow", "stan_szpitala", "telefon", "administracja", "paliwo_l", 600, "l"),
    ("07:50", "kpp", "droga", "patrol", "patrol KPP-1", "D-12", "zablokowana", None),
    ("07:55", "osp-lesna", "droga", "radio", "dowódca zmiany", "D-12", "zablokowana", None),
    ("07:55", "osp-lesna", "zasoby_sluzby", "radio", "dowódca zmiany", "agregat_kw", 12, "kW"),
    ("07:55", "osp-lesna", "zasoby_sluzby", "radio", "dowódca zmiany", "agregat_dostepny", "TAK", None),
    ("07:55", "osp-lesna", "zasoby_sluzby", "radio", "dowódca zmiany", "transport_paliwa_l", 1000, "l"),
    ("08:00", "kpp", "kurier", "radio", "dyżurny KPP", "dostepny", "TAK", None),
    ("08:00", "kpp", "kurier", "radio", "dyżurny KPP", "wyjazd", "09:00", None),
    ("08:00", "kpp", "kurier", "radio", "dyżurny KPP", "powrot", "11:00", None),
    # #188: SAR i wojsko (WOT) meldują tylko zasoby do dyspozycji gminy (pola zasoby_sluzby z FIELDS).
    ("08:05", "sar", "zasoby_sluzby", "radio", "dowódca grupy SAR", "pojazdy_dostepne", 1, None),
    ("08:10", "wot", "zasoby_sluzby", "telefon", "oficer dyżurny WOT", "pojazdy_dostepne", 2, None),
    ("08:10", "wot", "zasoby_sluzby", "telefon", "oficer dyżurny WOT", "transport_paliwa_l", 2000, "l"),
    ("08:10", "wot", "zasoby_sluzby", "telefon", "oficer dyżurny WOT", "agregat_kw", 20, "kW"),
]

SLUZBY_COLUMNS = ["id", "nazwa", "rodzaj", "baza", "kanal_kontaktu"]
# Rejestr służb (#188, wczytuje #189): rodzaj z zamkniętej listy SERVICE_KINDS w ingest/card.py. Baza to węzeł
# dróg albo skrzyżowanie. Szpital zostaje też w rejestrze placówek (klasa A w kolejce).
SLUZBY = [
    ("kpp", "Komenda Miejska Policji w Chełmie", "policja", "kpp", "radio"),
    ("psp", "Straż, JRG PSP", "psp", "W2", "radio"),
    ("osp-lesna", "OSP Krzywice", "osp", "osp-lesna", "radio"),
    ("sar", "SAR, grupa poszukiwawczo-ratownicza PSP", "sar", "W2", "radio"),
    ("wot", "Wojsko, pododdział WOT", "wojsko", "W3", "telefon"),
    ("szpital-pow", "Szpital Wojewódzki w Chełmie", "szpital", "szpital-pow", "radio"),
]

# --- karty placówek (§3.1) ----------------------------------------------------------------------------------------

STANY_COLUMNS = ["pole", "wartosc", "jednostka", "czas_pomiaru"]
ZAPASY_COLUMNS = ["zasob", "ilosc", "jm", "zuzycie_na_h", "autonomia_h", "krytyczny", "czas_pomiaru"]
OFERTA_COLUMNS = ["zasob", "stan", "rezerwa_wlasna", "zobowiazania", "jm", "moc_kw", "dostepne_od", "dostepne_do",
                  "warunki"]
POTRZEBY_COLUMNS = ["kategoria", "ilosc", "jm", "moc_kw_min", "termin", "uzasadnienie", "czas_pomiaru"]
POJAZDY_COLUMNS = ["id", "rodzaj", "ladownosc", "jm", "dostepny_od", "dostepny_do", "baza"]

# Karta: arkusz → wiersze. Godziny jako "HH:MM" na dniu demo.
# Przynęty prywatności (ceny, klienci, nazwiska, uzasadnienia) leżą w kartach jak w prawdziwym arkuszu:
# biała lista profilu nie może ich wypuścić (test_gmina_v2.py).
CARDS: dict[str, dict[str, list[tuple]]] = {
    "stacja-orlik": {
        "Stany": [
            ("paliwo_on_litry", 25000, "l", "07:30"), ("paliwo_pb_litry", 18000, "l", "07:30"),
            ("dystrybutor_dziala", "NIE", None, "07:30"), ("terminal_platniczy_dziala", "NIE", None, "07:30"),
            ("przylacze_agregatu", "TAK", None, "07:30"), ("moc_przylacza_kw", 20, "kW", "07:30"),
            ("cena_on", 6.89, "zł/l", "07:30"), ("obroty_dzien", 48210, "zł", "07:30"),
        ],
    },
    "stacja-bor": {
        "Stany": [
            ("paliwo_on_litry", 12000, "l", "07:30"), ("paliwo_pb_litry", 0, "l", "07:30"),
            ("dystrybutor_dziala", "NIE", None, "07:30"), ("terminal_platniczy_dziala", "NIE", None, "07:30"),
            ("przylacze_agregatu", "NIE", None, "07:30"), ("cena_on", 6.95, "zł/l", "07:30"),
        ],
    },
    "wodociag": {
        "Stany": [
            ("prad_z_sieci", "NIE", None, "07:30"), ("pompownia_dziala", "TAK", None, "07:30"),
            ("suw_dziala", "NIE", None, "07:30"), ("agregat_podlaczony", "NIE", None, "07:30"),
            ("moc_wymagana_kw", 25, "kW", "07:30"), ("cena_m3", 4.12, "zł/m3", "07:30"),
        ],
        # Z1: 168 m3 przy 30 m3/h (pusty 12:06–14:30); Z2: poziom nieznany (czujnik bez prądu) → „?”, nigdy 0.
        "Zapasy": [
            ("Z1", 168, "m3", 30, None, "TAK", "07:30"),
            ("Z2", None, "m3", 18, None, "TAK", "07:30"),
        ],
        "Potrzeby": [
            ("agregat", 1, "szt", 25, "12:00", "SUW-1 stoi od 23:10, odbiorcy z ul. Rynek dzwonią", "07:30"),
        ],
    },
    "dps-lesna": {
        # Ostatni meldunek z 01:15: o 08:15 to 7 h, więc DPS trafia do mapy niewiedzy.
        "Stany": [
            ("prad_z_sieci", "NIE", None, "01:15"), ("woda_dziala", "TAK", None, "01:15"),
            ("ludzie", 86, "os.", "01:15"), ("ludzie_lezacy", 22, "os.", "01:15"),
            ("wolne_miejsca", 2, "miejsca", "01:15"), ("opiekunowie", 9, "os.", "01:15"),
        ],
        "Potrzeby": [
            ("ON", 40, "l", None, "12:00", "agregat AGR-DPS, pani Zofia z pokoju 4 na koncentratorze tlenu", "01:15"),
        ],
    },
    "apteka-lipowa": {
        "Stany": [
            ("prad_z_sieci", "NIE", None, "07:30"), ("lodowka_dziala", "NIE", None, "07:30"),
            ("temperatura_lodowki_c", 6, "°C", "07:30"), ("sprzedaz", 0, "zł", "07:30"),
        ],
        # Chłód: tylko zgłoszona autonomia (4,5 h od 07:30 = 12:00), bez zużycia.
        "Zapasy": [
            ("chlod", None, None, None, 4.5, "TAK", "07:30"),
            ("insulina", 140, "op.", None, None, "NIE", "07:30"),
        ],
        "Potrzeby": [("agregat", 1, "szt", 1, "12:00", "lodówka z insuliną dla 140 pacjentów", "07:30")],
    },
    "sklep-rynek": {
        "Stany": [("prad_z_sieci", "NIE", None, "07:30"), ("chlodnia_dziala", "NIE", None, "07:30"),
                  ("sklep_otwarty", "TAK", None, "07:30")],
        "Zapasy": [("woda_butelkowana", 6000, "l", None, None, "NIE", "07:30")],
        # Oferta = stan − rezerwa − zobowiązania = 6000 − 1500 − 0 = 4500 l (liczy kod, nie placówka).
        "Oferta": [("woda_butelkowana", 6000, 1500, 0, "l", None, "08:00", None, "odbiór własny")],
    },
    "budowlana-polna": {
        "Stany": [("prad_z_sieci", "NIE", None, "07:30")],
        "Zapasy": [("ON", 80, "l", None, None, "NIE", "07:30")],
        # Agregat 30 kW tylko do 16:00, potem firma go potrzebuje.
        "Oferta": [
            ("agregat", 1, 0, 0, "szt", 30, "08:00", "16:00", "z operatorem, zwrot do 16:00"),
            ("ON", 80, 0, 0, "l", None, "08:00", None, "w kanistrach"),
        ],
    },
    "gosp-brzozowa": {
        "Stany": [("prad_z_sieci", "NIE", None, "07:30")],
        "Pojazdy": [
            ("BECZ-1", "beczkowoz", 5000, "l", "08:30", None, "gosp-brzozowa"),
            ("CIAG-1", "ciagnik", 0, None, "08:30", None, "gosp-brzozowa"),
        ],
        "Potrzeby": [("ON", 50, "l", None, "18:00", "ciągnik do beczkowozu, dopłaty ARiMR w toku", "07:30")],
    },
}

SHEET_COLUMNS = {"Stany": STANY_COLUMNS, "Zapasy": ZAPASY_COLUMNS, "Oferta": OFERTA_COLUMNS,
                 "Potrzeby": POTRZEBY_COLUMNS, "Pojazdy": POJAZDY_COLUMNS}
TIME_COLUMNS = {"czas_pomiaru", "dostepne_od", "dostepne_do", "termin", "dostepny_od", "dostepny_do"}


def _times(columns: list[str], row: tuple, at: Day) -> tuple:
    """Kolumny czasu "HH:MM" → datetime na dniu demo (DPS meldował w nocy, ale też tego dnia: 01:15)."""
    return tuple(at(v) if c in TIME_COLUMNS and isinstance(v, str) else v for c, v in zip(columns, row))


def _klienci(rng: random.Random) -> list[tuple]:
    firmy = ["Przykładowy Transport Leśna sp. z o.o.", "Fikcyjna Piekarnia Kłos s.c.", "Demo Autobusy Gminne"]
    return [(f, "000" + "".join(str(rng.randint(0, 9)) for _ in range(7)), rng.randint(10, 40)) for f in firmy]


def build_card(node: str, at: Day, rng: random.Random) -> Workbook:
    wb = Workbook()
    for i, (sheet, rows) in enumerate(CARDS[node].items()):
        cols = SHEET_COLUMNS[sheet]
        _sheet(wb, sheet, cols, [_times(cols, r, at) for r in rows], first=i == 0)
    if node.startswith("stacja"):
        _sheet(wb, "Klienci", ["firma", "nip", "rabat_gr_l"], _klienci(rng))
    return wb


def blank_card(node: str) -> Workbook:
    """Karta do ręcznego wypełnienia: zostają arkusze, nagłówki, nazwa wiersza i jednostka."""
    wb = Workbook()
    for i, (sheet, rows) in enumerate(CARDS[node].items()):
        cols = SHEET_COLUMNS[sheet]
        keep = {0} | {j for j, c in enumerate(cols) if c in ("jednostka", "jm")}
        _sheet(wb, sheet, cols, [tuple(v if j in keep else None for j, v in enumerate(r)) for r in rows], first=i == 0)
    return wb


def _single(sheet: str, columns: list[str], rows: list[tuple], at: Day) -> Workbook:
    wb = Workbook()
    _sheet(wb, sheet, columns, [_times(columns, r, at) for r in rows], first=True)
    return wb


def demo_now(day: date = DEMO_DAY) -> datetime:
    h, m = map(int, NOW_HHMM.split(":"))
    return datetime.combine(day, time(h, m))


def workbooks(teraz: datetime | None = None) -> dict[Path, Workbook]:
    """Wszystkie pliki v2; `teraz` (naiwne, czas lokalny) domyślnie DEMO_DAY 08:15."""
    at, rng = Day(teraz or demo_now()), random.Random(SEED)
    books = {
        BASE / "placowki.xlsx": _single("Placowki", PLACOWKI_COLUMNS, PLACOWKI, at),
        BASE / "zaleznosci.xlsx": _single("Zaleznosci", ZALEZNOSCI_COLUMNS, ZALEZNOSCI, at),
        BASE / "drogi.xlsx": _single("Drogi", DROGI_COLUMNS, DROGI, at),
        BASE / "agregaty.xlsx": _single("Agregaty", AGREGATY_COLUMNS, [r + ("07:30",) for r in AGREGATY], at),
        BASE / "meldunki.xlsx": _single("Meldunki", MELDUNKI_COLUMNS, [_meldunek(r, at) for r in MELDUNKI], at),
        BASE / "sluzby.xlsx": _single("Sluzby", SLUZBY_COLUMNS, SLUZBY, at),
    }
    for node in FACILITIES:
        books[BASE / "placowki" / f"{node}.xlsx"] = build_card(node, at, rng)
    return books


def _meldunek(row: tuple, at: Day) -> tuple:
    """Wartości czasu w meldunku (wyjazd, powrót kuriera) też na dniu demo."""
    pole, wartosc = row[5], row[6]
    if pole in ("wyjazd", "powrot") and isinstance(wartosc, str):
        row = row[:6] + (at(wartosc),) + row[7:]
    return row


def generate(out_dir: Path = REPO, teraz: datetime | None = None) -> list[Path]:
    written = []
    for rel, wb in workbooks(teraz).items():
        save_deterministic(wb, out_dir / rel)
        written.append(out_dir / rel)
    return written


def generate_only(out_dir: Path, only: str, teraz: datetime | None = None, blank: bool = False) -> list[Path]:
    """Jedna karta placówki albo `gmina` (pliki sztabu), płasko w `out_dir`: na pendrive albo na laptop placówki."""
    if blank:
        books = {Path(f"{only}.xlsx"): blank_card(only)}
    else:
        rels = ([BASE / f"{n}.xlsx" for n in GMINA_FILES] if only == "gmina"
                else [BASE / "placowki" / f"{only}.xlsx"])
        books = {Path(rel.name): wb for rel, wb in workbooks(teraz).items() if rel in rels}
    written = []
    for name, wb in books.items():
        save_deterministic(wb, out_dir / name)
        written.append(out_dir / name)
    return written


GMINA_FILES = ("placowki", "zaleznosci", "drogi", "agregaty", "meldunki", "sluzby")


def main(argv: list[str] | None = None) -> list[Path]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None, help="katalog (domyślnie korzeń repo, z --tylko: bieżący)")
    when = parser.add_mutually_exclusive_group()
    when.add_argument("--dzien", type=date.fromisoformat, default=DEMO_DAY, help="dzień demo (RRRR-MM-DD)")
    when.add_argument("--teraz", action="store_true", help="godziny od bieżącej chwili (test na żywo)")
    parser.add_argument("--tylko", choices=(*FACILITIES, "gmina"), help="tylko ta karta albo pliki gminy, płasko")
    parser.add_argument("--pusta", action="store_true", help="karta do wypełnienia (wymaga --tylko <placówka>)")
    args = parser.parse_args(argv)
    if args.pusta and args.tylko in (None, "gmina"):
        parser.error("--pusta wymaga --tylko <placówka>")
    teraz = datetime.now().replace(second=0, microsecond=0) if args.teraz else demo_now(args.dzien)
    if args.tylko:
        written = generate_only(args.out or Path.cwd(), args.tylko, teraz, args.pusta)
    else:
        written = generate(args.out or REPO, teraz)
    for path in written:
        print(path)
    return written


if __name__ == "__main__":
    main()
