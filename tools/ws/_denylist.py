"""The local denylist as the workspace tools read it (spec section 10.2).

One home for the file's place, format and matcher, shared by denylist-scan, the
pre-push scan, ws-status and tools/ship/merge. One term per line, '#' starts a
comment, case-insensitive substring match within one line of text.

Nothing here prints or returns a term in a message: a caller that reports a hit
names its place only. WS_DENYLIST names another file (tests use a synthetic one).
Stdlib only: the pre-push hook may run under any python3 on PATH.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ENV = "WS_DENYLIST"
DEFAULT_DENYLIST = Path.home() / ".config" / "nghiep-pham-ecosys" / "denylist.txt"
RESTORE = "Nghiep restores the file (docs/standards/public-safe-writing.md)"


@dataclass(frozen=True)
class Denylist:
    """The casefolded terms, or the problem that makes the list unusable."""

    terms: tuple[str, ...] = ()
    problem: str = ""  # "missing", "empty" or "unreadable"; "" when the list can be used


def parse_terms(text: str) -> list[str]:
    terms = []
    for raw in text.splitlines():
        term = raw.strip()
        if term and not term.startswith("#"):
            terms.append(term.casefold())
    return terms


def load_terms(path: Path) -> list[str]:
    return parse_terms(path.read_text(encoding="utf-8", errors="replace"))


def local_path() -> Path:
    override = os.environ.get(ENV)
    return Path(override) if override else DEFAULT_DENYLIST


def load(path: Path | None = None) -> Denylist:
    """The list at `path` (default: the local one). Never raises for a bad file."""
    path = path or local_path()
    try:
        if not path.is_file():
            return Denylist(problem="missing")
        terms = load_terms(path)
    except OSError:
        return Denylist(problem="unreadable")
    return Denylist(terms=tuple(terms)) if terms else Denylist(problem="empty")


def hit_lines(text: str, terms) -> list[int]:
    """1-based numbers of the lines that hold a term."""
    out = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        folded = line.casefold()
        if any(t in folded for t in terms):
            out.append(lineno)
    return out
