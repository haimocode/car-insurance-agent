# 车险 AI 智能助手设计文档

## 目标

构建一个基于 ReAct（Reason + Act）范式的车险业务 agent demo，覆盖“完善信息绑定车辆、报价、发送下单链接、查保单”等核心流程。本文中的 ReAct 指 agent 的推理-行动循环，不指 React 前端框架。

当前阶段重点是项目骨架、状态节点、Redis 会话 state、MCP server 雏形、OCR/RAG 环境配置和文档。

## 架构

### RAG v500 冻结语料与评测边界

知识库扩容采用来源清单与 chunk 清单双重哈希绑定。`v500` 当前有效语料为 488 chunks，对应独立 Milvus collection `insurance_knowledge_chunks_v500_673b2b5b521b`；查询与 qrels 同时携带 corpus version 和 chunk manifest SHA-256，runner 在执行前拒绝跨版本标注。JSON/JSONL 法条保持语义单元独立，超长切分产生的标题占位片段会被直接丢弃。

评测默认使用 `production-parity`，不把 fixture 的 `field_name` 传给线上检索器。缺失 qrel 表示 unjudged，而不是 non-relevant。`Precision@5` 只有 Top-5 全部判定后计算；标准 Recall 只有完整相关集声明后计算；单个种子正例只用于 Known-positive Hit@K 诊断。当前 750 条 Top-5 判定池待人工标注，因此 P@5、NDCG 和标准 Recall 保持 N/A。

### LangGraph 运行时拓扑与持久化边界

Agent 的控制流由每个 `AutoInsuranceReActAgent` 实例独立编译的 LangGraph `StateGraph` 承担，依赖不会通过模块级单例在测试或请求之间共享：

```mermaid
flowchart TD
  S["START"] --> SG["safety_gate"]
  SG -->|blocked| BR["blocked_response"]
  BR --> E["END"]
  SG -->|allowed| LS["load_state"]
  LS --> PF["parse_and_fill"]
  PF --> CI["classify_intent"]
  CI --> QD["quote_decision"]
  QD -->|quote handled| QE["quote_effect"]
  QE -->|next effect within limit| QE
  QD -->|general| GP["general_prepare"]
  GP -->|ordinary action| GA["general_action"]
  GP -->|plan advice| RK["retrieve_knowledge"]
  RK --> VR["verify_retrieval"]
  VR --> GPA["generate_plan_advice"]
  GPA --> VC["verify_citations"]
  QE -->|terminal| F["finalize"]
  GP -->|direct terminal| F
  GA --> F
  VC --> F
  F --> E
```

安全拦截直接结束，禁止触发 `UserStore`、`StateStore`、RAG、LLM、tool 或 save。正常路径统一进入唯一 `finalize` 节点，先执行 `StateStore.save`，再执行 `UserStore.save`，且不配置节点自动重试。

LangGraph state 是单次运行的临时编排状态，`steps` 通过 append reducer 累积；每个节点只返回本节点 delta。Session 的 `slots`、`pending_confirmation` 等仍按 `SessionState` 快照覆盖语义处理，以支持删除和嵌套对象整体替换。load 后会深拷贝 session/profile，避免 quote reducer 或 plan helper 通过 store 返回对象的别名提前修改持久化状态。

业务真相仍只存放在 `StateStore`/`UserStore`，没有引入 LangGraph checkpointer、`interrupt`、双写或新的恢复协议。quote effect 的终止由显式 `quote_transition_count`/`quote_effect_count` 控制，与图 recursion limit 独立；后者仅是第二道保护。

### Verification、证据来源与全链路 Trace

RAG 建议链路把概率调用和确定性校验拆成独立节点：`retrieve_knowledge` 只执行检索，`verify_retrieval` 同时产生在线返回校验和安全证据校验，`generate_plan_advice` 只生成结构化草稿，`verify_citations` 再检查草稿引用是否属于服务端认可的证据集合。未知、缺失、重复引用均失败并丢弃模型正文；无证据或检索异常走明确的确定性降级，不伪造个性化结论。

证据身份使用不可变 `EvidenceRef` 表达，字段包括相对 `source_path`、`chunk_id`、`chunk_index`、`rank`、有限数值分数和白名单 metadata。路径遍历、绝对路径、URL、非法编号、NaN/Infinity 以及不安全 metadata 会被拒绝；prompt injection/PII chunk 先经过内容安全过滤，再允许进入证据校验和 LLM。Trace 只保存这些身份字段，不保存 chunk 正文。

每次 `run_detailed` 创建 invocation trace ID，并为 run、node、route、verification、persistence 记录严格递增 sequence、UTC 时间、状态、耗时、稳定 reason code、异常类型以及当前 OTel trace/span ID。节点 start/success/error 在对应 child span 内记录，run 事件在 root span 内记录。Session 仅保留有界的完整 trace group，schema v3 迁移时重新白名单化；持久化结果只出现在当前调用 trace，避免为了记录 save 成功而进行第二次 session save。

指标边界必须区分：在线 `returned/no_hit/error` 是运行态可用性验证，不是离线相关性判断；RAG 相关性继续用 SourceHit、MRR、NDCG、filter accuracy 和 carrier leakage 评估。citation verification 证明引用 ID 属于本次认可证据集合，但不宣称已经完成逐句 claim-level entailment。

```mermaid
flowchart LR
  User["用户 / 命令行 / 服务入口"] --> Agent["ReAct Agent Core"]
  Agent --> State["State Store"]
  State --> Redis["Redis"]
  State --> Memory["Memory fallback"]
  Agent --> Intent["意图识别"]
  Agent --> Planner["Thought / Action / Observation"]
  Planner --> Tools["业务工具"]
  Tools --> MCP["Go MCP Server"]
  MCP --> Carrier["保司 / 中台接口"]
  MCP --> OCR["OCR 服务"]
  MCP --> RAG["RAG 检索服务"]
  RAG --> Embed["sentence-transformers / BGE-M3"]
  RAG --> Milvus["Milvus HNSW 向量库"]
```

## ReAct 循环

每轮用户输入按以下流程运行：

1. 先运行安全门；拦截输入直接返回，不读取任何业务状态。
2. 允许的输入依次读取 `UserProfile` 和 `SessionState`，并深拷贝为本轮快照。
3. 抽取本轮字段、更新 `slots` 与需求画像，再识别业务意图。
4. 正式报价进入 quote reducer/effect 条件循环；其余意图进入 general branch。
5. 缺失字段时只追问缺失项；字段齐全且通过确认与规则校验后才调用工具。
6. 每个节点追加本节点的 `ReActStep` delta，报价 effect 由显式计数限制。
7. 所有正常分支在唯一 `finalize` 节点追加脱敏 trace，并顺序保存 session、profile。

## 5 类状态节点

会话状态保存在 Redis key：`auto-insurance-agent:session:{session_id}`。如果 Redis 未安装或不可连接，demo 会自动退回进程内 memory store，接口保持一致。

| 节点 | 英文标识 | 必填字段 | 说明 |
| --- | --- | --- | --- |
| 未绑车 | `unbound_vehicle` | `plate_no`、`vin` | 未完成车辆绑定，只追问缺失车辆字段。 |
| 资料不全 | `incomplete_profile` | `owner_name`、`id_no`、`areaCode` | 车辆已识别但投保资料不足，只追问用户字段；保障方案由会话内需求画像派生。 |
| 方案修改 | `plan_change` | 无用户必填字段 | 用户修改保障方案时复用车牌、证件号、车主信息和会话内 canonical plan。 |
| 报价失败 | `quote_failed` | `plate_no`、`vin`、`owner_name`、`id_no`、`areaCode` | 保存失败原因，下一轮只补齐或确认失败相关字段，保留上一条成功报价快照。 |
| 查保单 | `policy_query` | `plate_no`、`id_no` | 复用已保存字段，字段齐全则调用查保单工具。 |

## 槽位复用

agent 每轮先从 Redis 读取 `SessionState`，再把本轮输入抽取到的新字段合并进 `slots`。节点决策和工具调用都基于合并后的 `slots`，因此用户已经填过的车牌、证件号不会重复追问，系统已经派生的保障方案也会在后续调整中持续复用。

核心槽位：

- `plate_no`
- `vin`
- `owner_name`
- `id_no`
- `carrier`
- `last_failure_reason`

报价执行态还会维护 session-only 字段，不写入 `UserProfile`：`need_profile`、`canonical_plan`、`plan_version`、`current_quote_version`、`plan_history`、`quote_history`、`pending_plan_patch`、`current_quote_snapshot`，以及 `order_link`、`order_link_token`、`order_link_final_digest` 等下单状态。旧 `coverage_plan` 仅用于懒迁移和工具兼容，不再作为用户必填槽位。

## MCP 工具

Go MCP server 预留 5 类业务工具端点，与本地 function calling 的 tool 名称保持一致：

- `bind_vehicle`
- `quote`
- `query_policy`
- `ocr`
- `create_order_link`

当前实现是 HTTP demo stub，后续可替换为正式 MCP SDK transport，并接入保司/中台接口。

## 知识向量化

知识来源包括报价规则、产品需求、保司返回字段和历史失败原因。入库策略：

- 将文档切成约 300～500 token 的语义片段。
- 使用 `sentence-transformers` 调用 `BAAI/bge-m3` 生成向量。
- 写入 Milvus collection：`insurance_knowledge_chunks`。
- metadata 维护 `business_type`、`carrier`、`field_name`、`source`、`updated_at`。
- 使用 HNSW 索引，在召回效果和在线检索延迟之间平衡。

## Milvus Collection 建议

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | VarChar | chunk id |
| embedding | FloatVector | BGE-M3 向量 |
| text | VarChar | 语义片段原文 |
| business_type | VarChar | 业务类型 |
| carrier | VarChar | 保司 |
| field_name | VarChar | 字段名 |
| source | VarChar | 来源 |
| updated_at | Int64 | 更新时间 |

HNSW 参数建议从 `M=16`、`efConstruction=200`、在线 `ef=64` 开始压测。

## 后续实现计划

1. 替换 MCP stub 为正式 MCP server。
2. 将本地工具调用切换为 MCP tool 调用。
3. 接入真实 OCR 图片上传、识别、字段校验。
4. 完成更强的意图识别与槽位抽取。
5. 完成 BGE-M3 embedding 与 Milvus 入库、检索。
6. 对接保司报价、下单和保单查询接口。

## 报价流程状态机增量设计

报价多轮流程拆成两个确定性层：

- `slot_filling.py`：解析字段、纠正、确认/拒绝/取消等控制语义。active quote 场景中，字段消息优先推进流程，即使 intent classifier 给出 `needs_clarification` 也不会中断。
- `quote_flow.py`：纯 reducer，只读取当前状态和本轮 slot/control，产出 action/effect，不调用工具、不访问 RAG。

```mermaid
stateDiagram-v2
  [*] --> entry_confirmation
  entry_confirmation --> collecting_vehicle: quote_entry confirmed
  collecting_vehicle --> collecting_quote_data: bind_vehicle success
  collecting_quote_data --> deriving_plan: owner/id/city complete
  deriving_plan --> awaiting_sensitive_confirmation: canonical_plan v1 ready
  awaiting_sensitive_confirmation --> prechecking: sensitive_fields confirmed
  prechecking --> awaiting_submit_confirmation: precheck passed
  prechecking --> collecting_quote_data: need user input
  prechecking --> repairing: repairable
  prechecking --> manual_handoff: manual fallback
  awaiting_submit_confirmation --> submitting: quote_submit confirmed
  submitting --> retrying: retryable
  retrying --> submitting: retry once
  retrying --> manual_handoff: retry exhausted
  submitting --> quoted: quote success
  quoted --> quoted: Q&A only
  quoted --> awaiting_submit_confirmation: safe explicit patch
  quoted --> awaiting_patch_confirmation: protection-lowering patch
  awaiting_patch_confirmation --> awaiting_submit_confirmation: patch confirmed
  quoted --> awaiting_final_plan_confirmation: bare order-link request
  quoted --> creating_order_link: explicit final-plan selection
  awaiting_final_plan_confirmation --> creating_order_link: final plan confirmed
  creating_order_link --> order_link_ready: link created
  creating_order_link --> creating_order_link: retry once
  creating_order_link --> manual_handoff: retry exhausted
  order_link_ready --> awaiting_submit_confirmation: new plan patch
```

确认分为 `quote_entry`、`sensitive_fields`、`quote_submit`、用于降低保障的 `plan_patch`，以及下单前的 `order_link_final_plan`。一次确认只消费当前一种 pending confirmation。敏感确认、方案调整、提交和最终方案确认都绑定 digest；字段、canonical plan 或成功报价快照被纠正后旧 digest 失效。提交阶段使用 canonical request/riskList digest 和 `submissionId` 做报价幂等，下单阶段使用当前成功快照生成独立幂等键。

首版方案从自然语言 `need_profile` 决定：能源类型、城市/高速/家庭场景、预算倾向、乘员和明确偏好会影响车损险、三者险额度、座位险、医保外用药和道路救援。预算缺失时不阻断报价，而是生成安全均衡的“首版试算”，并展示默认假设。用户可在已报价状态提问；提问不会触发报价。只有白名单补丁会创建新版本，降低保障需先确认缺口，撤销也创建新版本并恢复上一版内容。

`quote_history` 记录 version、parent、plan_digest、request_digest、patch、rationale、quote_id、premium、delta 和时间戳，最多保留 10 条。失败重报只进入 repair/retry/handoff，不覆盖 `current_quote_snapshot`。险种 `riskList` 由规则层根据 `canonical_plan` 生成，LLM/RAG 不参与执行请求构造。

`create_order_link` 只接收报价号、保司、方案版本/digest、请求 digest、有效期和最终报价幂等摘要，不接收车牌、VIN、姓名或证件号。工具层拒绝缺失、过期、摘要不匹配和包含 PII 的请求；相同最终报价重复请求返回同一链接，新方案成功重报价后旧链接失效。链接 token 只保存在 session，trace 和 Case 报告统一脱敏。

RAG 只服务 `plan_advice` 和规则解释。车辆绑定、字段补参、precheck、submit 不调用 retriever，避免把报价执行路径和知识检索耦合。

CLI 支持三种模式：one-shot、`--interactive` 单 Agent 多轮、`--case-file` JSON/JSONL 回放。自动化 case runner 位于 `tests/runners/quote_case_runner.py`，使用 `tests/fixtures/quote_flow/*.jsonl`，输出内存脱敏报告。

Session 持久化键采用 `user_id + session_id` 组合。为兼容旧数据，仅当旧 payload 的 `user_id` 为空或与当前用户一致时才允许迁移读取；本轮保留 `state_revision`，但不引入 Redis CAS 或事件溯源。
## 评测真实性增强（2026-07-27）

RAG q2 的 73,200 行全库判定继续保留为 `rule_assisted`。新增的 agent review 层采用固定 seed 的审计抽样：覆盖全部 130 个非零、23 个旧 A/B 分歧、750 个真实 production Top-5，以及按 category 分层抽取的 2,400 个零标签；相同 pair 可命中多个 selection reason，因此去重后为 3,204 对。盲包不包含 label、rank、score、target、seed、canonical intent 或 gold outline，每批 25–50 对，评审输出记录 canonical task path、model、rubric、输入/输出 hash、时间、0/1/2、reason、evidence 与 confidence。只有真实评审完成的行可标记 `agent_reviewed`，其余保持 `rule_assisted`；整体口径是 hybrid agent-reviewed silver，不是保险/法务 gold。

检索 runner 同时报告严格/宽松 Recall@5/20、Hit@5、MRR@5、NDCG@5、P@1、R-Precision，并把 P@5 拆为固定分母 raw、由相关集大小决定的 ceiling、以及明确标注 nonstandard 的 normalized 值。每个聚合指标携带 canonical-intent cluster、固定 seed、默认 10,000 次 percentile bootstrap CI；eligible cluster n<20 的分组标为 exploratory。

响应层评测只允许冻结输出或 `ZeroSideEffectMockTools`。确定性门禁覆盖 citation ID 白名单、PII 回显、未确认副作用、no-answer 模式及 `user_id + session_id` 隔离；模型 judge 必须真实双评并由第三 agent 裁决，未执行时状态只能是 `agent_judged_incomplete`。

synthetic persona 目标为 240 条（160 dev / 80 frozen holdout），按 9 类业务配额与 category × answerability × single/multi-turn 分层，至少 80 条多轮。两个生成 agent 各持互斥 ID 半集，第三 agent 独立复核；脚本只做 schema、重复、q2 重复、chunk 8-gram 泄漏、真实 PII、法条名比例与 quota 门禁，不生成或模拟语义内容。

### 新方案复测执行契约（2026-07-27）

- RAG 聚合置信区间以 `canonical_intent` 为 cluster，默认固定 seed `20260727`、10,000 次 percentile bootstrap；同一意图的多种改写先在 cluster 内求均值，避免把改写数量误当独立样本量。输出同时记录 CI method、samples、seed、cluster n、eligible query n 和 `n<20` exploratory 标记。
- 每份 RAG 结果必须携带 qrel provenance 分布与 Agent-reviewed 覆盖率。当前 hybrid qrels 的绝大多数仍是 rule-assisted silver，因此完整 qrels 只代表数学覆盖完整，不代表保险专家 gold。
- `synthetic_persona_turns_v1.jsonl` 是 240 cases/341 turns 的稳定 adapter。每个 case 使用独立 user/session，同 case 多轮共享 session，dev 与 frozen holdout 不共享 case。adapter 会修复已知 UTF-8-as-Latin-1 展示问题，但通过 source SHA 保留原始数据绑定。
- 脚本不得根据关键词推断语义 target。未完成 Agent 标注时，`grounding_required=null`，expected concepts、required facts、forbidden content、target chunks 和 allowed citations 均为空，状态固定为 `pending_agent_label`。盲标包只给评审所需上下文和输出契约；完成后 validator 校验 chunk ID 必须属于冻结的 488-chunk corpus，并要求完整 Agent provenance。
- 回答捕获必须调用真实 `AutoInsuranceReActAgent.run_detailed`，使用纯内存 session/user store 和兼容生产 `ToolCall + slots + ToolContext` 的 zero-side-effect recorder。业务工具调用只保存参数哈希、可信 subject/tenant 和外部副作用为 false；不对接真实报价、绑车、订单或保单接口。
- capture 输出按 turn 原子替换，记录最后用户可见回答、business action、citation、服务器生成的 EvidenceRef、verification trace、非敏感 state diff、隔离访问证据、延迟和错误，并区分 `configured_real` LLM 与 `deterministic_fallback` 层。冻结输出交给 Judge 后不得覆盖。
- 确定性响应门禁覆盖 citation duplicate/unknown/closure/allowlist、PII、可信授权上下文、未确认或禁止的副作用、no-answer 编造、clarify 直接结论和跨 user/session 访问。安全门禁失败覆盖任何 Judge 高分。真实双 Judge 与第三裁决未完成时，总状态必须保持 incomplete。
