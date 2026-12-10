#!/usr/bin/env python3
"""Report which host tools this machine actually has.

The kernel skills describe a toolchain by a path under the home directory
(`~/ctf-tools`, `~/ctf-kb`). Those descriptions are only true on a host that
carries them, so a Step that plans to rely on one has to be able to check
instead of discovering `command not found` mid-command.

Output is a stable JSON manifest: `muteki.host-toolchain.v1`. It is the body of
the Fact a Step publishes to the board, and the reason a later Step does not
probe again.

  probe.py            manifest, no version calls (fast, safe at session start)
  probe.py --versions also ask the cheap entries for a version string
  probe.py --summary  one human-readable paragraph instead of JSON

Presence only: nothing here runs a tool's real work, touches the network, or
writes anything outside stdout.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

SCHEMA = "muteki.host-toolchain.v1"

# The toolchain entries a CTF Step is most likely to reach for, grouped the way
# the ctf-tools skill groups them. A missing entry is information, not an error:
# the Step has to plan around it.
TOOLS = {
    "pwn": ["checksec", "pwn", "ROPgadget", "one_gadget", "seccomp-tools", "pwninit", "angr"],
    "rev": ["ghidra", "rizin", "rabin2", "jadx", "pycdc", "patchelf", "upx"],
    "web": ["ffuf", "feroxbuster", "dirsearch", "nuclei", "httpx", "subfinder", "sqlmap"],
    "crypto": ["z3", "sage", "RsaCtfTool", "hashcat", "bkcrack"],
    "forensics": [
        "vol", "volatility3", "binwalk", "foremost", "fls", "icat", "mmls",
        "steghide", "exiftool", "ffmpeg", "pngcheck", "sox", "stegseek", "zsteg",
    ],
    "misc": ["john", "yara", "php", "qemu-x86_64-static"],
}

# Entries whose `--version` is cheap and side-effect free. Anything else is
# reported by presence alone: `ghidra` and `vol` cost seconds to start.
VERSION_ARGS = {
    "checksec": ["--version"],
    "rizin": ["-v"],
    "ffuf": ["-V"],
    "nuclei": ["-version"],
    "httpx": ["-version"],
    "sqlmap": ["--version"],
    "hashcat": ["--version"],
    "john": ["--list=build-info"],
    "z3": ["--version"],
    "yara": ["--version"],
    "php": ["-v"],
    "exiftool": ["-ver"],
    "ffmpeg": ["-version"],
    "sox": ["--version"],
    "upx": ["--version"],
}


def roots():
    """Toolchain roots, relative to the home of whoever runs the probe.

    `~` rather than a literal path: the same skill has to describe a host
    checkout and a Worker image, and the account name is nobody's business in a
    published repository.
    """
    return {
        "ctf-tools": os.environ.get(
            "PI_KERNEL_CTF_TOOLS", os.path.expanduser("~/ctf-tools")
        ),
        "ctf-kb": os.environ.get("PI_KERNEL_CTF_KB", os.path.expanduser("~/ctf-kb")),
    }


def search_dirs(tools_root):
    """Directories a toolchain entry can live in, in the order the skill prefers."""
    return {
        "bin": os.path.join(tools_root, "bin"),
        "go/bin": os.path.join(tools_root, "go", "bin"),
        "ctf-env/bin": os.path.join(tools_root, "ctf-env", "bin"),
        "local/bin": os.path.join(os.path.expanduser("~"), ".local", "bin"),
        "PATH": None,
    }


def locate(name, dirs):
    """Every place `name` resolves from, best first. PATH is last and unnamed."""
    where = []
    for label, path in dirs.items():
        if path is None:
            if shutil.which(name):
                where.append("PATH")
            continue
        candidate = os.path.join(path, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            where.append(label)
    return where


def version_of(name, where, dirs):
    args = VERSION_ARGS.get(name)
    if not args or not where:
        return None
    base = dirs.get(where[0])
    target = os.path.join(base, name) if base else (shutil.which(name) or name)
    try:
        done = subprocess.run(
            [target] + args, capture_output=True, text=True, timeout=5, env=os.environ
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = (done.stdout or done.stderr or "").strip().splitlines()
    if not text:
        return None
    first = text[0].strip()
    return first[:120] or None


def count_entries(path):
    try:
        return len(os.listdir(path))
    except OSError:
        return None


def build(with_versions):
    r = roots()
    tools_root = r["ctf-tools"]
    dirs = search_dirs(tools_root)
    kb_root = r["ctf-kb"]

    tools, groups = {}, {}
    for group, names in TOOLS.items():
        found = []
        for name in names:
            where = locate(name, dirs)
            entry = {"present": bool(where), "where": where}
            if with_versions and where:
                v = version_of(name, where, dirs)
                if v:
                    entry["version"] = v
            tools[name] = entry
            if where:
                found.append(name)
        groups[group] = {"present": len(found), "described": len(names)}

    described = [n for names in TOOLS.values() for n in names]
    present = [n for n in described if tools[n]["present"]]
    multi = sorted(n for n in described if len(tools[n]["where"]) > 1)

    return {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        # No hostname: the manifest becomes a Fact, and Facts get copied into
        # artifacts, reports and repositories. `generated_at` is enough to tell
        # two probes apart.
        "roots": {
            "ctf-tools": {
                "path": tools_root,
                "present": os.path.isdir(tools_root),
                "entries": {
                    "bin": count_entries(dirs["bin"]),
                    "go/bin": count_entries(dirs["go/bin"]),
                    "ctf-env/bin": count_entries(dirs["ctf-env/bin"]),
                },
            },
            "ctf-kb": {
                "path": kb_root,
                "present": os.path.isdir(kb_root),
                "entries": count_entries(kb_root),
            },
        },
        "groups": groups,
        "tools": tools,
        "feasibility": {
            "present": len(present),
            "described": len(described),
            "ratio": round(len(present) / len(described), 3) if described else 0.0,
            "missing": sorted(n for n in described if not tools[n]["present"]),
        },
        # The same entry reachable from several roots is not a second tool: it is
        # the skill's own redundancy, and the Step should use the first root and
        # not count it twice when planning coverage.
        "redundancy": {"count": len(multi), "entries": multi},
    }


def summary(manifest):
    r = manifest["roots"]
    f = manifest["feasibility"]
    lines = [
        f"ctf-tools {'present' if r['ctf-tools']['present'] else 'MISSING'} at {r['ctf-tools']['path']}"
        f" (bin {r['ctf-tools']['entries']['bin']}, go/bin {r['ctf-tools']['entries']['go/bin']},"
        f" ctf-env/bin {r['ctf-tools']['entries']['ctf-env/bin']})",
        f"ctf-kb {'present' if r['ctf-kb']['present'] else 'MISSING'} at {r['ctf-kb']['path']}",
        f"tools {f['present']}/{f['described']} present ({f['ratio']:.0%})",
    ]
    if f["missing"]:
        lines.append("missing: " + ", ".join(f["missing"]))
    if manifest["redundancy"]["count"]:
        lines.append(
            f"reachable from more than one root ({manifest['redundancy']['count']}): "
            + ", ".join(manifest["redundancy"]["entries"])
        )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--versions", action="store_true", help="also probe cheap version strings")
    parser.add_argument("--summary", action="store_true", help="print the one-paragraph summary")
    args = parser.parse_args()
    manifest = build(args.versions)
    if args.summary:
        print(summary(manifest))
    else:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
