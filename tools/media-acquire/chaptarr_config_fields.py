"""Compare managed fields and prepare payloads for a configuration plan."""
import copy
import re

from chaptarr_config_state import (
    HARDCOVER_KEY, PLACEHOLDER_VALUES, SECRET_RE, TAG_KEYS, PlanError,
    _item_key, is_masked_secret, is_secret_field, scrub_secrets,
)

def plan_hardcover(session, d_hc, rotate_secrets, action, updates, lines, writes):
    """Hardcover metadata provider: one token, set through POST config/hardcover.

    The live token is never readable (GET returns only hasToken), so equality is
    'enabled and hasToken'; a new value is written only when absent or with
    --rotate-secrets. Chaptarr validates the token against api.hardcover.app on POST.
    """
    name = "hardcover"
    if not isinstance(d_hc, dict) or d_hc.get("enabled") is not True:
        raise PlanError(HARDCOVER_KEY, name, "desired hardcover must be an object with enabled: true (disabling is not managed)")
    tok = d_hc.get("token")
    if not (isinstance(tok, str) and tok.startswith("@secret:")):
        raise PlanError(HARDCOVER_KEY, name, "Secret field 'token' in desired state must use '@secret:<KEY>', got literal value")
    extra = set(d_hc) - {"enabled", "token"}
    if extra:
        raise PlanError(HARDCOVER_KEY, name, f"Unknown hardcover fields {sorted(extra)}")
    live = session._req("GET", "config/hardcover") or {}
    if live.get("enabled") and live.get("hasToken") and not rotate_secrets:
        return
    try:
        value = session.resolve_val(tok, action=action)
    except ValueError as exc:
        session.errors.append(PlanError(HARDCOVER_KEY, name, str(exc)))
        return
    if isinstance(value, str):
        # server strips a leading "Bearer " itself (HardcoverConfigController); do it here too
        raw_value = value
        value = re.sub(r"^bearer(\s+|$)", "", value.strip(), flags=re.I).strip()
        if value:
            session.known_secrets.update({raw_value, raw_value.strip(), value})
    if not isinstance(value, str) or not value.strip():
        session.errors.append(PlanError(HARDCOVER_KEY, name, "Secret 'HARDCOVER_API' resolved empty; refusing to POST an empty token"))
        return
    updates.append((HARDCOVER_KEY, name))
    why = "rotate" if live.get("hasToken") else "token not set" if live.get("enabled") is not False else "disabled"
    lines.append(f"UPDATE {HARDCOVER_KEY} {name}: set token <secret> ({why})")
    writes.append(("POST", "config/hardcover", {"token": value}))

def diff_object(session, sec, name, d_obj, l_obj, tag_id_to_name, resolve_tag, rotate_secrets,
              action="diff", value_labels=None):
    """Compare managed fields, preserving other live values in the payload."""
    diffs = []
    value_labels = value_labels or {}
    target = copy.deepcopy(l_obj)
    has_unresolved_tag = False
    for k, dv in d_obj.items():
        if k in ("_comment", "id"): continue
        if isinstance(dv, str) and dv in PLACEHOLDER_VALUES:
            raise PlanError(sec, name, f"Placeholder value '{dv}' in desired field '{k}' is forbidden")

        if k == "fields" and isinstance(dv, list):
            lf_list = target.setdefault("fields", [])
            lf_map = {f.get("name"): f for f in lf_list if isinstance(f, dict)}
            for df in dv:
                if not isinstance(df, dict): continue
                fn = df.get("name")
                dfv = df.get("value")
                if isinstance(dfv, str) and dfv in PLACEHOLDER_VALUES:
                    raise PlanError(sec, name, f"Placeholder value '{dfv}' in desired field '{fn}' is forbidden")

                lf = lf_map.get(fn)
                sec_k = isinstance(dfv, str) and dfv.startswith("@secret:")
                is_sec = is_secret_field(fn, lf, dfv) or is_secret_field(fn, df)
                if is_sec and not sec_k:
                    raise PlanError(sec, name, f"Secret field '{fn}' in desired state must use '@secret:<KEY>', got literal value")

                try:
                    act_v = session.resolve_val(dfv, action=action)
                except ValueError as exc:
                    session.errors.append(PlanError(sec, name, str(exc)))
                    act_v = None

                is_resolvable = not (sec_k and act_v is None)

                if lf is not None:
                    lfv = lf.get("value")
                    is_masked = is_sec and is_masked_secret(lfv)
                    if is_masked:
                        if is_resolvable and rotate_secrets:
                            diffs.append(f"UPDATE {sec} {name} fields.{fn}: <secret?> -> <secret>")
                            lf["value"] = act_v
                    else:
                        if not is_resolvable:
                            diffs.append(f"UPDATE {sec} {name} fields.{fn}: <secret?> -> <secret>")
                        elif lfv != act_v:
                            diffs.append(
                                f"UPDATE {sec} {name} fields.{fn}: "
                                f"{'<secret>' if is_sec else scrub_secrets(lfv)} -> "
                                    f"{'<secret>' if is_sec else scrub_secrets(dfv)}"
                            )
                            lf["value"] = act_v
                else:
                    diffs.append(
                        f"ADD {sec} {name} fields.{fn}: "
                        f"{'<secret>' if is_sec else scrub_secrets(act_v)}"
                    )
                    new_f = {"name": fn, "value": act_v if act_v is not None else "<secret>"}
                    lf_list.append(new_f)
                    lf_map[fn] = new_f

        elif k in TAG_KEYS and isinstance(dv, list):
            res_tags = [resolve_tag(t) for t in dv]
            if any(t is None for t in res_tags):
                has_unresolved_tag = True
                continue
            live_tag_ids = target.get(k, [])
            lt_names = [tag_id_to_name.get(t, str(t)) for t in live_tag_ids]
            if sorted(live_tag_ids, key=str) != sorted(res_tags, key=str):
                diffs.append(f"UPDATE {sec} {name} {k}: {lt_names} -> {dv}")
                target[k] = res_tags

        else:
            sec_k = isinstance(dv, str) and dv.startswith("@secret:")
            is_sec = sec_k or bool(SECRET_RE.search(k))
            if is_sec and not sec_k:
                raise PlanError(sec, name, f"Secret field '{k}' in desired state must use '@secret:<KEY>', got literal value")

            try:
                act_v = session.resolve_val(dv, action=action)
            except ValueError as exc:
                session.errors.append(PlanError(sec, name, str(exc)))
                act_v = None

            is_resolvable = not (sec_k and act_v is None)
            lv = l_obj.get(k)
            is_masked = is_sec and is_masked_secret(lv)
            if is_masked:
                if is_resolvable and rotate_secrets:
                    diffs.append(f"UPDATE {sec} {name} {k}: <secret?> -> <secret>")
                    target[k] = act_v
            else:
                if not is_resolvable:
                    diffs.append(f"UPDATE {sec} {name} {k}: <secret?> -> <secret>")
                elif lv != act_v:
                    diffs.append(
                        f"UPDATE {sec} {name} {k}: "
                        f"{'<secret>' if is_sec else scrub_secrets(lv)} -> "
                            f"{'<secret>' if is_sec else scrub_secrets(value_labels.get(k, dv))}"
                    )
                    target[k] = act_v

    if has_unresolved_tag:
        return [], copy.deepcopy(l_obj)
    return diffs, target

def build_create(session, sec, d_item, resolve_tag, action="diff"):
    """Construct a create payload with resolved references."""
    item = copy.deepcopy(d_item)
    item.pop("id", None)
    item.pop("_comment", None)
    if sec == "rootfolder":
        # The controller validates the Calibre output profile for every root.
        item.setdefault("outputProfile", "default")
    item_name = _item_key(sec, d_item) or ""
    for k, v in list(item.items()):
        if isinstance(v, str) and v in PLACEHOLDER_VALUES:
            raise PlanError(sec, item_name, f"Placeholder value '{v}' in desired field '{k}' is forbidden")
        if k == "fields" and isinstance(v, list):
            res_fields = []
            for f in v:
                if not isinstance(f, dict): continue
                fn = f.get("name")
                fv = f.get("value")
                if isinstance(fv, str) and fv in PLACEHOLDER_VALUES:
                    raise PlanError(sec, item_name, f"Placeholder value '{fv}' in desired field '{fn}' is forbidden")
                sec_k = isinstance(fv, str) and fv.startswith("@secret:")
                is_sec = is_secret_field(fn, f, fv)
                if is_sec and not sec_k:
                    raise PlanError(sec, item_name, f"Secret field '{fn}' in desired state must use '@secret:<KEY>', got literal value")
                try:
                    act_v = session.resolve_val(fv, action=action)
                except ValueError as exc:
                    session.errors.append(PlanError(sec, item_name, str(exc)))
                    act_v = None
                res_f = {}
                for fk, fval in f.items():
                    if fk in ("_comment", "value"): continue
                    try:
                        act_attr = session.resolve_val(fval, action=action)
                        res_f[fk] = act_attr if act_attr is not None else "<secret>"
                    except ValueError as exc:
                        session.errors.append(PlanError(sec, item_name, str(exc)))
                        res_f[fk] = "<secret>"
                res_f["value"] = act_v if act_v is not None else "<secret>"
                res_fields.append(res_f)
            item[k] = res_fields
        elif k in TAG_KEYS and isinstance(v, list):
            res_tag_ids = [resolve_tag(t) for t in v]
            if any(t is None for t in res_tag_ids):
                item[k] = []
            else:
                item[k] = res_tag_ids
        else:
            sec_k = isinstance(v, str) and v.startswith("@secret:")
            is_sec = sec_k or bool(SECRET_RE.search(k))
            if is_sec and not sec_k:
                raise PlanError(sec, item_name, f"Secret field '{k}' in desired state must use '@secret:<KEY>', got literal value")
            try:
                act_v = session.resolve_val(v, action=action)
            except ValueError as exc:
                session.errors.append(PlanError(sec, item_name, str(exc)))
                act_v = None
            item[k] = act_v if act_v is not None else "<secret>"
    return item
