# Upstream sync runbooks

This build has **two upstreams**. They are independent, and each has a scripted
path so a sync is a sequence of commands plus one red/green signal — not a
hand-merge of a large diff.

| Upstream | What arrives | Where it lands |
|---|---|---|
| `FishCodeTech/muteki` (via `LuYuxiaoPKU/muteki`) | the whole control plane | `git merge upstream/main` |
| `@earendil-works/pi-coding-agent` | the engine runtime | `pi-kernel/pi.lock.json` + `scripts/pi-sync.sh` |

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

`git rerere` is enabled in this checkout, so conflicts in the four known files
are resolved once and replayed automatically afterwards.

### The four conflict files (and nothing else)

Every intentional change to an upstream file lives in one of these, which is why
the surface stays small:

| File | Change | Recorded in |
|---|---|---|
| `crates/server/src/agent_runtime/descriptors.json` | one descriptor (pi) | `MANIFEST.md` D1 |
| `crates/server/src/agent_runtime/descriptors.rs` | `native()`/`binary()` collapsed to pi, guard tests | `MANIFEST.md` D2, G1 |
| `crates/server/src/agent_runtime/binaries.rs` | kernel `pi-home` resolved first | `MANIFEST.md` K1 |
| `pi-kernel/*` | new files only, no upstream counterpart | — |

If a merge touches any **other** file in `crates/server/src/agent_runtime/`,
`runs/` or `settings_metadata.rs`, that is a new divergence: record it in
`MANIFEST.md` in the same commit.

### After the merge, always

```bash
pi-kernel/scripts/replay-deletions.sh          # re-apply the pi-only deletions
pi-kernel/scripts/verify-single-engine.sh      # is the tree still pi-only?
cargo test -p muteki-server agent_runtime::descriptors   # the G1 tripwire
```

`verify-single-engine.sh` and the `the_catalog_declares_exactly_one_engine`
test are the two lights that must be green. If the merge reintroduced another
engine, `replay-deletions.sh` + a `git checkout --theirs` of
`descriptors.json` fixes it, and the test proves it.

### Deliberate non-divergence

`vendor/upstream-tcode` is **not** pruned. It is a vendored copy of a third-party
project (`Tryanks/tcode`) whose `ProviderKind` is threaded through its `core`
and `term` crates; mutating it would trade a small compile-time tidiness for a
permanent merge cost on a third upstream we did not sign up for. Reachability is
instead closed at the descriptor layer. See `MANIFEST.md` N1.

---

## 2. Pi upstream

`pi-kernel/pi.lock.json` is the single source of truth for the Pi version.

### Bumping Pi

```bash
# 1. Try the new version in the kernel home.
pi-kernel/scripts/pi-sync.sh 1.8.0

# 2. The gate.
pi-kernel/compat/probe.sh
```

- **Exit 0** — the pinned surface is intact. Edit `version` and `resolved` in
  `pi.lock.json`, commit `pi.lock.json` + `compat/VERSIONS.md`.
- **Exit 1** — protocol drift. Do **not** bump the lock. Record which checks
  failed in `compat/VERSIONS.md`, look at `vendor/upstream-tcode/crates/agent/src/pi.rs`
  for the code that consumes the drifted field, and either patch the adapter or
  hold the version. A held version is a valid outcome; a silently drifted one is
  not.
- **Exit 2** — pi could not be run at all (no runtime / bad provision). Fix
  provisioning before reading anything into the result.

### Rolling back

```bash
pi-kernel/scripts/pi-sync.sh 1.7.0      # the launcher switches atomically
```

`pi-home/install/releases/<version>` keeps every provisioned version side by
side; `install/current-version` is the switch.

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
