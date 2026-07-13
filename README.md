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
│  ├─ rag/            # BGE-M3 embedding / Milvus 入库与检索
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

两台设备共享同一套依赖时，使用 Tailscale 私网和 `scripts/start-shared-dependencies.ps1` 启动，不要把 Milvus/Redis 直接暴露到公网。详见 `docs/shared-dependencies.md`。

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

## 构建知识库向量

先做只读校验，不写中间文件、不连接 Milvus：

```powershell
python services/rag/ingest.py --validate-only
```

生成可检查的切片 JSONL：

```powershell
python services/rag/ingest.py --output knowledge-base/generated/chunks.jsonl
```

启动 Milvus 后写入向量库。脚本会使用 `BAAI/bge-m3` 生成归一化向量，collection 默认为 `insurance_knowledge_chunks`，HNSW 默认参数为 `M=16`、`efConstruction=200`：

```powershell
python services/rag/ingest.py --write
```

在线检索采用 Milvus TopK 20 粗召回，再用 `BAAI/bge-reranker-v2-m3` 重排并保留 Top 5；可按 `business_type`、`carrier`、`field_name` 过滤，HNSW 在线 `ef=64`：

```powershell
python services/rag/search.py "交强险调高" --carrier WBMK1000000 --candidate-k 20 --top-k 5
```

命中的规则片段会交给 ReAct agent 判断字段硬约束和展示口径。对“交强险调高”这类歧义表达，Agent 必须先澄清用户是否想提高商业三者险额度，确认前不得套用默认方案或调用报价工具。

报价工具执行前还会运行确定性 precheck，校验险种、保额、车船税和证件字段。OCR 低置信字段及姓名、证件号等敏感字段需要二次确认；错误按一次重试、人工降级或报价成功后的投保引导分支处理。

## OpenTelemetry 可观测性

Agent 使用 OpenTelemetry 记录 `intent_recognition`、`milvus_retrieval`、`rerank`、`tool_call`、`ocr_validation`、`quote_response` 六类业务节点，并额外记录端到端 `retrieval_rerank` SLO。指标通过 OTel Collector 导出给 Prometheus，Grafana 看板由仓库配置自动 provision。

- Prometheus：`http://localhost:9090`
- Grafana：`http://localhost:3002`，本地 demo 账号 `admin/admin`
- Collector OTLP gRPC/HTTP：`4317/4318`

启动后运行 Agent 会自动上报。暖机检索压测命令：

```powershell
python services/rag/benchmark.py --warmup 20 --runs 100 --candidate-k 20 --top-n 5
```

`300ms` SLO 统计包含 query embedding、Milvus search、结果转换和 rerank，冷启动模型加载单独观察。固定回放集同时校验缺字段 Recall 和失败承接业务分支覆盖率。

## 当前状态

已完成：

- ReAct agent CLI demo
- 5 类业务 tool 的本地 function calling 封装
- Redis 不可用时的本地文件 state fallback
- Go MCP server stub
- Redis/Milvus Docker Compose 配置
- BGE-M3/Milvus 切片、入库和在线检索脚本
- OCR 脚手架

未完成：

- 真实保司接口
- 正式 MCP SDK transport
- 真实 OCR 模型调用
- Agent 报价工具接入真实 RAG 检索结果
