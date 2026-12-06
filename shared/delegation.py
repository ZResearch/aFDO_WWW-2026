"""
Per-request delegation context for aFDOs.

Every request an aFDO handles carries a *delegation chain*: the PIDs of the
aFDOs that the request has already passed through.  The chain is transported in
the DOIP ``authentication`` block (``delegation_chain``) and is used for

* loop detection  - an aFDO refuses a request whose chain already contains it,
                    and a delegator never picks a candidate already on the chain;
* the depth bound - a request may travel at most ``MAX_DELEGATION_DEPTH`` hops.

Each request also collects *hops* (one record per delegation attempt: who called
whom, which operation, duration, status) and *registry lookups* (discovery and
PID resolution calls with their duration).  Hops of nested requests are returned
to the caller in the response (``_hops`` / ``_lookups``) and merged, so the
interface agent ends up with the complete delegation tree of a user request.

The context lives in a ``contextvars.ContextVar`` so that concurrent requests
handled by the same aFDO process do not share state.
"""

import contextvars
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

try:  # jsonschema is a declared dependency; keep import failure explicit
    import jsonschema
except ImportError:  # pragma: no cover
    jsonschema = None


def max_delegation_depth() -> int:
    """Maximum number of delegation hops a request may take."""
    return int(os.getenv("AFDO_MAX_DELEGATION_DEPTH", "5"))


def similarity_threshold() -> float:
    """Default minimum semantic similarity (tau) a candidate needs to be considered."""
    return float(os.getenv("AFDO_TAU", "0.2"))


class DelegationDepthExceeded(Exception):
    """Raised when delegating further would exceed the delegation depth bound."""


class DelegationLoopDetected(Exception):
    """Raised when a delegation would revisit an aFDO already on the chain."""


class NoSuitableCandidate(ValueError):
    """Raised when every candidate is on the delegation chain or does not offer the operation."""


# Failures that are refusals rather than faults: they are reported as HTTP 409
# and never lower the reputation of the aFDO that refused.
REFUSAL_EXCEPTIONS = (DelegationDepthExceeded, DelegationLoopDetected, NoSuitableCandidate)


def is_refusal(error: Exception) -> bool:
    """True for a local refusal or a peer's HTTP 403/409 answer."""
    if isinstance(error, REFUSAL_EXCEPTIONS):
        return True
    status_code = getattr(getattr(error, "response", None), "status_code", None)
    return status_code in (403, 409)


@dataclass
class RequestContext:
    """Delegation state of one request inside one aFDO."""

    chain: Tuple[str, ...] = ()          # PIDs on the chain, ending with this aFDO
    hops: List[Dict[str, Any]] = field(default_factory=list)
    lookups: List[Dict[str, Any]] = field(default_factory=list)


_REQUEST_CTX: contextvars.ContextVar = contextvars.ContextVar("afdo_request_ctx", default=None)


def current_context() -> RequestContext:
    """Return the context of the request being handled (creating an empty one)."""
    ctx = _REQUEST_CTX.get()
    if ctx is None:
        ctx = RequestContext()
        _REQUEST_CTX.set(ctx)
    return ctx


def begin_request(received_chain: List[str], self_pid: str):
    """Start a new request context; returns the token for ``end_request``."""
    chain = tuple(str(p) for p in (received_chain or [])) + (self_pid,)
    return _REQUEST_CTX.set(RequestContext(chain=chain))


def end_request(token) -> None:
    """Restore the context that was active before ``begin_request``."""
    try:
        _REQUEST_CTX.reset(token)
    except (ValueError, RuntimeError):
        pass


def outgoing_chain(self_pid: str) -> Tuple[str, ...]:
    """Chain to send with an outgoing request (always ends with ``self_pid``)."""
    chain = current_context().chain
    if not chain or chain[-1] != self_pid:
        chain = tuple(chain) + (self_pid,)
    return chain


def merge_child_records(payload: Any) -> None:
    """Move ``_hops``/``_lookups`` returned by a callee into this request's context."""
    if not isinstance(payload, dict):
        return
    ctx = current_context()
    for key, target in (("_hops", ctx.hops), ("_lookups", ctx.lookups)):
        records = payload.pop(key, None)
        if isinstance(records, list):
            target.extend(r for r in records if isinstance(r, dict))


def summarize_records(hops: List[Dict[str, Any]], lookups: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-request metrics used by the trace view and the evaluation."""
    return {
        "delegations": len(hops),
        "max_depth": max((h.get("depth", 0) for h in hops), default=0),
        "failovers": sum(1 for h in hops if h.get("failed_over")),
        "failed_attempts": sum(1 for h in hops if h.get("status") != "success"),
        "registry_lookups": len(lookups),
        "registry_lookup_ms": round(sum(l.get("duration_ms", 0) for l in lookups), 1),
    }


# --------------------------------------------------------------------------
# Typed output check
# --------------------------------------------------------------------------

def is_json_schema(schema: Any) -> bool:
    """True for a JSON-Schema-like dict (not the informal ``{"field": "text"}`` style)."""
    return isinstance(schema, dict) and (
        schema.get("type") == "object" or "required" in schema or "properties" in schema
    )


def validate_output(payload: Any, schema: Optional[Dict[str, Any]]) -> Tuple[bool, Optional[str]]:
    """
    Validate a response payload against an operation's declared output schema.

    Transport fields (keys starting with ``_``, e.g. ``_trace``) are ignored.
    Returns ``(True, None)`` when no usable schema is declared.
    """
    if not is_json_schema(schema) or jsonschema is None:
        return True, None
    if not isinstance(payload, dict):
        return False, f"expected an object, got {type(payload).__name__}"
    instance = {k: v for k, v in payload.items() if not str(k).startswith("_")}
    try:
        jsonschema.validate(instance=instance, schema=schema)
        return True, None
    except jsonschema.ValidationError as e:
        path = "/".join(str(p) for p in e.absolute_path)
        return False, f"{e.message}" + (f" (at {path})" if path else "")
    except jsonschema.SchemaError as e:  # malformed declared schema: do not fail the call
        return True, None
