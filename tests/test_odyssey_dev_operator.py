"""Deterministic tests for the DEV deployment coherence guard."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "odyssey-dev"
ROUTE_INVENTORY = Path(__file__).parents[1] / "deploy" / "odyssey-dev-product-routes.tsv"
CURRENT = "a" * 40
OTHER = "b" * 40


def coherence_result(current: str, recorded: str, deployed: str, dirty: str) -> bool:
    """Evaluate the operator's source-coherence predicate in Bash."""
    command = f"source {SCRIPT}; source_is_coherent {current} {recorded} {deployed} {dirty!r}"
    return subprocess.run(["bash", "-c", command], check=False).returncode == 0


def test_clean_checkout_at_deployed_commit_is_coherent() -> None:
    assert coherence_result(CURRENT, CURRENT, CURRENT, "") is True


def test_different_head_is_not_coherent() -> None:
    assert coherence_result(OTHER, CURRENT, CURRENT, "") is False


def test_dirty_checkout_is_not_coherent() -> None:
    assert coherence_result(CURRENT, CURRENT, CURRENT, " M scripts/odyssey-dev") is False


def test_dev_runtime_service_loads_the_approved_provider_environment() -> None:
    """Keep the isolated DEV planner able to use the existing protected provider key."""
    service = (Path(__file__).parents[1] / "deploy" / "odyssey-dev-runtime.service").read_text(
        encoding="utf-8"
    )
    assert "EnvironmentFile=/home/ragdehl/.config/odyssey/secrets.env" in service
    assert "Environment=ODYSSEY_CONTEXTUAL_MODEL=gpt-6-luna" in service
    assert "Environment=ODYSSEY_SEMANTIC_SET_MODEL=gpt-6-luna" in service


def test_dev_operator_defaults_to_the_existing_dev_vault_and_allows_only_the_approved_synthetic_vault() -> (
    None
):
    source = SCRIPT.read_text(encoding="utf-8")
    assert "DEV_VAULT=${ODYSSEY_DEV_VAULT_ROOT:-$DEV_ROOT/vault}" in source
    assert "DEV_STATE=${ODYSSEY_DEV_STATE_ROOT:-$DEV_ROOT/state}" in source
    assert (
        "SYNTHETIC_VAULT_ROOT=/home/ragdehl/.local/state/odyssey/mvp-e2e-synthetic-vault" in source
    )
    assert "DEV_SCHEMA=$DEV_SOURCE/tests/fixtures/odyssey-test-note-schema.json" in source
    assert "synthetic DEV state must remain under DEV runtime" in source
    assert 'install -d -m 750 "$DEV_STATE"' in source
    assert 'elif [ "$DEV_VAULT" = "$SYNTHETIC_VAULT_ROOT" ]; then' in source
    assert "synthetic DEV vault sentinel is missing" in source
    assert "synthetic DEV vault path must not resolve through a symlink" in source
    assert (
        'if [ "$DEV_VAULT" = "$SYNTHETIC_VAULT_ROOT" ]; then\n    # Acceptance fixtures supply their own SELF note and actor binding.'
        in source
    )
    assert "DEV vault must be the default vault or the approved synthetic vault" in source


def test_dev_workflow_render_has_an_explicit_existing_account_welcome_opt_in() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "existing_account_welcome=${ODYSSEY_DEV_EXISTING_ACCOUNT_WELCOME:-0}" in source
    assert "0|1) ;;" in source
    assert '-e ODYSSEY_DEV_EXISTING_ACCOUNT_WELCOME="$existing_account_welcome"' in source


def test_dev_operator_rejects_an_unapproved_vault_override() -> None:
    command = f"source {shlex.quote(str(SCRIPT))}; DEV_VAULT=/data/odyssey/vault; guard"
    result = subprocess.run(["bash", "-c", command], check=False, capture_output=True, text=True)
    assert result.returncode != 0
    assert "DEV vault must be the default vault or the approved synthetic vault" in result.stderr


def test_dev_operator_rejects_the_persistent_dev_state_with_the_synthetic_vault(
    tmp_path: Path,
) -> None:
    synthetic_vault = tmp_path / "synthetic-vault"
    synthetic_vault.mkdir()
    (synthetic_vault / ".odyssey-mvp-synthetic-fixture.json").write_text(
        '{"schema": 1, "synthetic": true}', encoding="utf-8"
    )
    subprocess.run(["git", "init", "--quiet", str(synthetic_vault)], check=True)
    temporary_dev_root = tmp_path / "dev-root"
    command = f"""
source {shlex.quote(str(SCRIPT))}
DEV_ROOT={shlex.quote(str(temporary_dev_root))}
DEV_STATE="$DEV_ROOT/state"
DEV_PENDING="$DEV_STATE/pending"
DEV_RUNTIME="$DEV_ROOT/runtime"
DEV_CACHE="$DEV_RUNTIME/embedding-cache"
DEV_WEB="$DEV_RUNTIME/web"
N8N_RENDER="$DEV_RUNTIME/n8n-render"
DEV_ACTOR_FILE="$DEV_STATE/dev-actor.json"
SYNTHETIC_VAULT_ROOT={shlex.quote(str(synthetic_vault))}
DEV_VAULT="$SYNTHETIC_VAULT_ROOT"
guard
"""
    result = subprocess.run(["bash", "-c", command], check=False, capture_output=True, text=True)
    assert result.returncode != 0
    assert "synthetic DEV state must remain under DEV runtime" in result.stderr


def test_dev_provenance_binds_host_and_mounted_web_assets_to_the_commit() -> None:
    """Prevent MATCH when the served DEV web mount belongs to another deployment."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert "web_assets_sha256" in source
    assert "web_deployment_marker" in source
    assert "mounted_web_asset_fingerprint" in source
    assert 'web_assets_coherent "$current"' in source
    assert "mounted_paths=$(printf '/odyssey-web/%s '" in source


def asset_coherence_result(
    tmp_path: Path, function: str, host_fingerprint: str, mounted_fingerprint: str
) -> bool:
    """Evaluate one real web-asset coherence predicate with controlled fingerprints."""
    deployment = tmp_path / "n8n-deployment"
    deployment.write_text(
        f"web_assets_sha256=recorded\nweb_deployment_marker={CURRENT}\n", encoding="utf-8"
    )
    web_root = tmp_path / "web"
    web_root.mkdir(exist_ok=True)
    (web_root / "environment.js").write_text(
        f'globalThis.ODYSSEY_DEPLOYMENT = Object.freeze({{commit: "{CURRENT}"}});\n',
        encoding="utf-8",
    )
    command = f"""
source {shlex.quote(str(SCRIPT))}
N8N_DEPLOYMENT={shlex.quote(str(deployment))}
DEV_WEB={shlex.quote(str(web_root))}
web_asset_fingerprint() {{ printf '%s\n' {shlex.quote(host_fingerprint)}; }}
mounted_web_asset_fingerprint() {{ printf '%s\n' {shlex.quote(mounted_fingerprint)}; }}
{function} {CURRENT}
"""
    return subprocess.run(["bash", "-c", command], check=False).returncode == 0


def prestart_coherence_result(tmp_path: Path, host_fingerprint: str) -> bool:
    """Run the real source preflight while making a container mount unavailable."""
    source_root = tmp_path / "source"
    source_root.mkdir()
    (source_root / "README").write_text("fixture\n", encoding="utf-8")
    for command in (
        ["git", "-C", str(source_root), "init", "-q"],
        ["git", "-C", str(source_root), "config", "user.email", "test@example.invalid"],
        ["git", "-C", str(source_root), "config", "user.name", "Test"],
        ["git", "-C", str(source_root), "add", "README"],
        ["git", "-C", str(source_root), "commit", "-qm", "fixture"],
    ):
        subprocess.run(command, check=True)
    commit = subprocess.check_output(
        ["git", "-C", str(source_root), "rev-parse", "HEAD"], text=True
    ).strip()
    deployment = tmp_path / "n8n-deployment"
    deployment.write_text(
        "\n".join(
            (
                f"source_commit={commit}",
                "web_assets_sha256=recorded",
                f"web_deployment_marker={commit}",
                "",
            )
        ),
        encoding="utf-8",
    )
    deployed_commit = tmp_path / "deployed-commit"
    deployed_commit.write_text(f"{commit}\n", encoding="utf-8")
    web_root = tmp_path / "web"
    web_root.mkdir()
    (web_root / "environment.js").write_text(
        f'globalThis.ODYSSEY_DEPLOYMENT = Object.freeze({{commit: "{commit}"}});\n',
        encoding="utf-8",
    )
    command = f"""
source {shlex.quote(str(SCRIPT))}
DEV_SOURCE={shlex.quote(str(source_root))}
N8N_DEPLOYMENT={shlex.quote(str(deployment))}
DEPLOYED_COMMIT={shlex.quote(str(deployed_commit))}
DEV_WEB={shlex.quote(str(web_root))}
web_asset_fingerprint() {{ printf '%s\n' {shlex.quote(host_fingerprint)}; }}
mounted_web_asset_fingerprint() {{ return 1; }}
assert_deployed_source_coherent
"""
    return subprocess.run(["bash", "-c", command], check=False).returncode == 0


def lifecycle_result(
    tmp_path: Path, action: str, mounted_check_succeeds: bool
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the DEV lifecycle with deterministic component boundaries and event evidence."""
    events = tmp_path / "events"
    deployment = tmp_path / "n8n-deployment"
    deployed_commit = tmp_path / "deployed-commit"
    deployment.touch()
    deployed_commit.touch()
    mounted_result = "return 0" if mounted_check_succeeds else "return 1"
    invocation = "stop; start" if action == "restart" else action
    command = f"""
source {shlex.quote(str(SCRIPT))}
EVENTS={shlex.quote(str(events))}
N8N_DEPLOYMENT={shlex.quote(str(deployment))}
DEPLOYED_COMMIT={shlex.quote(str(deployed_commit))}
guard() {{ :; }}
assert_deployed_source_coherent() {{ printf 'preflight\n' >> "$EVENTS"; }}
assert_deployed_mounted_web_assets_coherent() {{ printf 'mounted-assets\n' >> "$EVENTS"; {mounted_result}; }}
systemctl() {{ printf 'systemctl:%s\n' "$*" >> "$EVENTS"; }}
n8n_compose() {{ printf 'compose:%s\n' "$*" >> "$EVENTS"; }}
wait_health() {{ printf 'runtime-health\n' >> "$EVENTS"; }}
wait_n8n_health() {{ printf 'n8n-health\n' >> "$EVENTS"; }}
wait_workflow_readiness() {{ printf 'workflow-readiness\n' >> "$EVENTS"; }}
{invocation}
"""
    result = subprocess.run(["bash", "-c", command], check=False, capture_output=True, text=True)
    return result, events.read_text(encoding="utf-8").splitlines()


def test_start_checks_host_assets_before_start_and_mounted_assets_after_n8n_health(
    tmp_path: Path,
) -> None:
    """A stopped n8n can start because its mount is verified only after it is available."""
    result, events = lifecycle_result(tmp_path, "start", mounted_check_succeeds=True)
    assert result.returncode == 0, result.stderr
    assert events == [
        "preflight",
        "systemctl:--user start odyssey-dev-runtime.service",
        "runtime-health",
        "compose:up -d",
        "n8n-health",
        "mounted-assets",
        "workflow-readiness",
    ]


def test_restart_performs_stop_then_start_and_rechecks_the_mounted_assets(tmp_path: Path) -> None:
    """Restart keeps a genuine DEV stop/start lifecycle while preserving readiness evidence."""
    result, events = lifecycle_result(tmp_path, "restart", mounted_check_succeeds=True)
    assert result.returncode == 0, result.stderr
    assert events == [
        "compose:stop",
        "systemctl:--user stop odyssey-dev-runtime.service",
        "preflight",
        "systemctl:--user start odyssey-dev-runtime.service",
        "runtime-health",
        "compose:up -d",
        "n8n-health",
        "mounted-assets",
        "workflow-readiness",
    ]


def test_host_asset_drift_fails_the_prestart_coherence_check(tmp_path: Path) -> None:
    """Host assets must still match the recorded deployment before services are started."""
    assert prestart_coherence_result(tmp_path, "drifted") is False


def test_mounted_asset_drift_fails_after_n8n_starts_before_readiness(tmp_path: Path) -> None:
    """A changed container mount cannot be reported as a successful DEV start."""
    result, events = lifecycle_result(tmp_path, "start", mounted_check_succeeds=False)
    assert result.returncode != 0
    assert events == [
        "preflight",
        "systemctl:--user start odyssey-dev-runtime.service",
        "runtime-health",
        "compose:up -d",
        "n8n-health",
        "mounted-assets",
    ]


def test_host_preflight_does_not_require_a_stopped_n8n_container(tmp_path: Path) -> None:
    """The pre-start check remains valid without a mounted-container fingerprint."""
    assert prestart_coherence_result(tmp_path, "recorded") is True
    assert asset_coherence_result(tmp_path, "web_assets_coherent", "recorded", "drifted") is False


def publication_result(rows: list[dict[str, object]]) -> subprocess.CompletedProcess[str]:
    """Run the DEV operator's pure active-version publication validator."""
    command = (
        f"source {SCRIPT}; PYTHON={shlex.quote(sys.executable)}; "
        f"DEV_ROUTE_INVENTORY={shlex.quote(str(ROUTE_INVENTORY))}; "
        # The generic portrait route expands against this checkout's own web root.
        f"DEV_SOURCE={shlex.quote(str(SCRIPT.resolve().parents[1]))}; "
        "workflow_publication_is_valid"
    )
    return subprocess.run(
        ["bash", "-c", command],
        check=False,
        input=json.dumps(rows),
        capture_output=True,
        text=True,
    )


def active_version_nodes(*webhooks: tuple[str, str]) -> str:
    """Build the smallest n8n active-version node payload for a publication test."""
    return json.dumps(
        [
            {
                "type": "n8n-nodes-base.webhook",
                "parameters": {"httpMethod": method, "path": path},
            }
            for method, path in webhooks
        ]
    )


def valid_publication_rows() -> list[dict[str, object]]:
    """Return the two expected DEV workflows with valid published active versions."""
    return [
        {
            "id": "odyssey-online",
            "name": "Odyssey — DEV Online product boundary",
            "active": 0,
            "activeVersionId": "online-version",
            "activeVersionNodes": active_version_nodes(
                ("POST", "request"),
                ("POST", "conversation"),
                ("POST", "notes"),
                ("POST", "calendar"),
                ("POST", "reminders"),
                ("POST", "insights"),
            ),
        },
        {
            "id": "odyssey-online-static",
            "name": "Odyssey — DEV Online static assets",
            "active": 0,
            "activeVersionId": "static-version",
            "activeVersionNodes": active_version_nodes(
                ("GET", "odyssey"),
                ("GET", "styles.css"),
                ("GET", "environment.js"),
                ("GET", "app.js"),
                ("GET", "client.js"),
                ("GET", "icons.js"),
                ("GET", "speaker-identities.js"),
                ("GET", "progress.js"),
                ("GET", "notes.js"),
                ("GET", "notes-client.js"),
                ("GET", "calendar.js"),
                ("GET", "calendar-client.js"),
                ("GET", "reminders.js"),
                ("GET", "mnemosyne.js"),
                ("GET", "rich-content.js"),
                ("GET", "notebook.js"),
                ("GET", "visual.js"),
                ("GET", "preferences.js"),
                ("GET", "ui-text.js"),
                ("GET", "insights.js"),
                ("GET", "insights-chart.js"),
                ("GET", "manifest.webmanifest"),
                ("GET", "push-sw.js"),
                ("GET", "icons/odyssey-192.png"),
                ("GET", "icons/odyssey-512.png"),
                ("GET", "icons/odyssey-maskable-512.png"),
                # Every approved portrait file, as the generic route expands it from the web root.
                *(
                    ("GET", f"portraits/{path.name}")
                    for path in sorted(
                        (SCRIPT.resolve().parents[1] / "odyssey_web/portraits").glob("*.webp")
                    )
                ),
            ),
        },
    ]


def test_publication_uses_active_version_not_legacy_active_flag() -> None:
    """n8n 2.x publication remains valid even when legacy active is false."""
    assert publication_result(valid_publication_rows()).returncode == 0


def test_publication_rejects_missing_active_version() -> None:
    """Fail closed when a workflow lacks a n8n 2.x published-version identity."""
    rows = valid_publication_rows()
    rows[0]["activeVersionId"] = None
    assert publication_result(rows).returncode != 0


def test_publication_rejects_active_version_without_request_webhook() -> None:
    """Fail closed when the active online version is not the expected DEV boundary."""
    rows = valid_publication_rows()
    rows[0]["activeVersionNodes"] = active_version_nodes(("POST", "conversation"))
    assert publication_result(rows).returncode != 0


def test_publication_rejects_an_uninventoried_active_webhook() -> None:
    """Keep public readiness fail-closed when deployed n8n exposes an extra route."""
    rows = valid_publication_rows()
    rows[0]["activeVersionNodes"] = active_version_nodes(
        ("POST", "request"),
        ("POST", "conversation"),
        ("POST", "notes"),
        ("POST", "admin"),
    )
    assert publication_result(rows).returncode != 0


def test_readiness_waits_for_route_not_only_n8n_health() -> None:
    """Keep process health distinct from deterministic product-route readiness."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert "wait_n8n_health" in source
    assert "wait_workflow_readiness" in source
    assert "route_readiness_once" in source
    assert "static_route_readiness_once" in source
    assert '"http://$N8N_HOST:$N8N_PORT/api/request"' in source


def test_deployment_record_follows_workflow_readiness() -> None:
    """Do not record a DEV deployment until its webhook route is ready."""
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_tail = source[source.index("deploy() {") :]
    assert deploy_tail.index("wait_workflow_readiness") < deploy_tail.index("record_deployment")


def test_dev_route_inventory_lists_every_browser_and_workflow_product_path() -> None:
    """Keep new UI routes from silently falling outside the explicit DEV route inventory."""
    source = SCRIPT.read_text(encoding="utf-8")
    inventory = (Path(__file__).parents[1] / "deploy" / "odyssey-dev-product-routes.tsv").read_text(
        encoding="utf-8"
    )
    expected = (
        "/api/odyssey",
        "/api/styles.css",
        "/api/app.js",
        "/api/client.js",
        "/api/notes.js",
        "/api/notes-client.js",
        "/api/calendar.js",
        "/api/calendar-client.js",
        "/api/insights.js",
        "/api/insights-chart.js",
        "/api/manifest.webmanifest",
        "/api/push-sw.js",
        "/api/icons/odyssey-192.png",
        "/api/icons/odyssey-512.png",
        "/api/icons/odyssey-maskable-512.png",
        "/api/environment.js",
        "/api/request",
        "/api/conversation",
        "/api/notes",
        "/api/calendar",
        "/api/insights",
    )
    for route in expected:
        assert route in inventory
    assert "DEV_ROUTE_INVENTORY" in source
    assert "assert_dev_product_route_inventory" in source
    assert source.index("assert_dev_product_route_inventory") < source.index("publish_workflows")


def test_publication_and_readiness_require_the_notes_and_complete_module_routes() -> None:
    """Do not declare DEV healthy while a Notes browser import or product route is absent."""

    source = SCRIPT.read_text(encoding="utf-8")
    inventory = (Path(__file__).parents[1] / "deploy" / "odyssey-dev-product-routes.tsv").read_text(
        encoding="utf-8"
    )
    for route in (
        "notes.js",
        "notes-client.js",
        "calendar.js",
        "calendar-client.js",
        "insights.js",
        "insights-chart.js",
    ):
        assert route in inventory
    assert '"http://$N8N_HOST:$N8N_PORT/api/notes"' in source
    assert '"http://$N8N_HOST:$N8N_PORT/api/calendar"' in source
    assert "dev_static_paths" in source
    assert 'for path in "${static_paths[@]}"' in source


def test_status_distinguishes_public_route_provenance_from_access_reachability() -> None:
    """An Access redirect alone must never be reported as complete public-route readiness."""
    source = SCRIPT.read_text(encoding="utf-8")
    status = source[source.index("status() {") : source.index("deploy() {")]
    assert "public_route_provenance" in status
    assert "public_endpoint" in status
    assert "public-status" in source
    assert "odyssey_dev_public_routes.py" in source


def test_publish_uses_n8n_current_imported_version_not_a_stale_history_pointer() -> None:
    """n8n 2.33 creates the current history version during publish, not import."""

    source = SCRIPT.read_text(encoding="utf-8")
    publish = source[source.index("publish_workflows() {") : source.index("workflow_metadata() {")]
    assert "n8n import:workflow" in publish
    assert "n8n publish:workflow --id=$workflow_id >/dev/null" in publish
    assert "n8n publish:workflow --id=$workflow_id --versionId=" not in publish


def test_synthetic_vault_runtime_uses_its_own_derived_indexes() -> None:
    """The synthetic vault must never share DEV's context/semantic index files."""
    source = SCRIPT.read_text(encoding="utf-8")
    runtime = source[source.index("runtime() {") : source.index("start() {")]
    assert 'index_root="$DEV_STATE/runtime-index"' in runtime
    assert 'export ODYSSEY_RUNTIME_ROOT="$index_root"' in runtime
    assert 'export ODYSSEY_RUNTIME_ROOT="$DEV_RUNTIME"' not in runtime


def test_dev_public_edge_settings_are_allowlisted_data_and_require_access(tmp_path: Path) -> None:
    actor = tmp_path / "dev-actor.json"
    actor.write_text('{"stable_user_id": "synthetic-actor"}', encoding="utf-8")
    settings = tmp_path / "public-edge.env"

    def load(text: str) -> subprocess.CompletedProcess[str]:
        settings.write_text(text, encoding="utf-8")
        command = (
            f"source {SCRIPT}; DEV_PUBLIC_EDGE_ENV={settings}; DEV_ACTOR_FILE={actor}; "
            "load_public_edge_settings && env | grep -E '^ODYSSEY_(PUBLIC|ACCESS|DEV_STABLE)' | sort"
        )
        return subprocess.run(["bash", "-c", command], check=False, capture_output=True, text=True)

    ok = load(
        "ODYSSEY_ACCESS_TEAM_DOMAIN=https://t.cloudflareaccess.com\nODYSSEY_ACCESS_AUD=aud\nODYSSEY_PUBLIC_PORT=28784\n"
    )
    assert ok.returncode == 0 and "ODYSSEY_DEV_STABLE_USER_ID=synthetic-actor" in ok.stdout
    assert "ODYSSEY_PUBLIC_ENVIRONMENT=DEV" in ok.stdout
    assert load("ODYSSEY_PUBLIC_PORT=28784\n").returncode != 0
    injected = load(
        "ODYSSEY_ACCESS_AUD=a\nODYSSEY_ACCESS_TEAM_DOMAIN=https://t\nODYSSEY_VAULT_ROOT=/elsewhere\n"
    )
    assert injected.returncode != 0 and "unexpected public edge setting" in injected.stderr
    assert (
        load(
            "ODYSSEY_ACCESS_AUD=$(touch "
            + str(tmp_path / "pwned")
            + ")\nODYSSEY_ACCESS_TEAM_DOMAIN=https://t\n"
        ).returncode
        == 0
    )
    assert not (tmp_path / "pwned").exists()


def health_wait_result(
    tmp_path: Path,
    healthy_after: int,
    states: str = "active",
    restarts: str = "0 0",
    timeout: str = "",
) -> tuple[subprocess.CompletedProcess[str], int]:
    """Run wait_health with a fake clock: health answers after ``healthy_after`` probes."""
    probes = tmp_path / "probes"
    probes.write_text("0")
    command = f"""
source {shlex.quote(str(SCRIPT))}
PROBES={shlex.quote(str(probes))}
{"ODYSSEY_DEV_HEALTH_TIMEOUT=" + shlex.quote(timeout) if timeout else "unset ODYSSEY_DEV_HEALTH_TIMEOUT"}
RESTARTS=({restarts})
health_once() {{ local n=$(( $(cat "$PROBES") + 1 )); echo "$n" > "$PROBES"; (( n > {healthy_after} )); }}
systemctl() {{
  case "$*" in
    *is-active*) echo {shlex.quote(states)} ;;
    *NRestarts*) local n=$(cat "$PROBES"); (( n >= ${{#RESTARTS[@]}} )) && n=$(( ${{#RESTARTS[@]}} - 1 )); echo "${{RESTARTS[$n]}}" ;;
  esac
}}
sleep() {{ :; }}
wait_health
"""
    result = subprocess.run(["bash", "-c", command], check=False, capture_output=True, text=True)
    return result, int(probes.read_text())


def test_health_wait_tolerates_a_startup_longer_than_a_minute_while_the_unit_runs(
    tmp_path: Path,
) -> None:
    """29/12: an index rebuild after a schema change took ~2 min; the old fixed 60 s wait failed."""
    result, probes = health_wait_result(tmp_path, healthy_after=150)
    assert result.returncode == 0, result.stderr
    assert probes == 151
    assert "still starting after 30s" in result.stderr


def test_health_wait_is_bounded_and_configurable(tmp_path: Path) -> None:
    result, probes = health_wait_result(tmp_path, healthy_after=10_000, timeout="90")
    assert result.returncode == 1 and probes == 90
    assert "not healthy after 90s" in result.stderr
    result, _ = health_wait_result(tmp_path, healthy_after=10_000)
    assert result.returncode == 1 and "after 600s" in result.stderr  # default
    for invalid in ("0", "abc", "3601"):
        result, probes = health_wait_result(tmp_path, healthy_after=0, timeout=invalid)
        assert result.returncode == 1 and probes == 0 and "1-3600" in result.stderr


def test_health_wait_stops_at_once_on_a_real_failure(tmp_path: Path) -> None:
    result, probes = health_wait_result(tmp_path, healthy_after=10_000, states="failed")
    assert result.returncode == 1 and probes == 1
    assert "unit is failed" in result.stderr
    result, probes = health_wait_result(tmp_path, healthy_after=10_000, restarts="0 0 0 1")
    assert result.returncode == 1 and probes == 3
    assert "restarted while waiting" in result.stderr
