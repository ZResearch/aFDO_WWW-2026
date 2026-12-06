#!/usr/bin/env python3
"""Ask the running LLM Consultant for the intent description of every dev query.

    python eval/routing_dev/collect_intents.py      # system must be running
Writes eval/routing_dev/dev_intents.json.
"""
import concurrent.futures as cf
import json
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent


def intent(query):
    r = httpx.post("http://localhost:8014/doip/extend/analyze_query_intent", timeout=120, json={
        "protocol_version": "2.0", "authentication": {"caller_pid": "routing-dev"},
        "parameters": {"query": query}}).json()
    d = r.get("data", r)
    return d.get("capability_description") or d.get("data", {}).get("capability_description", "")


def main():
    queries = json.loads((HERE / "dev_queries.json").read_text())
    with cf.ThreadPoolExecutor(6) as ex:
        intents = list(ex.map(intent, [q for q, _ in queries]))
    out = [{"query": q, "expect": e, "intent": i} for (q, e), i in zip(queries, intents)]
    (HERE / "dev_intents.json").write_text(json.dumps(out, indent=1))
    for o in out:
        print(f"{o['expect'][:14]:15} {o['intent']}")


if __name__ == "__main__":
    main()
