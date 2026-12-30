"""Exact insertion and undo of blocks the person composes in a note (Quirón v1, 28/12/2026).

Cards for links the person provides, visuals, Iris snapshots, code and uploaded images are added
as written; nothing is fetched, completed or recommended. Removing a block removes exactly it.
"""

from __future__ import annotations

import base64
import io
import subprocess
from pathlib import Path

import pytest

from odyssey_core import note_assets
from odyssey_core.direct_note_mutations import DirectNoteMutationError, DirectNoteMutationService
from odyssey_core.git_history import GitHistoryRecorder, HistoryStatus
from odyssey_core.notes import parse_note
from tests.core.test_direct_note_mutations import NOW, build, mutation_tokens


def _insert(repository, mutations, block, request_id="rich-1"):
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    return mutations.insert_rich_block(
        note_id="ada",
        block=block,
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id=request_id,
        actor="test",
        now=NOW,
    )


def _remove(repository, mutations, block_id, request_id="rich-undo"):
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    return mutations.remove_rich_block(
        note_id="ada",
        block_id=block_id,
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id=request_id,
        actor="test",
        now=NOW,
    )


def test_a_link_card_is_added_as_given_and_its_undo_restores_the_exact_body(tmp_path: Path) -> None:
    repository, notes, mutations, _ = build(tmp_path)
    before = parse_note(repository.read_text("people/ada.md")).content
    facts_before = [text for _, text in notes.detail("ada").atomic_facts]
    card = {
        "url": "https://www.youtube.com/watch?v=abc123",
        "title": "Charla que vi sobre embeddings",
        "source": "YouTube",
        "summary": "Mi resumen: los embeddings sitúan textos parecidos cerca.",
        "kind": "video",
        "tags": ["embeddings"],
    }
    added = _insert(repository, mutations, {"kind": "link_card", "data": card})
    assert added.operation == "rich_block_added"
    detail = notes.detail("ada")
    cards = [block for block in detail.body_blocks if block.kind == "link_card"]
    assert len(cards) == 1 and cards[0].data["url"] == card["url"]
    assert cards[0].data["summary"] == card["summary"]  # the person's words, not generated
    assert [text for _, text in detail.atomic_facts] == facts_before  # no fact added or changed
    removed = _remove(repository, mutations, added.details["block_id"])
    assert removed.operation == "rich_block_removed"
    assert parse_note(repository.read_text("people/ada.md")).content == before
    with pytest.raises(DirectNoteMutationError, match="RICH_BLOCK_UNAVAILABLE"):
        _remove(repository, mutations, added.details["block_id"], request_id="rich-undo-2")


@pytest.mark.parametrize(
    "block",
    [
        {"kind": "link_card", "data": {"url": "javascript:alert(1)"}},
        {"kind": "link_card", "data": {"url": "https://x.example", "thumbnail": "../secret"}},
        {"kind": "visual", "data": {"params": [], "elements": [{"type": "script"}]}},
        {"kind": "code", "data": {"language": "odyssey-link", "text": "{}"}},
        {"kind": "image", "data": {"asset": "../../etc/passwd"}},
        {"kind": "html", "data": {}},
    ],
)
def test_malformed_blocks_change_nothing(tmp_path: Path, block) -> None:
    repository, _, mutations, _ = build(tmp_path)
    raw = repository.read_text("people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="RICH_BLOCK_INVALID"):
        _insert(repository, mutations, block)
    assert repository.read_text("people/ada.md") == raw


def test_a_slider_visual_and_code_keep_facts_and_remove_independently(tmp_path: Path) -> None:
    repository, notes, mutations, _ = build(tmp_path)
    visual = {
        "title": "Neurona",
        "viewBox": [0, 0, 320, 120],
        "params": [{"id": "w", "kind": "slider", "min": -2, "max": 2, "value": 1}],
        "derived": [{"id": "y", "expr": "sigmoid(w * 1.5)"}],
        "elements": [
            {"type": "circle", "cx": 60, "cy": 60, "r": {"expr": "10 + 30 * y"}, "fill": "accent"},
            {"type": "text", "x": 140, "y": 64, "text": "y = {y:.2f}", "fill": "ink"},
        ],
    }
    shown = _insert(repository, mutations, {"kind": "visual", "data": visual})
    code = _insert(
        repository,
        mutations,
        {"kind": "code", "data": {"language": "python", "text": "print('```')"}},
        request_id="rich-2",
    )
    kinds = [block.kind for block in notes.detail("ada").body_blocks]
    assert "visual" in kinds and "code" in kinds
    _remove(repository, mutations, shown.details["block_id"])
    kinds = [block.kind for block in notes.detail("ada").body_blocks]
    assert "visual" not in kinds and "code" in kinds
    _remove(repository, mutations, code.details["block_id"], request_id="rich-undo-2")
    assert len(notes.detail("ada").atomic_facts) == 2


def _png() -> str:
    from PIL import Image

    output = io.BytesIO()
    Image.new("RGB", (3000, 1000), (20, 120, 200)).save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode()


def test_uploaded_images_are_reencoded_and_svg_is_rebuilt_from_an_allowlist(tmp_path: Path) -> None:
    stored = note_assets.store(tmp_path, "image/png", _png())
    assert stored.name.endswith(".webp") and stored.media_type == "image/webp"
    from PIL import Image

    with Image.open(tmp_path / "assets" / stored.name) as image:
        assert max(image.size) <= note_assets.MAX_DIMENSION
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" onload="alert(1)">'
        '<script>alert(1)</script><a href="https://evil.example"><rect width="5" height="5"/></a>'
        '<rect width="4" height="4" fill="url(https://evil.example/x)"/>'
        '<use href="https://evil.example/s.svg#x"/><circle r="3" fill="#336699"/>'
        "<foreignObject><div>x</div></foreignObject></svg>"
    )
    clean = note_assets.store(tmp_path, "image/svg+xml", base64.b64encode(svg.encode()).decode())
    text = (tmp_path / "assets" / clean.name).read_text()
    for unsafe in ("script", "onload", "evil.example", "foreignObject", "<a"):
        assert unsafe not in text
    assert "circle" in text and "#336699" in text
    entity = '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "x">]><svg>&a;</svg>'
    with pytest.raises(note_assets.NoteAssetError, match="ASSET_UNSAFE"):
        note_assets.store(tmp_path, "image/svg+xml", base64.b64encode(entity.encode()).decode())
    with pytest.raises(note_assets.NoteAssetError, match="ASSET_UNSUPPORTED"):
        note_assets.store(tmp_path, "text/html", base64.b64encode(b"<p>").decode())
    assert note_assets.data_url(tmp_path, "../note.md") is None
    assert note_assets.data_url(tmp_path, clean.name).startswith("data:image/svg+xml;base64,")


def test_an_inserted_image_and_its_asset_share_one_history_commit(tmp_path: Path) -> None:
    repository, notes, _, schema = build(tmp_path)
    root = repository.root
    for command in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed"],
    ):
        subprocess.run(["git", *command], cwd=root, check=True)
    stored = note_assets.store(root, "image/png", _png())  # uploaded before the request began
    mutations = DirectNoteMutationService(repository, schema, notes, GitHistoryRecorder(root))
    added = _insert(
        repository,
        mutations,
        {"kind": "image", "data": {"asset": stored.name, "alt": "Mi esquema"}},
    )
    assert added.history.status is HistoryStatus.COMMITTED
    files = subprocess.run(
        ["git", "show", "--name-only", "--format=", "HEAD"], cwd=root, check=True,
        capture_output=True, text=True,
    ).stdout.split()  # fmt: skip
    assert files == [f"assets/{stored.name}", "people/ada.md"]
    images = [block for block in notes.detail("ada").body_blocks if block.kind == "image"]
    assert (
        images and images[0].data["asset"] == stored.name and images[0].data["alt"] == "Mi esquema"
    )
    removed = _remove(repository, mutations, added.details["block_id"])
    assert removed.history.status is HistoryStatus.COMMITTED
    assert (root / "assets" / stored.name).is_file()  # the asset stays; other notes may use it


def test_the_runtime_uploads_inserts_shows_and_undoes_through_the_notes_boundary(
    tmp_path: Path,
) -> None:
    from odyssey_core.note_queries import NotesQueryService
    from odyssey_runtime.composition import AuthenticatedActorContext, RuntimeComposition
    from tests.core.test_thread_follow_up import SCHEMA, _vault

    repository, index = _vault(tmp_path)
    notes = NotesQueryService(repository, SCHEMA, index)
    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=notes,
        canonical_schema=SCHEMA,
        direct_notes_mutations=DirectNoteMutationService(repository, SCHEMA, notes, None),
        notes_mutation_actor=lambda *_: "test",
    )
    actor = AuthenticatedActorContext("7c9e6679-7425-40de-944b-e07fc1f90ae7")

    def op(operation, **payload):
        return runtime.notes(operation, payload, authenticated_actor=actor)

    uploaded = op("upload_note_asset", media_type="image/png", data_base64=_png())
    assert uploaded["kind"] == "note_asset" and uploaded["asset"].endswith(".webp")
    revision, source_hash = mutation_tokens(repository, "people/ana.md")
    added = op(
        "insert_rich_block",
        note_id="ana",
        block={"kind": "image", "data": {"asset": uploaded["asset"], "alt": "Mi maqueta"}},
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="rich-runtime-1",
    )
    assert added["operation"] == "rich_block_added"
    detail = op("detail", note_id="ana")
    image = next(block for block in detail["body_blocks"] if block["kind"] == "image")
    assert image["data"]["src"].startswith("data:image/webp;base64,")
    revision, source_hash = mutation_tokens(repository, "people/ana.md")
    op(
        "remove_rich_block",
        note_id="ana",
        block_id=added["details"]["block_id"],
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="rich-runtime-2",
    )
    assert not any(block["kind"] == "image" for block in op("detail", note_id="ana")["body_blocks"])
    with pytest.raises(ValueError, match="ASSET_UNSUPPORTED"):
        op("upload_note_asset", media_type="text/html", data_base64="PHA+")


def test_link_previews_only_ask_youtubes_fixed_hosts_and_are_off_by_default(
    tmp_path: Path, monkeypatch
) -> None:
    from odyssey_core import link_preview

    monkeypatch.delenv("ODYSSEY_LINK_PREVIEWS", raising=False)
    assert link_preview.enabled() is False
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        if "oembed" in url:
            return b'{"title": "Una charla"}'
        return base64.b64decode(_png())

    for url in (
        "https://intranet.local/x",
        "http://169.254.169.254/",
        "javascript:x",
        "https://vimeo.com/1",
    ):
        assert link_preview.preview(url, tmp_path, fetch) == {
            "available": False,
            "reason": "unsupported",
        }
    assert asked == []
    shown = link_preview.preview("https://youtu.be/dQw4w9WgXcQ?t=3", tmp_path, fetch)
    assert shown["title"] == "Una charla" and shown["thumbnail"].startswith("assets/")
    assert all(
        url.startswith(("https://www.youtube.com/oembed?", "https://i.ytimg.com/vi/dQw4w9WgXcQ/"))
        for url in asked
    )
    with pytest.raises(ValueError):
        link_preview.https_fetch("https://intranet.local/")


def test_an_iris_illustration_kept_in_a_note_reopens_with_its_states_and_clicks(
    tmp_path: Path,
) -> None:
    """Quirón v1 (28/12): «Guardar en una nota» keeps Iris's mock-up as data; reopening the note
    gives the same drawable spec (hidden state, clickable elements, option labels, provenance)."""
    import json

    from odyssey_core import visual_spec

    repository, notes, mutations, _ = build(tmp_path)
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "iris-visual" / "form.json"
    spec = visual_spec.check({**json.loads(fixture.read_text()), "origin": "iris"}).spec
    shown = _insert(repository, mutations, {"kind": "visual", "data": spec})
    raw = (repository.root / "people" / "ada.md").read_text(encoding="utf-8")
    assert "```odyssey-visual" in raw and "Cuenta creada" in raw  # readable as text elsewhere
    (block,) = [b for b in notes.detail("ada").body_blocks if b.kind == "visual"]
    reopened = {k: v for k, v in block.data.items() if k != "block_id"}
    assert reopened == {"spec": spec} or reopened == spec, reopened
    assert block.data["block_id"] == shown.details["block_id"]
    assert len(notes.detail("ada").atomic_facts) == 2  # the facts are untouched
