"""Greeting/capability detection of the Chat UI must not swallow task requests."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.chat_ui.chat_ui_agent import ChatUIAgent


def _is_greeting(message: str) -> bool:
    return asyncio.run(ChatUIAgent._is_greeting_or_capability_query(None, message))


def test_greetings_and_capability_questions():
    for m in ["hi", "Hello!", "hey there", "good morning", "What can you do?", "Which agents are available?", "help"]:
        assert _is_greeting(m), m


def test_task_requests_are_not_greetings():
    for m in ['Find the DOI of the paper "Semantic Matching of Web Services Capabilities"',
              "Tell me about the Semantic Web",
              "History of the Handle System",
              "Show me recent arXiv papers on federated learning",
              "Hi, please summarise https://arxiv.org/pdf/1706.03762 and find related papers"]:
        assert not _is_greeting(m), m


def test_policy_capability_rule_is_anchored():
    import json
    import re
    policy = json.loads((Path(__file__).parent.parent / "agents/chat_ui/policy.json").read_text())
    rule = next(r for r in policy["rules"] if r["rule_id"] == "rule_02_capability_queries")
    pattern = rule["conditions"]["message_pattern"]
    assert re.search(pattern, "What can you do?", re.IGNORECASE)
    for m in ['Find the DOI of the paper "Semantic Matching of Web Services Capabilities"',
              "Can you help me find books by Michael Wooldridge?"]:
        assert not re.search(pattern, m, re.IGNORECASE), m
