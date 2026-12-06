"""Tests for the shared LLM client: fallback retry, fence stripping, reported model."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import asyncio
from types import SimpleNamespace

import pytest

from shared import llm_client
from shared.llm_client import make_llm_client, parse_json, strip_code_fences


def _response(content):
    return SimpleNamespace(model="server-name",
                           choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                           usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))


def _env(monkeypatch, fallback=True):
    for name in ("OPENAI_API_KEY", "OPENAI_API_BASE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_API_KEY", "k1")
    monkeypatch.setenv("LLM_API_BASE", "http://primary.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "primary-model")
    if fallback:
        monkeypatch.setenv("LLM_FALLBACK_API_KEY", "k2")
        monkeypatch.setenv("LLM_FALLBACK_API_BASE", "http://fallback.invalid/api")
        monkeypatch.setenv("LLM_FALLBACK_MODEL", "fallback-model")
    else:
        for name in ("LLM_FALLBACK_API_KEY", "LLM_FALLBACK_API_BASE", "LLM_FALLBACK_MODEL"):
            monkeypatch.delenv(name, raising=False)


def _install(client, behaviours):
    """behaviours: one callable(kwargs) per endpoint."""
    calls = []
    for inner, behave in zip(client._clients, behaviours):
        def create(_behave=behave, **kwargs):
            calls.append(kwargs["model"])
            return _behave(kwargs)
        inner.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    return calls


def test_fences_are_stripped():
    assert strip_code_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert parse_json('Here you go:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('{"a": 2}') == {"a": 2}


def test_no_key_means_no_client(monkeypatch):
    for name in ("LLM_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert make_llm_client() is None


def test_primary_failure_retries_once_on_fallback(monkeypatch):
    _env(monkeypatch)
    client = make_llm_client()

    def fail(kwargs):
        raise TimeoutError("primary timed out")

    calls = _install(client, [fail, lambda kw: _response('```json\n{"ok": true}\n```')])
    response = client.chat.completions.create(model="ignored", messages=[],
                                              response_format={"type": "json_object"})
    assert calls == ["primary-model", "fallback-model"]
    assert client.last_model == "fallback-model" and client.last_endpoint == "fallback"
    assert response.model == "fallback-model"
    assert response.choices[0].message.content == '{"ok": true}'


def test_primary_success_does_not_touch_fallback(monkeypatch):
    _env(monkeypatch)
    client = make_llm_client(model="small-model")
    calls = _install(client, [lambda kw: _response("hi"), lambda kw: _response("never")])
    client.chat.completions.create(messages=[])
    assert calls == ["small-model"] and client.last_endpoint == "primary"


def test_both_failing_raises(monkeypatch):
    _env(monkeypatch, fallback=False)
    client = make_llm_client()

    def fail(kwargs):
        raise ConnectionError("down")

    _install(client, [fail])
    with pytest.raises(ConnectionError):
        client.chat.completions.create(messages=[])


def test_async_client_falls_back(monkeypatch):
    _env(monkeypatch)
    client = make_llm_client(async_client=True)

    async def fail(**kwargs):
        raise TimeoutError("slow")

    async def ok(**kwargs):
        return _response("answer")

    client._clients[0].chat = SimpleNamespace(completions=SimpleNamespace(create=fail))
    client._clients[1].chat = SimpleNamespace(completions=SimpleNamespace(create=ok))
    response = asyncio.run(client.chat.completions.create(messages=[]))
    assert response.choices[0].message.content == "answer" and client.last_model == "fallback-model"


def test_empty_completion_falls_back_and_max_tokens_has_a_floor(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setenv("LLM_MIN_MAX_TOKENS", "2048")
    client = make_llm_client()
    seen = []

    def empty(kwargs):
        seen.append(kwargs["max_tokens"])
        return _response(None)

    def ok(kwargs):
        seen.append(kwargs["max_tokens"])
        return _response("summary")

    _install(client, [empty, ok])
    response = client.chat.completions.create(messages=[], max_tokens=300)
    assert seen == [2048, 2048]
    assert response.choices[0].message.content == "summary" and client.last_endpoint == "fallback"
