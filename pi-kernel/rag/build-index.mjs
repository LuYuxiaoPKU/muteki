#!/usr/bin/env node
// Build the kernel agent's knowledge index: every text file of this project,
// chunked into a SQLite FTS5 table that `knowledge-search.ts` queries.
//
// The corpus is "what a checkout contains": git-tracked files plus untracked
// but not-ignored ones, so a fresh clone and a working tree both index what the
// reader would see, and nothing under .gitignore (secrets, build output) is
// ever indexed. No network, no dependencies beyond the kernel's own node.
//
//   node pi-kernel/rag/build-index.mjs [--root DIR] [--out FILE] [--tokenizer T]
//                                      [--quiet] [--check]
//
// `--check` reports whether the index is present and current without writing.
import { DatabaseSync } from "node:sqlite";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";

const CHUNK = 1200; // characters per chunk
const OVERLAP = 200; // characters of context carried into the next chunk
const MAX_FILE = 1_200_000; // bytes; larger files are listed, not indexed
const SKIP_SEGMENTS = new Set([
  "node_modules", "target", "dist", "build", ".git", ".next", "__pycache__", ".venv", "venv",
  ".state", ".muteki", ".cache", ".pi-source", "pi-home", "output", ".pytest_cache", ".playwright-cli",
]);
const SKIP_EXT = new Set([
  "png", "jpg", "jpeg", "gif", "webp", "ico", "svg", "pdf", "zip", "gz", "tgz", "bz2", "xz", "7z", "rar",
  "jar", "exe", "dll", "so", "dylib", "a", "o", "class", "wasm", "woff", "woff2", "ttf", "otf", "eot",
  "mp3", "mp4", "webm", "mov", "wav", "sqlite", "sqlite3", "db", "bin", "pack", "map", "min.js", "min.css",
  "lock", "tsbuildinfo", "node", "rlib", "rmeta",
]);
// Files that are usually generated and only add noise to retrieval.
const SKIP_NAME = [/^package-lock\.json$/, /-lock\.json$/, /^Cargo\.lock$/, /\.lock$/];

// FTS5's unicode61 tokenizer treats a whole Chinese sentence as one token. One
// index that serves both languages is cheaper than a second trigram index
// (3.0x the size, 6x the build time here), so CJK runs are indexed as one token
// per character and re-joined for display.
const CJK_CLASS = "\\u3040-\\u30ff\\u3400-\\u4dbf\\u4e00-\\u9fff\\uf900-\\ufaff\\uac00-\\ud7af";
const CJK_RUN = new RegExp(`[${CJK_CLASS}]+`, "g");
export function cjkSplit(text) {
  return text.replace(CJK_RUN, (run) => run.split("").join(" "));
}
export function cjkJoin(text) {
  return text.replace(new RegExp(`(?:[${CJK_CLASS}] )+([${CJK_CLASS}])`, "g"), (run) => run.replace(/ /g, ""));
}

function parseArgs(argv) {
  const out = { root: process.cwd(), out: null, tokenizer: "unicode61", quiet: false, check: false, ifStale: false };
  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--root") out.root = resolve(argv[++i]);
    else if (flag === "--out") out.out = resolve(argv[++i]);
    else if (flag === "--tokenizer") out.tokenizer = argv[++i];
    else if (flag === "--quiet") out.quiet = true;
    else if (flag === "--check") out.check = true;
    else if (flag === "--if-stale") out.ifStale = true;
    else if (flag === "-h" || flag === "--help") {
      console.log("usage: build-index.mjs [--root DIR] [--out FILE] [--tokenizer unicode61|trigram] [--quiet] [--check] [--if-stale]");
      process.exit(0);
    } else {
      console.error(`build-index: unknown argument ${flag}`);
      process.exit(2);
    }
  }
  if (out.out === null) out.out = join(out.root, "pi-kernel", "pi-home", "rag", "index.sqlite");
  if (!["unicode61", "trigram"].includes(out.tokenizer)) {
    console.error("build-index: --tokenizer must be unicode61 or trigram");
    process.exit(2);
  }
  return out;
}

function gitRoot(dir) {
  try {
    return execFileSync("git", ["-C", dir, "rev-parse", "--show-toplevel"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return null;
  }
}

function gitHead(root) {
  try {
    return execFileSync("git", ["-C", root, "rev-parse", "--short=12", "HEAD"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return "unknown";
  }
}

// git decides what belongs to the project; the walk is only a fallback for a
// checkout without git.
function listFiles(root) {
  try {
    const raw = execFileSync(
      "git",
      ["-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
      { encoding: "utf8", maxBuffer: 64 * 1024 * 1024, stdio: ["ignore", "pipe", "ignore"] },
    );
    return [...new Set(raw.split("\0").filter(Boolean))];
  } catch {
    return null;
  }
}

function walk(dir, root, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (!SKIP_SEGMENTS.has(entry.name)) walk(path, root, out);
    } else if (entry.isFile()) out.push(relative(root, path).split(sep).join("/"));
  }
  return out;
}

function wanted(relPath) {
  const segments = relPath.split("/");
  if (segments.some((segment) => SKIP_SEGMENTS.has(segment))) return false;
  const name = segments[segments.length - 1];
  if (SKIP_NAME.some((pattern) => pattern.test(name))) return false;
  const dot = name.lastIndexOf(".");
  const ext = dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
  if (SKIP_EXT.has(ext)) return false;
  // Never index anything that looks like a credential store.
  if (/(^|\/)\.env(\..*)?$/.test(relPath)) return false;
  if (/\.(pem|key|p12|pfx)$/.test(name)) return false;
  if (/^id_(rsa|ed25519|ecdsa)/.test(name)) return false;
  return true;
}

function readText(path) {
  let body;
  try {
    body = readFileSync(path);
  } catch {
    return null;
  }
  if (body.byteLength > MAX_FILE) return null;
  if (body.subarray(0, 8192).includes(0)) return null;
  const text = body.toString("utf8");
  // A UTF-8 decode that produces replacement characters is a binary file.
  if (text.includes("\u0000")) return null;
  return text;
}

// Markdown keeps its heading as context; everything else is cut on line
// boundaries and keeps a line number so a hit can be opened.
function chunk(text, markdown) {
  const chunks = [];
  let heading = "";
  let body = "";
  let line = 1;
  let start = 1;
  const push = () => {
    if (body.trim()) chunks.push({ heading, body, line: start });
    body = "";
  };
  for (const raw of text.split("\n")) {
    if (markdown && /^#{1,4}\s/.test(raw)) {
      push();
      heading = raw.replace(/^#+\s*/, "").trim();
      start = line;
    }
    if (!body) start = line;
    body += raw + "\n";
    line += 1;
    if (body.length > CHUNK) {
      chunks.push({ heading, body, line: start });
      body = body.slice(-OVERLAP);
      start = line - body.split("\n").length + 1;
    }
  }
  push();
  return chunks;
}

function summary(dbPath) {
  const db = new DatabaseSync(dbPath, { readOnly: true });
  try {
    const meta = Object.fromEntries(db.prepare("SELECT key, value FROM meta").all().map((row) => [row.key, row.value]));
    return meta;
  } finally {
    db.close();
  }
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  const root = gitRoot(options.root) ?? options.root;
  const files = listFiles(root) ?? walk(root, root);
  const indexDir = dirname(options.out);
  mkdirSync(indexDir, { recursive: true });

  if (options.check) {
    if (!existsSync(options.out)) {
      console.log(JSON.stringify({ ok: false, reason: "missing", index: options.out }, null, 2));
      process.exit(1);
    }
    const meta = summary(options.out);
    const head = gitHead(root);
    const ok = meta.head === head;
    console.log(JSON.stringify({ ok, head, built_at: meta.built_at, index: options.out }, null, 2));
    process.exit(ok ? 0 : 1);
  }

  // --if-stale: a checkout whose HEAD the index already describes needs no work.
  if (options.ifStale && existsSync(options.out)) {
    const previous = summary(options.out);
    if (previous.head === gitHead(root)) {
      if (!options.quiet) {
        console.log(JSON.stringify({ ...previous, index: options.out, skipped: true }, null, 2));
      } else {
        console.log(`up to date: ${previous.files} files, ${previous.chunks} chunks`);
      }
      return;
    }
  }

  const temporary = `${options.out}.tmp`;
  rmSync(temporary, { force: true });
  const started = Date.now();
  const db = new DatabaseSync(temporary);
  db.exec("PRAGMA journal_mode=OFF");
  db.exec("PRAGMA synchronous=OFF");
  db.exec("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)");
  db.exec("CREATE TABLE files (path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, sha256 TEXT)");
  db.exec("CREATE TABLE chunks (id INTEGER PRIMARY KEY, path TEXT, heading TEXT, line INTEGER, body TEXT)");
  const tokenize = options.tokenizer === "trigram"
    ? "trigram case_sensitive 0"
    : "unicode61 remove_diacritics 2";
  db.exec(
    `CREATE VIRTUAL TABLE chunks_fts USING fts5(path, heading, body, content='chunks', content_rowid='id', tokenize='${tokenize}')`,
  );

  const insertFile = db.prepare("INSERT OR REPLACE INTO files (path, size, mtime, sha256) VALUES (?, ?, ?, ?)");
  const insertChunk = db.prepare("INSERT INTO chunks (path, heading, line, body) VALUES (?, ?, ?, ?)");
  let indexed = 0;
  let skipped = 0;
  let chunks = 0;
  let bytes = 0;

  db.exec("BEGIN");
  for (const relPath of files) {
    if (!wanted(relPath)) {
      skipped += 1;
      continue;
    }
    const absolute = join(root, relPath);
    let stat;
    try {
      stat = statSync(absolute);
    } catch {
      skipped += 1;
      continue;
    }
    if (!stat.isFile()) continue;
    const text = readText(absolute);
    if (text === null) {
      skipped += 1;
      continue;
    }
    const markdown = /\.(md|markdown)$/i.test(relPath);
    const pieces = chunk(text, markdown);
    if (pieces.length === 0) continue;
    insertFile.run(relPath, stat.size, Math.floor(stat.mtimeMs), createHash("sha256").update(text).digest("hex"));
    for (const piece of pieces) insertChunk.run(relPath, cjkSplit(piece.heading), piece.line, cjkSplit(piece.body));
    indexed += 1;
    chunks += pieces.length;
    bytes += text.length;
  }
  db.exec("INSERT INTO chunks_fts (rowid, path, heading, body) SELECT id, path, heading, body FROM chunks");
  db.exec("INSERT INTO chunks_fts (chunks_fts) VALUES ('optimize')");
  const meta = {
    root,
    head: gitHead(root),
    built_at: new Date().toISOString(),
    tokenizer: options.tokenizer,
    files: String(indexed),
    skipped: String(skipped),
    chunks: String(chunks),
    bytes: String(bytes),
    builder: "1",
  };
  const insertMeta = db.prepare("INSERT INTO meta (key, value) VALUES (?, ?)");
  for (const [key, value] of Object.entries(meta)) insertMeta.run(key, value);
  db.exec("COMMIT");
  db.exec("PRAGMA journal_mode=DELETE");
  db.close();
  renameSync(temporary, options.out);

  const result = {
    ...meta,
    index: options.out,
    index_bytes: statSync(options.out).size,
    build_ms: Date.now() - started,
  };
  if (!options.quiet) console.log(JSON.stringify(result, null, 2));
  else console.log(`${result.files} files, ${result.chunks} chunks, ${result.index_bytes} bytes`);
}

main();
