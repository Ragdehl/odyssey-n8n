"""Synthetic pilot: Mnemósine notices through per-account Web Push (recorder, no device).

A fresh synthetic copy (provisioning script) in the output directory, in process, real model:
two accounts opt in, one does not; each gets a fake device; a new fact, then a forced activation.

    odyssey-api env .venv/bin/python experiments/multiuser_poc/mnemosyne_push_pilot.py DIR
"""

# ruff: noqa: E402 - the repository is put on sys.path first
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from odyssey_core.identity_boundary import AuthenticatedActorContext as A
from odyssey_runtime import accounts, composition

out = Path(sys.argv[1])
root = out / "b"
subprocess.run(
    [
        sys.executable,
        str(REPO / "scripts/odyssey_dev_b_provision.py"),
        "--root",
        str(root),
        "--source",
        str(REPO),
        "--model-cache",
        "/data/odyssey-dev/shared-engine-b/embedding-cache",
    ],
    check=True,
    capture_output=True,
)
for k, v in {
    "ODYSSEY_WRITE_PIPELINE": "sequential",
    "ODYSSEY_WRITE_PLANNER": "single_agent",
    "ODYSSEY_WRITE_MODEL": "gpt-6-luna",
    "TZ": "Europe/Paris",
}.items():
    os.environ[k] = v
settings = composition.EngineSettings.from_environment()
from dataclasses import replace

engine = composition.SharedEngine(
    replace(
        settings,
        embedding_cache=root / "embedding-cache",
        push=composition.PushSettings("record", record_path=out / "push.jsonl"),
    )
)
host = accounts.SharedRuntimeHost(
    accounts.AccountRegistry.load(root / "accounts.json", root / "accounts"),
    engine,
    REPO / "config/note-schema.json",
)
reg = json.loads((root / "accounts.json").read_text())["accounts"]
actor = {a["slug"]: a["actor"] for a in reg}
P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
news = {
    "mireia-demo": "Mañana Noa tiene la entrevista final para el puesto de arquitecta.",
    "dario-guest": "Mi madre Berta se opera de la rodilla el lunes.",
    "elia-guest": None,
}
devices, results = {}, {}
for slug, a in actor.items():
    rt = host.composition(A(a))
    devices[slug] = rt.reminders(
        "push_subscribe",
        {
            "subscription": {
                "endpoint": f"https://fcm.googleapis.com/fcm/send/pilot-{slug}",
                "expirationTime": None,
                "keys": {"p256dh": P256DH, "auth": AUTH},
            }
        },
        A(a),
    )["device"]["id"]
    if slug != "elia-guest":
        rt.mnemosyne_settings(a, {"enabled": True, "step": "daily", "push": True})
now = datetime.now(ZoneInfo("Europe/Paris"))
for slug, a in actor.items():
    rt = host.composition(A(a))
    first = rt.mnemosyne_activate(a, now=now, force=True)  # baseline: opting in does not replay
    if news[slug]:
        results[slug + ":write"] = rt.execute_product(news[slug], f"pilot-{slug}", None, A(a)).get(
            "status"
        )
    second = (
        rt.mnemosyne_activate(a, now=now + timedelta(hours=2), force=True)
        if slug != "elia-guest"
        else {"outcome": "not_opted_in"}
    )
    results[slug] = {
        "baseline": first.get("outcome"),
        "after_news": second.get("outcome"),
        "message_id": second.get("message_id"),
        "explanation": second.get("explanation", "")[:240],
    }
    print(slug, results[slug], flush=True)
rec = (
    [json.loads(line) for line in (out / "push.jsonl").read_text().splitlines()]
    if (out / "push.jsonl").exists()
    else []
)
checks = {}
for slug, a in actor.items():
    mine = [r for r in rec if r["actor"] == a]
    mid = results[slug].get("message_id") if isinstance(results[slug], dict) else None
    if mid:
        checks[f"{slug}:one_notice_own_device_fixed_text"] = (
            len(mine) == 1
            and mine[0]["subscription_id"] == devices[slug]
            and mine[0]["payload"]
            == {
                "v": 1,
                "kind": "agent_message",
                "agent_id": "mnemosyne",
                "message_id": mid,
                "body": "Mnemósine te ha escrito",
            }
        )
    else:
        checks[f"{slug}:no_notice_without_message"] = mine == []
checks["no_notice_crosses_accounts"] = all(
    r["subscription_id"] == devices[s] for s, a in actor.items() for r in rec if r["actor"] == a
)
for a in actor.values():
    rt = host.composition(A(a))
    rt.web_push["emitter"].stop()
report = {
    "results": results,
    "push_records": rec,
    "checks": checks,
    "cost_note": "see mnemosyne runs cost_usd in state",
}
costs = []
for p in (root / "accounts").rglob("mnemosyne/*.json"):
    d = json.loads(p.read_text())
    costs += [r.get("cost_usd", 0) for r in d.get("runs", [])]
report["mnemosyne_cost_usd"] = round(sum(costs), 5)
(out / "push-pilot.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
print(
    json.dumps(
        {"checks": checks, "mnemosyne_cost_usd": report["mnemosyne_cost_usd"]}, ensure_ascii=False
    )
)
