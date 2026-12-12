#!/usr/bin/env python3
"""Draft a knowledge-base note from a finished run.

The note is evidence, not prose: what the run found (observations) and what it
actually ran (pocs), cleaned so it can live in a public repository. The parts
that only a human can write — why this path worked, what was a false lead —
are left as prompts.

  kb-capture.py <run-id> [--state DIR] [--out DIR] [--category C] [--title T]
                         [--dry-run] [--force]

Reads `<state>/graphs/<run>/shared_graph.db` and `<state>/muteki.sqlite`; never
writes anything but the draft. Refuses to overwrite an existing note unless
`--force` is given.

Two things never reach the file:

  * flag values — they are replaced with `[flag 已隐藏]`; the note keeps the
    shape and how it was confirmed, not the string;
  * absolute host paths — the state directory becomes `<state>`, a home
    directory becomes `~`, and the rest of a command is kept as the run wrote
    it, relative to the session directory.
"""
import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import sys

CATEGORIES = ("web", "pwn", "crypto", "reverse", "misc", "blockchain", "mobile", "hardware", "cloud", "ai")
TEMPLATE_HEADINGS = (
    "## 题目特征",
    "## 关键步骤",
    "## 可复用命令",
    "## 踩坑 / 失败路径",
)
# Observations that carry no reusable knowledge, only setup.
BOILERPLATE = re.compile(r"^(题目信息|附件|题目描述)\s*[:：]")


def connect(path):
    if not os.path.isfile(path):
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def rows(db, sql, *args):
    if db is None:
        return []
    try:
        cursor = db.execute(sql, args)
        columns = [c[0] for c in cursor.description or ()]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]
    except sqlite3.Error:
        return []


def run_document(state, run):
    db = connect(os.path.join(state, "muteki.sqlite"))
    if db is None:
        return {}
    try:
        found = db.execute(
            "SELECT value FROM documents WHERE collection='runs' AND id=?", (run,)
        ).fetchone()
        return json.loads(found[0]) if found else {}
    finally:
        db.close()


def writeup(state, run):
    db = connect(os.path.join(state, "muteki.sqlite"))
    if db is None:
        return ""
    try:
        docs = db.execute(
            "SELECT value FROM documents WHERE collection='run_reports'"
        ).fetchall()
    finally:
        db.close()
    best = ""
    for (value,) in docs:
        try:
            report = json.loads(value)
        except ValueError:
            continue
        if report.get("run_id") != run:
            continue
        body = report.get("content") or report.get("markdown") or ""
        if isinstance(body, str) and len(body) > len(best):
            best = body
    return best


def graph_dir(state, run):
    exact = os.path.join(state, "graphs", run)
    if os.path.isdir(exact):
        return exact
    graphs = os.path.join(state, "graphs")
    if os.path.isdir(graphs):
        for name in sorted(os.listdir(graphs)):
            if name.lower() == run.lower():
                return os.path.join(graphs, name)
    return exact


def observations(state, run):
    db = connect(os.path.join(graph_dir(state, run), "shared_graph.db"))
    if db is None:
        return []
    try:
        return rows(
            db,
            "SELECT obs_seq, actor, summary, detail FROM observations ORDER BY obs_seq",
        )
    finally:
        db.close()


def pocs(state, run):
    db = connect(os.path.join(graph_dir(state, run), "shared_graph.db"))
    if db is None:
        return []
    try:
        return rows(
            db,
            "SELECT poc_id, name, entry_command, target, expected_signal FROM pocs ORDER BY poc_id",
        )
    finally:
        db.close()


SPOILED = "[含 flag 内容的原文已隐藏]"


class Redactor:
    """Take the host out of a run before it becomes a published note."""

    def __init__(self, state, flags):
        self.replacements = [(os.path.abspath(state), "<state>")]
        home = os.path.expanduser("~")
        if home and home != state:
            self.replacements.append((home, "~"))
        self.bodies = []
        for flag in flags:
            if not isinstance(flag, str):
                continue
            value = flag.strip()
            if len(value) < 4:
                continue
            self.replacements.append((value, "[flag 已隐藏]"))
            # The body is the secret; the wrapper is not. A run often writes the
            # body on its own ("拼出候选 flag APT_..."), so hide that too.
            inner = re.sub(r"^[A-Za-z0-9_.-]{1,16}\{(.*)\}$", r"\1", value)
            if inner != value and len(inner) >= 6:
                self.replacements.append((inner, "[flag 已隐藏]"))
                self.bodies.append(inner)
        self.replacements.sort(key=lambda pair: len(pair[0]), reverse=True)

    def __call__(self, text):
        if not isinstance(text, str):
            return ""
        for needle, replacement in self.replacements:
            text = text.replace(needle, replacement)
        # A run quotes the answer piece by piece as it assembles it ("part one
        # 'APT_FR0M_'"). Eight characters of the body is already a spoiler, and
        # a whole line that carries one is not worth publishing.
        for body in self.bodies:
            window = min(8, len(body))
            if any(body[start : start + window] in text for start in range(len(body) - window + 1)):
                return SPOILED
        return text


def challenge_of(document):
    """Title, url and category as the run recorded them."""
    challenge = document.get("challenge") if isinstance(document.get("challenge"), dict) else {}
    title = (
        challenge.get("title")
        or challenge.get("name")
        or document.get("title")
        or ""
    )
    url = challenge.get("url") or ""
    category = (challenge.get("category") or document.get("category") or "").strip().lower()
    return str(title), str(url), category


def slug_of(title, run):
    words = re.findall(r"[A-Za-z0-9]+", title.lower())
    slug = "-".join(words[:8])
    return slug or run


def frontmatter_value(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def note(fields, sections):
    lines = ["---"]
    for key, value in fields:
        lines.append(f"{key}: {value}")
    lines.append("---")
    lines.append("")
    for heading, body in sections:
        lines.append(heading)
        lines.append("")
        lines.append(body.rstrip() or "_待补_")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def as_list(value):
    return [item for item in value if isinstance(item, str)] if isinstance(value, (list, tuple)) else []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--state", default=os.environ.get("MUTEKI_STATE_DIR", ""))
    parser.add_argument("--out", default="")
    parser.add_argument("--category", default="")
    parser.add_argument("--title", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    state = os.path.abspath(args.state or os.path.join(repo, ".state"))
    out_root = os.path.abspath(args.out or os.path.join(repo, "pi-kernel", "kb", "challenge"))

    document = run_document(state, args.run)
    flags = as_list(document.get("flags")) + as_list(document.get("expected_flags"))
    redact = Redactor(state, flags)

    title, url, category = challenge_of(document)
    observations_rows = observations(state, args.run)
    # A run does not always record the challenge in a field of its own; the
    # origin observation usually names it the way the platform does.
    if not title:
        for row in observations_rows:
            match = re.search(r"《([^》]{2,60})》", row.get("summary") or "")
            if match:
                title = match.group(1).strip()
                break
    title = args.title or title or args.run
    category = (args.category or category or "misc").lower()
    if category not in CATEGORIES:
        category = "misc"

    pocs_rows = pocs(state, args.run)
    report = writeup(state, args.run)

    # 题目特征: what the run recorded about the challenge itself.
    origin = [redact(row["summary"] or "") for row in observations_rows if row["actor"] == "origin"]
    origin = [text.strip() for text in origin if text and not BOILERPLATE.match(text.strip())][:2]
    features = []
    if url:
        features.append(f"- 平台：{redact(url)}")
    for text in origin:
        features.append(f"- {text}")
    if report:
        features.append("- 该 run 有 writeup 报告，摘要可并入下面的步骤（见 `run_reports`）。")

    # 关键步骤: what the workers learned, minus setup noise and exact duplicates.
    steps, seen, withheld = [], set(), 0
    for row in observations_rows:
        text = (redact(row.get("summary") or "")).strip()
        if text == SPOILED:
            withheld += 1
            continue
        if not text or BOILERPLATE.match(text) or text in seen:
            continue
        seen.add(text)
        steps.append(f"- [{row.get('actor') or 'worker'}] {text}")
    if withheld:
        steps.append(f"> 另有 {withheld} 条观察直接引用了 flag 内容，已省略。")

    # 可复用命令: the commands the run actually executed.
    commands = []
    for poc in pocs_rows:
        command = redact((poc.get("entry_command") or "").strip())
        if not command:
            continue
        name = redact(poc.get("name") or "poc")
        signal = redact(poc.get("expected_signal") or "")
        comment = f"  # {signal}" if signal else ""
        commands.append(f"# {name}{comment}\n{command}")

    date = dt.date.today().isoformat()
    target = os.path.join(out_root, category, f"{date}-{slug_of(title, args.run)}.md")
    body = note(
        [
            ("title", frontmatter_value(redact(title))),
            ("category", category),
            ("source_run", args.run),
            ("date", date),
            ("tags", "[]"),
        ],
        [
            (TEMPLATE_HEADINGS[0], "\n".join(features)),
            (
                TEMPLATE_HEADINGS[1],
                "\n".join(steps)
                + "\n\n> 人工补：为什么是这条路，哪一步是关键判断。",
            ),
            (
                TEMPLATE_HEADINGS[2],
                "\n\n".join(f"```bash\n{block}\n```" for block in commands),
            ),
            (
                TEMPLATE_HEADINGS[3],
                "> 人工补：走过的死路、误判、看起来对但没用的方向。\n"
                "> 也可以把负向 observation 摘进来（本次 run 共 %d 条 observation）。"
                % len(observations_rows),
            ),
        ],
    )

    if args.dry_run:
        print(body)
        return 0
    if os.path.exists(target) and not args.force:
        print(f"kb-capture: {target} already exists (use --force to overwrite)", file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(body)
    print(target)
    print("", file=sys.stderr)
    print("next:", file=sys.stderr)
    print("  1. 补「为什么」与「踩坑」两节（工具只摘录证据，不编解释）", file=sys.stderr)
    print(f"  2. 分类取自 run 的 {category}；与题目内容不符时用 --category 覆盖", file=sys.stderr)
    print(f"  3. git add {os.path.relpath(target, repo)}", file=sys.stderr)
    print("  4. 刷新宿主索引：sh pi-kernel/rag/install.sh", file=sys.stderr)
    print("  5. 容器内可见：重建 Worker 镜像（docker/worker/build.sh）", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
