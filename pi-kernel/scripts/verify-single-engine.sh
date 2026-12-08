#!/bin/sh
# Verify this checkout really is pi-only.
#
# Run after every `git merge upstream/main` (see pi-kernel/UPSTREAM.md): it is
# the red light that catches an upstream merge quietly reintroducing another
# engine.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/../.." && pwd)
desc=$repo/crates/server/src/agent_runtime/descriptors.json

fail=0
note() { printf '  %s\n' "$*"; }
bad() { printf '  FAIL %s\n' "$*"; fail=1; }
ok() { printf '  ok   %s\n' "$*"; }

printf 'pi-only verification\n'

[ -f "$desc" ] || { printf 'missing %s\n' "$desc" >&2; exit 1; }

engines=$(python3 - "$desc" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
print(" ".join(sorted(item["identity"]["engine"] for item in data)))
PY
)
printf 'descriptors.json engines: %s\n' "$engines"
if [ "$engines" = "pi" ]; then ok "exactly one engine (pi)"; else bad "expected only 'pi', got '$engines'"; fi

# Other engine binaries must not be resolvable from the descriptor table.
for stale in codex claude cursor-agent grok opencode kimi omp agy devin droid; do
  if grep -q "\"$stale\"" "$desc" 2>/dev/null; then
    bad "descriptors.json still mentions $stale"
  fi
done

# The vendored adapters for the removed engines must be gone.
for file in \
  vendor/upstream-tcode/crates/agent/src/claude.rs \
  vendor/upstream-tcode/crates/agent/src/codex.rs \
  vendor/upstream-tcode/crates/agent/src/grok.rs \
  vendor/upstream-tcode/crates/agent/src/cursor.rs \
  vendor/upstream-tcode/crates/agent/src/acp.rs \
  crates/server/src/agent_runtime/native_drivers/cursor_sdk.rs \
  crates/server/src/agent_runtime/native_drivers/kimi.rs \
  crates/server/src/agent_runtime/native_drivers/opencode.rs \
  crates/server/src/agent_runtime/native_drivers/agy.rs \
  packages/cursor-sdk-worker
do
  if [ -e "$repo/$file" ]; then bad "still present: $file"; fi
done

# The pi kernel assets must be in place.
for file in pi-kernel/pi.lock.json pi-kernel/compat/probe.py pi-kernel/scripts/pi-sync.sh; do
  [ -e "$repo/$file" ] || bad "missing kernel asset: $file"
done

[ "$fail" -eq 0 ] && printf 'pi-only verification: PASS\n' || printf 'pi-only verification: FAIL\n'
exit "$fail"
