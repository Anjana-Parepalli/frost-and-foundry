"""Run metadata and non-overwriting result files for benchmarks/results/."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def run_metadata() -> dict:
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_revision": _git("rev-parse", "HEAD"),
        "git_dirty": _git("status", "--porcelain") != "",
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
    }


def to_jsonable(value):
    if is_dataclass(value) and not isinstance(value, type):
        # Not dataclasses.asdict: it deep-copies, which fails on MappingProxyType.
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Enum):
        return value.name
    if isinstance(value, dict) or hasattr(value, "items"):
        return {(k.name if isinstance(k, Enum) else str(k)): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    return value


def write_result(name: str, payload: dict) -> Path:
    """Write ``payload`` to a new timestamped JSON file; never overwrites."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS_DIR / f"{name}-{stamp}.json"
    n = 1
    while path.exists():
        path = RESULTS_DIR / f"{name}-{stamp}-{n}.json"
        n += 1
    path.write_text(json.dumps(to_jsonable(payload), indent=1) + "\n")
    return path
