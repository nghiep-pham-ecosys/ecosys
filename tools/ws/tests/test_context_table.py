"""The repo table of CONTEXT.md must agree with repos.yaml (three rows said private for public repos, 2026-12-28)."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

WS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WS_DIR))

import _wslib as ws  # noqa: E402

ROOT = WS_DIR.parents[1]
ROW = re.compile(r"^\| `([^`]+)` \| (public|private) \| `([^`]+)` \| (\S+) \|", re.M)


def differences(context: str, repos: list[ws.Repo]) -> list[str]:
    """Rows that are missing, unknown or different. `repos` is the public manifest, never the private overlay."""
    table = {name: tuple(rest) for name, *rest in ROW.findall(context)}
    wanted = {repo.name: (repo.visibility, str(repo.path), repo.area) for repo in repos}
    return [
        f"{name}: CONTEXT.md {table.get(name)}, repos.yaml {wanted.get(name)}"
        for name in sorted(table.keys() | wanted.keys())
        if table.get(name) != wanted.get(name)
    ]


class ContextTableTest(unittest.TestCase):
    def test_table_agrees_with_the_manifest(self):
        manifest = ws.load_manifest(ROOT / "repos.yaml")
        context = (ROOT / "CONTEXT.md").read_text(encoding="utf-8")
        self.assertEqual(differences(context, manifest.repos), [])

    def test_each_kind_of_difference_is_found(self):
        manifest = ws.parse_manifest(
            {
                "org": "example-org",
                "repos": [
                    {"name": n, "path": f"projects/{n}", "visibility": "public", "area": "lab", "default_branch": "main"}
                    for n in ("alpha", "beta")
                ],
            }
        )
        good = "| `alpha` | public | `projects/alpha` | lab | x |\n| `beta` | public | `projects/beta` | lab | x |\n"
        self.assertEqual(differences(good, manifest.repos), [])
        self.assertEqual(len(differences(good.replace("public", "private", 1), manifest.repos)), 1)
        self.assertEqual(len(differences(good.splitlines()[0], manifest.repos)), 1)
        self.assertEqual(len(differences(good + good.replace("alpha", "gamma"), manifest.repos)), 1)


if __name__ == "__main__":
    unittest.main()
