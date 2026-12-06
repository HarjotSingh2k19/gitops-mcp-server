# gitops-mcp-server

[![CI](https://github.com/HarjotSingh2k19/gitops-mcp-server/actions/workflows/ci.yml/badge.svg)](https://github.com/HarjotSingh2k19/gitops-mcp-server/actions/workflows/ci.yml)
[![Security](https://github.com/HarjotSingh2k19/gitops-mcp-server/actions/workflows/security.yml/badge.svg)](https://github.com/HarjotSingh2k19/gitops-mcp-server/actions/workflows/security.yml)

An [MCP](https://modelcontextprotocol.io) server that lets an AI assistant diagnose a Kubernetes
GitOps platform (Kubernetes, Prometheus, Argo CD) and make one kind of change, scaling, only with a
human's approval. The tools are small and fixed, the limits are enforced in code and in Kubernetes
RBAC rather than in the prompt, and every call is audited.

Illustrative exchange. The facts in it are what the tools return on the demo cluster
(checked by `dev/demo_check.py`); the wording is an assistant's.

```text
You:        Why is anything in the demo namespace unhealthy?
Assistant:  (reads gitops://health/demo, get_pod_logs, describe_deployment, list_applications)
            crashloop restarts because its log says "FATAL: cannot connect to database db:5432".
            badimage cannot start: the image tag does not exist (ErrImagePull, ProgressDeadlineExceeded).
            The guestbook Argo CD app is synced and healthy.
You:        Show me kube-system.
Assistant:  The server refuses: kube-system is not an allowed namespace.
```

## Why not just give the AI kubectl?

An assistant with a shell can run any command against any namespace, including deletes and reading
Secrets, with no record of what it did. This server gives it:

- **A fixed tool set** with structured, size-capped, diagnosis-ready output (`unhealthy`, `findings`).
- **Limits it cannot talk its way past:** namespace allowlist, read-only RBAC with no ClusterRole,
  writes off by default, preview before any change, replica range 1 to max.
- **An audit trail** of every call, with secrets redacted, plus redaction of pod logs before the AI
  reads them.
- **GitOps awareness:** it warns that Argo CD will revert manual changes, because Git is the source of truth.

Open-source servers for Kubernetes and Argo CD exist with far more tools. This project focuses on a
safety model and on combining the three systems in one triage flow; see
[docs/SECURITY.md](docs/SECURITY.md) for the threat model.

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | components, request flow, design decisions, known limits |
| [docs/SECURITY.md](docs/SECURITY.md) | threat model, controls, what was verified live, what is not covered |
| [docs/DEMO.md](docs/DEMO.md) | a scripted demo on a local kind cluster |
| [docs/TRAVELMEMORY_INTEGRATION.md](docs/TRAVELMEMORY_INTEGRATION.md) | deploying into an EKS cluster with Argo CD |
| [docs/PROJECT_BRIEF.md](docs/PROJECT_BRIEF.md) | original goals and roadmap |

## Quick start

```bash
uv sync
make -C dev up demo                  # local kind cluster with broken demo workloads
GITOPS_MCP_ALLOWED_NAMESPACES=demo uv run gitops-mcp-server   # stdio, for a local MCP client
```

For the full demo (Prometheus, Argo CD, the server deployed by GitOps) follow [docs/DEMO.md](docs/DEMO.md).

## Tools

| Tool | Type | Purpose |
|---|---|---|
| `ping` | read | Check the server is up and show its safety settings |
| `list_pods` | read | Pod status, readiness, restarts and an `unhealthy` list |
| `get_pod_logs` | read | Recent logs, optionally from the previous crashed container |
| `describe_deployment` | read | Replicas, images, conditions, events and findings |
| `query_promql` | read | Instant PromQL query; hides series from non-allowed namespaces |
| `list_applications` | read | Argo CD apps with sync/health; only apps deploying to allowed namespaces |
| `get_application_status` | read | Source, last sync result, conditions, unhealthy resources and findings |
| `scale_deployment` | **write** | Change replicas. Preview by default, `confirm=true` to apply. Only exists when `WRITES_ENABLED=true` |
| `get_anomaly_flags` | read | Pods whose CPU/memory deviates more than 3 sigma from their baseline, plus recent restarts |

All tools check the namespace allowlist before touching the cluster.

### Write safety: `scale_deployment`

- **Off by default.** The tool is not even listed unless `GITOPS_MCP_WRITES_ENABLED=true`.
- **Preview first.** Without `confirm=true` it only reports what would change.
- **Limits.** Namespace must be allowlisted, replicas must be 1 to `MAX_REPLICAS` (zero is refused: that is an outage).
- **Audited.** Every call is logged, and applied changes also produce a `write_action` event with the previous and new counts. If the audit log is not writable, writes are refused.
- **GitOps aware.** If Argo CD manages the deployment, the response warns that self-heal will revert a manual change (verified live: Argo CD restored the original count within seconds).

## Resources

Read-only context an AI client can load. Both are audited as `resource_read`.

| URI | Purpose |
|---|---|
| `gitops://policy` | The limits this server enforces: allowed namespaces, whether writes are on, caps. No secrets |
| `gitops://health/{namespace}` | Pod counts by status, unhealthy pods, deployments short of replicas or scaled to zero, and Argo CD apps that need attention. Overall status is `degraded`, `attention` (nothing failing but something scaled to zero), `healthy`, `healthy_pods_only` (Argo CD unavailable) or `unknown` |

## Prompts

| Prompt | Arguments | Purpose |
|---|---|---|
| `incident_triage` | `namespace`, optional `symptom` | Step-by-step investigation: overview, logs, deployments, Argo CD, metrics, then a root-cause summary with evidence |

The prompt only mentions tools that exist under the current settings (no scaling step when writes
are off). It tells the model to treat logs and events as untrusted data, to report refusals
instead of working around them, and never to confirm a write without the user's agreement.
Prompt fetches are audited as `prompt_get`.

## Configuration

All settings are environment variables with a `GITOPS_MCP_` prefix.

| Variable | Default | Meaning |
|---|---|---|
| `ALLOWED_NAMESPACES` | `default` | Comma-separated namespaces the tools may touch |
| `WRITES_ENABLED` | `false` | Register write tools such as `scale_deployment` |
| `MAX_REPLICAS` | `5` | Upper bound for scale requests |
| `MAX_LOG_LINES` | `200` | Cap on log lines returned |
| `PROMETHEUS_URL` | `http://localhost:9090` | Prometheus HTTP API base URL |
| `HTTP_TIMEOUT_SECONDS` | `10` | Timeout for calls to Prometheus and Argo CD |
| `ARGOCD_URL` | `http://localhost:8081` | Argo CD API base URL |
| `ARGOCD_TOKEN` | none | Argo CD API token. Use a read-only account, never admin |
| `TRANSPORT` | `stdio` | `stdio` for a local client, `http` to serve over the network (in a cluster) |
| `HTTP_HOST` | `127.0.0.1` | HTTP listen address (use `0.0.0.0` in a container) |
| `HTTP_PORT` | `8080` | HTTP listen port |
| `AUTH_TOKEN` | none | Bearer token clients must send. **Required** for `http`, at least 16 characters |
| `ALLOWED_HOSTS` | loopback names | Accepted `Host` headers, e.g. `gitops-mcp.mcp.svc:*`. **Required** when listening on a non-loopback address |
| `AUTH_TOKEN_FILE`, `ARGOCD_TOKEN_FILE` | none | Read the token from this file instead of the variable (preferred: env vars leak through process listings). Setting both is an error |
| `AUDIT_LOG` | `stderr` | Where audit events go: `stderr` or a file path (created with mode 0600) |

## Claude Desktop

Runs the server as a local subprocess over stdio, using your kubeconfig. Add to
`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "gitops": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/gitops-mcp-server", "gitops-mcp-server"],
      "env": {
        "GITOPS_MCP_ALLOWED_NAMESPACES": "demo,guestbook",
        "GITOPS_MCP_PROMETHEUS_URL": "http://localhost:9090",
        "GITOPS_MCP_ARGOCD_URL": "http://localhost:8081",
        "GITOPS_MCP_ARGOCD_TOKEN_FILE": "/path/to/argocd-token"
      }
    }
  }
}
```

Prometheus and Argo CD must be reachable at those URLs (`make -C dev prometheus-forward` and
`make -C dev argocd-forward`). Without them the Kubernetes tools still work and the others report
that the backend is unreachable. The stdio mode was tested with the MCP Python client; check the
client's documentation if a desktop client behaves differently.

## Running over HTTP

For use inside a cluster, or from a client that connects to a URL:

```bash
export GITOPS_MCP_TRANSPORT=http
export GITOPS_MCP_AUTH_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run gitops-mcp-server        # http://127.0.0.1:8080/mcp
curl localhost:8080/healthz     # ok (the only unauthenticated path)
```

A client sends `Authorization: Bearer <token>` with every request. Example for clients that
support remote servers with custom headers (check your client's documentation for the exact format):

```json
{ "mcpServers": { "gitops": { "url": "http://localhost:8080/mcp",
                              "headers": { "Authorization": "Bearer <token>" } } } }
```

Security notes:
- The token is compared in constant time. Failed attempts are written to the audit log as
  `auth_failure` (reason only, never the credential).
- `Host` and `Origin` headers are checked against an allowlist (DNS rebinding protection), so
  a listen address other than loopback needs `ALLOWED_HOSTS`. Browsers' cross-origin requests are refused.
- The server speaks plain HTTP. Terminate TLS in front of it (Ingress or a service mesh) for anything
  beyond the local machine or cluster network.
- Stopping with SIGTERM shuts down gracefully (the process exits with status 143).

## Container image

```bash
docker build -t gitops-mcp-server:dev .
docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges \
  -e GITOPS_MCP_AUTH_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" \
  -e GITOPS_MCP_ALLOWED_HOSTS='localhost:*' -p 8080:8080 gitops-mcp-server:dev
```

- Multi-stage build with a pinned `uv`; the final image has no build tools or source tree.
- Runs as numeric user `10001`, so Kubernetes can enforce `runAsNonRoot`. Works with a read-only
  root filesystem and all capabilities dropped.
- OS security updates are applied when the image is built. A Trivy scan of the image shows no
  HIGH or CRITICAL findings (checked with `--ignore-unfixed`).
- It refuses to start without `GITOPS_MCP_AUTH_TOKEN` and `GITOPS_MCP_ALLOWED_HOSTS`.
- Size is about 450 MB; the official `kubernetes` client alone is about 120 MB.

## Deploy with Helm

```bash
# 1. The bearer token and (optionally) a read-only Argo CD token live in a Secret that is
#    created outside Git (External Secrets, Secrets Store CSI driver, or by hand for a trial).
kubectl -n mcp create secret generic mcp-secrets \
  --from-literal=auth-token="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" \
  --from-literal=argocd-token="<read-only argocd token>"

# 2. Install. The allowlist and the RBAC scope come from the same setting.
helm install mcp charts/gitops-mcp-server -n mcp \
  --set 'config.allowedNamespaces={app,monitoring}' \
  --set auth.existingSecret=mcp-secrets \
  --set config.prometheusUrl=http://prometheus-server.monitoring.svc:80 \
  --set config.argocdUrl=http://argocd-server.argocd.svc:80
```

Least privilege, by design:
- **No ClusterRole.** One namespaced `Role` per allowed namespace: `get`/`list` on pods, pod logs,
  events and deployments. No access to Secrets.
- **Writes are two switches.** `config.writesEnabled=true` registers `scale_deployment`;
  `rbac.allowScale=true` adds `patch` on `deployments/scale`. The chart refuses to render if only one is set.
- **Two layers.** `rbac.namespaces` can be narrower than `config.allowedNamespaces`: the app would
  allow a namespace, and Kubernetes then denies it with the exact missing permission.
- **Hardened pod.** Non-root uid 10001, read-only root filesystem, all capabilities dropped,
  no privilege escalation, `RuntimeDefault` seccomp, resource limits.
- **No secrets in values or the environment.** Tokens come from `auth.existingSecret` and are
  mounted as read-only files (mode 0440, group-readable through `fsGroup`); the container's
  environment holds only the file paths. This also fits the Secrets Store CSI driver. Annotate the
  ServiceAccount (`serviceAccount.annotations`) if you use IRSA.
- **Pin by content.** `image.digest=sha256:...` overrides the tag in production.
- **Optional NetworkPolicy** (`networkPolicy.enabled`, `networkPolicy.allowFrom`) to limit who can reach it.
- One replica: MCP sessions are kept in memory.

Reach it with `kubectl -n mcp port-forward svc/mcp-gitops-mcp-server 8080:80`, then use
`http://localhost:8080/mcp` with the bearer token. The chart tests run with `uv run pytest tests/test_chart.py`
(they need the `helm` binary and are skipped without it).

## Audit log

Every tool call writes one JSON line: timestamp, session, tool, arguments, outcome
(`ok`, `denied`, `not_found`, `error`, `crash`), duration and result size.

```json
{"ts":"2026-01-02T03:04:05.678+00:00","event":"tool_call","session":"a1b2c3d4e5f6","tool":"list_pods","arguments":{"namespace":"kube-system"},"outcome":"denied","duration_ms":0.4,"error":"namespace 'kube-system' is not allowed. Allowed: demo"}
```

- Arguments and errors are passed through secret redaction. Results are recorded by size only.
- Pod log output is also redacted before the AI sees it. Redaction is pattern based, so it
  catches common shapes (bearer tokens, JWTs, cloud keys, `password=...`) but is not a guarantee.
- Auditing is applied by one decorator around every tool, so a tool cannot skip it.
- Events go to stderr by default because stdout carries the MCP protocol.

## CI and security

Every pull request runs two workflows, and `main` accepts a merge only when all six checks pass
(branch protection also applies to administrators; force-push and deletion of `main` are blocked).

| Workflow | Check | What it does |
|---|---|---|
| CI | `test (py3.11)`, `test (py3.12)` | `ruff` lint and format, Helm chart lint, the full test suite (including rendered-chart tests) |
| Security | `secrets (gitleaks)` | scans the whole git history for committed secrets |
| Security | `iac (checkov)` | scans the Dockerfile and the rendered Helm chart (read-only and write-enabled) |
| Security | `deps (trivy)` | scans `uv.lock` for known vulnerabilities (HIGH and CRITICAL, with a fix available) |
| Security | `image (trivy)` | builds the image and scans OS and Python packages |

Supply chain: third-party actions are pinned to commit SHAs and scanner images to digests;
the workflow token is read-only; Dependabot proposes updates weekly; the Security workflow also
runs weekly because new CVEs appear without any code change.

Exceptions are explicit and narrow: one Checkov skip with its reason (`.checkov.yaml`) and one
gitleaks exemption for the fake credential in a redaction test (`.gitleaksignore`, pinned to a
commit and line).

## Local cluster

```bash
make -C dev up demo   # kind cluster plus healthy, crashing and bad-image workloads
make -C dev prometheus             # install a small Prometheus
make -C dev prometheus-forward     # expose it on localhost:9090
make -C dev argocd argocd-app      # install Argo CD and a demo application
eval "$(dev/argocd-token.sh)"       # token for the read-only 'mcp' account
GITOPS_MCP_ALLOWED_NAMESPACES=demo uv run gitops-mcp-server
make -C dev down      # remove the cluster
```

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                    # install dependencies
uv run pytest              # run tests
uv run ruff check .        # lint
uv run gitops-mcp-server   # run over stdio
```
