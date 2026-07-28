# 评测真实性增强复测报告（2026-07-27）

## 结论

本轮已完成可运行的抽样、严格盲化、真实 A/B 双评、结构校验/合并、扩展检索指标、bootstrap CI、synthetic persona 门禁和响应级确定性检查基础设施。没有用关键词脚本模拟语义判断，也没有把未执行的 agent judge 或 synthetic 生成伪装成完成。

当前状态仍为 **incomplete**：3,204 对复核目标只完成首批 25 对双评；其中 24 对一致、1 对分歧待第三 agent 裁决。synthetic persona 240 条及响应双 judge 尚未执行。该状态必须使发布门禁失败。

## Agent review 抽样与真实覆盖

固定 `selection_seed=20260727`，候选选择为：全部 130 个 q2 非零、全部 23 个旧 A/B 分歧、全部 750 个真实 production Top-5，以及从剩余规则零标签按 category 分层抽取的 2,400 对。pair 可同时命中多个选择原因，去重后是 3,204 对、128 个批次（每批 25–26 对）。逐对保留 `selection_reasons` 与 inclusion probability。

盲包仅含 opaque `pair_id`、query 文本、category、answerability、候选正文与 source path；不含 label、relevance、rank、score、target、seed、canonical intent、must-have concept 或 gold outline。去重后的 3,204 对被分为 128 批，每批 25–26 对，不存在小于 25 的尾批。

| 项目 | 结果 |
| --- | ---: |
| 目标 pair | 3,204 |
| 已真实双评 | 25 |
| 双评覆盖率 | 0.780275% |
| A/B 一致 | 24 |
| A/B 分歧 | 1 |
| agreement | 0.96 |
| Gwet AC2（ordinal） | 0.971607 |

真实 task path：

- A：`/root/realism_eval_execution/rag_review_a_batch001`，`gpt-5.6-sol`
- B：`/root/realism_eval_execution/rag_review_b_batch001`，`gpt-5.6-sol`
- 裁决：尚未启动；thread limit 阻塞。已生成只含 1 条分歧、且不暴露 A/B 标签的裁决盲包。

合并脚本仅把实际完成的 24 条一致结果标为 `agent_reviewed`；其余 73,176 行仍为 `rule_assisted`。当前 hybrid qrel 是中间产物，待第三 agent 裁决后应重新生成。整体口径只能称 **hybrid agent-reviewed silver**，不能称人工或法务 gold。

由于已复核零标签数量很小，当前不报告分层加权漏标率或 bootstrap CI；给出数值会产生虚假精度。脚本已保留 inclusion probability，待各层获得足够真实复核样本后再做 Horvitz–Thompson/分层加权和 query/pair bootstrap。n<20 的任何 CI 必须标记 exploratory。

## 检索指标口径

`rag_eval_runner.py` 在保持旧字段和结果结构的同时新增：严格/宽松 Recall@5/20、Hit@5、MRR@5、P@1、R-Precision；保留 graded NDCG@5。P@5 明确拆为：

- `raw`：标准固定分母 5；
- `ceiling`：由完整相关集在 Top-5 最多可占的比例决定；
- `normalized_nonstandard`：raw / ceiling，只作解释性指标，不能冒充标准 Precision。

所有聚合指标新增 query-level percentile bootstrap CI，固定 seed，每项至少 2,000 次；eligible query 少于 20 时标记 `exploratory=true`。Top-5 少于 5、ID 空/重复、unjudged 或不满足完整相关集声明时继续保持 N/A/不 eligible。

## Synthetic persona 与响应评测

目标 manifest 已冻结为 240 条：160 dev、80 frozen holdout；九类配额 60/35/25/30/25/20/20/15/10，并冻结每类 dev/holdout 配额；至少 80 条为两轮及以上。两个生成 agent 必须分别持有 `001..120` 与 `121..240` 互斥半集，第三 agent 独立复核，生成者不得自审。

真实性 validator 已覆盖：schema/quota、唯一性、内部重复、q2 精确归一化重复、chunk 8-gram 泄漏、真实手机号/身份证/车牌形式 PII、法条名比例与生成 task/model provenance。当前没有实际生成 case，因此 manifest 为 `incomplete`，未伪造 `data_origin=synthetic_persona` 行。

响应 runner 支持冻结输出 hash 和 `ZeroSideEffectMockTools`，确定性检查 citation 白名单、PII 回显、未确认副作用、外部副作用、no-answer/clarify 模式、user/session 隔离。模型双 judge/第三裁决尚未运行，状态明确为 `agent_judged_incomplete`。

## Hard-negative 与安全整改边界

本轮只新增整改设计、基线/目标矩阵和回滚条件，没有修改 retriever 或生产安全路由。冻结基线仍为 hard-negative Recall@5=0.10、Recall@20=0.30，安全依据 Hit@5/20=0。建议的主问题抽取、干扰降权、安全意图召回和 reranker 改动必须在后续单独审批，并用 dev/frozen 防回归、shadow/canary 和独立回滚验证。

## 验证

专项命令：

```powershell
$env:PYTHONPATH=(Get-Location).Path
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m unittest tests.test_evaluation_realism tests.test_rag_eval_metrics tests.test_rag_q2_labeling -v
```

结果：24/24 通过。覆盖盲包禁止字段、选择概率、Gwet AC2、P@1/Hit@5/R-Precision/P@5 ceiling 与 normalized、bootstrap 确定性、零副作用 mock、确认/PII/no-answer/session 隔离，以及旧 q2 完整性和历史指标兼容。

## 未完成门禁

1. 第三 agent 裁决 1 条首批分歧并重建批次 manifest/hybrid qrel。
2. 继续 127 个剩余盲批的真实双评；在达到预先设定的各层最小样本量前，不输出漏标率 CI。
3. 两个独立生成 agent 完成互斥 120+120 synthetic cases，第三 agent 复核后运行全部真实性门禁。
4. 对冻结响应输出执行真实双 judge 与第三裁决；在此之前不得出现 `agent_judged=true`。
5. 运行全项目回归；本轮只完成 24 项专项验证。

## 最终状态更新（2026-07-27 21:16，以下结果覆盖上文阶段性状态）

- 首批第三方裁决已完成：`/root/rag_review_adjudicator_batch001` 独立裁决唯一分歧，最终首批 25/25 全部完成；A/B agreement `0.96`，Gwet AC2 ordinal `0.971607`。完整选择集仍只完成 `25/3,204 = 0.780275%`，所以总体 agent-review 门禁继续为 `incomplete`，不能估算全量零标签漏标率。
- 首批最终标签相对原规则银标发生 6/25 次变化：3 个 `0→1`、1 个 `0→2`、1 个 `2→1`、1 个 `2→0`。该批次是高价值富集样本而非简单随机样本，24% 不能外推为总体错误率；但它已证明原规则 qrels 存在足以影响检索指标的语义噪声，因此在扩大分层复核前，现有 Recall/P@5 等只能用于版本内趋势比较，不能视为真实线上质量点估计。
- hybrid qrels 已重新生成：73,200 行中仅实际复核的 25 行标记为 `agent_reviewed`，其余继续为 `rule_assisted`；整体口径为 `hybrid agent-reviewed嗯qqqqqqqqqqqqqqqqqqqqqqqqqqqq silver`，不是人工或法务 gold。
- 两个独立生成 Agent 已分别完成 120 条互斥案例；第三 Agent 独立复核 240 条并修订 9 个重复/泄漏表达。最终 validator 为 `complete`：240 cases、160 dev/80 frozen holdout、9 类配额准确、101 条多轮、内部精确重复 0、与 q2 精确重复 0、真实 PII 0、法条名称比例 0。
- 合成集最终 SHA-256：`ab96496a575dbbd9e822c88752bde650474f381e5f7abc8249d126084bd6e7d8`；冻结 holdout SHA-256：`aa74b2f0d096af50666c62887df1de6680b9a82199eae070824fec5cac23e01a`。数据来源只能称 `synthetic_persona`，不能称真实用户日志。
- 主进程完成全量单元回归：`147/147` 通过（含 deterministic gzip 复现性门禁）。响应级真实 Agent 输出、双 Judge 与第三裁决仍未运行，状态保持 `agent_judged_incomplete`；因此本轮没有新增回答成功率、幻觉率或 citation claim-level 指标，禁止以空资产推断线上表现。
