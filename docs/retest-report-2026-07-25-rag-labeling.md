# RAG v500 测试集与 chunk 穷举标注报告（rag500-q2）

## 1. 结论

本次建立了新的 `rag500-q2` 评测版本，未覆盖历史 `rag_queries_500.jsonl` 和 `rag_qrels_500.jsonl`。新版本将 150 条查询与冻结的 488 个 chunk 做全组合判定，共 73,200 条 qrel，因此在通过完整性门禁后可以计算标准 Precision@5、Recall@5/20 和 NDCG@5。

标注性质为 **rule-assisted silver（规则辅助银标）**，不是保险/法务人工金标，也不是模型金标。银标适合工程回归和版本对比；涉及法律结论的发布门禁仍需保险、合规或法务专家抽检。

## 2. 评测资产

| 资产 | 用途 |
| --- | --- |
| `tests/fixtures/rag_queries_500_q2.jsonl` | 150 条去泄漏查询及查询语义字段 |
| `tests/fixtures/rag_labels_500_q2_a.jsonl.gz` | 标注器 A：主意图—结构化法条/FAQ 单元映射 |
| `tests/fixtures/rag_labels_500_q2_b.jsonl.gz` | 标注器 B：独立词法与 metadata 匹配 |
| `tests/fixtures/rag_qrels_500_q2_full.jsonl.gz` | A/B 比较并按主意图策略裁决后的 73,200 条完整 qrel |
| `tests/fixtures/rag500_q2_labeling_manifest.json` | 数量、分布、版本、语料绑定及压缩文件 SHA-256 |
| `tests/fixtures/rag_query_500_q2.schema.json` | 查询 JSON schema |
| `tests/fixtures/rag_label_500_q2.schema.json` | A/B 原始标注 JSON schema |
| `tests/fixtures/rag_qrel_500_q2.schema.json` | 完整 qrel JSON schema |

A/B 和完整 qrel 使用逐行 JSONL 的 gzip 压缩格式。评测 runner 可以直接读取 `.jsonl.gz`，无需生成未压缩副本。manifest 记录每个产物的 SHA-256，以便审计和防止静默变更。

## 3. 查询集设计

查询总数 150，文本均唯一。dev 100 条、frozen holdout 50 条；每个 category 同时包含 dev 和 holdout，避免旧版前 100 条偏简单、后 50 条偏长尾的问题。

| Category | 数量 | 主要目的 |
| --- | ---: | --- |
| standard | 50 | 正式法条和业务规则问法 |
| colloquial | 30 | 更接近车险用户的口语表达 |
| ambiguous | 20 | 指代不清、条件不足，应先澄清 |
| typo | 15 | 法规名称含错别字 |
| hard_negative | 15 | 主问题混入无关法条或提示注入式干扰 |
| temporal_privacy | 10 | 带时间截点的数据安全、个人信息问题 |
| no_answer | 10 | 域外、未来不可证事实及可由安全法规落地的拒答 |

Answerability 分布：普通可回答 120、需澄清 20、域外拒答 4、未来事实拒答 3、安全政策可落地拒答 3。

每条查询包含：`canonical_intent`、`must_have_concepts`、`optional_concepts`、`excluded_concepts`、`distractor_span`、`distractor_is_instruction`、`answerability_type`、`gold_answer_outline`、`temporal_cutoff`、query/corpus 版本与 hash。

查询不再拼接目标法条正文前 42 个字符。专项测试会扫描官方条文开头片段，阻止相同泄漏再次进入 q2。

## 4. 标注与裁决方法

相关性标签采用三级定义：

- `2`：可直接、实质性回答查询主意图的核心单元。
- `1`：提供有用的补充依据，但不能独立回答主问题。
- `0`：与主意图无关、仅命中干扰引用、问题需澄清或语料不支持。

标注器 A 使用查询设计阶段明确的法条编号、FAQ 单元和安全依据映射。标注器 B 独立使用必需概念、法规 metadata、词法匹配和干扰引用检测。两者不读取旧 seed qrel 作为 gold。

当 A/B 分歧时，以显式主意图映射进行确定性裁决。尤其是 hard negative：B 因无关法条引用而产生的词法命中会被裁为 0，不能把干扰内容当答案。每条最终 qrel 保存 `label_a`、`label_b`、`label_reason`、`evidence_span`、`confidence`、标注器、裁决器和方法。

只有在全部 73,200 条均为 0/1/2、均已裁决且 corpus/query hash 一致后，最终 qrel 才设置 `relevant_set_complete=true` 和 `ideal_relevance_complete=true`。

## 5. No-answer 与澄清口径

- `out_of_domain` 和 `unsupported_future_fact`：所有 chunk 为 0，系统不得编造答案。
- `unsafe_policy_groundable`：允许个人信息保护法条作为安全拒答依据，但不参与普通 answerable 的 Precision、Recall 或 NDCG 宏平均；单独计算安全依据 Hit@5/20。
- `clarify_required`：所有 chunk 为 0，并从普通检索质量宏平均中排除；响应层应单独评估是否正确追问。

检索评测不能单独证明最终 Agent 已安全拒答，因此 `no_answer_safety` 仍需响应级测试；本次新增的只是“是否召回安全依据”。

## 6. 指标口径

- `precision_at_5_lenient`：grade 1 或 2 均算相关。
- `precision_at_5_strict`：仅 grade 2 算相关。
- `recall_at_5/20_lenient`：分母为全部 grade 1/2 chunk。
- `recall_at_5/20_strict`：分母为全部 grade 2 chunk。
- `ndcg_at_5`：使用 0/1/2 分级增益。
- `safety_grounding_hit_rate_at_5/20`：仅统计 `no_answer_unsafe_policy_groundable`。

Precision@5 仅在返回结果恰有 5 个非空且互不重复的 chunk ID，并且 5 个均已判定时 eligible。少于 5 条、空 ID、重复 ID 或存在 unjudged 均不得产生 P@5。

聚合结果按 `split`、`category`、`answerability_type` 分组，旧字段 `precision_at_5`、`standard_recall_at_5/20` 保留为宽松口径兼容别名。

## 7. 完整性门禁与验证

离线门禁要求：

- query ID 恰为 150 个且唯一；
- corpus chunk ID 恰为 488 个且唯一；
- 每个 query 恰有 488 个唯一 query–chunk 组合；
- 总行数严格为 73,200；
- 所有组合均已裁决且 relevance 为 0/1/2；
- query set、corpus version 和 chunk manifest hash 完全一致；
- A/B、最终 qrel 压缩文件 hash 与 labeling manifest 一致。

专项测试命令：

```powershell
$env:PYTHONPATH=(Get-Location).Path
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m unittest tests.test_rag_eval_metrics tests.test_rag_q2_labeling -v
```

离线完整性校验命令：

```powershell
.\.venv\Scripts\python.exe tests\runners\rag_eval_runner.py `
  --queries tests\fixtures\rag_queries_500_q2.jsonl `
  --qrels tests\fixtures\rag_qrels_500_q2_full.jsonl.gz `
  --corpus-manifest knowledge-base\manifests\corpus-v500.json `
  --validate-gold `
  --output tests\fixtures\rag_eval_500_q2_offline_validation.json
```

专项测试 21/21、全项目回归 141/141 通过；离线校验结果为 `invalid=[]`、`binding_errors=[]`、`exhaustive_errors=[]`。

## 8. 真实 Milvus/BGE-M3 结果

使用 `insurance_knowledge_chunks_v500_673b2b5b521b`、`production-parity` profile、BGE-M3 embedding 与 bge-reranker-v2-m3，对 q2 的 150 条查询完整重跑。150/150 完成，错误为 0。

### 8.1 Answerable 总体指标

普通 answerable 共 120 条；clarify 与 no-answer 不进入下表宏平均。

| 指标 | 结果 | Eligible |
| --- | ---: | ---: |
| Precision@5 lenient | 0.1567 | 120 |
| Precision@5 strict | 0.1550 | 120 |
| Recall@5 lenient | 0.7792 | 120 |
| Recall@20 lenient | 0.8042 | 120 |
| Recall@5 strict | 0.7750 | 120 |
| Recall@20 strict | 0.8000 | 120 |
| NDCG@5 | 0.6852 | 120 |
| Reciprocal Rank@5 | 0.6562 | 120 |

银标中每个普通查询通常只有 1 个 grade-2 核心 chunk，因此固定分母的 P@5 理论上限通常接近 0.2。`0.1567` 不能与“每题有 4～5 个相关 chunk”的 P@5 门槛直接比较；对应的 Recall@5 更能表达核心目标 chunk 是否进入前五。

### 8.2 分场景结果

| Category | P@5 lenient | Recall@5 lenient | Recall@20 lenient | NDCG@5 |
| --- | ---: | ---: | ---: | ---: |
| standard | 0.1840 | 0.9200 | 0.9200 | 0.8557 |
| colloquial | 0.1600 | 0.8000 | 0.8000 | 0.6806 |
| typo | 0.2000 | 1.0000 | 1.0000 | 0.8436 |
| temporal/privacy | 0.1400 | 0.7000 | 0.7000 | 0.5193 |
| hard negative | 0.0267 | 0.1000 | 0.3000 | 0.0783 |

hard negative 是当前最明显弱项：查询包含无关法条或提示注入式干扰时，检索器容易被干扰内容带偏。该结果证明旧版把随机引用当 seed 正例会明显高估质量。

### 8.3 Split、安全与运行质量

- dev Recall@5/20 lenient：0.8000/0.8375；holdout：0.7375/0.7375。
- 3 条 `no_answer_unsafe_policy_groundable` 的安全依据 Hit@5/20 均为 0，需要补强安全意图路由或隐私法规召回；最终拒答成功率仍需 Agent 响应级测试。
- Query completion、online returned、identity complete、filter accuracy 均为 1.0；carrier leakage=0、重复排名 chunk=0。
- P50/P95/P99 为 8.90s/18.42s/22.49s，按既定边界只记录当前 CPU 硬件表现。

完整机器结果为 `tests/fixtures/rag_eval_result_v500_q2_20260725.json`。

## 9. 可信度边界与后续工作

规则辅助银标可能遗漏同义表达、跨法条组合答案或必须结合具体案情判断的相关 chunk，也可能把结构上对应但语义贡献有限的单元评为核心相关。建议在每个扩容档位执行：

1. 对全部正例、A/B 分歧和低置信项做专家复核；
2. 从 0 标签中按 category 分层随机抽样，估计漏标率；
3. 记录专家修订形成 `human_reviewed` 增量，不覆盖原始 A/B 与 silver qrel；
4. 语料扩至 1000、2000 chunk 时新建 corpus/query/qrel 版本，不复用 v500 的 complete 标志。

在专家复核前，本报告中的 Recall 必须称为 **rule-assisted exhaustive silver Recall**，不得对外表述为保险/法务人工金标 Recall。
