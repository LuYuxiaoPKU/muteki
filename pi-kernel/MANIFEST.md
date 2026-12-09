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
- **required, not preferred** for the kernel engine a *missing or unrunnable*
  kernel runtime is now `runtime.kernel_missing` instead of a fall-through to
  `MUTEKI_PI_BIN`/`PATH`. A fall-through is invisible at runtime and is exactly
  how a deployment ends up driving the machine's own pi while claiming to be the
  kernel build. The two deliberate ways to run something else are
  `MUTEKI_PI_BIN` (named by the operator) and `MUTEKI_PI_KERNEL_OFF=1`.
- **replay** One function plus the head of `resolve()`/`resolve_with()`. Low
  conflict, easy to re-apply.

### K2 — Kernel assets (new files only)

- `pi-kernel/pi.lock.json`, `pi-kernel/README.md`, `pi-kernel/UPSTREAM.md`,
  `pi-kernel/MANIFEST.md`, `pi-kernel/deletions.txt`,
  `pi-kernel/scripts/*.sh`, `pi-kernel/compat/*`, `pi-kernel/.gitignore`
- **kind** new · **replay** never conflicts (no upstream counterpart)

### K3 — Pi is built from vendored source, not downloaded

- **files** `vendor/upstream-pi/`, `pi-kernel/build/package.json`,
  `pi-kernel/scripts/pi-vendor.sh`, `pi-kernel/scripts/pi-build.sh`,
  `pi-kernel/pi.lock.json` (`source` block)
- **kind** new · **replay** never conflicts (no upstream counterpart)
- **what** the kernel runtime is a build of the pinned Pi source
  (`vendor/upstream-pi`, pruned unmodified copy of tag `v1.8.0` at commit
  `867444a`), not the npm publication:
  - `pi-vendor.sh` materialises the tree from a clone at the pinned commit and
    records every file in `VENDOR.sha256`; `--check` is the integrity gate.
  - `pi-build.sh` copies the tree into `pi-home/build/<version>`, installs the
    pinned dependency tree with the harness in `pi-kernel/build/`, runs
    upstream's own per-package builds, and assembles a release whose layout
    matches an npm install (`node_modules/.bin/pi`), so the launcher, the compat
    probe and `PI_MANAGED_INSTALL_ROOT` handling are unchanged.
  - the release carries `BUILD_INFO.json` (commit, node, bundle hash) so the
    runtime can be traced back to a source commit.
- **why** "内置 pi 源码" and a reproducible runtime: the npm tarball is a
  different artifact from the tagged source, and the source build is what makes
  the runtime patchable and offline-installable.
- **not upstream-faithful on purpose** two build inputs are ours:
  `pi-kernel/build/package.json` (workspace list without `apps/` or `evals`) and
  the `pi-ai` provider data, which upstream generates from models.dev and
  `pi-build.sh` seeds from the same version's published `@earendil-works/pi-ai`.
  Both are recorded in `vendor/upstream-pi/VENDOR.md`.
- **fallbacks** `pi-sync.sh --registry <v>` (npm) and `--import <dir>` (offline
  copy of an existing managed release) still exist for a host without the vendor
  tree; the default is the source build.
- **gate** `pi-vendor.sh --check` + `pi-kernel/scripts/verify-single-engine.sh`.

### K4 — Every pi child gets a kernel-owned agent directory

- **files** `crates/server/src/agent_runtime/isolation.rs` *(new)*,
  `crates/server/src/agent_runtime/credentials.rs` (`system()`, key-only
  branch), `crates/server/src/native_chat.rs` (`instance_config`),
  `pi-kernel/scripts/pi-sync.sh` (launcher)
- **kind** new + edit
- **what** pi keeps everything user-level (`auth.json`, `settings.json`,
  `mcp.json`, `sessions/`, `skills/`, `themes/`, `tmp/extensions/`, its debug
  log) in `PI_CODING_AGENT_DIR`, and falls back to `~/.pi/agent` when it is
  unset. Every spawn now names a directory under `<state>/pi-agent/…`:
  - muteki-provider accounts keep their existing per-account, per-model profile
    under `<state>/runtime-credentials/…` (unchanged),
  - key-only accounts get `<state>/pi-agent/account-<id>`,
  - the `system:` (host login) credential gets `<state>/pi-agent/system`,
    **seeded** with the host's `auth.json`/`models.json` (copied, never shared:
    sharing the directory would share sessions, skills, extensions and logs),
  - a configuration with no agent directory at all gets `<state>/pi-agent/default`,
  - direct CLI use of `pi-home/bin/pi` gets `pi-home/agent`, plus
    `TMPDIR=pi-home/tmp` and `PI_SKIP_VERSION_CHECK=1` from the launcher.
- **why** "与机器上其他 pi 隔离": with the agent directory named, nothing under
  `$HOME/.pi` is read or written by this build, and the machine's own pi keeps
  its sessions and login untouched.
- **not isolated on purpose** `HOME` is left alone, because pi's bash tool must
  keep the user's git config and SSH setup; and `host_login::detect` still reads
  the host agent directory — that is the credential source, not our state.
- **escape hatch** none needed: naming `home` on a runtime instance still wins
  (it is applied after the credential environment).

### K5 — Release bundles carry the kernel Pi runtime

- **files** `scripts/kernel-pi.mjs` *(new)*, `scripts/package-web.mjs`,
  `scripts/package-macos.mjs`, `pi-kernel/scripts/pi-node.sh` *(new)*,
  `pi-kernel/scripts/pi-sync.sh` (launcher resolves a relative `node-path`)
- **kind** new + edit
- **what** both packaging paths copy `pi-kernel/pi-home` into the bundle
  (web: next to `bin/muteki-server`; macOS: at the app root, so the server's
  ancestor walk reaches it), with only the release `install/current-version`
  points at. The web bundle's `release.json` records the kernel version and
  size. When
  `pi-home/node-path` points inside `pi-home` the Node runtime travels too and
  the recorded path is rewritten to the relative form the launcher resolves
  against the kernel home; `pi-node.sh` is what provisions that runtime
  (`--use <dir>` or `--fetch`).
- **why** without this a release is a server that answers
  `runtime.kernel_missing` on every turn: the runtime used to be provisioned
  only in a source checkout. A missing `pi-home` now fails packaging instead of
  silently producing a bundle that cannot run (`MUTEKI_ALLOW_MISSING_KERNEL_PI=1`
  opts out for deliberately unprovisioned development builds).
- **container image** the Worker image builds the same vendored source in a
  `pi-source` stage (`docker/worker/Dockerfile`) and installs it at
  `/opt/pi-kernel/pi-home`, with `/usr/local/bin/pi` pointing at the launcher;
  `docker/worker/engines.json` now declares the version to satisfy rather than an
  npm package to install, and `scripts/stage_worker_pi_source.sh` puts the tree in
  the build context (which stays `docker/worker/`). `release-images.yml` runs the
  same staging step.

### K6 — The kernel agent has built-in retrieval over the project and its corpora

- **files** `pi-kernel/rag/knowledge-search.ts` *(new)*,
  `pi-kernel/rag/build-index.mjs` *(new)*, `pi-kernel/rag/install.sh` *(new)*,
  `pi-kernel/rag/prune-indexed.mjs` *(new)*,
  `pi-kernel/scripts/pi-build.sh` (copies `extras/rag` into the release),
  `pi-kernel/scripts/pi-sync.sh` (the launcher loads it and fills
  `PI_KERNEL_RAG_INDEXES`), `scripts/stage_worker_pi_source.sh` (stages it for
  the image build), `docker/worker/Dockerfile` (builds the corpus indexes in the
  `knowledge` and `ctf-kb` stages)
- **kind** new + edit
- **what** every release carries a pi extension under `extras/rag/` that
  registers one tool, `knowledge_search`, over one or more FTS5 indexes. The
  project index covers this checkout's own files (git-tracked plus
  untracked-but-not-ignored, so `.gitignore` decides what is never indexed);
  `install.sh --corpus label=dir[:skip,…]` registers further corpora, each its
  own index and each recorded in `rag/corpora.tsv`, so a later `install.sh`
  refreshes all of them. Results are merged round-robin by rank (bm25 is not
  comparable across indexes) and tagged with their corpus. Everything is built
  with the kernel's node — no service, no network, no dependency. The launcher
  passes `--extension <release>/extras/rag/knowledge-search.ts` to every run
  except `--version`/`--help`/`--export`/`--list-models`; explicit extension
  paths survive `--no-extensions`, so a restricted run keeps the retrieval tool
  and drops everything else.
- **why** the agent could always *reach* the project and never *rank* it. Making
  it built-in means no caller passes a flag and no configuration file exists: a
  fresh clone is `git clone` + `pi-kernel/rag/install.sh`, and the desktop and
  worker bundles inherit it because the extension travels inside the release.
  A multi-gigabyte corpus (a local CTF knowledge base) stays its own index, so
  the project index does not pay for it.
- **worker image** the `knowledge` stage builds the same FTS5 index over the
  fetched corpora (`/home/kali/knowledges`, `/home/kali/pocs`, nuclei templates)
  into `/home/kali/knowledge/index.sqlite`, labelled `worker`; `WORKER_KNOWLEDGE_INDEX=0`
  turns that off. The `ctf-kb` stage takes the host's CTF knowledge base as a
  named build context (`--build-context ctf-kb-src=<dir>`, default `~/ctf-kb`,
  `MUTEKI_CTF_KB` to relocate, `WORKER_CTF_KB=0` to skip), indexes it at the path
  it ships at (`/home/kali/ctf-kb`, label `ctf-kb`, `wordlists` excluded) and
  then **prunes the staged copy to what the index covers** with
  `rag/prune-indexed.mjs` — ~1.2 GB of readable files instead of the 6.2 GB
  corpus, because a wordlist or a binary the builder skipped can never be a hit.
  The image sets `PI_KERNEL_RAG_INDEXES` to both indexes.
- **off switch** `PI_KERNEL_RAG_OFF=1` (launcher) or `PI_KERNEL_RAG_AUTOBUILD=1`
  to let a container build an index for its own workspace. A missing index is
  never a failed turn: if every index is missing the tool says so, and when some
  are present the absent ones are only reported in `details.skipped` (the Worker
  image names the `ctf-kb` index even when it was built without the corpus).

### K7 — Kernel-owned skills ship with the release

- **files** `pi-kernel/skills/ctf-tools/**` *(new)*,
  `pi-kernel/skills/ctf-kb/**` *(new)*,
  `pi-kernel/skills/host-toolchain/**` *(new)*, `pi-kernel/scripts/pi-build.sh`
  (copies `pi-kernel/skills` to `extras/skills`), `pi-kernel/scripts/pi-sync.sh`
  (the launcher passes `--skill <release>/extras/skills/<name>` for every skill
  there)
- **kind** new + edit
- **what** a skill this build owns is a directory under `pi-kernel/skills/`,
  copied into the release and loaded by the launcher with an explicit `--skill`
  — which, like `--extension`, survives `--no-skills`. Three ship today:
  `ctf-tools` (the machine's offline CTF toolchain: pwn/web/rev/crypto/forensics
  entry points, activation, per-category playbooks), `ctf-kb` (how the local
  knowledge base is laid out, and which tree answers which question) and
  `host-toolchain` (`scripts/probe.py` — a stdlib-only probe that reports which
  described entry points actually resolve on this host, which are missing, and
  which are reachable from several roots; the Step publishes the result as one
  board Fact instead of rediscovering it every round).
- **why** the toolchain exists on the host and was invisible to the agent: pi's
  own discovery only looks at the agent directory and the workspace, and the
  kernel's agent directory is deliberately kernel-owned (`MANIFEST.md` K4). A
  release-carried skill makes it part of the runtime instead of a machine
  configuration.
- **host-bound** all three skills describe `/home/luyx/ctf-*`, so the launcher
  advertises each only when its directory exists (`PI_KERNEL_CTF_TOOLS` and
  `PI_KERNEL_CTF_KB` relocate them, `host-toolchain` follows `ctf-tools`,
  `PI_KERNEL_SKILLS_OFF=1` disables the whole
  set). The Worker image carries the files but neither host path; a corpus it
  does carry lives at `/home/kali/ctf-kb` and is reached through
  `knowledge_search` (K6), not through these skills.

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
  | `agent_runtime/catalog.rs` | one catalog reader per engine → `agent::list_models(Pi)`; the CLI-parser hooks (`parse_cli_output`, `catalog_stdin`) deleted once nothing called them |
  | `agent_runtime/pool.rs` | transport match to `Provider`; `provider_of` returns the single provider; `acp_agent_id` always `None` |
  | `agent_runtime/version_policy.rs` | `BASELINE_SPECS` → pi only (`baseline_version()` indexes by engine and would panic otherwise) |
  | `agent_runtime/access.rs` | the access-mode table over `ProviderKind`: the `Acp`/`Cursor` arms and the `omp.rpc_v2` adapter refusal are gone, so `honored()` is the approvals rule plus the engine's own published classifier (pi publishes none) |
  | `agent_runtime/version_check.rs` | npm source → `@earendil-works/pi-coding-agent` only; the Cursor date-version regexes, the `omp`/`grok` `update --check` probes, the Kimi release URL, the OpenCode major pin and `compare_for_engine` deleted with `installed_version`'s engine parameter |
  | `agent_runtime/host_login.rs` | detection → pi only; the keychain/token readers for claude/cursor/agy/devin, `container_tokens` and `login_root`'s other arms deleted |
  | `agent_runtime/credentials.rs` | the account projection is `pi_account_env`; the claude/codex/cursor/grok/opencode/droid/kimi env producers (`omp_account_env`, `account_profile`, `not_wired`) deleted |
  | `host_import.rs` | per-engine import plans → one typed refusal (pi needs no host login) |
  | `native_operations.rs` | operation table → pi only; the OpenCode manual-compaction branch removed |
  | `composer.rs` | project skill roots → pi + `.agents/skills` |
  | `runtime_guardian.rs` | removed `owns_tcp_listener` / `verified_member` (only the AGY driver used them) |
  | `runs/container_exec.rs` | credential projection is the pi account branch; the system-login branch keeps only `PI_CODING_AGENT_DIR`; the `else` branch keeps only `OPENAI_API_KEY`/`OPENAI_BASE_URL`; ~300 lines of per-engine `build_engine_invocation` argv, the `.claude.json` onboarding preseed, `run_container_codex_bundled_catalog`, `run_container_cli_catalog` and `container_catalog_stdout` deleted; `project_provider_urls` now reads only `.pi/agent/models.json` |
  | `runs/readiness.rs` | the Kimi argv branch deleted; the probe always builds the descriptor's CLI argv |
  | `native_credentials.rs` | `refresh_container` answers 501 for anything but pi, so its claude/codex catalog branches and the `claude`/`codex` discovery sources are gone; `container_binary` is `pi` |
  | `compat.rs` | `supports_keyless_custom_endpoint` → `""`, `api`, `pi` |
  | `capability_gateway.rs` | the OMP composite-schema description branch removed; `format_catalog_tool` no longer takes an engine; the `droid` result-decoration flag dropped |
  | `chat_computer.rs` | `decorate_droid_result`, `delivery_size` and `DROID_DELIVERY_BYTES` deleted with the flag that gated them |
  | `model_settings_api.rs`, `model_settings_api/draft_native_catalog.rs` | the codex/cursor scope refusal, the Claude reference-catalog draft and `refresh_cli`/`local_cli`/`container_cli` deleted; an unsaved draft is always the pi probe |
  | `runner.rs` | the `/v1/catalog/codex-bundled` route deleted with the function it called |
  | `cmd/runtime-agent/` | `kimi_usage.go` deleted and its two call sites in `worker.go` removed (verified with `go build ./...` and `go test ./...`) |
  | `docker/*/engines.json`, `docker/*/minimum_versions.json`, `docker/worker/Dockerfile` | engine lists → pi only; the npm `--allow-scripts` allowlist keeps only the packages still installed |
  | `apps/frontend/components/AgentExtensionsSettings.tsx` | extension compatibility engine picker → pi only, default engine `pi` |
  | `apps/frontend/components/worker-settings/AgentVersionSupportSection.tsx` | placeholder version rows → pi only |
  | `apps/frontend/components/UsageDashboard.tsx`, `apps/frontend/lib/providerUsage.ts` | usage engine list and "no usage limit" list → pi only |
  | `apps/frontend/components/settings/agents/AgentsSettings.tsx` | logo fallback engine `codex` → `pi` |
  | `quota.rs` | the per-engine subscription-quota probes (codex/claude/grok/opencode/cursor, ~620 lines) deleted; `SUPPORTED` is empty, `probe()` answers `provider_not_supported`, and the Cursor settings/account routes went with X5. The cache, pooling and `legacy_entry` shapes stay — they are the usage API's contract, not an engine's |
  | `runs/usage.rs` | the droid event drops, the `claude` reported-cost nulling, the per-engine `input_includes_cache` / `cost_kind` rules and `estimated`'s engine parameter collapsed to what `pi` reported |
  | `runs/worker_cli_checkpoint.rs` | the argv-recovery and `--resume` tables (claude/codex/cursor/grok/kimi/omp/opencode/droid) deleted: pi reports its own session id, and its CLI has no checkpoint-resume flag, so `resume` is a typed refusal |
  | `runs/pentest/worker.rs`, `runs/ctf/worker.rs` | the per-engine role-contract file (`CLAUDE.md`/`AGENTS.md`), the OMP `--system-prompt`, and the pi-vs-others `MUTEKI_PI_*` env `match` collapsed to the pi arm; pi receives the contract through `MUTEKI_PI_SYSTEM_PROMPT` / `instructions` only. `stage_workspace` no longer takes an engine |
  | `runtime_api.rs` | adapter-option schemas and env/arg splicing (`codex.app_server`, `claude.sdk`, `grok.acp`, `omp.rpc*`, `kimi.local_server`, `opencode.server`) reduced to `pi.rpc`'s `session_dir`; `codex_plan_supported`, `transport_env` and the codex plan-mode probe deleted |
  | `native_chat.rs` | the codex `serviceTier` command, the codex-only native fork capability row, the openai-bundled plugin disabling, the `droid`/`devin`/`claude`/`codex` background-stop arms, the grok model-verification filter and the codex quota-hold trigger deleted; `host_instructions` lost its claude variant and its engine parameter; `default_acp_effort` deleted |
  | `operations_api/settings_dispatch.rs` | credential-file import accepts `api_key` only; the `codex_auth_json` branch is gone |
  | `plugins/mod.rs` | the Cursor `cli-config.json` fingerprint (with `CURSOR_RUNTIME_FIELDS`) deleted; every config file is fingerprinted by size/mtime |
  | `browser.rs`, `composer.rs` | the claude-only ToolSearch wording and the `codex.app_server` operation filter deleted |
  | `docker/worker/capabilities.py`, `docker/worker-common/capabilities.py` | `version_key` lost its Cursor date-version branch and its engine parameter |
  | `apps/frontend/components/usage/UsageLimitsView.tsx`, `components/conversation/ConversationModelPicker.tsx`, `components/conversation/ConversationShell.tsx`, `components/worker-roster/model.ts` | the cursor/opencode limit rows, the devin billing section, and the `codex`/`omp`/`claude` fallback engine labels removed or retargeted to `pi` |
  | `crates/server/src/capability_catalog_source.json` | the `usage_settings` / `cursor` sections, `include_cursor`, `tz` and the `update_usage_settings` action removed from the two usage operations |

- **why one choke point where possible** `host_import::import` is the single
  entry for all three host-login import callers (two routes and one settings
  command). Refusing there means a stale frontend or a merged-back route cannot
  re-enter a removed engine's import path.
- **the line that decides** a `match` over a value the descriptor table can only
  produce as `pi` is a removed engine's code and goes. A lookup keyed on a value
  that arrives from *stored data* — a run row, a credential row, a recorded
  catalog — stays, because the data outlives the engine that wrote it
  (see N2).

### X5 — Cursor subscription-usage surfaces

- **kind** delete · **replay** `replay-deletions.sh`
- **paths** `crates/server/src/quota/cursor_account.rs`,
  `apps/frontend/lib/cursorAccountUsage.ts`,
  `apps/frontend/components/settings/UsageProviderSettings.tsx`
- **why** The Cursor account-usage client read the host's Cursor login out of
  the macOS Keychain and rendered its monthly windows; the settings endpoint and
  the settings card existed only to gate that read. None of it can describe the
  kernel engine, which publishes no subscription-quota endpoint. `/api/usage/limits`,
  `/api/usage/quota` and the refresh command stay and answer a typed
  `provider_not_supported` per account, so a caller still gets its account named
  instead of a 404; Cost and Tokens keep coming from `usage_history`.
- **replay** after the paths are re-removed, the module declaration, the two
  routes, the `workbench.usage_quota.get` / `workbench.quota.refresh` sections
  and the `update_usage_settings` control requirement have to come back out with
  it — a restored file whose parent module and routes are gone fails to build,
  which is the signal.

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

### N2 — Engine names that stay, and why

Everything reachable was either deleted (X1–X3) or collapsed to the pi arm (X4).
What is still shaped by another engine's name falls into four groups. Each is a
lookup over data that outlives the engine, not a branch over a value this build
can still produce.

- **Stored data.** `usage_history.rs` and `pricing_read.rs` price and total rows
  a previous build wrote; `runs/usage.rs` prunes them. `native_credentials.rs`'s
  `row["engine"] == "grok"` asks a *recorded* catalog if it predates the current
  metadata version. `runtime_api.rs`'s legacy adapter aliases (`claude_code`,
  `oh_my_pi`, `kimi-code`, …) read runtime rows saved by an older build.
  `compat.rs`'s `codex_auth_json` field and `model_settings_api`'s guard on it
  do the same for credential rows. Deleting these would not remove an engine;
  it would corrupt or hide a user's existing history.
- **Package and model names.** `plugins/inspect.rs` maps the npm package
  `@oh-my-pi/pi-coding-agent` to `omp` when inspecting an installed extension,
  and `piModelRecommendations.ts` matches *model* ids users may point pi at.
  Neither is an engine id this build dispatches to.
- **Display.** Engine name and logo maps (`lib/workers.ts`, `EngineLogo.tsx`,
  `ENGINE_DISPLAY`) are keyed lookups with a fallback, so a historical run still
  renders its engine name. The canned demo in `lib/ctfDemoRun.ts` narrates a
  multi-engine swarm; it replays recorded events and starts nothing.
- **Provisioning.** `cmd/runtime-agent/worker.go` pre-creates `~/.codex` and
  `~/.claude` alongside `~/.local` in the worker home. `mkdir -p` costs nothing
  and guards an engine that is no longer there.
- **Stored thread and run state.** `quota_resume.rs` still schedules a resume for
  a thread that carries a stored `quota_hold` (nothing creates a new hold now
  that the limits-driven trigger is gone), and the native-fork plumbing
  (`chat.rs`, `native_chat.rs`, `chat/run_side.rs`) still reads a stored
  `native_fork` document field. Both are reads of state an older build wrote.
  `agentVersionPolicy.ts`'s Cursor date comparison is the same shape: it compares
  the version a stored worker/runtime row reports.
- **Validation over a stored field.** `compat.rs` still validates
  `codex_auth_json` when a credential row carries one; the field outlives the
  engine, so the check stays even though no request can set it any more.

`vendor/upstream-tcode` is the one large non-change (N1): a third upstream whose
`ProviderKind` we do not own. `provider_history_import.rs` is the other (N3): it
imports old session *files*, running nothing.

Unreachable code that a merge can collide with is not free; the rule is that it
has to earn its place. Data-compatibility and display code does. A branch over an
engine id this build cannot produce does not.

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
