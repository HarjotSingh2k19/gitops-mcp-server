#!/usr/bin/env bash
# Start or stop a stuck rollout on demo/healthy: a new image that cannot be pulled, so the
# new pod never becomes ready while the old pods keep serving.
#   ./scenario-stuck-rollout.sh start
#   ./scenario-stuck-rollout.sh stop
set -euo pipefail
case "${1:-}" in
  start)
    kubectl -n demo set image deploy/healthy web=nginx:does-not-exist
    echo "rollout started; the new pod will sit in ErrImagePull/ImagePullBackOff"
    ;;
  stop)
    kubectl -n demo rollout undo deploy/healthy
    kubectl -n demo rollout status deploy/healthy --timeout=120s
    ;;
  *)
    echo "usage: $0 start|stop" >&2
    exit 2
    ;;
esac
