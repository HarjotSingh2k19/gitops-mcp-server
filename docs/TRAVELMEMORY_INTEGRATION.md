# Deploying into the TravelMemory cluster (EKS)

TravelMemory already has what this server needs: Argo CD, Prometheus and a private EKS cluster.
The server runs **inside** the cluster, so the private API endpoint is not a problem, and it needs
no AWS permissions of its own.

> Status: **tested with the real TravelMemory app on a local kind cluster** (code and Helm chart
> from the TravelMemory repositories, AWS-only parts substituted): the server diagnosed a bad
> image, a stuck rollout and a database outage, see [dev/travelmemory/README.md](../dev/travelmemory/README.md).
> The EKS steps below are the intended path and have **not** been run against an AWS account.

## 1. Get an image the cluster can pull

Either:

- **Build it in the existing pipeline.** Add this repository's `Dockerfile` as another image in the
  Jenkins/Kaniko flow and push to ECR (immutable tags, scan-on-push). Then pin it by digest.
- **Or use a registry the cluster can reach**, for example GHCR, by publishing a tagged image.

Set `image.repository` and, preferably, `image.digest` in the Application values.

## 2. Create the secret outside Git

The chart expects a Secret named by `auth.existingSecret` with:

| Key | Content |
|---|---|
| `auth-token` | the bearer token clients must send (at least 16 characters) |
| `argocd-token` | a **read-only** Argo CD token (only when `config.argocdUrl` is set) |

With AWS Secrets Manager, use the Secrets Store CSI driver with *sync as Kubernetes Secret* (or
External Secrets). The chart mounts the Secret as files and never puts values in the environment.

## 3. Give the server a read-only Argo CD account

Same shape as `dev/argocd-values.yaml`:

```yaml
configs:
  cm:
    accounts.mcp: apiKey
    accounts.mcp.enabled: "true"
  rbac:
    policy.csv: |
      p, role:mcp-readonly, applications, get, */*, allow
      g, mcp, role:mcp-readonly
```

Generate its token (`argocd account generate-token --account mcp`) and store it as `argocd-token`.

## 4. Add the Application to the GitOps repo

Copy `deploy/argocd/application.yaml` into the repository Argo CD watches and set:

- `image.repository` / `image.digest`,
- `config.allowedNamespaces` (for example the TravelMemory namespace and `monitoring`),
- `config.prometheusUrl` and `config.argocdUrl` for your in-cluster Services,
- `targetRevision` to a release tag of this repository, not `main`.

Argo CD then deploys the chart with automated sync, prune and self-heal.

## 5. Reaching it

The Service is `ClusterIP`. Use `kubectl port-forward` through the same bastion path you use for the
private API server, or expose it through an internal Ingress with TLS. Clients send the bearer token.
Optionally restrict who can connect with `networkPolicy.enabled` (needs a CNI that enforces it).

## 6. Turning on writes

Writes are a reviewed Git change: set `config.writesEnabled: true` and `rbac.allowScale: true`
in the Application values. Both are required, and the chart refuses to render with only one.
Remember that Argo CD self-heal reverts manual scaling of managed workloads, so the server warns.

## What it costs

No AWS resources are created by the server. It runs as one small pod (50m CPU, 128Mi requested).
