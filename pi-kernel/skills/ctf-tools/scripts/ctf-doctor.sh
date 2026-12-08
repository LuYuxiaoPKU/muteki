#!/usr/bin/env bash
# ctf-tools 环境自检。只读、无副作用，约 10 秒。
# 用法: bash /home/luyx/ctf-skills/ctf-tools/scripts/ctf-doctor.sh
# 可用 CTF_TOOLKIT / CTF_KB 覆盖默认根路径。
set -u
T=${CTF_TOOLKIT:-/home/luyx/ctf-tools}
KB=${CTF_KB:-/home/luyx/ctf-kb}
A="$T/activate.sh"
fail=0

ok()   { printf '  \033[32mok\033[0m    %s\n' "$*"; }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n' "$*"; fail=$((fail+1)); }
warn() { printf '  \033[33mwarn\033[0m  %s\n' "$*"; }

echo "== 目录 =="
for d in ctf-env bin go/bin tools; do
  [ -d "$T/$d" ] && ok "$d" || bad "$d 缺失"
done
[ -f "$A" ] && ok "activate.sh" || bad "activate.sh 缺失"
[ -d "$KB" ] && ok "ctf-kb" || bad "ctf-kb 缺失（$KB）"

echo "== 激活 =="
if [ -f "$A" ]; then
  # shellcheck disable=SC1090
  . "$A" >/dev/null 2>&1 || bad "activate.sh 执行失败"
  if command -v python >/dev/null 2>&1; then
    v=$(python --version 2>&1)
    case "$v" in
      Python\ 3.12*) ok "python: $v" ;;
      *)             bad "python: $v（期望 3.12）" ;;
    esac
    pkgs=$(python -c "import importlib.metadata as m; print(len(list(m.distributions())))" 2>/dev/null)
    [ "${pkgs:-0}" -ge 300 ] && ok "pip 包 $pkgs 个" || bad "pip 包只有 ${pkgs:-0} 个"
    miss=$(python - <<'PY' 2>/dev/null
import importlib.util
mods = ["pwn","angr","z3","capstone","impacket","volatility3","frida",
        "mitmproxy","ropper","Crypto","sympy","gmpy2","xdis",
        "yara","pyzipper","lief","r2pipe","dpkt"]
print(" ".join(m for m in mods if importlib.util.find_spec(m) is None))
PY
)
    [ -z "$miss" ] && ok "关键 Python 包齐全" || bad "缺 Python 包: $miss"
  else
    bad "激活后没有 python"
  fi
  echo "== 命令入口 =="
  for c in pwn checksec ffuf nuclei sqlmap ghidra-analyze r2 medusa dc3dd \
           outguess pycdc RsaCtfTool jwt_tool searchsploit one_gadget \
           seccomp-tools zsteg sage vol binwalk feroxbuster dirsearch \
           arjun flask-unsign mitmproxy secretsdump.py glibc-download \
           bkcrack php yara zip2john john; do
    command -v "$c" >/dev/null 2>&1 && ok "$c" || bad "$c 不在 PATH"
  done
else
  bad "无法检查 PATH：activate.sh 缺失"
fi

echo "== 入口数量 =="
n=$(find "$T/bin" -maxdepth 1 -mindepth 1 2>/dev/null | wc -l)
[ "$n" -ge 35 ] && ok "bin/ $n 个" || bad "bin/ 只有 $n 个"
n=$(find "$T/go/bin" -maxdepth 1 -mindepth 1 2>/dev/null | wc -l)
[ "$n" -ge 30 ] && ok "go/bin/ $n 个" || bad "go/bin/ 只有 $n 个"

echo "== tools/ =="
for d in ghidra zaproxy radare2 feroxbuster stegseek pycdc RsaCtfTool \
         jwt_tool ysoserial whatweb exploitdb gdb venvs/certipy; do
  [ -e "$T/tools/$d" ] && ok "tools/$d" || bad "tools/$d 缺失"
done

echo "== 字典 / 模板 =="
R="$KB/wordlists/rockyou/rockyou.txt"
if [ -f "$R" ]; then
  lines=$(wc -l <"$R")
  [ "$lines" -gt 14000000 ] && ok "rockyou $lines 行" || warn "rockyou 只有 $lines 行"
else
  bad "rockyou.txt 缺失（$R）"
fi
[ -d "$KB/wordlists/SecLists/Discovery" ] && ok "SecLists" || bad "SecLists 缺失"
[ -d "$KB/wordlists/ctf-micro" ] && ok "ctf-micro" || warn "ctf-micro 缺失"
if [ -d "$HOME/nuclei-templates" ]; then
  t=$(find -L "$HOME/nuclei-templates" -maxdepth 1 -mindepth 1 -type d 2>/dev/null | wc -l)
  ok "nuclei-templates（$t 个顶层目录）"
elif [ -d "$KB/web/nuclei-templates" ]; then
  ok "nuclei-templates（KB 内）"
else
  warn "nuclei-templates 缺失"
fi

echo "== gf 规则 =="
g=$(find "$HOME/.gf" -maxdepth 1 -name '*.json' 2>/dev/null | wc -l)
[ "$g" -ge 20 ] && ok "gf $g 条" || warn "gf 只有 $g 条（$HOME/.gf）"

echo "== gdb 插件 =="
command -v gdb-gef >/dev/null 2>&1 && ok "gdb-gef" || warn "gdb-gef 缺失"
command -v gdb-peda >/dev/null 2>&1 && ok "gdb-peda" || warn "gdb-peda 缺失"
if command -v gdb-pwndbg >/dev/null 2>&1; then
  if timeout 15 gdb-pwndbg -q -batch -ex 'pi import pwndbg' >/dev/null 2>&1; then
    ok "gdb-pwndbg（pwndbg 已加载）"
  else
    warn "gdb-pwndbg 只起裸 gdb：pwndbg 未加载（已知，用 gdb-gef/gdb-peda）"
  fi
else
  warn "gdb-pwndbg 缺失"
fi

echo "== libc 检索 =="
if [ -d "$KB/pwn/tooling/libc-database/db" ] && [ -n "$(ls -A "$KB/pwn/tooling/libc-database/db" 2>/dev/null)" ]; then
  ok "libc-database/db 有数据"
else
  warn "libc-database/db 为空，libc-find / identify 不可用"
fi

echo "== 网络 =="
if env | grep -qE '^(http|https|all)_proxy='; then
  warn "环境里有代理变量（$(env | grep -oE '^(http|https|all)_proxy=[^ ]*' | tr '\n' ' ')）"
else
  ok "无代理变量"
fi
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 \
       https://mirrors.tuna.tsinghua.edu.cn/ 2>/dev/null)
[ "$code" = 200 ] && ok "TUNA 直连 200" || warn "TUNA 不可达（code=$code），离线仍可做题"

echo
[ "$fail" -eq 0 ] && echo "结论：环境可用。" || echo "结论：$fail 项异常，先修上面标 FAIL 的。"
exit "$fail"
