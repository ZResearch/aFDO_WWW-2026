#!/usr/bin/env python3
"""
Run the five demo scenarios against a running system and print, for each,
the answer and the delegation table.

    ./start_system.sh
    python run_demo.py                 # all scenarios
    python run_demo.py --only 3        # one scenario
"""

import argparse
import time

import httpx

from scripts.view_trace import format_hops

CHAT_UI = "http://localhost:8001"

SCENARIOS = [
    ("Single retrieval", "Find recent papers on graph neural networks"),
    ("PDF summary", "Summarise https://arxiv.org/pdf/1706.03762"),
    ("Summary + related papers", "Summarise https://arxiv.org/pdf/1706.03762 and find related papers"),
    ("Wikipedia + arXiv", "What is retrieval-augmented generation and what does recent research say about it?"),
    ("Book lookup", "Find the book Thinking, Fast and Slow"),
]


def run(name: str, query: str) -> None:
    print("=" * 100)
    print(f"{name}: {query}")
    print("=" * 100)
    start = time.time()
    response = httpx.post(f"{CHAT_UI}/doip/extend/receive_user_input",
                          json={"protocol_version": "2.0", "authentication": {"caller_pid": "demo-runner"},
                                "parameters": {"message": query}},
                          timeout=300)
    elapsed = time.time() - start
    if response.status_code != 200:
        print(f"FAILED after {elapsed:.1f}s: HTTP {response.status_code} {response.text[:300]}")
        return
    data = response.json().get("data", {})
    answer = data.get("response") or data.get("summary") or data.get("answer") or str(data)[:300]
    print(str(answer)[:700])
    print(f"\n({elapsed:.1f}s)")
    print("\n".join(format_hops(data.get("_hops", []))))
    print()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", type=int, help="scenario number (1-5)")
    args = parser.parse_args()
    for i, (name, query) in enumerate(SCENARIOS, 1):
        if args.only is None or args.only == i:
            run(name, query)


if __name__ == "__main__":
    main()
