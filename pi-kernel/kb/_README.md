# 本项目的实战笔记语料

这里的每一篇都来自一次真实的解题 run，是这个仓库自己的 CTF 经验库。它作为**独立语料**被检索：

| | |
|---|---|
| 语料标签 | `project-kb`（`knowledge_search` 的 `corpus` 参数） |
| 宿主路径 | `pi-kernel/kb/` |
| 镜像内路径 | `/opt/pi-kernel/kb/` |
| 宿主索引 | `pi-kernel/pi-home/rag/project-kb.sqlite`（`pi-kernel/rag/install.sh` 维护） |
| 镜像内索引 | `/home/kali/knowledge/project-kb.sqlite`（构建时生成） |

它与宿主那份 `~/ctf-kb` 并列，不是它的子目录：这里的笔记随仓库、随 Worker 镜像发货，CI 也能带上；那份 6.2 GB 的语料只在有它的机器上存在。两套语料的入库方式、门禁与递归改进流程见 [`_OPERATIONS.md`](_OPERATIONS.md)。

## 一篇笔记长什么样

```
pi-kernel/kb/
  _README.md            # 本文件
  _template.md          # 案例笔记的模板
  method/               # 方法层：按域组织的解题思路（先查这一层）
    platform/ crypto/ forensics/ web/ reverse/ pwn/
  challenge/            # 案例层：一次真实 run 的单题记录
    misc/ web/ crypto/ ...
```

两层各写各的：**方法层讲"拿到这类信号先做什么"**（判别树 + 标准流程 + 岔路），**案例层讲"这一次是怎么解的"**（证据与命令）。案例层用一行 `[[method 笔记]]` 回链到方法层，内容不重复。搜题时先看方法层，再看案例层。

文件名：`<YYYY-MM-DD>-<短横线 slug>.md`。以 `_` 开头的文件（本文件与模板）**不参与索引**——它们是语料的家具，模板里的四个标题会命中每一个问题，只会把真正的答案挤出前排。slug 用能被人搜到的词，例如 `space-sound-audio-dtmf-apt.md`。

四节标题是检索质量的关键——`knowledge_search` 的 bm25 权重是 heading 4.0、path 2.0、body 1.0，分块 1200 字符：把可复用的结论写在小标题下、每块只讲一件事。

## 怎么产生一篇

1. 解完一道题后，从那次 run 的证据里生成草稿：

   ```
   python3 pi-kernel/scripts/kb-capture.py run-0023 --dry-run   # 先看会写什么
   python3 pi-kernel/scripts/kb-capture.py run-0023
   ```

   草稿来自 `.state/graphs/<run>/shared_graph.db` 的 `observations` 与 `pocs`（含本次真正跑通的命令），加上 `runs` 文档里的题目元信息。

2. 人工补「为什么」——工具只摘录证据，不编解释。判断标准：三个月后的自己只看这一篇，能不能据此重做一遍。
3. 历史 writeup 也可以批量导入：`python3 pi-kernel/scripts/import-writeups.py <writeup 根目录>`。
   它按 `<problem>/writeup.md` 读入，统一成上面四节，并在导入时脱敏（flag、token、宿主路径、
   非回环 IP 一律替换；`结论` 里只有答案的段落会被丢掉）。导入后仍需人工补「为什么」。
4. 提交。索引在宿主上由 `pi-kernel/rag/install.sh` 刷新（它会自己发现内容变了），镜像则要重建才带上新笔记。

## 不允许出现的东西

草稿生成时会强制处理这两类，人工编辑时也请守住：

- **flag 值**：只写 flag 的形状与验证方式（`flag{...}` 精确包裹、大小写敏感、平台 `result:true`），不写具体字符串。这个仓库是公开的。
- **绝对宿主路径**：不写 `/home/<user>/...`。用 `<state>/sessions/<run>/shared/...` 这类相对说法，命令里保留 `shared/...` 就够复现。

另外不要把密钥、Cookie、会话 token 抄进笔记：写"用浏览器会话 Cookie 调 `/api/challenge/*`"这类方法即可。
