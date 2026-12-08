#!/bin/sh
# Gate for a Pi version bump: does the pinned Pi still speak what the vendored
# adapter (vendor/upstream-tcode/crates/agent/src/pi.rs) expects?
#
#   probe.sh            # probe the kernel-owned pi (pi-kernel/pi-home)
#   PI_BIN=/usr/local/bin/pi probe.sh
#   probe.sh --json     # machine-readable only
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$here/probe.py" "$@"
