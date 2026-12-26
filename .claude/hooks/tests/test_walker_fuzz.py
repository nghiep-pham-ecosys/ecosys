"""Seeded fuzz of the shell walker (ecosys#216): random lines run in bash with a fake git.

The fake git only appends its folder and message to a log. Each line is built from a fixed
grammar (echo, true, false, cd, cat, sh, the fake git) and runs with an empty environment in a
temporary folder, so nothing outside that folder is touched. Redirects stand anywhere among the words. Two things must hold for each line:
- every commit that bash ran is a command the walker returns, or the walker refuses the line;
- when a commit ran in the public folder, claude-link-guard blocks the line.

More rounds by hand: `FUZZ_SEED=7 FUZZ_LINES=5000 python3 -m unittest ...test_walker_fuzz`.
"""

import importlib.util
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _harness  # noqa: E402
import _guardlib as g  # noqa: E402

SEED = int(os.environ.get("FUZZ_SEED", "216"))
LINES = int(os.environ.get("FUZZ_LINES", "250"))
MAX_SECONDS = 1.0  # for one line in both checks; the usual time is a few milliseconds
LINK = "https://claude" + ".ai/code/session_TEST0000"
FAKE_GIT = """#!/bin/sh
while [ $# -gt 0 ]; do
  case "$1" in
    -C) cd "$2" || exit 1; shift 2 ;;
    commit) echo "$(pwd -P) $3" >> "$FUZZ_LOG"; exit 0 ;;
    *) shift ;;
  esac
done
"""


def load_guard():
    spec = importlib.util.spec_from_file_location(
        "claude_link_guard", os.path.join(_harness.HOOKS_DIR, "claude-link-guard.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Lines:
    """Random shell lines. Each commit has its own message, so a missed one can be named."""

    def __init__(self, seed, pub, priv):
        self.rng = random.Random(seed)
        self.pub, self.priv = pub, priv
        self.count = self.functions = 0

    def folder(self):
        return self.rng.choice([self.pub, self.priv, self.priv])

    def redirected(self, *words):
        """The words with up to two redirects in front of, between or after them (ecosys#224)."""
        words = list(words)
        for _ in range(self.rng.choice([0, 0, 1, 2])):
            redirect = self.rng.choice([">/dev/null", "2>/dev/null", "2> /dev/null", "&>/dev/null", ">|/dev/null",
                                        "</dev/null", "2>&1", "3>&1", "<<<x", "> >(cat)", "{fd}>/dev/null"])
            words.insert(self.rng.randrange(len(words) + 1), redirect)
        return " ".join(words)

    def simple(self):
        pick = self.rng.randrange(10)
        if pick < 4:
            self.count += 1
            where = self.rng.choice([[], [], ["-C", self.folder()]])
            return self.redirected("git", *where, "commit", "-m", f"t{self.count}")
        if pick < 6:
            return self.redirected("cd", self.folder())
        return self.rng.choice(["true", "false", "echo x", "echo 'a) b;; esac'", "cd ~", "HOME=" + self.pub,
                                "echo case in", "V=" + self.pub, "cd $V", "cd"])

    def piped(self):
        """A subshell that pipes a commit into sh; the walker must read the fed text."""
        self.count += 1
        return f"(echo 'git commit -m t{self.count}' | sh)"

    def line(self, depth):
        if depth <= 0:
            return self.simple()
        a, b = self.line(depth - 1), self.line(depth - 2)
        self.functions += 1
        name = f"f{self.functions}"  # its own name, or a nested function could call itself forever
        return self.rng.choice([
            f"{a}; {b}", f"{a} && {b}", f"{a} || {b}", f"{a} | {b}", f"{a}\n{b}",
            f"( {a} ); {b}", f"{{ {a}; }}; {b}", f"if {a}; then {b}; fi",
            f"for i in 1 2; do {a}; done; {b}",
            f"case a in a) {a} | true;; esac; {b}", f"case a in b|a) {a};; *) {b};; esac",
            f"case a in\n  (b) {b} ;;\n  (a|c) {a}\nesac", f"case a in b) {b};; a) {a} | cat;; esac",
            f"case a\nin a) {self.piped()};; esac; {b}", f"case a\nin\nb|a) {a}; {self.piped()} ;;\nesac",
            f"case a in a) {self.piped()};; *) {b};; esac", f"case a\nin b) {b};; (a) {a} | cat;; esac",
            f"echo $({a}); {b}", f'echo "$({a})" && {b}', f"X=$({a}); {b}", f"echo `true`; {a}",
            f"echo $(case a in a) {a} | cat;; esac); {b}", f"echo \"$(case b in a|b) {a};; (c) {b};; esac)\"",
            f"echo $( ( {a} ); {b} )", f"cat <({a}); {b}", f"eval '{a}'; {b}" if "'" not in a else f"{a}; {b}",
            f"cat <<E\n$({a})\nE\n{b}", f"{name}() {{ {a}; }}; {name}; {b}",
        ])


class WalkerFuzzTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="walker-fuzz-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.bin, cls.pub, cls.priv = (os.path.join(cls.tmp, d) for d in ("bin", "pub", "priv"))
        for d in (cls.bin, cls.pub, cls.priv):
            os.mkdir(d)
        with open(os.path.join(cls.bin, "git"), "w", encoding="utf-8") as fh:
            fh.write(FAKE_GIT)
        os.chmod(os.path.join(cls.bin, "git"), 0o755)
        for name in ("cat", "sh"):
            os.symlink(shutil.which(name), os.path.join(cls.bin, name))
        cls.log = os.path.join(cls.tmp, "log")
        cls.guard = load_guard()

    def run_line(self, line):
        """[(folder, message)] of the commits that bash ran."""
        open(self.log, "w", encoding="utf-8").close()
        subprocess.run([shutil.which("bash"), "--norc", "--noprofile", "-c", line], cwd=self.priv, timeout=20,
                       env={"PATH": self.bin, "HOME": self.priv, "FUZZ_LOG": self.log}, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        with open(self.log, encoding="utf-8") as fh:
            return [tuple(row.split()) for row in fh]

    def visibility(self, folder, _project):
        return ("private", "priv") if os.path.realpath(folder) == self.priv else ("public", "pub")

    def check_line(self, line):
        ran = self.run_line(line)
        start = time.process_time()
        try:
            seen = {str(c[c.index("-m") + 1]) for c in g.split_commands(line)
                    if str(c[0]) == "git" and "-m" in c[:-1]}
        except g.WalkLimit:
            return True
        self.assertLessEqual({msg for _d, msg in ran}, seen, "the walker missed a commit that ran")
        payload = {"tool_name": "Bash", "cwd": self.priv, "tool_input": {"command": f"{line}\n: {LINK}"}}
        self.guard.folder_visibility.cache_clear()
        with mock.patch.dict(os.environ, {"HOME": self.priv, "CLAUDE_PROJECT_DIR": self.priv}), \
                mock.patch.object(g, "visibility_by_remote", self.visibility):
            reason = self.guard.check(payload)[0]
        self.assertLess(time.process_time() - start, MAX_SECONDS, "too slow")
        if any(folder != self.priv for folder, _msg in ran):
            self.assertTrue(reason, "a commit ran in the public folder and claude-link-guard allowed it")
        return False

    def test_random_lines(self):
        lines = Lines(SEED, self.pub, self.priv)
        refused = 0
        for n in range(LINES):
            line = lines.line(1 + n % 4)
            with self.subTest(line=line):
                refused += self.check_line(line)
        self.assertLess(refused, LINES / 20, "the work limit refuses lines that are not deep")


if __name__ == "__main__":
    unittest.main()
