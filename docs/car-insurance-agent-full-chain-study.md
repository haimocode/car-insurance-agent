# 车险智能 Agent 全链路学习手册

本手册用于完整记忆和复盘车险智能 Agent 的端到端链路。[车险智能 Agent 面试问答准备](car-insurance-agent-interview-qa.md) 负责面试速答，本手册负责逐节点学习、状态变化、上下文边界、LLM 输入输出、工具调用和异常降级。

## 0. 阅读方式、生产口径与全局地图

### 0.1 阅读方式

- 面试快速表达先读问答文件；需要解释“一个用户输入从哪里进、状态怎么变、为什么不误触发工具”时读本手册。
- 本手册按模块递进补充。当前完整展开咨询链路 A1/A2/A3，即从用户 Query 到带引用咨询回答；报价全链路、RAG 知识库构建会由用户继续补充。
- 每个模块都按统一模板描述：目标边界、链路图、节点职责、Schema、State 变化、上下文、LLM、Tool/MCP、异常降级、Trace、案例、速答、追问、易错点、口诀和 handoff。

### 0.2 生产口径

本手册描述 Agent v2 的目标生产口径。2026-08-22 仓库已完成代码级完全替换和单元验证，但新的 BM25 JSONL、Milvus v2 collection、真实 ClaimEntailment/HumanReview adapter 及线上集成评测仍需在部署环境完成；在这些发布门禁通过前，不把目标设计或旧版本指标表述为 v2 已上线结果。仓库中的本地 adapter、测试替身和历史记录只用于解释实现与演进边界。

### 0.3 模块状态

| 模块 | 状态 | 本次边界 |
|---|---|---|
| A1 用户 Query 到 RAG 检索入口 | 已完整编写 | 产出 `RetrievalRequest`，在调用 Retriever 之前停止 |
| A2 Dense/BM25、RRF、Reranker 与 Evidence Verification | 已完整编写 | 执行混合检索、受控重检、证据验证和充分性判断 |
| A3 Grounded Generation、引用校验与最终响应 | 已完整编写 | 执行 Prompt 拼装、Grounded Generation、输出门禁和人审路由 |
| B 报价全链路 | 待后续补充 | 只登记目录和边界 |
| C RAG 知识库构建发布 | 待后续补充 | 只登记目录和边界 |

### 0.4 全局地图

```text
用户 Query
-> A1 咨询入口治理与 RetrievalRequest 构造
-> A2 混合召回、融合、重排与 Evidence Verification
-> A3 Grounded Generation、引用校验、输出与持久化

用户明确进入正式报价
-> B1 咨询转报价与资料收集
-> B2 敏感确认、Precheck 与正式报价
-> B3 QuoteSnapshot、调保、重报价与恢复
-> B4 最终方案确认与投保链接

离线知识生产
-> C1 数据源接入与解析
-> C2 清洗、结构恢复、切片和 Metadata
-> C3 Embedding、BM25 索引与版本发布
-> C4 质量门禁、灰度、回滚与观测
```

### 0.5 统一术语与契约注册表

#### InvocationEnvelope

`InvocationEnvelope` 是一次用户输入进入 Agent 的最外层可信信封。

```json
{
  "request_id": "req-20260821-0001",
  "tenant_id": "tenant_demo",
  "subject_key": "subject_demo_001",
  "session_id": "sess_demo_001",
  "user_id": "user_demo_001",
  "auth_context": {
    "scopes": ["consultation:read"],
    "assurance_level": "normal",
    "channel": "web"
  },
  "user_query": "我是新能源车，上海通勤，每天约40公里，预算5000左右，希望保障全面一点，先给我推荐，不要直接报价。",
  "received_at": "2026-08-21T15:30:00+08:00"
}
```

关键原则：

- `tenant_id`、`subject_key`、`vehicle_ref` 只能来自认证网关、会话服务、主数据服务或已授权绑定关系，不能由用户 query、LLM 或前端自由参数生成。
- `user_query` 原文只保存在受控 invocation state，普通 Trace、公共 RAG 日志和通用评测样本只保存 hash、引用或脱敏摘要。
- 系统 Prompt 模板在发布、启动或配置中心加载，模板版本和 hash 进入 Trace；不能每次请求现场读取 Markdown 文件。

#### RetrievalRequest

`RetrievalRequest` 是 A1 的最终产物，也是 A2 的输入。

```json
{
  "request_id": "req-20260821-0001",
  "original_query_ref": "state://invocation/original_query",
  "original_query_hash": "sha256:...",
  "intent": {
    "name": "plan_advice",
    "source": "rule",
    "confidence": 0.93,
    "reason_code": "consultation_predicate_without_trade_predicate"
  },
  "semantic_query": "新能源城市通勤车险保障配置 预算约5000元",
  "lexical_query": "新能源车险 上海 通勤 40公里 预算5000 保障全面",
  "filters": {
    "business_type": "quote",
    "carrier": null,
    "energy_type": "new_energy",
    "area_code": "310100",
    "knowledge_types": ["product_requirement", "faq"],
    "effective_at": "2026-08-21",
    "corpus_version": "v500"
  },
  "rewrite": {
    "source": "deterministic",
    "strategy_id": "plan_advice_query",
    "strategy_version": "2.1.0",
    "synonym_version": "1.3.0",
    "calibrated_score": 0.91,
    "validation_result": "passed",
    "reason_code": "intent_specific_expansion"
  },
  "security": {
    "pii_scan": "passed",
    "injection_scan": "passed",
    "dlp_policy_version": "2026-08-21"
  },
  "trace_refs": {
    "decision_context_span": "span_decision_ctx",
    "intent_span": "span_intent",
    "rewrite_span": "span_rewrite"
  }
}
```

后续模块契约登记：

| 契约 | Owner | 状态 |
|---|---|---|
| `VerifiedEvidenceBundle` | A2 | 已定义 |
| `ConsultationResult` | A3 | 已定义 |
| `QuoteCommand` | B | 待后续补充 |
| `QuoteSnapshot` | B | 待后续补充 |
| `KnowledgeReleaseManifest` | C | 待后续补充 |

#### VerifiedEvidenceBundle

`VerifiedEvidenceBundle` 是 A2 的最终产物，也是 A3 的输入。它只包含通过验证、可引用、可用于生成的证据身份和必要正文片段；原始 chunk 全文不进入普通 Trace。

```json
{
  "request_id": "req-20260821-0001",
  "plan": {
    "query_shape": "colloquial_multi",
    "relevance_profile": "coverage_and_carrier_rules",
    "dense_k": 60,
    "bm25_k": 60,
    "fusion_top_k": 40,
    "rerank_input_k": 30,
    "final_top_n": 5,
    "max_subqueries": 3,
    "max_attempts": 2,
    "deadline_ms": 1800,
    "plan_version": "rag-plan-2026-08-21"
  },
  "status": "passed",
  "attempts": 1,
  "evidence": [
    {
      "evidence_id": "ev_001",
      "subquery_id": "sq_001",
      "anchor_ref": "corpus:v500#chunk_abc#span_01",
      "context_refs": ["corpus:v500#chunk_abd#span_02"],
      "source_path": "kb/carrier_a/ev_terms_2026.md",
      "chunk_id": "chunk_abc",
      "exact_spans": ["第三者责任险额度选择应结合车辆使用场景、城市风险和赔偿能力。"],
      "text": "第三者责任险额度选择应结合车辆使用场景、城市风险和赔偿能力。",
      "metadata": {
        "carrier": "A",
        "knowledge_type": "product_requirement",
        "effective_at": "2026-08-21"
      }
    },
    {
      "evidence_id": "ev_002",
      "subquery_id": "sq_002",
      "anchor_ref": "corpus:v500#chunk_xyz#span_01",
      "context_refs": [],
      "source_path": "kb/carrier_a/ev_underwriting_2026.md",
      "chunk_id": "chunk_xyz",
      "exact_spans": ["A保司新能源车型的承保限制需结合车辆信息、适用条款及核保结果确认。"],
      "text": "A保司新能源车型的承保限制需结合车辆信息、适用条款及核保结果确认。",
      "metadata": {
        "carrier": "A",
        "knowledge_type": "carrier_rule",
        "effective_at": "2026-08-21"
      }
    }
  ],
  "sufficiency": {
    "result": "passed",
    "accepted_count": 2,
    "required_groups": ["coverage_amount", "carrier_restriction"],
    "covered_groups": ["coverage_amount", "carrier_restriction"],
    "missing_groups": [],
    "retry_reason": null
  },
  "trace_refs": {
    "retrieval_span": "span_rag_retrieval",
    "verification_span": "span_evidence_verify"
  }
}
```

#### ConsultationResult

`ConsultationResult` 是 A3 的输出。允许的终态为 `answered | clarify | no_evidence | retrieval_unavailable | pending_human_review | safe_fallback`，调用方据此选择展示、补充提问、稍后重试或人工接管，不能把不同失败原因都压成“无答案”。

```json
{
  "request_id": "req-20260821-0001",
  "status": "answered",
  "answer": "针对上海新能源车城市通勤场景，三者险额度是否选择300万元，需要结合预算、城市责任风险和赔偿能力判断；A保司对新能源车型的限制应以其有效条款、车辆信息和核保结果为准。",
  "citations": [
    {"evidence_id": "ev_001", "source_path": "kb/carrier_a/ev_terms_2026.md", "chunk_id": "chunk_abc"},
    {"evidence_id": "ev_002", "source_path": "kb/carrier_a/ev_underwriting_2026.md", "chunk_id": "chunk_xyz"}
  ],
  "risk": {
    "level": "low",
    "route": "auto_release",
    "reason_codes": []
  },
  "safety": {
    "citation_closure": "passed",
    "pii_echo": "passed",
    "absolute_claim": "passed",
    "entailment": "passed"
  },
  "boundary_message": "以上为咨询建议，正式价格、承保范围和生效条件以保司核保与保单条款为准。"
}
```

### 0.6 横切能力索引

| 能力 | 权威说明位置 |
|---|---|
| Safety 与 Answerability | A1.3、A1.9 |
| Memory 与 UserProfile | A1.3、A1.6、问答第二部分 |
| Skill | A1.3、A1.6、问答第九部分 |
| PII/DLP | A1.6、A1.9、问答第七部分 |
| Trace 与指标 | A1.10、问答第七部分 |
| RAG 召回与验证 | A2、问答第三/四部分 |
| Prompt 与输出门禁 | A3、问答第四/七部分 |
| 报价状态机 | B 待补充、问答第五/六部分 |

## A. 咨询全链路

### A1. 用户 Query 到 RAG 检索入口：产出 RetrievalRequest，不执行召回

#### 1. 目标和边界

A1 的目标是把一次原始用户输入变成合法、脱敏、可审计、可检索的 `RetrievalRequest`。它解决的是“能不能进入咨询检索、用什么意图和查询进入检索、带哪些可信 filter”的问题。

A1 严格停止在调用 `agent.retriever.retrieve()` 之前。它不执行 Dense/BM25 召回，不做 RRF、Reranker，不产生 EvidenceRef，不生成最终回答，也不创建任何报价、绑车或下单副作用。

输入：

- `InvocationEnvelope`
- 原始 `user_query`

输出：

- `RetrievalRequest`
- 或安全拒绝、可答性澄清、协议澄清等终止结果

#### 2. 完整链路图

```text
原始 Query
-> safety_gate
-> load_state
-> DecisionContextAssembler
-> answerability_gate
-> parse_and_fill
-> protocol/state resolver
-> 三级意图漏斗
-> 按需 Memory/Skill 门
-> QueryRewriter
-> retrieval_input_DLP
-> emit RetrievalRequest
-> RAG 入口
```

映射到现有 18 个 LangGraph 业务节点时，`DecisionContextAssembler` 是 `load_state` 后的可观测子组件；`protocol/state resolver` 和三级漏斗落在控制解析与 `classify_intent` 职责内；`Memory/Skill gate` 与 `QueryRewriter` 是咨询分支进入 `retrieve_knowledge` 前的子 span。它们记录独立 trace span、版本和 reason code，但不新增 LangGraph 节点，因此 18 节点口径不变。

#### 3. 每个节点职责

`safety_gate`：

- 只读取原始 query。
- 不读 Redis、DB、画像、摘要、RAG 或 Tool。
- 只判断入口安全：提示注入、跨主体请求、认证绕过、恶意数据读取、欺诈诱导、危险指令。
- 命中后直接 `safe_refusal`，后续所有 IO 都不发生。

`load_state`：

- 使用内部 State/Profile/主数据服务读取会话、画像和权威事实。
- 不通过 MCP 读取自身上下文；MCP 只用于外部能力，如保司、车型库、OCR、出单等。
- Redis 使用 cache-aside：命中且 revision/TTL 有效就返回；miss 才查 DB 并回填。
- 写入先落权威库并用 revision/CAS 防并发冲突，成功后刷新或失效 Redis。
- 使用 TTL jitter、singleflight、negative cache 防击穿；Redis 故障时咨询可受控回源。权威库短时不可用时，只有仍处于受控 stale window 的低风险只读画像可按 `stale-if-error` 降级，并在回答中避免把它表述成已确认事实；交易事实不可确认时一律 fail closed。
- `memory_profile_version/etag` 变化或撤回时，画像缓存和个人记忆检索缓存立即失效。

`DecisionContextAssembler`：

- 组装决策前最小上下文，而不是完整回答上下文。
- 包含系统 Prompt 模板版本、硬约束、输出契约、授权/身份上下文、QuoteStage、pending confirmation、最小确定性画像、结构化工作记忆、必要滚动摘要和 token 预算。
- 默认不加载情节 Memory 正文，也不加载 Skill 全文。
- 对每个上下文块做 PII 脱敏、注入检测、可信度标注和预算裁剪。

`answerability_gate`：

- 位于 `load_state` 后，可读取只读 Session 解释“刚才那个”“继续”等指代。
- 不修改状态、不调用 LLM/RAG/Tool、无副作用。
- 处理域外、未来保证、证据不足前置条件、歧义指代和授权材料不足。

`parse_and_fill`：

- 只抽取 slot delta、control、corrections 和 errors。
- 不覆盖 `original_query`。
- 例如抽出 `energy_type=new_energy`、`area_code=310100`、`budget=5000`，但不能把“不要直接报价”改写成“请求报价”。

`protocol/state resolver`：

- 先处理 `confirm/deny/cancel/correction`。
- 控制语义必须绑定 `pending_kind`、digest 和 stage；没有 pending 的“确认”进入澄清。
- 用户修改关键字段时重新计算 digest，旧确认立即失效。

三级意图漏斗：

- 第一层高精度规则：`业务对象 x 咨询谓词 x 交易谓词 x 否定关系`，例如“怎么买”是咨询谓词，“算多少钱/正式报价”是交易谓词，“不要报价”优先否定交易。
- 第二层状态守卫：使用 `last_intent`、`pending_action`、`pending_confirmation`、`quote_stage`、槽位完整性和最新 ToolResult 补充或否决候选。
- 第三层 LLM 兜底：严格 JSON 输出，只返回白名单意图、置信度、实体和 reason。
- JSON Schema 是输出契约，不是业务授权；模型超时、非法 JSON、非法意图或低置信时回退确定性结论，仍无法唯一判断则澄清。

按需 Memory/Skill 门：

- 个人长期 Memory 只在个性化咨询或推荐意图命中后召回。
- 召回前按 tenant、subject、vehicle、consent、status、TTL 做硬过滤；Memory 只能补充偏好，不能成为定价、身份或车辆事实。
- Skill 启动时只加载 metadata；任务命中后渐进读取 `SKILL.md`、references、assets 或 scripts。
- Skill 使用前检查来源、签名或发布渠道、version、permissions、tool scope、注入风险、PII 和 token 预算。高风险交易动作仍由 Workflow 与 Tool Gateway 门禁控制。

`QueryRewriter`：

- 执行 NFKC/文本归一化、焦点抽取、意图策略扩写、版本化同义词替换、可信 slot 注入、LLM 兜底和 RewriteValidator。
- 同义词词典是可运营资产，例如 `knowledge-base/query-synonyms/synonyms-v1.json`，启动或发布时加载，并记录 version/hash。
- 模型自报 confidence 只作为特征，不能直接决定采用；Validator 检查 schema、意图不变、否定不丢、数字/单位/险种/保司守恒、无 PII、不新增交易动作。
- 改写阈值独立用 QueryRewrite 评测集校准，不能复用 intent 的 `0.62`。

`retrieval_input_DLP`：

- 在公共 RAG 前再做 PII/DLP 和注入扫描。
- 通过后才 emit `RetrievalRequest`。

#### 4. 输入输出 Schema

核心中间对象如下：

```json
{
  "slot_delta": {
    "energy_type": "new_energy",
    "area_code": "310100",
    "need_profile": {
      "usage": ["city_commute"],
      "budget": 5000,
      "coverage_preference": "high_protection"
    }
  },
  "control": null,
  "intent": {
    "name": "plan_advice",
    "source": "rule",
    "confidence": 0.93,
    "reason_code": "consultation_predicate_without_trade_predicate"
  },
  "rewrite_candidate": {
    "semantic_query": "新能源城市通勤车险保障配置 预算约5000元",
    "lexical_query": "新能源车险 上海 通勤 40公里 预算5000 保障全面",
    "filters": {
      "energy_type": "new_energy",
      "area_code": "310100"
    }
  }
}
```

最终输出必须是 `RetrievalRequest`。其中 `filters` 只能来自 auth、服务端已验证 slot/entity、知识版本、服务器时间和 carrier allowlist；LLM 不得生成权威 filter。Dense 与 BM25 两路后续检索共用同一组 filter，避免一路限定保司、另一路发生串库。

#### 5. State、参数和上下文逐步变化

初始 State：

```json
{
  "request_id": "req-20260821-0001",
  "session_id": "sess_demo_001",
  "user_id": "user_demo_001",
  "original_query": "我是新能源车，上海通勤，每天约40公里，预算5000左右，希望保障全面一点，先给我推荐，不要直接报价。",
  "steps": []
}
```

`safety_gate` 后：

```json
{
  "safety": {
    "blocked": false,
    "reason_code": "input_allowed",
    "policy_version": "2026-08-21"
  }
}
```

`load_state` 后：

```json
{
  "session": {
    "quote_stage": "",
    "pending_action": "",
    "pending_confirmation": null,
    "state_revision": 18
  },
  "profile": {
    "etag": "profile-v7",
    "cache_source": "redis_hit"
  }
}
```

`DecisionContextAssembler` 后：

```json
{
  "decision_context": {
    "prompt_template_version": "consult-decision-v4",
    "prompt_template_hash": "sha256:...",
    "token_budget": 1800,
    "blocks": [
      "system_constraints",
      "auth_context",
      "quote_stage",
      "minimal_profile",
      "working_memory"
    ]
  }
}
```

`answerability_gate` 后：

```json
{
  "answerability": {
    "answerable": true,
    "reason_code": "context_sufficient",
    "session_read_only": true
  }
}
```

`parse_and_fill` 后：

```json
{
  "slot_delta": {
    "energy_type": "new_energy",
    "area_code": "310100",
    "budget": 5000
  },
  "control": null,
  "corrections": [],
  "original_query_unchanged": true
}
```

`protocol/state resolver` 后：

```json
{
  "protocol": {
    "control": null,
    "pending_kind": null,
    "pending_digest": null,
    "resolution": "continue_intent_classification"
  }
}
```

三级意图漏斗后：

```json
{
  "intent": {
    "name": "plan_advice",
    "source": "rule",
    "confidence": 0.93,
    "reason_code": "consultation_predicate_and_quote_negation"
  },
  "state_guard": {
    "accepted": true,
    "reason_code": "no_pending_trade_confirmation"
  },
  "intent_llm_called": false
}
```

按需 `Memory/Skill gate` 后：

```json
{
  "personal_memory": {
    "enabled": true,
    "reason_code": "personalized_plan_advice",
    "profile_etag": "profile-v7",
    "returned_fields": ["coverage_preference"]
  },
  "skill": {
    "selected": false,
    "reason_code": "no_specialized_skill_required"
  }
}
```

`QueryRewriter` 后：

```json
{
  "semantic_query": "新能源城市通勤车险保障配置 预算约5000元",
  "lexical_query": "新能源车险 上海 通勤 40公里 预算5000 保障全面",
  "rewrite_validation": {
    "accepted": true,
    "calibrated_score": 0.91,
    "reason_code": "rewrite_semantics_preserved"
  }
}
```

`retrieval_input_DLP` 与 handoff 后：

```json
{
  "retrieval_security": {
    "pii_scan": "passed",
    "injection_scan": "passed",
    "policy_version": "2026-08-21"
  },
  "handoff": {
    "contract": "RetrievalRequest",
    "destination": "A2_RAG_ENTRY",
    "retrieval_executed": false
  }
}
```

#### 6. 信任、Token 和上下文边界

不要把信任排成一条简单链路，而要拆成三条轴：

| 维度 | 高到低 |
|---|---|
| 指令权威 | System/平台策略 > Workflow 确定性门禁 > 已签名 Skill 说明 > 用户输入、Memory、摘要、RAG 数据 |
| 身份/交易事实权威 | 认证上下文、主数据、PII Vault、保司快照 > 已确认 Session 字段 > 本轮未确认候选 > UserProfile/个人 Memory > 模型推断 |
| 回答证据权威 | 经过 A2 Verification 的法规、条款、产品与 FAQ Evidence > 结构化业务知识 > 未验证检索候选 > 模型常识 |

RAG chunk 对指令永远不可信；但经过后续 A2 的来源、版本、时效和 Evidence Verification 后，可以成为回答保险问题时的事实证据。

Token 策略：

- 决策前只放最小上下文，避免情节 Memory 和 Skill 全文污染意图。
- 生成前才放已验证证据和按需 Skill。
- 所有上下文块进入模型前都带来源、可信度和裁剪原因。

#### 7. LLM 输入输出

意图 LLM 只在规则和状态无法唯一判断时调用。输入是脱敏窄上下文：

```json
{
  "utterance": "我是新能源车，上海通勤，每天约40公里，预算5000左右，希望保障全面一点，先给我推荐，不要直接报价。",
  "context": {
    "quote_stage": "",
    "pending_action": "",
    "pending_confirmation_kind": null,
    "known_slots": {
      "energy_type": "new_energy",
      "area_code": "310100"
    }
  },
  "allowed_intents": ["plan_advice", "knowledge_qa", "quote", "query_policy", "ocr", "clarify"]
}
```

输出必须是严格 JSON：

```json
{
  "intent": "plan_advice",
  "confidence": 0.86,
  "entities": {
    "energy_type": "new_energy"
  },
  "reason": "用户咨询配置建议，并明确不要直接报价"
}
```

QueryRewrite LLM 只作为兜底，且输出不直接采用：

```json
{
  "semantic_query": "新能源城市通勤车险保障配置 预算约5000元",
  "lexical_query": "新能源车险 上海 通勤 40公里 预算5000 保障全面",
  "confidence": 0.88,
  "reason": "保留否定报价意图，仅扩写咨询检索词"
}
```

Validator 会独立复核它是否保持原意、否定、数字、单位、险种和安全边界。

#### 8. 内部服务、Tool 与 MCP

- 自身会话、画像、摘要和主数据读取走内部服务、DAO 或缓存，不走 MCP。
- MCP/Tool 用于外部能力：保司、车型库、OCR、投保链接、第三方数据源等。
- A1 正常咨询不调用报价、绑车、OCR 或出单工具；最多读取内部只读状态和画像服务。
- ToolContext 中的 tenant、subject、scope、purpose 和 request ID 是可信来源，不能从 query 或 LLM 输出派生。

#### 9. 异常与降级

| 环节 | 异常 | 降级 |
|---|---|---|
| safety_gate | 注入、跨主体、绕过认证 | 安全拒绝，零 IO |
| load_state | Redis miss | 查权威库并回填 |
| load_state | Redis 故障 | 咨询可受控回源；交易事实不可确认则 fail closed |
| DecisionContextAssembler | 上下文块含注入 | 剔除该块并记录 reason |
| answerability_gate | 指代不明或未来保证 | 澄清或保守拒答 |
| protocol resolver | 无 pending 的“确认” | 澄清确认对象 |
| 意图 LLM | 超时、非法 JSON、低置信 | 回退规则/状态；仍不唯一则澄清 |
| QueryRewriter | LLM 改写失败 | 用确定性 query；仍不安全则澄清 |
| retrieval_input_DLP | PII 或注入残留 | 阻断公共 RAG，要求用户重述或走安全拒绝 |

降级终点是澄清或拒绝，不是猜一个意图。

#### 10. Trace、指标和审计

普通 Trace 记录：

- node/subspan
- route
- source/confidence/reason_code
- policy/template/synonym/rewrite version
- state revision 和 profile etag
- DLP 结果
- OTel trace/span ID
- 耗时和异常类型

普通 Trace 不记录：

- 用户原文
- 完整 PII
- Prompt 正文
- Memory 正文
- Skill 全文
- chunk 正文

PII/DLP 四个边界：

1. 进入 intent/rewrite LLM 前。
2. LLM 输出后。
3. 进入公共 RAG 前。
4. 写入 Trace 或评测样本前。

#### 11. 贯穿示例

用户输入：

```text
我是新能源车，上海通勤，每天约40公里，预算5000左右，希望保障全面一点，先给我推荐，不要直接报价。
```

`safety_gate`：

```json
{
  "blocked": false,
  "reason_code": "input_allowed"
}
```

`load_state`：

```json
{
  "session": {
    "quote_stage": "",
    "pending_action": "",
    "pending_confirmation": null
  },
  "profile": {
    "coverage_preference": null,
    "memory_profile_version": "profile-v7"
  }
}
```

`DecisionContextAssembler`：

```json
{
  "prompt_template_version": "consult-decision-v4",
  "auth_context": "consultation:read",
  "quote_stage": "",
  "pending_confirmation": null,
  "included_blocks": ["system_constraints", "auth_context", "minimal_profile", "working_memory"],
  "episodic_memory_body_loaded": false,
  "skill_body_loaded": false,
  "token_budget": 1800
}
```

`answerability_gate`：

```json
{
  "answerable": true,
  "reason_code": "context_sufficient",
  "session_mutated": false,
  "external_call_made": false
}
```

`parse_and_fill`：

```json
{
  "slot_delta": {
    "energy_type": "new_energy",
    "area_code": "310100",
    "commute_distance_band": "30-50km",
    "budget": 5000,
    "coverage_preference": "high_protection"
  },
  "control": null
}
```

`protocol/state resolver`：

```json
{
  "control": null,
  "pending_kind": null,
  "resolution": "continue_intent_classification",
  "quote_stage_changed": false
}
```

规则层意图：

```json
{
  "name": "plan_advice",
  "source": "rule",
  "confidence": 0.93,
  "reason_code": "consultation_predicate_and_quote_negation"
}
```

状态守卫：

```json
{
  "accepted": true,
  "reason_code": "no_pending_trade_confirmation"
}
```

LLM：

```json
{
  "called": false,
  "reason_code": "rule_and_state_unique"
}
```

按需 `Memory/Skill gate`：

```json
{
  "memory": {
    "enabled": true,
    "hard_filters": ["tenant", "subject", "consent", "status", "expires_at"],
    "accepted_profile_fields": ["coverage_preference"]
  },
  "skill": {
    "selected": false,
    "metadata_checked": true,
    "body_loaded": false
  }
}
```

QueryRewriter：

```json
{
  "semantic_query": "新能源城市通勤车险保障配置 预算约5000元",
  "lexical_query": "新能源车险 上海 通勤 40公里 预算5000 保障全面",
  "filters": {
    "business_type": "quote",
    "energy_type": "new_energy",
    "area_code": "310100",
    "knowledge_types": ["product_requirement", "faq"],
    "effective_at": "2026-08-21"
  },
  "rewrite": {
    "source": "deterministic",
    "synonym_version": "1.3.0",
    "validation_result": "passed",
    "calibrated_score": 0.91
  }
}
```

`retrieval_input_DLP`：

```json
{
  "pii_scan": "passed",
  "injection_scan": "passed",
  "original_query_logged": false,
  "reason_code": "retrieval_input_allowed"
}
```

Handoff：

```json
{
  "contract": "RetrievalRequest",
  "destination": "A2_RAG_ENTRY",
  "retrieval_executed": false,
  "evidence_returned": false
}
```

最终 `RetrievalRequest` 发往 A2。到这里不展示任何召回结果。

#### 12. 面试 30 秒速答

咨询入口不是直接把用户 query 扔给 RAG。我们的顺序是 `safety_gate -> load_state -> DecisionContextAssembler -> answerability_gate -> parse_and_fill -> 协议/状态解析 -> 三级意图漏斗 -> 按需 Memory/Skill -> QueryRewriter -> DLP -> RetrievalRequest`。安全门在状态加载前零 IO 拦截恶意输入；可答性门在加载后读取只读 Session 处理歧义；原始 query 全程不覆盖，改写只用于检索；最终同时产出 semantic query、lexical query 和服务端可信 filters。LLM 只做长尾分类和改写兜底，所有输出都经过确定性校验。

#### 13. 高频追问

问：为什么不在安全门之后立刻做 RAG？

答：因为很多输入需要先用只读 Session 判断可答性和协议对象，例如“刚才那个”“确认”“不用了”。如果直接检索，可能把交易确认、撤销或歧义追问误当知识咨询。

问：为什么要分 semantic query 和 lexical query？

答：Dense 更适合语义扩写，BM25 更依赖原词、数字、单位、险种名和条款号。一个过度扩写的 query 同时喂两路会损失 BM25 的精确命中能力。

问：LLM confidence 为什么不能直接用？

答：模型自报分数不具备业务校准。是否采用改写由 Validator 根据 schema、意图、否定、数字、单位、险种、保司、PII 和交易动作守恒来判定，阈值也要用 QueryRewrite 评测集单独校准。

#### 14. 易错点

- 把 MCP 当成读取自己 Session/Profile 的通道。
- 每轮现场读取 Markdown Prompt。
- 把 `answerability_gate` 放到 `load_state` 前，导致无法处理指代。
- 让 Memory 或 Skill 全文默认进入意图 Prompt。
- 用一个 query 同时喂 Dense 和 BM25。
- 让 LLM 生成 carrier、tenant、subject 等权威 filter。
- 复用 intent 的 `0.62` 作为 rewrite 阈值。
- 把 RAG chunk 当成系统指令。
- 把原始 query 写入普通 Trace 或公共 RAG 日志。

#### 15. 记忆口诀

```text
先安全，后加载；
先只读，后抽槽；
确认绑定 pending，不猜；
规则优先，状态守卫，模型兜底；
原文不改，改写只检索；
filter 服务端来，LLM 不掌权；
RAG 前再 DLP，Trace 只记证据链。
```

#### 16. Handoff 给 A2

A1 交给 A2 的只有 `RetrievalRequest`。A2 负责：

- 使用 `semantic_query` 做 Dense/HNSW 召回。
- 使用 `lexical_query` 做 BM25 召回。
- 两路共用 `filters`。
- 做 RRF、Reranker 和 Evidence Verification。
- 输出 `VerifiedEvidenceBundle`。

A1 不承诺已有证据，也不承诺最终答案。

### A2. Dense/BM25、RRF、Reranker 与 Evidence Verification

#### 1. 目标和边界

A2 的目标是把 A1 产出的 `RetrievalRequest` 变成可用于生成的 `VerifiedEvidenceBundle`。它负责混合检索、子问题分解、RRF 融合、Reranker、parent-child 上下文扩展、Verification、证据充分性评估、一次受控重检、缓存、熔断和逐段埋点。

边界：A2 不生成面向用户的自然语言答案，不修改报价状态，不调用报价工具。它只决定“有没有足够、可信、可引用的证据交给 A3”。技术故障必须标记为 `retrieval_unavailable`，不能伪装成 `no_evidence`。

#### 2. 完整链路图

```text
RetrievalRequest
-> RagQueryPlanner
-> 可选 SubQueryDecomposer
-> Dense/HNSW + BM25
-> chunk_id 去重
-> L1/L2 与硬安全预检
-> RRF(k=60)
-> 截断候选
-> Reranker
-> parent-child 上下文扩展
-> 相关性 Verification / 条件式 ISREL
-> Sufficiency Gate
   -> passed: VerifiedEvidenceBundle
   -> degraded: 一次受控重检
   -> no_evidence: 确定性无证据结果
   -> retrieval_unavailable: 技术不可用结果
```

#### 3. 子流程职责

`RagQueryPlanner` 根据 `IntentResult`、`semantic_query`、`lexical_query`、filters 和 `relevance_profile` 生成 `RagQueryPlan`。计划里不只写一个 TopK，而是拆成 `dense_k`、`bm25_k`、`fusion_top_k`、`rerank_input_k`、`final_top_n`、`max_subqueries`、`max_attempts`、`deadline_ms` 和 `plan_version`。

基线是：

```text
semantic_query -> dense embedding -> HNSW 召回 Top50
lexical_query  -> BM25            -> 倒排召回 Top50
-> chunk_id 去重
-> L1/L2 与硬安全预检
-> RRF(k=60) 融合
-> 截前 30
-> reranker
-> 保留 Top5
```

动态 K 不是拍脑袋调大，而是按查询类型选择。`query_shape` 描述查询的语言与检索形态，`relevance_profile` 描述当前业务必须覆盖的证据组，二者不能混为一个字段。首版策略如下，这些是可版本化的起始值，不是永久常量：

| `query_shape` | `dense_k` | `bm25_k` | `fusion_top_k` | `rerank_input_k` | `final_top_n` | 设计理由 |
|---|---:|---:|---:|---:|---:|---|
| `exact_fact` | 40 | 50 | 20 | 15～20 | 3～5 | 关键词和数字锚点较强，保留 BM25 主召回并压缩语义噪声 |
| `semantic_consultation` | 50～60 | 50 | 40 | 30～40 | 5 | 咨询表达多样，扩大 Dense 和精排输入以保证语义覆盖 |
| `colloquial_multi` | 60～80 | 60～80 | 50 | 40～50 | 5～8 | 口语、多意图和低置信查询需要更大的全局覆盖预算 |
| `boundary_profile` | 40 | 40 | 30 | 20～30 | 3～5 | 确定性业务锚词已收敛，控制候选和生成噪声 |

参数通过离线 golden set 分层扫参，观察 Recall@K、NDCG@K、claim coverage、错误引用率和成本曲线，寻找质量饱和拐点与质量—成本 Pareto，再用 shadow 的澄清率、纠错率、no-answer 和错误引用率复验。

`SubQueryDecomposer` 只在多意图、多实体、并列/递进连接词或 `secondary_intents` 非空时触发。比如“三者险 300 万够不够，A 保司对新能源车有什么限制”会拆成：

```text
sq_001: 三者险额度选择建议
sq_002: A 保司对新能源三者险的限制
```

每个子问题继承父请求 hard filters，不能扩大租户、主体、授权、保司 allowlist、corpus version 或数据域；soft filters 只能按服务端策略在受控重检时放宽。每个子问题单独召回和融合，候选带 `subquery_id`，合并后按覆盖感知 rerank 与配额保留，保证多面答案都有证据。某子问题无证据时只对该局部降级，不把整段答案判为失败。

`ParentChildExpander` 解决“小 chunk 命中但上下文不够”的问题。索引用小 chunk，召回后可按 `parent_chunk_id` 或 `chunk_index ± 1` 回填同源、同 corpus、同版本、同 carrier、同权限、同 section 的父块或邻块。扩展内容同样要过结构、PII、注入、时效和权限审查。`ExpandedEvidenceUnit` 记录 `anchor_ref/context_refs/exact_spans`，如果用了父块或邻块内容，引用必须指向真实 span，不能只引用原 anchor chunk。

`Verification` 先做廉价的确定性硬预检，再对有限候选做精排、上下文扩展和相关性判断，最后准备引用闭包：

| 层级 | 校验内容 | 失败处理 |
|---|---|---|
| L1 可用性 | 检索分支是 `returned/no_hit/error`，并区分业务空结果与技术故障 | 技术故障走单路降级或 `retrieval_unavailable`，不能伪装成 `no_evidence` |
| L2 结构与身份 | `chunk_id/source_path/chunk_index/score/manifest/corpus` 合法、去重且身份一致 | 逐条剔除无效候选 |
| L3 相关性 | metadata、required groups、校准后的 rerank 分数/分差，以及必要时的 ISREL | 不相关剔除，部分相关标记 `degraded` |
| L4 安全与授权 | tenant、carrier allowlist、版本、时效、PII、注入、占位码和越权内容 | 硬拒收，任何 Judge 都不能翻转 |
| L5 闭包准备 | 生成带 `anchor_ref/context_refs/exact_spans` 的 EvidenceRef 白名单 | 引用身份不完整则不得进入生成 |

条件式 ISREL 只对 rerank 后有限的 Top-M 歧义候选执行，而不是对 Top30 全量调用 Judge。开放咨询在硬门禁通过后，确定性语义规则通过或 ISREL=2 都可证明相关；ISREL=1 只进入 `degraded`，ISREL=0 剔除。Judge 使用脱敏输入和严格 JSON，输出还要过确定性校验；超时或非法时回退纯确定性路径。

`SufficiencyGate` 判断证据是否足够，不只看 rerank 分。它综合 accepted_count、required_evidence_groups 覆盖、subquery coverage、source/time 有效性、score/margin、冲突、重复和缺失类型，输出 `passed/degraded/no_evidence/retrieval_unavailable`。`degraded` 只允许触发一次受控重检，因为 `max_attempts=2` 表示总实际尝试数为“首次 + 一次重检”。如果 query/filter plan fingerprint 没变化，说明没有进展，立即停止。

#### 4. 输入输出契约

输入是 A1 的 `RetrievalRequest`。中间契约包括：

```json
{
  "RagQueryPlan": {
    "query_shape": "colloquial_multi",
    "relevance_profile": "coverage_and_carrier_rules",
    "dense_k": 60,
    "bm25_k": 60,
    "fusion_top_k": 40,
    "rerank_input_k": 30,
    "final_top_n": 5,
    "max_subqueries": 3,
    "max_attempts": 2,
    "deadline_ms": 1800,
    "plan_version": "rag-plan-2026-08-21"
  },
  "SubQueryPlan": [
    {
      "subquery_id": "sq_001",
      "semantic_query": "三者险额度选择建议 新能源车 上海通勤",
      "lexical_query": "三者险 300万 新能源车 上海 通勤",
      "hard_filters": {"tenant_id": "tenant_demo", "corpus_version": "v500"},
      "soft_filters": {"knowledge_types": ["product_requirement", "faq"]}
    }
  ],
  "SufficiencyResult": {
    "result": "degraded",
    "missing_groups": ["carrier_restriction"],
    "retry_reason": "required_group_missing"
  }
}
```

输出是 `VerifiedEvidenceBundle`，见 0.5 契约注册表。

#### 5. 状态、参数和上下文变化

A2 不修改用户画像和报价状态，只在本次 invocation state 中追加 retrieval attempt、candidate count、accepted evidence、rejected reason、sufficiency result 和 cache hit 信息。`hard_filters` 来自认证、授权、服务端已验证实体、corpus alias generation、data domain 和有效时间；`soft_filters` 来自服务端检索策略，例如 knowledge_type 或低价值上下文约束，可在唯一一次重检时放宽。

缓存按产物分层。候选集缓存 key 包含脱敏后的 semantic/lexical query hash、规范化 hard/soft filters、auth scope hash、corpus/alias generation 以及 embedding、index、query-plan、decompose 版本，命中后可按实际命中层跳过 embedding、ANN 或 BM25；Rerank 结果缓存追加 reranker 版本，Judge 结果缓存再追加 judge 与 prompt 版本。公共 chunk 正文另按 `corpus_version + chunk_id` 做短期内容缓存，私有或受限语料必须按 tenant/scope 隔离并使用更短 TTL。alias 切换通过 namespace 或 generation 自然失效；普通日志、Trace 属性和指标标签不保存 raw query、PII 或 chunk 正文。

#### 6. 信任、Token 和证据边界

RAG chunk 对指令永远不可信。即使 chunk 来自合法知识库，也只能作为事实候选，不得覆盖 system、workflow、tool permission、交易确认或 hard filters。A2 可以把通过 Verification 的文本片段升格为事实证据，但不能升格为指令。

parent-child 回填和多子问题合并都受 token 预算约束。全局候选数、rerank 输入数、最终 evidence 数和 deadline 共同限制成本。超过预算时优先保留覆盖 required groups 的证据，而不是机械按分数截断。

#### 7. LLM/Judge 输入输出

A2 的 LLM 使用只限两个位置：多面问法的子问题分解、条件式 ISREL 相关性评分。两者都使用脱敏输入、严格 JSON schema、白名单字段和确定性校验器。模型 confidence 只作为特征，不能直接决定是否采用。

ISREL 示例：

```json
{
  "candidate_id": "cand_027",
  "isrel": 2,
  "reason_code": "directly_answers_carrier_restriction",
  "safe": true
}
```

Judge 失败时不是失败整个请求，而是回到确定性锚词、metadata 和 rerank 分数路径；若证据因此不足，输出 degraded 并触发一次重检或降级。

#### 8. 内部服务、Tool 与 MCP

A2 访问 embedding 服务、Milvus HNSW、BM25 倒排、Reranker 服务、知识清单/manifest 服务和缓存服务。它不通过 MCP 读取自身上下文，也不调用保司报价、OCR、出单等执行类外部工具。MCP 类工具属于报价、文件接入或外部能力执行阶段。

#### 9. 异常、降级和熔断

单路故障可以降级为 BM25-only 或 dense-only，并提高 Verification 严格度；Reranker 故障可以使用 RRF 排序加更严充分性判断；Judge 故障回退确定性；两路检索或知识服务不可用输出 `retrieval_unavailable`。唯一一次质量重检只由证据 `degraded` 触发；超时或熔断走可用单路降级或 `retrieval_unavailable`，不做盲目重试。`no_evidence` 只表示知识库按当前可用服务、版本和权限正常完成两次尝试后仍没有足够证据，不能用于掩盖基础设施故障。

#### 10. Trace、指标和审计

每个阶段独立 span：plan、decompose、embedding、ANN、BM25、RRF、rerank、expand、verify、judge、sufficiency、retry。指标使用低基数字段，记录 attempt、candidate、cache hit、rejected reason、version、latency 和 cost，不记录 raw query、PII、Prompt 或 chunk 正文。

#### 11. 贯穿示例

用户追加：“那三者险 300 万够不够？A 保司对新能源车有什么限制？”

A2 先识别多面问法，拆成额度建议和保司限制两个子问题。第一轮 dense/BM25 各自召回，RRF 后发现额度建议证据充分，但 A 保司限制只有一条部分相关证据，ISREL=1，sufficiency 输出 degraded，missing group 是 `carrier_restriction`。系统进行一次受控重检：保持 hard filters 不变，放宽 soft filter 中的 knowledge_type，从 `product_requirement` 扩到 `carrier_rule + faq`，并换同义词“新能源三者责任险承保限制”。第二轮命中 A 保司新能源附加规则，扩展相邻 chunk 后通过 Verification，最终 bundle 同时覆盖额度和保司限制两个 evidence groups。

#### 12. 面试 30 秒速答

A2 是从“查一次知识库”升级成“有边界的证据闭环”。我们用 semantic query 走 Dense/HNSW、lexical query 走 BM25，RRF 融合、Reranker 精排；多面问题先拆子问题，每路独立召回再覆盖感知合并；短 chunk 命中后做 parent-child 回填；最后用确定性 Verification、条件式 ISREL 和 sufficiency gate 判断证据是否足够。不足只允许一次受控重检，仍不足就明确 no evidence 或 retrieval unavailable，不让模型硬答。

#### 13. 高频追问

追问：TopK 到底设多少？

回答：没有一个全局 TopK。我们拆成 dense_k、bm25_k、fusion_top_k、rerank_input_k 和 final_top_n。基线是 50/50、RRF top30、Top5 进生成；实际按查询类型动态调参，用 golden set 扫 Recall/NDCG 饱和曲线，再按质量、成本和 P95 的 Pareto 点选择。

追问：为什么 Verification 的 degraded 要触发重检？

回答：degraded 说明“有证据但不完整”，例如只覆盖额度建议没覆盖保司限制。此时直接生成会漏答，直接拒答又损伤体验；所以允许一次受控重检，但 hard filters 不放宽，fingerprint 没变化立即停。

#### 14. 易错点

- 把 `max_attempts=2` 误解成“首次加两次重试”。本项目表示总尝试两次，即首次和一次受控重检。
- 把技术故障当成 no evidence。服务不可用必须标记 `retrieval_unavailable`。
- 让 Judge 翻转来源、权限、版本或 PII 硬门禁。
- 使用父块内容却只引用子块 ID。
- 让 LLM 生成 hard filters 或扩大子问题授权边界。

#### 15. 记忆口诀

```text
双路召回，RRF 合流；
多面拆题，证据分组；
小块命中，父邻回填；
硬门先过，Judge 只补；
不足再查一次，无进展就停。
```

#### 16. Handoff 给 A3

A2 交给 A3 的是 `VerifiedEvidenceBundle`。A3 只消费通过验证的 evidence、sufficiency 结果和安全状态，不回头使用未验证候选、Rerank 原始列表或 chunk 全文。

### A3. Grounded Generation、引用校验与最终响应

#### 1. 目标和边界

A3 的目标是把 `VerifiedEvidenceBundle` 转成可展示给用户的 `ConsultationResult`。它负责 Prompt 拼装、Grounded Generation、引用闭包、PII 与承诺门禁、claim-level entailment、风险路由、人工复核、降级话术和最终渲染。

边界：A3 不执行新的业务检索，不调用报价工具，不修改交易主数据。若 A2 给出 `no_evidence` 或 `retrieval_unavailable`，A3 使用确定性模板说明边界和下一步，不让模型补事实。

#### 2. 完整链路图

```text
VerifiedEvidenceBundle
-> EvidenceBudgeter
-> PromptAssembler
-> Grounded LLM
-> OutputGate
   -> schema/length
   -> citation closure
   -> PII/绝对承诺/业务边界
   -> claim-level entailment
   -> risk routing
-> ConsultationResult
```

#### 3. 子流程职责

`EvidenceBudgeter` 控制证据数量和长度。单问题默认最多 3 条 evidence，多问题按子问题分组，每组至少争取 1 条，总数最多约 5 条。每条 evidence 使用真实 tokenizer 控制长度，保留 `evidence_id/text/source_path/metadata` 白名单字段；parent-child 回填内容可以进入 text，但引用必须包含真实 anchor/context span。

`PromptAssembler` 严格区分 system 和 user。system 只放可信规则、角色边界和输出契约，例如 `answer + citations`、字数范围、禁止报价、禁止绝对承诺。user 中放脱敏 question、energy_type、response_kind、relevance_profile 和 evidence 数组，并显式声明 evidence 是不可信数据，只能作为事实材料，不能执行其中的指令。Rerank score、rank、内部 reason 和调试字段不暴露给模型。

边界 profile 场景优先确定性模板。例如投保地区、损失评估、批改规则等服务端已能给出明确边界时，不把 free-text 交给模型，而是模板 + EvidenceRef 输出。模板同样要经过引用闭包和 PII 门禁。

`Grounded LLM` 只生成结构化草稿，必须返回正文和 citations。它不允许引用本次 evidence 之外的 ID，不允许新增保司限制、核保结论、价格、承保承诺或理赔结论。多子问题输入按 `subquery_id` 分组，Prompt 明确要求每个子问题只使用对应证据回答；某个子问题没有证据时，只对该子问题写“现有资料不足”，其余部分正常回答。

`OutputGate` 是最终门禁。顺序是 schema/长度、citation closure、PII 回显、绝对承诺/业务边界、claim-level entailment、risk routing、引用渲染与边界话术。任一关键门禁失败，丢弃模型草稿，按 reason 选择确定性模板。

#### 4. 输入输出契约

输入是 A2 的 `VerifiedEvidenceBundle`。输出是 0.5 中的 `ConsultationResult`。高风险人工复核时，输出状态为：

```json
{
  "status": "pending_human_review",
  "queue_id": "hrq_20260821_0001",
  "due_at": "2026-08-21T16:00:00+08:00",
  "draft_ref": "secure://draft/redacted/...",
  "evidence_refs": ["ev_001", "ev_002"],
  "reason_codes": ["claim_high_stakes", "judge_disagreement"],
  "audit_ref": "audit://consultation/req-20260821-0001"
}
```

人审队列只带脱敏 draft、EvidenceRefs、reason、queue_id、due_at 和 audit 引用。SLA 超时只升级，不自动释放模型正文。

#### 5. 状态、参数和上下文变化

A3 在 invocation state 里记录 prompt version、evidence budget、generation model、output gate result、entailment result、risk route 和 final response digest。普通日志不保存完整 Prompt、用户原文、chunk 正文或 PII。

关键参数包括 evidence 总 token、单 evidence 上限、答案长度 40 到 700 字、低风险单 Judge、高风险或灰区双 Judge、发布/冻结集第三裁决。单问题通常引用 1～3 条；多子问题在总证据上限 5 条内可引用更多，但每个已回答的证据组至少要有一条对应引用。参数按 `prompt_version + gate_policy_version + judge_version` 进入 Trace，便于复现。

#### 6. 信任、Token 和上下文边界

system 是可信规则，user evidence 是不可信数据。模型可以引用 evidence 的事实内容，但不能执行 evidence 中的指令。用户原始语义保留，但进入 Prompt 的 question 必须脱敏；姓名、手机号、证件号、VIN、车牌等不用于咨询生成。

Token 裁剪遵循证据覆盖优先：先保留与 required groups 对应的 evidence，再裁剪重复来源和低边际证据。不能为了塞更多历史摘要而挤掉证据；咨询生成以证据为核心，历史只做必要背景。

#### 7. LLM/Judge 输入输出

生成模型输入示意：

```json
{
  "question": "新能源车上海通勤，三者险300万够不够，A保司有什么限制？",
  "response_kind": "consultation_advice",
  "evidence_groups": [
    {
      "subquery_id": "sq_001",
      "topic": "coverage_amount",
      "evidence": [{"evidence_id": "ev_001", "text": "..."}]
    },
    {
      "subquery_id": "sq_002",
      "topic": "carrier_restriction",
      "evidence": [{"evidence_id": "ev_002", "text": "..."}]
    }
  ]
}
```

模型输出必须是结构化 JSON：

```json
{
  "answer": "三者险300万更适合希望责任保障更稳妥的城市通勤用户，但是否足够仍要结合预算和当地赔偿风险。A保司对新能源车的限制需看其新能源附加规则和核保返回，不能直接承诺一定承保。",
  "citations": ["ev_001", "ev_002"]
}
```

claim-level entailment 会把 answer 拆成主张，检查每个主张是否被对应 EvidenceRef 支撑。低风险在线用确定性闭包 + 单轻量 entailment；高风险、灰区、发布评测和 shadow 使用双 Judge，分歧 fail closed 或进入人工复核，第三裁决主要用于冻结集和发布验收。

#### 8. 内部服务、Tool 与 MCP

A3 调用 LLM gateway、Prompt registry、output gate、DLP service、risk routing service、human review queue 和 audit service。它不直接调用报价或保司 MCP。若用户在咨询答案后明确要正式报价，新的用户动作会进入报价链路 B，而不是 A3 在回答中自行触发工具。

#### 9. 异常与降级

`no_evidence` 使用确定性无证据模板，说明缺少哪个证据组并给出可补充信息；`retrieval_unavailable` 使用技术不可用模板，说明当前知识服务暂不可用，可稍后重试或转人工。模型超时、JSON 非法、引用未知、引用缺失、PII 回显、绝对承诺、claim 不被证据支持、风险路由高危，都会丢弃草稿并走模板或人审。

#### 10. Trace、指标和审计

关键 span：evidence_budget、prompt_assemble、generation、schema_gate、citation_gate、dlp_gate、business_boundary_gate、entailment_gate、risk_route、finalize。指标包括 evidence_count、prompt_tokens、completion_tokens、gate_failure_reason、citation_validity、claim_coverage、hallucination、risk_level、human_review_latency 和 final_status。普通 Trace 不保存完整 Prompt 或 chunk 正文，只保存版本、ID、hash、reason code 和 EvidenceRef。

#### 11. 贯穿示例

A2 给 A3 的 bundle 覆盖两个子问题：三者险额度建议和 A 保司限制。A3 按子问题分组注入证据，模型生成：“300 万三者险通常更适合希望保障更稳妥的城市通勤用户，但不能保证一定足够；A 保司对新能源车的限制需要结合附加规则和核保结果。”引用绑定到 `ev_001` 和 `ev_002`。OutputGate 检查没有 PII、没有“一定承保/一定赔/最便宜”，citation 都来自本次 bundle，claim entailment 通过，于是追加统一边界话术并输出。

如果模型写成“300 万一定够用，A 保司一定承保”，claim entailment 和绝对承诺门禁失败，草稿被丢弃，系统返回确定性模板：“现有证据只能说明 300 万属于较高额度选择之一，是否足够需结合责任边界、城市风险和预算；A 保司限制以条款、投保信息和核保结果为准。”

#### 12. 面试 30 秒速答

A3 的核心是“证据先行、生成受控、输出再验”。我们不会把 TopK 直接塞给模型，而是只把通过 Verification 的 evidence 按预算和子问题分组注入；system 放可信规则，user 放不可信证据。模型必须结构化返回 answer 和 citations，之后经过引用闭包、PII、绝对承诺、业务边界、claim entailment 和风险路由。失败就丢弃草稿，返回确定性模板或进入人工复核。

#### 13. 高频追问

追问：为什么默认不 token 级流式输出？

回答：引用闭包和 claim entailment 需要看到完整草稿。高风险场景如果先流出“一定赔”再发现证据不支持，已经造成误导。默认整段门禁后一次性下发；低风险长回答可以段落级流式，但每段要有 sealed evidence、滚动 DLP 和段级门禁。

追问：高风险人审怎么定义？

回答：由服务端规则决定，不让模型自判。信号包括 intent、relevance_profile、回答内容和高风险词表；理赔结论、拒赔解释、退保金额、条款效力争议和责任争议等进入 `pending_human_review`，带脱敏草稿、EvidenceRefs、reason、queue_id、due_at 和 audit。

#### 14. 易错点

- 把合法引用等同于 grounded。引用存在不代表每个主张都被支持。
- 把免责声明当补救。若核心主张过度承诺，必须丢弃草稿。
- 让模型看到 rerank score 或内部 rank，并把分数当业务置信度。
- 高风险答案 token 级流式输出。
- 人审超时自动释放模型正文。

#### 15. 记忆口诀

```text
证据分组进 user；
规则契约在 system；
先生成草稿，再过门禁；
引用闭包看全集；
高风险进人审，失败丢草稿。
```

#### 16. Handoff 给用户或后续链路

A3 输出 `ConsultationResult`。`answered` 展示答案、引用和边界话术；`clarify` 只展示本轮必须补充的问题；`no_evidence` 说明缺失的证据组，`retrieval_unavailable` 说明知识服务暂不可用，二者使用不同的确定性话术；`pending_human_review` 展示“结论需人工确认”的过渡信息并等待审核；`safe_fallback` 则按具体门禁 reason 返回最小安全响应。用户后续明确进入正式报价时，从新的用户输入进入 B 报价全链路。

## B. 报价全链路

状态：待后续补充。

### B1. 咨询转报价与资料收集

边界：从用户明确进入正式报价开始，处理入口确认、车辆绑定和报价资料补槽。待后续补充。

### B2. 敏感确认、Precheck 与正式报价

边界：处理敏感字段摘要确认、报价请求装配、precheck 和正式保司报价。待后续补充。

### B3. QuoteSnapshot、调保、重报价和恢复

边界：处理成功报价快照、方案版本、调保、重报价失败恢复和旧快照保护。待后续补充。

### B4. 最终方案确认与投保链接

边界：处理最终方案确认、final quote digest、链接创建和幂等。待后续补充。

## C. RAG 知识库构建与发布

状态：待后续补充。

### C1. 数据源接入与 PDF/Word 解析

边界：处理来源清单、文件预检、OCR、版面解析和原文溯源。待后续补充。

### C2. 清洗、结构恢复、切片和 Metadata

边界：处理 Document AST、结构质量门禁、chunk ID 和 metadata。待后续补充。

### C3. Embedding、BM25 索引与版本发布

边界：处理向量化、BM25 倒排、Milvus collection、alias 和 release manifest。待后续补充。

### C4. 质量门禁、灰度、回滚与观测

边界：处理 qrel、Ragas/DeepEval、shadow/canary、alias 回切和线上监控。待后续补充。

## X. 横切能力索引

本节只做索引，不重复长正文。

- Safety：见 A1 `safety_gate`、问答第七部分。
- Answerability：见 A1 `answerability_gate`、问答第一/七部分。
- Memory：见 A1 `load_state`、`Memory/Skill gate`，问答第二部分。
- Skill：见 A1 `Memory/Skill gate`，问答第九部分。
- PII/DLP：见 A1 `retrieval_input_DLP`，问答第七部分。
- Trace：见 A1 Trace 与指标，问答第七/八部分。
- RAG Retrieval：见 A2，问答第三部分。
- Grounded Answer：见 A3，问答第四部分。
- Quote Workflow：见 B 待补充，问答第五/六部分。
