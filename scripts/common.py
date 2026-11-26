"""Shared helpers: credentials, JSONL logging with secret redaction, timing."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
load_dotenv(ROOT / ".env")

PROJECT_ID = os.environ["MOSS_PROJECT_ID"].strip()
PROJECT_KEY = os.environ["MOSS_PROJECT_KEY"].strip()
BASE_URL = os.environ.get("MOSS_INFERENCE_URL", "https://inference.moss.dev/v1").rstrip("/")
AUTH_HEADER = {"Authorization": f"Bearer {PROJECT_ID}:{PROJECT_KEY}"}

_SECRETS = [s for s in (PROJECT_KEY,) if s]


def redact(obj, _depth: int = 0):
    """Replace any occurrence of the project key in strings, recursively (depth-limited)."""
    if _depth > 60:
        return redact(json.dumps(obj, default=str)[:500] + "...<truncated: nested too deep>")
    if isinstance(obj, str):
        for s in _SECRETS:
            obj = obj.replace(s, "<REDACTED>")
        return obj
    if isinstance(obj, dict):
        return {k: ("<REDACTED>" if str(k).lower() == "authorization" else redact(v, _depth + 1)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, _depth + 1) for v in obj]
    return obj


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class JsonlLog:
    """Append-only JSONL log, one file per script run."""

    def __init__(self, name: str):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = LOGS / f"{name}_{stamp}.jsonl"

    def write(self, record: dict) -> None:
        record = {"ts": now_iso(), **record}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(redact(record), ensure_ascii=False, default=str) + "\n")


def ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)
