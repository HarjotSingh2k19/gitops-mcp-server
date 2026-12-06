# Project Brief: gitops-mcp-server

## Purpose

A reusable MCP (Model Context Protocol) server that lets an AI client, such as
Claude Desktop, inspect and operate a Kubernetes GitOps platform safely.
TravelMemory (EKS, ArgoCD, Prometheus) is the demo target, but nothing in the
server is specific to it.

**Definition of done:** asking the AI "why is the app unhealthy?" makes it query
Kubernetes, ArgoCD and Prometheus, find the cause and propose a fix. The fix runs
only after explicit approval, and every action is logged.

## Scope

Read tools:
- Kubernetes: `list_pods`, `get_pod_logs` (capped), `describe_deployment`
- Prometheus: `query_promql`, `get_anomaly_flags` (3-sigma against a baseline)
- ArgoCD: `list_applications`, `get_application_status`

Guarded write tool:
- `scale_deployment`: dry-run by default, `confirm=true` to execute, limited to
  allowlisted namespaces and a maximum replica count.

Safety layer:
- Namespace allowlist, replica limits, structured JSON audit log of every call,
  secret redaction in outputs.

MCP extras:
- A cluster health summary resource and an `incident_triage` prompt.

Delivery:
- stdio transport for local clients, streamable HTTP with bearer token in-cluster.
- Non-root Docker image, Helm chart with least-privilege RBAC, CI with tests,
  Trivy and gitleaks.

Out of scope: Jenkins tools, other write actions (sync, rollback), multi-cluster.

## Design principles

- **Least privilege:** read-only Kubernetes access unless scaling is enabled.
- **Human in the loop:** writes preview by default and need explicit confirmation.
- **Auditable:** every tool call is logged with arguments and result.
- **Mockable:** each backend sits behind a small interface so tests need no cluster.
- **Configurable:** URLs, namespaces and limits come from environment or Helm values.

## Architecture

```mermaid
flowchart LR
  C[MCP client] -->|stdio / HTTP| S[gitops-mcp-server]
  S --> G[Guardrails + audit log]
  G --> K[Kubernetes API]
  G --> A[ArgoCD API]
  G --> P[Prometheus API]
```

## Roadmap

1. Project skeleton, config and `ping` tool
2. Kubernetes read tools
3. Prometheus read tools
4. ArgoCD read tools
5. Guardrails and audit log
6. Guarded `scale_deployment`
7. Resource and incident-triage prompt
8. HTTP transport, Docker image and Helm chart
9. CI and security scanning
10. Docs, TravelMemory integration and demo script

## Workflow

- `main` is always releasable. All changes go through a pull request from a
  short-lived branch (`feat/`, `fix/`, `docs/`, `chore/`, `ci/`).
- Commits follow Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`).
- Pull requests are merged with a merge commit so each branch's history is kept.

## Success criteria

- Unit tests pass and the live demo works on a local kind cluster.
- A disallowed namespace or an over-limit scale request is refused and logged.
- `helm lint` is clean and the image has no critical Trivy findings.
- The README lets a stranger run the demo.

## Outcome

All ten roadmap items are done and every success criterion above was met on a local kind cluster:
the live demo works, refusals are logged, `helm lint` is clean, the image has no fixable HIGH or
CRITICAL findings, and `docs/DEMO.md` lets someone else run it.

Changes from the original plan, and why:

- **MCP SDK v2.** `FastMCP` is now `MCPServer`; the SDK also hides exception text unless it is a
  `ToolError`, which shaped the error handling (`tools/guard.py`).
- **More hardening than planned**, found by testing rather than designed up front: validation of
  every setting at startup, silencing of library logs that leaked query text, bounded regexes after
  redaction turned out to be quadratic, tokens delivered as files instead of environment variables.
- **The server itself is deployed by Argo CD** (`deploy/argocd/application.yaml`), not only the demo apps.
- **The anomaly detector finds change, not "bad"**: a sustained spike joins its baseline within
  minutes. Measured live and documented.
- **Not done:** deployment to EKS (the guide is written and marked untested), a test with a desktop
  AI client (tested with the MCP Python client), per-user auth, rate limiting, TLS termination.
