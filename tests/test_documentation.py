import json
import subprocess

import pytest

from druks_house_rules import cli, plugin
from druks_house_rules.models import Check
from tests import conftest

DOCUMENTATION_RULES = [
    "docs-navigation",
    "docs-duplicate-paragraph",
    "docs-page-growth",
    "docs-chooser-length",
    "docs-procedure-length",
]


@pytest.fixture
def site(repository):
    repository.configure(DOCUMENTATION_RULES)
    repository.add_tree(conftest.FIXTURES / "docs-navigation" / "pass")
    (repository.root / ".druks/house_rules/choosers.yml").write_text("- docs/index.md\n")
    repository.commit()
    return repository


def test_navigation_includes_untracked_pages_and_detects_a_deletion(site, capsys):
    (site.root / "docs/install.mdx").unlink()
    (site.root / "docs/next.md").write_text("Next")
    assert cli.main(["check", "--base", "HEAD", str(site.root)]) == 1
    errors = capsys.readouterr().out
    assert "Remove the link to install" in errors
    assert "Add next to the navigation" in errors


def test_invalid_chooser_list_is_a_configuration_error(site, capsys):
    (site.root / ".druks/house_rules/choosers.yml").write_text("docs/index.md")
    assert cli.main(["check", str(site.root)]) == 2
    assert "choosers.yml needs a list of page paths" in capsys.readouterr().err


def test_a_page_cannot_have_two_sources_or_two_links(site, capsys):
    (site.root / "docs/install.md").write_text("Install")
    (site.root / "docs/docs.json").write_text(
        '{"navigation":{"pages":["index", "index", "install"]}}'
    )
    assert cli.main(["check", "--base", "HEAD", str(site.root)]) == 1
    errors = capsys.readouterr().out
    assert "index appears 2 times" in errors
    assert "Keep only one source file for install" in errors


def test_only_new_copies_warn_and_the_report_names_both_locations(site, capsys):
    owner = site.root / "docs/index.md"
    guide = site.root / "docs/install.mdx"
    existing = "This paragraph was already repeated. " * 7
    original = "Open the **Inbox** and approve the request. " * 5
    owner.write_text(f"{existing}\n\n{original}")
    guide.write_text(existing)
    site.commit()

    copy = original.replace("**Inbox**", "[Inbox](/use/inbox)\n")
    guide.write_text(f"{existing}\n\n{copy}")
    code = cli.main(["check", "--base", "HEAD", "--json", str(site.root)])
    output = capsys.readouterr().out
    assert code == 0
    report = Check().report(subprocess.CompletedProcess([], code, output))
    assert report["conclusion"] == "success"
    [annotation] = report["annotations"]
    assert annotation["title"] == "docs-duplicate-paragraph"
    assert annotation["annotation_level"] == "warning"
    assert annotation["path"] == "docs/install.mdx"
    assert annotation["start_line"] == 3
    assert "docs/index.md:3" in annotation["message"]


def test_length_and_growth_count_prose_and_ignore_fenced_code(site, capsys):
    chooser = site.root / "docs/index.md"
    guide = site.root / "docs/install.mdx"
    chooser.write_text("Start.\n\n" + "[Settings](/operate/models) " * 100)
    guide.write_text("1. " + "Read " * 351 + "\n\n```text\n" + "data " * 400 + "\n```")
    assert cli.main(["check", "--base", "HEAD", str(site.root)]) == 0
    warnings = capsys.readouterr().out
    assert "warning: Chooser has 101 words" in warnings
    assert "warning: Page grew by 100 words" in warnings
    assert "warning: Procedure has 351 words" in warnings


@pytest.mark.parametrize("rule", DOCUMENTATION_RULES)
def test_each_documentation_rule_can_run_alone(site, capsys, rule):
    site.configure([rule])
    paragraph = "Repeat this paragraph. " * 12
    (site.root / "docs/install.mdx").write_text(paragraph)
    site.commit()
    (site.root / "docs/index.md").write_text(f"{paragraph}\n\n1. " + "Read " * 351)
    (site.root / "docs/unlisted.md").write_text("New page")
    code = cli.main(["check", "--json", "--base", "HEAD", str(site.root)])
    assert code == (1 if rule == "docs-navigation" else 0)
    [finding] = json.loads(capsys.readouterr().out)
    assert finding["rule"] == rule


def test_a_navigation_error_still_fails_with_a_warning(site, capsys):
    (site.root / "docs/index.md").write_text("Read " * 101)
    (site.root / "docs/install.mdx").unlink()
    code = cli.main(["check", "--json", str(site.root)])
    assert code == 1
    output = capsys.readouterr().out
    report = Check().report(subprocess.CompletedProcess([], code, output))
    assert report["conclusion"] == "failure"
    assert {item["level"] for item in json.loads(output)} == {"warning", "failure"}


def test_warning_does_not_block_an_edit_or_stop(site, monkeypatch, tmp_path):
    page = site.root / "docs/index.md"
    page.write_text("Read " * 101)
    result = plugin.run(
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": str(page)},
        }
    )
    assert "warning: Chooser" in result["systemMessage"]
    assert "decision" not in result
    monkeypatch.setattr("druks_house_rules.checkout.Checkout.default_base", lambda self: "HEAD")
    monkeypatch.setattr("druks_house_rules.pool.nudge", lambda *args: None)
    transcript = tmp_path / "transcript.jsonl"
    transcript.touch()
    assert not plugin.run(
        {
            "hook_event_name": "Stop",
            "cwd": str(site.root),
            "transcript_path": str(transcript),
            "session_id": "edit-docs",
        }
    )
