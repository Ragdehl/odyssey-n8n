# DEV shared engine B (loopback, synthetic accounts only)

Edgar 27/12/2026: prepare the B service and the Python edge in DEV, loopback only, with synthetic
demo/guest accounts; no change to the public Cloudflare/n8n routes or PROD; the personal account
keeps its isolated runtime. Mnemósine activations stay off; push is recorded, never sent.

| Piece | Unit | Listener | Code | Data |
|---|---|---|---|---|
| Shared engine (`python -m odyssey_runtime.accounts`) | `odyssey-dev-shared-engine.service` | 127.0.0.1:28790 | worktree `/home/ragdehl/projects/odyssey-dev-b` | `/data/odyssey-dev/shared-engine-b` |
| Edge (`python -m odyssey_runtime.public_edge`) | `odyssey-dev-edge-b.service` | 127.0.0.1:28791 | same | web assets, issuer JWKS, route list |

Isolation by construction:

- The engine may write only under `/data/odyssey-dev/shared-engine-b`; the personal vault, state
  and runtime (`/data/odyssey-dev/{vault,state,runtime}`), PROD (`/data/odyssey`) and the
  secrets directory are inaccessible to it (systemd `InaccessiblePaths`). It has its own copy of
  the embedding model cache.
- The engine serves only actors its registry (`accounts.json`) lists, each in its own
  composition (vault, state, sessions, Mnemósine, push subscriptions).
- The edge verifies RS256 tokens of a local synthetic issuer (`synthetic_issuer.py`; private key
  `issuer/issuer.pem` 0600, inaccessible to the edge itself) with the same verifier as Cloudflare
  Access. It is refused outside DEV, beyond loopback and together with any personal principal. The
  route list names only the synthetic accounts; the personal route does not exist and the edge's
  personal URL is a closed port (127.0.0.1:9).
- Neither unit is enabled at boot; Cloudflare, the tunnel, n8n and the personal DEV runtime are
  untouched.

## Operate

```sh
# code (a fixed commit of dev)
git -C /home/ragdehl/projects/odyssey-dev worktree add /home/ragdehl/projects/odyssey-dev-b deploy/b-dev-20261227
# data (idempotent)
/home/ragdehl/projects/odyssey-dev/.venv/bin/python /home/ragdehl/projects/odyssey-dev-b/scripts/odyssey_dev_b_provision.py --source /home/ragdehl/projects/odyssey-dev-b
# units
install -m 644 /home/ragdehl/projects/odyssey-dev-b/deploy/odyssey-dev-shared-engine.service /home/ragdehl/projects/odyssey-dev-b/deploy/odyssey-dev-edge-b.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user start odyssey-dev-edge-b.service
# a synthetic account's token, then a request
T=$(/home/ragdehl/projects/odyssey-dev/.venv/bin/python -m odyssey_runtime.synthetic_issuer mint --pem /data/odyssey-dev/shared-engine-b/issuer/issuer.pem --subject mireia-demo)
curl -s -H "Cf-Access-Jwt-Assertion: $T" -H 'Content-Type: application/json' -d '{"operation":"capabilities"}' http://127.0.0.1:28791/api/notes
```

## Roll back

```sh
systemctl --user stop odyssey-dev-edge-b.service odyssey-dev-shared-engine.service
rm ~/.config/systemd/user/odyssey-dev-edge-b.service ~/.config/systemd/user/odyssey-dev-shared-engine.service
systemctl --user daemon-reload
git -C /home/ragdehl/projects/odyssey-dev worktree remove /home/ragdehl/projects/odyssey-dev-b
# /data/odyssey-dev/shared-engine-b holds only synthetic data; archive it before removing it.
```

Before any activation for a real account see the proposal in
`docs/architecture/multi-user-collaboration-direction.md` §11.
