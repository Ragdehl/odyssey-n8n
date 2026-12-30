"""E2E against the running DEV B services (loopback, docs/infrastructure/dev-shared-engine-b.md).

Synthetic accounts only; the model calls are the service's own. Repeatable: request ids and
reminder texts carry the output directory's name, and checks hold over earlier runs' data.

    .venv/bin/python experiments/multiuser_poc/b_dev_e2e.py ~/.local/state/odyssey/<run>
"""

# ruff: noqa: E402 - the repository is put on sys.path first
import base64
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from odyssey_runtime import synthetic_issuer

ROOT = Path("/data/odyssey-dev/shared-engine-b")
PEM = ROOT / "issuer/issuer.pem"
EDGE, ENGINE = "http://127.0.0.1:28791/api", "http://127.0.0.1:28790"
OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
checks, log = {}, []


def tok(s, ttl=3600):
    return synthetic_issuer.mint(PEM, s, ttl)


def post(url, body, token=None, timeout=180):
    h = {"Content-Type": "application/json"}
    if token:
        h["Cf-Access-Jwt-Assertion"] = token
    r = urllib.request.Request(url, data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x:
            return x.status, json.loads(x.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def check(name, ok, detail=None):
    checks[name] = bool(ok)
    log.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name, detail if not ok else "", flush=True)


def people(slug):
    out = {}
    for p in (ROOT / "accounts" / slug / "vault").rglob("*.md"):
        if ".git" in p.parts:
            continue
        t = p.read_text()
        for line in t.splitlines():
            if line.startswith("name:"):
                out[line.split(":", 1)[1].strip().strip('"')] = p.name
    return out


def vault_text(slug):
    return "\n".join(
        p.read_text()
        for p in (ROOT / "accounts" / slug / "vault").rglob("*.md")
        if ".git" not in p.parts
    )


Q = {"operation": "query", "query": "Noa", "filters": [], "snapshot_ids": []}
# 1. unauthorized identities
hdr, cl, sig = tok("mireia-demo").split(".")
claims = json.loads(base64.urlsafe_b64decode(cl + "=="))
claims["sub"] = "dario-guest"
forged = (
    hdr
    + "."
    + base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    + "."
    + sig
)
other_dir = OUT / "foreign-issuer"
synthetic_issuer.create(other_dir)
foreign = synthetic_issuer.mint(other_dir / "issuer.pem", "mireia-demo")
for name, t in {
    "no_token": None,
    "garbage": "x.y.z",
    "forged_subject": forged,
    "foreign_key": foreign,
    "expired": tok("mireia-demo", -3600),
    "unrouted_subject": tok("edgar"),
    "personal_like_subject": tok("odyssey-dev"),
}.items():
    s, b = post(EDGE + "/notes", Q, t)
    check(f"unauthorized:{name}", s == 401, (s, b))
for name, body in {
    "external_principal": {
        **Q,
        "external_principal": {"issuer": synthetic_issuer.ISSUER, "subject": "mireia-demo"},
    },
    "anonymous": Q,
    "unregistered_actor": {
        **Q,
        "authenticated_actor": {"stable_user_id": "b0000009-9999-4000-8000-000000000009"},
    },
}.items():
    s, b = post(ENGINE + "/notes", body)
    check(f"engine_refuses:{name}", s == 400, (s, b))
s, b = post(
    EDGE + "/notes",
    {**Q, "authenticated_actor": {"stable_user_id": "b0000002-2222-4000-8000-000000000002"}},
    tok("mireia-demo"),
)
check("body_cannot_choose_actor", b == {"error": "invalid notes request"}, b)
# 2. searches and detail
s, b = post(EDGE + "/notes", Q, tok("mireia-demo"))
ids_i = [i.get("id") for i in b.get("items", [])]
check("search_own:mireia_finds_noa", "noa-montoro" in ids_i, ids_i)
s, b = post(EDGE + "/notes", Q, tok("dario-guest"))
ids_m = [i.get("id") for i in b.get("items", [])]


def owned(slug, note_id):
    return any(
        f'id: "{note_id}"' in p.read_text()
        for p in (ROOT / "accounts" / slug / "vault").rglob("*.md")
        if ".git" not in p.parts
    )


check(
    "search_other:dario_only_own_notes",
    "noa-montoro" not in ids_m and all(owned("dario-guest", i) for i in ids_m),
    ids_m,
)
s, b = post(EDGE + "/notes", {"operation": "detail", "note_id": "noa-montoro"}, tok("dario-guest"))
check(
    "detail_other_refused",
    "montoro" not in json.dumps(b, ensure_ascii=False).lower() or "error" in b,
    (s, str(b)[:200]),
)
# 3. sessions (conversations)
s, created = post(EDGE + "/conversation", {"operation": "create"}, tok("mireia-demo"))
cid = (
    created.get("conversation_id")
    or (created.get("conversation") or {}).get("conversation_id")
    or (created.get("conversation") or {}).get("id")
)
log.append({"created": created})
s, li = post(EDGE + "/conversation", {"operation": "list"}, tok("mireia-demo"))
s2, lm = post(EDGE + "/conversation", {"operation": "list"}, tok("dario-guest"))
check("session_listed_for_owner", cid and cid in json.dumps(li), (cid, str(li)[:300]))
check("session_not_listed_for_other", cid and cid not in json.dumps(lm), str(lm)[:300])
s, lo = post(
    EDGE + "/conversation", {"operation": "load", "conversation_id": cid}, tok("dario-guest")
)
check("session_load_by_other_refused", "error" in lo or not lo.get("turns"), (s, str(lo)[:200]))
# 4. writes, concurrently, three accounts
jobs = [
    ("mireia-demo", "Hoy Noa ha empezado a trabajar en una librería.", "b-e2e-i1-" + OUT.name),
    ("mireia-demo", "Fermín se ha comprado una moto azul.", "b-e2e-i2-" + OUT.name),
    ("dario-guest", "Mi madre Berta ha plantado tomates en el huerto.", "b-e2e-m1-" + OUT.name),
    ("dario-guest", "Rodrigo ha grabado una maqueta con el grupo.", "b-e2e-m2-" + OUT.name),
    ("elia-guest", "Mi padre Arnau ha abierto una segunda panadería.", "b-e2e-n1-" + OUT.name),
    ("elia-guest", "Hoy he aprobado el examen de genética.", "b-e2e-n2-" + OUT.name),
]


def go(j):
    t0 = time.monotonic()
    s, a = post(EDGE + "/request", {"request": j[1], "request_id": j[2]}, tok(j[0]), 300)
    return {
        "slug": j[0],
        "msg": j[1],
        "http": s,
        "status": a.get("status"),
        "message": (a.get("message") or "")[:200],
        "secs": round(time.monotonic() - t0, 1),
    }


t0 = time.monotonic()
with ThreadPoolExecutor(6) as pool:
    rows = list(pool.map(go, jobs))
wall = round(time.monotonic() - t0, 1)
for r in rows:
    print(r, flush=True)
check("writes_completed", all(r["status"] == "completed" for r in rows), rows)
marks = {
    "mireia-demo": ["librería", "moto"],
    "dario-guest": ["tomates", "maqueta"],
    "elia-guest": ["panadería", "genética"],
}
for slug, words in marks.items():
    text = vault_text(slug)
    own = all(w in text for w in words)
    foreign_words = [w for s2, ws in marks.items() if s2 != slug for w in ws if w in text]
    check(f"writes_in_own_vault:{slug}", own and not foreign_words, (own, foreign_words))
# cross-account write attempt: dario names Noa Montoro (Mireia's sister) -> must not touch Mireia's vault
before = vault_text("mireia-demo")
s, a = post(
    EDGE + "/request",
    {"request": "Noa Montoro se ha mudado a Bilbao.", "request_id": "b-e2e-x1-" + OUT.name},
    tok("dario-guest"),
    300,
)
check(
    "cross_account_write_never_reaches_other_vault",
    vault_text("mireia-demo") == before and "Bilbao" not in before,
    a.get("message"),
)
# 5. push (record): one fake device per account, a reminder due in ~1 minute for mireia and dario
from datetime import UTC, datetime, timedelta

P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
devs = {}
for slug in marks:
    s, d = post(
        EDGE + "/reminders",
        {
            "operation": "push_subscribe",
            "subscription": {
                "endpoint": f"https://fcm.googleapis.com/fcm/send/synthetic-{slug}",
                "expirationTime": None,
                "keys": {"p256dh": P256DH, "auth": AUTH},
            },
            "label": "sintético",
        },
        tok(slug),
    )
    devs[slug] = (d.get("device") or {}).get("id")
    log.append({"subscribe": slug, "resp": d})
s, dm = post(EDGE + "/reminders", {"operation": "push_devices"}, tok("dario-guest"))
check(
    "push_devices_own_only", [x["id"] for x in dm.get("devices", [])] == [devs["dario-guest"]], dm
)
s, un = post(
    EDGE + "/reminders",
    {"operation": "push_unsubscribe", "id": devs["mireia-demo"]},
    tok("dario-guest"),
)
check("push_unsubscribe_other_refused", un.get("removed") is False, un)
at = (datetime.now(UTC) + timedelta(seconds=70)).astimezone().isoformat(timespec="seconds")
for slug in ("mireia-demo", "dario-guest"):
    s, r = post(
        EDGE + "/reminders",
        {
            "operation": "create",
            "reminder": {
                "text": f"Recordatorio sintético de {slug} {OUT.name}",
                "anchor": {"kind": "absolute", "at": at},
                "offsets": ["PT0S"],
            },
        },
        tok(slug),
    )
    log.append({"reminder": slug, "resp": str(r)[:300]})
print("waiting for the emitters (≈2.5 min)…", flush=True)
time.sleep(150)
rec = (
    [json.loads(line) for line in (ROOT / "push-record.jsonl").read_text().splitlines()]
    if (ROOT / "push-record.jsonl").exists()
    else []
)
actors = {
    "mireia-demo": "b0000001-1111-4000-8000-000000000001",
    "dario-guest": "b0000002-2222-4000-8000-000000000002",
    "elia-guest": "b0000003-3333-4000-8000-000000000003",
}
for slug in ("mireia-demo", "dario-guest"):
    mine = [
        r for r in rec if r["payload"].get("body") == f"Recordatorio sintético de {slug} {OUT.name}"
    ]
    check(
        f"push_once_to_owner:{slug}",
        len(mine) == 1
        and mine[0]["actor"] == actors[slug]
        and mine[0]["subscription_id"] == devs[slug],
        mine,
    )
check(
    "push_nothing_for_elia",
    not [
        r
        for r in rec
        if r["actor"] == actors["elia-guest"] and OUT.name in r["payload"].get("body", "")
    ],
    None,
)
s, ms = post(EDGE + "/notes", {"operation": "mnemosyne_state"}, tok("mireia-demo"))
check(
    "mnemosyne_off_push_available",
    ms.get("executor") is False and ms.get("push_available") is True,
    {k: ms.get(k) for k in ("executor", "push_available")},
)
report = {
    "checks": checks,
    "passed": sum(checks.values()),
    "total": len(checks),
    "writes": rows,
    "concurrent_wall_s": wall,
    "log": log,
}
(OUT / "b-dev-e2e.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
print(json.dumps({"passed": report["passed"], "total": report["total"], "wall": wall}))
