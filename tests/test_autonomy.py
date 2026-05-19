"""Autonomy schedule parsing and persistence."""

from pathlib import Path

from ocean.core.autonomy import (
    get_interval_seconds,
    load_autonomy,
    parse_schedule_arg,
    save_autonomy,
    set_interval_seconds,
)


def test_parse_schedule_arg():
    assert parse_schedule_arg("300") == 300
    assert parse_schedule_arg("10m") == 600
    assert parse_schedule_arg("1h") == 3600
    assert parse_schedule_arg("bad") is None


def test_autonomy_prefs_roundtrip(tmp_path: Path):
    set_interval_seconds(120, tmp_path)
    assert get_interval_seconds(tmp_path) == 120
    save_autonomy({"paused": True}, tmp_path)
    assert load_autonomy(tmp_path).get("paused") is True
