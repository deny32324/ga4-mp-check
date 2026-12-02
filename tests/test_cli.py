import io
import json
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

from ga4_mp_check import cli, server

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
SECRET = "s3cr3t-api-value"


class FakeResponse:
    def __init__(self, body):
        self._body = body.encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def captured(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req)
        return FakeResponse(json.dumps({"validationMessages": [
            {"fieldPath": "events", "description": "Event name is reserved.",
             "validationCode": "NAME_RESERVED"}]}))

    monkeypatch.setattr(server.urllib.request, "urlopen", fake_urlopen)
    return calls


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        raise AssertionError("real network access attempted")
    monkeypatch.setattr("urllib.request.urlopen", blocked)


def test_valid_example_passes(capsys):
    assert cli.main([str(EXAMPLES / "valid.json")]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out


def test_invalid_example_fails_with_readable_report(capsys):
    assert cli.main([str(EXAMPLES / "invalid.json")]) == 1
    out = capsys.readouterr().out
    assert "Payload #2" in out
    assert "ERROR" in out and "session_start" in out and "older than 72 hours" in out


def test_json_output_from_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"events": [{"name": "x"}]})))
    assert cli.main(["-", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["errors"] == 1 and data["warnings"] == 1
    assert data["payloads"][0]["issues"][0]["path"] == "$"


def test_strict_turns_warnings_into_failure(tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"client_id": "1.2", "events": [{"name": "login"}]}))
    assert cli.main([str(f)]) == 0
    assert cli.main([str(f), "--strict"]) == 1


def test_bad_input_file(tmp_path, capsys):
    f = tmp_path / "bad.json"
    f.write_text("{not json")
    assert cli.main([str(f)]) == 2
    assert "cannot read input" in capsys.readouterr().err


def test_server_requires_credentials(monkeypatch, capsys):
    monkeypatch.delenv("GA4_API_SECRET", raising=False)
    assert cli.main([str(EXAMPLES / "valid.json"), "--validate-server",
                     "--measurement-id", "G-TEST"]) == 2
    assert "api-secret" in capsys.readouterr().err


def test_server_uses_debug_endpoint_and_hides_secret(monkeypatch, captured, capsys):
    monkeypatch.setenv("GA4_API_SECRET", SECRET)
    code = cli.main([str(EXAMPLES / "valid.json"), "--validate-server",
                     "--measurement-id", "G-TEST"])
    assert code == 1  # server returned a validation message
    req = captured[0]
    url = urllib.parse.urlsplit(req.full_url)
    assert (url.netloc, url.path) == ("www.google-analytics.com", "/debug/mp/collect")
    qs = urllib.parse.parse_qs(url.query)
    assert qs == {"measurement_id": ["G-TEST"], "api_secret": [SECRET]}
    assert req.get_method() == "POST"
    assert json.loads(req.data)["client_id"] == "123456789.1700000000"
    out = capsys.readouterr().out
    assert "Event name is reserved." in out
    assert SECRET not in out


def test_server_empty_messages_is_success(monkeypatch, capsys):
    monkeypatch.setattr(server.urllib.request, "urlopen",
                        lambda req, timeout=None: FakeResponse('{"validationMessages": []}'))
    code = cli.main([str(EXAMPLES / "valid.json"), "--validate-server",
                     "--measurement-id", "G-TEST", "--api-secret", SECRET, "--json"])
    out = capsys.readouterr().out
    assert code == 0
    assert json.loads(out)["payloads"][0]["server"] == []
    assert SECRET not in out


def test_server_error_is_reported_without_secret(monkeypatch, capsys):
    def boom(req, timeout=None):
        raise urllib.error.URLError(f"failed for {req.full_url}")
    monkeypatch.setattr(server.urllib.request, "urlopen", boom)
    code = cli.main([str(EXAMPLES / "valid.json"), "--validate-server",
                     "--measurement-id", "G-TEST", "--api-secret", SECRET])
    out = capsys.readouterr().out
    assert code == 1
    assert "request failed" in out and SECRET not in out
