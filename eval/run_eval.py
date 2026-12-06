#!/usr/bin/env python3
"""
Run the evaluation query set against a running system and log, per query:
end-to-end time, registry lookup time, number of delegations, maximum depth,
failovers, the delegation table and the answer (for manual judgement).

    ./start_system.sh
    python eval/run_eval.py                       # 25 queries, then 3 failover runs
    python eval/run_eval.py --only R1,P2          # selected queries
    python eval/run_eval.py --skip-failover

Results are appended to eval/results/results.jsonl. Correctness (correct /
partial / failed) is judged by hand afterwards in eval/results/judgements.csv.

Failover runs (``failover_runs``): the query is first run normally; the aFDO
that performed ``stop_operation`` (here the LLM service that wrote the summary,
for which a second LLM service exists) is then stopped (SIGTERM), the query is
repeated, the stopped aFDO's reputation before and after is recorded, and the
aFDO is restarted so that the next run starts from the full system.

    python eval/run_eval.py --failover-only
    python eval/run_eval.py --no-substitute       # earlier variant: stop the depth-1
                                                  # answering aFDO, which has no
                                                  # alternative provider; left down
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.delegation import summarize_records  # noqa: E402
from scripts.failover_demo import find_process_by_port, reputation  # noqa: E402

CHAT_UI = "http://localhost:8001"
REGISTRY = "http://localhost:8000"
OUT = ROOT / "eval" / "results" / "results.jsonl"


def ask(query: str, timeout: float = 600) -> dict:
    start = time.time()
    try:
        r = httpx.post(f"{CHAT_UI}/doip/extend/receive_user_input",
                       json={"protocol_version": "2.0", "authentication": {"caller_pid": "eval-runner"},
                             "parameters": {"message": query}},
                       timeout=timeout)
        elapsed = time.time() - start
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code == 200:
            data = body.get("data", {}) or {}
            status = "ok"
        else:
            detail = body.get("detail", {})
            data = detail if isinstance(detail, dict) else {"error": str(detail)}
            status = f"http_{r.status_code}"
    except Exception as e:  # timeout, connection error
        elapsed = time.time() - start
        data, status = {"error": str(e)}, "exception"
    hops, lookups = data.get("_hops", []) or [], data.get("_lookups", []) or []
    answer = data.get("response") or data.get("summary") or data.get("answer")
    if answer is None:
        answer = {k: v for k, v in data.items() if not k.startswith("_")}
    return {
        "status": status,
        "e2e_s": round(elapsed, 2),
        **summarize_records(hops, lookups),
        "answer": answer,
        "hops": hops,
        "lookups": lookups,
    }


def answering_agent(hops):
    """Depth-1 delegee that delivered the answer (not the intent-classification call)."""
    for h in reversed(hops):
        if (h.get("depth") == 1 and h.get("status") == "success"
                and h.get("operation") != "analyze_query_intent"):
            return h
    return None


def performing_agent(hops, operation):
    """Last aFDO that successfully performed `operation` (any depth)."""
    for h in reversed(hops):
        if h.get("operation") == operation and h.get("status") == "success":
            return h
    return None


def restart(cmdline, cwd, port, timeout=90):
    """Start a stopped aFDO again with its original command line and wait for its port."""
    name = Path(cmdline[-1]).stem
    with open(Path(cwd) / "logs" / f"restart_{name}.log", "a") as logf:
        subprocess.Popen(cmdline, cwd=cwd, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
    end = time.time() + timeout
    while time.time() < end:
        if find_process_by_port(int(port)):
            time.sleep(5)  # re-registration and first heartbeat
            return True
        time.sleep(1)
    return False


def agent_port(pid: str):
    r = httpx.get(f"{REGISTRY}/doip/read/fdo/{pid}", timeout=10)
    r.raise_for_status()
    return (r.json().get("data", {}).get("kernel_attributes") or {}).get("port")


def log(record: dict):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("a") as f:
        f.write(json.dumps(record, default=str) + "\n")
    print(f"{record['id']:>3} {record.get('type', 'failover'):<16} {record['status']:<10} "
          f"{record['e2e_s']:>7.1f}s  lookups {record['registry_lookup_ms']:>7.1f} ms  "
          f"deleg {record['delegations']:>2}  depth {record['max_depth']}  failovers {record['failovers']}",
          flush=True)


def run_failover(item: dict):
    base = ask(item["query"])
    stop_op = item.get("stop_operation")
    victim = performing_agent(base["hops"], stop_op) if stop_op else answering_agent(base["hops"])
    rec = {"id": item["id"], "type": "failover", "query": item["query"], "baseline": {
        k: base[k] for k in ("status", "e2e_s", "delegations", "max_depth", "failovers")}}
    if not victim or not victim.get("to_pid"):
        rec.update(ask(item["query"]))
        rec["note"] = "could not identify the answering aFDO; nothing stopped"
        log(rec)
        return
    port = agent_port(victim["to_pid"])
    proc = find_process_by_port(int(port)) if port else None
    rep_before = reputation(victim["to_pid"]).get("score")
    cmdline = cwd = None
    if proc:
        cmdline = Path(f"/proc/{proc}/cmdline").read_bytes().rstrip(b"\0").decode().split("\0")
        cwd = os.readlink(f"/proc/{proc}/cwd")
        os.kill(proc, signal.SIGTERM)
        time.sleep(2)
    result = ask(item["query"])
    rep_after = reputation(victim["to_pid"]).get("score")
    takeover = answering_agent(result["hops"])
    rec.update(result)
    rec.update({
        "stopped_agent": victim.get("to"), "stopped_pid": victim["to_pid"], "stopped": bool(proc),
        "reputation_before": rep_before, "reputation_after": rep_after,
        "took_over": takeover.get("to") if takeover else None,
    })
    if stop_op:
        took = performing_agent(result["hops"], stop_op)
        rec["took_over"] = took.get("to") if took else None
        rec["stop_operation"] = stop_op
        if cmdline:
            rec["restarted"] = restart(cmdline, cwd, port)
    log(rec)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma-separated query ids")
    parser.add_argument("--skip-failover", action="store_true")
    parser.add_argument("--failover-only", action="store_true")
    parser.add_argument("--no-substitute", action="store_true",
                        help="run failover_runs_without_substitute instead of failover_runs")
    args = parser.parse_args()
    spec = json.loads((ROOT / "eval" / "queries.json").read_text())
    only = set(args.only.split(",")) if args.only else None

    if not args.failover_only:
        for item in spec["queries"]:
            if only and item["id"] not in only:
                continue
            log({"id": item["id"], "type": item["type"], "query": item["query"],
                 "llm_unique_requests": os.getenv("LLM_UNIQUE_REQUESTS", ""), **ask(item["query"])})
    if not args.skip_failover:
        runs = spec["failover_runs_without_substitute"] if args.no_substitute else spec["failover_runs"]
        for item in runs:
            if only and item["id"] not in only:
                continue
            run_failover(item)


if __name__ == "__main__":
    main()
