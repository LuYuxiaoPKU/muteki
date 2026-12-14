#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BASE_IMAGE="${MUTEKI_ARENA_BASE_IMAGE:-muteki-worker-slim-base:latest}"
TAG="${1:-muteki-arena-harness:latest}"

if ! docker image inspect "$BASE_IMAGE" >/dev/null 2>&1; then
  if [ "$BASE_IMAGE" = "muteki-worker-slim-base:latest" ]; then
    echo ">> slim base missing; building $BASE_IMAGE"
    "$HERE/build-slim-base.sh" "$BASE_IMAGE"
  else
    echo "base image not found: $BASE_IMAGE" >&2
    exit 1
  fi
fi

docker build --platform linux/amd64 \
  --build-arg "BASE_IMAGE=${BASE_IMAGE}" \
  --load \
  -t "$TAG" \
  "$HERE"

echo ">> built ${TAG} from ${BASE_IMAGE}"
