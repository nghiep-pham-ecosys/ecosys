"""Provenance check for tools/ship/merge (ecosys#138).

A PR into a public repo must say where its content comes from, in exactly one
line of the PR body that starts with `Provenance:`. Accepted forms:

    Provenance: own work
    Provenance: own work, <short note>
    Provenance: derived from <generic source>; compared question by question
        with graded material: none match; privacy review before first push: pass

(the derived form is one line). Work derived from teaching material reached a
public repo twice before anyone compared it with the graded material it came
from; the merge tool is the one gate every merge passes, so it asks here.

Visibility comes from repos.yaml plus the private overlay
private/ops/repos.private.yaml, loaded with the ws tools' loader. A repo that
is in neither list, in another org, or whose manifest cannot be read counts as
public (fail safe). Private repos skip the check.

Stdlib + PyYAML (through tools/ws/_wslib.py).
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

WS_DIR = Path(__file__).resolve().parent.parent / "ws"
if str(WS_DIR) not in sys.path:
    sys.path.insert(0, str(WS_DIR))

import _wslib as ws  # noqa: E402

PUBLIC = "public"
PRIVATE = "private"

LINE_RE = re.compile(r"^\s*provenance\s*:(.*)$", re.IGNORECASE)
OWN_RE = re.compile(r"^own work(\s*,.*)?$", re.IGNORECASE)
DERIVED_RE = re.compile(r"^derived from\b(.*)$", re.IGNORECASE)
COMPARED_RE = re.compile(
    r"^compared question by question with graded material\s*:(.*)$", re.IGNORECASE
)
PRIVACY_RE = re.compile(r"^privacy review before first push\s*:(.*)$", re.IGNORECASE)
NONE_MATCH = "none match"
# An own-work note that names one of these words describes derived work.
DERIVED_WORDS_RE = re.compile(
    r"\b(derived|adapted|based\s+on|ported|copied|course|class|lecture|assignment|client)\b",
    re.IGNORECASE,
)

HOW_TO = "see skills/ship/SKILL.md §1"
COMPARED_CLAUSE = "compared question by question with graded material: none match"
PRIVACY_CLAUSE = "privacy review before first push: pass"


@dataclass(frozen=True)
class Visibility:
    value: str  # PUBLIC or PRIVATE
    source: str  # where the answer came from, for the merge log

    @property
    def is_public(self) -> bool:
        return self.value != PRIVATE


def workspace_root() -> Path:
    """The checkout that holds this tool: tools/ship/_provenance.py -> root."""
    return Path(__file__).resolve().parent.parent.parent


def overlay_path(root: Path) -> Path:
    """The private overlay. A lane worktree (<main>/.tmp-session/wt/<name>) has
    no private/ folder, so look in the main workspace root then."""
    candidate = root / ws.PRIVATE_MANIFEST
    if not candidate.is_file() and root.parent.parent.name == ".tmp-session":
        main_root = root.parent.parent.parent
        alt = main_root / ws.PRIVATE_MANIFEST
        if alt.is_file():
            return alt
    return candidate


@dataclass(frozen=True)
class RequiredChecks:
    names: tuple[str, ...] | None  # None: the manifest does not set them
    source: str  # where the answer came from, for the merge log


def _manifest_entry(repo: str, root: Path | None):
    """(entry or None, org or None, error) for owner/name in the workspace manifest."""
    root = workspace_root() if root is None else Path(root)
    owner, _, name = repo.partition("/")
    try:
        manifest, _ = ws.load_workspace_manifest(root / "repos.yaml", overlay_path(root))
    except ws.ManifestError:
        return None, None, True
    if owner.lower() != manifest.org.lower():
        return None, manifest.org, False
    for entry in manifest.repos:
        if entry.name.lower() == name.lower():
            return entry, manifest.org, False
    return None, manifest.org, False


def repo_visibility(repo: str, root: Path | None = None) -> Visibility:
    """Visibility of owner/name from the workspace manifest; unknown = public."""
    entry, org, broken = _manifest_entry(repo, root)
    if broken:
        # No parser text here: the overlay holds private names (lesson "A parse
        # check in a repo with personal data prints the location").
        return Visibility(
            PUBLIC,
            "repos.yaml or the private overlay could not be read (tools/ws/status "
            "shows why); treated as public",
        )
    if entry is None and org is not None and repo.partition("/")[0].lower() != org.lower():
        return Visibility(PUBLIC, f"not in the workspace org {org}; treated as public")
    if entry is not None:
        where = "the private overlay" if entry.private_manifest else "repos.yaml"
        return Visibility(entry.visibility, f"{entry.visibility} in {where}")
    return Visibility(PUBLIC, "not listed in repos.yaml or the private overlay; treated as public")


def repo_required_checks(repo: str, root: Path | None = None) -> RequiredChecks:
    """The required_checks of owner/name in the workspace manifest, if it sets them."""
    entry, _, broken = _manifest_entry(repo, root)
    if broken:
        return RequiredChecks(None, "repos.yaml could not be read")
    if entry is None or entry.required_checks is None:
        return RequiredChecks(None, "no required_checks in repos.yaml")
    where = "the private overlay" if entry.private_manifest else "repos.yaml"
    return RequiredChecks(entry.required_checks, f"required_checks in {where}")


def _clean(text: str) -> str:
    return text.strip().rstrip(".").strip()


def provenance_lines(body: str) -> list[str]:
    """The value of every line of the body that starts with `Provenance:`."""
    out = []
    for line in (body or "").splitlines():
        m = LINE_RE.match(line)
        if m:
            out.append(m.group(1).strip())
    return out


def check_body(body: str) -> list[str]:
    """Every reason the PR body fails the provenance rule (empty means pass)."""
    lines = provenance_lines(body)
    if not lines:
        return [
            "PR body has no 'Provenance:' line (required for a public repo: add "
            f"'Provenance: own work' or the derived form; {HOW_TO})"
        ]
    if len(lines) > 1:
        return [f"PR body has {len(lines)} 'Provenance:' lines; keep exactly one ({HOW_TO})"]
    value = _clean(lines[0])
    own = OWN_RE.match(value)
    if own:
        word = DERIVED_WORDS_RE.search(own.group(1) or "")
        if word:
            return [
                f"provenance says own work but its note says '{word.group(1)}'; use the derived "
                "form: 'Provenance: derived from <generic source>; "
                f"{COMPARED_CLAUSE}; {PRIVACY_CLAUSE}' ({HOW_TO})"
            ]
        return []
    derived = DERIVED_RE.match(value)
    if not derived:
        return [
            "provenance line is neither 'own work' nor 'derived from ...' "
            f"(got 'Provenance: {value}'; {HOW_TO})"
        ]

    clauses = [_clean(c) for c in value.split(";")]
    reasons = []
    if not _clean(derived.group(1).split(";")[0]):
        reasons.append("provenance says derived but names no source ('derived from <generic source>')")
    compared = [COMPARED_RE.match(c) for c in clauses[1:]]
    compared = [m for m in compared if m]
    privacy = [PRIVACY_RE.match(c) for c in clauses[1:]]
    privacy = [m for m in privacy if m]

    for name, found in (("compared question by question with graded material", compared),
                        ("privacy review before first push", privacy)):
        if len(found) > 1:
            reasons.append(
                f"provenance repeats the clause '{name}' {len(found)} times; give it exactly once"
            )
    if len(compared) > 1 or len(privacy) > 1:
        return reasons
    if not compared:
        reasons.append(f"provenance says derived but lacks '{COMPARED_CLAUSE}'")
    else:
        result = _clean(compared[0].group(1))
        if result.lower() != NONE_MATCH:
            reasons.append(
                "provenance says the comparison with graded material found a match "
                f"(got '{result or 'empty'}'); work that matches graded material stays "
                "out of public repos"
            )
    if not privacy:
        reasons.append(f"provenance says derived but lacks '{PRIVACY_CLAUSE}'")
    else:
        result = _clean(privacy[0].group(1))
        if result.lower() != "pass":
            reasons.append(
                f"provenance says the privacy review did not pass (got '{result or 'empty'}')"
            )
    return reasons
