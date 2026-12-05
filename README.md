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
