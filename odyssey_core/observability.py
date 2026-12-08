"""Bounded request-operational evidence shared by Core and the runtime adapter."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
from typing import Any

_DECISION_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,79}\Z")
_TRACE_DETAIL_KEYS = frozenset(
    {"planned_fact", "rendered_fact", "writer_output", "persisted_fact", "persisted_markdown"}
)
MAX_OPERATIONAL_DECISIONS = 128
_MAX_TRACE_DETAIL_CHARS = 768
_SECRET_TEXT = re.compile(
    r"(?i)(?:\bBearer\s+\S+|\bsk-[A-Za-z0-9_-]{12,}|\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+)"
)
_SECRET_FIELD = re.compile(
    r"(?i)(?:authorization|api[_-]?key|secret|password|credential|access[_-]?token|headers?)\Z"
)


class OperationalOutcome(StrEnum):
    """Describe the bounded outcome of one observable request stage."""

    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    NOT_CALLED = "not_called"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class OperationalSpan:
    """Measure one bounded child interval relative to its enclosing stage or attempt."""

    name: str
    outcome: OperationalOutcome
    start_offset_ms: float
    duration_ms: float
    error_category: str | None = None


@dataclass(frozen=True, slots=True)
class OperationalDecision:
    """Expose a bounded semantic decision without retaining arbitrary request payloads."""

    stage: str
    decision: str
    outcome: str
    reason_code: str | None = None
    action_index: int | None = None
    unit_index: int | None = None
    counts: tuple[tuple[str, int], ...] = ()
    attributes: tuple[tuple[str, str | int | bool], ...] = ()
    details: tuple[tuple[str, str], ...] = ()


def observability_mode() -> str:
    """Return the configured trace level, allowing full traces only on explicit write paths."""
    requested = os.environ.get("ODYSSEY_OBSERVABILITY_MODE", "metadata").strip().lower()
    if requested not in {"off", "metadata", "diagnostic", "deep"}:
        return "metadata"
    deep_write_allowed = (
        os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") == "1"
        or os.environ.get("ODYSSEY_WRITE_PIPELINE", "").strip().lower() == "sequential"
    )
    if requested == "deep" and not deep_write_allowed:
        return "diagnostic"
    return requested


def synthetic_write_trace_enabled() -> bool:
    """Enable complete content traces only for explicitly selected synthetic WRITE runs."""
    return (
        observability_mode() == "deep"
        and os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") == "1"
    )


def deep_write_trace_enabled() -> bool:
    """Enable full stage input/output capture only for an explicitly selected WRITE pipeline."""
    return observability_mode() == "deep" and (
        os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") == "1"
        or os.environ.get("ODYSSEY_WRITE_PIPELINE", "").strip().lower() == "sequential"
    )


def safe_diagnostic_value(value: Any) -> Any:
    """Copy JSON-like synthetic evidence while removing credential-bearing fields."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _SECRET_TEXT.sub("[REDACTED]", value)
    if isinstance(value, Mapping):
        return {
            str(key): safe_diagnostic_value(item)
            for key, item in value.items()
            if not (isinstance(key, str) and _SECRET_FIELD.fullmatch(key))
        }
    if isinstance(value, (list, tuple)):
        return [safe_diagnostic_value(item) for item in value]
    if hasattr(value, "model_dump"):
        try:
            return safe_diagnostic_value(value.model_dump(mode="json"))
        except Exception:
            return {"unavailable_type": type(value).__name__}
    return {"unavailable_type": type(value).__name__}


def make_decision(
    stage: str,
    decision: str,
    outcome: str,
    **kwargs: Any,
) -> OperationalDecision | None:
    """Fail open when telemetry construction itself encounters an invalid value."""
    try:
        return _make_decision(stage, decision, outcome, **kwargs)
    except Exception:
        return None


def _make_decision(
    stage: str,
    decision: str,
    outcome: str,
    *,
    reason_code: str | None = None,
    action_index: int | None = None,
    unit_index: int | None = None,
    counts: Mapping[str, int] | None = None,
    attributes: Mapping[str, str | int | bool] | None = None,
    details: Mapping[str, str] | None = None,
) -> OperationalDecision | None:
    """Build one safe bounded decision record; invalid telemetry is dropped, never raised."""
    mode = observability_mode()
    if mode == "off":
        return None
    safe_counts = tuple(
        (key[:48], value)
        for key, value in (counts or {}).items()
        if isinstance(key, str) and isinstance(value, int) and value >= 0
    )[:12]
    safe_attributes = (
        tuple(
            (key[:48], value[:96] if isinstance(value, str) else value)
            for key, value in (attributes or {}).items()
            if isinstance(key, str)
            and isinstance(value, (str, int, bool))
            and not isinstance(value, float)
        )[:16]
        if mode in {"diagnostic", "deep"}
        else ()
    )
    safe_details: tuple[tuple[str, str], ...] = ()
    if mode == "deep" and details:
        safe_details = tuple(
            (key, _SECRET_TEXT.sub("[REDACTED]", value)[:_MAX_TRACE_DETAIL_CHARS])
            for key, value in details.items()
            if key in _TRACE_DETAIL_KEYS and isinstance(value, str)
        )[:5]
    safe_stage = stage[:80] if isinstance(stage, str) else "unknown"
    safe_decision = decision[:80] if isinstance(decision, str) else "unknown"
    safe_outcome = outcome[:80] if isinstance(outcome, str) else "unknown"
    safe_reason = (
        reason_code
        if isinstance(reason_code, str)
        and _DECISION_CODE.fullmatch(reason_code)
        and (any(char in reason_code for char in "_.-") or reason_code.isupper())
        else None
    )
    return OperationalDecision(
        safe_stage,
        safe_decision,
        safe_outcome,
        safe_reason,
        action_index if isinstance(action_index, int) and action_index >= 0 else None,
        unit_index if isinstance(unit_index, int) and unit_index >= 0 else None,
        safe_counts,
        safe_attributes,
        safe_details,
    )


@dataclass(frozen=True, slots=True)
class DurationCoverage:
    """Represent the union of known child intervals within one parent wall interval."""

    attributed_ms: float
    unattributed_ms: float
    coverage_pct: float
    overlapping_ms: float


@dataclass(slots=True)
class SpanRecorder:
    """Collect ordered, request-local child intervals without retaining their inputs."""

    origin: float
    monotonic: Callable[[], float]
    spans: tuple[OperationalSpan, ...] = ()

    def add(
        self,
        name: str,
        started: float,
        outcome: OperationalOutcome = OperationalOutcome.COMPLETED,
        error: Exception | None = None,
    ) -> None:
        """Append one elapsed child interval with a deterministic occurrence ordinal in its name."""
        finished = self.monotonic()
        self.spans += (
            OperationalSpan(
                name=name,
                outcome=outcome,
                start_offset_ms=(started - self.origin) * 1000,
                duration_ms=(finished - started) * 1000,
                error_category=type(error).__name__ if error is not None else None,
            ),
        )

    def invoke(self, name: str, operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Measure one semantic, I/O, or repeated boundary while preserving its exceptions."""
        started = self.monotonic()
        try:
            result = operation(*args, **kwargs)
        except Exception as error:
            self.add(name, started, OperationalOutcome.FAILED, error)
            raise
        self.add(name, started)
        return result


def reconcile_duration(
    total_duration_ms: float,
    intervals: tuple[tuple[float, float], ...],
) -> DurationCoverage | None:
    """Union child wall intervals without double counting overlaps.

    Args:
        total_duration_ms: Measured parent wall interval in milliseconds.
        intervals: Child start offsets and durations relative to that parent.

    Returns:
        Coverage and explicit residual, or ``None`` for impossible or malformed timing.
    """
    if not isfinite(total_duration_ms) or total_duration_ms < 0:
        return None
    ordered: list[tuple[float, float]] = []
    sum_durations = 0.0
    for start, duration in intervals:
        if not all(isfinite(value) for value in (start, duration)):
            return None
        if start < 0 or duration < 0 or start + duration > total_duration_ms + 0.001:
            return None
        ordered.append((start, min(total_duration_ms, start + duration)))
        sum_durations += duration
    ordered.sort()
    covered = 0.0
    end = 0.0
    for start, finish in ordered:
        covered += max(0.0, finish - max(start, end))
        end = max(end, finish)
    residual = max(0.0, total_duration_ms - covered)
    return DurationCoverage(
        attributed_ms=covered,
        unattributed_ms=residual,
        coverage_pct=100.0 if total_duration_ms == 0 else 100.0 * covered / total_duration_ms,
        overlapping_ms=max(0.0, sum_durations - covered),
    )


@dataclass(frozen=True, slots=True)
class ProviderCallEvidence:
    """Expose safe metadata for one provider call within an operational stage."""

    name: str
    outcome: OperationalOutcome
    duration_ms: float | None = None
    model: str | None = None
    reasoning_effort: str | None = None
    usage: dict[str, int] | None = None
    error_category: str | None = None
    validation_stage: str | None = None
    validation_code: str | None = None
    attempt_count: int | None = None
    response_id: str | None = None
    provider_status: str | None = None
    incomplete_reason: str | None = None
    output_text_chars: int | None = None
    output_text_bytes: int | None = None
    parse_status: str | None = None
    result_kind: str | None = None
    result_counts: dict[str, int] | None = None
    result_metadata: dict[str, object] | None = None
    start_offset_ms: float | None = None
    ordinal: int | None = None
    substeps: tuple[OperationalSpan, ...] = ()
    input_sizes: dict[str, int] | None = None


@dataclass(frozen=True, slots=True)
class OperationalStage:
    """Expose safe metadata for one meaningful request boundary."""

    name: str
    outcome: OperationalOutcome
    duration_ms: float | None = None
    model: str | None = None
    reasoning_effort: str | None = None
    usage: dict[str, int] | None = None
    estimated_cost_usd: float | None = None
    error_category: str | None = None
    provider_calls: tuple[ProviderCallEvidence, ...] = ()
    start_offset_ms: float | None = None
    substeps: tuple[OperationalSpan, ...] = ()


@dataclass(frozen=True, slots=True)
class OperationalEvidence:
    """Group bounded stage evidence and total monotonic elapsed time for one request."""

    total_duration_ms: float | None = None
    stages: tuple[OperationalStage, ...] = ()
    decisions: tuple[OperationalDecision, ...] = ()
    diagnostic_trace: dict[str, Any] | None = None


def normalize_provider_usage(value: Any) -> dict[str, int] | None:
    """Keep only supplied Responses token counters and represent absent usage honestly.

    Args:
        value: A provider response, usage mapping, or usage-like SDK object.

    Returns:
        A fixed allowlist of non-negative counters, or ``None`` when no usable counters exist.
    """
    usage: Any = value
    if not isinstance(usage, Mapping):
        usage = getattr(value, "usage", None)
    if isinstance(usage, Mapping) and "usage" in usage:
        usage = usage.get("usage")
    if usage is None:
        return None

    def field(source: Any, name: str) -> Any:
        if isinstance(source, Mapping):
            return source.get(name)
        return getattr(source, name, None)

    counters: dict[str, int] = {}
    for name in (
        "input_tokens",
        "cached_input_tokens",
        "cache_write_tokens",
        "output_tokens",
        "reasoning_tokens",
    ):
        raw = field(usage, name)
        if isinstance(raw, int) and raw >= 0:
            counters[name] = raw
    input_details = field(usage, "input_tokens_details")
    cached = field(input_details, "cached_tokens")
    if isinstance(cached, int) and cached >= 0:
        counters["cached_input_tokens"] = cached
    cache_write = field(input_details, "cache_write_tokens")
    if isinstance(cache_write, int) and cache_write >= 0:
        counters["cache_write_tokens"] = cache_write
    output_details = field(usage, "output_tokens_details")
    reasoning = field(output_details, "reasoning_tokens")
    if isinstance(reasoning, int) and reasoning >= 0:
        counters["reasoning_tokens"] = reasoning
    return counters or None
