# Routing dev set

29 queries, written separately from `eval/queries.json`, used to tune the LLM Consultant's
intent prompt and the `receive_query` descriptions of the six query-handling aFDOs
(development commit `5141879`; see `eval/results/RUN_CONFIG.md`). The evaluation queries were not used for tuning.

    python eval/routing_dev/collect_intents.py   # intents from the running LLM Consultant
    python eval/routing_dev/score_routing.py     # rank aFDOs with the registry's formula

Result on the dev set (offline scorer, reputations at the prior): 20/29 routed correctly
before the change, 29/29 after (smallest margin 0.085). `dev_intents_final.json` holds the
intents produced by the tuned prompt.
