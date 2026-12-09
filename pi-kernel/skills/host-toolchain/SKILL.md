---
name: host-toolchain
description: 本机工具链自检。在规划或动手前确认 skill 描述的 /home/luyx/ctf-* 路径在这台机器上是否成立、哪些入口实际缺失、哪些入口重复，并把结论作为一条 fact 记进棋盘。触发词：工具链、本机、环境、有没有装、缺什么、装了吗、command not found、ImportError、版本、冗余、重复入口、自检、探针、换机器。
---

# 宿主工具链自检

> 本 skill 随内核发布（`pi-kernel/skills/host-toolchain`），由 `pi-home/bin/pi` 启动器以 `--skill` 加载；
> 只有宿主存在 `/home/luyx/ctf-tools` 时才会被广告出来（`PI_KERNEL_CTF_TOOLS` 可改指向）。

## 为什么要有它

`ctf-tools` 和 `ctf-kb` 都是按绝对路径写的说明书。换机器、补装、删包之后说明书可能已经不成立，盲目照着走会在命令跑到一半时 `command not found` 或 `ModuleNotFoundError`，白烧一轮。这个 skill 的作用是：**开工前把"这台机器上到底有什么"变成棋盘上的一条事实**，后续 Step 直接引用，不重复探。

## 什么时候跑

- 每个 run 的第一个 Step，跑一次，结果记进棋盘；
- 准备依赖某个具体工具，而棋盘里还没有对应 fact 时；
- 命令回执里出现 `command not found`、`No module named`、激活失败时。

只跑一次。之后以棋盘 fact 为准，不要每轮重探。

## 怎么跑

探针只用标准库，不联网、不写文件、不触发工具有副作用的动作，通常 0.1s 内返回：

```bash
probe=$(ls /home/luyx/muteki-pi/pi-kernel/pi-home/install/releases/*/extras/skills/host-toolchain/scripts/probe.py 2>/dev/null | tail -1)
[ -n "$probe" ] || probe=/home/luyx/muteki-pi/pi-kernel/skills/host-toolchain/scripts/probe.py

python3 "$probe" --summary     # 一行结论，先自己看
python3 "$probe"               # 完整 JSON，作为 fact 的证据
python3 "$probe" --versions    # 额外取便宜入口的版本号（ghidra/vol 这类慢的不取）
```

字段含义：

| 字段 | 说明 |
|---|---|
| `roots.ctf-tools` / `roots.ctf-kb` | 路径、是否存在、各入口条目数（`bin` / `go/bin` / `ctf-env/bin`） |
| `tools.<name>` | `present` 与 `where`：能在哪些根目录解析到（`bin` > `go/bin` > `ctf-env/bin` > `local/bin` > `PATH`） |
| `feasibility` | `present` / `described` / `ratio` / `missing`：这个工具链在这台机器上的可行性读数 |
| `redundancy` | 能从多个根目录解析到的入口清单，即"重复入口"，不是第二份工具 |

## 记入棋盘

每个 run 只提交一次。先查重，避免后续 Step 重复提交：

```bash
python3 "$MUTEKI_BLACKBOARD_SCRIPT" query --type fact --search 宿主工具链 --cursor 0
```

没有就落一份完整清单（这条 shell 回执会给出 artifact ID，例如 `art-42`），再提交一条精简 fact：

```bash
python3 "$probe" > shared/host-toolchain.json
```

```bash
python3 "$MUTEKI_BLACKBOARD_SCRIPT" submit-fact \
  '宿主工具链：关键入口 43/44 可用，ctf-tools 与 ctf-kb 均在位' \
  'ctf-tools 在位（bin 58、go/bin 37、ctf-env/bin 1219）；ctf-kb 在位；关键入口 43/44 可用，缺 rabin2；35 个入口可从多个根目录解析，取 bin/ 优先。完整 JSON 见 artifact。' \
  --evidence art-N
```

上面的数字和 `art-N` 只是格式示例，**必须用你这一轮 `--summary` 的真实结果**。fact 正文只写结论和缺口，控制在 1KB 以内，完整清单留在 artifact 里。

如果当前会话没有 `$MUTEKI_BLACKBOARD_SCRIPT`（规划器、reason、普通 pi 会话都可能是这种情况），就不要试图调它：把 `--summary` 的结论直接写进你这一次的输出或 `working_notes`，由真正执行 Step 的 worker 负责落成 fact。

## 判读纪律

- `feasibility.missing` 非空 → 不要假设这些工具可用。计划里要么换 `where` 里存在的等价入口，要么先补装再重探，并在 fact 里写清补装了什么。
- `redundancy` 里的条目不是第二份工具。取 `where[0]`（`bin/` 优先），规划覆盖度时别重复计数。
- `roots` 里某项 `present: false` → 对应 skill 在本机不可用（启动器也不会广告它），不要引用它的路径，改走 `knowledge_search` 或手工方案。
- 探针只证明"能解析到"，不证明"能跑通"。关键一步仍要在真实命令里验证，尤其是需要 `ctf-env` 里 Python 包的场景：`source /home/luyx/ctf-tools/activate.sh` 之后再调用。
