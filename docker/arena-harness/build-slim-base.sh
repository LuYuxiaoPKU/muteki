#!/usr/bin/env bash
# Build a flattened, competition-sized base image from the local full worker.
#
# The full muteki-worker image carries the complete ~6.3 GB CTF corpus and its
# ~2.3 GB FTS index plus the full Kali toolchain, which is too heavy for the
# competition's 10 GiB runtime storage.  This flattens the filesystem after
# dropping the bulk third-party corpus and the optional hashcat/OpenCL/LLVM
# stack; the kernel's own project notes and the curated payload/PoC/nuclei
# corpus remain indexed for knowledge_search.  The harness entrypoint is then
# layered on by docker/arena-harness/Dockerfile.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_IMAGE="${MUTEKI_WORKER_IMAGE:-muteki-worker:latest}"
SLIM_IMAGE="${1:-muteki-worker-slim-base:latest}"

if ! docker image inspect "$BASE_IMAGE" >/dev/null 2>&1; then
  echo "base image not found: $BASE_IMAGE" >&2
  exit 1
fi

NAME="muteki-slim-base-$$"
cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo ">> starting preparation container from $BASE_IMAGE"
docker run -d --name "$NAME" --entrypoint /bin/sleep "$BASE_IMAGE" 3600 >/dev/null

echo ">> dropping bulk corpus and optional hashcat/OpenCL/LLVM stack"
docker exec "$NAME" sh -c '
  rm -rf /home/kali/ctf-kb /home/kali/knowledge/ctf-kb.sqlite
  rm -rf /usr/share/doc /usr/share/man /usr/share/info /var/cache/apt /var/lib/apt/lists
  apt-get purge -y \
    hashcat hashcat-data pocl-opencl-icd libpocl2t64 libpocl2-common \
    clang-21 llvm-21-linker-tools llvm-spirv-21 libllvmspirvlib21.1 \
    libclang-cpp21 libclang1-21 libclang-common-21-dev libllvm21 >/dev/null
  apt-get autoremove -y >/dev/null
  rm -rf /var/cache/apt /var/lib/apt/lists
  chown -R kali:kali /home/kali/knowledge
  chmod -R a+rX /home/kali/knowledge
'

echo ">> flattening image"
docker stop "$NAME" >/dev/null
docker export "$NAME" | docker import - "$SLIM_IMAGE"
echo ">> built $SLIM_IMAGE"
docker image inspect "$SLIM_IMAGE" --format 'id={{.Id}} size_bytes={{.Size}}'
