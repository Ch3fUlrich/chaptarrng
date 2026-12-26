"""Verify startup configuration without contacting external services."""

import json
from unittest.mock import Mock

import pytest

import book_requests_bridge as bridge
import book_requests_intake as intake


@pytest.fixture(autouse=True)
def clear_settings(monkeypatch):
    for name in (
        "ABR_URL", "ABR_API", "SHELFMARK_DB", "BOOK_REQUESTS_DB", "APPS_ROOT",
        "INTAKE_BIND", "INTAKE_PORT", "INTAKE_TRUSTED_PROXIES",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def abr(monkeypatch):
    monkeypatch.setenv("ABR_URL", "https://abr.example.test")
    monkeypatch.setenv("ABR_API", "env-fixture-key")
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = b"[]"
    urlopen = Mock(return_value=response)
    monkeypatch.setattr(bridge.urllib.request, "urlopen", urlopen)
    return urlopen


def _take_away(monkeypatch, setting, how):
    if how == "unset":
        monkeypatch.delenv(setting, raising=False)
    else:
        monkeypatch.setenv(setting, "")


@pytest.mark.parametrize("how", ["empty", "unset"])
@pytest.mark.parametrize("setting", ["ABR_URL", "ABR_API", "SHELFMARK_DB", "BOOK_REQUESTS_DB"])
def test_bridge_missing_setting_exits_before_fetch(setting, how, abr, monkeypatch, capsys, tmp_path):
    db = tmp_path / "ledger.db"
    monkeypatch.setenv("SHELFMARK_DB", str(tmp_path / "users.db"))
    monkeypatch.setenv("BOOK_REQUESTS_DB", str(db))
    _take_away(monkeypatch, setting, how)
    with pytest.raises(SystemExit) as exc:
        bridge.main([])
    assert exc.value.code == 2
    assert setting in capsys.readouterr().err
    abr.assert_not_called()
    assert not db.exists()


@pytest.mark.parametrize("url", [
    "https://user:url-fixture-key@abr.example.test",
    "https://abr.example.test?key=url-fixture-key",
    "https://abr.example.test/#url-fixture-key",
    "abr.example.test",
])
def test_invalid_abr_url_is_rejected_without_echoing_value(url, abr, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("ABR_URL", url)
    with pytest.raises(SystemExit) as exc:
        bridge.main(["--db", str(tmp_path / "ledger.db"), "--no-shelfmark"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "ABR_URL" in err
    assert url not in err
    abr.assert_not_called()


@pytest.mark.parametrize("use_file", [False, True])
def test_bridge_sends_configured_key_in_header_only(use_file, abr, capsys, tmp_path):
    args = ["--db", str(tmp_path / "ledger.db"), "--no-shelfmark"]
    expected = "env-fixture-key"
    if use_file:
        expected = "file-fixture-key"
        keys = tmp_path / "keys.json"
        keys.write_text(json.dumps({"ABR_API": expected}))
        args += ["--keys-file", str(keys)]
    bridge.main(args)
    requests = [call.args[0] for call in abr.call_args_list]
    assert [req.full_url for req in requests] == [
        "https://abr.example.test/api/requests?filter=not_downloaded",
        "https://abr.example.test/api/requests?filter=downloaded",
    ]
    assert [req.get_header("Authorization") for req in requests] == [f"Bearer {expected}"] * 2
    out = capsys.readouterr()
    assert expected not in out.out + out.err


@pytest.mark.parametrize(("contents", "status"), [
    (None, 2),
    ('{}', 2),
    ('{"ABR_API": ""}', 2),
    ('{"ABR_API": null}', 2),
    ('{"ABR_API": 123}', 2),
    ('[1, 2, 3]', 1),
    ('{"ABR_API": file-fixture-key}', 1),
])
def test_bad_keys_file_exits_without_disclosing_contents(contents, status, abr, capsys, tmp_path):
    keys = tmp_path / "keys.json"
    if contents is not None:
        keys.write_text(contents)
    with pytest.raises(SystemExit) as exc:
        bridge.main(["--keys-file", str(keys), "--db", str(tmp_path / "ledger.db"), "--no-shelfmark"])
    assert exc.value.code == status
    err = capsys.readouterr().err
    assert "keys file" in err
    assert "file-fixture-key" not in err
    abr.assert_not_called()


def test_fetch_error_does_not_disclose_key(abr, capsys, tmp_path):
    abr.side_effect = ValueError("invalid header value: env-fixture-key")
    with pytest.raises(SystemExit) as exc:
        bridge.main(["--db", str(tmp_path / "ledger.db"), "--no-shelfmark"])
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "ABR fetch failed" in err
    assert "env-fixture-key" not in err


def test_bridge_uses_configured_shelfmark_path(abr, monkeypatch, capsys, tmp_path):
    path = tmp_path / "named-users.db"
    monkeypatch.setenv("SHELFMARK_DB", str(path))
    monkeypatch.setenv("ABR_URL", "https://abr.example.test/custom")
    bridge.main(["--db", str(tmp_path / "ledger.db")])
    assert f"SKIP-SHELFMARK {path} missing" in capsys.readouterr().out
    assert abr.call_args.args[0].full_url == "https://abr.example.test/custom/api/requests?filter=downloaded"


@pytest.fixture
def intake_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("INTAKE_BIND", "127.0.0.1")
    monkeypatch.setenv("INTAKE_PORT", "0")
    monkeypatch.setenv("INTAKE_TRUSTED_PROXIES", "192.0.2.1")
    monkeypatch.setenv("BOOK_REQUESTS_DB", str(tmp_path / "ledger.db"))
    server = Mock()
    monkeypatch.setattr(intake, "ThreadingHTTPServer", server)
    return server


@pytest.mark.parametrize("how", ["empty", "unset"])
@pytest.mark.parametrize("setting", ["INTAKE_BIND", "INTAKE_PORT", "INTAKE_TRUSTED_PROXIES", "BOOK_REQUESTS_DB"])
def test_intake_missing_setting_exits_before_binding(setting, how, intake_settings, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["intake"])
    _take_away(monkeypatch, setting, how)
    with pytest.raises(SystemExit) as exc:
        intake.main()
    assert exc.value.code == 2
    assert setting in capsys.readouterr().err
    intake_settings.assert_not_called()


@pytest.mark.parametrize(("setting", "value"), [
    ("INTAKE_PORT", "bad-port"),
    ("INTAKE_PORT", "65536"),
    ("INTAKE_TRUSTED_PROXIES", " , "),
])
def test_intake_invalid_setting_exits_before_binding(setting, value, intake_settings, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["intake"])
    monkeypatch.setenv(setting, value)
    with pytest.raises(SystemExit) as exc:
        intake.main()
    assert exc.value.code == 2
    assert setting in capsys.readouterr().err
    intake_settings.assert_not_called()


def test_intake_cli_addresses_and_db_override_environment(intake_settings, monkeypatch, tmp_path):
    db = tmp_path / "explicit.db"
    monkeypatch.setenv("INTAKE_PORT", "bad-port")
    monkeypatch.setattr("sys.argv", [
        "intake", "--bind", "192.0.2.2", "--port", "8000", "--db", str(db),
    ])
    intake.main()
    intake_settings.assert_called_once_with(("192.0.2.2", 8000), intake.IntakeHandler)
    assert intake.ledger.default_db_path() == db
    intake_settings.return_value.serve_forever.assert_called_once()
    intake_settings.return_value.server_close.assert_called_once()


def test_intake_uses_configured_environment(intake_settings, monkeypatch):
    monkeypatch.setattr("sys.argv", ["intake"])
    intake.main()
    intake_settings.assert_called_once_with(("127.0.0.1", 0), intake.IntakeHandler)
