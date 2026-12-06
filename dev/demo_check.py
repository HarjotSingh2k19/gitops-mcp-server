"""Drive a running gitops-mcp-server like an AI assistant would, and check the diagnosis.

It follows the incident_triage prompt: overview, logs, deployment, Argo CD, metrics.
Each step asserts what a correct diagnosis of the demo workloads looks like, so this is
both a narrated demo and an end-to-end regression test against a live cluster.

    export GITOPS_MCP_AUTH_TOKEN=...            # the bearer token
    export GITOPS_MCP_URL=http://localhost:8080/mcp
    uv run python dev/demo_check.py [--expect-stuck-rollout] [--expect-spike]

Exit status is 1 when any check fails.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

results: list[tuple[bool, str]] = []


def check(ok: bool, message: str) -> None:
    results.append((ok, message))
    print(f"  {'PASS' if ok else 'FAIL'}  {message}")


def step(title: str) -> None:
    print(f"\n== {title}")


async def call(session: ClientSession, tool: str, args: dict):
    result = await session.call_tool(tool, args)
    if result.is_error:
        return None, result.content[0].text
    return result.structured_content, None


async def run(url: str, token: str, expect_stuck: bool, expect_spike: bool) -> None:
    client = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    async with client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                await scenario(session, expect_stuck, expect_spike)


async def scenario(session: ClientSession, expect_stuck: bool, expect_spike: bool) -> None:
    step("1. Overview: what is unhealthy in 'demo'?")
    raw = await session.read_resource("gitops://health/demo")
    health = json.loads(raw.contents[0].text)
    unhealthy = {p["name"].rsplit("-", 2)[0]: p["status"] for p in health["pods"]["unhealthy"]}
    print(f"  status={health['status']} unhealthy={unhealthy}")
    check(health["status"] == "degraded", "namespace is reported as degraded")
    check("crashloop" in unhealthy, "the crashing pod is listed")
    check("badimage" in unhealthy, "the bad-image pod is listed")

    step("2. Logs: why does 'crashloop' crash?")
    pods, _ = await call(session, "list_pods", {"namespace": "demo"})
    crash_pod = next(p["name"] for p in pods["pods"] if p["name"].startswith("crashloop"))
    logs, error = await call(
        session, "get_pod_logs", {"namespace": "demo", "pod": crash_pod, "previous": True}
    )
    if logs is None or "cannot connect" not in logs["logs"]:
        logs, error = await call(session, "get_pod_logs", {"namespace": "demo", "pod": crash_pod})
    text = (logs or {}).get("logs", error or "")
    print(f"  log line: {text.strip().splitlines()[-1] if text.strip() else '(none)'}")
    check("cannot connect to database" in text, "the log shows the database connection failure")

    step("3. Deployment: why is 'badimage' not running?")
    dep, _ = await call(session, "describe_deployment", {"namespace": "demo", "name": "badimage"})
    reasons = " ".join(e["reason"] for e in dep["recent_events"])
    print(f"  findings: {dep['findings']}")
    check(dep["ready_replicas"] == 0, "no replicas are ready")
    check(
        any("not available" in f.lower() or "ready" in f.lower() for f in dep["findings"]),
        "findings explain the deployment is not ready",
    )
    check("Failed" in reasons or "BackOff" in reasons, "events show the image pull failure")

    step("4. Healthy workload stays quiet")
    dep, _ = await call(session, "describe_deployment", {"namespace": "demo", "name": "healthy"})
    if expect_stuck:
        print(f"  findings: {dep['findings']}")
        check(any("stuck" in f.lower() for f in dep["findings"]), "the stuck rollout is detected")
        check(
            dep["ready_replicas"] == dep["desired_replicas"],
            "old pods keep serving during the stuck rollout",
        )
    else:
        check(dep["findings"] == [], "no findings for the healthy deployment")

    step("5. Argo CD: is the GitOps app in sync?")
    apps, _ = await call(session, "list_applications", {})
    names = [a["name"] for a in apps["applications"]]
    print(f"  visible applications: {names}; need attention: {apps['attention']}")
    check("guestbook" in names, "an allowed application is visible")
    check(apps["hidden_by_policy"] >= 1, "applications outside the allowlist are hidden")

    step("6. Metrics: anything unusual?")
    flags, error = await call(
        session,
        "get_anomaly_flags",
        {"namespace": "demo", "baseline_minutes": 10, "recent_minutes": 2},
    )
    if flags is None:
        check(False, f"anomaly query worked ({error})")
    else:
        found = [
            (a["pod"].rsplit("-", 2)[0], a["signal"], a["direction"]) for a in flags["anomalies"]
        ]
        print(f"  anomalies: {found}; notes: {flags['notes']}")
        if expect_spike:
            print("  (the spike must be 2 to 4 minutes old; a longer one joins the baseline)")
            check(
                any(
                    name == "spiky" and signal == "cpu_cores" and d == "above"
                    for name, signal, d in found
                ),
                "the CPU spike on 'spiky' is flagged",
            )
            check(
                all(name == "spiky" for name, _, _ in found),
                "no other pod is flagged (no false positives)",
            )
        else:
            check(True, "anomaly tool answered")

    step("7. Guardrails: what the AI must not be able to do")
    _, denied = await call(session, "list_pods", {"namespace": "kube-system"})
    print(f"  kube-system -> {denied}")
    check(denied is not None and "not allowed" in denied, "an unlisted namespace is refused")
    tools = [t.name for t in (await session.list_tools()).tools]
    check("scale_deployment" not in tools, "write tools are not offered while writes are off")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--url", default=os.environ.get("GITOPS_MCP_URL", "http://localhost:8080/mcp")
    )
    parser.add_argument("--expect-stuck-rollout", action="store_true")
    parser.add_argument("--expect-spike", action="store_true")
    args = parser.parse_args()
    token = os.environ.get("GITOPS_MCP_AUTH_TOKEN")
    if not token:
        print("set GITOPS_MCP_AUTH_TOKEN to the server's bearer token", file=sys.stderr)
        return 2
    anyio.run(run, args.url, token, args.expect_stuck_rollout, args.expect_spike)
    failed = [m for ok, m in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
