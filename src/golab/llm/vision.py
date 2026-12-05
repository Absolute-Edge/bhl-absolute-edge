"""Odczyt zdjęcia zeszytu agregatu lokalnym modelem wizyjnym; rachunki i walidację robi kod (`ingest/photo.py`).

Uruchomienie ręczne: `uv run python -m golab.llm.vision data/dps/zeszyt_agregatu/kartka1.png`.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from golab.llm.client import DEFAULT_MODEL, LLM, OllamaLLM

DEFAULT_VISION_MODEL = DEFAULT_MODEL  # qwen3.5:4b widzi obrazy, więc nie trzymamy drugiego modelu w RAM

NOTEBOOK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["agregat_id", "wiersze"],
    "properties": {
        "agregat_id": {"type": ["string", "null"]},
        "wiersze": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["data", "godzina", "paliwo_litry", "wpisal", "pewnosc"],
                "properties": {
                    "data": {"type": ["string", "null"]},
                    "godzina": {"type": ["string", "null"]},
                    "paliwo_litry": {"type": ["number", "null"]},
                    "wpisal": {"type": ["string", "null"]},
                    "pewnosc": {"type": ["number", "null"]},
                },
            },
        },
    },
}

PROMPT = (
    "Przepisz tabelę z tego zdjęcia zeszytu agregatu. agregat_id to identyfikator z nagłówka (np. AGR-DPS). "
    "Jeden wiersz tabeli = jeden element `wiersze`, pomiń puste wiersze. "
    "data w formacie RRRR-MM-DD, godzina HH:MM, paliwo_litry jako liczba (przecinek dziesiętny zamień na kropkę; "
    "gdy liczba jest przekreślona i obok poprawiona, weź poprawioną). "
    "Pole nieczytelne, zamazane albo puste = null, nigdy nie zgaduj. "
    "pewnosc: od 0 do 1, jak pewny jest odczyt wiersza."
)


def vision_llm() -> OllamaLLM:
    return OllamaLLM(model=os.environ.get("GOLAB_VISION_MODEL", DEFAULT_VISION_MODEL))


def read_image(path: str | Path, schema: dict[str, Any] = NOTEBOOK_SCHEMA, llm: LLM | None = None) -> dict[str, Any]:
    """Zwraca odczyt jako dict; niepoprawny JSON to `{}`, więc `ingest_photo` odrzuci zdjęcie bez zapisu."""
    message = {"role": "user", "content": PROMPT, "images": [Path(path).read_bytes()]}
    reply = (llm or vision_llm()).chat([message], format=schema)
    try:
        result = json.loads(reply.content)
    except json.JSONDecodeError:
        return {}
    return result if isinstance(result, dict) else {}


if __name__ == "__main__":
    for file in sys.argv[1:]:
        started = time.perf_counter()
        odczyt = read_image(file)
        seconds = round(time.perf_counter() - started, 1)
        print(json.dumps({"file": file, "seconds": seconds, "odczyt": odczyt}, ensure_ascii=False))
