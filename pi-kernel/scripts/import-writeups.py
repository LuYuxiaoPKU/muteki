#!/usr/bin/env python3
"""Import finished challenge writeups into the case layer of the knowledge base.

The writeups were written during solving: detailed, but full of things that must
not be published (flag values, host paths, container addresses). This tool turns
each one into a case note with the same four headings the rest of the case layer
uses, and redacts it on the way in.

  import-writeups.py <src-dir> [--out DIR] [--dry-run] [--force] [--only ID]

Input layout: `<src-dir>/<problem>/writeup.md` (or `<src-dir>/<problem>/*.md`).
Output: `<out>/<category>/<date>-<slug>.md`.

What is removed:

  * the `flag:` value from the source frontmatter, plus every token whose
    prefix looks like a CTF flag prefix (`flag`, `*ctf`, `*flag`);
  * JWT / bearer tokens and `token=`-style credentials;
  * absolute home paths (`/home/<user>`, `/Users/<user>`);
  * non-loopback IP addresses.

The note keeps the source's own subheadings (demoted one level) under
`## 关键步骤`, so search still hits the specific words ("走 TOC", "XTEA").
Sections that are clearly a reproduction or a pitfall list are moved into the
matching template heading. A `## 可复用命令` section is only emitted when the
source had one; nothing is invented.
"""
import argparse
import base64
import datetime as dt
import os
import re
import sys
from collections import Counter

CATEGORIES = ("web", "pwn", "crypto", "reverse", "misc", "blockchain", "mobile", "hardware", "cloud", "ai")
HEADINGS = ("## 题目特征", "## 关键步骤", "## 可复用命令", "## 踩坑 / 失败路径")

# Flag prefixes we are willing to rewrite on sight. `fa{...}` or `a_{...}` are
# code (format strings, math), not flags, so the prefix must end in flag/ctf.
FLAG_TOKEN = re.compile(r"(?<![A-Za-z0-9_])([?]?[A-Za-z0-9_]{0,24}(?:flag|ctf)[A-Za-z0-9_]{0,24})\{([^{}\n]{1,160})\}", re.I)
# A writeup also writes flags with prefixes nobody would call a CTF prefix
# (0xGame{...}). Catch those only when the body looks like a flag: eight bytes
# or more, no spaces or commas, with a digit and an uppercase/underscore.
GENERIC_FLAG = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z0-9_]{2,24})\{([^{}\n,]{8,160})\}")
CODE_PREFIX = {"f", "r", "b", "u", "br", "rb", "fmt", "format", "dict", "set", "list",
               "str", "int", "float", "json", "re", "os", "sys", "print", "file", "open"}
FLAG_LINE = re.compile(r"(?im)^([ \t]*(?:[-*][ \t]*)?(?:flag|答案|answer)[ \t]*[:：][ \t]*)(.+)$")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{0,}\b")
BEARER = re.compile(r"(?i)\b(Bearer|Authorization|Cookie|CTF2_TOKEN|CTFPLUS_TOKEN|mario-token|token)(\s*[:=]\s*)('?)[A-Za-z0-9._~+/=-]{16,}\3")
HOME_PATH = re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+")
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?")
KEEP_IPS = {"127.0.0.1", "0.0.0.0", "255.255.255.255", "169.254.169.254"}

FEATURE = re.compile(r"(?i)^(summary|摘要|题面|题目特征|题目信息|概述|背景|附件|初检|信息|topology|题目$)")
COMMANDS = re.compile(r"(?i)(复现|命令|脚本|payload|reproduce|repro\b|exploit code|可复用命令)")
PITFALL = re.compile(r"(?i)(坑|失败|错误|教训|注意|trap|dead end|负结果|排除|未解|局限)")
FLAG_SECTION = re.compile(r"(?i)^(flag|结果|结论|answer|result|提交)")
METHOD_LINK = {
    "web": "[[method/web/Web-从信号到入口]]",
    "reverse": "[[method/reverse/逆向-壳与校验器]]",
    "pwn": "[[method/pwn/PWN-保护与利用链]]",
    "misc": "[[method/misc/Misc-载体与编码链]]",
}


class Redactor:
    """Same idea as kb-capture.py's redactor, plus the archive's own shapes."""

    def __init__(self, bodies=()):
        self.bodies = [body for body in bodies if isinstance(body, str) and len(body) >= 8]

    def _windows(self, text):
        # A writeup quotes the answer piece by piece while assembling it
        # ("block0 -> 0xGame{Y", "就是 Y0U_4R3_R3411Y"). Eight bytes of the body
        # is already a spoiler, so no window of that size may survive. One
        # alternation pass (not one replace per window) is what covers a long
        # prefix: replacing windows one by one would skip the overlapping ones.
        if not self.bodies:
            return text

        def pattern(size):
            windows = {body[start : start + size] for body in self.bodies
                       for start in range(len(body) - size + 1)}
            return re.compile("|".join(re.escape(w) for w in sorted(windows, key=len, reverse=True)))

        text = pattern(8).sub("<FLAG>", text)
        # The tail of a quoted prefix can be shorter than eight bytes; only
        # scrub those on lines that already talk about the flag, so derivation
        # hex elsewhere in the note is left alone.
        six = pattern(6)
        lines = [six.sub("<FLAG>", line) if "<FLAG>" in line else line for line in text.splitlines()]
        return "\n".join(lines)

    def _anagram(self, text):
        """Catch permuted copies of the flag body.

        A writeup that reverses/interleaves the flag prints an intermediate
        that is an exact permutation of the answer (`fa{0a2c...}` after the
        prefix was reversed). Same character multiset, different order, so the
        8-byte window rule cannot see it. Compare multisets instead: a random
        hex digest against a hex body cannot reach 90% overlap, an actual
        permutation does.
        """
        if not self.bodies:
            return text
        bodies = [Counter(body) for body in self.bodies if len(body) >= 16]
        if not bodies:
            return text

        def permuted(token):
            counts = Counter(token.strip("{}[]()'\""))
            return any(sum(min(counts[ch], body[ch]) for ch in counts) >= 0.9 * sum(body.values())
                       for body in bodies)

        def swap(match):
            return "<FLAG>" if permuted(match.group(0)) else match.group(0)

        for pattern in (r"[A-Za-z0-9_!@#$%^&*]{16,}", r"[A-Za-z0-9_!@#$%^&*]{2,24}\{[A-Za-z0-9_!@#$%^&*]{12,}\}"):
            text = re.sub(pattern, swap, text)
        return text

    def _encoded(self, text):
        """A permuted intermediate is often shown base64-encoded; decode to check."""
        if not self.bodies:
            return text

        def swap(match):
            blob = match.group(0)
            try:
                decoded = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=False).decode("latin-1")
            except Exception:
                return blob
            scratch = Redactor(self.bodies)
            return "<FLAG>" if scratch._anagram(decoded) != decoded else blob

        return re.sub(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/=]{24,}(?![A-Za-z0-9+/=])", swap, text)

    def __call__(self, text):
        def flag(match):
            prefix, inner = match.group(1), match.group(2)
            if inner.strip(".") == "":  # flag{...} as a shape, not a value
                return match.group(0)
            return f"{prefix}{{<FLAG>}}"

        def generic(match):
            prefix, inner = match.group(1), match.group(2)
            if prefix.lower() in CODE_PREFIX:
                return match.group(0)
            if not re.search(r"\d", inner):
                return match.group(0)
            if not re.search(r"[A-Z_]", inner):
                return match.group(0)
            return f"{prefix}{{<FLAG>}}"

        def line(match):
            value = match.group(2)
            redacted = FLAG_TOKEN.sub(flag, value)
            redacted = GENERIC_FLAG.sub(generic, redacted)
            if redacted == value and len(value.strip().strip("`'\" ")) >= 8:
                redacted = "<FLAG>"
            return match.group(1) + redacted

        text = FLAG_LINE.sub(line, text)
        text = FLAG_TOKEN.sub(flag, text)
        text = GENERIC_FLAG.sub(generic, text)
        text = JWT.sub("<JWT>", text)
        text = BEARER.sub(lambda m: m.group(1) + m.group(2) + m.group(3) + "<TOKEN>" + m.group(3), text)
        text = HOME_PATH.sub("<HOME>", text)
        text = IPV4.sub(lambda m: m.group(0) if m.group(1) in KEEP_IPS else "<TARGET>", text)
        text = self._token_lines(text)
        text = self._windows(text)
        text = self._anagram(text)
        return self._encoded(text)

    def _token_lines(self, text):
        if not re.search(r"(?i)token", text):
            return text
        lines = []
        for line in text.splitlines():
            if re.search(r"(?i)token", line):
                line = re.sub(r"[A-Za-z0-9+/=_-]{24,}", "<TOKEN>", line)
            lines.append(line)
        return "\n".join(lines)


def read_frontmatter(text):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    block = text[3:end].strip("\n")
    body = text[end + 4 :]
    fields = {}
    for line in block.splitlines():
        line = line.rstrip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        fields[key.strip()] = value
    return fields, body


def split_sections(body):
    """Return (preamble_lines, [(heading_text, lines), ...]) for H2 sections."""
    preamble, sections, current = [], [], None
    for line in body.splitlines():
        if line.startswith("## "):
            current = (line[3:].strip(), [])
            sections.append(current)
        elif current is None:
            preamble.append(line)
        else:
            current[1].append(line)
    return preamble, sections


def classify(heading):
    if COMMANDS.search(heading):
        return "commands"
    if PITFALL.search(heading):
        return "pitfalls"
    if FEATURE.search(heading):
        return "feature"
    if FLAG_SECTION.search(heading):
        return "result"
    return "steps"


def demote(lines):
    """Push headings down one level so they nest under the template heading."""
    out = []
    for line in lines:
        if line.startswith("### "):
            out.append("#### " + line[4:])
        elif line.startswith("## "):
            out.append("### " + line[3:])
        else:
            out.append(line)
    return out


def trim(lines):
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


CATEGORY_LINE = re.compile(r"(?im)^[ \t]*(?:[-*][ \t]*)?(?:类型|类别|category)[ \t]*[:：][ \t]*([A-Za-z]+)")
KEYWORDS = {
    "reverse": r"(逆向|反编译|脱壳|ida|ghidra|frida|pyinstaller|upx|汇编|调试器)",
    "crypto": r"(rsa|aes|xtea|\btea\b|lcg|sage|格|lll|lattice|椭圆曲线|离散对数|同余|模数|密码学)",
    "pwn": r"(栈溢出|堆溢出|rop\b|libc|shellcode|canary|格式化字符串|\bpwn\b)",
    "web": r"(ssrf|sqli|xss|csrf|\brce\b|反序列化|文件包含|命令注入|模板注入|sql)",
    "misc": r"(pcap|流量|隐写|音频|图片|压缩包|取证|\bmisc\b)",
}


def category_of(fields, title, body, problem):
    raw = (fields.get("category") or "").lower()
    table = {
        "web": "web", "pwn": "pwn", "crypto": "crypto", "reverse": "reverse",
        "re": "reverse", "misc": "misc", "forensics": "misc", "blockchain": "blockchain",
        "mobile": "mobile", "hardware": "hardware", "cloud": "cloud", "ai": "ai",
    }
    if raw in table:
        return table[raw]
    match = CATEGORY_LINE.search(body)
    if match and match.group(1).lower() in table:
        return table[match.group(1).lower()]
    probe = f"{title} {fields.get('ctf', '')}"
    for key, value in (("Web", "web"), ("Pwn", "pwn"), ("Crypto", "crypto"),
                       ("Reverse", "reverse"), ("Misc", "misc")):
        if re.search(rf"\b{key}\b", probe, re.I):
            return value
    lowered = body.lower()
    if re.search(r"(\.exe\b|pe32|mach-o|\belf\b|反编译|pyinstxtractor|ghidra|\bida\b|unicorn|入口点)", lowered) \
            and not re.search(r"(\.php|http://|https://|ssrf|sqli)", lowered):
        return "reverse"
    if re.search(r"(pcap|tshark|wireshark|帧头|协议规范|隐写|压缩包|磁盘镜像|取证)", lowered) \
            and not re.search(r"(rsa|aes|格\b|lll|离散对数|椭圆曲线)", lowered):
        return "misc"
    scores = {name: len(re.findall(pattern, lowered)) for name, pattern in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "misc"


def slug_of(problem, title, category):
    words = [w for w in re.findall(r"[A-Za-z0-9]+", title.lower())
             if len(w) >= 2 and w.lstrip("p") != problem]
    words = [w for w in words if w not in ("ctf", "the", "and")][:3]
    parts = [f"p{problem}"] if problem else []
    parts.extend(words)
    return "-".join(parts) or f"{category}-case"


def problem_of(fields, dirname):
    for key in ("problem", "problem_id", "id"):
        value = re.sub(r"\D", "", fields.get(key, ""))
        if value:
            return value
    value = re.sub(r"\D", "", dirname)
    return value


def date_of(fields, path):
    stamp = fields.get("date", "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp):
        return stamp
    return dt.date.fromtimestamp(os.path.getmtime(path)).isoformat()


def title_of(fields, body):
    title = fields.get("title", "").strip()
    if title:
        return title
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def flag_only(lines):
    """A `## 结论` that is nothing but the answer teaches nothing; drop it."""
    text = "\n".join(lines).strip()
    text = re.sub(r"(?s)^```\w*\n(.*?)\n```$", r"\1", text).strip()
    text = text.strip("`'\" ").strip()
    return bool(FLAG_TOKEN.fullmatch(text) or GENERIC_FLAG.fullmatch(text))


def convert(path, dirname):
    fields, rest = read_frontmatter(open(path, encoding="utf-8").read())
    title = title_of(fields, rest)
    problem = problem_of(fields, dirname)
    category = category_of(fields, title, rest, problem)

    flag_value = fields.get("flag", "")
    bodies = []
    inner = re.sub(r"^[?A-Za-z0-9_]{0,32}\{(.*)\}$", r"\1", flag_value.strip())
    if inner != flag_value.strip() and len(inner) >= 8:
        bodies.append(inner)
    # Flag-shaped tokens anywhere in the body feed the same window rule.
    for match in FLAG_TOKEN.finditer(rest):
        if len(match.group(2)) >= 8:
            bodies.append(match.group(2))
    for match in GENERIC_FLAG.finditer(rest):
        prefix, value = match.group(1), match.group(2)
        if prefix.lower() in CODE_PREFIX or not re.search(r"[A-Z_]", value):
            continue
        if len(value) >= 8:
            bodies.append(value)
    redact = Redactor(bodies)

    # Drop the H1 (its text is already the title) and keep the rest.
    lines = rest.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and lines[0].startswith("# "):
        lines.pop(0)
    preamble, sections = split_sections("\n".join(lines))

    feature, steps, commands, pitfalls, results = [], [], [], [], []
    kept = []
    for heading, body in sections:
        body = trim(list(body))
        if not body:
            continue
        kind = classify(heading)
        if kind == "result" and flag_only(body):
            continue
        kept.append(body)
        target = {"feature": feature, "steps": steps, "commands": commands,
                  "pitfalls": pitfalls, "result": results}[kind]
        # Keep the source subheading; the template heading becomes the parent.
        target.append(f"### {heading}")
        target.extend(demote(body))
        target.append("")

    preamble = trim([line for line in preamble])
    if not sections:
        # A short writeup may have no subheadings at all: the whole body is the
        # signal and the steps. Never cut inside a fenced block.
        feature = []
        for line in preamble:
            if line.strip().startswith("```"):
                break
            feature.append(line)
        feature = feature[:12]
        steps = list(preamble)
    if not feature and preamble:
        feature = preamble[:12]
    if not feature:
        # No summary section: the first paragraph of the first section is
        # usually what the attachment is and what the program does — that is
        # exactly the "signal" this heading is for. It stays in the steps too.
        first = next((body for body in kept if body), [])
        paragraph, size = [], 0
        for line in first:
            if line.startswith("```") or line.startswith("#"):
                break
            if not line.strip():
                if paragraph:
                    break
                continue
            paragraph.append(line)
            size += len(line)
            if size > 400:
                break
        feature = paragraph
    generated = [f"- ctfplus 题库 P{problem}（{category}）；本篇来自赛后 writeup，flag 值已隐藏。"]
    feature = generated + ([""] if feature else []) + feature

    parts = []
    feature_text = redact("\n".join(trim(feature)))
    parts.append(HEADINGS[0] + "\n\n" + feature_text)

    step_lines = trim(list(steps) + ([""] + trim(results) if results else []))
    parts.append(HEADINGS[1] + "\n\n" + (redact("\n".join(step_lines)) or "_待补_"))

    if commands:
        parts.append(HEADINGS[2] + "\n\n" + redact("\n".join(trim(commands))))
    if pitfalls:
        parts.append(HEADINGS[3] + "\n\n" + redact("\n".join(trim(pitfalls))))

    link = METHOD_LINK.get(category)
    if link:
        parts.append(link)

    head = [
        "---",
        'title: "' + Redactor()(title).replace("\\", "\\\\").replace('"', '\\"') + '"',
        f"category: {category}",
        "source_run: ctfplus-archive",
        f"date: {date_of(fields, path)}",
        "tags: [" + ", ".join(
            '"' + tag.replace("\\", "\\\\").replace('"', '\\"') + '"'
            for tag in filter(None, [f"P{problem}", fields.get("ctf", "")])
        ) + "]",
        "---",
        "",
    ]
    return "\n".join(head) + "\n" + "\n\n".join(parts).rstrip() + "\n", category, problem, title


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src")
    parser.add_argument("--out", default="")
    parser.add_argument("--only", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    out_root = os.path.abspath(args.out or os.path.join(repo, "pi-kernel", "kb", "challenge"))
    src = os.path.abspath(args.src)
    written, seen = 0, {}
    for dirname in sorted(os.listdir(src)):
        if args.only and args.only != dirname:
            continue
        folder = os.path.join(src, dirname)
        if not os.path.isdir(folder):
            continue
        path = os.path.join(folder, "writeup.md")
        if not os.path.isfile(path):
            candidates = [n for n in os.listdir(folder) if n.lower().startswith("writeup") and n.endswith(".md")]
            if not candidates:
                continue
            path = os.path.join(folder, sorted(candidates)[0])
        note, category, problem, title = convert(path, dirname)
        slug = slug_of(problem, title, category)
        if slug in seen:
            print(f"import-writeups: {dirname} and {seen[slug]} share slug {slug}; keeping the longer",
                  file=sys.stderr)
            if os.path.getsize(path) < os.path.getsize(os.path.join(src, seen[slug], "writeup.md")):
                continue
        seen[slug] = dirname
        date = re.search(r"^date: (\S+)$", note, re.M).group(1)
        target = os.path.join(out_root, category, f"{date}-{slug}.md")
        if args.dry_run:
            print(f"=== {target}")
            print(note)
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.exists(target) and not args.force:
            print(f"import-writeups: {target} exists (use --force)", file=sys.stderr)
            continue
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(note)
        written += 1
        print(f"{dirname:>8} -> {os.path.relpath(target, out_root)}")
    if not args.dry_run:
        print(f"import-writeups: {written} note(s) written", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
