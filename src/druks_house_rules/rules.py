"""The rule registry in evidence order, and the one check that runs it."""

from collections.abc import Callable

from . import changes, commits, documentation, imports, modules, patterns, private_links, ruff_rules
from .findings import Finding

Rule = Callable[[changes.Change], list[Finding]]

RULES: dict[str, Rule] = {
    "private-links": private_links.check,
    "pull-request-commits": commits.check,
    "isinstance-guards": patterns.check,
    "truthiness": patterns.check,
    "bare-return": ruff_rules.check,
    "bulk-imports": patterns.check,
    "function-level-imports": ruff_rules.check,
    "broad-exceptions": ruff_rules.check,
    "async-functions": patterns.check,
    "replay-checkpoints": patterns.check,
    "module-names": modules.check,
    "import-direction": imports.check,
    "parent-relative-imports": ruff_rules.check,
    "docs-navigation": documentation.check,
    "docs-duplicate-paragraph": documentation.check,
    "docs-page-growth": documentation.check,
    "docs-chooser-length": documentation.check,
    "docs-procedure-length": documentation.check,
}


def check(change: changes.Change) -> list[Finding]:
    """Every finding of every configured rule, less the configured exceptions, sorted."""
    enabled = set(change.config.rules)
    findings = set()
    for rule in {RULES[name] for name in enabled}:
        for finding in rule(change):
            if finding.rule in enabled or finding.rule == "syntax":
                findings.add(finding)
    return sorted(
        finding for finding in findings if not change.config.excepted(finding.rule, finding.path)
    )
