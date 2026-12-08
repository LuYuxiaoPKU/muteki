# Change manifest

Every intentional difference from upstream Muteki, with the reason and the way to
re-apply it after `git merge upstream/main`. If a change is not on this list, it
is not part of the design.

Legend: **file** = which upstream file it touches · **kind** = `edit` (patch an
upstream file) or `delete` (remove an upstream path) · **replay** = how it comes
back after a merge.

---

## D · Descriptor layer (the single-engine gate)

### D1 — `descriptors.json` holds one descriptor

- **file** `crates/server/src/agent_runtime/descriptors.json`
- **kind** edit · ten of eleven descriptors removed, `pi` kept verbatim
- **why** Every engine-facing surface in Muteki is generated from this table:
  the chat picker, the settings list, the setup wizard, the runtime API and the
  credential catalog. Removing nine tenths of it here removes them everywhere at
  once, with no per-surface code to maintain.
- **replay** `git checkout --theirs -- <file>` is wrong (it keeps upstream's
  eleven); instead re-filter:
  ```bash
  python3 - <<'PY'
  import json
  p='crates/server/src/agent_runtime/descriptors.json'
  d=json.load(open(p,encoding='utf-8'))
  kept=[x for x in d if x['identity']['engine']=='pi']
  json.dump(kept, open(p,'w',encoding='utf-8'), indent=1, ensure_ascii=False)
  PY
  ```

### D2 — `descriptors.rs` collapses transport and binary resolution

- **file** `crates/server/src/agent_runtime/descriptors.rs`
- **kind** edit
- **what**
  - new `KERNEL_ENGINE` / `KERNEL_ADAPTER` constants
  - `native()` → `pi.rpc` only
  - `binary()` → `pi` only
  - tests rewritten to pi-only, including the new `G1` guard
- **why** These are the two functions that decide *can this engine run and
  where is its binary*. Leaving fourteen match arms in place would mean a typo
  or an upstream merge could resurrect an engine that no longer has a
  descriptor — an inconsistent half-state.
- **replay** Localized: the two functions are contiguous and the tests are at the
  end of the file. `git checkout --theirs` then re-apply is usually faster than
  hand-merging; `pi-kernel/patches/` holds a copy if needed.

### G1 — Tripwire test

- **file** `crates/server/src/agent_runtime/descriptors.rs` (`mod tests`)
- **kind** edit (new test)
- **what** `the_catalog_declares_exactly_one_engine`,
  `removed_engines_no_longer_resolve`, `the_only_adapter_declares_the_internal_pi_transport`,
  `every_runnable_adapter_is_declared`, `the_kernel_engine_resolves_the_pi_binary`
- **why** This is the whole point of the design. An upstream merge that
  reintroduces an engine fails a named test with the message "this build runs pi
  only", at `cargo test` time, instead of silently shipping a second engine.
- **replay** New test block at the end of `mod tests`; never conflicts with
  upstream unless upstream rewrites its own tests there.

---

## K · Kernel runtime (integration points at the internal Pi)

### K1 — Kernel `pi-home` resolves before any installed `pi`

- **file** `crates/server/src/agent_runtime/binaries.rs`
- **kind** edit
- **what** new public `kernel_pi()` and an extra step in `resolve()`, ahead of
  `MUTEKI_PI_BIN`:
  1. explicit per-runtime path (untouched, still highest)
  2. **`pi-kernel/pi-home/bin/pi`** *(new)*
  3. `MUTEKI_PI_BIN`
  4. first-party install locations
  5. `PATH`
- **why** "Integration only points at the internal pi" has to be enforced where
  resolution happens, otherwise the machine's `~/.local/bin/pi` silently wins and
  the pin in `pi.lock.json` is decorative.
- **discovery** `MUTEKI_PI_KERNEL_HOME` → ancestors of the executable →
  ancestors of the working directory. Each is checked for
  `pi-kernel/pi-home/bin/pi` and `pi-home/bin/pi`.
- **escape hatch** `MUTEKI_PI_KERNEL_OFF=1` skips the step.
- **replay** One function plus three lines in `resolve()`. Low conflict, easy to
  re-apply.

### K2 — Kernel assets (new files only)

- `pi-kernel/pi.lock.json`, `pi-kernel/README.md`, `pi-kernel/UPSTREAM.md`,
  `pi-kernel/MANIFEST.md`, `pi-kernel/deletions.txt`,
  `pi-kernel/scripts/*.sh`, `pi-kernel/compat/*`, `pi-kernel/.gitignore`
- **kind** new · **replay** never conflicts (no upstream counterpart)

---

## X · Deletions

The machine-readable list is `pi-kernel/deletions.txt`; `scripts/replay-deletions.sh`
re-applies it after `git merge upstream/main`. Each group below says what it was
and why nothing in a pi-only build can reach it.

### X1 — Muteki-owned native drivers (13,135 lines)

- **kind** delete · **replay** `replay-deletions.sh` (directory + module root)
- **paths**

  | file | lines |
  |---|---|
  | `agent_runtime/native_drivers.rs` | 2160 |
  | `agent_runtime/native_drivers/agy.rs` | 4105 |
  | `agent_runtime/native_drivers/agy_children.rs` | 1277 |
  | `agent_runtime/native_drivers/cursor_sdk.rs` | 2203 |
  | `agent_runtime/native_drivers/droid_events.rs` | 189 |
  | `agent_runtime/native_drivers/kimi.rs` | 1492 |
  | `agent_runtime/native_drivers/live_controls.rs` | 294 |
  | `agent_runtime/native_drivers/omp_events.rs` | 288 |
  | `agent_runtime/native_drivers/opencode.rs` | 697 |
  | `agent_runtime/native_drivers/opencode_session.rs` | 590 |

- **why** These are the "other agents' entry points" in their most literal form:
  per-engine transports that Muteki wrote itself, one dialect each. In a build
  whose descriptor table has one entry and whose only transport is
  `NativeTransport::Provider(ProviderKind::Pi)`, not one of them is reachable.
  Leaving them would mean every upstream merge has to be reconciled against a
  dialect this build cannot dispatch to.
- **what replaced them** `NativeTransport` is a single-variant enum
  (`Provider(ProviderKind)`); `pool::transport` resolves `pi.rpc` and refuses
  everything else with a typed error; `catalog::list` goes through
  `agent::list_models(ProviderKind::Pi, ..)`; the per-engine catalog parsers in
  `catalog.rs` now return `unsupported` for any parser name, because no
  descriptor in this build names one.

### X2 — `packages/cursor-sdk-worker` (1,486 lines)

- **kind** delete · **replay** `replay-deletions.sh`
- **why** A Node shim around the Cursor SDK, spawned by `native_drivers/cursor_sdk.rs`.
  With both gone, nothing references it. Removing it also removes the npm
  install step, the bundling step and the packaging copy from:
  `.github/workflows/build-packages.yml`, `scripts/build-steps.mjs`,
  `scripts/dev.mjs`, `scripts/package-web.mjs`, `scripts/package-macos.mjs`.
- **consequence for CI** a merged-back upstream copy fails at `npm --prefix
  packages/cursor-sdk-worker ci` only if the workflow edit is lost too; the
  script edits are part of the same commit.

### X3 — Engine-specific worker bootstrap assets (4 files)

- **kind** delete · **replay** `replay-deletions.sh`
- **paths** `docker/worker/offline_acp_bridge.py`,
  `docker/worker/omp_offline_config.yml`, `docker/worker/kimi_offline_agent.md`,
  `docker/worker/grok_offline_agent.md`
- **why** Each is copied into the worker image so one removed engine can boot
  without network. `docker/worker/engines.json`, `worker-common/engines.json`,
  `minimum_versions.json` and `Dockerfile` are edited in the same commit to
  describe one engine; `scripts/verify_worker_image.sh` no longer requires the
  files. The `Dockerfile` block that looked these names up in `engines.json`
  would raise `StopIteration` against the trimmed table, so it is removed too.

### X4 — Per-engine code paths inside surviving files

- **kind** edit · **replay** manual, small and local
- **what** `match` arms, tables and helper branches keyed on engine or adapter
  id, converted to the pi arm plus a default:

  | file | what collapsed |
  |---|---|
  | `agent_runtime/catalog.rs` | one catalog reader per engine → `agent::list_models(Pi)`; every named parser now answers `unsupported` |
  | `agent_runtime/pool.rs` | transport match to `Provider`; `provider_of` returns the single provider; `acp_agent_id` always `None` |
  | `agent_runtime/version_policy.rs` | `BASELINE_SPECS` → pi only (`baseline_version()` indexes by engine and would panic otherwise) |
  | `agent_runtime/host_login.rs` | dropped the Cursor-SDK auth-file read |
  | `host_import.rs` | per-engine import plans → one typed refusal (pi needs no host login) |
  | `native_operations.rs` | operation table → pi only; the OpenCode manual-compaction branch removed |
  | `composer.rs` | project skill roots → pi + `.agents/skills` |
  | `runtime_guardian.rs` | removed `owns_tcp_listener` / `verified_member` (only the AGY driver used them) |
  | `runs/container_exec.rs`, `docker/*/engines.json`, `docker/*/minimum_versions.json` | engine lists → pi only |

- **why one choke point where possible** `host_import::import` is the single
  entry for all three host-login import callers (two routes and one settings
  command). Refusing there means a stale frontend or a merged-back route cannot
  re-enter a removed engine's import path.

---

## N · Deliberate non-changes

### N1 — `vendor/upstream-tcode` is not pruned

- **file** `vendor/upstream-tcode/**` — **kind** untouched
- **why** `ProviderKind` is threaded through that project's `core` and `term`
  crates. Collapsing it to one variant means rewriting an exhaustive-match
  surface we do not own, in a vendored copy of a *third* upstream
  (`Tryanks/tcode`) that Muteki itself re-syncs. The reachability problem is
  already solved one layer up, at the descriptor table, where the engine list is
  actually produced. Pruning here would trade no user-visible behaviour for a
  permanent merge cost on an upstream that is not in scope.
- **consequence** `agent::pi` still ships next to `agent::claude` etc. Nothing
  can select the others: no descriptor, no adapter id, no binary resolution.

### N2 — Per-engine dead code that stays

Everything reachable was either deleted (X1–X3) or collapsed to the pi arm (X4).
What remains engine-shaped is deliberately left alone:

- `vendor/upstream-tcode` (see N1) — a third upstream, not ours to reshape.
- `descriptors.json` fields the pi adapter does not use (`legacy_aliases`,
  `scoped_model_catalog_probe`, …) — they are part of the published descriptor
  contract that the frontend and `runtime_api` read generically. Trimming the
  schema would be a frontend change for no behavioural gain.
- Frontend engine word lists (`apps/frontend/lib/workers.ts`, the logo map) —
  they are keyed lookups with a fallback; the data they index comes from the
  descriptor API, which now publishes one engine.

Unreachable code is acceptable; an inconsistent half-removal is not.
