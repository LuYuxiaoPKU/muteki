# A built-in RAG knowledge base for the kernel agent

This is the assessment behind the retrieval layer that now ships with the
kernel, and the record of what was built. The measurements were taken on this
checkout with the kernel's own node (`pi-home/node`) — see
`scripts/rag-probe.mjs`, `compat/rag-demo.ts`, and the implementation under
`rag/`.

**Verdict.** Lexical retrieval over local corpora is cheap and enough: no new
service, no network, no dependency, one extension file. Embedding-based
retrieval is *not* available in this deployment (the configured gateway has no
embeddings route) and is not needed for the corpora that matter most. Phase 1 is
implemented — `knowledge_search` over the whole project, loaded by the launcher
for every run; phase 2 (session memory) stays a separate opt-in; phase 3
(vectors) waits for an evaluation that asks for it.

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

This build now ships `knowledge_search` over the project's own files (§4), which
turns the first two rows into ranked answers; the table records what reached the
agent before it existed.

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
| **This repo, whole project** (`rag/build-index.mjs`) | **3,508** | **52,932** | **107 MB** | **2.7 s** | — |
| Same corpus, trigram tokenizer (for CJK) | 3,508 | 52,932 | 301 MB | 16 s | — |
| **CTF knowledge base** (`~/ctf-kb`, minus `wordlists`) | **165,263** | **1,186,386** | **2.23 GB** | **81 s** | — |
| 74 MB synthetic markdown corpus (scaling probe) | 4,380 | 78,720 | 137 MB (1.94× text) | 5.0 s | ~31 ms |

The whole-project index is what the build uses: 108 MB for a repository with
vendored dependencies included, built in under three seconds, so building it on
install — or rebuilding it after a pull — costs less than a compile. The trigram
row is why the index does not use trigram: splitting CJK runs into one token per
character gets the same multilingual behaviour at a third of the size.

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

## 4. What is implemented (phase 1)

```
pi-kernel/rag/knowledge-search.ts    # the pi extension: registers knowledge_search
pi-kernel/rag/build-index.mjs        # corpus -> FTS5 index (node only, no deps)
pi-kernel/rag/install.sh             # one command: build/refresh the index
pi-kernel/pi-home/rag/index.sqlite   # the index (gitignored, kernel-owned)
<release>/extras/rag/                # both files travel inside every release
```

- **Corpus: the whole project, decided by git.** `build-index.mjs` indexes
  `git ls-files --cached --others --exclude-standard`, so tracked files plus
  untracked-but-not-ignored ones are in, and `.gitignore` is the single answer to
  what is never indexed (secrets, build output, `pi-home`, `.state`), and
  `pi-kernel/kb` — those notes are the `project-kb` corpus, and indexing them
  twice puts every note in half the result slots. On this checkout: 3,516 files,
  53,154 chunks, 53 MB index, 2.4 s to build. Binary files, files over 1.2 MB and
  lockfiles are listed as skipped.
- **More corpora, same tool.** `install.sh --corpus label=dir[:skip,…]` builds
  one index per corpus, records it in `rag/corpora.tsv` (so a later run refreshes
  it) and writes `rag/indexes.txt`, which the launcher turns into
  `PI_KERNEL_RAG_INDEXES`. `knowledge_search` merges the corpora round-robin by
  rank — bm25 scores are not comparable across indexes — tags every hit with its
  corpus, and takes `corpus: "name"` to narrow a query. Corpus hits carry
  absolute paths so they open directly; project hits stay relative to the
  checkout.
- **One index, both languages.** CJK runs are indexed one token per character and
  re-joined for display, so `内核 隔离 目录` ranks correctly without a second
  trigram index (measured: 3.0x the size, 6x the build time).
- **Ranking.** `bm25` with the path weighted 2x and headings 4x, so a filename
  or a section title outranks a passing mention in a body.
- **Relevance gate.** The match expression ORs the query's words, so a note that
  shares one common word ("flag", "还原") used to rank as an answer to a query it
  had nothing to do with — on a day of real queries most top hits were of that
  kind. A candidate is now kept only when its *document* covers enough of the
  query: a Latin word weighs its length times how rare it is in the corpus, a run
  of Chinese weighs its length times how rare its commonest character is —
  `编码` is in every other note, `马赛克` is not — and earns that weight in
  proportion to the adjacent character pairs the document contains, so
  `小公钥指数` still finds a note that says `低加密指数`. A Latin word the corpus
  does not contain is left out of the total (`Martin1` is written `Martin M1` in
  the note), but a run of Chinese whose characters the corpus never uses counts
  in full and earns nothing: it names something the corpus has no note about, so
  `奶龙 我是奶龙 音频 解码` cannot pass on 音频 and 解码. Half that weight has to
  be covered, and at least one unit of it, so that a query carrying nothing but a
  digit is not answered either. A query that only found weak hits says so instead
  of answering with noise. Terms that most chunks contain are also dropped from
  the match expression itself: they cannot rank anything, but the OR still walks
  their posting lists, and one query carrying `3` took eight seconds on the full
  corpus.
- **Tool.** `knowledge_search(query, path_prefix?, limit?)` returns at most 12
  hits (default 6) inside a 3,000-character budget, each as
  `<<<knowledge path:line (heading)>>>` plus a snippet — it cannot return a file,
  which is the point of the budget.
- **Built-in, not configured.** `pi-build.sh` copies `pi-kernel/rag/` into the
  release as `extras/rag/`; the launcher (`pi-sync.sh`) passes
  `--extension <release>/extras/rag/knowledge-search.ts` to every run except
  `--version`/`--help`/`--export`/`--list-models`, and exports
  `PI_KERNEL_RAG_INDEX`. Nothing else has to know it exists: server chat, a
  worker container and a plain CLI all get the tool.
- **Lazy and failure-tolerant.** The extension compiles at startup and opens the
  database on the first tool call. A missing index is a sentence in the tool
  result; `PI_KERNEL_RAG_AUTOBUILD=1` lets it build one for the current working
  directory (useful inside a container), and `PI_KERNEL_RAG_OFF=1` turns the
  whole thing off at the launcher.
- **Staleness is reported, not hidden.** The index stores the HEAD it was built
  at; when the tree has moved on, results still come back with a note naming both
  commits, and `install.sh` (with `--if-stale`) is what refreshes it.
- **Packaged bundles** carry the extension but not the index: bundling ~100 MB of
  index for a repository the user does not have would be waste. There the tool
  reports that no index exists, and `PI_KERNEL_RAG_AUTOBUILD=1` builds one for
  whatever project the session is in.

### The CTF knowledge base

`~/ctf-kb` is a 6.2 GB offline CTF corpus (vulndb, pwn, web, crypto,
forensics, misc notes and cards, exploit collections). It is registered as a
corpus rather than folded into the project index:

```bash
pi-kernel/rag/install.sh --corpus ctf-kb=~/ctf-kb:wordlists
```

`wordlists` is skipped on purpose — 2.2 GB of brute-force lists is not reference
material. What remains indexes to **165,263 files / 1,186,386 chunks / 2.23 GB
in 81 s**, and stays a separate file: the project index does not pay for it, and
either can be rebuilt alone. The tool answers `corpus: "ctf-kb"` from it, e.g.
`ZipCrypto 明文攻击 bkcrack` → `~/ctf-kb/misc/dsh/nullctf/ctf-skills/misc-forensics.md:259`,
a card whose first line is exactly that attack.

A companion skill (`pi-kernel/skills/ctf-kb`) ships in the release and tells the
agent how that tree is laid out and which file answers which kind of question, so
the index is for text and the skill is for structure. `ctf-tools` covers the
toolchain the same way.

The Worker image takes the same path. Its `knowledge` stage indexes the fetched
knowledge trees into `/home/kali/knowledge/index.sqlite` (label `worker`), and a
`ctf-kb` stage adds this corpus:

```bash
MUTEKI_CTF_KB=~/ctf-kb docker/worker/build.sh   # default: ~/ctf-kb
WORKER_CTF_KB=0 docker/worker/build.sh                   # build without it
```

The corpus cannot go through the build context — 6.2 GB copied for every build —
so it arrives as a BuildKit named context (`--build-context ctf-kb-src=<dir>`) and
is indexed at the path it ships at (`/home/kali/ctf-kb`, absolute paths, so a hit
opens in the container).

**The whole tree ships by default.** `wordlists` is left out of the *index* (2.2 GB
of tokens that would only dilute ranking) but its files — and every binary and
oversized file the builder skips — stay readable at `/home/kali/ctf-kb`, because a
Worker told to run a wordlist needs the file, not an index entry. That costs ~4.6 GB
per image; `WORKER_CTF_KB_PRUNE=1` brings back the leaner image, which keeps only
what the index covers (`rag/prune-indexed.mjs`; the measured simulation over `web/`
kept 22,898 of 23,018 files and every hit still opened). Choose it when image size
matters more than having the raw material on hand.

The image sets `PI_KERNEL_RAG_INDEXES` to both indexes, so `knowledge_search`
answers from the fetched corpora and the CTF knowledge base in one call; CI has
no corpus and builds with an empty context and `WORKER_CTF_KB=0`, which leaves
the second path configured but absent — the extension reports that only in
`details.skipped`, never in the tool result.

### The project's own corpus (`project-kb`)

The CTF knowledge base is a host corpus: big, offline, present only on machines
that have it. What this project learns *while solving* is different — small,
specific to the runs it actually did, and worth versioning with the code. That
lives in `pi-kernel/kb/`, mirrors the CTF corpus's category layout, and is
registered as the corpus `project-kb`:

- **In the repository.** `rag/corpora.defaults.tsv` registers it, so
  `rag/install.sh` builds `pi-home/rag/project-kb.sqlite` on any checkout without
  a manual `--corpus` line; `--drop-corpus project-kb` is remembered locally and
  not undone on the next run.
- **In the image.** Because it travels with the source, the `project-kb` build
  stage indexes it at `/opt/pi-kernel/kb` whatever the host had: a CI build with
  no CTF context still ships the project's notes. `WORKER_PROJECT_KB=0` opts out.
- **Produced from real runs.** `scripts/kb-capture.py <run-id>` reads the run's
  graph (`observations`, `pocs`) and drafts a note with the evidence already in
  it — commands included — with flag values and host paths removed. The two
  sections only a human can write (why this path worked, what was a dead end)
  stay as prompts; the note is committed when someone fills them in.

A corpus without git has no HEAD, so `build-index.mjs` records a content
signature (files, newest mtime, total bytes) in its metadata and treats a
mismatch as staleness. Without it `--if-stale` would consider such an index
current forever, and an edited corpus would only ever be indexed once.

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
- **Integrity.** The worker indexes are baked at image build and opened read-only
  (`{ readOnly: true }`), so a compromised agent cannot rewrite its own knowledge
  base between runs; the pruned CTF corpus is a copy inside the image, never a
  bind of the host tree it came from.

## 6. Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Retrieved payload text steers the agent (prompt injection) | high in the worker, low in chat | pull-only, delimiters, allowlist; the worker already runs untrusted tooling inside a container |
| Lexical recall fails on paraphrase queries | medium | measure first (§7); hybrid vectors are an additive migration |
| Token cost per query (5 × ~200 tokens + tool schema) | low | caps in the tool, `defaultActive`/`exposure` for lazy loading |
| Index staleness after edits | low | manifest hash + rebuild-on-mismatch, `knowledge.stale` |
| Second search stack to maintain | medium | it is one builder + one extension; the alternative (MCP server) is a whole process |
| Index (and corpus) size in the image | low when opted in | the fetched corpora index to ~40 MB; the optional `ctf-kb` adds a 2.23 GB index plus ~1.2 GB of pruned corpus, and is off in CI |

## 7. How to decide the phases

A golden set of 30–50 questions with known answers (`grep`-derived ground truth,
half of them paraphrase-style and half literal) is enough: measure hit@5 and
"does the model still need a follow-up `grep`". Phase 1 ships if hit@5 ≥ 0.7 on
the literal half — it will be. Phase 3 is justified only if the paraphrase half
stays below ~0.5.

## 8. Status and what is left

1. **Phase 1 — shipped.** Static corpus (the whole project), FTS5, one extension,
   built in. Deploying it on another machine is `git clone` + one command:
   `pi-kernel/rag/install.sh` builds the index with the kernel's node; if the
   kernel itself is not built yet, it runs `pi-kernel/scripts/pi-build.sh` first.
   `verify-single-engine.sh` asserts the extension and its wiring stay present.
2. **Phase 2 — later, opt-in.** Session memory is genuinely useful for a long
   project and genuinely dangerous (it makes every past mistake retrievable and
   quotable). It needs per-scope isolation, an explicit retention rule, and a way
   to forget.
3. **Phase 3 — not now.** Vectors without an embedding endpoint means shipping a
   model. Do it when an evaluation asks for it, with the schema already shaped
   for it (one `vector` column and a `model` row are additive).

## 9. Reproducing the measurements

```bash
# build (or refresh) the index this build actually uses
pi-kernel/rag/install.sh
pi-kernel/rag/install.sh --check          # is it current with HEAD?
pi-kernel/rag/install.sh --force          # rebuild unconditionally
pi-kernel/rag/install.sh --corpus ctf-kb=~/ctf-kb:wordlists  # add a corpus

# measure a corpus standalone (kernel node, no dependencies)
pi-kernel/pi-home/node/bin/node pi-kernel/scripts/rag-probe.mjs .

# one real turn through the launcher, with extension discovery switched off:
# the built-in tool must still be there
pi-kernel/pi-home/bin/pi -p --provider <p> --model <m> \
  --no-extensions --no-mcp --no-skills --no-context-files \
  'Use knowledge_search for "runtime.kernel_missing" and report the top hit.'
```

The last command returned `crates/server/src/agent_runtime/binaries.rs:478` on
this checkout, and a Chinese query with a path prefix (`内核 隔离 目录`,
`--path_prefix pi-kernel`) returned `pi-kernel/PLAN.md:1` — the extension loaded
under `--no-extensions`, opened the index read-only, and the model consumed the
snippet.
