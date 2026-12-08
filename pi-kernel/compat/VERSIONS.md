# Pi version compatibility

The vendored adapter (`vendor/upstream-tcode/crates/agent/src/pi.rs`) speaks
`pi --mode rpc` over JSONL on stdio. Every row here is a version that was run
through `pi-kernel/compat/probe.sh` against this build.

| Pi version | Probe | Notes |
|---|---|---|
| 1.8.0 | **pass** | current pin; probe exit 0, a real turn over both `-p` and `--mode rpc`, and a full control-plane turn through `pi.rpc` (`e2e.py`) |
| 1.7.0 | **pass** | previous pin; `get_state` / `get_available_models` / `get_commands` shapes verified |

## How a row is produced

```bash
pi-kernel/scripts/pi-sync.sh <version>
pi-kernel/compat/probe.sh
```

Then: probe exit 0 → add a passing row and bump `pi.lock.json`. Probe exit 1 →
add a failing row naming the drifted checks, keep the old pin.

## Drift log

Nothing recorded yet.

## Known non-goals

- `--mode rpc` is the only transport this build uses. `json`/`text` output modes
  are not covered by the probe because nothing depends on them.
- The probe disables extensions, MCP, skills, prompt templates, themes and
  context files (`--no-*`) so it measures the protocol, not a user's config. A
  user's own extensions can still change behaviour at runtime; that is not a
  kernel concern.
