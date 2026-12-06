"""Shared utility functions for aFDO demo."""

import uuid
from datetime import datetime
from typing import Dict, Any, List


def generate_pid(prefix: str = "21.T11148", suffix: str = None) -> str:
    """
    Generate a persistent identifier using Handle System format.

    Args:
        prefix: Handle prefix (default: "21.T11148" - recognized Handle prefix)
        suffix: Optional deterministic suffix. If None, generates random UUID.

    Returns:
        A unique PID in format: {prefix}/afdo-{suffix}

    Example:
        >>> pid = generate_pid()
        >>> print(pid)
        21.T11148/afdo-a1b2c3d4
        >>> pid = generate_pid(suffix="chat-ui")
        >>> print(pid)
        21.T11148/afdo-chat-ui
    """
    if suffix:
        unique_id = suffix
    else:
        unique_id = str(uuid.uuid4())[:8]
    return f"{prefix}/afdo-{unique_id}"


def current_timestamp() -> str:
    """
    Get current UTC timestamp in ISO 8601 format.

    Returns:
        ISO 8601 formatted timestamp string with 'Z' suffix for UTC

    Example:
        >>> timestamp = current_timestamp()
        >>> print(timestamp)
        2026-01-12T14:30:45.123456Z
    """
    return datetime.utcnow().isoformat() + "Z"


def log_activity(activity_log: List[Dict[str, Any]], event: Dict[str, Any]) -> None:
    """
    Add an event to the activity log with automatic timestamp.

    This function mutates the activity_log list by appending the event
    with a timestamp added. The timestamp is automatically generated
    if not present in the event dictionary.

    Args:
        activity_log: List of activity events (mutated in place)
        event: Dictionary containing event data. Will have 'timestamp'
               added automatically if not present.

    Example:
        >>> log = []
        >>> log_activity(log, {"action": "created", "agent_id": "123"})
        >>> print(log[0])
        {'action': 'created', 'agent_id': '123', 'timestamp': '2026-01-12T14:30:45.123456Z'}
    """
    if "timestamp" not in event:
        event["timestamp"] = current_timestamp()
    activity_log.append(event)


_CONVERSATIONAL_PATTERNS = [
    r"^(?:please\s+)?(?:can|could|would)\s+you\s+",
    r"^(?:please\s+)?(?:find|search(?:\s+for)?|look\s+up|show(?:\s+me)?|list|give\s+me|get)\s+",
    r"^(?:me\s+)?(?:some\s+|the\s+|a\s+)?(?:recent\s+|latest\s+|new\s+)?"
    r"(?:research\s+)?(?:papers?|articles?|publications?|preprints?|books?|works?)\s+(?:on|about|regarding|for|by|titled|called)\s+",
    r"^(?:what\s+(?:are|is)\s+(?:the\s+)?(?:recent|latest|new)\s+)",
    r"^(?:the\s+)?(?:book|paper|article)\s+(?:titled\s+|called\s+)?",
    r"\s+(?:papers?|research|publications?)$",
]


_RESEARCH_WORDS = r"(?:papers?|research|studies|study|preprints?|publications?|literature|work)"
_STOPWORDS = {
    "a", "an", "the", "of", "on", "in", "to", "for", "about", "and", "or", "with", "by", "at", "from",
    "is", "are", "was", "were", "be", "it", "its", "them", "they", "that", "this", "these", "those",
    "what", "which", "who", "how", "recent", "latest", "new", "current", "arxiv", "paper", "papers",
    "research", "study", "studies", "studying", "apply", "applying", "applied", "using", "use", "find",
    "list", "show", "me", "some", "say", "says", "does", "do", "please", "any", "preprint", "preprints",
    "work", "works", "point", "summarise", "summarize", "summary", "explain", "define", "search", "give",
    "publication", "publications", "literature", "articles", "article",
}


def research_topic(text: str) -> str:
    """
    Topic for a literature search, from a possibly compound question.

    "What is a multi-agent system, and which recent arXiv papers study LLM-based
    multi-agent systems?" -> "LLM-based multi-agent systems"
    "What is federated learning, and what are recent arXiv papers on it?" -> "federated learning"
    Single-part requests are passed through ``keyword_query``.
    """
    import re
    t = (text or "").strip().rstrip("?.!").strip()
    parts = re.split(r",?\s+and\s+(?=(?:what|which|how|find|list|point|search|show|summari[sz]e|recent|give)\b)",
                     t, flags=re.IGNORECASE)
    if len(parts) < 2:
        kept = [w for w in re.findall(r"[\w][\w\-]*", keyword_query(t)) if w.lower() not in _STOPWORDS]
        return " ".join(kept) or keyword_query(t)
    first = re.sub(r"^(?:what|who)\s+(?:is|are|was|were)\s+(?:the\s+|an?\s+)?|^(?:explain|define|describe)\s+(?:the\s+|an?\s+)?",
                   "", parts[0], flags=re.IGNORECASE).strip()
    research = next((p for p in parts[1:] if re.search(_RESEARCH_WORDS, p, re.IGNORECASE)), parts[-1])
    research = re.sub(r"\b(?:it|them)\b", first, research, flags=re.IGNORECASE)
    words = [w for w in re.findall(r"[\w][\w\-]*", research) if w.lower() not in _STOPWORDS]
    return " ".join(words) or first


def arxiv_search_query(keywords: str, require_all: bool = True) -> str:
    """arXiv API search_query: every keyword required (AND), or the plain all-fields search."""
    import re
    words = [w for w in re.findall(r"[\w][\w\-]*", keywords or "")
             if w.lower() not in _STOPWORDS and len(w) > 1]  # garbled PDF titles: "M ETA"
    if require_all and len(words) > 1:
        return " AND ".join(f"all:{w}" for w in words)
    return f"all:{keywords}"


def keyword_query(text: str) -> str:
    """
    Turn a conversational request into a search-engine query.

    "Find recent papers on graph neural networks" -> "graph neural networks"
    Leaves already terse queries unchanged.
    """
    import re
    query = (text or "").strip().rstrip("?.!").strip()
    for _ in range(3):  # patterns can apply in sequence
        before = query
        for pattern in _CONVERSATIONAL_PATTERNS:
            query = re.sub(pattern, "", query, flags=re.IGNORECASE).strip()
        if query == before:
            break
    query = query.strip("\"'“”‘’ ")
    return query or (text or "").strip()
