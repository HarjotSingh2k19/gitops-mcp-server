# gitops-mcp-server

A reusable [MCP](https://modelcontextprotocol.io) server that lets an AI client
inspect and safely operate a Kubernetes GitOps platform (Kubernetes, ArgoCD, Prometheus).

> Status: work in progress. See `docs/` for the project brief and roadmap.

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                    # install dependencies
uv run pytest              # run tests
uv run ruff check .        # lint
uv run gitops-mcp-server   # run over stdio
```

## Configuration

All settings are environment variables with a `GITOPS_MCP_` prefix.

| Variable | Default | Meaning |
|---|---|---|
| `ALLOWED_NAMESPACES` | `default` | Comma-separated namespaces the tools may touch |
| `WRITES_ENABLED` | `false` | Allow write tools such as scaling |
| `MAX_REPLICAS` | `5` | Upper bound for scale requests |
| `MAX_LOG_LINES` | `200` | Cap on log lines returned |
| `PROMETHEUS_URL` | `http://localhost:9090` | Prometheus HTTP API base URL |
| `HTTP_TIMEOUT_SECONDS` | `10` | Timeout for calls to Prometheus and Argo CD |
| `ARGOCD_URL` | `http://localhost:8081` | Argo CD API base URL |
| `ARGOCD_TOKEN` | none | Argo CD API token. Use a read-only account, never admin |

## Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "gitops": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/gitops-mcp-server", "gitops-mcp-server"],
      "env": { "GITOPS_MCP_ALLOWED_NAMESPACES": "default" }
    }
  }
}
```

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
| `get_anomaly_flags` | read | Pods whose CPU/memory deviates more than 3 sigma from their baseline, plus recent restarts |

All tools check the namespace allowlist before touching the cluster.

## Local cluster for development

```bash
make -C dev up demo   # kind cluster plus healthy, crashing and bad-image workloads
make -C dev prometheus             # install a small Prometheus
make -C dev prometheus-forward     # expose it on localhost:9090
make -C dev argocd argocd-app      # install Argo CD and a demo application
eval "$(dev/argocd-token.sh)"       # token for the read-only 'mcp' account
GITOPS_MCP_ALLOWED_NAMESPACES=demo uv run gitops-mcp-server
make -C dev down      # remove the cluster
```
