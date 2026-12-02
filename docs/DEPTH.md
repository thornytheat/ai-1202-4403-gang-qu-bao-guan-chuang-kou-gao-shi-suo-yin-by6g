# 港区报关窗口告示索引的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“夜班报关”，查找当前有效叫法“夜间窗口”并保留位置。 | lexicon | `src/quaybulletin/declaration_intent/contracts.py` `src/quaybulletin/declaration_intent/phrases.py` `src/quaybulletin/declaration_intent/service.py` | `tests/test_declaration_intent.py` |
| M2 目录增量与签发 | 值台排班员隔离坏行，签发或恢复报关窗口值台变更告示相关名册。 | stage、publish、restore | `src/quaybulletin/bulletin_editions/contracts.py` `src/quaybulletin/bulletin_editions/changes.py` `src/quaybulletin/bulletin_editions/service.py` | `tests/test_bulletin_editions.py` |
| M3 准入和限制 | 符合申报级别，且窗口已经完成开台登记。窗口与限制版本按请求时刻读取。 | restrictions | `src/quaybulletin/terminal_opening/contracts.py` `src/quaybulletin/terminal_opening/eligibility.py` `src/quaybulletin/terminal_opening/service.py` | `tests/test_terminal_opening.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | notice | `src/quaybulletin/desk_postings/contracts.py` `src/quaybulletin/desk_postings/matching.py` `src/quaybulletin/desk_postings/service.py` | `tests/test_desk_postings.py` |
| M5 特征兼容 | 按采样和到达双时点读取等候分钟，并提供明确的目录兜底。 | observations | `src/quaybulletin/queue_estimates/contracts.py` `src/quaybulletin/queue_estimates/history.py` `src/quaybulletin/queue_estimates/service.py` | `tests/test_queue_estimates.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排按签发生效时点检索的报关柜台。 | notice | `src/quaybulletin/counter_selection/contracts.py` `src/quaybulletin/counter_selection/selection.py` `src/quaybulletin/counter_selection/service.py` | `tests/test_counter_selection.py` |
| M7 签发和回读 | 生成按签发生效时点检索的报关柜台的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/quaybulletin/counter_advice/contracts.py` `src/quaybulletin/counter_advice/audit.py` `src/quaybulletin/counter_advice/service.py` | `tests/test_counter_advice.py` |
| M8 票额台账 | 实时发单硬锁票数，签收/撤号/超时驱动余票，告示入口裁定在途占位。 | tickets/arrive、tickets/withdraw、tickets/rule、tickets/holds | `src/quaybulletin/ticket_quota/contracts.py` `src/quaybulletin/ticket_quota/service.py` | `tests/test_ticket_quota.py` |
| M9 多票耗时核算 | 按票数累算办理耗时并核验关台截点，整份分配、余量不足即拒。 | notice | `src/quaybulletin/counter_selection/selection.py` `src/quaybulletin/counter_selection/service.py` | `tests/test_ticket_quota.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/quaybulletin/declaration_intent/service.py` | `tests/test_declaration_intent.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/quaybulletin/terminal_opening/eligibility.py` | `tests/test_terminal_opening.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/quaybulletin/bulletin_editions/service.py` | `tests/test_bulletin_editions.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/quaybulletin/desk_postings/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/quaybulletin/queue_estimates/history.py` | `tests/test_queue_estimates.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/quaybulletin/desk_postings/service.py` | `tests/test_desk_postings.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/quaybulletin/declaration_intent/phrases.py` | `tests/test_declaration_intent.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/quaybulletin/desk_postings/matching.py` | `tests/test_desk_postings.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/quaybulletin/desk_postings/service.py` | `tests/test_desk_postings.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/quaybulletin/counter_advice/audit.py` | `tests/test_counter_advice.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-60 | 同请求号重试或并发重复发单 | 一票多扣、压垮末班余量 | 占票按 `(principal,request_id,desk)` 唯一并复用回执，写事务串行 | `src/quaybulletin/ticket_quota/service.py` `src/quaybulletin/storage.py` | `tests/test_ticket_quota.py::TicketQuotaTest::test_same_request_id_retry_never_double_deducts` |
| TRAP-61 | 多票单证按固定单票时长估算 | 关台前办不完却被乐观放行 | 完工时刻按 `service_seconds×票数` 累算并逐台核验半开关台截点 | `src/quaybulletin/counter_selection/selection.py` | `tests/test_ticket_quota.py::MultiTicketDurationTest::test_service_time_accumulates_per_ticket` |
| TRAP-62 | 窗口余量被在途/到台占票压住仍被再派 | 超卖余票、临闭拒收 | 余票=容量−有效占票，整份不足即 `insufficient_tickets_remaining`，不拆台 | `src/quaybulletin/counter_selection/selection.py` `src/quaybulletin/terminal_opening/eligibility.py` | `tests/test_ticket_quota.py::TicketQuotaTest::test_dossier_rejected_when_no_desk_holds_enough_remaining` |
| TRAP-63 | 非撤号/超时路径回流票额 | 已占票被重复派发 | 仅 `withdrawn` 与 `timeout` 释放，签收继续占用，重复撤号被状态守卫拒绝 | `src/quaybulletin/ticket_quota/service.py` | `tests/test_ticket_quota.py::TicketQuotaTest::test_withdrawal_returns_capacity_to_pool` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
