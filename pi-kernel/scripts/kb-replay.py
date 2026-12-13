#!/usr/bin/env python3
"""Replay the retrieval queries a past run actually issued.

Every run's session log keeps the `knowledge_search` queries its workers made.
Replaying them against the current indexes answers the question a new solve
cannot answer cheaply: would the corpus we have *now* have answered what those
runs asked? That is the measurement an iteration on the knowledge base needs.

  kb-replay.py [--state DIR] [--runs run-0019,run-0023] [--top N] [--json]
               [--min-coverage 0.3] [--min-evidence 2.5]

Read-only: it opens the indexes with `mode=ro` and writes nothing.

The relevance gate is the tool's own, reimplemented here so the numbers are the
ones a worker would see: a Latin word weighs its length times how rare it is in
the corpus, a run of Chinese weighs its length and earns it in proportion to the
adjacent character pairs the document contains, and a hit is kept only when its
document covers enough of that weight. `kb-replay` reports where the gate
dropped a word-level hit, not only where nothing matched at all.

Buckets it reports, most actionable first:

  zero-hit   the query found nothing in any corpus — a gap, or a wording nobody
             could match (a note title or a skill trigger word would fix it);
  gated-out  words matched but no document was about the query — usually the
             corpus has no note for this challenge, and the old tool answered
             with a note that shared one common word;
  repo-only  only the project corpus answered: the worker was looking for CTF
             material and got this repository instead;
  kb-hit     a CTF corpus (ctf-kb / project-kb) answered after the gate.
"""
import argparse
import glob
import json
import math
import os
import re
import sqlite3
import sys

CJK_CLASS = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af"
CJK_RUN = re.compile(f"[{CJK_CLASS}]+")
CJK_JOIN = re.compile(f"(?:[{CJK_CLASS}] )+([{CJK_CLASS}])")


def cjk_join(text):
    """Undo the index's one-character-per-token spacing before comparing phrases."""
    return CJK_JOIN.sub(lambda match: match.group(0).replace(" ", ""), text)
QUERY_PATTERNS = (
    re.compile(r'knowledge_search\(query=\\?"([^"\\]{2,200})\\?"'),
    re.compile(r'"query"\s*:\s*\\?"([^"\\]{2,200})\\?"'),
)
SQL = """
SELECT c.path, c.line, c.heading, c.body AS full,
       snippet(chunks_fts, 2, '[', ']', ' … ', 16) AS body
FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
WHERE chunks_fts MATCH ?
ORDER BY bm25(chunks_fts, 2.0, 4.0, 1.0) LIMIT ?
"""
DOC_SQL = "SELECT heading, body FROM chunks WHERE path = ? LIMIT 40"
COMMON_SHARE = 0.01
COMMON_FLOOR = 500
MIN_MATCH_TERMS = 3
MIN_COVERAGE = 0.5
MIN_EVIDENCE = 1.0
CANDIDATE_DEPTH = 3
DOC_CHARS = 40000
LATIN_STOP = frozenset(
    "a an and are as at be been being but by can could did do does for from had has have how i if in into is it its "
    "may might must no not of on or should so than that the their them then there these they this those to was were "
    "what when where which who why will with would you your".split()
)


def expression_for(index, tokens):
    scored = []
    for text, cjk in tokens:
        df = 0
        if not (cjk and len(text) > 1):
            row = index["df"].execute("SELECT doc FROM temp.vocab WHERE term = ?", (text,)).fetchone()
            df = row[0] if row else 0
        scored.append((text, cjk, df))

    def common(df):
        return df > COMMON_FLOOR and index["chunks"] > 0 and df / index["chunks"] > COMMON_SHARE

    kept = [entry for entry in scored if not common(entry[2])]
    if len(kept) < min(MIN_MATCH_TERMS, len(scored)):
        kept = sorted(scored, key=lambda entry: entry[2])[:min(MIN_MATCH_TERMS, len(scored))]
    return " OR ".join(f'"{text}"' if not cjk else f'"{" ".join(text)}"' for text, cjk, _df in kept)


def query_tokens(query):
    """[(text, is_cjk)] in the order the tool builds them: Chinese runs, then words."""
    text = str(query or "")
    out, seen = [], set()
    for run in CJK_RUN.findall(text):
        if run not in seen:
            seen.add(run)
            out.append((run, True))
    for word in re.findall(r"[\w][\w.-]*", CJK_RUN.sub(" ", text), flags=re.UNICODE):
        trimmed = word.rstrip("._-")
        if not trimmed:
            continue
        lower = trimmed.lower()
        if lower not in seen:
            seen.add(lower)
            out.append((lower, False))
    return out


def cjk_credit(run, text):
    if len(run) < 2:
        return 1.0 if run in text else 0.0
    present = sum(1 for i in range(len(run) - 1) if run[i:i + 2] in text)
    return present / (len(run) - 1)


def latin_present(word, lower_text):
    if word in lower_text:
        return True
    if len(word) >= 5:
        stem = re.sub(r"(?:ing|ed|es|s)$", "", word)
        if stem != word and len(stem) >= 3:
            return re.search(rf"(?:^|[^\w]){re.escape(stem)}", lower_text, re.UNICODE) is not None
    return False


def weights_for(index, tokens):
    n = index["chunks"]
    ln_total = math.log(1 + n) if n > 0 else 1.0

    def rarity(df):
        return math.log(1 + n / (1 + df)) / ln_total

    def df_of(term):
        row = index["df"].execute("SELECT doc FROM temp.vocab WHERE term = ?", (term,)).fetchone()
        return row[0] if row else 0

    weights = []
    for text, cjk in tokens:
        if cjk:
            worst = max((df_of(character) for character in text), default=0)
            # A Chinese run whose characters the corpus never uses is a word it
            # has no note about; it weighs full and earns nothing.
            weights.append(len(text) * rarity(worst) if worst else float(len(text)))
        elif text in LATIN_STOP:
            weights.append(0.0)
        else:
            df = df_of(text)
            weights.append(len(text) * rarity(df) if df else 0.0)
    return weights


def coverage_of(tokens, weights, text):
    lower = text.lower()
    total = present = 0.0
    for (token, cjk), weight in zip(tokens, weights):
        if weight == 0:
            continue
        total += weight
        credit = cjk_credit(token, text) if cjk else (1.0 if latin_present(token, lower) else 0.0)
        present += weight * credit
    return (present / total if total > 0 else 1.0), present


def load_indexes(repo):
    """`rag/indexes.txt` is what the launcher hands the tool: label, path."""
    path = os.path.join(repo, "pi-kernel", "pi-home", "rag", "indexes.txt")
    entries = []
    if os.path.isfile(path):
        for line in open(path, encoding="utf-8"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 2 and os.path.isfile(parts[1]):
                entries.append((parts[0], parts[1]))
    return entries


def open_indexes(entries):
    indexes = []
    for label, path in entries:
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            stored = conn.execute("SELECT value FROM meta WHERE key = 'chunks'").fetchone()
            chunks = int(stored[0]) if stored and str(stored[0]).isdigit() else conn.execute(
                "SELECT count(*) FROM chunks").fetchone()[0]
            conn.execute("CREATE VIRTUAL TABLE temp.vocab USING fts5vocab(main, chunks_fts, row)")
            has_path = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='index' AND name='chunks_path'").fetchone()
            indexes.append({
                "label": label,
                "path": path,
                "conn": conn,
                "chunks": chunks,
                "df": conn,
                "gate": True,
                "doc": conn if has_path else None,
            })
        except sqlite3.Error as error:
            print(f"kb-replay: {label}: {error}", file=sys.stderr)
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


def replay(indexes, query, top, min_coverage, min_evidence):
    """What the tool would return now, gate included."""
    tokens = query_tokens(query)
    hits = {}
    if not tokens:
        return hits
    for index in indexes:
        rows = []
        dropped = 0
        try:
            expression = expression_for(index, tokens)
            if not expression:
                hits[index["label"]] = {"rows": [], "dropped": 0}
                continue
            weights = weights_for(index, tokens) if index["gate"] else []
            gated = any(weight > 0 for weight in weights)
            candidates = index["conn"].execute(SQL, (expression, top * CANDIDATE_DEPTH)).fetchall()
            chunks_by_path = {}
            if gated and index["doc"] is None:
                for path, _line, _heading, full, _body in candidates:
                    chunks_by_path[path] = cjk_join(f"{chunks_by_path.get(path, path)}\n{full or ''}"[:DOC_CHARS])
            documents = {}
            for path, line, heading, full, body in candidates:
                if not gated:
                    coverage, evidence = 1.0, 0.0
                else:
                    if index["doc"] is not None:
                        if path not in documents:
                            parts = index["doc"].execute(DOC_SQL, (path,)).fetchall()
                            text = f"{path}\n" + "\n".join(f"{h or ''}\n{b}" for h, b in parts)
                            documents[path] = cjk_join(text[:DOC_CHARS])
                        text = documents[path]
                    else:
                        text = chunks_by_path.get(path, path)
                    coverage, evidence = coverage_of(tokens, weights, text)
                if coverage < min_coverage or evidence < min_evidence:
                    dropped += 1
                    continue
                rows.append({"path": path, "line": line, "heading": heading,
                             "body": body, "coverage": round(coverage, 2)})
        except sqlite3.Error as error:
            print(f"kb-replay: {index['label']}: {error}", file=sys.stderr)
            dropped = 0
        rows.sort(key=lambda row: -row["coverage"])
        hits[index["label"]] = {"rows": rows[:top], "dropped": dropped}
    return hits


def bucket_of(hits, kb_labels):
    rows = {label: entry["rows"] for label, entry in hits.items()}
    if any(rows.get(label) for label in kb_labels):
        return "kb-hit"
    if sum(len(found) for found in rows.values()) == 0:
        return "gated-out" if any(entry["dropped"] for entry in hits.values()) else "zero-hit"
    return "repo-only"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", default="")
    parser.add_argument("--runs", default="")
    parser.add_argument("--top", type=int, default=3)
    parser.add_argument("--labels", default="", help="comma-separated corpus labels to search (default: all)")
    parser.add_argument("--min-coverage", type=float, default=MIN_COVERAGE)
    parser.add_argument("--min-evidence", type=float, default=MIN_EVIDENCE)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    state = os.path.abspath(args.state or os.path.join(repo, ".state"))
    runs = {name.strip() for name in args.runs.split(",") if name.strip()}

    entries = load_indexes(repo)
    if not entries:
        print("kb-replay: no indexes registered; run pi-kernel/rag/install.sh first", file=sys.stderr)
        return 1
    wanted_labels = {name.strip() for name in args.labels.split(",") if name.strip()}
    if wanted_labels:
        entries = [entry for entry in entries if entry[0] in wanted_labels]
    kb_labels = [label for label, _ in entries if label != "project"]
    indexes = open_indexes(entries)

    found = queries_of(state, runs)
    if not found:
        print("kb-replay: no knowledge_search queries in those runs", file=sys.stderr)
        return 1

    results = []
    for run, queries in sorted(found.items()):
        for query in sorted(queries):
            hits = replay(indexes, query, args.top, args.min_coverage, args.min_evidence)
            results.append({
                "run": run,
                "query": query,
                "bucket": bucket_of(hits, kb_labels),
                "hits": hits,
            })

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    labels = [label for label, _ in entries]
    print(f"语料: {', '.join(labels)}")
    print(f"来源: {len(found)} 个 run，{len(results)} 条唯一 query")
    print(f"门槛: 覆盖度 >= {args.min_coverage} 且证据 >= {args.min_evidence}\n")
    buckets = ("zero-hit", "gated-out", "repo-only", "kb-hit")
    for bucket in buckets:
        print(f"{bucket:9} {sum(1 for row in results if row['bucket'] == bucket):3} 条")

    survived = [entry for row in results for entry in
                (hit for label in kb_labels for hit in row["hits"].get(label, {}).get("rows", []))]
    if survived:
        print("\n存活出处的覆盖度分布:")
        for low in range(3, 10):
            count = sum(1 for hit in survived if low / 10 <= hit["coverage"] < (low + 1) / 10)
            if count:
                print(f"  {low / 10:.1f}-{(low + 1) / 10:.1f}: {count}")

    for bucket in ("zero-hit", "gated-out", "repo-only"):
        rows = [row for row in results if row["bucket"] == bucket]
        if not rows:
            continue
        print(f"\n--- {bucket} ---")
        for row in rows:
            print(f"  [{row['run']}] {row['query'][:96]}")
            for label in labels:
                top = row["hits"].get(label, {}).get("rows") or []
                if top:
                    print(f"      {label}: {top[0]['path']} ({top[0]['coverage']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
