"""Lokalne API dla dashboardu (P1): tylko 127.0.0.1, bez sieci zewnętrznej. Uruchomienie: `golab serve`.

Host musi być 127.0.0.1 albo localhost, Origin (jeśli jest) http://localhost|127.0.0.1 albo „null”; inaczej 403.

GET /api/snapshot → 200 jak `golab status --json`, plus "wersja" (liczba zdarzeń w dzienniku),
  "zasoby" [{"id": "AGR-P3", "node": "wodociag"}] (węzeł-zasób grafu → placówka) i
  "meta" {"operator", "ostatni_import": {"czas", "nadawca", "plik"} | null, "ostatnia_kopia": {"czas", "gdzie"} | null}.
GET /api/ewidencja → {"wydania": issue_ledger().data, "paliwo": fuel_ledger().data} (wyjazdy, dostawy, w terenie, tankowania).
GET /api/skrzynka?n=100 (1–500) → {"entries": [{"id", "ts", "node", "session", "kind", "name", "payload"}]}, od najnowszych.
GET /api/pakiety → {"importy": [{"od", "plik", "pakiet", "utworzony", "zaimportowano", "zdarzen", "dodane", "duplikaty",
  "podpisany", "event_id"}]}, od najnowszych.
GET /api/placowka?do=gmina → podgląd eksportu węzła placówki (nic nie zapisuje): {"node", "do", "oferta_zostaje": [...],
  "zdarzenia": [{"id", "subject", "plik", "miejsce", "wychodzi": {pole: wartość}, "zostaje": [pole]}]}; 400 bez profilu.
GET /api/zdarzenia?n=200 (1–1000)&typ=plan&temat=droga&wezel=gmina (filtry opcjonalne) → {"razem": liczba pasujących,
  "zdarzenia": [{"id", "node", "seq", "ts", "type", "subject", "value", "source": {"file", "locator"}, "author",
  "podpisany", "skad": {"kategoria", "kto", "jak", "podpisany", "przyniosl", "plik", "wiarygodnosc"}}]}, od najnowszych;
  400 zły typ albo n.
GET /api/sprzet → {"teraz", "sprzet": [{"id", "co", "moc_kw", "ladownosc", "ilosc", "jm", "wlasciciel", "nazwa_wlasciciela",
  "kategoria", "dostepny", "dostepny_od", "dostepny_do", "zajety_w_planie", "gdzie", "skad", "zrodla"}], "podsumowanie"}.
POST /api/import, octet-stream (surowy .golab, opcjonalnie ?plik=nazwa.golab) albo json {"path": "var/outbox/x.golab"}
  → 200 {"plik": "x.golab", "dodane": 3, "duplikaty": 0, "podpisany": true, "od": "stacja-orlik"}
  → 400 {"blad": "...", "odrzucony": true} (baza nietknięta)
POST /api/zapytaj, json {"pytanie": "Ile paliwa ma stacja?"} (1–2000 znaków)
  → 200 {"odpowiedz": "**Wniosek:** ...", "zweryfikowana": true,
         "cytaty": [{"id": "276c154d...", "plik": "data/stacja_orlik/stany.xlsx", "miejsce": "Stany!A2", "wezel": "stacja-orlik"}],
         "zrodla": ["ev:276c154d"] (skróty jak w tekście, w kolejności cytowania),
         "narzedzia": [{"nazwa": "facilities_status", "tytul": "Sprawdzam stan placówek", "argumenty": {...}, "czas_ms": 12,
                        "blad": null}],
         "walidacja": {"zweryfikowana": true, "problemy": []}, "wpis": null}
  API nie zatwierdza niczego: okno zgody zamyka się bez decyzji, nic nie jest wykonywane.
  „Wyjaśnij” (#191): json {"ev": "276c154d"} (pełne id, skrót ≥ 8 znaków albo "ev:276c154d"), "pytanie" wtedy opcjonalne;
  pytanie „Wyjaśnij wpis ev:276c154d” działa tak samo. Asystent dostaje wynik explain_event (wpis i jego pochodzenie),
  a odpowiedź ma dodatkowo "wpis": {"id", "ev": "ev:276c154d", "pochodzenie": {"kategoria", "kto", "jak", "podpisany",
  "przyniosl", "plik", "wiarygodnosc", "opis"}} ("opis" to pochodzenie słowami, złożone przez kod).
  → 400 zły format ev, nieznany ev, skrót pasujący do kilku wpisów, węzeł bez explain_event.

Błędy: 400 zły JSON / brak pola / odrzucony pakiet, 403 obcy Host lub Origin, 404 nieznany adres,
411 brak Content-Length, 413 za duży body, 415 zły Content-Type, 500 błąd serwera, 503 model niedostępny (ollama serve).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import tempfile
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from golab.acp.base import ToolError
from golab.acp.explain import EV_REF, find_event
from golab.acp.loop import CANCELLED, run_turn
from golab.acp.provenance import Provenance
from golab.acp.tools import ToolContext, operator_name, tools_for
from golab.audit.blackbox import BlackBox, audit_log
from golab.events.backup import backup_dir, list_backups
from golab.events.ledger import fuel_ledger
from golab.events.origin import Origins, equipment, origin_of
from golab.events.store import EventStore
from golab.events.wydania import issue_ledger
from golab.llm.client import LLMUnavailable, llm_from_env
from golab.planning.stock import stock_rows
from golab.schemas import EventType
from golab.profiles import filter_for_export, load_profiles
from golab.sync.bundle import MAX_BUNDLE_BYTES, BundleError, apply_bundle, offer_kept, open_bundle, preview_export
from golab.sync.crypto import KEYS_DIR, load_trusted
from golab.sync.status import load_snapshot

log = logging.getLogger("golab.sync.api")

PORT = 8765
HOST = "127.0.0.1"
MAX_JSON = 64 * 1024
PYTANIE_MAX = 2000
SKRZYNKA_MAX = 500
ZDARZENIA_MAX = 1000
_ORIGIN = re.compile(r"http://(localhost|127\.0\.0\.1)(:\d+)?")
# Przycisk „Wyjaśnij” w UI wysyła do czatu właśnie to zdanie (common.js, explain).
_EXPLAIN = re.compile(r"wyjaśnij\s+wpis\s+\[?ev:([0-9a-f]{8,64})\b", re.I)
EXPLAIN_QUESTION = "Wyjaśnij wpis [ev:{ev}]: co to znaczy, skąd to wiemy i na ile to pewne, co z tego wynika dla gminy."


class _HttpError(Exception):
    def __init__(self, status: int, komunikat: str) -> None:
        super().__init__(komunikat)
        self.status, self.komunikat = status, komunikat


class _ApiEmitter:
    """API nie ma okna dla operatora: zgoda zamyka się bez decyzji, więc nic nie jest wykonywane."""

    def tool_started(self, *_) -> None: pass

    def tool_finished(self, *_) -> None: pass

    def request_permission(self, *_) -> str:
        return CANCELLED


def _zasoby(store, snap: dict, now: datetime) -> list[dict]:
    """Węzeł-zasób grafu → placówka. Agregaty i zapasy wprost z danych, resztę (P3, SUW-1) od sąsiada-zasobu w grafie."""
    placowki = {p["id"] for p in snap["placowki"]}
    krawedzie = [(d["od"], d["do"]) for d in snap["zaleznosci"]]
    graf = {x for k in krawedzie for x in k} - placowki
    znane = {r["zasob"]: r["node"] for r in stock_rows(store, now)[0] if r["rodzaj"] != "agregat"}
    znane |= {e.value["id"]: e.value["node"] for e in store.all(subject="agregat") if e.value.get("id") and e.value.get("node")}
    out = {z: znane[z] for z in graf if znane.get(z) in placowki}
    zmiana = True
    while zmiana:  # sąsiad placówki (SIEC → apteka) nie dziedziczy: tylko sąsiad-zasób przekazuje właściciela
        zmiana = False
        for a, b in krawedzie + [(b, a) for a, b in krawedzie]:  # najpierw od zasilającego, potem od zasilanego
            if b in graf and b not in out and a in out:
                out[b], zmiana = out[a], True
    return [{"id": z, "node": out[z]} for z in sorted(out)]


def _meta(store) -> dict:
    importy = [e.value for e in store.all(subject="import_pakietu")]
    imp = max(importy, key=lambda v: v.get("zaimportowano") or "", default=None)
    gdzie = backup_dir(store)
    kopie = list_backups(store.node, gdzie)
    return {
        "operator": operator_name(),
        "ostatni_import": imp and {"czas": imp.get("zaimportowano"), "nadawca": imp.get("od"), "plik": imp.get("plik")},
        "ostatnia_kopia": {"czas": datetime.fromtimestamp(kopie[-1].stat().st_mtime, UTC).isoformat(), "gdzie": str(gdzie)}
        if kopie else None,
    }


def _pakiety(store) -> dict:
    importy = [{**e.value, "event_id": e.id} for e in store.all(subject="import_pakietu")]
    return {"importy": sorted(importy, key=lambda v: v.get("zaimportowano") or "", reverse=True)}


def _zdarzenia(store, n: int, typ: str, temat: str, wezel: str) -> dict:
    """Surowy dziennik (zakładka „Baza danych”), od najnowszych. Filtry idą do zapytania SQL w EventStore.all."""
    if typ and typ not in {t.value for t in EventType}:
        raise _HttpError(400, f'Nieznany typ "{typ}". Dozwolone: {", ".join(t.value for t in EventType)}.')
    events = store.all(type=typ or None, subject=temat or None, node=wezel or None)
    events.sort(key=lambda e: (e.ts, e.seq), reverse=True)
    ctx = Origins(store)  # jeden kontekst na żądanie, nie na zdarzenie
    rows = [{**e.model_dump(mode="json", exclude={"sig"}), "podpisany": e.sig is not None,
             "skad": origin_of(store, e, ctx)} for e in events[:n]]
    return {"razem": len(events), "zdarzenia": rows}


def _sprzet(store, now: datetime) -> dict:
    r = equipment(store, now)
    return {**r.data, "podsumowanie": r.summary}


def _placowka(store, do: str, now: datetime) -> dict:
    """Co placówka wyśle (biała lista profilu) i co zostaje u niej. Ten sam filtr co przy eksporcie, nic nie zapisuje."""
    profile = load_profiles().get(store.node)
    if profile is None:
        raise _HttpError(400, f"Węzeł {store.node} nie ma profilu placówki, więc niczego nie eksportuje.")
    zdarzenia = []
    for e in store.all(node=profile.node):
        f = filter_for_export(e, profile, now=now)
        wychodzi = {k: v for k, v in f.value.items() if not k.startswith("_")} if f else {}
        zostaje = [k for k in e.value if not k.startswith("_") and k not in wychodzi]
        zdarzenia.append({"id": e.id, "subject": e.subject, "plik": e.source.file, "miejsce": e.source.locator,
                          "wychodzi": wychodzi, "zostaje": zostaje})
    bundle = preview_export(store, profile, do, now=now)
    return {"node": store.node, "do": do, "zdarzenia": zdarzenia, "oferta_zostaje": offer_kept(store, bundle, now)}


def _origin_dozwolony(origin: str | None) -> bool:
    return origin is not None and (origin == "null" or _ORIGIN.fullmatch(origin) is not None)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        log.info("%s " + format, self.address_string(), *args)

    def do_GET(self) -> None:
        self._run(self._get)

    def do_POST(self) -> None:
        self._run(self._post)

    def do_OPTIONS(self) -> None:
        cors = (("Access-Control-Allow-Methods", "GET, POST, OPTIONS"), ("Access-Control-Allow-Headers", "Content-Type"), ("Access-Control-Max-Age", "600"))
        self._run(lambda: self._send(204, None, cors))

    def _run(self, route) -> None:
        try:
            # Ochrona przed DNS rebinding: Host musi wskazywać na nasz adres, nie na dowolną domenę.
            if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
                raise _HttpError(403, "Nagłówek Host musi być 127.0.0.1 albo localhost.")
            origin = self.headers.get("Origin")
            if origin is not None and not _origin_dozwolony(origin):
                raise _HttpError(403, "Origin spoza listy dozwolonych.")
            route()
        except _HttpError as exc:
            self._send(exc.status, {"blad": exc.komunikat})
        except Exception as exc:
            log.exception("błąd żądania %s %s", self.command, self.path)
            self._send(500, {"blad": f"Błąd serwera: {type(exc).__name__}: {exc}"})

    def _send(self, status: int, obj: object = None, extra: tuple[tuple[str, str], ...] = ()) -> None:
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        origin = self.headers.get("Origin")
        if _origin_dozwolony(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        for name, value in extra:
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _path(self) -> str:
        return urlsplit(self.path).path

    def _ctype(self) -> str:
        return self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()

    def _body(self, max_bytes: int) -> bytes:
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            n = -1
        if n < 0:
            raise _HttpError(411, "Brak poprawnego nagłówka Content-Length.")
        if n > max_bytes:  # body nie jest czytane, więc duże żądanie nie trafia do pamięci
            raise _HttpError(413, f"Body ma {n} B, limit to {max_bytes} B.")
        return self.rfile.read(n)

    def _json_body(self) -> dict:
        if self._ctype() != "application/json":
            raise _HttpError(415, "Oczekiwano Content-Type: application/json.")
        try:
            obj = json.loads(self._body(MAX_JSON))
        except ValueError:  # JSONDecodeError i UnicodeDecodeError
            raise _HttpError(400, "Niepoprawny JSON.") from None
        if not isinstance(obj, dict):
            raise _HttpError(400, "Oczekiwano obiektu JSON.")
        return obj

    def _query(self, name: str, default: str) -> str:
        return parse_qs(urlsplit(self.path).query).get(name, [default])[0].strip()

    def _get(self) -> None:
        path = self._path()
        if path not in ("/api/snapshot", "/api/ewidencja", "/api/skrzynka", "/api/pakiety", "/api/placowka", "/api/zdarzenia",
                        "/api/sprzet"):
            raise _HttpError(404, "Nie ma takiego adresu.")
        srv = self.server
        if path == "/api/skrzynka":
            n = self._query("n", "100")
            if not n.isdigit() or not 1 <= int(n) <= SKRZYNKA_MAX:
                raise _HttpError(400, f'"n" musi być liczbą 1–{SKRZYNKA_MAX}.')
            box = BlackBox(srv.db, srv.node)
            try:
                self._send(200, {"entries": audit_log(box, int(n)).data["entries"]})
            finally:
                box.close()
            return
        if path == "/api/zdarzenia":
            n = self._query("n", "200")
            if not n.isdigit() or not 1 <= int(n) <= ZDARZENIA_MAX:
                raise _HttpError(400, f'"n" musi być liczbą 1–{ZDARZENIA_MAX}.')
        store = EventStore(srv.db, srv.node)  # sqlite wiąże połączenie z wątkiem, więc osobno na każde żądanie
        try:
            now = datetime.now().astimezone()
            if path == "/api/ewidencja":
                self._send(200, {"wydania": issue_ledger(store).data, "paliwo": fuel_ledger(store).data})
            elif path == "/api/zdarzenia":
                self._send(200, _zdarzenia(store, int(self._query("n", "200")), self._query("typ", ""),
                                           self._query("temat", ""), self._query("wezel", "")))
            elif path == "/api/pakiety":
                self._send(200, _pakiety(store))
            elif path == "/api/sprzet":
                self._send(200, _sprzet(store, now))
            elif path == "/api/placowka":
                self._send(200, _placowka(store, self._query("do", "gmina") or "gmina", now))
            else:
                snap = load_snapshot(store, now)
                # Dziennik jest tylko dopisywany, więc ta liczba rośnie przy każdej zmianie stanu.
                self._send(200, {**snap, "wersja": len(store.all()), "zasoby": _zasoby(store, snap, now), "meta": _meta(store)})
        finally:
            store.close()

    def _post(self) -> None:
        if self._path() == "/api/import":
            self._import()
        elif self._path() == "/api/zapytaj":
            self._zapytaj()
        else:
            raise _HttpError(404, "Nie ma takiego adresu.")

    def _import(self) -> None:
        ctype = self._ctype()
        if ctype == "application/octet-stream":
            with tempfile.TemporaryDirectory() as tmp:
                nazwa = Path(parse_qs(urlsplit(self.path).query).get("plik", [""])[0].strip()).name
                if nazwa in ("", ".", ".."):  # ".." wyprowadziłoby zapis poza katalog tymczasowy
                    nazwa = "pakiet.golab"
                path = Path(tmp) / nazwa
                path.write_bytes(self._body(MAX_BUNDLE_BYTES))
                self._import_file(path)
        elif ctype == "application/json":
            wskazany = self._json_body().get("path")
            if not isinstance(wskazany, str) or not wskazany.strip():
                raise _HttpError(400, '"path" musi być niepustym tekstem.')
            self._import_file(Path(wskazany))
        else:
            raise _HttpError(415, "Oczekiwano application/octet-stream albo application/json.")

    def _import_file(self, path: Path) -> None:
        # W funkcji: golab.sync.cli importuje ten moduł (cykl importów).
        from golab.sync.cli import _node_keys

        srv = self.server
        store = None
        try:
            keys = _node_keys(srv.node, srv.keys_dir)
            trusted = load_trusted(Path(srv.keys_dir) / "trusted.json")
            store = EventStore(srv.db, srv.node)
            bundle, sender = open_bundle(path, store.node, keys=keys, trusted=trusted)  # nic nie zapisuje
            r = apply_bundle(store, bundle, sender, path.name)
        except (BundleError, OSError) as exc:
            self._send(400, {"blad": str(exc), "odrzucony": True})
            return
        finally:
            if store is not None:
                store.close()
        self._send(200, {"plik": path.name, "dodane": r.added, "duplikaty": r.duplicates,
                         "podpisany": sender is not None, "od": bundle.from_node})

    def _zapytaj(self) -> None:
        body = self._json_body()
        pytanie, ev_ref = body.get("pytanie"), body.get("ev")
        if ev_ref is not None and (not isinstance(ev_ref, str) or EV_REF.fullmatch(ev_ref.strip()) is None):
            raise _HttpError(400, '"ev" musi być id wpisu: co najmniej 8 znaków 0-9a-f, np. "276c154d" albo "ev:276c154d".')
        if pytanie is None and ev_ref is not None:
            pytanie = ""
        elif not isinstance(pytanie, str) or not 0 < len(pytanie.strip()) <= PYTANIE_MAX:
            raise _HttpError(400, f'"pytanie" musi być tekstem o długości 1–{PYTANIE_MAX} znaków.')
        pytanie = pytanie.strip()
        if ev_ref is None and (m := _EXPLAIN.search(pytanie)):
            ev_ref = m.group(1)
        srv = self.server
        tools = tools_for(srv.node)
        if ev_ref is not None and "explain_event" not in tools:
            raise _HttpError(400, f"Wyjaśnianie wpisów działa w węźle gminy, a ten serwer to węzeł {srv.node}.")
        store = EventStore(srv.db, srv.node)
        box = BlackBox(srv.db, srv.node)
        try:
            forced, wpis = None, None
            if ev_ref is not None:
                try:
                    ev = find_event(store, ev_ref)
                except ToolError as exc:
                    raise _HttpError(400, str(exc)) from None
                short = ev.id[:8]
                prov = Provenance(store)
                wpis = {"id": ev.id, "ev": f"ev:{ev.id[:8]}", "pochodzenie": {**prov.origin(ev), "opis": prov.words(ev)}}
                # Skrót w tytule kroku i w pytaniu, chyba że pasuje do kilku wpisów.
                ref = short if sum(e.id.startswith(short) for e in store.all()) == 1 else ev.id
                forced = ("explain_event", {"ref": ref})
                if short not in pytanie:
                    pytanie = f"{pytanie} (wpis [ev:{short}])" if pytanie else EXPLAIN_QUESTION.format(ev=short)
            try:
                if srv.llm is None:  # leniwie, żeby serwer startował bez Ollamy
                    srv.llm = llm_from_env()
                ctx = ToolContext(store=store, node=srv.node, root=srv.root, operator="dashboard", box=box)
                turn = run_turn(srv.llm, tools, ctx, box, "api-" + uuid.uuid4().hex[:8], [], pytanie, _ApiEmitter(),
                                forced=forced)
            except LLMUnavailable as exc:
                raise _HttpError(503, f"Model językowy niedostępny: {str(exc).rstrip('.')}. Sprawdź też golab doctor.") from exc
            cytaty = []
            for eid in turn.cited_ids:
                ev = store.get(eid)  # przed zamknięciem store
                if ev is not None:
                    cytaty.append({"id": ev.id, "plik": ev.source.file, "miejsce": ev.source.locator, "wezel": ev.node})
        finally:
            box.close()
            store.close()
        self._send(200, {
            "odpowiedz": turn.text, "zweryfikowana": turn.verified, "cytaty": cytaty,
            "zrodla": [f"ev:{eid[:8]}" for eid in turn.cited_ids],
            "narzedzia": [{"nazwa": c.name, "tytul": c.title, "argumenty": c.args, "czas_ms": c.ms, "blad": c.error}
                          for c in turn.calls],
            "walidacja": {"zweryfikowana": turn.verified, "problemy": turn.problems},
            "wpis": wpis,
        })


def make_server(db, node: str, *, port: int = PORT, keys_dir: str = KEYS_DIR, llm=None, root=None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((HOST, port), _Handler)
    server.daemon_threads = True  # zawieszony klient nie blokuje zamknięcia serwera
    server.db = Path(db)
    server.node = node
    server.keys_dir = keys_dir
    server.root = Path(root) if root else Path.cwd()
    server.llm = llm
    return server


def serve(args: argparse.Namespace) -> int:
    server = make_server(args.db, args.node, port=args.port, keys_dir=args.keys_dir)
    print(f"GołąbAI API: http://{HOST}:{server.server_address[1]} (węzeł {args.node}, baza {args.db}). Ctrl+C kończy.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    return 0
