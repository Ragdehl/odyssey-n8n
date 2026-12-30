# Multi-user collaboration direction

## Status and purpose

This document preserves a **committed post-E2E product direction**. It is not an implementation contract
for the current single-user phases and must not cause speculative authentication, authorization, sync,
or storage infrastructure to be added now.

Odyssey should remain useful as a fully private single-user knowledge system. A later collaboration
layer should let users selectively turn particular knowledge into shared knowledge without forcing the
rest of their vault into a shared workspace.

The desired product shape is:

```text
private knowledge stays private
          |
          +--> user explicitly shares selected knowledge
          |
          v
one logical shared note
          |
          +--> authorized user/group A
          +--> authorized user/group B
          `--> authorized user/group C
                    |
                    v
          local replicas stay synchronized
```

This direction should be designed as infrastructure/capability beneath Odyssey applications, not
reimplemented separately by Projects, Shopping, Reminders, or other domain applications.

Collaboration itself is **not** assumed to be a unique Odyssey feature. Contemporary knowledge tools
already support combinations of private and shared spaces, shared notes, collaboration, permissions,
and AI over shared knowledge. Odyssey should therefore not position this direction merely as "notes can
be shared". The product hypothesis worth preserving is the combination of collaboration with Odyssey's
user-owned/local knowledge model and common knowledge layer for applications and agents.

## 1. One logical note, multiple replicas

A shared note must not become several unrelated notes that merely happen to contain similar text.
The same stable Odyssey note identity should represent the logical note across all authorized users.

Conceptually:

```text
logical note: 8b2f...
current shared revision: 12
       /                 \
      /                   \
user A vault           user B vault
replica rev 12         replica rev 12
```

The Markdown file in each user's storage may be a local replica, but stable note identity lets Odyssey
know that both files represent the same logical knowledge item.

This is one reason stable note IDs are important independently of filenames, paths, or vault layout.
No additional multi-user fields need to be added to the canonical note schema now merely to reserve
this future behavior.

## 2. Identity, authorization, and note content are separate concerns

A future collaboration layer will need stable user identity, but note content must not itself be the
authority that grants access.

For example, Markdown such as:

```yaml
shared_with:
  - alice
```

cannot be a security boundary when users may edit their own files directly. Changing frontmatter must
not grant access to protected shared data.

The authoritative sharing model should therefore live in an authorization boundary controlled by the
collaboration service. Conceptually a grant is:

```text
principal     permission     resource
---------     ----------     --------
user:alice    write          note:8b2f...
group:home    write          note:4ac1...
user:bob      read           note:913d...
```

Markdown may later expose non-authoritative sharing hints for user experience if useful, but those hints
must never become the mechanism that enforces privacy.

## 3. Groups are a first-class future principal

Sharing should support both individual users and **groups**. This avoids requiring the owner to maintain
large per-note user lists and makes recurring collaboration understandable in product terms.

Examples:

```text
group:household
  - Edgar
  - partner

Shopping list -> household:write
Home maintenance -> household:write
School calendar -> household:read
```

```text
group:project-alpha
  - Alice
  - Bob
  - Carla

Project Alpha -> project-alpha:write
Private salary note -> no group grant
```

A useful conceptual data model is:

```text
User -----< GroupMembership >----- Group
                                   |
                                   v
                                Grant
                                   |
                                   v
                                  Note
```

A permission can therefore target a user or a group without changing the note representation.
Changing group membership should normally change effective access without rewriting the permissions of
every shared note individually.

Do not implement nested groups, organization hierarchies, inherited folder permissions, or complex role
systems until real use cases require them. The initial collaboration phase should prefer a small grant
model such as read versus write plus the minimum ownership/administration semantics needed to manage
sharing safely.

## 4. Private-first sharing rather than shared-workspace-first design

The product goal is not simply to reproduce a team wiki. Odyssey should preserve the ability to think
privately while selectively sharing useful knowledge.

Example:

```text
Edgar vault
  |
  +-- personal reflection               PRIVATE
  +-- gift idea                         PRIVATE
  +-- family shopping list -------------+--> household
  +-- boiler maintenance note ----------+--> household
  `-- Project X task --------------------+--> project-x
```

Sharing one note must not accidentally expose neighboring notes merely because they are linked.
References from a shared note to private knowledge therefore require an explicit future visibility
policy. The safe default is fail closed: a link must never make an otherwise private note readable.

Applications may provide the user-facing sharing experience, but applications should call one common
Odyssey collaboration capability rather than implementing their own user/group/sync systems.

Conceptually:

```text
Projects app ----\
Shopping app -----+--> Odyssey collaboration capability --> authorization + sync
Notes UI --------/
```

### Effective knowledge view

The more important product goal is that a user should normally ask **their Odyssey**, not manually choose
between a private workspace, a household workspace, and a project workspace before every query.

For a given authenticated user, Odyssey should derive an effective authorized knowledge view from:

```text
user's private local knowledge
+
notes shared directly with the user
+
notes shared with groups the user belongs to
=
effective knowledge visible to that user
```

For example:

```text
Edgar
  |
  +--> Edgar private notes
  +--> notes shared with user:Edgar
  +--> group:household notes
  `--> group:project-x notes
              |
              v
      authorized knowledge view
              |
      +-------+--------+
      |       |        |
   retrieval apps    agents
```

This should be a permission-filtered knowledge layer, not an instruction to give a model the whole
system and ask it to ignore forbidden notes. Authorization must constrain candidate knowledge **before**
semantic retrieval results or note content are exposed to an LLM, application, agent, or other caller.

Conceptually:

```text
identity + grants
      |
      v
authorized note/fact universe
      |
      v
retrieval / indexes
      |
      v
LLM, app, or agent
```

A private note owned by another user must therefore be absent from the caller's retrievable universe,
not merely filtered from the final generated answer.

The same authorized knowledge view should be reusable across Odyssey applications. A shopping app,
projects app, MCP agent, and ordinary conversational query may each use different domain behavior while
relying on the same underlying access decision. This is more important to the intended architecture
than reproducing a conventional collaborative-workspace UI.

### Local-private versus synchronized-shared boundary

A strong deployment hypothesis to evaluate is that **private local-only notes do not need to be uploaded
to the collaboration server at all**. Only knowledge that crosses a sharing boundary would require the
shared synchronization service.

Example:

```text
user vault
  |
  +--> 10,000 private notes ----------------> remain local/user-owned
  |
  `--> 50 explicitly shared notes ----------> sync service
                                                |
                                                +--> authorized user replicas
                                                `--> authorized group replicas
```

This is not yet a final storage contract: backup, remote personal access, cross-device use, encryption,
and deployment mode may justify additional services later. But multi-user collaboration itself must not
silently imply that every private vault becomes centrally hosted.

The potential Odyssey differentiation is therefore not "it can share notes". It is the possibility of a
**personal/local memory layer whose authorized subset can become shared knowledge**, while applications
and agents query one permission-aware knowledge layer rather than each owning a separate collaboration
model. This hypothesis should be tested against contemporary alternatives again when the feature is
actually designed; do not treat it as unique merely because it is written here.

## 5. Synchronization and offline replicas

A collaboration service should coordinate revisions of shared logical notes. It does not imply that a
central server must become the source of truth for every private vault.

A simple future sync interaction is:

```text
user A local replica: revision 7
        |
        | edit + submit(base_revision=7)
        v
sync service: revision 7
        |
        | accept
        v
sync service: revision 8
        |
        `----> user B later connects
                 local revision 7
                        |
                        v
                 receive revision 8
```

The eventual storage design may retain enough canonical shared content/history on the server to provide
durable synchronization, while private local-only knowledge remains entirely outside that shared
boundary. The exact server/storage split must be decided during the multi-user phase rather than assumed
now.

## 6. Conflict detection comes before clever merging

Offline-first use means two authorized users may edit the same shared note from the same base revision.
Odyssey should detect this deterministically rather than silently choosing the last writer.

Example:

```text
server revision = 7

Edgar edits rev 7 ----> accepted ----> server rev 8
Alice edits rev 7 ----> submits base_revision=7
                                  |
                                  v
                         current revision is 8
                                  |
                                  v
                               CONFLICT
```

The first implementation should prioritize **no silent data loss**. A conflict may initially become
pending work requiring user resolution or a conservative deterministic merge where clearly safe.
More advanced structural or semantic merging can be evaluated later, but an LLM must not be used as an
unreviewed authority that discards one user's changes.

Odyssey's small, atomic knowledge units should make many conflicts simpler than collaboration over large
free-form documents, but that hypothesis must be validated with real usage.

## 7. Revision and authorship are not ownership

The collaboration design should distinguish at least these concepts:

```text
owner / sharing authority    who can manage access
permission                   who may read or write
revision author              who produced a particular change
replica                      one user's local synchronized copy
```

They must not be collapsed into a generic `user` property on the note.

An audit trail for permission changes and shared-note revisions is likely valuable, but the exact
retention/history design belongs to the future implementation phase. Existing request-correlated Git
history may inform the design without automatically becoming the network synchronization protocol.

## 8. Early validation scenarios

The first multi-user implementation should be validated with small, concrete scenarios rather than a
generic enterprise collaboration system.

### Household shopping

```text
Household group = Edgar + partner

Edgar: "Añade leche a la compra"
       |
       v
shared shopping knowledge changes
       |
       v
partner reconnects and sees milk
       |
partner marks/buys/updates it
       |
       v
Edgar receives the shared update
```

This validates group permission, disconnected users, propagation, and concurrent modification with a
real product use case.

### Selective private/shared knowledge

```text
private gift idea about partner      -> partner cannot retrieve it
shared family holiday plan           -> household can read/write
linked private budgeting reflection  -> link does not leak its content
```

This validates that collaboration does not weaken the private-memory model.

### Permission-aware retrieval across private and shared knowledge

```text
Edgar asks: "¿Qué tengo pendiente esta tarde?"

retrieval may use:
  + Edgar private tasks
  + household shopping knowledge
  + Project X shared tasks

retrieval must not use:
  - partner private tasks
  - private notes belonging to another group member
  - notes from groups Edgar is not authorized to access
```

This validates the effective knowledge view and the requirement that authorization happens before
retrieval/LLM exposure.

### Project group

```text
Project X group = Alice + Bob + Carla
Project X notes -> group:write
Alice leaves group
        |
        v
access changes centrally
        |
        `--> no rewrite of every Project X Markdown note required
```

This validates why groups should be a first-class authorization principal.

## 9. Deferred decisions for the real multi-user phase

The implementation phase must explicitly decide and test:

- authentication and stable user identities;
- group creation, membership, removal, and administration;
- minimal read/write/ownership permission semantics;
- authorization enforcement before retrieval as well as before writes;
- whether retrieval indexes are per-user, permission-filtered, partitioned, or another safe design;
- how permissions interact with fact-level retrieval if Odyssey indexes facts separately from notes;
- how private links/references appear inside shared knowledge;
- central shared-state persistence versus user-owned local replicas;
- revision identifiers and synchronization protocol;
- deletion/tombstone behavior across replicas;
- conflict preservation and resolution UX;
- auditability of permission changes and shared revisions;
- encryption/security guarantees and what a server operator can see;
- behavior when a user loses access while possessing an older local replica;
- compatibility with direct Obsidian/filesystem edits.

These are real security and data-model decisions and should not be guessed incrementally.

## 10. Architectural guardrails now

Until the dedicated multi-user phase:

- keep Odyssey Core and the canonical schema single-user-simple;
- preserve stable note identity independently of filenames/paths;
- do not add speculative `owner`, `users`, group, ACL, or revision fields to every Markdown note;
- do not assume one vault is globally synonymous with one logical knowledge universe;
- keep authorization separate from note content;
- design applications so they can later delegate sharing to one common collaboration capability;
- preserve private-by-default behavior;
- treat groups as a supported future authorization principal, even if the first prototype begins with
  individual grants;
- preserve the architectural possibility that private local-only notes never traverse the collaboration
  server merely because multi-user support exists;
- require authorization filtering before retrieval/LLM exposure, not only before final response output;
- treat `private + directly shared + group-shared` as the conceptual effective knowledge view for a user,
  without implementing it prematurely;
- never claim collaboration itself, or this exact product combination, as unique without a fresh market
  comparison when product positioning matters;
- never claim multi-user privacy guarantees until the real authentication, authorization, storage, and
  sync boundaries are implemented and tested.

The collaboration layer may eventually become its own service or deployable component. That packaging
decision is secondary: the important boundary is that collaboration is shared Odyssey infrastructure,
not domain logic owned independently by each application.

## 11. Shared engine B: state on 27/12/2026 (DEV loopback service, synthetic accounts only)

Edgar chose B (one process, one composition per account) as the target on 26/12, with a hybrid
transition: the personal account keeps its isolated runtime; B is validated only with synthetic
demo/guest accounts. Not routed by the edge; no third-party access.

- Implemented on `feat/shared-engine-b-20261227`: `build_runtime(AccountSettings, SharedEngine)`
  (no environment read or change; the personal `build_runtime_from_environment` is a wrapper),
  one embedding model behind a semaphore, per-composition planner sessions and reminder reader,
  `odyssey_runtime/accounts.py` (fail-closed registry of demo/guest accounts, lazy compositions,
  max accounts, request slots). Defect found and fixed: the reminder reader was a class
  attribute, so one account's agent listed another's reminders in a shared process.
- Tests: `tests/runtime/test_shared_engine.py` (offline, stubbed agent turns).
- WRITE latency (live, `experiments/multiuser_poc/write_latency.py`, three synthetic accounts):
  p50 11.9 s alone before (n=6), 13.2 s with three at once (n=18), 11.6 s alone after (n=6).
  Model time dominates in every block (p50 10.4 / 10.7 / 10.5 s); tools, Core write, git and
  index refresh stay in the 0.05–0.4 s range; thread CPU is the same (~0.4 s). The ~1.3 s added
  under concurrency is mostly queue wait and an occasional gap outside the recorded spans (one
  request had 4.7 s). The PoC's 19 s vs 12 s (26/12, n small) did not reproduce. No
  optimization was made.
- Edge mapping (Edgar approved B as the base, 27/12): `odyssey_runtime/account_routes.py` and
  `public_edge.route_for`. The Python edge (it verifies the Access JWT signature; n8n does not)
  reads an explicit route list: a listed personal principal reaches the personal runtime as
  today; a listed synthetic principal reaches the shared engine listener (loopback only,
  `python -m odyssey_runtime.accounts`) as that account's stable actor; any other principal is
  refused (401); an invalid list stops the edge. Without a list nothing changes. The shared
  engine's `AccountDispatcher` accepts only authenticated actors its registry lists (external
  principals and anonymous calls get 400). Tests: `tests/runtime/test_edge_account_routes.py`
  (real HTTP edge, real runtime server, recording stand-in for the personal runtime): body
  spoofing, unrouted/forged principals, an edge-routed actor the engine does not register,
  concurrency, Mnemósine per account, invalid lists. Live 27/12 through the edge (real model,
  two synthetic accounts at once, 4 WRITEs): 4/4 completed, each in its own vault.
- Per-account Web Push (27/12): each composition keeps its own subscriptions, deliveries/dedup
  and recipients in its own `push.sqlite3`; a dedicated composition refuses another account's
  push operations and Mnemósine notices; the same device in two accounts is two independent
  subscriptions. The B server offers only `--push off|record` (recorder: metadata only, never a
  connection). Tests: `tests/runtime/test_shared_engine_push.py`.
- DEV service (Edgar authorized 27/12; `docs/infrastructure/dev-shared-engine-b.md`):
  `odyssey-dev-shared-engine.service` (127.0.0.1:28790) and `odyssey-dev-edge-b.service`
  (127.0.0.1:28791), worktree `odyssey-dev-b` on `deploy/b-dev-20261227`, data
  `/data/odyssey-dev/shared-engine-b`, three synthetic accounts, a local synthetic token issuer
  instead of Cloudflare Access, no personal route, not enabled at boot. The personal DEV runtime,
  Cloudflare, the tunnel and n8n are unchanged. E2E (`experiments/multiuser_poc/b_dev_e2e.py`,
  28 checks, real model): unauthorized identities (no token, garbage, forged subject, foreign
  key, expired, unrouted, personal-like subject; engine refusals of external, anonymous and
  unregistered actors; actor in the body), searches and detail per account, conversations per
  account, six concurrent WRITEs in three accounts, a cross-account mention that stays in the
  writer's own vault, push devices and reminder deliveries per account. 28/28 (runs 1 and 3; run
  2 found two oracle defects of the script, fixed). systemd confirms the engine cannot see the
  personal vault, state, runtime, PROD or secrets, and the edge cannot read the issuer key.
- Synthetic Mnemósine push pilot (`experiments/multiuser_poc/mnemosyne_push_pilot.py`, real
  model, in process, recorder): one notice to the own device with fixed text per message, none
  for an account that did not opt in, none across accounts. It found two defects, fixed: dated
  facts in Calendar days never reached Mnemósine (REG-MNEMO-CALENDAR-FACTS), and message ids
  were equal between accounts on the same schedule.
- Edgar 27/12: the definitive target is one shared engine B for every account, the personal one
  included, with no special treatment; the personal runtime is only a transition safeguard.
  Minimal reversible plan and inventory: `docs/architecture/personal-account-to-b-migration-plan.md`
  (the personal layout opens in place in B; a lazy-start gap that left due reminders unsent after
  a restart was found and fixed with `--eager`).
- Pending: review; activations stay off in B; real push, exposure and any real account need
  decisions (`docs/architecture/personal-activation-proposal-20261227.md`).
