# SPDX-License-Identifier: Apache-2.0
"""The blocking Claude Code hooks (``.claude/hooks``), fed the JSON they get on stdin."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).parent.parent / ".claude" / "hooks"
BLOCKED = 2

pytestmark = pytest.mark.skipif(
    not (shutil.which("jq") and shutil.which("git")), reason="the hooks need jq and git"
)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True)  # noqa: S603, S607


def _run(hook: str, command: str, project: Path, path: str | None = None) -> tuple[int, str]:
    result = subprocess.run(  # noqa: S603
        ["/bin/bash", str(HOOKS / hook)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project), "PATH": path or os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stderr


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with one untracked file that holds a made-up key."""
    _git(tmp_path, "init", "-q")
    # Split, so this file does not trip the hook itself.
    (tmp_path / "new.py").write_text("k = '" + "AKIA" + "ABCDEFGHIJKLMNOP" + "'\n")
    return tmp_path


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m x",
        "git add -A && git commit -m x",
        "for f in *.py; do git add $f; done; git commit -m x",
        "git ls-files -o | xargs git add\ngit commit -m x",
        "git add -A && git commit -F - <<'EOF'\n" + "a long message\n" * 10_000 + "EOF",
    ],
)
@pytest.mark.parametrize("state", ["untracked", "staged", "unstaged"])
def test_a_key_git_could_commit_is_blocked(repo: Path, state: str, command: str) -> None:
    """The hook runs before the command, so what the command will stage is not staged yet."""
    if state == "staged":
        _git(repo, "add", "new.py")
    elif state == "unstaged":
        _git(repo, "add", "--intent-to-add", "new.py")
    code, reason = _run("block-credentials.sh", command, repo)
    assert code == BLOCKED
    assert "new.py: AWS access key id (AKIA****)" in reason


@pytest.mark.parametrize("name", ["a.txt", "-x.py"])
def test_an_odd_file_does_not_hide_the_next_one(repo: Path, name: str) -> None:
    """Text that is not UTF-8, or a name that looks like an option, must not stop the scan."""
    (repo / name).write_bytes(b"caf\xe9\n")
    code, reason = _run("block-credentials.sh", "git commit -m x", repo)
    assert code == BLOCKED
    assert "new.py: AWS access key id" in reason


def test_a_short_password_is_not_printed(repo: Path) -> None:
    (repo / "new.py").write_text("u = 'http://me:" + "ab12" + "@host'\n")
    code, reason = _run("block-credentials.sh", "git commit -m x", repo)
    assert code == BLOCKED
    assert "ab12" not in reason


def test_an_untracked_credential_file_is_blocked(repo: Path) -> None:
    (repo / "new.py").unlink()
    (repo / ".env").write_text("")
    code, reason = _run("block-credentials.sh", "git add -A && git commit -m x", repo)
    assert code == BLOCKED
    assert ".env: credential file" in reason


def test_an_ignored_file_does_not_block_a_commit(repo: Path) -> None:
    (repo / ".gitignore").write_text("new.py\n")
    command = "git add -A && git commit -m 'Explain\ngit add and its order'"
    assert _run("block-credentials.sh", command, repo) == (0, "")


@pytest.mark.parametrize("command", ["git add -A", "git status", "ls"])
def test_other_commands_pass(repo: Path, command: str) -> None:
    assert _run("block-credentials.sh", command, repo) == (0, "")


@pytest.mark.parametrize("hook", ["block-credentials.sh", "block-destructive.sh"])
def test_without_jq_the_command_is_blocked(repo: Path, tmp_path: Path, hook: str) -> None:
    """Without jq the hook cannot read the command, so it must not let it through."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("awk", "cat", "dirname", "git", "grep", "sed", "tr"):
        (tools / name).symlink_to(str(shutil.which(name)))
    code, reason = _run(hook, "ls", repo, path=str(tools))
    assert code == BLOCKED
    assert "jq" in reason
