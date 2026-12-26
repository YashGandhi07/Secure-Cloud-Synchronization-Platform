"""File contents: a folder in development, Azure Blob Storage in the cloud (through the VM's identity, no key).

Encrypted here as well, bound to the object's name, so a copied disk or container is unreadable and objects can't be
swapped. Where devices encrypt, this wraps what is already ciphertext."""
import base64
import os
import secrets
from pathlib import Path

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import azure
from .config import settings


def _key() -> AESGCM:
    return AESGCM(base64.b64decode(settings().data_key))


def _head() -> dict:
    return {"Authorization": f"Bearer {azure.token('https://storage.azure.com/')}", "x-ms-version": "2023-11-03"}


def put(name, data: bytes) -> None:
    nonce = secrets.token_bytes(12)
    sealed, store = nonce + _key().encrypt(nonce, data, str(name).encode()), settings().object_store
    if store.startswith("https://"):
        httpx.put(f"{store}/{name}", content=sealed, headers={**_head(), "x-ms-blob-type": "BlockBlob"}, timeout=60).raise_for_status()
        return
    path, partial = Path(store, str(name)), Path(store, f".{name}")
    with open(os.open(partial, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "wb") as f:
        f.write(sealed)
        f.flush()
        os.fsync(f.fileno())
    partial.rename(path)


def get(name) -> bytes:
    store = settings().object_store
    if store.startswith("https://"):
        r = httpx.get(f"{store}/{name}", headers=_head(), timeout=60)
        r.raise_for_status()
        sealed = r.content
    else:
        sealed = Path(store, str(name)).read_bytes()
    return _key().decrypt(sealed[:12], sealed[12:], str(name).encode())


def delete(store: str, name) -> None:
    if store.startswith("https://"):
        r = httpx.delete(f"{store}/{name}", headers=_head(), timeout=60)
        if r.status_code != 404:
            r.raise_for_status()
    else:
        Path(store, str(name)).unlink(missing_ok=True)
