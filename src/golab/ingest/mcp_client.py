"""Minimalny klient MCP (Model Context Protocol) po stdio: agent placówki woła narzędzia z systemu klienta (#249).

Bez nowych zależności: JSON-RPC 2.0, jedna wiadomość na linię (transport stdio ze specyfikacji MCP).
Obsługujemy tylko to, czego potrzebuje agent: `initialize`, `tools/list`, `tools/call`.
Każdy odczyt trafia do dziennika jako wpis ze źródłem `mcp:<serwer>`, więc odpowiedź modelu ma cytat [ev:…].
Temat `odczyt_systemu` nie jest na białej liście żadnego profilu, więc odczyt zostaje na placówce.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, create_model

from golab.schemas import EventType, Source, ToolResult

PROTOCOL_VERSION = "2025-06-18"
SUBJECT = "odczyt_systemu"
_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool}


class McpError(RuntimeError):
    pass


class McpClient:
    """`with McpClient(["python", "-m", "serwer"]) as c: c.call_tool("nazwa", {...})`."""

    def __init__(self, command: list[str], timeout: float = 30.0) -> None:
        self.command, self.timeout = command, timeout
        self.proc: subprocess.Popen | None = None
        self.server_name = ""
        self._next_id = 0

    def __enter__(self) -> McpClient:
        self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                     encoding="utf-8")
        info = self._request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                            "clientInfo": {"name": "golab", "version": "0.1"}})
        self.server_name = info.get("serverInfo", {}).get("name", "")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def __exit__(self, *exc: object) -> None:
        if self.proc is not None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc.stdout.close()
            self.proc = None

    def list_tools(self) -> list[dict[str, Any]]:
        return self._request("tools/list", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        out = self._request("tools/call", {"name": name, "arguments": arguments})
        if out.get("isError"):
            raise McpError(f"{self.server_name}/{name}: {_text(out)}")
        return out

    def _send(self, msg: dict[str, Any]) -> None:
        if self.proc is None or self.proc.poll() is not None:
            raise McpError(f"serwer MCP {' '.join(self.command)} nie działa")
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        self._send({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        while line := self.proc.stdout.readline():
            msg = json.loads(line)
            if msg.get("id") != self._next_id:
                continue  # powiadomienia serwera pomijamy
            if "error" in msg:
                raise McpError(f"{method}: {msg['error'].get('message')}")
            return msg.get("result", {})
        raise McpError(f"serwer MCP zamknął połączenie przy {method}")


def _text(out: dict[str, Any]) -> str:
    return "\n".join(c.get("text", "") for c in out.get("content", []) if c.get("type") == "text")


def mcp_tool_result(store, server: str, tool: str, arguments: dict[str, Any], out: dict[str, Any],
                    author: str) -> ToolResult:
    """Wynik `tools/call` jako wpis w dzienniku placówki i ToolResult z cytatem dla modelu."""
    data = out.get("structuredContent") or {"tekst": _text(out)}
    locator = f"{tool} {json.dumps(arguments, ensure_ascii=False, sort_keys=True)}"
    ev = store.new_event(EventType.status, SUBJECT, {"serwer": server, "narzedzie": tool, **data},
                         Source(file=f"mcp:{server}", locator=locator), author)
    return ToolResult(summary=f"{_text(out)} [ev:{ev.id[:8]}] (system klienta {server} przez MCP)", data=data,
                      event_ids=[ev.id])


def discover(command: list[str]) -> list[dict[str, Any]]:
    """Narzędzia serwera MCP (nazwa, opis, inputSchema) z jego nazwą w kluczu `server`."""
    with McpClient(command) as client:
        return [{**t, "server": client.server_name} for t in client.list_tools()]


def input_model(spec: dict[str, Any]) -> type[BaseModel]:
    """Model Pydantic z `inputSchema` narzędzia MCP: proste typy, wszystkie pola opcjonalne."""
    props = (spec.get("inputSchema") or {}).get("properties") or {}
    fields = {k: (_TYPES.get(v.get("type"), Any) | None, Field(None, description=v.get("description")))
              for k, v in props.items()}
    return create_model(f"Mcp_{spec['name']}", __config__=ConfigDict(extra="forbid"), **fields)


def call_once(command: list[str], tool: str, arguments: dict[str, Any], store, author: str) -> ToolResult:
    """Jedno wywołanie: start serwera, `tools/call`, wpis w dzienniku. Proces nie wisi między turami."""
    with McpClient(command) as client:
        out = client.call_tool(tool, arguments)
        return mcp_tool_result(store, client.server_name, tool, arguments, out, author)
