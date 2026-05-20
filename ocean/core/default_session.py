"""Default ``ocean`` / ``ocean chat`` product path: minimal setup → autonomous loop (REPL optional)."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from .autonomy import get_interval_seconds, is_paused, parse_schedule_arg, set_interval_seconds, set_paused
from .orchestrator import CommandResult, Orchestrator


def _lazy_cli():
    from ocean import cli as c

    return c


def _emit_setup(kind: str, **data: object) -> None:
    from ..events_emit import emit_setup

    emit_setup(kind, **data)


def _feed_lines(orch: Orchestrator, feed_fn: Callable[[str], None]) -> None:
    from ..feed import agent_say

    for ev in orch.events:
        if ev.author == "You":
            continue
        if ev.author == "Ocean":
            feed_fn(ev.text if ev.text.startswith("🌊") else f"🌊 Ocean: {ev.text}")
        else:
            agent_say(ev.author, ev.text)


def _write_minimal_project_json(cwd: Path, feed_fn: Callable[[str], None], *, label: str) -> None:
    from .project_spec import default_vision_and_identity, load_project_dict, save_project_dict

    if load_project_dict(cwd) is not None:
        return
    name = cwd.name or "My Project"
    vision, ai_identity = default_vision_and_identity(name, label, ["ship"])
    save_project_dict(
        {
            "name": name,
            "kind": "web",
            "description": label,
            "goals": ["ship"],
            "constraints": [],
            "vision": vision,
            "ai_identity": ai_identity,
            "createdAt": datetime.now().isoformat(),
        },
        cwd,
    )


def run_core_onboarding(
    cwd: Path,
    feed_fn: Callable[[str], None],
    *,
    interactive: bool = True,
) -> Orchestrator:
    """Moroni-style clarify via ``Orchestrator`` until ``docs/project.json`` exists."""
    _emit_setup("phase_start", id="project_clarify")
    if not interactive or _test_mode_non_interactive():
        from .project_spec import load_project_dict

        label = "Test project" if _test_mode_non_interactive() else "Autonomous loop project"
        if load_project_dict(cwd) is None:
            _write_minimal_project_json(cwd, feed_fn, label=label)
            if _test_mode_non_interactive():
                feed_fn("🌊 Ocean: Test mode — wrote minimal docs/project.json")
            elif not interactive:
                feed_fn(
                    "🌊 Ocean: Bound workspace to minimal docs/project.json "
                    "(use `ocean chat --repl` or `ocean clarify` to refine)."
                )
        _emit_setup("phase_end", id="project_clarify")
        _sync_prd_from_spec(cwd)
        return Orchestrator(cwd=cwd)
    orch = Orchestrator(cwd=cwd)
    for author, text in orch._onboarding.bootstrap_events():  # noqa: SLF001
        if author == "Ocean":
            feed_fn(text if text.startswith("🌊") else f"🌊 Ocean: {text}")
        else:
            from ..feed import agent_say

            agent_say(author, text)

    if not orch._onboarding.active:  # noqa: SLF001
        _emit_setup("phase_end", id="project_clarify")
        return orch

    while orch._onboarding.active:  # noqa: SLF001
        try:
            line = input("ocean> ").strip()
        except (EOFError, KeyboardInterrupt):
            feed_fn("🌊 Ocean: Onboarding interrupted — type `skip` next time to bypass.")
            break
        if not line:
            continue
        prev_len = len(orch.events)
        result = orch.handle_command(line)
        for ev in orch.events[prev_len:]:
            if ev.author == "You":
                continue
            if ev.author == "Ocean":
                feed_fn(ev.text if ev.text.startswith("🌊") else f"🌊 Ocean: {ev.text}")
            else:
                from ..feed import agent_say

                agent_say(ev.author, ev.text)
        if result == CommandResult.QUIT:
            break

    _emit_setup("phase_end", id="project_clarify")
    _sync_prd_from_spec(cwd)
    return orch


def _sync_prd_from_spec(cwd: Path) -> None:
    from .project_spec import load_project_dict

    spec = load_project_dict(cwd)
    if not spec:
        return
    docs = cwd / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    prd_path = docs / "prd.md"
    if prd_path.exists() and prd_path.read_text(encoding="utf-8").strip():
        return
    name = spec.get("name", "Project")
    desc = spec.get("description", "")
    goals = spec.get("goals") or []
    body = "\n".join(
        [
            f"# {name}",
            "",
            desc or "(describe what you are building)",
            "",
            "## Goals",
            *[f"- {g}" for g in goals],
            "",
        ]
    )
    prd_path.write_text(body + "\n", encoding="utf-8")


def bootstrap_repo_if_needed(cwd: Path, feed_fn: Callable[[str], None]) -> None:
    """Doctrine + prefs on first run in an arbitrary repo."""
    from ..product_loop import bootstrap_doctrine

    vision_path = cwd / "VISION.md"
    if vision_path.exists():
        return
    feed_fn("🌊 Ocean: Bootstrapping product doctrine files in this repo…")
    try:
        result = bootstrap_doctrine(cwd, use_advisor=False)
        created = result.get("created") or []
        if created:
            feed_fn(f"🌊 Ocean: Created {', '.join(created[:5])}{'…' if len(created) > 5 else ''}")
    except Exception as e:
        feed_fn(f"🌊 Ocean: Doctrine bootstrap skipped ({e})")


def _test_mode_non_interactive() -> bool:
    return os.getenv("OCEAN_TEST") == "1" and os.getenv("OCEAN_ALLOW_QUESTIONS", "1") in (
        "0",
        "false",
        "False",
    )


def run_default_repl(
    cwd: Path,
    *,
    feed_fn: Callable[[str], None],
    no_loop: bool = False,
    allow_in_test: bool = False,
    loop_in_background: bool = False,
    use_advisor: bool = False,
) -> None:
    """Interactive REPL; ``start`` / end of session may enter autonomous loop."""
    import threading

    if _test_mode_non_interactive() and not allow_in_test:
        feed_fn("🌊 Ocean: Test mode — skipping REPL (non-interactive).")
        return

    c = _lazy_cli()
    c.ROOT = cwd
    c.DOCS = cwd / "docs"
    c.LOGS = cwd / "logs"
    c.ensure_repo_structure()
    _write_minimal_project_json(cwd, feed_fn, label="Chat-first Ocean project")

    worker_stop = threading.Event()
    worker_thread: threading.Thread | None = None

    def _background_interval_worker() -> None:
        while not worker_stop.is_set():
            interval_s = max(1, get_interval_seconds(cwd))
            if no_loop or is_paused(cwd):
                worker_stop.wait(interval_s)
                continue
            if worker_stop.wait(interval_s):
                break
            if os.getenv("OCEAN_TEST") == "1" and os.getenv("OCEAN_TEST_AUTONOMY") != "1":
                return
            run_autonomous_loop(cwd, feed_fn=feed_fn, max_rounds=1)
            if worker_stop.is_set():
                break

    if loop_in_background:
        feed_fn("🌊 Ocean: Hello — what are we building today?")
        feed_fn("🌊 Ocean: The crew will keep building at intervals. Jump in whenever you want.")
        if not no_loop:
            worker_thread = threading.Thread(target=_background_interval_worker, daemon=True)
            worker_thread.start()
    else:
        feed_fn("🌊 Ocean: Chat ready — describe goals in plain language, or use commands below.")
        feed_fn(
            "🌊 Ocean: Commands: prd: <text> | crew | plan | round | build | "
            "schedule 10m | status | start | pause | help | exit"
        )

    while True:
        try:
            line = input("ocean> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        lower = line.lower()
        if lower in ("exit", "quit", "q"):
            break
        if lower == "help" or lower == "?":
            feed_fn(
                "🌊 Ocean: prd: <text> | crew | plan | round | build | schedule <sec|10m|1h> | "
                "status | start | pause | resume | help | exit"
            )
            continue
        if lower == "status":
            iv = get_interval_seconds(cwd)
            paused = is_paused(cwd)
            feed_fn(f"🌊 Ocean: autonomy interval={iv}s paused={paused} cwd={cwd}")
            continue
        if lower == "pause":
            set_paused(True, cwd)
            feed_fn("🌊 Ocean: Autonomous loop paused (use `resume` or `start`).")
            continue
        if lower == "resume":
            set_paused(False, cwd)
            feed_fn("🌊 Ocean: Autonomous loop unpaused.")
            continue
        if lower.startswith("schedule"):
            parts = line.split(maxsplit=1)
            if len(parts) < 2:
                feed_fn("🌊 Ocean: Usage: schedule 300  |  schedule 10m  |  schedule 1h")
                continue
            sec = parse_schedule_arg(parts[1].strip())
            if sec is None:
                feed_fn("🌊 Ocean: Could not parse interval — try 300, 10m, or 1h")
                continue
            set_interval_seconds(sec, cwd)
            from ..backends import save_prefs

            save_prefs({"autonomy_interval_seconds": sec}, cwd)
            feed_fn(f"🌊 Ocean: Autonomy interval set to {sec}s (saved).")
            continue
        if lower == "start":
            if no_loop:
                feed_fn("🌊 Ocean: Loop disabled for this session (`--no-loop`).")
                continue
            if loop_in_background:
                set_paused(False, cwd)
                feed_fn("🌊 Ocean: Background build loop is running.")
                continue
            run_autonomous_loop(cwd, feed_fn=feed_fn, max_rounds=None)
            continue
        if _handle_repl_line(c, line, cwd, feed_fn):
            continue
        _handle_free_text_chat(c, line, cwd, feed_fn, use_advisor=use_advisor)

    if loop_in_background:
        worker_stop.set()
        if worker_thread is not None:
            worker_thread.join(timeout=3.0)
        return
    if no_loop or is_paused(cwd):
        return
    if os.getenv("OCEAN_TEST") == "1" and os.getenv("OCEAN_TEST_AUTONOMY") != "1":
        feed_fn("🌊 Ocean: Test mode — skipping autonomous loop (set OCEAN_TEST_AUTONOMY=1 to run).")
        return
    iv = get_interval_seconds(cwd)
    feed_fn(f"🌊 Ocean: Starting autonomous improvement every {iv}s (Ctrl-C to stop).")
    run_autonomous_loop(cwd, feed_fn=feed_fn, max_rounds=None)


def _handle_repl_line(c: Any, line: str, cwd: Path, feed_fn: Callable[[str], None]) -> bool:
    """Return True if line was handled."""
    if line in {"crew", "voices", "skills"}:
        sys.stdout.write(c.crew_cards_plain_text(search_start=cwd) + "\n")
        sys.stdout.flush()
        return True
    if line.startswith("prd:"):
        text = line.split(":", 1)[1].strip()
        (cwd / "docs").mkdir(parents=True, exist_ok=True)
        (cwd / "docs" / "prd.md").write_text(text + "\n", encoding="utf-8")
        feed_fn("🌊 Ocean: PRD updated (docs/prd.md)")
        from ..runtime.inbox import ingest

        ingest(text, cwd=cwd)
        return True
    if line == "plan":
        log = c.session_log_path()
        if (cwd / "docs" / "prd.md").exists():
            os.environ["OCEAN_REFRESH_PRD"] = "0"
        c._do_clarify(log)
        feed_fn("🌊 Ocean: Plan ready.")
        return True
    if line == "round":
        from .round import run_round, round_summary

        result = run_round(cwd)
        sys.stdout.write("\n" + round_summary(result) + "\n\n")
        sys.stdout.flush()
        return True
    if line == "build":
        return _repl_build(c, cwd, feed_fn)
    return False


def _repl_build(c: Any, cwd: Path, feed_fn: Callable[[str], None]) -> bool:
    prd_path = cwd / "docs" / "prd.md"
    prd_text = prd_path.read_text(encoding="utf-8").strip() if prd_path.exists() else ""
    if not prd_text:
        feed_fn("🌊 Ocean: No PRD set. Use: prd: <what to build>")
        return True
    from .. import codex_exec as _cx

    feed_fn("🌊 Ocean: Dispatching to agent — building now…")
    result = _cx.generate_files_with_fallback(prd_text, context_file=cwd / "docs" / "project.json")
    if result and "__cursor_handoff__" in result:
        feed_fn("🌊 Ocean: Cursor handoff written to docs/handoffs/")
    elif result:
        workspace = cwd / "workspace"
        workspace.mkdir(exist_ok=True)
        for path, content in result.items():
            out = workspace / path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(content, encoding="utf-8")
            feed_fn(f"🌊 Ocean: ✅ workspace/{path}")
        feed_fn(f"🌊 Ocean: Build complete — {len(result)} file(s).")
    else:
        feed_fn("🌊 Ocean: Build returned nothing — check backend / keys.")
    return True


def _handle_free_text_chat(
    c: Any,
    line: str,
    cwd: Path,
    feed_fn: Callable[[str], None],
    *,
    use_advisor: bool = False,
) -> None:
    from ..runtime.inbox import ingest

    ingest(line, cwd=cwd)
    try:
        from ..product_chat import product_chat

        out = product_chat(cwd, line, use_advisor=use_advisor)
        reply = (out or {}).get("response") or (out or {}).get("mcp_instruction") or ""
        if reply.strip():
            feed_fn(f"🌊 Ocean: {reply.strip()}")
        else:
            feed_fn("🌊 Ocean: (no advisor reply — try `round` or `build`)")
    except Exception as e:
        feed_fn(f"🌊 Ocean: {e}")


def _select_budgeted_proposal(
    ranked_queue: list[Any],
    *,
    cwd: Path,
    interval_seconds: int,
    feed_fn: Callable[[str], None],
) -> tuple[Any | None, int, Any]:
    from .. import token_budget

    backend = _lazy_cli().get_codegen_backend(cwd)
    plan = token_budget.build_budget_plan(cwd, backend=backend, interval_seconds=interval_seconds)
    feed_fn(f"🌊 Ocean: token budget — {token_budget.format_budget_plan(plan)}")

    if plan.active_tokens_per_hour is None:
        return None, 0, plan
    if plan.active_tokens_per_hour is not None and (plan.remaining_hour or 0) <= 0:
        return None, 0, plan
    if plan.remaining_day is not None and plan.remaining_day <= 0:
        return None, 0, plan

    character_status = token_budget.character_budget_status(cwd, plan.active_tokens_per_hour)
    for proposal in ranked_queue:
        estimate = token_budget.estimate_tokens_for_effort(getattr(proposal, "effort", "M"))
        persona = getattr(proposal, "persona", "")
        char_remaining = character_status.get(persona, {}).get("remaining_hour", 0)
        if plan.remaining_hour is not None and estimate > plan.remaining_hour:
            continue
        if plan.active_tokens_per_hour is not None and isinstance(char_remaining, int) and estimate > char_remaining:
            continue
        return proposal, estimate, plan

    return None, 0, plan


def run_autonomous_loop(
    cwd: Path,
    *,
    feed_fn: Callable[[str], None],
    max_rounds: int | None = None,
    interval: int | None = None,
) -> None:
    """Proposal rounds on a timer (shared by ``ocean loop`` and post-chat autonomy)."""
    import time as _t

    from .. import codex_exec
    from ..backends import apply_backend_env_from_prefs
    from .. import token_budget
    from .round import run_round, round_summary

    c = _lazy_cli()
    apply_backend_env_from_prefs(cwd)
    iv = interval if interval is not None else get_interval_seconds(cwd)
    rounds_done = 0
    feed_fn("🌊 Ocean: autonomous loop starting")
    if max_rounds:
        feed_fn(f"🌊 Ocean: will run {max_rounds} round(s) then exit")

    try:
        while True:
            if max_rounds is not None and rounds_done >= max_rounds:
                break
            if is_paused(cwd):
                feed_fn("🌊 Ocean: paused — sleeping…")
                _t.sleep(iv)
                continue

            rounds_done += 1
            feed_fn(f"🌊 Ocean: round {rounds_done} — gathering proposals…")
            result = run_round(cwd)
            feed_fn(f"\n{round_summary(result)}\n")
            top, estimated_tokens, budget_plan = _select_budgeted_proposal(
                result.ranked_queue,
                cwd=cwd,
                interval_seconds=iv,
                feed_fn=feed_fn,
            )

            if not top:
                if result.ranked_queue:
                    if max_rounds is not None and rounds_done >= max_rounds:
                        feed_fn("🌊 Ocean: proposals exist, but none fit the current token/character budget.")
                    else:
                        feed_fn("🌊 Ocean: proposals exist, but none fit the current token/character budget — sleeping")
                else:
                    if max_rounds is not None and rounds_done >= max_rounds:
                        feed_fn("🌊 Ocean: no proposals.")
                    else:
                        feed_fn("🌊 Ocean: no proposals — sleeping")
                if max_rounds is not None and rounds_done >= max_rounds:
                    break
                _t.sleep(iv)
                continue

            if result.ranked_queue and top is not result.ranked_queue[0]:
                feed_fn(f"🌊 Ocean: budget selected [{top.persona}] instead of top-ranked [{result.ranked_queue[0].persona}]")
            feed_fn(f"🌊 Ocean: dispatching [{top.persona}] {top.title}  [{top.effort}, est≈{estimated_tokens:,} tokens]")
            feed_fn(f"🌊 Ocean: {top.why_now}")

            test_status = "skipped"
            if os.getenv("OCEAN_TEST") != "1":
                instruction = c._proposal_to_instruction(top)
                build_result = codex_exec.generate_files_with_fallback(
                    instruction, context_file=cwd / "docs" / "project.json"
                )
                if build_result:
                    c._write_build_result(build_result, cwd)
                    feed_fn("🌊 Ocean: build complete")
                else:
                    feed_fn("🌊 Ocean: build returned nothing (no backend configured?)")
                test_status = c._run_tests(cwd)
                feed_fn(f"🌊 Ocean: tests → {test_status}")
                c._save_verification(cwd, result.round_id, test_status)
                c._emit_round_to_chat(cwd, result, test_status)
            else:
                feed_fn("🌊 Ocean: OCEAN_TEST=1 — skipping codegen")
            token_budget.note_character_usage(top.persona, estimated_tokens, cwd=cwd)

            if max_rounds is not None and rounds_done >= max_rounds:
                break
            _t.sleep(iv)
    except KeyboardInterrupt:
        feed_fn("\n🌊 Ocean: autonomous loop stopped.")


def run_default_session(
    *,
    cwd: Path | None = None,
    prd: Optional[str] = None,
    no_loop: bool = False,
    repl: bool = False,
    log: Path | None = None,
) -> None:
    """Loop-first default session (``ocean`` / ``ocean chat`` without ``--full``)."""
    c = _lazy_cli()
    root = Path(cwd or c.ROOT).resolve()
    c.ROOT = root
    c.DOCS = root / "docs"
    c.LOGS = root / "logs"
    c.ensure_repo_structure()

    feed = c.feed
    if log is None:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        log = c.LOGS / f"session-{ts}.log"
        c.write_log(log, "OCEAN default session started", datetime.now().isoformat())

    events_file = c.LOGS / f"events-{datetime.now().strftime('%Y%m%d-%H%M%S')}.jsonl"
    os.environ["OCEAN_EVENTS_FILE"] = str(events_file)
    try:
        events_file.touch(exist_ok=True)
    except Exception:
        pass

    c._hydrate_tokens()
    c._load_local_env_files(root)

    bootstrap_repo_if_needed(root, feed)

    _emit_setup("phase_start", id="welcome")
    feed("🌊 Ocean: Autonomous improvement loop — steer via inbox / `ocean ingest` between rounds.")
    feed(f"🌊 Ocean: Workspace: {root}")
    if not repl:
        feed("🌊 Ocean: Tip: `ocean chat --repl` for an interactive REPL.")
    _emit_setup("phase_end", id="welcome")

    if not c._is_test_env():
        c._prompt_project_directory_if_needed(log)

    _emit_setup("phase_start", id="backend_choice")
    _emit_setup("info", id="codegen_backend_probes", probe=c.probe_snapshot(root))
    bk = c._quickstart_login_if_possible(root)
    if not bk:
        _emit_setup(
            "question",
            id="codegen_backend",
            message="Pick coding brain (LLM / IDE path)",
            choices=sorted(c.VALID_BACKENDS),
        )
        try:
            bk = c.prompt_codegen_backend_if_needed(root)
        except Exception:
            bk = c.get_codegen_backend(root)
    feed(f"🌊 Ocean: Codegen backend → {bk}")
    _emit_setup("answer", id="codegen_backend", codegen_backend=bk)
    _emit_setup("phase_end", id="backend_choice")

    c._run_setup_credentials(c.get_codegen_backend(root))
    c._codex_e2e_probe_for_chat(fatal=False)

    if prd:
        prd_text = None
        if prd == "-":
            prd_text = sys.stdin.read()
        else:
            p = Path(prd)
            if p.exists():
                prd_text = p.read_text(encoding="utf-8")
        if prd_text:
            (root / "docs").mkdir(parents=True, exist_ok=True)
            (root / "docs" / "prd.md").write_text(prd_text, encoding="utf-8")

    run_core_onboarding(root, feed, interactive=repl)

    if repl:
        run_default_repl(root, feed_fn=feed, no_loop=no_loop, allow_in_test=True)
        feed("🌊 Ocean: Session complete.")
        feed(f"📝 Session log: {log}")
        return

    if no_loop:
        feed("🌊 Ocean: Loop disabled (`--no-loop`). Session complete.")
        feed(f"📝 Session log: {log}")
        return

    if os.getenv("OCEAN_DISABLE_CODEX") in ("1", "true", "True"):
        feed("🌊 Ocean: Loop disabled (OCEAN_DISABLE_CODEX=1). Session complete.")
        feed(f"📝 Session log: {log}")
        return

    if os.getenv("OCEAN_TEST") == "1" and os.getenv("OCEAN_TEST_AUTONOMY") != "1":
        feed("🌊 Ocean: Test mode — skipping autonomous loop (set OCEAN_TEST_AUTONOMY=1 to run).")
        feed("🌊 Ocean: Session complete.")
        feed(f"📝 Session log: {log}")
        return

    iv = get_interval_seconds(root)
    feed(f"🌊 Ocean: Starting autonomous improvement every {iv}s (Ctrl-C to stop).")
    max_rounds: int | None = None
    env_max = (os.getenv("OCEAN_LOOP_MAX_ROUNDS") or "").strip()
    if env_max.isdigit():
        max_rounds = int(env_max)
    run_autonomous_loop(root, feed_fn=feed, max_rounds=max_rounds)
    feed("🌊 Ocean: Session complete.")
    feed(f"📝 Session log: {log}")
