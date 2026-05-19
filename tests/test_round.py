"""Unit tests for ocean/core/round.py — fast, local, no LLM."""

from __future__ import annotations

from pathlib import Path

import pytest

from ocean.core.round import (
    Proposal,
    ResearchContext,
    RoundResult,
    _draft_proposal_heuristic_for,
    _gather_research,
    _peer_revise_heuristic,
    _synthesize,
    run_round,
    round_summary,
)
from ocean.core.scheduler import ProjectState


# ── helpers ───────────────────────────────────────────────────────────────────

def _empty_state(**kwargs) -> ProjectState:
    defaults = dict(
        has_prd=False,
        prd_snippet="",
        has_project_json=False,
        workspace_files=[],
        has_tests=False,
        has_html=False,
        has_ci=False,
        last_task_title="",
    )
    defaults.update(kwargs)
    return ProjectState(**defaults)


# ── proposal drafting ─────────────────────────────────────────────────────────

def test_draft_proposals_all_personas_no_state():
    """Every persona returns a valid Proposal even with a bare-minimum project state."""
    state = _empty_state()
    for persona in ("Moroni", "Q", "Edna", "Mario", "Tony"):
        p = _draft_proposal_heuristic_for(persona, state)
        assert isinstance(p, Proposal)
        assert p.persona == persona
        assert p.title
        assert p.effort in {"XS", "S", "M", "L", "XL"}
        assert p.acceptance


def test_moroni_prioritises_vision_when_no_prd():
    state = _empty_state()
    p = _draft_proposal_heuristic_for("Moroni", state)
    assert "vision" in p.title.lower() or "prd" in p.title.lower() or "roadmap" in p.title.lower()


def test_q_prioritises_tests_when_workspace_has_files():
    state = _empty_state(workspace_files=["app.py", "models.py"], has_prd=True)
    p = _draft_proposal_heuristic_for("Q", state)
    assert "test" in p.title.lower()


def test_edna_flags_html_for_accessibility():
    state = _empty_state(workspace_files=["index.html", "app.py"])
    p = _draft_proposal_heuristic_for("Edna", state)
    assert "accessib" in p.title.lower() or "ui" in p.title.lower()


def test_mario_adds_ci_when_missing():
    state = _empty_state(workspace_files=["app.py"], has_ci=False)
    p = _draft_proposal_heuristic_for("Mario", state)
    assert "ci" in p.title.lower() or "deploy" in p.title.lower() or "pipeline" in p.title.lower()


def test_tony_stress_tests_when_workspace_exists():
    state = _empty_state(workspace_files=["main.py"])
    p = _draft_proposal_heuristic_for("Tony", state)
    assert "test" in p.title.lower() or "stress" in p.title.lower() or "telemetry" in p.title.lower()


# ── peer revision ─────────────────────────────────────────────────────────────

def _make_proposal(persona: str, *, title: str = "Do something", effort: str = "S", scope: str = "src/") -> Proposal:
    return Proposal(
        persona=persona,
        title=title,
        rationale="test",
        user_value="test",
        effort=effort,
        scope=scope,
        acceptance="done",
        risks="none",
        why_now="now",
    )


def test_peer_revision_splits_xl_to_m():
    own = _make_proposal("Q", effort="XL", title="Rewrite everything")
    peers = [_make_proposal("Mario"), _make_proposal("Edna")]
    revised = _peer_revise_heuristic("Q", own, peers)
    assert revised is not None
    assert revised.effort == "M"
    assert "phase 1" in revised.title


def test_peer_revision_no_change_when_s_effort_no_overlap():
    own = _make_proposal("Q", effort="S", scope="tests/unit/")
    peers = [
        _make_proposal("Mario", scope=".github/workflows/"),
        _make_proposal("Edna", scope="workspace/index.html"),
    ]
    revised = _peer_revise_heuristic("Q", own, peers)
    assert revised is None


def test_peer_revision_tightens_scope_on_high_overlap():
    own = _make_proposal("Q", scope="tests/ pytest coverage assertions")
    # Two peers also mention tests/pytest heavily
    peers = [
        _make_proposal("Tony", scope="tests/ pytest stress coverage"),
        _make_proposal("Mario", scope="tests/ pytest ci coverage"),
    ]
    revised = _peer_revise_heuristic("Q", own, peers)
    assert revised is not None
    assert "narrowed" in revised.scope


# ── synthesis ordering ────────────────────────────────────────────────────────

def test_synthesis_produces_ranked_list():
    proposals = {
        "Moroni": _make_proposal("Moroni", title="Define vision and PRD for users"),
        "Q": _make_proposal("Q", title="Write tests for workspace output"),
        "Edna": _make_proposal("Edna", title="Accessibility audit"),
        "Mario": _make_proposal("Mario", title="Wire CI/CD pipeline"),
        "Tony": _make_proposal("Tony", title="Stress-test and hunt edge cases"),
    }
    ranked, notes = _synthesize(proposals)
    assert len(ranked) == 5
    assert notes
    # All proposals appear exactly once
    personas_ranked = [p.persona for p in ranked]
    assert sorted(personas_ranked) == sorted(proposals.keys())


def test_synthesis_notes_mention_top_persona():
    proposals = {
        "Moroni": _make_proposal("Moroni", title="Define vision for users onboarding setup"),
        "Q": _make_proposal("Q", title="Minor cleanup"),
    }
    _, notes = _synthesize(proposals)
    assert "Moroni" in notes or "Q" in notes


def test_synthesis_prioritizes_failing_test_repair():
    proposals = {
        "Q": _make_proposal("Q", title="Strengthen test coverage and contract assertions"),
        "Tony": _make_proposal("Tony", title="Fix failing tests before next build"),
        "Mario": _make_proposal("Mario", title="Wire CI/CD pipeline"),
    }
    ranked, _notes = _synthesize(proposals)
    assert ranked[0].persona == "Tony"


# ── full round ────────────────────────────────────────────────────────────────

def test_run_round_produces_result(tmp_path: Path):
    result = run_round(tmp_path)
    assert isinstance(result, RoundResult)
    assert len(result.proposals) == 5
    assert len(result.ranked_queue) == 5
    assert result.round_id
    assert result.synthesis_notes
    assert not result.executed


def test_run_round_writes_board(tmp_path: Path):
    run_round(tmp_path)
    board = tmp_path / "docs" / "proposals" / "board.json"
    assert board.exists()


def test_run_round_archives_proposals(tmp_path: Path):
    result = run_round(tmp_path)
    archive = tmp_path / "docs" / "proposals" / "archive"
    assert archive.exists()
    assert result.archived_label is not None
    assert (archive / result.archived_label).is_dir()


def test_run_round_ranked_queue_is_ordered(tmp_path: Path):
    result = run_round(tmp_path)
    # Verify ranked_queue contains valid Proposals
    for p in result.ranked_queue:
        assert isinstance(p, Proposal)
        assert p.persona in ("Moroni", "Q", "Edna", "Mario", "Tony")


def test_round_summary_contains_ranking(tmp_path: Path):
    result = run_round(tmp_path)
    summary = round_summary(result)
    assert "#1 [" in summary
    assert "#5 [" in summary
    assert result.round_id in summary


# ── Phase 2 research ──────────────────────────────────────────────────────────

def _empty_research(**kwargs) -> ResearchContext:
    defaults = dict(recent_feedback=[], recent_commits=[], last_test_status="unknown")
    defaults.update(kwargs)
    return ResearchContext(**defaults)


def test_gather_research_empty_repo(tmp_path: Path):
    """_gather_research never crashes on a bare directory."""
    research = _gather_research(tmp_path)
    assert isinstance(research, ResearchContext)
    assert research.recent_feedback == []
    assert research.recent_commits == []
    assert research.last_test_status == "unknown"


def test_gather_research_reads_feedback(tmp_path: Path):
    """Only the last 3 FEEDBACK.md sections are returned."""
    feedback = tmp_path / "FEEDBACK.md"
    feedback.write_text(
        "## One\nfirst\n## Two\nsecond\n## Three\nthird\n## Four\nfourth\n## Five\nfifth\n",
        encoding="utf-8",
    )
    research = _gather_research(tmp_path)
    assert len(research.recent_feedback) == 3
    assert "Five" in research.recent_feedback[-1]


def test_tony_pivots_when_tests_failing():
    """Tony proposes 'Fix failing tests' when last_test_status is 'failed'."""
    state = _empty_state(workspace_files=["main.py"], has_tests=True)
    research = _empty_research(last_test_status="failed")
    p = _draft_proposal_heuristic_for("Tony", state, research)
    assert "fix" in p.title.lower() or "fail" in p.title.lower()
    assert p.effort in {"XS", "S", "M", "L", "XL"}


def test_gather_research_normalizes_error_status_to_failed(tmp_path: Path):
    marker = tmp_path / ".ocean" / "last_verification.json"
    marker.parent.mkdir(parents=True)
    marker.write_text('{"status":"1 error in 0.67s"}\n', encoding="utf-8")

    research = _gather_research(tmp_path)

    assert research.last_test_status == "failed"


def test_q_raises_urgency_on_untested_commits():
    """Q proposes tests when source commits exist but no test commits."""
    state = _empty_state(workspace_files=["app.py"], has_prd=True, has_tests=False)
    research = _empty_research(
        recent_commits=["abc1234 refactor app.py for performance", "def5678 update models.py"],
    )
    p = _draft_proposal_heuristic_for("Q", state, research)
    assert "test" in p.title.lower()
