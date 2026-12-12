#!/usr/bin/env bash
set -euo pipefail

REPO_IMAGE="${1:-muteki-worker}"
host_arch="$(uname -m)"
case "$host_arch" in
  arm64|aarch64) host_arch=arm64 ;;
  x86_64|amd64) host_arch=amd64 ;;
esac
ARCH="${2:-$host_arch}"
case "$ARCH" in
  amd64|arm64) ;;
  *) echo "unsupported architecture: $ARCH" >&2; exit 2 ;;
esac
TAG="${REPO_IMAGE}:latest"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
python3 "$REPO/scripts/prepare_worker_capabilities.py"
# The engine runtime is built from the vendored source inside the image, so the
# source has to be in the build context (the context stays docker/worker).
"$REPO/scripts/stage_worker_pi_source.sh"
# The CTF knowledge base is a host corpus (pi-kernel/RAG.md): too large to copy
# into the build context, so it travels as a named build context, or as an empty
# directory when there is none. MUTEKI_CTF_KB names the tree; WORKER_CTF_KB=0 in
# the environment skips it even when present.
ctf_kb_cleanup=
trap '"$REPO/scripts/stage_worker_pi_source.sh" --clean; [ -z "$ctf_kb_cleanup" ] || rm -rf "$ctf_kb_cleanup"' EXIT
ctf_kb="${MUTEKI_CTF_KB:-$HOME/ctf-kb}"
worker_ctf_kb=1
if [ "${WORKER_CTF_KB:-1}" = "0" ] || [ ! -d "$ctf_kb" ]; then
  echo ">> no CTF knowledge base at $ctf_kb; building the Worker without it" >&2
  ctf_kb_cleanup="$(mktemp -d)"
  ctf_kb="$ctf_kb_cleanup"
  worker_ctf_kb=0
else
  echo ">> CTF knowledge base: $ctf_kb"
fi

echo ">> [1/3] cross-compiling runtime-agent (linux/$ARCH, static)..."
RUNTIME_AGENT="$HERE/runtime_agent-$ARCH"
if command -v go >/dev/null 2>&1; then
  CGO_ENABLED=0 GOOS=linux GOARCH="$ARCH" \
    go build -C "$REPO/cmd/runtime-agent" -trimpath -ldflags="-s -w" \
      -o "$RUNTIME_AGENT" .
else
  # A machine that can only reach a mirror names the Go image it already holds.
  go_image="${MUTEKI_GO_IMAGE:-golang:latest}"
  echo ">> host Go unavailable; compiling with $go_image..."
  docker run --rm \
    --user "$(id -u):$(id -g)" \
    -e CGO_ENABLED=0 -e GOOS=linux -e GOARCH="$ARCH" \
    -e GOCACHE=/tmp/go-cache -e GOMODCACHE=/tmp/go-mod \
    -v "$REPO:/src" -w /src/cmd/runtime-agent \
    "$go_image" \
    go build -trimpath -ldflags="-s -w" \
      -o "/src/docker/worker/runtime_agent-$ARCH" .
fi
ls -la "$RUNTIME_AGENT"
file "$RUNTIME_AGENT" 2>/dev/null || true

echo ">> [2/3] docker build --platform linux/$ARCH --load -t $TAG $HERE ..."
build_args=()
build_net=()
# A proxy that listens on the host's own loopback is out of reach from a build
# container: `MUTEKI_BUILD_NETWORK=host` runs the steps in the host's network
# namespace instead, where `127.0.0.1` is already the host and nothing has to be
# rewritten.
proxy_host=host.docker.internal
if [ "${MUTEKI_BUILD_NETWORK:-}" = "host" ]; then
  build_net=(--network host --allow network.host)
  proxy_host=127.0.0.1
fi
http_proxy_value="${http_proxy:-${HTTP_PROXY:-}}"
https_proxy_value="${https_proxy:-${HTTPS_PROXY:-}}"
all_proxy_value="${all_proxy:-${ALL_PROXY:-}}"
for proxy_name in HTTP_PROXY http_proxy; do
  if [[ -n "$http_proxy_value" ]]; then
    proxy_value="${http_proxy_value//127.0.0.1/$proxy_host}"
    proxy_value="${proxy_value//localhost/$proxy_host}"
    build_args+=(--build-arg "${proxy_name}=${proxy_value}")
  fi
done
for proxy_name in HTTPS_PROXY https_proxy; do
  if [[ -n "$https_proxy_value" ]]; then
    proxy_value="${https_proxy_value//127.0.0.1/$proxy_host}"
    proxy_value="${proxy_value//localhost/$proxy_host}"
    build_args+=(--build-arg "${proxy_name}=${proxy_value}")
  fi
done
for proxy_name in ALL_PROXY all_proxy; do
  if [[ -n "$all_proxy_value" ]]; then
    proxy_value="${all_proxy_value//127.0.0.1/$proxy_host}"
    proxy_value="${proxy_value//localhost/$proxy_host}"
    build_args+=(--build-arg "${proxy_name}=${proxy_value}")
  fi
done
no_proxy_value="${no_proxy:-${NO_PROXY:-}}"
for no_proxy_name in NO_PROXY no_proxy; do
  if [[ -n "$no_proxy_value" ]]; then
    build_args+=(--build-arg "${no_proxy_name}=${no_proxy_value}")
  fi
done
if [[ -n "${MUTEKI_NODE_MIRROR:-}" ]]; then
  build_args+=(--build-arg "NODE_MIRROR=${MUTEKI_NODE_MIRROR}")
fi
if [[ -n "${MUTEKI_KALI_MIRROR:-}" ]]; then
  build_args+=(--build-arg "KALI_MIRROR=${MUTEKI_KALI_MIRROR}")
fi
if [[ -n "${MUTEKI_NPM_REGISTRY:-}" ]]; then
  build_args+=(--build-arg "NPM_REGISTRY=${MUTEKI_NPM_REGISTRY}")
fi
if [[ -n "${MUTEKI_PIP_INDEX_URL:-}" ]]; then
  build_args+=(--build-arg "PIP_INDEX_URL=${MUTEKI_PIP_INDEX_URL}")
fi
# The base image is pinned by digest, and a machine that cannot reach Docker Hub
# has to hold it under another name — a mirror reference, for instance. Either
# way the digest is the identity.
if [[ -n "${MUTEKI_KALI_IMAGE:-}" ]]; then
  build_args+=(--build-arg "KALI_IMAGE=${MUTEKI_KALI_IMAGE}")
fi
# The project's own notes (corpus `project-kb`) are in the source and are built
# into every image; this only turns them off.
if [[ -n "${MUTEKI_PROJECT_KB:-}" ]]; then
  build_args+=(--build-arg "WORKER_PROJECT_KB=${MUTEKI_PROJECT_KB}")
fi
# The CTF corpus ships whole by default; MUTEKI_CTF_KB_PRUNE=1 prunes it back to
# the indexed files for a deployment that has to stay lean.
if [[ -n "${MUTEKI_CTF_KB_PRUNE:-}" ]]; then
  build_args+=(--build-arg "WORKER_CTF_KB_PRUNE=${MUTEKI_CTF_KB_PRUNE}")
fi
# `--pull` is what makes a build pick up a fresher base, and it is also what
# fails on a machine that can only reach a mirror. Opting out is explicit.
pull_flag=--pull
if [ "${MUTEKI_NO_PULL:-0}" = "1" ]; then pull_flag=; fi
docker build $pull_flag --platform "linux/$ARCH" --load \
  "${build_net[@]}" \
  "${build_args[@]}" \
  --build-context "ctf-kb-src=$ctf_kb" \
  --build-arg "WORKER_CTF_KB=$worker_ctf_kb" \
  -t "$TAG" "$HERE"

echo ">> [3/3] verifying nine container engines + core tools..."
"$REPO/scripts/verify_worker_image.sh" --image "$TAG" --variant curated --platform "linux/$ARCH" \
  --versions-file "$HERE/.last-engine-versions.txt"
echo ">> done: $TAG; 9 engines + core tools verified (local helper only — formal release uses release-images.yml)"
