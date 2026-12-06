"""Wikipedia Agent: 404 -> search for the best title once; still missing -> empty summary."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import asyncio

import httpx

from agents.wikipedia_agent import wikipedia_agent as wiki_module


def _mock_client_factory(handler):
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)
    return factory


def _agent():
    return wiki_module.WikipediaAgent()


def test_404_resolves_title_via_search(monkeypatch):
    def handler(request):
        if request.url.path.endswith("/w/api.php"):
            return httpx.Response(200, json={"query": {"search": [{"title": "Retrieval-augmented generation"}]}})
        if request.url.path.endswith("/Retrieval-augmented_generation"):
            return httpx.Response(200, json={"title": "Retrieval-augmented generation", "extract": "RAG is ..."})
        return httpx.Response(404)

    monkeypatch.setattr(wiki_module.httpx, "AsyncClient", _mock_client_factory(handler))
    result = asyncio.run(_agent()._get_article_summary({"topic": "Rag technique"}))
    assert result["title"] == "Retrieval-augmented generation" and result["summary"] == "RAG is ..."


def test_unknown_article_gives_empty_summary_so_delegator_fails_over(monkeypatch):
    def handler(request):
        if request.url.path.endswith("/w/api.php"):
            return httpx.Response(200, json={"query": {"search": []}})
        return httpx.Response(404)

    monkeypatch.setattr(wiki_module.httpx, "AsyncClient", _mock_client_factory(handler))
    agent = _agent()
    result = asyncio.run(agent._get_article_summary({"topic": "Qwxyz nonexistent"}))
    assert result["summary"] == ""
    assert not agent._has_useful_content(result)
