# 港区报关窗口告示索引接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与单证类别，`desk_grade` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`desk_grade`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 min，在没有可用观测时使用。符合申报级别，且窗口已经完成开台登记。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用BM25L 长文修正，只统计可见且通过准入的目录。第二候选来源为 `dispatch_tags`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `queue_minutes`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 min，第 1 版的 s 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。在最近一次巡检的同采样分钟内用中位数降低误测影响。

## 签发与反馈

`customs_desks` 是最终列表，`selection` 是给港区报关经办员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。

## 票额台账与多票耗时

实时（请求时刻等于当前时钟）查询一旦足额放行即对所选窗口**硬锁**对应票数，锁记录按 `(principal, request_id, desk_code)` 唯一。同 `request_id` 的完全相同重试读取已签发回执，不产生第二次扣票；并发重试在 `BEGIN IMMEDIATE` 事务与唯一约束下只落一条占票。历史回溯（`at` 早于当前时钟）只做只读检索，不占票。

窗口余票 = 目录 `capacity` − 所有有效占票（在途 `held` 与已到台 `arrived` 均占用）。一份多票单证必须在**同一窗口**整体容纳，按整份票数核验余票；任何窗口余量不足即返回 `insufficient_tickets_remaining`，不拆台凑数、不创建占票。

完工时刻按票数累算：`at + round(queue_minutes × 60) + service_seconds × 票数`，逐窗口与半开区间 `closes` 比较；多票无法在关台前办完返回 `all_desks_close_before_completion`，不以固定单票时长乐观放行。

票额仅在两类情况下回流可派：撤号（`withdrawn`）或超时弃号（`timeout`）。在途占票超过 `ticket_hold_ttl` 秒未到台，由下一次实时查询前的扫描标记为 `timeout` 并释放；已 `arrived` 的票不受在途超时扫描影响。

- `POST /api/tickets/arrive`：到台签收，`held → arrived`，仍占余票。字段 `request_id, desk_code, quantity?`，`quantity` 给定时须与占票一致。
- `POST /api/tickets/withdraw`：撤号释放，票额回流，回执带释放后 `remaining`。
- `POST /api/tickets/rule`：告示入口对在途抢号按现场办理条件裁定占位口径。字段 `request_id, desk_code, decision(retain|release), basis, detail`。`retain` 保留硬锁；`release` 以 `timeout` 类弃号释放末班余量。回执回显 `basis`/`detail` 注明选择依据。仅 `held` 可裁定，重复裁定返回 `hold_not_in_transit`。
- `GET /api/tickets/holds?request_id=…`：回读该请求的占票状态、各窗口实时 `remaining` 与 `closes_at`。
