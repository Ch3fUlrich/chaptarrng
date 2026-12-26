"""Plan managed Chaptarr changes without performing writes."""
from chaptarr_config_fields import build_create, diff_object, plan_hardcover
from chaptarr_config_state import (
    CONFIG_SECTIONS, HARDCOVER_KEY, OPTIONAL_CONFIG_SECTIONS, RENAME_FLAGS,
    ROOT_PROFILE_SECTIONS, SECTIONS, PlanError, PlanResult, _check_root_path,
    _check_rootfolder, _item_key, _library_recycle_path, _resolve_root_profiles,
    check_placeholders, get_available_section, strip_comments,
)

def plan_changes(session, desired, rotate_secrets=None, action=None):
    """Read live state and plan the writes in dependency order."""
    if rotate_secrets is None:
        rotate_secrets = session.rotate_secrets
    if action is None:
        action = getattr(session, "action", "diff")

    session.errors = []

    for k in desired:
        if k in ("_comment", "sab_categories"):
            continue
        if k not in SECTIONS and k != HARDCOVER_KEY:
            raise PlanError(k, "config", f"Unknown section '{k}' in desired state")

    desired = strip_comments(desired)
    check_placeholders(desired)

    # A null rename flag inherits live state in both the guard and the diff.
    naming = desired.get("config/naming") or {}
    for field in RENAME_FLAGS:
        if naming.get(field) is None:
            naming.pop(field, None)

    live = {sec: session.get_section(sec) for sec in SECTIONS if sec not in OPTIONAL_CONFIG_SECTIONS}
    for sec in OPTIONAL_CONFIG_SECTIONS:
        if sec not in desired:
            continue
        data = get_available_section(session.get_section, sec)
        if data is None:
            raise PlanError(sec, sec.split("/")[-1], "section unavailable on this Chaptarr image")
        live[sec] = data
    recycle = _library_recycle_path(desired, live)

    live_tags = live.get("tag", [])
    tag_id_to_name = {}
    tag_name_to_id = {}
    for t in live_tags:
        if isinstance(t, dict) and "id" in t:
            tid = t["id"]
            tname = t.get("label") or t.get("name")
            if tname:
                tag_name_to_id[str(tname)] = tid
            tag_name_to_id[str(tid)] = tid
            tag_id_to_name[tid] = tname or str(tid)

    planned_tags = set()
    for t in desired.get("tag", []):
        if isinstance(t, dict):
            lbl = t.get("label") or t.get("name")
            if lbl and lbl not in tag_name_to_id:
                planned_tags.add(lbl)

    def make_resolve_tag(sec, name):
        def resolve_tag(tag):
            if isinstance(tag, int):
                if tag in tag_id_to_name:
                    return tag
            elif isinstance(tag, str):
                if tag in tag_name_to_id:
                    return tag_name_to_id[tag]
                try:
                    itag = int(tag)
                    if itag in tag_id_to_name:
                        return itag
                except ValueError:
                    pass
                if tag in planned_tags:
                    return f"__deferred_tag__:{tag}"
            session.errors.append(PlanError(sec, name, f"unknown tag {tag} (create it in Chaptarr first)", unresolved_tag=str(tag)))
            return None
        return resolve_tag

    creates, updates, unmanaged, lines, writes = [], [], [], [], []

    for sec in SECTIONS:
        if sec in CONFIG_SECTIONS:
            if sec not in desired: continue
            d_obj, l_obj = desired[sec], live.get(sec) or {}
            name = sec.split("/")[-1]
            resolve_tag_fn = make_resolve_tag(sec, name)
            initial_err_count = len(session.errors)
            diffs, target = diff_object(session, sec, name, d_obj, l_obj, tag_id_to_name, resolve_tag_fn, rotate_secrets, action=action)
            if len(session.errors) == initial_err_count and diffs:
                pid = l_obj.get("id")
                if not pid:
                    exc = RuntimeError(f"Live object for singleton {sec} has no 'id'")
                    exc.section = sec
                    exc.name = name
                    raise exc
                updates.append((sec, name))
                lines.extend(diffs)
                writes.append(("PUT", f"{sec}/{pid}", target))
            continue

        d_list, l_list = desired.get(sec) or [], live.get(sec) or []

        # Nameless and duplicate name check within section
        seen_d = set()
        for idx, it in enumerate(d_list):
            if not isinstance(it, dict):
                raise PlanError(sec, "config", f"Nameless item at index {idx} in desired {sec}")
            n = _item_key(sec, it)
            if not n:
                raise PlanError(sec, "config", f"Nameless item at index {idx} in desired {sec}")
            if n in seen_d:
                raise PlanError(sec, n, f"Duplicate name '{n}' in desired {sec}")
            seen_d.add(n)

        seen_l = set()
        for idx, it in enumerate(l_list):
            if not isinstance(it, dict):
                raise PlanError(sec, "config", f"Nameless item at index {idx} in live {sec}")
            n = _item_key(sec, it)
            if not n:
                raise PlanError(sec, "config", f"Nameless item at index {idx} in live {sec}")
            if n in seen_l and (sec != "rootfolder" or sec in desired):
                raise PlanError(sec, n, f"Duplicate name '{n}' in live {sec}")
            seen_l.add(n)

        l_map = {_item_key(sec, it): it for it in l_list if isinstance(it, dict)}
        d_map = {_item_key(sec, it): it for it in d_list if isinstance(it, dict)}
        if sec == "rootfolder":
            seen_desired_paths = {}
            planned_metadata = {name for section, name in creates if section == "metadataprofile"}
            live_root_paths = {
                name: _check_root_path(name, item.get("path"), recycle) for name, item in l_map.items()
            } if recycle is not None else {}

        for name in sorted(l_map.keys()):
            if name and name not in d_map:
                unmanaged.append((sec, name))
                lines.append(f"UNMANAGED {sec} {name}")

        for name, d_item in d_map.items():
            if not name: continue
            resolve_tag_fn = make_resolve_tag(sec, name)
            profile_labels = {}
            if sec == "rootfolder":
                root_path = _check_rootfolder(name, d_item, l_map.get(name), recycle, live_root_paths)
                if root_path in seen_desired_paths:
                    raise PlanError(sec, name, f"path {root_path} is already used by desired root "
                                    f"'{seen_desired_paths[root_path]}'")
                seen_desired_paths[root_path] = name
                if "qualityprofile" not in live and any(
                    kind == "qualityprofile" and isinstance(d_item.get(field), str)
                    for field, kind in ROOT_PROFILE_SECTIONS.items()
                ):
                    live["qualityprofile"] = session.get_section("qualityprofile")
                d_item, profile_labels = _resolve_root_profiles(d_item, live, planned_metadata)
            if name not in l_map:
                if sec in ("downloadclient", "notification"):
                    if not d_item.get("implementation") or not d_item.get("configContract"):
                        raise PlanError(sec, name, f"CREATE {sec} '{name}' requires both 'implementation' and 'configContract'")
                initial_err_count = len(session.errors)
                created_item = build_create(session, sec, d_item, resolve_tag_fn, action=action)
                if len(session.errors) == initial_err_count:
                    creates.append((sec, name))
                    profiles = ", ".join(f"{field}={label}" for field, label in profile_labels.items())
                    lines.append(f"CREATE {sec} {name}" + (f" ({profiles})" if profiles else ""))
                    if sec == "rootfolder":
                        lines.append(f"WARN rootfolder {name}: Chaptarr queues an initial rescan of "
                                     f"{created_item['path']} on create (discovers and imports existing files)")
                    writes.append(("POST", sec, created_item))
            else:
                l_item = l_map[name]
                initial_err_count = len(session.errors)
                diffs, target = diff_object(session, sec, name, d_item, l_item, tag_id_to_name, resolve_tag_fn,
                                               rotate_secrets, action=action, value_labels=profile_labels)
                if len(session.errors) == initial_err_count and diffs:
                    updates.append((sec, name))
                    lines.extend(diffs)
                    writes.append(("PUT", f"{sec}/{l_item['id']}", target))

    if HARDCOVER_KEY in desired:
        plan_hardcover(session, desired[HARDCOVER_KEY], rotate_secrets, action, updates, lines, writes)

    return PlanResult(creates, updates, unmanaged, lines, writes, errors=session.errors)
