import json
import os
import stat
from datetime import UTC, datetime

from gitops_mcp.audit import DENIED, OK, AuditLog

FIXED = datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=UTC)


def make_log():
    lines: list[str] = []
    return AuditLog(sink=lines.append, session_id="s1", clock=lambda: FIXED), lines


def test_event_has_expected_fields():
    log, lines = make_log()
    log.record("list_pods", {"namespace": "demo"}, OK, 12.345, result_chars=420)
    event = json.loads(lines[0])
    assert event == {
        "ts": "2026-01-02T03:04:05.678+00:00",
        "event": "tool_call",
        "session": "s1",
        "tool": "list_pods",
        "arguments": {"namespace": "demo"},
        "outcome": "ok",
        "duration_ms": 12.3,
        "result_chars": 420,
    }


def test_each_event_is_one_line():
    log, lines = make_log()
    log.record("a", {"q": "line1\nline2"}, OK, 1)
    log.record("b", {}, OK, 1)
    assert len(lines) == 2
    assert all("\n" not in line for line in lines)


def test_arguments_and_errors_are_redacted():
    log, lines = make_log()
    log.record(
        "query_promql",
        {"query": "up", "argocd_token": "abc123", "note": "password=hunter2"},
        DENIED,
        1,
        error="bad header Authorization: Bearer abcdef0123456789",
    )
    text = lines[0]
    for secret in ("abc123", "hunter2", "abcdef0123456789"):
        assert secret not in text
    event = json.loads(text)
    assert event["outcome"] == "denied"
    assert event["arguments"]["argocd_token"] == "[REDACTED]"


def test_sink_failure_does_not_raise_and_marks_log_unhealthy():
    def broken(line):
        raise OSError("disk full")

    log = AuditLog(sink=broken)
    assert log.healthy
    log.record("ping", {}, OK, 1)  # must not raise
    assert not log.healthy


def test_file_destination_is_private_and_appends(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog.to_destination(str(path))
    log.record("ping", {}, OK, 1)
    log.close()
    again = AuditLog.to_destination(str(path))
    again.record("ping", {}, OK, 1)
    again.close()
    assert len(path.read_text().splitlines()) == 2
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_stderr_destination_writes_to_stderr(capsys):
    AuditLog.to_destination("stderr").record("ping", {}, OK, 1)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["tool"] == "ping"


def test_write_action_event_records_what_changed():
    log, lines = make_log()
    log.record_action(
        "scale_deployment",
        {"namespace": "demo", "name": "web", "previous_replicas": 2, "new_replicas": 4},
    )
    assert json.loads(lines[0]) == {
        "ts": "2026-01-02T03:04:05.678+00:00",
        "event": "write_action",
        "session": "s1",
        "tool": "scale_deployment",
        "details": {"namespace": "demo", "name": "web", "previous_replicas": 2, "new_replicas": 4},
    }


def test_write_action_details_are_redacted():
    log, lines = make_log()
    log.record_action("x", {"note": "token=abc123", "api_key": "k"})
    assert "abc123" not in lines[0]
    assert json.loads(lines[0])["details"]["api_key"] == "[REDACTED]"


def test_write_action_failure_marks_log_unhealthy():
    def broken(line):
        raise OSError("disk full")

    log = AuditLog(sink=broken)
    log.record_action("x", {})
    assert not log.healthy


def test_unwritable_audit_path_is_a_config_error_not_a_traceback(tmp_path):
    import pytest

    from gitops_mcp.config import ConfigError

    with pytest.raises(ConfigError, match="cannot open the audit log"):
        AuditLog.to_destination(str(tmp_path / "missing-dir" / "audit.jsonl"))
