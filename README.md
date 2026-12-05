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

All tools check the namespace allowlist before touching the cluster.

## Local cluster for development

```bash
make -C dev up demo   # kind cluster plus healthy, crashing and bad-image workloads
GITOPS_MCP_ALLOWED_NAMESPACES=demo uv run gitops-mcp-server
make -C dev down      # remove the cluster
```
