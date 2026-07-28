# 车险 AI 智能助手

基于 ReAct（Reason + Act）范式的车险 agent demo。这里的 ReAct 指 agent 的推理-行动循环，不是 React 前端框架。

当前阶段重点是项目骨架、会话 state、5 类业务 tool 的 function calling 封装、MCP server 雏形、OCR/RAG/Milvus 环境配置和文档。

## LangGraph 编排

`AutoInsuranceReActAgent` 保留原有构造函数和 `run(session_id, user_input, user_id) -> list[ReActStep]` 门面，但每个 Agent 实例会在依赖注入完成后编译一次独立的 LangGraph `StateGraph`。实际拓扑为：

```text
START -> safety_gate
  blocked -> blocked_response -> END
  allowed -> load_state -> parse_and_fill -> classify_intent -> quote_decision
    quote -> quote_effect -> quote_effect（有后续 effect 时）/ finalize
    general -> general_prepare
      plan_advice -> retrieve_knowledge -> verify_retrieval
        -> generate_plan_advice -> verify_citations -> finalize
      other -> general_action / finalize
finalize -> END
```

安全拦截分支不会读取或保存用户、会话状态，也不会调用 RAG、LLM 或业务工具。所有正常终止分支只经过一次 `finalize`，并严格按 `StateStore.save`、`UserStore.save` 的顺序持久化。`StateStore`/`UserStore` 仍是唯一业务持久化边界；图状态只在单次调用内存在，`steps` 使用 append reducer 聚合。当前不使用 LangGraph checkpointer、`interrupt` 或框架自动重试。

报价 reducer 和 plan helper 会修改嵌套槽位，因此 load 节点先深拷贝 store 返回的 session/profile，失败调用不会通过对象别名污染已保存状态。报价 effect 使用显式的 transition/effect 计数限制循环；LangGraph recursion limit 只作为第二道框架保护。

## Verification 与全链路 Trace

`plan_advice` 的 RAG 路径增加两层确定性校验：`verify_retrieval` 分别记录在线检索是否返回、证据是否通过路径/编号/分数/安全过滤；`verify_citations` 只接受服务端生成的 `EvidenceRef` 中存在且不重复的 chunk ID。模型返回未知、缺失或重复引用时，其正文不会直接交付，系统改用确定性降级回答。

每条可用证据包含 `source_path`、`chunk_id`、`chunk_index`、`rank`、向量分数、重排分数和受限 metadata；用户侧来源也会展示文件、chunk ID 与 chunk index。Trace schema v3 按 invocation 记录 run、node、route、verification、persistence、耗时、reason code、异常类型和 OTel trace/span ID，不保存用户原文或 chunk 正文。可通过 `run_detailed(...)` 获取当前调用结果，或使用 CLI 的 `--trace-json` 输出机器可读 trace。

这里的 `online_retrieval_returned` 只表示在线检索器返回了候选，不代表候选对问题真正相关；相关性仍由独立 RAG gold 的 SourceHit/MRR/NDCG 等离线指标评估。引用校验保证来源身份闭包，不等价于逐句 claim-level faithfulness。

## 5 类业务 Tool

当前先用本地 function calling 实现，统一由 `BusinessToolRegistry.call(ToolCall, slots)` 执行：

| Tool | 名称 | 作用 |
| --- | --- | --- |
| 绑车 | `bind_vehicle` | 校验并绑定车牌、VIN、车主等车辆信息 |
| 报价 | `quote` | 基于车辆、车主和会话内结构化保障方案生成报价候选 |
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

约 500-chunk 的冻结评测语料使用来源 manifest、corpus manifest 和独立 collection，避免覆盖旧基线：

```powershell
python scripts/build_kb500_corpus.py --raw-dir <official-html-snapshot-directory>
python services/rag/ingest.py --validate-only --strict-quality `
  --source-manifest knowledge-base/manifests/sources-v500.json `
  --corpus-version v500
python services/rag/ingest.py --write --strict-quality `
  --source-manifest knowledge-base/manifests/sources-v500.json `
  --corpus-version v500
python tests/runners/rag_eval_runner.py `
  --queries tests/fixtures/rag_queries_500.jsonl `
  --qrels tests/fixtures/rag_qrels_500.jsonl `
  --corpus-manifest knowledge-base/manifests/corpus-v500.json `
  --collection insurance_knowledge_chunks_v500_673b2b5b521b `
  --profile production-parity `
  --output tests/fixtures/rag_eval_result_v500_20260724.json `
  --judgment-pool-output tests/fixtures/rag_judgment_pool_v500_20260724.jsonl
```

当前 v500 有效语料为 488 chunks。缺失 qrel 表示未判定：Top-5 未全部判定时 `Precision@5` 为 N/A，完整相关集合未标注时标准 Recall 为 N/A；单种子正例仅用于 Known-positive Hit@K 诊断。

在线检索采用 Milvus TopK 20 粗召回，再用 `BAAI/bge-reranker-v2-m3` 重排并保留 Top 5；可按 `business_type`、`carrier`、`field_name` 过滤，HNSW 在线 `ef=64`：

```powershell
python services/rag/search.py "交强险调高" --carrier WBMK1000000 --candidate-k 20 --top-k 5
```

命中的规则片段会交给 ReAct agent 判断字段硬约束和展示口径。对“交强险调高”这类歧义表达，Agent 必须先澄清用户是否想提高商业三者险额度，确认前不得套用默认方案或调用报价工具。

报价工具执行前还会运行确定性 precheck，校验险种、保额、车船税和证件字段。险种 `riskList` 只由本地规则层把会话内 `canonical_plan` 映射生成，RAG/LLM 只能做建议或规则解释，不能直接写入执行请求。OCR 低置信字段及姓名、证件号等敏感字段需要二次确认；错误按一次重试、人工降级或报价成功后的投保引导分支处理。

## 意图识别开关

Agent 现在区分“方案建议”和“正式报价”。DeepSeek 只作为严格 JSON 分类器使用：输出必须包含受控意图、置信度、次级意图、白名单实体、是否需要确认和脱敏原因；超时、非法 JSON、低置信或非法意图都会回退到保守规则，且不会默认进入 `quote`。

- `INTENT_CLASSIFIER_MODE=keyword_only`：只使用确定性规则，作为快速回滚开关。
- `INTENT_CLASSIFIER_MODE=shadow`：可配置 DeepSeek 但最终仍采用规则结果，用于上线前观察差异。
- `INTENT_CLASSIFIER_MODE=llm`：默认模式，使用通过 schema、置信度和脱敏校验的 DeepSeek 分类结果。
- `INTENT_LOW_CONFIDENCE_THRESHOLD=0.62`：低于该阈值时进入澄清或保守回退。

`plan_advice` 将当前问题和能源类型与 Milvus TopK + rerank 后的前三条有效证据交给 DeepSeek，生成带真实 chunk 引用的 grounded answer。证据和输出都会经过 PII、内部编码、绝对承诺、citation 与新能源语境校验；生成失败时按能源类型安全降级。该链路不追问车牌、VIN、姓名、证件号，也不调用报价或绑车工具。用户明确确认要正式报价后，才进入现有资料收集和 quote precheck 流程。

意图识别使用 `LLM_TIMEOUT_SECONDS=5` 的快速超时；方案生成单独使用 `ADVICE_LLM_TIMEOUT_SECONDS=15`，避免较长的 grounded JSON 在意图超时窗口内被提前中断。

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

## 正式报价多轮流程

正式报价现在由 `quote_flow.py` 的轻量确定性 reducer 驱动，`react_agent.py` 只负责把 reducer effect 转成追问、precheck 或工具调用。用户只需要提供车辆、车主姓名、证件号和投保城市；保障方案不再作为必填字段追问。流程阶段为：

```text
entry_confirmation -> collecting_vehicle -> collecting_quote_data
-> deriving_plan -> awaiting_sensitive_confirmation -> prechecking
-> awaiting_submit_confirmation -> submitting
-> quoted -> adjusting / awaiting_patch_confirmation / awaiting_submit_confirmation
-> quoted -> awaiting_final_plan_confirmation -> creating_order_link -> order_link_ready
-> retrying / repairing / manual_handoff
```

确认类型相互独立：`quote_entry`、`sensitive_fields`、`quote_submit`、`plan_patch` 和 `order_link_final_plan`。每次确认都绑定当前字段或报价快照 digest；姓名、证件、车牌、VIN、城市、结构化方案或成功报价被纠正后，旧确认自动失效。最终报价提交带基于 canonical request/riskList 的 `requestDigest` 和 `submissionId`，重复确认不会重复调用报价工具。

`need_profile` 会从自然语言中提取能源类型、城市/高速/家庭用车、预算倾向、乘员情况和明确偏好。若用户没有说明预算，系统会生成“首版试算”：交强险、车损险、三者险 300 万及基础乘员保障，并在提交确认里展示默认假设和暂未纳入项。旧 `coverage_plan` 仅作为懒迁移兼容字段保留，不再出现在用户必填项或用户引导中。

报价成功后进入 `quoted`。解释类问题（例如“为什么贵”“车损不用买吗”“三者险是什么”）只回答，不触发报价。只有白名单调整会进入版本化流程：三者险 300/500 万、增加/移除车损险、增加座位险、增加道路救援、便宜点/最低必要保障、撤销上一步。降低保障的调整会先提示保障缺口并要求确认；所有有效调整都会创建一个新的 plan version，成功报价会写入最多 10 条 `quote_history`，失败重报不会覆盖上一条成功 `current_quote_snapshot`。

投保链接只允许绑定当前 `current_quote_snapshot`。用户说“确定方案”或“好，就这个，发送投保链接”时，可直接选定当前最终方案并创建链接；只说“发投保链接”时会先展示方案版本、保费和有效期，下一轮确认后创建。链接幂等键绑定 `quote_id + carrier + plan_version + plan_digest + request_digest + expiry`；报价过期、方案版本失配、重报价失败或存在待确认 patch 时不会调用链接工具。方案调整并成功重报价后，旧链接标记为失效，新版本生成新的不透明链接 token。

`slot_filling.py` 负责中文字段补参和纠正，包括全角标点、车牌、VIN、姓名、证件号、投保城市代码/广州等小表，以及旧方案表达的兼容解析。未知或冲突城市会澄清，不会猜测。

RAG policy：只有 `plan_advice`/规则解释轮允许 retriever；bind vehicle、slot turn、precheck 和 submit 均不调用 RAG。

## CLI 多轮与 Case Runner

One-shot 保持兼容：

```powershell
python services/agent/cli.py --user-id 100001 --session-id demo "我要正式报价"
```

交互模式使用同一个 Agent 实例持续处理当前会话：

```powershell
python services/agent/cli.py --user-id 100001 --session-id demo --interactive
```

Case file 支持 JSON/JSONL 的 turn 列表，也支持包含 `turns` 的 case schema：

```powershell
python services/agent/cli.py --user-id 100001 --session-id demo --case-file tests\fixtures\quote_flow\real_smoke_hybrid.json
```

自动化 runner 位于 `tests/runners/quote_case_runner.py`，fixtures 位于 `tests/fixtures/quote_flow/`。runner 在内存中生成脱敏报告，不写入包含 PII 的 artifact。

```powershell
python tests/runners/quote_case_runner.py
```

Redis session key 同时包含 `user_id` 与 `session_id`；旧 session key 仅在 payload 用户一致时兼容读取，避免不同用户复用相同 session id 时串数据。
