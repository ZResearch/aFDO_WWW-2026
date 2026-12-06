"""Tests for delegation chain (loop check), typed output check, failover and hop records."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import asyncio
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from shared.afdo_base import aFDOBase, DelegationLoopDetected
from shared.delegation import (
    begin_request, current_context, end_request, summarize_records, validate_output,
)


class StubAFDO(aFDOBase):
    def get_metadata_content(self) -> Dict[str, Any]:
        return {"description": "stub"}

    def get_self_description(self) -> Dict[str, Any]:
        return {}

    async def handle_operation(self, operation, caller_pid, parameters):
        return {"text": "local result"}


def make_afdo(name="Stub A"):
    return StubAFDO(name=name, fdo_type="test_agent", operations=["op"], port=8990)


def candidate(pid, name, output_schema=None, operation="op", score=0.5):
    caps = {operation: {"operation_type": "synthesis", "input_schema": {},
                        "output_schema": output_schema or {}}}
    return {"agent_pid": pid, "agent_name": name, "best_operation": operation,
            "combined_score": score, "reputation": 0.5,
            "agent_fdo": {"self_description": {"capabilities": caps}}}


SUMMARY_SCHEMA = {"type": "object", "required": ["summary"],
                  "properties": {"summary": {"type": "string"}}}


# ---------------------------------------------------------------- loop check

def test_request_with_own_pid_on_chain_is_refused():
    afdo = make_afdo()
    client = TestClient(afdo.create_app())
    resp = client.post("/doip/extend/op", json={
        "authentication": {"caller_pid": "21.T11148/b", "delegation_chain": ["21.T11148/x", afdo.pid, "21.T11148/b"]},
        "parameters": {}})
    assert resp.status_code == 409
    assert "loop" in resp.json()["detail"].lower()


def test_request_with_long_chain_is_refused():
    afdo = make_afdo()
    client = TestClient(afdo.create_app())
    chain = [f"21.T11148/a{i}" for i in range(afdo.max_delegation_depth + 1)]
    resp = client.post("/doip/extend/op", json={
        "authentication": {"caller_pid": chain[-1], "delegation_chain": chain}, "parameters": {}})
    assert resp.status_code == 409


def test_accepted_request_returns_its_hops():
    afdo = make_afdo()
    client = TestClient(afdo.create_app())
    resp = client.post("/doip/extend/op", json={
        "authentication": {"caller_pid": "21.T11148/x", "delegation_chain": ["21.T11148/x"]},
        "parameters": {}})
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["_hops"] == [] and data["_lookups"] == []


def test_caller_never_calls_an_afdo_already_on_the_chain():
    afdo = make_afdo()

    async def run():
        token = begin_request(["21.T11148/origin"], afdo.pid)
        try:
            await afdo.call_other_afdo("21.T11148/origin", "op", {})
        finally:
            end_request(token)

    with pytest.raises(DelegationLoopDetected):
        asyncio.run(run())


def test_chain_is_propagated_and_child_hops_are_merged():
    afdo = make_afdo()
    sent = {}

    async def read_fdo(pid):
        return {"data": {"kernel_attributes": {"port": 9999},
                         "self_description": {"agent_info": {"name": "Peer"}}}}

    async def extend_operation(**kwargs):
        sent.update(kwargs)
        child_hop = {"from": "Peer", "to": "Leaf", "operation": "x", "depth": 3, "status": "success"}
        return {"status": "success", "data": {"text": "ok", "_hops": [child_hop], "_lookups": []}}

    afdo.registry_client.read_fdo = read_fdo
    afdo.registry_client.extend_operation = extend_operation

    async def run():
        token = begin_request(["21.T11148/origin"], afdo.pid)
        try:
            result = await afdo.call_other_afdo("21.T11148/peer", "op", {"q": 1})
            return result, list(current_context().hops)
        finally:
            end_request(token)

    result, hops = asyncio.run(run())
    assert sent["delegation_chain"] == ["21.T11148/origin", afdo.pid]
    assert sent["delegation_depth"] == 2
    assert "_hops" not in result["data"]                      # stripped after merging
    assert [h["to"] for h in hops] == ["Peer", "Leaf"]          # own hop + child hop
    assert hops[0]["status"] == "success" and hops[0]["depth"] == 2


# ------------------------------------------------- typed output check / failover

def test_validate_output():
    assert validate_output({"summary": "x", "_trace": {}}, SUMMARY_SCHEMA) == (True, None)
    ok, err = validate_output({"generated_text": "x"}, SUMMARY_SCHEMA)
    assert not ok and "summary" in err
    assert validate_output({"anything": 1}, {"text": "informal schema"}) == (True, None)


def _patch_calls(afdo, responses):
    """responses: pid -> dict payload or Exception."""
    reputation = []

    async def call_other_afdo(target_pid, operation, data, job_id=None, hop_out=None):
        hop = hop_out if hop_out is not None else {}
        hop.update({"to": target_pid, "operation": operation, "status": "success", "failed_over": False})
        current_context().hops.append(hop)
        response = responses[target_pid]
        if isinstance(response, Exception):
            hop["status"] = "failed"
            raise response
        return {"status": "success", "data": response}

    async def update_reputation(agent_pid, operation, outcome, query=None, error=None):
        reputation.append((agent_pid, outcome))

    afdo.call_other_afdo = call_other_afdo
    afdo._update_agent_reputation = update_reputation
    return reputation


def _run_in_request(afdo, coro_factory, upstream=()):
    async def run():
        token = begin_request(list(upstream), afdo.pid)
        try:
            result = await coro_factory()
            return result, list(current_context().hops)
        finally:
            end_request(token)
    return asyncio.run(run())


def test_invalid_output_triggers_failover_and_negative_reputation():
    afdo = make_afdo()
    reputation = _patch_calls(afdo, {
        "p1": {"generated_text": "wrong field"},           # violates the output schema
        "p2": ConnectionError("down"),                     # unreachable
        "p3": {"summary": "a proper summary"},
    })
    candidates = [candidate("p1", "Bad", SUMMARY_SCHEMA), candidate("p2", "Dead", SUMMARY_SCHEMA),
                  candidate("p3", "Good", SUMMARY_SCHEMA)]

    result, hops = _run_in_request(
        afdo, lambda: afdo._delegate_with_failover(candidates, lambda c: ("op", {"text": "t"})))

    assert result["data"]["summary"] == "a proper summary"
    assert reputation == [("p1", "invalid_output"), ("p2", "failure"), ("p3", "success")]
    assert [h["status"] for h in hops] == ["invalid_output", "failed", "success"]
    assert [h["failed_over"] for h in hops] == [True, True, False]
    assert summarize_records(hops, [])["failovers"] == 2


def test_empty_response_is_a_soft_failure():
    afdo = make_afdo()
    reputation = _patch_calls(afdo, {"p1": {"papers": [], "count": 0}, "p2": {"papers": [{"title": "x"}], "count": 1}})
    result, _ = _run_in_request(afdo, lambda: afdo._delegate_with_failover(
        [candidate("p1", "Empty"), candidate("p2", "Full")], lambda c: ("op", {})))
    assert result["data"]["count"] == 1
    assert reputation == [("p1", "empty_response"), ("p2", "success")]


def test_candidates_on_the_chain_are_skipped_without_reputation_change():
    afdo = make_afdo()
    reputation = _patch_calls(afdo, {"p2": {"summary": "ok"}})
    candidates = [candidate("21.T11148/origin", "Origin"), candidate(afdo.pid, "Self"), candidate("p2", "Other")]
    result, hops = _run_in_request(
        afdo, lambda: afdo._delegate_with_failover(candidates, lambda c: ("op", {})),
        upstream=["21.T11148/origin"])
    assert result["data"]["summary"] == "ok"
    assert reputation == [("p2", "success")]
    assert len(hops) == 1


def test_all_candidates_failing_raises():
    afdo = make_afdo()
    _patch_calls(afdo, {"p1": ConnectionError("down")})
    with pytest.raises(ValueError):
        _run_in_request(afdo, lambda: afdo._delegate_with_failover([candidate("p1", "Dead")], lambda c: ("op", {})))


# ------------------------------------------------------- policy sequence helpers

def test_sequence_substitution_and_conditions():
    afdo = make_afdo()
    variables = {"user_query": "Summarise https://x.org/a.pdf and find related papers",
                 "document": {"title": "T", "text": "body"}, "related": None}
    out = afdo._substitute_variables(
        {"input": {"text": "${document.text}", "q": "About ${document.title}", "raw": "${document}",
                   "missing": "${related.papers}"}}, variables)["input"]
    assert out == {"text": "body", "q": "About T", "raw": {"title": "T", "text": "body"}, "missing": None}
    assert afdo._step_condition_holds({"query_pattern": "related"}, variables)
    assert not afdo._step_condition_holds({"query_pattern": "books?"}, variables)
    assert not afdo._step_condition_holds({"has_url": True}, {"user_query": "no url"})


# ------------------------------------------------------------- registry reputation

def test_registry_reputation_update_feeds_agent_level_score():
    from registry import main as registry_main
    registry_main.reputation_cache.clear()
    asyncio.run(registry_main.update_reputation(
        {"agent_pid": "21.T11148/llm-a", "operation": "summarize", "outcome": "failure"}))
    agent = registry_main.reputation_cache["21.T11148/llm-a"]           # read by the ranking
    per_op = registry_main.reputation_cache["21.T11148/llm-a:summarize"]
    assert agent["failed_operations"] == 1 and per_op["failed_operations"] == 1
    assert agent["score"] < registry_main.REPUTATION_PRIOR
    asyncio.run(registry_main.update_reputation(
        {"agent_pid": "21.T11148/llm-a", "operation": "summarize", "outcome": "invalid_output"}))
    assert registry_main.reputation_cache["21.T11148/llm-a"]["invalid_outputs"] == 1


# ------------------------------------------------- refusals are not faults

def test_local_refusals_are_reported_as_409():
    from shared.delegation import DelegationDepthExceeded, NoSuitableCandidate

    class Refusing(StubAFDO):
        error = None

        async def handle_operation(self, operation, caller_pid, parameters):
            raise self.error

    for error in (DelegationDepthExceeded("depth"), DelegationLoopDetected("loop"), NoSuitableCandidate("none")):
        afdo = Refusing(name="Refusing", fdo_type="test_agent", operations=["op"], port=8991)
        afdo.error = error
        resp = TestClient(afdo.create_app()).post("/doip/extend/op", json={
            "authentication": {"caller_pid": "21.T11148/x", "delegation_chain": ["21.T11148/x"]},
            "parameters": {}})
        assert resp.status_code == 409, type(error).__name__


class _HTTPRefusal(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.response = type("R", (), {"status_code": status, "json": lambda self: {"detail": "refused"}})()


def test_refusal_by_a_peer_costs_no_reputation_single_and_multi_source():
    afdo = make_afdo()
    reputation = _patch_calls(afdo, {"p1": _HTTPRefusal(409), "p2": _HTTPRefusal(403), "p3": {"summary": "ok"}})
    candidates = [candidate("p1", "A"), candidate("p2", "B"), candidate("p3", "C")]
    result, hops = _run_in_request(afdo, lambda: afdo._delegate_with_failover(candidates, lambda c: ("op", {})))
    assert result["data"]["summary"] == "ok"
    assert reputation == [("p3", "success")]
    assert [h["status"] for h in hops] == ["refused", "refused", "success"]

    # multi-source (parallel) path
    afdo = make_afdo()
    reputation = _patch_calls(afdo, {"p1": _HTTPRefusal(409), "p2": {"summary": "x"}, "p3": {"summary": "y"}})

    async def discover(query, top_k=5, min_score=0.0, operation=None):
        return [candidate("p1", "A"), candidate("p2", "B"), candidate("p3", "C")]

    afdo.discover_by_operation_query = discover
    step = {"capability_query": "c", "parameters": {"collect_all_results": True, "parallel_execution": True,
                                                  "min_successful": 2, "operation_to_call": "op"}}
    result, _ = _run_in_request(afdo, lambda: afdo._execute_semantic_discovery_step(step, {"user_query": "q"}))
    assert result["successful_count"] == 2
    assert ("p1", "failure") not in reputation and sorted(reputation) == [("p2", "success"), ("p3", "success")]


# ------------------------------------------------- policy sequence: optional steps

def test_optional_step_failure_does_not_fail_the_sequence():
    from shared.policy_engine import PolicyDecision, DecisionType
    afdo = make_afdo()

    async def run_step(action_type, step_config, variables):
        if step_config.get("name") == "related":
            raise ValueError("arXiv unreachable")
        return await original(action_type, step_config, variables)

    original = afdo._run_sequence_step
    afdo._run_sequence_step = run_step
    decision = PolicyDecision(decision=DecisionType.SEQUENCE, reasoning="", parameters={"steps": [
        {"name": "related", "action": "semantic_discovery", "optional": True,
         "on_failure_output": {"papers": []}, "output_variable": "related"},
        {"name": "compose", "action": "compose",
         "output": {"summary": "S", "related_papers": "${related.papers}", "notes": "${step_notes}"}},
    ]})
    result = asyncio.run(afdo._execute_sequence(decision, "receive_query", {"query": "q"}))
    assert result["summary"] == "S" and result["related_papers"] == []
    assert "related failed" in result["notes"][0]


def test_paper_analyzer_policy_refuses_without_url():
    import json
    from shared.policy_engine import PolicyEngine, DecisionType
    policy = json.load(open(Path(__file__).parent.parent / "agents/paper_analyzer/policy.json"))
    engine = PolicyEngine("21.T11148/afdo-paper-analyzer", ["receive_query"], policy_dict=policy)
    no_url = asyncio.run(engine.decide("receive_query", {"query": "Summarise the attention paper"}, {}))
    with_url = asyncio.run(engine.decide("receive_query", {"query": "Summarise https://arxiv.org/pdf/1706.03762"}, {}))
    assert no_url.decision == DecisionType.REFUSE
    assert with_url.decision == DecisionType.SEQUENCE
