from __future__ import annotations

from pathlib import Path


def test_write_build_result_removes_stale_duplicate_test_modules(tmp_path: Path, monkeypatch) -> None:
    from ocean import cli as cli_mod

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    stale = workspace / "test_counter.py"
    stale.write_text("def test_old(): pass\n", encoding="utf-8")

    messages: list[str] = []
    monkeypatch.setattr(cli_mod, "feed", messages.append)

    cli_mod._write_build_result(
        {
            "counter.py": "VALUE = 1\n",
            "tests/test_counter.py": "def test_new(): pass\n",
        },
        tmp_path,
    )

    assert not stale.exists()
    assert (workspace / "tests" / "test_counter.py").exists()
    assert any("removed stale generated test" in msg for msg in messages)


def test_run_tests_adds_workspace_to_pythonpath(tmp_path: Path) -> None:
    from ocean import cli as cli_mod

    workspace = tmp_path / "workspace"
    tests = workspace / "tests"
    tests.mkdir(parents=True)
    (workspace / "counter.py").write_text("VALUE = 3\n", encoding="utf-8")
    (tests / "test_counter.py").write_text(
        "from counter import VALUE\n\n"
        "def test_value():\n"
        "    assert VALUE == 3\n",
        encoding="utf-8",
    )

    assert "passed" in cli_mod._run_tests(tmp_path)
