from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Sequence
from typing import Any


IS_POSIX = os.name == "posix"


def start_process_group(argv: Sequence[str], **kwargs: Any) -> subprocess.Popen:
    """Start a subprocess in a group/session that can be cleaned up as a unit."""
    if IS_POSIX:
        kwargs.setdefault("start_new_session", True)
    elif os.name == "nt":  # pragma: no cover - Windows CI is not used here.
        kwargs.setdefault("creationflags", subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(list(argv), **kwargs)


def terminate_process_group(
    proc: subprocess.Popen,
    *,
    terminate_timeout: float = 3.0,
    kill_timeout: float = 2.0,
) -> None:
    """Terminate a managed subprocess and any children in its process group."""
    if proc.poll() is not None:
        _close_pipes(proc)
        return

    _signal_process_group(proc, signal.SIGTERM)
    if _wait_for_exit(proc, terminate_timeout):
        _close_pipes(proc)
        return

    _signal_process_group(proc, signal.SIGKILL)
    _wait_for_exit(proc, kill_timeout)
    _close_pipes(proc)


def terminate_pid_group(
    pid: int,
    *,
    terminate_timeout: float = 3.0,
    kill_timeout: float = 2.0,
    reap: bool = True,
) -> int | None:
    """Terminate a forked child and its process group, returning its exit code when reaped."""
    _signal_pid_group(pid, signal.SIGTERM)
    status = _waitpid(pid, terminate_timeout, reap=reap)
    if status is not None:
        return _exit_code(status)

    _signal_pid_group(pid, signal.SIGKILL)
    status = _waitpid(pid, kill_timeout, reap=reap)
    return _exit_code(status) if status is not None else None


def _close_pipes(proc: subprocess.Popen) -> None:
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is None:
            continue
        try:
            pipe.close()
        except Exception:
            pass


def _signal_process_group(proc: subprocess.Popen, sig: int) -> None:
    if IS_POSIX:
        _signal_pid_group(proc.pid, sig)
        return
    if os.name == "nt" and sig == signal.SIGTERM:  # pragma: no cover
        try:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
            return
        except Exception:
            pass
    try:
        proc.kill() if sig == signal.SIGKILL else proc.terminate()
    except Exception:
        pass


def _signal_pid_group(pid: int, sig: int) -> None:
    if IS_POSIX:
        try:
            pgid = os.getpgid(pid)
        except ProcessLookupError:
            return
        except Exception:
            pgid = None
        try:
            if pgid is not None and pgid != os.getpgrp():
                os.killpg(pgid, sig)
            else:
                os.kill(pid, sig)
            return
        except ProcessLookupError:
            return
        except Exception:
            pass
    try:
        os.kill(pid, sig)
    except Exception:
        pass


def _wait_for_exit(proc: subprocess.Popen, timeout: float) -> bool:
    try:
        proc.wait(timeout=timeout)
        return True
    except subprocess.TimeoutExpired:
        return False
    except Exception:
        return True


def _waitpid(pid: int, timeout: float, *, reap: bool) -> int | None:
    if not reap:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return 0
            except Exception:
                return 0
            time.sleep(0.05)
        return None

    deadline = time.monotonic() + timeout
    while True:
        try:
            waited_pid, status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return 0
        except ProcessLookupError:
            return 0
        if waited_pid == pid:
            return status
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.05)


def _exit_code(status: int) -> int | None:
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    if os.WIFSIGNALED(status):
        return -os.WTERMSIG(status)
    return None
