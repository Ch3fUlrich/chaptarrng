"""Seed list, alias and batch state input/output."""

import datetime
import json
import os

from chaptarr_core import AliasTableError, ToolError, norm


SUMMARY_KEYS = ("action", "add", "present", "unmatched", "skip_type", "deferred",
                "new_authors", "catalogue_rows", "pending", "written")


def summary_json(summary):
    """Serialize the stable final summary."""
    out = {k: summary.get(k) for k in SUMMARY_KEYS}
    out["batch"] = summary.get("batch")
    out["halted"] = bool(summary.get("halted"))
    return json.dumps(out)


def print_progress(summary, failed=False):
    """Emit the current progress counters before the summary."""
    batch_str = str(summary.get("batch")) if summary.get("batch") is not None else "none"
    print(f"PROGRESS batch={batch_str} rows_done={summary.get('rows_done', 0)} "
          f"rows_skipped={summary.get('rows_skipped', 0)} halted={1 if failed or summary.get('halted') else 0}")

def load_state(path):
    """Read batch state or mark an unreadable state as halted."""
    st = {}
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                st = json.load(f)
        except Exception:
            st = {"halted": True, "halt_reason": "state file unreadable"}
        if not isinstance(st, dict):
            st = {"halted": True, "halt_reason": "state file unreadable"}
    st.setdefault("halted", False)
    st.setdefault("batches", [])
    st.setdefault("history", [])
    return st

def read_seed(path):
    """Read rows containing five required TSV fields and an optional ISBN."""
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = [p.strip() for p in line.split("\t")]
            if len(parts) < 5 or len(parts) > 6:
                raise ToolError([f"ERROR seed {path} line {ln}: expected 5 or 6 "
                                 f"tab-separated columns, got {len(parts)}"])
            rows.append({"id": parts[0], "title": parts[1], "author": parts[2],
                         "type": parts[3], "lang": parts[4],
                         "isbn": parts[5] if len(parts) > 5 else ""})
    return rows


def is_ebook_seed(row):
    """Identify seed rows eligible for ebook planning."""
    return row["type"] == "ebook" and row["id"].startswith("eb-")


def load_author_aliases(path):
    """Read the operator's exact seed-to-Chaptarr author aliases."""
    try:
        with open(path, encoding="utf-8") as file:
            entries = json.load(file)["aliases"]
        if not isinstance(entries, list):
            raise ValueError("aliases must be a list")
        table = {}
        for entry in entries:
            if not (isinstance(entry, dict)
                    and isinstance(entry.get("seed"), str) and entry["seed"].strip()
                    and isinstance(entry.get("chaptarr"), str) and entry["chaptarr"].strip()):
                raise ValueError("invalid alias entry")
            table[norm(entry["seed"])] = entry["chaptarr"]
        return table
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise AliasTableError(f"Author alias table is unusable ({type(error).__name__}).") from None


def save_json(path, data, mode=0o600):
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    os.fchmod(fd, mode)
    with open(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")

def append_metrics(path, obj):
    """Append a machine-readable record to the owner-only metrics file."""
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.fchmod(fd, 0o600)
    with open(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, sort_keys=True) + "\n")

def utc_now_iso():
    """Return a UTC timestamp for batch records."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
