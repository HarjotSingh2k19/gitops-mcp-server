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
