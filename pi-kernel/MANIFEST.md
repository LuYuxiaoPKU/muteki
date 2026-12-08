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

See `pi-kernel/deletions.txt` (the machine-readable list consumed by
`scripts/replay-deletions.sh`) and the notes below.

*(This section is filled in as each deletion lands; the list file is the
authority.)*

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

### N2 — Per-engine dead code in `agent_runtime/native_drivers`

See the X section. Where a driver module could not be removed without rewriting
an unrelated subsystem, it stays and is marked *gated* rather than *deleted*.
Unreachable code is acceptable; an inconsistent half-removal is not.
