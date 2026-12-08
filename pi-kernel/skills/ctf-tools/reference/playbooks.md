# 分题型速查

以下命令按本机 2026-12-01 的 `/home/luyx/ctf-tools` 布局改写，入口与版本已实测；具体利用链仍需按题复测。约定：

```bash
CTF=/home/luyx/ctf-tools
source $CTF/activate.sh >/dev/null 2>&1
WL=/home/luyx/ctf-kb/wordlists
WORK=$(mktemp -d /tmp/ctf.XXXXXXXX)   # 每题一个干净目录
```

`activate.sh` 把 `bin/`、Ruby gems、`go/bin`、`ctf-env/bin` 放到 PATH 前面，并 **unset `PYTHONPATH`**。每次 shell 调用都是新 shell（Agent 每次调用都是独立进程），激活不跨调用保留：要么每条命令前 source，要么用 `$CTF/bin/...`、`$CTF/ctf-env/bin/...` 绝对路径。

不激活时 `pycdc`、`RsaCtfTool`、`jwt_tool`、`ysoserial`、`responder` 等不在 PATH 上；`sqlmap` / `vol` / `binwalk` 会落到 `~/.local/bin` 的旧包装器（版本不同，binwalk 还可能报 capstone 错）。

题目附件**只在新建的空目录里当数据用**，别在里面跑解释器。

---

## Pwn

```bash
# 1. 看保护
pwn checksec ./chall

# 2. 题目给了 libc / ld 就先 patch，会生成 solve.py 模板
pwninit --bin ./chall --libc ./libc.so.6 --ld ./ld-linux-x86-64.so.2

# 3. gadget
ROPgadget --binary ./chall --only 'pop|ret' | grep 'pop rdi'
ropper --file ./chall --search 'pop rdi' 2>/dev/null | head -50   # 必须清 stderr，否则进度条刷屏

# 4. libc 里的 one_gadget（-l 2 多给备选，带约束条件）
one_gadget -l 2 ./libc.so.6

# 5. 生成/还原偏移
pwn cyclic 200
pwn cyclic -l 0x6161616c
pwn asm 'mov eax, 1' -f hex
pwn disasm b801000000c3                    # 只吃 hex，别把二进制 cat 进去

# 6. 调试（三套插件都可用）
gdb-pwndbg -q -batch -ex 'start' -ex 'vmmap' -ex 'bt' --args ./chall
gdb-gef -q -batch -ex 'start' -ex 'vmmap' -ex 'bt' --args ./chall
PYTHONWARNINGS=ignore gdb-peda -q -x cmd.gdb --args ./chall
# 必须是 start，不是 run：run 会一路跑到程序退出，随后的 vmmap 报
#   "The program is not being run."、bt 报 "No stack."
# （-batch 下 run 之后没有停在断点的机会；要看崩溃现场就 -ex 'run' -ex 'bt' 单独一条命令）
# peda.py 在 Python 3.12 下会刷一屏 SyntaxWarning，wrapper 已设 PYTHONWARNINGS；
# 且 peda 的 -ex 链容易被它自己的 source 顺序吃掉，脚本写进 cmd.gdb 用 -x 最稳
# gef 常用的：vmmap / telescope $rsp 20 / heap / bins / checksec / context
# gdb-gef 每次启动会先打 "Error while writing index for `./chall': `'/tmp/gef''" ——
# GEF 自己 setup() 里 save gdb-index 把路径加了引号，必然失败，无害无视
# gef 的 start 是 entry-break 别名，停在 _start 而不是 main：要停在 main 就 -ex 'break main' -ex 'run'
# pwndbg 常用的：vmmap / telescope $rsp 20 / heap / bins / checksec / context
# pwndbg 启动会打 debuginfod 提示，实测不拖时间；嫌吵就加 DEBUGINFOD_URLS= 前缀

# 7. seccomp
seccomp-tools dump ./chall                 # 让工具自己跑程序，最省事
seccomp-tools asm rule.txt -a amd64 -f raw # 必须先写文件；-f 可选 inspect(默认)/raw/c_array/c_source/assembly
```

**符号执行**（简单校验、迷宫、约束求解）：

```bash
angr dis ./chall
```

典型脚本骨架：

```python
import angr, claripy
p = angr.Project('./chall', auto_load_libs=False)
s = p.factory.entry_state()
sm = p.factory.simulation_manager(s)
sm.explore(find=0x401234, avoid=0x401300)
print(sm.found[0].posix.dumps(0))
```

---

## Rev

```bash
# 先认文件
file ./chall; strings -a ./chall | head -40

# rizin 交互式看反汇编（-q 批处理，scr.color=0 便于入日志）
rizin -q -e scr.color=0 -c 'aaa; s main; pdf' ./chall

# radare2 同源，二选一
r2 -q -e scr.color=0 -c 'aaa; s main; pdf' ./chall

# Ghidra headless 反编译（自带 DecompileAll.java，见 scripts/）
ghidra-analyze $WORK/proj p1 -import "$PWD/chall" \
  -scriptPath /home/luyx/ctf-skills/ctf-tools/scripts \
  -postScript DecompileAll.java $WORK/all.c

# 工程已建好，只想重跑反编译
ghidra-analyze $WORK/proj p1 -process chall -noanalysis \
  -scriptPath /home/luyx/ctf-skills/ctf-tools/scripts \
  -postScript DecompileAll.java $WORK/all.c
```

> Ghidra 12.2 **删掉了** `DecompileFunction.java`，官方脚本路径里的那个名字会报 `Script not found`。用 `scripts/DecompileAll.java`，输出重定向到文件（`PrintWriter`），避免被 `INFO ... (GhidraScript)` 前缀污染。

**Java / Android**：

```bash
jadx -d $WORK/out ./app.apk
dex2jar classes.dex -o classes.jar      # 转发到 d2j-dex2jar
```

**Python 字节码**：`uncompyle6` / `decompyle3` **不支持 3.12**（报 `Unsupported Python version, 3.12.0`）。优先用 `pycdc`（源码构建）或 `pydisasm`（xdis 带的，能正确解析 3.12 头）：

```bash
pycdc ./chall.pyc
pycdas ./chall.pyc
pydisasm ./chall.pyc
```

还没有的话用标准库兜底：

```bash
python -I -c "
import marshal, dis, sys
f = open(sys.argv[1], 'rb'); f.read(16)
dis.dis(marshal.load(f))
" ./chall.pyc
```

> `python -I` **会忽略 `PYTHONPATH`**，但 ctf-env 的包在解释器自己的 site-packages 里，所以 `-I` 不影响 `import pwn`。不要用宿主 python 加 `PYTHONPATH`。

**动态**：

```bash
frida -U -f com.example.app -l hook.js
frida-trace -U -i 'open*' com.example.app
```

---

## Web

```bash
# 目录爆破（都加 -q / 关进度条，输出写文件）
ffuf -u http://T/FUZZ -w $WL/SecLists/Discovery/Web-Content/raft-medium-directories.txt -mc all -s
feroxbuster -u http://T --no-state -q -w $WL/SecLists/Discovery/Web-Content/common.txt
dirsearch -u http://T -q -o $WORK/ds.json -O json        # 没有 --silent；-O 选格式
gobuster dir -u http://T -w $WL/SecLists/Discovery/Web-Content/common.txt -q --no-progress

# 参数 fuzz / 隐藏参数
arjun -u 'http://T/api' -w $CTF/ctf-env/lib/python3.12/site-packages/arjun/db/small.txt
# ↑ 默认字典要发上千请求，本地靶机会卡 >45s；-w small.txt 才秒回

# 指纹 / 爬虫 / 探活
whatweb http://T
katana -u http://T -duc -nc -d 1
httpx -u http://T -duc -nc -title -silent
hakrawler -d 2 -u < <(echo http://T)          # URL 走 stdin，没有 -url 参数

# 漏洞模板（默认目录 ~/nuclei-templates 已就绪，约 1.4 万个）
nuclei -u http://T -t ~/nuclei-templates/http/cves -duc -nc
# ↑ 全量模板启动慢；-t 指子目录最快。自写 yaml 的 info 段必须有 author，
#   缺了 nuclei 3.11.1 直接判无效：
#   Error occurred loading template ... no template author field provided
# 每次启动还会打两行 Could not read nuclei-ignore file ... .nuclei-ignore —— 无害

# SQL 注入（激活后是 ctf-env 的 1.10.11；不激活是 ~/.local/bin 的 1.9.6）
sqlmap -u 'http://T/?id=1' --batch --dbs

# Flask session
flask-unsign --decode --cookie 'eyJ...'
flask-unsign --unsign --cookie 'eyJ...' --wordlist $WL/rockyou/rockyou.txt
flask-unsign --sign --cookie "{'admin':True}" --secret 's3cr3t'

# JWT
jwt_tool 'eyJ...' -M at
jwt_tool 'eyJ...' -C -d $WL/rockyou/rockyou.txt

# 本地复现 PHP 片段 / 起靶站（静态 PHP 8.3，含 zip、openssl、pdo_sqlite）
php -r 'echo serialize(["admin"=>true]), PHP_EOL;'
php -S 127.0.0.1:8000 -t ./src

# 拦截改包
mitmproxy -p 8080
```

**日志过滤**（`gf` + `qsreplace`）：

```bash
cat urls.txt | gf sqli | qsreplace 'FUZZ' | xargs -I{} ffuf -u {} -mc all -s
```

> `~/.gf/` 已装 23 条 pattern（`gf -list` 可查，含 sqli、xss、ssrf、redirect、lfi 等）。缺的规则自己写一个 json 丢进去：`{"flags":"-E -i","patterns":["..."],"url":"..."}`。`qsreplace` 是替换所有参数值。

---

## Crypto

```bash
# 约束求解（smt2 直接喂）
z3 ./model.smt2

# 哈希识别 → 破解
name-that-hash -t '5f4dcc3b5aa765d61d8327deb882cf99'
hashcat -m 0 -a 3 '5f4dcc3b5aa765d61d8327deb882cf99' '?a?a?a?a?a?a'
hashcat -m 0 hashes.txt $WL/rockyou/rockyou.txt
john --format=raw-md5 --wordlist=$WL/rockyou/rockyou.txt hashes.txt
john --show hashes.txt

# ZIP：字典爆破 / ZipCrypto 已知明文
zip2john enc.zip > zip.hash && john --wordlist=$WL/rockyou/rockyou.txt zip.hash
bkcrack -C enc.zip -c secret.txt -p plain.deflate   # plain.deflate 是明文 zip 的 deflate 压缩字节，不是解压后的内容
bkcrack -C enc.zip -k <k1> <k2> <k3> -D out.zip

# RSA 自动化
RsaCtfTool --publickey pub.pem --private

# 大数 / 椭圆曲线 / 格（sage 10.10 已装）
sage -c 'print(factor(1234567890123456789))'
sage -c 'print(Matrix(ZZ, [[1,2],[3,4]]).det())'

# 没有 sage 时的兜底
python -I -c 'import sympy, gmpy2; print(sympy.factorint(1234567890123456789))'
```

> `sage` 在 `ctf-env/bin/sage`，激活后直接 `sage`。RSA 小指数、共模、Wiener、格基（LLL）都可以用 sage；纯 Python 场景用 `sympy` + `gmpy2`。

---

## 取证

```bash
# 拆包（binwalk 3.1.0，Rust 版；先激活）
binwalk -e -C $WORK ./image.bin
foremost -q -i ./image.bin -o $WORK/fore

# 提取不出文件时，按 binwalk 报的 offset 手工切
dd if=./image.bin of=$WORK/chunk bs=1 skip=<offset> status=none
file $WORK/chunk

# 磁盘镜像
mmls ./disk.img
fls -r -o <offset> ./disk.img
icat -o <offset> ./disk.img <inode> > $WORK/out
dc3dd if=/dev/zero of=$WORK/copy.img hash=md5 log=$WORK/dc3dd.log

# 网络流量
tshark -r ./cap.pcapng
tshark -r ./cap.pcapng -T fields -e ip.src -e ip.dst -e http.request.uri
tshark -r ./cap.pcapng -z follow,tcp,raw,0 -q
tcpdump -nr ./cap.pcap 'tcp port 80' -A

# 元数据
exiftool -S ./file

# YARA 规则扫描（规则目录可用 KB 的 misc/yara-rules）
yara -r ./rules ./target_dir
yara -s ./rule.yar ./sample

# 内存取证（必须有镜像；Windows 镜像首跑要能拉到 PDB symbol）
vol -f ./mem.raw linux.pslist
vol -f ./mem.raw linux.bash
vol -f ./mem.raw windows.pslist
```

> `binwalk` 必须走激活后的 ctf-env 3.1.0。不激活会落到 `~/.local/bin/binwalk`（旧 Python 包装器），一跑就 `AttributeError: module 'capstone' has no attribute 'CS_ARCH_AARCH64'`。
>
> 另外 `-e` 不是万能的：PNG/zip 这类有明确长度的会真提取到 `$WORK/<file>.extracted/<offset>/`；内嵌 ELF 只报 offset、不产出文件（它不知道结尾在哪）。见到 offset 没文件就直接 `dd` 切。

---

## 隐写

| 载体 | 命令 |
|---|---|
| PNG/BMP | `zsteg ./a.png`；`zsteg -E 'b1,rgb,lsb,xy' ./a.png > out` |
| PNG 宽高被改 | 手工修 IHDR，或 `pngcheck -v ./a.png` 看报错 |
| JPEG | `steghide info a.jpg`；`steghide extract -sf a.jpg -xf out.txt`（会提示口令，空密码直接回车） |
| JPEG 口令 | `stegseek ./a.jpg $WL/rockyou/rockyou.txt -xf $WORK/out` |
| JPEG LSB | `jsteg reveal ./a.jpg > out`；`jsteg hide in.jpg msg.txt out.jpg` |
| JPEG 老式 | `outguess -r -k 'pw' a.jpg out.txt`（提取）；`outguess -k 'pw' -d msg.txt a.jpg b.jpg`（嵌入） |
| 通用 LSB | `stegpy ./a.png`；加密的要 `-p`：`stegpy _a.png -p` |
| 音频 | `ffmpeg` 转 wav 后看频谱；`stegseek` 不支持音频 |
| 打包层 | `binwalk -e -C $WORK ./a.png`，然后逐层看 |

```bash
stegseek ./a.jpg $WL/rockyou/rockyou.txt -xf $WORK/out   # -xf 是提取，不带只验证口令
stegpy msg.txt host.png -p                                # 加密嵌入会问两遍口令
stegpy _host.png -p                                       # 解密提取
```

`stegcracker` 装了但已被作者废弃（rockyou 要跑很久），同样的事用 `stegseek` 更快。`stegano-lsb` / `stegano-red` 是 stegano 库的命令行，没有 `steganography` 这个总入口；功能不如 zsteg 全。

---

## 内网 / AD

```bash
nmap -sC -sV -p- 10.0.0.5
fscan -h 10.0.0.0/24

# Kerberos 用户枚举 / 口令喷洒
kerbrute userenum -d CORP.LOCAL --dc 10.0.0.10 users.txt
kerbrute passwordspray -d CORP.LOCAL --dc 10.0.0.10 users.txt 'Summer2026!'

# 无凭据抓 AS-REP
GetNPUsers.py CORP.LOCAL/ -dc-ip 10.0.0.10 -usersfile users.txt -no-pass -format hashcat

# 有凭据
secretsdump.py CORP.LOCAL/user:'pass'@10.0.0.20
psexec.py CORP.LOCAL/user:'pass'@10.0.0.20
wmiexec.py CORP.LOCAL/user:'pass'@10.0.0.20

# AD CS / Certipy 5.1.0
certipy find -u user@corp.local -p 'pass' -dc-ip 10.0.0.10
certipy shadow auto -u user@corp.local -p 'pass' -account target -dc-ip 10.0.0.10

# 隧道
chisel client http://VPS:8000 R:socks
pspy64                      # 无 root 盯 cron / 进程

# 内存里提凭据
pypykatz lsa minidump lsass.dmp

# SSH 爆破用 hydra（medusa 2.3 的 SSH 模块未启用）
hydra -L users.txt -P $WL/rockyou/rockyou.txt ssh://10.0.0.20
```

---

## 卡住了怎么办

| 症状 | 原因 | 处理 |
|---|---|---|
| `command not found`（`pwn`、`ffuf`、`sqlmap`…） | 没激活，或新 shell 丢了 PATH | `source /home/luyx/ctf-tools/activate.sh`；每次 Bash 调用都要重新 source |
| `ModuleNotFoundError` 明明装了包 | 用了宿主 python，或自己设了 `PYTHONPATH` | 用激活后的 `python -I` / `$CTF/ctf-env/bin/python -I`；不要手工设 `PYTHONPATH` |
| `gdb-pwndbg` 起来是裸 gdb、`import pwndbg` 失败 | pwndbg 的 `.venv` 依赖损坏或版本不匹配 | 在 pwndbg 目录重跑 `uv sync --python /home/luyx/ctf-tools/ctf-env/bin/python`；急用先 `gdb-gef` / `gdb-peda` |
| `gdb-gef` 启动打 `Error while writing index for ... '/tmp/gef'` | GEF `setup()` 里 `save gdb-index '{tempdir}'` 多了一层引号 | 无害，忽略；`vmmap` 等命令照常工作 |
| `gdb-gef -ex start` 停在 `_start` 而不是 `main` | gef 的 `start` 是 `entry-break` 别名 | 要停在 main 用 `-ex 'break main' -ex run` |
| `gdb-*-batch` 里 `vmmap` 报 `The program is not being run.` | 用了 `-ex run`，程序跑完退出了 | 批量看内存用 `-ex start`；看崩溃现场用 `-ex run -ex bt` |
| `gf -list` 只有空行 / `gf sqli` 报 `no such pattern` | `~/.gf/` 缺规则 | 本机已装 23 条；仍缺就自己写 `~/.gf/xxx.json`，或 `grep -E` 兜底 |
| `nuclei` 报 `no templates provided for scan` | `-t` 路径写错，或模板目录为空 | 用 `-t ~/nuclei-templates/http/cves`；模板已本地，不需要 `-update-templates` |
| `rizin` 里 `pdg` 不存在 | 0.9.1 没编 decompiler | 用 `pdf` 看汇编，反编译走 Ghidra |
| `ghidra-analyze -postScript DecompileFunction.java` → Script not found | Ghidra 12.2 删了这脚本 | 用 `scripts/DecompileAll.java` |
| `seccomp-tools dump -p PID` → `requires CAP_SYS_ADMIN` | 容器无该 cap | `seccomp-tools dump ./chall` 让工具自己启动进程 |
| `seccomp-tools asm` 读 stdin 报 usage | 必须给 IN_FILE | 写文件再 `asm rule.txt -a amd64 -f raw`；非交互场景 `/dev/stdin` 也能用 |
| `binwalk` 报 `capstone has no attribute CS_ARCH_AARCH64` | 走到了 `~/.local/bin` 的旧 Python 版 | 先 `source activate.sh`，或直接 `$CTF/ctf-env/bin/binwalk` |
| `binwalk -e` 只报 offset 不产出文件 | Rust 版对内嵌 ELF 不知道结尾，不切 | `dd if=... bs=1 skip=<offset>` 手工切，再 `file` 确认 |
| `pngcheck` 报 zlib version 不一致 | 宿主 pngcheck 用的 zlib 与编译期不同 | 只是 warning；`this is neither a PNG` 才是真错 |
| `pwn disasm "$(cat bin)"` → not a hex string | 参数只收十六进制 | `pwn disasm b801000000c3`，或 `xxd -p` 先转 |
| `pwn --version` 报 usage | 不是有效参数 | `pwn version` |
| `searchsploit --version` 报 illegal option | 老脚本不认长选项 | `searchsploit -h`，或直接 `searchsploit <关键词>` |
| `dirsearch --silent` → no such option | 没这参数 | `-q/--quiet-mode`，输出 `-o FILE -O json` |
| `arjun` 卡住不回 | 默认字典太大 | `-w $CTF/ctf-env/lib/python3.12/site-packages/arjun/db/small.txt` |
| `uncompyle6` / `decompyle3` 报 3.12 | 不支持新版字节码 | `pycdc ./x.pyc`、`pydisasm ./x.pyc`，或 `marshal.load` + `dis.dis` |
| `vol` 报 symbol file 找不到 | 没给镜像 / Windows 无 symbol | 必须 `-f 镜像`；Windows 镜像需联网拉 PDB，离线只能做 Linux |
| `stegseek` 对 png 报错 | 只支持 JPEG | PNG 用 `zsteg` / `stegpy` |
| `stegpy` 出 `No encoded info found` | 消息是加密的，没给口令 | 加 `-p` |
| `outguess` 提取不出 | 只适合有纹理的 JPEG，纯色图会失真 | 换 `steghide` / `stegseek` / `jsteg`；提取写 `outguess -r -k pw a.jpg out.txt` |
| `ropper` 输出刷屏 | 进度条写 stderr | `2>/dev/null` 并 `head` |
| `pkill -f 'http.server'` 让整条命令后续不执行 | pkill 返回 144 | 拆成单独一条命令跑 |
| 外网目标慢 / 不通 | 本机没有预置代理 | 需要就自行 `export http_proxy=...`；CTF 题一般只打内网靶机 |
| 拉不到 GitHub | codeload 限速且断流 | 改用 TUNA / 阿里云 / PyPI 清华 / goproxy.cn / ghproxy.net；大文件用 ctf-kb 的 `_refs/range_get.py` |
