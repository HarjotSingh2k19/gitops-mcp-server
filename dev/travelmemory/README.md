# TravelMemory on the local cluster

Runs the real TravelMemory app on the kind dev cluster and tests gitops-mcp-server against
it: the failure modes rehearsed on EKS are reproduced, and the server has to diagnose each one.

## What is real and what is substituted

| Part | Here | On EKS |
|---|---|---|
| Backend and frontend code | built from the `TravelMemory` repository | same code, images in ECR |
| Helm chart | rendered from `travelmemory-eks-devsecops-gitops/devops/helm/travelmemory` | same chart, via Argo CD |
| Database | a MongoDB pod (`mongo.yaml`, the image `docker-compose.yml` uses) | Amazon DocumentDB |
| `MONGO_URI` secret | a plain Kubernetes Secret with the same name | synced from Secrets Manager by the Secrets Store CSI driver |
| DocDB CA bundle ConfigMap | empty (local MongoDB has no TLS) | the AWS bundle |
| `backend-sa` ServiceAccount | no IRSA annotation | IRSA role |

The only change to the rendered chart is removing the Secrets Store CSI volume
(`patch_chart.py`): its AWS provider does not exist on kind, so the pod could never start,
and the app does not read it (it reads `MONGO_URI` from the Secret). Neither TravelMemory
repository is modified.

## Run it

Needs the dev cluster from `docs/DEMO.md` with the MCP server deployed (`make -C dev mcp-gitops`).

```bash
dev/travelmemory/deploy.sh          # build images, MongoDB, render and apply the chart
kubectl -n mcp port-forward svc/mcp-gitops-mcp-server 8080:80 &
export GITOPS_MCP_AUTH_TOKEN="$(kubectl -n mcp get secret mcp-secrets -o jsonpath='{.data.auth-token}' | base64 -d)"
export GITOPS_MCP_URL=http://localhost:8080/mcp
uv run python dev/travelmemory/check.py       # all scenarios, about 2 minutes
```

Break things by hand with `dev/travelmemory/scenario.sh <bad-image|stuck-rollout|db-outage> <start|stop>`.

## Failure modes and what the server finds

| Scenario | What happens to users | What the MCP server reports |
|---|---|---|
| `bad-image` | nothing yet: old pods keep serving | namespace degraded; new backend pod `ErrImagePull`; deployment asks for `travelmemory-backend:does-not-exist`; events name that image; rollout stuck at 1/2 |
| `stuck-rollout` | nothing yet: old pods keep serving | new pod running but never ready; its log says `localhost:4000` while the old pods say `3000`; probe events show the probe checks `:3000`; rollout stuck |
| `db-outage` | before the fix: reads hang, saves answer `HTTP 200 SOMETHING WENT WRONG`. After: requests are refused at once (no ready backend), or get `503` within 5 s | before: `attention`, `mongo` scaled to zero, backend still Ready. After: `degraded`, backend 0/2 ready and `mongo` scaled to zero: the whole chain |

`check.py` asserts each of these, then repairs the app and checks it is healthy again.
Against the original TravelMemory, two consecutive full runs passed 7/7 stages (33 checks each).
After the TravelMemory fix below, two more consecutive runs passed 7/7 (34 checks each, the
database outage now expects the backend to be taken out of service).

## Found while testing

In gitops-mcp-server (fixed): the namespace health summary only counted unhealthy pods, so with
the database scaled to zero it said **healthy**. It now checks deployments too (#53).

In TravelMemory:

1. **Database errors looked like success** (fixed and merged:
   [travelmemory-eks-devsecops#1](https://github.com/HarjotSingh2k19/travelmemory-eks-devsecops/pull/1)).
   The trip controllers answered `HTTP 200` with `SOMETHING WENT WRONG` and logged only `ERROR`;
   reads hung because queries waited for a reconnection. Now: `503` when the database is
   unavailable, `500` for other server errors, `400` for invalid input, `404` for a missing trip,
   the cause is logged, and queries fail within 5 s.
2. **The health check did not cover the database** (fixed: new `/api/ready`, and the chart's
   readiness probe uses it:
   [travelmemory-eks-devsecops-gitops#1](https://github.com/HarjotSingh2k19/travelmemory-eks-devsecops-gitops/pull/1),
   left open on purpose until an image with `/api/ready` is deployed). Liveness stays on
   `/api/hello` on purpose: restarting pods cannot fix a database outage.
   Verified here: during an outage the backend went not-ready in about 30 s with no restarts and
   recovered by itself about 20 s after the database returned.
   **Deploy order:** the image containing `/api/ready` must be rolled out before the probe change,
   otherwise every backend pod fails readiness.
3. **Correction to an earlier note:** the frontend's `/api` proxy works. The frontend requests
   `/api/api/trip` (`baseUrl` is `/api` and the calls add `/api/trip`); nginx strips one `/api`
   and the backend answers. I had tested `/api/trip`, which is not what the app sends.
   **Open question (not testable locally):** on EKS the Ingress sends every `/api...` path straight
   to the backend, which answers `404` for `/api/api/trip`. If browsers hit that rule, the home
   page cannot load trips there. Worth checking on the next EKS run.
4. **No resource requests and 1-second probe timeouts** (not changed). On this busy laptop the
   frontend pods were restarted by their liveness probe (4 and 2 times) during the tests.
5. **The Argo CD Application deploys into `default`** (not changed).
