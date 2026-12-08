#!/bin/sh
# Re-apply the "pi-only" deletions after `git merge upstream/main`.
#
# An upstream merge usually leaves deleted-then-updated files in a conflicted or
# reverted state. This replays pi-kernel/deletions.txt so the tree converges
# back to pi-only without hand-editing.
#
#   replay-deletions.sh --check   # list what is still present, change nothing
#   replay-deletions.sh           # delete what is present and stage it
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/../.." && pwd)
list=$here/../deletions.txt

[ -f "$list" ] || { printf 'missing %s\n' "$list" >&2; exit 1; }

mode=${1:-apply}
removed=0
missing=0

while IFS= read -r path; do
  case "$path" in ''|'#'*) continue ;; esac
  if [ -e "$repo/$path" ] || [ -L "$repo/$path" ]; then
    if [ "$mode" = "--check" ]; then
      printf 'present: %s\n' "$path"
    else
      git -C "$repo" rm -r --quiet --ignore-unmatch -- "$path" >/dev/null 2>&1 \
        || rm -rf "${repo:?}/$path"
      printf 'deleted: %s\n' "$path"
    fi
    removed=$((removed + 1))
  else
    missing=$((missing + 1))
  fi
done < "$list"

if [ "$mode" = "--check" ]; then
  printf '%s path(s) still present; %s already gone\n' "$removed" "$missing"
  [ "$removed" -eq 0 ]
else
  printf 'replay-deletions: removed %s path(s), %s already gone\n' "$removed" "$missing"
  printf 'next: pi-kernel/scripts/verify-single-engine.sh\n'
fi
