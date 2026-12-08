#!/bin/sh
# Provision the Node runtime the kernel pi runs on, inside pi-home/node.
#
# Usage:
#   pi-node.sh --use <dir>          # copy an existing node distribution's `bin/`
#   pi-node.sh --fetch [version]    # download node-v<version> from nodejs.org
#   pi-node.sh --current            # print the recorded node path
#
# The result is recorded in pi-home/node-path as `node/bin` (relative to
# pi-home), which is what lets a packaged bundle carry its own Node instead of
# depending on the host's. `pi-sync.sh`'s launcher resolves it, and pi-build.sh
# prefers it when picking the node that builds the bundle.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/.." && pwd)
home_dir=$root/pi-home
target=$home_dir/node

usage() { sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; }

need_ok() { # need_ok <bindir>
  [ -x "$1/node" ] || { printf 'pi-node: %s/node is missing\n' "$1" >&2; exit 1; }
  "$1/node" -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||(a===22&&b>=19)?0:1)' || {
    printf 'pi-node: %s/node is older than 22.19\n' "$1" >&2
    exit 1
  }
}

record() {
  printf 'node/bin\n' > "$home_dir/node-path"
  printf 'pi-node: node = %s (%s)\n' "$("$target/bin/node" -v)" "${home_dir#$root/}/node"
}

# Copy only what runs pi: the `node` executable and its license. A full
# distribution drags in `include/` headers and a global `lib/node_modules`
# (hundreds of MB) that a bundled runtime never uses.
copy_runtime() {
  bindir=$1
  rm -rf "$target"
  mkdir -p "$target/bin"
  cp -aL "$bindir/node" "$target/bin/node"
  chmod +x "$target/bin/node"
  for license in LICENSE "$(CDPATH= cd -- "$bindir/.." && pwd)/LICENSE"; do
    [ -f "$license" ] && { cp "$license" "$target/LICENSE"; break; }
  done
  need_ok "$target/bin"
  record
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --current)
    [ -s "$home_dir/node-path" ] && cat "$home_dir/node-path" || { printf 'pi-node: nothing recorded\n' >&2; exit 1; }
    exit 0
    ;;
  --use)
    [ $# -ge 2 ] || { usage; exit 2; }
    src=$2
    [ -x "$src/node" ] || src=$2/bin
    need_ok "$src"
    copy_runtime "$src"
    ;;
  --fetch)
    version=${2:-22.23.5}
    case "$(uname -s)" in
      Linux) os=linux ;;
      Darwin) os=darwin ;;
      *) printf 'pi-node: unsupported system %s\n' "$(uname -s)" >&2; exit 1 ;;
    esac
    case "$(uname -m)" in
      x86_64|amd64) arch=x64 ;;
      arm64|aarch64) arch=arm64 ;;
      *) printf 'pi-node: unsupported machine %s\n' "$(uname -m)" >&2; exit 1 ;;
    esac
    name=node-v$version-$os-$arch
    url=https://nodejs.org/dist/v$version/$name.tar.xz
    scratch=$(mktemp -d)
    trap 'rm -rf "$scratch"' EXIT INT TERM
    printf 'pi-node: fetching %s\n' "$url" >&2
    curl -fsSL "$url" -o "$scratch/node.tar.xz"
    tar -xJf "$scratch/node.tar.xz" -C "$scratch"
    [ -d "$scratch/$name" ] || { printf 'pi-node: %s did not unpack\n' "$url" >&2; exit 1; }
    copy_runtime "$scratch/$name/bin"
    ;;
  *) usage; exit 2 ;;
esac
