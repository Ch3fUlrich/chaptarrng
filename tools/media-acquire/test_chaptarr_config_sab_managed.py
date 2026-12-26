"""Regression coverage for managing multiple SAB clients from desired state."""
import copy
import io
import json

import pytest

import chaptarr_config
from chaptarr_config_test_support import fake_chaptarr, fake_sab, sab_categories, sab_fields


def test_plans_updates_for_changed_managed_clients_only(fake_chaptarr, fake_sab):
    """Key comparisons by client name and preserve an already matching client."""
    fields = sab_fields(fake_sab)
    desired_clients = [
        {"name": name, "implementation": "Sabnzbd", "fields": copy.deepcopy(fields)}
        for name in ("Queue Opal", "Queue Mica", "Queue Shale")
    ]
    state = fake_chaptarr["server"].state
    state["downloadclient"] = [dict(copy.deepcopy(client), id=ident)
                               for ident, client in zip((719, 728, 736), desired_clients)]
    for client, category_field in zip(state["downloadclient"][1:], ("audiobookCategory", "ebookCategory")):
        next(field for field in client["fields"] if field["name"] == category_field)["value"] = "retired-queue"
    desired = {"downloadclient": desired_clients, "sab_categories": sab_categories()}
    session = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "test-auth-value", allow_write=True)

    plan = session.plan(desired)
    assert not plan.errors and not plan.creates and not plan.unmanaged
    assert len(plan.updates) == len(plan.lines) == len(plan.writes) == 2
    assert [(method, path) for method, path, _ in plan.writes] == [
        ("PUT", "downloadclient/728"), ("PUT", "downloadclient/736"),
    ]
    assert all(body["fields"] == fields for _, _, body in plan.writes)
    assert session.apply_plan(plan.writes) == 2
    assert not session.plan(desired).writes


@pytest.mark.parametrize("problem", ["missing", "wrong directory", None])
def test_sab_preflight_checks_live_categories(fake_sab, problem):
    """Accept only declared categories with the expected directories."""
    categories = [{"name": name, **details} for name, details in sab_categories().items()]
    if problem == "missing":
        categories.pop()
    elif problem == "wrong directory":
        categories[-1]["dir"] = "unexpected-directory"
    desired = {
        "downloadclient": [{"name": "Example client", "implementation": "Sabnzbd",
                            "fields": sab_fields(fake_sab)}],
        "sab_categories": sab_categories(),
    }

    def open_categories(url, timeout):
        """Return the selected live shape without contacting SAB."""
        assert "mode=get_config" in url and timeout == 30
        return io.BytesIO(json.dumps({"config": {"categories": categories}}).encode())

    if problem:
        with pytest.raises(ValueError, match="preflight refused"):
            chaptarr_config.validate_sab_categories(desired, {"SABNZBD_API": "test-key"}, open_categories)
    else:
        chaptarr_config.validate_sab_categories(desired, {"SABNZBD_API": "test-key"}, open_categories)


@pytest.mark.parametrize(("fields", "message"), [
    (None, "invalid fields"), ([{}], "invalid fields"), ([], "missing config key host"),
])
def test_sab_preflight_rejects_malformed_declaration_before_access(fields, message):
    """Reject malformed field declarations before making a SAB request."""
    desired = {"downloadclient": [{"name": "Example client", "implementation": "Sabnzbd", "fields": fields}]}

    def unavailable(*args, **kwargs):
        pytest.fail("invalid settings reached SAB")

    with pytest.raises(ValueError, match=message):
        chaptarr_config.validate_sab_categories(desired, {}, unavailable)
