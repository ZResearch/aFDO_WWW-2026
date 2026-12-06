# Configuration of the reported evaluation run

* Code: release tag `v1.0-www2027` (see `EVAL_COMMIT`). Its agent code is identical to
  development commit `1ff917a`. The commit hashes in this file and in result file names
  refer to the development history, which is not published; they label the runs.
* Date: 2026-11-16, 11:27 UTC. One warm-up query ("What is a knowledge graph?") was sent first and is not logged.
* LLM: `deepseek-ai/DeepSeek-V4.1-Flash` (primary) via an OpenAI-compatible gateway;
  fallback `llama3.3:70b`. `LLM_UNIQUE_REQUESTS=1`, because the gateway replays
  identical requests from a cache.
* Embeddings: `all-MiniLM-L6-v2` (registry, CPU).
* Fresh registry state (all reputations at the 0.8 prior); queries run sequentially;
  failover runs last, with stopped agents left down.
* Failover runs F1–F3: 2026-11-16, after a restart of the system (fresh reputations),
  same agent code; evaluation script extended to stop the LLM service that wrote the
  summary and restart it after each run (`stop_operation` in `eval/queries.json`).
  The earlier failover runs, which stopped connectors without a substitute, are in
  `failover_no_substitute_1ff917a.jsonl` (+ `judgements_failover_no_substitute_1ff917a.csv`: 0/0/3).
* Judgements: `judgements.csv`, assigned blind by a separate LLM reviewer (Claude Opus 5.5)
  that saw only queries, answers and the criteria; not yet checked by the authors (correct / partial / failed, criteria in `eval/summarize.py`).

## Earlier runs (kept for transparency)

| File | Commit | What changed afterwards |
|---|---|---|
| `run1_before_fixes.jsonl` | before `73e5185` | Wikipedia title resolution and Open Library author queries fixed |
| `run2_ea2b675.jsonl` (+ `judgements_run2_ea2b675.csv`: 13/7/5) | `ea2b675` | routing: topic-independent intent descriptions and concise aFDO records (`5141879`), tuned on `eval/routing_dev/` (not on the evaluation queries) |
| `run3_5141879.jsonl` | `5141879` | all 25 queries routed as intended; answer-quality fixes (`3af518d`): Wikipedia topic extraction, arXiv keyword precision, Open Library ranking, Fact Checker evidence sources |
| `run4_3af518d.jsonl` | `3af518d` | the arXiv API throttled the agent (HTTP 429); rate limiting and retries, related-paper search by arXiv category, PDF title extraction, Open Library merge (`1ff917a`) |

LLM latency differs between days: on 2026-11-16 the gateway was about twice as slow as
on 2026-11-15 for unchanged calls (median `summarize` 10.4 s vs 5.6 s), so end-to-end
times are not comparable across runs.

`demo_runs/`: logged runs of `scripts/failover_demo.py` and of the live Crossref
registration used as examples in the paper.
