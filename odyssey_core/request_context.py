"""Request-local identifiers for correlating outbound provider attempts safely."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

_request_id: ContextVar[str | None] = ContextVar("odyssey_request_id", default=None)
_attempt_counts: ContextVar[dict[str, int] | None] = ContextVar("odyssey_provider_attempt_counts", default=None)


@contextmanager
def request_context(request_id: str | None) -> Iterator[None]:
    """Bind a request ID to outbound provider calls in the current execution context."""
    request_token = _request_id.set(request_id)
    attempts_token = _attempt_counts.set({})
    try:
        yield
    finally:
        _attempt_counts.reset(attempts_token)
        _request_id.reset(request_token)


def provider_idempotency_headers(stage: str) -> dict[str, str]:
    """Return a bounded attempt key recognized by the synthetic provider guard."""
    request_id = _request_id.get()
    if request_id is None:
        return {}
    counts = _attempt_counts.get()
    if counts is None:
        return {}
    ordinal = counts.get(stage, 0) + 1
    counts[stage] = ordinal
    safe_request_id = "".join(char if char.isalnum() or char in "-_" else "_" for char in request_id)[:80]
    safe_stage = "".join(char if char.isalnum() or char in "-_" else "_" for char in stage)[:24]
    return {"Idempotency-Key": f"odyssey-{safe_request_id}-{safe_stage}-{ordinal}"}
