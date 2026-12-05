"""Klucze węzła: podpis Ed25519 i szyfrowanie X25519 (PyNaCl) oraz rejestr zaufanych węzłów."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from nacl.public import PrivateKey, PublicKey
from nacl.signing import SigningKey, VerifyKey

__all__ = ["KEYS_DIR", "NodeKeys", "PublicKeys", "generate_keys", "load_keys", "load_public", "load_trusted", "trust"]

KEYS_DIR = "var/keys"  # względem katalogu węzła; jedno miejsce dla CLI, ACP i doctor


@dataclass(frozen=True)
class PublicKeys:
    verify: VerifyKey  # weryfikacja podpisu Ed25519
    box: PublicKey  # szyfrowanie X25519 (SealedBox)

    def to_json(self) -> dict[str, str]:
        return {"verify": bytes(self.verify).hex(), "box": bytes(self.box).hex()}

    @classmethod
    def from_json(cls, d: dict) -> PublicKeys:
        return cls(VerifyKey(bytes.fromhex(d["verify"])), PublicKey(bytes.fromhex(d["box"])))


@dataclass(frozen=True)
class NodeKeys:
    node: str
    signing: SigningKey
    box: PrivateKey

    @property
    def public(self) -> PublicKeys:
        return PublicKeys(self.signing.verify_key, self.box.public_key)


def _check_node(node: str) -> None:
    # Nazwa węzła trafia do nazwy pliku, więc tylko bezpieczne znaki.
    if not re.fullmatch(r"[\w-]+", node):
        raise ValueError(f"Niedozwolona nazwa węzła: {node!r}")


def generate_keys(node: str, keys_dir: str | Path = KEYS_DIR) -> NodeKeys:
    _check_node(node)
    d = Path(keys_dir)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    keys = NodeKeys(node, SigningKey.generate(), PrivateKey.generate())
    # O_EXCL: istniejąca tożsamość węzła nie może być po cichu nadpisana.
    fd = os.open(d / f"{node}.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(
            {"node": node, "sign": bytes(keys.signing).hex(), "box": bytes(keys.box).hex()},
            f,
        )
    (d / f"{node}.pub").write_text(json.dumps(keys.public.to_json()))
    return keys


def load_keys(node: str, keys_dir: str | Path = KEYS_DIR) -> NodeKeys:
    _check_node(node)
    d = json.loads((Path(keys_dir) / f"{node}.key").read_text())
    return NodeKeys(node, SigningKey(bytes.fromhex(d["sign"])), PrivateKey(bytes.fromhex(d["box"])))


def load_public(path: str | Path) -> PublicKeys:
    return PublicKeys.from_json(json.loads(Path(path).read_text()))


def load_trusted(path: str | Path = f"{KEYS_DIR}/trusted.json") -> dict[str, PublicKeys]:
    p = Path(path)
    if not p.exists():
        return {}
    return {node: PublicKeys.from_json(v) for node, v in json.loads(p.read_text()).items()}


def trust(node: str, public: PublicKeys, path: str | Path = f"{KEYS_DIR}/trusted.json") -> None:
    _check_node(node)
    p = Path(path)
    data = json.loads(p.read_text()) if p.exists() else {}
    data[node] = public.to_json()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, sort_keys=True))
