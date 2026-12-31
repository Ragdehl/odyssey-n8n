"""Prototype: serve the Odyssey web app and browser API from the runtime, without n8n.

Replaces the two DEV n8n workflows (``odyssey-online-static`` and ``odyssey-online``) route by
route: the same 20 static paths and five ``POST /api/*`` operations, the same request envelopes
(validators ported from the n8n Code nodes and checked for parity by
``tests/odyssey_edge_validator_parity.test.mjs``), the same browser responses (presentation in
``product_presentation``) and the same assistant-turn persistence before delivery.

Differences from n8n, all on the strict side:

* identity comes only from the transport: in PROD from a verified Cloudflare Access JWT
  (``access_jwt``; n8n decoded it without checking the signature), in DEV from the configured
  synthetic actor, optionally also behind a verified Access JWT;
* every response carries a Content-Security-Policy that keeps the effective public sandbox policy
  (n8n's sandbox plus the ``allow-same-origin`` the Cloudflare Transform Rule adds) and adds
  ``'self'`` fetch directives, ``frame-ancestors 'none'`` and ``nosniff``;
* JavaScript/CSS requested with the deployed commit (``?v=<commit>``) are cached by the browser.

The edge forwards to the private runtime listener over loopback HTTP, exactly the boundary n8n
used, so the runtime's own validation and identity handling stay unchanged.
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from odyssey_core.cost_estimate import estimate_request_cost

from .access_jwt import AccessDenied, AccessVerifier
from .account_routes import PrincipalNotRouted, PrincipalRoutes, RouteListError
from .product_presentation import (
    MISSING,
    JsTypeError,
    browser_product_response,
    clean,
    project_conversation,
    route_product_result,
)

SANDBOX = (
    "sandbox allow-downloads allow-forms allow-modals allow-orientation-lock allow-pointer-lock "
    "allow-popups allow-popups-to-escape-sandbox allow-presentation allow-scripts "
    "allow-top-navigation-by-user-activation allow-top-navigation-to-custom-protocols allow-same-origin"
)
CONTENT_SECURITY_POLICY = (
    f"{SANDBOX}; default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; manifest-src 'self'; "
    "worker-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
NO_STORE = "no-cache, no-store, must-revalidate"
IMMUTABLE = "private, max-age=31536000, immutable"
MAX_BODY_BYTES = 4 << 20
_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".png": "image/png",
    ".webp": "image/webp",
}
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
# The native agents' portraits (22/12/2026): the same shape as the public generic route.
_PORTRAIT_ASSET = re.compile(r"portraits/[a-z0-9-]{1,64}\.webp")
_ATTACHMENT = re.compile(r"[0-9a-f]{24}\.webp")
_LANGUAGES = ("es", "ca", "fr", "en")
_JS_WS = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def _len(value: str) -> int:
    return len(value.encode("utf-16-le", "surrogatepass")) // 2


def _safe_id(value: Any) -> bool:
    return isinstance(value, str) and _SAFE_ID.fullmatch(value) is not None


def _is_int(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, float) and value.is_integer())


def _body(value: Any) -> dict[str, Any]:
    """``$input.first().json.body || {}`` restricted to the JSON objects the webhook accepts."""
    return value if isinstance(value, dict) else {}


def _str(body: Mapping[str, Any], key: str, default: Any = MISSING) -> Any:
    value = body.get(key, MISSING)
    return value if isinstance(value, str) else default


def _drop_missing(value: dict[str, Any]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if item is not MISSING}


# --- request validators (ports of the n8n Code nodes; identity is added by the caller) -------


def validate_product_request(body: Mapping[str, Any]) -> dict[str, Any]:
    """``Validate browser request``: ``{"valid": True, ...}`` or the n8n invalid item."""
    request = _str(body, "request", "").strip(_JS_WS)
    request_id = _str(body, "request_id", "")
    conversation_id = _str(body, "conversation_id", "main")
    # Optional explicit agent chosen with «@Name» (22/12/2026); any other value is invalid.
    addressed_agent = body.get("addressed_agent", MISSING)
    # Optional note the thread was opened from with a note's «+» (22/12/2026).
    origin_note_id = body.get("origin_note_id", MISSING)
    # Optional photos sent with the message (#188): names of stored assets, at most four.
    attachments = body.get("attachments", MISSING)
    if not (
        _safe_id(request_id)
        and _safe_id(conversation_id)
        and request
        and (addressed_agent is MISSING or _safe_id(addressed_agent))
        and (origin_note_id is MISSING or _safe_id(origin_note_id))
        and (
            attachments is MISSING
            or (
                isinstance(attachments, list)
                and 1 <= len(attachments) <= 4
                and all(
                    isinstance(item, str) and _ATTACHMENT.fullmatch(item) for item in attachments
                )
            )
        )
    ):
        return {
            "valid": False,
            "route": "direct",
            "request_id": request_id or "invalid-request",
            "status": "failed",
            "kind": "error",
            "message": "",
        }
    return {
        "valid": True,
        "request": request,
        "request_id": request_id,
        "conversation_id": conversation_id,
        **({} if addressed_agent is MISSING else {"addressed_agent": addressed_agent}),
        **({} if origin_note_id is MISSING else {"origin_note_id": origin_note_id}),
        **({} if attachments is MISSING else {"attachments": list(attachments)}),
    }


_CONVERSATION_OPERATIONS = (
    "main",
    "load",
    "create",
    "list",
    "turn",
    "feedback",
    "progress",
    "cancel",
    "archive",
    "restore",
    "preferences",
)


def validate_conversation(
    body: Mapping[str, Any], *, existing_account_welcome: bool = False
) -> dict[str, Any] | None:
    """``Validate conversation request``: forwarded payload, or ``None`` when invalid."""
    operation = _str(body, "operation", "")
    welcome = body.get("welcome_language", MISSING)
    language = body.get("language", MISSING)
    include_archived = body.get("include_archived", MISSING)
    conversation_id = _str(body, "conversation_id")
    request_id = _str(body, "request_id")
    role = _str(body, "role")
    text = _str(body, "text")
    limit = body.get("limit", MISSING) if _is_int(body.get("limit", MISSING)) else MISSING
    before = _str(body, "before")
    status = body.get("status", MISSING)
    request_detail = body.get("request_detail", MISSING)
    snapshot = body.get("note_result_snapshot", MISSING)
    speaker_id = _str(body, "speaker_id")
    feedback = _str(body, "feedback_report")
    presentations = body.get("presentations", MISSING)
    unit_id = _str(body, "unit_id")
    absent = MISSING
    safe_snapshot = snapshot is absent or isinstance(snapshot, dict)  # any object is truthy in JS
    bad_limit = limit is not absent and (limit < 1 or limit > 50)
    bad_before = before is not absent and not before
    invalid = (
        operation not in _CONVERSATION_OPERATIONS
        or (language is not absent and (operation != "preferences" or language not in _LANGUAGES))
        or (
            include_archived is not absent
            and (operation != "list" or not isinstance(include_archived, bool))
        )
        or (welcome is not absent and (operation != "list" or welcome not in _LANGUAGES))
        or not safe_snapshot
        or (
            feedback is not absent
            and ((operation != "feedback" and role != "assistant") or _len(feedback) > 8192)
        )
        or (conversation_id is not absent and not _safe_id(conversation_id))
        or (operation == "main" and (bad_limit or bad_before))
        or (operation == "load" and (not conversation_id or bad_limit or bad_before))
        or (
            operation == "turn"
            and (
                not conversation_id
                or not request_id
                or not _safe_id(request_id)
                or role not in ("user", "assistant")
                or not text
            )
        )
        or (
            operation == "feedback"
            and (
                not conversation_id
                or not request_id
                or not _safe_id(request_id)
                or feedback is absent
                or (unit_id is not absent and not _safe_id(unit_id))
            )
        )
        or (operation != "feedback" and unit_id is not absent)
        or (operation != "turn" and presentations is not absent)
        or (operation == "progress" and (not request_id or not _safe_id(request_id)))
        or (
            operation == "cancel"
            and (not conversation_id or not request_id or not _safe_id(request_id))
        )
        or (
            operation in ("archive", "restore")
            and (
                not conversation_id
                or any(
                    item is not absent
                    for item in (
                        request_id,
                        role,
                        text,
                        limit,
                        before,
                        status,
                        request_detail,
                        snapshot,
                        speaker_id,
                        feedback,
                        presentations,
                    )
                )
            )
        )
        or (operation == "list" and (conversation_id is not absent or request_id is not absent))
        or (
            operation == "preferences"
            and (conversation_id is not absent or request_id is not absent or welcome is not absent)
        )
        or (operation == "create" and request_id is not absent)
    )
    if invalid:
        return None
    forwarded: dict[str, Any] = {"operation": operation}
    if conversation_id:
        forwarded["conversation_id"] = conversation_id
    forwarded.update(
        request_id=request_id,
        role=role,
        text=text,
        limit=limit,
        before=before,
        status=status,
        request_detail=request_detail,
        note_result_snapshot=snapshot,
        speaker_id=speaker_id,
        feedback_report=feedback,
        presentations=presentations,
        unit_id=unit_id,
    )
    if welcome is not absent:
        forwarded["welcome_language"] = welcome
    if include_archived is True:
        forwarded["include_archived"] = True
    if language is not absent:
        forwarded["language"] = language
    if existing_account_welcome and operation == "list" and welcome is not absent:
        forwarded["allow_existing_account_welcome"] = True
    return _drop_missing(forwarded)


_FORGE_FIELDS = {
    # Undo of a «Crear nueva nota» WRITE: Runtime holds the exact record; Core validates it.
    "undo_reference_creation": ("creation_request_id", "request_id"),
    # Undo of a personal agent's edit of a note's content (#203): Runtime holds the record.
    "undo_editorial_edit": ("request_id", "undo_id"),
    "forge_begin": ("draft_id", "scope"),
    "forge_load": ("draft_id", "scope"),
    "forge_update": ("draft_id", "expected_revision", "document", "entry"),
    "forge_approve": ("draft_id", "expected_revision"),
    "forge_publish": ("draft_id", "expected_revision"),
    "forge_turn": (
        "draft_id",
        "expected_revision",
        "message",
        "language",
        "request_id",
        "use_vault",
    ),
    "forge_translate": ("draft_id", "expected_revision", "language", "target"),
    "forge_case": ("draft_id", "expected_revision", "request_id", "conversation_id"),
    "forge_decide": ("draft_id", "expected_revision", "decision"),
    # «Review result» threads; the runtime checks each payload exactly.
    "review_open": ("request_id", "conversation_id"),
    "review_load": ("conversation_id",),
    "review_state": ("conversation_id", "state"),
    # Which agent a conversation talks with; the runtime checks the payload exactly.
    "conversation_agent": ("conversation_id", "agent"),
    # Close or reopen a conversation's follow-up; the runtime checks the payload exactly.
    "follow_up": ("conversation_id", "state"),
    # Olimpo phase 2: personal agents, Gaia's drafts and agent memory; the runtime checks each
    # payload exactly.
    "olimpo_agents": ("language",),
    "gaia_begin": ("agent_id", "draft_id", "language", "template_id"),
    "gaia_load": ("draft_id",),
    "gaia_update": ("definition", "draft_id", "expected_revision", "permissions"),
    "gaia_turn": ("draft_id", "expected_revision", "language", "message", "request_id"),
    "gaia_simulate": ("draft_id", "expected_revision"),
    "gaia_save": ("consent", "draft_id", "expected_revision", "instance"),
    "gaia_close": ("draft_id", "expected_revision"),
    "agent_activation": ("activation", "agent_id", "expected_revision"),
    "link_preview": ("url",),
    "upload_note_asset": ("data_base64", "media_type"),
    "asset_sources": ("assets",),
    "remove_rich_block": (
        "block_id",
        "expected_revision",
        "expected_source_hash",
        "note_id",
        "request_id",
    ),
    "insert_rich_block": (
        "block",
        "expected_revision",
        "expected_source_hash",
        "note_id",
        "request_id",
    ),
    "edit_note_content": (
        "blocks",
        "expected_revision",
        "expected_source_hash",
        "note_id",
        "request_id",
    ),
    "agent_space": ("agent_id",),
    "agent_instance": ("agent_id", "alias", "candidates", "expected_revision", "language", "scope"),
    "agent_types": ("agent_id", "bindings", "expected_revision", "language", "prepare"),
    "personal_agent_permissions": ("agent_id", "consent", "expected_revision", "permissions"),
    "personal_agent_delete": ("agent_id", "expected_revision"),
    "agent_memory": (
        "action",
        "agent_id",
        "entry_id",
        "expected_revision",
        "kind",
        "status",
        "text",
    ),
    # Olimpo phase 3: talking with a saved personal agent; the runtime checks each payload.
    "agent_chat_begin": ("agent_id", "conversation_id", "language", "new_thread"),
    "agent_chat_turn": ("agent_id", "conversation_id", "language", "message", "request_id"),
    "agent_chat_decide": ("agent_id", "decision", "language", "proposal_id"),
    # Mnemósine (26/12/2026): the person's own companion; the runtime checks each payload.
    "mnemosyne_state": (),
    "mnemosyne_settings": ("changes",),
    "mnemosyne_dismiss": ("days", "how", "message_id"),
    "mnemosyne_answer": ("message", "message_id", "request_id"),
    "mnemosyne_read": (),
}
_NOTES_SHAPES = {
    "capabilities": {"operation"},
    "query": {
        "operation",
        "query",
        "filters",
        "snapshot_ids",
        "page_size",
        "cursor",
        "sort",
        "mode",
    },
    "query_batch": {"operation", "queries"},
    "intelligent": {"operation", "query", "filters", "page_size", "cursor", "sort"},
    "reference_atlas_search": {"operation", "note_id", "mention", "query", "fact"},
    "detail": {"operation", "note_id"},
    "backlinks": {"operation", "note_id", "page_size", "cursor"},
    "hierarchy": {"operation", "note_id", "direction", "field", "page_size", "cursor"},
    "delete_fact": {
        "operation",
        "note_id",
        "fact_locator",
        "expected_revision",
        "expected_source_hash",
        "request_id",
    },
    "delete_note": {
        "operation",
        "note_id",
        "expected_revision",
        "expected_source_hash",
        "request_id",
    },
    "edit_metadata": {
        "operation",
        "note_id",
        "changes",
        "expected_revision",
        "expected_source_hash",
        "request_id",
    },
    "update_fact_reference": {
        "operation",
        "note_id",
        "fact_locator",
        "reference_index",
        "target_id",
        "inline_target_id",
        "target_ids",
        "expected_revision",
        "expected_source_hash",
        "request_id",
    },
    "anchor_fact_span": {
        "operation",
        "note_id",
        "fact_locator",
        "mention",
        "target_id",
        "target_ids",
        "pending",
        "clear",
        "expected_revision",
        "expected_source_hash",
        "request_id",
    },
    "create_note_for_reference": {
        "operation",
        "note_id",
        "fact_locator",
        "reference_index",
        "new_note",
        # With the person's visible request, the creation is an ordinary WRITE with Hermes.
        "message",
        "expected_revision",
        "expected_source_hash",
        "request_id",
    },
    "undo_create_note_for_reference": {
        "operation",
        "note_id",
        "fact_locator",
        "reference_index",
        "created_note_id",
        "previous_reference",
        "expected_revision",
        "expected_source_hash",
        "request_id",
    },
}
_MUTATIONS = (
    "delete_fact",
    "delete_note",
    "edit_metadata",
    "update_fact_reference",
    "anchor_fact_span",
    "create_note_for_reference",
    "undo_create_note_for_reference",
)
_HASH = re.compile(r"[a-f0-9]{64}")
_BATCH_KEYS = {"query", "filters", "page_size", "sort", "mode"}


def _batch_queries(body: Mapping[str, Any]) -> Any:
    queries = body.get("queries")
    if not isinstance(queries, list) or not 1 <= len(queries) <= 32:
        return MISSING
    out = []
    for item in queries:
        if not isinstance(item, dict) or not set(item) <= _BATCH_KEYS:
            return MISSING
        query = item.get("query", MISSING)
        filters = item.get("filters", MISSING)
        page_size = item.get("page_size", MISSING)
        sort = item.get("sort", MISSING)
        mode = item.get("mode", MISSING)
        if (
            (query is not MISSING and (not isinstance(query, str) or _len(query) > 4096))
            or (filters is not MISSING and (not isinstance(filters, list) or len(filters) > 16))
            or (page_size is not MISSING and (not _is_int(page_size) or not 1 <= page_size <= 40))
            or (sort is not MISSING and not isinstance(sort, str))
            or (mode is not MISSING and not isinstance(mode, str))
        ):
            return MISSING
        out.append(
            _drop_missing(
                {
                    "query": "" if query is MISSING else query,
                    "filters": [] if filters is MISSING else filters,
                    "page_size": page_size,
                    "sort": sort,
                    "mode": mode,
                }
            )
        )
    return out


def validate_notes(body: Mapping[str, Any]) -> dict[str, Any] | None:
    """``Validate Notes request``: forwarded payload, or ``None`` when invalid."""
    operation = _str(body, "operation", "")
    if operation in _FORGE_FIELDS:
        if set(body) - {"operation", *_FORGE_FIELDS[operation]}:
            return None
        return dict(body)
    allowed = _NOTES_SHAPES.get(operation)
    query = _str(body, "query", "")
    page_size = body.get("page_size") if _is_int(body.get("page_size")) else MISSING
    cursor = _str(body, "cursor")
    note_id = _str(body, "note_id")
    mention = _str(body, "mention", "")
    fact = _str(body, "fact", "")
    fact_locator = _str(body, "fact_locator")
    changes = body.get("changes") if isinstance(body.get("changes"), dict) else MISSING
    expected_revision = (
        body.get("expected_revision") if _is_int(body.get("expected_revision")) else MISSING
    )
    expected_source_hash = _str(body, "expected_source_hash")
    request_id = _str(body, "request_id")
    filters = body.get("filters") if isinstance(body.get("filters"), list) else []
    snapshot_ids = body.get("snapshot_ids") if isinstance(body.get("snapshot_ids"), list) else []
    sort = _str(body, "sort")
    mode = _str(body, "mode")
    mutation = operation in _MUTATIONS
    queries = _batch_queries(body) if operation == "query_batch" else MISSING

    def short_id(value: Any, limit: int = 128) -> bool:
        return bool(value) and value is not MISSING and _len(value) <= limit

    def anchor_ok() -> bool:
        modes = [key for key in ("target_id", "target_ids", "pending", "clear") if key in body]
        target = body.get("target_id")
        targets = body.get("target_ids")
        return (
            short_id(fact_locator, 256)
            and isinstance(body.get("mention"), str)
            and 0 < _len(body["mention"]) <= 256
            and len(modes) == 1
            and ("target_id" not in body or (isinstance(target, str) and 0 < _len(target) <= 128))
            and (
                "target_ids" not in body
                or (
                    isinstance(targets, list)
                    and 1 <= len(targets) <= 64
                    and all(isinstance(item, str) and 0 < _len(item) <= 128 for item in targets)
                )
            )
            and all(body.get(key) is True for key in ("pending", "clear") if key in body)
        )

    def update_ok() -> bool:
        index = body.get("reference_index", MISSING)
        target = body.get("target_id", MISSING)
        inline = body.get("inline_target_id", MISSING)
        targets = body.get("target_ids", MISSING)
        return (
            short_id(fact_locator, 256)
            and (index is None or (_is_int(index) and index >= 0))
            and (target is None or (isinstance(target, str) and 0 < _len(target) <= 128))
            and (
                inline is MISSING
                or (
                    isinstance(inline, str)
                    and 0 < _len(inline) <= 128
                    and index is None
                    and target is None
                )
            )
            and (
                targets is MISSING
                or (
                    isinstance(targets, list)
                    and len(targets) <= 64
                    and all(isinstance(item, str) and 0 < _len(item) <= 128 for item in targets)
                    and index is not None
                    and target is None
                    and inline is MISSING
                )
            )
            and (index is not None or target is not None or inline is not MISSING)
        )

    def reference_slot_ok() -> bool:
        index = body.get("reference_index")
        return (
            short_id(fact_locator, 256)
            and isinstance(index, int)
            and not isinstance(index, bool)
            and 0 <= index <= 256
        )

    def create_ok() -> bool:
        new_note = body.get("new_note")
        return (
            reference_slot_ok()
            and isinstance(new_note, dict)
            and set(new_note) == {"type", "name"}
            and isinstance(new_note["type"], str)
            and 0 < _len(new_note["type"]) <= 128
            and isinstance(new_note["name"], str)
            and 0 < _len(new_note["name"].strip()) <= 200
            and (
                "message" not in body
                or (isinstance(body["message"], str) and 0 < _len(body["message"].strip()) <= 500)
            )
        )

    def undo_create_ok() -> bool:
        previous = body.get("previous_reference")
        return (
            reference_slot_ok()
            and isinstance(body.get("created_note_id"), str)
            and short_id(body.get("created_note_id"))
            and isinstance(previous, dict)
            and set(previous) == {"role", "reason", "candidate_ids"}
            and isinstance(previous["role"], str)
            and 0 < _len(previous["role"]) <= 64
            and (
                previous["reason"] is None
                or (isinstance(previous["reason"], str) and _len(previous["reason"]) <= 200)
            )
            and isinstance(previous["candidate_ids"], list)
            and len(previous["candidate_ids"]) <= 16
            and all(isinstance(item, str) and short_id(item) for item in previous["candidate_ids"])
        )

    valid = (
        allowed is not None
        and set(body) <= allowed
        and _len(query) <= 4096
        and len(filters) <= 16
        and len(snapshot_ids) <= 64
        and all(isinstance(item, str) and _len(item) <= 128 for item in snapshot_ids)
        and (page_size is MISSING or 1 <= page_size <= 40)
        and (cursor is MISSING or _len(cursor) <= 4096)
        and (operation != "query_batch" or queries is not MISSING)
        and (operation not in ("detail", "backlinks") or short_id(note_id))
        and (
            operation != "hierarchy"
            or (
                short_id(note_id)
                and body.get("direction") in ("ancestors", "descendants")
                and (
                    "field" not in body
                    or (isinstance(body["field"], str) and 1 <= _len(body["field"]) <= 128)
                )
            )
        )
        and (
            operation != "reference_atlas_search"
            or (
                short_id(note_id)
                and _len(mention) <= 1024
                and _len(query) <= 2048
                and _len(fact) <= 4096
            )
        )
        and (
            not mutation
            or (
                short_id(note_id)
                and expected_revision is not MISSING
                and expected_revision >= 1
                and _HASH.fullmatch(expected_source_hash or "") is not None
                and _safe_id(request_id or "")
            )
        )
        and (operation != "delete_fact" or short_id(fact_locator, 256))
        and (operation != "update_fact_reference" or update_ok())
        and (operation != "anchor_fact_span" or anchor_ok())
        and (operation != "create_note_for_reference" or create_ok())
        and (operation != "undo_create_note_for_reference" or undo_create_ok())
        and (operation != "edit_metadata" or (changes is not MISSING and 0 < len(changes) <= 16))
    )
    if not valid:
        return None
    forwarded: dict[str, Any] = {"operation": operation}
    if operation == "query":
        forwarded.update(query=query, filters=filters, snapshot_ids=snapshot_ids)
        forwarded.update(
            _drop_missing({"page_size": page_size, "cursor": cursor, "sort": sort, "mode": mode})
        )
    if operation == "query_batch":
        forwarded["queries"] = queries
    if operation == "intelligent":
        forwarded.update(query=query, filters=filters)
        forwarded.update(_drop_missing({"page_size": page_size, "cursor": cursor, "sort": sort}))
    if operation == "reference_atlas_search":
        forwarded.update(note_id=note_id, mention=mention, query=query, fact=fact)
    if operation == "detail":
        forwarded["note_id"] = note_id
    if operation == "backlinks":
        forwarded["note_id"] = note_id
        forwarded.update(_drop_missing({"page_size": page_size, "cursor": cursor}))
    if operation == "hierarchy":
        forwarded.update(note_id=note_id, direction=body["direction"])
        if "field" in body:
            forwarded["field"] = body["field"]
        forwarded.update(_drop_missing({"page_size": page_size, "cursor": cursor}))
    if mutation:
        forwarded.update(
            note_id=note_id,
            expected_revision=expected_revision,
            expected_source_hash=expected_source_hash,
            request_id=request_id,
        )
        if operation == "delete_fact":
            forwarded["fact_locator"] = fact_locator
        if operation == "edit_metadata":
            forwarded["changes"] = changes
        if operation == "update_fact_reference":
            forwarded.update(
                fact_locator=fact_locator,
                reference_index=body.get("reference_index"),
                target_id=body.get("target_id"),
            )
            for key in ("inline_target_id", "target_ids"):
                if key in body:
                    forwarded[key] = body[key]
        if operation == "anchor_fact_span":
            forwarded.update(fact_locator=fact_locator, mention=body["mention"])
            for key in ("target_id", "target_ids", "pending", "clear"):
                if key in body:
                    forwarded[key] = body[key]
        if operation == "create_note_for_reference":
            forwarded.update(
                fact_locator=fact_locator,
                reference_index=body["reference_index"],
                new_note={"type": body["new_note"]["type"], "name": body["new_note"]["name"]},
            )
            if "message" in body:
                forwarded["message"] = body["message"]
        if operation == "undo_create_note_for_reference":
            forwarded.update(
                fact_locator=fact_locator,
                reference_index=body["reference_index"],
                created_note_id=body["created_note_id"],
                previous_reference={
                    "role": body["previous_reference"]["role"],
                    "reason": body["previous_reference"]["reason"],
                    "candidate_ids": list(body["previous_reference"]["candidate_ids"]),
                },
            )
    return forwarded


_MONTH = re.compile(r"[0-9]{4}-[0-9]{2}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def validate_calendar(body: Mapping[str, Any]) -> dict[str, Any] | None:
    operation = _str(body, "operation", "")
    if operation == "actionable":
        return {"operation": operation} if set(body) == {"operation"} else None
    if operation == "schedule":
        start, count = body.get("start_date"), body.get("day_count")
        if (
            set(body) != {"operation", "start_date", "day_count"}
            or not isinstance(start, str)
            or not _DATE.fullmatch(start)
            or type(count) is not int
            or count not in (1, 3, 7)
        ):
            return None
        return {"operation": operation, "start_date": start, "day_count": count}
    month = _str(body, "month")
    date = _str(body, "date")
    allowed = {"month": {"operation", "month"}, "day": {"operation", "date"}}.get(operation)
    if (
        allowed is None
        or not set(body) <= allowed
        or (operation == "month" and not _MONTH.fullmatch(month or ""))
        or (operation == "day" and not _DATE.fullmatch(date or ""))
    ):
        return None
    return _drop_missing(
        {"operation": operation, "month": month or MISSING, "date": date or MISSING}
    )


_REMINDER_FIELDS = {
    "list": {"status"},
    "create": {"reminder"},
    "update": {"id", "revision", "changes"},
    "cancel": {"id", "revision"},
    "fires": {"hours"},
    "mark": {"id", "key", "state", "snooze_minutes"},
    "push_key": set(),
    "push_subscribe": {"subscription", "label"},
    "push_unsubscribe": {"id"},
    "push_devices": set(),
}


def validate_reminders(body: Mapping[str, Any]) -> dict[str, Any] | None:
    """Forward a bounded reminder operation; Core checks the reminder contents."""
    operation = body.get("operation")
    allowed = _REMINDER_FIELDS.get(operation) if isinstance(operation, str) else None
    if allowed is None or not set(body) - {"operation"} <= allowed:
        return None
    if len(json.dumps(body, ensure_ascii=False)) > 20_000:
        return None
    return dict(body)


_INSIGHTS_FIELDS = {
    "dashboard": {"operation"},
    "refresh": {"operation"},
    "create": {"operation", "question"},
    "edit": {"operation", "widget_id", "question"},
    "delete": {"operation", "widget_id"},
    "layout": {"operation", "widgets"},
}


def validate_insights(body: Mapping[str, Any]) -> dict[str, Any] | None:
    operation = _str(body, "operation", "")
    allowed = _INSIGHTS_FIELDS.get(operation)
    question = _str(body, "question", "")
    widget_id = _str(body, "widget_id", "")
    widgets = body.get("widgets") if isinstance(body.get("widgets"), list) else []
    asked = bool(question.strip(_JS_WS)) and _len(question) <= 2048
    if not (
        allowed is not None
        and set(body) <= allowed
        and (operation != "create" or asked)
        and (operation != "edit" or (0 < _len(widget_id) <= 128 and asked))
        and (operation != "delete" or 0 < _len(widget_id) <= 128)
        and (
            operation != "layout"
            or (
                len(widgets) <= 40
                and all(
                    isinstance(item, dict) and isinstance(item.get("id"), str) for item in widgets
                )
            )
        )
    ):
        return None
    return dict(body)


# --- edge ---------------------------------------------------------------------------------


class EdgeConfig:
    """Deployment settings of the runtime web edge."""

    def __init__(
        self,
        *,
        web_root: Path,
        internal_base_url: str,
        environment: str,
        dev_stable_user_id: str | None = None,
        access: AccessVerifier | None = None,
        existing_account_welcome: bool = False,
        path_prefix: str = "/api/",
        principal_routes: PrincipalRoutes | None = None,
        shared_internal_base_url: str | None = None,
        synthetic_identity: bool = False,
    ) -> None:
        """``path_prefix`` may list several comma-separated prefixes (e.g. ``/api/,/api-edge/``)."""
        if environment not in ("DEV", "PROD"):
            raise ValueError("environment must be DEV or PROD")
        if environment == "DEV" and not dev_stable_user_id:
            raise ValueError("DEV requires the synthetic stable user id")
        if environment == "PROD" and (
            access is None or dev_stable_user_id or existing_account_welcome
        ):
            raise ValueError("PROD requires Access verification and forbids DEV identity settings")
        if (principal_routes is None) != (shared_internal_base_url is None):
            raise ValueError("principal routes and the shared engine URL go together")
        if principal_routes is not None:
            # Shared engine B (27/12/2026): routing needs a verified principal, and the shared
            # engine listens on loopback only.
            if access is None:
                raise ValueError("principal routes require Access verification")
            if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{2,5}", str(shared_internal_base_url)):
                raise ValueError("the shared engine URL must be a loopback listener")
        if synthetic_identity and (
            environment != "DEV" or principal_routes is None or principal_routes.has_personal()
        ):
            # The local synthetic issuer may only ever name synthetic accounts of the shared
            # engine, in DEV; the listener is loopback (checked when serving).
            raise ValueError("a synthetic identity issuer serves only DEV synthetic accounts")
        self.synthetic_identity = synthetic_identity
        self.principal_routes = principal_routes
        self.shared_internal_base_url = (
            shared_internal_base_url.rstrip("/") if shared_internal_base_url else None
        )
        prefixes = tuple(dict.fromkeys(part.strip() for part in path_prefix.split(",")))
        if not prefixes or any(not re.fullmatch(r"/[a-z][a-z0-9-]{0,30}/", p) for p in prefixes):
            raise ValueError("path prefixes must look like /name/")
        self.path_prefixes = prefixes
        self.web_root = web_root.resolve()
        self.internal_base_url = internal_base_url.rstrip("/")
        self.environment = environment
        self.dev_stable_user_id = dev_stable_user_id
        self.access = access
        self.existing_account_welcome = existing_account_welcome
        index = (self.web_root / "index.html").read_text(encoding="utf-8")
        found = re.search(r"\?v=([0-9a-f]{7,64})\"", index)
        self.deployed_commit = found.group(1) if found else None
        self.assets = self._assets()
        # The page and manifest name same-origin endpoints under /api/; a preview prefix serves the
        # same app beside n8n by rewriting those few absolute paths (index meta tags, manifest).
        self.rewritten: dict[tuple[str, str], bytes] = {}
        for prefix in prefixes:
            if prefix == "/api/":
                continue
            for name in ("odyssey", "manifest.webmanifest"):
                if name in self.assets:
                    text = self.assets[name].read_text(encoding="utf-8")
                    self.rewritten[(prefix, name)] = text.replace('"/api/', f'"{prefix}').encode()

    def split(self, path: str) -> tuple[str, str] | None:
        """Return ``(prefix, rest)`` for a served prefix, else ``None``."""
        for prefix in self.path_prefixes:
            if path.startswith(prefix):
                return prefix, path.removeprefix(prefix)
        return None

    def _assets(self) -> dict[str, Path]:
        assets = {"odyssey": self.web_root / "index.html"}
        for path in self.web_root.rglob("*"):
            relative = path.relative_to(self.web_root).as_posix()
            if (
                path.is_file()
                and not path.is_symlink()
                and not any(part.startswith(".") for part in relative.split("/"))
                and path.suffix in _CONTENT_TYPES
                and path.suffix != ".html"
                # Portraits: only one safe .webp segment directly under portraits/ (the public
                # tunnel's one generic route), and .webp nowhere else.
                and (_PORTRAIT_ASSET.fullmatch(relative) is not None)
                == (relative.startswith("portraits/") or path.suffix == ".webp")
            ):
                assets[relative] = path
        return assets


def identity_for(config: EdgeConfig, headers: Mapping[str, str]) -> dict[str, Any]:
    """Transport-owned identity for the runtime; raises ``AccessDenied``."""
    principal = None
    if config.access is not None:
        principal = config.access.principal(headers.get("Cf-Access-Jwt-Assertion"))
    if config.environment == "DEV":
        return {"authenticated_actor": {"stable_user_id": config.dev_stable_user_id}}
    return {"external_principal": principal}


def route_for(config: EdgeConfig, headers: Mapping[str, str]) -> tuple[dict[str, Any], str]:
    """Transport-owned identity and the runtime that serves it; raises ``AccessDenied``.

    Without principal routes this is ``identity_for`` and the personal runtime, as before. With
    them, only a listed verified principal is served: a personal one as before, a synthetic
    account's as its stable actor on the shared engine; any other is refused.
    """
    if config.principal_routes is None:
        return identity_for(config, headers), config.internal_base_url
    assert config.access is not None and config.shared_internal_base_url is not None
    principal = config.access.principal(headers.get("Cf-Access-Jwt-Assertion"))
    try:
        route = config.principal_routes.route(principal)
    except PrincipalNotRouted as error:
        raise AccessDenied("principal is not routed") from error
    if route.kind == "account":
        return (
            {"authenticated_actor": {"stable_user_id": route.actor}},
            config.shared_internal_base_url,
        )
    if config.environment == "DEV":
        return (
            {"authenticated_actor": {"stable_user_id": config.dev_stable_user_id}},
            config.internal_base_url,
        )
    return {"external_principal": principal}, config.internal_base_url


def _post_internal(
    config: EdgeConfig,
    path: str,
    payload: Mapping[str, Any],
    timeout: float,
    base_url: str | None = None,
) -> tuple[int, Any]:
    request = urllib.request.Request(
        (base_url or config.internal_base_url) + path,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed loopback URL
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read())
        except ValueError:
            return error.code, {}


def handle_api(
    config: EdgeConfig,
    route: str,
    body: Any,
    identity: dict[str, Any],
    post: Callable[..., tuple[int, Any]] | None = None,
    base_url: str | None = None,
) -> Any:
    """Answer one browser API call exactly as the n8n workflow answers it (HTTP 200 JSON)."""
    post = post or (
        lambda path, payload, timeout: _post_internal(config, path, payload, timeout, base_url)
    )
    body = _body(body)
    if route == "request":
        checked = validate_product_request(body)
        if not checked.get("valid"):
            return browser_product_response(checked)
        payload = {
            "request": checked["request"],
            "request_id": checked["request_id"],
            **identity,
            "conversation_id": checked["conversation_id"],
            **(
                {"addressed_agent": checked["addressed_agent"]}
                if "addressed_agent" in checked
                else {}
            ),
            **(
                {"origin_note_id": checked["origin_note_id"]} if "origin_note_id" in checked else {}
            ),
            **({"attachments": checked["attachments"]} if "attachments" in checked else {}),
        }
        try:
            status, result = post("/execute", payload, 120)
            if status >= 300:
                result = {}
        except (OSError, ValueError):
            result = {}
        try:
            routed = route_product_result(
                result, body.get("request", MISSING), body.get("request_id", MISSING)
            )
        except JsTypeError:
            routed = {
                "route": "direct",
                "request_id": checked["request_id"],
                "status": "failed",
                "kind": "error",
                "message": "",
            }
        detail = routed.get("request_detail")
        if isinstance(detail, dict) and isinstance(result, dict):
            # Not part of the n8n presentation port: the estimate is added to its output.
            cost = estimate_request_cost(
                result.get("operational"), replayed=result.get("delivery_replayed") is True
            )
            if cost is not None:
                detail["estimated_cost"] = cost
        turn = clean(
            {
                "conversation_id": checked["conversation_id"],
                "request_id": routed.get("request_id", MISSING),
                "role": "assistant",
                "text": routed.get("message", MISSING),
                "status": routed.get("status", MISSING),
                "request_detail": routed.get("request_detail", MISSING),
                "note_result_snapshot": routed.get("note_result_snapshot", MISSING),
                "speaker_id": routed.get("speaker_id", MISSING),
                "feedback_report": routed.get("feedback_report", MISSING),
                "presentations": routed.get("presentations", MISSING),
                **identity,
            }
        )
        persisted: Any = {}
        try:
            persisted = post("/conversation/turn", turn, 10)[1]
        except (OSError, ValueError):
            persisted = {}
        source = persisted if isinstance(persisted, dict) and persisted.get("kind") else routed
        return browser_product_response(source)
    if route == "conversation":
        forwarded = validate_conversation(
            body, existing_account_welcome=config.existing_account_welcome
        )
        if forwarded is None:
            return {"error": "invalid conversation request"}
        try:
            _, result = post(
                f"/conversation/{forwarded['operation']}", {**forwarded, **identity}, 10
            )
            return project_conversation(result)
        except (OSError, ValueError, JsTypeError):
            return {"error": "runtime failure"}
    validator, path, timeout, invalid = {
        "notes": (validate_notes, "/notes", 120, None),
        "calendar": (validate_calendar, "/calendar", 30, {"error": "invalid calendar request"}),
        "reminders": (validate_reminders, "/reminders", 30, {"error": "invalid reminder request"}),
        "insights": (validate_insights, "/insights", 120, {"error": "invalid insights request"}),
    }[route]
    forwarded = validator(body)
    if forwarded is None:
        return invalid or {"error": "invalid notes request"}
    try:
        _, result = post(path, {**forwarded, **identity}, timeout)
    except (OSError, ValueError):
        return {"error": "runtime failure"}
    if route == "insights" and isinstance(result, dict) and result.get("body"):
        return result["body"]
    return result


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-JSON constant {name}")


def make_handler(config: EdgeConfig) -> type[BaseHTTPRequestHandler]:
    class EdgeHandler(BaseHTTPRequestHandler):
        server_version = "odyssey-edge"
        sys_version = ""
        timeout = 30
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
            return

        def _send(self, status: int, data: bytes, content_type: str, cache: str = NO_STORE) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            if cache == NO_STORE:
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
            self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _json(self, status: int, value: Any) -> None:
            self._send(
                status,
                json.dumps(value, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )

        def _identity(self) -> tuple[dict[str, Any], str] | None:
            try:
                return route_for(config, self.headers)
            except AccessDenied:
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthenticated"})
                return None

        def do_GET(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            split = config.split(parts.path)
            prefix, name = split if split else ("", None)
            asset = config.assets.get(name) if name else None
            if asset is None or self._unexpected_body():
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            if self._identity() is None:
                return
            version = parse_qs(parts.query).get("v", [None])[0]
            versioned = (
                config.deployed_commit is not None
                and version == config.deployed_commit
                and asset.suffix in (".js", ".css")
            )
            self._send(
                HTTPStatus.OK,
                config.rewritten.get((prefix, name)) or asset.read_bytes(),
                _CONTENT_TYPES[asset.suffix],
                IMMUTABLE if versioned else NO_STORE,
            )

        do_HEAD = do_GET  # noqa: N815

        def _unexpected_body(self) -> bool:
            """A GET/HEAD carrying a body would desynchronise a reused connection: refuse it."""
            if (
                self.headers.get("Transfer-Encoding")
                or self.headers.get("Content-Length", "0") != "0"
            ):
                self.close_connection = True
                return True
            return False

        def _read_body(self) -> bytes | None:
            """Read a bounded request body (Content-Length or chunked); ``None`` after an error reply.

            Every early reply closes the connection, so unread bytes can never be parsed as the next
            request on a connection reused by the tunnel.
            """
            encoding = (self.headers.get("Transfer-Encoding") or "").strip().lower()
            length = self.headers.get("Content-Length")
            if encoding and (encoding != "chunked" or length is not None):
                self.close_connection = True
                self._json(HTTPStatus.BAD_REQUEST, {"error": "bad request"})
                return None
            if encoding == "chunked":
                chunks: list[bytes] = []
                total = 0
                while True:
                    line = self.rfile.readline(1026)
                    size_text = line.split(b";", 1)[0].strip()
                    if not line.endswith(b"\n") or not re.fullmatch(
                        rb"[0-9A-Fa-f]{1,8}", size_text
                    ):
                        self.close_connection = True
                        self._json(HTTPStatus.BAD_REQUEST, {"error": "bad request"})
                        return None
                    size = int(size_text, 16)
                    total += size
                    if total > MAX_BODY_BYTES:
                        self.close_connection = True
                        self._json(
                            HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "request too large"}
                        )
                        return None
                    if size == 0:
                        while self.rfile.readline(1026) not in (b"\r\n", b"\n", b""):
                            pass
                        return b"".join(chunks)
                    chunks.append(self.rfile.read(size))
                    if self.rfile.readline(3) not in (b"\r\n", b"\n"):
                        self.close_connection = True
                        self._json(HTTPStatus.BAD_REQUEST, {"error": "bad request"})
                        return None
            if length is None or not length.isdigit():
                self.close_connection = True
                self._json(HTTPStatus.LENGTH_REQUIRED, {"error": "length required"})
                return None
            if int(length) > MAX_BODY_BYTES:
                self.close_connection = True
                self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "request too large"})
                return None
            return self.rfile.read(int(length))

        def do_POST(self) -> None:  # noqa: N802
            split = config.split(self.path)
            route = split[1] if split else None
            if route not in (
                "request",
                "conversation",
                "notes",
                "calendar",
                "insights",
                "reminders",
            ):
                self.close_connection = True
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            routed = self._identity()
            if routed is None:
                self.close_connection = True
                return
            identity, base_url = routed
            raw = self._read_body()
            if raw is None:
                return
            body: Any = {}
            if (self.headers.get("Content-Type") or "").split(";")[
                0
            ].strip().lower() == "application/json":
                try:
                    body = json.loads(raw or b"{}", parse_constant=_reject_constant)
                except (ValueError, RecursionError):
                    body = {}
            try:
                answer = handle_api(config, route, body, identity, base_url=base_url)
            except Exception as error:  # noqa: BLE001 - never leak details; keep the type for ops
                print(f"odyssey-edge: {route} failed: {type(error).__name__}", flush=True)
                self.close_connection = True
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "edge failure"})
                return
            self._json(HTTPStatus.OK, answer)

        def _reject(self) -> None:
            self.close_connection = True
            self._json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method not allowed"})

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _reject  # noqa: N815

    return EdgeHandler


def _require_access_off_loopback(config: EdgeConfig, host: str) -> None:
    loopback = host in ("127.0.0.1", "::1", "localhost")
    if not loopback and config.access is None:
        raise ValueError("a listener reachable beyond loopback requires Access verification")
    if not loopback and config.synthetic_identity:
        raise ValueError("a synthetic identity issuer is served on loopback only")


def serve_public(config: EdgeConfig, host: str, port: int) -> ThreadingHTTPServer:
    """Start the edge listener in a daemon thread and return the server."""
    _require_access_off_loopback(config, host)
    server = ThreadingHTTPServer((host, port), make_handler(config))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="odyssey-public-edge", daemon=True).start()
    return server


def config_from_environment(internal_base_url: str) -> EdgeConfig:
    environment = os.environ["ODYSSEY_PUBLIC_ENVIRONMENT"]
    team = os.environ.get("ODYSSEY_ACCESS_TEAM_DOMAIN")
    audience = os.environ.get("ODYSSEY_ACCESS_AUD")
    if bool(team) != bool(audience):
        raise ValueError("set both ODYSSEY_ACCESS_TEAM_DOMAIN and ODYSSEY_ACCESS_AUD, or neither")
    access = AccessVerifier(team, audience) if team and audience else None
    synthetic_jwks = os.environ.get("ODYSSEY_SYNTHETIC_ISSUER_JWKS")
    if synthetic_jwks:
        if access is not None:
            raise ValueError("a synthetic issuer edge does not verify Cloudflare Access too")
        from .synthetic_issuer import verifier

        access = verifier(Path(synthetic_jwks))
    routes_file = os.environ.get("ODYSSEY_PRINCIPAL_ROUTES")
    try:
        routes = PrincipalRoutes.load(Path(routes_file)) if routes_file else None
    except RouteListError:
        raise  # fail closed: an invalid route list stops the edge from starting
    return EdgeConfig(
        web_root=Path(os.environ["ODYSSEY_PUBLIC_WEB_ROOT"]),
        internal_base_url=internal_base_url,
        environment=environment,
        dev_stable_user_id=os.environ.get("ODYSSEY_DEV_STABLE_USER_ID"),
        access=access,
        existing_account_welcome=os.environ.get("ODYSSEY_DEV_EXISTING_ACCOUNT_WELCOME") == "1",
        path_prefix=os.environ.get("ODYSSEY_PUBLIC_PATH_PREFIX", "/api/"),
        principal_routes=routes,
        shared_internal_base_url=os.environ.get("ODYSSEY_SHARED_ENGINE_URL") if routes else None,
        synthetic_identity=bool(synthetic_jwks),
    )


def main() -> None:
    """Standalone edge in front of an already running runtime (prototype measurements)."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--internal", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    config = config_from_environment(args.internal)
    _require_access_off_loopback(config, args.host)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(config))
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
