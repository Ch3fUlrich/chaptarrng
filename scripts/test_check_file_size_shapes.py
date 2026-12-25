"""Tests for check-file-size.py: renames, odd names and bytes, binaries, refs and errors."""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_file_size_testkit import SCRIPT, Repo, lines  # noqa: E402


class ShapeTests(Repo):
    def test_pure_rename_of_a_long_file_passes_rename_plus_a_line_fails(self):
        self.put("src/Old.cs", lines(500))
        self.commit("up")
        self.start_ours()
        self.git("mv", "src/Old.cs", "src/New.cs")
        self.commit("rename")
        self.assertOk()
        self.put("src/New.cs", lines(500) + "more\n")
        self.commit("grow")
        self.assertFails("FAIL src/New.cs: 501 lines > 400, our commits made it 1 longer")

    def test_rename_that_rewrites_the_whole_file_counts_as_new(self):
        self.put("src/Old.cs", lines(450))
        self.commit("up")
        self.start_ours()
        self.git("rm", "-q", "src/Old.cs")
        self.put("src/New.cs", lines(450, "y"))
        self.commit("rewrite")
        self.assertFails("FAIL src/New.cs: 450 lines > 400, our commits made it 450 longer")

    def test_copy_of_a_long_file_counts_as_new(self):
        self.put("src/Old.cs", lines(500))
        self.commit("up")
        self.start_ours()
        self.put("src/Copy.cs", lines(500))
        self.commit("copy")
        self.assertFails("FAIL src/Copy.cs")

    def test_deleted_long_file_passes(self):
        self.put("src/Old.cs", lines(900))
        self.commit("up")
        self.start_ours()
        self.git("rm", "-q", "src/Old.cs")
        self.commit("delete")
        self.assertOk()

    def test_type_change_is_judged_by_its_new_side(self):
        self.start_ours()
        (self.repo / "src").mkdir()
        (self.repo / "src/A.cs").symlink_to("../README.md")
        self.commit("link")
        (self.repo / "src/A.cs").unlink()
        self.put("src/A.cs", lines(401))
        self.commit("link becomes a file")
        self.assertFails("FAIL src/A.cs: 401 lines")

    def test_code_file_with_a_nul_byte_is_a_violation_not_a_skip(self):
        self.start_ours()
        self.put("src/Blob.cs", b"\0" + b"line\n" * 10, binary=True)
        self.commit("ours")
        self.assertFails("FAIL src/Blob.cs: not readable as text")

    def test_names_with_spaces_non_ascii_letters_and_a_newline(self):
        self.start_ours()
        self.put("src/My File Ä ü.cs", lines(401))
        self.put("src/a\nb.cs", lines(401))
        self.put("src/ok ß.cs", lines(5))
        self.commit("ours")
        out = self.assertFails("FAIL src/My File Ä ü.cs: 401 lines")
        self.assertIn("FAIL src/a\\nb.cs: 401 lines", out)
        self.assertNotIn("ok ß", out)

    def test_last_line_without_a_newline_counts(self):
        self.start_ours()
        self.put("src/A.cs", lines(400) + "tail")
        self.commit("ours")
        self.assertFails("FAIL src/A.cs: 401 lines")


class RefTests(Repo):
    def test_shallow_clone_is_an_error_not_a_pass(self):
        self.start_ours()
        self.put("src/Big.cs", lines(900))
        self.commit("ours")
        clone = self.tmp / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-local", "--branch", "ours",
                        "file://%s" % self.repo, str(clone)], check=True, capture_output=True)
        self.git("fetch", "-q", "--depth", "1", "origin", "up:refs/remotes/origin/up", cwd=clone)
        self.assertFails("shallow", "--upstream", "origin/up", expected=2, cwd=clone)

    def test_missing_upstream_ref_is_an_error(self):
        self.start_ours()
        self.assertFails("no-such", "--upstream", "no-such", expected=2)

    def test_adoption_is_found_from_the_commit_that_added_the_script(self):
        self.start_ours()
        self.put("scripts/check-file-size.py", "# the check\n")
        self.commit("adopt the check")
        self.put("src/Big.cs", lines(401))
        self.commit("ours")
        self.assertFails("FAIL src/Big.cs", since=None)

    def test_adoption_not_found_is_an_error(self):
        self.start_ours()
        self.assertFails("cannot find the commit that added", expected=2, since=None)

    def test_outside_a_repository_is_an_error(self):
        code, out = self.run_check(cwd=self.tmp)
        self.assertEqual(code, 2, out)

    def test_head_argument_checks_another_revision(self):
        self.start_ours()
        self.put("src/Big.cs", lines(900))
        self.commit("ours")
        self.on("up")
        self.assertFails("FAIL src/Big.cs", "--head", "ours")


class LeavingAndComingBackTests(Repo):
    def grown(self, text):
        self.put("src/Long.cs", lines(500))
        self.commit("up")
        self.start_ours()
        self.git("rm", "-q", "src/Long.cs")
        self.commit("remove")
        self.put("src/Long.cs", text)
        self.commit("back")

    def test_deleted_and_written_again_shorter_passes_longer_fails(self):
        self.grown(lines(450, "y"))
        self.assertOk()
        self.put("src/Long.cs", lines(501, "y"))
        self.commit("longer than it was")
        self.assertFails("our commits made it 1 longer")

    def test_a_rename_out_of_the_code_and_back_is_no_growth(self):
        self.put("src/Long.cs", lines(500))
        self.commit("up")
        self.start_ours()
        self.git("mv", "src/Long.cs", "src/Long.txt")
        self.commit("out")
        self.git("mv", "src/Long.txt", "src/Long.cs")
        self.commit("back")
        self.assertOk()

    def test_a_line_ends_with_a_newline_only(self):
        self.start_ours()
        self.put("src/One.cs", "a\u2028" * 500 + "\n")
        self.commit("one line")
        self.assertOk()

    def test_a_revision_before_the_check_is_undecided(self):
        self.start_ours()
        self.git("branch", "before")
        self.put("scripts/check-file-size.py", "# the check\n")
        self.commit("adopt")
        self.assertFails("cannot find the commit that added", "--head", "before", expected=2, since=None)


class WorkflowTests(unittest.TestCase):
    def test_workflow_triggers_permissions_checkout_and_upstream_fetch(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed")
        path = Path(__file__).resolve().parents[1] / ".github/workflows/file-size-limit.yml"
        flow = yaml.safe_load(path.read_text())
        on = flow.get("on", flow.get(True))
        self.assertIn("homelab/**", on["push"]["branches"])
        self.assertTrue({"homelab/**", "develop", "main"} <= set(on["pull_request"]["branches"]))
        self.assertNotIn("pull_request_target", on)
        self.assertEqual(flow["permissions"], {"contents": "read"})
        job = flow["jobs"]["file-size"]
        self.assertEqual(job["permissions"], {"contents": "read"})
        checkout = job["steps"][0]
        self.assertRegex(checkout["uses"], r"^actions/checkout@[0-9a-f]{40}")
        self.assertEqual(checkout["with"], {"fetch-depth": 0, "persist-credentials": False})
        text = path.read_text()
        self.assertIn("refs/remotes/upstream/main", text)
        self.assertIn("UPSTREAM_URL: https://github.com/snapetech-org/chaptarrng\n", text)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("github.event.", text.replace("github.event_name", ""))
        self.assertIn("--upstream upstream/main", text)


class ModuleTests(unittest.TestCase):
    def test_what_counts_as_code(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("check_file_size", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for path in ("a.cs", "frontend/src/A.TSX", "b.py", "x/y.sh", "s.css", "z.mjs"):
            self.assertTrue(mod.is_code(path), path)
        for path in ("a.md", "a.json", "a.lock", "a.min.js", "vendor/a.js", "A.G.CS", "a.png",
                     "src/NzbDrone.Core/Datastore/BookshelfMigration/001_x.cs"):
            self.assertFalse(mod.is_code(path), path)


