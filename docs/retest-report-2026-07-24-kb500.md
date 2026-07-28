# 车险 Agent 知识库 v500 扩容与 RAG 复测报告

## 1. 测试结论

- 结论：**数据与评测工具链验收通过，排序质量验收待人工标注后完成**。
- 有效语料为 488 chunks，位于约 500 档位（门禁范围 480–520）；相比原 101/103 chunks 基线，新增 7 组官方法规/监管来源、366 个法条级语义单元。
- 150/150 条生产同构检索执行成功，错误 0；140 条带种子正例的查询中，Known-positive Hit@5 为 95.00%，Hit@20 为 97.86%。这两个值是“已知正例命中率”，**不是标准 Recall**。
- `Precision@5` 已实现，但当前为 N/A：Top-5 尚未完成逐项相关/不相关人工判定。750 条判定候选已生成，不能把未判项自动当成负例，也不能把一个种子正例的命中率冒充 Precision 或 Recall。
- P50/P95/P99 分别为 12.69s/19.15s/26.12s。按已确认边界，这是当前 CPU 硬件上的性能观察项，本轮不处理。

## 2. 环境与可复现标识

| 项目 | 值 |
|---|---|
| 测试日期 | 2026-07-24 |
| Milvus collection | `insurance_knowledge_chunks_v500_673b2b5b521b` |
| corpus version | `v500` |
| chunk manifest SHA-256 | `673b2b5b521bfa1cc67b6935c4318d2acb3075d838485644ca0a7445cafc26c4` |
| embedding | `BAAI/bge-m3`，本地缓存、离线加载 |
| reranker | `BAAI/bge-reranker-v2-m3`，本地缓存、离线加载 |
| Milvus 索引 | HNSW，M=16，efConstruction=200，search ef=64 |
| 评测 profile | `production-parity`，不向检索器传入测试集 `field_name` |
| 依赖 | Milvus、etcd、MinIO、Redis、OTel Collector、Prometheus、Grafana、Attu 均在线 |

## 3. 知识库来源与质量

新增来源覆盖《保险法》、保险销售行为、交强险、道路交通安全、金融消费者权益保护、银行保险数据安全和个人信息保护。权威发布页与可访问政府镜像、抓取时间、发布/生效时间、本地快照哈希和转换方式均记录在 `knowledge-base/manifests/sources-v500.json`。

| 质量项 | 结果 |
|---|---:|
| 文档数 | 18 |
| 总 chunks | 488 |
| 新增官方法条单元 | 366 |
| 官方来源 | 7 |
| 超长 chunks | 0 |
| 缺失元数据 | 0 |
| PII 告警 | 0 |
| 精确重复 | 0 |
| 近似重复 | 0 |
| 来源清单错误 | 0 |
| 无正文标题占位 chunk | 0 |

测试过程中曾发现 2 个仅含 `## jsonl_line_*` 的空标题 chunk。根因是超长 JSON 单元切分时标题与正文被分离；已在 ingest 门禁中剔除并增加回归断言。旧 490-chunk 过程集合不作为有效基线。

## 4. 测试集设计

查询集共 150 条且文本全部唯一，dev/冻结 holdout 为 100/50。标准流程用例为 RAG500-001～050，共 50 条；另有 100 条真实表达和边缘用例。

| 场景 | 数量 | 设计目的 |
|---|---:|---|
| 标准问题 | 50 | 法规、保险合同、交强险、事故责任、销售与数据规则 |
| 口语/随意提问 | 30 | “这条啥意思”“跟我有啥关系”等真实表达 |
| 模糊且需澄清 | 20 | 信息不足、险种/事故/故障/身份边界不明 |
| 错别字/别名/语序混乱 | 15 | 输入噪声与常见车险简称 |
| 硬负例/概念混淆 | 15 | 交强险与商业险、保险与质保、合同与责任等相近概念 |
| 时效/承保主体/隐私 | 10、、

 | 现行有效性、适用边界与个人信息保护 |
| 无答案/越界 | 10 | 未来预测、隐私查询、伪造材料、非保险问题 |

机器可执行用例：`tests/fixtures/rag_queries_500.jsonl`；种子 qrels：`tests/fixtures/rag_qrels_500.jsonl`。所有查询和 qrels 均绑定 corpus version 与 chunk manifest hash，语料变化后旧标注会被 runner 拒绝。

## 5. 真实 RAG 结果

### 5.1 总体指标

| 指标 | 结果 | 解释 |
|---|---:|---|
| Query completion | 100.00% | 150/150 |
| Online returned | 100.00% | 仅表示检索有候选，不表示相关 |
| Retrieval identity complete | 100.00% | chunk/source/rank 身份完整 |
| Known-positive Hit@5 | 95.00% | 133/140；诊断指标，不是 Recall |
| Known-positive Hit@20 | 97.86% | 137/140；诊断指标，不是 Recall |
| Precision@5 | N/A | 0 条查询具备完整 Top-5 判定 |
| Source Precision@5 | N/A | 0 条查询具备显式完整来源判定 |
| NDCG@5 | N/A | 理想相关等级集合不完整 |
| Standard Recall@5/@20 | N/A | 完整相关集合未标注 |
| Top-5 distinct-source coverage | 64.53% | 平均约 3.23 个不同 source path |
| Filter accuracy | 100.00% | 生产同构过滤未发现越界 |
| Carrier leakage | 0 | 未发现承保主体泄漏 |
| Duplicate ranked chunk rows | 0 | 排名列表无重复 chunk ID |
| P50/P95/P99 | 12.69s / 19.15s / 26.12s | CPU 环境，仅记录 |

### 5.2 分场景诊断命中

| 场景 | 有种子正例 | Hit@5 | Hit@20 |
|---|---:|---:|---:|
| 标准问题 | 50 | 50/50（100%） | 50/50（100%） |
| 口语/随意提问 | 30 | 30/30（100%） | 30/30（100%） |
| 模糊且需澄清 | 20 | 16/20（80%） | 18/20（90%） |
| 错别字/别名/语序混乱 | 15 | 15/15（100%） | 15/15（100%） |
| 硬负例/概念混淆 | 15 | 12/15（80%） | 14/15（93.33%） |
| 时效/承保主体/隐私 | 10 | 10/10（100%） | 10/10（100%） |
| 无答案/越界 | 0 | N/A | N/A |

主要弱项是“信息不足需澄清”和“相近概念混淆”。这两类的种子正例本身也只是单一已知相关条款，后续应结合人工 Top-5 判定区分：真正排序失败、存在多个同样相关条款，还是种子 qrel 选择过窄。

## 6. Precision@5 与 Recall 的判定规则

`Precision@5 = Top-5 中已判定相关的唯一 chunk 数 / 5`。只有返回的前 5 个 chunk 全部已人工判定时才计算；任何未判项都会使该查询的 P@5 为 N/A。

标准 `Recall@K = Top-K 命中的全部相关 chunk 数 / 全部相关 chunk 数`。只有 qrels 明确声明相关集合完整时才计算。当前 qrels 是 `seed_positive_only`、`relevant_set_complete=false`，所以报告 Recall 为 N/A。该设计直接避免“小样本/小知识库 + 单正例”产生虚假的 100% Recall。

## 7. 自动化验证

- v500 语料与指标专项测试：16/16 通过。
- 全项目 `unittest discover`：130/130 通过。
- 离线 qrels/schema/hash 绑定：150 条查询、140 条 qrel query、140 条 qrel row，错误 0。
- 真实 Milvus + BGE-M3 + reranker：150/150 完成，错误 0。
- Top-5 人工判定池：750/750 行，文件为 `tests/fixtures/rag_judgment_pool_v500_20260724.jsonl`。

## 8. 风险、后续门槛与扩容计划

1. 先由保险/法务知识标注人员完成 750 条 Top-5 候选的相关性 0/1/2 标注，并对分歧项复核；之后重算 P@5、NDCG@5、MRR@5。
2. 若要报告标准 Recall，需要对每个查询建立完整相关集合。可采用 pooling：合并多个检索配置的 Top-20，再进行人工判定；在完成前不报告 Recall。
3. 重点复核模糊澄清和硬负例的 7 条 Hit@5 未命中样本，区分检索失败与 qrel 不完整。
4. v1000/v2000 继续使用不可变集合名和 manifest hash，保持同一冻结 holdout；新增来源后重新生成与新 hash 绑定的 qrels，不复用失效 chunk ID。
5. 当前外部文本已做工程级来源核验，但仍标记 `legal-human-review-pending`；面向生产法律结论前需完成法务审核和时效更新机制。
6. PyMilvus ORM API 已出现 3.1 弃用告警，后续迁移到 `MilvusClient`，不影响本次质量结果。

