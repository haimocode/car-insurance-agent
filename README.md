# 车险 AI 智能助手

基于 ReAct（Reason + Act）范式的车险 agent demo。这里的 ReAct 指 agent 的推理-行动循环，不是 React 前端框架。

当前阶段重点是项目骨架、会话 state、5 类业务 tool 的 function calling 封装、MCP server 雏形、OCR/RAG/Milvus 环境配置和文档。

## 5 类业务 Tool

当前先用本地 function calling 实现，统一由 `BusinessToolRegistry.call(ToolCall, slots)` 执行：

| Tool | 名称 | 作用 |
| --- | --- | --- |
| 绑车 | `bind_vehicle` | 校验并绑定车牌、VIN、车主等车辆信息 |
| 报价 | `quote` | 基于车辆、车主、保障方案和召回规则生成报价候选 |
| 查保单 | `query_policy` | 查询保单号、承保状态、订单状态 |
| OCR | `ocr` | 识别行驶证/证件影像并抽取车牌、VIN、车主字段 |
| 投保链接 | `create_order_link` | 报价确认后生成演示投保/支付链接 |

后续接真实 LLM function calling 或 MCP transport 时，可以复用同一组 tool 名称和参数结构。

## 项目结构

```text
.
├─ services/
│  ├─ agent/          # ReAct agent CLI demo + function calling tools
│  ├─ rag/            # BGE-M3 embedding / Milvus 入库脚手架
│  └─ ocr/            # OCR 脚手架
├─ mcp-server/        # Go MCP server demo stub
├─ docs/design.md     # 设计文档
├─ docker-compose.yml # Redis / Milvus / MinIO / etcd / Attu
└─ scripts/           # 运行与环境检查脚本
```

## 运行 Agent Demo

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run-agent.ps1 "我想给沪A12345续保，VIN LSVNV2182E1234567 owner:Zhang San id 110101199001011234 tpl_300w，帮我报价"
```

输出会展示 ReAct 的 `Thought / Action / Observation`，其中会出现 `tool_call:<tool_name>`。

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

工具端点：

- `POST /mcp/tools/bind-vehicle`
- `POST /mcp/tools/quote`
- `POST /mcp/tools/query-policy`
- `POST /mcp/tools/ocr`
- `POST /mcp/tools/create-order-link`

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
- 5 类业务 tool 的本地 function calling 封装
- Redis 不可用时的本地文件 state fallback
- Go MCP server stub
- Redis/Milvus Docker Compose 配置
- BGE-M3/Milvus 入库脚手架
- OCR 脚手架

未完成：

- 真实保司接口
- 正式 MCP SDK transport
- 真实 OCR 模型调用
- 真实 embedding 入库和在线检索
