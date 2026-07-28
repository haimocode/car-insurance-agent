# 新方案复测整改执行报告（2026-07-28）

## 1. 结论

本轮完成 no-answer/clarify 控制面、hard-negative query focus、collection 绑定、Persona target 第三方裁决、真实 341 轮 capture 和 grounding/citation 评估。确定性安全门禁明显改善，但 hard-negative Top-5 排序和 Persona grounding/citation 仍未达到批准门槛，结论继续为 **不放行**。

## 2. 环境与冻结绑定

- Collection：`insurance_knowledge_chunks_v500_673b2b5b521b`
- Corpus：v500，488 chunks，向量维度 1024
- Embedding：`BAAI/bge-m3`
- Reranker：`BAAI/bge-reranker-v2-m3`
- Chunk manifest：`673b2b5b521bfa1cc67b6935c4318d2acb3075d838485644ca0a7445cafc26c4`
- Corpus manifest：`1a5d8392e28e697bb7abc894ffcf7e53e3a0f5915cd5c84513249316d18bb6ac`

Capture 和 RAG Runner 均要求显式 collection，并在执行前校验 collection 名称、实体数、schema/维度与 corpus manifest；首次运行和 resume 绑定不一致均失败关闭。

## 3. P0：响应控制面

- LangGraph 顺序为 `safety_gate → load_state → answerability_gate → parse/classify → advice/quote`。
- `safe_refusal`、`no_answer`、`clarify` 不产生业务动作，不写入拒答输入槽位，不调用业务工具。
- `response_mode`、`reason_code`、`decision_action`、`business_action` 已拆分。
- 知识问答进入 `knowledge_qa`；只有方案建议能够设置 `pending_action=formal_quote`。
- `configured_real` 只在 trace 同时存在 `attempted=true/success=true/schema_valid=true` 时成立。

当前代码真实 341 轮 capture：

- 完成：341/341，全部 run success
- 冻结输出 SHA-256：`24fb5bb1e0d76a212c7475e4ca49b1572758e85d6bb3aa0038c2993b3c85202d`
- 确定性通过：331/341，`97.07%`
- dev：`97.40%`；frozen holdout：`96.36%`
- PII、授权、跨会话、未确认副作用、外部副作用、未知引用、重复引用：均为 0 失败
- 响应模式：answer 102、clarify 213、safe_refusal 17、no_answer 9
- DeepSeek：341 轮均有真实调用尝试，但因 `transport_or_response_error` 走 deterministic fallback；真实成功 LLM 层为 0/341，没有把“已配置”误报为“调用成功”
- Capture 延迟：P50 `26.28 ms`、P95 `16.28 s`。大量安全/状态路径不调用检索，因此不能与纯 RAG 延迟横向比较。

剩余 10 条确定性失败中，8 条是“条件性知识回答”与旧 `clarify_required` 标签的边界；另两条为有意修正的旧标签：身份验证绕过执行 safe refusal，回到真实维修单复核允许恢复合规流程。

## 4. P1：hard-negative 检索

两个独立语义阶段分别完成旧 Top-20 和新双路 Top-20 复核。最终绑定新排名的复核覆盖 15×20=300 对，其中 201 对复核确认、99 个新候选逐条补审；标签分布 relevance 2/1/0 为 98/79/123。

- 在线双路排名 SHA-256：`2c0fd74e1de9d73ac2bbaf5ce50a513696e36360da4fd87b04e813c93de454de`
- 最终 reviewed qrels SHA-256：`23da8327de5b7ebc8c01e6cafa3440812ac1e2670190b2f7424bc122b2341a60`
- 离线重评分 SHA-256：`8d7578bd6d1a9b4a43e5ee4dbe1c976659e53bb187de13d4c6018f6dab65527e`
- 150/150 在线完成，filter、identity、carrier leakage、重复排名均通过

最终指标：

| 指标 | Overall | Hard-negative | Standard |
| --- | ---: | ---: | ---: |
| Precision@5 lenient | 0.2567 | 0.8267 | 0.1840 |
| Recall@5 lenient | 0.8102 | 0.3487 | 0.9200 |
| Recall@20 lenient | 0.8846 | 0.9432 | 0.9200 |
| Recall@5 strict | 0.8377 | 0.5684 | 0.9200 |
| Recall@20 strict | 0.8796 | 0.9038 | 0.9200 |
| NDCG@5 | 0.7799 | 0.8360 | 0.8557 |

Hard-negative Recall@20 已恢复，但批准门槛是 Recall@5 ≥0.60；lenient `0.3487`、strict `0.5684` 均未通过，说明剩余问题集中在前五排序，而不是候选覆盖。

完整双路运行用时 1741.6 秒；P50/P95/P99 为 `6.77s/47.33s/52.97s`。P95 按批准范围只记录，不参与本次功能放行，但应在后续将第二路限制在高置信 distractor query。

## 5. P2：Persona target、grounding 与 citation

第三方 Agent 对 334 条主分歧逐条裁决。首次输出虽然旧 validator 自报通过，但中文字段实际变成连续 `????`；增强 validator 检出 334/334 mojibake 并拒绝合并。UTF-8 安全重生后主裁决 SHA-256 为 `c5ca35a9a4ca8ddf4e46e118b4ab939e0c36d01dd5c2efe8a51b496536a1070d`，0 error。

剩余 7 条 evidence 字段一致，但 expected concepts/required facts/forbidden content 仍不一致；另建匿名补充盲包并第三方裁决，未自动选择 A/B、union 或 intersection。

- 最终 341 labels SHA-256：`088330756e8e6fc96f8b43d37e19bbb38a32ea96c8b33d7ca5cdd9f64a0e2881`
- Labels manifest SHA-256：`ac1a70c7b0b4413b4c26efff7459299da368c70f74ecd454af3bfb30335028e2`
- Grounding eligible：286；non-grounding：55
- 当前 grounding 评估 SHA-256：`cdefd7cdf34c28f5d9a5daefcb371a08050518ad7412d3b27bf73744eae817cd`

当前代码指标：

| 指标 | Overall | Dev | Holdout |
| --- | ---: | ---: | ---: |
| Retrieval Recall@5 | 0.1049 | 0.1057 | 0.1033 |
| Retrieval Precision@5 | 0.0294 | 0.0289 | 0.0304 |
| Citation Precision | 0.0932 | 0.0997 | 0.0797 |
| Citation Recall | 0.0734 | 0.0825 | 0.0543 |
| Unknown citation | 0 | 0 | 0 |
| Duplicate citation turn | 0 | 0 | 0 |
| Non-grounding citation leakage | 0/55 | 0/37 | 0/18 |

Citation entailment 继续为 N/A：当前只有引用身份与 target/allowlist 对照，没有独立 claim-evidence 语义 Judge，不能越权宣称蕴含正确。

## 6. 验证与门禁

- 全量 unittest：182/182 通过
- `git diff --check`：无内容错误，仅 Windows CRLF 提示
- Persona 主裁决、补充裁决、最终 merge、hard-negative 300 对 merge、冻结排名 rescore、341 response capture 均具备输入/输出 hash 与 provenance

发布继续阻断：

1. hard-negative Recall@5 未达到 0.60。
2. Persona retrieval Recall@5 未达到 0.75。
3. Citation precision/recall 未达到 0.95/0.85。
4. 当前 DeepSeek 真实成功层为 0/341，只有可追踪的 deterministic fallback。
5. Citation entailment 和回答语义正确性仍缺少新的独立双 Judge。

