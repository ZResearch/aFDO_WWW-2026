"""
LLM model configuration shared by all LLM-backed aFDOs.

* ``LLM_MODEL``       - model of the primary endpoint (default gpt-4o-mini)
* ``LLM_MODEL_SMALL`` - model of the second LLM service ("LLM Service B");
                        defaults to ``LLM_MODEL``

Endpoints, keys and the fallback endpoint are configured in shared/llm_client.py.
"""

import os

DEFAULT_LLM_MODEL = "gpt-4o-mini"


def llm_model() -> str:
    """Model name used by LLM-backed aFDOs."""
    return os.getenv("LLM_MODEL") or DEFAULT_LLM_MODEL


def llm_model_small() -> str:
    """Model name of the small LLM service (falls back to ``LLM_MODEL``)."""
    return os.getenv("LLM_MODEL_SMALL") or llm_model()


def llm_endpoint_label() -> str:
    """Human-readable description of where LLM calls go (no secrets)."""
    base = os.getenv("LLM_API_BASE") or os.getenv("OPENAI_API_BASE")
    return "OpenAI-compatible endpoint" if base else "OpenAI API"
