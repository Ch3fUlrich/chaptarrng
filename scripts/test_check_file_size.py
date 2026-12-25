"""Tests for check-file-size.py: the rule, merges from upstream, file shapes."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_file_size_testkit import Repo, lines  # noqa: E402


class RuleTests(Repo):
    def long_upstream_file(self, n=500):
        self.put("src/Long.cs", lines(n))
        self.commit("upstream has a long file")
        self.start_ours()

    def test_new_file_of_401_lines_fails_400_passes(self):
        self.start_ours()
        self.put("src/Ok.cs", lines(400))
        self.commit("ours")
        self.assertOk()
        self.put("src/Big.cs", lines(401))
        self.commit("ours")
        self.assertFails("FAIL src/Big.cs: 401 lines > 400, our commits made it 401 longer")

    def test_plus_one_on_a_500_line_file_fails(self):
        self.long_upstream_file()
        self.put("src/Long.cs", lines(500) + "more\n")
        self.commit("ours")
        self.assertFails("FAIL src/Long.cs: 501 lines > 400, our commits made it 1 longer")

    def test_plus_five_then_minus_five_passes(self):
        self.long_upstream_file()
        self.put("src/Long.cs", lines(505))
        self.commit("plus")
        self.put("src/Long.cs", lines(500, "y"))
        self.commit("minus")
        self.assertOk()

    def test_balance_adds_up_over_commits(self):
        self.long_upstream_file()
        self.put("src/Long.cs", lines(510))
        self.commit("plus ten")
        self.put("src/Long.cs", lines(507))
        self.commit("minus three")
        self.assertFails("our commits made it 7 longer")

    def test_shrinking_or_keeping_a_long_file_passes(self):
        self.long_upstream_file()
        self.put("src/Long.cs", lines(450))
        self.commit("shrink")
        self.assertOk()

    def test_split_of_a_long_file_into_two_passes(self):
        self.long_upstream_file(700)
        self.put("src/Long.cs", lines(350))
        self.put("src/LongPart.cs", lines(350, "p"))
        self.commit("split")
        self.assertOk()

    def test_empty_change_passes_and_a_change_before_adoption_does_not_count(self):
        self.put("src/Big.cs", lines(900))
        self.commit("before adoption, ours")
        self.start_ours()
        self.assertOk()

    def test_documents_data_and_vendored_files_are_not_code(self):
        self.start_ours()
        for name in ("notes.md", "data.json", "pic.svg", "yarn.lock", "vendor/lib.js", "a/node_modules/b.js",
                     "third_party/c.cs", "app.min.js", "src/T.g.cs", "src/T.Designer.cs", "types.d.ts",
                     "src/NzbDrone.Core/Datastore/Migration/001_schema.cs", "pic.png"):
            self.put(name, lines(500))
        self.commit("ours")
        self.assertOk()

    def test_suffix_is_compared_without_case(self):
        self.start_ours()
        self.put("src/Big.CS", lines(401))
        self.commit("ours")
        self.assertFails("FAIL src/Big.CS")

    def test_allow_file_needs_a_tab_and_a_reason(self):
        self.put(".filesize-allow", "src/Big.cs\ta table, not logic\n")
        self.commit("upstream")
        self.start_ours()
        self.put("src/Big.cs", lines(900))
        self.commit("ours")
        self.assertOk()
        self.put(".filesize-allow", "src/Big.cs a reason with spaces only\n")
        self.commit("bad allow")
        self.assertFails("want `path<TAB>reason`")


class MergeTests(Repo):
    def upstream_commit(self, rel, text, message="upstream"):
        self.on("up")
        self.put(rel, text) if text is not None else (self.repo / rel).unlink()
        self.commit(message)
        self.on("ours")

    def test_merge_where_upstream_lengthens_a_file_passes(self):
        self.put("src/Up.cs", lines(390))
        self.commit("up")
        self.start_ours()
        self.put("src/Ours.cs", lines(10))
        self.commit("ours")
        self.upstream_commit("src/Up.cs", lines(900))
        self.merge_upstream()
        self.assertOk()

    def test_merge_where_upstream_deletes_or_renames_passes(self):
        self.put("src/Gone.cs", lines(500))
        self.put("src/Moved.cs", lines(500, "m"))
        self.commit("up")
        self.start_ours()
        self.put("src/Ours.cs", lines(10))
        self.commit("ours")
        self.on("up")
        self.git("rm", "-q", "src/Gone.cs")
        self.git("mv", "src/Moved.cs", "src/Renamed.cs")
        self.commit("upstream deletes and renames")
        self.on("ours")
        self.merge_upstream()
        self.assertOk()

    def test_both_sides_changed_ours_shorter_or_equal_passes_ours_longer_fails(self):
        self.put("src/Both.cs", lines(500))
        self.commit("up")
        self.start_ours()
        self.put("src/Both.cs", lines(500) + lines(10, "ours"))
        self.commit("ours +10")
        self.put("src/Both.cs", lines(500) + lines(4, "ours"))
        self.commit("ours -6")
        self.upstream_commit("src/Both.cs", lines(30, "up") + lines(500))
        self.merge_upstream()
        out = self.assertFails("FAIL src/Both.cs: 534 lines > 400, our commits made it 4 longer")
        self.assertNotIn("34 longer", out)

    def test_both_sides_changed_where_ours_shrinks_passes(self):
        self.put("src/Both.cs", lines(500))
        self.commit("up")
        self.start_ours()
        self.put("src/Both.cs", lines(450))
        self.commit("ours shrinks")
        self.upstream_commit("src/Both.cs", lines(500) + lines(10, "up"))
        self.git("merge", "-q", "--no-edit", "up", check=False)
        self.put("src/Both.cs", lines(450) + lines(10, "up"))
        self.commit("merge, conflict resolved")
        self.assertOk()

    def test_criss_cross_merges_between_branches_pass(self):
        self.put("src/Up.cs", lines(390))
        self.commit("up")
        self.start_ours()
        self.git("checkout", "-q", "-b", "feat")
        self.put("src/F.cs", lines(10))
        self.commit("feat")
        self.on("ours")
        self.put("src/O.cs", lines(10))
        self.commit("ours")
        self.git("merge", "-q", "--no-edit", "feat")
        self.on("feat")
        self.git("merge", "-q", "--no-edit", "ours")
        self.on("ours")
        self.upstream_commit("src/Up.cs", lines(800))
        self.git("merge", "-q", "--no-edit", "feat")
        self.merge_upstream()
        self.assertOk()

    def test_upstream_commits_are_not_ours_even_when_they_come_in_by_merge(self):
        self.start_ours()
        self.on("up")
        self.put("src/Up.cs", lines(900))
        self.commit("upstream adds a long file")
        self.on("ours")
        self.merge_upstream()
        self.assertOk()


if __name__ == "__main__":
    unittest.main()
