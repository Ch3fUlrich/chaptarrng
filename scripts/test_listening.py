import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from listening import audit, audition, pair


class Listening(unittest.TestCase):
    def test_reject_unsafe_inputs(self):
        from listening import local, xml
        from io import BytesIO
        from defusedxml.common import EntitiesForbidden

        for path in ("../outside", "/absolute", "a\\b", "%2e%2e", "https://example.org"):
            with self.assertRaises(ValueError):
                local("", path)
        with zipfile.ZipFile(BytesIO(), "w") as archive:
            archive.writestr("metadata", '<!DOCTYPE x [<!ENTITY a "text">]><x>&a;</x>')
            with self.assertRaises(EntitiesForbidden):
                xml(archive, "metadata")

    def test_local_review(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            track = root / "part1.m4b"
            metadata = root / "book.txt"
            metadata.write_text(
                ";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=First\n"
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=duration=4",
                    "-i",
                    str(metadata),
                    "-map_metadata",
                    "1",
                    "-map_chapters",
                    "1",
                    "-metadata:s:a:0",
                    "language=eng",
                    "-c:a",
                    "aac",
                    str(track),
                ],
                check=True,
            )
            repeat = root / "part3.m4b"
            shutil.copyfile(track, repeat)
            self.assertEqual(len(audit([track, repeat])), 2)
            audition("Title", [track, repeat], root / "blind", 0)
            self.assertTrue((root / "blind/B.wav").is_file())
            book = root / "book.epub"
            with zipfile.ZipFile(book, "w") as z:
                z.writestr(
                    "META-INF/container.xml",
                    '<container><rootfile full-path="book.opf"/></container>',
                )
                z.writestr(
                    "book.opf",
                    '<package version="3.0" xmlns="http://www.idpf.org/2007/opf"><metadata><language>en</language></metadata><manifest><item id="nav" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/><item id="a" href="ch.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>',
                )
                z.writestr(
                    "nav.xhtml",
                    '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><a href="ch.xhtml#first">First</a></nav>'.replace(
                        "<nav ", "<html><nav "
                    ).replace("</nav>", "</nav></html>"),
                )
                z.writestr("ch.xhtml", '<html><h1 id="first">Chapter</h1></html>')
            out = root / "pair.epub"
            self.assertEqual(pair(book, track)[0]["title"], "First")
            with self.assertRaises(ValueError):
                pair(book, track, out)
            pair(book, track, out, True)
            with zipfile.ZipFile(out) as z:
                self.assertIn(b"ch.xhtml#first", z.read("ng-narration0.smil"))
                self.assertEqual(z.read("ng-narration.m4a"), track.read_bytes())
            with self.assertRaises(FileExistsError):
                pair(book, track, out, True)


if __name__ == "__main__":
    unittest.main()
