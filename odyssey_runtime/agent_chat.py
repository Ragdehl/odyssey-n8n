"""Talking with a personal agent and its first bounded action (Olimpo phase 3, 24/12/2026).

The person opens the agent's own thread from its sheet. Each message is one structured turn of
the agent (one model call, plus a bounded read loop when it may read notes). It may ask for one
delegation to Hermes (a task or a note change), which Core only ever keeps as a proposal: once the
person confirms it, the page sends the exact request as the person's own message to a new
conversation, where Hermes applies its own confirmations. The agent answers in its own
voice and may ask for operational reminders and for entries in its own memory; Core decides each
request with the grant the person gave (``agent_capabilities.decide``) and:

- ``autonomous``: creates the reminder with the existing executor (``ReminderService
  .execute_action``) under a key derived from the turn, so a retried turn never creates twice;
- ``proposal`` or ``limit_reached``: keeps a proposal that only the person's explicit
  confirmation executes (same key, same idempotence);
- ``not_granted``: nothing happens and a fixed sentence says so.

The agent's own words never claim an effect: Core adds a fixed, localized line per request
after deciding it, and the agent's confirmation sentence only when the reminder exists. Every
request is traced (agent, capability, mode, decision, turn, reminder id) in the agent's journal
in the person's root. Nothing here runs periodically, reads SQL, writes notes or touches Hermes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import LocalConversationStore
from odyssey_core.observability import normalize_provider_usage
from odyssey_core.reminders import ReminderError, normalize_spec

from . import agent_capabilities as caps
from . import agent_memory, agent_templates
from .forge import DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, ForgeResponseClient

THREAD_PREFIX = "agent-"
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_REQUEST = re.compile(r"^agent-[A-Za-z0-9_-]{6,64}$")
MAX_MESSAGE = 4000
MAX_REMINDERS_PER_TURN = 5
MAX_MEMORY_PER_TURN = 3
_JOURNAL_LIMIT = 500
_PROPOSAL_LIMIT = 50
REMINDER_CAPABILITY = "reminders.create"
CHANGE_CAPABILITY = "reminders.change_own"
MAX_CHANGES_PER_TURN = 5
# Bounded delegation (24/12): one request per turn, depth 1, never autonomous; only Hermes has an
# Hermes, Atenea and Hefesto receive the person's confirmed message in a new conversation; Iris is
# consulted at once (read only, nothing saved). No specialist calls the agent back or delegates.
MAX_DELEGATIONS_PER_TURN = 1
MAX_DELEGATION_TEXT = 2000
_DELEGATION_CONTEXT = 5
SPECIALIST_NAMES = {
    "odyssey": "Hermes",
    "iris": "Iris",
    "hefesto": "Hefesto",
    "athena_guide": "Atenea",
}
# The visible names in each interface language (kept in step with ui-text.js).
_LOCAL_NAMES = {
    "Hermes": {"fr": "Hermès"},
    "Atenea": {"ca": "Atena", "fr": "Athéna", "en": "Athena"},
    "Hefesto": {"ca": "Hefest", "fr": "Héphaïstos", "en": "Hephaestus"},
    "Iris": {},
}
_VISUALS_LIMIT = 10
EDITORIAL_CAPABILITY = "notes.editorial"
MAX_EDITORIAL_CHANGES = 8
# Changes the editorial content of the origin note: ``(changes, request_id)`` → ``{"note_id",
# "name", "applied", "skipped", "undo_id"}`` (#203); Core applies them in one checked edit.
EditorialExecutor = Callable[[Sequence[Mapping[str, Any]], str], Mapping[str, Any]]


class AgentChatError(ValueError):
    """The agent conversation request cannot be applied; nothing was changed."""


# Fixed texts (no AI) ------------------------------------------------------------------------

_TEXT: dict[str, dict[str, str]] = {
    "welcome": {
        "es": "Soy {name}. {mission}",
        "ca": "Soc {name}. {mission}",
        "fr": "Je suis {name}. {mission}",
        "en": "I’m {name}. {mission}",
    },
    "created": {
        "es": "Recordatorio creado: {text} ({when}).",
        "ca": "Recordatori creat: {text} ({when}).",
        "fr": "Rappel créé : {text} ({when}).",
        "en": "Reminder created: {text} ({when}).",
    },
    "proposed": {
        "es": "Propuesta de recordatorio, pendiente de tu confirmación: {text} ({when}).",
        "ca": "Proposta de recordatori, pendent de la teva confirmació: {text} ({when}).",
        "fr": "Proposition de rappel, en attente de votre confirmation : {text} ({when}).",
        "en": "Reminder proposal, waiting for your confirmation: {text} ({when}).",
    },
    "limit": {
        "es": "Ya he usado hoy el límite de recordatorios automáticos ({limit}), así que te "
        "lo propongo en vez de crearlo.",
        "ca": "Avui ja he fet servir el límit de recordatoris automàtics ({limit}), així que "
        "te’l proposo en lloc de crear-lo.",
        "fr": "J’ai déjà atteint aujourd’hui la limite de rappels automatiques ({limit}) : je "
        "vous le propose au lieu de le créer.",
        "en": "I have already used today’s limit of automatic reminders ({limit}), so I "
        "propose it instead of creating it.",
    },
    "not_granted": {
        "es": "No tengo permiso para crear recordatorios. Puedes dármelo desde mi ficha "
        "(Editar con Gaia).",
        "ca": "No tinc permís per crear recordatoris. Me’l pots donar des de la meva fitxa "
        "(Editar amb Gaia).",
        "fr": "Je n’ai pas l’autorisation de créer des rappels. Vous pouvez me la donner depuis "
        "ma fiche (Modifier avec Gaïa).",
        "en": "I don’t have permission to create reminders. You can grant it from my sheet "
        "(Edit with Gaia).",
    },
    "unusable": {
        "es": "No he podido preparar un recordatorio: falta una fecha u hora utilizable.",
        "ca": "No he pogut preparar un recordatori: falta una data o hora utilitzable.",
        "fr": "Je n’ai pas pu préparer un rappel : il manque une date ou une heure utilisable.",
        "en": "I could not prepare a reminder: a usable date or time is missing.",
    },
    "remembered": {
        "es": "Lo guardo en mi memoria: {text}",
        "ca": "Ho deso a la meva memòria: {text}",
        "fr": "Je le garde en mémoire : {text}",
        "en": "I keep it in my memory: {text}",
    },
    "memory_not_granted": {
        "es": "No tengo permiso para guardar memoria propia, así que no lo he guardado.",
        "ca": "No tinc permís per desar memòria pròpia, així que no ho he desat.",
        "fr": "Je n’ai pas l’autorisation de garder ma propre mémoire : je ne l’ai pas gardé.",
        "en": "I don’t have permission to keep my own memory, so I did not save it.",
    },
    "empty": {
        "es": "No he sabido qué responder. ¿Puedes decírmelo de otra forma?",
        "ca": "No he sabut què respondre. M’ho pots dir d’una altra manera?",
        "fr": "Je n’ai pas su quoi répondre. Pouvez-vous le dire autrement ?",
        "en": "I didn’t manage to answer. Could you say it another way?",
    },
    "changed": {
        "es": "Recordatorio cambiado: {text} ({when}).",
        "ca": "Recordatori canviat: {text} ({when}).",
        "fr": "Rappel modifié : {text} ({when}).",
        "en": "Reminder changed: {text} ({when}).",
    },
    "cancelled": {
        "es": "Recordatorio cancelado: {text}.",
        "ca": "Recordatori cancel·lat: {text}.",
        "fr": "Rappel annulé : {text}.",
        "en": "Reminder cancelled: {text}.",
    },
    "proposed_update": {
        "es": "Propuesta de cambio, pendiente de tu confirmación: {text} ({when}).",
        "ca": "Proposta de canvi, pendent de la teva confirmació: {text} ({when}).",
        "fr": "Proposition de modification, en attente de votre confirmation : {text} ({when}).",
        "en": "Change proposal, waiting for your confirmation: {text} ({when}).",
    },
    "proposed_cancel": {
        "es": "Propuesta de cancelar, pendiente de tu confirmación: {text}.",
        "ca": "Proposta de cancel·lar, pendent de la teva confirmació: {text}.",
        "fr": "Proposition d’annulation, en attente de votre confirmation : {text}.",
        "en": "Cancellation proposal, waiting for your confirmation: {text}.",
    },
    "not_own": {
        "es": "Solo puedo cambiar o cancelar recordatorios activos que creé yo.",
        "ca": "Només puc canviar o cancel·lar recordatoris actius que vaig crear jo.",
        "fr": "Je ne peux modifier ou annuler que les rappels actifs que j’ai créés.",
        "en": "I can only change or cancel active reminders that I created.",
    },
    "not_granted_change": {
        "es": "No tengo permiso para cambiar mis recordatorios. Puedes dármelo desde mi ficha "
        "(Editar con Gaia).",
        "ca": "No tinc permís per canviar els meus recordatoris. Me’l pots donar des de la meva "
        "fitxa (Editar amb Gaia).",
        "fr": "Je n’ai pas l’autorisation de modifier mes rappels. Vous pouvez me la donner depuis "
        "ma fiche (Modifier avec Gaïa).",
        "en": "I don’t have permission to change my reminders. You can grant it from my sheet "
        "(Edit with Gaia).",
    },
    "delegation_proposed": {
        "es": "Propuesta para {specialist}, pendiente de tu confirmación: «{text}».",
        "ca": "Proposta per a {specialist}, pendent de la teva confirmació: «{text}».",
        "fr": "Proposition pour {specialist}, en attente de votre confirmation : « {text} ».",
        "en": "Proposal for {specialist}, waiting for your confirmation: “{text}”.",
    },
    "delegated": {
        "es": "Se lo he pasado a {specialist} en una conversación nueva. Allí verás lo que haga y "
        "confirmarás lo que guarde.",
        "ca": "Ho he passat a {specialist} en una conversa nova. Allà veuràs què fa i confirmaràs "
        "el que desi.",
        "fr": "Je l’ai transmis à {specialist} dans une nouvelle conversation. Vous y verrez ce "
        "qu’il fait et confirmerez ce qu’il enregistre.",
        "en": "I passed it to {specialist} in a new conversation. There you will see what it does "
        "and confirm what it saves.",
    },
    "delegation_not_granted": {
        "es": "No tengo permiso para pedírselo a {specialist}. Puedes dármelo desde mi ficha "
        "(Editar con Gaia).",
        "ca": "No tinc permís per demanar-ho a {specialist}. Me’l pots donar des de la meva fitxa "
        "(Editar amb Gaia).",
        "fr": "Je n’ai pas l’autorisation de le demander à {specialist}. Vous pouvez me la donner "
        "depuis ma fiche (Modifier avec Gaïa).",
        "en": "I don’t have permission to ask {specialist} for this. You can grant it from my "
        "sheet (Edit with Gaia).",
    },
    "delegation_unavailable": {
        "es": "Todavía no puedo pedirle nada a {specialist} desde aquí.",
        "ca": "Encara no puc demanar res a {specialist} des d’aquí.",
        "fr": "Je ne peux pas encore demander quoi que ce soit à {specialist} d’ici.",
        "en": "I can’t ask {specialist} for anything from here yet.",
    },
    "iris_ready": {
        "es": "Iris: he dibujado «{title}» con lo que hay en tus notas.",
        "ca": "Iris: he dibuixat «{title}» amb el que hi ha a les teves notes.",
        "fr": "Iris : j’ai dessiné « {title} » avec ce qu’il y a dans vos notes.",
        "en": "Iris: I drew “{title}” from what is in your notes.",
    },
    "iris_drew": {
        "es": "Iris: he dibujado «{title}». Es una ilustración, no datos de tus notas.",
        "ca": "Iris: he dibuixat «{title}». És una il·lustració, no dades de les teves notes.",
        "fr": "Iris : j’ai dessiné « {title} ». C’est une illustration, pas des données de vos notes.",
        "en": "Iris: I drew “{title}”. It is an illustration, not data from your notes.",
    },
    "iris_said": {
        "es": "Iris: {text}",
        "ca": "Iris: {text}",
        "fr": "Iris : {text}",
        "en": "Iris: {text}",
    },
    "iris_unavailable": {
        "es": "Iris: no he podido preparar esa visualización con tus notas.",
        "ca": "Iris: no he pogut preparar aquesta visualització amb les teves notes.",
        "fr": "Iris : je n’ai pas pu préparer cette visualisation avec vos notes.",
        "en": "Iris: I could not prepare that visualization from your notes.",
    },
    "delegation_unusable": {
        "es": "No he podido preparar la petición: estaba vacía.",
        "ca": "No he pogut preparar la petició: era buida.",
        "fr": "Je n’ai pas pu préparer la demande : elle était vide.",
        "en": "I could not prepare the request: it was empty.",
    },
    "delegation_rejected": {
        "es": "De acuerdo, no se lo paso a {specialist}.",
        "ca": "D’acord, no ho passo a {specialist}.",
        "fr": "D’accord, je ne le transmets pas à {specialist}.",
        "en": "All right, I won’t pass it to {specialist}.",
    },
    "delegation_revoked": {
        "es": "Ya no tengo permiso para pedírselo a {specialist}, así que no se lo he pasado.",
        "ca": "Ja no tinc permís per demanar-ho a {specialist}, així que no li ho he passat.",
        "fr": "Je n’ai plus l’autorisation de le demander à {specialist} : je ne l’ai pas transmis.",
        "en": "I no longer have permission to ask {specialist}, so I did not pass it on.",
    },
    # #203: the editorial content of the origin note, changed only on the person's explicit ask.
    "editorial_done": {
        "es": "He actualizado el contenido de «{name}».",
        "ca": "He actualitzat el contingut de «{name}».",
        "fr": "J’ai mis à jour le contenu de « {name} ».",
        "en": "I updated the content of “{name}”.",
    },
    "editorial_partial": {
        "es": "He actualizado el contenido de «{name}»; {count} de los cambios no se han podido aplicar.",
        "ca": "He actualitzat el contingut de «{name}»; {count} dels canvis no s’han pogut aplicar.",
        "fr": "J’ai mis à jour le contenu de « {name} » ; {count} des changements n’ont pas pu être appliqués.",
        "en": "I updated the content of “{name}”; {count} of the changes could not be applied.",
    },
    "editorial_failed": {
        "es": "No he podido cambiar el contenido de la nota; sigue como estaba.",
        "ca": "No he pogut canviar el contingut de la nota; continua com estava.",
        "fr": "Je n’ai pas pu modifier le contenu de la note ; il reste tel quel.",
        "en": "I could not change the content of the note; it is as it was.",
    },
    "editorial_not_granted": {
        "es": "No tengo permiso para editar el contenido de tus notas, así que no lo he cambiado.",
        "ca": "No tinc permís per editar el contingut de les teves notes, així que no l’he canviat.",
        "fr": "Je n’ai pas l’autorisation de modifier le contenu de vos notes : je ne l’ai pas changé.",
        "en": "I am not allowed to edit the content of your notes, so I did not change it.",
    },
    "editorial_no_note": {
        "es": "Solo puedo editar el contenido de la nota desde la que abriste la conversación; esta no viene de ninguna.",
        "ca": "Només puc editar el contingut de la nota des de la qual vas obrir la conversa; aquesta no en ve de cap.",
        "fr": "Je ne peux modifier que le contenu de la note depuis laquelle vous avez ouvert la conversation ; celle-ci n’en vient d’aucune.",
        "en": "I can only edit the content of the note you opened the conversation from; this one comes from none.",
    },
    "rejected": {
        "es": "De acuerdo, no creo ese recordatorio.",
        "ca": "D’acord, no creo aquest recordatori.",
        "fr": "D’accord, je ne crée pas ce rappel.",
        "en": "All right, I won’t create that reminder.",
    },
    "revoked": {
        "es": "Ya no tengo permiso para crear recordatorios, así que no lo he creado.",
        "ca": "Ja no tinc permís per crear recordatoris, així que no l’he creat.",
        "fr": "Je n’ai plus l’autorisation de créer des rappels : je ne l’ai pas créé.",
        "en": "I no longer have permission to create reminders, so I did not create it.",
    },
}


def _say(key: str, language: str, **values: Any) -> str:
    table = _TEXT[key]
    return table.get(language, table["en"]).format(**values)


def _language(value: Any) -> str:
    """The page's language; Spanish when none is known, like the rest of the page (#190)."""
    text = str(value or "es")[:2]
    return text if text in _TEXT["welcome"] else "es"


# Records ------------------------------------------------------------------------------------


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


MAX_THREADS = 50


def thread_id(agent_id: str, index: int | None = None) -> str:
    """The instance's first thread is ``agent-<id>``; more are ``agent-<id>_<n>`` (#177).

    ``_`` never occurs in an agent id, so a thread names exactly one instance.
    """
    if index is None or index == 1:
        return f"{THREAD_PREFIX}{agent_id}"
    if type(index) is not int or not 2 <= index <= MAX_THREADS:
        raise AgentChatError("thread number is invalid")
    return f"{THREAD_PREFIX}{agent_id}_{index}"


def thread_ref(conversation_id: Any) -> tuple[str, int] | None:
    """The instance and the thread number a conversation id names, if it is an agent thread."""
    if not isinstance(conversation_id, str) or not conversation_id.startswith(THREAD_PREFIX):
        return None
    rest = conversation_id[len(THREAD_PREFIX) :]
    agent_id, _sep, number = rest.partition("_")
    if not _ID.fullmatch(agent_id):
        return None
    if not _sep:
        return agent_id, 1
    # ASCII digits only: ``isdigit`` also accepts other scripts' digits (#190).
    if not (number.isascii() and number.isdigit()) or number.startswith("0"):
        return None
    if not 2 <= int(number) <= MAX_THREADS:
        return None
    return agent_id, int(number)


def own_thread(agent_id: str, conversation_id: Any) -> str:
    """The conversation id if it is one of this instance's threads, else its first thread."""
    if conversation_id is None:
        return thread_id(agent_id)
    ref = thread_ref(conversation_id)
    if ref is None or ref[0] != agent_id:
        raise AgentChatError("the thread is not this agent's")
    return thread_id(agent_id, ref[1])


def speaker_id(agent_id: str) -> str:
    """A personal agent speaks with its own id (``pa-…``), never with a native speaker's."""
    return agent_id


def agent_id_of(conversation_id: str) -> str | None:
    ref = thread_ref(conversation_id)
    return ref[0] if ref is not None else None


def _journal_path(root: Path, workspace: str, agent_id: str) -> Path:
    if not _ID.fullmatch(agent_id):
        raise AgentChatError("agent id is invalid")
    return root / "agent-actions" / _digest(workspace) / f"{agent_id}.json"


def load_journal(root: Path, workspace: str, agent_id: str) -> dict[str, Any]:
    """The agent's trace: answered turns, proposals and every decided request."""
    path = _journal_path(root, workspace, agent_id)
    if not path.exists():
        return {
            "agent_id": agent_id,
            "workspace_digest": _digest(workspace),
            "revision": 0,
            "turns": {},
            "proposals": [],
            "actions": [],
        }
    try:
        record = LocalConversationStore._read_json(path)
    except ConversationError as error:
        raise AgentChatError("agent journal is unavailable") from error
    if record.get("agent_id") != agent_id or record.get("workspace_digest") != _digest(workspace):
        raise AgentChatError("agent journal is unavailable")
    return record


def _save_journal(root: Path, workspace: str, record: dict[str, Any]) -> None:
    record["revision"] = int(record["revision"]) + 1
    record["actions"] = record["actions"][-_JOURNAL_LIMIT:]
    try:
        LocalConversationStore._write(_journal_path(root, workspace, record["agent_id"]), record)
    except ConversationError as error:
        raise AgentChatError("agent journal could not be written") from error


def delete_journal(root: Path, workspace: str, agent_id: str) -> None:
    path = _journal_path(root, workspace, agent_id)
    if path.exists():
        path.unlink()


def used_today(journal: Mapping[str, Any], capability_id: str, local_date: str) -> int:
    """Autonomous effects of one capability on the person's local day (Core counts them)."""
    return sum(
        1
        for row in journal["actions"]
        if row["capability_id"] == capability_id
        and row["decision"] == "autonomous"
        and row["outcome"] in {"created", "changed", "cancelled"}
        and row["local_date"] == local_date
    )


def public_journal(
    journal: Mapping[str, Any], conversation_id: str | None = None
) -> dict[str, Any]:
    """The sheet's view; with a thread, only the proposals made in that thread (a proposal
    from before #177 belongs to the instance's first thread)."""
    first = thread_id(str(journal["agent_id"]))
    return {
        "revision": journal["revision"],
        "proposals": [
            row
            for row in journal["proposals"]
            if row["status"] == "pending"
            and (conversation_id is None or row.get("thread_id", first) == conversation_id)
        ],
        "actions": list(journal["actions"][-50:]),
        "visuals": list(journal.get("visuals", ())[-3:]),
    }


# Thread -------------------------------------------------------------------------------------


def ensure_thread(
    root: Path,
    agent: Mapping[str, Any],
    *,
    now: str,
    language: str,
    conversation_id: str | None = None,
) -> str:
    """Create one of the agent's threads once with a fixed welcome from its sheet (no AI)."""
    conversation_id = own_thread(agent["agent_id"], conversation_id)
    store = LocalConversationStore(root, conversation_id)
    if store._main_directory().exists():
        return conversation_id
    LocalConversationStore.create_conversation(root, now=now, conversation_id=conversation_id)
    store.append_turn(
        request_id="agent-welcome",
        role="assistant",
        text=_say(
            "welcome",
            language,
            name=agent["name"],
            mission=agent.get("description") or agent.get("mission") or "",
        ).strip(),
        created_at=now,
        status="completed",
        speaker_id=speaker_id(agent["agent_id"]),
    )
    return conversation_id


_HISTORY_TURNS = 12
_HISTORY_BYTES = 12000


def history(
    root: Path,
    agent_id: str,
    journal: Mapping[str, Any] | None = None,
    conversation_id: str | None = None,
) -> list[dict[str, str]]:
    """The thread's newest turns as the agent said them.

    The visible thread joins the agent's words with Core's fixed lines (created, proposed, not
    allowed) and the person's confirmations. The model receives only its own words: what Core
    did reaches it as data (``pending_proposals``, ``delegations``, reminders), because a past
    fixed line read as its own speech led it to deny a grant it had (pilot of 24/12).
    """
    try:
        turns = LocalConversationStore(root, own_thread(agent_id, conversation_id)).load_main_page(
            limit=_HISTORY_TURNS
        )["turns"]
    except ConversationError:
        return []
    recorded = (journal or {}).get("turns", {})
    rows: list[dict[str, str]] = []
    for turn in turns:
        role, request_id = turn.get("role"), str(turn.get("request_id") or "")
        if role not in {"user", "assistant"}:
            continue
        text = str(turn.get("text") or "")
        if role == "assistant":
            if request_id.startswith("confirm-"):
                continue  # a fixed line after the person's decision, never the agent's words
            own = recorded.get(request_id, {})
            if "agent_answer" in own:
                text = own["agent_answer"]
        if text.strip():
            rows.append({"role": role, "text": text})
    kept: list[dict[str, str]] = []
    size = 0
    for row in reversed(rows):
        size += len(row["text"].encode("utf-8"))
        if size > _HISTORY_BYTES:
            break
        kept.append(row)
    return list(reversed(kept))


def _append(
    root: Path,
    agent_id: str,
    *,
    request_id: str,
    message: str | None,
    answer: str,
    now: str,
    conversation_id: str | None = None,
) -> None:
    # A proposal made in an ordinary conversation (#203) is answered there; else the agent's own.
    ordinary = isinstance(conversation_id, str) and thread_ref(conversation_id) is None
    store = LocalConversationStore(
        root, conversation_id if ordinary else own_thread(agent_id, conversation_id)
    )
    if message is not None and store._find_committed_turn(request_id, "user") is None:
        store.append_turn(request_id=request_id, role="user", text=message, created_at=now)
    if store._find_committed_turn(request_id, "assistant") is None:
        store.append_turn(
            request_id=request_id,
            role="assistant",
            text=answer,
            created_at=now,
            status="completed",
            speaker_id=speaker_id(agent_id),
        )


# The agent's turn ---------------------------------------------------------------------------


def response_schema() -> dict[str, Any]:
    def strict(properties: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": dict(properties),
            "required": list(properties),
        }

    return strict(
        {
            "answer": {"type": "string"},
            "reminders": {
                "type": "array",
                "items": strict(
                    {
                        "text": {"type": "string"},
                        "at": {"type": "string"},
                        "offsets": {"type": "array", "items": {"type": "string"}},
                        "recurrence_json": {"type": ["string", "null"]},
                        "confirmation": {"type": "string"},
                    }
                ),
            },
            "reminder_changes": {
                "type": "array",
                "items": strict(
                    {
                        "reminder_id": {"type": "string"},
                        "action": {"type": "string", "enum": ["update", "cancel"]},
                        "text": {"type": ["string", "null"]},
                        "at": {"type": ["string", "null"]},
                        "offsets": {"type": "array", "items": {"type": "string"}},
                        "recurrence_json": {"type": ["string", "null"]},
                        "confirmation": {"type": "string"},
                    }
                ),
            },
            "delegations": {
                "type": "array",
                "items": strict(
                    {
                        "capability_id": {"type": "string", "enum": list(caps.DELEGATION_IDS)},
                        "request": {"type": "string"},
                    }
                ),
            },
            "memory_entries": {
                "type": "array",
                "items": strict(
                    {
                        "kind": {"type": "string", "enum": list(agent_memory.KINDS)},
                        "text": {"type": "string"},
                    }
                ),
            },
            "editorial_changes": {
                "type": "array",
                "items": strict(
                    {
                        "action": {"type": "string", "enum": ["replace", "insert"]},
                        "block_key": {"type": ["string", "null"]},
                        "kind": {"type": "string", "enum": ["text", "code", "visual"]},
                        "text": {"type": "string"},
                        "language": {"type": ["string", "null"]},
                    }
                ),
            },
            "explanation": {"type": "string"},
        }
    )


def turn_context(
    agent: Mapping[str, Any],
    *,
    memory: Mapping[str, Any],
    journal: Mapping[str, Any],
    history: Sequence[Mapping[str, str]],
    reminders: Sequence[Mapping[str, Any]] | None,
    message: str,
    own_reminders: Sequence[Mapping[str, Any]] | None = None,
    language: str,
    clock: Mapping[str, str],
    local_date: str,
    delegation_status: Mapping[str, str] | None = None,
    scope: Mapping[str, Any] | None = None,
    origin_note: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """What the agent receives: its sheet, its grants as Core will decide them, its memory.

    ``scope`` (#177): the instance's root and the notes Core found linked to it. It reaches the
    agent only with ``notes.read``: a scope is focus, never a way to read notes.
    """
    permissions = caps.effective_permissions(agent["permissions"])
    grants = []
    for capability_id, grant in permissions.items():
        if grant.get("mode", "off") == "off":
            continue
        row: dict[str, Any] = {"id": capability_id, "mode": grant["mode"]}
        if grant.get("limits"):
            row["limits"] = dict(grant["limits"])
            row["used_today"] = used_today(journal, capability_id, local_date)
        row["available_now"] = capability_id in AVAILABLE_NOW
        grants.append(row)
    context: dict[str, Any] = {
        "agent": {
            **{key: agent.get(key) for key in ("name", "description", "mission")},
            "instructions": agent_templates.current_instructions(agent),
            # How the person wants this instance to work with them (its own text, else the
            # template's default); a way of working, never a grant (31/12/2026).
            "preferences": agent_templates.current_preferences(agent, language),
        },
        "grants": grants,
        "own_memory": memory,
        "pending_proposals": [
            {"text": row["spec"]["text"], "at": row["spec"]["anchor"]["at"]}
            if row.get("kind") != "delegation"
            else {"delegation": row["capability_id"], "request": row["request"]}
            for row in journal["proposals"]
            if row["status"] == "pending"
        ],
        # What became of earlier delegations: Core's own records, never a simulated reply.
        "delegations": delegation_summary(journal, delegation_status or {}),
        "conversation_history": list(history),
        "reference_time": dict(clock),
        "user_message": message,
        "active_language": language,
    }
    if reminders is not None:
        context["reminders"] = list(reminders)
    if own_reminders is not None:
        context["own_reminders"] = [
            {key: row.get(key) for key in ("id", "text", "anchor", "offsets", "recurrence")}
            for row in own_reminders
            if row.get("status") == "active"
        ]
    context["can_read_notes"] = permissions.get("notes.read", {}).get("mode", "off") != "off"
    if scope is not None and context["can_read_notes"]:
        context["scope"] = dict(scope)
    if origin_note is not None:
        # #203: the note the conversation was opened from; its editorial blocks (what the agent
        # may change on request) only with ``notes.read``, never the history of facts.
        context["origin_note"] = {
            key: origin_note[key] for key in ("note_id", "name", "type") if key in origin_note
        }
        if context["can_read_notes"] and "blocks" in origin_note:
            context["origin_note"]["blocks"] = [dict(row) for row in origin_note["blocks"]]
    return context


def delegation_summary(
    journal: Mapping[str, Any], conversation_status: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The newest delegations: ``proposal``, ``refused`` or ``sent`` (with the conversation's
    recorded state: ``not_started``, ``in_progress``, ``completed``, ``needs_user`` or
    ``failed``)."""
    rows = []
    for row in journal["proposals"]:
        if row.get("kind") != "delegation":
            continue
        status = {"pending": "proposal", "accepted": "sent"}.get(row["status"], "refused")
        item = {"capability_id": row["capability_id"], "request": row["request"], "status": status}
        if status == "sent":
            item["conversation_status"] = conversation_status.get(
                row.get("conversation_id", ""), "not_started"
            )
        rows.append(item)
    for row in journal.get("visuals", ()):
        rows.append(
            {
                "capability_id": row["capability_id"],
                "request": row["request"],
                "status": "done" if row["state"] == "ready" else "unavailable",
                **({"title": row["title"]} if row.get("title") else {}),
            }
        )
    return rows[-_DELEGATION_CONTEXT:]


def delegation_ids(key: str) -> tuple[str, str]:
    """The new conversation and the delivery request of an accepted delegation, from its key:
    a retried confirmation reuses both, so the request is delivered once."""
    digest = _digest(key)
    return f"thread-{digest[:32]}", f"delegation-{digest[32:56]}"


# Capabilities that have a bounded executor in this increment (the rest are refused by Core
# and described to the agent as not available yet).
AVAILABLE_NOW = caps.EXECUTABLE_NOW


# Reading the person's notes (``notes.read``): the single agent's own read handlers over the same
# account index, never SQL, in a bounded loop. Same tool definitions, except that semantic search
# takes no SQL scope.
MAX_READ_ROUNDS = 4
MAX_READ_CALLS_PER_ROUND = 4
MAX_TOOL_OUTPUT_CHARS = 12000
READ_TOOL_NAMES = ("search_semantic", "read_notes", "explore_relations", "read_atomic_facts")


def read_tools() -> list[dict[str, Any]]:
    from .single_agent.agent import TOOLS

    tools = []
    for tool in TOOLS:
        if tool["name"] not in READ_TOOL_NAMES:
            continue
        if tool["name"] == "search_semantic":
            tool = {
                **tool,
                "description": "Rank the person's notes by meaning (local embeddings). Scores are "
                "not proof of membership or exhaustiveness.",
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
                    "required": ["query", "limit"],
                },
            }
        tools.append(tool)
    return tools


class NoteReader:
    """The read handlers of the single agent, bound to the person's own index (no SQL)."""

    def __init__(self, single_agent: Any) -> None:
        self.agent = single_agent
        self.calls: list[dict[str, Any]] = []

    def __call__(self, name: str, args: Mapping[str, Any]) -> dict[str, Any]:
        if name not in READ_TOOL_NAMES:
            raise AgentChatError("reading tool is not offered")
        args = dict(args)
        if name == "search_semantic":
            args = {
                "query": str(args.get("query", "")),
                "limit": max(1, min(int(args.get("limit") or 8), 20)),
                "scope_sql": None,
            }
        if name in {"read_notes", "explore_relations", "read_atomic_facts"}:
            args["note_ids"] = [str(item) for item in list(args.get("note_ids") or ())[:12]]
        if name == "read_notes":
            args["related_limit"] = max(0, min(int(args.get("related_limit") or 8), 20))
            args["query"] = str(args.get("query", ""))
        if name == "explore_relations":
            args["depth"] = 1 if args.get("depth") != 2 else 2
            args["max_neighbors"] = max(1, min(int(args.get("max_neighbors") or 10), 20))
        handler = getattr(self.agent, f"_{name}")
        result = handler(args)
        ids = sorted(_note_ids(result))[:50]
        self.calls.append({"tool": name, "note_ids": ids})
        return result


def _note_ids(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key in {"id", "source_id", "note_id"} and isinstance(item, str):
                found.add(item)
            else:
                found |= _note_ids(item)
    elif isinstance(value, list):
        for item in value:
            found |= _note_ids(item)
    return found


def _add_usage(
    total: dict[str, int] | None, usage: Mapping[str, Any] | None
) -> dict[str, int] | None:
    if usage is None:
        return total
    merged = dict(total or {})
    for key, value in usage.items():
        if isinstance(value, int):
            merged[key] = merged.get(key, 0) + value
    return merged


# The one sentence of the chat contract that a scheduled turn replaces (Quirón v1, 28/12/2026):
# the chat prompt itself stays byte-identical; an activation turn swaps only this sentence for
# the activation section, so the agent is never told two opposite things.
_CHAT_ONLY = (
    "No actúas por tu cuenta fuera de esta conversación ni a intervalos: solo respondes a cada "
    "mensaje."
)


def activation_prompt(chat_prompt: str) -> str:
    """The personal-agent prompt for a scheduled turn (``trigger`` present in the context)."""
    if chat_prompt.count(_CHAT_ONLY) != 1:
        raise RuntimeError("personal agent prompt changed: review the activation section")
    section = (Path(__file__).parent / "prompts" / "personal-agent-activation.txt").read_text(
        encoding="utf-8"
    )
    return chat_prompt.replace(_CHAT_ONLY, section.strip())


class PersonalAgentResponder:
    """Pass one personal-agent turn to the configured Responses model (or a synthetic one)."""

    def __init__(
        self,
        client: ForgeResponseClient | None = None,
        *,
        model: str | None = None,
        synthetic: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
        max_output_tokens: int | None = None,
        store: bool | None = None,
        prompt: str = "personal-agent.txt",
        schema: Callable[[], dict[str, Any]] | None = None,
        output_name: str = "personal_agent_turn",
    ) -> None:
        # Native agents with their own contract (Mnemósine, 26/12/2026) reuse this client, read
        # loop and limits with their prompt and output schema.
        self.prompt = prompt
        self.schema = schema or response_schema
        self.output_name = output_name
        self.client = client
        self.model = model or os.environ.get("ODYSSEY_PERSONAL_AGENT_MODEL") or DEFAULT_MODEL
        self.synthetic = synthetic
        self.max_output_tokens = max_output_tokens
        self.store = store
        self.last_request: dict[str, Any] | None = None
        self.last_response: str | None = None
        self.last_usage: dict[str, int] | None = None
        self.last_latency_ms: float | None = None

    def respond(
        self, context: Mapping[str, Any], reader: NoteReader | None = None
    ) -> dict[str, Any]:
        if self.synthetic is not None:
            if reader is not None:
                return dict(self.synthetic(context, reader))
            return dict(self.synthetic(context))
        if self.client is None:
            from openai import OpenAI

            self.client = OpenAI(max_retries=0).responses
        prompt = (Path(__file__).parent / "prompts" / self.prompt).read_text(encoding="utf-8")
        if context.get("trigger") is not None and self.prompt == "personal-agent.txt":
            prompt = activation_prompt(prompt)
        payload: dict[str, Any] = {
            "model": self.model,
            "reasoning": {"effort": DEFAULT_REASONING_EFFORT},
            "input": [
                {"role": "developer", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": self.output_name,
                    "strict": True,
                    "schema": self.schema(),
                }
            },
        }
        if self.max_output_tokens is not None:
            payload["max_output_tokens"] = self.max_output_tokens
        if self.store is not None:
            payload["store"] = self.store
        self.last_request = payload
        self.last_response = None
        started = time.perf_counter()
        self.last_usage = None
        try:
            if reader is None:
                response = self.client.create(**payload)
                self.last_usage = normalize_provider_usage(response)
            else:
                response = self._read_loop(payload, reader)
        finally:
            self.last_latency_ms = (time.perf_counter() - started) * 1000
        raw = getattr(response, "output_text", None)
        self.last_response = raw if isinstance(raw, str) else None
        if getattr(response, "status", None) != "completed" or not isinstance(raw, str) or not raw:
            raise RuntimeError("personal agent response did not complete")
        return json.loads(raw)

    def _read_loop(self, payload: dict[str, Any], reader: NoteReader) -> Any:
        """Bounded rounds of read tools, then the structured answer; the last round reads none."""
        history = list(payload["input"])
        base = {**payload, "tools": read_tools(), "store": False}
        base["include"] = ["reasoning.encrypted_content"]
        response = None
        for round_index in range(MAX_READ_ROUNDS + 1):
            final = round_index == MAX_READ_ROUNDS
            response = self.client.create(
                **{**base, "input": history, **({"tool_choice": "none"} if final else {})}
            )
            self.last_usage = _add_usage(self.last_usage, normalize_provider_usage(response))
            output = list(getattr(response, "output", None) or ())
            calls = [item for item in output if getattr(item, "type", None) == "function_call"]
            if not calls:
                return response
            history.extend(
                item.model_dump(exclude_none=True) if hasattr(item, "model_dump") else dict(item)
                for item in output
            )
            for index, call in enumerate(calls):
                if index >= MAX_READ_CALLS_PER_ROUND:
                    result: Any = {"error": "too many reads in one round; read fewer notes"}
                else:
                    try:
                        result = reader(call.name, json.loads(call.arguments or "{}"))
                    except Exception as error:  # noqa: BLE001 - the model sees a technical error
                        result = {"error": f"{type(error).__name__}: {error}"[:300]}
                text = json.dumps(result, ensure_ascii=False, default=str)
                if len(text) > MAX_TOOL_OUTPUT_CHARS:
                    text = text[:MAX_TOOL_OUTPUT_CHARS] + "…(truncated)"
                history.append(
                    {"type": "function_call_output", "call_id": call.call_id, "output": text}
                )
        return response


# Applying a turn ----------------------------------------------------------------------------

# ``(spec, key) -> reminder``: the existing idempotent executor, bound by the composition to the
# person's workspace and to the agent as author.
ReminderExecutor = Callable[..., Mapping[str, Any]]  # (fields, key, operation, reminder_id)


def _reminder_spec(row: Mapping[str, Any], timezone: str) -> dict[str, Any] | None:
    """The reminder the agent asked for, in the store's shape; None if technically unusable."""
    try:
        recurrence = json.loads(row["recurrence_json"]) if row.get("recurrence_json") else None
        spec = {
            "text": row.get("text"),
            "timezone": timezone,
            "anchor": {"kind": "absolute", "at": row.get("at")},
            "offsets": list(row.get("offsets") or ["PT0S"]),
            "recurrence": recurrence,
            "links": [],
        }
        return normalize_spec(spec)
    except (ReminderError, ValueError, TypeError):
        return None


_REPEATS = {
    "es": {
        "daily": "cada día",
        "weekly": "cada semana",
        "monthly": "cada mes",
        "yearly": "cada año",
    },
    "ca": {
        "daily": "cada dia",
        "weekly": "cada setmana",
        "monthly": "cada mes",
        "yearly": "cada any",
    },
    "fr": {
        "daily": "chaque jour",
        "weekly": "chaque semaine",
        "monthly": "chaque mois",
        "yearly": "chaque année",
    },
    "en": {
        "daily": "every day",
        "weekly": "every week",
        "monthly": "every month",
        "yearly": "every year",
    },
}


def _when(spec: Mapping[str, Any], language: str) -> str:
    """The first moment, and how often it repeats (fixed words; the rule itself is stored)."""
    moment_text = _moment(spec, language)
    frequency = (spec.get("recurrence") or {}).get("frequency")
    repeats = _REPEATS.get(language, _REPEATS["en"]).get(frequency)
    return f"{moment_text}, {repeats}" if repeats else moment_text


def _moment(spec: Mapping[str, Any], language: str) -> str:
    try:
        moment = datetime.fromisoformat(spec["anchor"]["at"])
    except (KeyError, TypeError, ValueError):
        return str(spec.get("anchor", {}).get("at"))
    return (
        moment.strftime("%d/%m/%Y %H:%M") if language != "en" else moment.strftime("%Y-%m-%d %H:%M")
    )


def _key(agent_id: str, request_id: str, index: int) -> str:
    return f"agent:{agent_id}:{request_id}:{index}"


def apply_turn(
    root: Path,
    workspace: str,
    agent: Mapping[str, Any],
    *,
    request_id: str,
    message: str,
    response: Mapping[str, Any],
    language: str,
    now: str,
    timezone: str,
    local_date: str,
    execute_reminder: ReminderExecutor,
    reads: Sequence[Mapping[str, Any]] = (),
    own_reminders: Sequence[Mapping[str, Any]] = (),
    consult_iris: IrisConsultant | None = None,
    silent_ok: bool = False,
    conversation_id: str | None = None,
    edit_content: EditorialExecutor | None = None,
    ordinary_thread: bool = False,
) -> dict[str, Any]:
    """Decide and apply what the agent asked for, trace it, and append the turn to its thread.

    ``ordinary_thread`` (#203): the turn belongs to an ordinary Odyssey conversation
    (``conversation_id``), whose own delivery stores the answer under the agent's name; nothing
    is appended to the agent's threads. ``edit_content`` changes the editorial content of that
    conversation's origin note (``notes.editorial``); None when it has none.

    ``conversation_id``: which of the instance's threads (its first one by default); the
    proposals made in this turn are answered in that thread.

    ``silent_ok`` (a scheduled turn): an answer with nothing to say and nothing asked is kept in
    the journal as ``silent`` and adds nothing to the thread.
    """
    agent_id = agent["agent_id"]
    thread = (
        str(conversation_id)
        if ordinary_thread and conversation_id
        else own_thread(agent_id, conversation_id)
    )
    journal = load_journal(root, workspace, agent_id)
    if request_id in journal["turns"]:
        return journal["turns"][request_id]  # a turn sent twice is answered once
    known = {row["proposal_id"] for row in journal["proposals"]}
    permissions = agent["permissions"]
    lines: list[str] = []
    outcomes: list[dict[str, Any]] = []
    for read in reads:
        journal["actions"].append(
            {
                "at": now,
                "local_date": local_date,
                "request_id": request_id,
                "capability_id": "notes.read",
                "mode": permissions.get("notes.read", {}).get("mode", "off"),
                "decision": "consult",
                "outcome": "read",
                "tool": read["tool"],
                "note_ids": list(read["note_ids"]),
            }
        )
    for index, row in enumerate(list(response.get("reminders") or ())[:MAX_REMINDERS_PER_TURN]):
        spec = _reminder_spec(row, timezone)
        base = {
            "at": now,
            "local_date": local_date,
            "request_id": request_id,
            "capability_id": REMINDER_CAPABILITY,
            "mode": permissions.get(REMINDER_CAPABILITY, {}).get("mode", "off"),
        }
        if spec is None:
            outcome = {**base, "decision": "unusable", "outcome": "not_applied"}
            lines.append(_say("unusable", language))
            outcomes.append(outcome)
            journal["actions"].append(outcome)
            continue
        decided = caps.decide(
            permissions,
            REMINDER_CAPABILITY,
            used_today=used_today(journal, REMINDER_CAPABILITY, local_date),
        )["decision"]
        key = _key(agent_id, request_id, index)
        if decided == "autonomous":
            created = execute_reminder(spec, key)
            outcome = {
                **base,
                "decision": decided,
                "outcome": "created",
                "reminder_id": created["id"],
            }
            confirmation = str(row.get("confirmation") or "").strip()
            lines.append(
                confirmation
                or _say("created", language, text=spec["text"], when=_when(spec, language))
            )
        elif decided in {"proposal", "limit_reached"}:
            proposal_id = f"p-{_digest(key)[:12]}"
            journal["proposals"].append(
                {
                    "proposal_id": proposal_id,
                    "key": key,
                    "request_id": request_id,
                    "capability_id": REMINDER_CAPABILITY,
                    "spec": spec,
                    "confirmation": str(row.get("confirmation") or "").strip(),
                    "status": "pending",
                    "created_at": now,
                }
            )
            journal["proposals"] = journal["proposals"][-_PROPOSAL_LIMIT:]
            outcome = {
                **base,
                "decision": decided,
                "outcome": "proposed",
                "proposal_id": proposal_id,
            }
            if decided == "limit_reached":
                limit = permissions[REMINDER_CAPABILITY].get("limits", {}).get("max_per_day")
                lines.append(_say("limit", language, limit=limit))
            lines.append(_say("proposed", language, text=spec["text"], when=_when(spec, language)))
        else:
            outcome = {**base, "decision": decided, "outcome": "not_applied"}
            lines.append(_say("not_granted", language))
        outcomes.append(outcome)
        journal["actions"].append(outcome)
    _apply_changes(
        journal,
        permissions,
        agent_id=agent_id,
        rows=list(response.get("reminder_changes") or ())[:MAX_CHANGES_PER_TURN],
        own={row["id"]: row for row in own_reminders},
        request_id=request_id,
        language=language,
        now=now,
        local_date=local_date,
        execute_reminder=execute_reminder,
        lines=lines,
        outcomes=outcomes,
    )
    _apply_delegations(
        journal,
        permissions,
        agent_id=agent_id,
        rows=list(response.get("delegations") or ())[:MAX_DELEGATIONS_PER_TURN],
        request_id=request_id,
        language=language,
        now=now,
        local_date=local_date,
        lines=lines,
        outcomes=outcomes,
        consult_iris=consult_iris,
    )
    memory_rows = list(response.get("memory_entries") or ())[:MAX_MEMORY_PER_TURN]
    if memory_rows:
        decided = caps.decide(permissions, "memory.own")["decision"]
        for row in memory_rows:
            base = {
                "at": now,
                "local_date": local_date,
                "request_id": request_id,
                "capability_id": "memory.own",
                "mode": permissions.get("memory.own", {}).get("mode", "off"),
                "decision": decided,
            }
            if decided != "autonomous":
                outcome = {**base, "outcome": "not_applied"}
                lines.append(_say("memory_not_granted", language))
            else:
                try:
                    current = agent_memory.load(root, workspace, agent_id)
                    stored = agent_memory.add_entry(
                        root,
                        workspace,
                        agent_id,
                        current["revision"],
                        kind=row.get("kind"),
                        text=row.get("text"),
                        source={"conversation_id": thread, "request_id": request_id},
                        now=now,
                    )
                    outcome = {
                        **base,
                        "outcome": "remembered",
                        "entry_id": stored["entries"][-1]["id"],
                    }
                    lines.append(_say("remembered", language, text=stored["entries"][-1]["text"]))
                except agent_memory.AgentMemoryError:
                    outcome = {**base, "outcome": "not_applied"}
            outcomes.append(outcome)
            journal["actions"].append(outcome)
    changes = [
        dict(row)
        for row in list(response.get("editorial_changes") or ())[:MAX_EDITORIAL_CHANGES]
        if isinstance(row, Mapping)
    ]
    if changes:
        base = {
            "at": now,
            "local_date": local_date,
            "request_id": request_id,
            "capability_id": EDITORIAL_CAPABILITY,
            "mode": caps.effective_mode(permissions, EDITORIAL_CAPABILITY),
        }
        if base["mode"] != "autonomous":
            outcome = {**base, "decision": "not_granted", "outcome": "not_applied"}
            lines.append(_say("editorial_not_granted", language))
        elif edit_content is None:
            outcome = {**base, "decision": "autonomous", "outcome": "not_applied"}
            lines.append(_say("editorial_no_note", language))
        else:
            error_category = None
            try:
                edited = edit_content(changes, request_id)
            except Exception as error:  # noqa: BLE001 - nothing changed; said with a fixed line
                edited = None
                error_category = getattr(error, "code", None) or type(error).__name__
            if edited is None or not edited.get("applied"):
                # What was refused and why stays in the trace (diagnostic; it decides nothing).
                outcome = {
                    **base,
                    "decision": "autonomous",
                    "outcome": "not_applied",
                    "changes": len(changes),
                    **({"error_category": error_category} if error_category else {}),
                    **(
                        {"skipped_reasons": list(edited.get("skipped_reasons") or ())}
                        if edited
                        else {}
                    ),
                }
                lines.append(_say("editorial_failed", language))
            else:
                outcome = {
                    **base,
                    "decision": "autonomous",
                    "outcome": "edited",
                    "note_id": edited["note_id"],
                    "applied": int(edited["applied"]),
                    "skipped": int(edited.get("skipped") or 0),
                    "undo_id": edited.get("undo_id"),
                    **(
                        {"skipped_reasons": list(edited["skipped_reasons"])}
                        if edited.get("skipped_reasons")
                        else {}
                    ),
                }
                lines.append(
                    _say(
                        "editorial_partial", language, name=edited["name"], count=outcome["skipped"]
                    )
                    if outcome["skipped"]
                    else _say("editorial_done", language, name=edited["name"])
                )
        outcomes.append(outcome)
        journal["actions"].append(outcome)
    for row in journal["proposals"]:
        if row["proposal_id"] not in known:
            row["thread_id"] = thread
    answer = str(response.get("answer") or "").strip()
    joined = "\n\n".join(part for part in (answer, "\n".join(lines)) if part)
    if silent_ok and not joined and not outcomes:
        result = {
            "request_id": request_id,
            "answer": "",
            "agent_answer": "",
            "outcomes": [],
            "silent": True,
            "explanation": str(response.get("explanation") or ""),
        }
        journal["turns"][request_id] = result
        _save_journal(root, workspace, journal)
        return result
    # An empty model answer with nothing decided is never stored as an empty turn.
    text = joined or _say("empty", language)
    result = {
        "request_id": request_id,
        "answer": text,
        "agent_answer": answer,
        "outcomes": outcomes,
        "explanation": str(response.get("explanation") or ""),
    }
    journal["turns"][request_id] = result
    if len(journal["turns"]) > _JOURNAL_LIMIT:
        for stale in list(journal["turns"])[: len(journal["turns"]) - _JOURNAL_LIMIT]:
            journal["turns"].pop(stale)
    _save_journal(root, workspace, journal)
    if not ordinary_thread:
        _append(
            root, agent_id, request_id=request_id, message=message, answer=text, now=now,
            conversation_id=thread,
        )  # fmt: skip
    return result


_SPEC_FIELDS = ("text", "timezone", "anchor", "offsets", "recurrence", "links")


def _apply_changes(
    journal: dict[str, Any],
    permissions: Mapping[str, Any],
    *,
    agent_id: str,
    rows: Sequence[Mapping[str, Any]],
    own: Mapping[str, Mapping[str, Any]],
    request_id: str,
    language: str,
    now: str,
    local_date: str,
    execute_reminder: ReminderExecutor,
    lines: list[str],
    outcomes: list[dict[str, Any]],
) -> None:
    """Changes to reminders this agent created (``reminders.change_own``), decided by Core."""
    for index, row in enumerate(rows):
        base = {
            "at": now,
            "local_date": local_date,
            "request_id": request_id,
            "capability_id": CHANGE_CAPABILITY,
            "mode": permissions.get(CHANGE_CAPABILITY, {}).get("mode", "off"),
        }
        current = own.get(str(row.get("reminder_id")))
        action = row.get("action")
        if (
            current is None
            or current.get("status") != "active"
            or action not in {"update", "cancel"}
        ):
            outcome = {**base, "decision": "not_own", "outcome": "not_applied"}
            lines.append(_say("not_own", language))
            outcomes.append(outcome)
            journal["actions"].append(outcome)
            continue
        fields: dict[str, Any] = {}
        if action == "update":
            if row.get("text"):
                fields["text"] = row["text"]
            if row.get("at"):
                fields["anchor"] = {"kind": "absolute", "at": row["at"]}
            if row.get("offsets"):
                fields["offsets"] = list(row["offsets"])
            try:
                if row.get("recurrence_json"):
                    fields["recurrence"] = json.loads(row["recurrence_json"])
                desired = normalize_spec({key: current.get(key) for key in _SPEC_FIELDS} | fields)
            except (ReminderError, ValueError, TypeError):
                desired = None
            if not fields or desired is None:
                outcome = {**base, "decision": "unusable", "outcome": "not_applied"}
                lines.append(_say("unusable", language))
                outcomes.append(outcome)
                journal["actions"].append(outcome)
                continue
        else:
            desired = {key: current.get(key) for key in _SPEC_FIELDS}
        decided = caps.decide(
            permissions,
            CHANGE_CAPABILITY,
            used_today=used_today(journal, CHANGE_CAPABILITY, local_date),
        )["decision"]
        key = f"agent:{agent_id}:{request_id}:c{index}"
        done = "changed" if action == "update" else "cancelled"
        if decided == "autonomous":
            execute_reminder(fields, key, action, current["id"])
            outcome = {**base, "decision": decided, "outcome": done, "reminder_id": current["id"]}
            lines.append(
                str(row.get("confirmation") or "").strip()
                or _say(done, language, text=desired["text"], when=_when(desired, language))
            )
        elif decided in {"proposal", "limit_reached"}:
            proposal_id = f"p-{_digest(key)[:12]}"
            journal["proposals"].append(
                {
                    "proposal_id": proposal_id,
                    "key": key,
                    "request_id": request_id,
                    "capability_id": CHANGE_CAPABILITY,
                    "operation": action,
                    "reminder_id": current["id"],
                    "changes": fields,
                    "spec": desired,
                    "confirmation": str(row.get("confirmation") or "").strip(),
                    "status": "pending",
                    "created_at": now,
                }
            )
            journal["proposals"] = journal["proposals"][-_PROPOSAL_LIMIT:]
            outcome = {
                **base,
                "decision": decided,
                "outcome": "proposed",
                "proposal_id": proposal_id,
                "reminder_id": current["id"],
            }
            if decided == "limit_reached":
                limit = permissions[CHANGE_CAPABILITY].get("limits", {}).get("max_per_day")
                lines.append(_say("limit", language, limit=limit))
            lines.append(
                _say(
                    f"proposed_{action}",
                    language,
                    text=desired["text"],
                    when=_when(desired, language),
                )
            )
        else:
            outcome = {**base, "decision": decided, "outcome": "not_applied"}
            lines.append(_say("not_granted_change", language))
        outcomes.append(outcome)
        journal["actions"].append(outcome)


def _specialist(capability_id: str, language: str | None = None) -> str:
    spec = caps.CAPABILITIES.get(capability_id) or {}
    name = SPECIALIST_NAMES.get(spec.get("specialist", ""), "Odyssey")
    return _LOCAL_NAMES.get(name, {}).get(language or "", name)


# ``(question) -> {"chart": rendered, "explanation": str}``: Iris's existing recipe, unsaved.
IrisConsultant = Callable[[str], Mapping[str, Any]]


def _apply_delegations(
    journal: dict[str, Any],
    permissions: Mapping[str, Any],
    *,
    agent_id: str,
    rows: Sequence[Mapping[str, Any]],
    request_id: str,
    language: str,
    now: str,
    local_date: str,
    lines: list[str],
    outcomes: list[dict[str, Any]],
    consult_iris: IrisConsultant | None = None,
) -> None:
    """At most one delegation per turn, depth 1, never autonomous; Core decides it.

    A handoff (Hermes, Atenea, Hefesto) is only kept as a proposal: the person confirms the exact
    text before it is sent in their name. Consulting Iris changes no data, so Core runs it at once
    and the real chart, or a fixed line saying it could not be drawn, is added to the turn.
    """
    for index, row in enumerate(rows):
        capability_id = str(row.get("capability_id") or "")
        spec = caps.CAPABILITIES.get(capability_id)
        base = {
            "at": now,
            "local_date": local_date,
            "request_id": request_id,
            "capability_id": capability_id,
            "mode": caps.effective_mode(permissions, capability_id),
        }
        if spec is None or spec["kind"] != caps.DELEGATION:
            outcome = {**base, "decision": "unknown_capability", "outcome": "not_applied"}
            lines.append(_say("delegation_unavailable", language, specialist="Odyssey"))
            outcomes.append(outcome)
            journal["actions"].append(outcome)
            continue
        specialist = _specialist(capability_id)
        shown = _specialist(capability_id, language)
        text = str(row.get("request") or "").strip()[:MAX_DELEGATION_TEXT]
        decided = caps.decide(permissions, capability_id)["decision"]
        mode = base["mode"]
        if decided == "not_granted":
            outcome = {**base, "decision": decided, "outcome": "not_applied"}
            lines.append(_say("delegation_not_granted", language, specialist=shown))
        elif not text:
            outcome = {**base, "decision": "unusable", "outcome": "not_applied"}
            lines.append(_say("delegation_unusable", language))
        elif capability_id in caps.CONSULT_DELEGATIONS:
            if consult_iris is None:
                outcome = {**base, "decision": "unavailable", "outcome": "not_applied"}
                lines.append(_say("delegation_unavailable", language, specialist=shown))
            else:
                outcome = _consult_iris(
                    journal, base, consult_iris, text, request_id, now, language, lines
                )
        elif mode not in caps.HANDOFF_MODES.get(capability_id, frozenset()):
            # Consulting Hermes would not let it write; an unknown executor is refused.
            outcome = {**base, "decision": "unavailable", "outcome": "not_applied"}
            lines.append(_say("delegation_unavailable", language, specialist=shown))
        else:
            key = f"agent:{agent_id}:{request_id}:d{index}"
            proposal_id = f"p-{_digest(key)[:12]}"
            journal["proposals"].append(
                {
                    "proposal_id": proposal_id,
                    "key": key,
                    "kind": "delegation",
                    "request_id": request_id,
                    "capability_id": capability_id,
                    "specialist": specialist,
                    "addressed_agent": caps.HANDOFF_DELEGATIONS[capability_id],
                    **(
                        {"separate_approval": caps.CAPABILITIES[capability_id]["separate_approval"]}
                        if "separate_approval" in caps.CAPABILITIES[capability_id]
                        else {}
                    ),
                    "request": text,
                    "status": "pending",
                    "created_at": now,
                }
            )
            journal["proposals"] = journal["proposals"][-_PROPOSAL_LIMIT:]
            outcome = {
                **base,
                "decision": "proposal",
                "outcome": "proposed",
                "proposal_id": proposal_id,
            }
            lines.append(_say("delegation_proposed", language, specialist=shown, text=text))
        outcomes.append(outcome)
        journal["actions"].append(outcome)


def _consult_iris(
    journal: dict[str, Any],
    base: Mapping[str, Any],
    consult_iris: IrisConsultant,
    text: str,
    request_id: str,
    now: str,
    language: str,
    lines: list[str],
) -> dict[str, Any]:
    """Iris answers now: an illustration (visual mode) or a chart of the person's notes (her
    existing recipe, when she says the request needs their data); nothing is saved anywhere."""
    visual_id = f"v-{_digest(f'{request_id}:{text}')[:12]}"
    spec, said = None, ""
    try:
        result = consult_iris(text)
        if result.get("kind") == "visual":
            chart, spec = None, dict(result["spec"])
            title, state = str(spec.get("title") or ""), "ready"
        elif result.get("kind") == "text":
            chart, title, state = None, "", "unavailable"
            said = str(result.get("message") or "").strip()
        else:
            chart = dict(result["chart"])
            title = str((chart.get("chart") or {}).get("title") or "")
            state = "ready" if chart.get("state") != "error" else "unavailable"
    except Exception:  # noqa: BLE001 - Iris unavailable is said with a fixed line
        chart, title, state = None, "", "unavailable"
    journal.setdefault("visuals", []).append(
        {
            "visual_id": visual_id,
            "request_id": request_id,
            "capability_id": base["capability_id"],
            "request": text,
            "state": state,
            "title": title,
            "chart": chart if state == "ready" else None,
            **({"spec": spec} if spec is not None else {}),
            **(
                {"explanation": str(result.get("explanation") or "")}
                if state == "ready" and spec is not None
                else {}
            ),
            "at": now,
        }
    )
    journal["visuals"] = journal["visuals"][-_VISUALS_LIMIT:]
    if state == "ready":
        key = "iris_drew" if spec is not None else "iris_ready"
        lines.append(_say(key, language, title=title or text))
        return {**base, "decision": "consult", "outcome": "consulted", "visual_id": visual_id}
    lines.append(
        _say("iris_said", language, text=said) if said else _say("iris_unavailable", language)
    )
    return {**base, "decision": "consult", "outcome": "not_applied", "visual_id": visual_id}


def _decide_delegation(
    journal: dict[str, Any],
    agent: Mapping[str, Any],
    proposal: dict[str, Any],
    *,
    decision: str,
    language: str,
    now: str,
    local_date: str,
) -> tuple[dict[str, Any], str]:
    proposal_id = proposal["proposal_id"]
    capability_id = proposal["capability_id"]
    specialist = _specialist(capability_id, language)
    mode = caps.effective_mode(agent["permissions"], capability_id)
    base = {
        "at": now,
        "local_date": local_date,
        "request_id": f"confirm-{proposal_id}",
        "capability_id": capability_id,
        "mode": mode,
        "proposal_id": proposal_id,
    }
    if decision == "reject":
        proposal["status"] = "rejected"
        return (
            {**base, "decision": "rejected_by_user", "outcome": "not_applied"},
            _say("delegation_rejected", language, specialist=specialist),
        )
    if mode not in caps.HANDOFF_MODES.get(capability_id, frozenset()):
        # The grant was lowered after the proposal: a confirmation cannot widen it again.
        proposal["status"] = "revoked"
        return (
            {**base, "decision": "not_granted", "outcome": "not_applied"},
            _say("delegation_revoked", language, specialist=specialist),
        )
    conversation_id, delivery_id = delegation_ids(proposal["key"])
    proposal.update(
        status="accepted", conversation_id=conversation_id, delivery_request_id=delivery_id
    )
    return (
        {
            **base,
            "decision": "confirmed_by_user",
            "outcome": "delegated",
            "conversation_id": conversation_id,
        },
        _say("delegated", language, specialist=specialist),
    )


def delegation_handoff(proposal: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the page sends, as the person's own confirmed message, to the new conversation."""
    if proposal.get("kind") != "delegation" or proposal.get("status") != "accepted":
        return None
    return {
        "conversation_id": proposal["conversation_id"],
        "request_id": proposal["delivery_request_id"],
        "message": proposal["request"],
        "specialist": proposal.get("specialist") or _specialist(proposal["capability_id"]),
        "addressed_agent": caps.HANDOFF_DELEGATIONS.get(proposal["capability_id"]),
    }


def decide_proposal(
    root: Path,
    workspace: str,
    agent: Mapping[str, Any],
    *,
    proposal_id: str,
    decision: str,
    language: str,
    now: str,
    local_date: str,
    execute_reminder: ReminderExecutor,
) -> dict[str, Any]:
    """The person's explicit answer to a proposal; repeating it changes nothing more."""
    if decision not in {"accept", "reject"}:
        raise AgentChatError("proposal decision is invalid")
    agent_id = agent["agent_id"]
    journal = load_journal(root, workspace, agent_id)
    proposal = next(
        (row for row in journal["proposals"] if row["proposal_id"] == proposal_id), None
    )
    if proposal is None:
        raise AgentChatError("proposal not found")
    if proposal["status"] != "pending":
        # Repeating an accepted delegation returns the same handoff (delivered once by its ID).
        return {
            "proposal": proposal,
            "journal": public_journal(journal),
            "delegation": delegation_handoff(proposal),
        }
    if proposal.get("kind") == "delegation":
        outcome, line = _decide_delegation(
            journal,
            agent,
            proposal,
            decision=decision,
            language=language,
            now=now,
            local_date=local_date,
        )
        proposal["decided_at"] = now
        journal["actions"].append(outcome)
        _save_journal(root, workspace, journal)
        _append(
            root, agent_id, request_id=f"confirm-{proposal_id}", message=None, answer=line,
            now=now, conversation_id=proposal.get("thread_id"),
        )  # fmt: skip
        return {
            "proposal": proposal,
            "journal": public_journal(journal),
            "delegation": delegation_handoff(proposal),
        }
    grant = agent["permissions"].get(proposal["capability_id"], {}).get("mode", "off")
    base = {
        "at": now,
        "local_date": local_date,
        "request_id": f"confirm-{proposal_id}",
        "capability_id": proposal["capability_id"],
        "mode": grant,
        "proposal_id": proposal_id,
    }
    if decision == "reject":
        proposal["status"] = "rejected"
        outcome = {**base, "decision": "rejected_by_user", "outcome": "not_applied"}
        line = _say("rejected", language)
    elif grant == "off":
        # The grant was withdrawn after the proposal: a confirmation cannot widen it again.
        proposal["status"] = "revoked"
        outcome = {**base, "decision": "not_granted", "outcome": "not_applied"}
        line = _say("revoked", language)
    else:
        operation = proposal.get("operation", "create")
        spec = proposal["spec"]
        if operation == "create":
            reminder_id = execute_reminder(spec, proposal["key"])["id"]
            done = "created"
        else:
            reminder_id = proposal["reminder_id"]
            execute_reminder(proposal.get("changes") or {}, proposal["key"], operation, reminder_id)
            done = "changed" if operation == "update" else "cancelled"
        proposal["status"] = "accepted"
        proposal["reminder_id"] = reminder_id
        outcome = {
            **base,
            "decision": "confirmed_by_user",
            "outcome": done,
            "reminder_id": reminder_id,
        }
        line = proposal.get("confirmation") or _say(
            done, language, text=spec["text"], when=_when(spec, language)
        )
    proposal["decided_at"] = now
    journal["actions"].append(outcome)
    _save_journal(root, workspace, journal)
    _append(
        root, agent_id, request_id=f"confirm-{proposal_id}", message=None, answer=line, now=now,
        conversation_id=proposal.get("thread_id"),
    )  # fmt: skip
    return {"proposal": proposal, "journal": public_journal(journal), "delegation": None}


def valid_turn_payload(message: Any, request_id: Any) -> bool:
    return (
        isinstance(message, str)
        and bool(message.strip())
        and len(message) <= MAX_MESSAGE
        and isinstance(request_id, str)
        and _REQUEST.fullmatch(request_id) is not None
    )


# The editorial content of the origin note (#203) --------------------------------------------


def editorial_items(
    blocks: Sequence[Mapping[str, Any]],
    changes: Sequence[Mapping[str, Any]],
    visual: Callable[[str], Mapping[str, Any] | None],
) -> tuple[list[dict[str, Any]], int, int, list[dict[str, Any]]]:
    """The note's new editorial content as ``edit_note_content`` items, applied/skipped, and why
    each skipped change was left out (``[{"index", "reason"}]``, a technical diagnostic).

    Every block the agent does not name is kept byte for byte (``{"keep": key}``). ``replace``
    puts the new block(s) in its place; ``insert`` adds them after ``block_key``, or at the end
    with none. A change that names no current block, repeats a replaced one, or is not valid
    text, code or a drawable visual is skipped and counted; the others still apply. Technical
    checks only: what the text says is the agent's decision.
    """
    slots: list[list[dict[str, Any]]] = [[{"keep": str(row["key"])}] for row in blocks]
    position = {str(row["key"]): index for index, row in enumerate(blocks)}
    replaced: set[str] = set()
    tail: list[dict[str, Any]] = []
    applied = skipped = 0
    reasons: list[dict[str, Any]] = []

    def skip(index: int, reason: str) -> None:
        nonlocal skipped
        skipped += 1
        reasons.append({"index": index, "reason": reason})

    for index, change in enumerate(changes):
        items, reason = _editorial_item(change, visual)
        key = change.get("block_key")
        if not items:
            skip(index, reason or "invalid")
            continue
        if change.get("action") == "replace":
            if not isinstance(key, str) or key not in position or key in replaced:
                skip(index, "unknown_block" if key not in position else "replaced_twice")
                continue
            slots[position[key]][0:1] = items
            replaced.add(key)
        elif change.get("action") == "insert":
            if key is None:
                tail.extend(items)
            elif isinstance(key, str) and key in position:
                slots[position[key]].extend(items)
            else:
                skip(index, "unknown_block")
                continue
        else:
            skip(index, "unknown_action")
            continue
        applied += 1
    return [item for slot in slots for item in slot] + tail, applied, skipped, reasons


# A fenced code block inside a Markdown text: its fence, its language and its body.
_FENCE = re.compile(
    r"^(?P<fence>`{3,}|~{3,})[ \t]*(?P<language>[^\s`]*)[^\n]*\n(?P<body>.*?)\n(?P=fence)[ \t]*$",
    re.M | re.S,
)


def _editorial_item(
    change: Mapping[str, Any], visual: Callable[[str], Mapping[str, Any] | None]
) -> tuple[list[dict[str, Any]], str | None]:
    """The block(s) one change becomes, or none with the technical reason.

    A ``text`` change is Markdown: a fenced code block inside it becomes a code block in its
    place (the same blocks the notebook keeps), so the agent's text is not refused for its
    form. Live run 31/12/2026: an explanation with a Python example in one text was refused.
    """
    from odyssey_core import editorial
    from odyssey_core.direct_note_mutations import DirectNoteMutationError, rich_block_markdown

    text = change.get("text")
    if not isinstance(text, str) or not text.strip():
        return [], "empty"
    kind = change.get("kind")
    blocks: list[dict[str, Any]] = []
    if kind == "text":
        cursor = 0
        for match in _FENCE.finditer(text):
            before = text[cursor : match.start()].strip("\n")
            if before.strip():
                blocks.append({"text": before})
            blocks.append({"block": {"kind": "code", "data": {
                "language": match.group("language") or "", "text": match.group("body")}}})  # fmt: skip
            cursor = match.end()
        rest = text[cursor:].strip("\n")
        if rest.strip():
            blocks.append({"text": rest})
    elif kind == "code":
        blocks.append(
            {
                "block": {
                    "kind": "code",
                    "data": {"language": change.get("language") or "", "text": text},
                }
            }
        )
    elif kind == "visual":
        spec = visual(text)
        if not isinstance(spec, Mapping):
            return [], "visual_unavailable"
        blocks.append({"block": {"kind": "visual", "data": dict(spec)}})
    else:
        return [], "unknown_kind"
    checked: list[dict[str, Any]] = []
    for item in blocks:
        try:
            if "text" in item:
                checked.append({"text": editorial.checked_text(item["text"])})
            else:
                rich_block_markdown(item["block"], "check")
                checked.append(item)
        except (editorial.EditorialError, DirectNoteMutationError) as error:
            return [], getattr(error, "code", None) or type(error).__name__
    return checked, None
