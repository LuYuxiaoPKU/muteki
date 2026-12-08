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
- **kind** edit · ten of the eleven descriptors removed, `pi` kept verbatim
- **why** Every engine-facing surface in Muteki is generated from this table:
  the chat picker, the settings list, the setup wizard, the runtime API and the
  credential catalog. Removing them here removes them everywhere at once, with
  no per-surface code to maintain.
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
  hand-merging; `git show <this-commit>:crates/server/src/agent_runtime/descriptors.rs`
  is the copy to re-apply from.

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

### D3 — `README.md` / `README_CN.md` declare the pi-only scope

- **file** `README.md`, `README_CN.md`
- **kind** edit
- **what** the `engines-9_CLIs` badge becomes `engines-pi_only`, and a short
  blockquote states which engines were removed and where the merge runbooks
  live. The upstream marketing paragraph is kept, attributed to Muteki itself.
- **why** A build that can start one engine must not advertise nine. The badge
  and the paragraph are the first thing a reader sees.
- **replay** Two contiguous hunks; conflicts only if upstream rewrites the
  intro copy.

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
  | `runs/container_exec.rs`, `docker/*/engines.json`, `docker/*/minimum_versions.json`, `docker/worker/Dockerfile` | engine lists → pi only; the npm `--allow-scripts` allowlist keeps only the packages still installed |
  | `apps/frontend/components/AgentExtensionsSettings.tsx` | extension compatibility engine picker → pi only, default engine `pi` |
  | `apps/frontend/components/worker-settings/AgentVersionSupportSection.tsx` | placeholder version rows → pi only |
  | `apps/frontend/components/UsageDashboard.tsx`, `apps/frontend/lib/providerUsage.ts` | usage engine list and "no usage limit" list → pi only |
  | `apps/frontend/components/settings/agents/AgentsSettings.tsx` | logo fallback engine `codex` → `pi` |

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
- Display-only engine name/logo maps (`apps/frontend/lib/workers.ts`,
  `apps/frontend/components/EngineLogo.tsx`, `ENGINE_DISPLAY` maps, model-name
  matching in `piModelRecommendations.ts`) — keyed lookups with a fallback. The
  data they index comes from the descriptor API or from *model* names (which
  users may point pi at), not from engine ids. Keeping them means historical
  runs and foreign model names still render.
- `agent_runtime/access.rs` — the access-mode table over `ProviderKind`. It is a
  policy function over a value the descriptor table can no longer produce, and
  pruning it would *increase* upward-merge cost on the exact file upstream edits
  most for engine work. Documented dead code beats a permanent conflict.
- `agent_runtime/version_check.rs`, `host_login.rs`,
  `model_settings_api/draft_native_catalog.rs`, `capabilities.py` — per-engine
  arms behind a match on the engine name. Each has a working `pi` arm; the rest
  are unreachable.

- `cmd/runtime-agent/kimi_usage.go` — a 70-line Go reader for one removed
  engine's usage output. It activates only when the worker's `argv[0]` basename
  is `kimi`, which no descriptor can now produce. Left in place because there is
  no Go toolchain in this environment: a three-site deletion could not be
  compiled, and an unverified edit to the worker binary is worse than a dead
  file. Deleting it is a two-line change to `worker.go` plus the file itself
  whenever a Go toolchain is at hand.
- Canned demo fixtures (`apps/frontend/lib/ctfDemoRun.ts`) still narrate a
  multi-engine swarm. They replay recorded events and start nothing; rewriting
  the narrative would change a marketing demo, not behaviour.

Unreachable code is acceptable; an inconsistent half-removal is not.

### N3 — Passive history import (`provider_history_import.rs`) stays

- **file** `crates/server/src/provider_history_import.rs`, `apps/frontend`'s
  `ConversationImportModal`
- **why** It parses Claude Code and Codex session *files* and writes the text
  into Muteki's own thread store. No engine is run, no binary is resolved, no
  credential is used — its own header says so. Deleting it would remove a
  migration aid for users moving their old chats in, which is a product
  regression unrelated to "which engines can run". It is listed here so the
  decision is visible rather than accidental.
- **what would change this** if the product should not contain any other
  agent's data format at all, this module and its two routes are the whole
  surface: delete the module, drop its router, and remove
  `ConversationImportModal`.
