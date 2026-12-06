#!/usr/bin/env bash
# Break and repair TravelMemory on the local cluster, one failure mode at a time.
#
#   dev/travelmemory/scenario.sh bad-image     start|stop
#   dev/travelmemory/scenario.sh stuck-rollout start|stop
#   dev/travelmemory/scenario.sh db-outage     start|stop
#
# These mirror the failure modes rehearsed on EKS:
#   bad-image      the backend is updated to an image tag that does not exist
#   stuck-rollout  the new backend starts but listens on the wrong port, so its probes fail
#                  and the rollout never finishes (old pods keep serving)
#   db-outage      the database goes away; backend pods stay "Ready" because their health
#                  check does not touch the database, but every request that needs it fails
set -euo pipefail
NS=travelmemory
GOOD_IMAGE=travelmemory-backend:local

case "${1:-} ${2:-}" in
  "bad-image start")
    kubectl -n "$NS" set image deploy/backend backend=travelmemory-backend:does-not-exist
    ;;
  "stuck-rollout start")
    kubectl -n "$NS" set env deploy/backend PORT=4000
    ;;
  "bad-image stop" | "stuck-rollout stop")
    kubectl -n "$NS" set image deploy/backend backend="$GOOD_IMAGE" >/dev/null
    kubectl -n "$NS" set env deploy/backend PORT=3000 >/dev/null
    kubectl -n "$NS" rollout status deploy/backend --timeout=180s
    ;;
  "db-outage start")
    kubectl -n "$NS" scale deploy/mongo --replicas=0
    ;;
  "db-outage stop")
    kubectl -n "$NS" scale deploy/mongo --replicas=1
    kubectl -n "$NS" rollout status deploy/mongo --timeout=180s
    ;;
  *)
    echo "usage: $0 bad-image|stuck-rollout|db-outage start|stop" >&2
    exit 2
    ;;
esac
