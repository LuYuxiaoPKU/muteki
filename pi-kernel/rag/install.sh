#!/bin/sh
# Build the knowledge indexes the kernel agent's `knowledge_search` tool reads.
#
# The project index covers this checkout — every tracked file plus
# untracked-but-not-ignored ones — and is built with the kernel's own node, so a
# fresh clone needs nothing but this command. Extra corpora (a local knowledge
# base, a corpus of notes) are registered with `--corpus` and indexed the same
# way. The launcher (`pi-home/bin/pi`) loads the extension and points it at every
# configured index by itself; there is no second step and no config file to edit.
#
#   pi-kernel/rag/install.sh                    # build or refresh every index
#   pi-kernel/rag/install.sh --check            # report status, build nothing
#   pi-kernel/rag/install.sh --force            # rebuild even when HEAD matches
#   pi-kernel/rag/install.sh --root DIR         # index another project instead
#   pi-kernel/rag/install.sh --corpus label=dir[:skip1,skip2]
#   pi-kernel/rag/install.sh --drop-corpus label
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/../.." && pwd)
home_dir=$repo/pi-kernel/pi-home
builder=$here/build-index.mjs
rag_dir=$home_dir/rag
corpora_file=$rag_dir/corpora.tsv
indexes_file=$rag_dir/indexes.txt

usage() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; }

check=0
force=0
source_root=$repo
add_corpora=
drop_corpora=
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --check) check=1 ;;
    --force) force=1 ;;
    --root) shift; source_root=$(CDPATH= cd -- "${1:?--root needs a directory}" && pwd) ;;
    --corpus) shift; add_corpora="$add_corpora${add_corpora:+
}${1:?--corpus needs label=dir}" ;;
    --drop-corpus) shift; drop_corpora="$drop_corpora ${1:?--drop-corpus needs a label}" ;;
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

mkdir -p "$rag_dir"
# Corpora this checkout registers for itself travel in the repository, so a
# fresh clone gets them without a manual `--corpus` line. The local corpora.tsv
# stays the machine's own record: a label dropped with `--drop-corpus` is
# remembered in corpora.dropped and never re-added here.
dropped_file=$rag_dir/corpora.dropped
defaults_file=$here/corpora.defaults.tsv
if [ "$source_root" = "$repo" ] && [ -f "$defaults_file" ]; then
  while IFS="$(printf '\t')" read -r label default_dir default_skip; do
    case "$label" in ''|'#'*) continue ;; esac
    if [ -f "$dropped_file" ] && grep -qxF -- "$label" "$dropped_file"; then continue; fi
    if [ -f "$corpora_file" ] && cut -f1 "$corpora_file" | grep -qxF -- "$label"; then continue; fi
    default_dir=$(CDPATH= cd -- "$repo/$default_dir" && pwd) || {
      printf 'rag: corpus default %s points at a missing directory\n' "$label" >&2
      continue
    }
    printf '%s\t%s\t%s\n' "$label" "$default_dir" "$default_skip" >> "$corpora_file"
  done < "$defaults_file"
fi
: > "$corpora_file.tmp"
if [ -f "$corpora_file" ]; then cat "$corpora_file" >> "$corpora_file.tmp"; fi
for entry in $drop_corpora; do
  awk -F'\t' -v label="$entry" '$1 != label' "$corpora_file.tmp" > "$corpora_file.next"
  mv "$corpora_file.next" "$corpora_file.tmp"
  printf '%s\n' "$entry" >> "$dropped_file"
done
if [ -n "$add_corpora" ]; then
  printf '%s\n' "$add_corpora" | while IFS= read -r spec; do
    [ -n "$spec" ] || continue
    label=${spec%%=*}
    rest=${spec#*=}
    dir=${rest%%:*}
    skip=
    [ "$rest" = "$dir" ] || skip=${rest#*:}
    case "$label" in ""|*[!A-Za-z0-9._-]*) printf 'rag: invalid corpus label: %s\n' "$label" >&2; exit 2 ;; esac
    dir=$(CDPATH= cd -- "$dir" && pwd) || { printf 'rag: no such corpus directory: %s\n' "$dir" >&2; exit 2; }
    awk -F'\t' -v label="$label" '$1 != label' "$corpora_file.tmp" > "$corpora_file.next"
    printf '%s\t%s\t%s\n' "$label" "$dir" "$skip" >> "$corpora_file.next"
    mv "$corpora_file.next" "$corpora_file.tmp"
    # Registering a label by hand undoes an earlier --drop-corpus.
    if [ -f "$dropped_file" ]; then
      grep -vxF -- "$label" "$dropped_file" > "$dropped_file.next" || true
      mv "$dropped_file.next" "$dropped_file"
    fi
  done
fi
mv "$corpora_file.tmp" "$corpora_file"

# The extension travels with the release (pi-build.sh copies it there). Refresh
# that copy and the launcher, so a checkout that predates this feature — or an
# edited extension — needs no rebuild of pi itself.
current=$home_dir/install/current-version
if [ -f "$current" ]; then
  version=$(head -1 "$current")
  release=$home_dir/install/releases/$version
  if [ -d "$release" ]; then
    mkdir -p "$release/extras/rag" "$release/extras/skills"
    cp "$builder" "$here/knowledge-search.ts" "$release/extras/rag/"
    cp -a "$repo/pi-kernel/skills/." "$release/extras/skills/"
    sh "$repo/pi-kernel/scripts/pi-sync.sh" --use "$version" >/dev/null 2>&1 || true
  fi
fi

build_one() { # build_one <label> <file> <dir> <skip> [absolute]
  label=$1
  file=$2
  dir=$3
  skip=$4
  absolute=${5:-}
  set -- --root "$dir" --out "$file" --label "$label"
  # A corpus outside this checkout is not reachable by a relative path, so its
  # hits must open directly.
  [ "$absolute" = absolute ] && set -- "$@" --paths absolute
  if [ -n "$skip" ]; then
    old_ifs=$IFS
    IFS=,
    for name in $skip; do set -- "$@" --exclude "$name"; done
    IFS=$old_ifs
  fi
  if [ "$force" -eq 1 ]; then
    "$node_bin/node" --no-warnings "$builder" "$@"
  else
    "$node_bin/node" --no-warnings "$builder" "$@" --if-stale
  fi
}

if [ "$check" -eq 1 ]; then
  status=0
  "$node_bin/node" --no-warnings "$builder" --root "$source_root" --out "$rag_dir/index.sqlite" --exclude pi-kernel/kb --check || status=1
  while IFS="$(printf '\t')" read -r label dir skip; do
    [ -n "$label" ] || continue
    printf '%s: ' "$label"
    "$node_bin/node" --no-warnings "$builder" --root "$dir" --out "$rag_dir/$label.sqlite" --check || status=1
  done < "$corpora_file"
  exit "$status"
fi

if [ ! -x "$home_dir/bin/pi" ] && [ "$source_root" = "$repo" ]; then
  printf 'rag: the kernel pi is not built yet; running pi-kernel/scripts/pi-build.sh first\n' >&2
  sh "$repo/pi-kernel/scripts/pi-build.sh" >&2
fi

printf 'rag: indexing project %s\n' "$source_root" >&2
# The notes under pi-kernel/kb are the project-kb corpus; indexing them twice
# puts every note in half the result slots.
build_one project "$rag_dir/index.sqlite" "$source_root" "pi-kernel/kb"

corpora_lines=$indexes_file.corpora
: > "$corpora_lines"
while IFS="$(printf '\t')" read -r label dir skip; do
  [ -n "$label" ] || continue
  printf 'rag: indexing corpus %s (%s)\n' "$label" "$dir" >&2
  build_one "$label" "$rag_dir/$label.sqlite" "$dir" "$skip" absolute
  printf '%s\t%s\n' "$label" "$rag_dir/$label.sqlite" >> "$corpora_lines"
done < "$corpora_file"
# The project's own notes answer a challenge more sharply than the big host
# corpus does, and `knowledge_search` merges corpora in the order this file
# lists them: notes second, right after the project index.
printf 'project\t%s\n' "$rag_dir/index.sqlite" > "$indexes_file.tmp"
tab=$(printf '\t')
if grep -q "^project-kb$tab" "$corpora_lines"; then
  grep "^project-kb$tab" "$corpora_lines" >> "$indexes_file.tmp"
  grep -v "^project-kb$tab" "$corpora_lines" >> "$indexes_file.tmp"
else
  cat "$corpora_lines" >> "$indexes_file.tmp"
fi
rm -f "$corpora_lines"
mv "$indexes_file.tmp" "$indexes_file"

"$node_bin/node" --no-warnings --input-type=commonjs - "$indexes_file" "$source_root" <<'NODE'
const { DatabaseSync } = require("node:sqlite");
const { spawnSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const [listFile, root] = process.argv.slice(2);
const head = spawnSync("git", ["-C", root, "rev-parse", "--short=12", "HEAD"], { encoding: "utf8" });
const current = head.status === 0 ? head.stdout.trim() : "unknown";
let bytes = 0;
for (const line of readFileSync(listFile, "utf8").split("\n")) {
  if (!line.trim()) continue;
  const [label, path] = line.split("\t");
  const db = new DatabaseSync(path, { readOnly: true });
  const meta = Object.fromEntries(db.prepare("SELECT key, value FROM meta").all().map((r) => [r.key, r.value]));
  const hit = db.prepare("SELECT c.path, c.line FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ? LIMIT 1").get('"runtime"');
  console.log(`rag: ${label.padEnd(10)} files=${meta.files} chunks=${meta.chunks} built_at=${meta.built_at} head=${meta.head}${meta.head !== "unknown" && current !== meta.head ? ` (working tree at ${current})` : ""}`);
  console.log(`rag: ${"".padEnd(10)} sample ${hit ? `${hit.path}:${hit.line}` : "(no hit)"}`);
  db.close();
  bytes += require("node:fs").statSync(path).size;
}
console.log(`rag: ${"".padEnd(10)} total ${(bytes / 1e6).toFixed(1)} MB`);
NODE

printf 'rag: indexes = %s\n' "$indexes_file" >&2
printf 'rag: loaded  = every pi started through %s (PI_KERNEL_RAG_OFF=1 disables it)\n' "$home_dir/bin/pi" >&2
printf 'rag: refresh = %s --force\n' "$here/install.sh" >&2
