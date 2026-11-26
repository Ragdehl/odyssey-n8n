"""Provider-free validation for bounded atomic-fact locator selection."""

import json
import urllib.request

import pytest

from odyssey_core.fact_selection import (
    FactCandidate,
    FactSelectionError,
    OpenAILunaFactSelector,
    validate_fact_selection,
)
from tests.recovery_provider_guard.guard import _validate_payload


def test_live_selector_payload_meets_synthetic_provider_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the real selector request inside the same bounded provider contract as the planner."""
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    captured: list[tuple[object, int]] = []

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "usage": {"input_tokens": 1, "output_tokens": 2},
                    "output": [
                        {
                            "type": "message",
                            "content": [
                                {"type": "output_text", "text": '{"outcome":"NO_MATCH","locator":null}'}
                            ],
                        }
                    ],
                }
            ).encode()

    def fake_urlopen(request: urllib.request.Request, *, timeout: int) -> Response:
        assert timeout == 120
        payload = json.loads(request.data or b"{}")
        size = len(request.data or b"")
        _validate_payload(payload, size)
        captured.append((payload, size))
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    selector = OpenAILunaFactSelector()
    selector.select("book-1", "is signed", (FactCandidate("R1:0", "Signed."),))

    assert len(captured) == 1
    payload, _size = captured[0]
    assert payload["max_output_tokens"] == 128


def test_selector_accepts_only_supplied_match_locator() -> None:
    """Allow a match only when it selects exactly one offered locator."""
    candidates = (FactCandidate("R1:0", "Works at Airbus."),)
    assert (
        validate_fact_selection({"outcome": "MATCH", "locator": "R1:0"}, candidates).locator
        == "R1:0"
    )
    with pytest.raises(FactSelectionError, match="unknown"):
        validate_fact_selection({"outcome": "MATCH", "locator": "invented"}, candidates)


@pytest.mark.parametrize("outcome", ["NO_MATCH", "AMBIGUOUS"])
def test_non_match_selector_outcomes_cannot_smuggle_a_locator(outcome: str) -> None:
    """Keep no-match and ambiguity fail-closed and locator-free."""
    assert validate_fact_selection({"outcome": outcome, "locator": None}, ()).outcome == outcome
    with pytest.raises(FactSelectionError):
        validate_fact_selection({"outcome": outcome, "locator": "R1:0"}, ())
