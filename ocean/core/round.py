"""12-phase autonomous product round — replaces the coin economy.

Each round:
  1. Context assembly   — doctrine + build context
  3. Proposal drafting  — each persona produces one structured proposal
  4. Proposal board     — all proposals published (globally readable, locally writable)
  5. Peer analysis      — each persona reads peers (heuristic: detect overlap/conflict)
  6. Self revision      — XL proposals split; overlapping scope tightened
  7. Ocean synthesis    — rank by user_value ÷ cost via existing _score_task heuristic
  8. Build queue        — ordered RoundResult returned to caller

Phases 2 (research), 9 (execution), 10 (verification), 12 (persona memory) are
stubbed here; they run via ocean/runtime/cycle.py or will be added separately.

Design rules (from spec):
  - Equal proposal bandwidth: one proposal per persona per round
  - Priority is the scarce resource, not coins
  - Reputation is informational only (not implemented here yet)
  - Read globally, write locally, synthesize centrally
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.scheduler import ProjectState, load_project_state
from .. import proposal_board as _pb
from ..product_loop import _score_task, bootstrap_doctrine

_PERSONAS = ["Moroni", "Q", "Edna", "Mario", "Tony"]


# ── data types ────────────────────────────────────────────────────────────────

@dataclass
class Proposal:
    persona: str
    title: str
    rationale: str
    user_value: str     # one-sentence statement of user benefit
    effort: str         # XS / S / M / L / XL
    scope: str          # which files / areas change
    acceptance: str     # done-when criteria
    risks: str
    why_now: str


@dataclass
class RoundResult:
    round_id: str
    proposals: dict[str, Proposal]   # persona → submitted proposal
    ranked_queue: list[Proposal]      # sorted highest synthesis score first
    synthesis_notes: str
    executed: bool
    archived_label: str | None


@dataclass
class ResearchContext:
    recent_feedback: list[str]   # last 3 FEEDBACK.md section bodies (by ## heading)
    recent_commits: list[str]    # git log --oneline -10 lines
    last_test_status: str        # "passed" / "failed" / "unknown"


# ── Phase 2: local research ───────────────────────────────────────────────────

def _gather_research(cwd: Path) -> ResearchContext:
    """Gather local evidence — no LLM, no network. Graceful on any failure."""
    feedback = _parse_feedback_sections(cwd / "FEEDBACK.md")[-3:]
    commits = _run_git_lines(cwd, ["log", "--oneline", "-10"])
    test_status = _read_last_test_status(cwd)
    inbox_lines = _inbox_pending_snippets(cwd)
    if inbox_lines:
        feedback = (feedback + ["## Inbox (pending user messages)"] + inbox_lines)[-6:]
    return ResearchContext(
        recent_feedback=feedback,
        recent_commits=commits,
        last_test_status=test_status,
    )


def _inbox_pending_snippets(cwd: Path) -> list[str]:
    try:
        from ..runtime.inbox import list_pending

        rows = list_pending(cwd)
        out: list[str] = []
        for row in rows[:8]:
            text = str(row.get("text") or "").strip()
            if text:
                out.append(f"- {text[:500]}")
        return out
    except Exception:
        return []


def _parse_feedback_sections(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
        sections: list[str] = []
        current: list[str] = []
        for line in text.splitlines():
            if line.startswith("## ") and current:
                sections.append("\n".join(current).strip())
                current = [line]
            else:
                current.append(line)
        if current:
            sections.append("\n".join(current).strip())
        return [s for s in sections if s]
    except Exception:
        return []


def _run_git_lines(cwd: Path, args: list[str]) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=5, check=False
        )
        return [l for l in proc.stdout.splitlines() if l.strip()]
    except Exception:
        return []


def _read_last_test_status(cwd: Path) -> str:
    path = cwd / ".ocean" / "last_verification.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = str(data.get("status", "unknown")).strip()
        lower = raw.lower()
        if any(word in lower for word in (" failed", "failed", " error", "errors", "error in")):
            return "failed"
        if "passed" in lower:
            return "passed"
        if "skipped" in lower:
            return "skipped"
        return raw or "unknown"
    except Exception:
        return "unknown"


# ── per-persona heuristic drafters (Phase 3) ─────────────────────────────────

def _moroni(state: ProjectState, research: ResearchContext) -> Proposal:
    drift_signal = any(
        kw in fb.lower() for fb in research.recent_feedback for kw in ("scope", "drift", "unclear", "too broad")
    )
    if not state.has_prd and not state.has_project_json:
        return Proposal(
            persona="Moroni",
            title="Define vision, PRD, and phased roadmap",
            rationale="No product definition exists — work has no target.",
            user_value="Users get a coherent product with clear goals instead of random features.",
            effort="S",
            scope="VISION.md, AUDIENCE.md, docs/project.json, ROADMAP.md",
            acceptance="VISION.md written, project.json valid, ROADMAP.md has 3 phases",
            risks="Vision may shift after first user feedback",
            why_now="Nothing else should be built without this foundation.",
        )
    if not state.has_project_json:
        return Proposal(
            persona="Moroni",
            title="Synthesize project.json from existing PRD",
            rationale="PRD exists but spec file is missing; agents lack structured context.",
            user_value="Agents can pick the right next task because the spec is machine-readable.",
            effort="XS",
            scope="docs/project.json",
            acceptance="docs/project.json is valid JSON with name, kind, goals, constraints",
            risks="PRD may be underspecified",
            why_now="Blocks every other agent from having structured context.",
        )
    if drift_signal:
        return Proposal(
            persona="Moroni",
            title="Tighten scope — user feedback signals drift",
            rationale=f"Recent feedback mentions scope/drift: {research.recent_feedback[-1][:120]}",
            user_value="Team ships the right thing instead of expanding scope indefinitely.",
            effort="XS",
            scope="ROADMAP.md, TASKS.md",
            acceptance="Current milestone has ≤5 acceptance criteria; out-of-scope items deferred",
            risks="May require saying no to near-term ideas",
            why_now="Scope drift caught early costs far less than refactoring after build.",
        )
    if len(state.workspace_files) > 3:
        return Proposal(
            persona="Moroni",
            title="Reassess roadmap against shipped work",
            rationale=f"{len(state.workspace_files)} files built — check what's done vs planned.",
            user_value="Team focuses on next highest-value milestone instead of drifting.",
            effort="XS",
            scope="ROADMAP.md, DECISIONS.md",
            acceptance="ROADMAP.md reflects current phase status; next milestone is explicit",
            risks="May surface scope creep or missed acceptance criteria",
            why_now="Shipped work has accumulated without a roadmap review.",
        )
    return Proposal(
        persona="Moroni",
        title="Clarify acceptance criteria for current phase",
        rationale="Phase goals are vague; agents can't know when they're done.",
        user_value="Work stops when the user's need is met, not when the agent runs out of ideas.",
        effort="XS",
        scope="ROADMAP.md, TASKS.md",
        acceptance="Current phase has 3–5 concrete, testable acceptance criteria",
        risks="Criteria may be too narrow or too broad",
        why_now="Prevents aimless iteration in the next round.",
    )


def _q(state: ProjectState, research: ResearchContext) -> Proposal:
    # Sharpen: if commits touch source files but no test files → urgent
    py_commits = [c for c in research.recent_commits if ".py" in c]
    test_commits = [c for c in research.recent_commits if "test" in c.lower()]
    untested_commits = py_commits and not test_commits

    if untested_commits and not state.has_tests:
        return Proposal(
            persona="Q",
            title="Write tests — source changed without test coverage",
            rationale=f"{len(py_commits)} source commit(s) with no test commits: {py_commits[0][:80]}",
            user_value="Users trust the software because failures surface before they hit production.",
            effort="S",
            scope="tests/ or workspace/tests/",
            acceptance="pytest -q exits 0; happy path and at least one edge case covered per module",
            risks="Tests may couple to implementation details",
            why_now="Source is moving without a safety net — every commit increases risk.",
        )
    if state.workspace_files and not state.has_tests:
        return Proposal(
            persona="Q",
            title="Write tests for workspace output",
            rationale=f"Files built with no test coverage: {', '.join(state.workspace_files[:4])}.",
            user_value="Users trust the software because failures surface before they hit production.",
            effort="S",
            scope="tests/ or workspace/tests/",
            acceptance="pytest -q exits 0; happy path and at least one edge case covered per module",
            risks="Tests may couple to implementation details",
            why_now="Every unverified build accumulates hidden risk.",
        )
    if not state.has_prd:
        return Proposal(
            persona="Q",
            title="Draft API contracts and data models",
            rationale="No PRD means API boundaries are undefined; integration will break.",
            user_value="Downstream consumers can build against stable contracts.",
            effort="S",
            scope="docs/api.md or openapi.yaml",
            acceptance="All core endpoints have request/response schemas and error codes defined",
            risks="Contracts may need revision after user feedback",
            why_now="Undefined APIs are a tax on every future implementation decision.",
        )
    return Proposal(
        persona="Q",
        title="Strengthen test coverage and contract assertions",
        rationale="Existing tests cover happy paths; edge cases and contract violations are unguarded.",
        user_value="Regressions catch before they reach users.",
        effort="S",
        scope="tests/",
        acceptance="Coverage ≥ 80% on core modules; at least one negative test per endpoint",
        risks="May uncover bugs that require separate remediation",
        why_now="Test debt compounds with each new feature.",
    )


def _edna(state: ProjectState, research: ResearchContext) -> Proposal:
    html_files = [f for f in state.workspace_files if f.endswith(".html")]
    if html_files:
        return Proposal(
            persona="Edna",
            title="Accessibility audit and UI polish",
            rationale=f"HTML in workspace: {html_files[:3]}. WCAG AA compliance unverified.",
            user_value="Users with disabilities can access the product; everyone gets a cleaner UI.",
            effort="S",
            scope=", ".join(html_files[:3]),
            acceptance="axe-core passes; contrast ≥ 4.5:1; focus order is logical; mobile breakpoints work",
            risks="May require layout changes that affect other components",
            why_now="Accessibility is cheapest to fix before the UI stabilises.",
        )
    if state.has_prd and (
        "ui" in state.prd_snippet.lower() or "interface" in state.prd_snippet.lower()
    ):
        return Proposal(
            persona="Edna",
            title="Design component structure and design tokens",
            rationale="PRD mentions a UI but no component hierarchy or token system exists.",
            user_value="Consistent UI shipped faster because the token system handles spacing and colour.",
            effort="M",
            scope="workspace/ui/ or workspace/components/",
            acceptance="Token file defined; 3 core components scaffolded with semantic HTML",
            risks="Design direction may shift after first user test",
            why_now="Component structure is hard to retrofit once the UI grows.",
        )
    if state.workspace_files:
        return Proposal(
            persona="Edna",
            title="Visual consistency pass — apply design tokens",
            rationale="Workspace has files but no design system; visual debt accumulating.",
            user_value="Product looks intentional; users trust it more quickly.",
            effort="XS",
            scope="workspace/ CSS/style files",
            acceptance="Spacing, colour, and type use a shared token set; no magic numbers",
            risks="Minimal — purely additive",
            why_now="Cheapest to do before the UI spreads further.",
        )
    return Proposal(
        persona="Edna",
        title="Draft UX flow and minimal HTML wireframe",
        rationale="No UI exists; users have no mental model of the product.",
        user_value="Users can orient themselves and complete the primary task without help.",
        effort="S",
        scope="workspace/index.html",
        acceptance="Primary user flow is clickable; content hierarchy is visible",
        risks="May be premature if domain model is still changing",
        why_now="A concrete target focuses all other build decisions.",
    )


def _mario(state: ProjectState, research: ResearchContext) -> Proposal:
    if state.workspace_files and not state.has_ci:
        return Proposal(
            persona="Mario",
            title="Wire CI/CD pipeline and deployment stub",
            rationale=f"Built files exist but no CI: {', '.join(state.workspace_files[:4])}.",
            user_value="Users get reliable deploys; contributors get automated feedback on every PR.",
            effort="S",
            scope=".github/workflows/, Makefile or Dockerfile",
            acceptance="CI runs pytest on push; deploy stub runs without error on main",
            risks="CI config varies by target host; may need env secrets",
            why_now="Each manual deploy is a latent outage and a context switch.",
        )
    if state.workspace_files:
        return Proposal(
            persona="Mario",
            title="Add health check endpoint and rollback stub",
            rationale="Deploy exists but has no liveness signal; rollback is manual.",
            user_value="Operators can detect failures in seconds instead of minutes.",
            effort="XS",
            scope="Backend entrypoint + deploy config",
            acceptance="/health returns 200 with version; rollback script runs without error",
            risks="Health check may mask deeper issues if too shallow",
            why_now="On-call burden is proportional to mean time to detect.",
        )
    return Proposal(
        persona="Mario",
        title="Scaffold Makefile, .env.example, and README quickstart",
        rationale="No project scaffolding; new contributors can't get started.",
        user_value="Contributor time-to-first-run drops from hours to minutes.",
        effort="XS",
        scope="Makefile, .env.example, README.md",
        acceptance="`make dev` starts the project; README covers install and first command",
        risks="Minimal",
        why_now="Every day without this is a day contributors bounce.",
    )


def _tony(state: ProjectState, research: ResearchContext) -> Proposal:
    # Sharpen: if last test run failed → pivot to fixing tests immediately
    if research.last_test_status == "failed":
        return Proposal(
            persona="Tony",
            title="Fix failing tests before next build",
            rationale=f"Last verification failed. Build output is untrustworthy until green.",
            user_value="CI is trustworthy; green means it works, not just that it compiled.",
            effort="S",
            scope="tests/, source modules with failures",
            acceptance="pytest -q exits 0 on the current codebase; no skip or xfail hiding real bugs",
            risks="Root cause may be in prod code, not tests",
            why_now="Shipping on top of a broken test suite compounds failures.",
        )
    if state.workspace_files:
        return Proposal(
            persona="Tony",
            title="Exploratory stress-test and edge-case hunt",
            rationale=f"Files built without adversarial testing: {', '.join(state.workspace_files[:4])}.",
            user_value="Real failure modes surface before users find them.",
            effort="S",
            scope="tests/stress/ or manual repro scripts",
            acceptance="At least 3 failure scenarios documented with repro steps; 1 fixed",
            risks="May surface issues that require larger remediation",
            why_now="Failure modes are cheapest to find immediately after build.",
        )
    if state.has_tests:
        return Proposal(
            persona="Tony",
            title="Fix flaky tests and add telemetry",
            rationale="Test suite has intermittent failures hiding real signal.",
            user_value="CI is trustworthy; failures mean something broke, not a flaky seed.",
            effort="S",
            scope="tests/, logging config",
            acceptance="0 flaky tests on 5 consecutive runs; structured log on every error",
            risks="Flakiness root cause may be in prod code, not tests",
            why_now="Flaky tests destroy CI trust faster than no tests at all.",
        )
    return Proposal(
        persona="Tony",
        title="Add structured logging and error telemetry",
        rationale="No observability; failures are invisible until a user reports them.",
        user_value="Issues are caught and fixed before users experience them.",
        effort="XS",
        scope="Logging config, error handler",
        acceptance="Errors emit structured JSON log with level, message, stack; dev mode readable",
        risks="Minimal",
        why_now="Can't improve what you can't measure.",
    )


_DRAFTERS = {
    "Moroni": _moroni,
    "Q": _q,
    "Edna": _edna,
    "Mario": _mario,
    "Tony": _tony,
}


def _draft_proposal_heuristic_for(
    persona: str,
    state: ProjectState,
    research: ResearchContext | None = None,
) -> Proposal:
    """Return a heuristic proposal for ``persona`` given the current project state."""
    fn = _DRAFTERS[persona]
    return fn(state, research or ResearchContext([], [], "unknown"))


# ── peer analysis + self revision (Phases 5-6) ────────────────────────────────

def _peer_revise_heuristic(
    persona: str,
    own: Proposal,
    peers: list[Proposal],
) -> Proposal | None:
    """Return a revised Proposal or None if no revision is needed."""
    revised = False
    title = own.title
    scope = own.scope
    effort = own.effort
    why_now = own.why_now

    # Split XL proposals into M
    if effort == "XL":
        effort = "M"
        title = f"{title} (phase 1)"
        why_now = why_now + " Scoped to phase 1 after peer review."
        revised = True

    # Tighten scope if two personas claim overlapping territory
    peer_scopes = " ".join(p.scope.lower() for p in peers)
    own_keywords = {w for w in scope.lower().split() if len(w) > 4}
    overlap = [kw for kw in own_keywords if kw in peer_scopes]
    if len(overlap) >= 2:
        scope = scope + " (narrowed after peer review)"
        revised = True

    if not revised:
        return None
    return Proposal(
        persona=persona,
        title=title,
        rationale=own.rationale,
        user_value=own.user_value,
        effort=effort,
        scope=scope,
        acceptance=own.acceptance,
        risks=own.risks,
        why_now=why_now,
    )


# ── synthesis (Phase 7) ───────────────────────────────────────────────────────

def _synthesize(proposals: dict[str, Proposal]) -> tuple[list[Proposal], str]:
    """Rank proposals by user_value ÷ cost heuristic using existing _score_task scorer."""
    scored: list[tuple[int, Proposal]] = []
    for p in proposals.values():
        task_text = f"{p.title} {p.rationale} {p.user_value}"
        st = _score_task(task_text, p.persona, user_turn="", test_results="")
        # Adjust for effort: XS=0, S=1, M=2, L=3, XL=4 cost penalty
        effort_cost = {"XS": 0, "S": 1, "M": 2, "L": 3, "XL": 4}.get(p.effort, 2)
        net = st.total - effort_cost
        if any(phrase in task_text.lower() for phrase in ("fix failing tests", "last verification failed", "test suite")):
            net += 20
        scored.append((net, p))

    ranked = [p for _, p in sorted(scored, key=lambda x: x[0], reverse=True)]
    top = ranked[0] if ranked else None
    notes = (
        f"Top priority: [{top.persona}] {top.title} — "
        f"highest user-value-to-effort ratio this round."
        if top else "No proposals this round."
    )
    return ranked, notes


# ── public API ────────────────────────────────────────────────────────────────

def run_round(cwd: Path | None = None, *, execute: bool = False) -> RoundResult:
    """Run one full product round (phases 1–8) and return the ranked build queue.

    All work is local — no LLM required. When a backend is configured, callers
    may pass ``execute=True`` to dispatch the top proposal via runtime/cycle.py
    (Phase 9) after synthesis.
    """
    cwd = Path(cwd or Path.cwd()).resolve()
    round_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    # Phase 1 — context assembly
    bootstrap_doctrine(cwd)
    state = load_project_state(cwd)

    # Phase 2 — local research (no LLM, no network)
    research = _gather_research(cwd)

    # Phase 3 — proposal drafting (one per persona)
    proposals: dict[str, Proposal] = {}
    for persona, drafter in _DRAFTERS.items():
        try:
            proposals[persona] = drafter(state, research)
        except Exception:
            pass

    # Phase 4 — publish to board
    for persona, proposal in proposals.items():
        try:
            _pb.publish_proposal(cwd, persona, asdict(proposal))
        except Exception:
            pass

    # Phase 5 + 6 — peer analysis and self revision
    for persona, own in list(proposals.items()):
        peers = [
            p for pname, p in proposals.items() if pname != persona
        ]
        revised = _peer_revise_heuristic(persona, own, peers)
        if revised is not None:
            proposals[persona] = revised
            try:
                _pb.revise_own(cwd, persona, asdict(revised))
            except Exception:
                pass

    # Phase 7 — synthesis and ranking
    ranked_queue, synthesis_notes = _synthesize(proposals)

    # Phase 9 stub — execution (opt-in)
    executed = False
    if execute and ranked_queue:
        try:
            from ..runtime.cycle import run_cycle
            run_cycle(root=cwd)
            executed = True
        except Exception:
            pass

    # Archive round
    archived_label: str | None = None
    try:
        dest = _pb.finalize_round(cwd, label=round_id)
        archived_label = dest.name
    except Exception:
        pass

    return RoundResult(
        round_id=round_id,
        proposals=proposals,
        ranked_queue=ranked_queue,
        synthesis_notes=synthesis_notes,
        executed=executed,
        archived_label=archived_label,
    )


def round_summary(result: RoundResult) -> str:
    """One-paragraph human-readable summary for the chat feed."""
    lines = [
        f"Round {result.round_id} — {len(result.proposals)} proposals",
        "",
    ]
    for i, p in enumerate(result.ranked_queue, 1):
        lines.append(f"  #{i} [{p.persona}] {p.title}  [{p.effort}]")
        lines.append(f"      {p.why_now}")
    lines.extend(["", result.synthesis_notes])
    if result.archived_label:
        lines.append(f"  (archived as {result.archived_label})")
    return "\n".join(lines)
