from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ocean import pty_harness

REPO_ROOT = Path(__file__).resolve().parents[1]


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


@pytest.mark.skipif(sys.platform == "win32", reason="process groups target POSIX here")
def test_pty_cleanup_terminates_child_process_group() -> None:
    script = (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(f'GRANDCHILD={p.pid}', flush=True)\n"
        "time.sleep(60)\n"
    )
    result = pty_harness.run_under_pty(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        timeout_s=0.8,
    )
    match = re.search(r"GRANDCHILD=(\d+)", result.output)
    assert match, result.output

    grandchild_pid = int(match.group(1))
    for _ in range(20):
        if not _pid_alive(grandchild_pid):
            break
        time.sleep(0.1)
    assert not _pid_alive(grandchild_pid)


def test_codex_wrap_interval_worker_is_bounded(monkeypatch) -> None:
    from ocean import codex_wrap

    started: list[_FakePopen] = []

    class _Pipe:
        def write(self, _text: str) -> None:
            pass

        def flush(self) -> None:
            pass

        def readline(self) -> str:
            return ""

        def close(self) -> None:
            pass

    class _FakePopen:
        def __init__(self, argv: list[str], **_kwargs: object) -> None:
            self.argv = argv
            self.stdin = _Pipe()
            self.stdout = _Pipe()
            self.stderr = None
            self.returncode: int | None = None
            self.terminated = False
            started.append(self)

        def poll(self) -> int | None:
            if "loop" in self.argv:
                return None if not self.terminated else -15
            return self.returncode

        def wait(self, timeout: float | None = None) -> int:
            if "chat" in self.argv:
                time.sleep(0.05)
                self.returncode = 0
                return 0
            deadline = time.monotonic() + (timeout or 0)
            while self.poll() is None and (timeout is None or time.monotonic() < deadline):
                time.sleep(0.01)
            if self.poll() is None:
                raise subprocess.TimeoutExpired(self.argv, timeout)
            return self.poll() or 0

        def terminate(self) -> None:
            self.terminated = True
            self.returncode = -15

        def kill(self) -> None:
            self.terminated = True
            self.returncode = -9

    def fake_start_process_group(argv: list[str], **kwargs: object) -> _FakePopen:
        return _FakePopen(argv, **kwargs)

    monkeypatch.setattr(codex_wrap.shutil, "which", lambda name: "/usr/bin/codex" if name == "codex" else None)
    monkeypatch.setenv("OCEAN_NO_UI", "1")
    monkeypatch.setattr(codex_wrap, "start_process_group", fake_start_process_group)
    monkeypatch.setattr(codex_wrap, "terminate_process_group", lambda proc, **_kwargs: proc.terminate())

    assert codex_wrap.run([]) == 0

    worker_procs = [proc for proc in started if "loop" in proc.argv]
    assert worker_procs
    assert all("--max-rounds" in proc.argv and "1" in proc.argv for proc in worker_procs)
    assert all(proc.terminated for proc in worker_procs)


def test_tony_does_not_run_nested_pytest(monkeypatch, tmp_path) -> None:
    from ocean.agents import Tony
    from ocean import agents as agents_mod

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_process_cleanup.py::nested")

    def fail_run(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("nested pytest must not be spawned")

    monkeypatch.setattr(agents_mod.subprocess, "run", fail_run)

    Tony()._run_tests_and_report()

    report = tmp_path / "docs" / "test_report.md"
    assert "Skipped nested pytest run" in report.read_text(encoding="utf-8")


def test_mario_runtime_processes_are_tracked_and_replaced(monkeypatch, tmp_path) -> None:
    from ocean import agents as agents_mod
    from ocean.agents import Mario
    from ocean.models import ProjectSpec

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OCEAN_KEEP_RUNTIME", "0")
    monkeypatch.setattr(agents_mod.shutil, "which", lambda name: "/usr/bin/uvicorn" if name == "uvicorn" else None)
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "app.py").write_text("app = None\n", encoding="utf-8")
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("ok\n", encoding="utf-8")

    started: list[_RuntimeProc] = []
    terminated: list[_RuntimeProc] = []

    class _RuntimeProc:
        def __init__(self, argv: list[str]) -> None:
            self.argv = argv
            self.returncode: int | None = None

        def poll(self) -> int | None:
            return self.returncode

    def fake_start_process_group(argv: list[str], **_kwargs: object) -> _RuntimeProc:
        proc = _RuntimeProc(argv)
        started.append(proc)
        return proc

    def fake_terminate_process_group(proc: _RuntimeProc, **_kwargs: object) -> None:
        terminated.append(proc)
        proc.returncode = -15

    monkeypatch.setattr(agents_mod, "start_process_group", fake_start_process_group)
    monkeypatch.setattr(agents_mod, "terminate_process_group", fake_terminate_process_group)

    spec = ProjectSpec(name="Runtime app", kind="web")
    Mario()._start_local_runtime(spec)
    first_generation = list(started)
    assert len(first_generation) == 2

    Mario()._start_local_runtime(spec)
    assert all(proc in terminated for proc in first_generation)

    agents_mod._stop_runtime_processes()
    assert all(proc in terminated for proc in started)
