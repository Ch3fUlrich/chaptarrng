"""Exercise the gate against committed Git trees and pin its CI job."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check-file-size.py"


class FileSizeTests(unittest.TestCase):
    def setUp(self):
        checkout = tempfile.TemporaryDirectory()
        self.addCleanup(checkout.cleanup)
        self.root = Path(checkout.name)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args], cwd=self.root)

    def put(self, path, value):
        (self.root / path).write_bytes(value if isinstance(value, bytes) else b"line\n" * value)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "Fixture")

    def fork(self):
        self.commit()
        self.git("branch", "upstream")
        self.git("update-ref", "refs/remotes/upstream/main", "upstream")

    def check(self, code, message=""):
        run = subprocess.run([sys.executable, SCRIPT], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        self.assertIn(message, run.stdout + run.stderr)

    def test_upstream_growth_only_counts_after_merge(self):
        self.put("a.cs", 450)
        self.fork()
        self.put("fork.txt", 1)
        self.commit()
        self.git("checkout", "-q", "upstream")
        self.put("upstream.txt", 1)
        self.put("a.cs", 451)
        self.commit()
        self.git("update-ref", "refs/remotes/upstream/main", "HEAD")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", "upstream")
        self.commit()
        self.check(1, "'a.cs': 451 lines > 450\n"
                      "Use merge commits for upstream syncs so the gate can recognize upstream history.")
        self.git("merge", "-q", "--no-edit", "upstream")
        self.check(0)

    def test_new_limit_and_head_only(self):
        self.put("seed.txt", 1)
        self.fork()
        self.put("new file.py", b"line\n" * 399 + b"last")
        self.put("generated.g.cs", 850)
        self.commit()
        self.put("new file.py", 401)
        self.check(0)
        self.commit()
        self.check(1, "'new file.py': 401 lines > 400")

    def test_grants_are_extra_for_existing_paths_and_absolute_for_new_paths(self):
        self.put("old.cs", 399)
        self.fork()
        self.put("old.cs", 402)
        self.put("new.cs", 410)
        self.put(".filesize-allow", b"old.cs\t3\tFixture\nnew.cs\t410\tFixture\n")
        self.commit()
        self.check(0)
        self.put("old.cs", 403)
        self.put("new.cs", 411)
        self.commit()
        self.check(1, "'old.cs': 403 lines > 402")
        self.check(1, "'new.cs': 411 lines > 410")

    def test_rename_needs_its_own_grant(self):
        self.put("old.cs", 500)
        self.fork()
        self.git("mv", "old.cs", "renamed.cs")
        self.commit()
        self.check(1, "Git rename from 'old.cs'")
        self.put(".filesize-allow", b"renamed.cs\t500\tFixture\n")
        self.commit()
        self.check(0)

    def test_config_error_and_missing_history(self):
        self.git("commit", "--allow-empty", "-qm", "Fixture")
        self.check(2, "upstream/main")
        self.git("update-ref", "refs/remotes/upstream/main", "HEAD")
        for entry in (b"a.cs\t-1\tFixture\n", b"a.cs\t1\t\n", b"a.cs\t1\tX\na.cs\t2\tY\n"):
            with self.subTest(entry=entry):
                self.put(".filesize-allow", entry)
                self.commit()
                self.check(1, ".filesize-allow")


class WorkflowTests(unittest.TestCase):
    def test_job(self):
        workflow = (ROOT / ".github/workflows/file-size-limit.yml").read_text()
        jobs = json.loads(workflow.split("\njobs: ", 1)[1])
        self.assertEqual(jobs, {"file-size": {
            "runs-on": "ubuntu-24.04", "timeout-minutes": 10,
            "steps": [
                {"uses": "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
                 "with": {"fetch-depth": 0, "persist-credentials": False}},
                {"name": "Fetch upstream history", "run":
                 "git fetch --no-tags --filter=blob:none https://github.com/snapetech-org/chaptarrng "
                 "+refs/heads/main:refs/remotes/upstream/main"},
                {"run": "python3 -m unittest -q scripts/test_check_file_size.py"},
                {"run": "python3 scripts/check-file-size.py"},
            ],
        }})
