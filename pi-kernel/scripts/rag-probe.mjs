// Measure a lexical knowledge index: chunk a text corpus, load it into SQLite
// FTS5, and time a few queries. This is the probe behind pi-kernel/RAG.md; it
// runs on the kernel's own node (pi-home/node), so what it reports is what a pi
// extension would see.
//
//   pi-kernel/pi-home/node/bin/node pi-kernel/scripts/rag-probe.mjs <dir> [db]
//
// Output: ranked hits for one query, then a JSON summary (files, chunks, index
// bytes, build ms, average query ms).
import { DatabaseSync } from "node:sqlite";
import { readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const root = process.argv[2];
const dbPath = process.argv[3] ?? "/tmp/rag-probe.sqlite";
const SKIP = new Set([".git", "node_modules", ".state", "target", "dist", ".pi-source"]);
const TEXT = /\.(md|markdown|txt)$/;
const CHUNK = 1200;
const OVERLAP = 200;

if (!root) {
  console.error("usage: rag-probe.mjs <dir> [db-path]");
  process.exit(2);
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    if (SKIP.has(name)) continue;
    const path = join(dir, name);
    const st = statSync(path);
    if (st.isDirectory()) walk(path, out);
    else if (TEXT.test(name) && st.size < 400_000) out.push(path);
  }
  return out;
}

// Heading-aware chunks: a heading always starts one, long sections split on size.
function chunks(text) {
  const out = [];
  let heading = "";
  let buf = "";
  const flush = () => {
    if (buf.trim()) out.push({ heading, body: buf });
    buf = "";
  };
  for (const line of text.split("\n")) {
    if (/^#{1,4}\s/.test(line)) {
      flush();
      heading = line.replace(/^#+\s*/, "").trim();
    }
    buf += line + "\n";
    if (buf.length > CHUNK) {
      out.push({ heading, body: buf });
      buf = buf.slice(-OVERLAP);
    }
  }
  flush();
  return out;
}

const started = Date.now();
rmSync(dbPath, { force: true });
const db = new DatabaseSync(dbPath);
db.exec("PRAGMA journal_mode=WAL");
db.exec("CREATE TABLE chunks (id INTEGER PRIMARY KEY, path TEXT, heading TEXT, line INTEGER, body TEXT)");
db.exec(
  "CREATE VIRTUAL TABLE chunks_fts USING fts5(heading, body, content='chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2')",
);

const insert = db.prepare("INSERT INTO chunks (path, heading, line, body) VALUES (?, ?, ?, ?)");
let files = 0;
let total = 0;
for (const file of walk(root)) {
  const text = readFileSync(file, "utf8");
  let offset = 0;
  for (const chunk of chunks(text)) {
    insert.run(relative(root, file), chunk.heading, text.slice(0, offset).split("\n").length, chunk.body);
    offset += chunk.body.length;
    total += 1;
  }
  files += 1;
}
db.exec("INSERT INTO chunks_fts (rowid, heading, body) SELECT id, heading, body FROM chunks");
db.exec("INSERT INTO chunks_fts (chunks_fts) VALUES ('optimize')");
const buildMs = Date.now() - started;

const queries = [
  "kernel runtime resolution MUTEKI_PI_BIN",
  "worker image engines.json version pin",
  "prompt injection skill catalog",
];
const search = db.prepare(`
  SELECT c.path, c.line, snippet(chunks_fts, 1, '[', ']', ' … ', 12) AS s
  FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
  WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 5`);
let queryMs = 0;
for (const query of queries) {
  const terms = query
    .replace(/[^\p{L}\p{N} ]/gu, " ")
    .trim()
    .split(/\s+/)
    .map((word) => `"${word}"`)
    .join(" OR ");
  const at = Date.now();
  const hits = search.all(terms);
  queryMs += Date.now() - at;
  if (query === queries[0]) {
    for (const hit of hits.slice(0, 3)) console.log(`${hit.path}:${hit.line}  ${hit.s}`);
  }
}
console.log(
  JSON.stringify(
    {
      files,
      chunks: total,
      index_bytes: statSync(dbPath).size,
      build_ms: buildMs,
      avg_query_ms: Math.round(queryMs / queries.length),
    },
    null,
    2,
  ),
);
db.close();
