#!/usr/bin/env python3
"""Chaptarr config as code: export | diff | apply (dry-run default)."""
import argparse
import json
import re
import sys

from chaptarr_api import Client, SettingsError, connection_settings, redact_key
from chaptarr_config_fields import build_create, diff_object
from chaptarr_config_plan import plan_changes
from chaptarr_config_state import (
    CONFIG_SECTIONS, OPTIONAL_CONFIG_SECTIONS, SECTIONS, PlanError, check_payload_guard,
    export_all, is_masked_secret, is_secret_field, save_json, strip_comments,
)
from chaptarr_config_write import (
    ApplyError, _http_error_text, _resolve_deferred_tags, apply_plan,
    effective_sab_clients, validate_sab_categories,
)


class ChaptarrClient(Client):
    """A configuration session with write confirmation and plan diagnostics."""

    def __init__(self, url, api_key, keys=None, allow_write=False, rotate_secrets=False, action="diff"):
        """Create a session using the shared Chaptarr transport."""
        super().__init__(url, api_key)
        self.known_secrets = {api_key}
        sab_key = (keys or {}).get("SABNZBD_API")
        if isinstance(sab_key, str) and sab_key.strip():
            self.known_secrets.add(sab_key)
        self.keys, self.allow_write = keys or {}, allow_write
        self.rotate_secrets = rotate_secrets
        self.action = action
        self.errors = []


    def _req(self, method, path, body=None):
        """Perform one API request, leaving HTTP status available to the caller."""
        return self.request(method, path, body)

    def _write(self, method, path, body, written=0):
        """Validate and send a confirmed write."""
        if not self.allow_write:
            raise RuntimeError(f"Write refused (dry-run): {method} {path}")
        try:
            check_payload_guard(body)
        except ValueError as exc:
            raise ApplyError(method, path, written, exc) from exc
        return self._req(method, path, body)

    def get_section(self, sec):
        """Read an API resource."""
        return self._req("GET", sec)


    def export_all(self, strict=True):
        """Read a redacted snapshot of the managed API routes."""
        return export_all(self.get_section, strict)

    def resolve_val(self, val, required=None, action=None):
        """Resolve a desired secret reference from the named keys file."""
        if isinstance(val, str) and val.startswith("@secret:"):
            sec_name = val[len("@secret:"):].strip()
            sec_val = self.keys.get(sec_name)
            if not sec_val:
                act = action if action is not None else getattr(self, "action", "diff")
                if act == "diff" and sec_name == "SABNZBD_API" and required is not True:
                    return None
                raise ValueError(f"Secret '{sec_name}' is missing or empty in keys file")
            if isinstance(sec_val, str):
                self.known_secrets.add(sec_val)  # any resolved secret is redacted in APPLY-CAUSE
            return sec_val
        return val


    def plan(self, desired, rotate_secrets=None, action=None):
        """Plan the selected configuration changes."""
        return plan_changes(self, desired, rotate_secrets, action)

    def apply_plan(self, writes):
        """Apply the previously planned writes in order."""
        return apply_plan(self, writes)

    _diff_obj = diff_object
    _build_create = build_create
    _resolve_deferred_tags = staticmethod(_resolve_deferred_tags)


def read_desired(path):
    """Load a caller-supplied desired state object."""
    try:
        with open(path, encoding="utf-8") as file:
            desired = json.load(file)
    except (OSError, ValueError):
        raise SettingsError("Expected a readable UTF-8 JSON file for --desired.") from None
    if not isinstance(desired, dict):
        raise SettingsError("Expected a JSON object in --desired.")
    return desired


def main(argv=None):
    """Export settings or run the configuration planner and guarded writer."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keys-file", help="0600 JSON keys file")
    ap.add_argument("--url")
    ap.add_argument("--rotate-secrets", action="store_true", help="Rotate masked secrets")
    sub = ap.add_subparsers(dest="action", required=True)

    p_exp = sub.add_parser("export")
    p_exp.add_argument("--out", required=True)

    p_diff = sub.add_parser("diff")
    p_diff.add_argument("--desired", required=True)
    p_diff.add_argument("--rotate-secrets", action="store_true", help="Rotate masked secrets")

    app_p = sub.add_parser("apply")
    app_p.add_argument("--desired", required=True)
    app_p.add_argument("--yes", action="store_true")
    app_p.add_argument("--backup")
    app_p.add_argument("--rotate-secrets", action="store_true", help="Rotate masked secrets")

    for p in (p_exp, p_diff, app_p):
        p.add_argument("--keys-file", default=argparse.SUPPRESS)
        p.add_argument("--url", default=argparse.SUPPRESS)

    args = ap.parse_args(argv)
    try:
        url, api_key, keys = connection_settings(args.url, args.keys_file)
        if getattr(args, "yes", False) and not args.backup:
            raise SettingsError("--backup FILE is required when --yes is specified")
        desired = read_desired(args.desired) if args.action != "export" else None
    except SettingsError as error:
        ap.error(str(error))

    client = ChaptarrClient(
        url, api_key, keys=keys, allow_write=getattr(args, "yes", False),
        rotate_secrets=getattr(args, "rotate_secrets", False), action=args.action,
    )

    def emit(message):
        """Redact configured or resolved credentials in plan diagnostics."""
        for secret in sorted(client.known_secrets, key=len, reverse=True):
            message = redact_key(message, secret)
        print(message)

    if args.action == "export":
        try:
            backup = client.export_all(strict=True)
            save_json(args.out, backup, mode=0o600)
        except Exception as error:
            emit(f"ERROR export: {_http_error_text(error, client.known_secrets)}")
            return 4
        sections = {}
        for sec in sorted(SECTIONS):
            val = backup.get(sec)
            if isinstance(val, list):
                sections[sec] = len(val)
            elif isinstance(val, dict):
                sections[sec] = 1 if val else 0
            else:
                sections[sec] = 0
        print(json.dumps({
            "action": "export",
            "creates": 0,
            "updates": 0,
            "unmanaged": 0,
            "sections": sections,
        }))
        return 0

    try:
        res = client.plan(desired)
        creates, updates, unmanaged, lines, writes = res
        errors = list(getattr(res, "errors", client.errors))
    except PlanError as exc:
        creates, updates, unmanaged, lines, writes = [], [], [], [], []
        errors = [exc]
    except Exception as exc:
        creates, updates, unmanaged, lines, writes = [], [], [], [], []
        sec = getattr(exc, "section", "desired")
        name = getattr(exc, "name", "config")
        msg = str(exc) if getattr(exc, "section", None) else _http_error_text(exc, client.known_secrets)
        errors = [PlanError(sec, name, msg)]

    if errors:
        for err in errors:
            emit(f"ERROR {err.section} {err.name}: {err.message}")
            unres_tag = getattr(err, "unresolved_tag", None)
            if not unres_tag:
                m = re.match(r"unknown tag (.*?) \(create it in Chaptarr first\)", err.message)
                if m:
                    unres_tag = m.group(1)
            if unres_tag:
                emit(f"SKIP {err.section} {err.name}: unresolved tag {unres_tag}")
        print(json.dumps({
            "action": args.action,
            "creates": len(creates),
            "updates": len(updates),
            "unmanaged": len(unmanaged),
            "written": 0,
            "errors": len(errors),
        }))
        return 4

    for l in lines:
        emit(l)

    if args.action == "diff":
        print(json.dumps({
            "action": "diff",
            "creates": len(creates),
            "updates": len(updates),
            "unmanaged": len(unmanaged),
            "written": 0,
        }))
        return 1 if (creates or updates) else 0

    if args.action == "apply":
        if not args.yes:
            print(json.dumps({
                "action": "apply",
                "creates": len(creates),
                "updates": len(updates),
                "unmanaged": len(unmanaged),
                "written": 0,
            }))
            return 0

        try:
            # Use the exact planned payload for creates/updates, and live state
            # for managed clients with no changes. Never invent missing fields.
            planned = effective_sab_clients(desired, client.get_section("downloadclient"), writes)
            validate_sab_categories(desired, keys, clients=planned)
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ValueError) else _http_error_text(exc, client.known_secrets)
            emit(f"ERROR sab categories: {detail}")
            print(json.dumps({"action": "apply", "written": 0, "errors": 1}))
            return 4
        try:
            backup = client.export_all(strict=True)
        except Exception as error:
            emit(f"ERROR backup: {_http_error_text(error, client.known_secrets)}")
            print(json.dumps({"action": "apply", "written": 0, "errors": 1}))
            return 4
        for sec in SECTIONS:
            if sec not in backup:
                if sec in OPTIONAL_CONFIG_SECTIONS and sec not in desired:
                    continue
                print(f"ERROR {sec} config: backup incomplete, section unavailable on this Chaptarr image")
                print(json.dumps({"action": "apply", "written": 0, "errors": 1}))
                return 4
        try:
            save_json(args.backup, backup, mode=0o600)
        except OSError as error:
            emit(f"ERROR backup: {_http_error_text(error, client.known_secrets)}")
            print(json.dumps({"action": "apply", "written": 0, "errors": 1}))
            return 4

        try:
            written = client.apply_plan(writes)
        except ApplyError as err:
            emit(f"APPLY-FAILED {err.method} {err.path} after {err.written} writes; restore from {args.backup}")
            print(f"APPLY-CAUSE {_http_error_text(err.cause, client.known_secrets)}")
            print(json.dumps({
                "action": "apply",
                "creates": len(creates),
                "updates": len(updates),
                "unmanaged": len(unmanaged),
                "written": err.written,
            }))
            return 3

        res = json.dumps({
            "action": "apply",
            "creates": len(creates),
            "updates": len(updates),
            "unmanaged": len(unmanaged),
            "written": written,
        })
        try:
            r_c, r_u, r_m, r_lines, _ = client.plan(desired, rotate_secrets=False, action="diff")
        except Exception as exc:
            emit(f"REPLAN-FAILED {type(exc).__name__} after {written} writes; restore from {args.backup}")
            print(res)
            return 3
        if r_c or r_u or client.errors:
            for l in r_lines:
                emit(l)
            for err in client.errors:
                emit(f"ERROR {err.section} {err.name}: {err.message}")
                unres_tag = getattr(err, "unresolved_tag", None)
                if not unres_tag:
                    m = re.match(r"unknown tag (.*?) \(create it in Chaptarr first\)", err.message)
                    if m:
                        unres_tag = m.group(1)
                if unres_tag:
                    emit(f"SKIP {err.section} {err.name}: unresolved tag {unres_tag}")
            print(res)
            return 2
        print(res)
        return 0


if __name__ == "__main__":
    sys.exit(main())
