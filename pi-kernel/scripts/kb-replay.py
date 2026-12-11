#!/usr/bin/env python3
"""Replay the retrieval queries a past run actually issued.

Every run's session log keeps the `knowledge_search` queries its workers made.
Replaying them against the current indexes answers the question a new solve
cannot answer cheaply: would the corpus we have *now* have answered what those
runs asked? That is the measurement an iteration on the knowledge base needs.

  kb-replay.py [--state DIR] [--runs run-0019,run-0023] [--top N] [--json]

Read-only: it opens the indexes with `mode=ro` and writes nothing.

Buckets it reports, most actionable first:

  zero-hit   the query found nothing in any corpus — a gap, or a wording nobody
             could match (a note title or a skill trigger word would fix it);
  repo-only  only the project corpus answered: the worker was looking for CTF
             material and got this repository instead;
  kb-hit     a CTF corpus (ctf-kb / project-kb) answered at all.

The match expression is the tool's own (`knowledge-search.ts`): CJK runs become
one token per character, latin words are quoted, all of it OR'd together.
"""
import argparse
import glob
import json
import os
import re
import sqlite3
import sys

CJK_CLASS = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af"
CJK_RUN = re.compile(f"[{CJK_CLASS}]+")
QUERY_PATTERNS = (
    re.compile(r'knowledge_search\(query=\\?"([^"\\]{2,200})\\?"'),
    re.compile(r'"query"\s*:\s*\\?"([^"\\]{2,200})\\?"'),
)
SQL = """
SELECT c.path, snippet(chunks_fts, 2, '[', ']', ' … ', 16) AS body
FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
WHERE chunks_fts MATCH ?
ORDER BY bm25(chunks_fts, 2.0, 4.0, 1.0) LIMIT ?
"""


def match_expression(query):
    text = str(query or "")
    cjk = [f'"{run_chars}"' for run_chars in
           (" ".join(run) for run in CJK_RUN.findall(text))]
    latin = [f'"{word}"' for word in
             re.sub(r"[^\w]+", " ", CJK_RUN.sub(" ", text), flags=re.UNICODE).split()
             if word]
    return " OR ".join(dict.fromkeys(latin + cjk))


def load_indexes(repo):
    """`rag/indexes.txt` is what the launcher hands the tool: label, path."""
    path = os.path.join(repo, "pi-kernel", "pi-home", "rag", "indexes.txt")
    indexes = []
    if os.path.isfile(path):
        for line in open(path, encoding="utf-8"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 2 and os.path.isfile(parts[1]):
                indexes.append((parts[0], parts[1]))
    return indexes


def queries_of(state, runs):
    """{run: {query, ...}} from the session logs of finished runs."""
    found = {}
    for events in sorted(glob.glob(os.path.join(state, "sessions", "*", "events.jsonl"))):
        run = os.path.basename(os.path.dirname(events))
        if runs and run not in runs:
            continue
        seen = set()
        with open(events, encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if "knowledge_search" not in line:
                    continue
                for pattern in QUERY_PATTERNS:
                    seen.update(match.group(1) for match in pattern.finditer(line))
        if seen:
            found[run] = seen
    return found


def replay(indexes, query, top):
    expression = match_expression(query)
    hits = {}
    if not expression:
        return hits
    for label, path in indexes:
        try:
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                rows = db.execute(SQL, (expression, top)).fetchall()
            finally:
                db.close()
        except sqlite3.Error:
            rows = []
        hits[label] = [{"path": row[0], "body": row[1]} for row in rows]
    return hits


def bucket_of(hits, kb_labels):
    total = sum(len(rows) for rows in hits.values())
    if total == 0:
        return "zero-hit"
    if any(hits.get(label) for label in kb_labels):
        return "kb-hit"
    return "repo-only"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", default="")
    parser.add_argument("--runs", default="")
    parser.add_argument("--top", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    state = os.path.abspath(args.state or os.path.join(repo, ".state"))
    runs = {name.strip() for name in args.runs.split(",") if name.strip()}

    indexes = load_indexes(repo)
    if not indexes:
        print("kb-replay: no indexes registered; run pi-kernel/rag/install.sh first", file=sys.stderr)
        return 1
    kb_labels = [label for label, _ in indexes if label != "project"]

    found = queries_of(state, runs)
    if not found:
        print("kb-replay: no recorded queries under " + os.path.join(state, "sessions"), file=sys.stderr)
        return 1

    results = []
    for run, queries in sorted(found.items()):
        for query in sorted(queries):
            hits = replay(indexes, query, args.top)
            results.append(
                {
                    "run": run,
                    "query": query,
                    "bucket": bucket_of(hits, kb_labels),
                    "hits": {label: rows[: args.top] for label, rows in hits.items()},
                }
            )

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    labels = [label for label, _ in indexes]
    print(f"语料: {', '.join(labels)}")
    print(f"来源: {len(found)} 个 run，{len(results)} 条唯一 query\n")
    for bucket in ("zero-hit", "repo-only", "kb-hit"):
        rows = [row for row in results if row["bucket"] == bucket]
        print(f"{bucket:9} {len(rows):3} 条")
    for bucket in ("zero-hit", "repo-only"):
        rows = [row for row in results if row["bucket"] == bucket]
        if not rows:
            continue
        print(f"\n--- {bucket} ---")
        for row in rows:
            print(f"  [{row['run']}] {row['query'][:96]}")
            for label in labels:
                top = row["hits"].get(label) or []
                if top:
                    print(f"      {label}: {top[0]['path']}")
    kb = [row for row in results if row["bucket"] == "kb-hit"]
    if kb:
        print("\n--- kb-hit（前 5 条，看命中质量）---")
        for row in kb[:5]:
            print(f"  [{row['run']}] {row['query'][:80]}")
            for label in kb_labels:
                top = row["hits"].get(label) or []
                if top:
                    print(f"      {label}: {top[0]['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
