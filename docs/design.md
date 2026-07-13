# 车险 AI 智能助手设计文档

## 目标

构建一个基于 ReAct（Reason + Act）范式的车险业务 agent demo，覆盖“完善信息绑定车辆、报价、发送下单链接、查保单”等核心流程。本文中的 ReAct 指 agent 的推理-行动循环，不指 React 前端框架。

当前阶段重点是项目骨架、状态节点、Redis 会话 state、MCP server 雏形、OCR/RAG 环境配置和文档。

## 架构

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

1. 从 Redis 读取 `SessionState`。
2. 抽取本轮输入中的字段，并合并到已有 `slots`。
3. 识别业务意图。
4. 决策 5 类状态节点之一。
5. 如果节点必填字段缺失，只追问缺失字段。
6. 如果字段齐全，调用对应工具。
7. 将工具结果、失败原因、trace 和槽位写回 Redis。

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
