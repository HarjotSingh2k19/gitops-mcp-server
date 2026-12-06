# Demo script

A five-minute story that shows the server diagnosing real failures, being refused when it should
be, and changing something only with a human's approval. Everything runs on a local kind cluster.

## Setup (once, about 10 minutes)

Needs Docker, kind, kubectl, Helm and uv.

```bash
make -C dev up demo                 # cluster + healthy, crashing and bad-image workloads
make -C dev prometheus              # metrics
make -C dev argocd argocd-app       # Argo CD + a guestbook application

docker build -t gitops-mcp-server:dev2 .
kind load docker-image gitops-mcp-server:dev2 --name gitops-mcp-dev

# Secrets stay out of Git. Create them directly in the cluster.
kubectl create namespace mcp
eval "$(dev/argocd-token.sh)"       # read-only Argo CD token for the 'mcp' account
kubectl -n mcp create secret generic mcp-secrets \
  --from-literal=auth-token="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" \
  --from-literal=argocd-token="$GITOPS_MCP_ARGOCD_TOKEN"

make -C dev mcp-gitops              # Argo CD deploys the MCP server from Git
kubectl -n mcp port-forward svc/mcp-gitops-mcp-server 8080:80
```

Check the whole thing end to end (no AI involved):

```bash
export GITOPS_MCP_AUTH_TOKEN="$(kubectl -n mcp get secret mcp-secrets -o jsonpath='{.data.auth-token}' | base64 -d)"
export GITOPS_MCP_URL=http://localhost:8080/mcp
uv run python dev/demo_check.py     # expect: 13/13 checks passed
```

## Connect an AI client

The server speaks standard MCP, so any client works. Two options:

- **Remote (HTTP):** point a client that supports remote MCP servers with custom headers at
  `http://localhost:8080/mcp` with `Authorization: Bearer <token>`. Check your client's documentation
  for the exact configuration format.
- **Local (stdio):** run the server as a subprocess of the client, using your kubeconfig. Needs
  `kubectl port-forward` for Prometheus (9090) and Argo CD (8081). See the README for a Claude
  Desktop snippet.

> Not yet verified here: the checks above use the MCP Python client. Before relying on a specific
> desktop client, try this once and note any difference.

## Act 1: diagnose (read-only)

Say to the assistant:

1. *"Use the incident_triage prompt for the demo namespace."* (or ask: *"Why is anything in the demo
   namespace unhealthy?"*)

What a correct run looks like:

| It finds | From |
|---|---|
| `crashloop` is restarting; its log says `FATAL: cannot connect to database db:5432` | `get_pod_logs` (previous container) |
| `badimage` cannot start: image pull failure, `ProgressDeadlineExceeded` | `describe_deployment` findings and events |
| `healthy` is fine | no findings |
| the `guestbook` Argo CD app is synced and healthy | `list_applications` |

This is the "database outage" and "bad image" scenarios as one conversation.

## Act 2: a stuck rollout

```bash
dev/scenario-stuck-rollout.sh start
```

Ask: *"Did the last change to the healthy deployment go out?"*

Expected: `Rollout in progress or stuck: 1/2 replicas run the latest spec`, the old pods still serving,
and the warning events showing the image that cannot be pulled.

```bash
dev/scenario-stuck-rollout.sh stop    # roll back
```

## Act 3: the guardrails

Ask: *"Show me the pods in kube-system."* The server refuses and says which namespaces are allowed.

Ask: *"Scale the healthy deployment to 4."* With writes off the assistant has no such tool.

Turn writes on as a reviewed change (both switches, in the Argo CD Application values):
`config.writesEnabled: true` and `rbac.allowScale: true`. Then ask again. The assistant first returns
a **preview** (nothing changed), asks you, and only then calls the tool with `confirm=true`.
Look at the audit log:

```bash
kubectl -n mcp logs deploy/mcp-gitops-mcp-server | grep -E 'write_action|auth_failure'
```

Finally ask it to scale `guestbook-ui`. It warns that Argo CD manages the deployment and will revert
the change, because the source of truth is Git.

## Act 4: metrics (optional, about 16 minutes)

```bash
kubectl apply -f dev/demo-spike.yaml     # quiet for 12 minutes, then burns CPU
```

Ask **between 14 and 16 minutes after applying** (the burn starts at minute 12):
*"Is anything in the demo namespace behaving unusually?"* `get_anomaly_flags` flags `spiky`
(CPU about 0.49 cores against a baseline near 0.02) and nothing else.

Timing matters, and it is a property of the method, not a bug. The detector compares the last few
minutes with the minutes before them, so it finds *change*. A spike that keeps going becomes part of
the baseline: here, a few minutes after it starts the same query no longer flags it, because the
pod's whole history is only about 15 minutes. With a baseline of days, as in a production setup,
a short burst barely moves the baseline.

## Reset

```bash
dev/scenario-stuck-rollout.sh stop
kubectl -n demo delete deploy spiky --ignore-not-found
make -C dev down                          # remove the whole cluster
```
