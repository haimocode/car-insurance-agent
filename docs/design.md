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
| 资料不全 | `incomplete_profile` | `owner_name`、`id_no`、`coverage_plan` | 车辆已识别但投保资料不足，只追问缺失资料。 |
| 方案修改 | `plan_change` | `coverage_plan` | 用户修改保障方案时复用车牌、证件号、车主信息。 |
| 报价失败 | `quote_failed` | `plate_no`、`vin`、`owner_name`、`id_no`、`coverage_plan` | 保存失败原因，下一轮只补齐或确认失败相关字段。 |
| 查保单 | `policy_query` | `plate_no`、`id_no` | 复用已保存字段，字段齐全则调用查保单工具。 |

## 槽位复用

agent 每轮先从 Redis 读取 `SessionState`，再把本轮输入抽取到的新字段合并进 `slots`。节点决策和工具调用都基于合并后的 `slots`，因此用户已经填过的车牌、证件号和保障方案不会重复追问。

核心槽位：

- `plate_no`
- `vin`
- `owner_name`
- `id_no`
- `coverage_plan`
- `carrier`
- `last_failure_reason`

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
