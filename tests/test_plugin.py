"""Each hook event answers as Claude Code reads it."""

import io
import json
import os
import pathlib
import stat
import subprocess

import pytest

from druks_house_rules import cli, moves, plugin
from tests import conftest

CATALOG = """# Moves

- bag parameter: a public function takes an `int` beside a `dict[str, Any]`.
- unnamed condition: an `if` with five or more clauses, or a comment inside it.
"""


TRANSCRIPT = [
    {"type": "user", "message": {"role": "user", "content": "Add a notes reader."}},
    {"type": "user", "isMeta": True, "message": {"role": "user", "content": "<context/>"}},
    {
        "type": "user",
        "toolUseResult": "ok",
        "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]},
    },
    {
        "type": "user",
        "message": {"role": "user", "content": [{"type": "text", "text": "Test it."}]},
    },
]


def event(name: str, root: pathlib.Path, **fields) -> dict:
    return {"hook_event_name": name, "cwd": str(root), **fields}


def stop(root: pathlib.Path, **fields) -> dict:
    """A Stop event over a session in which the person asked for a notes reader."""
    transcript = root.parent / "transcript.jsonl"
    transcript.write_text("\n".join(json.dumps(entry) for entry in TRANSCRIPT))
    fields.setdefault("session_id", "session-1")
    return event("Stop", root, transcript_path=str(transcript), **fields)


@pytest.fixture
def gh(monkeypatch, tmp_path):
    """A fake ``gh`` first on PATH. It finds no pull request until a test gives it a script."""
    fake = tmp_path / "gh" / "gh"
    fake.parent.mkdir()

    def write(script: str) -> None:
        fake.write_text(f"#!/bin/sh\n{script}\n")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)

    write("exit 1")
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    return write


@pytest.fixture
def druks_repository(repository: conftest.Repository, gh) -> conftest.Repository:
    """A configured repository on a branch above ``main``, with ``origin/HEAD`` set."""
    repository.configure(["truthiness", "module-names"])
    repository.add_tree(conftest.FIXTURES / "delta" / "base")
    repository.commit()
    repository.git("remote", "add", "origin", str(repository.root))
    repository.git("fetch", "-q", "origin")
    repository.git("remote", "set-head", "origin", "main")
    repository.git("checkout", "-q", "-b", "notes")
    return repository


@pytest.fixture
def no_claude(monkeypatch):
    """A moves pass that finds no CLI, so it answers nothing."""
    monkeypatch.setattr(moves, "ask", lambda prompt: "")


def test_edit_with_is_none_is_fed_back(druks_repository, no_claude):
    path = druks_repository.root / "routes.py"
    path.write_text("def read(value):\n    if value is None:\n        return 1\n    return 2\n")
    answer = plugin.run(
        event(
            "PostToolUse",
            druks_repository.root,
            tool_name="Write",
            tool_input={"file_path": str(path)},
        )
    )
    assert answer["decision"] == "block"
    assert answer["reason"].startswith("routes.py:2 truthiness ")


def test_clean_edit_answers_nothing(druks_repository):
    path = druks_repository.root / "routes.py"
    path.write_text("def read(value):\n    if value:\n        return 1\n    return 2\n")
    tool_input = {"file_path": str(path)}
    assert not plugin.run(
        event("PostToolUse", druks_repository.root, tool_name="Edit", tool_input=tool_input)
    )


def test_edit_outside_a_configured_repository_answers_nothing(tmp_path):
    path = tmp_path / "routes.py"
    path.write_text("x = None\n")
    tool_input = {"file_path": str(path)}
    assert not plugin.run(event("PostToolUse", tmp_path, tool_name="Write", tool_input=tool_input))


def test_stop_lists_findings_and_surface_once(druks_repository, no_claude):
    druks_repository.add_tree(conftest.FIXTURES / "delta" / "head")
    (druks_repository.root / "backend" / "druks" / "utils.py").write_text("x = 1\n")
    answer = plugin.run(stop(druks_repository.root, stop_hook_active=False))
    assert answer["decision"] == "block"
    reason = answer["reason"]
    assert reason.startswith("druks-house-rules held the change against origin/main.")
    assert (
        "backend/druks/utils.py:1 module-names utils.py names a mechanism; name the noun" in reason
    )
    assert "backend/druks/notes.py:1 module backend.druks.notes" in reason
    assert "backend/druks/settings.py:3 setting Settings.notes_limit" in reason
    assert "backend/druks/utils.py:1 module backend.druks.utils" in reason
    assert not plugin.run(stop(druks_repository.root, stop_hook_active=True))


def test_stop_with_nothing_added_answers_nothing(druks_repository, no_claude):
    assert not plugin.run(stop(druks_repository.root, stop_hook_active=False))


def test_a_change_that_holds_gets_one_phrase_once(druks_repository, no_claude, monkeypatch):
    asked = []

    def nudge(root, base, task):
        asked.append((base, task))
        return {"entry": 3, "phrase": "Is that the simplest way?", "where": "notes.py"}

    monkeypatch.setattr("druks_house_rules.pool.nudge", nudge)

    answer = plugin.run(stop(druks_repository.root, stop_hook_active=False))

    assert answer == {"decision": "block", "reason": "Is that the simplest way?\n\nnotes.py"}
    assert asked == [("origin/main", "Add a notes reader.\n\nTest it.")]
    assert not plugin.run(stop(druks_repository.root, stop_hook_active=True))


def test_a_later_stop_over_the_same_change_asks_nothing(druks_repository, no_claude):
    druks_repository.add_tree(conftest.FIXTURES / "delta" / "head")
    assert plugin.run(stop(druks_repository.root, stop_hook_active=False))
    assert not plugin.run(stop(druks_repository.root, stop_hook_active=False))

    other_session = stop(druks_repository.root, stop_hook_active=False, session_id="session-2")
    assert "module backend.druks.notes" in plugin.run(other_session)["reason"]

    (druks_repository.root / "backend" / "druks" / "notes.py").write_text("y = 2\n")
    moved = stop(druks_repository.root, stop_hook_active=False, session_id="session-2")
    assert "module backend.druks.notes" in plugin.run(moved)["reason"]


@pytest.mark.parametrize(("test_lines", "asked"), [(33, False), (34, True)])
def test_tests_that_outgrow_the_change_are_asked_about(
    druks_repository, no_claude, test_lines, asked
):
    (druks_repository.root / "notes.py").write_text("x = 1\n")
    (druks_repository.root / "test_notes.py").write_text("x = 1\n" * test_lines)
    druks_repository.commit("DRU-1 -- Add notes")
    reason = plugin.run(stop(druks_repository.root, stop_hook_active=False))["reason"]
    assert ("delete each test that passes without it" in reason) is asked


def test_a_finding_holds_every_stop(druks_repository, no_claude):
    (druks_repository.root / "backend" / "druks" / "utils.py").write_text("x = 1\n")
    plugin.run(stop(druks_repository.root, stop_hook_active=False))
    reason = plugin.run(stop(druks_repository.root, stop_hook_active=False))["reason"]
    assert "module-names utils.py names a mechanism" in reason
    assert "module backend.druks.utils" not in reason


def test_the_nudge_runs_once_per_change(druks_repository, no_claude, monkeypatch):
    asked = []

    def nudge(root, base, task):
        asked.append(base)
        return {"entry": 3, "phrase": "Is that the simplest way?", "where": "notes.py"}

    monkeypatch.setattr("druks_house_rules.pool.nudge", nudge)
    plugin.run(stop(druks_repository.root, stop_hook_active=False))
    assert not plugin.run(stop(druks_repository.root, stop_hook_active=False))
    assert asked == ["origin/main"]


def test_a_stacked_branch_is_held_against_its_pull_request_base(druks_repository, no_claude, gh):
    druks_repository.add_tree(conftest.FIXTURES / "delta" / "head")
    druks_repository.commit("DRU-1 -- Add notes")
    druks_repository.git("fetch", "-q", "origin")
    druks_repository.git("checkout", "-q", "-b", "reader")
    gh("echo notes")
    (druks_repository.root / "backend" / "druks" / "reader.py").write_text("x = 1\n")
    reason = plugin.run(stop(druks_repository.root, stop_hook_active=False))["reason"]
    assert reason.startswith("druks-house-rules held the change against origin/notes.")
    assert "module backend.druks.reader" in reason
    assert "module backend.druks.notes" not in reason


@pytest.mark.parametrize(
    ("script", "timeout"),
    [("echo gone", 10), ("exec sleep 5", 0.1)],
    ids=["a base the checkout does not hold", "a gh that hangs"],
)
def test_stop_falls_back_to_the_remote_head(
    druks_repository, no_claude, gh, monkeypatch, script, timeout
):
    monkeypatch.setattr("druks_house_rules.checkout.GH_TIMEOUT", timeout)
    gh(script)
    (druks_repository.root / "backend" / "druks" / "reader.py").write_text("x = 1\n")
    reason = plugin.run(stop(druks_repository.root, stop_hook_active=False))["reason"]
    assert reason.startswith("druks-house-rules held the change against origin/main.")


def test_stop_without_gh_falls_back_to_the_remote_head(druks_repository, no_claude, monkeypatch):
    run = subprocess.run

    def without_gh(command, **options):
        if command[0] == "gh":
            raise FileNotFoundError(command[0])
        return run(command, **options)

    monkeypatch.setattr(subprocess, "run", without_gh)
    (druks_repository.root / "backend" / "druks" / "reader.py").write_text("x = 1\n")
    reason = plugin.run(stop(druks_repository.root, stop_hook_active=False))["reason"]
    assert reason.startswith("druks-house-rules held the change against origin/main.")


def test_a_commit_in_another_checkout_passes_from_main(druks_repository, tmp_path):
    druks_repository.git("checkout", "-q", "main")
    worktree = tmp_path / "notes"
    druks_repository.git("worktree", "add", "-q", str(worktree), "notes")
    tool_input = {"command": f"git -C {worktree} commit -m notes"}
    assert not plugin.run(
        event("PreToolUse", druks_repository.root, tool_name="Bash", tool_input=tool_input)
    )


def test_bash_on_main_is_denied(druks_repository):
    druks_repository.git("checkout", "-q", "main")
    tool_input = {"command": 'git commit -m "DRU-1 -- Add notes"'}
    answer = plugin.run(
        event("PreToolUse", druks_repository.root, tool_name="Bash", tool_input=tool_input)
    )
    assert answer == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "command:1 commit-on-main commit on main; create a branch and open a pull request"
            ),
        }
    }


def test_exit_plan_mode_without_prior_art_is_denied(druks_repository):
    tool_input = {"plan": "# Notes\n\nAdd a class `Note`.\n"}
    answer = plugin.run(
        event("PreToolUse", druks_repository.root, tool_name="ExitPlanMode", tool_input=tool_input)
    )
    assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (
        "plan-prior-art no prior_art section"
        in answer["hookSpecificOutput"]["permissionDecisionReason"]
    )


def test_moves_pass_sends_catalog_surface_and_diff(druks_repository, monkeypatch, tmp_path):
    catalog = druks_repository.root / moves.CATALOG
    catalog.parent.mkdir(parents=True)
    catalog.write_text(CATALOG)
    druks_repository.commit("DRU-1 -- Add the catalog")
    druks_repository.add_tree(conftest.FIXTURES / "delta" / "head")
    sent = tmp_path / "prompt.txt"
    fake = tmp_path / "bin" / "claude"
    fake.parent.mkdir()
    answer = {
        "moves": [
            {
                "path": "backend/druks/notes.py",
                "line": 1,
                "move": "bag parameter",
                "why": "int beside dict",
            }
        ]
    }
    fake.write_text(
        f"#!/bin/sh\ncat > {sent}\nprintf '%s' '{json.dumps({'result': json.dumps(answer)})}'\n"
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    reply = plugin.run(stop(druks_repository.root, stop_hook_active=False))
    assert "backend/druks/notes.py:1 move bag parameter: int beside dict" in reply["reason"]
    prompt = sent.read_text()
    assert "unnamed condition" in prompt
    assert "backend/druks/settings.py:3 setting Settings.notes_limit" in prompt
    assert "+class Note" in prompt


def test_parse_tolerates_a_code_fence():
    assert moves.parse('```json\n{"moves": []}\n```') == {"moves": []}


def test_merge_asks_the_owner_through_the_hook_command(druks_repository, monkeypatch, capsys):
    tool_input = {"command": "gh pr merge 1"}
    stdin = json.dumps(
        event("PreToolUse", druks_repository.root, tool_name="Bash", tool_input=tool_input)
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    assert cli.main(["hook"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert "merge-or-release-approval" in printed["hookSpecificOutput"]["permissionDecisionReason"]
