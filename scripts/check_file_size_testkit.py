"""Shared fixture of the check-file-size tests: throwaway git repositories.

`up` plays the upstream branch (it has none of our files), `ours` is our branch;
the tag `adopt` marks the commit from which the check counts.
"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check-file-size.py"


def lines(n, tag="x"):
    return "".join("%s%d\n" % (tag, i) for i in range(n))


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="filesize-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "up")
        self.git("config", "user.name", "tester")
        self.git("config", "user.email", "tester@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.put("README.md", "x\n")
        self.commit("upstream start")

    def git(self, *args, cwd=None, check=True):
        run = subprocess.run(["git", *args], cwd=str(cwd or self.repo), capture_output=True, text=True)
        if check and run.returncode:
            raise AssertionError("git %s: %s" % (args, run.stderr))
        return run.stdout.strip()

    def put(self, rel, text, binary=False):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text) if binary else path.write_text(text, encoding="utf-8")

    def commit(self, message="c"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def start_ours(self):
        """Branch `ours` from the current upstream state; its first commit is the adoption."""
        self.git("checkout", "-q", "-b", "ours")
        self.commit("adoption")
        self.git("tag", "adopt")

    def on(self, branch):
        self.git("checkout", "-q", branch)

    def merge_upstream(self):
        self.git("merge", "-q", "--no-edit", "up")

    def run_check(self, *extra, cwd=None, since="adopt"):
        args = ["python3", str(SCRIPT), "--upstream", "up"] + (["--since", since] if since else []) + list(extra)
        run = subprocess.run(args, cwd=str(cwd or self.repo), capture_output=True, text=True)
        return run.returncode, run.stdout + run.stderr

    def assertOk(self, *extra, **kw):
        code, out = self.run_check(*extra, **kw)
        self.assertEqual(code, 0, out)
        return out

    def assertFails(self, needle, *extra, expected=1, **kw):
        code, out = self.run_check(*extra, **kw)
        self.assertEqual(code, expected, out)
        self.assertIn(needle, out)
        return out
