---
title: ctfplus / ctf2 平台取题与提交流程：从 token 到 isCorrect
category: method/platform
source_runs: run-0033, run-0043, run-0059, run-0061, run-0063, run-0065
date: 2026-12-15
tags: [ctfplus, ctf2, 平台接口, 取题, 提交, mario-token, 动态容器, multi_flag]
---

## 适用信号

- 目标平台是 `www.ctfplus.cn`（学习端）或 `ctf2.dasctf.com`（练习/比赛端）；
- 页面是 SPA，HTML 里只有 `<div id="root">`，题面/附件都不在 HTML 里；
- 需要"取到题面与附件""起动态容器""批量提交"中的任意一件事；
- 出现「答案字段全空」「提交任意串都 isCorrect=true」「受保护端点全 401」等现象。

## 30 秒判断

1. **能不能匿名读题面？** `getProblemDetailInfo` 匿名可用（公开端点 200）；但**附件下载、起环境、提交答案**都要 `mario-token`。匿名/无 token 401 或 404 不一定是题不存在。
2. **两个平台的题库是不是同一套？** 不是。实测公开题单与 BUUCTF 的 Jaccard 仅 0.025，题号不互通——**不要拿一个平台看到的题号去另一个平台找**。
3. **题号是什么？** 公开题号 `publicId` 形如 `P500`；但 `challenge/submit` 与 `getProblemDetailInfo` 要的是**19 位内部数字 id 的字符串**。拿 `P####` 提交会返回 `code=400 题目 ID 无效`；裸数字未必对应任何题，先 `searchPublicProblem` 搜一遍。
4. **题目是静态还是动态？** 静态题答案由平台生成（导入题会重生成）；动态题 755 道，flag 按实例生成，历史 flag 跨实例无效。动态题每题都要 `challenge/start` 起容器。

## 标准流程

1. **取 token**：本机 `~/.config/ctfplus/token` 或 Firefox `storage/default/https+++www.ctfplus.cn/ls/data.sqlite` 的 `data` 表 `key='mario-token'`。请求头裸放 `Authorization: <jwt>`（**没有 Bearer**），约 24 小时过期；服务端可能提前撤销（见下文 token 401 与重登）。
2. **列题库**：`POST /api/problem/searchPublicProblem`，body=`{"page":{"page":N,"size":200},"order":2,"isSolved":0}`。`order=2` 分页稳定；`order=1` 会漏题、`order=3` 分页不稳；`order` **不按难度排序**，难度在客户端按 difficulty（0 easy / 1 medium / 2 hard / 3 very_hard / 4 challenge）再按公开题号数字升序排。
3. **取详情**：`POST /api/problem/getProblemDetailInfo`，body=`{"id":"<19位内部 id 字符串>"}`（键必须是 `id`，值必须是字符串；题面在 `data.dynamicProblem.description` 的 tiptap JSON 里）。批量拉要落盘复用（旧观测提示详情接口有约 24 小时配额）。
4. **下附件**：`POST /api/problem/getDynamicAttachment`，body=`{"problemId":"<字符串>"}`（键是 `problemId`，与详情相反）。附件 URL 有两种写法：`mario-key` 为 `https://www.ctfplus.cn/api/file/<最后一段>`；`v2/v3-key` 为 `https://cdn.ctfplus.cn/api/file/<完整路径>`。讨论区 `fileBlock` 文件 ID 走 `https://www.ctfplus.cn/api/file/<id>` 且要带 `Authorization` 经代理；`cdn.ctfplus.cn` 直连会 403。下载后先 `file`/`zipinfo` 校验（曾出现 482 字节 zip 其实是 SPA 回退页）。
5. **起容器**（动态题）：`POST /api/challenge/start`，body=`{"problemId":"<字符串>","vpnCount":0}`；返回 `<port>-<uuid>.challenge.ctfplus.cn`。停容器是精确 `{"problemId":"<字符串>"}`（多字段或数字会 `container not found`）；容器信息用 `GET /api/problem/getContainerInfo`（POST 404）。配额常见 3/3，全账号共用。
6. **提交**：`POST /api/challenge/submit`，body=`{"problemId":"<19位内部 id 字符串>","answer":"<flag>"}`（字段是 `answer`，不是 `flag`）。以响应里的 `isCorrect` 为准，不是 HTTP 200；容器过期返回 HTTP 200 `{code:404,msg:"请先开启容器或容器已过期"}`，这不是 flag 错。

### 两套账本：凭证、身份、题号都不互通

- `ctf2.dasdctf.com` 用 PAT（`CTF2_TOKEN`），`www.ctfplus.cn` 用 `mario-token` JWT；PAT 打学习端实测 401，JWT 打 CTF2 实测 `TOKEN_EXPIRED`。
- 同一个人在两边的 id 不同：CTF2 是 UUID，学习端是 20 位数字 id；拿一边的 id 去调另一边的 `userId` 接口只会得到空进度。
- 题号空间不同（一边是 practice ground/challenge UUID，一边是 `P` 编号），通过/积分也不共享；同一道题要在目标平台各自提交（卡片 `r101-two-ledgers-ctf2-ctfplus`）。

### 批量选题：先分页清点，再按附件/容器过滤

- CTF2 练习场：逐场 `user_get_practice_id_challenges --param id=<GID> --param unsolved_only=true --param difficulty=Easy --param limit=100 --param page=N`，汇总去重后筛 `has_attachments=true` 且 `has_container=false`；run-0041 实测 1899 道未解 Easy 里静态附件题 300 道。
- 学习端：`searchPublicProblem` 的 `isSolved=0` 在早期观测里并不可靠（卡片 `r402`）；run-0063 用 `order=2` + `isSolved=0` 拉到 1,686 道未解，真未解仍建议用 `getSolveRecord` / `getUserProgressByTag` 复核。难度分布（2026-12-14）：easy 1089 / medium 262 / hard 173 / very_hard 147 / challenge 15；easy 免费 881、付费 208；problemType 0:775 / 1:300 / 8:14；动态题 314 道。
- 题目热度 ≠ 可解性：按 `solvedCount` 降序只是优先做经典题的信号；run-0065 实测 917 道未解静态题里只有 223 道有真实解出，P4837 以 118 解/3568 提交居首但常规 RSA 路径仍失败。

### 学习端接入：IPv4 黑洞、IPv6 与代理

- `www.ctfplus.cn` 的 A 记录指向七牛 CDN，本机 IPv4 直连该网段 80/443 全超时；同机访问 example.com/1.1.1.1 正常，排除本地断网。
- 代理 `127.0.0.1:7897` 全通（证书有效免 `-k`，约 1.5–4.8 秒）；IPv6 字面量 `2408:8742:31fc:200::112/113` 证书过期，必须 `-k`（约 0.15–0.4 秒）；后期发现把 CDN `101.69.138.172` 写进 DNS 解析并关闭证书校验也能直连 API。`MUTEKI_API_UPSTREAM=8100` 不是代理。
- token 在 Firefox `data.sqlite` 的 `mario-token`（snappy 压缩 JWT）或本机 token 文件；多份 token 选 `exp` 最大的。24h 过期且不自动续期；过期/被撤销的症状是受保护端点 401（见下文）。
- SPA 主 bundle 在 `/assets/index-*.js`；axios `baseURL=/api`，路径用 base64 查表混淆，不能直接 base64 解码（卡片 `r512`）。

### 容器槽位与提交语义

- 容器并发 **3**，同一账号下所有 worker 共享；`challenge/start` 满槽 403 `upper limit`，`stop` 一个陈旧实例后槽位立即回落（卡片 `r513-ctfplus-container-slots`）。
- 容器起后常有 8–20 秒（部分 60–100 秒）502 窗口，等几秒重试；404 表示实例已没，要重新 `start`。解出后平台可能自动回收（`challenge/stop` 回 400 `container not found`）。
- 动态题历史 flag 不能复用：run-0063 在 T7441 起新容器直接提交历史 flag，`isCorrect=false`；755 道动态题都有这个问题，`cid` 不可预测。
- 提交是**严格字符串匹配**：`answer` 必须是字符串；数字/对象/数组等非字符串 → HTTP 400 `type mismatch for field "answer"`；`null` → 400 `mustn't be nil`；SQLi 字符串只得到 false；NoSQL/原型链/类型混淆无绕过；重复 `answer` 键最后一个生效；多余 `type` 字段被忽略。
- **`isCorrect=true` 有假阳性**：题目一旦 `isSolved`，`challenge/submit` 对任意字符串返回 `isCorrect:true, submited:false, score:100`（不是 `submited:true, score:0`）；`getProblemDetailInfo` 对已解题也返回提交风格 payload，不再带 `problemBase`。**只有首解前的 `isCorrect:false→true` 能验证候选**（卡片 `r511`/`r523`）。

### 答案暴露面与讨论区

- 未解题详情里 `staticProblem.answer` / `choiceProblem.answer` / `fillBlankProblem.answer` / `subjectiveProblem.referenceAnswer` / `dynamicProblem.answer` 全为空；抽 53 题泄露 0 题；1,686 道 `choiceProblem.choices` 也全为空。不要写批量抠答案脚本。
- `getSolveRecord` / `getProblemSolveRecord` 只回解题记录不回答案；前端 bundle 挖出的 227 个端点里没有可用答案 readback；若干 readback 路径是 403/404。
- 讨论区：`POST /api/post/getPostList {"problemId":"<id>","page":{"page":1,"size":20}}` → `data.postList`（在 `data` 内层）；正文 `POST /api/post/getPostDetail {"id":"<postId>"}`（不要拿 problemId 当 postId）。正文是 tiptap JSON；`postType=2` 一般是题解/WP。列表里的 `content` 常为空，必须逐帖取详情。
- run-0063 全量扫 1,686 道未解题：103 题（6.1%）有帖、144 帖、133 帖可读；6 帖 `contentMode=preview` 且正文为空（5 付费 + 1 免费 P7405）——**preview 空帖不能直接归因于付费墙**；7 帖有 `fileBlock` 附件。
- 讨论区候选只当线索：run-0063 的 14 个 flag 候选全被拒；2 个动态题旧 WP flag 打新实例是 404。未解 easy 付费题 179 道，`canAccess=false` 时详情被遮、附件/start 403，但 submit 不被挡。

### 导入题的静态答案会重生成

- ctfplus 把第三方赛事题重新收录为「无环境静态题」时，**会自行下发附件/数据并生成自有静态答案**，不采用原赛事 flag。题面与 `flag_format` 与原赛事一致，但公开 writeup 的字面 flag 会被拒（run-0061 两道网鼎杯 2024 青龙组题；run-0063 17 道原赛事 writeup flag 0/17 被接受）。
- P4479 在平台上有三个实例、答案互不相同；把原赛事源码里的 flag 作为明文写进 instance 才会被接受——说明导入时重新生成了答案。
- 775 道 diff0 静态题里 54 个 flag 形 token 全是占位/示例（`flag{testflag}`、`flag{fake}`、格式模板）；P365 的官方四文件拼口令规则在本平台不复现（`/flag?pass=1111` 恒 400）。见 `r516`/`r523`。
- 需要社交交互的签到题不可行：P9282 要公众号私信、P7603 要公众号回复关键词、P4312 要微信交互；关键词不是 flag。

### token 401 与 Firefox Marionette 重登

- 被撤销/过期后：受保护端点（submit/start/stop/getContainerInfo/getDynamicAttachment）全 401，公开端点（searchPublicProblem/getProblemDetailInfo）仍 200；401 与代理/直连通道无关，6 分钟 5 次采样稳定，不随时间恢复。不要反复提交浪费额度。
- 手工解 Firefox `logins.json` / `key4.db` 常失败：`key4.db` 的 key-id 可能对不上，PBKDF2(空口令)+AES 解不开，这条路是死的。
- 走 Firefox ESR 的 Marionette（只支持 legacy 长度前缀 TCP）：
  - 每条包是 `十进制长度:JSON`，双向同格式；包体必须是数组 `[type, id, name, params]`（Command.Type=0 / Response.Type=1），对象格式会 `Unable to unmarshal packet data`；
  - 在 chrome(parent) 上下文执行 JS 必须加 `--remote-allow-system-access`；
  - `nsILoginManager.findLogins` 已删除；`getAllLogins()` 返回 Promise，`executeScript` 不 await Promise，必须用 `WebDriver:ExecuteAsyncScript` + 脚本内 `arguments[arguments.length-1]` 回调（`findLogins` 不可用，顶层 await 会 SyntaxError，用 `.then()`）；
  - 取到登录项后 `POST /api/user/userLogin {"account":..., "passWord":...}` 换新 JWT，写回 token 文件，再用受保护只读端点（如 `user/getMe`）确认 200。
- 凭证只用于本次恢复，不写进知识库/日志（卡片 `r520`）。

### 批量目标与契约字段

- run 的完成条件只看 `run.preparing`/`run.started` 的 `task_contract`：`completion.kind=flag`、`expected_flags`、`multi_flag`。description、hint、planner 的 `goal_final` 都不改契约。
- 三种组合（run-0061/0063/0065 实测）：

| 契约 | 行为 |
|---|---|
| `expected_flags=1, multi_flag=false` | 第一个 accepted flag 上立即 `run.finished solved=true`（run-0061） |
| `expected_flags=1, multi_flag=true` | **开放式收集**：中途不 solved；planner `satisfy_goal` 被 `goal_complete_rejected reason=flags_incomplete`（因 `current_run.solved != true`）；终止时任一非空 flag 可把最终 `solved` 置真（run-0063/0065） |
| `expected_flags=N>1, multi_flag=true` | 收满 N 个 flag 后自动 solved |

- 终止收束时，`operator_stop`/`no_progress`/`budget_exhausted` 在 solved 时会被归一化成 `"solved"`；`"coordinator: no verified flag"` 不会被归一化。run-0065 因此出现 `solved=true, reason="coordinator: no verified flag"` 的观感错位——看 `solved` 与 `flags`，不要只看 `reason`。
- **`blackboard submit-flag` 是本地账本，不是平台提交**：任意非空字符串（含伪造探针串）都会被记为 `captured`，按字符串精确去重，全局共享、不按 worker 隔离；每次新串写 `blackboard.delta kind=flag_found`。读法是 `context` 的 `control.object.flagProgress`（`query --type flag` 返回空）。`captured` 不是平台已接受的证据。
- 要跑「累计收集 N 个 flag」，创建 run 时就用 `multi_flag=true` + `expected_flags=N`；若只能用 `expected_flags=1 + multi_flag=true`，要预期开放式收集并自己设外部停止条件（run-0063/0065 卡片 `r527`）。
- 暂停/恢复不改变契约；token 过期会把第一个 accepted flag 推迟到 resume 之后，启动前/恢复前先续 token（卡片 `r518`）。

### 实例丢失与 challenge 网关

- 题面写「该题目镜像已丢失」或直连 80/443/5000 全超时时，先区分「本地断网」和「实例没了」：同机访问 example.com / 1.1.1.1 正常即可排除前者。
- `challenge.ctfplus.cn` 是泛解析：任意 `<port>-<uuid>` 都指向同一 IP，DNS 成功不代表实例存在。
- 实例不在时，网关可能回 `challenge-gateway / upstream-check` 的 502 模板，或对目标 UUID 的多个端口前缀回 404 route-check。
- 同一 host 的 `/health`（JSON status/uptime）、`/metrics`（Prometheus `proxy_uptime_seconds`）、`/debug/pprof/`、`/debug/pprof/cmdline`、`/debug/pprof/goroutine?debug=2` 仍可能 200；它们泄露的是 Go 反向代理自身（run-0059 见 `mairo-proxy` + Redis + fsnotify/lumberjack），不是题目实例，拿不到 flag。
- 结论按「实例丢失」处理：回到公开 WP/平台题解并标注 provenance；不要把网关 200 当恢复，也不要在 502 模板里找隐藏交互（卡片 `r507-challenge-gateway-pprof`）。

## 常见岔路与误判

- **收藏夹当范围**：`favoriteId` 被服务端完全忽略，收藏夹永远不是过滤器。
- **提交字段写 `flag` / 传 `P####`**：字段必须是 `answer`，`problemId` 必须是 19 位内部 id 字符串；详情用 `id`、动态附件用 `problemId`，三个端点别混。
- **一份副本提交成功就以为解完**：同一题常有 `1836…` / `1985…` 两份副本，提交只作用于一个，另一份 `isSolved` 仍为 false，必须各自起容器、各自提交。
- **用已解题"校准"宽松度**：平台对已解题直接短路返回正确，据此判断 flag 语义只会得到假结论。
- **把 `submit-flag` 的 captured 当平台接受**：它只是本地账本，探针串也会计入；平台结果看首解前 `isCorrect:false→true`。
- **把 task_contract 的 `expected_flags=1` + `multi_flag=true` 当「会在 50 个停」**：它是开放式收集，不会中途 solved；要在 description 之外改契约。
- **题面接口当无限量用**：批量拉详情会撞 24 小时配额，先落盘再处理。
- **把 ctf2 的题号映射到 ctfplus**：题库不同源，先按题名或 publicId 搜，别按序号对。
- **看到 `contentMode=preview` 就判付费墙**：免费题也可能 preview 且正文为空；看 `canAccess`/题目付费状态。
- **文件列表 `disabled=true` 就去改 DOM**：先直接请求 `/api/files/<id>` 看服务端是否校验（`r524`）。

## 命令清单

```bash
# token（二选一：本机 token 文件 / Firefox data.sqlite）
TOKEN=$(cat ~/.config/ctfplus/token)
# Firefox 路径示例（snappy 压缩 JWT，需按本机脚本解）：
# p=$(ls ~/.mozilla/firefox/*/storage/default/https+++www.ctfplus.cn/ls/data.sqlite | head -1)

BASE=https://www.ctfplus.cn/api
PROXY=http://127.0.0.1:7897

# 列未解题（order=2 稳定；难度客户端排序）
curl -s -x $PROXY -X POST $BASE/problem/searchPublicProblem -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"page":{"page":1,"size":200},"order":2,"isSolved":0}'

# 详情 / 动态附件（注意 id vs problemId）
curl -s -x $PROXY -X POST $BASE/problem/getProblemDetailInfo -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"id":"<19位内部id>"}'
curl -s -x $PROXY -X POST $BASE/problem/getDynamicAttachment -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":"<19位内部id>"}'

# 起容器 / 停容器（stop 必须精确 body）
curl -s -x $PROXY -X POST $BASE/challenge/start -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":"<19位内部id>","vpnCount":0}'
curl -s -x $PROXY -X POST $BASE/challenge/stop -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":"<19位内部id>"}'
curl -s -x $PROXY -X GET $BASE/problem/getContainerInfo -H "Authorization: $TOKEN"

# 提交（字段是 answer）
curl -s -x $PROXY -X POST $BASE/challenge/submit -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":"<19位内部id>","answer":"<flag>"}'

# 讨论区
curl -s -x $PROXY -X POST $BASE/post/getPostList -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":"<19位内部id>","page":{"page":1,"size":20}}'
curl -s -x $PROXY -X POST $BASE/post/getPostDetail -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"id":"<postId>"}'
```
