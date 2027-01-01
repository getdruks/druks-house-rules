"""Shell commands that need approval or correction."""

import pathlib

import pytest

from druks_house_rules import bash, checkout


@pytest.mark.parametrize(
    ("command", "branch", "rules"),
    [
        ('git commit -m "DRU-1 -- Add notes"', "main", ["commit-on-main"]),
        ("git push -u origin main", "main", []),
        ('cd backend && git -C .. commit -m "DRU-1 -- Add notes"', "main", ["commit-on-main"]),
        ('git commit -m "DRU-1 -- Add notes"', "dru-1-notes", []),
        ("git push -u origin dru-1-notes", "dru-1-notes", []),
        ("gh pr merge 12 --squash", "dru-1-notes", ["merge-or-release-approval"]),
        ("gh release create v0.0.2", "dru-1-notes", ["merge-or-release-approval"]),
        ("git tag v0.0.2", "dru-1-notes", []),
        ("gh pr view 12", "dru-1-notes", []),
        ("uv run pytest backend/ | tail -20", "dru-1-notes", ["piped-tests"]),
        ("pytest 2>&1 | head -50", "dru-1-notes", ["piped-tests"]),
        ("npm --prefix frontend test | grep FAIL", "dru-1-notes", ["piped-tests"]),
        ("uv run pytest backend/", "dru-1-notes", []),
        ("git log | grep DRU-1", "dru-1-notes", []),
        (
            'git commit -m "DRU-1 -- Add notes\n\nCo-Authored-By: Claude <noreply@anthropic.com>"',
            "dru-1-notes",
            [],
        ),
        ("git commit -m 'DRU-1 -- Add notes' && git push", "main", ["commit-on-main"]),
    ],
)
def test_command(command, branch, rules, monkeypatch):
    monkeypatch.setattr(checkout.Checkout, "branch", lambda self: branch)
    findings = bash.check(command, pathlib.Path("."))
    assert [finding.rule for finding in findings] == rules


def test_unbalanced_quotes_still_read(monkeypatch):
    monkeypatch.setattr(checkout.Checkout, "branch", lambda self: "main")
    findings = bash.check("git commit -m 'DRU-1 -- Add notes", pathlib.Path("."))
    assert [finding.rule for finding in findings] == ["commit-on-main"]


@pytest.mark.parametrize(
    ("command", "rules"),
    [
        ("git -C {branch} commit -m notes", []),
        ("cd {branch} && git commit -m notes", []),
        ("cd {branch} && git -C {main} commit -m notes", ["commit-on-main"]),
        ("git -C {branch} log && git commit -m notes", ["commit-on-main"]),
        ("git -C $CHECKOUT commit -m notes", ["commit-on-main"]),
    ],
)
def test_a_commit_holds_the_branch_it_lands_on(command, rules, tmp_path, monkeypatch):
    main = tmp_path / "main"
    branch = tmp_path / "branch"
    main.mkdir()
    branch.mkdir()
    monkeypatch.setattr(
        checkout.Checkout, "branch", lambda self: "main" if self.root == main else "notes"
    )
    findings = bash.check(command.format(main=main, branch=branch), main)
    assert [finding.rule for finding in findings] == rules
