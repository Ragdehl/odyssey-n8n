"""Persistent local HTTP adapter for n8n-to-Core requests."""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit

from odyssey_core.calendar_queries import CalendarQueryError
from odyssey_core.conversations import ConversationError
from odyssey_core.direct_note_mutations import DirectNoteMutationError
from odyssey_core.forge import ForgeError
from odyssey_core.identity_boundary import (
    AuthenticatedActorContext,
    ExternalPrincipal,
    IdentityBoundaryError,
)
from odyssey_core.local_conversations import ConversationActiveError
from odyssey_core.note_queries import NotesQueryError, StaleCursorError
from odyssey_core.reminders import ReminderError

from .composition import NotesTelemetryError, RuntimeComposition
from .conversation_agents import AddressedAgentError
from .delivery_results import DeliveryResultError
from .insights import InsightsError, InsightsProviderUnavailable
from .note_origins import NoteOriginError
from .reminders import OPERATIONS as REMINDER_OPERATIONS
from .serialization import operational_to_response

MAX_REQUEST_BYTES = 1_048_576
_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_ATTACHMENT_PATTERN = re.compile(r"[0-9a-f]{24}\.webp")
_JSON_HTML_ESCAPES = str.maketrans(
    {
        "&": "\\u0026",
        "<": "\\u003c",
        ">": "\\u003e",
        "\u2028": "\\u2028",
        "\u2029": "\\u2029",
    }
)


def serve(runtime: RuntimeComposition, host: str = "127.0.0.1", port: int = 8765) -> None:
    """Serve the bounded runtime contract until the process receives a shutdown signal.

    HTTP requests are handled concurrently so long planning does not block independent Notes,
    conversation, or health reads. RuntimeComposition separately serializes product executions,
    preserving the existing single-writer Git/mutation/index-refresh contract.

    Args:
        runtime: Long-lived Core composition to invoke.
        host: Explicit bind address; deployment should use the Docker bridge interface for n8n.
        port: Local TCP port for the adapter.

    Raises:
        OSError: If the address cannot be bound or the server cannot run.
    """
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    handler = _handler_for(runtime)
    with ThreadingHTTPServer((host, port), handler) as server:
        server.serve_forever()


def _handler_for(runtime: RuntimeComposition) -> type[BaseHTTPRequestHandler]:
    """Create an HTTP handler closed over one explicit runtime composition."""

    class RuntimeHandler(BaseHTTPRequestHandler):
        """Handle only the health check and JSON execute endpoint."""

        server_version = "OdysseyRuntime/1.0"

        def do_GET(self) -> None:  # noqa: N802
            """Return a bounded readiness response for the health endpoint."""
            if self.path == "/healthz":
                self._write_json(HTTPStatus.OK, {"ok": True, "service": "odyssey-runtime"})
                return
            self._write_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            """Validate and dispatch one runtime request."""
            parsed = urlsplit(self.path)
            if parsed.path in {"/conversation/main", "/conversation/load"}:
                try:
                    payload = self._read_payload()
                    actor = self._identity_from_payload(payload)
                    allowed = {
                        "operation",
                        "limit",
                        "before",
                        "request_id",
                        "conversation_id",
                        "authenticated_actor",
                        "external_principal",
                    }
                    if set(payload) - allowed:
                        raise ValueError("main payload is invalid")
                    conversation_id = payload.get("conversation_id", "main")
                    if parsed.path == "/conversation/load":
                        if "conversation_id" not in payload:
                            raise ValueError("conversation id is required")
                        response = runtime.load_conversation(
                            conversation_id,
                            *actor,
                            limit=payload.get("limit", 40),
                            before=payload.get("before"),
                            request_id=payload.get("request_id"),
                        )
                    else:
                        if conversation_id != "main":
                            response = runtime.load_conversation(
                                conversation_id,
                                *actor,
                                limit=payload.get("limit", 40),
                                before=payload.get("before"),
                            )
                        else:
                            response = runtime.main_conversation(
                                *actor,
                                conversation_id=conversation_id,
                                limit=payload.get("limit"),
                                before=payload.get("before"),
                            )
                    self._write_json(HTTPStatus.OK, response)
                except (ConversationError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path in {"/conversation/create", "/conversation/list"}:
                try:
                    payload = self._read_payload()
                    actor = self._identity_from_payload(payload)
                    allowed = {"operation", "authenticated_actor", "external_principal"}
                    if parsed.path == "/conversation/create":
                        allowed.add("conversation_id")
                    else:
                        allowed.add("welcome_language")
                        allowed.add("allow_existing_account_welcome")
                        allowed.add("include_archived")
                    if set(payload) - allowed:
                        raise ValueError("conversation payload is invalid")
                    include_archived = payload.get("include_archived", False)
                    if not isinstance(include_archived, bool):
                        raise ValueError("archive filter is invalid")
                    existing_welcome = payload.get("allow_existing_account_welcome", False)
                    if not isinstance(existing_welcome, bool):
                        raise ValueError("existing-account welcome flag is invalid")
                    if existing_welcome and (
                        parsed.path != "/conversation/list" or "welcome_language" not in payload
                    ):
                        raise ValueError("existing-account welcome flag is invalid")
                    response = (
                        runtime.create_conversation(
                            *actor, conversation_id=payload.get("conversation_id")
                        )
                        if parsed.path == "/conversation/create"
                        else runtime.list_conversations_with_welcome(
                            payload["welcome_language"],
                            *actor,
                            allow_existing_account=existing_welcome,
                        )
                        if "welcome_language" in payload
                        else {
                            "conversations": runtime.list_conversations(
                                *actor, include_archived=include_archived
                            )
                        }
                    )
                    self._write_json(HTTPStatus.OK, response)
                except (ConversationError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path in {"/conversation/archive", "/conversation/restore"}:
                try:
                    payload = self._read_payload()
                    allowed = {
                        "operation",
                        "conversation_id",
                        "authenticated_actor",
                        "external_principal",
                    }
                    if set(payload) - allowed or not isinstance(
                        payload.get("conversation_id"), str
                    ):
                        raise ValueError("archive payload is invalid")
                    actor = self._identity_from_payload(payload)
                    response = (
                        runtime.restore_conversation(payload["conversation_id"], *actor)
                        if parsed.path == "/conversation/restore"
                        else runtime.archive_conversation(payload["conversation_id"], *actor)
                    )
                    self._write_json(HTTPStatus.OK, response)
                except ConversationActiveError:
                    self._write_json(HTTPStatus.CONFLICT, {"error": "conversation is still active"})
                except (ConversationError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path == "/conversation/preferences":
                try:
                    payload = self._read_payload()
                    allowed = {"operation", "language", "authenticated_actor", "external_principal"}
                    if set(payload) - allowed or (
                        "language" in payload and not isinstance(payload["language"], str)
                    ):
                        raise ValueError("preferences payload is invalid")
                    self._write_json(
                        HTTPStatus.OK,
                        runtime.interface_language(
                            *self._identity_from_payload(payload), language=payload.get("language")
                        ),
                    )
                except (ConversationError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path == "/conversation/progress":
                try:
                    payload = self._read_payload()
                    allowed = {
                        "operation",
                        "request_id",
                        "authenticated_actor",
                        "external_principal",
                    }
                    if set(payload) - allowed or "request_id" not in payload:
                        raise ValueError("progress payload is invalid")
                    request_id = payload["request_id"]
                    if (
                        not isinstance(request_id, str)
                        or _REQUEST_ID_PATTERN.fullmatch(request_id) is None
                    ):
                        raise ValueError("progress request_id is invalid")
                    self._write_json(
                        HTTPStatus.OK,
                        runtime.product_progress(request_id, *self._identity_from_payload(payload)),
                    )
                except (IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path == "/conversation/cancel":
                try:
                    payload = self._read_payload()
                    allowed = {
                        "operation",
                        "conversation_id",
                        "request_id",
                        "authenticated_actor",
                        "external_principal",
                    }
                    conversation_id = payload.get("conversation_id")
                    request_id = payload.get("request_id")
                    if (
                        set(payload) - allowed
                        or not isinstance(conversation_id, str)
                        or _REQUEST_ID_PATTERN.fullmatch(conversation_id) is None
                        or not isinstance(request_id, str)
                        or _REQUEST_ID_PATTERN.fullmatch(request_id) is None
                    ):
                        raise ValueError("cancel payload is invalid")
                    self._write_json(
                        HTTPStatus.OK,
                        runtime.cancel_product_request(
                            conversation_id, request_id, *self._identity_from_payload(payload)
                        ),
                    )
                except (IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path == "/conversation/turn":
                try:
                    payload = self._read_payload()
                    allowed = {
                        "operation",
                        "conversation_id",
                        "request_id",
                        "role",
                        "text",
                        "status",
                        "request_detail",
                        "note_result_snapshot",
                        "speaker_id",
                        "feedback_report",
                        "presentations",
                        "authenticated_actor",
                        "external_principal",
                    }
                    if set(payload) - allowed or not all(
                        key in payload for key in ("conversation_id", "request_id", "role", "text")
                    ):
                        raise ValueError("turn payload is invalid")
                    self._write_json(
                        HTTPStatus.OK,
                        runtime.append_conversation_turn(
                            payload["conversation_id"],
                            payload["request_id"],
                            payload["role"],
                            payload["text"],
                            payload.get("status"),
                            payload.get("request_detail"),
                            payload.get("note_result_snapshot"),
                            *self._identity_from_payload(payload),
                            speaker_id=payload.get("speaker_id"),
                            feedback_report=payload.get("feedback_report"),
                            presentations=payload.get("presentations"),
                        ),
                    )
                except (ConversationError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path == "/conversation/feedback":
                try:
                    payload = self._read_payload()
                    allowed = {
                        "operation",
                        "conversation_id",
                        "request_id",
                        "feedback_report",
                        "unit_id",
                        "authenticated_actor",
                        "external_principal",
                    }
                    conversation_id = payload.get("conversation_id")
                    request_id = payload.get("request_id")
                    report = payload.get("feedback_report")
                    if (
                        set(payload) - allowed
                        or not isinstance(conversation_id, str)
                        or _REQUEST_ID_PATTERN.fullmatch(conversation_id) is None
                        or not isinstance(request_id, str)
                        or _REQUEST_ID_PATTERN.fullmatch(request_id) is None
                        or not isinstance(report, str)
                        or len(report.encode("utf-8")) > 8192
                    ):
                        raise ValueError("feedback payload is invalid")
                    unit_id = payload.get("unit_id")
                    if unit_id is not None and (
                        not isinstance(unit_id, str)
                        or _REQUEST_ID_PATTERN.fullmatch(unit_id) is None
                    ):
                        raise ValueError("feedback unit_id is invalid")
                    self._write_json(
                        HTTPStatus.OK,
                        runtime.update_conversation_feedback(
                            conversation_id,
                            request_id,
                            report,
                            *self._identity_from_payload(payload),
                            unit_id=unit_id,
                        ),
                    )
                except (ConversationError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid conversation request"}
                    )
                return
            if parsed.path == "/calendar":
                try:
                    payload = self._read_payload()
                    operation = payload.pop("operation", None)
                    if operation not in {"month", "day", "schedule", "actionable"}:
                        raise ValueError("Calendar operation is invalid")
                    actor_payload = {
                        key: payload.pop(key)
                        for key in ("authenticated_actor", "external_principal")
                        if key in payload
                    }
                    actor = self._identity_from_payload(actor_payload)
                    self._write_json(HTTPStatus.OK, runtime.calendar(operation, payload, *actor))
                except (CalendarQueryError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(HTTPStatus.BAD_REQUEST, {"error": "invalid calendar request"})
                return
            if parsed.path == "/reminders":
                try:
                    payload = self._read_payload()
                    operation = payload.pop("operation", None)
                    if operation not in REMINDER_OPERATIONS:
                        raise ValueError("Reminder operation is invalid")
                    actor_payload = {
                        key: payload.pop(key)
                        for key in ("authenticated_actor", "external_principal")
                        if key in payload
                    }
                    actor = self._identity_from_payload(actor_payload)
                    self._write_json(HTTPStatus.OK, runtime.reminders(operation, payload, *actor))
                except ReminderError as error:
                    self._write_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "invalid reminder request", "detail": str(error)},
                    )
                except (CalendarQueryError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(HTTPStatus.BAD_REQUEST, {"error": "invalid reminder request"})
                return
            if parsed.path == "/insights":
                try:
                    payload = self._read_payload()
                    operation = payload.pop("operation", None)
                    if not isinstance(operation, str):
                        raise ValueError("Insights operation is invalid")
                    actor_payload = {
                        key: payload.pop(key)
                        for key in ("authenticated_actor", "external_principal")
                        if key in payload
                    }
                    actor = self._identity_from_payload(actor_payload)
                    self._write_json(HTTPStatus.OK, runtime.insights(operation, payload, *actor))
                except InsightsProviderUnavailable:
                    self._write_json(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {
                            "error": "insights_unavailable",
                            "message": "No se pudo preparar esta gráfica.",
                        },
                    )
                except (InsightsError, IdentityBoundaryError, TypeError, ValueError):
                    self._write_json(HTTPStatus.BAD_REQUEST, {"error": "invalid insights request"})
                return
            if parsed.path == "/notes":
                try:
                    payload = self._read_payload()
                    operation = payload.pop("operation", None)
                    if operation not in {
                        "capabilities",
                        "query",
                        "query_batch",
                        "intelligent",
                        "reference_atlas_search",
                        "detail",
                        "backlinks",
                        "hierarchy",
                        "delete_fact",
                        "delete_note",
                        "edit_metadata",
                        "update_fact_reference",
                        "anchor_fact_span",
                        "create_note_for_reference",
                        "undo_create_note_for_reference",
                        "undo_reference_creation",
                        "undo_editorial_edit",
                        "forge_begin",
                        "forge_load",
                        "forge_update",
                        "forge_approve",
                        "forge_publish",
                        "forge_turn",
                        "forge_translate",
                        "forge_case",
                        "forge_decide",
                        "review_open",
                        "review_load",
                        "review_state",
                        "conversation_agent",
                        "follow_up",
                        "olimpo_agents",
                        "gaia_begin",
                        "gaia_load",
                        "gaia_update",
                        "gaia_turn",
                        "gaia_simulate",
                        "gaia_save",
                        "gaia_close",
                        "agent_activation",
                        "link_preview",
                        "upload_note_asset",
                        "asset_sources",
                        "remove_rich_block",
                        "insert_rich_block",
                        "edit_note_content",
                        "agent_space",
                        "agent_instance",
                        "agent_types",
                        "personal_agent_permissions",
                        "personal_agent_delete",
                        "agent_memory",
                        "agent_chat_begin",
                        "agent_chat_turn",
                        "agent_chat_decide",
                        "mnemosyne_state",
                        "mnemosyne_settings",
                        "mnemosyne_dismiss",
                        "mnemosyne_answer",
                        "mnemosyne_read",
                    }:
                        raise ValueError("Notes operation is invalid")
                    actor_payload = {
                        key: payload.pop(key)
                        for key in ("authenticated_actor", "external_principal")
                        if key in payload
                    }
                    actor = self._identity_from_payload(actor_payload)
                    notes_started = perf_counter()
                    notes_response = runtime.notes(operation, payload, *actor)
                    if "operational" in notes_response:
                        notes_response = {
                            **notes_response,
                            "operational": {
                                **notes_response["operational"],
                                "product_execution_duration_ms": max(
                                    0.0, (perf_counter() - notes_started) * 1000
                                ),
                            },
                        }
                    self._write_json(HTTPStatus.OK, notes_response)
                except StaleCursorError:
                    self._write_json(HTTPStatus.CONFLICT, {"error": "STALE_CURSOR"})
                except DirectNoteMutationError as error:
                    self._write_json(HTTPStatus.CONFLICT, {"error": error.code})
                except ForgeError as error:
                    self._write_json(HTTPStatus.CONFLICT, {"error": str(error)})
                except NotesTelemetryError as error:
                    self._write_json(
                        HTTPStatus.BAD_REQUEST
                        if error.bad_request
                        else HTTPStatus.INTERNAL_SERVER_ERROR,
                        {
                            "error": "invalid notes request"
                            if error.bad_request
                            else "runtime failure",
                            "operational": operational_to_response(error.operational),
                        },
                    )
                except (IdentityBoundaryError, NotesQueryError, TypeError, ValueError):
                    self._write_json(HTTPStatus.BAD_REQUEST, {"error": "invalid notes request"})
                return
            if parsed.path != "/execute":
                self._write_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            try:
                payload = self._read_payload()
                if not isinstance(payload, dict) or not {"request"}.issubset(payload):
                    raise ValueError("request payload has unsupported fields")
                allowed = {
                    "request",
                    "request_id",
                    "conversation_id",
                    "addressed_agent",
                    "origin_note_id",
                    "attachments",
                    "authenticated_actor",
                    "external_principal",
                }
                if set(payload) - allowed:
                    raise ValueError("request payload has unsupported fields")
                if "authenticated_actor" in payload and "external_principal" in payload:
                    raise ValueError("request identity fields are mutually exclusive")
                request = payload["request"]
                if not isinstance(request, str) or not request.strip():
                    raise ValueError("request must be a non-empty string")
                request_id = payload.get("request_id")
                if request_id is not None and (
                    not isinstance(request_id, str)
                    or _REQUEST_ID_PATTERN.fullmatch(request_id) is None
                ):
                    raise ValueError("request_id must be a safe non-empty identifier")
                conversation_id = payload.get("conversation_id")
                if conversation_id is not None and (
                    not isinstance(conversation_id, str)
                    or _REQUEST_ID_PATTERN.fullmatch(conversation_id) is None
                ):
                    raise ValueError("conversation_id must be a safe non-empty identifier")
                addressed_agent = payload.get("addressed_agent")
                if "addressed_agent" in payload and (
                    not isinstance(addressed_agent, str)
                    or _REQUEST_ID_PATTERN.fullmatch(addressed_agent) is None
                    or conversation_id is None
                ):
                    raise ValueError("addressed_agent must be a safe identifier in a conversation")
                origin_note_id = payload.get("origin_note_id")
                if "origin_note_id" in payload and (
                    not isinstance(origin_note_id, str)
                    or _REQUEST_ID_PATTERN.fullmatch(origin_note_id) is None
                    or conversation_id is None
                ):
                    raise ValueError("origin_note_id must be a safe identifier in a conversation")
                attachments = payload.get("attachments")
                if "attachments" in payload and (
                    not isinstance(attachments, list)
                    or not 1 <= len(attachments) <= 4
                    or any(
                        not isinstance(item, str) or _ATTACHMENT_PATTERN.fullmatch(item) is None
                        for item in attachments
                    )
                    or conversation_id is None
                ):
                    raise ValueError("attachments must be stored photo names in a conversation")
                actor_payload = payload.get("authenticated_actor")
                authenticated_actor = (
                    None
                    if actor_payload is None
                    else AuthenticatedActorContext.from_payload(actor_payload)
                )
                principal_payload = payload.get("external_principal")
                external_principal = (
                    None
                    if principal_payload is None
                    else ExternalPrincipal.from_payload(principal_payload)
                )
            except (TypeError, ValueError, IdentityBoundaryError):
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "invalid request"})
                return
            try:
                product_started = perf_counter()
                response = runtime.execute_product(
                    request,
                    request_id,
                    conversation_id,
                    authenticated_actor,
                    external_principal,
                    # Only an explicit @ selection adds the argument (other runtimes keep theirs).
                    **({"addressed_agent": addressed_agent} if addressed_agent is not None else {}),
                    # Only a thread opened from a note's «+» adds its origin note.
                    **({"origin_note_id": origin_note_id} if origin_note_id is not None else {}),
                    # Only a message with photos adds them (#188): stored asset names.
                    **({"attachments": attachments} if attachments is not None else {}),
                )
                identity_projector = getattr(runtime, "project_identity_presentation", None)
                if callable(identity_projector):
                    response = identity_projector(response, authenticated_actor, external_principal)
                operational = response.get("operational")
                if isinstance(operational, dict):
                    response = {
                        **response,
                        "operational": {
                            **operational,
                            "product_execution_duration_ms": max(
                                0.0, (perf_counter() - product_started) * 1000
                            ),
                        },
                    }
                self._write_json(HTTPStatus.OK, response)
            except (IdentityBoundaryError, AddressedAgentError, NoteOriginError):
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "invalid request"})
                return
            except DeliveryResultError:
                self._write_json(
                    HTTPStatus.CONFLICT,
                    {"error": "delivery result conflict", "request_id": request_id},
                )
                return
            except Exception as error:
                payload: dict[str, Any] = {"error": "runtime failure"}
                if request_id is not None:
                    payload["request_id"] = request_id
                    payload["stage"] = "runtime"
                    payload["error_category"] = type(error).__name__[:120]
                self._write_json(HTTPStatus.INTERNAL_SERVER_ERROR, payload)

        def _read_payload(self) -> dict[str, Any]:
            """Read one bounded JSON object without logging its contents."""
            length = int(self.headers.get("Content-Length", "-1"))
            if length < 0 or length > MAX_REQUEST_BYTES:
                raise ValueError("request body is too large")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("request payload must be an object")
            return payload

        def _identity_from_payload(
            self, payload: dict[str, Any]
        ) -> tuple[AuthenticatedActorContext | None, ExternalPrincipal | None]:
            """Decode the already-authenticated identity fields supplied by n8n."""
            actor_payload = payload.get("authenticated_actor")
            principal_payload = payload.get("external_principal")
            return (
                None
                if actor_payload is None
                else AuthenticatedActorContext.from_payload(actor_payload),
                None
                if principal_payload is None
                else ExternalPrincipal.from_payload(principal_payload),
            )

        def log_message(self, format: str, *args: Any) -> None:
            """Avoid logging request bodies or other potentially sensitive input."""
            del format, args

        def _write_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
            """Write one compact JSON response without exposing server internals."""
            encoded = _json_response_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            try:
                self.wfile.write(encoded)
            except (BrokenPipeError, ConnectionResetError):
                # A completed mutation result is already durable before this best-effort delivery.
                return

    return RuntimeHandler


def _json_response_bytes(payload: dict[str, Any]) -> bytes:
    """Serialize a response as JSON that remains inert if a client ignores its content type.

    The Unicode escapes preserve the parsed JSON value while preventing response text from closing
    an HTML element or script context if it is accidentally embedded by a downstream client.
    """
    return json.dumps(payload, ensure_ascii=False).translate(_JSON_HTML_ESCAPES).encode("utf-8")
