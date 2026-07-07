"""CI Scientists Live — media storage helpers (DOCS 04 §3, 05 §5).

In-call audio chunks are appended to the shared ``live_media`` volume (cheapest
durable append); slides/thumbs/final-audio live in the MinIO ``pharma-ci-live``
bucket. This module owns the key layout, the chunk-file paths, the perceptual-hash
near-dup test, and a lazily-constructed S3 client (so importing this module never
touches MinIO — the client is built on first real use, and tests can monkeypatch
``_s3``).

MinIO stays bound to 127.0.0.1 and is NEVER exposed via the tunnel — slides are
served only through the authed ``/live/media`` proxy (01-audit §1, 05 §5).
"""
from __future__ import annotations

from pathlib import Path

from app.config import settings

# ── MinIO key layout (bucket pharma-ci-live) ────────────────────────────────
def slide_key(event_id: str, session_id: str, idx: int) -> str:
    return f"live/{event_id}/{session_id}/slides/{idx:05d}.jpg"


def thumb_key(event_id: str, session_id: str, idx: int) -> str:
    return f"live/{event_id}/{session_id}/thumbs/{idx:05d}.jpg"


def audio_key(event_id: str, session_id: str) -> str:
    return f"live/{event_id}/{session_id}/audio.webm"


def artifact_snapshot_key(event_id: str, version: int) -> str:
    return f"live/{event_id}/artifact-v{version}.json"


def event_id_from_key(key: str) -> str | None:
    """Parse the event id out of a live media key: live/{event}/{session}/…"""
    parts = key.split("/")
    if len(parts) >= 2 and parts[0] == "live":
        return parts[1]
    return None


# ── in-call chunk files on the shared volume ────────────────────────────────
def chunk_dir(event_id: str, session_id: str) -> Path:
    return Path(settings.live_media_dir) / str(event_id) / str(session_id) / "chunks"


def chunk_path(event_id: str, session_id: str, seq: int) -> Path:
    return chunk_dir(event_id, session_id) / f"{seq}.webm"


def write_chunk(event_id: str, session_id: str, seq: int, data: bytes) -> Path:
    d = chunk_dir(event_id, session_id)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{seq}.webm"
    p.write_bytes(data)
    return p


# ── perceptual-hash near-dup test (server-authoritative guard, 05 §2 / 06 §3) ─
def hamming(a: str, b: str) -> int:
    """Hamming distance between two hex-encoded perceptual hashes. Returns a
    large number if either is unparseable (treat as 'different')."""
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except (ValueError, TypeError):
        return 999


def is_near_duplicate(phash: str, recent: list[str], threshold: int = 4) -> bool:
    """True if ``phash`` is within ``threshold`` of any recent slide hash."""
    return any(hamming(phash, h) <= threshold for h in recent if h)


# ── lazily-constructed S3 client (importable without touching MinIO) ─────────
_client = None


def _s3():
    global _client
    if _client is None:
        from storage.s3_client import S3Client
        _client = S3Client()
    return _client


def put_object(key: str, body: bytes, content_type: str) -> str:
    return _s3().put_live_object(key, body, content_type)


def get_object(key: str) -> tuple[bytes, str]:
    return _s3().get_live_object(key)
