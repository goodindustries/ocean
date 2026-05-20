from __future__ import annotations

import io
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer
from click.exceptions import Abort
from rich import print as rprint
from rich.console import Console
from rich.table import Table
from rich.prompt import Prompt, Confirm

from . import __version__
from .models import ProjectSpec
from .planner import generate_backlog, execute_backlog
from .mcp import MCP
from . import codex_exec
from .persona import crew_cards_plain_text
from .feed import feed as feed_line, you_say
from .backends import (
    VALID_BACKENDS,
    get_codegen_backend,
    apply_backend_env_from_prefs,
    probe_snapshot,
    load_prefs,
    save_prefs,
    set_codegen_backend_env,
)
from .dotenv_merge import merge_dotenv_assignments
from .events_emit import emit_setup
from .runtime import format_status_text, ingest_message, run_cycle
from . import token_budget


def _is_test_env() -> bool:
    return (os.getenv("OCEAN_TEST") == "1") or (os.getenv("PYTEST_CURRENT_TEST") is not None)


def _external_startup_disabled() -> bool:
    return _is_test_env() or os.getenv("OCEAN_DISABLE_CODEX") in ("1", "true", "True")


console = Console()
if os.getenv("OCEAN_FEED_ONLY", "1") not in ("0", "false", "False"):
    import re as _re
    _RICH_TAG = _re.compile(r"\[/?[a-zA-Z][^\[\]]*\]")

    def _cprint_to_feed(*args, **kwargs):  # noqa: ANN001
        try:
            if all(isinstance(a, str) for a in args):
                msg = kwargs.get("sep", " ").join(str(a) for a in args)
            else:
                buf = io.StringIO()
                render_console = Console(
                    file=buf,
                    force_terminal=False,
                    color_system=None,
                    width=int(os.getenv("COLUMNS", "120") or "120"),
                )
                render_console.print(*args, **{k: v for k, v in kwargs.items() if k != "end"})
                msg = buf.getvalue()
        except Exception:
            msg = " ".join(map(str, args))
        for line in str(msg).splitlines() or [""]:
            if line.strip():
                feed(_RICH_TAG.sub("", line))
    try:
        console.print = _cprint_to_feed  # type: ignore[attr-defined]
    except Exception:
        pass

app = typer.Typer(add_completion=False, no_args_is_help=False, help="OCEAN CLI orchestrator — chat-first autonomous software team")
version_app = typer.Typer(help="Versioning utilities")
app.add_typer(version_app, name="version")

ROOT = Path.cwd()
DOCS = ROOT / "docs"
LOGS = ROOT / "logs"
BACKEND = ROOT / "backend"
UI = ROOT / "ui"
DEVOPS = ROOT / "devops"
PROJECTS = ROOT / "projects"


def ensure_repo_structure() -> None:
    for p in [DOCS, LOGS, BACKEND, UI, DEVOPS, PROJECTS, ROOT / ".github" / "workflows"]:
        p.mkdir(parents=True, exist_ok=True)


def _load_env_file(path: Path) -> None:
    try:
        if not path.exists():
            return
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
    except Exception:
        pass


def _load_local_env_files(root: Path | None = None) -> None:
    base = root or ROOT
    _load_env_file(base / ".env")
    _load_env_file(base / ".env.local")


def session_log_path() -> Path:
    ensure_repo_structure()
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    return LOGS / f"session-{ts}.log"


def feed(msg: str) -> None:
    feed_line(msg)


# ---------------------------------------------------------------------------
# Version utilities
# ---------------------------------------------------------------------------

def _read_version() -> str:
    try:
        pj = ROOT / "pyproject.toml"
        if pj.exists():
            for line in pj.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("version") and "=" in line:
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if v:
                        return v
    except Exception:
        pass
    try:
        init = ROOT / "ocean" / "__init__.py"
        if init.exists():
            for line in init.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("__version__") and "=" in line:
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if v:
                        return v
    except Exception:
        pass
    return "0.0.0"


def _bump_semver(ver: str, part: str) -> str:
    try:
        major, minor, patch = [int(x) for x in ver.split(".")[:3]]
    except Exception:
        major, minor, patch = 0, 0, 0
    if part == "major":
        major += 1; minor = 0; patch = 0
    elif part == "minor":
        minor += 1; patch = 0
    else:
        patch += 1
    return f"{major}.{minor}.{patch}"


def _write_version(new_version: str) -> None:
    try:
        pj = ROOT / "pyproject.toml"
        if pj.exists():
            lines = pj.read_text(encoding="utf-8").splitlines()
            out = []
            for ln in lines:
                if ln.strip().startswith("version") and "=" in ln:
                    out.append(f"version = \"{new_version}\"")
                else:
                    out.append(ln)
            pj.write_text("\n".join(out) + "\n", encoding="utf-8")
    except Exception:
        pass
    try:
        init = ROOT / "ocean" / "__init__.py"
        if init.exists():
            lines = init.read_text(encoding="utf-8").splitlines()
            out = []
            for ln in lines:
                if ln.strip().startswith("__version__") and "=" in ln:
                    out.append(f"__version__ = \"{new_version}\"")
                else:
                    out.append(ln)
            init.write_text("\n".join(out) + "\n", encoding="utf-8")
    except Exception:
        pass


def _update_changelog(new_version: str, note: str | None = None) -> None:
    path = ROOT / "CHANGELOG.md"
    today = datetime.now().strftime("%Y-%m-%d")
    header = f"## {new_version} — {today}\n\n"
    body = f"- {note or 'Automated version bump.'}\n\n"
    try:
        existing = path.read_text(encoding="utf-8") if path.exists() else "# Changelog\n\n"
        path.write_text(header + body + existing, encoding="utf-8")
    except Exception:
        pass


def _git_commit_and_push(files: list[str], new_version: str) -> tuple[bool, str]:
    try:
        subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], check=True, capture_output=True)
        subprocess.run(["git", "add", *files], check=True)
        subprocess.run(["git", "commit", "-m", f"chore: bump version to {new_version}"], check=True)
        res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], capture_output=True, text=True)
        if res.returncode != 0:
            branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True)
            br = (branch.stdout or "main").strip()
            subprocess.run(["git", "push", "-u", "origin", br], check=True)
        else:
            subprocess.run(["git", "push"], check=True)
        return True, "pushed"
    except subprocess.CalledProcessError as e:
        return False, f"git error: {e}"
    except Exception as e:
        return False, f"error: {e}"


@version_app.command("bump", help="Bump version (patch/minor/major), update changelog, commit and push.")
def version_bump(
    part: str = typer.Option("patch", "--part", "-p", help="patch|minor|major"),
    push: bool = typer.Option(True, "--push/--no-push"),
    note: str = typer.Option(None, "--note"),
):
    part = part.lower()
    if part not in ("patch", "minor", "major"):
        feed("🌊 Ocean: Invalid part; use patch|minor|major.")
        raise typer.Exit(code=2)
    cur = _read_version()
    new = _bump_semver(cur, part)
    _write_version(new)
    _update_changelog(new, note)
    feed(f"🌊 Ocean: Version bumped {cur} → {new}.")
    if push:
        ok, detail = _git_commit_and_push(["pyproject.toml", "ocean/__init__.py", "CHANGELOG.md"], new)
        feed("🌊 Ocean: Changes committed and pushed." if ok else f"🌊 Ocean: Push failed — {detail}.")
    else:
        feed("🌊 Ocean: Push disabled.")


# ---------------------------------------------------------------------------
# Token hydration
# ---------------------------------------------------------------------------

def _hydrate_tokens() -> None:
    try:
        _load_env_file(Path.home() / ".env")
        _load_env_file(Path.home() / ".config" / "ocean" / ".env")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Backend / credentials helpers
# ---------------------------------------------------------------------------

def _interactive_secret_stdin() -> bool:
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except Exception:
        return False


def _backend_choice_is_fixed(root: Path) -> bool:
    env_backend = (os.getenv("OCEAN_CODEGEN_BACKEND") or "").strip().lower()
    if env_backend in VALID_BACKENDS:
        return True
    disk_backend = (load_prefs(root).get("codegen_backend") or "").strip().lower()
    if disk_backend in {"cursor_handoff", "dry_plan_only"}:
        return False
    return disk_backend in VALID_BACKENDS


def _detected_login_options() -> list[tuple[str, str, str]]:
    options: list[tuple[str, str, str]] = []
    if (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip():
        options.append(("gemini_api", "Use existing Gemini API key", "existing_gemini_key"))
    if (os.getenv("OPENAI_API_KEY") or "").strip():
        options.append(("openai_api", "Use existing OpenAI API key", "existing_openai_key"))
    return options


def _codex_subscription_login_exists() -> bool:
    try:
        auth = Path.home() / ".codex" / "auth.json"
        if auth.exists():
            data = json.loads(auth.read_text(encoding="utf-8"))
            if (data.get("id_token") or "").strip():
                return True
    except Exception:
        pass
    return False


def _infer_api_key_backend(raw: str) -> str:
    key = _extract_api_key_candidate(raw)
    if key.startswith("AIza"):
        return "gemini_api"
    if key.startswith("sk-"):
        return "openai_api"
    return ""


def _extract_api_key_candidate(raw: str) -> str:
    text = raw.strip().strip("'\"")
    if "=" in text:
        key, value = text.split("=", 1)
        if key.strip().removeprefix("export ").strip() in {"GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"}:
            text = value.strip().strip("'\"")
    match = re.search(r"(AIza[0-9A-Za-z_\-]{16,}|sk-[0-9A-Za-z_\-]{16,})", text)
    return match.group(1) if match else text


def _save_api_key_for_backend(root: Path, backend: str, raw: str) -> None:
    key = _extract_api_key_candidate(raw)
    if backend == "gemini_api":
        merge_dotenv_assignments(root / ".env", {"GEMINI_API_KEY": key})
        os.environ["GEMINI_API_KEY"] = key
    elif backend == "openai_api":
        merge_dotenv_assignments(root / ".env", {"OPENAI_API_KEY": key})
        os.environ["OPENAI_API_KEY"] = key


def _ensure_codex_auth() -> None:
    if _external_startup_disabled():
        return
    codex = shutil.which("codex")
    if not codex:
        return
    try:
        proc = subprocess.run(["codex", "auth", "login"], capture_output=True, text=True, timeout=45, check=False)
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        m = re.search(r"id_token=([A-Za-z0-9\-_.]+)", combined)
        if m:
            os.environ["CODEX_AUTH_TOKEN"] = m.group(1)
    except Exception:
        pass


def _quickstart_login_if_possible(root: Path) -> str:
    if _backend_choice_is_fixed(root):
        return ""
    if _is_test_env():
        return ""
    if os.getenv("OCEAN_SKIP_BACKEND_PROMPT") in ("1", "true", "True"):
        return ""
    if os.getenv("OCEAN_ALLOW_QUESTIONS", "1") in ("0", "false", "False"):
        return ""

    detected = _detected_login_options()
    emit_setup("question", id="login_choice", message="Choose login for live chat/build", secure=False)
    if not _interactive_secret_stdin():
        emit_setup("info", id="login_choice", skipped="non_tty")
        return ""

    choices: dict[str, tuple[str, str]] = {
        "1": ("codex", "codex_subscription"),
        "2": ("paste_key", "paste_key"),
    }
    codex_label = "Codex subscription login"
    if _codex_subscription_login_exists():
        codex_label += " (existing login found)"
    lines = [
        "🌊 Ocean: How should I log you in?",
        f"  [1] {codex_label}",
        "  [2] Paste an API key (Gemini or OpenAI; hidden, saved to .env)",
    ]
    next_choice = 3
    for backend, label, source in detected:
        choices[str(next_choice)] = (backend, source)
        lines.append(f"  [{next_choice}] {label}")
        next_choice += 1
    choices[str(next_choice)] = ("backend_menu", "backend_menu")
    lines.append(f"  [{next_choice}] More options")
    for line in lines:
        feed(line)
    try:
        choice = Prompt.ask("Choose login", choices=list(choices.keys()), default="1")
    except Exception:
        return ""
    picked, source = choices.get(choice.strip(), ("codex", "codex_subscription"))

    if picked == "backend_menu":
        return ""

    if picked == "paste_key":
        try:
            raw = getpass.getpass("API key (hidden): ").strip()
        except Exception:
            raw = ""
        if not raw:
            return ""
        backend = _infer_api_key_backend(raw)
        key = _extract_api_key_candidate(raw)
        if not backend:
            try:
                provider = Prompt.ask("Provider?", choices=["gemini", "openai"], default="gemini")
            except Exception:
                provider = "gemini"
            backend = "openai_api" if provider.strip().lower() == "openai" else "gemini_api"
        _save_api_key_for_backend(root, backend, raw)
        save_prefs({"codegen_backend": backend}, root)
        set_codegen_backend_env(backend)
        masked = (key[:6] + "…") if len(key) > 6 else "(set)"
        feed(f"🌊 Ocean: API key saved (prefix={masked}). Backend: {backend}")
        return backend

    save_prefs({"codegen_backend": picked}, root)
    set_codegen_backend_env(picked)
    if picked == "codex":
        if not _external_startup_disabled():
            _ensure_codex_auth()
    return picked


def _prompt_openai_api_key_if_needed() -> None:
    if os.getenv("OPENAI_API_KEY", "").strip():
        return
    if _is_test_env() or os.getenv("OCEAN_ALLOW_QUESTIONS", "1") in ("0", "false", "False"):
        return
    if not _interactive_secret_stdin():
        return
    try:
        raw = getpass.getpass("OPENAI_API_KEY (hidden): ").strip()
    except Exception:
        raw = ""
    if raw:
        merge_dotenv_assignments(ROOT / ".env", {"OPENAI_API_KEY": raw})
        os.environ["OPENAI_API_KEY"] = raw
        feed(f"🌊 Ocean: OPENAI_API_KEY saved.")


def _prompt_gemini_api_key_if_needed() -> None:
    if (os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()):
        return
    if _is_test_env() or os.getenv("OCEAN_ALLOW_QUESTIONS", "1") in ("0", "false", "False"):
        return
    if not _interactive_secret_stdin():
        return
    try:
        raw = getpass.getpass("GEMINI_API_KEY (hidden): ").strip()
    except Exception:
        raw = ""
    if raw:
        merge_dotenv_assignments(ROOT / ".env.local", {"GEMINI_API_KEY": raw})
        os.environ["GEMINI_API_KEY"] = raw
        feed("🌊 Ocean: GEMINI_API_KEY saved.")


def _run_setup_credentials(backend: str) -> None:
    emit_setup("phase_start", id="credentials", codegen_backend=backend)
    try:
        if backend == "codex":
            if not _external_startup_disabled():
                _ensure_codex_auth()
        elif backend == "openai_api":
            _prompt_openai_api_key_if_needed()
            _load_local_env_files(ROOT)
        elif backend == "gemini_api":
            _prompt_gemini_api_key_if_needed()
            _load_local_env_files(ROOT)
        elif backend == "cursor_handoff":
            feed("🌊 Ocean: cursor_handoff — no Ocean-side LLM key required.")
        elif backend == "dry_plan_only":
            feed("🌊 Ocean: dry_plan_only — no LLM credential for codegen.")
    finally:
        emit_setup("phase_end", id="credentials")


# ---------------------------------------------------------------------------
# Workspace helpers
# ---------------------------------------------------------------------------

def _home_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _switch_root(new_root: Path) -> None:
    global ROOT, DOCS, LOGS, BACKEND, UI, DEVOPS, PROJECTS
    ROOT = new_root
    DOCS = ROOT / "docs"
    LOGS = ROOT / "logs"
    BACKEND = ROOT / "backend"
    UI = ROOT / "ui"
    DEVOPS = ROOT / "devops"
    PROJECTS = ROOT / "projects"


def _prepare_workspace_from_cwd() -> None:
    if os.getenv("OCEAN_DISABLE_WORKSPACE") in ("1", "true", "True"):
        return
    if os.getenv("OCEAN_USE_WORKSPACE") not in ("1", "true", "True"):
        return
    home = _home_repo_root()
    here = Path.cwd()
    if here == home or str(here).startswith(str(home)):
        return
    ws_name = f"ocean_{here.name}"
    dest = home / ws_name
    dest.mkdir(parents=True, exist_ok=True)
    skip = {".git", ".hg", ".svn", "__pycache__", ".pytest_cache", "venv", ".venv", "node_modules", "logs", ".mypy_cache"}

    def _ignore(d, names):  # noqa: ANN001
        return [n for n in names if n in skip]

    try:
        for item in here.iterdir():
            if item.name in skip:
                continue
            target = dest / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True, ignore=_ignore)
            elif item.is_file():
                try:
                    shutil.copy2(item, target)
                except Exception:
                    pass
        (dest / ".ocean_workspace").write_text(
            json.dumps({"source": str(here), "createdAt": datetime.now().isoformat()}, indent=2),
            encoding="utf-8",
        )
    except Exception as e:
        feed(f"🌊 Ocean: Workspace sync warning: {e}")
    try:
        os.chdir(dest)
        _switch_root(dest)
    except Exception as e:
        feed(f"🌊 Ocean: Failed to switch workspace: {e}")


# ---------------------------------------------------------------------------
# Project spec / logging helpers
# ---------------------------------------------------------------------------

def write_log(path: Path, *lines: str) -> None:
    ensure_repo_structure()
    with path.open("a", encoding="utf-8") as f:
        for line in lines:
            f.write(line.rstrip("\n") + "\n")


def _load_project_spec() -> Optional[dict]:
    path = DOCS / "project.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _save_project_spec(data: dict) -> Path:
    ensure_repo_structure()
    out = DOCS / "project.json"
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def _load_prd() -> Optional[str]:
    p = DOCS / "prd.md"
    if p.exists():
        try:
            return p.read_text(encoding="utf-8")
        except Exception:
            return None
    return None


def _autoprd_from_repo() -> str:
    name = Path.cwd().name
    summary = "Autogenerated from repository contents."
    kind = "web"
    goals: list[str] = []
    tech: list[str] = []

    def read_text(path: Path, limit: int = 100_000) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="ignore")[:limit] if path.exists() else ""
        except Exception:
            return ""

    readme = read_text(ROOT / "README.md")
    if readme:
        for line in readme.splitlines():
            ls = line.strip()
            if not ls:
                continue
            name = ls.lstrip("# ").strip() if ls.startswith("#") else name
            break
        paras = [p.strip() for p in readme.split("\n\n") if p.strip()]
        if paras:
            summary = paras[0].splitlines()[0][:200]

    app_py = read_text(ROOT / "backend" / "app.py")
    if "@app.get" in app_py and "/healthz" in app_py:
        kind = "web"
    for d in ["ui", "templates", "static"]:
        if (ROOT / d).exists():
            kind = "web"

    if (ROOT / "pyproject.toml").exists():
        tech.append("Python/pyproject")
    if (ROOT / "requirements.txt").exists():
        tech.append("requirements.txt")
    if (ROOT / "package.json").exists():
        tech.append("Node/package.json")
    if (ROOT / "Dockerfile").exists():
        tech.append("Dockerfile")

    if "test" in readme.lower():
        goals.append("testing enabled")
    if "docker" in readme.lower():
        goals.append("containerized")
    if "fastapi" in app_py.lower():
        goals.append("fastapi backend")

    lines = [
        f"# {name}", "",
        "## Summary", summary or "Project initialized under Ocean.", "",
        "## Goals",
        *([f"- {g}" for g in goals] if goals else ["- ship", "- reliability", "- clarity"]),
        "", "## Detected",
        f"- Kind: {kind}",
        f"- Tech: {', '.join(tech) if tech else '(unknown)'}",
    ]
    return "\n".join(lines) + "\n"


def _parse_prd(prd_text: str) -> dict:
    lines = [line.rstrip() for line in prd_text.splitlines()]
    name = "My Project"
    description = ""
    kind = "web"
    goals: list[str] = []
    constraints: list[str] = []
    start_idx = 0

    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if line.startswith("#"):
            name = line.lstrip("# ").strip() or name
        else:
            name = line.strip()
        start_idx = i + 1
        break

    for line in lines[start_idx:]:
        if line.strip():
            description = line.strip()
            break

    blob = prd_text.lower()
    if any(k in blob for k in ["fastapi", "endpoint", "api"]):
        kind = "api"
    if any(k in blob for k in ["ui", "frontend", "web", "html", "react"]):
        kind = "web"
    if any(k in blob for k in ["cli", "command line", "terminal"]):
        kind = "cli"

    current = None
    for line in lines:
        low = line.lower()
        if low.startswith("## goals"):
            current = "goals"; continue
        if low.startswith("## constraints"):
            current = "constraints"; continue
        if low.startswith("## "):
            current = None
        if line.strip().startswith("-") and current:
            item = line.lstrip("- ").strip()
            (goals if current == "goals" else constraints).append(item)

    return {"name": name, "kind": kind, "description": description, "goals": goals, "constraints": constraints}


# ---------------------------------------------------------------------------
# Prompt helpers
# ---------------------------------------------------------------------------

def _noninteractive_prompt_answer(default: str, choices: Optional[list[str]]) -> str:
    if default:
        return default
    if choices:
        return choices[0]
    return ""


def _ask(label: str, default: str = "", choices: Optional[list[str]] = None) -> str:
    if os.getenv("OCEAN_ALLOW_QUESTIONS", "1") in ("0", "false", "False"):
        return default or (choices[0] if choices else "")
    if _is_test_env():
        return Prompt.ask(label, default=default, choices=choices)
    if not sys.stdin.isatty():
        return _noninteractive_prompt_answer(default, choices)
    if os.getenv("OCEAN_SIMPLE_FEED") == "1":
        console.print(f"[bold blue]🌊 OCEAN:[/bold blue] {label}")
        if choices:
            console.print(f"[dim]Choices: {', '.join(choices)}[/dim]")
        try:
            ans = input("You> ").strip()
        except EOFError:
            ans = ""
        if not ans:
            ans = default
        if choices and ans not in choices:
            console.print(f"[yellow]Choose one of: {', '.join(choices)}[/yellow]")
            return _ask(label, default, choices)
        return ans
    hint = f" [choices: {', '.join(choices)}]" if choices else ""
    while True:
        try:
            ans = typer.prompt(f"{label}{hint}", default=default)
        except (EOFError, Abort):
            ans = _noninteractive_prompt_answer(default, choices)
        if choices and ans not in choices:
            console.print(f"[yellow]Choose one of: {', '.join(choices)}[/yellow]")
            continue
        return ans


def _prompt_project_directory_if_needed(log: Path) -> None:
    if _is_test_env():
        return
    if os.getenv("OCEAN_SKIP_REPO_PROMPT", "").lower() in ("1", "true", "yes"):
        return
    try:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return
    except Exception:
        return
    emit_setup("phase_start", id="project_root")
    cwd = Path.cwd()
    feed(f"🌊 Ocean: Project directory: {cwd}")
    choice = _ask("[1] Use current directory  |  [2] Paste absolute path", default="1", choices=["1", "2"])
    if choice == "2":
        raw = _ask("Absolute path", default="").strip()
        if raw:
            dest = Path(raw).expanduser().resolve()
            if dest.is_dir():
                try:
                    os.chdir(dest)
                    _switch_root(dest)
                    ensure_repo_structure()
                    feed(f"🌊 Ocean: Project root → {dest}")
                    write_log(log, "[OCEAN] Switched project root", str(dest))
                except Exception as e:
                    feed(f"🌊 Ocean: Could not switch root: {e}")
    emit_setup("phase_end", id="project_root")


# ---------------------------------------------------------------------------
# Main entry point — the one experience
# ---------------------------------------------------------------------------

@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: Optional[bool] = typer.Option(None, "--version", is_eager=True),
):
    if version:
        rprint(f"ocean {__version__}")
        raise typer.Exit(code=0)
    os.environ.setdefault("RICH_NO_COLOR", "1")
    os.environ.setdefault("OCEAN_SIMPLE_FEED", "1")
    os.environ.setdefault("OCEAN_USE_CREWAI", "0")
    os.environ.setdefault("OCEAN_REFRESH_PRD", "0")
    try:
        _prepare_workspace_from_cwd()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# loop — autonomous worker mode
# ---------------------------------------------------------------------------

@app.command(name="loop", help="Autonomous improvement loop worker")
def loop_cmd(
    interval: Optional[int] = typer.Option(None, "--interval", help="Seconds between rounds"),
    max_rounds: Optional[int] = typer.Option(None, "--max-rounds", help="Stop after N rounds"),
):
    """Propose → execute via LLM → test → repeat."""
    ensure_repo_structure()
    _hydrate_tokens()
    _load_local_env_files(ROOT)

    # Auto-select Gemini when key is present and no backend is explicitly set
    if not _backend_choice_is_fixed(ROOT):
        gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if gemini_key:
            save_prefs({"codegen_backend": "gemini_api"}, ROOT)
            set_codegen_backend_env("gemini_api")

    apply_backend_env_from_prefs(ROOT)
    backend = get_codegen_backend(ROOT)
    masked_key = ""
    if backend == "gemini_api":
        k = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "")
        masked_key = f" (key: {k[:8]}…)" if k else " (no key)"
    feed(f"🌊 Ocean v{__version__} — backend: {backend}{masked_key}")

    env_max = (os.getenv("OCEAN_LOOP_MAX_ROUNDS") or "").strip()
    if max_rounds is None and env_max.isdigit():
        max_rounds = int(env_max)
    if max_rounds is None and _is_test_env():
        max_rounds = 1
    if interval is not None:
        from .core.autonomy import set_interval_seconds
        set_interval_seconds(interval, ROOT)

    from .core.default_session import run_autonomous_loop
    run_autonomous_loop(ROOT, feed_fn=feed, max_rounds=max_rounds, interval=interval)
    feed("🌊 Ocean: loop done.")


# ---------------------------------------------------------------------------
# chat — backward-compat entry (calls run_default_session)
# ---------------------------------------------------------------------------

@app.command(name="chat", help="Chat session → autonomous loop")
def chat(
    prd: Optional[str] = typer.Option(None, "--prd"),
    no_loop: bool = typer.Option(False, "--no-loop"),
    repl: bool = typer.Option(False, "--repl", "--interactive"),
    full: bool = typer.Option(False, "--full"),
    quick: bool = typer.Option(False, "--quick"),
    stage: bool = typer.Option(True, "--stage/--no-stage"),
    prod: bool = typer.Option(False, "--prod"),
):
    ensure_repo_structure()
    _hydrate_tokens()
    _load_local_env_files(ROOT)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    log = LOGS / f"session-{ts}.log"
    write_log(log, "OCEAN session started", datetime.now().isoformat())
    events_file = LOGS / f"events-{ts}.jsonl"
    os.environ["OCEAN_EVENTS_FILE"] = str(events_file)
    try:
        events_file.touch(exist_ok=True)
    except Exception:
        pass
    if full:
        feed("🌊 Ocean: Crew assembled (legacy --full mode; use `ocean` for the modern loop).")
    from .core.default_session import run_default_session
    if not full and prd is None:
        from .backends import apply_backend_env_from_prefs
        from .core.default_session import run_default_repl

        apply_backend_env_from_prefs(ROOT)
        run_default_repl(
            ROOT,
            feed_fn=feed,
            no_loop=no_loop,
            allow_in_test=True,
            loop_in_background=not repl,
            use_advisor=True,
        )
        feed("🌊 Ocean: Session complete.")
        return
    run_default_session(cwd=ROOT, prd=prd, no_loop=no_loop, repl=repl, log=log)


# ---------------------------------------------------------------------------
# chat-repl — standalone advisor REPL
# ---------------------------------------------------------------------------

@app.command(name="chat-repl", help="Standalone advisor REPL (free-text chat)")
def chat_repl():
    ensure_repo_structure()
    _hydrate_tokens()
    _load_local_env_files(ROOT)
    apply_backend_env_from_prefs(ROOT)
    from .core.default_session import run_default_repl

    run_default_repl(
        ROOT,
        feed_fn=feed,
        no_loop=True,
        allow_in_test=True,
        loop_in_background=False,
        use_advisor=True,
    )


# ---------------------------------------------------------------------------
# crew, clarify — utility commands
# ---------------------------------------------------------------------------

@app.command(name="crew", help="Show agent crew cards")
def crew():
    ensure_repo_structure()
    feed("🌊 Ocean: Crew assembled.")
    sys.stdout.write(crew_cards_plain_text(search_start=ROOT) + "\n")
    sys.stdout.flush()


@app.command(name="clarify", help="Capture project intent, save docs/project.json")
def clarify():
    ensure_repo_structure()
    log = session_log_path()
    _do_clarify(log)


# ---------------------------------------------------------------------------
# cycle — run one autonomous cycle
# ---------------------------------------------------------------------------

@app.command(name="cycle", help="Run one autonomous cycle (inbox → plan → execute)")
def cycle_once(
    max_tokens: Optional[int] = typer.Option(None, "--max-tokens"),
):
    ensure_repo_structure()
    _load_local_env_files(ROOT)
    apply_backend_env_from_prefs(ROOT)
    if not os.getenv("OCEAN_EVENTS_FILE"):
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        events_file = LOGS / f"events-{timestamp}.jsonl"
        os.environ["OCEAN_EVENTS_FILE"] = str(events_file)
        try:
            events_file.touch(exist_ok=True)
        except Exception:
            pass
    res = run_cycle(root=ROOT, docs_dir=DOCS, max_tokens=max_tokens)
    if not res.ok:
        feed(f"🌊 Ocean: cycle failed — {res.message}")
        raise typer.Exit(code=1)
    raise typer.Exit(code=0)


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

@app.command(name="mcp-server", help="Run Ocean as a stdio MCP server for Cursor/Codex")
def mcp_server():
    from .mcp_server import main as run_mcp_server
    run_mcp_server()


# ---------------------------------------------------------------------------
# _do_clarify — used by REPL `plan` command
# ---------------------------------------------------------------------------

def _do_clarify(log: Path) -> None:
    ensure_repo_structure()
    feed("🌊 Ocean: Preparing project context…")
    prd = None
    if os.getenv("OCEAN_REFRESH_PRD") not in ("0", "false", "False"):
        feed("🌊 Ocean: Synthesizing PRD from repository context…")
        prd = _autoprd_from_repo()
        (DOCS / "prd.md").write_text(prd, encoding="utf-8")
        write_log(log, "[OCEAN] PRD synthesized from repo (refresh)")
    else:
        prd = _load_prd()
        if not prd:
            feed("🌊 Ocean: No PRD found — synthesizing from repo…")
            prd = _autoprd_from_repo()
            (DOCS / "prd.md").write_text(prd, encoding="utf-8")
    if prd:
        (DOCS / "prd.md").write_text(prd, encoding="utf-8")

    inferred = _parse_prd(prd or "")
    name = inferred.get("name") or _ask("Project name?", default="My Project")
    kind = inferred.get("kind") or _ask("Project type?", choices=["web", "api", "cli", "mobile", "desktop"], default="web")
    description = inferred.get("description") or _ask("Short description?", default="")
    goals = ", ".join(inferred.get("goals") or []) or _ask("Goals?", default="prototype, learn, ship")
    constraints = ", ".join(inferred.get("constraints") or []) or _ask("Constraints?", default="")

    name_s = name.strip()
    desc_s = description.strip()
    goals_list = [g.strip() for g in goals.split(",") if g.strip()]
    vision_default = desc_s or (goals_list[0] if goals_list else "Ship a focused, high-quality version.")
    ai_id_default = f"Your coding partner on **{name_s or 'this project'}** — Ocean routes the crew; you steer goals."

    _no_extras = _is_test_env() or os.getenv("OCEAN_ALLOW_QUESTIONS", "1") in ("0", "false", "False")
    vision = vision_default if _no_extras else _ask("Vision — what does done look like?", default=vision_default).strip()
    ai_identity = ai_id_default if _no_extras else _ask("AI role/tone?", default=ai_id_default).strip()

    spec = {
        "name": name_s,
        "kind": kind.strip().lower(),
        "description": desc_s,
        "goals": goals_list,
        "constraints": [c.strip() for c in constraints.split(",") if c.strip()],
        "vision": vision,
        "ai_identity": ai_identity,
        "createdAt": datetime.now().isoformat(),
    }
    errors: list[str] = []
    if not spec["name"]:
        errors.append("name must be non-empty")
    if spec["kind"] not in {"web", "api", "cli", "mobile", "desktop"}:
        errors.append("kind must be one of: web, api, cli, mobile, desktop")
    if errors:
        feed("🌊 Ocean: ❌ Invalid project spec: " + "; ".join(errors))
        raise typer.Exit(code=1)

    out = _save_project_spec(spec)
    write_log(log, "[OCEAN] Clarification complete.", json.dumps(spec))
    feed("🌊 Ocean: ✅ Project spec saved.")
    feed(f"🌊 Ocean: Name: {spec['name']}  Kind: {spec['kind']}  Goals: {', '.join(spec['goals'])}")
    feed(f"🌊 Ocean: Vision: {spec['vision']}")
    feed(f"🌊 Ocean: Saved → {out}")


# ---------------------------------------------------------------------------
# Loop helpers (called by default_session via `c.<method>`)
# ---------------------------------------------------------------------------

def _proposal_to_instruction(p: "Any") -> str:
    return (
        f"# Task: {p.title}\n\n"
        f"**Requested by:** {p.persona}\n"
        f"**Effort:** {p.effort}\n"
        f"**Scope:** {p.scope}\n\n"
        f"## Rationale\n{p.rationale}\n\n"
        f"## User Value\n{p.user_value}\n\n"
        f"## Acceptance Criteria\n{p.acceptance}\n\n"
        f"## Risks\n{p.risks}\n"
    )


def _run_tests(cwd: Path) -> str:
    try:
        env = os.environ.copy()
        workspace = cwd / "workspace"
        if workspace.is_dir():
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(workspace) + (os.pathsep + existing if existing else "")
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=no", "--no-header"],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = (result.stdout + result.stderr).strip()
        for line in reversed(out.splitlines()):
            line = line.strip()
            if "passed" in line or "failed" in line or "error" in line:
                return line
        return "no tests" if result.returncode == 5 else (out.splitlines()[-1] if out else "no tests")
    except Exception as exc:
        return f"error: {exc}"


def _save_verification(cwd: Path, round_id: str, status: str) -> None:
    path = cwd / ".ocean" / "last_verification.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"round_id": round_id, "status": status, "ts": datetime.now().isoformat()}) + "\n",
        encoding="utf-8",
    )


def _remove_conflicting_generated_tests(workspace: Path, rel_paths: "Any") -> None:
    incoming = [Path(str(p)) for p in rel_paths]
    test_names = {p.name for p in incoming if p.name.startswith("test_") and p.suffix == ".py"}
    if not test_names:
        return
    incoming_norm = {str(p).replace("\\", "/") for p in incoming}
    for name in test_names:
        for existing in workspace.rglob(name):
            if not existing.is_file():
                continue
            rel = str(existing.relative_to(workspace)).replace("\\", "/")
            if rel in incoming_norm:
                continue
            try:
                existing.unlink()
                feed(f"🌊 Ocean: removed stale generated test workspace/{rel}")
            except OSError:
                pass


def _write_build_result(build_result: dict, cwd: Path) -> None:
    workspace = cwd / "workspace"
    workspace.mkdir(exist_ok=True)
    _remove_conflicting_generated_tests(workspace, build_result.keys())
    for rel_path, content in build_result.items():
        out = workspace / rel_path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")
        feed(f"🌊 Ocean: ✅ workspace/{rel_path}")


def _emit_round_to_chat(cwd: Path, result: "Any", test_status: str = "") -> None:
    try:
        from .product_chat import append_chat
        team_messages = [
            {
                "actor_id": p.persona.lower(),
                "actor_name": p.persona,
                "role": "Proposal",
                "phase": "round",
                "body": f"[{p.effort}] {p.title}\n{p.why_now}",
                "artifacts": [],
            }
            for p in result.ranked_queue
        ]
        append_chat(cwd, {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "message": f"🌊 Round {result.round_id}",
            "response": result.synthesis_notes + (f"\nBuild: {test_status}" if test_status else ""),
            "screenshots": [],
            "test_notes": test_status,
            "file_updates": [],
            "team_messages": team_messages,
            "job_plan": None,
            "advisor": None,
        })
    except Exception:
        pass


def _check_llm_ready() -> bool:
    backend = get_codegen_backend()
    if backend == "gemini_api":
        if os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip():
            feed("🌊 Ocean: LLM ✅ gemini_api")
            return True
        feed("🌊 Ocean: LLM ✗ gemini_api selected but no key set")
        return False
    if backend == "openai_api":
        if os.getenv("OPENAI_API_KEY", "").strip():
            feed("🌊 Ocean: LLM ✅ openai_api")
            return True
        feed("🌊 Ocean: LLM ✗ openai_api — OPENAI_API_KEY not set")
        return False
    if backend == "claude":
        try:
            from . import claude_exec as _ce
            if _ce.available():
                feed(f"🌊 Ocean: LLM ✅ claude CLI")
                return True
        except Exception:
            pass
        feed("🌊 Ocean: LLM ✗ claude CLI not on PATH")
        return False
    if backend == "codex":
        if codex_exec.available():
            feed("🌊 Ocean: LLM ✅ codex CLI")
            return True
        feed("🌊 Ocean: LLM ✗ codex CLI not on PATH")
        return False
    feed(f"🌊 Ocean: LLM — backend={backend}")
    return False


# ---------------------------------------------------------------------------
# Codex e2e probe (used by default_session for codex backend only)
# ---------------------------------------------------------------------------

def _codex_e2e_probe_for_chat(*, fatal: Optional[bool] = None) -> None:
    if get_codegen_backend() != "codex" or _external_startup_disabled():
        return
    if fatal is None:
        fatal = os.getenv("OCEAN_STRICT_CODEX", "0") in ("1", "true", "True")
    try:
        ok, detail, category = _codex_e2e_test(timeout=8)
    except Exception:
        ok, detail, category = False, "unknown error", None
    if ok:
        return
    if not fatal:
        feed(f"🌊 Ocean: ⚠️ Codex exec probe failed ({category or 'unknown'}) — {detail}. Continuing.")
        return
    feed(f"🌊 Ocean: ❌ Codex exec unavailable — {detail}. Fix auth or switch backend.")
    raise typer.Exit(code=2)


def _codex_e2e_test(timeout: int = 8) -> tuple[bool, str, Optional[str]]:
    codex = shutil.which("codex")
    if not codex:
        return False, "codex not found", None
    try:
        cmd = [codex, "exec", "--cd", str(Path.cwd()), "Return ONLY JSON object {}."]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        combined = (result.stdout or "") + (result.stderr or "")
        if "{}" in combined or result.returncode == 0:
            return True, "ok", None
        t = combined.lower()
        if any(k in t for k in ["quota", "billing", "credit"]):
            return False, "quota/billing issue", "quota_billing"
        if "429" in t or "rate limit" in t:
            return False, "rate limited", "rate_limit"
        if any(k in t for k in ["401", "403", "unauthorized"]):
            return False, "auth/permission", "auth_permission"
        return False, combined[:200], "unknown_exec_failure"
    except subprocess.TimeoutExpired:
        return False, "timeout", None
    except Exception as e:
        return False, str(e), None


# ---------------------------------------------------------------------------
# Commands: ingest, status, doctor, release
# ---------------------------------------------------------------------------

@app.command(help="Add a note to the autonomous inbox")
def ingest(
    message: str = typer.Argument(..., help="Product idea, feedback, or note"),
    attach: list[Path] = typer.Option([], "--attach", "-a", help="Attach file path (repeatable)"),
):
    ensure_repo_structure()
    paths = [p for p in attach if p]
    p = ingest_message(message, paths, cwd=ROOT)
    feed(f"🌊 Ocean: inbox ← {p.name}")


@app.command(help="Show autonomous runtime state (.ocean/) and inbox depth")
def status():
    ensure_repo_structure()
    rprint(format_status_text(cwd=ROOT))


@app.command(help="Diagnose environment and backend readiness")
def doctor(
    explain: bool = typer.Option(False, "--explain", help="Describe Doctor vs crew agents"),
):
    if explain:
        console.print(
            "[dim]Ocean Doctor is preflight diagnostics (backend, keys, sandbox). "
            "It is not a crew agent. "
            "Product loop cast: Captain, Scrooge, Edna, Q, Mario. "
            "Legacy full-planner crew: Moroni, Q, Edna, Mario, Tony.[/dim]"
        )
    _run_doctor_quick()


def _run_doctor_quick() -> None:
    table = Table(title="🔍 Ocean Doctor")
    table.add_column("Check", style="cyan")
    table.add_column("Result", style="green")
    table.add_row("ocean binary", shutil.which("ocean") or "(not on PATH)")
    table.add_row("codegen backend", get_codegen_backend())

    gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    gemini_status = f"set (prefix: {gemini_key[:8]}…)" if gemini_key else "not set"
    table.add_row("GEMINI_API_KEY", gemini_status)

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    table.add_row("OPENAI_API_KEY", f"set (prefix: {openai_key[:8]}…)" if openai_key else "not set")

    codex_path = shutil.which("codex")
    table.add_row("codex CLI", codex_path or "not found")
    if codex_path:
        try:
            out = subprocess.run(["codex", "--version"], capture_output=True, text=True, timeout=5)
            table.add_row("codex --version", (out.stdout or out.stderr).strip() or "ok")
        except Exception as e:
            table.add_row("codex --version", f"error: {e}")

    project_json = (Path.cwd() / "docs" / "project.json").exists()
    table.add_row("docs/project.json", "✅ found" if project_json else "missing (will be created on first run)")
    prd = (Path.cwd() / "docs" / "prd.md").exists()
    table.add_row("docs/prd.md", "✅ found" if prd else "missing (use `ocean ingest <goal>` to set)")
    console.print(table)


@app.command(help="Create a release commit and tag")
def release(
    tag: str = typer.Option("v1", "--tag", help="Tag name (e.g., v1-web-tictactoe)"),
    push: bool = typer.Option(False, "--push/--no-push", help="Push to origin after tagging"),
):
    ensure_repo_structure()
    if os.getenv("OCEAN_ALLOW_QUESTIONS", "1") not in ("0", "false", "False"):
        if not Confirm.ask(f"Create release with tag '{tag}'?", default=True):
            console.print("[yellow]Release canceled.[/yellow]")
            raise typer.Exit(code=0)
    for cmd in [["git", "add", "-A"], ["git", "commit", "-m", f"chore(release): {tag}"], ["git", "tag", tag]]:
        code = subprocess.call(cmd)
        if code != 0:
            console.print(f"[red]❌ Command failed:[/red] {' '.join(cmd)}")
            raise typer.Exit(code=code)
    if push:
        code = subprocess.call(["git", "push", "--follow-tags", "origin"])
        if code != 0:
            console.print("[red]❌ git push failed.[/red]")
            raise typer.Exit(code=code)
        console.print(f"✅ [green]Release created, tagged, and pushed:[/green] {tag}")
    else:
        console.print(f"✅ [green]Release created and tagged:[/green] {tag}")
        raise typer.Exit(code=0)


def classify_codex_exec_failure(combined_text: str) -> Optional[str]:
    if not (combined_text or "").strip():
        return None
    t = combined_text.lower()
    if any(n in t for n in ("quota", "billing", "credit", "balance", "payment required", "insufficient", "out of credits", "no credits", "usage limit", "spend limit")):
        return "quota_billing"
    if any(n in t for n in ("429", "rate limit", "too many requests")):
        return "rate_limit"
    if any(n in t for n in ("401", "403", "unauthorized", "forbidden", "invalid token", "token expired", "not authenticated")):
        return "auth_permission"
    return "unknown_exec_failure"


def entrypoint() -> None:
    if len(sys.argv) == 1:
        sys.argv.append("chat")
    app()


if __name__ == "__main__":
    app()
