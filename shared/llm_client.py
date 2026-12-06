"""
Shared LLM client for all LLM-calling aFDOs and modules.

All calls go to OpenAI-compatible chat-completions endpoints. A primary endpoint
is always used first; if it raises (error or timeout), the call is retried once
on an optional fallback endpoint with its own model.

Environment (``OPENAI_*`` names are accepted as aliases of the primary ones):

* ``LLM_API_BASE`` / ``OPENAI_API_BASE``   - primary base URL (default: OpenAI API)
* ``LLM_API_KEY``  / ``OPENAI_API_KEY``    - primary API key
* ``LLM_MODEL``                            - primary model (see shared/llm_config.py)
* ``LLM_FALLBACK_API_BASE``                - fallback base URL (optional)
* ``LLM_FALLBACK_API_KEY``                 - fallback API key (optional)
* ``LLM_FALLBACK_MODEL``                   - fallback model (optional)
* ``LLM_TIMEOUT`` / ``LLM_FALLBACK_TIMEOUT`` - request timeouts in seconds (60 / 120)
* ``LLM_MIN_MAX_TOKENS``                   - lower bound for ``max_tokens`` (2048): reasoning
                                             models spend part of the budget on hidden reasoning
                                             and return no content if the budget is too small

An empty completion counts as a failure and is retried on the fallback endpoint.

The client mirrors the ``client.chat.completions.create(**kwargs)`` interface of
the OpenAI SDK (sync and async variants), so agents use it as a drop-in. After
each call, ``client.last_model`` / ``client.last_endpoint`` tell which model and
endpoint ("primary" or "fallback") actually answered; the same model name is
also written to ``response.model``.

Some endpoints wrap JSON answers in Markdown code fences (```json ... ```);
when ``response_format={"type": "json_object"}`` is requested, the fences are
stripped from the returned content. ``parse_json`` does the same for callers.
"""

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from openai import AsyncOpenAI, OpenAI

from .llm_config import llm_model

logger = logging.getLogger(__name__)

_FENCE = re.compile(r"^\s*```(?:json|JSON)?\s*\n?(.*?)\n?\s*```\s*$", re.S)


def _env(*names: str) -> Optional[str]:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return None


def strip_code_fences(text: Optional[str]) -> Optional[str]:
    """Remove a surrounding Markdown code fence (```json ... ```), if present."""
    if not isinstance(text, str):
        return text
    match = _FENCE.match(text)
    return match.group(1).strip() if match else text.strip()


def parse_json(text: Optional[str]) -> Any:
    """Parse JSON returned by an LLM, tolerating code fences and leading prose."""
    cleaned = strip_code_fences(text) or ""
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start:end + 1])
        raise


@dataclass
class EndpointConfig:
    name: str            # "primary" or "fallback"
    base_url: Optional[str]
    api_key: str
    model: str
    timeout: float


def primary_config() -> Optional[EndpointConfig]:
    key = _env("LLM_API_KEY", "OPENAI_API_KEY")
    if not key:
        return None
    return EndpointConfig("primary", _env("LLM_API_BASE", "OPENAI_API_BASE"), key, llm_model(),
                          float(os.getenv("LLM_TIMEOUT", "60")))


def fallback_config() -> Optional[EndpointConfig]:
    base, key, model = _env("LLM_FALLBACK_API_BASE"), _env("LLM_FALLBACK_API_KEY"), _env("LLM_FALLBACK_MODEL")
    if not (base and key and model):
        return None
    return EndpointConfig("fallback", base, key, model, float(os.getenv("LLM_FALLBACK_TIMEOUT", "120")))


def describe_backend() -> dict:
    """Configured models/endpoints for agent metadata (no secrets)."""
    primary, fallback = primary_config(), fallback_config()
    return {
        "model": primary.model if primary else llm_model(),
        "fallback_model": fallback.model if fallback else None,
    }


class EmptyCompletion(RuntimeError):
    """The endpoint answered, but without any content."""


def _prepare_kwargs(kwargs, endpoint: EndpointConfig) -> dict:
    prepared = {**kwargs, "model": endpoint.model}
    # Some gateways cache identical requests. For latency measurements, give every
    # call a unique end-user id (standard `user` field) so no response is replayed.
    if os.getenv("LLM_UNIQUE_REQUESTS", "").lower() in ("1", "true", "yes"):
        prepared.setdefault("user", f"afdo-{uuid.uuid4().hex}")
    floor = int(os.getenv("LLM_MIN_MAX_TOKENS", "2048"))
    if "max_tokens" in prepared and prepared["max_tokens"] is not None:
        prepared["max_tokens"] = max(int(prepared["max_tokens"]), floor)
    return prepared


def _check_content(response) -> None:
    choices = getattr(response, "choices", None) or []
    content = choices[0].message.content if choices and getattr(choices[0], "message", None) else None
    if not isinstance(content, str) or not content.strip():
        reason = getattr(choices[0], "finish_reason", None) if choices else None
        raise EmptyCompletion(f"empty completion (finish_reason={reason})")


class _BaseClient:
    def __init__(self, endpoints, client_cls):
        self.endpoints = endpoints
        self._clients = [client_cls(api_key=e.api_key, base_url=e.base_url, timeout=e.timeout, max_retries=0)
                         for e in endpoints]
        self.last_model: Optional[str] = None
        self.last_endpoint: Optional[str] = None
        self.chat = self  # client.chat.completions.create(...)
        self.completions = self

    @staticmethod
    def _postprocess(response, kwargs, endpoint: EndpointConfig):
        fmt = kwargs.get("response_format") or {}
        if isinstance(fmt, dict) and fmt.get("type") == "json_object":
            for choice in getattr(response, "choices", []) or []:
                if getattr(choice, "message", None) is not None and isinstance(choice.message.content, str):
                    choice.message.content = strip_code_fences(choice.message.content)
        try:
            response.model = endpoint.model
        except Exception:
            pass
        return response


class LLMClient(_BaseClient):
    """Synchronous client with primary -> fallback retry."""

    def __init__(self, endpoints):
        super().__init__(endpoints, OpenAI)

    def create(self, **kwargs):
        last_error = None
        for endpoint, client in zip(self.endpoints, self._clients):
            try:
                response = client.chat.completions.create(**_prepare_kwargs(kwargs, endpoint))
                _check_content(response)
                self.last_model, self.last_endpoint = endpoint.model, endpoint.name
                return self._postprocess(response, kwargs, endpoint)
            except Exception as e:  # error or timeout: try the next endpoint
                last_error = e
                logger.warning("LLM %s endpoint (%s) failed: %s", endpoint.name, endpoint.model, str(e)[:200])
        raise last_error


class AsyncLLMClient(_BaseClient):
    """Asynchronous client with primary -> fallback retry."""

    def __init__(self, endpoints):
        super().__init__(endpoints, AsyncOpenAI)

    async def create(self, **kwargs):
        last_error = None
        for endpoint, client in zip(self.endpoints, self._clients):
            try:
                response = await client.chat.completions.create(**_prepare_kwargs(kwargs, endpoint))
                _check_content(response)
                self.last_model, self.last_endpoint = endpoint.model, endpoint.name
                return self._postprocess(response, kwargs, endpoint)
            except Exception as e:
                last_error = e
                logger.warning("LLM %s endpoint (%s) failed: %s", endpoint.name, endpoint.model, str(e)[:200])
        raise last_error


def make_llm_client(async_client: bool = False, model: Optional[str] = None):
    """
    Build the shared client, or return None if no primary API key is configured.

    ``model`` overrides the primary model (e.g. LLM Service B uses LLM_MODEL_SMALL);
    the fallback endpoint always uses LLM_FALLBACK_MODEL.
    """
    primary = primary_config()
    if primary is None:
        return None
    if model:
        primary.model = model
    endpoints = [primary] + ([fallback_config()] if fallback_config() else [])
    return AsyncLLMClient(endpoints) if async_client else LLMClient(endpoints)
