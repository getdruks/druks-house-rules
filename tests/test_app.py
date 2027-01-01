"""The app checks each configured head once per base, title, and body, posts the
findings as a check run, and nudges an implementer with one phrase from the pool."""

import importlib.metadata
import json
import subprocess
from unittest import mock

import pytest
from druks.prompts import render_prompt
from druks.services.github import Github
from druks.testing import run_workflow
from pydantic import ValidationError

from druks_house_rules import app, hooks, pool
from druks_house_rules.contracts import Nudge
from druks_house_rules.models import Check
from druks_house_rules.workflows import HouseRules

HEAD = {
    "repo": "acme/widgets",
    "pr_number": 7,
    "head_sha": "0f3a2c1d9e7b",
    "base_branch": "main",
    "title": "DRU-1 -- Add notes",
    "body": "",
}


def configure(monkeypatch, config: str | None) -> mock.AsyncMock:
    github = mock.AsyncMock()
    github.get_file_content.return_value = config
    monkeypatch.setattr(Github, "get_client", mock.AsyncMock(return_value=github))
    return github


async def test_dispatch_starts_one_run_per_head_base_title_and_body(druks_db, monkeypatch):
    start = mock.AsyncMock(return_value="run-1")
    monkeypatch.setattr(HouseRules, "start", staticmethod(start))
    configure(monkeypatch, "rules: [private-links]\n")

    await HouseRules.dispatch(**HEAD)
    await (await Check.get(pr_number=7)).conclude("success")
    await HouseRules.dispatch(**HEAD)
    await HouseRules.dispatch(**{**HEAD, "title": "DRU-1 -- Add notes and gists"})
    await HouseRules.dispatch(**{**HEAD, "base_branch": "release"})

    assert start.await_count == 3
    assert [(check.title, check.base_branch) for check in await Check.all()] == [
        ("DRU-1 -- Add notes", "main"),
        ("DRU-1 -- Add notes and gists", "main"),
        ("DRU-1 -- Add notes", "release"),
    ]


async def test_dispatch_starts_nothing_for_a_head_without_the_config(druks_db, monkeypatch):
    start = mock.AsyncMock(return_value="run-1")
    monkeypatch.setattr(HouseRules, "start", staticmethod(start))
    github = configure(monkeypatch, None)

    await HouseRules.dispatch(**HEAD)

    github.get_file_content.assert_awaited_once_with(
        "acme/widgets", ".druks/house_rules/config.yml", ref="0f3a2c1d9e7b"
    )
    start.assert_not_awaited()
    assert await Check.all() == []


def test_the_sandbox_installs_the_app_version():
    version = importlib.metadata.version("druks-house-rules")

    assert f'druks-house-rules@v{version}"' in HouseRules.sandbox.read_setup_script().decode()


async def test_run_posts_one_annotation_per_finding(druks_db, monkeypatch):
    findings = [
        {
            "path": "README.md",
            "line": 4,
            "rule": "private-links",
            "message": "link to a Notion page",
        },
        {
            "path": "commit:0f3a2c1d",
            "line": 1,
            "rule": "pull-request-commits",
            "message": "2 commits above base",
        },
    ]
    exec = mock.AsyncMock(return_value=subprocess.CompletedProcess([], 1, json.dumps(findings), ""))
    monkeypatch.setattr(HouseRules, "exec", exec)
    github = mock.AsyncMock()
    monkeypatch.setattr(Github, "get_client", mock.AsyncMock(return_value=github))
    check = await Check.create(**HEAD)

    await run_workflow(HouseRules, subject=check)

    exec.assert_awaited_once_with(
        [
            "druks-house-rules",
            "check",
            "--json",
            "--base",
            "origin/main",
            "--pr-title",
            "DRU-1 -- Add notes",
            "--pr-body",
            "",
        ]
    )
    github.post_check_run.assert_awaited_once_with(
        "acme/widgets",
        head_sha="0f3a2c1d9e7b",
        name="druks-house-rules",
        status="completed",
        conclusion="failure",
        title="2 findings",
        summary=(
            "```\n"
            "README.md:4 private-links link to a Notion page\n"
            "commit:0f3a2c1d:1 pull-request-commits 2 commits above base\n"
            "```"
        ),
        annotations=[
            {
                "path": "README.md",
                "start_line": 4,
                "end_line": 4,
                "annotation_level": "failure",
                "title": "private-links",
                "message": "link to a Notion page",
            },
            {
                "path": "commit:0f3a2c1d",
                "start_line": 1,
                "end_line": 1,
                "annotation_level": "failure",
                "title": "pull-request-commits",
                "message": "2 commits above base",
            },
        ],
    )
    assert check.conclusion == "failure"


def test_nudge_carries_the_phrase_verbatim_and_records_a_hit():
    phrase = pool.ENTRIES[11]["phrase"]
    nudge = Nudge(entry=12, where="models.py adds a column for one edge case.")

    assert (nudge.phrase, nudge.to_event()) == (
        phrase,
        {"topic": "rule.hit", "summary": f"12: {phrase}"},
    )
    assert Nudge(entry=None, where="").to_event() == {"topic": "rule.hit", "summary": "none"}
    with pytest.raises(ValidationError):
        Nudge(entry=9999, where="")


async def test_nudge_prompt_is_the_cli_prompt():
    rendered = await render_prompt("house_rules/nudge.md", task="Add notes.", diff="+x = 1")

    assert rendered == pool.ENVIRONMENT.get_template("house_rules/nudge.md").render(
        task="Add notes.", diff="+x = 1"
    )


@pytest.mark.parametrize(
    ("entry", "heard"),
    [(12, f"{pool.ENTRIES[11]['phrase']}\n\nmodels.py adds a column."), (None, None)],
)
async def test_the_implementer_hears_the_nudge(monkeypatch, entry, heard):
    nudge = mock.AsyncMock(return_value=Nudge(entry=entry, where="models.py adds a column."))
    monkeypatch.setattr(app.HouseRules, "nudge", nudge)
    workspace = mock.Mock(get_diff=mock.AsyncMock(return_value="+x = 1"))

    assert await hooks.nudge(prompt="Add notes.", workspace=workspace) == heard
    nudge.assert_awaited_once_with(diff="+x = 1", task="Add notes.")
    assert hooks.implementer.id == "software_factory.implement"
