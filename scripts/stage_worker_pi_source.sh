#!/bin/sh
# Stage the vendored Pi source into the Worker image build context.
#
# The Worker image is built with `docker/worker` as its context, but the engine
# runtime is built from `vendor/upstream-pi` at the repository root (MANIFEST
# K3). This script places exactly the layout `pi-kernel/scripts/pi-build.sh`
# expects under `docker/worker/.pi-source/`, which the Dockerfile COPYs and
# builds in the `pi-source` stage.
#
#   scripts/stage_worker_pi_source.sh            # stage into docker/worker/.pi-source
#   scripts/stage_worker_pi_source.sh --clean    # remove the staging dir
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/.." && pwd)
dest=$repo/docker/worker/.pi-source

if [ "${1:-}" = "--clean" ]; then
  rm -rf "$dest"
  exit 0
fi

vendor=$repo/vendor/upstream-pi
build=$repo/pi-kernel/build
[ -d "$vendor" ] || { printf 'stage: %s is missing (run pi-kernel/scripts/pi-vendor.sh)\n' "${vendor#$repo/}" >&2; exit 1; }
[ -f "$build/package-lock.json" ] || { printf 'stage: %s/package-lock.json is missing\n' "${build#$repo/}" >&2; exit 1; }

rm -rf "$dest"
mkdir -p "$dest/pi-kernel/build" "$dest/pi-kernel/scripts" "$dest/pi-kernel/rag" "$dest/pi-kernel/skills" "$dest/pi-kernel/kb" "$dest/vendor/upstream-pi"
# `cp`, not `rsync`: the destination was just wiped, so there is nothing to prune.
cp -a "$vendor/." "$dest/vendor/upstream-pi/"
cp "$repo/pi-kernel/pi.lock.json" "$dest/pi-kernel/pi.lock.json"
cp "$build/package.json" "$build/package-lock.json" "$dest/pi-kernel/build/"
cp "$repo/pi-kernel/scripts/pi-build.sh" "$repo/pi-kernel/scripts/pi-sync.sh" "$dest/pi-kernel/scripts/"
cp "$repo/pi-kernel/rag/build-index.mjs" "$repo/pi-kernel/rag/knowledge-search.ts" \
   "$repo/pi-kernel/rag/prune-indexed.mjs" "$dest/pi-kernel/rag/"
cp -a "$repo/pi-kernel/skills/." "$dest/pi-kernel/skills/"
# The project's own CTF notes (RAG corpus `project-kb`): small, tracked, and
# grown from real runs, so every image build carries the latest set.
cp -a "$repo/pi-kernel/kb/." "$dest/pi-kernel/kb/"
printf 'stage: pi source staged at %s (%s)\n' "${dest#$repo/}" "$(du -sh "$dest" | cut -f1)"
