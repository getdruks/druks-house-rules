"""Check the rules through the CLI."""

import pytest

from druks_house_rules import cli
from tests import conftest

FILE_RULES = [
    "private-links",
    "isinstance-guards",
    "truthiness",
    "bare-return",
    "bulk-imports",
    "function-level-imports",
    "broad-exceptions",
    "async-functions",
    "replay-checkpoints",
    "import-direction",
    "docs-navigation",
]


def run(repository: conftest.Repository, *arguments: str, capsys) -> tuple[int, list[str]]:
    code = cli.main(["check", *arguments, str(repository.root)])
    lines = capsys.readouterr().out.splitlines()
    return code, lines


def rules_in(lines: list[str]) -> set[str]:
    return {line.split(" ")[1] for line in lines}


@pytest.mark.parametrize("rule", FILE_RULES)
@pytest.mark.parametrize("verdict", ["pass", "fail"])
def test_file_rule(repository, capsys, rule, verdict):
    repository.add_tree(conftest.FIXTURES / rule / verdict)
    repository.configure([rule])
    repository.commit()
    code, lines = run(repository, capsys=capsys)
    if verdict == "pass":
        assert (code, lines) == (0, [])
    else:
        assert code == 1
        assert rules_in(lines) == {rule}


@pytest.mark.parametrize("verdict", ["pass", "fail"])
def test_mechanism_modules(repository, capsys, verdict):
    repository.configure(["module-names"])
    repository.commit()
    repository.add_tree(conftest.FIXTURES / "module-names" / verdict)
    repository.commit("DRU-1 -- Add a module")
    code, lines = run(repository, "--base", "main~1", capsys=capsys)
    if verdict == "pass":
        assert (code, lines) == (0, [])
    else:
        assert code == 1
        assert lines == [
            "druks/mcp/helpers.py:1 module-names helpers.py names a mechanism; name the noun"
        ]


@pytest.mark.parametrize("verdict", ["pass", "fail"])
def test_parent_relative_imports(repository, capsys, verdict):
    repository.add_tree(conftest.FIXTURES / "parent-relative-imports" / verdict)
    repository.configure(["parent-relative-imports"])
    repository.commit()
    code, lines = run(repository, capsys=capsys)
    if verdict == "pass":
        assert (code, lines) == (0, [])
    else:
        assert code == 1
        assert lines == [
            "notes/views/app.py:1 parent-relative-imports Use `from notes.core import models`."
        ]


@pytest.mark.parametrize("verdict", ["pass", "fail"])
def test_commits(repository, capsys, verdict):
    repository.configure(["pull-request-commits"])
    repository.commit()
    message = (conftest.FIXTURES / "pull-request-commits" / verdict / "message.txt").read_text()
    repository.commit(message)
    code, lines = run(repository, "--base", "main~1", capsys=capsys)
    if verdict == "pass":
        assert (code, lines) == (0, [])
    else:
        assert code == 1
        assert [line.split(" pull-request-commits ")[1] for line in lines] == [
            "subject is '<ticket> -- <what the change does>'",
            "subject names a pull request number; GitHub adds it",
        ]


def test_two_commits(repository, capsys):
    repository.configure(["pull-request-commits"])
    repository.commit()
    repository.commit("DRU-1 -- First")
    repository.commit("DRU-1 -- Second")
    code, lines = run(repository, "--base", "main~2", capsys=capsys)
    assert code == 1
    assert lines[0].endswith(" pull-request-commits 2 commits above the base; squash them into one")


def test_pull_request_text_and_commits(repository, capsys):
    repository.configure(["private-links"])
    repository.commit()
    repository.commit("DRU-1 -- Add notes\n\nPlan: https://www.notion.so/druks/Notes-3f28f4a389cc")
    title = "DRU-1 -- Add notes, see https://linear.app/druks/issue/DRU-1"
    code, lines = run(repository, "--base", "main~1", "--pr-title", title, capsys=capsys)
    assert code == 1
    assert [line.split(":", 1)[0] for line in lines] == ["commit", "pr-title"]
    assert [line.split(" private-links ")[1] for line in lines] == [
        "link to a Notion page; keep it private",
        "link to a Linear ticket; keep it private",
    ]


def test_exceptions_and_exclude(repository, capsys):
    repository.add_tree(conftest.FIXTURES / "truthiness" / "fail")
    repository.add_tree(conftest.FIXTURES / "private-links" / "fail")
    repository.configure(
        ["truthiness", "private-links"],
        extra="exclude: [README.md]\nexceptions:\n  truthiness: [routes.py]\n",
    )
    repository.commit()
    assert run(repository, capsys=capsys) == (0, [])


def test_base_reads_only_the_changed_files(repository, capsys):
    repository.add_tree(conftest.FIXTURES / "truthiness" / "fail")
    repository.configure(["truthiness"])
    repository.commit()
    (repository.root / "clean.py").write_text("x = 1\n")
    code, lines = run(repository, "--base", "main", capsys=capsys)
    assert (code, lines) == (0, [])


def test_missing_config(repository, capsys):
    repository.commit()
    assert cli.main(["check", str(repository.root)]) == 3
    assert ".druks/house_rules/config.yml" in capsys.readouterr().err


def test_unknown_rule_name_is_a_configuration_error(repository, capsys):
    repository.configure(["unknown-check"])
    assert cli.main(["check", str(repository.root)]) == 2
    assert "unknown rule 'unknown-check'" in capsys.readouterr().err
