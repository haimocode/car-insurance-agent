# 车险 AI 智能助手

基于 ReAct（Reason + Act）范式的车险 agent 应用 demo。这里的 ReAct 指 agent 的“推理-行动”循环，不是 React 前端框架。当前阶段聚焦项目骨架、会话状态、MCP server 雏形、OCR/RAG 环境配置和文档。

## 功能范围

- ReAct 推理-行动循环
- 5 类会话状态节点：未绑车、资料不全、方案修改、报价失败、查保单
- Redis 保存会话 state，Redis 不可用时自动退回内存 state
- 已收集字段复用，避免重复追问车牌、证件号和保障方案
- MCP server 工具编排预留
- OCR、意图识别、BGE-M3 + Milvus 知识向量库预留

## 项目结构

```text
.
├─ services/
│  ├─ agent/          # ReAct agent CLI demo
│  ├─ rag/            # chunk、embedding、Milvus 入库脚手架
│  └─ ocr/            # OCR 脚手架
├─ mcp-server/        # Go MCP server demo stub
├─ docs/design.md     # 设计文档
├─ docker-compose.yml # Redis / Milvus / MinIO / etcd / Attu
└─ scripts/           # 运行与环境检查脚本
```

## 环境要求

- Git
- Go 1.22+
- Python 3.11+
- Docker Desktop

检查本机环境：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check-env.ps1
```

## 运行 ReAct Agent Demo

单轮运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run-agent.ps1 "我想给沪A12345续保，帮我报价"
```

多轮会话状态演示：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo-session.ps1
```

输出会展示 ReAct 的 `Thought / Action / Observation` 过程。同一个 `session_id` 会复用 Redis 中的 `plate_no`、`vin`、`id_no`、`coverage_plan` 等槽位；如果 Redis 不可用，会自动退回进程内 memory store。

## 5 类状态节点

| 节点 | 标识 | 行为 |
| --- | --- | --- |
| 未绑车 | `unbound_vehicle` | 缺少车牌或 VIN 时，只追问缺失的绑车字段 |
| 资料不全 | `incomplete_profile` | 车辆字段已有，但车主、证件号或保障方案缺失时，只追问缺失资料 |
| 方案修改 | `plan_change` | 用户要求改方案时，复用车牌和证件号，只更新保障方案 |
| 报价失败 | `quote_failed` | 保存失败原因，下一轮只补齐或确认失败相关字段 |
| 查保单 | `policy_query` | 复用车牌和证件号，字段齐全则调用查保单工具 |

## 启动基础设施

```powershell
docker compose up -d
```

服务端口：

- Redis: `6379`
- Milvus: `19530`
- Attu: `http://localhost:3001`
- MinIO Console: `http://localhost:9001`

## 启动 MCP Server

```powershell
go run ./mcp-server/cmd/server
```

健康检查：

```powershell
curl http://localhost:8080/healthz
```

工具端点：

- `POST /mcp/tools/bind-vehicle`
- `POST /mcp/tools/quote`
- `POST /mcp/tools/send-order-link`
- `POST /mcp/tools/query-policy`

## Python 依赖

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r services/agent/requirements.txt
pip install -r services/rag/requirements.txt
pip install -r services/ocr/requirements.txt
```

## 当前状态

已完成：

- ReAct agent CLI demo
- Redis/memory 会话 state
- 5 类状态节点
- 槽位复用与缺失字段追问
- Go MCP server stub
- Redis/Milvus Docker Compose 配置
- BGE-M3/Milvus 入库脚手架
- OCR 脚手架
- 设计文档

未完成：

- 真实保司接口
- 正式 MCP SDK transport
- 真实 OCR 与意图识别模型调用
- 真实 embedding 入库和在线检索
