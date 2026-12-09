#!/bin/sh
# Provision the kernel-owned Pi runtime into pi-kernel/pi-home.
#
# Usage:
#   pi-sync.sh                 # build the pinned source (vendor/upstream-pi)
#   pi-sync.sh --registry <v>  # install a released version from the npm registry
#   pi-sync.sh --import <dir>  # offline bootstrap: copy an existing managed release
#   pi-sync.sh --use <version> # switch the launcher to an already installed release
#   pi-sync.sh --current       # print the provisioned version
#
# The default path builds Pi from the vendored source (`pi-build.sh`), so the
# runtime is this repository's own build rather than whatever npm or PATH offers.
# After every install the compat probe decides whether the server may use it.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/.." && pwd)
home_dir=$root/pi-home
lock=$root/pi.lock.json

usage() { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; }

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
# A packaged bundle ships `node/` next to the kernel home and records it as a
# relative path, so the runtime travels with the build instead of depending on
# whatever node the host happens to have.
if [ -n "$pi_node_bin" ]; then
  case "$pi_node_bin" in
    /*) ;;
    *) pi_node_bin=$pi_kernel_home/$pi_node_bin ;;
  esac
fi
if [ -n "$pi_node_bin" ] && [ -d "$pi_node_bin" ]; then
  PATH=$pi_node_bin:$PATH
  export PATH
fi
PI_MANAGED_INSTALL_ROOT=$pi_kernel_home/install
export PI_MANAGED_INSTALL_ROOT
# Directory isolation: this launcher runs the kernel's own Pi, so it must never
# fall back to the machine's ~/.pi. Callers that own the session (the server)
# set PI_CODING_AGENT_DIR explicitly and win; everything else lands in
# pi-home/agent. Same for scratch files, which otherwise share /tmp.
if [ -z "${PI_CODING_AGENT_DIR:-}" ]; then
  PI_CODING_AGENT_DIR=$pi_kernel_home/agent
  mkdir -p "$PI_CODING_AGENT_DIR" 2>/dev/null || true
  export PI_CODING_AGENT_DIR
fi
if [ -z "${TMPDIR:-}" ]; then
  TMPDIR=$pi_kernel_home/tmp
  mkdir -p "$TMPDIR" 2>/dev/null || true
  export TMPDIR
fi
# No update checks against the npm registry: this runtime is pinned and built
# from the vendored source, so a self-update would replace it with a stranger.
if [ -z "${PI_SKIP_VERSION_CHECK:-}" ]; then
  PI_SKIP_VERSION_CHECK=1
  export PI_SKIP_VERSION_CHECK
fi
# Built-in retrieval (pi-kernel/RAG.md): the release carries the knowledge
# extension, so every pi this launcher starts — server chat, worker, plain CLI —
# has the tool without a caller having to pass a flag. Explicit `--extension`
# paths survive `--no-extensions`, so a caller can still restrict everything else.
pi_rag_ext=$pi_kernel_home/install/releases/$pi_current_version/extras/rag/knowledge-search.ts
if [ -z "${PI_KERNEL_RAG_OFF:-}" ] && [ -f "$pi_rag_ext" ]; then
  if [ -z "${PI_KERNEL_RAG_INDEXES:-}" ] && [ -z "${PI_KERNEL_RAG_INDEX:-}" ] && [ -w "$pi_kernel_home" ]; then
    # `rag/indexes.txt` is written by `rag/install.sh`: one `label<TAB>path` per
    # line, project first. Without it the single project index is the default.
    if [ -f "$pi_kernel_home/rag/indexes.txt" ]; then
      PI_KERNEL_RAG_INDEXES=$(cut -f2 "$pi_kernel_home/rag/indexes.txt" | tr '\n' ':')
      case "$PI_KERNEL_RAG_INDEXES" in
        "") ;;
        *) export PI_KERNEL_RAG_INDEXES ;;
      esac
    else
      PI_KERNEL_RAG_INDEX=$pi_kernel_home/rag/index.sqlite
      export PI_KERNEL_RAG_INDEX
    fi
  fi
  # Modes that print and exit never call a tool; loading an extension for them
  # would only slow startup down.
  case " $* " in
    *" --version "*|*" -v "*|*" --help "*|*" -h "*|*" --export "*|*" --list-models "*) ;;
    *) set -- --extension "$pi_rag_ext" "$@" ;;
  esac
fi
# Kernel-owned skills travel in the same release. A skill that describes a host
# path is advertised only where that path exists: the Worker image carries the
# files but not a host's /home/luyx/ctf-*, and a skill pointing at nothing is
# noise. PI_KERNEL_CTF_TOOLS / PI_KERNEL_CTF_KB relocate the two host ones.
pi_skills=$pi_kernel_home/install/releases/$pi_current_version/extras/skills
if [ -z "${PI_KERNEL_SKILLS_OFF:-}" ] && [ -d "$pi_skills" ]; then
  case " $* " in
    *" --version "*|*" -v "*|*" --help "*|*" -h "*|*" --export "*|*" --list-models "*) ;;
    *)
      for pi_skill in "$pi_skills"/*/; do
        [ -f "$pi_skill/SKILL.md" ] || continue
        pi_skill_name=${pi_skill%/}
        pi_skill_name=${pi_skill_name##*/}
        case "$pi_skill_name" in
          ctf-tools) [ -d "${PI_KERNEL_CTF_TOOLS:-/home/luyx/ctf-tools}" ] || continue ;;
          ctf-kb) [ -d "${PI_KERNEL_CTF_KB:-/home/luyx/ctf-kb}" ] || continue ;;
          # The probe is only useful where the tree it probes exists.
          host-toolchain) [ -d "${PI_KERNEL_CTF_TOOLS:-/home/luyx/ctf-tools}" ] || continue ;;
        esac
        set -- --skill "$pi_skill" "$@"
      done
      ;;
  esac
fi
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

use_release() {
  version=$1
  [ -x "$home_dir/install/releases/$version/node_modules/.bin/pi" ] || {
    printf 'pi-kernel: %s is not an installed release\n' "$version" >&2
    exit 1
  }
  write_current "$version"
}

mkdir -p "$home_dir/install/releases"

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --current)
    [ -s "$home_dir/install/current-version" ] && cat "$home_dir/install/current-version" || { printf 'pi-kernel: nothing provisioned\n' >&2; exit 1; }
    exit 0 ;;
  --use)
    [ $# -ge 2 ] || { usage; exit 2; }
    use_release "$2"
    ;;
  --import)
    [ $# -ge 2 ] || { usage; exit 2; }
    import_release "$2"
    ;;
  --registry)
    [ $# -ge 2 ] || { usage; exit 2; }
    install_from_registry "$2"
    ;;
  "")
    # The default is the source build: the runtime is a build of the vendored
    # tree, not the npm publication (the two are not guaranteed to be the same
    # bytes). The registry path stays for a host that has no vendored source.
    if [ -d "$root/../vendor/upstream-pi" ]; then
      exec "$here/pi-build.sh"
    fi
    version=$(pinned_version)
    [ -n "$version" ] || { printf 'pi-kernel: pi.lock.json has no version\n' >&2; exit 1; }
    install_from_registry "$version"
    ;;
  *)
    # Backwards compatible: a bare version installs that npm release.
    install_from_registry "$1"
    ;;
esac

# Record which version the kernel now resolves.
printf 'pi-kernel: current pi = %s\n' "$(cat "$home_dir/install/current-version")" >&2
printf 'pi-kernel: launcher    = %s\n' "$home_dir/bin/pi" >&2
printf 'pi-kernel: next        = %s\n' "$here/../compat/probe.sh" >&2
