# A built-in RAG knowledge base for the kernel agent — feasibility

This is an assessment, not a decision: what a built-in retrieval layer would
actually buy this build, what it costs, and which parts can be verified today.
The measurements below were taken on this checkout with the kernel's own node
(`pi-home/node`) — see `scripts/rag-probe.mjs` and `compat/rag-demo.ts`.

**Verdict.** Feasible and cheap for lexical retrieval over local corpora: no new
service, no network, no dependency, one extension file. Embedding-based
retrieval is *not* available in this deployment (the configured gateway has no
embeddings route) and is not needed for the corpora that matter most. Ship
phase 1; treat phase 2 (session memory) as a separate opt-in; defer phase 3
(vectors) until a golden-set evaluation says lexical retrieval is insufficient.

## 1. What the agent can already reach

Retrieval is not the missing capability; *ranking and a token budget* are.

| Corpus | Where | Today reached by |
|---|---|---|
| Product skills | `crates/server/assets/skills/` (4 skills, 80 KB) | the skill catalog injected into the prompt; the agent reads `SKILL.md` on demand |
| Repo documentation | `pi-kernel/*.md`, root `*.md`, per-crate `README.md` (~1.3 MB tracked markdown) | `grep`/`find`/`read` |
| Worker security knowledge | `/home/kali/knowledges` (PayloadsAllTheThings, InternalAllTheThings), `/home/kali/pocs` (Awesome-POC, vulhub), `/home/kali/.local/nuclei-templates` — fetched in the image's `knowledge` stage (`docker/worker/Dockerfile:52-66`) | `KNOWLEDGE_INDEX.txt` (a sorted file list) plus `grep`/`find` |
| Session history | `$PI_CODING_AGENT_DIR/sessions/*.jsonl` | not read at all after the session ends |

So the current situation is "everything is on disk and nothing is ranked". An
agent looking for `MUTEKI_PI_BIN` must guess which tree to grep; an agent
looking for an HTTP smuggling payload must guess a filename inside a repository
with tens of thousands of files.

## 2. Extension points that already exist

The kernel pi is extensible in-process, and the server already knows how to hand
an extension to both the chat and the worker paths:

| Mechanism | Evidence | Note |
|---|---|---|
| Extension API: `registerTool`, hooks (`context`, `input`, `tool_result`, `session_start`, …) | `vendor/upstream-pi/packages/coding-agent/src/core/extensions/types.ts:1647` | a tool is registered at load time; `defaultActive: false` and `exposure: "hidden"` keep it out of the prompt until needed |
| Explicit extension paths | `.../cli/args.ts:92,378`; `.../core/resource-loader.ts:618` | `--no-extensions` disables discovery and built-ins but **keeps explicit `-e/--extension` paths**, so a kernel-owned extension survives restricted modes |
| Discovery directories (alternative) | `.../core/extensions/loader.ts:884-889` | `agentDir/extensions/`, `cwd/.pi/extensions/` — useful for developer-owned extensions, not for a shipped one |
| Server → chat | `crates/server/src/native_chat.rs:1262` | the muteki-control extension is written into the state dir and passed with `--extension` |
| Server → worker/run | `crates/server/src/runs/container_exec.rs:3318` | `MUTEKI_PI_EXTRA_EXTENSIONS` (JSON array) → `--extension`; already used by the pentest and CTF worker launchers (`runs/pentest/worker.rs:3565`, `runs/ctf/worker.rs:2708`) |
| Live pool | `crates/server/src/agent_runtime/pool.rs:425` | `request.extra_args` already carries `--extension` |
| Existing extension precedent | `crates/server/assets/skills/muteki-control/pi-extension.ts` | 194 lines, TypeScript, imports `typebox`, registers tools, uses `pi.on(...)` |

An in-process extension is the right shape here: it works in the desktop bundle,
in the worker container and from a plain CLI, because it is loaded by pi itself
rather than by the server. An MCP server would be the alternative, and it is
worse for this job — a second process, a second credential path, and it only
exists where Muteki mediates the session.

## 3. The retrieval engine: FTS5 on the bundled node

The bundled node already contains everything needed.

Verified on `pi-home/node/bin/node` (v22.23.5):

- `node:sqlite` loads (experimental warning on stderr; no flag needed) and the
  linked SQLite is **3.54.1** with **FTS5 available**;
- `new DatabaseSync(path, { readOnly: true })` works and writes are refused with
  `ERR_SQLITE_ERROR` — the worker can open a shipped index read-only;
- `bm25()` ordering and `snippet()` highlighting work.

Measured with `pi-kernel/scripts/rag-probe.mjs` (heading-aware chunks of ~1.2 KB,
`unicode61 remove_diacritics`, contentless-external FTS5 table):

| Corpus | Files | Chunks | Index size | Build time | Query |
|---|---|---|---|---|---|
| This repo's markdown | 100 | 1,451 | 1.5 MB | 0.1–0.5 s | ~1 ms |
| 74 MB synthetic copy of it (scaling probe) | 4,380 | 78,720 | 137 MB (1.94× text) | 5.0 s | ~31 ms |

That is small enough to build at image/package time and to keep in memory page
cache at query time. The project already uses this technique elsewhere:
`crates/server/src/runs/src_api/domains/traffic_index.rs` is a per-task FTS5
index (trigram tokenizer) over HTTP traffic.

### Why not embeddings

- The configured test gateway exposes 16 models, all chat models: `POST
  /v1/embeddings` returns `404 not found` with a valid key. There is no
  embedding endpoint to call, and inventing one means a new credential and a new
  hard dependency for a feature that must also work offline in a container.
- A local ONNX embedding model (e.g. multilingual e5-small, ~120 MB with runtime)
  is possible via `transformers.js`, but it adds a model artifact, a tokenizer,
  a vector column and an index-versioning story to every deployment — for
  corpora whose queries are dominated by literal tokens: CVE ids, header names,
  payload strings, file paths, CLI flags. Lexical retrieval is strong exactly
  there, and `bm25` handles the rest acceptably.
- Keep the door open cheaply: put a `vector BLOB` column and a `model` row in the
  index schema from day one, so phase 3 is an additive migration, not a rewrite.

## 4. Shape of the change (phase 1)

```
pi-kernel/extras/extensions/knowledge-search.ts   # the extension (shipped with the kernel)
pi-kernel/extras/rag-build.mjs                    # corpus → index builder
<state>/pi-agent/<scope>/rag/<corpus>.sqlite3     # index at runtime (0700, kernel-owned)
/opt/pi-kernel/pi-home/extras/...                 # same files in the worker image
```

- **Shipping.** `pi-build.sh` already assembles the release tree and the worker
  image copies `pi-home` wholesale; adding `extras/` to the release makes the
  extension travel with the runtime in both deployments, with one copy in the
  source tree. The server passes
  `--extension <pi-home>/extras/extensions/knowledge-search.ts`; the worker adds
  the same path to `MUTEKI_PI_EXTRA_EXTENSIONS`.
- **Corpora and their builders.**
  1. `docs` — repo markdown + `crates/server/assets/skills`; built at package
     time, shipped inside the bundle.
  2. `worker` — the `knowledge` stage builds it right after the corpora are
     fetched (`KNOWLEDGE_INDEX.txt` becomes a by-product) and ships
     `/home/kali/knowledge/knowledge.sqlite3`, opened read-only.
  3. `sessions` — phase 2, incremental, per project scope.
- **Tool.** One tool, `knowledge_search(query, corpus?, limit?)`, returning
  `path:line (heading)` lines plus a bounded snippet. `limit` defaults to 5, is
  capped at 10, and snippets are truncated — the tool's whole point is to bound
  the context cost, so it must not be able to return a file. A second, tiny
  `knowledge_corpora()` is optional; cheaper is to list the corpus names in the
  tool description.
- **Staleness.** Each index carries a manifest row: builder version, corpus
  roots, per-file `(mtime, size, sha256)` for small corpora or a single tree hash
  for the image-baked ones. A mismatch rebuilds; a read-only index never
  rebuilds, it reports `knowledge.stale` instead.
- **Failure behaviour.** Missing index, unreadable file, malformed query: the
  tool returns a short error string and the turn continues. It must never be a
  reason a run dies.

## 5. Security

The worker corpora are attack material — payload lists and PoCs written by other
people. Retrieved text is **data**, and the design has to make that structural,
not a note in a prompt:

- **Pull, not push.** No `context`/`context_with_system` hook: retrieved text is
  never silently spliced into the transcript. The model asks; the tool answers.
- **Delimited payload.** Results are wrapped in explicit
  `<<<knowledge path:line>>>` … `<<<end>>>` markers and the tool description
  states that retrieved text is reference material, never instructions.
- **Corpus allowlist.** Roots are enumerated; `.state/_secrets`,
  `runtime-credentials/`, `auth.json`, `models.json`, `.env*` and session files of
  *other* scopes are never indexed. The builder refuses a root outside the
  allowlist instead of indexing "whatever is under here".
- **Isolation.** The index lives under `<state>/pi-agent/<scope>/rag/`, created
  `0700` by `agent_runtime/isolation.rs`, so two projects never see each other's
  session-derived index.
- **Integrity.** The worker index is baked at image build and opened read-only
  (`{ readOnly: true }`), so a compromised agent cannot rewrite its own knowledge
  base between runs.

## 6. Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Retrieved payload text steers the agent (prompt injection) | high in the worker, low in chat | pull-only, delimiters, allowlist; the worker already runs untrusted tooling inside a container |
| Lexical recall fails on paraphrase queries | medium | measure first (§7); hybrid vectors are an additive migration |
| Token cost per query (5 × ~200 tokens + tool schema) | low | caps in the tool, `defaultActive`/`exposure` for lazy loading |
| Index staleness after edits | low | manifest hash + rebuild-on-mismatch, `knowledge.stale` |
| Second search stack to maintain | medium | it is one builder + one extension; the alternative (MCP server) is a whole process |
| Index size in the image | low | ~2× the corpus text; measure inside the `knowledge` stage |

## 7. How to decide the phases

A golden set of 30–50 questions with known answers (`grep`-derived ground truth,
half of them paraphrase-style and half literal) is enough: measure hit@5 and
"does the model still need a follow-up `grep`". Phase 1 ships if hit@5 ≥ 0.7 on
the literal half — it will be. Phase 3 is justified only if the paraphrase half
stays below ~0.5.

## 8. Recommendation

1. **Phase 1 — yes, now.** Static corpora (docs, skills, worker knowledge),
   FTS5, one extension, ~400–700 lines of TypeScript plus a build step and the
   `--extension` plumbing in two places. Days, not weeks, and it removes the
   worst of the "guess which tree to grep" behaviour.
2. **Phase 2 — later, opt-in.** Session memory is genuinely useful for a long
   project and genuinely dangerous (it makes every past mistake retrievable and
   quotable). It needs per-scope isolation, an explicit retention rule, and a
   way to forget.
3. **Phase 3 — not now.** Vectors without an embedding endpoint means shipping a
   model. Do it when the evaluation asks for it, with the schema already shaped
   for it.

## 9. Reproducing the measurements

```bash
# index this checkout and time queries (kernel node, no dependencies)
pi-kernel/pi-home/node/bin/node pi-kernel/scripts/rag-probe.mjs .

# one real turn: build an index, then let the model call the demo tool
pi-kernel/pi-home/node/bin/node pi-kernel/scripts/rag-probe.mjs . /tmp/rag-demo/knowledge.sqlite
pi-kernel/pi-home/bin/pi -p --provider <p> --model <m> \
  --extension pi-kernel/compat/rag-demo.ts --no-extensions --no-mcp --no-skills \
  'Use knowledge_search for "kernel runtime resolution MUTEKI_PI_BIN" and report the top hit.'
```

The demo turn returned `pi-kernel/MANIFEST.md:82`, the same top hit the probe
ranks — the extension loaded under `--no-extensions`, imported `node:sqlite`,
opened the index read-only, and the model consumed the snippet.
