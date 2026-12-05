"""Evidence-based settlement for opt-in synthetic OpenAI Responses tests.

Only a complete response with provider-reported usage and a known model may
settle a reservation. Unknown usage/pricing leaves the original $0.25 held.
Published 2026-11-14 standard text rates, with an extra 10% conservative uplift.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from typing import Any, Mapping

# USD per 1 million tokens: ordinary input, cached input, output.
RATE_USD_PER_MILLION = {
    "gpt-5.6-luna": (Decimal("0.20"), Decimal("0.02"), Decimal("1.20")),
    "gpt-5.6-sol": (Decimal("4.00"), Decimal("0.40"), Decimal("20.00")),
}
SOURCE_URLS = {
    "gpt-5.6-luna": "https://developers.openai.com/api/docs/models/gpt-5.6-luna",
    "gpt-5.6-sol": "https://developers.openai.com/api/docs/models/gpt-5.6-sol",
}
UPLIFT = Decimal("1.10")
MAX_SETTLEMENT = 250_000
_PROCESS_LOCK = threading.RLock()


def _field(record: Any, key: str) -> Any:
    if isinstance(record, Mapping):
        return record.get(key)
    return getattr(record, key, None)


def observed_usage(response: Any, requested_model: str) -> tuple[str, dict[str, int], str | None] | None:
    """Return verifiable model/usage only, never infer usage from a prompt."""
    model = _field(response, "model")
    if model != requested_model or model not in RATE_USD_PER_MILLION:
        return None
    raw = _field(response, "usage")
    if raw is None:
        return None
    values = {}
    for key in ("input_tokens", "output_tokens"):
        value = _field(raw, key)
        if type(value) is not int or value < 0:
            return None
        values[key] = value
    cached = _field(raw, "cached_input_tokens")
    if cached is None:
        cached = _field(_field(raw, "input_tokens_details"), "cached_tokens")
    if cached is None:
        return None  # absent usage detail is not a proven zero
    if type(cached) is not int or cached < 0 or cached > values["input_tokens"]:
        return None
    values["cached_input_tokens"] = cached
    if (type(_field(raw, "cache_write_tokens")) is int
            and _field(raw, "cache_write_tokens") > 0):
        return None  # extra billable dimension without price evidence
    response_id = _field(response, "id")
    if response_id is None:
        response_id = _field(response, "response_id")
    if response_id is not None and (not isinstance(response_id, str) or len(response_id) > 200):
        return None
    return model, values, response_id


def conservative_cost_micros(model: str, usage: Mapping[str, Any]) -> int | None:
    """Upper-bound text-token cost in micro-USD with an additional 10% buffer.

    Does not undercharge cached tokens, use a lower batch rate, or account for
    special long-context pricing. Unknown/unpriced dimensions remain on hold.
    """
    if model not in RATE_USD_PER_MILLION:
        return None
    a, b, o = (usage.get("input_tokens"), usage.get("cached_input_tokens"), usage.get("output_tokens"))
    if any(type(x) is not int or x < 0 for x in (a, b, o)):
        return None
    if b > a or a > 272_000:  # Avoid Sol long-context pricing regime.
        return None
    ordinary, cached, output = RATE_USD_PER_MILLION[model]
    micro = (
        (a - b) * ordinary + b * cached + o * output
    ) * UPLIFT  # USD/million * tokens is micro-USD.
    if micro > MAX_SETTLEMENT:
        return None  # Never write a synthetic settlement > original reservation.
    return max(1, int(micro.to_integral_value(rounding=ROUND_CEILING)))


def record_settlement(
    receipts: Path,
    attempt_id: str,
    model: str,
    usage: Mapping[str, Any],
    *,
    response_id: str | None = None,
    evidence: Mapping[str, Any] | None = None,
) -> bool:
    """Append one atomic settlement under the *same lock* as budget reservation.

    Returns False if no priced usage. Raises for ledger corruption or an
    attempt that has not been reserved; leaves the reservation untouched.
    """
    from tests.recovery_provider_guard.guard import _load_events  # lazy to avoid import cycle

    micros = conservative_cost_micros(model, usage)
    if micros is None:
        return False
    if not isinstance(attempt_id, str) or not attempt_id or len(attempt_id) > 128:
        raise ValueError("invalid attempt identity")
    if response_id is not None and (
        not isinstance(response_id, str) or not response_id.startswith("resp_")
    ):
        raise ValueError("invalid response evidence")
    lock = receipts / ".ledger-lock"
    with _PROCESS_LOCK:
        acquired = False
        for _ in range(200):
            try:
                lock.mkdir(mode=0o700)
                acquired = True
                break
            except FileExistsError:
                time.sleep(0.01)
        if not acquired:
            raise RuntimeError("synthetic settlement lock unavailable")
        try:
            entries = _load_events(receipts)
            pending = [e for e in entries if e["attempt_id"] == attempt_id and e["kind"] == "reserved"]
            settled = [e for e in entries if e["attempt_id"] == attempt_id and e["kind"] == "settled"]
            if len(pending) != 1 or len(settled) > 1:
                raise ValueError("invalid settlement attempt state")
            if settled:
                return False  # never settle twice
            event: dict[str, Any] = {
                "sequence": len(entries) + 1,
                "kind": "settled",
                "attempt_id": attempt_id,
                "micros": micros,
                "model": model,
                "usage": {key: int(usage[key]) for key in ("input_tokens", "cached_input_tokens", "output_tokens")},
                "basis": "provider_usage_official_standard_rates_plus_10pct_upper_bound",
                "observed_at": datetime.now(timezone.utc).isoformat(),
            }
            if response_id:
                event["response_id"] = response_id
            if evidence:
                # Only whitelisted, non-secret correlation fields.
                allowed = {"n8n_execution_id", "n8n_stage_index", "n8n_data_sha256"}
                event["evidence"] = {key: value for key, value in evidence.items() if key in allowed}
            temporary = receipts / f".event-{uuid.uuid4()}.tmp"
            final = receipts / f"event-{uuid.uuid4()}.json"
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(event, out, separators=(",", ":"))
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, final)
            dir_fd = os.open(receipts, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
            return True
        finally:
            lock.rmdir()


def try_settle_response(
    receipts: Path,
    identity: str,
    expected_model: str,
    response: Any,
    request_payload: Mapping[str, Any],
) -> None:
    """Never turn a successful model response into a product error."""
    # Local function calls are billed as ordinary model tokens, unlike hosted tools.
    tools = request_payload.get("tools") or []
    if request_payload.get("web_search_options") or any(
        not isinstance(tool, Mapping) or tool.get("type") != "function" for tool in tools
    ):
        return
    if request_payload.get("service_tier") not in (None, "auto", "default", "flex"):
        return
    details = observed_usage(response, expected_model)
    if details is None:
        return
    model, usage, response_id = details
    try:
        record_settlement(receipts, identity, model, usage, response_id=response_id)
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        # Reservation remains pending and fully counts toward the cap.
        print(f"synthetic_settlement_deferred:{type(error).__name__}", file=sys.stderr)


class ObservedHTTPResponse:
    """Wrap urllib's real HTTPResponse without consuming it prematurely."""
    def __init__(self, response: Any, receipts: Path, identity: str, model: str, request_payload: dict):
        self._response = response
        self._receipts = receipts
        self._identity = identity
        self._model = model
        self._request = request_payload
        self._read_complete = False

    def __enter__(self):
        self._response.__enter__()
        return self

    def __exit__(self, *args):
        return self._response.__exit__(*args)

    def __getattr__(self, key: str):
        return getattr(self._response, key)

    def read(self, *args, **kwargs):
        data = self._response.read(*args, **kwargs)
        # Only a complete, unbounded read can carry trustworthy usage.
        size = args[0] if args else kwargs.get("amt", -1)
        if not self._read_complete and size in (-1, None) and isinstance(data, bytes):
            self._read_complete = True
            try:
                response = json.loads(data)
            except (ValueError, TypeError):
                return data
            try_settle_response(self._receipts, self._identity, self._model, response, self._request)
        return data
