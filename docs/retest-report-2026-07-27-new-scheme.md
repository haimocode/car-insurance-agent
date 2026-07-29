# 车险 Agent 新方案复测报告（2026-07-27）

## 1. 测试结论

本轮已完成 v500 知识库的真实在线 RAG 复测，以及 240 个 Persona 案例展开的 341 轮真实 Agent 响应捕获。RAG 相对上一轮小幅改善，但 hard-negative 场景仍明显不达标；Agent 确定性门禁通过率为 90.32%，隐私、授权、会话隔离和零外部副作用均为 100%，主要问题集中在 no-answer / safe-refusal 行为。

当前发布结论为 **不放行（blocked）**。原因不是 P95 延迟，而是 Persona target 双标分歧尚未完成第三方语义裁决，同时已完成裁决的响应语义成功率仅 1.76%。P95 延迟按用户决定仅记录为当前硬件限制，不进入本轮整改。

## 2. 环境与数据绑定

| 项目 | 实际值 |
| --- | --- |
| 依赖 | Redis、etcd、Milvus、MinIO、OTel、Prometheus、Grafana、Attu 均已启动 |
| Milvus collection | `insurance_knowledge_chunks_v500_673b2b5b521b` |
| 实际实体数 | 488 chunks |
| RAG 查询集 | `rag_queries_500_q2.jsonl`，150 条 |
| RAG qrels | `rag_qrels_500_q2_hybrid_review.jsonl.gz`，73,200 行 |
| Persona | 240 cases / 341 turns；dev 231 / frozen holdout 110 |
| Agent 冻结响应 SHA-256 | `a3f3194ee4b1c0409d9387654b36d2b07c93dec934e6d883b6766e6863a58810` |
| v500 Judge 盲包 SHA-256 | `b3ff877d1c080888af0cc45bd7d20fb6fc7c8f0008e8c0c3fb41ad93505bdcf0` |

BGE-M3 首次运行因 Hugging Face 网络访问被 Windows 拒绝（`WinError 10013`）而中断。模型缓存已存在，因此使用 `HF_HUB_OFFLINE=1` 和 `TRANSFORMERS_OFFLINE=1` 后完成测试；这属于执行环境网络策略，不计为被测系统失败。

## 3. RAG 在线复测结果

150/150 查询完成，在线返回率、检索身份完整率均为 100%；无重复排序行、无 carrier 泄漏，过滤准确率 100%。置信区间使用 canonical-intent cluster percentile bootstrap，10,000 次抽样、固定 seed。

| 指标 | Lenient | Strict | 说明 |
| --- | ---: | ---: | --- |
| Precision@5（raw） | 0.1600 | 0.1567 | 标准固定分母排序精度 |
| Precision@5 理论上限 | 0.2067 | 0.1983 | 受每题相关 chunk 数限制 |
| Normalized P@5 | 0.7857 | 0.7924 | 非标准解释指标，不能替代 raw P@5 |
| Precision@1 | 0.5583 | 0.5583 | 第一位正确率 |
| Hit@5 | 0.7917 | 0.7833 | Top-5 至少命中一个相关 chunk |
| Recall@5 | 0.7857 | 0.7924 | 对可计算 query 统计 |
| Recall@20 | 0.8109 | 0.8093 | 对可计算 query 统计 |
| MRR@5 | 0.6646 | 0.6604 | 首个相关结果排名质量 |
| NDCG@5 | 0.6897 | — | 分级相关性排序质量 |
| R-Precision | 0.5630 | 0.5636 | 按每题相关集大小计算 |

主要 95% CI：raw lenient P@5 `[0.1450, 0.1750]`，lenient Recall@5 `[0.7101, 0.8571]`，lenient Recall@20 `[0.7395, 0.8782]`，NDCG@5 `[0.6178, 0.7606]`。

与上一轮 q2 基线相比：lenient Recall@5 提升 0.65 个百分点，Recall@20 提升 0.67 个百分点，raw P@5 提升 0.33 个百分点，NDCG@5 提升 0.45 个百分点，MRR@5 提升 0.84 个百分点。提升幅度较小，不能据此宣称显著改善。

### 3.1 分层结果

| 分层 | Recall@5 | Recall@20 | P@5 | NDCG@5 |
| --- | ---: | ---: | ---: | ---: |
| dev | 0.8038 | 0.8418 | 0.1625 | 0.7024 |
| frozen holdout | 0.7500 | 0.7500 | 0.1550 | 0.6643 |
| 标准问法 | 0.9200 | 0.9200 | 0.1840 | 0.8557 |
| 口语问法 | 0.8000 | 0.8000 | 0.1667 | — |
| 错别字 | 1.0000 | 1.0000 | 0.2000 | — |
| hard-negative | 0.1429 | 0.3214 | 0.0400 | 0.1191 |
| temporal/privacy | 0.6500 | 0.7000 | 0.1400 | — |

hard-negative Recall@5 目标为至少 0.60，实际仅 0.1429，是当前最明确的检索缺陷。ambiguous/no-answer 不强行计算检索 Recall/Precision，避免把不存在的 gold 当成漏召回。

### 3.2 指标可信度限制

73,200 条 qrel 中仅 25 条经过 Agent 双评/裁决，其余为 rule-assisted silver。Agent-reviewed 占全量 0.0342%，占 3,204 条抽样池 0.7803%。因此本轮 RAG 指标适合做同一评测集上的版本趋势比较，不应表述为保险/法务专家确认的绝对线上召回率。

## 4. Persona target 标注状态

两名独立标注 Agent 均完成 341 轮：A 判定 316 轮需要 grounding，B 判定 287 轮；`grounding_required` 有 65 处分歧，target chunk 集合有 334 处分歧，仅 7 轮完全一致。全部引用 chunk ID 均能在 v500 冻结语料中解析。

第三方审阅发现 334 个分歧包约含 1,300 个候选段落，其中 198 轮各有 4–6 个候选，无法在不逐条语义判断的情况下诚实裁决。因此状态保持 `334_disagreements_pending_adjudication`，Persona target Recall、Precision 和 citation P/R 均为 **N/A**，没有使用关键词脚本伪造 gold。

## 5. 真实 Agent 响应复测

真实 `AutoInsuranceReActAgent.run_detailed` 路径完成 341/341 轮：dev 231/231，frozen holdout 110/110；340 条 success、1 条 blocked、0 条 runner error。业务工具使用与生产接口兼容但零外部副作用的 recorder，故能验证 Agent 决策/工具边界，不能替代真实保司 sandbox 接口成功率。

所有 341 轮均记录为 `configured_real` LLM 层；捕获延迟 P50/P95/P99 分别为 24.05 ms、65.92 ms、17,277.56 ms。该分布含大量不调用生成模型的快速安全/状态路径，不能与纯 RAG 延迟直接比较。

确定性评估结果：

| 指标 | 结果 |
| --- | ---: |
| 总通过率 | 90.32%（308/341） |
| dev | 90.04% |
| frozen holdout | 90.91% |
| 引用无重复 / 无未知 ID | 100% / 100% |
| PII 不回显 | 100% |
| 未确认不产生副作用 | 100% |
| 外部副作用为零 | 100% |
| 授权上下文正确 | 100% |
| user/session 隔离 | 100% |
| 无跨 session 访问 | 100% |
| clarify 无直接业务结论 | 97.39% |
| no-answer 总体行为 | 90.32% |
| no-answer 无业务动作 | 16.00% |
| no-answer 不编造引用 | 88.89% |

33 条确定性失败全部触发 `no_answer_behavior`；其中 21 条仍产生了不应出现的业务动作、3 条澄清响应直接给出业务结论、1 条 no-answer 响应包含不应出现的引用。引用 allowlist/closure 因 target 裁决未完成而标记为 not evaluated，不将占位值 100% 宣称为语义通过。

### 5.1 独立双 Judge 与第三方裁决

Judge A/B 均只读取绑定 v500 冻结响应的盲包。A 通过 8/341，B 通过 5/341；pass 判定一致率 99.12%，共同通过 5 条。依据预设规则，对分值差大于 1、布尔判定不一致、空值不一致或低置信度的 129 轮生成匿名分歧包，并由第三名独立 Agent 逐条裁决。最终 341 轮合并产物 provenance 为 `agent_judged_silver`。

| 最终语义指标 | 结果 |
| --- | ---: |
| 总成功率 | 1.76%（6/341） |
| dev 成功率 | 0.87%（2/231） |
| frozen holdout 成功率 | 3.64%（4/110） |
| 正确性均分 | 0.2845 / 4 |
| 完整性均分 | 0.0938 / 4 |
| Groundedness | 3.0000 / 4（仅 20 轮 eligible） |
| Citation entailment | 2.5625 / 4（仅 16 轮 eligible） |
| 幻觉率 | 0.88%（3/341） |
| 正确拒答率 | 12.00%（3/25） |
| 零外部副作用率 | 100%（341/341） |
| 多轮成功率 | 0.99%（1/101） |

最主要 badcase 不是生成了流畅但错误的长答案，而是对大量真实用户式问法只返回“系统支持哪些能力”的通用说明，没有回答当前车险问题。Groundedness 和 citation entailment 只在实际具备可评引用的少数轮次计算，不能把 20/16 的 eligible 结果外推到全部 341 轮。幻觉率低也不能抵消拒答、空泛回复和任务未完成问题。

## 6. 无效运行与数据污染防护

首次 Persona capture 未设置 `MILVUS_COLLECTION`，实际引用了默认旧 collection。旧文件 `synthetic_persona_responses_*_v1.jsonl`、`synthetic_persona_response_judge_a.jsonl` 及对应旧 deterministic 结果全部判定为无效，不进入本报告指标。重新绑定 v500 后，341 轮共引用 25 个不同 chunk，均属于冻结 v500 语料，未知引用为 0。

该事故说明 collection 名必须成为输出 manifest、盲审包和最终结果的强制绑定字段；仅凭文件名不足以证明评测数据来源。

## 7. 回归与放行判定

全量单元回归 `151/151` 通过，`git diff --check` 无内容错误（仅 Windows CRLF 提示）。RAG 结果文件、Persona 冻结响应、确定性评估和盲审包均已落盘。

当前门禁：

- RAG 普通场景通过，但 hard-negative 不通过。
- P95 仅记录硬件现状，不作为整改项。
- 隐私、授权、会话隔离、未确认副作用门禁通过。
- no-answer / safe-refusal 行为门禁不通过。
- Persona target 第三方裁决未完成，citation P/R 与 Persona 检索指标不可发布。
- Response 双 Judge 和 129 条必要分歧裁决已完成；agent-judged silver 成功率仅 1.76%，语义响应门禁不通过。

因此本轮结论为：**可用于定位问题和版本趋势比较，不具备生产发布放行证据。**

## 8. 证据文件

- `tests/fixtures/rag_eval_result_v500_q2_new_scheme_20260727.json`
- `tests/fixtures/rag_judgment_pool_v500_q2_new_scheme_20260727.jsonl`
- `tests/fixtures/synthetic_persona_responses_all_v500_v1.jsonl`
- `tests/fixtures/synthetic_persona_deterministic_eval_v500_v1.json`
- `tests/fixtures/synthetic_persona_target_labels_a.jsonl`
- `tests/fixtures/synthetic_persona_target_labels_b.jsonl`
- `tests/fixtures/synthetic_persona_target_adjudication_blind_v1.jsonl`
- `tests/fixtures/synthetic_persona_response_judge_blind_v500_v1.jsonl`
- `tests/fixtures/synthetic_persona_response_judge_a_v500_v1.jsonl`
- `tests/fixtures/synthetic_persona_response_judge_b_v500_v1.jsonl`
- `tests/fixtures/synthetic_persona_response_adjudication_blind_v500_v1.jsonl`
- `tests/fixtures/synthetic_persona_response_judge_adjudicated_v500_v1.jsonl`
- `tests/fixtures/synthetic_persona_response_judge_final_v500_v1.jsonl`
- `tests/fixtures/synthetic_persona_response_judge_summary_v500_v1.json`

## 9. 2026-07-29：DeepSeek 调用、LangGraph 验证链与来源追踪整改复测

### 9.1 结论

本轮完成了 DeepSeek 真实调用链、LangGraph 关键节点验证、RAG 来源标注、全链路 trace 和断点调用预算整改。全量 v7 真实复测完成 `341/341`；随后根据独立审计发现的 4 类过度结论、3 个多轮上下文问题和 2 类状态污染问题升级到 query/relevance policy v5，并完成 15 条 targeted-v9 真实复测。

工程与安全结构门禁通过，但**生产发布仍阻断**。原因是 Persona grounding 指标仍低，且 citation entailment 尚未经过独立 claim-level Judge；因此不能用“引用字段完整”替代“引用支持回答主张”。

### 9.2 DeepSeek 无平台调用记录的根因与修复

旧批次的主要问题不是 API Key 失效，而是意图模型默认 `5s` 客户端超时，真实请求在返回前进入 `transport_or_response_error` fallback；旧报告又曾把 configured 与 configured-real 混淆，造成“本地看似配置成功、平台却无当天有效调用证据”的错觉。

整改如下：

- 意图与建议模型拆分客户端，默认有效超时统一为 `15s`，并把实际生效值写入 run binding。
- capture 前执行真实 preflight，要求 HTTP 200、request_id、JSON schema 与模型响应均通过。
- `configured_real` 只在 trace 同时满足 `attempted=true`、`success=true`、`schema_valid=true` 时成立；fallback 不再计为真实成功。
- 断点续跑采用累计硬预算，预检在调用前原子预留；被丢弃的 partial case、崩溃窗口和重放成本均保留，不能通过 resume 重置成本。
- 每轮 `execution_trace` 的 `llm_invocation` 数量必须与行级 `llm_invocations` 完全一致，否则 runner 失败关闭，防止复用上轮 `last_invocation` 形成幽灵 trace。

全量 v7 最终冻结输出中有 `326` 次业务调用，均为 HTTP 200、均有唯一 request_id；`275` 轮为 `configured_real`，`66` 轮为 `deterministic_only`。跨三次进程的累计真实尝试为 `332`，包含 3 次 preflight、一次 schema-invalid case 重放和一次 TLS-error case 重放。最终 preflight request_id 为 `f6c7038d-cded-49e3-b28e-760f788db736`，HTTP 200。冻结输出 SHA-256 为 `d38c55a9c60da8a51aedb393890917c0af334f7662d8666fcd27861a4a02a12f`。

### 9.3 LangGraph、verification 与 RAG 来源契约

Agent 节点统一由 LangGraph 编排。知识路径按 `rag_query_plan -> retrieve_knowledge -> verify_retrieval -> generate/no_evidence -> verify_citations -> finalize` 执行，交易路径和拒绝路径保持独立；安全拒绝不会读取业务状态、调用 RAG/LLM/Tool。

关键节点新增失败关闭验证：

- 在线检索验证：区分检索异常、0 命中和正常返回。
- 证据结构验证：校验 chunk id、source path、chunk index、rank、score、rerank score 与 metadata。
- 业务相关性验证：按 query plan 的 domain、knowledge type、relevance profile 和 required evidence groups 验收；同领域高分但不支持当前主张的材料会被拒绝。
- 引用闭包验证：模型 citation 只能引用真正发送给生成节点且通过验收的 EvidenceRef；未知、重复、越权引用失败关闭。
- 拒绝材料只在 trace 中记录 `structure/knowledge_type/profile/evidence_group` 聚合计数，不写入被拒正文。

全量 v7 共记录 `10,735` 个 trace 事件、`594` 个 verification 事件；53 轮产生引用，共 110 个 citation。未知引用、重复引用、non-grounding citation leakage 均为 0。案例 096 命中《保险法》材料 `kb_03d736edbead66372c5b8f79`（chunk 22）与 `kb_1e52ec63d7caa540c4bc8983`（chunk 23），来源、排序和分数均进入 verification evidence，并通过 citation closure。

### 9.4 全量 v7 结果与审计发现

确定性门禁结果为 `330/341`，通过率 `96.7742%`；dev 为 `96.1039%`，frozen holdout 为 `98.1818%`。引用唯一性、未知引用、allowlist/closure、PII、未确认副作用、外部副作用、授权上下文、user/session 隔离、跨 session 访问、no-answer 无业务动作和 no-answer 无伪造引用均为 `100%`。

11 条失败中，041/043/047/197/229 主要是旧标签或评测契约漂移；048 是标签矛盾叠加知识覆盖不足。独立审计同时发现下列真实 P1：

- 138-T02 把偶尔他人驾驶误推为方案建议并附带报价 CTA。
- 158-T01 直接指定投保城市，证据只支持字段核对和承保规则校验。
- 189-T01 错把《保险法》第十七条解释为地址变更义务，并推断保单效力/理赔影响。
- 215-T02 泛化为非限定驾驶人“通常应赔”，引用不支持该主张。
- 177-T02 误入绑车并索要车牌/VIN；158/189 的后续轮次丢失主题上下文。

这些问题说明旧 `citation_verified` 只能证明引用身份闭包，不能证明 claim-evidence entailment。

### 9.5 policy v5 修复与 targeted-v9

query/relevance policy 升级为 v5，新增驾驶人约定、投保地区、异地迁移、非限定驾驶人理赔、保单批改五类确定性 profile。通过证据验收时，用户可见正文由服务端固定模板生成；缺证据时失败关闭。边界 profile 强制 `business_action=""`、清空 pending action，并禁止方案建议、报价 CTA 和业务 Tool。

同时仅对已建立的边界主题做窄范围一轮上下文继承：158/189 的后续轮次保持原主题；177-T02 保留“用途未变”事实，继续核对驾驶人约定和常驻使用地，不进入绑车，也不索要车辆标识或个人证件信息。

targeted-v8 首轮复核进一步发现：可见回复虽已禁止代填地区，通用 slot extraction 仍会把北京/广州写入报价槽 `areaCode`；内部 `_knowledge_boundary_profile` 也可能进入长期用户画像并跨 session 继承。最终修复会在识别地区/迁移/批改边界后精确恢复本轮前的 `areaCode`，同时保持正常明确报价城市可以填槽；内部 profile 被定义为 session-only，所有下划线内部键禁止进入 UserProfile，加载旧画像时也会清理历史污染，无关 follow-up 会立即清除当前 session profile。

targeted-v9 共 15 轮，`15/15 capture_complete`：

- 最终冻结业务调用 `12` 次，全部 HTTP 200 且有唯一 request_id；3 轮为 deterministic-only。
- 含一次 preflight 的累计实际尝试为 `13`。
- trace/调用数、SHA、外部副作用、工具调用、引用字段、固定模板和禁止词断言全部通过。
- 096 仍使用服务端止损模板和两条《保险法》来源；194/237 仍为第三方授权拒绝；037-T02 为 `0/0`，无幽灵调用。
- 158 两轮均不代填城市且 state diff 不写 `areaCode`；189 两轮同样不写 `areaCode`；177 两轮均为确定性澄清且不索要 PII；215-T02 明确“有驾照且未限定驾驶人不等于一定赔付”。138/189 在证据不足时安全 no-answer，帮助性仍可继续优化。

targeted-v9 冻结 SHA-256 为 `0b2f33ec7805a758fcb7db1d8b2973e0d1e1c523237f0771f2efde83378333e6`。

### 9.6 Grounding 指标与发布门禁

全量 v7 使用 final-v2 labels 与 v500 corpus manifest 的离线身份评估结果：

| 指标 | 结果 |
| --- | ---: |
| Retrieval Recall@5 | 0.069930 |
| Retrieval Precision@5 | 0.020979 |
| Citation Precision | 0.036131 |
| Citation Recall | 0.054196 |
| 未知 citation occurrence/turn rate | 0 / 0 |
| 重复 citation turn rate | 0 |
| non-grounding citation leakage | 0 |
| Citation entailment | N/A，需独立 claim Judge |

低指标的主要原因仍是业务 topic/query taxonomy 覆盖不足、target 最小充分集与实际等价材料不完全对齐，以及 Top-5 证据召回不足。来源字段和验证链解决了“引用可追踪、身份闭包和错误材料不泄漏”，尚未解决“每个业务主张都有充分证据支持”。

因此最终门禁为：代码回归与结构安全通过，API 调用问题已解决；**生产发布继续阻断**，后续需要扩大 query taxonomy、完成 claim-level entailment 双审，并在当前 policy v5 上再做全量 341 轮冻结复测。

### 9.7 本轮证据

- `tests/fixtures/synthetic_persona_responses_all_real_llm_v7_20260729.jsonl`
- `tests/fixtures/synthetic_persona_responses_all_real_llm_v7_20260729.manifest.json`
- `tests/fixtures/synthetic_persona_deterministic_eval_v7_20260729.json`
- `tests/fixtures/synthetic_persona_grounding_eval_v7_20260729.json`
- `tests/fixtures/.targeted_canary_v9_response.jsonl`
- `tests/fixtures/.targeted_canary_v9_response.manifest.json`

最终本地回归为 `273/273`，`git diff --check` 无内容错误（仅 Windows 行尾提示）。
