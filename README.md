# 校际辩论讲台计时服务

邀请赛的赛事组发布正式赛制，场务按指定版本开场、逐轮开讲，计时员用现场整数秒推进。裁判可登记设备故障、拒补或给出补时。讲台屏和字幕读取同一状态，音响端从自己的位置领正式铃，场务在末轮结束后领取按计划排序的实绩。

## 运行

从项目根目录使用 Python 3.11，依赖均为标准库。在两个终端独立启动讲台和裁判。两端只监听 IPv4 回环地址。内部交付入口供同一可信本地环境中的裁判进程访问。

```sh
python3 -B -m floor.http --db floor.sqlite3 --port 8041
python3 -B -m judging.http --db judging.sqlite3 --port 8042 --floor-url http://127.0.0.1:8041
```

讲台首次初始化登记 8 秒和 6 秒的标准计划。用相同路径重启会复用数据库，保留标准版、后来发布的版本、场次、申诉、铃和确认位置。`GET /standard-format` 可查标准版本号。

```sh
python3 -B check_project.py
python3 -B -m tests.http_fixture
```

演示使用临时数据库及本地 HTTP 请求，结束后关闭服务。`samples/format.json` 是发布正文，`samples/requests.json` 是一次全新演示的有序请求样例。该样例中，新发布版本为 2，场内首条铃的位置为 1。交互时应使用发布与铃读取实际返回的位置。

## 讲台 HTTP

POST 正文为 JSON 对象，GET 参数使用查询字符串。轮次和场次标识是非空字符串，时点为同一现场墙钟上的非负整数秒。`version`、`after` 和 `position` 使用整数，对应 GET 查询参数使用十进制数字。

| 请求 | 参数 | 结果 |
| --- | --- | --- |
| `POST /formats` | `turns` 中依次给出 `turn_id`、`speaker`、`seconds` | 201，返回 `version` 和有序 `turns` |
| `GET /formats` | 无 | 正式版本号列表 `versions` |
| `GET /format`、`GET /standard-format` | 前者需 `version`，后者无参数 | 正式赛制版本及有序轮次 |
| `POST /meets` | `meet_id`、`version` | 201，绑定指定版并保存计划 |
| `GET /meet` | `meet_id` | 场次、计划、当前轮、开轮记录及 `summary` |
| `POST /turns/start` | `meet_id`、`turn_id`、`at` | 201，开计划下一轮并返回初始屏显 |
| `POST /clock` | `meet_id`、`turn_id`、`at` | 当前轮的最新屏显 |
| `GET /display` | `meet_id`、`turn_id` | `phase`、`remaining_seconds`、`spoken_seconds`、`granted_seconds`、最后观测 `at` 与 `caption` |
| `GET /bells` | `meet_id`，可选 `after` 或 `consumer_id` | 自指定位置或该消费者已确认位置之后的 `events`，均为已落定的正式铃 |
| `POST /bells/ack` | `meet_id`、`consumer_id`、`position` | 本场该消费者当前确认 `position` |
| `POST /meets/close` | `meet_id` | 固定结场摘要，重复调用返回原摘要 |

状态为 `not_started`、`speaking`、`paused`、`finished`。待开时显示原额且 `at` 为空。只接受当前轮的时钟推进。相同时点可以重投，旧时点返回 409。一次推进跨越额度时，实际发言截断在额度内，终场事件的 `finished_at` 记录服务落定所用的观测时点。待裁决时只记观测时点，字幕显示「暂停待裁决」。第 8 秒耗尽、第 13 秒恢复 3 秒的情况下，第 16 秒累计实际发言 11 秒。

铃的位置为全库递增正整数，初始位置是 0。位置可能跨场交错。按位置读取时使用 0 或本场现有正式铃，确认时必须使用本场实际存在的正式铃。重复或较早的确认返回当前进度。场务只有在计划每轮均有正式铃事实后才能结场。

## 裁判 HTTP

| 请求 | 参数 | 结果 |
| --- | --- | --- |
| `POST /appeals` | `meet_id`、`turn_id`、全局 `appeal_id`、设备故障 `reason` | 200 已受理，202 办理中。原号同参可重试 |
| `GET /appeal` | `meet_id`、`turn_id`、`appeal_id` | 原请求、受理状态、裁决和交付状态 |
| `POST /rulings` | 原三项标识、`kind`。`grant` 须带正整数 `seconds`，`deny` 省略 `seconds` | 保存首次裁决，返回原裁决和当前交付状态 |
| `POST /deliveries` | 原三项标识、`at` | 交付尚未确认的登记或裁决。未确认时返回 202 |

裁判登记成功须有讲台确认。登记和终场在讲台库内依提交顺序确定。一轮只有一项已受理申诉，同号改参或终场后新申诉会被拒绝。`POST /rulings` 固定裁决，计时员或本地交付程序在裁决到达讲台时使用 `/deliveries` 提交交付位置。首次兑现位置不能早于讲台最后有效观测，遇到旧位置可用实际的新交付时点重投。已兑现裁决重投会返回原回执，补给秒数、正式铃、已确认进度均不会重复变化。拒补在原额度已经耗尽时触发正式铃，原额仍有余量时发言继续。

两端错误响应包含机器可读的 `error` 和说明 `message`。字段错误、无效赛制或铃位置为 400，未知资源为 404，轮序、身份、旧时点及终局冲突为 409。暂无铃时 `events` 为 `[]`，未结场时 `summary` 为空。`/internal/turn`、`/internal/admissions`、`/internal/rulings` 是裁判到讲台的本地交付接口。
