#!/bin/sh
# Verify this checkout really is pi-only.
#
# Run after every `git merge upstream/main` (see pi-kernel/UPSTREAM.md): it is
# the red light that catches an upstream merge quietly reintroducing another
# engine, or re-adding a path this build deleted.
#
# It checks design invariants, not code shape: engine names that survive as
# stored-data or display lookups (see MANIFEST N2) are intentional and pass.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/../.." && pwd)
desc=$repo/crates/server/src/agent_runtime/descriptors.json
list=$here/../deletions.txt

fail=0
ok() { printf '  ok   %s\n' "$*"; }
bad() { printf '  FAIL %s\n' "$*"; fail=1; }

printf 'pi-only verification\n'

[ -f "$desc" ] || { printf 'missing %s\n' "$desc" >&2; exit 1; }

# 1. The descriptor table declares exactly one engine, and its adapters are the
#    kernel ones. Parsed structurally so a guidance string mentioning another
#    engine's name does not trip the check.
python3 - "$desc" <<'PY' || fail=1
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
problems = []
engines = [item["identity"]["engine"] for item in data]
if engines != ["pi"]:
    problems.append(f"engines are {engines}, expected ['pi']")
adapters, aliases = [], []
for item in data:
    for adapter in item["adapters"]:
        adapters.append(adapter["adapter_id"])
        aliases.extend(adapter.get("legacy_aliases") or [])
if sorted(adapters) != ["cli.pi", "pi.rpc"]:
    problems.append(f"adapters are {sorted(adapters)}, expected ['cli.pi', 'pi.rpc']")
if aliases:
    problems.append(f"legacy aliases are declared: {aliases}")
for item in data:
    ident = item["identity"]
    if ident["default_adapter_id"] != "pi.rpc":
        problems.append(f"default adapter is {ident['default_adapter_id']}")
    if ident["cli_adapter_id"] != "cli.pi":
        problems.append(f"cli adapter is {ident['cli_adapter_id']}")
if problems:
    for problem in problems:
        print(f"  FAIL descriptors: {problem}")
    sys.exit(1)
print("  ok   exactly one engine (pi) with the pi.rpc / cli.pi adapters")
PY

# 2. Every path this build deleted is still gone. `deletions.txt` is the
#    authority; replay-deletions.sh re-applies it after a merge.
if [ -f "$list" ]; then
  present=$(sh "$here/replay-deletions.sh" --check || true)
  if printf '%s' "$present" | grep -q '^present: '; then
    printf '%s\n' "$present" | sed 's/^/  /'
    bad "deleted paths came back (run replay-deletions.sh)"
  else
    ok "every path in deletions.txt is absent"
  fi
else
  bad "missing $list"
fi

# 3. Integration points at the kernel runtime, not at whatever pi is installed.
if grep -q 'fn kernel_pi' "$repo/crates/server/src/agent_runtime/binaries.rs" 2>/dev/null \
  && grep -q 'MUTEKI_PI_KERNEL_HOME' "$repo/crates/server/src/agent_runtime/binaries.rs" 2>/dev/null; then
  ok "binary resolution prefers the kernel pi-home"
else
  bad "kernel pi resolution is missing from agent_runtime/binaries.rs"
fi

# 3b. ...and has no quiet fallback to a foreign pi when the kernel runtime is
#     absent: a missing runtime must be an error, not a PATH lookup.
if grep -q 'runtime.kernel_missing' "$repo/crates/server/src/agent_runtime/binaries.rs" 2>/dev/null \
  && grep -q 'fn kernel_off' "$repo/crates/server/src/agent_runtime/binaries.rs" 2>/dev/null; then
  ok "kernel pi is required (foreign pi only via MUTEKI_PI_BIN / MUTEKI_PI_KERNEL_OFF)"
else
  bad "binaries.rs would fall back to a foreign pi for the kernel engine"
fi

# 3c. Every pi child is given an agent directory under the state dir, so nothing
#     under ~/.pi is read or written.
if [ -f "$repo/crates/server/src/agent_runtime/isolation.rs" ] \
  && grep -q 'PI_CODING_AGENT_DIR' "$repo/crates/server/src/agent_runtime/isolation.rs" 2>/dev/null \
  && grep -q 'isolation::agent_home' "$repo/crates/server/src/native_chat.rs" 2>/dev/null; then
  ok "pi agent directories are kernel-owned (agent_runtime/isolation.rs)"
else
  bad "pi agent-directory isolation is missing"
fi

# 4. The transport enum cannot dispatch to a driver that no longer exists.
if grep -q 'pub const KERNEL_ENGINE: &str = "pi"' "$repo/crates/server/src/agent_runtime/descriptors.rs" 2>/dev/null \
  && grep -q 'pub const KERNEL_ADAPTER: &str = "pi.rpc"' "$repo/crates/server/src/agent_runtime/descriptors.rs" 2>/dev/null; then
  ok "descriptor layer pins the kernel engine and adapter"
else
  bad "KERNEL_ENGINE / KERNEL_ADAPTER are missing from agent_runtime/descriptors.rs"
fi

# 5. The kernel assets are in place.
for file in pi-kernel/pi.lock.json pi-kernel/compat/probe.py pi-kernel/scripts/pi-sync.sh pi-kernel/scripts/pi-build.sh pi-kernel/scripts/kb-capture.py pi-kernel/build/package.json pi-kernel/deletions.txt pi-kernel/rag/knowledge-search.ts pi-kernel/rag/build-index.mjs pi-kernel/rag/prune-indexed.mjs pi-kernel/rag/install.sh pi-kernel/rag/corpora.defaults.tsv pi-kernel/kb/_README.md pi-kernel/kb/_template.md pi-kernel/skills/ctf-tools/SKILL.md pi-kernel/skills/ctf-kb/SKILL.md pi-kernel/skills/host-toolchain/SKILL.md pi-kernel/skills/host-toolchain/scripts/probe.py; do
  [ -e "$repo/$file" ] || bad "missing kernel asset: $file"
done
[ -f "$list" ] && ok "kernel assets present"

# 5b. The built-in retrieval and the kernel skills are wired by the launcher, not by a caller.
if grep -q 'pi_rag_ext=' "$repo/pi-kernel/scripts/pi-sync.sh" 2>/dev/null \
  && grep -q 'stage/extras/rag' "$repo/pi-kernel/scripts/pi-build.sh" 2>/dev/null \
  && grep -q 'pi_skills=' "$repo/pi-kernel/scripts/pi-sync.sh" 2>/dev/null \
  && grep -q 'stage/extras/skills' "$repo/pi-kernel/scripts/pi-build.sh" 2>/dev/null; then
  ok "retrieval and kernel skills ship in the release and load from the launcher"
else
  bad "the knowledge extension or the kernel skills are not wired into the release/launcher"
fi

# 5c. The Worker image gets the CTF knowledge base as a named build context (it
#     is too large to copy into one), indexes it, and can prune it to the indexed
#     files when image size matters more than carrying the raw material.
if grep -q 'ctf-kb-src' "$repo/docker/worker/Dockerfile" 2>/dev/null \
  && grep -q 'prune-indexed.mjs' "$repo/docker/worker/Dockerfile" 2>/dev/null \
  && grep -q 'ctf-kb-src=' "$repo/docker/worker/build.sh" 2>/dev/null \
  && grep -q 'ctf-kb-src=' "$repo/.github/workflows/release-images.yml" 2>/dev/null; then
  ok "the Worker image indexes the CTF knowledge base from a build context (pruning available)"
else
  bad "the Worker image's ctf-kb stage is not wired through the Dockerfile, build.sh and CI"
fi

# 5d. The project's own CTF notes are a corpus of their own: registered for the
#     host by corpora.defaults.tsv, staged into the image context, indexed there.
if grep -q 'project-kb' "$repo/pi-kernel/rag/corpora.defaults.tsv" 2>/dev/null \
  && grep -q 'corpora.defaults.tsv' "$repo/pi-kernel/rag/install.sh" 2>/dev/null \
  && grep -q 'pi-kernel/kb' "$repo/scripts/stage_worker_pi_source.sh" 2>/dev/null \
  && grep -q 'AS project-kb' "$repo/docker/worker/Dockerfile" 2>/dev/null \
  && grep -q 'project-kb.sqlite' "$repo/docker/worker/Dockerfile" 2>/dev/null; then
  ok "the project's own CTF notes ship as the corpus project-kb (host and image)"
else
  bad "the project-kb corpus is not wired through install.sh, the staging script and the Dockerfile"
fi

# 6. The vendored Pi source is unmodified and still at the pinned commit.
vendor=$repo/vendor/upstream-pi
if [ -d "$vendor" ]; then
  if sh "$here/pi-vendor.sh" --check >/dev/null 2>&1; then
    ok "vendor/upstream-pi matches VENDOR.sha256"
  else
    bad "vendor/upstream-pi drifted from its manifest (run pi-vendor.sh)"
  fi
  pinned=$(python3 - "$repo/pi-kernel/pi.lock.json" <<'PY'
import json, sys
print((json.load(open(sys.argv[1], encoding="utf-8")).get("source") or {}).get("commit", ""))
PY
)
  vendored=$(sed -n 's/^| commit | \([0-9a-f]\{7,40\}\) |$/\1/p' "$vendor/VENDOR.md" 2>/dev/null | head -1)
  if [ -n "$pinned" ] && [ "$pinned" = "$vendored" ]; then
    ok "vendored source is at the pinned commit (${pinned%"${pinned#????????}"})"
  else
    bad "vendor is at '${vendored:-?}', pi.lock.json pins '${pinned:-?}'"
  fi
else
  bad "vendor/upstream-pi is missing (run pi-kernel/scripts/pi-vendor.sh)"
fi

[ "$fail" -eq 0 ] && printf 'pi-only verification: PASS\n' || printf 'pi-only verification: FAIL\n'
exit "$fail"
