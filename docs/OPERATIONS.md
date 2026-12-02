# 值班操作

值台排班员可在终端用 `PYTHONPATH=src python3 -m quaybulletin demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。

## 票额值班

实时发单成功即在 `ticket_holds` 硬锁票数。用 `tickets holds --request-id …` 回读占票状态、各窗口实时余票与 `closes_at`。到台签收走 `tickets arrive`（`held → arrived`，继续占余票）；撤号走 `tickets withdraw`，票额立即回流。在途占票超过 `ticket_hold_ttl` 未到台，会在下一次实时查询前被扫描标记为 `timeout` 并释放，已签收票不受影响。

末班在途抢号若压住余量，由告示入口用 `tickets rule` 按现场能否关台前办完裁定：`retain` 保留硬锁，`release` 以超时弃号释放回流；回执的 `basis`/`detail` 必须写明裁定依据。重复撤号或对非在途票裁定会返回 409，不会重复回流。
