#!/bin/sh
# Provision the kernel-owned Pi runtime into pi-kernel/pi-home.
#
# Usage:
#   pi-sync.sh                 # install the version pinned in pi-kernel/pi.lock.json
#   pi-sync.sh <version>       # install a specific version from the npm registry
#   pi-sync.sh --import <dir>  # offline bootstrap: copy an existing managed release
#   pi-sync.sh --current       # print the provisioned version
#
# After every install the compat probe decides whether the server may use it.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/.." && pwd)
home_dir=$root/pi-home
lock=$root/pi.lock.json

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; }

pinned_version() {
  sed -n 's/.*"version": "\([^"]*\)".*/\1/p' "$lock" | head -1
}

write_current() {
  version=$1
  printf '%s\n' "$version" > "$home_dir/install/current-version"
  write_launcher
}

# A launcher that never depends on $HOME/.pi or on a shell profile having node on
# PATH: the kernel's own pi-home is the authority.
write_launcher() {
  mkdir -p "$home_dir/bin"
  cat > "$home_dir/bin/pi" <<'LAUNCHER'
#!/bin/sh
case "$0" in
  */*) pi_launcher="$0" ;;
  *) pi_launcher=$(command -v "$0") || exit 127 ;;
esac
while [ -L "$pi_launcher" ]; do
  pi_link=$(readlink "$pi_launcher") || exit 1
  case "$pi_link" in
    /*) pi_launcher="$pi_link" ;;
    *) pi_launcher=${pi_launcher%/*}/$pi_link ;;
  esac
done
pi_kernel_home=${pi_launcher%/*}/..
pi_kernel_home=$(CDPATH= cd -- "$pi_kernel_home" && pwd -P)
pi_current_file=$pi_kernel_home/install/current-version
if ! IFS= read -r pi_current_version < "$pi_current_file"; then
  printf 'pi-kernel: cannot read %s\n' "$pi_current_file" >&2
  exit 1
fi
case "$pi_current_version" in
  ""|.|..|*[!0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz._+-]*)
    printf 'pi-kernel: invalid version file: %s\n' "$pi_current_file" >&2
    exit 1
    ;;
esac
pi_release_bin=$pi_kernel_home/install/releases/$pi_current_version/node_modules/.bin/pi
if [ ! -x "$pi_release_bin" ]; then
  printf 'pi-kernel: missing executable %s\n' "$pi_release_bin" >&2
  exit 1
fi
# Node discovery, highest precedence first.
pi_node_bin=
if [ -n "${PI_KERNEL_NODE:-}" ]; then
  pi_node_bin=$PI_KERNEL_NODE
elif [ -s "$pi_kernel_home/node-path" ]; then
  IFS= read -r pi_node_bin < "$pi_kernel_home/node-path"
elif [ -x "${XDG_DATA_HOME:-$HOME/.local/share}/pi-node/current/bin/node" ]; then
  pi_node_bin=${XDG_DATA_HOME:-$HOME/.local/share}/pi-node/current/bin
fi
if [ -n "$pi_node_bin" ] && [ -d "$pi_node_bin" ]; then
  PATH=$pi_node_bin:$PATH
  export PATH
fi
PI_MANAGED_INSTALL_ROOT=$pi_kernel_home/install
export PI_MANAGED_INSTALL_ROOT
exec "$pi_release_bin" "$@"
LAUNCHER
  chmod +x "$home_dir/bin/pi"
}

find_node_bin() {
  if [ -n "${PI_KERNEL_NODE:-}" ]; then printf '%s\n' "$PI_KERNEL_NODE"; return 0; fi
  for candidate in \
    "${XDG_DATA_HOME:-$HOME/.local/share}/pi-node/current/bin" \
    "$(dirname -- "$(command -v node 2>/dev/null || true)" 2>/dev/null)"; do
    if [ -n "$candidate" ] && [ -x "$candidate/node" ]; then printf '%s\n' "$candidate"; return 0; fi
  done
  return 1
}

import_release() {
  src=$1
  [ -x "$src/node_modules/.bin/pi" ] || { printf 'pi-kernel: %s is not a pi release dir\n' "$src" >&2; exit 1; }
  version=$(sed -n 's/.*"version": "\([^"]*\)".*/\1/p' "$src/node_modules/@earendil-works/pi-coding-agent/package.json" | head -1)
  [ -n "$version" ] || { printf 'pi-kernel: cannot read pi version from %s\n' "$src" >&2; exit 1; }
  mkdir -p "$home_dir/install/releases"
  rm -rf "$home_dir/install/releases/$version"
  cp -a "$src" "$home_dir/install/releases/$version"
  printf 'pi-kernel: imported pi %s from %s\n' "$version" "$src" >&2
  if node_bin=$(find_node_bin); then printf '%s\n' "$node_bin" > "$home_dir/node-path"; fi
  write_current "$version"
  printf '%s\n' "$version"
}

install_from_registry() {
  version=$1
  command -v npm >/dev/null || { printf 'pi-kernel: npm is required to install pi %s\n' "$version" >&2; exit 1; }
  node_bin=$(find_node_bin) || { printf 'pi-kernel: node >= 22.19 is required\n' >&2; exit 1; }
  release=$home_dir/install/releases/$version
  stage=$home_dir/install/staging/$version
  rm -rf "$stage"; mkdir -p "$stage"
  cat > "$stage/package.json" <<PKG
{
  "name": "muteki-pi-kernel-install",
  "version": "$version",
  "private": true,
  "dependencies": { "@earendil-works/pi-coding-agent": "$version" }
}
PKG
  ( cd "$stage" && PATH=$node_bin:$PATH npm install --no-audit --no-fund --loglevel=error )
  rm -rf "$release"
  mv "$stage" "$release"
  printf '%s\n' "$node_bin" > "$home_dir/node-path"
  write_current "$version"
  printf '%s\n' "$version"
}

mkdir -p "$home_dir/install/releases"

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --current)
    [ -s "$home_dir/install/current-version" ] && cat "$home_dir/install/current-version" || { printf 'pi-kernel: nothing provisioned\n' >&2; exit 1; }
    exit 0 ;;
  --import)
    [ $# -ge 2 ] || { usage; exit 2; }
    import_release "$2"
    ;;
  "")
    version=$(pinned_version)
    [ -n "$version" ] || { printf 'pi-kernel: pi.lock.json has no version\n' >&2; exit 1; }
    install_from_registry "$version"
    ;;
  *)
    install_from_registry "$1"
    ;;
esac

# Record which version the kernel now resolves.
printf 'pi-kernel: current pi = %s\n' "$(cat "$home_dir/install/current-version")" >&2
printf 'pi-kernel: launcher    = %s\n' "$home_dir/bin/pi" >&2
printf 'pi-kernel: next        = %s\n' "$here/../compat/probe.sh" >&2
