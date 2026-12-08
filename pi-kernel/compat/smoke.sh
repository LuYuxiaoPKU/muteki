#!/usr/bin/env bash
# End-to-end smoke test: kernel pi → real model → a real turn.
#
# Proves the whole loop, not just the protocol: the kernel-owned `pi-home`
# launcher, an isolated Pi home, a provider from pi-kernel/.env.local.json, and
# one non-interactive turn that must come back with the expected token.
#
#   compat/smoke.sh                 # one turn against the local test endpoint
#   compat/smoke.sh --rpc           # same, through `--mode rpc` (the adapter's path)
set -euo pipefail

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
kernel=$(CDPATH= cd -- "$here/.." && pwd)
cfg=$kernel/.env.local.json
pi_bin=${PI_BIN:-$kernel/pi-home/bin/pi}

[ -x "$pi_bin" ] || { echo "smoke: no pi at $pi_bin (run scripts/pi-sync.sh)" >&2; exit 2; }
[ -f "$cfg" ] || { echo "smoke: missing $cfg (local test endpoint config)" >&2; exit 2; }

read_cfg() {
  python3 - "$cfg" "$1" <<'PY'
import json, sys
print(json.load(open(sys.argv[1], encoding="utf-8"))[sys.argv[2]])
PY
}

provider=$(read_cfg provider)
base_url=$(read_cfg base_url)
api=$(read_cfg api)
api_key=$(read_cfg api_key)
model=$(read_cfg model)
ctx=$(read_cfg context_window)
max_tokens=$(read_cfg max_tokens)

home=$(mktemp -d "${TMPDIR:-/tmp}/pi-smoke-home-XXXXXX")
cwd=$(mktemp -d "${TMPDIR:-/tmp}/pi-smoke-cwd-XXXXXX")
cleanup() { rm -rf "$home" "$cwd"; }
trap cleanup EXIT

python3 - "$home/models.json" "$provider" "$base_url" "$api" "$api_key" "$model" "$ctx" "$max_tokens" <<'PY'
import json, sys
path, provider, base_url, api, key, model, ctx, max_tokens = sys.argv[1:]
json.dump({
    "providers": {
        provider: {
            "name": provider,
            "baseUrl": base_url,
            "api": api,
            "apiKey": key,
            "models": [{
                "compat": {
                    "supportsStore": False,
                    "supportsDeveloperRole": False,
                    "maxTokensField": "max_tokens",
                },
                "id": model,
                "name": model,
                "reasoning": False,
                "input": ["text"],
                "contextWindow": int(ctx),
                "maxTokens": int(max_tokens),
            }],
        }
    }
}, open(path, "w", encoding="utf-8"), indent=2)
PY

export PI_CODING_AGENT_DIR=$home

echo "smoke: pi        = $pi_bin ($("$pi_bin" --version 2>/dev/null || echo '?'))"
echo "smoke: provider  = $provider ($base_url, $api)"
echo "smoke: model     = $model"

prompt='Reply with exactly this token and nothing else: MUTEKI_PI_KERNEL_OK'

if [ "${1:-}" = "--rpc" ]; then
  # Drive the same JSONL transport the vendored adapter uses.
  out=$(python3 "$here/rpc_turn.py" "$pi_bin" "$home" "$cwd" "$provider" "$model" "$prompt") || {
    echo "smoke: FAIL — no assistant text over --mode rpc" >&2; exit 1; }
else
  out=$(cd "$cwd" && PI_CODING_AGENT_DIR=$home timeout 180 \
    "$pi_bin" -p --provider "$provider" --model "$model" "$prompt" \
    --no-extensions --no-mcp --no-skills --no-prompt-templates --no-themes --no-context-files 2>&1) || {
      echo "smoke: FAIL — pi exited non-zero" >&2; echo "$out" | tail -20 >&2; exit 1; }
fi

if printf '%s' "$out" | grep -q 'MUTEKI_PI_KERNEL_OK'; then
  echo "smoke: PASS — the kernel pi completed a real turn"
  printf 'smoke: model said: %s\n' "$(printf '%s' "$out" | tr -d '\n' | cut -c1-120)"
  exit 0
fi

echo "smoke: FAIL — the expected token did not come back" >&2
printf '%s\n' "$out" | tail -20 >&2
exit 1
