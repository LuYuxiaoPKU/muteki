# pi-kernel

This repository is **Muteki's control plane with Pi as its only engine**.

This directory holds the kernel-own assets and the complete record of every
difference from upstream Muteki. The differences themselves are unavoidable —
one descriptor table, one transport enum, and a handful of per-engine `match`
arms — so they are kept as small and as *enumerated* as possible: each one has a
row in `MANIFEST.md`, and everything that could simply be deleted is listed in
`deletions.txt` and replayed by a script. That is what makes
`git merge upstream/main` cheap.

## Why this shape

Muteki already separates *engine catalog* from *engine adapter*:

- `crates/server/src/agent_runtime/descriptors.json` — the engine catalog. Every
  picker, settings page, wizard and API list is generated from it.
- `vendor/upstream-tcode/crates/agent/src/<engine>.rs` — one adapter per engine,
  each owning that engine's wire protocol and normalising it into `AgentEvent`.
- `crates/server/src/agent_runtime/` — descriptors, binary resolution, access
  policy, the live session pool, credential handling.

Pi is therefore **not** something this build has to invent. The kernel already
exists at `vendor/upstream-tcode/crates/agent/src/pi.rs`: a persistent
`pi --mode rpc` JSONL child process. What this directory adds is:

1. **A single-engine gate** — the catalog holds one descriptor, so the product
   surface is pi-only by construction (`MANIFEST.md` entry D1/D2).
2. **A kernel-owned Pi runtime** — `pi-home/`, provisioned at a pinned version,
   resolved before any globally installed `pi` (`pi.lock.json`,
   `scripts/pi-sync.sh`).
3. **A protocol gate** — `compat/probe.sh` proves a new Pi version still speaks
   what the adapter expects, *before* the version bump lands.
4. **Replayable divergence** — `deletions.txt` + `scripts/replay-deletions.sh`
   turn "remove the other engines" into a script instead of a manual merge
   ritual.

## Layout

```
pi-kernel/
├── pi.lock.json          pinned Pi version, transport, required RPC surface
├── deletions.txt         every path this build deletes from upstream
├── MANIFEST.md           every change we make to upstream files
├── UPSTREAM.md           the two sync runbooks (muteki upstream, Pi upstream)
├── pi-home/              provisioned Pi (gitignored, created by pi-sync.sh)
├── scripts/
│   ├── pi-sync.sh               install/switch the kernel Pi runtime
│   ├── replay-deletions.sh      re-apply deletions after an upstream merge
│   └── verify-single-engine.sh  assert the tree is still pi-only
└── compat/
    ├── probe.py / probe.sh      Pi RPC conformance gate
    ├── rpc_turn.py              one turn over `--mode rpc`
    ├── smoke.sh                 one turn through the kernel pi directly
    ├── e2e.py                   one turn through the whole server
    └── VERSIONS.md              version compatibility matrix
```

## Daily commands

```bash
pi-kernel/scripts/pi-sync.sh                 # provision pinned Pi into pi-home/
pi-kernel/compat/probe.sh                    # is this Pi compatible with the adapter?
pi-kernel/compat/smoke.sh                    # does the kernel pi complete a turn?
pi-kernel/compat/e2e.py                      # does the server drive it end to end?
pi-kernel/scripts/verify-single-engine.sh    # is this tree still pi-only?
```

## Where the kernel is wired in

| Layer | File | What it does |
|---|---|---|
| Catalog | `crates/server/src/agent_runtime/descriptors.json` | the one `pi` descriptor |
| Resolution | `crates/server/src/agent_runtime/descriptors.rs` → `binary()` | prefers `pi-kernel/pi-home/bin/pi` |
| Transport | `crates/server/src/agent_runtime/descriptors.rs` → `native()` | `pi.rpc` → `ProviderKind::Pi` |
| Adapter | `vendor/upstream-tcode/crates/agent/src/pi.rs` | `pi --mode rpc` JSONL |
| Worker | `crates/server/src/runs/local_pi.rs` | the CTF/Run worker on the same adapter |

## Upstream files we do touch

`apps/frontend`, `crates/desktop`, `crates/channel`, `cmd/runtime-agent`,
`vendor/upstream-*` are upstream Muteki. We edit them only where a descriptor
change forces a follow-up — a settings list, a badge, a worker table — and every
such edit is a row in `MANIFEST.md` X4. `vendor/upstream-tcode` is deliberately
*not* pruned (`MANIFEST.md` N1).
