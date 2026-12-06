import io
import logging

import pytest

from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config
from gitops_mcp.logs import RedactingFilter, harden_logging
from gitops_mcp.server import create_server


@pytest.fixture
def root_handler():
    """A throwaway handler on the root logger, removed afterwards."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    yield handler, stream
    root.removeHandler(handler)
    root.setLevel(old_level)


def test_filter_redacts_message_and_arguments():
    record = logging.LogRecord(
        "x", logging.ERROR, __file__, 1, "call failed: %s", ("password=hunter2",), None
    )
    assert RedactingFilter().filter(record) is True
    assert "hunter2" not in record.getMessage()
    assert "[REDACTED]" in record.getMessage()


def test_filter_leaves_clean_messages_untouched():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "pod %s ready", ("web-1",), None)
    RedactingFilter().filter(record)
    assert record.getMessage() == "pod web-1 ready"


def test_http_library_request_logs_are_silenced(root_handler):
    _, stream = root_handler
    harden_logging()
    logging.getLogger("httpx").info('HTTP Request: GET http://prom/api?query=up%7Btoken%3D"s3cret"')
    logging.getLogger("httpcore").info("connect_tcp.started host='prom'")
    assert stream.getvalue() == ""


def test_other_library_logs_are_redacted_on_every_handler(root_handler):
    handler, stream = root_handler
    harden_logging()
    logging.getLogger("some.library").error("failed with password=hunter2 and more")
    output = stream.getvalue()
    assert "hunter2" not in output
    assert "failed with" in output
    assert any(isinstance(f, RedactingFilter) for f in handler.filters)


def test_hardening_is_idempotent(root_handler):
    handler, _ = root_handler
    harden_logging()
    harden_logging()
    assert sum(isinstance(f, RedactingFilter) for f in handler.filters) == 1


def test_create_server_applies_the_hardening():
    logging.getLogger("httpx").setLevel(logging.NOTSET)
    create_server(Config(), audit=AuditLog(sink=lambda line: None))
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
