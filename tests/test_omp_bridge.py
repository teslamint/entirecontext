"""Contract test for the omp capture bridge.

``integrations/omp/verify.sh`` drives the real extension with synthetic omp
events, captures the exact hook payloads, and replays them through this
checkout's ``ec hook handle`` against a throwaway repository. It therefore
grades the bridge end to end: turn lifetimes, hook ordering, tool-result
inputs, and the resulting ``turns`` rows.

The script needs ``bun`` to load the TypeScript extension and ``uv`` to bind
the replay to this worktree instead of an older globally installed ``ec``.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
VERIFY_SCRIPT = REPO_ROOT / "integrations" / "omp" / "verify.sh"

# A warm run takes about fifteen seconds; a cold `uv` sync adds more.
VERIFY_TIMEOUT_SECONDS = 180

HAVE_PREREQUISITES = all(shutil.which(tool) is not None for tool in ("bun", "uv", "jq"))

pytestmark = pytest.mark.skipif(
    not HAVE_PREREQUISITES,
    reason="omp bridge E2E needs bun, uv and jq on PATH",
)


def _describe_failure(completed: subprocess.CompletedProcess[str]) -> str:
    """Render both streams so a failing scenario is visible in CI logs."""
    return (
        f"verify.sh exited {completed.returncode}\n"
        f"--- stdout ---\n{completed.stdout}\n"
        f"--- stderr ---\n{completed.stderr}"
    )


def test_omp_bridge_verify_script() -> None:
    """Every bridge scenario must pass against this checkout's EC code."""
    completed = subprocess.run(
        ["bash", str(VERIFY_SCRIPT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=VERIFY_TIMEOUT_SECONDS,
        check=False,
    )

    assert not completed.returncode, _describe_failure(completed)
    assert "ALL PASS" in completed.stdout, _describe_failure(completed)
