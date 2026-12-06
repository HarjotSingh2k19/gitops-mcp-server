"""Make the rendered TravelMemory chart runnable without AWS, changing as little as possible.

Reads `helm template` output on stdin, writes manifests on stdout. Exactly one change:
the backend's Secrets Store CSI volume (and its mount) is removed. On EKS that volume makes
the AWS provider sync Secrets Manager into the `docdb-mongo-uri-k8s` Secret; the app itself
reads MONGO_URI from that Secret, which the local setup creates directly. The CSI driver and
its AWS provider do not exist on kind, so without this the pod could never start.

Everything else (Deployments, Services, probes, the ServiceAccount reference, the CA
ConfigMap mount, the Ingress) is applied exactly as rendered.
"""

from __future__ import annotations

import sys

import yaml

CSI_VOLUME = "secrets-store"


def patch(doc: dict) -> dict:
    if doc.get("kind") != "Deployment":
        return doc
    spec = doc["spec"]["template"]["spec"]
    volumes = spec.get("volumes") or []
    if not any(v.get("csi") for v in volumes):
        return doc
    spec["volumes"] = [v for v in volumes if v.get("name") != CSI_VOLUME]
    for container in spec["containers"]:
        mounts = container.get("volumeMounts") or []
        container["volumeMounts"] = [m for m in mounts if m.get("name") != CSI_VOLUME]
    print(f"patched: removed CSI volume from Deployment/{doc['metadata']['name']}", file=sys.stderr)
    return doc


def main() -> None:
    docs = [d for d in yaml.safe_load_all(sys.stdin) if d]
    yaml.safe_dump_all([patch(d) for d in docs], sys.stdout, sort_keys=False)


if __name__ == "__main__":
    main()
