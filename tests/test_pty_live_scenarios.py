"""Opt-in live PTY scenarios (real pseudo-TTY; no network)."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from ocean import pty_harness

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "pty_chat_repl_crew.yaml"
SAMPLE_REPO_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "sample_repo"


def _live_pty_wanted() -> bool:
    if os.getenv("OCEAN_LIVE_HARNESS", "").strip() != "1":
        return False
    return sys.stdin.isatty() or os.getenv("OCEAN_FORCE_LIVE_PTY", "").strip() == "1"


@pytest.mark.skipif(sys.platform == "win32", reason="PTY harness targets POSIX")
def test_load_pty_scenario_yaml_expands_python() -> None:
    data = pty_harness.load_pty_scenario_yaml(FIXTURE)
    assert isinstance(data["command"], list)
    assert data["command"][0] == sys.executable


@pytest.mark.live_pty
@pytest.mark.skipif(sys.platform == "win32", reason="PTY harness targets POSIX")
@pytest.mark.skipif(not _live_pty_wanted(), reason="set OCEAN_LIVE_HARNESS=1 on a TTY (or OCEAN_FORCE_LIVE_PTY=1)")
def test_live_yaml_chat_repl_crew_skill_discovery() -> None:
    r = pty_harness.run_under_pty_scenario_file(
        FIXTURE,
        cwd=REPO_ROOT,
        env={**dict(**__import__("os").environ), "OCEAN_TEST": "1"},
        total_timeout_s=120.0,
    )
    plain = pty_harness.strip_ansi(r.output)
    assert "Skill discovery" in plain, pty_harness.tail_plain(r.output)
    assert not r.timed_out, pty_harness.tail_plain(r.output)


@pytest.mark.skipif(sys.platform == "win32", reason="PTY harness targets POSIX")
def test_chat_repl_improve_existing_repo(tmp_path: Path) -> None:
    """Chat-driven PTY: user tells Ocean what to improve in an existing Python repo.

    Simulates the real workflow — user opens chat-repl inside their project, sets a
    product vision via ``prd:``, then asks Ocean to plan it.  The full round-trip
    (PRD → plan → exit) must complete without timing out or hitting an LLM.
    """
    # Materialize an isolated copy so the test never mutates the fixture.
    repo = tmp_path / "calc-project"
    shutil.copytree(SAMPLE_REPO_FIXTURE, repo)

    py = sys.executable
    r = pty_harness.run_under_pty_scripted(
        [py, "-m", "ocean", "chat-repl"],
        steps=[
            # Wait for the REPL prompt, then pitch the improvement goal.
            (r"ocean>", "prd: add type hints, docstrings, and a unit test for every function in calc.py"),
            # PRD is saved locally; now ask Ocean to analyse the repo and plan.
            (r"PRD updated", "plan"),
            # Plan is generated locally (no LLM when OCEAN_ALLOW_QUESTIONS=0 + OCEAN_TEST=1).
            (r"Plan ready", "exit"),
        ],
        cwd=repo,
        env={
            **os.environ,
            "OCEAN_TEST": "1",
            "OCEAN_ALLOW_QUESTIONS": "0",
            "OCEAN_DISABLE_WORKSPACE": "1",
            "TERM": "dumb",
            "COLUMNS": "120",
            "LINES": "40",
        },
        total_timeout_s=90.0,
    )
    plain = pty_harness.strip_ansi(r.output)
    assert "PRD updated" in plain, pty_harness.tail_plain(r.output)
    assert "Plan ready" in plain, pty_harness.tail_plain(r.output)
    assert not r.timed_out, pty_harness.tail_plain(r.output)


@pytest.mark.skipif(sys.platform == "win32", reason="PTY harness targets POSIX")
def test_bare_ocean_chat_gets_first_turn_before_background_loop(tmp_path: Path) -> None:
    """Bare ``ocean`` must be conversational before the interval worker speaks.

    This covers the real default path: no ``--no-loop`` and no shortcut command.
    The loop is allowed to exist, but it should wait for the next interval instead
    of dumping proposal output before the user gets a useful reply.
    """
    repo = tmp_path / "calc-project"
    shutil.copytree(SAMPLE_REPO_FIXTURE, repo)

    py = sys.executable
    r = pty_harness.run_under_pty_scripted(
        [py, "-m", "ocean"],
        steps=[
            (r"what are we building today", "hi there"),
            (r"No reasoning CLI is configured", "exit"),
        ],
        cwd=repo,
        env={
            **os.environ,
            "OCEAN_TEST": "1",
            "OCEAN_TEST_AUTONOMY": "1",
            "OCEAN_ALLOW_QUESTIONS": "0",
            "OCEAN_DISABLE_WORKSPACE": "1",
            "OCEAN_CHAT_ADVISOR_AUTO": "0",
            "OCEAN_SKIP_BACKEND_PROMPT": "1",
            "OCEAN_SKIP_MODEL_PROMPT": "1",
            "OCEAN_SKIP_REPO_PROMPT": "1",
            "OCEAN_TOKEN_BUDGET_PER_HOUR": "1",
            "TERM": "dumb",
            "COLUMNS": "120",
            "LINES": "40",
        },
        total_timeout_s=30.0,
    )
    plain = pty_harness.strip_ansi(r.output)
    assert "hi there" in plain, pty_harness.tail_plain(r.output)
    assert "No reasoning CLI is configured" in plain, pty_harness.tail_plain(r.output)
    assert "next build round" not in plain, pty_harness.tail_plain(r.output)
    assert "autonomous loop starting" not in plain, pty_harness.tail_plain(r.output)
    assert "round 1" not in plain.lower(), pty_harness.tail_plain(r.output)
    assert not r.timed_out, pty_harness.tail_plain(r.output)


@pytest.mark.skipif(sys.platform == "win32", reason="PTY harness targets POSIX")
def test_ocean_loop_one_round(tmp_path: Path) -> None:
    """ocean loop --max-rounds 1 runs one autonomous round and exits cleanly.

    No LLM required: OCEAN_TEST=1 skips codegen dispatch but still runs
    run_round() (proposals, peer analysis, synthesis, board write) and
    writes .ocean/chat.jsonl.
    """
    repo = tmp_path / "calc-project"
    shutil.copytree(SAMPLE_REPO_FIXTURE, repo)
    (repo / "docs").mkdir(exist_ok=True)
    (repo / "docs" / "prd.md").write_text("Add type hints and unit tests to calc.py\n")

    py = sys.executable
    r = pty_harness.run_under_pty(
        [py, "-m", "ocean", "loop", "--max-rounds", "1"],
        cwd=repo,
        env={
            **os.environ,
            "OCEAN_TEST": "1",
            "OCEAN_DISABLE_WORKSPACE": "1",
            "TERM": "dumb",
            "COLUMNS": "120",
            "LINES": "40",
        },
        timeout_s=60.0,
    )
    plain = pty_harness.strip_ansi(r.output)
    assert "round 1" in plain.lower() or "#1 [" in plain, pty_harness.tail_plain(r.output)
    assert not r.timed_out, pty_harness.tail_plain(r.output)
    # Proposal board written
    assert (repo / "docs" / "proposals" / "board.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="PTY harness targets POSIX")
def test_chat_repl_round_flow(tmp_path: Path) -> None:
    """Chat-driven PTY: user sets PRD, plans, then runs a proposal round.

    Exercises the full loop: PRD → plan → round → ranked queue visible in feed.
    All 5 personas submit proposals, Ocean ranks by user-value/effort, and the
    summary appears in the chat without hitting any LLM.
    """
    repo = tmp_path / "calc-project"
    shutil.copytree(SAMPLE_REPO_FIXTURE, repo)

    py = sys.executable
    r = pty_harness.run_under_pty_scripted(
        [py, "-m", "ocean", "chat-repl"],
        steps=[
            (r"ocean>", "prd: add type hints and unit tests to calc.py"),
            (r"PRD updated", "plan"),
            (r"Plan ready", "round"),
            # Ranked queue header "#1 [<Persona>]" must appear before exit
            (r"#1 \[", "exit"),
        ],
        cwd=repo,
        env={
            **os.environ,
            "OCEAN_TEST": "1",
            "OCEAN_ALLOW_QUESTIONS": "0",
            "OCEAN_DISABLE_WORKSPACE": "1",
            "TERM": "dumb",
            "COLUMNS": "120",
            "LINES": "40",
        },
        total_timeout_s=90.0,
    )
    plain = pty_harness.strip_ansi(r.output)
    assert "#1 [" in plain, pty_harness.tail_plain(r.output)
    assert "Round" in plain, pty_harness.tail_plain(r.output)
    assert not r.timed_out, pty_harness.tail_plain(r.output)
    # Proposal board persisted into the isolated repo copy
    assert (repo / "docs" / "proposals" / "board.json").exists()
