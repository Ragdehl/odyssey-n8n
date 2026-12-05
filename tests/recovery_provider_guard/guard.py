"""Fail-closed, opt-in provider interception for synthetic runtime processes.

This module is deliberately installed only by ``odyssey_runtime.__main__`` when
the explicit synthetic guard switch is set. It shares the append-only event
shape used by the cleanroom ledger, but requires caller-supplied fixture paths.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from tests.recovery_provider_guard.settlements import ObservedHTTPResponse, try_settle_response

RESERVATION_MICROS = 250_000
# User authorized an additional USD 5 on 2026-11-24: cumulative cap USD 12.
# Authorization file and atomic receipt ledger may always impose a lower cap.
MAX_CAP_MICROS = 13_000_000  # 03/12/2026: user authorized resuming with available API funds; USD 1 additional margin.
DEFAULT_MAX_CALLS = 5
MAX_CALLS = 12
MAX_REQUEST_BYTES = 256_000
MAX_OUTPUT_TOKENS = 4096
ALLOWED_MODELS = frozenset({"gpt-5.6-sol", "gpt-5.6-luna"})
_PROCESS_LOCK = threading.RLock()


def _fail() -> None:
    raise RuntimeError("synthetic_provider_budget_guard_rejected")


def _configured_max_calls() -> int:
    value = os.environ.get("ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS")
    if value is None:
        return DEFAULT_MAX_CALLS
    try:
        limit = int(value)
    except ValueError:
        _fail()
    if not 0 <= limit <= MAX_CALLS:
        _fail()
    # The larger ceiling is restricted to the explicitly selected synthetic
    # integrated WRITE path. All other guarded processes retain the default cap.
    if limit > DEFAULT_MAX_CALLS and os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") != "1":
        _fail()
    return limit


def _authorized_decimal(value: Any, expected: str) -> bool:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return False
    try:
        return Decimal(str(value)) == Decimal(expected)
    except (InvalidOperation, ValueError):
        return False


def _validated_cap_micros(auth: Any) -> int:
    if not isinstance(auth, dict):
        _fail()
    cap = auth.get("cleanroom_new_spend_cap_usd")
    incremental = auth.get("incremental_authorized_usd")
    if (
        isinstance(cap, bool)
        or not isinstance(cap, (str, int, float, Decimal))
        or isinstance(incremental, bool)
        or not isinstance(incremental, (str, int, float, Decimal))
    ):
        _fail()
    try:
        cap_decimal = Decimal(str(cap))
        incremental_decimal = Decimal(str(incremental))
        cap_micros = cap_decimal * 1_000_000
        if (
            not cap_decimal.is_finite()
            or cap_micros != cap_micros.to_integral_value()
            or cap_micros <= 0
            or not incremental_decimal.is_finite()
            or incremental_decimal != cap_decimal
        ):
            _fail()
        # The runtime hard limit is owned by code, not by a potentially stale
        # authorization file. Larger prior authorizations remain bounded here.
        return min(int(cap_micros), MAX_CAP_MICROS)
    except (InvalidOperation, ValueError):
        _fail()


def _validate_payload(payload: Any, size: int) -> None:
    if size < 1 or size > MAX_REQUEST_BYTES or not isinstance(payload, dict):
        _fail()
    model = payload.get("model")
    tokens = payload.get("max_output_tokens")
    if (
        model not in ALLOWED_MODELS
        or not isinstance(tokens, int)
        or isinstance(tokens, bool)
        or not 1 <= tokens <= MAX_OUTPUT_TOKENS
    ):
        _fail()


def _load_events(receipts: Path) -> list[dict[str, Any]]:
    events = []
    for file in sorted(receipts.glob("event-*.json")):
        if not re.fullmatch(r"event-[0-9a-f-]+\.json", file.name):
            _fail()
        event = json.loads(file.read_text(encoding="utf-8"))
        if (
            not isinstance(event, dict)
            or event.get("kind") not in {"reserved", "settled"}
            or not isinstance(event.get("micros"), int)
            or event["micros"] < 0
            or not isinstance(event.get("sequence"), int)
            or not isinstance(event.get("attempt_id"), str)
        ):
            _fail()
        events.append(event)
    events.sort(key=lambda event: event["sequence"])
    if any(event["sequence"] != index + 1 for index, event in enumerate(events)):
        _fail()
    return events


def _reserve(
    receipts: Path,
    authorization: Path,
    attempt_id: str,
    baseline_sequence: int,
    max_new_calls: int = DEFAULT_MAX_CALLS,
) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", attempt_id):
        _fail()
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
            _fail()
        try:
            auth = json.loads(authorization.read_text(encoding="utf-8"))
            if (
                not isinstance(auth, dict)
                or auth.get("schema") != "odyssey-cleanroom-budget-authorization-v1"
                or not _authorized_decimal(auth.get("minimum_attempt_reservation_usd"), "0.25")
                or auth.get("new_spend_requires_atomic_ledger_update") is not True
            ):
                _fail()
            cap_micros = _validated_cap_micros(auth)
            events = _load_events(receipts)
            states: dict[str, str] = {}
            held = spent = 0
            for event in events:
                key = event["attempt_id"]
                if event["kind"] == "reserved":
                    if key in states or event["micros"] != RESERVATION_MICROS:
                        _fail()
                    states[key] = "pending"
                    held += event["micros"]
                else:
                    if states.get(key) != "pending" or event["micros"] > RESERVATION_MICROS:
                        _fail()
                    states[key] = "settled"
                    held -= RESERVATION_MICROS
                    spent += event["micros"]
            if attempt_id in states:
                if states[attempt_id] == "pending":
                    return  # retry/replay of this identity never adds a reservation
                _fail()
            new_reservations = sum(
                1
                for event in events
                if event["kind"] == "reserved" and event["sequence"] > baseline_sequence
            )
            if new_reservations >= max_new_calls:
                _fail()
            if spent + held + RESERVATION_MICROS > cap_micros:
                _fail()
            event = {
                "sequence": len(events) + 1,
                "kind": "reserved",
                "attempt_id": attempt_id,
                "micros": RESERVATION_MICROS,
            }
            temp = receipts / f".event-{uuid.uuid4()}.tmp"
            final = receipts / f"event-{uuid.uuid4()}.json"
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(event, handle, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, final)
            fd = os.open(receipts, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            lock.rmdir()


def install(*, sdk_module: Any | None = None, url_module: Any = urllib.request) -> None:
    """Install guards into this synthetic process; paths are mandatory and have no defaults."""
    if os.environ.get("ODYSSEY_SYNTHETIC_PROVIDER_GUARD") != "1":
        return
    auth_value, receipts_value = (
        os.environ.get("ODYSSEY_SYNTHETIC_BUDGET_AUTHORIZATION"),
        os.environ.get("ODYSSEY_SYNTHETIC_BUDGET_RECEIPTS"),
    )
    if not auth_value or not receipts_value:
        _fail()
    authorization, receipts = Path(auth_value), Path(receipts_value)
    if not authorization.is_file() or not receipts.is_dir():
        _fail()
    os.chmod(receipts, 0o700)
    baseline_sequence = max((event["sequence"] for event in _load_events(receipts)), default=0)
    max_new_calls = _configured_max_calls()

    def guarded(payload: Any, size: int, headers: Any = None) -> str:
        _validate_payload(payload, size)
        header_value = None
        if headers is not None:
            normalized = {str(key).casefold(): value for key, value in headers.items()}
            header_value = normalized.get("idempotency-key") or normalized.get(
                "x-odyssey-attempt-id"
            )
        identity = header_value or f"synthetic-{uuid.uuid4().hex}"
        _reserve(receipts, authorization, identity, baseline_sequence, max_new_calls)
        return identity

    original_urlopen = url_module.urlopen
    if not getattr(original_urlopen, "_odyssey_guarded", False):

        def guarded_urlopen(request: Any, *args: Any, **kwargs: Any) -> Any:
            url = request.full_url if isinstance(request, urllib.request.Request) else str(request)
            if urlparse(url).hostname == "api.openai.com":
                if (
                    urlparse(url).path != "/v1/responses"
                    or (
                        request.get_method()
                        if isinstance(request, urllib.request.Request)
                        else "GET"
                    )
                    != "POST"
                ):
                    _fail()
                raw = request.data if isinstance(request, urllib.request.Request) else None
                try:
                    payload = json.loads(raw or b"")
                except (ValueError, TypeError):
                    _fail()
                identity = guarded(payload, len(raw or b""), request.headers)
                response = original_urlopen(request, *args, **kwargs)
                if hasattr(response, "read") and hasattr(response, "__enter__"):
                    return ObservedHTTPResponse(response, receipts, identity, payload["model"], payload)
                return response
            return original_urlopen(request, *args, **kwargs)

        guarded_urlopen._odyssey_guarded = True  # type: ignore[attr-defined]
        url_module.urlopen = guarded_urlopen

    if sdk_module is None:
        try:
            import openai as sdk_module  # type: ignore[no-redef]
        except ImportError:
            _fail()
    resource = getattr(getattr(sdk_module, "resources", None), "responses", None)
    response_type = getattr(resource, "Responses", None)
    if response_type is None:
        try:
            from openai.resources.responses.responses import Responses as response_type
        except ImportError:
            _fail()
    original_create = response_type.create
    if not getattr(original_create, "_odyssey_guarded", False):

        def guarded_create(self: Any, *args: Any, **kwargs: Any) -> Any:
            payload = dict(kwargs)
            headers = payload.pop("extra_headers", None)
            try:
                size = len(json.dumps(payload, separators=(",", ":")).encode())
            except (TypeError, ValueError):
                _fail()
            identity = guarded(payload, size, headers)
            response = original_create(self, *args, **kwargs)
            try_settle_response(receipts, identity, payload["model"], response, payload)
            return response

        guarded_create._odyssey_guarded = True  # type: ignore[attr-defined]
        response_type.create = guarded_create
