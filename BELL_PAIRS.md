# 两厅共用音响试用接口

沿用 README.md 的赛制、开场、开轮、计时、裁决和读铃接口。两厅使用同一现场整数秒墙钟。正式终场秒取原铃的 `finished_at`，正式铃号取原铃的 `position`。实响以音响进程在独立数据库中持久记下的一次出声事件计数。讲台库与音响库之间经 HTTP 交接。原领铃和确认游标保留原有消费语义。

## 讲台登记

`POST /bell-pairs` 接收 JSON 对象 `{"pair_id":"AB","left_meet_id":"A","right_meet_id":"B"}`。标识均为非空字符串。首办时两场都已创建、均未开过轮、互不相同且都未入其他组。登记成功返回 201，正文形如 `{"pair_id":"AB","left_meet_id":"A","right_meet_id":"B","left_turn_id":"R1","right_turn_id":"R1"}`。两个轮号分别取各场赛制的首轮。成功后按原号和原成员重投返回同一结果，包括两场开轮以后。交换左右视为改参。

走钟及拒补兑现均可使试用轮正式终场。仍从 `/bells` 读取每轮原铃。先后未决且会影响首次终场时，受影响的办理可返回 202，此时未办成的终场没有正式铃或成功兑现原执。已经成立的终场按原规则提供换轮和结场资格。普通计时、非试用轮和旧结场仍按 README.md 的接口读取。

## 音响办理与查执

`POST /ring` 接收 `pair_id`、`meet_id`、`position` 和 `request_id`。`position` 是正式铃的正整数号，其余字段为非空字符串。所给原铃须属于本对的该厅首轮。成功返回 200，正文形如 `{"ring_id":"ring-1","finished_at":8,"bells":[{"meet_id":"A","turn_id":"R1","position":1},{"meet_id":"B","turn_id":"R1","position":2}]}`。`ring_id` 是一次实响的稳定标识。`finished_at` 是这次覆盖的正式铃的共同终场秒，`bells` 按原铃号升序排列。不同终场秒分别响铃和出执。若另一厅已经送响并覆盖该原铃，使用新的办理号申请该原铃仍返回同一个实响原执。

`GET /ring?request_id=...` 只读。已办成返回 200 和原实响原执，已知待核返回 202，未知办理号返回 404。`POST /ring` 在先后仍待核时可返回 202，响应中没有成功原执。已经受理的办理号绑定原输入，按原号和原参可继续办理或复领。成功失答或重开后，原号同参复领同一原执。同号改参、跨场使用存在的铃号、铃号对应非试用轮及场次资格冲突返回 409。未知场次、配对、铃号或待查办理号返回 404。字段类型、取值或形状无效返回 400。上述错误沿用 `error` 和 `message` 正文。

## 现场请求示例

使用标准赛制开 A、B 两场，登记 AB 后都在 0 秒开 R1。推进 A 至 8 秒，音响读铃时只有 A。随后推进 B 至 8 秒，再用 A 的正式铃号送响。所得实响原执有两条正式铃，B 用自己的原铃号送响可复领该原执。若把 B 的推进放在 A 实际出声之后，同样输入 8 秒，A、B 各得一张只列自己的原执。若 B 在 9 秒办成终场，也各自送响。

将 B 的走钟终场换成待裁决情形时，先为 B 登记设备申诉，再推进至 8 秒。讲台暂停，B 此时无正式铃。裁判拒补并在 8 秒交付，办成才产生 B 的正式铃。拒补终场在 A 实响之前时可合响，在之后时另响。

## 运行与夹具

讲台、裁判的启动方式和原回归命令见 README.md。项目原运行清单使用命令式核验入口，业务请求通过 HTTP。试用流程的音响服务使用自己的持久库及本地 HTTP 地址。

`python3 -B -m tests.bell_pair_fixture` 在独立讲台和裁判进程中跑两厅的原计时及拒补示例，输出两种读铃时点的观测，并重开原讲台库读取两条正式铃。这个示例仅调用 V1，输出是原铃观察，试用实响由新增接口办理。`service_process` 可用服务工厂拉起独立实例。`relay_to` 接受目标 HTTP 地址，可配合原 `RequestGate` 暂停指定路径的转发或回复，也可按路径扣留一次状态为 200 的回包。用同一数据库路径重开实例可核对重启后的读回。

## 实现入口

`POST /bell-pairs` 与只读的 `GET /bell-pairs?pair_id=...` 由讲台服务（`floor.http`，库内新增 `bell_pairs` 表）办理，配对登记是讲台侧事实。音响服务是独立进程、独立持久库（`sound.sqlite3`），启动方式与讲台/裁判一致，仅监听 IPv4 回环：

```sh
python3 -B -m sound.http --db sound.sqlite3 --port 8043 --floor-url http://127.0.0.1:8041
```

测试与夹具可用工厂 `sound.http.create_sound_server(db_path, floor_url, port=0, timeout=10)`（另有 `create_ring_server`、`create_bell_pair_server` 别名），其 `server.database` 为音响库、`server.floor_client` 为到讲台的 HTTP 交接客户端。音响侧也暴露同名 `POST/GET /bell-pairs` 作为到讲台登记接口的 HTTP 透传；配对的权威存储仍在讲台库。合响/分响判定与办理号状态（`pending`/`succeeded`）、实响事件及原铃覆盖均持久化在音响库的 `ring_requests`、`rings`、`ring_bells` 表中；`ring_bells.position` 对讲台全局铃号唯一，保证一条原铃至多被一次实响覆盖。新增回归见 `tests/test_bell_pairs.py`（`python3 -B check_project.py` 一并执行）。