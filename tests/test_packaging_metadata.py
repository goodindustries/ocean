from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_pyproject_readme_is_tracked_with_exact_case() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    readme = data["project"]["readme"]

    assert (REPO_ROOT / readme).is_file()

    tracked = subprocess.run(
        ["git", "ls-files", "--", readme],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert readme in tracked
