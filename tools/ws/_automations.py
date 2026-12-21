"""Scheduled GitHub workflows versus the rows of private/ops/automations.md (ecosys#180).

Every scheduled job that touches the workspace has a row in the automations file (spec section 8, ADR 0006). A
scheduled workflow added to a repo without a row there runs unseen: the session start and the Sunday review read
only the file. `missing_rows` names those workflows; `tools/ws/automations-check` prints them and
session-start-check warns about them.

What counts as a scheduled workflow: a file `.github/workflows/*.yml` or `*.yaml` in the local clone of a repo of
repos.yaml (plus the private overlay) whose `on` trigger holds `schedule` (a mapping key, a list item or the bare
string). A file that is not valid YAML counts as scheduled when a line starts with `schedule:`, so a broken file
cannot hide a cron. A repo that is not cloned is skipped with a note.

What counts as a row: a Markdown table row (a line that starts with `|`, not a separator) of the automations file,
outside a section whose heading contains "retired". A row covers a workflow when it names the repo and either the
workflow file name (`publish.yml`) or the workflow's `name:` value. Names are matched as whole tokens, without
case: `ci.yml` does not match `ci.yml.bak`, and `ecosys` does not match `nghiep-pham-ecosys`. The table writes
rows like "lab-to-prod publish | GitHub Actions `publish.yml` | ...".

Stdlib + PyYAML.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

AUTOMATIONS_REL = os.path.join("private", "ops", "automations.md")
WORKFLOW_DIR = os.path.join(".github", "workflows")
WORKFLOW_SUFFIXES = (".yml", ".yaml")
WT_MARKERS = (os.path.join(".tmp-session", "wt"), os.path.join(".claude", "worktrees"))
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
SEPARATOR_RE = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
SCHEDULE_LINE_RE = re.compile(r"^\s*-?\s*['\"]?schedule['\"]?\s*:", re.MULTILINE)


@dataclass(frozen=True)
class Workflow:
    repo: str
    file: str  # file name, for example publish.yml
    name: str | None  # the workflow's `name:` value

    def label(self) -> str:
        shown = f"{self.repo}/.github/workflows/{self.file}"
        return f"{shown} (name: {self.name})" if self.name else shown


def workspace_root_of(path: Path) -> Path:
    """The workspace root: `path` without a `.tmp-session/wt/<lane>` or `.claude/worktrees/<name>` tail."""
    text = os.path.normpath(str(path))
    for marker in WT_MARKERS:
        idx = (text + os.sep).find(os.sep + marker + os.sep)
        if idx > 0:
            return Path(text[:idx])
    return Path(text)


def has_schedule(data: object) -> bool:
    """True when a parsed workflow has a `schedule` trigger. PyYAML reads the key `on` as True (YAML 1.1)."""
    if not isinstance(data, dict):
        return False
    on = data.get("on", data.get(True))
    if isinstance(on, str):
        return on.strip() == "schedule"
    if isinstance(on, list):
        return "schedule" in on
    if isinstance(on, dict):
        return "schedule" in on
    return False


def read_workflow(path: Path) -> tuple[bool, str | None]:
    """(scheduled, name) of one workflow file. Invalid YAML: scheduled when a line starts with `schedule:`."""
    import yaml

    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return bool(SCHEDULE_LINE_RE.search(text)), None
    name = data.get("name") if isinstance(data, dict) else None
    return has_schedule(data), name.strip() if isinstance(name, str) and name.strip() else None


def scheduled_workflows(repo_name: str, repo_path: Path) -> list[Workflow]:
    """The scheduled workflows of one checked-out repo, sorted by file name."""
    folder = repo_path / WORKFLOW_DIR
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.iterdir()):
        if path.suffix not in WORKFLOW_SUFFIXES or not path.is_file():
            continue
        scheduled, name = read_workflow(path)
        if scheduled:
            found.append(Workflow(repo_name, path.name, name))
    return found


def table_rows(text: str) -> list[str]:
    """Every Markdown table row outside a section whose heading contains "retired" (header rows included)."""
    rows: list[str] = []
    skip_level = 0
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            if skip_level and level <= skip_level:
                skip_level = 0
            if not skip_level and "retired" in m.group(2).lower():
                skip_level = level
            continue
        if skip_level:
            continue
        stripped = line.strip()
        if stripped.startswith("|") and not SEPARATOR_RE.match(stripped):
            rows.append(stripped)
    return rows


def _has_token(text: str, token: str) -> bool:
    return re.search(r"(?<![\w.-])" + re.escape(token) + r"(?![\w-]|\.\w)", text, re.IGNORECASE) is not None


def row_covers(row: str, wf: Workflow) -> bool:
    """True when the row names the repo and the workflow file name or the workflow name."""
    if not _has_token(row, wf.repo):
        return False
    return _has_token(row, wf.file) or bool(wf.name and _has_token(row, wf.name))


def missing_rows(workflows: list[Workflow], automations_text: str) -> list[Workflow]:
    rows = table_rows(automations_text)
    return [wf for wf in workflows if not any(row_covers(row, wf) for row in rows)]
