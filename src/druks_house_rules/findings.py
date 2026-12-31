import dataclasses
from typing import Literal


@dataclasses.dataclass(frozen=True, order=True)
class Finding:
    """One place where a rule does not hold.

    ``path`` is relative to the checkout root. A finding about a commit uses
    ``commit:<sha>`` and a finding about the pull request body uses ``pr-body``.
    """

    path: str
    line: int
    rule: str
    message: str
    level: Literal["failure", "warning"] = "failure"

    def __str__(self) -> str:
        prefix = "warning: " if self.level == "warning" else ""
        return f"{self.path}:{self.line} {self.rule} {prefix}{self.message}"
