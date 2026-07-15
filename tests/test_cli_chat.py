from typer.testing import CliRunner
from rich.table import Table

from ocean.cli import app, entrypoint


runner = CliRunner()


def test_entrypoint_bare_adds_chat_subcommand(monkeypatch):
    import ocean.cli as cli_mod

    recorded: list[list[str]] = []

    def capture_app() -> None:
        recorded.append(list(cli_mod.sys.argv))

    monkeypatch.setattr(cli_mod, "app", capture_app)
    monkeypatch.setattr(cli_mod.sys, "argv", ["ocean"])
    cli_mod.entrypoint()
    assert cli_mod.sys.argv == ["ocean", "chat"]
    assert recorded == [["ocean", "chat"]]


def test_entrypoint_with_args_untouched(monkeypatch):
    import ocean.cli as cli_mod

    recorded: list[list[str]] = []

    def capture_app() -> None:
        recorded.append(list(cli_mod.sys.argv))

    monkeypatch.setattr(cli_mod, "app", capture_app)
    monkeypatch.setattr(cli_mod.sys, "argv", ["ocean", "--version"])
    cli_mod.entrypoint()
    assert cli_mod.sys.argv == ["ocean", "--version"]
    assert recorded == [["ocean", "--version"]]


def test_ask_non_tty_skips_rich_prompt_outside_pytest(monkeypatch):
    """Agent shells often have no TTY; Rich Prompt EOF prints Aborted — use defaults."""
    import ocean.cli as cli_mod
    from rich.prompt import Prompt

    def boom(*_a, **_k):
        raise AssertionError("Prompt.ask must not run when stdin is non-TTY outside pytest")

    monkeypatch.setattr(Prompt, "ask", boom)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("OCEAN_TEST", raising=False)
    monkeypatch.setattr(cli_mod.sys.stdin, "isatty", lambda: False)
    monkeypatch.setenv("OCEAN_ALLOW_QUESTIONS", "1")

    assert cli_mod._ask("label", default="hello") == "hello"
    assert cli_mod._ask("pick", choices=["a", "b"], default="") == "a"


def test_chat_non_interactive(monkeypatch, tmp_path):
    # Simulate a non-interactive run by patching Rich prompts
    from ocean import cli as cli_mod
    from rich.prompt import Prompt

    answers = {
        "name": "Test Project",
        "kind": "web",
        "description": "A test",
        "goals": "ship",
        "constraints": "none",
    }

    def fake_prompt(text, default=None, choices=None):
        if "Project name" in text:
            return answers["name"]
        if "Project type" in text:
            return answers["kind"]
        if "description" in text:
            return answers["description"]
        if "goals" in text:
            return answers["goals"]
        if "constraints" in text:
            return answers["constraints"]
        return default

    monkeypatch.setattr(Prompt, "ask", fake_prompt)

    # Run chat command and assert it completes
    # Disable codex during unit test to avoid external dependency
    monkeypatch.setenv("OCEAN_DISABLE_CODEX", "1")
    monkeypatch.setenv("OCEAN_SIMPLE_FEED", "1")
    monkeypatch.setenv("OCEAN_SKIP_REPO_PROMPT", "1")
    r = runner.invoke(app, ["chat", "--full"])  # legacy wizard path
    assert r.exit_code == 0
    assert "Crew assembled" in r.output


def test_chat_default_path_smoke(monkeypatch, tmp_path):
    import ocean.cli as cli_mod

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_mod, "ROOT", tmp_path)
    monkeypatch.setattr(cli_mod, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(cli_mod, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(cli_mod, "BACKEND", tmp_path / "backend")
    monkeypatch.setattr(cli_mod, "UI", tmp_path / "ui")
    monkeypatch.setattr(cli_mod, "DEVOPS", tmp_path / "devops")
    monkeypatch.setattr(cli_mod, "PROJECTS", tmp_path / "projects")
    monkeypatch.setenv("OCEAN_DISABLE_CODEX", "1")
    monkeypatch.setenv("OCEAN_SIMPLE_FEED", "1")
    monkeypatch.setenv("OCEAN_SKIP_BACKEND_PROMPT", "1")
    monkeypatch.setenv("OCEAN_SKIP_REPO_PROMPT", "1")
    monkeypatch.setenv("OCEAN_SKIP_MODEL_PROMPT", "1")
    monkeypatch.setenv("OCEAN_ALLOW_QUESTIONS", "0")
    monkeypatch.setenv("OCEAN_TEST", "1")

    r = runner.invoke(app, ["chat", "--no-loop"])
    assert r.exit_code == 0
    assert "Session complete" in r.output
    assert (tmp_path / "docs" / "project.json").exists()


def test_chat_repl_flag_uses_interactive_repl(monkeypatch, tmp_path):
    import ocean.cli as cli_mod

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_mod, "ROOT", tmp_path)
    monkeypatch.setattr(cli_mod, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(cli_mod, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(cli_mod, "BACKEND", tmp_path / "backend")
    monkeypatch.setattr(cli_mod, "UI", tmp_path / "ui")
    monkeypatch.setattr(cli_mod, "DEVOPS", tmp_path / "devops")
    monkeypatch.setattr(cli_mod, "PROJECTS", tmp_path / "projects")
    monkeypatch.setenv("OCEAN_DISABLE_CODEX", "1")
    monkeypatch.setenv("OCEAN_SIMPLE_FEED", "1")
    monkeypatch.setenv("OCEAN_SKIP_BACKEND_PROMPT", "1")
    monkeypatch.setenv("OCEAN_SKIP_REPO_PROMPT", "1")
    monkeypatch.setenv("OCEAN_ALLOW_QUESTIONS", "0")
    monkeypatch.setenv("OCEAN_TEST", "1")

    r = runner.invoke(app, ["chat", "--repl", "--no-loop"], input="exit\n")

    assert r.exit_code == 0
    assert "Chat ready" in r.output


def test_chat_default_skips_legacy_crew_wizard(monkeypatch, tmp_path):
    """Default ``chat`` (no ``--full``) uses core onboarding, not the legacy crew dump."""
    from ocean import cli as cli_mod

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_mod, "ROOT", tmp_path)
    monkeypatch.setattr(cli_mod, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(cli_mod, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(cli_mod, "BACKEND", tmp_path / "backend")
    monkeypatch.setattr(cli_mod, "UI", tmp_path / "ui")
    monkeypatch.setattr(cli_mod, "DEVOPS", tmp_path / "devops")
    monkeypatch.setattr(cli_mod, "PROJECTS", tmp_path / "projects")
    monkeypatch.setenv("OCEAN_DISABLE_CODEX", "1")
    monkeypatch.setenv("OCEAN_SIMPLE_FEED", "1")
    monkeypatch.setenv("OCEAN_SKIP_BACKEND_PROMPT", "1")
    monkeypatch.setenv("OCEAN_SKIP_REPO_PROMPT", "1")
    monkeypatch.setenv("OCEAN_ALLOW_QUESTIONS", "0")
    monkeypatch.setenv("OCEAN_TEST", "1")

    r = runner.invoke(app, ["chat", "--no-loop"])

    assert r.exit_code == 0
    assert "Session complete" in r.output
    assert "Crew assembled" not in r.output


def test_chat_repl_treats_free_text_as_chat(monkeypatch, tmp_path):
    from ocean import cli as cli_mod
    from ocean import product_chat as product_chat_mod

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_mod, "ROOT", tmp_path)
    monkeypatch.setattr(cli_mod, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(cli_mod, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(cli_mod, "BACKEND", tmp_path / "backend")
    monkeypatch.setattr(cli_mod, "UI", tmp_path / "ui")
    monkeypatch.setattr(cli_mod, "DEVOPS", tmp_path / "devops")
    monkeypatch.setattr(cli_mod, "PROJECTS", tmp_path / "projects")
    monkeypatch.setenv("OCEAN_SIMPLE_FEED", "1")

    calls: list[tuple[object, str, bool]] = []

    def fake_product_chat(root, message, *, use_advisor=True):
        calls.append((root, message, use_advisor))
        return {"response": "agent reply: I can make the command from that."}

    monkeypatch.setattr(product_chat_mod, "product_chat", fake_product_chat)

    r = runner.invoke(app, ["chat-repl"], input="hey there\nexit\n")

    assert r.exit_code == 0
    assert len(calls) == 1
    assert calls[0][1:] == ("hey there", True)
    assert "agent reply: I can make the command from that." in r.output
    assert "Unknown command" not in r.output


def test_clarify_command():
    r = runner.invoke(app, ["--help"])
    assert r.exit_code == 0
    assert "clarify" in r.output


def test_crew_command():
    r = runner.invoke(app, ["--help"])
    assert r.exit_code == 0
    assert "crew" in r.output


def test_doctor_command_is_listed():
    r = runner.invoke(app, ["doctor", "--help"])
    assert r.exit_code == 0


def test_doctor_explain_names_product_loop_cast(monkeypatch):
    from ocean import cli as cli_mod

    monkeypatch.setattr(cli_mod, "_run_doctor_quick", lambda full=False: None)

    r = runner.invoke(app, ["doctor", "--explain"])
    assert r.exit_code == 0
    assert "Product loop cast: Captain, Scrooge, Edna, Q, Mario" in r.output
    assert "Legacy full-planner crew: Moroni, Q, Edna, Mario, Tony" in r.output


def test_feed_console_print_renders_rich_tables(capsys):
    from ocean import cli as cli_mod

    table = Table(title="Doctor")
    table.add_column("Check")
    table.add_column("Result")
    table.add_row("codex", "ok")

    cli_mod.console.print(table)
    output = capsys.readouterr().out

    assert "<rich.table.Table" not in output
    assert "Doctor" in output
    assert "codex" in output
    assert "ok" in output


def test_load_local_env_files_reads_env_local(monkeypatch, tmp_path):
    from ocean import cli as cli_mod

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (tmp_path / ".env.local").write_text("GEMINI_API_KEY=test-local-key\n", encoding="utf-8")

    cli_mod._load_local_env_files(tmp_path)

    assert cli_mod.os.getenv("GEMINI_API_KEY") == "test-local-key"


def test_fallback_response_is_short_and_actionable(tmp_path):
    """_fallback_response must guide the user, not dump internal config jargon."""
    from ocean.product_chat import _fallback_response

    msg = _fallback_response({"message": "hello", "screenshots": []})

    assert "ocean doctor" in msg
    assert "GEMINI_API_KEY" in msg or "OPENAI_API_KEY" in msg
    assert "reasoning CLI" not in msg
    assert "advisor prompt" not in msg
    assert len(msg) < 300
