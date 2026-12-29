import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "install_update_verifier", Path(__file__).with_name("install-update-verifier.py")
)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class DownloadSourceTests(unittest.TestCase):
    commit = "a" * 40

    def run_download(self, payload, digest=None):
        manifest = {
            "source_commit": self.commit,
            "source_sha256": digest or hashlib.sha256(payload).hexdigest(),
        }

        def write_archive(args, check):
            self.assertTrue(check)
            archive_path = Path(args[args.index("--output") + 1])
            archive_path.write_bytes(payload)

        with patch.object(verifier.shutil, "which", return_value="/usr/bin/curl"), patch.object(
            verifier.subprocess, "run", side_effect=write_archive
        ) as run:
            result = verifier.download_source(manifest)
        return result, run.call_args.args[0]

    def test_download_uses_bounded_retries_for_transient_curl_failures(self):
        payload = b"pinned source archive"

        result, command = self.run_download(payload)

        self.assertEqual(result, payload)
        for option, value in (
            ("--max-time", "60"),
            ("--retry", "3"),
            ("--retry-delay", "2"),
            ("--retry-max-time", "180"),
        ):
            self.assertEqual(command[command.index(option) + 1], value)
        self.assertIn("--max-filesize", command)
        self.assertEqual(command[-1], f"https://codeload.github.com/cli/cli/tar.gz/{self.commit}")

    def test_download_still_rejects_a_source_archive_with_the_wrong_digest(self):
        with self.assertRaisesRegex(ValueError, "pinned SHA-256"):
            self.run_download(b"untrusted source archive", digest="b" * 64)


if __name__ == "__main__":
    unittest.main()
