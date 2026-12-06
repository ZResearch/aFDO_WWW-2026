#!/usr/bin/env python3
"""Offline routing check: rank the query-handling aFDOs for each dev intent with the
registry's formula (alpha*s + beta*r - gamma*c/c_max, s = max(agent, operation similarity))
using the descriptions currently registered, with every reputation at the 0.8 prior.

    python eval/routing_dev/score_routing.py [intents.json]   # system must be running
"""
import json
import sys
from pathlib import Path

import httpx
from sentence_transformers import SentenceTransformer

HERE = Path(__file__).resolve().parent
ALPHA, BETA, GAMMA, PRIOR = 0.6, 0.3, 0.1, 0.8


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "dev_intents.json"
    dev = json.loads(path.read_text())
    rows = httpx.post("http://localhost:8000/doip/discover/by_operation_query", timeout=60, json={
        "query": "x", "top_k": 50, "min_score": -1, "operation": "receive_query"}).json()["data"]
    all_costs = httpx.post("http://localhost:8000/doip/discover/by_operation_query", timeout=60, json={
        "query": "x", "top_k": 50, "min_score": -1}).json()["data"]
    c_max = max(r["cost"] for r in all_costs) or 1.0
    model = SentenceTransformer("all-MiniLM-L6-v2")
    emb = lambda t: model.encode(t, normalize_embeddings=True)
    agents = [(r["agent_name"], emb(r["agent_description"]),
               emb(r["agent_fdo"]["self_description"]["capabilities"]["receive_query"]["description"]),
               r["cost"]) for r in rows]
    correct = 0
    for d in dev:
        q = emb(d["intent"])
        ranked = sorted(((ALPHA * max(float(q @ a), float(q @ o)) + BETA * PRIOR - GAMMA * c / c_max, n)
                         for n, a, o, c in agents), reverse=True)
        ok = ranked[0][1].startswith(d["expect"])
        correct += ok
        print(f"{'OK ' if ok else 'BAD'} want {d['expect'][:14]:14} got {ranked[0][1][:16]:16} "
              f"margin {ranked[0][0] - ranked[1][0]:+.3f} | {d['intent']}")
    print(f"\n{correct}/{len(dev)} routed to the expected aFDO")


if __name__ == "__main__":
    main()
