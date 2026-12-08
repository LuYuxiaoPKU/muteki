#!/bin/sh
# Build the kernel-owned Pi runtime from vendor/upstream-pi.
#
# Usage:
#   pi-build.sh                 # build the version pinned in pi-kernel/pi.lock.json
#   pi-build.sh --clean         # discard the build scratch dir first
#   pi-build.sh --keep-scratch  # leave pi-home/build/<version> in place for debugging
#
# Output: pi-home/install/releases/<version>/, switched live by
# `pi-sync.sh --use <version>`. The build never touches the network except for
# the one `npm ci` that fetches the pinned dependency tree.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
home_dir=$root/pi-kernel/pi-home
lock=$root/pi-kernel/pi.lock.json
vendor=$root/vendor/upstream-pi
harness=$root/pi-kernel/build

# Build order is upstream's (`package.json` `build`), minus `evals`: nothing in
# the coding-agent chain imports it (see vendor/upstream-pi/VENDOR.md).
PACKAGES="telemetry schema chord tui codemode mcp ai durable env agent coding-agent"

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; }

# The build runs inside the Worker image too, where only node is guaranteed:
# JSON is parsed with node, and the tree is copied with `cp`, not `rsync`.
lock_value() { # lock_value <dotted.key>
  "$node_bin/node" -e '
    const fs = require("node:fs");
    const [file, path] = process.argv.slice(1);
    let value = JSON.parse(fs.readFileSync(file, "utf8"));
    for (const part of path.split(".")) {
      if (value === null || typeof value !== "object" || !(part in value)) {
        console.error(`pi.lock.json has no ${path}`);
        process.exit(1);
      }
      value = value[part];
    }
    process.stdout.write(String(value));
  ' "$lock" "$1"
}

# The node that will run the built bundle. It is recorded in pi-home/node-path,
# which the launcher prepends to PATH, so a host without a global node still runs.
find_node() {
  recorded=$(cat "$home_dir/node-path" 2>/dev/null || true)
  case "$recorded" in
    "") ;;
    /*) ;;
    *) recorded=$home_dir/$recorded ;;
  esac
  for candidate in "${PI_KERNEL_NODE:-}" "$recorded" \
    "$(dirname -- "$(command -v node 2>/dev/null || true)" 2>/dev/null)"; do
    [ -n "$candidate" ] && [ -x "$candidate/node" ] && { printf '%s\n' "$candidate"; return 0; }
  done
  return 1
}

node_version_ok() { # node_version_ok <bindir>
  "$1/node" -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||(a===22&&b>=19)?0:1)'
}

main() {
  node_bin=$(find_node) || { printf 'pi-build: node >= 22.19 is required (set PI_KERNEL_NODE)\n' >&2; exit 1; }
  node_version_ok "$node_bin" || { printf 'pi-build: %s is older than node 22.19\n' "$node_bin" >&2; exit 1; }
  PATH=$node_bin:$PATH
  export PATH

  version=$(lock_value version)
  commit=$(lock_value source.commit)

  [ -d "$vendor" ] || {
    printf 'pi-build: %s is missing. Run pi-kernel/scripts/pi-vendor.sh first.\n' "${vendor#$root/}" >&2
    exit 1
  }
  [ -f "$harness/package.json" ] || { printf 'pi-build: %s/package.json is missing\n' "${harness#$root/}" >&2; exit 1; }

  scratch=$home_dir/build/$version
  stage=$home_dir/build/stage-$version
  release=$home_dir/install/releases/$version

  if [ "$clean" -eq 1 ]; then rm -rf "$scratch"; fi
  rm -rf "$stage" "$release.tmp"
  mkdir -p "$home_dir/install/releases" "$home_dir/tmp"

  printf '== vendor -> scratch\n' >&2
  # A fresh copy every time: `cp` (the Worker image has no rsync) cannot prune
  # stale files, so the scratch tree starts empty.
  rm -rf "$scratch"
  mkdir -p "$scratch" "$stage"
  cp -a "$vendor/." "$scratch/"
  cp "$harness/package.json" "$scratch/package.json"
  # `--legacy-peer-deps`: npm's peer-set builder crashes on this workspace graph
  # (`Cannot read properties of null (reading 'edgesOut')` in arborist's
  # #loadPeerSet). Peer ranges here belong to dev tooling (vitest, react types)
  # and every package that needs one declares it as a dev dependency anyway.
  if [ -f "$harness/package-lock.json" ]; then
    cp "$harness/package-lock.json" "$scratch/package-lock.json"
    printf '== npm ci\n' >&2
    ( cd "$scratch" && npm ci --no-audit --no-fund --ignore-scripts --legacy-peer-deps --loglevel=error )
  else
    printf '== npm install (no pinned lock yet — commit pi-kernel/build/package-lock.json afterwards)\n' >&2
    ( cd "$scratch" && npm install --no-audit --no-fund --ignore-scripts --legacy-peer-deps --loglevel=error )
    cp "$scratch/package-lock.json" "$harness/package-lock.json"
  fi

  for pkg in $PACKAGES; do
    printf '== build %s\n' "$pkg" >&2
    # `pi-ai`'s default build regenerates provider data from models.dev;
    # `build:offline` compiles the committed data instead. The vendored tree has
    # no data (it is generated, not committed upstream), so seed it from the
    # same version's published package — the bytes upstream's own release ships.
    if [ "$pkg" = ai ]; then
      data=$scratch/packages/ai/src/providers/data
      if [ ! -d "$data" ] || [ -z "$(ls -A "$data" 2>/dev/null)" ]; then
        printf '== seed pi-ai provider data from the published %s\n' "$version" >&2
        seed=$home_dir/build/model-data-$version
        rm -rf "$seed" && mkdir -p "$seed"
        ( cd "$seed" && npm pack "@earendil-works/pi-ai@$version" --silent >/dev/null && tar -xzf ./*.tgz )
        [ -d "$seed/package/dist/providers/data" ] || {
          printf 'pi-build: %s/package/dist/providers/data is missing\n' "$seed" >&2
          exit 1
        }
        mkdir -p "$data"
        cp -a "$seed/package/dist/providers/data/." "$data/"
        rm -rf "$seed"
      fi
      script=build:offline
    else
      script=build
    fi
    ( cd "$scratch/packages/$pkg" && npm run "$script" )
  done

  bundle=$scratch/packages/coding-agent/dist/bundle/cli.js
  [ -f "$bundle" ] || { printf 'pi-build: %s was not produced\n' "$bundle" >&2; exit 1; }

  # Release layout mirrors an npm install of the package, so the launcher, the
  # compat probe and the server's `PI_MANAGED_INSTALL_ROOT` handling are all
  # unchanged: `node_modules/.bin/pi` is the entry point either way.
  printf '== assemble release\n' >&2
  package_dir=$stage/node_modules/@earendil-works/pi-coding-agent
  mkdir -p "$package_dir" "$stage/node_modules/.bin"
  # Only what a published install carries. `src/` must not be copied: the bundle
  # resolves its assets relative to the package dir and prefers `src/` when it
  # exists (`getPackageDir`), which would point at TypeScript sources.
  cp -a "$scratch/packages/coding-agent/dist" "$package_dir/dist"
  for extra in schemas package.json README.md; do
    [ -e "$scratch/packages/coding-agent/$extra" ] && cp -a "$scratch/packages/coding-agent/$extra" "$package_dir/$extra"
  done
  for pkg in $PACKAGES; do
    [ "$pkg" = coding-agent ] && continue
    name=$("$node_bin/node" -e 'process.stdout.write(JSON.parse(require("node:fs").readFileSync(process.argv[1],"utf8")).name)' "$scratch/packages/$pkg/package.json")
    dest=$stage/node_modules/$name
    mkdir -p "$dest"
    cp -a "$scratch/packages/$pkg/package.json" "$dest/package.json"
    [ -d "$scratch/packages/$pkg/dist" ] && cp -a "$scratch/packages/$pkg/dist" "$dest/dist"
  done
  # The bundle inlines everything except these runtime externals.
  for external in "@silvia-odwyer/photon-node" jiti quickjs-wasi; do
    [ -d "$scratch/node_modules/$external" ] || {
      printf 'pi-build: runtime external %s is not installed\n' "$external" >&2
      exit 1
    }
    mkdir -p "$(dirname -- "$stage/node_modules/$external")"
    cp -aL "$scratch/node_modules/$external" "$stage/node_modules/$external"
  done
  ln -sf ../@earendil-works/pi-coding-agent/dist/bundle/cli.js "$stage/node_modules/.bin/pi"
  chmod +x "$stage/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
  # Kernel extras travel with the release, not with pi-home: a packaged bundle
  # copies a release, and the launcher looks for them beside the version it runs
  # (pi-kernel/RAG.md).
  mkdir -p "$stage/extras/rag"
  cp "$root/pi-kernel/rag/build-index.mjs" "$root/pi-kernel/rag/knowledge-search.ts" "$stage/extras/rag/"
  # Kernel-owned skills travel the same way and are loaded by the launcher.
  cp -a "$root/pi-kernel/skills" "$stage/extras/skills"

  built=$("$node_bin/node" "$stage/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js" --version 2>&1) || {
    printf 'pi-build: the built bundle does not run:\n%s\n' "$built" >&2
    exit 1
  }
  case "$built" in
    *"$version"*) ;;
    *) printf 'pi-build: bundle reports "%s", expected %s\n' "$built" "$version" >&2; exit 1 ;;
  esac

  package_name=$(lock_value package)
  source_repo=$(lock_value source.repo)
  source_tag=$(lock_value source.tag)
  bundle_sha=$(sha256sum "$package_dir/dist/bundle/cli.js" | cut -d' ' -f1)
  cat > "$stage/BUILD_INFO.json" <<INFO
{
  "kind": "kernel-source-build",
  "package": "$package_name",
  "version": "$version",
  "source": {
    "repo": "$source_repo",
    "tag": "$source_tag",
    "commit": "$commit"
  },
  "node": "$("$node_bin/node" -v)",
  "bundle_sha256": "$bundle_sha",
  "built_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
INFO

  rm -rf "$release"
  mv "$stage" "$release"
  # Record the node the release should run on. A runtime provisioned *inside*
  # pi-home (`pi-node.sh`) wins, because that is what a packaged bundle carries;
  # otherwise remember the host node that built it.
  if [ -x "$home_dir/node/bin/node" ] && node_version_ok "$home_dir/node/bin"; then
    printf 'node/bin\n' > "$home_dir/node-path"
  else
    printf '%s\n' "$node_bin" > "$home_dir/node-path"
  fi
  sh "$here/pi-sync.sh" --use "$version" >&2

  printf 'pi-build: built pi %s from %s (%s) into %s\n' "$version" "$source_tag" "$commit" "${release#$root/}"
  printf 'pi-build: size  = %s\n' "$(du -sh "$release" | cut -f1)"
  printf 'pi-build: gate  = %s\n' "$here/../compat/probe.sh"
  [ "$keep_scratch" -eq 1 ] || rm -rf "$scratch"
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
esac

clean=0
keep_scratch=0
for arg in "$@"; do
  case "$arg" in
    --clean) clean=1 ;;
    --keep-scratch) keep_scratch=1 ;;
    *) usage; exit 2 ;;
  esac
done
main
