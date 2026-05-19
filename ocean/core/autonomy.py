"""Autonomy schedule persisted under ``.ocean/autonomy.json``."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..runtime.paths import runtime_root

DEFAULT_INTERVAL_SECONDS = 3600


def autonomy_path(cwd: Path | None = None) -> Path:
    return runtime_root(cwd) / "autonomy.json"


def load_autonomy(cwd: Path | None = None) -> dict[str, Any]:
    p = autonomy_path(cwd)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_autonomy(data: dict[str, Any], cwd: Path | None = None) -> Path:
    p = autonomy_path(cwd)
    p.parent.mkdir(parents=True, exist_ok=True)
    merged = load_autonomy(cwd)
    merged.update(data)
    p.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return p


def get_interval_seconds(cwd: Path | None = None) -> int:
    """Interval from env, ``.ocean/autonomy.json``, then ``docs/ocean_prefs.json``."""
    import os

    from ..backends import load_prefs

    env_raw = (os.getenv("OCEAN_AUTONOMY_INTERVAL") or "").strip()
    if env_raw.isdigit():
        return max(30, int(env_raw))
    auto = load_autonomy(cwd)
    if auto.get("paused"):
        return int(auto.get("interval_seconds") or DEFAULT_INTERVAL_SECONDS)
    raw = auto.get("interval_seconds")
    if isinstance(raw, int) and raw > 0:
        return max(30, raw)
    if isinstance(raw, str) and raw.isdigit():
        return max(30, int(raw))
    prefs = load_prefs(cwd)
    pval = prefs.get("autonomy_interval_seconds")
    if isinstance(pval, int) and pval > 0:
        return max(30, pval)
    if isinstance(pval, str) and str(pval).isdigit():
        return max(30, int(pval))
    return DEFAULT_INTERVAL_SECONDS


def is_paused(cwd: Path | None = None) -> bool:
    return bool(load_autonomy(cwd).get("paused"))


def set_interval_seconds(seconds: int, cwd: Path | None = None) -> None:
    save_autonomy({"interval_seconds": max(30, seconds), "paused": False}, cwd)


def set_paused(paused: bool, cwd: Path | None = None) -> None:
    save_autonomy({"paused": paused}, cwd)


def parse_schedule_arg(arg: str) -> int | None:
    """Parse ``300``, ``10m``, ``1h`` into seconds."""
    s = (arg or "").strip().lower()
    if not s:
        return None
    if s.isdigit():
        return max(30, int(s))
    m = re.match(r"^(\d+)\s*([smh])$", s)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2)
    if unit == "s":
        return max(30, n)
    if unit == "m":
        return max(30, n * 60)
    return max(30, n * 3600)
