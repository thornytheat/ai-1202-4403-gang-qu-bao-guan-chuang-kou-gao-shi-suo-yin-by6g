> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 港区报关窗口告示索引

港区报关经办员提交报关窗口值台变更告示，服务返回按签发生效时点检索的报关柜台。每条建议带有效版本、检索来源和观测状态。符合申报级别，且窗口已经完成开台登记。

## 本地运行

```sh
export PYTHONPATH=src
python3 -m quaybulletin demo
python3 -m quaybulletin demo --dirty
python3 -m unittest
pytest -q
```

`demo --dirty` 使用独立的临时库，先查询登记册，再签发含错误行的增量、变更限制与观测值，最后展示变化前后的结果与拒绝原因。

## 查询与发布

```sh
python3 -m quaybulletin seed
python3 -m quaybulletin notice '夜班报关' --request-id local-example
python3 -m quaybulletin versions
python3 -m quaybulletin serve --seed
```

`--input` 可以读取由 `working_register.json` 的 `query` 对象另存的请求。`load` 接收登记、签发、恢复、词典、限制和观测 JSON。

## Compose

```sh
docker compose up --build -d
curl -fsS http://127.0.0.1:18202/healthz
curl -fsS http://127.0.0.1:18202/routes
docker compose exec app python3 -m quaybulletin demo --dirty
docker compose exec app python3 -m unittest
docker compose down
```

使用 `POST /api/notice` 提交查询，`GET /api/notice/receipt?request_id=…` 回读判断，`POST /api/notice/feedback` 记反馈。变更接口需要 `SEARCH_OPERATOR_KEY`。通过 `SEARCH_READER_KEYS` 配置可读取授权条目的身份。两项均由环境注入。查询与管理的字段字典见 [接口与运行数据](docs/SPEC.md)。

## 票额台账

实时查询足额放行即硬锁票数，同请求号重试不重复扣票；窗口余票按目录容量扣除在途 `held` 与到台 `arrived` 占票，多票单证须在同一窗口整体容纳，余量不足或按票数累算后赶不上关台截点即拒绝，不拆台、不乐观放行。仅撤号或超时弃号释放票额。

```sh
python3 -m quaybulletin tickets holds --request-id first-look
python3 -m quaybulletin tickets arrive arrive.json
python3 -m quaybulletin tickets withdraw withdraw.json
python3 -m quaybulletin tickets rule rule.json
```

HTTP 入口为 `POST /api/tickets/arrive`、`POST /api/tickets/withdraw`、`POST /api/tickets/rule` 与 `GET /api/tickets/holds?request_id=…`。在途抢号由告示入口经 `rule` 按现场办理条件 `retain`/`release` 裁定，回执回显 `basis`/`detail` 注明依据。
