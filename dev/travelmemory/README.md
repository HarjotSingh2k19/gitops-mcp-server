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
| `db-outage` | reading trips hangs with no response; saving answers `HTTP 200 SOMETHING WENT WRONG` | namespace status `attention`, `mongo` scaled to zero; backend pods still Ready, which is the trap: their health check never touches the database |

`check.py` asserts each of these, then repairs the app and checks it is healthy again.
Two consecutive full runs passed 7/7 stages (33 checks each).

## Found while testing

In gitops-mcp-server (fixed): the namespace health summary only counted unhealthy pods, so with
the database scaled to zero it said **healthy**. It now checks deployments too (#53).

In TravelMemory (not changed, for you to decide):

1. **Database errors look like success.** The trip controllers answer `HTTP 200` with
   `SOMETHING WENT WRONG` and log only `ERROR` (or nothing, for reads), so neither monitoring
   nor logs show what failed. Reads hang instead of failing, because no query timeout is set.
2. **The health check does not cover the database.** `/api/hello` answers even when MongoDB is
   gone, so Kubernetes and the ALB keep sending traffic to a backend that cannot work.
3. **The frontend's `/api` proxy cannot work.** `nginx.conf` strips `/api` before forwarding,
   but the backend serves `/api/trip`, so requests through the frontend get 404. On EKS the ALB
   sends `/api` straight to the backend, which hides this; the docker-compose setup is affected.
4. **No resource requests and 1-second probe timeouts.** On a busy node the probes failed at the
   same moment across several pods. On a loaded production node that becomes restarts.
5. **The Argo CD Application deploys into `default`.** A dedicated namespace makes RBAC scoping
   (including this server's) cleaner.
