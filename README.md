# aFDO — Autonomous FAIR Digital Objects

Every participant in this system — an LLM service, a data source such as Wikipedia,
arXiv or Open Library, a PDF parser, a coordinating agent — is wrapped as an
**autonomous FAIR Digital Object (aFDO)**: a record with a persistent identifier,
machine-readable metadata, typed operations (JSON-Schema input/output), a declarative
policy and a reputation profile.

* **Discovery is central, execution is peer-to-peer.** A registry stores the aFDO
  records and ranks candidates for a capability request; it never executes tasks.
  The selected aFDO is then called directly. The registry is a single point of
  failure for *discovery* (see Limitations).
* **Cascading delegation.** An aFDO that cannot complete a request alone, as
  decided by its policy, asks the registry for a peer and delegates to it; the peer
  may in turn discover and delegate to a third aFDO. No workflow is hard-coded.

---

## Video

https://drive.google.com/file/d/1kFaZgN-9pUoMO37wy0ZPcdbosiJMS-z7/view?usp=sharing 

The video shows the five scenarios with their delegation traces, live registration of
the Crossref agent, and failover when an agent is stopped.


## Running Demo

The live demo is available at: https://www2026.zeyd.boukhers.com/

| Path | Description |
|------|-------------|
| [`/`](https://www2026.zeyd.boukhers.com/) or [`/chat/ui`](https://www2026.zeyd.boukhers.com/chat/ui) | Chat interface |
| [`/monitor/`](https://www2026.zeyd.boukhers.com/monitor/) | Registry monitor |

> **🔑 Password:** The title of **Section 4 (line 270)** in the submitted manuscript, written entirely in **lowercase and without spaces**.
---

## Quick start

```bash
cp .env.example .env          # set LLM_API_KEY (and the fallback key, if used)
pip install -r requirements.txt
./start_system.sh             # registry + 12 aFDOs on ports 8000-8014
# open http://localhost:8001/ui (chat)  and  http://localhost:8000/monitor (registry monitor)
./stop_system.sh
```

Python 3.10–3.12 (some pinned dependencies have no wheels for 3.13), Linux or macOS. `./check_status.sh` shows which agents are up.

### Configuration

| Variable | Default | Meaning |
|---|---|---|
| `LLM_API_BASE`, `LLM_API_KEY` | OpenAI API | primary OpenAI-compatible chat-completions endpoint (`OPENAI_API_BASE`/`OPENAI_API_KEY` accepted as aliases) |
| `LLM_MODEL` | `gpt-4o-mini` | primary model, used by all LLM-backed aFDOs |
| `LLM_MODEL_SMALL` | `LLM_MODEL` | model of *LLM Service B* |
| `LLM_FALLBACK_API_BASE`, `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_MODEL` | – | optional fallback endpoint: a call that fails or times out on the primary is retried once here |
| `LLM_UNIQUE_REQUESTS` | off | if `1`, every LLM call carries a unique `user` id so that gateways caching identical requests do not replay answers (set for the evaluation timings) |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | sentence-transformer used by the registry |
| `AFDO_TAU` | `0.2` | minimum semantic similarity τ of a candidate |
| `AFDO_MAX_DELEGATION_DEPTH` | `5` | maximum number of hops of a request |

The demo used `deepseek-ai/DeepSeek-V4.1-Flash` as primary model and `llama3.3:70b` as
fallback, both served through OpenAI-compatible endpoints; `.env.example` lists these model
names with placeholder endpoints. The model that actually answered is reported in each LLM
response and shown in the delegation trace.

---

## The aFDOs

| aFDO | Port | Role in the demo | Delegates? |
|---|---|---|---|
| Registry | 8000 | stores and ranks aFDO records, reputation, monitor | never executes |
| Chat UI | 8001 | entry point: asks for the query's intent, then delegates | yes (policy sequence) |
| Paper Analyzer | 8003 | summarises a PDF given by URL, finds related papers | yes: PDF Parser, LLM service, arXiv |
| PDF Parser | 8004 | extracts text from a PDF (URL or base64) | no |
| LLM Service A / B | 8007 / 8008 | summarise, generate text (two providers → failover) | no |
| Wikipedia Agent | 8010 | article summaries | no |
| ArXiv Agent | 8011 | paper search; for "explain/compare" questions it delegates synthesis to an LLM service | yes |
| Open Library Agent | 8012 | book lookup | no |
| Fact Checker Agent | 8013 | gathers evidence from several sources in parallel and compiles it | yes: Wikipedia, arXiv, … |
| LLM Consultant | 8014 | analyses the intent of a user query | no |
| FAIR Assessor, Creator | 8005, 8006 | registered and discoverable; not used by the demo scenarios | – |
| Crossref Agent | 8015 | **not started by default** – registered live during the demo | no |

---

## How a request is handled

1. **Request.** A DOIP request (`POST /doip/extend/<operation>`) carries the caller's PID
   and the **delegation chain** — the PIDs the request has already passed through.
2. **Loop check and depth bound.** An aFDO refuses (HTTP 409) a request whose chain
   already contains it or that has travelled more than `AFDO_MAX_DELEGATION_DEPTH` hops.
3. **Policy.** The aFDO's `policy.json` decides: handle alone, refuse, delegate via
   semantic discovery, or run a sequence of steps (see `agents/paper_analyzer/policy.json`).
4. **Discovery.** The registry embeds the capability request and every operation/agent
   description with `EMBEDDING_MODEL` and ranks active aFDOs by

   `score = α·sim + β·reputation − γ·cost/c_max`, with **α = 0.6, β = 0.3, γ = 0.1**,

   where `sim` is the cosine similarity of the best-matching operation (or of the agent
   description, whichever is higher). Candidates with `sim < τ` are dropped.
5. **Delegation with failover.** Candidates are tried in ranked order; candidates already
   on the chain are skipped. Each response is validated against the operation's declared
   JSON-Schema output type and must be non-empty. A failure, an invalid or an empty
   response makes the delegator try the next candidate.
6. **Reputation.** Every outcome is reported to the registry, which updates the score as
   `r ← 0.7·w + 0.3·r`, where `w` is the aFDO's cumulative weighted success rate over its
   whole delegation history (each outcome weighted: success 1, empty response 0.2, invalid
   output 0, failure 0; refusals are not counted). An aFDO without history starts at an
   optimistic prior of 0.8, so a newly registered aFDO is not outranked merely for being new.
7. **Trace.** Each hop (delegator, delegee, operation, depth, duration, status) is
   recorded and returned to the caller, so the Chat UI shows the complete delegation tree.

---

## Demo scenarios

| Type | Example query | Delegation chain (discovered at each hop) |
|---|---|---|
| Single retrieval | *Find recent papers on graph neural networks* | Chat UI → LLM Consultant; Chat UI → ArXiv Agent |
| PDF summary | *Summarise https://arxiv.org/pdf/1706.03762* | Chat UI → Paper Analyzer → PDF Parser, LLM Service |
| Summary + related papers | *Summarise https://arxiv.org/pdf/1706.03762 and find related papers* | Chat UI → Paper Analyzer → PDF Parser, LLM Service, ArXiv Agent |
| Wikipedia + arXiv | *What is retrieval-augmented generation and what does recent research say about it?* | Chat UI → Fact Checker → Wikipedia Agent ∥ ArXiv Agent → LLM Service (three levels) |
| Book lookup | *Find the book Thinking, Fast and Slow* | Chat UI → Open Library Agent |

The Paper Analyzer scenarios are **two-step delegations**: an aFDO that was itself
delegated to discovers and calls further aFDOs. The Fact Checker does the same (it gathers
evidence from several sources in parallel) when it is selected or called directly.

### What visitors can do

* **Run queries** in the Chat UI; each answer shows the delegation table.
* **Inspect rankings** in the registry monitor or with
  `curl -X POST localhost:8000/doip/discover/by_operation_query -H 'Content-Type: application/json' -d '{"query": "summarize a paper"}'`.
* **Inspect policies** in `agents/*/policy.json` and records at `localhost:8000/doip/read/fdo/<pid>`.
* **Register an agent live:** `python agents/crossref_agent/crossref_agent.py`, then ask
  *Find the DOI of the paper "Semantic Matching of Web Services Capabilities"*.
* **Kill an agent:** `python scripts/failover_demo.py` stops the top-ranked summariser,
  sends a PDF summary request to the Paper Analyzer and prints the failover and the
  reputation drop (`--via chat` sends it through the Chat UI instead, whose first hop may
  route elsewhere). A logged run is in `eval/results/demo_runs/`.

### Trace view

The Chat UI shows a delegation table under each answer. On the command line:

```bash
python scripts/view_trace.py --latest
```

---

## Run the evaluation

`eval/queries.json` holds 25 queries (five per scenario type) and 3 failover runs.

```bash
LLM_UNIQUE_REQUESTS=1 ./start_system.sh   # unique LLM requests: no cached gateway answers
python eval/run_eval.py                   # writes eval/results/results.jsonl
python eval/summarize.py                  # table from results.jsonl + judgements.csv
```

Per query the runner logs end-to-end time, registry lookup time, number of
delegations (including the intent-classification call), maximum depth, failovers,
the full delegation trace and the answer. Correctness (correct / partial / failed)
is labelled in `eval/results/judgements.csv` (the reported labels were assigned blind by a separate LLM reviewer, Claude Opus 5.5, given only queries, answers and criteria). Each failover run
sends a PDF-summary query, stops the LLM service that wrote the summary (the other
LLM service offers the same operation), repeats the query and restarts the stopped
service. `python eval/run_eval.py --no-substitute` runs the earlier variant, which
stops connectors that have no alternative provider.

Results of the reported run (release `v1.0-www2027`, DeepSeek-V4.1-Flash, `eval/results/`):

| Type | n | correct / partial / failed | E2E median (s) | registry lookup median (ms) | delegations (mean) | max depth | failovers |
|---|---|---|---|---|---|---|---|
| Single retrieval | 5 | 5 / 0 / 0 | 2.7 | 81 | 2.0 | 1 | 0 |
| PDF summary | 5 | 5 / 0 / 0 | 14.5 | 272 | 4.0 | 2 | 0 |
| Summary + related | 5 | 2 / 3 / 0 | 19.6 | 307 | 5.0 | 2 | 0 |
| Wikipedia + arXiv | 5 | 5 / 0 / 0 | 12.9 | 393 | 4.8 | 3 | 0 |
| Book lookup | 5 | 4 / 1 / 0 | 2.7 | 130 | 2.0 | 1 | 0 |
| Failover runs | 3 | 1 / 2 / 0 | 8.7 | 289 | 5.0 | 2 | 3 |

All 25 requests reached the intended aFDO. Partial answers: related papers mostly
off-topic (3), most relevant book not listed first (1). In all three failover runs the call to
the stopped LLM service failed within 26 ms and the other service wrote the summary;
the two partial labels there come from the PDF text (truncated text; author list taken
as the title), not from the failover. Failover runs were made with the same agent code
and a later evaluation script. Stopping a connector that has no substitute (arXiv, Open
Library, Wikipedia) gives no useful answer
(`eval/results/failover_no_substitute_1ff917a.jsonl`). Earlier runs, the changes made
after each, and why LLM times differ between days are listed in
`eval/results/RUN_CONFIG.md`; routing was tuned on `eval/routing_dev/`, not on the
evaluation queries.

---

## Limitations

* Cooperative, trusted setting: no protection against adversarial aFDOs.
* The registry is a single point of failure for discovery (execution is peer-to-peer).
* Result checking is structural (output schema + non-empty), not a check of correctness.
* Embedding-based matching is sensitive to phrasing: short, abstract intents (e.g. "verify
  whether X") can fall below τ for every aFDO, and close scores are decided by reputation
  and declared cost. If nothing passes τ, discovery is retried once with the user's own words.
* Policies are hand-written.
* Only public data sources (Wikipedia, arXiv, Open Library, Crossref, public PDFs) are used.

## Tests

```bash
pytest -q
```

`tests/stub_llm_server.py` is a deterministic stand-in for an LLM endpoint, for offline
smoke tests only (`LLM_API_BASE=http://localhost:8099/v1 LLM_API_KEY=stub`).

## Implementation notes

This implementation was developed with assistance from AI coding tools for (partial) code
generation, debugging, and documentation. All architectural decisions, algorithm design,
and system evaluation were performed by the authors.
