"""Luna-only production planning. Invalid Luna results fail closed with no secondary model."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from time import perf_counter
from typing import Any

from odyssey_core.experimental_luna_planning import (
    OpenAILunaExperimentalPlanner,
    PlannerEscalation,
)
from odyssey_core.observability import (
    OperationalOutcome,
    OperationalSpan,
    ProviderCallEvidence,
    SpanRecorder,
    normalize_provider_usage,
)
from odyssey_core.request_planning import (
    PlannerClarification,
    PlannerResult,
    RequestPlan,
    RequestPlanningError,
)

LUNA_FIRST_REASONING_EFFORT = "low"
LUNA_PROVIDER_STAGE = "planner.luna"


class LunaFirstRequestPlanner:
    """Single-model validated Luna request planner; no provider fallback."""

    def __init__(self, luna: Any, monotonic: Callable[[], float] = perf_counter) -> None:
        self._luna = luna
        self._monotonic = monotonic
        self.model = "luna-first"
        self.reasoning_effort = LUNA_FIRST_REASONING_EFFORT
        self.last_usage: dict[str, int] | None = None
        self.last_attempt_count = 0
        self.last_response_id: str | None = None
        self.last_provider_status: str | None = None
        self.last_provider_calls: tuple[ProviderCallEvidence, ...] = ()
        self.last_spans: tuple[OperationalSpan, ...] = ()
        self._recorder: SpanRecorder | None = None

    @classmethod
    def from_environment(
        cls, schema: dict[str, Any], current_context: dict[str, str]
    ) -> LunaFirstRequestPlanner:
        """Instantiate Luna only; never create or call Sol."""
        return cls(OpenAILunaExperimentalPlanner.from_environment(schema, current_context))

    def plan(
        self, request: str, conversation_context: Sequence[Mapping[str, str]] = ()
    ) -> PlannerResult:
        """Return one Luna plan/clarification, failing closed on invalid output."""
        if not isinstance(request, str) or not request.strip():
            raise RequestPlanningError("Request text must be non-empty")
        self._reset_evidence()
        self._recorder = SpanRecorder(self._monotonic(), self._monotonic)

        luna_started = self._monotonic()
        try:
            result = (
                self._luna.plan(request, conversation_context)
                if conversation_context
                else self._luna.plan(request)
            )
        except RequestPlanningError as error:
            self._append_call(
                LUNA_PROVIDER_STAGE,
                self._luna,
                OperationalOutcome.FAILED,
                luna_started,
                error,
            )
            self.last_spans = self._recorder.spans
            raise
        except Exception as error:
            self._append_call(
                LUNA_PROVIDER_STAGE,
                self._luna,
                OperationalOutcome.FAILED,
                luna_started,
                error,
            )
            raise
        self._append_call(
            LUNA_PROVIDER_STAGE, self._luna, OperationalOutcome.COMPLETED, luna_started
        )

        if isinstance(result, PlannerEscalation):
            self._sync_final_metadata(self._luna)
            return PlannerClarification("UNREPRESENTABLE_REQUEST")
        if isinstance(result, (RequestPlan, PlannerClarification)):
            self._sync_final_metadata(self._luna)
            return result
        raise TypeError("Luna first pass returned an unsupported planner result")

    def _reset_evidence(self) -> None:
        """Clear request-scoped provider metadata before a new logical planning call."""
        self.last_usage = None
        self.last_attempt_count = 0
        self.last_response_id = None
        self.last_provider_status = None
        self.last_provider_calls = ()
        self.last_spans = ()
        self._recorder = None

    def _append_call(
        self,
        name: str,
        provider: Any,
        outcome: OperationalOutcome,
        started: float,
        error: Exception | None = None,
    ) -> None:
        """Retain bounded per-model evidence without provider payload or prompt content."""
        assert self._recorder is not None
        evidence = ProviderCallEvidence(
            name=name,
            outcome=outcome,
            duration_ms=max(0.0, (self._monotonic() - started) * 1000),
            model=getattr(provider, "model", None),
            reasoning_effort=getattr(provider, "reasoning_effort", None),
            usage=normalize_provider_usage(getattr(provider, "last_usage", None)),
            error_category=(
                getattr(provider, "last_error_category", None)
                or (type(error).__name__ if error is not None else None)
            ),
            validation_stage=getattr(provider, "last_validation_stage", None),
            validation_code=getattr(provider, "last_validation_code", None),
            attempt_count=getattr(provider, "last_attempt_count", 1),
            response_id=getattr(provider, "last_response_id", None),
            provider_status=getattr(provider, "last_provider_status", None),
            incomplete_reason=getattr(provider, "last_incomplete_reason", None),
            output_text_chars=getattr(provider, "last_output_text_chars", None),
            output_text_bytes=getattr(provider, "last_output_text_bytes", None),
            parse_status=getattr(provider, "last_parse_status", None),
            result_kind=getattr(provider, "last_result_kind", None),
            result_counts=getattr(provider, "last_result_counts", None),
            result_metadata=getattr(provider, "last_result_metadata", None),
            start_offset_ms=max(0.0, (started - self._recorder.origin) * 1000),
            ordinal=len(self.last_provider_calls) + 1,
            substeps=getattr(provider, "last_spans", ()),
            input_sizes=getattr(provider, "last_input_sizes", None),
        )
        self.last_provider_calls = (*self.last_provider_calls, evidence)
        self.last_attempt_count = len(self.last_provider_calls)

    def _sync_final_metadata(self, provider: Any) -> None:
        """Expose final-attempt metadata while per-model usage stays in provider-call evidence."""
        self.last_usage = None
        self.last_response_id = getattr(provider, "last_response_id", None)
        self.last_provider_status = getattr(provider, "last_provider_status", None)
