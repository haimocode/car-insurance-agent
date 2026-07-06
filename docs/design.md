# 车险 AI 智能助手设计文档

## 目标

构建一个基于 ReAct（Reason + Act）范式的车险业务 agent demo，覆盖“完善信息绑定车辆、报价、发送下单链接、查保单”四个核心流程。当前阶段只完成项目骨架、工具环境配置、MCP server 雏形、知识向量化方案和文档。

本文中的 ReAct 指 agent 的推理-行动循环，不指 React 前端框架。

## 功能边界

- 完善信息绑定车辆：采集车牌、VIN、车主、证件、行驶证影像，支持 OCR 补全。
- 报价：识别用户意图，召回报价规则、产品需求、保司字段、历史失败原因，生成报价工具调用参数。
- 发送下单链接：报价确认后生成投保/支付链接。
- 查保单：按手机号、车牌、证件号或订单号查询保单状态。

## 架构

```mermaid
flowchart LR
  User["用户/命令行/服务入口"] --> Agent["ReAct Agent Core"]
  Agent --> Redis["Redis 会话 State"]
  Agent --> MCP["Go MCP Server"]
  Agent --> Intent["意图识别"]
  Agent --> Planner["Thought / Action / Observation"]
  MCP --> Carrier["保司/中台接口"]
  MCP --> OCR["OCR 服务"]
  MCP --> RAG["RAG 检索服务"]
  RAG --> Embed["sentence-transformers / BGE-M3"]
  RAG --> Milvus["Milvus HNSW 向量库"]
```

## ReAct 循环

每轮用户输入按照以下结构运行：

1. Thought：分析用户目标、当前意图、缺失槽位和可用上下文。
2. Action：选择业务工具，例如 `bind_vehicle`、`quote`、`send_order_link`、`query_policy`。
3. Observation：记录工具返回结果，写入 Redis 会话 state。
4. Final：形成面向用户的回复或进入下一轮澄清。

当前 demo 在 `services/agent` 中实现 CLI 版本，部署形态可以是命令行、HTTP 服务或消息机器人，不绑定前端页面。

## 大模型配置

默认大模型提供方为 DeepSeek，通过 OpenAI-compatible chat completions 接口调用：

- `LLM_PROVIDER=deepseek`
- `DEEPSEEK_API_KEY`
- `DEEPSEEK_BASE_URL=https://api.deepseek.com`
- `DEEPSEEK_MODEL=deepseek-chat`

真实 key 只保存在本地 `.env`，`.env.example` 仅保留占位符。当前 demo 在 DeepSeek 调用失败或未配置 key 时，会回退到本地规则化 Thought，保证离线环境仍能运行。

## MCP 工具

Go MCP server 预留四个工具端点：

- `bind_vehicle`
- `quote`
- `send_order_link`
- `query_policy`

当前实现是 HTTP demo stub，后续可替换为正式 MCP SDK transport，并接入保司/中台接口。

## 会话状态

Redis 用于保存：

- 用户会话上下文
- 当前意图与槽位填充状态
- 已上传影像与 OCR 结果
- 报价请求 trace id
- 下单链接与保单查询缓存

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

## 部署环境

本项目提供 `docker-compose.yml`，包含：

- Redis
- Milvus standalone
- etcd
- MinIO
- Attu

ReAct agent CLI、Go MCP server 和 Python RAG/OCR 服务在本机开发环境运行。

## 后续实现计划

1. 替换 MCP stub 为正式 MCP server。
2. 接入 Redis 会话状态读写。
3. 完成 OCR 图片上传、识别、字段校验。
4. 完成意图识别与槽位填充。
5. 完成 BGE-M3 embedding 与 Milvus 入库、检索。
6. 对接保司报价、下单和保单查询接口。
