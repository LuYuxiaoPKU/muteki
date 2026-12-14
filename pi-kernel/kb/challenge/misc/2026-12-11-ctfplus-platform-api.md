---
title: ctfplus（学习端）平台接口契约：取题、起容器、提交、找题解的可用端点
category: misc
source_run: run-0033
date: 2026-12-11
tags: [ctfplus, 平台接口, API, JWT, 容器题, 题解帖, 批量题库]
---

## 题目特征

目标是 ctfplus 学习端（`www.ctfplus.cn`）的题库：页面是 Vite SPA，HTML 里只有 `<div id="root">`，题目数据全在 XHR 里；要么写脚本批量取题，要么需要题目详情/附件/动态容器。**先摸接口再动手**，比在页面上点快一个数量级。

## 关键步骤

### 鉴权：localStorage 里的裸 JWT

- 登录：`POST /api/user/userLogin`，body `{"account":..., "passWord":...}`，响应里的 token 由前端写进 `localStorage["mario-token"]`（Firefox 对应 `storage/default/https+++www.ctfplus.cn/ls/data.sqlite`；本机也常写到 `~/.config/ctfplus/token`）。
- 用法：**裸 token 直接放头**，`Authorization: <token>`，**没有 `Bearer` 前缀**；有效期约 24 小时，服务端也可能提前撤销；过期/撤销后受保护端点 401（公开端点仍 200），重登见 `[[method/platform/ctfplus-取题与提交]]`。
- 匿名也能读公共题库；但 `isSolved` 过滤只有带 token 才生效（匿名拿到的是全部 3237，登录后未解 2130；run-0063 用 order=2 快照为未解 1686）。

### 取题：三个端点覆盖全部

```bash
# 列表（匿名可用；favoriteId 服务端完全忽略，别指望收藏夹范围）
POST /api/problem/searchPublicProblem   {"page":{"page":1,"size":200},"order":2,"isSolved":0}

# 详情：附件与题面只在这里，列表接口的 attachments 恒为空
POST /api/problem/getProblemDetailInfo  {"id":"<19位内部id字符串>"}

# 登录 + 提交（字段是 answer；problemId 是内部 19 位数字 id 的字符串，不是 P####）
POST /api/user/userLogin                {"account":"…","passWord":"…"}
POST /api/challenge/submit              {"problemId":"<19位内部id>","answer":"<flag>"}
```

- 详情接口有**约 24 小时配额**，批量拉题要先落盘再复用，别反复拉。
- 附件域名 `cdn.ctfplus.cn`；抓下来的文件先 `file`/`zipinfo` 校验，本部署里出现过"482 字节 zip"其实是 SPA 回退页。

### 动态容器题：每个副本单独起、单独交

```bash
POST /api/challenge/start        {"problemId":"…","vpnCount":0}   # 返回 <port>-<uuid>.challenge.ctfplus.cn
POST /api/challenge/stop         {"problemId":"…"}                # 必须精确 body，多字段/数字会 container not found
GET  /api/problem/getContainerInfo                                # 查当前运行中的实例（POST 404）
```

- `POST /api/problem/getDynamicAttachment {"problemId":"…"}` 取动态附件；详情接口的键是 `id`，别混。
- run-0063 实测：动态题历史 flag 跨实例无效（755 道动态题）；容器起后有 8–20 秒（部分 60–100 秒）502 窗口，404 表示实例已没，要重新 start。

- 同一道题有两份副本（`1836…` / `1985…`）时，**提交只作用于其中一个**：另一副本 `isSolved` 仍是 false，必须各自起容器、各自提交。
- 容器配额常见 3/3，到顶就换题，别排队等。

### 题解与讨论：直接可搜

```bash
# 按题目取讨论/题解（postType=2 是题解）
POST /api/post/getPostList  {"problemId":"<19位内部id>","page":{"page":1,"size":20}}
POST /api/post/getPostDetail {"id":"<postId>"}
# 旧版全局流：postType=2 题解 / 1 讨论
POST /api/post/getPostList  {"postType":2, "pageNum":1, "pageSize":20}
```

- `discussion/getDiscussionThreadState` 在本部署 404，讨论区只能走帖子/评论接口。
- 帖子列表的 `content` 常为空，必须 `getPostDetail` 取正文（tiptap JSON）；`contentMode=preview` 空帖不一定是付费墙。
- 题解帖正文经常直接给出可用 payload 甚至 flag；**但先确认与当前实例/平台答案一致**（导入题答案会重生成，见《flag 从哪来》那篇与 `r516`）。

## 可复用命令

```bash
TOKEN=$(python3 - <<'PY'
import sqlite3, json, glob
p = glob.glob('/home/*/.mozilla/firefox/*/storage/default/https+++www.ctfplus.cn/ls/data.sqlite')
db = sqlite3.connect(f'file:{p[0]}?mode=ro', uri=True)
print(json.loads(db.execute("select value from data where key='mario-token'").fetchone()[0]))
PY
)
curl -s -X POST https://www.ctfplus.cn/api/problem/searchPublicProblem \
  -H "Authorization: $TOKEN" -H 'content-type: application/json' \
  -d '{"page":{"page":1,"size":200},"order":2,"isSolved":0}'
```

## 踩坑 / 失败路径

- **把 token 当成 `Bearer xxx` 发**：401，且文档里没人写过前缀——这个平台就是裸头。
- **在收藏夹上做范围**：`favoriteId` 被服务端忽略，收藏夹永远是那 2130 条全集的一部分。
- **只拉列表就下附件**：列表 `attachments` 恒空，必须打详情；批量拉详情会撞 24 小时配额。
- **对已解题重复提交来"校准"**：平台对已解题直接短路返回正确（`isCorrect:true, submited:false, score:100`），`submit` 因此不能用来判断 flag 语义是否宽松；只有首解前的 `false→true` 能验证候选。
- **提交字段写 `flag` / problemId 传 `P####`**：字段是 `answer`，problemId 是 19 位内部数字 id；非字符串 `answer` 直接 HTTP 400。
- **以为 `isSolved` 列表可信**：早期观测有假阳性，关键题用 `getSolveRecord`/详情复核。
- **preview 空帖当付费墙**：run-0063 实测有免费题也 preview 且正文为空。
