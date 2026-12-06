#!/usr/bin/env python3
"""
Aggregate eval/results/results.jsonl and the manual judgements in
eval/results/judgements.csv into one table (Markdown and LaTeX).

Judgement scale (by hand, per query):
  correct  - the answer satisfies the request from an appropriate source;
  partial  - relevant but incomplete (e.g. only one of two requested sources,
             or a summary without useful related papers);
  failed   - wrong answer, wrong source, or an error.

    python eval/summarize.py
"""

import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results" / "results.jsonl"
JUDGEMENTS = ROOT / "results" / "judgements.csv"

TYPES = [
    ("single_retrieval", "Single retrieval"),
    ("pdf_summary", "PDF summary"),
    ("summary_related", "Summary + related"),
    ("wikipedia_arxiv", "Wikipedia + arXiv"),
    ("book_lookup", "Book lookup"),
    ("failover", "Failover runs"),
]


def load():
    rows = [json.loads(line) for line in RESULTS.read_text().splitlines() if line.strip()]
    judged = {}
    if JUDGEMENTS.exists():
        with JUDGEMENTS.open() as f:
            for r in csv.DictReader(f):
                judged[r["id"]] = r["judgement"].strip()
    return rows, judged


def aggregate(rows, judged):
    groups = defaultdict(list)
    for r in rows:
        groups[r["type"]].append(r)
    table = []
    for key, label in TYPES:
        g = groups.get(key, [])
        if not g:
            continue
        verdicts = [judged.get(r["id"], "?") for r in g]
        table.append({
            "label": label,
            "n": len(g),
            "correct": verdicts.count("correct"),
            "partial": verdicts.count("partial"),
            "failed": verdicts.count("failed"),
            "unjudged": sum(v not in ("correct", "partial", "failed") for v in verdicts),
            "e2e_median_s": statistics.median(r["e2e_s"] for r in g),
            "lookup_median_ms": statistics.median(r["registry_lookup_ms"] for r in g),
            "delegations_mean": statistics.mean(r["delegations"] for r in g),
            "max_depth": max(r["max_depth"] for r in g),
            "failovers": sum(r["failovers"] for r in g),
        })
    return table


def main():
    rows, judged = load()
    table = aggregate(rows, judged)
    print("| Type | n | C/P/F | E2E median (s) | Registry lookup median (ms) | Delegations (mean) | Max depth | Failovers |")
    print("|---|---|---|---|---|---|---|---|")
    for t in table:
        print(f"| {t['label']} | {t['n']} | {t['correct']}/{t['partial']}/{t['failed']}"
              + (f" ({t['unjudged']} unjudged)" if t["unjudged"] else "")
              + f" | {t['e2e_median_s']:.1f} | {t['lookup_median_ms']:.0f} | {t['delegations_mean']:.1f}"
              f" | {t['max_depth']} | {t['failovers']} |")
    print("\n% LaTeX rows")
    for t in table:
        print(f"{t['label']} & {t['n']} & {t['correct']}/{t['partial']}/{t['failed']} & "
              f"{t['e2e_median_s']:.1f} & {t['lookup_median_ms']:.0f} & {t['delegations_mean']:.1f} & "
              f"{t['max_depth']} & {t['failovers']} \\\\")


if __name__ == "__main__":
    main()
