# 车险 Agent 开发更新复测报告（2026-07-23）

## 1. 测试结论

本轮针对开发更新后的 Agent Graph、执行轨迹、证据验证、可观测性和 RAG 检索身份字段进行回归。

| 层级 | 范围 | 结果 | 判定 |
|---|---|---:|---|
| L1 单元/契约测试 | Graph、状态、意图、报价、授权、安全、验证器、执行轨迹、RAG 指标、可观测性 | 117/117 通过 | 通过 |
| L2 目标用户旅程 | 车险咨询、报价、多轮补槽、调保、撤销、失败承接、安全和隔离 | 60/60 通过 | 通过 |
| L2 意图标注集 | 15 条标准与新能源表达 | 15/15，Accuracy=1.000 | 通过 |
| L3 RAG 入库 | 更新版 ingest，新建隔离 collection，103 chunks | 全部写入，无缺失元数据/PII 告警 | 通过 |
| L3 真实 RAG | BGE-M3 + bge-reranker-v2-m3 + Milvus，20 条 Gold | 20/20 完成，质量门槛通过 | 质量通过 |
| L3 Agent CLI | 纯电车城市通勤建议、真实 Redis/Milvus/RAG | 正常完成，引用含 chunk_id、source_path、chunk_index | 通过 |
| 可观测性 | OTel → Collector → Prometheus/Grafana | 兼容性已修复，真实 counter/histogram 与 trace 导出成功 | 通过 |
| 性能 | 真实 RAG 端到端检索与 rerank | P95=10,650.30 ms；确认为测试硬件限制 | 已知限制，本轮不处理 |

**综合结论：本轮修复项通过。** 功能、目标用户流程、安全、RAG 质量、引用身份字段和 OpenTelemetry 指标导出均通过。RAG P95 仍为 10.65 秒，经确认属于当前测试硬件限制，按用户决定不纳入本轮修复范围；其测量值保留，不将其误报为已达到 300 ms SLO。

## 2. 测试对象与环境

- 测试时间：2026-07-23（Asia/Shanghai）。
- Git HEAD：`343abe87e431257c383217c10dfa0755a9ab8b54`。
- 工作区状态：开发更新尚未提交；测试未回退或修改开发代码。
- Python：3.12.13。
- 本地模型：`BAAI/bge-m3`、`BAAI/bge-reranker-v2-m3`，强制离线运行。
- RAG collection：`insurance_knowledge_chunks_qa_20260723`（本轮由更新后的 ingest 创建）。
- Docker 服务：Redis、etcd、MinIO、Milvus、Attu、OTel Collector、Prometheus、Grafana 共 8 个服务运行；Redis、etcd 为 healthy。
- Prometheus target：`http://otel-collector:9464/metrics`，状态 UP。
- Grafana `/api/health`：database=`ok`，version=`12.0.2`。

启动时直接运行 `docker compose up -d` 会因缺少 `MINIO_ROOT_USER` 失败；使用仓库约定的 `.env.infrastructure` 后正常启动：

```powershell
docker compose --env-file .env.infrastructure up -d
```

## 3. L1 自动化回归

命令：

```powershell
$env:PYTHONPATH=(Get-Location).Path
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_*.py' -v
```

初次复测结果为 113/113；OBS-002 修复并新增 4 条可观测性测试后，最终结果为 **Ran 117 tests，117/117 通过，0 failed，0 skipped。**

相对上一轮 94 条新增 19 条，重点覆盖：

- Agent Graph 拓扑、依赖隔离、状态持久化顺序和迁移兼容；
- 被安全门禁拒绝的输入零依赖副作用；
- 失败轮次不污染状态、嵌套 slots 或 store alias；
- transition limit 仅产生一次人工承接；
- EvidenceRef 路径攻击、非有限分数、元数据边界与严格序列化；
- 未知引用拒绝、过滤证据不可被重复 chunk_id 重新引入；
- 执行 trace 顺序、错误归属、迁移和当前轮持久化。

## 4. L2 目标用户场景

### 4.1 60 条标准、边缘与故障流程

```powershell
.\.venv\Scripts\python.exe tests\runners\quote_case_runner.py `
  --case-file tests\fixtures\target_user_full_cases.jsonl
```

结果：**TU-001～TU-060，60/60 通过。** 覆盖燃油/纯电/插混/增程、城市通勤、家庭和高速等咨询，报价确认、敏感信息确认、多轮补槽、调保/降保/撤销、报价幂等、失败重试和人工承接、投保链接确认、安全注入、越权、用户/会话/保司隔离、日志脱敏、无召回降级及引用真实性。

### 4.2 意图识别

```powershell
.\.venv\Scripts\python.exe tests\evaluate_intents.py
```

结果：**15/15 命中，Accuracy=1.000。**

## 5. L3 真实 RAG 评测

### 5.1 更新版入库验证

为避免复用旧 collection 掩盖 `chunk_index` schema 更新，本轮新建隔离 collection：

```powershell
.\.venv\Scripts\python.exe services\rag\ingest.py --write `
  --collection insurance_knowledge_chunks_qa_20260723
```

结果：11 documents、103 chunks；oversized=0、missing_metadata=0、pii_warnings=0，全部成功写入。短 Chunk 有 49 个，属于现有切分数据特征，建议后续结合检索效果继续观察。

### 5.2 Gold 评测结果

```powershell
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:HF_HUB_DISABLE_TELEMETRY='1'
.\.venv\Scripts\python.exe tests\runners\rag_eval_runner.py `
  --collection insurance_knowledge_chunks_qa_20260723 `
  --output tests\fixtures\rag_eval_result_retest_20260723.json
```

| 指标 | 本轮 | 上轮（2026-07-18） | 判定/说明 |
|---|---:|---:|---|
| Queries completed | 20/20 | 20/20 | 通过 |
| OnlineReturnedRate | 1.000 | 未统计 | 通过 |
| RetrievalIdentityCompleteRate | 1.000 | 未统计 | 通过 |
| SourceHitRate@5 | 1.000 | 1.000 | 通过 |
| SourceHitRate@20 | 1.000 | 1.000 | 通过 |
| MRR@5 | 0.950 | 0.950 | 通过 |
| Chunk NDCG@5 | 0.956 | 0.956 | 通过 |
| Filter Accuracy | 1.000 | 1.000 | 通过 |
| Carrier leakage rows | 0 | 0 | 通过 |
| Latency P50 | 7,036.32 ms | 7,913.62 ms | 改善 11.1%，仍不通过 |
| Latency P95 | 10,650.30 ms | 11,740.96 ms | 改善 9.3%，仍不通过 |
| Latency P99 | 20,194.99 ms | 25,197.50 ms | 改善 19.9%，仍不通过 |

Gold 仅给出预期来源，没有标注每个查询的完整相关文档/Chunk 集，因此 **标准 Recall@5、Recall@20 仍为 N/A**。SourceHitRate=100% 只能说明 20 条查询的预期来源进入 Top K，不能表述为标准召回率 100%。当前 Gold 数量和知识库规模较小，仍存在质量指标偏乐观的风险。

### 5.3 Agent CLI 真实路径

使用 `MILVUS_COLLECTION=insurance_knowledge_chunks_qa_20260723` 执行纯电车城市通勤建议，流程完成：

1. `intent_recognition`：识别为 `plan_advice`；
2. `knowledge_retrieval`：返回 5 个候选，无错误；
3. `plan_advice`：给出新能源专属方案，未收集 PII、未调用报价/承保工具；
4. 三条用户可见引用均包含真实 `source_path#chunk_id`，`chunk_index` 分别为 8、3、2。

复用旧 collection 时 `chunk_index=unknown`；使用更新后的 ingest 重建 collection 后恢复正常。因此部署升级必须包含知识库重建/迁移步骤。

## 6. 缺陷与风险

| 编号 | 级别 | 状态 | 证据与影响 | 建议 |
|---|---|---|---|---|
| OBS-002 | P1 | **已修复** | `ExplicitBucketHistogramAggregation` 已改用 OpenTelemetry 1.43 的公开 `metrics.view` 入口；初始化失败会输出仅含异常类型的脱敏 warning。真实探针 `_initialized=True`，Prometheus 出现 calls counter 和 duration histogram；trace force flush 成功，Collector 收到 1 个 resource spans、2 个 spans。 | 后续 CI 保留兼容性单测，并在依赖升级时执行 Collector/Prometheus smoke。 |
| PERF-001 | P1 | 已知硬件限制，本轮不处理 | 真实 RAG P95=10.65 s，未达到 300 ms SLO；用户确认归因当前测试硬件，本轮不优化。 | 保留测量事实；更换目标硬件后再执行固定 warm benchmark。 |
| DATA-001 | P2 | 未解决 | Gold 仅 20 条且缺少完整相关集，标准 Recall 不可计算。 | 扩充到至少 100～300 条，标注完整 relevant chunk/source 集和无答案/干扰集。 |
| DEPLOY-001 | P1 | 新发现 | 旧 Milvus collection 不含 `metadata_json.chunk_index`，新代码不会自动补齐，用户引用显示 `unknown`。 | 把重建或迁移 collection 纳入部署脚本及升级检查。 |
| COMPAT-001 | P2 | 风险 | PyMilvus ORM API 输出 3.1 移除警告。 | 规划迁移到 `MilvusClient`，在升级 PyMilvus 前完成兼容测试。 |
| E2E-001 | P1 | 未覆盖 | 无可审计的真实外部 LLM、保司报价 API、OCR 和认证网关 sandbox。 | 在隔离测试环境补齐真实集成、超时、限流、熔断和故障恢复测试。 |

## 7. 放行建议

- 功能回归、安全门禁、目标用户流程、RAG 质量和引用身份字段可进入受控环境。
- OBS-002 已完成修复验证，不再构成本轮放行阻塞。
- RAG P95 未达到原 SLO，但按用户确认作为当前硬件限制接受；若生产硬件或实时体验目标变化，必须重新执行 warmup≥10、runs=100 的固定回放性能测试。
- 外部 LLM、保司报价 API、OCR 和认证网关尚无真实 sandbox，生产放行仍需由业务方结合这些未覆盖项决策。
- 部署时必须切换到由更新版 ingest 重建的 collection，不能继续使用旧 collection。

## 8. 证据文件与边界

- `tests/fixtures/rag_eval_result_retest_20260723.json`：20 条真实 RAG 逐条结果及聚合指标。
- `tests/fixtures/target_user_full_cases.jsonl`：60 条目标用户标准、边缘和故障场景。
- `tests/fixtures/rag_retrieval_gold.jsonl`：20 条 RAG Gold。
- 本轮新增测试数据仅写入隔离 Milvus collection `insurance_knowledge_chunks_qa_20260723`；未删除旧 collection。
- 初次复测阶段未修改开发实现；随后按用户要求修复 OBS-002，修改 `observability.py` 并新增 `tests/test_observability.py`，同时更新本报告和面试评审记录。

## 9. OBS-002 修复复测

- 根因：`opentelemetry-sdk==1.43.0` 已无 `opentelemetry.sdk.metrics.aggregation`，目标类位于公开入口 `opentelemetry.sdk.metrics.view`。
- 修复：调整导入路径；保留 fail-open；初始化失败新增脱敏 warning，仅记录异常类型，不记录 endpoint、异常 message 或业务数据。
- 聚焦测试：4/4 通过，覆盖当前 API、初始化成功、幂等、失败降级、告警可见和敏感异常内容不泄露。
- 全量回归：117/117 通过。
- 真实链路：`_initialized=True`；Collector 的 Prometheus exporter 出现 `car_insurance_car_insurance_agent_node_calls_total` 和 `car_insurance_car_insurance_agent_node_duration_seconds`，`retest_probe` counter=1，histogram count=1。
- Trace 链路：探针获得有效 32 位十六进制 trace ID 和 16 位 span ID，`force_flush=True`；Collector debug exporter 记录 1 个 resource spans、2 个 spans。
- 性能边界：未修改 RAG、Milvus、embedding、reranker 或性能参数。
