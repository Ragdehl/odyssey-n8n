"""Photos sent with a Hermes message (#188, 30/12/2026).

A photo is stored once, by the hash of its re-encoded bytes, in the account's asset store before
the message is sent; only its stable name travels with the message. The runtime keeps the names on
the durable receipt and the user turn, and Core adds a reference to each photo to every fact it
writes for that message. Nothing interprets the photo: no model sees it.

Fixtures are synthetic images (solid colours) and invented text.
"""

from __future__ import annotations

import base64
import io
import os
from types import SimpleNamespace

import pytest

from odyssey_core import note_assets
from odyssey_core.atomic_facts import (
    parse_atomic_facts,
    photo_reference,
    remove_atomic_fact,
    render_atomic_facts,
)
from odyssey_core.conversations import ConversationError
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import LocalConversationStore
from odyssey_core.rich_blocks import searchable_text
from odyssey_runtime.public_edge import validate_product_request
from tests.runtime.test_addressed_agent import _runtime
from tests.runtime.test_runtime_process_safety import USER_A

NOW = "2026-12-30T10:00:00+01:00"


def _photo(colour=(30, 140, 90), size=(640, 480)) -> str:
    from PIL import Image

    output = io.BytesIO()
    Image.new("RGB", size, colour).save(output, format="JPEG")
    return base64.b64encode(output.getvalue()).decode()


def _runtime_with_vault(tmp_path, receipts, seen=None):
    runtime = _runtime(tmp_path, receipts)
    vault = tmp_path / "vault"
    vault.mkdir()
    runtime.direct_notes_mutations = SimpleNamespace(repository=SimpleNamespace(root=vault))
    if seen is not None:
        original = runtime.core_execute

        def execute(message, request_id, actor, conversation_id, **kwargs):
            # What Core would write for this message: one fact, rendered by the real renderer.
            seen.append(render_atomic_facts(("Plantamos el huerto nuevo.",), request_id, (0,), NOW))
            return original(message, request_id, actor, conversation_id, **kwargs)

        runtime.core_execute = execute
    return runtime, vault


# --- storage -----------------------------------------------------------------------------------


def test_a_photo_is_stored_once_reencoded_without_metadata_and_read_back(tmp_path) -> None:
    first = note_assets.store(tmp_path, "image/jpeg", _photo())
    again = note_assets.store(tmp_path, "image/jpeg", _photo())
    assert first.name == again.name and first.name.endswith(".webp")
    assert [path.name for path in (tmp_path / "assets").iterdir()] == [first.name]
    source = note_assets.data_url(tmp_path, first.name)
    assert source is not None and source.startswith("data:image/webp;base64,")


def test_the_store_refuses_beyond_its_quota_or_the_disk_reserve_and_stores_nothing(
    tmp_path, monkeypatch
) -> None:
    body = b"x" * 1000
    store = note_assets.LocalAssetStore(tmp_path, quota_bytes=1500, min_free_bytes=1)
    store.put("a" * 24 + ".webp", body)
    with pytest.raises(note_assets.NoteAssetError, match="ASSET_QUOTA_EXCEEDED"):
        store.put("b" * 24 + ".webp", body)
    # The same bytes again are already there: no new copy, no quota spent.
    store.put("a" * 24 + ".webp", body)
    tight = note_assets.LocalAssetStore(tmp_path, min_free_bytes=10**18)
    with pytest.raises(note_assets.NoteAssetError, match="ASSET_STORAGE_FULL"):
        tight.put("c" * 24 + ".webp", body)
    assert sorted(path.name for path in (tmp_path / "assets").iterdir()) == ["a" * 24 + ".webp"]
    # The guards come from the environment; an invalid value keeps the default.
    monkeypatch.setenv("ODYSSEY_ASSETS_QUOTA_BYTES", "1200")
    monkeypatch.setenv("ODYSSEY_ASSETS_MIN_FREE_BYTES", "nonsense")
    configured = note_assets.asset_store(tmp_path)
    assert configured.quota_bytes == 1200
    assert configured.min_free_bytes == note_assets.DEFAULT_MIN_FREE_BYTES


def test_the_store_never_reads_a_link_or_a_name_outside_its_folder(tmp_path) -> None:
    outside = tmp_path / "secret.webp"
    outside.write_bytes(b"RIFF")
    (tmp_path / "assets").mkdir()
    os.symlink(outside, tmp_path / "assets" / ("d" * 24 + ".webp"))
    assert note_assets.data_url(tmp_path, "d" * 24 + ".webp") is None
    assert note_assets.data_url(tmp_path, "../secret.webp") is None


# --- facts -------------------------------------------------------------------------------------


def test_a_fact_shows_a_photo_by_its_stored_name_and_loses_it_with_the_fact() -> None:
    """Which fact carries a photo is the planner's choice (test_hermes_photos_facts.py)."""
    name = "e" * 24 + ".webp"
    text = "Plantamos el huerto nuevo. " + photo_reference(name)
    body = render_atomic_facts((text,), "r1", (0,), NOW)
    assert f"Plantamos el huerto nuevo. ![foto](assets/{name})" in body
    # Search sees the fact text and the word «foto», never the file name.
    assert name not in searchable_text(body)
    # Core adds no photo by itself to a fact.
    assert "assets/" not in render_atomic_facts(("Regamos.",), "r2", (0,), NOW)
    fact = parse_atomic_facts(body)[0]
    assert "assets/" not in remove_atomic_fact(body, fact)
    with pytest.raises(ValueError):
        photo_reference("../note.md")


# --- runtime -----------------------------------------------------------------------------------


def test_photos_travel_on_the_receipt_the_user_turn_and_the_facts(tmp_path) -> None:
    receipts: list[dict] = []
    seen: list[str] = []
    runtime, vault = _runtime_with_vault(tmp_path, receipts, seen)
    stored = note_assets.store(vault, "image/jpeg", _photo())
    actor = AuthenticatedActorContext(USER_A)
    result = runtime.execute_product(
        "Hoy hemos plantado el huerto.", "r1", "t1", actor, None, attachments=[stored.name]
    )
    assert result["status"] == "completed"
    assert receipts[0]["attachments"] == [stored.name]
    # The person's text is unchanged: the photo is not described to any model.
    assert receipts[0]["message"] == "Hoy hemos plantado el huerto."
    # Core no longer copies the photo into every fact it renders (#188 feedback).
    assert "assets/" not in seen[0]
    root = runtime.conversation_root_resolver.resolve(USER_A)
    turn = LocalConversationStore(root, "t1").load_main_page()["turns"][0]
    assert turn["role"] == "user" and turn["attachments"] == [stored.name]
    # A later message without photos writes facts without them.
    runtime.execute_product("Mañana regamos.", "r2", "t1", actor, None)
    assert "attachments" not in receipts[1] and "assets/" not in seen[1]


def test_a_resent_request_keeps_its_first_photos(tmp_path) -> None:
    """A request ID is one delivery: resending it (even with other photos) never adds a receipt."""
    receipts: list[dict] = []
    runtime, vault = _runtime_with_vault(tmp_path, receipts)
    one = note_assets.store(vault, "image/jpeg", _photo((10, 10, 200)))
    two = note_assets.store(vault, "image/jpeg", _photo((200, 10, 10)))
    actor = AuthenticatedActorContext(USER_A)
    runtime.execute_product("Mira.", "r1", "t1", actor, None, attachments=[one.name])
    runtime.execute_product("Mira.", "r1", "t1", actor, None, attachments=[one.name])
    runtime.execute_product("Mira.", "r1", "t1", actor, None, attachments=[two.name])
    assert [receipt["attachments"] for receipt in receipts] == [[one.name]]


@pytest.mark.parametrize(
    "attachments",
    [
        ["f" * 24 + ".webp"],  # not stored for this account
        ["0" * 24 + ".svg"],  # not a photo
        ["../vault/note.md"],
        [f"{index:024x}.webp" for index in range(5)],  # more than four
    ],
)
def test_photos_that_are_not_this_accounts_stored_photos_are_refused_before_receipt(
    tmp_path, attachments
) -> None:
    receipts: list[dict] = []
    runtime, _ = _runtime_with_vault(tmp_path, receipts)
    with pytest.raises(ValueError):
        runtime.execute_product(
            "Mira.", "r1", "t1", AuthenticatedActorContext(USER_A), None, attachments=attachments
        )
    assert receipts == []


def test_asset_sources_resolve_only_stored_names(tmp_path) -> None:
    runtime, vault = _runtime_with_vault(tmp_path, [])
    runtime.notes_service = SimpleNamespace()  # present, as in a real runtime; never consulted
    stored = note_assets.store(vault, "image/jpeg", _photo())
    actor = AuthenticatedActorContext(USER_A)
    result = runtime.notes(
        "asset_sources", {"assets": [stored.name, "a" * 24 + ".webp"]}, authenticated_actor=actor
    )
    assert result["kind"] == "asset_sources"
    assert list(result["sources"]) == [stored.name]
    for payload in ({"assets": ["../x"]}, {"assets": []}, {"assets": [stored.name], "extra": 1}):
        with pytest.raises(ValueError):
            runtime.notes("asset_sources", payload, authenticated_actor=actor)


def test_a_user_turn_keeps_only_valid_photo_names(tmp_path) -> None:
    store = LocalConversationStore(tmp_path / "conversation", "t1")
    store.append_turn(
        request_id="r1", role="user", text="Mira.", created_at=NOW, attachments=["1" * 24 + ".webp"]
    )
    for bad in (["x.webp"], [], ["1" * 24 + ".webp"] * 2):
        with pytest.raises(ConversationError):
            store.append_turn(
                request_id="r2", role="user", text="Mira.", created_at=NOW, attachments=bad
            )
    with pytest.raises(ConversationError):
        store.append_turn(
            request_id="r3",
            role="assistant",
            text="Hecho.",
            created_at=NOW,
            attachments=["1" * 24 + ".webp"],
        )


# --- edges -------------------------------------------------------------------------------------


def test_the_public_edge_forwards_only_photo_names() -> None:
    base = {"request": "Mira.", "request_id": "r1", "conversation_id": "t1"}
    ok = validate_product_request({**base, "attachments": ["2" * 24 + ".webp"]})
    assert ok["valid"] and ok["attachments"] == ["2" * 24 + ".webp"]
    assert "attachments" not in validate_product_request(base)
    for bad in ([], ["x.png"], ["2" * 24 + ".webp"] * 5, "2" * 24 + ".webp"):
        assert not validate_product_request({**base, "attachments": bad})["valid"]


def test_a_fact_with_a_photo_and_the_photo_share_one_vault_history_commit(tmp_path) -> None:
    """Undo and backups follow the vault: the photo enters the same commit as its fact."""
    from odyssey_core import GitHistoryRecorder, HistoryStatus
    from odyssey_core.atomic_facts import append_atomic_facts
    from tests.core.test_git_history import SCHEMA, git, note, vault

    repository = vault(tmp_path)
    note(repository, "huerto.md", "huerto")
    stored = note_assets.store(repository.root, "image/jpeg", _photo())  # sent before the request
    recorder = GitHistoryRecorder(repository.root)
    snapshot = recorder.begin("r1")
    body = append_atomic_facts(
        repository.read_text("huerto.md"),
        ("Plantamos tomates. " + photo_reference(stored.name),),
        "r1",
        (0,),
        NOW,
    )
    repository.replace_text("huerto.md", body)
    result = recorder.record(
        request_id="r1",
        snapshot=snapshot,
        affected_stable_note_ids=("huerto",),
        repository=repository,
        schema=SCHEMA,
    )
    assert result.status is HistoryStatus.COMMITTED
    files = git(tmp_path, "show", "--name-only", "--format=", "HEAD").split()
    assert sorted(files) == sorted([f"assets/{stored.name}", "huerto.md"])
