"""Public settings and safe API diagnostics."""
import io
import urllib.error
import urllib.request

import pytest

import chaptarr_core as core


def test_unset_and_missing_alias_table_report_once_per_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(core, "_reported_missing_aliases", set())
    monkeypatch.delenv("CHAPTARR_TITLE_ALIASES", raising=False)
    assert core.load_title_aliases() == {}
    assert core.load_title_aliases() == {}
    assert capsys.readouterr().err.count("no title aliases") == 1

    missing = tmp_path / "aliases.json"
    monkeypatch.setenv("CHAPTARR_TITLE_ALIASES", str(missing))
    assert core.load_title_aliases() == {}
    assert core.load_title_aliases() == {}
    assert capsys.readouterr().err.count("no title aliases") == 1


def test_http_error_redacts_before_truncation(monkeypatch):
    key = "test-key-with-distinct-ending"

    def open_request(request, timeout):
        assert request.get_header("X-api-key") == key
        body = io.BytesIO(("x" * 290 + key).encode())
        raise urllib.error.HTTPError(request.full_url, 422, "invalid", {}, body)

    monkeypatch.setattr(urllib.request, "urlopen", open_request)
    with pytest.raises(core.ToolError) as error:
        core.Client("http://example.test", key).req("GET", "book/lookup?term=private")
    assert "test-key" not in str(error.value)
    assert "term=" not in str(error.value)


def test_api_key_is_not_copied_to_redirect(monkeypatch):
    key = "test-key"

    def open_request(request, timeout):
        assert request.get_header("X-api-key") == key
        redirected = urllib.request.HTTPRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "http://other.example.test/api/v1/book")
        assert not redirected.has_header("X-api-key")
        return io.BytesIO(b"{}")

    monkeypatch.setattr(urllib.request, "urlopen", open_request)
    core.Client("http://example.test", key).req("GET", "book")


@pytest.mark.parametrize("url", [
    "https://user:password@example.test", "https://example.test?",
    "https://example.test#", "https://example.test/my path",
    "https://example.test:invalid", "https://example.test:65536",
], ids=["credentials", "query", "fragment", "space", "nonnumeric-port", "out-of-range-port"])
def test_configured_client_rejects_invalid_base_urls(monkeypatch, url):
    monkeypatch.setenv("CHAPTARR_API", "fixture-key")
    with pytest.raises(core.SettingsError, match="HTTP"):
        core.configured_client(url)


@pytest.mark.parametrize("separator", ["\n", "\r"], ids=["line-feed", "carriage-return"])
def test_configured_client_rejects_line_breaks_in_api_key(monkeypatch, separator):
    monkeypatch.setenv("CHAPTARR_API", f"fixture{separator}key")
    with pytest.raises(core.SettingsError, match="CHAPTARR_API"):
        core.configured_client("https://example.test")


def test_foreign_id_alias_requires_catalogue_title_to_match():
    entry = {"seed": "Amber Spindle", "catalogue": "The Amber Bobbin", "foreignBookId": "42"}
    aliases = {("fixture-row", core.norm(entry["seed"])): (entry["catalogue"], entry)}
    matching = {"foreignBookId": "42", "title": "The Amber Bobbin"}
    unrelated = {"foreignBookId": "42", "title": "Quartz Hinge"}

    assert core.title_alias_target(
        [matching], "fixture-row", entry["seed"], title_aliases=aliases) == matching
    assert core.title_alias_target(
        [unrelated], "fixture-row", entry["seed"], title_aliases=aliases) is None
