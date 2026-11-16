"""Raw API responses are kept (gzip) with a SHA-256 manifest so the database can be rebuilt/verified offline."""
from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime
from pathlib import Path

from .timeutil import ensure_utc, utc_now

MANIFEST_NAME = "manifest.jsonl"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save_raw(raw_dir: Path, site_name: str, slot: datetime, body: bytes, kind: str = "forecast",
             meta: dict | None = None) -> tuple[str, str]:
    """Store body as gzip, append a manifest line. Returns (path relative to raw_dir, sha256 of body).

    `meta` (endpoint, model, received_at_utc, request_url, params, http_status, attempts, code_version, ...)
    is written to the manifest so the database can be rebuilt from the files alone (`irrigation rebuild`)."""
    digest = sha256_hex(body)
    slot = ensure_utc(slot)
    rel = Path(site_name.lower()) / slot.strftime("%Y-%m-%d") / f"{kind}_{slot.strftime('%H%M')}Z_{digest[:12]}.json.gz"
    full = Path(raw_dir) / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    with open(full, "wb") as raw_file:
        # mtime=0 -> byte-identical gzip for identical content (deterministic)
        with gzip.GzipFile(fileobj=raw_file, mode="wb", mtime=0) as gz:
            gz.write(body)
    entry = {
        "path": rel.as_posix(),
        "sha256": digest,
        "bytes": len(body),
        "site": site_name,
        "slot_utc": slot.isoformat(),
        "saved_at_utc": utc_now().isoformat(),
    }
    if meta:
        entry["meta"] = meta
    with open(Path(raw_dir) / MANIFEST_NAME, "a", encoding="utf-8") as manifest:
        manifest.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return rel.as_posix(), digest


def read_raw(raw_dir: Path, rel_path: str) -> bytes:
    with gzip.open(Path(raw_dir) / rel_path, "rb") as fh:
        return fh.read()


def manifest_entries(raw_dir: Path) -> list[dict]:
    path = Path(raw_dir) / MANIFEST_NAME
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
