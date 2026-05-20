from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .actors import load_actors
from .advisor import ask_chat_advisor
from .product_loop import DOCTRINE_FILES, collect_build_context, read_doctrine_summary, record_feedback, turn
from .semantic_memory import recall, remember, remember_team_messages


def product_chat(
    project_root: str | Path,
    message: str,
    *,
    screenshots: list[dict[str, str]] | None = None,
    test_notes: str = "",
    update_feedback: bool = False,
    use_advisor: bool = True,
) -> dict[str, Any]:
    root = Path(project_root).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"project_root does not exist: {root}")

    saved_screenshots = save_screenshots(root, screenshots or [])
    referenced_files = read_referenced_files(root, message)
    file_updates = apply_chat_file_updates(root, message)
    feedback_result = None
    if update_feedback and message.strip():
        feedback_result = record_feedback(root, message, test_context=test_notes or None)

    payload = {
        "project_root": str(root),
        "message": message.strip(),
        "test_notes": test_notes.strip(),
        "screenshots": saved_screenshots,
        "referenced_files": referenced_files,
        "file_updates": file_updates,
        "actors": load_actors(root),
        "doctrine_summary": read_doctrine_summary(root),
        "build_context": collect_build_context(root),
        "recent_chat": recent_chat(root),
        "semantic_memories": recall(root, actor_id=None, query=message, limit=8),
    }
    if message.strip():
        remember(root, actor_id="user", actor_name="Human", text=message, source="user_message")
    prompt = build_product_chat_prompt(payload)
    advisor = ask_chat_advisor(prompt, cwd=root) if use_advisor else None
    artifacts = build_artifacts(payload)
    response, team_messages = parse_llm_chat(
        advisor.data if advisor else None,
        actors=payload["actors"],
        artifacts=artifacts,
    )
    if advisor is not None and not response:
        response = advisor.text.strip()
    if advisor is None:
        response = _fallback_response(payload)
    if file_updates:
        updated = ", ".join(update["path"] for update in file_updates)
        response = f"Updated {updated}.\n\n{response}"

    loop_result = None
    job_plan = None
    if _looks_like_next_action_request(message):
        loop_result = turn(
            root,
            user_turn=message,
            feedback=message if update_feedback else "",
            test_results=test_notes,
            use_advisor=use_advisor,
        )
        try:
            from .jobs import plan_jobs

            job_plan = plan_jobs(root, user_turn=message, test_results=test_notes, use_advisor=use_advisor)
        except Exception:
            job_plan = None

    if team_messages:
        remember_team_messages(root, team_messages, user_message=message)

    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "message": message,
        "response": response,
        "screenshots": saved_screenshots,
        "test_notes": test_notes,
        "file_updates": file_updates,
        "team_messages": team_messages,
        "job_plan": job_plan,
        "advisor": advisor.__dict__ if advisor else None,
    }
    append_chat(root, entry)
    return {
        "project_root": str(root),
        "response": response,
        "screenshots": saved_screenshots,
        "file_updates": file_updates,
        "advisor": advisor.__dict__ if advisor else None,
        "advisor_prompt": prompt,
        "feedback_result": feedback_result,
        "loop_result": loop_result,
        "job_plan": job_plan,
        "team_messages": team_messages,
        "chat_entry": entry,
    }


def build_product_chat_prompt(payload: dict[str, Any]) -> str:
    return (
        "You are Ocean's product conversation advisor for an agentic coding workflow.\n\n"
        "The user is testing work in motion. Help them reason about product value, screenshots, behavior, "
        "feedback, and the next smallest useful change. Do not act like a terminal. Use plain assistant language. "
        "Never ask a blocking question unless there is literally no safe next move; keep the build loop moving.\n\n"
        "Ocean is a real team chat, not five isolated status labels. Treat each actor as having a brain, history, "
        "strong opinions, and a reaction to what the others just said. Do not wait on the human for routine decisions; "
        "use the human for taste, absurd ideas, and resource commitment.\n\n"
        "Return ONLY valid JSON with this shape:\n"
        "{\n"
        '  "response": "short direct answer to the user",\n'
        '  "team_messages": [\n'
        '    {"actor_id": "captain", "body": "Captain reacts to the user and the room"},\n'
        '    {"actor_id": "scrooge", "body": "Scrooge reacts to Captain and tests value/resource spend"},\n'
        '    {"actor_id": "edna", "body": "Edna reacts to value through taste/screenshots"},\n'
        '    {"actor_id": "q", "body": "Q reacts to Edna with the build move"},\n'
        '    {"actor_id": "mario", "body": "Mario reacts to Q with verification and wind-down"}\n'
        "  ]\n"
        "}\n\n"
        "Every team message must be generated from the actor's role, history, stance, semantic memories, and the prior message. "
        "Do not use placeholders. Do not say an actor is waiting for the human.\n\n"
        "If screenshots are present, use the file paths and the user's notes. If your runtime cannot inspect images, "
        "say what you can infer from the notes, name the uncertainty, and propose the next visible proof without waiting.\n\n"
        "Context JSON:\n"
        + json.dumps(payload, indent=2, sort_keys=True)
    )


def build_artifacts(payload: dict[str, Any]) -> list[dict[str, str]]:
    artifacts: list[dict[str, str]] = []
    for shot in payload.get("screenshots") or []:
        artifacts.append({"kind": "screenshot", "label": shot.get("name") or "Screenshot", "path": shot.get("path") or ""})
    for update in payload.get("file_updates") or []:
        artifacts.append({"kind": "file", "label": update["path"], "path": update["path"]})
    for ref in (payload.get("referenced_files") or [])[:3]:
        artifacts.append({"kind": "file", "label": ref["path"], "path": ref["path"]})
    return artifacts


def parse_llm_chat(
    data: dict[str, Any] | None,
    *,
    actors: list[dict[str, Any]],
    artifacts: list[dict[str, str]],
) -> tuple[str, list[dict[str, Any]]]:
    if not isinstance(data, dict):
        return "", []
    actor_lookup = {actor["id"]: actor for actor in actors}
    response = str(data.get("response") or "").strip()
    raw_messages = data.get("team_messages")
    if not isinstance(raw_messages, list):
        return response, []

    parsed: list[dict[str, Any]] = []
    for raw in raw_messages:
        if not isinstance(raw, dict):
            continue
        actor_id = str(raw.get("actor_id") or "").strip().lower()
        body = str(raw.get("body") or "").strip()
        if not actor_id or not body:
            continue
        actor = actor_lookup.get(actor_id, {"id": actor_id, "name": actor_id.title(), "role": "Agent", "phase": "build"})
        parsed.append(
            {
                "actor_id": actor["id"],
                "actor_name": actor["name"],
                "role": actor["role"],
                "phase": actor.get("phase") or "build",
                "history": actor.get("history") or "",
                "stance": actor.get("stance") or "",
                "reaction_style": actor.get("reaction_style") or "",
                "memory": str(raw.get("memory") or "").strip(),
                "body": body,
                "artifacts": artifacts if not parsed else [],
            }
        )
    return response, parsed


def save_screenshots(root: Path, screenshots: list[dict[str, str]]) -> list[dict[str, str]]:
    saved: list[dict[str, str]] = []
    target = root / ".ocean" / "screenshots"
    target.mkdir(parents=True, exist_ok=True)
    for index, shot in enumerate(screenshots):
        data_url = (shot.get("data_url") or "").strip()
        if not data_url:
            continue
        match = re.match(r"data:(image/[a-zA-Z0-9.+-]+);base64,(.*)", data_url, re.DOTALL)
        if not match:
            continue
        mime, raw = match.groups()
        ext = {
            "image/png": "png",
            "image/jpeg": "jpg",
            "image/webp": "webp",
            "image/gif": "gif",
        }.get(mime, "png")
        name = _clean_name(shot.get("name") or f"screenshot-{index + 1}.{ext}")
        if "." not in name:
            name = f"{name}.{ext}"
        path = target / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{name}"
        path.write_bytes(base64.b64decode(raw))
        saved.append(
            {
                "name": shot.get("name") or name,
                "path": str(path.relative_to(root)),
                "mime": mime,
                "note": shot.get("note") or "",
            }
        )
    return saved


def recent_chat(root: Path, limit: int = 8) -> list[dict[str, Any]]:
    path = root / ".ocean" / "chat.jsonl"
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]:
        try:
            data = json.loads(line)
        except Exception:
            continue
        if isinstance(data, dict):
            entries.append(data)
    return entries


def read_referenced_files(root: Path, message: str, *, limit: int = 5) -> list[dict[str, str]]:
    refs = []
    for match in re.findall(r"@([A-Za-z0-9_./-]+)", message):
        if len(refs) >= limit:
            break
        path = (root / match).resolve()
        if root not in path.parents or not path.is_file():
            continue
        if path.stat().st_size > 80_000:
            refs.append({"path": match, "content": "(file too large to include)"})
            continue
        refs.append({"path": match, "content": path.read_text(encoding="utf-8", errors="replace")})
    return refs


def apply_chat_file_updates(root: Path, message: str) -> list[dict[str, str]]:
    updates: list[dict[str, str]] = []
    allowed = {name.lower(): name for name in DOCTRINE_FILES}
    allowed.update({name.removesuffix(".md").lower(): name for name in DOCTRINE_FILES})

    # Examples:
    # update vision: ...
    # set VISION.md to ...
    # append to TASKS.md: ...
    patterns = [
        (r"(?is)\b(?:update|set|rewrite)\s+([A-Z_]+(?:\.md)?)\s*(?:to|:|-)\s*(.+)", "replace"),
        (r"(?is)\b(?:append|add)\s+(?:to\s+)?([A-Z_]+(?:\.md)?)\s*(?:to|:|-)\s*(.+)", "append"),
    ]
    for pattern, mode in patterns:
        match = re.search(pattern, message)
        if not match:
            continue
        raw_name, body = match.groups()
        key = raw_name.strip().lower()
        name = allowed.get(key) or allowed.get(key.removesuffix(".md"))
        if not name:
            continue
        body = body.strip()
        if not body:
            continue
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if mode == "replace":
            content = _with_heading(name, body)
            path.write_text(content, encoding="utf-8")
        else:
            existing = path.read_text(encoding="utf-8") if path.exists() else f"# {name.removesuffix('.md').replace('_', ' ').title()}\n"
            path.write_text(existing.rstrip() + "\n\n" + body + "\n", encoding="utf-8")
        updates.append({"path": name, "mode": mode})
        break
    return updates


def _with_heading(name: str, body: str) -> str:
    if body.lstrip().startswith("#"):
        return body.rstrip() + "\n"
    title = name.removesuffix(".md").replace("_", " ").title()
    return f"# {title}\n\n{body.rstrip()}\n"


def append_chat(root: Path, entry: dict[str, Any]) -> None:
    path = root / ".ocean" / "chat.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _fallback_response(payload: dict[str, Any]) -> str:
    message = payload.get("message") or ""
    screenshots = payload.get("screenshots") or []
    return (
        "I captured this product conversation locally. No reasoning CLI is configured, so I prepared "
        "an advisor prompt for Cursor or Codex to answer with its own model.\n\n"
        f"Message: {message}\n"
        f"Screenshots attached: {len(screenshots)}\n\n"
        "Configure `OCEAN_CHAT_ADVISOR_CMD` or `OCEAN_CHAT_ADVISOR=codex` to have Ocean call a local reasoning engine directly."
    )


def _looks_like_next_action_request(message: str) -> bool:
    text = message.lower()
    return any(phrase in text for phrase in ["next", "build", "feature", "task", "roadmap", "prioritize"])


def _clean_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-")
    return cleaned or "screenshot.png"
