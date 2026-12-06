# Architecture

## What it is

An MCP server. An AI client (Claude Desktop, Kiro, Cursor, or any MCP client) connects to it
and gets a small, fixed set of tools for diagnosing a Kubernetes GitOps platform: Kubernetes,
Prometheus and Argo CD. The point is not that an AI can run `kubectl`. The point is that it can
only do what this server's code and the cluster's RBAC allow, and every action is recorded.

```mermaid
flowchart LR
  C["MCP client<br/>(AI assistant)"]
  subgraph S["gitops-mcp-server"]
    T["Transport<br/>stdio, or HTTP + bearer token"]
    G["Guard<br/>audit log, readable errors"]
    P["Policy<br/>namespace allowlist, limits,<br/>write gate, redaction"]
    TL["Tools, resources, prompt"]
  end
  K["Kubernetes API<br/>(namespaced read-only Roles)"]
  M["Prometheus API"]
  A["Argo CD API<br/>(read-only account)"]
  C --> T --> G --> TL --> P
  P --> K
  P --> M
  P --> A
```

## One tool call, step by step

1. The client sends `tools/call list_pods {namespace: "demo"}`. Over HTTP the bearer token is
   checked first (constant-time), then the `Host` and `Origin` headers.
2. The **guard** wraps the call. It records the call (arguments redacted, outcome, duration) and
   converts expected failures into messages the AI can read.
3. The tool asks the **policy**: is `demo` allowed? Is the name a valid Kubernetes name? A denied
   request stops here and never reaches the cluster.
4. The tool calls a **backend** through a small interface (`KubernetesBackend`,
   `PrometheusBackend`, `ArgoCDBackend`). The real client talks to the API; tests use fakes.
5. The result is shaped for diagnosis (a status like `CrashLoopBackOff`, an `unhealthy` list,
   plain-language `findings`), capped in size, and redacted where it can contain secrets (logs).

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | environment settings, validated at startup, safe defaults |
| `policy.py` | namespace allowlist, name validation, replica limits, the single write gate |
| `redact.py` | best-effort secret removal from text and data (bounded regexes) |
| `audit.py` | JSON-lines audit log: `tool_call`, `resource_read`, `prompt_get`, `write_action`, `auth_failure` |
| `logs.py` | stops library logging from leaking what the audit log would redact |
| `k8s/`, `prom/`, `argocd/` | data models, a backend interface and the real client for each system |
| `prom/anomaly.py` | pure 3-sigma baseline detector |
| `tools/` | the MCP tools; `tools/guard.py` is the decorator every tool passes through |
| `health.py`, `resources.py`, `prompts.py` | namespace health summary, resources, `incident_triage` prompt |
| `http_app.py` | bearer-token middleware, `/healthz`, host checks, uvicorn runner |
| `server.py` | wires everything together; `main()` picks stdio or HTTP |

## Design decisions

- **Enforce in code, not in the prompt.** The prompt asks the model to behave. The policy and RBAC
  make misbehaviour impossible. A prompt can be ignored or overridden by injected text; code cannot.
- **Safe by default.** Writes are off and the tool is not even listed. Read access is limited to
  listed namespaces. HTTP mode refuses to start without a token.
- **Two independent layers.** The server's allowlist and Kubernetes RBAC are configured separately
  (`config.allowedNamespaces`, `rbac.namespaces`). If one is wrong the other still holds.
- **Preview, then confirm.** `scale_deployment` changes nothing unless `confirm=true`, and the tool
  description tells the AI to show the preview to the user first.
- **Filter results, do not parse PromQL.** PromQL cannot be reliably analysed, so `query_promql`
  hides series whose `namespace` label is not allowed. Series without a namespace label stay visible.
- **GitOps-aware.** Scaling something Argo CD manages is reverted by self-heal. The tool warns about
  it, and live testing showed Argo CD restoring the old count within seconds.
- **Backends behind interfaces.** Everything is testable without a cluster, and a different backend
  (another metrics store, a different GitOps tool) means one new class.
- **One replica.** MCP sessions are held in memory.

## Testing

- Unit tests with fake backends (policy, redaction, audit, tools, anomaly maths, config).
- Integration tests that start the real server process and talk to it with the real MCP client.
- Chart tests that render the Helm chart and assert RBAC, hardening and validation.
- `dev/demo_check.py`: drives a live deployment like an assistant would and asserts the diagnosis.
- CI runs lint, format, chart lint and all tests on Python 3.11 and 3.12, plus secret, IaC,
  dependency and image scans.

## Known limits

- The anomaly detector finds change against recent history, not "bad". A sustained anomaly becomes
  the new baseline after a few minutes, most visibly for short-lived series.
- Plain HTTP: put TLS in front of it outside a trusted network.
- One shared bearer token. No per-user identity, no rate limiting.
- Redaction is pattern based, not a guarantee.
- Tool output goes to whichever AI service the client uses. Only allow namespaces whose data you are
  willing to send there.
