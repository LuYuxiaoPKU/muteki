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
2. **A built-in Pi runtime** — Pi's source is vendored (`vendor/upstream-pi`,
   pinned in `pi.lock.json`) and built into `pi-home/` by
   `scripts/pi-build.sh`; it is the only automatic binary source, so the
   integration cannot silently drive the machine's own `pi` (`MANIFEST.md`
   K1/K3).
3. **Directory isolation** — every pi child runs with a kernel-owned
   `PI_CODING_AGENT_DIR`, so sessions, skills, extensions, MCP config and the
   login never touch `$HOME/.pi` (`MANIFEST.md` K4,
   `crates/server/src/agent_runtime/isolation.rs`).
4. **A protocol gate** — `compat/probe.sh` proves a new Pi version still speaks
   what the adapter expects, *before* the version bump lands.
5. **Replayable divergence** — `deletions.txt` + `scripts/replay-deletions.sh`
   turn "remove the other engines" into a script instead of a manual merge
   ritual.
6. **Built-in retrieval** — every release carries a `knowledge_search` tool over
   an FTS5 index of the whole project, plus one index per registered corpus; the
   launcher loads it, so no caller passes a flag (`MANIFEST.md` K6, `RAG.md`).
   The Worker image bakes its own corpora the same way, and takes the host's CTF
   knowledge base as a build context (`MUTEKI_CTF_KB`, opt out with
   `WORKER_CTF_KB=0`). The project's own CTF notes (`pi-kernel/kb`, corpus
   `project-kb`) are part of the source, so every image carries them and
   `scripts/kb-capture.py <run-id>` drafts one from a finished run. A machine
   that cannot reach Docker Hub builds the same
   image from a mirror it can: `MUTEKI_KALI_IMAGE` names the base image,
   `MUTEKI_GO_IMAGE` the Go image used for `runtime-agent`, and `MUTEKI_NO_PULL=1`
   keeps `docker build` from going back to the registry at all. The knowledge
   corpora are fetched over the network, so a host whose only way out is a proxy
   on its own loopback also sets `MUTEKI_BUILD_NETWORK=host` along with the usual
   `HTTPS_PROXY`.
7. **Kernel-owned skills** — skills this build owns live in `pi-kernel/skills/`,
   travel in the release and are loaded with an explicit `--skill`
   (`MANIFEST.md` K7).

## Layout

```
pi-kernel/
├── pi.lock.json          pinned Pi source commit + npm fallback, transport, required RPC surface
├── deletions.txt         every path this build deletes from upstream
├── MANIFEST.md           every change we make to upstream files
├── UPSTREAM.md           the two sync runbooks (muteki upstream, Pi upstream)
├── RAG.md                feasibility: a built-in retrieval layer for the kernel agent
├── build/                build harness for the vendored source (our package.json)
├── rag/                  the knowledge index builder and the extension serving it
├── skills/               kernel-owned skills loaded by the launcher (ctf-tools, ctf-kb)
├── pi-home/              built Pi (gitignored, created by pi-vendor.sh + pi-build.sh)
├── scripts/
│   ├── pi-vendor.sh             materialise/verify vendor/upstream-pi at the pin
│   ├── pi-build.sh              build that source into pi-home
│   ├── pi-sync.sh               switch releases; registry/import fallbacks
│   ├── rag-probe.mjs            measure a corpus→FTS5 index (see RAG.md)
│   ├── replay-deletions.sh      re-apply deletions after an upstream merge
│   └── verify-single-engine.sh  assert the tree is still pi-only
└── compat/
    ├── probe.py / probe.sh      Pi RPC conformance gate
    ├── rag-demo.ts              demo extension: an FTS5 knowledge tool (see RAG.md)
    ├── rpc_turn.py              one turn over `--mode rpc`
    ├── smoke.sh                 one turn through the kernel pi directly
    ├── e2e.py                   one turn through the whole server
    └── VERSIONS.md              version compatibility matrix
```

`vendor/upstream-pi/` (repo root) is the pinned Pi source: the packages the
`coding-agent` build needs, copied unmodified, with tests/docs/examples pruned.
`VENDOR.md` records what is kept and why; `VENDOR.sha256` is the integrity gate.

## Daily commands

```bash
pi-kernel/scripts/pi-vendor.sh               # (re)materialise vendor/upstream-pi at the pin
pi-kernel/scripts/pi-build.sh                # build that source into pi-home/ (npm ci + tsc + esbuild)
pi-kernel/scripts/pi-sync.sh                 # same, via the default entry point; switch/registry fallbacks
pi-kernel/scripts/pi-node.sh --use <dir>     # carry a Node runtime inside pi-home (for bundles)
pi-kernel/rag/install.sh                     # build/refresh the knowledge indexes
pi-kernel/rag/install.sh --corpus ctf-kb=~/ctf-kb:wordlists  # add a corpus
pi-kernel/compat/probe.sh                    # is this Pi compatible with the adapter?
pi-kernel/compat/smoke.sh                    # does the kernel pi complete a turn?
pi-kernel/compat/e2e.py                      # does the server drive it end to end?
pi-kernel/scripts/verify-single-engine.sh    # is this tree still pi-only?
```

## Troubleshooting

`POST /api/runs/<id>/start` returning `409 run.stop_pending` means an older
`runner_stop_intents` row is still `pending` for that run, not that it is active:
`check_stop_pending` (`crates/server/src/runs/mod.rs`) rejects the start and the
2s settle loop can stay stuck. Restarting the Muteki service runs
`control_journal::recover_all → runner_stop_recovery::settle` and clears it.
Re-sending `stop` also settles the row, but rewrites `outcome_reason` on an
already-finished run, so prefer the restart.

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
