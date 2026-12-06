import pytest

from gitops_mcp.config import Config
from gitops_mcp.policy import Policy, PolicyError


def make_policy(**kwargs):
    return Policy(Config(**kwargs))


def test_allowed_namespace_passes():
    policy = make_policy(allowed_namespaces=("app", "monitoring"))
    assert policy.require_namespace("app") == "app"


def test_namespace_outside_allowlist_is_denied():
    policy = make_policy(allowed_namespaces=("app",))
    with pytest.raises(PolicyError, match="not allowed"):
        policy.require_namespace("kube-system")


def test_empty_allowlist_denies_everything():
    with pytest.raises(PolicyError, match=r"\(none\)"):
        make_policy(allowed_namespaces=()).require_namespace("default")


@pytest.mark.parametrize("bad", ["", "Upper", "a b", "../etc", "a;b", "-lead", "trail-", "x" * 300])
def test_invalid_names_are_rejected(bad):
    with pytest.raises(PolicyError, match="invalid"):
        Policy.validate_name(bad)


@pytest.mark.parametrize("good", ["web", "web-1", "web.v2", "a"])
def test_valid_names_pass(good):
    assert Policy.validate_name(good) == good


@pytest.mark.parametrize(("asked", "expected"), [(0, 1), (-5, 1), (50, 50), (9999, 200)])
def test_log_lines_are_clamped(asked, expected):
    assert make_policy().clamp_log_lines(asked) == expected


def test_writes_are_refused_by_default():
    with pytest.raises(PolicyError, match="disabled"):
        make_policy().require_write_allowed("default", audit_healthy=True)


def test_write_gate_passes_when_everything_is_in_order():
    policy = make_policy(writes_enabled=True, allowed_namespaces=("app",))
    assert policy.require_write_allowed("app", audit_healthy=True) == "app"


def test_write_gate_still_enforces_the_namespace_allowlist():
    policy = make_policy(writes_enabled=True, allowed_namespaces=("app",))
    with pytest.raises(PolicyError, match="not allowed"):
        policy.require_write_allowed("kube-system", audit_healthy=True)


def test_write_gate_refuses_when_audit_is_unhealthy():
    policy = make_policy(writes_enabled=True, allowed_namespaces=("app",))
    with pytest.raises(PolicyError, match="audit log"):
        policy.require_write_allowed("app", audit_healthy=False)


def test_disabled_message_wins_over_other_failures():
    # No information about namespaces is revealed while writes are off.
    with pytest.raises(PolicyError, match="disabled"):
        make_policy().require_write_allowed("kube-system", audit_healthy=False)


@pytest.mark.parametrize("replicas", [1, 3, 5])
def test_valid_replica_counts(replicas):
    assert make_policy(max_replicas=5).validate_replicas(replicas) == replicas


@pytest.mark.parametrize("replicas", [0, -1, 6, 1000])
def test_replica_counts_out_of_range_are_refused(replicas):
    with pytest.raises(PolicyError, match="between 1 and 5"):
        make_policy(max_replicas=5).validate_replicas(replicas)


@pytest.mark.parametrize("bad", [True, 2.5, "3", None])
def test_replicas_must_be_a_whole_number(bad):
    with pytest.raises(PolicyError, match="whole number"):
        make_policy().validate_replicas(bad)
