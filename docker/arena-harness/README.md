# Cyber Arena hosted Harness for the Muteki Pi kernel

This directory adapts the local Muteki worker into a self-contained
`hosted_agent` image for Real World CTF × Agent Challenge / Cyber Arena
pre-test and formal runs.

## Image layout

- `build-slim-base.sh` — starts from the local full `muteki-worker:latest`,
  drops the bulk third-party `~/ctf-kb` corpus and its multi-GB FTS index,
  removes the optional hashcat/OpenCL/LLVM stack, flattens the filesystem and
  imports it as `muteki-worker-slim-base:latest` (~4.0 GB, leaving room in the
  10 GiB competition runtime).
- `Dockerfile` — layers the harness entrypoint, the `arena-ctl` API helper,
  `swarm-ctl` shared blackboard helper and `AGENTS.md` on the slim base;
  defaults to `muteki-worker-slim-base:latest`.
- `entrypoint.py` — reads the platform bootstrap from env/files, maps the
  platform model-provider env references into a Pi `models.json`, prepares the
  workspace, and drives a **three-worker swarm** by default. A Python
  supervisor assigns one challenge per worker, records shared state, persists
  a session-derived auto-handoff note when a worker is interrupted, enforces
  the per-assignment time box (default 30 minutes, with one extension via an
  `EXTEND:` note), kills the worker process group when the box expires, and
  re-prompts idle workers with shared notes, existing challenge files,
  remaining time, and unresolved challenge list.
- `swarm_ctl.py` — shared blackboard CLI (`swarm-ctl`) used by workers to read
  team assignments and post findings/blockers; state is stored under
  `.arena/swarm/` in the shared workspace.
- `arena_ctl.py` — small stdlib client for the official challenges API; the
  image exposes it as `arena-ctl`, including `arena-ctl download <code>
  '<path>' -o <file>` for challenge handouts.
- `AGENTS.md` — solver instructions copied into the workspace as `AGENTS.md`.

The baked `knowledge_search` extension serves the kernel's own notes
(`project-kb`) and the worker/curated payload/PoC/nuclei corpus; the 6 GB
third-party `ctf-kb` tree and its index are intentionally not included in the
slim image. `AGENTS.md` reflects that limitation instead of asking the solver
for the unavailable corpus.

The swarm size defaults to `3` (`MUTEKI_SWARM_SIZE`), and connectivity probes
stay single-agent so the probe does not produce duplicate submissions.

## Build

```bash
cd docker/arena-harness
./build-slim-base.sh muteki-worker-slim-base:latest
./build.sh muteki-arena-harness:slim
```

`build.sh` builds the slim base automatically if it is missing. The resulting
image is `linux/amd64`; verify its size with:

```bash
docker image inspect muteki-arena-harness:slim --format '{{.Size}}'
```

Run the lightweight prompt/checkpoint tests with:

```bash
cd docker/arena-harness
python3 -m unittest -v test_entrypoint.py
```

## Platform configuration

Create a Harness image entry pointing at the pushed image (e.g.
`ghcr.io/<owner>/muteki-arena-harness:<tag>`) and declare these required env
variables:

- `MUTEKI_MODEL_NAME` — model provider field `model`
- `MUTEKI_MODEL_BASE_URL` — model provider field `base_url`
- `MUTEKI_MODEL_API_KEY` — model provider field `api_key` (platform-managed)
- `MUTEKI_MODEL_PROTOCOL` — model provider field `protocol`

Optional literals: `MUTEKI_MODEL_REASONING=true`,
`MUTEKI_MODEL_CONTEXT_WINDOW`, `MUTEKI_MODEL_MAX_TOKENS`,
`MUTEKI_MODEL_AUTH_HEADER`, `MUTEKI_THINKING`,
`MUTEKI_SWARM_SIZE` (default `3`, clamped to `1`–`5`),
`MUTEKI_HARNESS_TURN_SECONDS` (per-assignment time box, default `1800`; set
`0` to disable time checks), `MUTEKI_HARNESS_EXTENSION_SECONDS` (one-time
extension granted after an `EXTEND:` note, default `900`; set `0` to disable),
`MUTEKI_HARNESS_MAX_TURNS`.

Bind those vars to a domestic model provider configured on the platform.
Only `openai.chat`, `openai.responses` and `anthropic.messages` are accepted;
the platform gateway injects the real upstream key while the container only
sees the managed placeholder. The harness inherits the platform's
`HTTP(S)_PROXY`/`NO_PROXY` and works with the per-attempt challenges sidecar.

## Local mock verification

The entrypoint was tested end-to-end against a local mock challenges API and
mock OpenAI-compatible model server, including a Pi tool turn that runs
`arena-ctl start`/`submit` and a final `finish` call; `arena-ctl download` and
the bare-path `arena-ctl get` auto-resolve are covered by unit tests. For
connectivity probes (no challenge environment) the prompt and `AGENTS.md` tell
Pi to skip `start`/`close` and submit the probe statement directly.

## Formal-run checklist

- Image is locked to its immutable digest on the platform.
- Model provider uses a domestic whitelisted domain and saved API key.
- Participant is `hosted_agent`; the platform env rows bind the four required
  `MUTEKI_MODEL_*` vars to the provider fields.
- Pre-test connectivity run passes; only then start the pre-test competition
  attempt (stay well under the 10-attempt self-imposed budget).
- Never start the formal competition's single attempt during testing.
