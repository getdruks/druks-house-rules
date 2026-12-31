"""Map Ruff diagnostics to House Rules findings."""

import json
import pathlib
import subprocess
import sys

from . import changes
from .findings import Finding

CODES = {
    "RET501": "bare-return",
    "PLC0415": "function-level-imports",
    "BLE001": "broad-exceptions",
    "E722": "broad-exceptions",
    "TID252": "parent-relative-imports",
}


def check(change: changes.Change) -> list[Finding]:
    paths = [path for path in change.files if path.endswith(".py")]
    if not paths:
        return []
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--exit-zero",
            "--select",
            ",".join(CODES),
            "--target-version",
            "py311",
            "--output-format",
            "json",
            *paths,
        ],
        cwd=change.root,
        check=True,
        capture_output=True,
        text=True,
    )
    findings = []
    for entry in json.loads(result.stdout):
        rule = CODES.get(entry["code"] or "", "syntax")
        path = pathlib.Path(entry["filename"]).relative_to(change.root).as_posix()
        findings.append(Finding(path, entry["location"]["row"], rule, message(entry)))
    return findings


def message(entry: dict) -> str:
    """Show the absolute import when Ruff can resolve it."""
    fix = entry["fix"]
    if entry["code"] == "TID252" and fix:
        return f"Use `{fix['edits'][0]['content']}`."
    return entry["message"]
