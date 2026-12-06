"""End-to-end test of gitops-mcp-server against the real TravelMemory app.

For each failure mode it breaks TravelMemory (dev/travelmemory/scenario.sh), asks the MCP
server what is wrong the way an assistant would, checks that the answer identifies the
cause, then repairs the app. A check that does not pass yet is retried for a while, because
a cluster takes time to settle.

    export GITOPS_MCP_AUTH_TOKEN=...                  # the server's bearer token
    export GITOPS_MCP_URL=http://localhost:8080/mcp
    uv run python dev/travelmemory/check.py           # all scenarios
    uv run python dev/travelmemory/check.py db-outage # one scenario

Exit status is 1 when any check fails.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

NS = "travelmemory"
SCENARIO = Path(__file__).resolve().parent / "scenario.sh"
SETTLE_SECONDS = 150


class Mcp:
    """The tool calls an assistant would make, against a live server."""

    def __init__(self, session: ClientSession) -> None:
        self.s = session

    async def tool(self, name: str, args: dict):
        result = await self.s.call_tool(name, args)
        if result.is_error:
            raise RuntimeError(result.content[0].text)
        return result.structured_content

    async def health(self) -> dict:
        raw = await self.s.read_resource(f"gitops://health/{NS}")
        return json.loads(raw.contents[0].text)

    async def deployment(self, name: str) -> dict:
        return await self.tool("describe_deployment", {"namespace": NS, "name": name})

    async def pods(self, prefix: str) -> list[dict]:
        data = await self.tool("list_pods", {"namespace": NS})
        return [p for p in data["pods"] if p["name"].startswith(prefix + "-")]

    async def logs(self, pod: str) -> str:
        data = await self.tool("get_pod_logs", {"namespace": NS, "pod": pod, "tail_lines": 50})
        return data["logs"]


# Each check returns a list of (passed, description) pairs.


async def healthy(m: Mcp):
    h = await m.health()
    backend = await m.deployment("backend")
    logs = [await m.logs(p["name"]) for p in await m.pods("backend")]
    return [
        (h["status"] == "healthy", f"namespace summary is healthy (got {h['status']})"),
        (h["deployments"]["scaled_to_zero"] == [], "no deployment is scaled to zero"),
        (backend["ready_replicas"] == backend["desired_replicas"] == 2, "backend has 2/2 ready"),
        (any("localhost:3000" in text for text in logs), "backend logs show it serving on 3000"),
    ]


async def bad_image(m: Mcp):
    h = await m.health()
    backend = await m.deployment("backend")
    pods = await m.pods("backend")
    events = " ".join(e["message"] for e in backend["recent_events"])
    return [
        (h["status"] == "degraded", f"namespace summary is degraded (got {h['status']})"),
        (
            any(p["status"] in ("ErrImagePull", "ImagePullBackOff") for p in pods),
            "a new backend pod cannot pull its image",
        ),
        (
            backend["containers"][0]["image"].endswith(":does-not-exist"),
            "the deployment now asks for the missing tag",
        ),
        ("does-not-exist" in events, "events name the image that failed"),
        (any("stuck" in f.lower() for f in backend["findings"]), "findings call the rollout stuck"),
        (backend["ready_replicas"] == 2, "the old pods keep serving (2 ready)"),
    ]


async def stuck_rollout(m: Mcp):
    h = await m.health()
    backend = await m.deployment("backend")
    pods = await m.pods("backend")
    unready = [p for p in pods if p["ready"] != "1/1"]
    ready = [p for p in pods if p["ready"] == "1/1"]
    new_logs = " ".join([await m.logs(p["name"]) for p in unready])
    old_logs = " ".join([await m.logs(p["name"]) for p in ready])
    events = " ".join(e["message"] for e in backend["recent_events"])
    return [
        (h["status"] == "degraded", f"namespace summary is degraded (got {h['status']})"),
        (len(unready) >= 1, "a new backend pod runs but is not ready"),
        ("localhost:4000" in new_logs, "its log says it listens on 4000"),
        ("localhost:3000" in old_logs, "the old pods' logs say 3000"),
        (":3000" in events, "probe events show the probe checks port 3000"),
        (any("stuck" in f.lower() for f in backend["findings"]), "findings call the rollout stuck"),
        (len(ready) == 2, "the old pods keep serving (2 ready)"),
    ]


async def db_outage(m: Mcp):
    # Expects TravelMemory with the readiness fix (backend readiness checks the database).
    # Without it the backend stays Ready and the namespace only reaches "attention".
    h = await m.health()
    mongo = await m.deployment("mongo")
    backend = await m.deployment("backend")
    return [
        (h["status"] == "degraded", f"namespace summary is degraded (got {h['status']})"),
        (
            h["deployments"]["scaled_to_zero"] == ["mongo"],
            "the database is named as scaled to zero",
        ),
        (
            any("zero" in f for f in mongo["findings"]),
            "describe_deployment mongo says zero replicas",
        ),
        (backend["ready_replicas"] == 0, "backend pods are taken out of service (0 ready)"),
        (
            {"name": "backend", "ready": 0, "desired": 2} in h["deployments"]["not_ready"],
            "the summary names the backend as short of ready replicas",
        ),
    ]


SCENARIOS = {
    "bad-image": bad_image,
    "stuck-rollout": stuck_rollout,
    "db-outage": db_outage,
}


def run_scenario(name: str, action: str) -> None:
    subprocess.run([str(SCENARIO), name, action], check=True, capture_output=True, text=True)


async def settle(m: Mcp, check, label: str) -> bool:
    """Retry `check` until every item passes or time runs out; print the final result."""
    deadline = time.monotonic() + SETTLE_SECONDS
    while True:
        try:
            results = await check(m)
        except RuntimeError as exc:  # e.g. a pod disappeared between two calls
            results = [(False, f"tool call failed: {str(exc)[:120]}")]
        if all(ok for ok, _ in results) or time.monotonic() > deadline:
            break
        await anyio.sleep(10)
    print(f"\n== {label}")
    for ok, text in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {text}")
    return all(ok for ok, _ in results)


async def main(selected: list[str], url: str, token: str) -> int:
    passed: list[bool] = []
    client = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    async with client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                m = Mcp(session)
                passed.append(await settle(m, healthy, "baseline: TravelMemory is healthy"))
                for name in selected:
                    run_scenario(name, "start")
                    try:
                        passed.append(await settle(m, SCENARIOS[name], f"{name}: diagnosis"))
                    finally:
                        run_scenario(name, "stop")
                    passed.append(await settle(m, healthy, f"{name}: recovered after repair"))
    print(f"\n{sum(passed)}/{len(passed)} stages passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    names = sys.argv[1:] or list(SCENARIOS)
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        sys.exit(f"unknown scenario(s): {unknown}; choose from {list(SCENARIOS)}")
    token = os.environ.get("GITOPS_MCP_AUTH_TOKEN")
    if not token:
        sys.exit("set GITOPS_MCP_AUTH_TOKEN to the server's bearer token")
    url = os.environ.get("GITOPS_MCP_URL", "http://localhost:8080/mcp")
    sys.exit(anyio.run(main, names, url, token))
