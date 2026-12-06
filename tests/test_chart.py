"""Renders the Helm chart and checks the security-relevant output.

Skipped when the helm binary is not installed.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART = Path(__file__).resolve().parent.parent / "charts" / "gitops-mcp-server"
BASE = ["auth.existingSecret=mcp-secrets", "config.allowedNamespaces={demo,guestbook}"]

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


def helm_template(*sets, release="mcp", namespace="tools"):
    cmd = ["helm", "template", release, str(CHART), "-n", namespace]
    for item in sets:
        cmd += ["--set", item]
    return subprocess.run(cmd, capture_output=True, text=True)


def render(*sets, **kwargs):
    result = helm_template(*(BASE + list(sets)), **kwargs)
    assert result.returncode == 0, result.stderr
    return [d for d in yaml.safe_load_all(result.stdout) if d]


def of_kind(docs, kind):
    return [d for d in docs if d["kind"] == kind]


def env_of(docs):
    container = of_kind(docs, "Deployment")[0]["spec"]["template"]["spec"]["containers"][0]
    return {e["name"]: e for e in container["env"]}


def test_chart_lints_clean():
    result = subprocess.run(
        ["helm", "lint", str(CHART), *sum((["--set", s] for s in BASE), [])],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout


def test_there_is_never_a_cluster_wide_role():
    docs = render("rbac.allowScale=true", "config.writesEnabled=true")
    assert of_kind(docs, "ClusterRole") == []
    assert of_kind(docs, "ClusterRoleBinding") == []


def test_one_namespaced_role_and_binding_per_allowed_namespace():
    docs = render()
    assert sorted(r["metadata"]["namespace"] for r in of_kind(docs, "Role")) == [
        "demo",
        "guestbook",
    ]
    for binding in of_kind(docs, "RoleBinding"):
        assert binding["subjects"][0]["namespace"] == "tools"  # the release namespace
        assert binding["subjects"][0]["kind"] == "ServiceAccount"


def test_default_permissions_are_read_only_and_exclude_secrets():
    role = of_kind(render(), "Role")[0]
    granted = {
        (g, r, v)
        for rule in role["rules"]
        for g in rule["apiGroups"]
        for r in rule["resources"]
        for v in rule["verbs"]
    }
    assert all(verb in ("get", "list") for _, _, verb in granted)
    resources = {r for _, r, _ in granted}
    assert resources == {"pods", "pods/log", "events", "deployments"}
    assert "secrets" not in resources
    assert not any("*" in part for triple in granted for part in triple)


def test_scale_permission_exists_only_when_enabled():
    plain = of_kind(render(), "Role")[0]["rules"]
    assert not any("deployments/scale" in rule["resources"] for rule in plain)

    scaled = of_kind(render("config.writesEnabled=true", "rbac.allowScale=true"), "Role")[0]
    rule = next(r for r in scaled["rules"] if "deployments/scale" in r["resources"])
    assert rule["verbs"] == ["get", "patch"]


def test_rbac_namespaces_can_be_narrower_than_the_server_allowlist():
    docs = render("rbac.namespaces={demo}")
    assert [r["metadata"]["namespace"] for r in of_kind(docs, "Role")] == ["demo"]
    assert env_of(docs)["GITOPS_MCP_ALLOWED_NAMESPACES"]["value"] == "demo,guestbook"


def test_rbac_can_be_turned_off_for_externally_managed_permissions():
    docs = render("rbac.create=false")
    assert of_kind(docs, "Role") == []


@pytest.mark.parametrize(
    ("sets", "message"),
    [
        (["auth.existingSecret="], "auth.existingSecret is required"),
        (["config.allowedNamespaces={}"], "empty entry"),  # helm turns {} into [""]
        (["config.writesEnabled=true"], "rbac.allowScale"),
    ],
)
def test_misconfiguration_fails_at_render_time_with_a_clear_message(sets, message):
    result = helm_template(*(BASE + sets))
    assert result.returncode != 0
    assert message in result.stderr


def test_pod_is_hardened():
    spec = of_kind(render(), "Deployment")[0]["spec"]["template"]["spec"]
    assert spec["securityContext"]["runAsNonRoot"] is True
    assert spec["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    container = spec["containers"][0]
    security = container["securityContext"]
    assert security["allowPrivilegeEscalation"] is False
    assert security["readOnlyRootFilesystem"] is True
    assert security["capabilities"]["drop"] == ["ALL"]
    assert container["resources"]["limits"]["memory"]


def pod_spec(docs):
    return of_kind(docs, "Deployment")[0]["spec"]["template"]["spec"]


def test_secrets_are_mounted_as_files_not_passed_as_environment_variables():
    docs = render("config.argocdUrl=http://argocd-server.argocd.svc:80")
    env = env_of(docs)
    assert env["GITOPS_MCP_AUTH_TOKEN_FILE"]["value"] == "/var/run/secrets/gitops-mcp/auth-token"
    assert (
        env["GITOPS_MCP_ARGOCD_TOKEN_FILE"]["value"] == "/var/run/secrets/gitops-mcp/argocd-token"
    )
    # No secret value, and no secretKeyRef, in the environment.
    assert "GITOPS_MCP_AUTH_TOKEN" not in env
    assert "GITOPS_MCP_ARGOCD_TOKEN" not in env
    assert not any("valueFrom" in e for e in env.values())

    container = pod_spec(docs)["containers"][0]
    mount = next(m for m in container["volumeMounts"] if m["name"] == "secrets")
    assert mount["readOnly"] is True
    assert mount["mountPath"] == "/var/run/secrets/gitops-mcp"


def test_secret_volume_reads_the_named_secret_and_is_group_readable():
    docs = render("config.argocdUrl=http://argocd-server.argocd.svc:80")
    volume = next(v for v in pod_spec(docs)["volumes"] if v["name"] == "secrets")
    sources = volume["projected"]["sources"]
    assert [s["secret"]["name"] for s in sources] == ["mcp-secrets", "mcp-secrets"]
    assert [s["secret"]["items"][0]["path"] for s in sources] == ["auth-token", "argocd-token"]
    assert volume["projected"]["defaultMode"] == 0o440
    # The non-root user can read the files because of fsGroup.
    assert pod_spec(docs)["securityContext"]["fsGroup"] == 10001


def test_argocd_token_is_only_mounted_when_argocd_is_configured():
    docs = render()
    assert "GITOPS_MCP_ARGOCD_TOKEN_FILE" not in env_of(docs)
    volume = next(v for v in pod_spec(docs)["volumes"] if v["name"] == "secrets")
    assert [s["secret"]["items"][0]["path"] for s in volume["projected"]["sources"]] == [
        "auth-token"
    ]


def test_custom_secret_keys_are_mapped_to_fixed_file_names():
    docs = render(
        "auth.tokenKey=my-bearer",
        "auth.argocdTokenKey=my-argo",
        "config.argocdUrl=http://argocd-server.argocd.svc:80",
    )
    volume = next(v for v in pod_spec(docs)["volumes"] if v["name"] == "secrets")
    items = [s["secret"]["items"][0] for s in volume["projected"]["sources"]]
    assert items == [
        {"key": "my-bearer", "path": "auth-token"},
        {"key": "my-argo", "path": "argocd-token"},
    ]


def test_writes_are_off_by_default():
    env = env_of(render())
    assert env["GITOPS_MCP_WRITES_ENABLED"]["value"] == "false"


def test_allowed_hosts_cover_bare_service_names_and_wildcard_ports():
    hosts = env_of(render())["GITOPS_MCP_ALLOWED_HOSTS"]["value"].split(",")
    for expected in (
        "mcp-gitops-mcp-server.tools.svc",  # port 80 means no port in the Host header
        "mcp-gitops-mcp-server.tools.svc:*",
        "mcp-gitops-mcp-server.tools.svc.cluster.local",
        "localhost:*",
    ):
        assert expected in hosts


def test_extra_allowed_hosts_are_appended():
    hosts = env_of(render("config.extraAllowedHosts={mcp.example.com}"))
    assert "mcp.example.com" in hosts["GITOPS_MCP_ALLOWED_HOSTS"]["value"].split(",")


def test_backend_urls_are_set_only_when_provided():
    assert "GITOPS_MCP_PROMETHEUS_URL" not in env_of(render())
    env = env_of(
        render(
            "config.prometheusUrl=http://prometheus-server.monitoring.svc:80",
            "config.argocdUrl=http://argocd-server.argocd.svc:80",
        )
    )
    assert env["GITOPS_MCP_PROMETHEUS_URL"]["value"] == "http://prometheus-server.monitoring.svc:80"
    assert env["GITOPS_MCP_ARGOCD_URL"]["value"] == "http://argocd-server.argocd.svc:80"


def test_probes_use_the_unauthenticated_health_path():
    container = of_kind(render(), "Deployment")[0]["spec"]["template"]["spec"]["containers"][0]
    assert container["livenessProbe"]["httpGet"]["path"] == "/healthz"
    assert container["readinessProbe"]["httpGet"]["path"] == "/healthz"


def test_image_tag_defaults_to_the_chart_app_version():
    container = of_kind(render(), "Deployment")[0]["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == "gitops-mcp-server:0.1.0"
    custom = of_kind(render("image.tag=abc"), "Deployment")[0]["spec"]["template"]["spec"]
    assert custom["containers"][0]["image"] == "gitops-mcp-server:abc"


def test_service_account_annotations_support_irsa():
    arn = "arn:aws:iam::123456789012:role/mcp"
    key = "serviceAccount.annotations.eks\\.amazonaws\\.com/role-arn"
    sa = of_kind(render(f"{key}={arn}"), "ServiceAccount")[0]
    assert sa["metadata"]["annotations"]["eks.amazonaws.com/role-arn"] == arn


def test_network_policy_is_opt_in():
    assert of_kind(render(), "NetworkPolicy") == []
    docs = render(
        "networkPolicy.enabled=true",
        "networkPolicy.allowFrom[0].podSelector.matchLabels.app=gw",
    )
    policy = of_kind(docs, "NetworkPolicy")[0]
    assert policy["spec"]["policyTypes"] == ["Ingress"]
    assert policy["spec"]["ingress"][0]["from"][0]["podSelector"]["matchLabels"] == {"app": "gw"}


def test_a_values_file_with_an_empty_list_is_also_refused(tmp_path):
    values = tmp_path / "v.yaml"
    values.write_text("auth:\n  existingSecret: s\nconfig:\n  allowedNamespaces: []\n")
    result = subprocess.run(
        ["helm", "template", "mcp", str(CHART), "-f", str(values)], capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "at least one namespace" in result.stderr


DIGEST = "sha256:" + "a" * 64


def test_every_namespaced_resource_names_its_namespace():
    docs = render("networkPolicy.enabled=true", "networkPolicy.allowFrom[0].podSelector=null")
    for kind in ("ServiceAccount", "Deployment", "Service", "NetworkPolicy"):
        assert of_kind(docs, kind)[0]["metadata"]["namespace"] == "tools", kind


def test_image_can_be_pinned_by_digest_and_digest_wins_over_tag():
    spec = of_kind(render(f"image.digest={DIGEST}", "image.tag=ignored"), "Deployment")[0]
    image = spec["spec"]["template"]["spec"]["containers"][0]["image"]
    assert image == f"gitops-mcp-server@{DIGEST}"


@pytest.mark.parametrize("bad", ["latest", "sha256:abc", "sha256:" + "G" * 64, "md5:" + "a" * 32])
def test_malformed_digest_is_refused(bad):
    result = helm_template(*(BASE + [f"image.digest={bad}"]))
    assert result.returncode != 0
    assert "image.digest must look like" in result.stderr


def test_cpu_and_memory_limits_are_both_set():
    limits = of_kind(render(), "Deployment")[0]["spec"]["template"]["spec"]["containers"][0][
        "resources"
    ]["limits"]
    assert set(limits) == {"cpu", "memory"}
