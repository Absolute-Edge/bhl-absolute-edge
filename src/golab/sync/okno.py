"""Okno na żywo dla pitchu: przeglądarka pokazuje kartę placówki, tok agenta i zgodę operatora. Tylko 127.0.0.1."""

from __future__ import annotations

import copy
import json
import logging
import re
import threading
from collections.abc import Sequence
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import openpyxl
from openpyxl.utils import get_column_letter

from golab.acp.base import Approval
from golab.acp.plan import ALLOW, REJECT, Step
from golab.schemas import FacilityProfile
from golab.sync.api import _origin_dozwolony

log = logging.getLogger(__name__)
_HTML = Path(__file__).with_name("okno.html").read_text(encoding="utf-8")
_MAX_BODY = 1024
_MAX_WIERSZE = 200
_MAX_KOLUMN = 26
_KONCOWE_FAZY = ("zgoda", "zapisano", "odmowa", "koniec")
_ZAKRES = re.compile(r"([A-Za-z]+)(\d+)(?::[A-Za-z]+(\d+))?")


class Decision:
    """Decyzja operatora: pierwsza odpowiedź wygrywa (terminal albo przeglądarka), bezpieczna wątkowo."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._gotowe = threading.Event()
        self._wartosc: str | None = None

    def set(self, value: str) -> bool:
        with self._lock:
            if self._wartosc is not None:
                return False
            self._wartosc = value
        self._gotowe.set()
        return True

    def wait(self, timeout: float | None = None) -> str | None:
        return self._wartosc if self._gotowe.wait(timeout) else None

    @property
    def value(self) -> str | None:
        return self._wartosc


def _teraz() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _klucz(v: Any) -> str:
    # Ta sama forma tekstu do wyświetlania i do dopasowania nazw pól.
    if v is None:
        return ""
    return _tekst(v).strip()


def _tekst(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TAK" if v else "NIE"
    if isinstance(v, datetime):
        return v.strftime("%d.%m %H:%M")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _klasy(nazwa: str, wiersze: Sequence[tuple], profil: FacilityProfile | None) -> list[list[str]]:
    """Klasa komórki: "wy" wychodzi do gminy, "zo" zostaje, "" neutralna. Reguły z profilu, nie z nazw pól."""
    if profil is None:
        return [[""] * len(w) for w in wiersze]
    if "klienci" in nazwa.casefold():  # cały arkusz klientów nigdy nie wychodzi
        return [["zo"] * len(w) for w in wiersze]
    if not wiersze:
        return []
    # never przegrywa z export: pole na obu listach nie wychodzi
    dozwolone = set(profil.export) - set(profil.never)
    if _klucz(wiersze[0][0]).casefold() == "pole":  # arkusz klucz-wartość: wiersz = pole
        return [[""] * len(wiersze[0])] + [["wy" if _klucz(w[0]) in dozwolone else "zo"] * len(w) for w in wiersze[1:]]
    kolumny = [("wy" if _klucz(h) in dozwolone else "zo") if _klucz(h) else "" for h in wiersze[0]]
    return [list(kolumny) for _ in wiersze]


def _arkusze(source: Path, profil: FacilityProfile | None) -> list[dict[str, Any]]:
    wb = openpyxl.load_workbook(source, read_only=False, data_only=True)
    try:
        wynik = []
        for ws in wb.worksheets:
            wiersze = list(ws.iter_rows(min_row=1, max_row=min(ws.max_row, _MAX_WIERSZE),
                                        max_col=min(ws.max_column, _MAX_KOLUMN), values_only=True))
            klasy = _klasy(ws.title, wiersze, profil)
            kolumny = [get_column_letter(i + 1) for i in range(len(wiersze[0]) if wiersze else 0)]
            wynik.append({"nazwa": ws.title, "kolumny": kolumny, "wiersze": [
                {"nr": nr, "komorki": [{"v": _tekst(v), "k": k} for v, k in zip(w, kl)]}
                for nr, (w, kl) in enumerate(zip(wiersze, klasy), start=1)]})
        return wynik
    finally:
        wb.close()


def _zakres(lokator: str) -> tuple[str, int, int] | None:
    arkusz, sep, komorki = lokator.rpartition("!")
    m = _ZAKRES.fullmatch(komorki) if sep else None
    if not arkusz or m is None:
        return None
    od, do = int(m[2]), int(m[3] or m[2])
    return arkusz.strip("'"), min(od, do), max(od, do)


class Okno:
    def __init__(self, node: str, model: str, source: Path, profile: FacilityProfile | None,
                 nazwa: str | None = None) -> None:
        self._lock = threading.Lock()
        self._wezel = node
        self._nazwa = nazwa or node.replace("-", " ").title()
        self._model = model
        self._plik = source.name
        typ = profile.typ if profile else ""
        if typ == "apteka":
            self._zostaje_gdzie = "w aptece"
        elif typ.startswith("stacja"):
            self._zostaje_gdzie = "na stacji"
        else:
            self._zostaje_gdzie = "w placówce"
        self._arkusze = _arkusze(source, profile)
        self._faza = "start"
        self._kroki: list[dict[str, Any]] = []
        self._czasy: dict[int | str, dict[str, str]] = {}
        self._zdarzenia: list[dict[str, Any]] = []
        self._zgoda: dict[str, Any] | None = None
        self._oczekuje: Decision | None = None
        self._zapis: dict[str, Any] | None = None
        self._odpowiedz: str | None = None
        self._czas_s: float | None = None
        self._serwer: ThreadingHTTPServer | None = None

    def start(self, port: int = 0) -> str:
        srv = _Serwer(("127.0.0.1", port), _Handler)
        srv.okno = self
        self._serwer = srv
        threading.Thread(target=srv.serve_forever, daemon=True, name="okno-http").start()
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def stop(self) -> None:
        if self._serwer is not None:
            self._serwer.shutdown()
            self._serwer.server_close()
            self._serwer = None

    def plan(self, steps: list[Step]) -> None:
        now = _teraz()
        with self._lock:
            kroki = []
            for i, s in enumerate(steps):
                slot: int | str = "ostatni" if i == len(steps) - 1 else i  # ostatni krok ma stałe miejsce
                czas = self._czasy.setdefault(slot, {})
                # Godzina od chwili, gdy krok ruszył: „Sprawdzę cytaty” czeka na końcu listy od początku tury.
                if s.status != "pending":
                    czas.setdefault("start", now)
                if s.status == "completed":
                    czas.setdefault("koniec", now)
                kroki.append({"tytul": s.content, "status": s.status, "start": czas.get("start"), "koniec": czas.get("koniec")})
            self._kroki = kroki
            if self._faza not in _KONCOWE_FAZY:
                self._faza = "mysli"

    def events(self, refs: list[tuple[str, str]]) -> None:
        parsed = []
        for ev_id, lokator in refs:
            zakres = _zakres(lokator)
            if zakres is not None:
                arkusz, od, do = zakres
                parsed.append({"ev": "ev:" + ev_id[:8], "arkusz": arkusz, "od": od, "do": do})
        with self._lock:
            self._zdarzenia = parsed

    def ask(self, approval: Approval) -> Decision:
        szczegoly = approval.details
        with self._lock:
            self._zgoda = {"tytul": approval.title, "tresc": approval.text,
                           "wychodzi": [str(x) for x in szczegoly.get("fields", [])],
                           "zostaje": [str(x) for x in szczegoly.get("kept", [])],
                           "podpisany": bool(szczegoly.get("signed")), "zaszyfrowany": bool(szczegoly.get("encrypted")),
                           "decyzja": None}
            self._oczekuje = Decision()
            self._faza = "zgoda"
            return self._oczekuje

    def decided(self, decision: str) -> None:
        with self._lock:
            if self._zgoda is not None:
                self._zgoda["decyzja"] = decision
            if decision != ALLOW:
                self._faza = "odmowa"

    def saved(self, path: Path) -> None:
        bajty = path.stat().st_size
        with self._lock:
            zgoda = self._zgoda or {}
            self._zapis = {"plik": path.name, "bajty": bajty,
                           "podpisany": bool(zgoda.get("podpisany")), "zaszyfrowany": bool(zgoda.get("zaszyfrowany"))}
            self._faza = "zapisano"

    def finished(self, text: str, seconds: float) -> None:
        with self._lock:
            self._odpowiedz = text
            self._czas_s = round(seconds, 1)
            # Tura skończona: żaden krok nie może zostać otwarty na ekranie.
            now = _teraz()
            for k in self._kroki:
                if k["status"] != "completed":
                    k["start"] = k["start"] or now
                    k["status"], k["koniec"] = "completed", k["koniec"] or now
            if self._faza not in ("zapisano", "odmowa"):
                self._faza = "koniec"

    def state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "wezel": self._wezel, "nazwa": self._nazwa, "model": self._model, "plik": self._plik,
                "zostaje_gdzie": self._zostaje_gdzie,
                "arkusze": self._arkusze,  # niezmienne po __init__, więc bez kopiowania
                "zdarzenia": copy.deepcopy(self._zdarzenia), "faza": self._faza,
                "kroki": copy.deepcopy(self._kroki), "zgoda": copy.deepcopy(self._zgoda),
                "zapis": copy.deepcopy(self._zapis), "odpowiedz": self._odpowiedz, "czas_s": self._czas_s,
            }

    def _rozstrzygnij(self, decyzja: str) -> bool:
        with self._lock:
            return self._oczekuje is not None and self._oczekuje.set(decyzja)


class _Blad(Exception):
    def __init__(self, status: int, komunikat: str) -> None:
        super().__init__(komunikat)
        self.status = status
        self.komunikat = komunikat


class _Serwer(ThreadingHTTPServer):
    daemon_threads = True


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass  # konsola ma zostać czysta podczas pokazu

    def do_GET(self) -> None:
        self._obsluz(self._get)

    def do_POST(self) -> None:
        self._obsluz(self._post)

    def _obsluz(self, trasa) -> None:
        try:
            # Ochrona przed DNS rebinding, jak w api.py.
            if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
                raise _Blad(403, "Nagłówek Host musi być 127.0.0.1 albo localhost.")
            origin = self.headers.get("Origin")
            if origin is not None and not _origin_dozwolony(origin):
                raise _Blad(403, "Origin spoza listy dozwolonych.")
            trasa()
        except _Blad as exc:
            self._json(exc.status, {"blad": exc.komunikat})
        except Exception:
            log.exception("błąd żądania okna")
            self._json(500, {"blad": "Błąd serwera."})

    def _get(self) -> None:
        sciezka = urlsplit(self.path).path
        if sciezka == "/":
            # "<" z karty albo z modelu mógłby zamknąć <script>, więc w JSON-ie idzie jako \u003c.
            stan = json.dumps(self.server.okno.state(), ensure_ascii=False, default=str).replace("<", "\\u003c")
            self._wyslij(200, _HTML.replace("/*STAN*/null", stan, 1).encode("utf-8"), "text/html; charset=utf-8")
        elif sciezka == "/stan":
            self._json(200, self.server.okno.state())
        else:
            raise _Blad(404, "Nie ma takiego adresu.")

    def _post(self) -> None:
        if urlsplit(self.path).path != "/zgoda":
            raise _Blad(404, "Nie ma takiego adresu.")
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise _Blad(415, "Oczekiwano Content-Type: application/json.")
        try:
            n = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            n = -1
        if n < 0:
            raise _Blad(400, "Brak poprawnego nagłówka Content-Length.")
        if n > _MAX_BODY:
            raise _Blad(413, f"Body ma {n} B, limit to {_MAX_BODY} B.")
        try:
            dane = json.loads(self.rfile.read(n))
        except ValueError:
            raise _Blad(400, "Body nie jest poprawnym JSON-em.") from None
        decyzja = dane.get("decyzja") if isinstance(dane, dict) else None
        if decyzja not in (ALLOW, REJECT):
            raise _Blad(400, 'Pole "decyzja" to "allow" albo "reject".')
        if not self.server.okno._rozstrzygnij(decyzja):
            raise _Blad(409, "Brak oczekującej zgody albo już rozstrzygnięta.")
        self._json(200, {"ok": True, "decyzja": decyzja})

    def _wyslij(self, status: int, body: bytes, typ: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: Any) -> None:
        self._wyslij(status, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                     "application/json; charset=utf-8")
