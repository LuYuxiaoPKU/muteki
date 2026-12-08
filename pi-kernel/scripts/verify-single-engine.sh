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

# 4. The transport enum cannot dispatch to a driver that no longer exists.
if grep -q 'pub const KERNEL_ENGINE: &str = "pi"' "$repo/crates/server/src/agent_runtime/descriptors.rs" 2>/dev/null \
  && grep -q 'pub const KERNEL_ADAPTER: &str = "pi.rpc"' "$repo/crates/server/src/agent_runtime/descriptors.rs" 2>/dev/null; then
  ok "descriptor layer pins the kernel engine and adapter"
else
  bad "KERNEL_ENGINE / KERNEL_ADAPTER are missing from agent_runtime/descriptors.rs"
fi

# 5. The kernel assets are in place.
for file in pi-kernel/pi.lock.json pi-kernel/compat/probe.py pi-kernel/scripts/pi-sync.sh pi-kernel/deletions.txt; do
  [ -e "$repo/$file" ] || bad "missing kernel asset: $file"
done
[ -f "$list" ] && ok "kernel assets present"

[ "$fail" -eq 0 ] && printf 'pi-only verification: PASS\n' || printf 'pi-only verification: FAIL\n'
exit "$fail"
