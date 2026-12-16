"""Local audiobook review, blind samples and chapter-level EPUB 3 alignment."""

import argparse
import html
import json
import posixpath
import random
import re
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from defusedxml.ElementTree import fromstring
from pathlib import Path
from urllib.parse import unquote


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=3600)


def media_input(path):
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError("Expected a regular audio file")
    return ["-protocol_whitelist", "file", "-format_whitelist",
            "mov,mp4,m4a,3gp,3g2,mj2,mp3,aac,flac,ogg,wav,matroska,webm", "-i", str(path)]


def probe(path):
    return json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                *media_input(path),
                "-show_chapters",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
            ]
        ).stdout
    )


def audio(path):
    return [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-v",
        "info",
        *media_input(path),
        "-map",
        "0:a:0",
        "-vn",
    ]


def audit(parts, threshold=10):
    seen = {}
    previous = None
    issues = []
    for path in parts:

        def warn(reason, start=0, path=path):
            issues.append(
                {"file": path.name, "seconds": max(0, start), "reason": reason}
            )

        suffix = re.search(r"(\d+)$", path.stem)
        number = int(suffix[1]) if suffix else None
        if previous is not None and number is not None and number != previous + 1:
            warn("Check part numbering after " + str(previous))
        previous = number
        try:
            info = probe(path)
            end = 0
            for c in info["chapters"]:
                start = float(c["start_time"])
                if abs(start - end) > 0.25 or float(c["end_time"]) <= start:
                    warn("Check chapter gap or overlap", start)
                end = float(c["end_time"])
            if end and abs(float(info["format"]["duration"]) - end) > 1:
                warn("Check final chapter end", end)
            result = run(
                audio(path)
                + [
                    "-xerror",
                    "-af",
                    "silencedetect=noise=-45dB:d=" + str(threshold),
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-f",
                    "hash",
                    "-hash",
                    "sha256",
                    "-",
                ]
            )
            for at in re.findall(r"silence_start: ([\d.e+-]+)", result.stderr):
                warn("Possible long silence", float(at))
            digest = result.stdout.strip()
            if not digest.startswith("SHA256="):
                raise ValueError()
            if digest in seen:
                warn("Repeated audio from " + seen[digest])
            seen[digest] = path.name
        except (subprocess.CalledProcessError, ValueError, KeyError):
            warn("Could not fully decode or verify this part")
    return issues


def audition(series, parts, output, start):
    if not 2 <= len(parts) <= 12:
        raise ValueError("Choose 2 to 12 local performances")
    output = output.resolve()
    output.mkdir(mode=0o700)
    parts = list(parts)
    random.SystemRandom().shuffle(parts)
    page = [
        '<!doctype html><meta charset="utf-8"><title>Blind audition</title><h1>'
        + html.escape(series)
        + "</h1>"
    ]
    for idx, path in enumerate(parts):
        label = chr(65 + idx)
        clip = label + ".wav"
        run(
            audio(path)
            + [
                "-ss",
                str(start),
                "-t",
                "30",
                "-af",
                "loudnorm=I=-18:TP=-2:LRA=7",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-n",
                str(output / clip),
            ]
        )
        if (output / clip).stat().st_size < 44100 * 4:
            raise ValueError("Choose an earlier start time")
        page.append(
            "<p>"
            + label
            + ' <audio controls src="'
            + clip
            + '"></audio> <button data-choice="'
            + html.escape(path.name, quote=True)
            + '">Choose '
            + label
            + "</button></p>"
        )
    page.append(
        """<output aria-live="polite"></output><details><summary>Reveal the performances</summary><ol type="A">"""
    )
    page.extend("<li>" + html.escape(p.name) + "</li>" for p in parts)
    page.append("""</ol></details><script>
const key='narration/'+document.querySelector('h1').textContent;
const out=document.querySelector('output');
for(const button of document.querySelectorAll('button'))button.onclick=()=>{
 out.textContent=button.dataset.choice;
 try{localStorage.setItem(key,button.dataset.choice);out.textContent+=' · saved in this browser'}catch{out.textContent+=' · storage unavailable'}
};
try{const prior=localStorage.getItem(key);if(prior)out.textContent='Previous choice · '+prior}catch{}
document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(a=>{if(a!==e.target)a.pause()}),true);
</script>""")
    with (output / "index.html").open("x", encoding="utf8") as index:
        index.write("\n".join(page))


def clean(label):
    return " ".join(re.findall(r"\w+", label.casefold()))


def xml(z, path):
    if z.getinfo(path).file_size > 8000000:
        raise ValueError("Oversize metadata")
    return fromstring(z.read(path))


def local(base, href):
    path = posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(href)))
    if path in (".", "..") or path.startswith(("../", "/")) or ":" in path or "\\" in path:
        raise ValueError("Nonlocal link")
    return path


def pair(epub, sound, output=None, confirmed=False):
    """Link one distinct spine document per chapter. Never guess offsets."""
    info = probe(sound)
    stream = next(s for s in info["streams"] if s["codec_type"] == "audio")
    chapters = info["chapters"]
    with zipfile.ZipFile(epub) as z:
        entries = z.infolist()
        if len(entries) > 10000 or sum(i.file_size for i in entries) > 1024**3:
            raise ValueError("Oversize EPUB")
        for entry in entries:
            name = entry.filename.removesuffix("/")
            if (entry.orig_filename != entry.filename or local("", name) != name
                    or entry.flag_bits & 1 or entry.file_size > 64 * 1024**2):
                raise ValueError("Unsafe EPUB member")
        if (
            len(z.namelist()) != len(set(z.namelist()))
            or "META-INF/encryption.xml" in z.namelist()
        ):
            raise ValueError("Duplicate or encrypted entries")
        opf = xml(z, "META-INF/container.xml").find(".//{*}rootfile").get("full-path")
        root = xml(z, opf)
        manifest = root.find("{*}manifest")
        meta = root.find("{*}metadata")
        lang = meta.findtext("{*}language", "").lower().split("-")[0]
        alang = stream.get("tags", {}).get("language", "und").lower()
        iso = {
            "eng": "en",
            "fra": "fr",
            "fre": "fr",
            "deu": "de",
            "ger": "de",
            "spa": "es",
            "ita": "it",
            "jpn": "ja",
            "por": "pt",
        }
        if lang and alang != "und" and iso.get(alang, alang) != lang:
            raise ValueError("Conflicting language metadata")
        items = {i.get("id"): i for i in manifest}
        nav = next(i for i in manifest if "nav" in i.get("properties", "").split())
        navpath = local(opf, nav.get("href"))
        toc = next(
            n
            for n in xml(z, navpath).iterfind(".//{*}nav")
            if "toc" in n.get("{http://www.idpf.org/2007/ops}type", "").split()
        )
        links = [
            ("".join(a.itertext()), a.get("href"))
            for a in toc.iterfind(".//{*}a")
            if a.get("href")
        ]
        if not chapters or len(links) != len(chapters):
            raise ValueError("Chapter counts differ or unavailable")
        docs = {
            local(opf, i.get("href")): i
            for i in manifest
            if i.get("media-type") == "application/xhtml+xml"
        }
        order = [i.get("idref") for i in root.find("{*}spine")]
        matches = []
        last = -1
        end = 0
        for (name, href), c in zip(links, chapters):
            title = c.get("tags", {}).get("title", "")
            path, _, frag = href.partition("#")
            doc = docs[local(navpath, path)]
            at = order.index(doc.get("id"))
            begin, finish = float(c["start_time"]), float(c["end_time"])
            if (
                at <= last
                or not clean(name)
                or clean(name) != clean(title)
                or not (0 <= begin < finish <= float(info["format"]["duration"]) + 0.2)
                or abs(begin - end) > 0.25
            ):
                raise ValueError("Uncertain match at " + name)
            if frag and not any(
                i.get("id") == unquote(frag)
                for i in xml(z, local(navpath, path)).iter()
            ):
                raise ValueError("Missing anchor at " + name)
            last, end = at, finish
            matches.append((name, doc, frag, begin, finish))
        if not output:
            return [
                {"title": name, "start": a, "end": b} for name, d, f, a, b in matches
            ]
        if (
            not confirmed
            or not root.get("version", "").startswith("3")
            or stream["codec_name"] != "aac"
            or "mp4" not in info["format"]["format_name"]
            or any("media-overlay" in i.attrib for i in manifest)
        ):
            raise ValueError(
                "Requires confirmation, plain EPUB 3 and AAC in MP4 without existing overlays"
            )
        if abs(float(info["format"]["duration"]) - end) > 1:
            raise ValueError("Unmapped ending")
        prefix = "{http://www.idpf.org/2007/opf}"
        base = posixpath.dirname(opf)
        asset = "ng-narration.m4a"
        if any(k.startswith("ng-narration") for k in items) or any(
            posixpath.basename(p).startswith("ng-narration") for p in z.namelist()
        ):
            raise ValueError("Overlay name conflict")
        ET.SubElement(
            manifest,
            prefix + "item",
            {"id": "ng-narration", "href": asset, "media-type": "audio/mp4"},
        )
        additions = {}
        for idx, (_, doc, frag, a, b) in enumerate(matches):
            key = "ng-narration" + str(idx)
            file = key + ".smil"
            doc.set("media-overlay", key)
            ET.SubElement(
                manifest,
                prefix + "item",
                {"id": key, "href": file, "media-type": "application/smil+xml"},
            )
            ET.SubElement(
                meta,
                prefix + "meta",
                {"property": "media:duration", "refines": "#" + key},
            ).text = "%.3fs" % (b - a)
            smil = ET.Element(
                "smil", {"xmlns": "http://www.w3.org/ns/SMIL", "version": "3.0"}
            )
            par = ET.SubElement(ET.SubElement(smil, "body"), "par")
            ET.SubElement(
                par, "text", {"src": doc.get("href") + ("#" + frag if frag else "")}
            )
            ET.SubElement(
                par,
                "audio",
                {"src": asset, "clipBegin": f"{a:.3f}s", "clipEnd": f"{b:.3f}s"},
            )
            additions[posixpath.join(base, file)] = ET.tostring(smil, encoding="utf-8")
        ET.SubElement(
            meta, prefix + "meta", {"property": "media:duration"}
        ).text = f"{sum(b - a for _, _, _, a, b in matches):.3f}s"
        with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as out:
            out.writestr(
                "mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED
            )
            for k in z.namelist():
                if k not in (opf, "mimetype"):
                    out.writestr(k, z.read(k))
            out.writestr(opf, ET.tostring(root, encoding="utf-8"))
            for k, v in additions.items():
                out.writestr(k, v)
            out.write(sound, posixpath.join(base, asset), zipfile.ZIP_STORED)
        return {"output": str(output), "chapters": len(matches)}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="cmd", required=True)
    for label in ["audit", "audition"]:
        p = sub.add_parser(label)
        p.add_argument("parts", type=Path, nargs="+")
    p.add_argument("--series", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--start", type=float, default=0)
    p = sub.add_parser("pair")
    p.add_argument("book", type=Path)
    p.add_argument("audio", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument(
        "--confirmed-language-translation-and-unabridged",
        action="store_true",
        dest="confirmed",
    )
    args = cli.parse_args()
    try:
        if args.cmd == "audit":
            print(json.dumps(audit(args.parts), indent=2))
        elif args.cmd == "audition":
            audition(args.series, args.parts, args.out, args.start)
        else:
            print(
                json.dumps(
                    pair(args.book, args.audio, args.out, args.confirmed), indent=2
                )
            )
    except (
        OSError,
        StopIteration,
        KeyError,
        ValueError,
        ET.ParseError,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
    ) as err:
        cli.error(str(err) or "Required metadata is missing")
