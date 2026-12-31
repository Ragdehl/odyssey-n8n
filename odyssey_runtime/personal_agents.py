"""Personal agents and Gaia's drafts, per account and workspace (Olimpo phase 2, 23/12/2026).

A person defines an agent with Gaia in a chat thread: what they want, a mission, instructions,
a name (a mythological suggestion, freely changed), a short description, a portrait and the
capabilities it may use. The draft is simulated without real effects, shown as the agent's
sheet, and saved only with an explicit consent to exactly the permissions shown.

Everything lives in the actor's own root, apart from the Markdown vault and the note index:

- ``personal-agents/<sha256(workspace)>/agents/<agent_id>.json``: the saved agent;
- ``personal-agents/<sha256(workspace)>/drafts/<draft_id>.json``: Gaia's working draft;
- the thread ``gaia-<draft_id>`` in the ordinary conversation store, spoken by ``gaia``.

Phase 2 executes nothing for an agent: it neither runs it nor lets it call another agent.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import LocalConversationStore

from . import agent_capabilities as caps
from . import agent_chat, agent_memory, agent_templates

THREAD_PREFIX = "gaia-"
SPEAKER = "gaia"
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
FIELD_LIMITS = {"name": 60, "description": 280, "mission": 600, "instructions": 4000}
PORTRAIT_ACCENTS = ("sage", "sea", "dawn", "dusk", "stone", "laurel")
_HISTORY_LIMIT = 200
_PROPOSAL_LIMIT = len(caps.CAPABILITIES)
_SCENARIO_LIMIT = 8

_WELCOME = {
    "es": "Soy Gaia. Aquí damos vida a tus agentes personales. Cuéntame qué te gustaría que "
    "hiciera por ti: juntos definimos su misión, sus instrucciones, su nombre y retrato, y qué "
    "puede hacer. Lo probamos sin efectos reales y solo se guarda cuando tú lo confirmes.",
    "ca": "Soc Gaia. Aquí donem vida als teus agents personals. Explica’m què t’agradaria que "
    "fes per tu: junts en definim la missió, les instruccions, el nom i el retrat, i què pot "
    "fer. Ho provem sense efectes reals i només es desa quan tu ho confirmis.",
    "fr": "Je suis Gaïa. Ici, nous donnons vie à vos agents personnels. Dites-moi ce que vous "
    "aimeriez qu’il fasse pour vous : ensemble, nous définissons sa mission, ses instructions, "
    "son nom et son portrait, et ce qu’il peut faire. Nous l’essayons sans effets réels, et "
    "rien n’est enregistré sans votre confirmation.",
    "en": "I’m Gaia. Here we bring your personal agents to life. Tell me what you would like it "
    "to do for you: together we define its mission, instructions, name and portrait, and what "
    "it may do. We try it without real effects, and nothing is saved until you confirm.",
}


class PersonalAgentError(ValueError):
    """A personal-agent or Gaia request cannot be applied; nothing was changed."""


class StaleRevisionError(PersonalAgentError):
    """The record changed since the person last saw it."""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _base(root: Path, workspace: str) -> Path:
    return root / "personal-agents" / _digest(workspace)


def _check_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise PersonalAgentError(f"{label} is invalid")
    return value


def _read(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return LocalConversationStore._read_json(path)
    except ConversationError as error:
        raise PersonalAgentError("personal agent record is unavailable") from error


def _write(path: Path, record: Mapping[str, Any]) -> None:
    try:
        LocalConversationStore._write(path, dict(record))
    except ConversationError as error:
        raise PersonalAgentError("personal agent record could not be written") from error


def thread_id(draft_id: str) -> str:
    return f"{THREAD_PREFIX}{draft_id}"


def draft_id_of(conversation_id: str) -> str | None:
    if not conversation_id.startswith(THREAD_PREFIX):
        return None
    candidate = conversation_id[len(THREAD_PREFIX) :]
    return candidate if _ID.fullmatch(candidate) else None


def _clean_definition(value: Any, base: Mapping[str, Any]) -> dict[str, Any]:
    """Apply the person's or Gaia's edits to the definition; technical limits only."""
    if not isinstance(value, Mapping) or set(value) - {*FIELD_LIMITS, "portrait"}:
        raise PersonalAgentError("agent definition is invalid")
    result = dict(base)
    for key, limit in FIELD_LIMITS.items():
        if key not in value or value[key] is None:
            continue
        text = value[key]
        if not isinstance(text, str) or len(text.strip()) > limit:
            raise PersonalAgentError(f"agent {key} is invalid")
        result[key] = text.strip()
    if (
        "portrait" in value
        and value["portrait"] is not None
        and value["portrait"] != base.get("portrait")
    ):
        portrait = value["portrait"]
        # A generated or uploaded portrait is a future capability (new provider or private
        # endpoint); phase 2 offers a tonal placeholder only.
        if (
            not isinstance(portrait, Mapping)
            or set(portrait) != {"kind", "accent"}
            or portrait.get("kind") != "placeholder"
            or portrait.get("accent") not in PORTRAIT_ACCENTS
        ):
            raise PersonalAgentError("agent portrait is invalid")
        result["portrait"] = {"kind": "placeholder", "accent": portrait["accent"]}
    return result


def _empty_definition() -> dict[str, Any]:
    return {
        "name": "",
        "description": "",
        "mission": "",
        "instructions": "",
        "portrait": {"kind": "placeholder", "accent": PORTRAIT_ACCENTS[0]},
    }


# Drafts ------------------------------------------------------------------------------------


def _draft_path(root: Path, workspace: str, draft_id: str) -> Path:
    return _base(root, workspace) / "drafts" / f"{_check_id(draft_id, 'draft id')}.json"


def begin_draft(
    root: Path,
    workspace: str,
    draft_id: str,
    *,
    now: str,
    agent_id: str | None = None,
    template_id: str | None = None,
    language: str = "es",
) -> dict[str, Any]:
    """Create Gaia's draft once (a new agent, an edit of a saved one, or a native template).

    A template only fills the draft: the person still reviews it and gives explicit consent.
    """
    path = _draft_path(root, workspace, draft_id)
    existing = _read(path)
    if existing is not None:
        if existing.get("agent_id") != agent_id and existing.get("state") == "drafting":
            raise PersonalAgentError("draft belongs to another agent")
        if existing.get("template_id") != template_id and agent_id is None:
            raise PersonalAgentError("draft belongs to another template")
        return existing
    definition = _empty_definition()
    permissions = caps.default_permissions()
    if template_id is not None:
        if agent_id is not None:
            raise PersonalAgentError("a template starts a new agent")
        try:
            definition = agent_templates.definition(template_id, language)
            permissions = agent_templates.permissions(template_id)
        except agent_templates.AgentTemplateError as error:
            raise PersonalAgentError(str(error)) from error
        # Several instances of one template may be active (#177): each activation saves a new
        # agent with its own consent, memory, thread, journal and scope; none inherits another's.
    if agent_id is not None:
        agent = get_agent(root, workspace, agent_id)
        definition = {key: agent[key] for key in definition}
        permissions = dict(agent["permissions"])
    record = {
        "draft_id": draft_id,
        "workspace_digest": _digest(workspace),
        "revision": 1,
        "state": "drafting",
        "agent_id": agent_id,
        **({"template_id": template_id} if template_id is not None else {}),
        "definition": definition,
        "permissions": permissions,
        "proposed_permissions": [],
        "simulations": [],
        "history": [],
        "created_at": now,
        "updated_at": now,
    }
    _write(path, record)
    return record


def load_draft(root: Path, workspace: str, draft_id: str) -> dict[str, Any]:
    record = _read(_draft_path(root, workspace, draft_id))
    if record is None or record.get("workspace_digest") != _digest(workspace):
        raise PersonalAgentError("draft not found")
    return record


def _bump(path: Path, record: dict[str, Any], now: str) -> dict[str, Any]:
    record["revision"] = int(record["revision"]) + 1
    record["updated_at"] = now
    record["history"] = record["history"][-_HISTORY_LIMIT:]
    _write(path, record)
    return record


def _editable(root: Path, workspace: str, draft_id: str, expected_revision: Any) -> dict[str, Any]:
    record = load_draft(root, workspace, draft_id)
    if type(expected_revision) is not int or record["revision"] != expected_revision:
        raise StaleRevisionError("stale draft revision")
    if record["state"] != "drafting":
        raise PersonalAgentError("draft is no longer being edited")
    return record


def update_draft(
    root: Path,
    workspace: str,
    draft_id: str,
    expected_revision: Any,
    *,
    now: str,
    definition: Any = None,
    permissions: Any = None,
) -> dict[str, Any]:
    """The person's own edits of the sheet: definition fields and permission choices."""
    if definition is None and permissions is None:
        raise PersonalAgentError("draft update is empty")
    record = _editable(root, workspace, draft_id, expected_revision)
    if definition is not None:
        record["definition"] = _clean_definition(definition, record["definition"])
    if permissions is not None:
        record["permissions"] = caps.normalize_permissions(permissions)
        record["simulations"] = []  # a simulation always describes the permissions shown
    return _bump(_draft_path(root, workspace, draft_id), record, now)


def apply_gaia_turn(
    root: Path,
    workspace: str,
    draft_id: str,
    expected_revision: Any,
    *,
    now: str,
    request_id: str,
    message: str,
    response: Mapping[str, Any],
) -> dict[str, Any]:
    """Record one conversation turn with Gaia and the draft changes she proposes.

    Gaia drafts the definition fields (the person can edit them afterwards). Her capability
    proposals stay proposals: the person decides each permission in the sheet. Nothing of her
    output can change effective permissions.
    """
    record = _editable(root, workspace, draft_id, expected_revision)
    update = response.get("definition_update")
    if isinstance(update, Mapping):
        record["definition"] = _clean_definition(
            {key: update.get(key) for key in FIELD_LIMITS}, record["definition"]
        )
    proposals = []
    for item in list(response.get("capability_proposals") or ())[:_PROPOSAL_LIMIT]:
        if not isinstance(item, Mapping):
            continue
        proposals.append(
            {
                "capability_id": item.get("capability_id"),
                "mode": item.get("mode"),
                "reason": str(item.get("reason") or "")[:400],
            }
        )
    if proposals:
        record["proposed_permissions"] = proposals
    scenarios = [
        {
            "request": str(item.get("request") or "")[:300],
            "capability_id": item.get("capability_id"),
        }
        for item in list(response.get("simulation_scenarios") or ())[:_SCENARIO_LIMIT]
        if isinstance(item, Mapping)
    ]
    if scenarios:
        record["scenarios"] = scenarios
    record["history"].append({"role": "user", "request_id": request_id, "text": message})
    assistant = {
        "role": "assistant",
        "request_id": request_id,
        "text": str(response.get("assistant_text") or "…"),
    }
    if response.get("explanation"):
        assistant["explanation"] = str(response["explanation"])[:1000]
    record["history"].append(assistant)
    return _bump(_draft_path(root, workspace, draft_id), record, now)


def simulate(
    root: Path,
    workspace: str,
    draft_id: str,
    expected_revision: Any,
    *,
    now: str,
) -> dict[str, Any]:
    """Show what the agent could do with the permissions shown, without any real effect.

    One row per capability, plus each example request Gaia suggested, decided by the same rule
    phase 3 will enforce. No tool runs and no other agent is called.
    """
    record = _editable(root, workspace, draft_id, expected_revision)
    permissions = record["permissions"]
    rows = [caps.decide(permissions, capability_id) for capability_id in caps.CAPABILITIES]
    scenarios = [
        {**scenario, **caps.decide(permissions, str(scenario.get("capability_id")))}
        for scenario in record.get("scenarios", ())
    ]
    record["simulations"] = [
        {
            "at": now,
            "permissions_digest": caps.permissions_digest(permissions),
            "capabilities": rows,
            "scenarios": scenarios,
            "effects": "none",
        }
    ]
    return _bump(_draft_path(root, workspace, draft_id), record, now)


def close_draft(
    root: Path, workspace: str, draft_id: str, expected_revision: Any, *, now: str
) -> dict[str, Any]:
    """The person stops without saving; nothing about any agent changes."""
    record = _editable(root, workspace, draft_id, expected_revision)
    record["state"] = "closed"
    return _bump(_draft_path(root, workspace, draft_id), record, now)


def _check_consent(consent: Any, permissions: Mapping[str, Any]) -> dict[str, Any]:
    """Consent names exactly the permissions shown, and each autonomous one explicitly."""
    if (
        not isinstance(consent, Mapping)
        or set(consent) != {"accepted", "permissions_digest", "autonomous"}
        or consent.get("accepted") is not True
        or consent.get("permissions_digest") != caps.permissions_digest(permissions)
        or not isinstance(consent.get("autonomous"), list)
        or sorted(consent["autonomous"]) != caps.autonomous_capabilities(permissions)
    ):
        raise PersonalAgentError("explicit consent to the permissions shown is required")
    return {
        "permissions_digest": consent["permissions_digest"],
        "autonomous": sorted(consent["autonomous"]),
    }


def save_draft(
    root: Path,
    workspace: str,
    draft_id: str,
    expected_revision: Any,
    *,
    now: str,
    consent: Any,
) -> dict[str, Any]:
    """Save the agent from its draft after the person's explicit consent."""
    record = _editable(root, workspace, draft_id, expected_revision)
    definition = record["definition"]
    if not definition["name"]:
        raise PersonalAgentError("the agent needs a name")
    accepted = _check_consent(consent, record["permissions"])
    agent_id = record.get("agent_id")
    if agent_id is None:
        agent_id = f"pa-{secrets.token_hex(8)}"
        previous_permissions = caps.default_permissions()
        agent: dict[str, Any] = {
            "agent_id": agent_id,
            "workspace_digest": _digest(workspace),
            "revision": 0,
            "created_at": now,
            "permission_history": [],
        }
    else:
        agent = get_agent(root, workspace, agent_id)
        previous_permissions = agent["permissions"]
    agent.update({key: definition[key] for key in definition})
    if record.get("template_id") and "template_id" not in agent:
        agent["template_id"] = record["template_id"]
        agent["space"] = agent_templates.get(record["template_id"]).get("space", [])
    agent["permissions"] = record["permissions"]
    agent["consent"] = {"at": now, **accepted}
    if previous_permissions != record["permissions"]:
        agent["permission_history"] = (
            agent["permission_history"]
            + [
                {
                    "at": now,
                    "by": "user",
                    "via": "sheet" if record.get("template_id") else "gaia",
                    "changes": _changes(previous_permissions, record["permissions"]),
                }
            ]
        )[-_HISTORY_LIMIT:]
    agent["source_draft_id"] = draft_id
    agent["revision"] = int(agent["revision"]) + 1
    agent["updated_at"] = now
    _write(_agent_path(root, workspace, agent_id), agent)
    record["state"] = "saved"
    record["agent_id"] = agent_id
    _bump(_draft_path(root, workspace, draft_id), record, now)
    return agent


# Saved agents ------------------------------------------------------------------------------


def _agent_path(root: Path, workspace: str, agent_id: str) -> Path:
    return _base(root, workspace) / "agents" / f"{_check_id(agent_id, 'agent id')}.json"


def get_agent(root: Path, workspace: str, agent_id: str) -> dict[str, Any]:
    record = _read(_agent_path(root, workspace, agent_id))
    if record is None or record.get("workspace_digest") != _digest(workspace):
        raise PersonalAgentError("agent not found")
    # Grants saved under an earlier contract are read as Core honours them: only ever lowered.
    record["permissions"] = caps.effective_permissions(record.get("permissions") or {})
    return record


# The visible names of Odyssey's own agents and journey stages in every interface language,
# as the page shows them (kept in step with ui-text.js by a test). Gaia receives them as data so
# she does not suggest them for a personal agent; nothing rejects a name the person chooses.
NATIVE_AGENT_NAMES = frozenset(
    {
        "Apolo",
        "Apol·lo",
        "Apollon",
        "Apollo",
        "Atenea",
        "Atena",
        "Athéna",
        "Athena",
        "Atlas",
        "Mnemósine",
        "Mnemòsine",
        "Mnémosyne",
        "Mnemosyne",
        "Circe",
        "Circé",
        "Cronos",
        "Kronos",
        "Gaia",
        "Gaïa",
        "Hades",
        "Hadès",
        "Hefesto",
        "Hefest",
        "Héphaïstos",
        "Hephaestus",
        "Hermes",
        "Hermès",
        "Iris",
        "Nova",
        "Orfeo",
        "Orfeu",
        "Orphée",
        "Orpheus",
        "Polaris",
        "Quirón",
        "Quiró",
        "Chiron",
        "Vesta",
        "Átomo",
        "Àtom",
        "Atome",
        "Atom",
    }
)


def names_in_use(
    root: Path, workspace: str, *, editing_agent_id: str | None = None
) -> dict[str, list[str]]:
    """Names Gaia should not suggest: Odyssey's own agents and this person's saved agents."""
    yours = sorted(
        {
            str(agent.get("name"))
            for agent in list_agents(root, workspace)
            if agent.get("name") and agent.get("agent_id") != editing_agent_id
        }
    )
    return {"odyssey_agents": sorted(NATIVE_AGENT_NAMES), "your_agents": yours}


def list_agents(root: Path, workspace: str) -> list[dict[str, Any]]:
    directory = _base(root, workspace) / "agents"
    if not directory.is_dir() or directory.is_symlink():
        return []
    agents = []
    for path in sorted(directory.glob("*.json")):
        if path.is_symlink() or not _ID.fullmatch(path.stem):
            continue
        record = _read(path)
        if record is not None and record.get("workspace_digest") == _digest(workspace):
            agents.append(record)
    return sorted(agents, key=lambda item: (item.get("created_at", ""), item["agent_id"]))


def _changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {"capability_id": key, "from": before.get(key, {"mode": "off"}), "to": after[key]}
        for key in sorted(after)
        if before.get(key, {"mode": "off"}) != after[key]
    ]


def set_permissions(
    root: Path,
    workspace: str,
    agent_id: str,
    expected_revision: Any,
    *,
    now: str,
    permissions: Any,
    consent: Any = None,
) -> dict[str, Any]:
    """The person changes or revokes permissions from the agent's sheet; traced.

    Lowering a grant (revoking) needs no consent and takes effect at once. Raising one, or
    keeping any autonomous grant, needs the same explicit consent as saving.
    """
    agent = get_agent(root, workspace, agent_id)
    if type(expected_revision) is not int or agent["revision"] != expected_revision:
        raise StaleRevisionError("stale agent revision")
    normalized = caps.normalize_permissions(permissions)
    order = {mode: index for index, mode in enumerate(caps.MODES)}
    raised = any(
        order[grant["mode"]] > order[agent["permissions"].get(key, {"mode": "off"})["mode"]]
        or (grant != agent["permissions"].get(key) and grant["mode"] == "autonomous")
        for key, grant in normalized.items()
    )
    if raised:
        agent["consent"] = {"at": now, **_check_consent(consent, normalized)}
    changes = _changes(agent["permissions"], normalized)
    if not changes:
        return agent
    agent["permissions"] = normalized
    agent["permission_history"] = (
        agent["permission_history"]
        + [{"at": now, "by": "user", "via": "sheet", "changes": changes}]
    )[-_HISTORY_LIMIT:]
    agent["revision"] = int(agent["revision"]) + 1
    agent["updated_at"] = now
    _write(_agent_path(root, workspace, agent_id), agent)
    return agent


def set_activation(
    root: Path,
    workspace: str,
    agent_id: str,
    expected_revision: Any,
    *,
    now: str,
    activation: Any,
) -> dict[str, Any]:
    """Store the person's follow-up preferences (Quirón v1); they never grant anything.

    Enabling needs the consented ``agent.scheduled_activation`` grant, and the weekly limit of
    that grant bounds the preference. Revoking the grant stops activations whatever is stored.
    """
    from . import agent_activation

    agent = get_agent(root, workspace, agent_id)
    if type(expected_revision) is not int or agent["revision"] != expected_revision:
        raise StaleRevisionError("stale agent revision")
    grant = agent["permissions"].get("agent.scheduled_activation", {"mode": "off"})
    try:
        normalized = agent_activation.normalize_activation(
            activation,
            grant_max_per_week=(grant.get("limits") or {}).get("max_per_week"),
        )
    except agent_activation.ActivationError as error:
        raise PersonalAgentError(str(error)) from error
    if normalized.get("enabled") and grant.get("mode") != "autonomous":
        raise PersonalAgentError("periodic follow-up needs its consented permission")
    if agent.get("activation") == normalized:
        return agent
    agent["activation"] = normalized
    agent["revision"] = int(agent["revision"]) + 1
    agent["updated_at"] = now
    _write(_agent_path(root, workspace, agent_id), agent)
    return agent


def set_type_bindings(
    root: Path,
    workspace: str,
    agent_id: str,
    expected_revision: Any,
    *,
    now: str,
    bindings: Any,
) -> dict[str, Any]:
    """Store which existing note type serves each role of the agent's space (28/12/2026).

    The person's choice (for example their ``project`` type for the role ``goal``); it grants
    nothing and changes no schema. Only the shape is checked here; the caller checks that each
    chosen type exists.
    """
    agent = get_agent(root, workspace, agent_id)
    if type(expected_revision) is not int or agent["revision"] != expected_revision:
        raise StaleRevisionError("stale agent revision")
    if (
        not isinstance(bindings, dict)
        or len(bindings) > 8
        or not all(
            isinstance(key, str)
            and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key)
            and (
                value is None
                or isinstance(value, str)
                and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", value)
            )
            for key, value in bindings.items()
        )
    ):
        raise PersonalAgentError("type bindings map a role to a type id")
    current = dict(agent.get("type_bindings") or {})
    for key, value in bindings.items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value
    if current == (agent.get("type_bindings") or {}):
        return agent
    agent["type_bindings"] = current
    agent["revision"] = int(agent["revision"]) + 1
    agent["updated_at"] = now
    _write(_agent_path(root, workspace, agent_id), agent)
    return agent


MAX_ALIAS = 40
MAX_SCOPE_EXCLUDE = 50
_NOTE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_UNSET: Any = object()


def check_instance(
    alias: Any = _UNSET, scope: Any = _UNSET, preferences: Any = _UNSET
) -> dict[str, Any]:
    """The shape of an instance's alias, scope (#177) and preferences; the caller checks the
    notes exist.

    ``alias``: an optional label of at most 40 characters (``None`` or empty removes it).
    ``scope``: ``None`` (no scope: the whole account, as before #177) or ``{"root", "exclude"}``
    with ``root`` a note id or ``None`` (to be chosen) and ``exclude`` note ids cut from it.
    ``preferences``: the person's own text on how the instance works with them (31/12/2026),
    ``None`` to read the template's default again; an empty text means none.
    """
    out: dict[str, Any] = {}
    if preferences is not _UNSET:
        if preferences is not None and not isinstance(preferences, str):
            raise PersonalAgentError("the preferences are text")
        if preferences is not None:
            preferences = preferences.strip()
            if len(preferences) > agent_templates.MAX_PREFERENCES:
                raise PersonalAgentError("the preferences are too long")
        out["preferences"] = preferences
    if alias is not _UNSET:
        if alias is not None and not isinstance(alias, str):
            raise PersonalAgentError("the alias is text")
        cleaned = " ".join((alias or "").split())
        if len(cleaned) > MAX_ALIAS:
            raise PersonalAgentError("the alias is at most 40 characters")
        out["alias"] = cleaned or None
    if scope is not _UNSET:
        if scope is not None:
            if not isinstance(scope, dict) or not set(scope) <= {"root", "exclude"}:
                raise PersonalAgentError("the scope names a root and exclusions")
            root_id, exclude = scope.get("root"), scope.get("exclude", [])
            if root_id is not None and not (isinstance(root_id, str) and _NOTE_ID.match(root_id)):
                raise PersonalAgentError("the scope root is a note id")
            if (
                not isinstance(exclude, list)
                or len(exclude) > MAX_SCOPE_EXCLUDE
                or not all(isinstance(item, str) and _NOTE_ID.match(item) for item in exclude)
            ):
                raise PersonalAgentError("scope exclusions are note ids")
            scope = {
                "root": root_id,
                "exclude": [i for i in dict.fromkeys(exclude) if i != root_id],
            }
        out["scope"] = scope
    return out


def set_instance(
    root: Path,
    workspace: str,
    agent_id: str,
    expected_revision: Any,
    *,
    now: str,
    alias: Any = _UNSET,
    scope: Any = _UNSET,
    preferences: Any = _UNSET,
) -> dict[str, Any]:
    """Store the person's alias, scope and preferences for one instance; permissions and
    consent stay as they are (a scope is focus and preferences are a way of working, never
    access)."""
    agent = get_agent(root, workspace, agent_id)
    if type(expected_revision) is not int or agent["revision"] != expected_revision:
        raise StaleRevisionError("stale agent revision")
    changes = check_instance(alias, scope, preferences)
    if all(agent.get(key) == value for key, value in changes.items()):
        return agent
    for key, value in changes.items():
        if value is None:
            agent.pop(key, None)
        else:
            agent[key] = value
    agent["revision"] = int(agent["revision"]) + 1
    agent["updated_at"] = now
    _write(_agent_path(root, workspace, agent_id), agent)
    return agent


_SCOPE_WORDS = {
    "es": {
        "whole": "toda la cuenta",
        "pending": "ámbito por definir",
        "unavailable": "raíz no disponible",
    },
    "ca": {
        "whole": "tot el compte",
        "pending": "àmbit per definir",
        "unavailable": "arrel no disponible",
    },
    "fr": {
        "whole": "tout le compte",
        "pending": "périmètre à définir",
        "unavailable": "racine indisponible",
    },
    "en": {
        "whole": "whole account",
        "pending": "scope to choose",
        "unavailable": "root unavailable",
    },
}


def presented(agent: Mapping[str, Any], language: str) -> dict[str, Any]:
    """The agent as the page shows it: a template's name and description in ``language``.

    Only for display (#177 review, 30/12): an instance stores the texts of the language it was
    activated in, and the model keeps receiving them unchanged. A text the person edited is not
    one of the template's and stays as the person wrote it.
    """
    template_id = agent.get("template_id")
    if not template_id:
        return dict(agent)
    try:
        record = agent_templates.get(template_id)
        shown = agent_templates.definition(template_id, language)
    except agent_templates.AgentTemplateError:
        return dict(agent)
    result = dict(agent)
    for key in ("name", "description"):
        if any(agent.get(key) == texts.get(key) for texts in record["definitions"].values()):
            result[key] = shown[key]
    # The sheet shows what the model receives: a superseded template text reads as today's (#203).
    result["instructions"] = agent_templates.current_instructions(agent)
    return result


def instance_names(
    agents: Sequence[Mapping[str, Any]], root_names: Mapping[str, str], language: str
) -> dict[str, dict[str, str]]:
    """«Name · scope» for each agent, distinct among the person's agents (#177), and its scope
    part alone (``scope_label``), so a page need not take the label apart.

    The scope part is the alias, else the root note's name, else whether the instance has no
    scope (the whole account) or still has to choose its root. Two equal labels get a number,
    which the scope part carries too. Names are shown in ``language`` (see ``presented``).
    """
    words = _SCOPE_WORDS.get(language[:2], _SCOPE_WORDS["en"])
    names: dict[str, dict[str, str]] = {}
    for agent in agents:
        scope = agent.get("scope")
        if agent.get("alias"):
            part = str(agent["alias"])
        elif scope is None:
            part = words["whole"] if agent.get("template_id") else ""
        elif scope.get("root") is None:
            part = words["pending"]
        else:
            # A root that cannot be read now is said so, never «to choose» (#191).
            part = root_names.get(scope["root"]) or words["unavailable"]
        name = str(presented(agent, language).get("name") or "")
        names[str(agent["agent_id"])] = {"name": name, "part": part}
    result: dict[str, dict[str, str]] = {}
    counts: dict[str, int] = {}
    for agent in sorted(agents, key=lambda item: (str(item.get("created_at")), item["agent_id"])):
        entry = names[str(agent["agent_id"])]
        base = f"{entry['name']} · {entry['part']}" if entry["part"] else entry["name"]
        counts[base] = counts.get(base, 0) + 1
        suffix = f" ({counts[base]})" if counts[base] > 1 else ""
        result[str(agent["agent_id"])] = {
            "label": base + suffix,
            "scope_label": (entry["part"] + suffix) if entry["part"] else suffix.strip(),
        }
    return result


def instance_labels(
    agents: Sequence[Mapping[str, Any]], root_names: Mapping[str, str], language: str
) -> dict[str, str]:
    """The label alone of each agent (see ``instance_names``)."""
    return {
        key: value["label"] for key, value in instance_names(agents, root_names, language).items()
    }


def delete_agent(
    root: Path, workspace: str, agent_id: str, expected_revision: Any
) -> dict[str, Any]:
    """Delete the agent and its own memory; notes in the vault are never touched."""
    agent = get_agent(root, workspace, agent_id)
    if type(expected_revision) is not int or agent["revision"] != expected_revision:
        raise StaleRevisionError("stale agent revision")
    agent_memory.delete_all(root, workspace, agent_id)
    # Its pending proposals and trace go with it; reminders it created stay (created_by names it).
    agent_chat.delete_journal(root, workspace, agent_id)
    _agent_path(root, workspace, agent_id).unlink()
    return {"agent_id": agent_id, "deleted": True}


def grant_offers(agent: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What the person may grant from a native agent's sheet, each with its own consent.

    A capability the agent's template suggests at a higher mode than the instance holds (one
    added to the template after the instance was activated, such as ``notes.editorial`` in
    #203, or one the person lowered): the exact permission set with that one raised to the
    suggested mode, and its digest. Showing an offer changes nothing; granting goes through
    ``set_permissions`` with that consent and is traced in the history (31/12/2026).
    """
    template_id = agent.get("template_id")
    if not isinstance(template_id, str):
        return []
    try:
        suggested = agent_templates.permissions(template_id)
    except agent_templates.AgentTemplateError:
        return []
    current = {
        key: grant
        for key, grant in caps.effective_permissions(agent.get("permissions") or {}).items()
        if key in caps.CAPABILITIES
    }
    order = {mode: index for index, mode in enumerate(caps.MODES)}
    offers = []
    for capability_id in sorted(suggested):
        grant = suggested[capability_id]
        held = current.get(capability_id, {"mode": "off"})["mode"]
        if order[grant["mode"]] <= order[held]:
            continue
        offered = caps.normalize_permissions({**current, capability_id: grant})
        offers.append(
            {
                "capability_id": capability_id,
                "mode": grant["mode"],
                "current_mode": held,
                "permissions": offered,
                "permissions_digest": caps.permissions_digest(offered),
                "autonomous": caps.autonomous_capabilities(offered),
            }
        )
    return offers


def public_agent(agent: Mapping[str, Any]) -> dict[str, Any]:
    """The sheet's view of an agent: its own definition, permissions and their trace, and
    what its template lets the person grant from the sheet (``grant_offers``)."""
    return {"grant_offers": grant_offers(agent)} | {
        key: agent[key]
        for key in (
            "agent_id",
            "revision",
            "name",
            "description",
            "mission",
            "instructions",
            "portrait",
            "template_id",
            "alias",
            "scope",
            "preferences",
            "space",
            "permissions",
            "activation",
            "consent",
            "permission_history",
            "created_at",
            "updated_at",
        )
        if key in agent
    }


# Gaia's thread -----------------------------------------------------------------------------


def ensure_thread(root: Path, draft_id: str, *, now: str, language: str) -> str:
    """Create Gaia's thread once with her fixed welcome (no AI); idempotent."""
    conversation_id = thread_id(_check_id(draft_id, "draft id"))
    store = LocalConversationStore(root, conversation_id)
    if store._main_directory().exists():
        return conversation_id
    LocalConversationStore.create_conversation(root, now=now, conversation_id=conversation_id)
    store.append_turn(
        request_id="gaia-welcome",
        role="assistant",
        text=_WELCOME.get(language, _WELCOME["en"]),
        created_at=now,
        status="completed",
        speaker_id=SPEAKER,
    )
    return conversation_id


def append_turns(
    root: Path, draft_id: str, *, request_id: str, message: str, answer: str, now: str
) -> None:
    """The person's message and Gaia's answer as ordinary turns; a repeat is ignored."""
    store = LocalConversationStore(root, thread_id(draft_id))
    if store._find_committed_turn(request_id, "user") is None:
        store.append_turn(request_id=request_id, role="user", text=message, created_at=now)
    if store._find_committed_turn(request_id, "assistant") is None:
        store.append_turn(
            request_id=request_id,
            role="assistant",
            text=answer,
            created_at=now,
            status="completed",
            speaker_id=SPEAKER,
        )
