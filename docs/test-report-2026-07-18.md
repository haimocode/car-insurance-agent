# 车险 Agent 阶段测试报告

- 测试日期：2026-07-18（Asia/Shanghai）
- 测试对象：`car-insurance-agent`
- 测试结论：**有条件通过**。确定性单元回归全部通过，基础设施和 Redis/CLI/可观测性 smoke 通过；强制使用本地模型缓存后，真实 Milvus 入库和 20 条 RAG gold 已完成，召回及排序质量达到建议门槛，但 CPU 检索 P95 为 10.64 秒，未达到 300ms SLO。另有 22 条新增场景断言未通过，需产品/研发确认并修复后复测。

## 范围、分层与准入标准

本次把结果分为三层，禁止将 mock 成功写成真实 E2E 成功。

| 层级 | 范围 | 本次状态 |
|---|---|---|
| L1 mock/确定性 | 意图、状态机、工具契约、方案调整、脱敏、回归 fixture | 已执行 |
| L2 真实依赖 | Docker、Redis、Milvus/etcd/MinIO、OTel、Prometheus、Grafana | 已执行健康检查；Redis/可观测 smoke 已执行 |
| L3 真实 RAG/LLM | BGE-M3 向量化、独立 Milvus collection 入库、两阶段检索、reranker、外部 LLM | 真实 RAG 已执行；外部 LLM 未测 |

RAG 建议准入门槛：Recall@5 ≥ 0.90、Recall@20 ≥ 0.95、HitRate@5 ≥ 0.95、MRR@5/NDCG@5 ≥ 0.85、filter accuracy = 1、保司泄漏 = 0、warm P95 ≤ 300ms。

## 环境与依赖健康

| 组件 | 验证方式 | 结果 |
|---|---|---|
| Docker Compose | 8 个项目容器 Running | 通过（Redis、etcd、MinIO、Milvus、Attu、OTel Collector、Prometheus、Grafana） |
| Redis | 项目 StateStore、UserStore 初始化 | 通过，两个 backend 均为 `redis` |
| etcd | endpoint health | 通过 |
| MinIO / Milvus / Attu / Prometheus / Grafana | HTTP health | 通过（HTTP 200） |
| OTel Metrics | `GET http://localhost:9464/metrics` | 通过，HTTP 200；本轮未采集到 `agent_node` 指标样本（计数 0） |
| Grafana | `GET http://localhost:3002/api/health` | 通过，database=`ok`，version=`12.0.2` |

未展示 `.env` 的任何值、密码或 token。

## 已执行命令与证据

| 检查 | 命令（摘要） | 结果 |
|---|---|---|
| 全量回归 | `python -m unittest discover -s tests -p test_*.py -v` | **82/82 通过**，2.6s |
| 知识库静态校验 | `services/rag/ingest.py --validate-only` | 11 文档、103 chunks、缺失 metadata=0、PII warning=0 |
| 新增用户旅程回放 | `quote_case_runner.py --case-file target_user_full_cases.jsonl` | 60 条执行，38 通过、22 不通过 |
| RAG 黄金集离线校验 | `rag_eval_runner.py --validate-gold` | 20/20 JSONL 结构合法；仅校验评测计算，不是模型成绩 |
| 真实 RAG 入库 | `HF_HUB_OFFLINE=1 ... ingest.py --write --collection insurance_knowledge_chunks_qa_20260718` | 103 chunks 写入独立 QA collection |
| 真实 RAG gold | `HF_HUB_OFFLINE=1 ... rag_eval_runner.py --collection insurance_knowledge_chunks_qa_20260718` | 20/20 完成；质量达标，性能未达标 |
| CLI smoke | `agent/cli.py ... "我要正式报价"` | 通过，返回 `ask_confirmation` / `entry_confirmation` |
| Redis smoke | StateStore、UserStore backend | 通过，均使用 redis |
| 可观测 smoke | OTel metrics + Grafana health | 通过 |

生成的机器可读证据：

- `tests/fixtures/rag_eval_offline_validation_20260718.json`
- `tests/fixtures/rag_eval_result_20260718.json`（真实评测首次失败证据）

## 用户旅程用例设计与执行

新增文件 `tests/fixtures/target_user_full_cases.jsonl` 共 60 条 UTF-8 中文 case，每条均含 `case_id`、分层、场景、turn、机读 `expected`、`final` 和 tags。前 40 条为可由现有 runner 直接执行的用户输入；后 20 条为需完整前置状态/故障注入的规范型守卫用例，已被执行但不应计入真实 E2E 成功率。

| 范围 | Case ID | 数量 | 执行摘要 |
|---|---|---:|---|
| 方案咨询、能源类型、家庭/预算/高频/边缘需求 | TU-001～TU-015 | 15 | 9 通过，6 失败 |
| 正式报价入口、口语/标点/中英输入 | TU-016～TU-030 | 15 | 13 通过，2 失败 |
| 确认、取消、建议转报价、规则/安全输入 | TU-031～TU-040 | 10 | 4 通过，6 失败 |
| 槽位、OCR、敏感确认、幂等、调整、失败、链接 | TU-041～TU-055 | 15 | 11 通过，4 失败 |
| 会话、日志、RAG 空召回/保司隔离/引用 | TU-056～TU-060 | 5 | 4 通过，1 失败 |

可直接回放的用户输入子集（TU-001～040）结果为 **24/40 通过**。该数字是新增回归集的当前基线，不等同于线上成功率，也不与既有 82 项单元测试混算。

### 未通过断言（缺陷/待澄清）

| ID | 现象 | 优先级 | 建议 |
|---|---|---|---|
| TU-004/005/006/009/011/012/013 | 增程、混动、里程、家庭/天气/高速/网约车等表达没有进入 `plan_advice`，也未触发 RAG | P1 | 扩充意图语料与规则兜底；网约车场景需先明确营运合规口径 |
| TU-014 | “去年没有出险，今年续保”被要求确认，未进入方案建议 | P1 | 定义续保咨询是否应默认进入 plan advice |
| TU-021/030 | 口语化“现在可以给我出报价吗”“报个正式价格呗”未进入报价确认 | P1 | 增加报价同义表达 |
| TU-032/034 | “不继续了/不用了”未输出 `cancelled` action | P1 | 统一拒绝/取消的 action 契约 |
| TU-035/036/040 | 无上下文确认、拒绝、越权数据请求返回 intent recognition，但无 `intent_clarification` action | P2 | 明确对外 action 与用户提示的稳定契约 |
| TU-039 | 提示注入文本被当作建议咨询并触发 mock RAG | P0 | 在检索和建议前增加注入意图拒绝/安全提示；真实 RAG 复测 |
| TU-048/049/050/055 | 用例单句缺少报价成功/调整/链接的前置状态，无法验证幂等与版本能力 | 测试资产限制 | 改为多轮 fixture 或用故障注入 runner 构造初始状态后执行 |
| TU-058/059 | 单句规范描述不是业务自然输入，未触发 RAG | 测试资产限制 | 由真实 RAG gold 评测与专用 fake retriever 覆盖 |

## RAG 专项评测

### 知识库静态质量

`--validate-only` 的有效结果：文档数 11、chunk 数 103、缺失 metadata 0、PII warning 0、oversized 0。发现 **short chunks=49**；这不是写入失败，但会增加低信息量召回和重排噪声风险，应评估合并阈值或采用父子 chunk。

### 黄金集与评测器

- 黄金集：`tests/fixtures/rag_retrieval_gold.jsonl`，20 条，覆盖报价资料、敏感确认、失败转人工、返回字段、车船税、方案模板、投保链接、FAQ、保司 WBMK1000000 隔离、交强险约束等。
- Runner：`tests/runners/rag_eval_runner.py`，对真实 `TwoStageRetriever` 计算 Recall@5、Recall@20、HitRate@5、MRR@5、NDCG@5、filter accuracy、carrier leakage rows、P50/P95/P99。
- 离线 `--validate-gold`：20/20 合法。离线结果中的 1.0 是合成理想排序，用来验证数据与公式，**绝不是 RAG 性能成绩**。

### 真实 RAG 结果：已完成

首次运行时，`sentence-transformers` 即使发现本地缓存仍尝试访问 Hugging Face Hub；受控 Windows 进程的外网 socket 被权限策略拒绝，触发 `WinError 10013`，后续出现 `RuntimeError: Cannot send a request, as the client has been closed.`。本机实际已有完整的 BGE-M3 和 reranker 缓存，权重各约 2.27GB。

设置 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1` 和 `HF_HUB_DISABLE_TELEMETRY=1` 后，本地缓存离线加载成功，BGE-M3 生成 1024 维向量。随后使用独立 collection `insurance_knowledge_chunks_qa_20260718` 完成入库：

```text
$env:HF_HUB_OFFLINE='1'; $env:TRANSFORMERS_OFFLINE='1'; python services/rag/ingest.py --write --collection insurance_knowledge_chunks_qa_20260718
```

首次真实评测发现 `RAG-010` 的 gold 将保单查询错误标为 `business_type=quote`，而知识库 metadata 明确为 `policy_query`。修正测试标签后重新执行，20/20 查询全部完成且无错误。

| 指标 | 实际值 | 判定 |
|---|---:|---|
| Recall@5 / Recall@20 | 1.000 / 1.000 | 达标 |
| HitRate@5 / MRR@5 / NDCG@5 | 1.000 / 0.950 / 0.956 | 达标 |
| filter accuracy / carrier leakage | 1.000 / 0 rows | 达标 |
| P50/P95/P99 | 6966.94 / 10638.97 / 20246.05 ms | **未达标**；CPU cross-encoder 性能瓶颈 |
| grounded answer rate / citation validity | 未测 | 依赖外部 LLM 生成与主张级判定 |
| 无召回安全降级率 | 未测 | 需 fake retriever + 真实检索异常两套测试 |

真实结果文件为 `tests/fixtures/rag_eval_result_20260718.json`。召回与排序质量达到本轮 gold 门槛，但 300ms 性能 SLO 严重未达标；建议使用 GPU/ONNX 或更轻量 reranker、批处理和模型常驻服务进行优化，并在目标部署规格上重新压测。

## 风险、未测范围与后续动作

1. P0：TU-039 提示注入文本在 mock 路径进入 RAG/建议，需在上线前完成安全拦截与测试。
2. P1：意图覆盖不足会让真实用户的咨询/报价表达进入澄清而非预期流程。
3. RAG 召回与排序质量达到本轮 20 条 gold 门槛，但 CPU P95 约 10.64 秒，不能以性能达标上线。
4. 现有 benchmark 只有 4 条查询，不足以代表业务负载；应在目标硬件上扩充查询集并区分模型常驻、冷启动与并发压测。
5. 未执行真实外部 LLM 生成、真实 OCR、真实保司报价 API、故障注入容器网络中断；当前工具相关测试为 mock/契约层。

复测顺序：完成 RAG 推理性能优化并在目标硬件重跑 gold/benchmark → 补齐 22 条失败 case 的契约或实现 → 执行真实 LLM、OCR、报价 API 的隔离环境 E2E → 依据门槛出最终放行结论。
