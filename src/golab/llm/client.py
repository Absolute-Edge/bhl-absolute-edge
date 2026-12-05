"""Klient LLM: Ollama na localhoście albo odtwarzany skrypt odpowiedzi (testy bez modelu)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

DEFAULT_MODEL = "qwen3.5:4b"
DEFAULT_HOST = "http://localhost:11434"
DEFAULT_TIMEOUT = 300.0

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
# Ollama zgłasza tak niepoprawny JSON w wywołaniu narzędzia (HTTP 500), np. „error parsing tool call: raw=…”.
_BAD_OUTPUT = re.compile(r"pars(e|ing)", re.I)


class LLMUnavailable(RuntimeError):
    pass


class LLMTimeout(LLMUnavailable):
    pass


class LLMBadOutput(LLMUnavailable):
    """Ollama nie umiała odczytać odpowiedzi modelu, zwykle wywołania narzędzia z niepoprawnym JSON-em."""


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class Reply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLM(Protocol):
    model: str

    def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, format: dict[str, Any] | None = None
    ) -> Reply: ...


class OllamaLLM:
    def __init__(self, model: str | None = None, host: str | None = None, timeout: float | None = None) -> None:
        import ollama

        self.model = model or os.environ.get("GOLAB_MODEL", DEFAULT_MODEL)
        self.host = host or os.environ.get("OLLAMA_HOST", DEFAULT_HOST)
        self.timeout = timeout or float(os.environ.get("GOLAB_LLM_TIMEOUT", DEFAULT_TIMEOUT))
        self._client = ollama.Client(host=self.host, timeout=self.timeout)

    def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, format: dict[str, Any] | None = None
    ) -> Reply:
        import httpx
        import ollama

        try:
            resp = self._client.chat(
                model=self.model,
                messages=messages,
                tools=tools or None,
                format=format,
                think=False,
                options={"temperature": 0},
            )
        except (httpx.ConnectError, ConnectionError) as exc:
            raise LLMUnavailable(f"Ollama nie odpowiada pod {self.host}. Uruchom `ollama serve`.") from exc
        except httpx.TimeoutException as exc:
            raise LLMTimeout(
                f"Model {self.model} nie odpowiedział w {self.timeout:g} s. Zadaj krótsze pytanie albo zacznij nową rozmowę; "
                "na wolnym sprzęcie zwiększ GOLAB_LLM_TIMEOUT."
            ) from exc
        except ollama.ResponseError as exc:
            if exc.status_code == 404:
                raise LLMUnavailable(f"Brak modelu {self.model} w Ollamie. Pobierz go: `ollama pull {self.model}`.") from exc
            if _BAD_OUTPUT.search(exc.error or ""):
                raise LLMBadOutput(f"Model {self.model} zwrócił wywołanie narzędzia, którego nie da się odczytać: {exc.error}") from exc
            raise LLMUnavailable(f"Ollama zwróciła błąd: {exc.error}") from exc
        msg = resp.message
        calls = [ToolCall(name=c.function.name, arguments=dict(c.function.arguments or {})) for c in msg.tool_calls or []]
        return Reply(content=_THINK.sub("", msg.content or "").strip(), tool_calls=calls)


class ScriptedLLM:
    """Zwraca kolejne odpowiedzi z listy; po jej końcu powtarza ostatnią."""

    model = "scripted"

    def __init__(self, replies: list[Reply]) -> None:
        if not replies:
            raise ValueError("Skrypt LLM nie może być pusty")
        self._replies = list(replies)
        self.requests: list[list[dict[str, Any]]] = []

    @classmethod
    def from_file(cls, path: str | Path) -> ScriptedLLM:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            [
                Reply(content=r.get("content", ""), tool_calls=[ToolCall(c["name"], c.get("arguments", {})) for c in r.get("tool_calls", [])])
                for r in raw
            ]
        )

    def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, format: dict[str, Any] | None = None
    ) -> Reply:
        self.requests.append(list(messages))
        return self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]


def llm_from_env() -> LLM:
    # Ścieżka do skryptu odpowiedzi pozwala testować serwer ACP po stdio bez Ollamy.
    script = os.environ.get("GOLAB_LLM_SCRIPT")
    return ScriptedLLM.from_file(script) if script else OllamaLLM()
