"""
Failover demo: stop the top-ranked provider of a capability, then send a
request and show that the next candidate takes over and that the stopped
agent's reputation drops.

Usage (system started with ./start_system.sh):
    python scripts/failover_demo.py
    python scripts/failover_demo.py --capability "Summarize a long text, such as a scientific paper, into a short summary" \
        --query "Summarise https://arxiv.org/pdf/1706.03762"
    python scripts/failover_demo.py --no-kill      # baseline run, nothing is stopped

Steps:
 1. ask the registry who is the best-ranked provider for the capability;
 2. record that agent's reputation;
 3. stop its process (the registry still lists it until its heartbeat times out);
 4. send the query to the Chat UI;
 5. print the delegation hops (failed attempt -> failover -> success) and the
    reputation before/after.
"""

import argparse
import os
import signal
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))
from scripts.view_trace import format_hops  # noqa: E402

REGISTRY = os.getenv("REGISTRY_URL", "http://localhost:8000")
CHAT_UI = os.getenv("CHAT_UI_URL", "http://localhost:8001")
PAPER_ANALYZER_PID = "21.T11148/afdo-paper-analyzer"

# Must match the capability_query of step2_summarise in agents/paper_analyzer/policy.json
DEFAULT_CAPABILITY = "Summarize a long text, such as a scientific paper, into a short summary"
DEFAULT_QUERY = "Summarise the paper at https://arxiv.org/pdf/1706.03762"


def reputation(pid: str) -> dict:
    r = httpx.get(f"{REGISTRY}/reputation/{pid}", timeout=10)
    r.raise_for_status()
    return r.json().get("data", {})


def ranked_providers(capability: str, operation: str):
    """Rank providers exactly as the Paper Analyzer's summarise step does:
    same capability query, same operation filter and the same threshold tau."""
    tau = float(os.getenv("AFDO_TAU", "0.2"))
    r = httpx.post(f"{REGISTRY}/doip/discover/by_operation_query",
                   json={"query": capability, "top_k": 5, "min_score": tau, "operation": operation},
                   timeout=60)
    r.raise_for_status()
    results = r.json().get("data", [])
    providers = []
    for res in results:
        caps = ((res.get("agent_fdo") or {}).get("self_description") or {}).get("capabilities") or {}
        if operation in caps:
            providers.append(res)
    return providers


def find_process_by_port(port: int):
    """PID of the local process listening on `port` (Linux /proc scan)."""
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as f:
                next(f)
                for line in f:
                    parts = line.split()
                    local, state, inode = parts[1], parts[3], parts[9]
                    if state == "0A" and int(local.split(":")[1], 16) == port:  # LISTEN
                        inodes.add(inode)
        except OSError:
            continue
    for pid_dir in Path("/proc").iterdir():
        if not pid_dir.name.isdigit():
            continue
        try:
            for fd in (pid_dir / "fd").iterdir():
                target = os.readlink(fd)
                if target.startswith("socket:[") and target[8:-1] in inodes:
                    return int(pid_dir.name)
        except OSError:
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--capability", default=DEFAULT_CAPABILITY)
    parser.add_argument("--operation", default="summarize")
    parser.add_argument("--query", default=DEFAULT_QUERY)
    parser.add_argument("--no-kill", action="store_true", help="do not stop any agent (baseline)")
    parser.add_argument("--via", choices=["analyzer", "chat"], default="analyzer",
                        help="send the request directly to the Paper Analyzer (default; its summarise step "
                             "always reaches the stopped agent) or through the Chat UI, whose first-hop "
                             "routing may pick a different aFDO")
    args = parser.parse_args()

    providers = ranked_providers(args.capability, args.operation)
    if not providers:
        sys.exit(f"No provider of '{args.operation}' found in the registry")
    print("Ranked providers of", args.operation)
    for p in providers:
        print(f"  {p['agent_name']:<28} score {p['combined_score']:.3f} "
              f"(sim {p['semantic_similarity']:.3f}, rep {p['reputation']:.3f}, cost {p['cost_normalized']:.3f})")

    victim = providers[0]
    before = reputation(victim["agent_pid"])
    print(f"\nTop-ranked provider: {victim['agent_name']} ({victim['agent_pid']}), reputation {before.get('score'):.3f}")

    if not args.no_kill:
        port = ((victim.get("agent_fdo") or {}).get("kernel_attributes") or {}).get("port")
        pid = find_process_by_port(int(port)) if port else None
        if not pid:
            sys.exit(f"Could not find the process of {victim['agent_name']} (port {port})")
        os.kill(pid, signal.SIGTERM)
        time.sleep(1.0)
        print(f"Stopped {victim['agent_name']} (process {pid}, port {port}); the registry still lists it as active.")

    print(f"\nQuery: {args.query}")
    start = time.time()
    if args.via == "chat":
        target, operation = CHAT_UI, "receive_user_input"
    else:
        rec = httpx.get(f"{REGISTRY}/doip/read/fdo/{PAPER_ANALYZER_PID}", timeout=10).json().get("data", {})
        target = f"http://localhost:{(rec.get('kernel_attributes') or {}).get('port')}"
        operation = "receive_query"
    print(f"Sent to: {'Chat UI' if args.via == 'chat' else 'Paper Analyzer'}")
    r = httpx.post(f"{target}/doip/extend/{operation}",
                   json={"protocol_version": "2.0", "authentication": {"caller_pid": "failover-demo"},
                         "parameters": {"message": args.query, "query": args.query}},
                   timeout=300)
    elapsed = time.time() - start
    r.raise_for_status()
    data = r.json().get("data", {})
    print(f"Answered in {elapsed:.1f} s\n")
    print("\n".join(format_hops(data.get("_hops", []))))

    after = reputation(victim["agent_pid"])
    if not any(h.get("to_pid") == victim["agent_pid"] for h in data.get("_hops", [])):
        print(f"\nNote: {victim['agent_name']} was not called in this run (the request was routed elsewhere), "
              "so no failover happened. Use --via analyzer.")
    print(f"\nReputation of {victim['agent_name']}: {before.get('score'):.3f} -> {after.get('score'):.3f} "
          f"(failed operations: {after.get('failed_operations', 0)})")
    answer = data.get("response") or data.get("summary") or ""
    print("\nAnswer (first 400 chars):\n" + str(answer)[:400])


if __name__ == "__main__":
    main()
