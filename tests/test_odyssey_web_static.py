"""Static contract checks for the framework-free Odyssey Online browser surface."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

WEB_ROOT = Path("odyssey_web")


class _IndexParser(HTMLParser):
    """Collect the small set of HTML attributes required by the MVP contract."""

    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.elements: dict[str, dict[str, str | None]] = {}
        self.links: list[str] = []
        self.scripts: list[tuple[str | None, str | None]] = []
        self.api_endpoint: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        element_id = values.get("id")
        if element_id:
            self.ids.add(element_id)
            self.elements[element_id] = values
        if tag == "link" and values.get("href"):
            self.links.append(values["href"] or "")
        if tag == "script":
            self.scripts.append((values.get("type"), values.get("src")))
        if tag == "meta" and values.get("name") == "odyssey-api-endpoint":
            self.api_endpoint = values.get("content")


def test_static_frontend_has_transcript_and_composer_contract_elements() -> None:
    """The checked-in page exposes a session transcript and narrow product composer seams."""

    parser = _IndexParser()
    parser.feed((WEB_ROOT / "index.html").read_text(encoding="utf-8"))

    assert parser.api_endpoint == "/api/request"
    assert "./styles.css" in parser.links
    assert (None, "./environment.js") in parser.scripts
    assert ("module", "./app.js") in parser.scripts
    assert {
        "odyssey-form",
        "request-input",
        "send-button",
        "interaction",
        "request-detail-sheet",
        "request-detail-content",
    } <= parser.ids

    app = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
    assert "conversation.append(article)" in app
    assert "conversation.scrollTop = conversation.scrollHeight" in app
    assert 'globalThis.matchMedia?.("(pointer: coarse)").matches' in app
    assert "if (event.shiftKey) return;" in app
    assert 'event.key !== "Enter" || event.isComposing' in app
    assert "appendRecoveryControl(recoverable, userMessage)" in app
    assert "attachJourney(userMessage, recoverable.requestId, null" in app
    assert "void sendSubmission(submission, true)" in app
    assert "showDeploymentMarker" not in app
    assert "appendDetailButton(message, result.request_detail)" in app
    assert "renderProductResultWithContinuity" in app
    assert "appendContinuityWarning" in app
    assert "appendNoteSetAffordance(message, result.note_result_snapshot)" in app
    assert 'selectSurface("notes")' in app
    assert 'new CustomEvent("odyssey:open-note-snapshot"' in app
    assert '"feed.continuity": "La respuesta se ha obtenido' in (WEB_ROOT / "ui-text.js").read_text(
        encoding="utf-8"
    )
    # Initial feed and thread-load failures both return to the feed and surface
    # their status through the shared accessible status element.
    assert "renderFeedStatus(" in app
    assert "showFeed()" in app
    assert "findRecoverableSubmission((data.turns ?? []).filter" in app
    assert 'action.setAttribute("aria-label", t("feed.recovering"))' in app
    assert 'label.textContent = t("feed.recovering")' in app
    assert "appendRecoveryControl(recoverable, userMessage)" in app
    assert "removeRecoveryControl(activeRecoveryControl)" in app
    assert "restoreRecoveryControl(activeRecoveryControl)" in app
    assert "retrySubmissions.set(submission.requestId, submission)" in app
    assert "retrySubmissions.delete(submission.requestId)" in app
    assert 'header.className = "message-header"' in app
    assert 'article.querySelector(".message-header")?.append(button)' in app
    assert "requestDetailSheet.showModal()" in app
    assert 'operation: "create"' in app
    assert 'operation: "list"' in app
    assert 'operation: "load"' in app
    assert "conversation_id: threadId" in app
    assert "conversation_id: conversationId" in app
    assert "if (!hasOlder || !olderCursor || loadingOlder) return;" in app
    assert "loadingOlder = true" in app
    assert (
        "conversation.scrollTop = previousTop + conversation.scrollHeight - previousHeight" in app
    )
    assert 'conversation.addEventListener("scroll"' in app
    assert 'article.querySelector(".detail-button")' in app
    assert "olderCursor = data.before ?? null" in app
    assert "hasOlder = data.has_older === true" in app
    assert "loadConversationList" not in app
    assert "startConversation" not in app

    index = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    assert 'enterkeyhint="enter"' in index
    assert re.search(r'<button id="new-chat" class="new-chat-button"[^>]*></button>', index)
    assert 'id="conversation-list"' not in index

    styles = (WEB_ROOT / "styles.css").read_text(encoding="utf-8")
    assert ".app-view { display: grid; min-height: 0;" in styles
    assert ".conversation { display: flex; flex-direction: column;" in styles
    assert re.search(
        r"\.message-header\s*\{[^}]*display:\s*flex;[^}]*align-items:\s*center;", styles
    )
    assert (
        ".detail-button { display: inline-grid; flex: 0 0 2.75rem; min-height: 2.75rem;" in styles
    )
    assert "overflow-y: auto" in styles
    assert ".odyssey-feed { display: grid; height: 100%; min-height: 0;" in styles
    assert 'name="color-scheme" content="dark light"' in index
    preferences = (WEB_ROOT / "preferences.js").read_text(encoding="utf-8")
    assert 'readPreference(storage, KEYS.theme, "dark"' in preferences
    assert 'id="chat-tab"' not in index
    assert 'id="maps-tab"' not in index
    assert all(f'id="{tab}"' in index for tab in ("notes-tab", "calendar-tab", "insights-tab"))
    assert 't("journey.ai.hades.name")' in (WEB_ROOT / "app.js").read_text(encoding="utf-8")
    assert 't("journey.ai.kronos.name")' in (WEB_ROOT / "app.js").read_text(encoding="utf-8")
    assert 't("journey.ai.iris.name")' in (WEB_ROOT / "app.js").read_text(encoding="utf-8")
    assert "theme-toggle" not in index
    assert "hamburger" not in index
    assert "notes-type-group" in styles
    assert (
        ".calendar-day-cell { display: flex; min-width: calc(6rem * var(--calendar-zoom, 1));"
        in styles
    )
    assert "overflow: auto; overscroll-behavior: contain" in styles
    assert ".continuity-warning" in styles
    assert ".recovery-control" in styles

    environment = (WEB_ROOT / "environment.js").read_text(encoding="utf-8")
    assert 'environment: "PROD"' in environment


def test_chat_notes_and_calendar_are_exclusive_application_views_with_safe_no_js_fallback() -> None:
    """Keep the inactive application fully absent even when module bootstrap fails."""

    parser = _IndexParser()
    index = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    parser.feed(index)

    assert "hidden" in parser.elements["notes-surface"]
    assert "hidden" in parser.elements["calendar-surface"]
    assert "chat-surface" in parser.ids
    assert "notes-surface" in parser.ids
    assert "calendar-surface" in parser.ids
    assert "insights-surface" in parser.ids
    assert "surface-nav" not in index
    assert index.index('id="chat-surface"') < index.index('id="notes-surface"')
    assert index.index('id="odyssey-form"') < index.index('id="notes-surface"')
    assert index.index('id="notes-search-form"') > index.index('id="notes-surface"')
    assert index.index('id="calendar-surface"') > index.index('id="notes-surface"')

    app = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
    assert "function selectSurface(surface," in app
    assert 'chatSurface.hidden = active !== "chat"' in app
    assert 'notesSurface.hidden = active !== "notes"' in app
    assert 'calendarSurface.hidden = active !== "calendar"' in app
    assert "dataset.activeView = active" in app
    assert 'selectSurface("chat")' in app
    assert 'selectSurface("notes")' in app
    assert 'selectSurface("calendar")' in app
    assert 'id="insights-tab"' in index
    assert "data-view=" not in index
    assert '["chat", "notes", "calendar", "insights", "forge", "olimpo"]' in app
    assert "mountInsights" in app

    styles = (WEB_ROOT / "styles.css").read_text(encoding="utf-8")
    assert "[hidden] { display: none !important; }" in styles
    assert ".chat-view { grid-template-rows:" in styles
    assert ".notes-workspace { grid-template-rows:" in styles
    assert ".calendar-workspace" in styles
    assert ".insights-grid" in styles
    assert ".insight-chart svg" in styles
    assert ".insight-donut-ring" in styles
    assert ".surface-nav" not in styles


def test_notes_mobile_controls_keep_filtering_sorting_and_search_in_separate_roles() -> None:
    """Keep mobile Notes controls usable without making local typing a provider action."""

    parser = _IndexParser()
    parser.feed((WEB_ROOT / "index.html").read_text(encoding="utf-8"))
    assert {
        "notes-filters",
        "notes-sort",
        "notes-filter-chips",
        "notes-filter-sheet",
        "notes-filter-form",
        "notes-search-form",
        "notes-search",
    } <= parser.ids

    notes = (WEB_ROOT / "notes.js").read_text(encoding="utf-8")
    assert "loadCapabilities" in notes
    assert "renderFilterFields" in notes
    assert "renderTypeSpecificFields" in notes
    assert "applyFilters" in notes
    assert "renderFilterChips" in notes
    assert '"datetime-local"' in notes
    assert "timezoneAwareDateTime" in notes
    assert 'search.addEventListener("input", searchLocal)' in notes
    assert 'mode: state.query.trim() ? "local" : "feed"' in notes
    assert 'searchForm?.addEventListener("submit"' in notes
    assert "runIntelligentSearch" not in notes
    assert 'operation: "intelligent"' not in notes
    assert 'iconButton("notes", t("notes.all"), () => void leaveSnapshot())' in notes
    assert "async function leaveSnapshot()" in notes
    assert "state.snapshot = null" in notes
    assert "state.items = []" in notes
    assert 'filterButton?.addEventListener("click", openFilterSheet)' in notes
    assert "state.filters.splice(index, 1)" in notes
    assert "innerHTML" not in notes

    styles = (WEB_ROOT / "styles.css").read_text(encoding="utf-8")
    assert ".notes-status .notes-show-all" in styles

    index = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    assert "Ordenar" in index
    assert "Filtros" in index
    assert index.index('id="notes-search-form"') > index.index('id="notes-list-view"')


def test_notes_detail_uses_safe_structured_presentation_and_complete_type_icons() -> None:
    """Keep Markdown storage syntax out of the browser renderer and type cues schema-complete."""

    notes = (WEB_ROOT / "notes.js").read_text(encoding="utf-8")
    client = (WEB_ROOT / "notes-client.js").read_text(encoding="utf-8")
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))

    assert "renderBody(body, value.body_blocks, open, metadataForm && value.mutation" in notes
    assert "appendBodySegments" in notes
    assert 'documentImpl.createElement(pending && !activate ? "span" : tagName)' in notes
    assert "export function createReferenceChip" in notes
    assert 'segment?.status === "pending"' in notes
    assert "identity_role: segment?.identity_role" in notes
    assert "encodeURIComponent(targetId)" in notes
    assert "note-links" not in notes
    ui_text = (WEB_ROOT / "ui-text.js").read_text(encoding="utf-8")
    assert '"notes.additionalEmpty": "Todavía no hay información adicional."' in ui_text
    assert '"notes.openError": "No se ha podido abrir la nota."' in ui_text
    assert "La nota ya no está disponible." not in notes
    assert "innerHTML" not in notes
    assert "body_blocks" in client
    assert "isString(value.body)" in client
    ordinary_types = [note_type for note_type in schema["types"] if "managed_by" not in note_type]
    managed_types = [note_type for note_type in schema["types"] if "managed_by" in note_type]
    for note_type in ordinary_types:
        assert f"{note_type['id']}: {{" in notes or note_type["id"] in {
            "store",
            "product",
            "purchase",
            "recipe",
        }
    for note_type in managed_types:
        assert f"{note_type['id']}: {{" not in notes


def test_calendar_v0_has_month_day_navigation_and_safe_note_handoff() -> None:
    """Expose Calendar as its own month/Day application without browser-side Markdown authority."""
    parser = _IndexParser()
    index = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    parser.feed(index)
    assert {
        "calendar-surface",
        "calendar-month-view",
        "calendar-day-view",
        "calendar-month-title",
        "calendar-grid",
        "calendar-prev",
        "calendar-next",
        "calendar-today",
    } <= parser.ids
    assert "/api/calendar" in index

    calendar = (WEB_ROOT / "calendar.js").read_text(encoding="utf-8")
    client = (WEB_ROOT / "calendar-client.js").read_text(encoding="utf-8")
    notes = (WEB_ROOT / "notes.js").read_text(encoding="utf-8")
    assert 'operation: "month"' in calendar
    assert 'operation: "day"' in calendar
    ui_text = (WEB_ROOT / "ui-text.js").read_text(encoding="utf-8")
    assert '"calendar.dayContent": "Contenido del día"' in ui_text
    assert '"calendar.captured": "Capturado este día"' in ui_text
    assert '"calendar.references": "Referencias a este día"' in ui_text
    assert 'new CustomEvent("odyssey:open-note"' in calendar
    assert 'new CustomEvent("odyssey:open-calendar-day"' in notes
    assert 'credentials: "same-origin"' in client
    assert "innerHTML" not in calendar
    assert "innerHTML" not in client


def test_older_chat_pages_restore_note_snapshot_affordances() -> None:
    """Preserve durable historical Notes entry points across bounded chat pagination."""

    app = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
    older = app[
        app.index("async function loadOlderConversation") : app.index(
            "conversation.addEventListener"
        )
    ]
    assert "appendDetailButton(message, turn.request_detail);" in older
    assert "appendNoteSetAffordance(message, turn.note_result_snapshot);" in older


def _reachable_local_modules(entry: Path) -> set[Path]:
    """Return the local ES-module closure rooted at the checked-in browser entrypoint."""

    pattern = re.compile(r'^\s*import\s+(?:[^"\']+?\s+from\s+)?["\'](\./[^"\']+)["\']', re.M)
    root = WEB_ROOT.resolve()
    seen: set[Path] = set()

    def visit(path: Path) -> None:
        resolved = path.resolve()
        assert root in resolved.parents
        assert resolved.is_file(), f"missing browser module: {resolved.relative_to(root)}"
        if resolved in seen:
            return
        seen.add(resolved)
        for relative in pattern.findall(resolved.read_text(encoding="utf-8")):
            visit(resolved.parent / relative)

    visit(entry)
    return seen


def test_every_reachable_local_browser_module_has_a_static_workflow_route() -> None:
    """Prevent one unserved ES-module import from disabling the whole browser application."""

    root = WEB_ROOT.resolve()
    modules = _reachable_local_modules(WEB_ROOT / "app.js")
    routes = {path.relative_to(root).as_posix() for path in modules}
    assert routes == {
        "app.js",
        "client.js",
        "icons.js",
        "speaker-identities.js",
        "notes.js",
        "notes-client.js",
        "calendar.js",
        "calendar-client.js",
        "reminders.js",
        "mnemosyne.js",
        "progress.js",
        "preferences.js",
        "ui-text.js",
        "insights.js",
        "insights-chart.js",
        "rich-content.js",
        "notebook.js",
        "visual.js",
    }

    workflow = (Path("workflows") / "odyssey-online-static.ts").read_text(encoding="utf-8")
    for route in routes:
        assert f"path: '{route}'" in workflow
        assert f"/odyssey-web/{route}" in workflow
        assert "text/javascript; charset=utf-8" in workflow

    manifest = json.loads((WEB_ROOT / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["start_url"] == "/api/odyssey"
    assert manifest["scope"] == "/api/"
    assert manifest["display"] == "standalone"
    assert all(
        "token" not in manifest[key].lower() and "credential" not in manifest[key].lower()
        for key in ("start_url", "scope")
    )
    for icon in manifest["icons"]:
        path = WEB_ROOT / icon["src"].removeprefix("/api/")
        assert path.is_file()
        assert icon["type"] == "image/png"
    assert "path: 'manifest.webmanifest'" in workflow
    assert "application/manifest+json" in workflow
    assert "icons/odyssey-maskable-512.png" in workflow
    index = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest" href="./manifest.webmanifest"' in index
    assert "serviceWorker.register" not in index
    assert 'transform="rotate(-30 50 50)"' in index
    assert 'data-i18n="journey.ai.hades.name"' in index
    assert 'data-i18n="realm.hades.subtitle"' in index

    operator = Path("scripts/odyssey-dev").read_text(encoding="utf-8")
    assert "browser_assets()" in operator
    assert "browser module is unavailable" in operator
    assert "module_routes" in operator
    assert "assert_dev_product_route_inventory" in operator


def test_frontend_avoids_external_assets_and_private_data_caching() -> None:
    """Keep UI assets local and avoid an offline cache for authenticated product data."""

    index = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    app = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
    client = (WEB_ROOT / "client.js").read_text(encoding="utf-8")
    notes = (WEB_ROOT / "notes.js").read_text(encoding="utf-8")
    notes_client = (WEB_ROOT / "notes-client.js").read_text(encoding="utf-8")
    calendar = (WEB_ROOT / "calendar.js").read_text(encoding="utf-8")
    calendar_client = (WEB_ROOT / "calendar-client.js").read_text(encoding="utf-8")
    preferences = (WEB_ROOT / "preferences.js").read_text(encoding="utf-8")
    combined = "\n".join(
        (index, app, client, notes, notes_client, calendar, calendar_client, preferences)
    )

    assert "https://" not in index
    assert "http://" not in index
    assert "localStorage.getItem(`odyssey.journey.open.${requestId}`)" in app
    assert "globalThis.localStorage" in preferences
    assert '"odyssey.appearance"' in preferences
    assert '"odyssey.interface-language"' in preferences
    assert "sessionStorage" not in combined
    assert "serviceWorker.register" not in combined
    assert "caches.open" not in combined
    assert "innerHTML" not in combined
    assert "request_id" in client
    assert 'credentials: "same-origin"' in client
    assert "PRODUCT_REQUEST_TIMEOUT_MS = 125_000" in client
    assert "signal: controller.signal" in client
    assert "validateRequestDetail" in client
    assert "request_detail" in client
    assert "validateEstimatedCost" in client
    ui_text = (WEB_ROOT / "ui-text.js").read_text(encoding="utf-8")
    assert '"detail.estimatedCost": "Coste estimado"' in ui_text
    assert '"detail.pricingBasis": "Base de precios"' in ui_text


def test_notes_historical_snapshot_contract_uses_safe_dom_and_explicit_rerun() -> None:
    """Keep historical membership presentation bounded, explicit, and framework-free."""
    notes = (WEB_ROOT / "notes.js").read_text(encoding="utf-8")
    notes_client = (WEB_ROOT / "notes-client.js").read_text(encoding="utf-8")
    assert "unavailableRow" in notes
    ui_text = (WEB_ROOT / "ui-text.js").read_text(encoding="utf-8")
    assert '"notes.unavailableTitle": "Nota ya no disponible"' in ui_text
    assert '"notes.historical": "Resultado histórico"' in ui_text
    assert "rerunHistorical" not in notes
    assert "runIntelligentSearch({throwOnError: true})" not in notes
    assert "state.snapshot = null" in notes
    assert "snapshot_offset" in notes_client
    assert "unavailable_ids" in notes_client
    assert "innerHTML" not in notes


def test_static_asset_workflow_forces_revalidation_after_dev_deploy() -> None:
    """Prevent normal reloads from retaining an older deployment's app assets.

    The page is never cached; JavaScript and CSS are cached only in DEV and only behind
    commit-versioned URLs (scripts/odyssey_web_versioning.py at deploy), so a new deployment
    changes every module URL. PROD keeps no-store for every asset.
    """
    workflow = (Path("workflows") / "odyssey-online-static.ts").read_text(encoding="utf-8")
    assert "Cache-Control" in workflow
    assert "no-cache, no-store, must-revalidate" in workflow
    assert "Pragma" in workflow
    assert "Expires" in workflow
    assert ".to(pageFile).to(response)" in workflow
    assert "deploymentEnvironment === 'DEV'\n  ? 'private, max-age=31536000, immutable'" in workflow
    assert ".to(appFile).to(moduleResponse)" in workflow
    operator = Path("scripts/odyssey-dev").read_text(encoding="utf-8")
    assert "odyssey_web_versioning.py" in operator
