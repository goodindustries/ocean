"""Smoke-test the real ``ocean`` console entry (venv), not CliRunner — catches broken imports / mid-module ``app()``."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
OCEAN_BIN = REPO_ROOT / "venv" / "bin" / "ocean"
if sys.platform == "win32":
    OCEAN_BIN = REPO_ROOT / "venv" / "Scripts" / "ocean.exe"


@pytest.mark.skipif(
    not OCEAN_BIN.exists(),
    reason="no venv setuptools script (pip install -e . from repo root)",
)
def test_bare_ocean_executable_runs_hourly_loop_smoke():
    env = os.environ.copy()
    env.update(
        {
            "OCEAN_DISABLE_WORKSPACE": "1",
            "OCEAN_DISABLE_CODEX": "1",
            "OCEAN_SIMPLE_FEED": "1",
            "OCEAN_SKIP_BACKEND_PROMPT": "1",
            "OCEAN_SKIP_REPO_PROMPT": "1",
            "OCEAN_SKIP_MODEL_PROMPT": "1",
            "OCEAN_NO_SELF_UPDATE": "1",
            "OCEAN_TEST": "1",
            "OCEAN_LOOP_MAX_ROUNDS": "1",
            "OCEAN_ALLOW_QUESTIONS": "0",
        }
    )
    r = subprocess.run(
        [str(OCEAN_BIN)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    blob = r.stdout + r.stderr
    assert r.returncode == 0, blob[-6000:]
    assert "autonomous loop starting" in blob
    assert "round 1" in blob.lower()


@pytest.mark.skipif(
    not OCEAN_BIN.exists(),
    reason="no venv setuptools script (pip install -e . from repo root)",
)
def test_ocean_loop_max_rounds_subprocess():
    env = os.environ.copy()
    env.update(
        {
            "OCEAN_DISABLE_WORKSPACE": "1",
            "OCEAN_DISABLE_CODEX": "1",
            "OCEAN_SIMPLE_FEED": "1",
            "OCEAN_SKIP_BACKEND_PROMPT": "1",
            "OCEAN_TEST": "1",
        }
    )
    r = subprocess.run(
        [str(OCEAN_BIN), "loop", "--max-rounds", "1", "--interval", "1"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    blob = r.stdout + r.stderr
    assert r.returncode == 0, blob[-4000:]
    assert "round 1" in blob.lower() or "autonomous loop" in blob.lower()
