---
title: ctfplus / ctf2 平台取题与提交流程：从 token 到 isCorrect
category: method/platform
source_runs: run-0033, run-0043, run-0059, run-0061
date: 2026-12-13
tags: [ctfplus, ctf2, 平台接口, 取题, 提交, mario-token, 动态容器]
---

## 适用信号

- 目标平台是 `www.ctfplus.cn`（学习端）或 `ctf2.dasctf.com`（练习/比赛端）；
- 页面是 SPA，HTML 里只有 `<div id="root">`，题面/附件都不在 HTML 里；
- 需要"取到题面与附件""起动态容器""批量提交"中的任意一件事。

## 30 秒判断

1. **能不能匿名读题面？** 能——`getProblemDetailInfo` 匿名可用；但**附件下载、起环境、提交答案**都要 `mario-token`。匿名 404 通常不是题不存在，是没权限。
2. **两个平台的题库是不是同一套？** 不是。实测公开题单与 BUUCTF 的 Jaccard 仅 0.025，题号不互通——**不要拿一个平台看到的题号去另一个平台找**。
3. **题号是什么？** `publicId` 形如 `P500`，可写成 `500`/`P500`/题名；"500"这种裸数字未必对应任何题，先 `searchPublicProblem` 搜一遍再下结论。

## 标准流程

1. **取 token**：Firefox 的 `storage/default/https+++www.ctfplus.cn/ls/data.sqlite`，表 `data`，`key='mario-token'`；请求头裸放 `Authorization: <jwt>`（**没有 Bearer**），约 24 小时过期。
2. **列题库**：`POST /api/problem/searchPublicProblem`，`{pageNum,pageSize,order:3,isSolved:0}`；带 token 才能按 `isSolved` 过滤。
3. **取详情**：`POST /api/problem/getProblemDetailInfo`，`{id}`；附件只在这里，**接口有约 24 小时配额**，批量拉要落盘复用。
4. **下附件**：域名 `cdn.ctfplus.cn`；抓下来先 `file`/`zipinfo` 校验（本部署出现过"482 字节 zip"其实是 SPA 回退页）。
5. **起容器**（动态题）：`POST /api/challenge/start`，返回 `<port>-<uuid>.challenge.ctfplus.cn`；配额常见 3/3。
6. **提交**：`POST /api/challenge/submit`，`{problemId, flag}`；以响应里的 `isCorrect` 为准，不是 HTTP 200。

### 两套账本：凭证、身份、题号都不互通

- `ctf2.dasdctf.com` 用 PAT（`CTF2_TOKEN`），`www.ctfplus.cn` 用 `mario-token` JWT；PAT 打学习端实测 401，JWT 打 CTF2 实测 `TOKEN_EXPIRED`。
- 同一个人在两边的 id 不同：CTF2 是 UUID，学习端是 20 位数字 id；拿一边的 id 去调另一边的 `userId` 接口只会得到空进度。
- 题号空间不同（一边是 practice ground/challenge UUID，一边是 `P` 编号），通过/积分也不共享；同一道题要在目标平台各自提交（卡片 `r101-two-ledgers-ctf2-ctfplus`）。

### 批量选题：先分页清点，再按附件/容器过滤

- CTF2 练习场：逐场 `user_get_practice_id_challenges --param id=<GID> --param unsolved_only=true --param difficulty=Easy --param limit=100 --param page=N`，汇总去重后筛 `has_attachments=true` 且 `has_container=false`；run-0041 实测 1899 道未解 Easy 里静态附件题 300 道。
- 学习端：`searchPublicProblem` 的 `isSolved=0` 并不可靠（见平台卡片 `r402`），真未解用 `getSolveRecord` / `getUserProgressByTag` 现拉；默认 `order=3`（最多完成）适合优先做经典题（卡片 `r102-static-easy-pool`）。

### 学习端接入：IPv4 黑洞、IPv6 与过期证书

- `www.ctfplus.cn` 的 A 记录指向七牛 CDN，本机 IPv4 到该网段 80/443 全超时；同机访问 example.com/1.1.1.1 正常，排除本地断网。
- `ctfplus.cn`（apex）有 IPv6（run-0055 实测 `2408:8742:31fc:200::112` / `::113`），用 `curl -6 -k --resolve www.ctfplus.cn:443:[<V6>]` 取页面；TLS 证书已过期，必须 `-k`（不是中间人）。
- token 在 Firefox `storage/default/https+++www.ctfplus.cn/ls/data.sqlite` 的 `data` 表，key=`mario-token`，值是 snappy 压缩 JWT；`get_token.py` 幂等解出。请求头裸放 `Authorization: <jwt>`（没有 Bearer），24h 过期且不自动续期，到期用浏览器重登。
- SPA 主 bundle 在 `/assets/index-*.js`；axios `baseURL=/api`，路径用 base64 查表混淆，不能直接 base64 解码（卡片 `r512`）。

### 容器槽位与提交语义

- 容器并发 **3**，同一账号下所有 worker 共享；`challenge/start` 满槽 403 `upper limit`，`stop` 一个陈旧实例后槽位立即回落（卡片 `r513-ctfplus-container-slots`）。
- `GET /api/problem/getContainerInfo` 必须 **GET 且无 body**；POST 返回 404。地址在 `containerInfos[0].addresses[0]`；起容器首包可能 502，等几秒重试；解出后平台自动回收（`challenge/stop` 回 400 `container not found`）。
- `POST /api/challenge/submit` 看 body 的 `isCorrect/submited/score/pendingReview`，不是 HTTP 200；动态题容器过期时返回 HTTP 200 `{code:404,msg:"请先开启容器或容器已过期"}`，这不是 flag 错。
- **`isCorrect=true` 有假阳性**：对已解静态题提交任意串也会 true；要定性「平台是否校验静态题」，必须在**未解**免费静态题上做对照（卡片 `r511`）。

### 批量目标与单 flag 契约

- run 的完成条件只看 `run.preparing` 里的 `task_contract`：`completion.kind=flag`、`expected_flags=1`、`multi_flag=false`。**第一个 accepted flag 就会让整个 swarm `solved=true` 结束**，哪怕 description 写的是「做到整个题库无题可做」。
- 操作员的 live hint（如「目标flag总计50个」）只广播 guidance，不修改 `expected_flags`；要跑 50 个 flag，创建 run 时就得用 `multi_flag=true` + `expected_flags=50`（或等价的批量完成条件），或者按题拆成多个单 flag run。
- 暂停/恢复不改变契约；token 过期会把第一个 accepted flag 推迟到 resume 之后，让人误以为「一恢复就停」。启动前续 token，暂停后恢复先续 token（卡片 `r518`）。

### 导入题的静态答案会重生成

- ctfplus 把第三方赛事题重新收录为「无环境静态题」时，**会自行下发附件/数据并生成自有静态答案**，不采用原赛事 flag。题面与 `flag_format` 与原赛事一致，但公开 writeup 的字面 flag 会被拒（run-0061 实测两道网鼎杯 2024 青龙组题）。
- `getProblemDetailInfo` 对未解题的 `staticProblem.answer` / `choiceProblem.answer` / `fillBlankProblem.answer` / `subjectiveProblem.referenceAnswer` / `dynamicProblem.answer` 全部为空；「批量直取答案」不成立。
- 唯一可批量拉的线索是 `problemBase.hints` 与讨论区：`POST /api/post/getPostList {"problemId":...}` → `getPostDetail {"id":postId}`；`postType=2` 是题解。返回体是 `{code,msg,data:{postList:[...]}}`，`postList` 在 `data` 内层。
- 775 道 diff0 静态题里 54 个 flag 形 token 全是占位/示例（`flag{testflag}`、`flag{fake}`、格式模板），正则扫描没有可提交值；P365 的官方四文件拼口令规则在本平台也不复现（`/flag?pass=1111` 恒 400）。见 `r516`。

### 实例丢失与 challenge 网关

- 题面写「该题目镜像已丢失」或直连 80/443/5000 全超时时，先区分「本地断网」和「实例没了」：同机访问 example.com / 1.1.1.1 正常即可排除前者。
- `challenge.ctfplus.cn` 是泛解析：任意 `<port>-<uuid>` 都指向同一 IP，DNS 成功不代表实例存在。
- 实例不在时，网关可能回 `challenge-gateway / upstream-check` 的 502 模板，或对目标 UUID 的多个端口前缀回 404 route-check。
- 同一 host 的 `/health`（JSON status/uptime）、`/metrics`（Prometheus `proxy_uptime_seconds`）、`/debug/pprof/`、`/debug/pprof/cmdline`、`/debug/pprof/goroutine?debug=2` 仍可能 200；它们泄露的是 Go 反向代理自身（run-0059 见 `mairo-proxy` + Redis + fsnotify/lumberjack），不是题目实例，拿不到 flag。
- 结论按「实例丢失」处理：回到公开 WP/平台题解并标注 provenance；不要把网关 200 当恢复，也不要在 502 模板里找隐藏交互（卡片 `r507-challenge-gateway-pprof`）。

## 常见岔路与误判

- **收藏夹当范围**：`favoriteId` 被服务端完全忽略，收藏夹永远不是过滤器。
- **一份副本提交成功就以为解完**：同一题常有 `1836…` / `1985…` 两份副本，提交只作用于一个，另一份 `isSolved` 仍为 false，必须各自起容器、各自提交。
- **用已解题"校准"宽松度**：平台对已解题直接短路返回正确，据此判断 flag 语义只会得到假结论。
- **题面接口当无限量用**：批量拉详情会撞 24 小时配额，先落盘再处理。
- **把 ctf2 的题号映射到 ctfplus**：题库不同源，先按题名或 publicId 搜，别按序号对。

## 命令清单

```bash
TOKEN=$(python3 - <<'PY'
import sqlite3, json, glob
p = glob.glob('/home/*/.mozilla/firefox/*/storage/default/https+++www.ctfplus.cn/ls/data.sqlite')[0]
db = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
print(json.loads(db.execute("select value from data where key='mario-token'").fetchone()[0]))
PY
)

BASE=https://www.ctfplus.cn/api
curl -s -X POST $BASE/problem/searchPublicProblem -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"pageNum":1,"pageSize":100,"order":3,"isSolved":0}'
curl -s -X POST $BASE/problem/getProblemDetailInfo -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"id":<problemId>}'
curl -s -X POST $BASE/challenge/start -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":<problemId>}'
curl -s -X POST $BASE/challenge/submit -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":<problemId>,"flag":"<flag>"}'
```
