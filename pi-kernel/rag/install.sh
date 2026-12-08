#!/bin/sh
# Build the knowledge index the kernel agent's `knowledge_search` tool reads.
#
# The index covers this project — every tracked file plus untracked-but-not-
# ignored ones — and is built with the kernel's own node, so a fresh clone needs
# nothing but this command. The launcher (`pi-home/bin/pi`) loads the extension
# and points at the index by itself; there is no second step and no config file.
#
#   pi-kernel/rag/install.sh              # build or refresh the index
#   pi-kernel/rag/install.sh --check      # report status, build nothing
#   pi-kernel/rag/install.sh --force      # rebuild even when HEAD matches
#   pi-kernel/rag/install.sh --root DIR   # index another project instead
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/../.." && pwd)
home_dir=$repo/pi-kernel/pi-home
builder=$here/build-index.mjs

usage() { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; }

check=0
force=0
source_root=$repo
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --check) check=1 ;;
    --force) force=1 ;;
    --root) shift; source_root=$(CDPATH= cd -- "${1:?--root needs a directory}" && pwd) ;;
    *) usage; exit 2 ;;
  esac
  shift
done

# The kernel's node is the one that will run the query path too, so prefer it.
find_node() {
  for candidate in "$home_dir/node/bin" "${PI_KERNEL_NODE:-}" \
    "$(dirname -- "$(command -v node 2>/dev/null || true)" 2>/dev/null)"; do
    [ -n "$candidate" ] && [ -x "$candidate/node" ] && { printf '%s\n' "$candidate"; return 0; }
  done
  return 1
}

node_bin=$(find_node) || {
  printf 'rag: no node found; run pi-kernel/scripts/pi-build.sh first or set PI_KERNEL_NODE\n' >&2
  exit 1
}
"$node_bin/node" -e 'require("node:sqlite")' 2>/dev/null || {
  printf 'rag: %s is older than node 22.5 (node:sqlite is required)\n' "$node_bin" >&2
  exit 1
}

index=$home_dir/rag/index.sqlite
mkdir -p "$home_dir/rag"

# The extension travels with the release (pi-build.sh copies it there). Refresh
# that copy and the launcher, so a checkout that predates this feature — or an
# edited extension — needs no rebuild of pi itself.
current=$home_dir/install/current-version
if [ -f "$current" ]; then
  version=$(head -1 "$current")
  release=$home_dir/install/releases/$version
  if [ -d "$release" ]; then
    mkdir -p "$release/extras/rag"
    cp "$builder" "$here/knowledge-search.ts" "$release/extras/rag/"
    sh "$repo/pi-kernel/scripts/pi-sync.sh" --use "$version" >/dev/null 2>&1 || true
  fi
fi

if [ "$check" -eq 1 ]; then
  exec "$node_bin/node" --no-warnings "$builder" --root "$source_root" --out "$index" --check
fi

if [ ! -x "$home_dir/bin/pi" ] && [ "$source_root" = "$repo" ]; then
  printf 'rag: the kernel pi is not built yet; running pi-kernel/scripts/pi-build.sh first\n' >&2
  sh "$repo/pi-kernel/scripts/pi-build.sh" >&2
fi

printf 'rag: indexing %s\n' "$source_root" >&2
if [ "$force" -eq 1 ]; then
  "$node_bin/node" --no-warnings "$builder" --root "$source_root" --out "$index"
else
  "$node_bin/node" --no-warnings "$builder" --root "$source_root" --out "$index" --if-stale
fi

"$node_bin/node" --no-warnings --input-type=commonjs - "$index" "$source_root" <<'NODE'
const { DatabaseSync } = require("node:sqlite");
const { spawnSync } = require("node:child_process");
const [index, root] = process.argv.slice(2);
const db = new DatabaseSync(index, { readOnly: true });
const meta = Object.fromEntries(db.prepare("SELECT key, value FROM meta").all().map((r) => [r.key, r.value]));
const head = spawnSync("git", ["-C", root, "rev-parse", "--short=12", "HEAD"], { encoding: "utf8" });
const current = head.status === 0 ? head.stdout.trim() : "unknown";
const hit = db.prepare("SELECT c.path, c.line FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ? LIMIT 1").get('"runtime"');
console.log(`rag: files=${meta.files} chunks=${meta.chunks} built_at=${meta.built_at} head=${meta.head}${current !== meta.head ? ` (working tree is at ${current})` : ""}`);
console.log(`rag: sample ${hit ? `${hit.path}:${hit.line}` : "(no hit)"}`);
db.close();
NODE

printf 'rag: index   = %s\n' "$index" >&2
printf 'rag: loaded  = every pi started through %s (PI_KERNEL_RAG_OFF=1 disables it)\n' "$home_dir/bin/pi" >&2
printf 'rag: refresh = %s --force\n' "$here/install.sh" >&2
