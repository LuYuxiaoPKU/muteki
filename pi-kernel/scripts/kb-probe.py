#!/usr/bin/env python3
"""Ask the knowledge indexes a fixed set of questions and report what answers.

The improvement loop needs a measurement that is the same before and after an
edit. `kb-replay.py` replays queries a past run actually issued; this tool asks
a curated probe set — one line per topic the knowledge base is supposed to
answer — so a gap shows up as MISS instead of as a solver getting stuck.

  kb-probe.py <probe-file> [--corpus project-kb] [--top 1] [--json]

A probe line is the query only; `#` starts a comment. The tool uses the same
relevance gate as the kernel (imported from kb-replay.py), so a HIT here is a
hit a worker would see. Exit code 1 when any probe misses, which is what a
post-edit check wants.

Keep the probe file under `pi-kernel/kb/_probes.txt`: the leading underscore
keeps it out of the indexed corpus.
"""
import argparse
import importlib.util
import json
import os
import sys


def load_replay(repo):
    path = os.path.join(repo, "pi-kernel", "scripts", "kb-replay.py")
    spec = importlib.util.spec_from_file_location("kb_replay", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_probes(path):
    probes = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line and not line.startswith("#"):
                probes.append(line)
    return probes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probes")
    parser.add_argument("--corpus", default="project-kb")
    parser.add_argument("--top", type=int, default=1)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    kb = load_replay(repo)
    entries = [entry for entry in kb.load_indexes(repo) if entry[0] == args.corpus]
    if not entries:
        print(f"kb-probe: no index labelled {args.corpus}", file=sys.stderr)
        return 1
    indexes = kb.open_indexes(entries)

    results = []
    for query in read_probes(args.probes):
        hits = kb.replay(indexes, query, args.top, kb.MIN_COVERAGE, kb.MIN_EVIDENCE)
        rows = hits.get(args.corpus, {}).get("rows", [])
        results.append({
            "query": query,
            "hit": bool(rows),
            "top": os.path.relpath(rows[0]["path"], repo) if rows else "",
            "coverage": rows[0]["coverage"] if rows else 0.0,
        })
        if not args.json:
            state = "HIT " if rows else "MISS"
            where = results[-1]["top"] or "(none)"
            print(f"{state} {query}\n      {where}")

    missed = [row for row in results if not row["hit"]]
    if args.json:
        print(json.dumps({"corpus": args.corpus, "results": results,
                          "hit": len(results) - len(missed), "miss": len(missed)},
                         ensure_ascii=False, indent=2))
    else:
        print(f"\n{len(results) - len(missed)}/{len(results)} hit, {len(missed)} miss")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
