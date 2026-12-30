"""Hefesto schema-evolution conversations as ordinary conversation threads.

A schema-evolution draft keeps the schema work (document, changes, simulations, cases); the
thread ``hefesto-<draft_id>`` in the same actor-owned conversation store keeps what was said, so
it is listed, searched, archived and reopened like any other conversation. Hefesto's answers are
assistant turns with ``speaker_id = "hefesto"`` and share the user's request ID; the page joins
them with the draft entries of the same request ID to show proposals and simulations.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from odyssey_core.local_conversations import ConversationError, LocalConversationStore

THREAD_PREFIX = "hefesto-"
SPEAKER = "hefesto"

_WELCOME = {
    "es": "Soy Hefesto, el herrero de Odyssey. Aquí damos forma a tus notas: sus tipos y las "
    "propiedades que necesitas. Cuéntame qué esperabas o qué necesitas; te propongo cambios, "
    "los pruebo y tú decides cuáles publicar.",
    "ca": "Soc Hefest, el ferrer d’Odyssey. Aquí donem forma a les notes: els tipus i les "
    "propietats que necessites. Explica’m què esperaves o què necessites; et proposo canvis, "
    "els provo i tu decideixes quins publiques.",
    "fr": "Je suis Héphaïstos, le forgeron d’Odyssey. Ici, nous façonnons vos notes : leurs types "
    "et les propriétés dont vous avez besoin. Dites-moi ce que vous attendiez ; je propose des "
    "changements, je les teste et vous décidez lesquels publier.",
    "en": "I’m Hephaestus, Odyssey’s smith. Here we shape your notes: their types and the "
    "properties you need. Tell me what you expected or need; I suggest changes, test them and "
    "you decide which ones to publish.",
}
_CASE = {
    "es": "He traído este caso: «{message}». Cuéntame qué esperabas que pasara.",
    "ca": "He portat aquest cas: «{message}». Explica’m què esperaves que passés.",
    "fr": "J’ai apporté ce cas : « {message} ». Dites-moi ce que vous attendiez.",
    "en": "I brought this case: “{message}”. Tell me what you expected to happen.",
}
_PUBLISHED = {
    "es": "Cambios publicados en tu esquema. Desde ahora Odyssey usa esta versión.",
    "ca": "Canvis publicats a l’esquema. A partir d’ara Odyssey fa servir aquesta versió.",
    "fr": "Changements publiés dans votre schéma. Odyssey utilise désormais cette version.",
    "en": "Changes published to your schema. Odyssey uses this version from now on.",
}
_DECISION = {
    "closed": {
        "es": "Conversación cerrada. Nada más se ha publicado ni guardado; puedes reabrirla "
        "cuando quieras.",
        "ca": "Conversa tancada. No s’ha publicat ni desat res més; la pots reobrir quan vulguis.",
        "fr": "Conversation fermée. Rien d’autre n’a été publié ni enregistré ; vous pouvez la "
        "rouvrir quand vous voulez.",
        "en": "Conversation closed. Nothing else was published or saved; you can reopen it "
        "whenever you like.",
    },
    "reopened": {
        "es": "Conversación reabierta. Seguimos donde lo dejamos.",
        "ca": "Conversa reoberta. Continuem on ho havíem deixat.",
        "fr": "Conversation rouverte. Reprenons là où nous en étions.",
        "en": "Conversation reopened. Let’s pick up where we left off.",
    },
    "example_saved": {
        "es": "Ejemplo enviado a Odyssey como una petición normal, en una conversación nueva.",
        "ca": "Exemple enviat a Odyssey com una sol·licitud normal, en una conversa nova.",
        "fr": "Exemple envoyé à Odyssey comme une demande normale, dans une nouvelle conversation.",
        "en": "Example sent to Odyssey as an ordinary request, in a new conversation.",
    },
    "example_declined": {
        "es": "De acuerdo: no se guarda ningún ejemplo.",
        "ca": "D’acord: no es desa cap exemple.",
        "fr": "D’accord : aucun exemple n’est enregistré.",
        "en": "All right: no example is saved.",
    },
}
DECISIONS = frozenset(_DECISION)


def conversation_state(history: list[Mapping[str, Any]]) -> str:
    """The conversation's own state, apart from the state of its latest turn.

    ``pending_validation`` until the person publishes or explicitly closes it;
    ``example_pending`` after publishing while a simulated example still awaits their
    save-or-skip decision; ``validated`` once nothing is left to decide; ``closed`` when they
    closed it. A new message or case reopens the conversation.
    """
    state = "pending_validation"
    examples: list[str] = []
    saved = set()
    for row in history:
        role = row.get("role")
        if role in {"user", "case"}:
            state = "pending_validation"
            if role == "case" and isinstance(row.get("case"), Mapping) and row["case"].get("saved"):
                saved.add(str(row["case"].get("message", "")).strip())
        elif role == "assistant" and not row.get("failed"):
            examples = [str(item).strip() for item in row.get("example_messages") or () if item]
        elif role == "published":
            offered = [item for item in examples if item and item not in saved]
            state = "example_pending" if offered else "validated"
        elif role == "decision":
            decision = row.get("decision")
            if decision == "closed":
                state = "closed"
            elif decision == "reopened":
                state = "pending_validation"
            elif decision in {"example_saved", "example_declined"} and state == "example_pending":
                state = "validated"
    return state


def thread_id(draft_id: str) -> str:
    """Return the conversation that belongs to one schema-evolution draft."""
    return f"{THREAD_PREFIX}{draft_id}"


def thread_of(draft: Mapping[str, Any]) -> str:
    """The conversation a draft speaks in: the one it is bound to, or its own Hefesto thread."""
    scope = draft.get("scope")
    bound = scope.get("conversation_id") if isinstance(scope, Mapping) else None
    return bound if isinstance(bound, str) and bound else thread_id(str(draft["draft_id"]))


def draft_id_of(conversation_id: str) -> str | None:
    """Return the draft of a Hefesto conversation, or ``None`` for any other conversation."""
    if not conversation_id.startswith(THREAD_PREFIX):
        return None
    return conversation_id[len(THREAD_PREFIX) :] or None


def with_request_ids(history: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Give every entry the request ID of its turn; older drafts stored none.

    An answer belongs to the user message before it; a case is its own turn. The same
    derivation names the turns of a thread rebuilt from an older draft.
    """
    current: str | None = None
    entries: list[dict[str, Any]] = []
    for index, entry in enumerate(history):
        row = dict(entry)
        role = row.get("role")
        if not isinstance(row.get("request_id"), str):
            if role == "user":
                row["request_id"] = f"hefesto-legacy-{index}"
            elif role == "assistant":
                row["request_id"] = current or f"hefesto-legacy-{index}"
            else:
                row["request_id"] = f"hefesto-{role}-{index}"
        if role == "user":
            current = row["request_id"]
        entries.append(row)
    return entries


def _language(root: Path) -> str:
    language = LocalConversationStore.load_interface_language(root) or "en"
    return language if language in _WELCOME else "en"


def ensure_thread(root: Path, draft: Mapping[str, Any], *, now: str) -> str:
    """Create the draft's thread once, rebuilding it from the draft when it already has turns.

    Idempotent: an existing thread is returned untouched.
    """
    conversation_id = thread_of(draft)
    store = LocalConversationStore(root, conversation_id)
    if store._main_directory().exists():
        return conversation_id
    if conversation_id != thread_id(str(draft["draft_id"])):
        # A draft bound to an ordinary conversation never creates or rebuilds it.
        return conversation_id
    LocalConversationStore.create_conversation(root, now=now, conversation_id=conversation_id)
    language = _language(root)
    entries = with_request_ids(list(draft.get("history", ())))
    if not any(row.get("role") in {"user", "case"} for row in entries):
        store.append_turn(
            request_id="hefesto-welcome",
            role="assistant",
            text=_WELCOME[language],
            created_at=now,
            status="completed",
            speaker_id=SPEAKER,
        )
    for row in entries:
        append_entry(root, conversation_id, row, now=now, language=language)
    return conversation_id


def append_entry(
    root: Path,
    conversation_id: str,
    entry: Mapping[str, Any],
    *,
    now: str,
    language: str | None = None,
) -> None:
    """Add one draft entry to its thread as the matching turn; a repeated entry is ignored."""
    store = LocalConversationStore(root, conversation_id)
    language = language or _language(root)
    role = entry.get("role")
    request_id = str(entry["request_id"])
    if role == "user" and entry.get("relayed_from"):
        # A message handed over from Odyssey is already the person's turn in the conversation.
        return
    if role == "user":
        kwargs: dict[str, Any] = {"role": "user", "text": str(entry.get("text") or "…")}
    elif role == "assistant":
        kwargs = {
            "role": "assistant",
            "text": str(entry.get("text") or "…"),
            "status": "failed" if entry.get("failed") else "completed",
            "speaker_id": SPEAKER,
        }
        if isinstance(entry.get("estimated_cost"), Mapping):
            # Hefesto's own calls and its simulations' calls; no other journey evidence.
            kwargs["request_detail"] = {
                "request_id": request_id,
                "operational": {"total_duration_ms": None, "stages": []},
                "changes": {"affected_stable_note_ids": [], "units": []},
                "estimated_cost": dict(entry["estimated_cost"]),
            }
    elif role == "case" and isinstance(entry.get("case"), Mapping):
        message = str(entry["case"].get("message", ""))[:300]
        kwargs = {
            "role": "assistant",
            "text": _CASE[language].format(message=message),
            "status": "completed",
            "speaker_id": SPEAKER,
        }
    elif role == "published":
        kwargs = {
            "role": "assistant",
            "text": _PUBLISHED[language],
            "status": "completed",
            "speaker_id": SPEAKER,
        }
    elif role == "decision" and entry.get("decision") in _DECISION:
        kwargs = {
            "role": "assistant",
            "text": _DECISION[str(entry["decision"])][language],
            "status": "completed",
            "speaker_id": SPEAKER,
        }
    else:
        return
    if store._find_committed_turn(request_id, kwargs["role"]) is not None:
        return
    try:
        store.append_turn(request_id=request_id, created_at=now, **kwargs)
    except ConversationError:
        if store._find_committed_turn(request_id, kwargs["role"]) is None:
            raise
