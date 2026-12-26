"""Regression tests for the Chaptarr configuration tool."""
import json
import urllib.error

import pytest

import chaptarr_config
from chaptarr_config_test_support import fake_chaptarr, run_cli

HC_TOKEN = "fictional-catalogue-token-riverbend"
HC_DESIRED = {"hardcover": {"enabled": True, "token": "@secret:CATALOGUE_FIXTURE_TOKEN"}}


def _hc_run(tmp_path, fake, action, keys, extra=(), rotate=False):
    keys_file = tmp_path / "credentials-fixture.json"
    keys_file.write_text(json.dumps(keys))
    desired = tmp_path / "wanted-fixture.json"
    desired.write_text(json.dumps(HC_DESIRED))
    args = ["--keys-file", str(keys_file), action, "--desired", str(desired)] + list(extra)
    if rotate:
        args.append("--rotate-secrets")  # subparser option: must follow the action
    return run_cli(*args, url=fake["url"])


def _writes(server):
    return [r for r in server.requests_log if r["method"] != "GET"]


def test_hardcover_diff_plans_token_and_writes_nothing(tmp_path, fake_chaptarr):
    r = _hc_run(tmp_path, fake_chaptarr, "diff", {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": HC_TOKEN})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "UPDATE hardcover hardcover: set token <secret>" in r.stdout
    assert HC_TOKEN not in r.stdout + r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == {
        "action": "diff", "creates": 0, "updates": 1, "unmanaged": 0, "written": 0}
    assert _writes(fake_chaptarr["server"]) == []


def test_hardcover_apply_without_yes_is_dry(tmp_path, fake_chaptarr):
    r = _hc_run(tmp_path, fake_chaptarr, "apply", {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": HC_TOKEN})
    assert r.returncode == 0
    assert _writes(fake_chaptarr["server"]) == []


def test_hardcover_apply_yes_posts_token_once_and_is_idempotent(tmp_path, fake_chaptarr):
    server = fake_chaptarr["server"]
    keys = {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": HC_TOKEN}
    r = _hc_run(tmp_path, fake_chaptarr, "apply", keys, ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 0, r.stdout + r.stderr
    assert HC_TOKEN not in r.stdout + r.stderr
    assert server.hardcover_tokens == [HC_TOKEN]
    posts = [w for w in _writes(server) if w["path"] == "config/hardcover"]
    assert len(posts) == 1 and posts[0]["method"] == "POST"
    # second run: live hasToken -> clean diff, no write, key not even needed
    n = len(_writes(server))
    r2 = _hc_run(tmp_path, fake_chaptarr, "diff", {"CHAPTARR_API": "fixture-auth-moonrise"})
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert len(_writes(server)) == n


def test_hardcover_missing_key_fails_closed_before_write(tmp_path, fake_chaptarr):
    r = _hc_run(tmp_path, fake_chaptarr, "apply", {"CHAPTARR_API": "fixture-auth-moonrise"}, ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 4
    assert "CATALOGUE_FIXTURE_TOKEN" in r.stdout
    assert _writes(fake_chaptarr["server"]) == []


@pytest.mark.parametrize("empty", ["", "   "])
def test_hardcover_empty_key_fails_closed_before_write(tmp_path, fake_chaptarr, empty):
    keys = {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": empty}
    r = _hc_run(tmp_path, fake_chaptarr, "apply", keys, ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 4, r.stdout + r.stderr
    assert fake_chaptarr["server"].hardcover_tokens == []
    assert _writes(fake_chaptarr["server"]) == []


def test_hardcover_present_token_not_rewritten_unless_rotate(tmp_path, fake_chaptarr):
    fake_chaptarr["server"].state["config/hardcover"] = {"enabled": True, "hasToken": True}
    keys = {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": HC_TOKEN}
    assert _hc_run(tmp_path, fake_chaptarr, "diff", keys).returncode == 0
    r = _hc_run(tmp_path, fake_chaptarr, "diff", keys, rotate=True)
    assert r.returncode == 1 and "(rotate)" in r.stdout


def test_hardcover_rejected_token_is_apply_failed_exit_3(tmp_path, fake_chaptarr):
    fake_chaptarr["server"].reject_hardcover_token = True
    r = _hc_run(tmp_path, fake_chaptarr, "apply", {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": HC_TOKEN},
                ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 3
    assert HC_TOKEN not in r.stdout + r.stderr


@pytest.mark.parametrize("bad", [
    {"enabled": False, "token": "@secret:CATALOGUE_FIXTURE_TOKEN"},
    {"enabled": True, "token": HC_TOKEN},
    {"enabled": True, "token": "@secret:CATALOGUE_FIXTURE_TOKEN", "username": "x"},
])
def test_hardcover_desired_shape_refused(fake_chaptarr, bad):
    client = chaptarr_config.ChaptarrClient(fake_chaptarr["url"], "k", keys={"CATALOGUE_FIXTURE_TOKEN": HC_TOKEN})
    with pytest.raises(chaptarr_config.PlanError):
        client.plan({"hardcover": bad}, action="diff")


@pytest.mark.parametrize("status,payload,needle", [
    (400, {"error": "Invalid API token."}, "Invalid API token."),
    (401, {"message": "Fixture authorization denied"}, "Fixture authorization denied"),
    (500, {"error": "Failed to save API token. Please try again."}, "Failed to save API token"),
])
def test_hardcover_apply_failed_prints_http_status_and_error_never_token(tmp_path, fake_chaptarr, status, payload, needle):
    # real shape: HardcoverConfigController ApiErrorResource {"error": ...} (400/500/503)
    fake_chaptarr["server"].hardcover_fail = (status, dict(payload, echo=HC_TOKEN))
    r = _hc_run(tmp_path, fake_chaptarr, "apply", {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": HC_TOKEN},
                ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 3, r.stdout + r.stderr
    out = r.stdout + r.stderr
    assert f"HTTP {status}" in out
    assert needle in out
    assert HC_TOKEN not in out  # only whitelisted fields; unknown keys (echo) dropped


def test_http_error_text_caps_length_and_handles_non_json():
    import io
    import urllib.error
    import urllib.error
    long = urllib.error.HTTPError("u", 502, "x", {}, io.BytesIO(b"<html>" + b"A" * 5000))
    txt = chaptarr_config._http_error_text(long)
    assert "HTTP 502" in txt and len(txt) <= 300
    big = urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(json.dumps({"error": "E" * 5000}).encode()))
    assert len(chaptarr_config._http_error_text(big)) <= 300
    assert chaptarr_config._http_error_text(ValueError("boom")) == "ValueError"


def test_http_error_text_never_prints_str_of_non_http_errors():
    import urllib.error
    key = "MOCK-CURLEW-CREDENTIAL"
    # judge probe: http.client rejects an X-Api-Key with a trailing newline and echoes it in the message
    val = ValueError(f"Invalid header value b'{key}\n'")
    assert key in str(val)
    out = chaptarr_config._http_error_text(val)
    assert key not in out and out == "ValueError"
    # URLError: only the type of .reason, never its text
    url_err = urllib.error.URLError(OSError(f"connect to https://failing-relay.example.invalid/?apikey={key} failed"))
    out = chaptarr_config._http_error_text(url_err)
    assert key not in out and out == "URLError: OSError"
    assert chaptarr_config._http_error_text(urllib.error.URLError(f"echo {key}")) == "URLError: str"


@pytest.mark.parametrize("raw", ["Bearer  " + HC_TOKEN, "bearer " + HC_TOKEN, "  " + HC_TOKEN + "\n"])
def test_hardcover_token_normalised_before_post(tmp_path, fake_chaptarr, raw):
    r = _hc_run(tmp_path, fake_chaptarr, "apply", {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": raw},
                ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 0, r.stdout + r.stderr
    assert fake_chaptarr["server"].hardcover_tokens == [HC_TOKEN]


@pytest.mark.parametrize("raw", [HC_TOKEN, "Bearer " + HC_TOKEN])
def test_hardcover_apply_failed_redacts_token_quoted_in_message(tmp_path, fake_chaptarr, raw):
    fake_chaptarr["server"].hardcover_fail = (400, {"message": f"Token '{HC_TOKEN}' is invalid"})
    r = _hc_run(tmp_path, fake_chaptarr, "apply", {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": raw},
                ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 3, r.stdout + r.stderr
    out = r.stdout + r.stderr
    assert HC_TOKEN not in out and "Token '<redacted>' is invalid" in out


def test_http_error_text_redacts_known_secrets_in_whitelisted_fields():
    import io
    import urllib.error
    import urllib.error
    exc = urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(json.dumps(
        {"error": "bad key MOCKCATALOGUEKEY83 and Bearer FABLECREDENTIAL26"}).encode()))
    out = chaptarr_config._http_error_text(exc, {"MOCKCATALOGUEKEY83", "Bearer FABLECREDENTIAL26", "FABLECREDENTIAL26"})
    assert "MOCKCATALOGUEKEY83" not in out and "FABLECREDENTIAL26" not in out and "<redacted>" in out


@pytest.mark.parametrize("raw", ["Bearer ", "bearer", "  BEARER  \n"])
def test_hardcover_bare_bearer_is_empty_token_refusal(tmp_path, fake_chaptarr, raw):
    r = _hc_run(tmp_path, fake_chaptarr, "apply", {"CHAPTARR_API": "fixture-auth-moonrise", "CATALOGUE_FIXTURE_TOKEN": raw},
                ["--yes", "--backup", str(tmp_path / "b.json")])
    assert r.returncode == 4, r.stdout + r.stderr
    assert "resolved empty" in r.stdout + r.stderr
    assert fake_chaptarr["server"].hardcover_tokens == []


def test_http_error_text_redacts_short_and_long_secrets_before_the_cap():
    import io
    import urllib.error
    import urllib.error
    long_secret = "L" * 190
    msg = f"bad {long_secret} then trailing TAILCREDENTIALVIOLET and short ab"
    exc = urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(json.dumps({"message": msg}).encode()))
    out = chaptarr_config._http_error_text(exc, {long_secret, "TAILCREDENTIALVIOLET", "ab"})
    assert long_secret not in out and "TAILCREDENTIALVIOLET" not in out and "ab" not in out.replace("<redacted>", "")
    assert len(out) <= 300 and "<redacted>" in out


def test_http_error_text_withholds_when_secret_is_substring_of_placeholder():
    import io
    import urllib.error
    body = io.BytesIO(b'{"message": "Invalid token: re"}')
    exc = urllib.error.HTTPError("http://dummy-relay.example.invalid", 400, "bad", {}, body)
    out = chaptarr_config._http_error_text(exc, secrets={"re"})
    assert out == "HTTP 400: <withheld>"
