# 车险 AI 智能助手

基于 ReAct（Reason + Act）范式的车险 agent 应用 demo。这里的 ReAct 指 agent 推理-行动循环，不是 React 前端框架。当前阶段完成项目骨架、工具环境配置、MCP server 雏形、设计文档和 README；业务功能为可演示 stub，尚未对接真实保司接口。

## 功能范围

- ReAct 推理-行动循环
- 完善信息绑定车辆
- 报价
- 发送下单链接
- 查保单
- Redis 保存会话 state
- MCP server 工具编排
- OCR 预留
- 意图识别预留
- BGE-M3 + Milvus 知识向量库预留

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
└─ scripts/           # 环境检查脚本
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

## 启动基础设施

```powershell
docker compose up -d
```

服务端口：

- Redis: `6379`
- Milvus: `19530`
- Attu: `http://localhost:3001`
- MinIO Console: `http://localhost:9001`

## 运行 ReAct Agent Demo

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run-agent.ps1 "我想给沪A12345续保，帮我报价"
```

输出会展示 ReAct 的 `Thought / Action / Observation` 过程。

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

## RAG 与 OCR

安装 Python 依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r services/agent/requirements.txt
pip install -r services/rag/requirements.txt
pip install -r services/ocr/requirements.txt
```

运行向量入库脚手架：

```powershell
python services/rag/ingest.py
```

运行 OCR demo：

```powershell
python services/ocr/ocr_demo.py
```

## 配置

复制 `.env.example` 为 `.env` 后按环境调整：

```powershell
Copy-Item .env.example .env
```

大模型默认使用 DeepSeek：

```text
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=replace-with-your-deepseek-api-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

真实 key 只应放在本地 `.env`，不要提交到 Git。

## 当前状态

已完成：

- ReAct agent CLI demo
- DeepSeek LLM 配置与调用层
- Go MCP server stub
- Redis/Milvus Docker Compose 配置
- BGE-M3/Milvus 入库脚手架
- OCR 脚手架
- 设计文档
- README

未完成：

- 真实保司接口
- 正式 MCP SDK transport
- 真实 OCR 与意图识别模型调用
- 真实 embedding 入库和在线检索
