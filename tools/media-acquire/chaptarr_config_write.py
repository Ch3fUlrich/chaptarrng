"""Validate and apply a configuration write plan."""
import json
import urllib.error
import urllib.request

from chaptarr_config_state import (
    OPTIONAL_CONFIG_SECTIONS, ROOT_PROFILE_SECTIONS, SECTIONS, TAG_KEYS,
    _resolve_root_profiles, check_payload_guard,
)

class ApplyError(Exception):
    def __init__(self, method, path, written, cause):
        super().__init__(f"{method} {path} failed after {written} writes: {cause}")
        self.method = method
        self.path = path
        self.written = written
        self.cause = cause


_ERR_FIELDS = ("error", "message", "errorMessage", "propertyName")
_ERR_CAP = 200


def _http_error_text(exc, secrets=()):
    """Diagnostic for an apply failure: HTTP status plus whitelisted error fields only.

    Never the request body, headers or unknown response keys (a server may echo the token).
    Known secret values are replaced with <redacted> in what is printed: a validation message
    may quote the attempted value.
    """
    if not isinstance(exc, urllib.error.HTTPError):
        # Never str(exc): http.client echoes a bad header value (the API key) in its message.
        if isinstance(exc, urllib.error.URLError):
            return f"{type(exc).__name__}: {type(exc.reason).__name__}"
        return type(exc).__name__
    parts = []
    try:
        body = json.loads(exc.read().decode("utf-8", "replace"))
    except Exception:
        body = None
    for item in body if isinstance(body, list) else [body]:
        if isinstance(item, dict):
            parts += [f"{k}={item[k]}" for k in _ERR_FIELDS if isinstance(item.get(k), str)]
    text = "; ".join(parts)
    for secret in sorted({x for x in secrets if isinstance(x, str) and x.strip()}, key=len, reverse=True):
        text = text.replace(secret, "<redacted>").replace(secret.strip(), "<redacted>")
    if any(x.strip() and x.strip() in text for x in secrets if isinstance(x, str)):
        text = "<withheld>"  # a secret that is a substring of the placeholder survives replacement
    return f"HTTP {exc.code}" + (": " + text[:_ERR_CAP] if text else "")


def _resolve_deferred_tags(payload, live_tags):
    """Resolve labels created earlier against the current tag IDs."""
    tag_map = {}
    for t in live_tags:
        if isinstance(t, dict) and "id" in t:
            name = t.get("label") or t.get("name")
            if name:
                tag_map[str(name)] = t["id"]
            tag_map[str(t["id"])] = t["id"]

    def _resolve(obj):
        if isinstance(obj, dict):
            res = {}
            for k, v in obj.items():
                if k in TAG_KEYS and isinstance(v, list):
                    resolved_list = []
                    for item in v:
                        if isinstance(item, str) and item.startswith("__deferred_tag__:"):
                            tag_name = item[len("__deferred_tag__:"):].strip()
                            if tag_name in tag_map:
                                resolved_list.append(tag_map[tag_name])
                            else:
                                raise RuntimeError(f"Deferred tag '{tag_name}' could not be resolved from live tags")
                        else:
                            resolved_list.append(item)
                    res[k] = resolved_list
                else:
                    res[k] = _resolve(v)
            return res
        elif isinstance(obj, list):
            return [_resolve(x) for x in obj]
        return obj

    return _resolve(payload)

def apply_plan(session, writes):
    """Write in plan order, refreshing IDs as dependencies are created."""
    written = 0
    live = {sec: session.get_section(sec) for sec in SECTIONS if sec not in OPTIONAL_CONFIG_SECTIONS}
    refreshed_metadata = False
    for method, path, payload in writes:
        sec = path.split("/")[0]
        try:
            resolved_payload = _resolve_deferred_tags(payload, live.get("tag", []))
            if sec == "rootfolder" and any(isinstance(resolved_payload.get(field), str)
                                           for field in ROOT_PROFILE_SECTIONS):
                if not refreshed_metadata:
                    live["metadataprofile"] = session.get_section("metadataprofile")
                    refreshed_metadata = True
                resolved_payload, _ = _resolve_root_profiles(resolved_payload, live)
            check_payload_guard(resolved_payload)
            if (path.startswith("config/downloadclient/") and resolved_payload.get("grabBudgetEnabled") is True
                    and resolved_payload.get("grabBudgetDryRun") is True):
                budget = session.get_section("config/downloadclient")
                if budget.get("grabBudgetEnabled") is False and budget.get("grabBudgetDryRun") is False:
                    # The fork persists fields individually, with Enabled before DryRun.
                    session._write(method, path, dict(budget, grabBudgetDryRun=True), written=written)
                    written += 1
                    if session.get_section("config/downloadclient").get("grabBudgetDryRun") is not True:
                        raise ValueError("Chaptarr did not persist grabBudgetDryRun before enabling the budget")
            session._write(method, path, resolved_payload, written=written)
        except ApplyError:
            raise
        except Exception as exc:
            raise ApplyError(method, path, written, exc) from exc
        written += 1
        if sec == "tag" and method == "POST":
            live["tag"] = session.get_section("tag")
    return written


def effective_sab_clients(desired, live_clients, writes):
    """The client objects apply will leave behind, in desired order: the planned payload for a
    create/update, else the live object. Fail closed (ValueError) on an unnamed write or a desired
    client that is neither planned nor live -- never fall back to a stale live object."""
    effective = {c.get("name"): c for c in live_clients}
    live_name_by_id = {str(c.get("id")): c.get("name") for c in live_clients}
    for method, path, payload in writes:
        parts = path.split("/")
        if parts[0] != "downloadclient":
            continue
        if method not in ("POST", "PUT") or not isinstance(payload, dict):
            raise ValueError("SAB category preflight refused: unexpected downloadclient write %s %s" % (method, path))
        name = payload.get("name") or (live_name_by_id.get(parts[1]) if len(parts) > 1 else None)
        if not name:
            raise ValueError("SAB category preflight refused: unnamed downloadclient write " + path)
        effective[name] = payload
    planned = []
    for c in desired.get("downloadclient", []):
        if c.get("name") not in effective:
            raise ValueError("SAB category preflight refused " + str(c.get("name")) + ": no planned or live client")
        planned.append(effective[c.get("name")])
    return planned


def validate_sab_categories(desired, keys, opener=None, clients=None):
    """Fail closed before any Chaptarr write; dry-run never calls this."""
    opener = opener or urllib.request.urlopen
    for dc in desired.get("downloadclient", []) if clients is None else clients:
        if not isinstance(dc, dict):
            raise ValueError("SAB category preflight refused: invalid client declaration")
        if dc.get("implementation") != "Sabnzbd":
            continue
        try:
            declaration = dc.get("fields")
            if not isinstance(declaration, list) or any(
                not isinstance(f, dict) or not isinstance(f.get("name"), str)
                for f in declaration
            ):
                raise ValueError("invalid fields declaration")
            # Chaptarr leaves "value" out of an empty field of a live client (password); the needed ones are checked below.
            fields = {f["name"]: f.get("value") for f in declaration}
            for key in ("host", "port", "audiobookCategory", "ebookCategory"):
                if not fields.get(key):
                    raise ValueError("missing config key " + key)
            scheme = "https" if fields.get("useSsl") else "http"
            from urllib.parse import urlencode
            query = urlencode({"mode": "get_config", "section": "categories", "output": "json",
                               "apikey": keys.get("SABNZBD_API", "")})
            url = f"{scheme}://{fields['host']}:{fields['port']}{fields.get('urlBase') or ''}/api?{query}"
            with opener(url, timeout=30) as response:
                categories = json.load(response)["config"]["categories"]
            by_name = {c["name"]: c for c in categories}
            for key in ("audiobookCategory", "ebookCategory"):
                name = fields[key]
                if name not in by_name:
                    raise ValueError("missing category " + name)
                if by_name[name].get("dir") != desired["sab_categories"][name]["dir"]:
                    raise ValueError("unsafe category dir " + name)
        except Exception as exc:
            detail = str(exc) if isinstance(exc, ValueError) else _http_error_text(exc)
            raise ValueError("SAB category preflight refused " + str(dc.get("name") or "<unnamed>") + ": " + detail) from None
