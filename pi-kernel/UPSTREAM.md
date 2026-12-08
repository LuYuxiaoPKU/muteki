# Upstream sync runbooks

This build has **two upstreams**. They are independent, and each has a scripted
path so a sync is a sequence of commands plus one red/green signal — not a
hand-merge of a large diff.

| Upstream | What arrives | Where it lands |
|---|---|---|
| `FishCodeTech/muteki` (via `LuYuxiaoPKU/muteki`) | the whole control plane | `git merge upstream/main` |
| `@earendil-works/pi-coding-agent` | the engine runtime | `pi-kernel/pi.lock.json` + `vendor/upstream-pi` (`scripts/pi-vendor.sh`, `scripts/pi-build.sh`) |

---

## 1. Muteki upstream

```
origin    https://github.com/LuYuxiaoPKU/muteki.git   # our fork
upstream  https://github.com/FishCodeTech/muteki.git   # the source project
```

### Routine sync

```bash
git fetch upstream
git checkout pi-kernel
git merge upstream/main
```

`git rerere` is enabled in this checkout, so a conflict that was resolved once
is replayed automatically on the next merge.

### The conflict surface

The surface has three tiers, and only the third needs reading during a merge.

**Tier 1 — deletions (no hand-merge).** Everything this build removes is listed
in `pi-kernel/deletions.txt` and re-applied by `scripts/replay-deletions.sh`. A
modify/delete conflict on a removed path is resolved by the script, not by hand.

**Tier 2 — the gate (small, deliberate, always the same files).**

| File | Change | Recorded in |
|---|---|---|
| `crates/server/src/agent_runtime/descriptors.json` | one descriptor (pi) | `MANIFEST.md` D1 |
| `crates/server/src/agent_runtime/descriptors.rs` | `native()`/`binary()` collapsed to pi, guard tests | `MANIFEST.md` D2, G1 |
| `crates/server/src/agent_runtime/binaries.rs` | kernel `pi-home` resolved first | `MANIFEST.md` K1 |
| `pi-kernel/*` | new files only, no upstream counterpart | `MANIFEST.md` K2 |

**Tier 3 — "collapse to the pi arm" edits.** Upstream files that carry one code
path per engine. Each edit keeps the `pi` arm and deletes the rest, so the diff
per file is a few contiguous blocks rather than a rewrite. They are enumerated in
`MANIFEST.md` X4 — the server, worker and frontend files below — with the rule that
decides each one: a `match` over a value the descriptor table can only produce as
`pi` goes, a lookup keyed on stored data stays (X4, N2).

`MANIFEST.md` is the authority for all three tiers. If a merge lands a
divergence that is not recorded there, record it in the same commit — an
undocumented divergence is the one thing that makes the next sync expensive.

### After the merge, always

```bash
pi-kernel/scripts/replay-deletions.sh          # re-apply the pi-only deletions
pi-kernel/scripts/verify-single-engine.sh      # is the tree still pi-only?
RUSTC_WRAPPER= cargo test -p muteki-server --lib        # the whole suite
pi-kernel/compat/probe.sh                      # does Pi still speak the wire contract?
pi-kernel/compat/e2e.py                        # does the server still drive pi?
(cd cmd/runtime-agent && go build ./... && go test ./...)  # the worker binary
```

The Go line matters because `cmd/runtime-agent` is the one non-Rust component we
edit (X4: the kimi usage reader is gone); it is stdlib-only, so it builds
offline once a toolchain at the `go.mod` version is on `PATH`.

`e2e.py` is the slowest and the most conclusive of the four: it starts the
server, registers the kernel runtime, opens a thread on `pi.rpc`, and waits for
a model reply to come back through the adapter. It needs the local test endpoint
(`pi-kernel/.env.local.json`) and a built server binary.

`verify-single-engine.sh` and the `the_catalog_declares_exactly_one_engine`
test are the two lights that must be green. `verify-single-engine.sh` checks
invariants rather than file names — one engine, the `pi.rpc`/`cli.pi` adapter
pair, every deleted path still absent, kernel resolution present — so the
stored-data engine names that stay (see `MANIFEST.md` N2) do not trip it.

If the merge reintroduced an engine: `replay-deletions.sh`, then
`git checkout --theirs` of `descriptors.json` and `descriptors.rs`, then the
suite. A merge that only drifted a tier-3 file usually needs one arm restored
from `MANIFEST.md` X4 and nothing else.

### Deliberate non-divergence

`vendor/upstream-tcode` is **not** pruned. It is a vendored copy of a third-party
project (`Tryanks/tcode`) whose `ProviderKind` is threaded through its `core`
and `term` crates; mutating it would trade a small compile-time tidiness for a
permanent merge cost on a third upstream we did not sign up for. Reachability is
instead closed at the descriptor layer. See `MANIFEST.md` N1.

---

## 2. Pi upstream

`pi-kernel/pi.lock.json` is the single source of truth for the Pi version, and
it pins two things:

| pin | field | what it drives |
|---|---|---|
| source commit | `source.tag` / `source.commit` | `vendor/upstream-pi`, what the kernel is **built from** (`pi-build.sh`) |
| npm release | `version` / `resolved` | the fallback install (`pi-sync.sh --registry <v>`) |

The source pin is the authoritative one. `vendor/upstream-pi` is a pruned,
unmodified copy of that commit; `vendor/upstream-pi/VENDOR.sha256` is what makes
"unmodified" checkable (`pi-vendor.sh --check`).

### Bumping Pi

```bash
# 1. Move the pin, then re-vendor and rebuild.
$EDITOR pi-kernel/pi.lock.json          # version + source.tag + source.commit
pi-kernel/scripts/pi-vendor.sh          # clone the tag, prune, write VENDOR.sha256
pi-kernel/scripts/pi-build.sh           # npm ci + upstream builds -> pi-home release

# 2. The gate.
pi-kernel/compat/probe.sh
pi-kernel/compat/smoke.sh            # one turn, both `-p` and `--rpc`
pi-kernel/compat/e2e.py              # the same turn through the server
```

- **Exit 0** — the pinned surface is intact. Commit `pi.lock.json`,
  `vendor/upstream-pi/`, `pi-kernel/build/package-lock.json` (first build after a
  dependency change regenerates it) and `compat/VERSIONS.md`.
- **Exit 1** — protocol drift. Do **not** bump the lock. Record which checks
  failed in `compat/VERSIONS.md`, look at `vendor/upstream-tcode/crates/agent/src/pi.rs`
  for the code that consumes the drifted field, and either patch the adapter or
  hold the version. A held version is a valid outcome; a silently drifted one is
  not.
- **Exit 2** — pi could not be run at all (no runtime / bad provision). Fix
  provisioning before reading anything into the result.

`pi-build.sh` needs network exactly once per dependency change: the `npm ci`
that fetches the pinned tree. Everything else — TypeScript, esbuild, the bundle
— runs offline, and `pi-ai`'s provider data is seeded from the published package
instead of models.dev.

### Rolling back

```bash
pi-kernel/scripts/pi-sync.sh --use <previous-version>   # the launcher switches atomically
```

`pi-home/install/releases/<version>` keeps every provisioned version side by
side; `install/current-version` is the switch. A release built from source and
one imported from the registry are interchangeable from the launcher's point of
view; `BUILD_INFO.json` in each release says which it is.

### Isolation from the machine's own pi

The kernel runtime is not only *resolved* first (K1), it is the only automatic
source: a missing runtime is `runtime.kernel_missing`, not a PATH fallback. So
"which pi is this build running" has one answer unless an operator says
otherwise (`MUTEKI_PI_BIN`, `MUTEKI_PI_KERNEL_OFF=1`).

Its directories are equally closed (K4): every pi child gets
`PI_CODING_AGENT_DIR` under the service's state dir — `auth.json`,
`settings.json`, `mcp.json`, `sessions/`, `skills/`, `themes/`, `tmp/` and the
debug log all live there — and `pi-home/bin/pi` defaults to `pi-home/agent`,
`pi-home/tmp` for anything run by hand. The `system:` credential is the one
place host state crosses the boundary, and it crosses as a **copy** of
`auth.json`/`models.json`, so the machine's pi keeps its sessions and login.


### What the probe protects

`pi.lock.json` lists the RPC commands, events and `get_state` fields the adapter
consumes. The probe asserts they still exist on a live `pi --mode rpc` child.
That is the specific class of breakage a version bump causes, and it is checked
before the version reaches a user's session.

---

## 3. Why this is cheaper than the alternative

Without this structure, "accept upstream updates" means: re-diff a 3000-line
descriptor table, hand-remove ten engines again, and find out that Pi changed a
field only when a session breaks mid-turn.

With it: `git merge` into a four-file conflict surface, one replay script, one
verification script, and a probe that turns a Pi bump into a pass/fail instead of
a regression hunt.
