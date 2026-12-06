import pytest

from gitops_mcp.redact import REDACTED, redact_text, redact_value

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJtY3AifQ.c2lnbmF0dXJl"


@pytest.mark.parametrize(
    ("raw", "secret"),
    [
        ("Authorization: Bearer abcdef123456789", "abcdef123456789"),
        (f"token {JWT}", JWT),
        ("key AKIAIOSFODNN7EXAMPLE used", "AKIAIOSFODNN7EXAMPLE"),
        ("pushed with ghp_" + "a" * 36, "a" * 36),
        ("DB_PASSWORD=hunter2 started", "hunter2"),
        ('{"api_key": "sk-live-abc123"}', "sk-live-abc123"),
        ("client_secret: s3cr3t-value", "s3cr3t-value"),
        ("connecting to postgres://admin:p4ssw0rd@db:5432/app", "p4ssw0rd"),
        ("password='my secret pass'", "my secret pass"),
        (
            "-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBAK\n-----END RSA PRIVATE KEY-----",
            "MIIBOgIBAAJBAK",
        ),
    ],
)
def test_secrets_are_removed(raw, secret):
    result = redact_text(raw)
    assert secret not in result
    assert "[REDACTED" in result


def test_surrounding_text_is_kept():
    result = redact_text("starting up\nDB_PASSWORD=hunter2\nFATAL: cannot connect to db:5432")
    assert "starting up" in result
    assert "FATAL: cannot connect to db:5432" in result
    assert "DB_PASSWORD=" + REDACTED in result


def test_url_keeps_user_and_host():
    assert (
        redact_text("postgres://admin:pw@db:5432/app") == f"postgres://admin:{REDACTED}@db:5432/app"
    )


@pytest.mark.parametrize(
    "harmless",
    [
        "FATAL: cannot connect to database db:5432",
        "pod web-1 restarted 3 times",
        "token expired, please retry",
        "listening on :8080",
        "",
    ],
)
def test_ordinary_text_is_unchanged(harmless):
    assert redact_text(harmless) == harmless


def test_redact_value_hides_sensitive_keys_recursively():
    data = {
        "namespace": "demo",
        "argocd_token": "abc",
        "nested": {"Password": "x", "list": [{"secret": "y"}, "ok"]},
        "tail_lines": 100,
    }
    result = redact_value(data)
    assert result["namespace"] == "demo"
    assert result["tail_lines"] == 100
    assert result["argocd_token"] == REDACTED
    assert result["nested"]["Password"] == REDACTED
    assert result["nested"]["list"] == [{"secret": REDACTED}, "ok"]


def test_redact_value_scrubs_and_truncates_strings():
    result = redact_value({"q": "up{x} token=abc " + "z" * 500}, max_string=50)
    assert "abc" not in result["q"]
    assert result["q"].endswith("...[truncated]")
    assert len(result["q"]) == 50 + len("...[truncated]")


@pytest.mark.parametrize(
    "hostile",
    [
        "x" * 100_000,
        "a" * 100_000 + "://",
        "password" * 12_500,
        "-----BEGIN PRIVATE KEY-----" * 5_000,
        "a=" * 50_000,
        ("word-" * 40 + " ") * 500,
    ],
)
def test_redaction_stays_fast_on_hostile_input(hostile):
    import time

    started = time.perf_counter()
    redact_text(hostile)
    assert time.perf_counter() - started < 5.0
