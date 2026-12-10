// Keep only what an index can point at: delete, under <root>, every file the
// index does not cover, then remove the directories that became empty.
//
// The Worker image copies a corpus into a stage, indexes it, and ships the
// result; without this it would also ship the wordlists and binaries that the
// index deliberately skipped. The guards below exist because this deletes: the
// root must be an absolute path with at least two segments and cannot be a
// filesystem or home root.
//
//   node prune-indexed.mjs <index.sqlite> <root> [--dry-run]
import { DatabaseSync } from "node:sqlite";
import { lstatSync, readdirSync, rmdirSync, unlinkSync } from "node:fs";
import { join, resolve, sep } from "node:path";

const [indexPath, rootArg, flag] = process.argv.slice(2);
const dryRun = flag === "--dry-run";

if (!indexPath || !rootArg) {
  console.error("usage: prune-indexed.mjs <index.sqlite> <root> [--dry-run]");
  process.exit(2);
}
const root = resolve(rootArg);
const segments = root.split(sep).filter(Boolean);
if (!rootArg.startsWith(sep)) {
  console.error(`prune: refusing a relative root: ${rootArg}`);
  process.exit(2);
}
if (segments.length < 2) {
  console.error(`prune: refusing to prune ${root} (needs an absolute path with depth >= 2)`);
  process.exit(2);
}
if (["/", "/home", "/tmp", "/usr", "/opt", "/var"].includes(root)) {
  console.error(`prune: refusing to prune ${root}`);
  process.exit(2);
}

const db = new DatabaseSync(indexPath, { readOnly: true });
const keep = new Set(
  db
    .prepare("SELECT path FROM files")
    .all()
    .map((row) => row.path)
    .filter((path) => path.startsWith(`${root}/`)),
);
db.close();
if (keep.size === 0) {
  console.error(`prune: the index covers nothing under ${root}; refusing to delete everything`);
  process.exit(1);
}

let removedFiles = 0;
let removedBytes = 0;
let removedDirs = 0;

// Returns whether anything is left in `dir` (a kept file, or a subdirectory
// that kept something), so the caller knows whether the directory can go.
function walk(dir) {
  let survives = false;
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (walk(path)) {
        survives = true;
      } else {
        removedDirs += 1;
        if (!dryRun) rmdirSync(path);
      }
      continue;
    }
    if (keep.has(path)) {
      survives = true;
      continue;
    }
    // `lstat`, not `stat`: a corpus may hold a symlink whose target is not part
    // of it (a submodule checkout, a link into another tree), and looking
    // through it would fail on a link that is simply not ours.
    const info = lstatSync(path);
    if (!info.isFile()) {
      // A symlink or a device: not ours to delete, and it keeps the dir alive.
      survives = true;
      continue;
    }
    removedBytes += info.size;
    if (!dryRun) unlinkSync(path);
    removedFiles += 1;
  }
  return survives;
}

walk(root);
console.log(
  JSON.stringify({
    root,
    kept: keep.size,
    removed_files: removedFiles,
    removed_bytes: removedBytes,
    removed_dirs: removedDirs,
    dry_run: dryRun,
  }),
);
