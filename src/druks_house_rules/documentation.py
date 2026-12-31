"""Check guide navigation and flag prose for review."""

import json
from collections import Counter, defaultdict
from collections.abc import Iterator
from itertools import pairwise
from pathlib import PurePosixPath

import yaml
from markdown_it import MarkdownIt
from markdown_it.token import Token

from . import changes
from .exceptions import ConfigError
from .findings import Finding

NAVIGATION = "docs/docs.json"
CHOOSERS = ".druks/house_rules/choosers.yml"
MARKDOWN = MarkdownIt().enable("table")


def check(change: changes.Change) -> list[Finding]:
    if change.paths and not any(
        path.startswith("docs/") or path == CHOOSERS for path in change.paths
    ):
        return []
    site = change.root / NAVIGATION
    catalog = change.root / CHOOSERS
    if change.config.excluded(NAVIGATION) or not (site.is_file() or catalog.is_file()):
        return []
    checkout = change.checkout
    pages = {
        path
        for path in checkout.tracked_files() + checkout.untracked_files()
        if path.startswith("docs/")
        and path.endswith((".md", ".mdx"))
        and (change.root / path).is_file()
    }
    findings = []
    enabled = change.config.rules
    if "docs-navigation" in enabled:
        try:
            navigation = json.loads(site.read_text())["navigation"]
            links = Counter(navigation_pages(navigation))
        except (OSError, ValueError, KeyError, TypeError) as error:
            message = f"Cannot read the navigation. {error}"
            findings.append(Finding(NAVIGATION, 1, "docs-navigation", message))
        else:
            findings.extend(check_navigation(pages, links))

    if not any(rule.startswith("docs-") and rule != "docs-navigation" for rule in enabled):
        return findings
    choosers = set()
    if "docs-chooser-length" in enabled and catalog.is_file():
        try:
            paths = yaml.safe_load(catalog.read_text())
        except yaml.YAMLError as error:
            raise ConfigError(f"{CHOOSERS} is invalid YAML. {error}") from error
        match paths:
            case [*entries] if all(type(path) is str for path in entries):
                choosers = set(entries)
            case _:
                raise ConfigError(f"{CHOOSERS} needs a list of page paths.")

    pages = {path for path in pages if not change.config.excluded(path)}
    edited = pages.intersection(change.files)
    if edited:
        findings.extend(review_prose(change, pages, edited, choosers))
    return findings


def navigation_pages(entry: dict | str) -> Iterator[str]:
    match entry:
        case str(slug):
            yield slug
        case dict():
            for key in ("tabs", "groups", "pages"):
                children = entry.get(key, [])
                if type(children) is not list:
                    raise ValueError(f"{key} must be a list.")
                for child in children:
                    yield from navigation_pages(child)
        case _:
            raise ValueError("Expected a group or a page.")


def check_navigation(pages: set[str], links: Counter[str]) -> Iterator[Finding]:
    files = Counter(
        PurePosixPath(path).relative_to("docs").with_suffix("").as_posix() for path in pages
    )
    for slug in sorted(files.keys() | links.keys()):
        if not files[slug]:
            message = f"Remove the link to {slug} or restore its page."
        elif files[slug] > 1:
            message = f"Keep only one source file for {slug}."
        elif not links[slug]:
            message = f"Add {slug} to the navigation."
        elif links[slug] > 1:
            message = f"{slug} appears {links[slug]} times. Keep one navigation entry."
        else:
            continue
        yield Finding(NAVIGATION, 1, "docs-navigation", message)


def paragraphs(blocks: list[Token]) -> Iterator[tuple[int, str]]:
    """Line and visible text of each paragraph, including list items."""
    for opening, content in pairwise(blocks):
        if opening.type == "paragraph_open" and opening.map and content.children:
            text = "".join(
                " " if part.type in ("softbreak", "hardbreak") else part.content
                for part in content.children
            )
            yield opening.map[0] + 1, " ".join(text.casefold().split())


def review_prose(
    change: changes.Change, pages: set[str], edited: set[str], choosers: set[str]
) -> Iterator[Finding]:
    locations = defaultdict(list)
    copies = []
    duplicates = "docs-duplicate-paragraph" in change.config.rules
    for path in sorted(pages if duplicates else edited):
        blocks = MARKDOWN.parse(change.checkout.read(path) or "")
        current = list(paragraphs(blocks))
        for line, text in current:
            if len(text.split()) >= 30:
                locations[text].append((path, line))
        if path not in edited:
            continue

        words = sum(len(text.split()) for _, text in current)
        if path in choosers and words > 100:
            message = f"Chooser has {words} words. Link to the instructions."
            yield Finding(path, 1, "docs-chooser-length", message, "warning")
        elif words > 350 and any(block.type == "ordered_list_open" for block in blocks):
            message = f"Procedure has {words} words. Check for a second task."
            yield Finding(path, 1, "docs-procedure-length", message, "warning")

        if not duplicates and "docs-page-growth" not in change.config.rules:
            continue
        base = change.base_commit
        original = change.checkout.file_at(base, path) if base else ""
        previous = [text for _, text in paragraphs(MARKDOWN.parse(original or ""))]
        growth = words - sum(len(text.split()) for text in previous)
        if original and growth >= 100:
            message = f"Page grew by {growth} words. Check what you can cut."
            yield Finding(path, 1, "docs-page-growth", message, "warning")

        before = Counter(previous)
        for line, text in current:
            if before[text]:
                before[text] -= 1
            elif text in locations:
                copies.append((path, line, text))

    for path, line, text in copies:
        if len(locations[text]) > 1:
            first, second = locations[text][:2]
            other, number = second if first == (path, line) else first
            message = f"This paragraph also appears at {other}:{number}. Keep one copy."
            yield Finding(path, line, "docs-duplicate-paragraph", message, "warning")
