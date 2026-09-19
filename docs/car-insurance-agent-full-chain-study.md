# 车险智能 Agent 全链路学习手册

本手册用于完整记忆和复盘车险智能 Agent 的端到端链路。[车险智能 Agent 面试问答准备](car-insurance-agent-interview-qa.md) 负责面试速答，本手册负责逐节点学习、状态变化、上下文边界、LLM 输入输出、工具调用和异常降级。

## 0. 阅读方式、生产口径与全局地图

### 0.1 阅读方式

- 面试快速表达先读问答文件；需要解释“一个用户输入从哪里进、状态怎么变、为什么不误触发工具”时读本手册。
- 本手册按模块递进补充。当前完整展开咨询链路 A1/A2/A3 与报价链路 B1/B2/B3/B4：A 覆盖从用户 Query 到带引用咨询回答，B 覆盖从明确报价入口到投保链接生成与恢复对账。
- C1/C2/C3/C4 仍保留为知识库构建发布的待补章节，只登记边界，不在本轮展开。
- 每个模块都按统一模板描述：目标边界、链路图、节点职责、Schema、State 变化、上下文、LLM、Tool/MCP、异常降级、Trace、案例、速答、追问、易错点、口诀和 handoff。

### 0.2 生产口径

本手册描述 Agent v2 的生产架构口径：入口由 API Gateway/WAF、认证、tenant/subject 解析、限流、签名和可信 `InvocationEnvelope` 建立边界；领域内由车险编排器、Capability Registry、固定节点和受控子图执行，不把报价、重报价或链接创建交给自治多 Agent 自由规划。`safety_gate` 是纯入口门，只看原始 query；状态、画像、摘要、记忆和工具结果加载后由 `ContextAssembler` 做第二次 PII、注入和信任级审查；所有工具调用前再由 Tool Gateway 做资源级授权。

面试和学习正文按这套生产设计叙述，不把“当前只改文档、代码后续补”写进业务正文里降级表达；本次文档变更范围和代码未改动的事实记录在 [Agent 面试设计评审记录](interview-design-review.md)。

### 0.3 模块状态

| 模块 | 状态 | 本次边界 |
|---|---|---|
| A1 用户 Query 到 RAG 检索入口 | 已完整编写 | 产出 `RetrievalRequest`，在调用 Retriever 之前停止 |
| A2 Dense/BM25、RRF、Reranker 与 Evidence Verification | 已完整编写 | 执行混合检索、受控重检、证据验证和充分性判断 |
| A3 Grounded Generation、引用校验与最终响应 | 已完整编写 | 执行 Prompt 拼装、Grounded Generation、输出门禁和人审路由 |
| B1 咨询转报价与资料收集 | 已完整编写 | 入口确认、车辆选择/绑定、资料候选与敏感摘要 |
| B2 敏感确认、Precheck 与正式报价 | 已完整编写 | 服务端确定性生成 `QuoteCommand`，经 Tool Gateway 提交并校验 `ToolResult` |
| B3 QuoteSnapshot、调保、重报价和恢复 | 已完整编写 | 不可变快照、确定性展示、版本调整、失败恢复和对账 |
| B4 最终方案确认与投保链接 | 已完整编写 | 基于当前成功快照确认最终方案并创建幂等投保链接 |
| C RAG 知识库构建发布 | 待补 | 只登记 C1/C2/C3/C4 目录和边界 |

### 0.4 全局地图

```text
用户 Query
-> Client
-> API Gateway/WAF
-> 认证、tenant/subject、限流、签名、nonce 与过期校验
-> 可信 InvocationEnvelope（raw query 独立存在）
-> 车险领域编排器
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

中心调度使用 `Capability Registry -> 固定节点/受控子图`，例如知识咨询进入 A，正式报价进入 B 的 Quote reducer 与报价 effect，OCR/绑定/投保链接进入各自受控子图。不存在“保险主 Agent 自治选择车险子 Agent”的运行口径。

### 0.5 统一术语与契约注册表

#### InvocationEnvelope

`InvocationEnvelope` 是一次用户输入进入 Agent 的最外层可信信封。

```json
{
  "request_id": "req-20260821-0001",
  "trace_id": "trace-20260821-0001",
  "tenant_id": "tenant_demo",
  "subject_id": "subject_demo_001",
  "session_id": "sess_demo_001",
  "authn_level": "normal",
  "scopes": ["consultation:read"],
  "purpose": "auto_insurance_consultation",
  "channel": "web",
  "nonce": "n-9d02",
  "issued_at": "2026-08-21T15:30:00+08:00",
  "expires_at": "2026-08-21T15:35:00+08:00",
  "signature_verified": true,
  "trust_source": "api_gateway",
  "vehicle_ref": "vehicle://optional-primary"
}
```

关键原则：

- raw query 独立存在于受控 invocation state，不是 `InvocationEnvelope` 的身份字段；普通 Trace、公共 RAG 日志和通用评测样本只保存 hash、引用或脱敏摘要。
- `tenant_id`、`subject_id` 只能来自认证网关；`vehicle_ref` 只能来自主数据服务、已授权绑定关系，或会话状态中已经绑定且由资源服务重新鉴权的引用。它们都不能由用户 query、LLM、前端自由参数或 `session_id` 生成。`session_id` 只用于会话相关性和状态定位，不是身份、授权或资源归属凭证。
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
    "source": "l1_rule",
    "calibrated_confidence": 0.991,
    "risk": "R0",
    "threshold": 0.985,
    "policy_version": "intent-policy-v2",
    "reason_code": "consultation_predicate_and_quote_negation"
  },
  "semantic_query": "新能源城市通勤车险保障配置 预算约5000元",
  "lexical_query": "新能源车险 上海 通勤 40公里 预算5000 保障全面",
  "filters": {
    "business_type": "consultation",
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
| `QuoteEntryConfirmation`、`VerifiedQuoteSlots`、`QuoteState` | B1 | 已定义 |
| `QuoteCommand`、`SensitiveFieldConfirmation`、`QuoteSubmissionConfirmation` | B2 | 已定义 |
| `ToolResult`、`VerifiedQuoteToolResult` | B2/B3 | 已定义 |
| `QuoteSnapshot`、`QuoteView`、`PlanPatch`、`QuoteVersion` | B3 | 已定义 |
| `FinalPlanConfirmation`、`FinalQuoteDigest`、`CreateOrderLinkCommand`、`OrderLinkResult`、`OrderLinkSnapshot` | B4 | 已定义 |
| `KnowledgeReleaseManifest` | C | 待补 |

#### VerifiedEvidenceBundle

`VerifiedEvidenceBundle` 是 A2 的最终产物，也是 A3 的输入。它只包含通过验证、可引用、可用于生成的证据身份和必要正文片段；原始 chunk 全文不进入普通 Trace。

```json
{
  "request_id": "req-20260821-0001",
  "plan": {
    "query_shape": "colloquial_multi",
    "relevance_profile": "coverage_and_carrier_rules",
    "dense_k": 50,
    "bm25_k": 50,
    "fusion_top_k": 30,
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

#### QuoteCommand

`QuoteCommand` 是正式报价外部副作用的唯一服务端命令。它由可信 refs、已确认 slots、确定性 `canonical_plan`、规则版本和状态版本生成，LLM 不构造保司字段、`risk_list`、金额或幂等键。

```json
{
  "command_id": "qcmd_20260821_0001",
  "submission_id": "sub_tenant_subject_vehicle_plan_0001",
  "request_digest": "sha256:canonical-request",
  "tenant_id": "tenant_demo",
  "subject_id": "subject_demo_001",
  "vehicle_ref": "vehicle://primary",
  "party_ref": "party://insured",
  "contact_ref": "contact://mobile-primary",
  "carrier": "carrier_a",
  "canonical_plan": {"tpl": true, "damage": true, "third_party_limit": 3000000},
  "plan_version": 3,
  "plan_digest": "sha256:plan-v3",
  "risk_list": ["NEV_BATTERY", "URBAN_COMMUTE"],
  "confirmed_field_refs": ["field://vehicle/vin#rev7", "field://party/id#rev4"],
  "confirmation_refs": ["confirm://sensitive/dg_21", "confirm://submit/dg_38"],
  "state_revision": 42,
  "idempotency_key_ref": "idem://quote/sub_tenant_subject_vehicle_plan_0001",
  "deadline_at": "2026-08-21T15:31:00+08:00",
  "schema_version": "QuoteCommand.v3",
  "rule_version": "quote-rule-2026-09-19"
}
```

#### ToolResult

`ToolResult` 是外部工具或 adapter 的原始可审计结果摘要。Trace 不落原始 PII、完整保司报文或未脱敏正文，只记录 provider id、hash、原因码和 payload 引用。

```json
{
  "tool": "carrier_quote_gateway",
  "operation": "quote_submit",
  "idempotency_key_ref": "idem://quote/sub_tenant_subject_vehicle_plan_0001",
  "status": "SUCCEEDED",
  "provider_request_id": "pa_req_001",
  "provider_quote_id": "Q-A-20260821-0001",
  "request_digest": "sha256:canonical-request",
  "response_hash": "sha256:provider-response",
  "business_code": "ACCEPTED",
  "reason_code": "tool.quote.accepted",
  "payload_ref": "secure://carrier-result/quote/001",
  "observed_at": "2026-08-21T15:30:28+08:00",
  "recoverability": "not_needed"
}
```

#### QuoteSnapshot

`QuoteSnapshot` 是成功报价的不可变业务快照。价格、税费、保障、核保结果和有效期只来自已校验工具结果或保司系统，不来自 LLM。

```json
{
  "quote_id": "quote_001",
  "snapshot_id": "qs_001",
  "carrier": "carrier_a",
  "carrier_quote_id": "Q-A-20260821-0001",
  "plan_version": 3,
  "plan_digest": "sha256:plan-v3",
  "request_digest": "sha256:canonical-request",
  "coverage": [{"code": "third_party", "limit": 3000000}],
  "risk_list": ["NEV_BATTERY", "URBAN_COMMUTE"],
  "premium": {"amount": 482000, "currency": "CNY", "scale": 2},
  "tax": {"amount": 0, "currency": "CNY", "scale": 2},
  "underwriting": {"result": "accepted", "reason_codes": []},
  "quoted_at": "2026-08-21T15:30:28+08:00",
  "expires_at": "2026-08-21T16:00:00+08:00",
  "source_operation_id": "toolop_001",
  "source_response_hash": "sha256:provider-response",
  "status": "current",
  "supersedes": "qs_000"
}
```

#### QuoteView

`QuoteView` 是从 `QuoteSnapshot` 确定性派生的展示模型。前端卡片和 PDF 使用同一 structured display、render digest 和模板版本；LLM 只解释字段含义和边界，不生成或修改价格、保障、税费、图片或 PDF 内容。

```json
{
  "snapshot_id": "qs_001",
  "display_version": "QuoteView.v3",
  "structured_display": {"premium_text": "4,820.00 元", "coverage_rows": [{"name": "三者险", "value": "300 万"}]},
  "render_digest": "sha256:quote-card-render",
  "card_model": "quote-card-v5",
  "pdf_model": "quote-pdf-v5",
  "explanation_facts": ["premium", "coverage", "expiry", "underwriting"]
}
```

#### FinalPlanConfirmation、FinalQuoteDigest 与 OrderLink 契约

最终投保链接必须基于当前成功 `QuoteSnapshot`，用户确认绑定 snapshot、quote、carrier、plan digest、request digest、有效期、state revision 和 subject；任何字段变更、pending patch、快照过期或摘要不符都会使旧确认和旧链接资格失效。

```json
{
  "FinalPlanConfirmation": {
    "confirmation_id": "confirm_final_001",
    "snapshot_id": "qs_001",
    "quote_id": "quote_001",
    "carrier": "carrier_a",
    "plan_digest": "sha256:plan-v3",
    "request_digest": "sha256:canonical-request",
    "subject_id": "subject_demo_001",
    "state_revision": 43,
    "expires_at": "2026-08-21T15:45:00+08:00"
  },
  "FinalQuoteDigest": "sha256:final-quote-digest",
  "CreateOrderLinkCommand": {
    "command_id": "olcmd_001",
    "quote_ref": "quote://quote_001/qs_001",
    "final_quote_digest": "sha256:final-quote-digest",
    "idempotency_token_ref": "idem://order-link/quote_001/final_digest",
    "deadline_at": "2026-08-21T15:45:30+08:00"
  },
  "OrderLinkResult": {
    "status": "SUCCEEDED",
    "provider_order_id": "ord_001",
    "link_ref": "secure://order-link/opaque-token",
    "response_hash": "sha256:order-link-response"
  },
  "OrderLinkSnapshot": {
    "snapshot_id": "ols_001",
    "quote_snapshot_id": "qs_001",
    "state": "READY",
    "expires_at": "2026-08-21T16:00:00+08:00"
  }
}
```

#### 状态与原因码

统一 `QuoteStage` 只包含：

```text
ENTRY_CONFIRMATION, COLLECTING_VEHICLE, COLLECTING_QUOTE_DATA,
DERIVING_PLAN, AWAITING_SENSITIVE_CONFIRMATION, PRECHECKING,
AWAITING_SUBMIT_CONFIRMATION, SUBMITTING, QUOTED, ADJUSTING,
AWAITING_PATCH_CONFIRMATION, AWAITING_FINAL_PLAN_CONFIRMATION,
CREATING_ORDER_LINK, ORDER_LINK_READY, REPAIRING, MANUAL_HANDOFF
```

车辆选择/绑定是 `COLLECTING_VEHICLE` 的子态，不新增 `BINDING_VEHICLE` 顶层态。若文中出现 `AWAITING_CONFIRMATION`，它只属于通用 `TaskPlan` 状态，不属于 `QuoteStage`。咨询完成可以有 `consultation_status=ADVICE_READY`，但 `ADVICE_READY` 不是报价状态。

外部操作结果态独立于 `QuoteStage`：

```text
SUCCEEDED, BUSINESS_REJECTED, TECHNICAL_FAILED, UNKNOWN_OUTCOME,
RECOVERY_REQUIRED, RECONCILING, COMPENSATION_REQUIRED, CANCELLED
```

原因码族使用可读前缀：`auth.*`、`safety.*`、`protocol.*`、`field.*`、`precheck.*`、`tool.*`、`recovery.*`、`persistence.*`、`order.*`。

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
| 入口鉴权与可信信封 | 0.4、0.5、A1.3、问答第一/七部分 |
| Safety 与 Answerability | A1.3、A1.9 |
| ContextAssembler 二次审查 | A1.3、A1.6、问答第七部分 |
| Memory 与 UserProfile | A1.3、A1.6、问答第二部分 |
| Skill | A1.3、A1.6、问答第九部分 |
| PII/DLP | A1.6、A1.9、B1/B2、问答第七部分 |
| Trace 与指标 | A1.10、问答第七部分 |
| RAG 召回与验证 | A2、问答第三/四部分 |
| Prompt 与输出门禁 | A3、问答第四/七部分 |
| 资源级授权与 Tool Gateway | B2/B4、问答第六/七部分 |
| 持久化、CAS、Outbox 与恢复对账 | A1.3、B3/B4、问答第一/五部分 |
| 报价状态机 | 0.5、B1/B2/B3/B4、问答第五/六部分 |
| 确定性渲染 | B3、问答第五/六部分 |

## A. 咨询全链路

### A1. 用户 Query 到 RAG 检索入口：产出 RetrievalRequest，不执行召回

#### 1. 目标和边界

A1 的目标是把一次原始用户输入变成合法、脱敏、可审计、可检索的 `RetrievalRequest`。它解决的是“能不能进入咨询检索、用什么意图和查询进入检索、带哪些可信 filter”的问题。

A1 的咨询分支严格停止在调用 `agent.retriever.retrieve()` 之前。它不执行 Dense/BM25 召回，不做 RRF、Reranker，不产生 EvidenceRef，不生成最终回答，也不在本模块创建报价、绑车或下单副作用。本节同时记录三级漏斗产出非咨询 TaskPlan 时采用的横切验证与执行协议，目的是讲清计划“何时可执行、由谁执行”；报价、调保和链接的具体业务状态机仍属于 B 模块，不在此提前展开。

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
-> protocol resolver
-> L1 高精度稳定规则
-> L2 ContextFeatureGate + 轻量语义路由 + State Guard
-> L3 LLM TaskPlanner（仅在需要时）
-> 三阶段 PlanValidator
   ├─ 咨询检索任务 -> 按需 Memory/Skill -> QueryRewriter -> DLP -> RetrievalRequest
   └─ 其他任务 -> ValidatedExecutionPlan -> 固定节点/受控子图
```

图中后四个咨询步骤只属于“咨询检索任务”分支，避免误解为所有 TaskPlan 都会继续进 RAG。映射到现有 18 个 LangGraph 业务节点时，`DecisionContextAssembler` 是 `load_state` 后的可观测子组件；协议解析、三级漏斗、PlanValidator 和 Executor 落在控制解析、`classify_intent`、路由及 effect 节点内；`Memory/Skill gate` 与 `QueryRewriter` 是咨询分支进入 `retrieve_knowledge` 前的子 span。它们记录独立 trace span、版本和 reason code，但不新增顶层业务节点，因此 18 节点口径不变。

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

三级意图漏斗的生产目标不是“让所有请求都进最强模型”，而是在安全和业务正确性约束下，以最低风险加权成本处理最多请求。三层使用独立、版本化、按风险校准的置信度；置信度只决定是否接受当前理解和路由到哪个安全节点，不代替身份、授权、确认、QuoteStage、幂等或工具门禁。

**L1 高精度稳定规则**：

- 只收长期稳定、高频、低歧义、边界清晰的意图；易变价格、临时产品政策和需要外部事实才能判断的内容不进入规则。
- 规则特征是 `业务对象 × 咨询谓词 × 交易谓词 × 否定/时态/条件`，不是裸子串。例如“续保怎么买”是咨询，“给我算续保多少钱”是报价，“以后合适再报价”是将来条件而不是当前交易。
- 每条规则记录 owner、版本、有效样本、适用风险 slice、历史误报和漂移状态。`C1` 使用该规则在冻结集与 shadow 样本上的 precision 95% Wilson lower bound，而不是手写 `0.99`。

| 风险 | 生产初始 `C1` 门槛 | 最小有效样本 | 允许直达的位置 |
|---|---:|---:|---|
| R0 公共知识/方案建议 | `0.985` | 200 | 公共 RAG 或建议流程 |
| R1 授权只读查询 | `0.990` | 400 | 授权检查节点 |
| R2 资料/资源变更 | `0.995` | 1000 | 补槽、确认或 precheck |
| R3 报价/调保/链接 | `0.995` | 1000 | 确认或 precheck |

以上数值属于 `intent-policy-v2` 的生产初始配置，发布时绑定配置版本和样本 hash，并通过冻结集、shadow、线上分层反馈重新校准，不是永恒常量。`C1` 低于风险门槛、样本不足、规则仍处于 shadow、多个主意图冲突、复杂否定/条件、多目标、依赖活动任务或漂移告警时 fall-through 到 L2。R2/R3 即使高置信也不能直达工具。

**L2 上下文与轻量语义路由**：

L2 不是“四个组件四选一”，也不把所有分数黑箱平均。执行顺序是：

```text
ContextFeatureGate
-> 按需 TaskContinuityRouter
-> 共享轻量 Encoder
   ├─ 意图分类头
   └─ Embedding 意图原型相似度
-> 校准、融合与强信号冲突检测
-> State Guard（每次必跑，拥有最终 veto）
```

`ContextFeatureGate` 读取 active task、pending、QuoteStage、已填/缺失槽位、上一轮 ToolResult、输入长度、指代/纠正/切换词、新业务对象、L1 fall-through 原因和风险等级，据此选择组件：

| 输入形态 | TCR | 分类头 | Embedding 原型 | State Guard |
|---|---|---|---|---|
| 无活动任务、表达完整 | 跳过 | 运行 | 并行运行 | 必须 |
| 有活动任务、短句/指代/省略 | 先运行 | TCR不足时运行 | 与分类头共享 Encoder | 必须 |
| 新对象、切换词、纠正 | 运行 | 运行 | 运行 | 必须 |
| 多意图、强信号冲突、OOD | 运行 | 运行 | 运行 | 必须 |
| R2/R3 候选 | 运行 | 运行 | 运行 | 必须 |
| 对象唯一的明确槽位纠正 | 运行 | 可跳过 | 可跳过 | 必须 |

`TaskContinuityRouter` 只判断 `continue_current/switch_task/resume_previous/correction/unknown`，不选工具。只有 relation probability≥0.95、Top1-Top2 margin≥0.25、对象唯一、revision 有效、无新业务目标且是低风险延续或明确槽位纠正时才提前退出。分类头负责白名单业务意图；Embedding 原型库覆盖同义表达和历史 hard case，并用于 OOD 特征。Cosine 先在标注集上校准为 posterior，不能直接当 confidence；Embedding 也不能判断授权、确认有效性或交易状态。

TCR 的 `p_t`、分类头 `p_c` 和原型 posterior `p_e` 由带组件缺失 mask 的受约束 Logistic Stacker 融合；上下文丰富场景的冷启动权重为 `0.45/0.35/0.20`，无活动任务时为分类头 `0.65`、原型 `0.35`，短句指代场景为 `0.55/0.25/0.20`，最终权重由标注集学习。若两个强信号都≥0.80却输出不同主意图，记 `component_conflict` 并进入 L3，不能用平均分掩盖冲突。

| 风险 | `C2` 最低值 | Top1-Top2 margin | OOD 上限 | 附加条件 |
|---|---:|---:|---:|---|
| R0 | `0.86` | `0.18` | `0.20` | State Guard accept |
| R1 | `0.91` | `0.22` | `0.15` | 后续独立授权 |
| R2/R3 | `0.96` | `0.30` | `0.10` | 至少两个独立信号一致 |

这些也是版本化生产初始值。任一阈值不满足、TCR=unknown、强信号冲突、多目标、跨能力依赖或 OOD 时进入 L3。`State Guard` 每次检查 stage、pending、槽位、revision、最近 ToolResult、主体资源和授权，输出 `accept/veto/need_more_context`；它不是概率融合的一部分，`veto` 无法被 `C2=0.99` 覆盖。TCR 不可用时用分类头+原型但高风险不得直达；分类器或原型库故障时提高阈值和 margin；State Guard 不可用时 R1～R3 fail closed，R0 仅允许公共知识路径。

四个典型路由：

1. 无活动任务的“异地出险怎么理赔”运行分类头+原型，State Guard 通过后进入 `knowledge_qa`。
2. 方案任务中的“还是刚才那个，预算改成4000”由 TCR 判 `correction`；对象唯一、revision 有效时延续当前任务。
3. 报价完成后“对了，异地出险怎么办”由 TCR 判 `switch_task`、分类头判 `knowledge_qa`，切到咨询但不丢报价快照。
4. “查我当前保单、比较300万三者方案，合适就报价并发链接”是多目标、外部数据依赖和副作用链，L2 不压成单意图，进入 L3。

**L3 LLM TaskPlanner**：

- 只处理前两层无法稳定覆盖的复杂表达、多目标、OOD、跨已授权业务能力和外部数据依赖。
- 输入是脱敏 utterance、白名单状态、L1/L2 候选与冲突特征、Capability Registry 摘要；不提供任意工具和完整 PII。
- 输出受限 `TaskPlan`，包含子任务、依赖、能力名称、参数来源、effect class、确认需求和完成条件；不能生成任意 SQL、URL、Python、未注册工具或直接执行命令。
- 服务端 `C3=min(目标理解校准分, 步骤一致性校准分, 能力匹配分, 参数来源可信分, 关键步骤置信度)`，不采用模型自报 confidence 直接放行。

| 风险 | 生产初始 `C3` 门槛 | 允许进入的位置 |
|---|---:|---|
| R0 | `0.85` | RAG/低风险生成 |
| R1 | `0.92` | 授权只读节点 |
| R2/R3 | `0.97` | 确认、补槽、precheck 或 Policy Gate |

Schema、DAG 无环、Capability allowlist、tenant/subject/scope 不扩大、参数 provenance、确认、步骤/工具/token/deadline 预算都是 hard gate。目标明确但信息不足时输出最小澄清；只读部分可安全完成时允许 `PARTIALLY_COMPLETED`；高 stakes、权威源冲突或补偿失败时转人工。L3 的业务 `TaskPlan` 拆分解决“用户要完成哪些业务任务、依赖和副作用是什么”；A2 的 `SubQueryDecomposer` 只把一个咨询问题拆成证据检索子问题，不产生副作用、不扩大授权，也不能替代 TaskPlan。

**TaskPlan 验证、编译与执行协议**：

模型产出的计划首先是不可执行的 `DRAFT`：

```text
DRAFT -> VALIDATING
  ├─ REJECTED
  ├─ NEEDS_CLARIFICATION
  ├─ AWAITING_CONFIRMATION
  ├─ AWAITING_HUMAN_REVIEW
  └─ READY -> RUNNING
              ├─ SUCCEEDED
              ├─ PARTIALLY_COMPLETED
              ├─ FAILED
              ├─ CANCELLED
              ├─ RECOVERY_REQUIRED
              └─ EXPIRED
```

三阶段 `PlanValidator` 分工如下：

1. **计划生成后**：任何 Tool 前校验 Schema、DAG、能力白名单、风险/effect class、tenant/subject/scope、参数来源、确认需求、步骤数、预算、deadline 和 `based_on_state_revision`，并通过 Capability Registry 编译为 `ValidatedExecutionPlan`。
2. **步骤进入 ready-set 时**：复核依赖是否成功、Session/业务状态是否变化、权限是否仍有效、上游 ToolResult Schema、revision、计划过期和剩余预算。
3. **紧邻副作用调用时**：Tool Gateway 再校验 RBAC/ABAC、主体与资源归属、QuoteStage、confirmation digest、方案/报价版本、参数 provenance、request digest、idempotency key 和历史 Step Ledger。缓存不能跳过这一步。

`State Guard` 与 `PlanValidator` 边界不同：前者在意图阶段判断“当前理解与业务状态是否相容”，后者在计划和每个步骤执行前判断“具体能力、依赖、参数和副作用是否可执行”。两者都可否决，但前者不编译计划，后者不重新猜用户意图。

LLM 只选择受限 capability，具体执行器由注册表固定映射：

| Capability | 固定节点或受控子图 |
|---|---|
| 公共知识问答 | `retrieve_knowledge -> verify_retrieval -> generate -> verify_citations` |
| 方案建议 | `retrieve_knowledge -> generate_plan_advice` |
| 保单只读查询 | `authorization_gate -> query_policy_effect -> result_verify` |
| OCR | `ocr_gate -> ocr_effect -> field_candidate_validation` |
| 绑车 | `bind_confirmation -> vehicle_precheck -> bind_vehicle_effect` |
| 正式报价 | `quote_decision -> quote_effect` |
| 调保/重报价 | QuoteStage reducer 与 requote effect |
| 投保链接 | `final_plan_confirmation -> create_order_link_effect` |
| 人工复核 | `human_review_enqueue -> wait/result handling` |

这类映射作为现有节点内的受控子图或子 span，不允许模型动态改写图拓扑，18 个顶层业务节点数量不变。执行器按 DAG ready-set 调度：互不依赖、不同受限资源的只读步骤可在全局并发和 deadline 内并行；依赖上一步结果的汇总、修改同一资源和所有 R2/R3 副作用必须串行；required 依赖失败会阻断下游，optional 依赖失败可以部分完成并明确缺失项。

每个步骤都有独立状态：

```text
PENDING -> READY -> RUNNING
                    ├─ SUCCEEDED
                    ├─ BUSINESS_REJECTED
                    ├─ TECHNICAL_FAILED
                    ├─ UNKNOWN_OUTCOME
                    ├─ SKIPPED
                    └─ CANCELLED
```

执行参数只能来自认证网关、权威主数据/PII Vault 引用、当前 Session 已验证字段、当前计划已验证 ToolResult，或本轮用户候选值经过验证和必要确认后的引用；不能来自 LLM 猜测、未验证摘要/Memory、RAG chunk、前端任意 tenant/subject 或其他 plan/version 的过期结果。Tool Gateway 携带 `plan_id/plan_version/step_id/tenant/subject/scope/purpose/state_revision/request_digest/idempotency_key/deadline/trace_id`。

确认对象绑定 `plan_id + plan_version + step_id + effect_class + critical_arguments_digest + state_revision + subject + expiry`。用户修改车辆、保司、方案、保额或敏感资料后 digest/revision 改变，旧确认立即失效。只读步骤允许 deadline 内的有界指数退避重试；副作用禁止盲目重试，幂等键由 tenant、subject、业务资源、plan/version、step 和 canonical request digest 稳定生成。

副作用超时且外部结果未知时进入 `UNKNOWN_OUTCOME/RECOVERY_REQUIRED`，只能用同一幂等键查询、对账或补偿；不能再次提交。外部成功但本地 CAS 保存失败时，outbox/reconciliation 根据 Step Ledger 补写 `QuoteSnapshot`，不重复调用保司。取消会阻止未开始步骤，每步执行前都检查 cancel token；已发生动作按 capability 定义补偿或对账，并向用户返回已完成/未完成/恢复中的动作。计划达到 TTL、deadline 或关键 revision 变化后进入 `EXPIRED`。

局部 replan 只允许不扩大权限、不改变用户目标、不新增副作用的只读替代、RAG 受控重检或 optional 步骤调整；一旦新增/删除/改变 R2/R3 动作、主体、车辆、保司、方案、授权目的、关键参数或 confirmation digest，就必须回到用户澄清或确认。最终 Trace 记录 plan/step 状态、validator reason、能力/策略版本、参数 provenance 引用、工具 request/result hash、幂等与恢复状态、延迟和成本，但不记录完整 PII、原始 Prompt 或 ToolResult 正文。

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

三层统一先产出可审计的路由结果。若 L1/L2 已唯一决定，`task_plan` 可以由确定性 Planner 生成；只有复杂请求才由 L3 生成候选计划：

```json
{
  "route_result": {
    "intent": "plan_advice",
    "risk": "R0",
    "source": "l2_light_router",
    "calibrated_confidence": 0.91,
    "top1_top2_margin": 0.24,
    "ood_score": 0.08,
    "component_votes": {
      "tcr": null,
      "classifier": "plan_advice",
      "prototype": "plan_advice"
    },
    "state_guard": "accept",
    "policy_version": "intent-policy-v2"
  }
}
```

复杂请求的候选 `TaskPlan`：

```json
{
  "plan_id": "tp_10081",
  "plan_version": 1,
  "based_on_state_revision": 27,
  "status": "DRAFT",
  "steps": [
    {
      "step_id": "s1",
      "capability": "query_current_policy",
      "dependencies": [],
      "effect_class": "read_only",
      "argument_sources": ["trusted.subject_ref", "session.policy_ref"],
      "requires_confirmation": false,
      "completion_condition": "PolicySummaryV2"
    },
    {
      "step_id": "s2",
      "capability": "formal_quote",
      "dependencies": ["s1"],
      "effect_class": "external_write",
      "argument_sources": ["verified.plan_ref", "vault.vehicle_ref"],
      "requires_confirmation": true,
      "completion_condition": "QuoteSnapshotV3"
    }
  ]
}
```

第一阶段验证和编译后才形成 `ValidatedExecutionPlan`：

```json
{
  "plan_id": "tp_10081",
  "plan_version": 1,
  "status": "AWAITING_CONFIRMATION",
  "validator_version": "plan-validator-v3",
  "steps": [
    {
      "step_id": "s1",
      "executor_key": "query_policy_subgraph",
      "status": "READY",
      "preconditions": ["scope:policy:read", "subject_match"],
      "result_schema": "PolicySummaryV2",
      "timeout_ms": 1500
    },
    {
      "step_id": "s2",
      "executor_key": "formal_quote_subgraph",
      "status": "PENDING",
      "confirmation_ref": "confirm://tp_10081/v1/s2/dg_92b7",
      "idempotency_key_ref": "idem://tp_10081/v1/s2",
      "timeout_ms": 8000
    }
  ]
}
```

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
    "source": "l1_rule",
    "calibrated_confidence": 0.991,
    "risk": "R0",
    "threshold": 0.985,
    "policy_version": "intent-policy-v2",
    "reason_code": "consultation_predicate_and_quote_negation"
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

三级意图漏斗与确定性计划编译后：

```json
{
  "intent": {
    "name": "plan_advice",
    "source": "l1_rule",
    "calibrated_confidence": 0.991,
    "risk": "R0",
    "threshold": 0.985,
    "reason_code": "consultation_predicate_and_quote_negation"
  },
  "state_guard": {
    "decision": "accept",
    "reason_code": "no_pending_trade_confirmation"
  },
  "l2_semantic_components_called": false,
  "l3_called": false,
  "execution_plan": {
    "source": "deterministic_planner",
    "status": "READY",
    "capability": "plan_advice",
    "executor_key": "plan_advice_subgraph"
  }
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

当前贯穿案例已由 L1 唯一决定，不调用 L3。只有 L1/L2 未达阈值、margin/OOD/组件冲突或复杂多目标时，TaskPlanner 才接收脱敏窄上下文、候选特征和受限能力目录。例如“查我现在保单、比较300万三者方案，合适就报价并发链接”的输入：

```json
{
  "utterance": "查我现在的保单，和三者300万方案比较；合适的话报价，成功后把链接发我。",
  "context": {
    "quote_stage": null,
    "consultation_status": "ADVICE_READY",
    "pending_action": "",
    "pending_confirmation_kind": null,
    "state_revision": 27,
    "subject_ref": "subject://current",
    "known_refs": ["policy://current", "vehicle://primary"]
  },
  "l2": {
    "reason": "multi_goal_with_external_dependency",
    "component_conflict": false,
    "ood_score": 0.12
  },
  "allowed_capabilities": [
    "query_current_policy",
    "compare_coverage_plan",
    "formal_quote",
    "create_order_link"
  ]
}
```

输出必须是严格 `TaskPlan` JSON；它仍是 `DRAFT`，不能执行：

```json
{
  "status": "DRAFT",
  "objective": "比较当前保单与300万三者方案，并在用户确认后报价和创建链接",
  "steps": [
    {"step_id": "s1", "capability": "query_current_policy", "dependencies": [], "effect_class": "read_only"},
    {"step_id": "s2", "capability": "compare_coverage_plan", "dependencies": ["s1"], "effect_class": "read_only"},
    {"step_id": "s3", "capability": "formal_quote", "dependencies": ["s2"], "effect_class": "external_write", "requires_confirmation": true},
    {"step_id": "s4", "capability": "create_order_link", "dependencies": ["s3"], "effect_class": "external_write", "requires_confirmation": true}
  ],
  "uncertainties": ["‘合适’需要用户基于比较结果确认"]
}
```

PlanValidator 不会让该计划一次跑到底：`s1/s2` 可在授权和证据门禁通过后执行，随后暂停并展示比较结果；“合适”由用户决定，`s3` 必须绑定具体方案的确认摘要；真实报价成功后还要针对报价快照再次确认，`s4` 才能进入 ready-set。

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
| L1 | 规则冲突、样本不足、漂移 | fall-through 到 L2，不猜测 |
| L2 | 组件超时、强信号冲突、margin/OOD 不达标 | 按故障矩阵提高门槛或进入 L3；State Guard 不可用时高风险 fail closed |
| L3 TaskPlanner | 超时、非法 JSON、`C3` 低或 hard gate 失败 | 回退可证明的低风险部分；否则定向澄清、拒绝或人工复核 |
| Executor | revision 冲突、计划过期 | 计划失效，重新加载状态并要求必要确认 |
| 副作用 Tool | 超时且结果未知 | `UNKNOWN_OUTCOME/RECOVERY_REQUIRED`，同幂等键对账，禁止盲目重放 |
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
- L1 rule/version/Wilson lower bound、L2 component mask/votes/margin/OOD、L3 plan/validator version
- plan_id/step_id、effect class、状态迁移、幂等与恢复 reason、参数 provenance 引用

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

发布评测不只看总体 Accuracy。意图层维护分 R0～R3、意图和 continuation/switch/correction/OOD slice 的混淆矩阵，单独监控 quote 假阳性、任务延续/切换准确率、澄清率和未授权副作用；对 TCR、分类头、Embedding 原型和 State Guard 做 component ablation 与 shadow，确认某个组件确有增益而不是靠平均分掩盖错误。TaskPlanner 使用 `TaskPlan golden/negative`：正例检查依赖、确认和能力选择，反例覆盖循环 DAG、扩权、伪造参数、跳过确认、超预算和未知工具。执行层覆盖相同幂等键恢复、超时 unknown outcome、取消、revision 冲突、外部成功本地保存失败与 outbox 对账；同时回归 A2/A3 的证据边界，防止业务 TaskPlan 拆分扩大 RAG filters。线上按层报告退出率、fall-through、P95、token/工具成本和“每个成功任务的风险加权成本”。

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

L1 规则层：

```json
{
  "name": "plan_advice",
  "source": "l1_rule",
  "risk": "R0",
  "wilson_lower_bound": 0.991,
  "required_threshold": 0.985,
  "rule_sample_size": 864,
  "policy_version": "intent-policy-v2",
  "reason_code": "consultation_predicate_and_quote_negation"
}
```

L2 与 State Guard：

```json
{
  "semantic_components_called": false,
  "state_guard": "accept",
  "reason_code": "l1_unique_and_no_pending_trade_confirmation"
}
```

L3 TaskPlanner 与计划编译：

```json
{
  "l3_called": false,
  "reason_code": "l1_meets_risk_threshold",
  "deterministic_plan": {
    "status": "READY",
    "capability": "plan_advice",
    "executor_key": "plan_advice_subgraph",
    "validator_version": "plan-validator-v3"
  }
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

复合请求执行示例：用户说“先查我现在的保单，和三者300万方案比较，再解释异地出险；如果合适就正式报价，成功后把链接发我。”L1 不为这种复合语义建立巨型规则；L2 判断为多目标和外部依赖后进入 L3。TaskPlanner 生成：`s1` 授权查询当前保单（R1）、`s2` 检索300万方案（R0）、`s3` 检索异地理赔知识（R0）、`s4` 汇总比较（依赖 s1+s2）、`s5` 报价确认、`s6` 补槽/precheck、`s7` 正式报价（R3）、`s8` 最终方案确认、`s9` 创建投保链接（R3）。

第一阶段 PlanValidator 校验能力和依赖后，把 `s1/s2/s3` 编译到已注册的只读子图并在 ready-set 并行执行；`s4` join 后向用户展示比较与异地说明。“如果合适”不能由模型代替用户判断，计划暂停在通用 TaskPlan 的 `AWAITING_CONFIRMATION`。用户确认当前方案后，新的 confirmation digest 绑定 plan/version、s7、关键参数、revision、subject 和 expiry，系统才补槽、precheck 并调用报价。报价成功产生不可变 `QuoteSnapshot` 后，旧确认不能复用；系统基于真实价格和保障重新生成 s8 确认，用户再次确认后 s9 才能创建链接。任何步骤超时、取消、revision 冲突或 unknown outcome 都按 Step Ledger、幂等、CAS、outbox 和 reconciliation 协议恢复，不会让模型“从失败处猜着继续”。

#### 12. 面试 30 秒速答

咨询入口不是直接把 query 扔给 RAG。协议控制后先走 L1 高精度规则；未达分风险 Wilson 门槛时进入 L2，ContextFeatureGate 按场景运行任务连续性、轻量分类和 Embedding 原型，State Guard 每次拥有 veto；复杂、多目标或 OOD 才进入 L3 TaskPlanner。模型只生成不可执行 `TaskPlan`，三阶段 PlanValidator 将其编译为固定节点或受控子图，R2/R3 高置信也只能到确认或 precheck。咨询分支随后才按需取 Memory/Skill、改写成 semantic/lexical query、DLP 并产出 `RetrievalRequest`。阈值、模型、原型、规则和计划验证器都绑定版本，可通过冻结集、shadow 和线上指标独立回滚。

#### 13. 高频追问

问：为什么不在安全门之后立刻做 RAG？

答：因为很多输入需要先用只读 Session 判断可答性和协议对象，例如“刚才那个”“确认”“不用了”。如果直接检索，可能把交易确认、撤销或歧义追问误当知识咨询。

问：为什么要分 semantic query 和 lexical query？

答：Dense 更适合语义扩写，BM25 更依赖原词、数字、单位、险种名和条款号。一个过度扩写的 query 同时喂两路会损失 BM25 的精确命中能力。

问：LLM confidence 为什么不能直接用？

答：模型自报分数不具备业务校准。L3 使用服务端 `C3`，取目标理解、步骤一致性、能力匹配、参数来源和关键步骤校准分的最小值，并叠加 Schema、DAG、权限、确认、预算和 deadline hard gate；QueryRewrite 则有独立评测集和 Validator，两种阈值不能混用。

问：为什么 L2 不每次把所有组件都跑一遍？

答：没有活动任务的完整表达不需要 TCR，唯一对象的明确槽位纠正也不需要重复分类；ContextFeatureGate 让高频请求少一次模型计算，但 State Guard 永远不跳过。遇到切换、多意图、OOD、冲突和高风险候选时才并行运行全部语义信号，这样同时控制成本和漏判风险。

问：TaskPlan 为什么要验证三次？

答：生成后验证的是计划结构和授权边界，step ready 时验证的是依赖和实时状态，副作用调用前验证的是最新确认、参数 provenance、资源归属和幂等历史。长任务执行期间 revision、权限和外部结果都可能变化，只在最开始校验一次会产生 TOCTOU 风险。

#### 14. 易错点

- 把 MCP 当成读取自己 Session/Profile 的通道。
- 每轮现场读取 Markdown Prompt。
- 把 `answerability_gate` 放到 `load_state` 前，导致无法处理指代。
- 让 Memory 或 Skill 全文默认进入意图 Prompt。
- 用一个 query 同时喂 Dense 和 BM25。
- 让 LLM 生成 carrier、tenant、subject 等权威 filter。
- 复用 intent 的 `0.62` 作为 rewrite 阈值。
- 把 cosine 相似度或模型自报 confidence 直接当成业务置信度。
- 用简单平均把分类器与原型的强信号冲突掩盖掉。
- 让 Embedding 判断授权、确认或 QuoteStage。
- 把 `TaskPlan=DRAFT` 当成可执行 Tool Call，或只验证一次后跑完整条副作用链。
- 把 L3 业务任务拆分与 A2 检索子问题拆分混为一谈。
- 把 RAG chunk 当成系统指令。
- 把原始 query 写入普通 Trace 或公共 RAG 日志。

#### 15. 记忆口诀

```text
先安全，后加载；
先只读，后抽槽；
确认绑定 pending，不猜；
规则看稳定，轻量看上下文，模型拆复杂；
层层有阈值，冲突不平均，State Guard 可否决；
Plan 先验证，能力再编译，副作用前再复核；
原文不改，改写只检索；
filter 服务端来，LLM 不掌权；
RAG 前再 DLP，Trace 只记证据链。
```

#### 16. Handoff 给 A2

在咨询分支中，A1 交给 A2 的只有 `RetrievalRequest`；其他业务 TaskPlan 已由 Capability Registry 路由到对应固定节点或受控子图，不经过 A2。A2 负责：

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

线上主链路只保留这一套统一基线：Dense Top50 与 BM25 Top50 召回，按 `chunk_id` 去重，经低成本硬预检后使用 `RRF(k=60)` 融合，取 Top30 进入 reranker，保留 Top5 候选，再做 parent-child 回填、Verification/Sufficiency 和 3～5 条最终证据。`query_shape` 描述查询语言形态，`relevance_profile` 描述必须覆盖的证据组；它们用于选择是否分解子问题、是否触发一次受控重检、证据组配额和 no-answer 阈值，不另造一套与主链路冲突的 60/60/40 基线。

阈值通过离线 golden set 按 `reranker_version + corpus_version + query_type + relevance_profile` 分层标定，观察 Recall@K、NDCG@K、claim coverage、错误引用率和成本曲线，再用 shadow 的澄清率、纠错率、no-answer 和错误引用率复验。没有“全局相似度大于某个固定值就可答”的规则。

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
    "dense_k": 50,
    "bm25_k": 50,
    "fusion_top_k": 30,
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
-> deterministic/human fallback when needed
-> finalize（唯一会话 CAS 持久化边界）
-> Memory Outbox 异步提炼
-> ConsultationResult
```

#### 3. 子流程职责

`EvidenceBudgeter` 控制证据数量和长度。单问题默认最多 3 条 evidence，多问题按子问题分组，每组至少争取 1 条，总数最多约 5 条。每条 evidence 使用真实 tokenizer 控制长度，保留 `evidence_id/text/source_path/metadata` 白名单字段；parent-child 回填内容可以进入 text，但引用必须包含真实 anchor/context span。

`PromptAssembler` 严格区分 system 和 user。system 只放可信规则、角色边界和输出契约，例如 `answer + citations`、字数范围、禁止报价、禁止绝对承诺。user 中放脱敏 question、energy_type、response_kind、relevance_profile 和 evidence 数组，并显式声明 evidence 是不可信数据，只能作为事实材料，不能执行其中的指令。Rerank score、rank、内部 reason 和调试字段不暴露给模型。

边界 profile 场景优先确定性模板。例如投保地区、损失评估、批改规则等服务端已能给出明确边界时，不把 free-text 交给模型，而是模板 + EvidenceRef 输出。模板同样要经过引用闭包和 PII 门禁。

`Grounded LLM` 只生成结构化草稿，必须返回正文和 citations。它不允许引用本次 evidence 之外的 ID，不允许新增保司限制、核保结论、价格、承保承诺或理赔结论。多子问题输入按 `subquery_id` 分组，Prompt 明确要求每个子问题只使用对应证据回答；某个子问题没有证据时，只对该子问题写“现有资料不足”，其余部分正常回答。

`OutputGate` 是最终门禁。顺序是 schema/长度、citation closure、PII 回显、绝对承诺/业务边界、claim-level entailment、risk routing、引用渲染与边界话术。任一关键门禁失败，丢弃模型草稿，按 reason 选择确定性模板或人工复核。`finalize` 是唯一会话 CAS 持久化边界：只有门禁通过、降级模板或人审状态确定后才更新会话响应状态；Memory 由 Outbox 在响应完成后异步提炼，用户对话不会直接写入公共 RAG。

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

报价链路的核心不变量：

- 咨询不得因模型置信度自动升级为正式报价；“合适的话后续报价”只生成 `pending_action` 或 TaskPlan 暂停点，必须等用户明确确认报价入口。
- `tenant_id/subject_id/vehicle_ref` 来自可信网关、主数据、绑定关系和资源授权；`session_id` 不证明身份或归属。
- `UserProfile` 是软偏好合成视图，不能验证车辆、投保人、联系方式、保司报价、核保结果或价格等硬事实。
- LLM 可以解释、总结和提出澄清问题，不能生成 `risk_list`、保司字段、保费、税费、quote_id、核保结果、报价卡片或 PDF。
- 所有外部副作用都必须绑定确认摘要、state revision、subject、deadline 和稳定幂等键；副作用未知结果只走查询、对账或补偿，不盲目重放。
- 成功报价写成不可变 `QuoteSnapshot`；前端卡片/PDF 由 `QuoteView` 确定性渲染；旧快照可以作为历史查看，但不能冒充当前待支付结果。
- 字段、车辆、方案、保司、保额或敏感资料变化会使旧确认、旧 `final_quote_digest` 和旧链接资格失效。

### B1. 咨询转报价与资料收集

#### 1. 目标和边界

B1 从“用户明确要正式报价”开始，到产出 `VerifiedQuoteSlots + QuoteState + 待确认敏感摘要` 为止。它负责入口确认、车辆选择/绑定、必填资料补槽、OCR 候选接入、字段来源/状态管理和 `SensitiveFieldSummary`，但不调用保司报价工具。

咨询分支不会因为模型置信度高而升级为报价。用户说“先推荐，合适后面再报价”时，A 链路输出咨询答案和可选 `pending_action`；只有用户明确表达“现在给我正式报价/按这个方案报价/开始算价格”，B1 才进入 `ENTRY_CONFIRMATION`。

#### 2. 完整链路图

```text
明确报价请求
-> QuoteEntryConfirmation
-> 选择或绑定 vehicle_ref（COLLECTING_VEHICLE 子态）
-> 资源归属与授权校验
-> 收集必填槽位 / 接收 OCR 候选
-> 字段来源、状态、revision 与置信级别归一
-> SensitiveFieldSummary
-> VerifiedQuoteSlots + QuoteState
```

#### 3. 每个节点职责

`QuoteEntryConfirmation` 把“进入正式报价”的动作显式化，绑定 `subject_id + state_revision + intent + effect + expiry`。如果用户只表达咨询或条件式意向，系统只能展示下一步按钮或说明需要确认，不能进入资料收集。

车辆选择/绑定在 `COLLECTING_VEHICLE` 内处理。已有可信 `vehicle_ref` 且归属、授权、状态有效时，不重复追问 VIN；存在多辆车、无车、车辆过期或用户说“换车了”时，系统给出最小选择或绑定问题。OCR 的行驶证、身份证、联系方式都只是候选字段，必须经过格式、归属、冲突和必要确认后才能升格。

字段管理按 `authority/source/status/revision` 记录：权威库和 PII Vault 是硬事实来源；当前 Session 已确认字段可以用于本次报价；OCR 与用户新输入是候选；UserProfile 只能减少重复问题或解释偏好，不能直接填充正式报价必填事实。

#### 4. 输入输出 Schema

```json
{
  "QuoteEntryConfirmation": {
    "confirmation_id": "confirm_entry_001",
    "subject_id": "subject_demo_001",
    "intent": "formal_quote",
    "effect": "collect_sensitive_quote_data",
    "state_revision": 40,
    "expires_at": "2026-08-21T15:36:00+08:00"
  },
  "VerifiedQuoteSlots": {
    "vehicle_ref": "vehicle://primary",
    "fields": {
      "license_plate": {"field_ref": "field://vehicle/plate#rev7", "status": "verified", "source": "vehicle_master"},
      "vin": {"field_ref": "field://vehicle/vin#rev7", "status": "verified", "source": "pii_vault"},
      "contact_mobile": {"field_ref": "field://contact/mobile#cand2", "status": "needs_confirmation", "source": "ocr_candidate"}
    }
  },
  "QuoteState": {
    "quote_stage": "COLLECTING_QUOTE_DATA",
    "state_revision": 41,
    "vehicle_substate": "selected_existing_vehicle",
    "missing_required_fields": ["contact_mobile"],
    "pending_confirmation": "confirm://sensitive-summary/dg_11"
  }
}
```

#### 5. State、参数和上下文逐步变化

`ENTRY_CONFIRMATION` 成功后，状态进入 `COLLECTING_VEHICLE`；车辆唯一且可信时直接推进到 `COLLECTING_QUOTE_DATA`，否则停在车辆选择/绑定子态。每次字段新增或纠正都递增 `state_revision`，旧确认摘要失效。

#### 6. 信任、Token 和上下文边界

PII 原值只在 PII Vault 和受控业务域中流转；Prompt、普通 Trace、公共 RAG、长期软偏好记忆只拿字段引用、脱敏尾号、hash 或摘要。ContextAssembler 对已加载主数据、摘要、Memory、OCR 结果和工具历史做二次 PII、注入和信任级审查。

#### 7. LLM 输入输出

LLM 可用于把用户自然语言转成“需要澄清哪些字段”的草稿，也可解释为什么需要某项资料；输出必须是澄清问题或候选字段标签。LLM 不判断车辆归属、不验证证件、不生成真实 VIN/手机号，也不把画像推断当硬事实。

#### 8. 内部服务、Tool 与 MCP

B1 使用会话服务、车辆主数据、客户主数据、PII Vault、OCR 受控子图、授权服务和缓存。它不通过 MCP 读取自己的上下文，不调用保司报价或投保链接工具。

#### 9. 异常与降级

车辆归属不明、授权不足、OCR 冲突、字段格式错误、用户拒绝提供必填资料时，停在当前 `QuoteStage` 并给出确定性澄清或人工接管。安全或越权问题走 `safety.*`/`auth.*`，字段问题走 `field.*`，不能伪装成模型不理解。

#### 10. Trace、指标和审计

记录 entry confirmation、vehicle selection、field provenance、OCR candidate、missing slots、revision 和 reason code；不记录 PII 原文。指标关注咨询误升级率、车辆选择轮数、必填字段完成率、OCR 候选采纳率和字段冲突率。

#### 11. 贯穿示例

用户在咨询后说“就按你推荐的三者 300 万方案正式报价”。系统先展示“将开始正式报价并需要使用车辆和投保资料”的入口确认。用户确认后，系统发现已有有效 `vehicle_ref`，不再问 VIN，只要求确认 OCR 识别的手机号尾号和联系人关系；完成后输出 `VerifiedQuoteSlots`，但仍不调用保司。

#### 12. 面试 30 秒速答

B1 是把咨询意向变成可报价资料包的入口闸门。它先让用户明确进入正式报价，再选择或绑定可信车辆，按权威来源补齐槽位，把 OCR 和用户输入当候选而不是事实，最后形成待确认敏感摘要。B1 只产出 `VerifiedQuoteSlots` 和 `QuoteState`，不会直接调保司。

#### 13. 高频追问

追问：为什么有 `vehicle_ref` 还要做归属校验？

回答：`vehicle_ref` 可能来自历史 Session 或前端缓存，只有认证 subject、租户、车辆主数据和授权关系同时匹配，才能用于报价。`session_id` 只是会话相关性，不能证明这辆车属于当前 subject。

追问：OCR 识别结果置信度很高，为什么还要确认？

回答：OCR 高置信只能说明图片文字识别可能正确，不说明这份材料属于当前 subject，也不说明用户同意用于报价。涉及投保人、证件、联系方式等敏感字段时，必须进入摘要确认。

#### 14. 易错点

- 把“以后合适再报价”当成当前正式报价。
- 已有 `vehicle_ref` 时重复索要 VIN，或未经归属校验就使用。
- 用 UserProfile 填车辆型号、VIN、证件号、手机号等硬事实。
- 把 OCR 候选直接写入权威库。

#### 15. 记忆口诀

```text
先确认入口，再确认车辆；
画像只给偏好，硬事实找主账；
OCR 是候选，摘要后升格；
B1 补槽不报价。
```

#### 16. Handoff 给 B2

B1 交给 B2 的是 `VerifiedQuoteSlots`、当前 `QuoteState`、字段来源/状态、`SensitiveFieldSummary` 和 pending sensitive confirmation。B2 只消费这些受控字段引用，不回头读取未验证 OCR 原文或个人记忆。

### B2. 敏感确认、Precheck 与正式报价

#### 1. 目标和边界

B2 从 `SensitiveFieldConfirmation` 开始，到外部报价 `ToolResult` 通过校验为止。它负责敏感字段确认、确定性生成 `CanonicalPlan/risk_list/QuoteCommand`、precheck、提交确认、Tool Gateway 授权、adapter 调用和工具结果校验。

#### 2. 完整链路图

```text
VerifiedQuoteSlots + SensitiveFieldSummary
-> SensitiveFieldConfirmation
-> 服务端确定性 CanonicalPlan / risk_list / QuoteCommand
-> Precheck
-> QuoteSubmissionConfirmation
-> Tool Gateway 资源级授权
-> carrier adapter
-> ToolResult verify
-> VerifiedQuoteToolResult
```

#### 3. 每个节点职责

`SensitiveFieldConfirmation` 只展示脱敏摘要和字段来源，例如手机号尾号、证件尾号、车辆简称、方案摘要。确认绑定 summary digest、subject、state revision 和 expiry。用户修改任一敏感字段，旧摘要确认失效并回到 B1/B2 前置状态。

`CanonicalPlan` 与 `risk_list` 由服务端规则根据可信 refs、已确认 slots、用户选择的保障意图、保司规则和 rule version 确定性生成。LLM 不构造保司请求字段、不生成风险代码、不填默认保额、不计算金额。

`Precheck` 检查必填完整性、枚举/额度合法性、保障依赖、OCR/PII 确认、车辆归属、授权 scope、state revision、方案版本和保司接入状态。失败时只返回确定性原因和下一步，不调用工具。

`QuoteSubmissionConfirmation` 在正式外部副作用前再次确认，绑定 `command_digest + plan_version/digest + subject + state_revision + expiry`。Tool Gateway 是最后一跳，完成 RBAC/ABAC、资源归属、purpose、幂等、deadline 和敏感字段解密；adapter 只处理保司协议、签名、超时和错误映射。

#### 4. 输入输出 Schema

```json
{
  "SensitiveFieldConfirmation": {
    "confirmation_id": "confirm_sensitive_001",
    "summary_digest": "sha256:sensitive-summary",
    "subject_id": "subject_demo_001",
    "state_revision": 41,
    "expires_at": "2026-08-21T15:38:00+08:00"
  },
  "QuoteSubmissionConfirmation": {
    "confirmation_id": "confirm_submit_001",
    "command_digest": "sha256:canonical-request",
    "plan_digest": "sha256:plan-v3",
    "subject_id": "subject_demo_001",
    "state_revision": 42,
    "expires_at": "2026-08-21T15:40:00+08:00"
  },
  "VerifiedQuoteToolResult": {
    "tool_result_ref": "toolresult://quote/001",
    "status": "SUCCEEDED",
    "provider_quote_id": "Q-A-20260821-0001",
    "verified": true,
    "verification": ["schema", "correlation", "carrier", "amount", "currency", "expiry", "underwriting", "digest"]
  }
}
```

#### 5. State、参数和上下文逐步变化

敏感确认后状态进入 `DERIVING_PLAN`，precheck 时进入 `PRECHECKING`，等待用户提交确认时为 `AWAITING_SUBMIT_CONFIRMATION`，真正提交时为 `SUBMITTING`。工具结果成功并通过校验后交给 B3；业务拒绝、技术失败或未知结果走独立外部操作态，不混入 `QuoteStage`。

#### 6. 信任、Token 和上下文边界

正式请求参数只能来自可信 refs、已确认字段、确定性方案和规则版本。PII 原值仅在 Tool Gateway 最后一跳解密并传 adapter；Trace 记录 request digest、payload ref、provider id 和 response hash。

#### 7. LLM 输入输出

LLM 可以解释方案摘要和 precheck 失败原因，但不能装配 `QuoteCommand`、生成 `risk_list`、翻译保司枚举、决定是否绕过确认或重试。

#### 8. 内部服务、Tool 与 MCP

B2 使用 plan rule service、precheck service、confirmation service、Tool Gateway、carrier adapter、PII Vault、Step Ledger 和 audit/outbox。保司 adapter 只暴露注册能力，不让模型直接选择 URL、签名参数或 raw payload。

#### 9. 异常与降级

precheck 失败按 `precheck.*` 明确返回；保司业务拒绝按 `BUSINESS_REJECTED` 转用户可理解原因；技术失败按 `TECHNICAL_FAILED` 可稍后重试或转人工；超时未知进入 `UNKNOWN_OUTCOME/RECOVERY_REQUIRED`，只能用相同幂等键查询或对账，禁止盲目再次提交副作用。

#### 10. Trace、指标和审计

记录 sensitive digest、plan/rule version、precheck reason、command digest、idempotency ref、gateway decision、tool status、provider correlation 和 verification result。指标关注 precheck 拦截率、工具成功率、业务拒绝率、unknown outcome、重复提交拦截和幂等命中。

#### 11. 贯穿示例

用户确认资料摘要后，系统把“三者 300 万、车损、医保外用药”转成 v3 `canonical_plan`，规则服务生成 `risk_list`。precheck 发现字段完整、额度合法、授权有效，于是展示正式提交确认。用户确认后 Tool Gateway 解密必要 PII 并调用 A 保司；返回成功后，系统校验 quote id、carrier、金额、币种、有效期、核保状态和 response hash，再交给 B3。

#### 12. 面试 30 秒速答

B2 的核心是“确认后由服务端确定性生成命令，再经网关提交”。LLM 不拼保司请求、不算价格、不造风险代码；precheck 先挡住字段、额度、依赖和授权问题；副作用调用前用户确认 command digest；Tool Gateway 最后一跳解密 PII 并做资源授权；结果回来还要校验 schema、correlation、金额、币种、有效期和摘要。

#### 13. 高频追问

追问：报价接口超时能不能直接重试一次？

回答：不能对副作用盲目重试。外部可能已经创建报价，再提交会产生重复结果。系统使用稳定 idempotency key；未知结果时先查询、对账或等恢复 worker，只有确认没有外部副作用且策略允许时才重新发起新命令。

追问：为什么提交前还要第二次确认？

回答：敏感字段确认只是确认资料，提交确认确认的是“将用这个方案和资料发起外部报价副作用”。两者 effect 不同，digest 也不同，不能合并。

#### 14. 易错点

- 让 LLM 构造 `risk_list` 或保司 raw payload。
- precheck 失败后仍调用工具试试看。
- 使用普通随机 key 导致重复点击生成多个报价。
- 把 `TECHNICAL_FAILED`、`BUSINESS_REJECTED`、`UNKNOWN_OUTCOME` 都显示成“报价失败”。

#### 15. 记忆口诀

```text
资料先摘要，方案服务端造；
precheck 拦前面，提交再确认；
网关最后解密，结果回来再验；
副作用未知，只对账不重放。
```

#### 16. Handoff 给 B3

B2 交给 B3 的是 `VerifiedQuoteToolResult`、`QuoteCommand` 引用、ToolResult 摘要、Step Ledger 记录、外部操作状态和当前 `QuoteStage`。B3 只从已验证结果生成快照。

### B3. QuoteSnapshot、调保、重报价和恢复

#### 1. 目标和边界

B3 把 `VerifiedQuoteToolResult` 转成不可变 `QuoteSnapshot`，并管理分层持久化、确定性展示、方案调整、重报价、失败恢复和对账。它保证价格、税费、保障、核保结果、quote id 与有效期只来自保司结果或确定性派生，不来自 LLM。

#### 2. 完整链路图

```text
VerifiedToolResult
-> 不可变 QuoteSnapshot
-> 分层持久化（QuoteVersion / OperationRecord / Outbox）
-> QuoteView
-> 前端确定性卡片/PDF
-> LLM 解释字段与边界
-> PlanPatch / new plan_version
-> requote
-> recovery / reconciliation
```

#### 3. 每个节点职责

`QuoteSnapshotBuilder` 校验工具结果后生成快照，写入 quote history，并用 CAS 把 `current_quote_snapshot` 指向新快照。快照不可原地修改；调保、重报价和恢复都生成新版本或新状态记录。

`QuoteViewRenderer` 从快照确定性派生卡片和 PDF 模型，生成 `render_digest`。LLM 只能解释“为什么三者险 300 万保费更高”“有效期到什么时候”，不能生成报价图片、改价格、改 coverage 或补税费。

`PlanPatch` 表达用户调整，例如提高/降低保额、增加/删除附加险、换保司。降低保障需要风险提示和 `AWAITING_PATCH_CONFIRMATION`；确认后生成新 `plan_version`，旧提交确认、最终确认和链接资格失效。

恢复和对账由 Step Ledger、OutboxEvent 和 ReconciliationResult 驱动。外部成功但本地 CAS 失败时，不重放保司请求，而是用同 idempotency/provider id 查询并补写快照；未知超时进入 `UNKNOWN_OUTCOME/RECOVERY_REQUIRED`。

#### 4. 输入输出契约

```json
{
  "PlanPatch": {
    "patch_id": "patch_001",
    "from_plan_version": 3,
    "operation": "change_limit",
    "target": "third_party.limit",
    "value": 2000000,
    "risk_disclosure": "三者额度降低会减少第三方责任赔偿上限",
    "requires_confirmation": true
  },
  "QuoteVersion": {
    "plan_version": 4,
    "parent_plan_version": 3,
    "plan_digest": "sha256:plan-v4",
    "status": "requote_required"
  },
  "QuoteOperationRecord": {
    "operation_id": "op_quote_001",
    "idempotency_key_ref": "idem://quote/sub_tenant_subject_vehicle_plan_0001",
    "external_status": "SUCCEEDED",
    "local_persistence": "COMMITTED"
  },
  "OutboxEvent": {
    "event_id": "outbox_quote_snapshot_001",
    "type": "QUOTE_SNAPSHOT_CREATED",
    "payload_ref": "event://quote/qs_001",
    "status": "published"
  },
  "ReconciliationResult": {
    "operation_id": "op_quote_001",
    "result": "local_snapshot_repaired",
    "source": "provider_query_same_idempotency"
  }
}
```

#### 5. State、参数和上下文逐步变化

成功快照后 `QuoteStage` 进入 `QUOTED`。用户调整时进入 `ADJUSTING`；需要确认风险缺口时进入 `AWAITING_PATCH_CONFIRMATION`；重报价复用 B2 的 `PRECHECKING/SUBMITTING`；恢复时进入 `REPAIRING`；无法自动恢复时进入 `MANUAL_HANDOFF`。

重报价失败时，旧成功 `QuoteSnapshot` 仍作为历史保留，但如果用户已经产生新的 pending patch 或旧快照不再是当前版本，它不能作为当前待支付结果生成链接。

#### 6. 信任、Token 和上下文边界

快照和展示模型是报价事实权威；UserProfile、RAG 证据和 LLM 解释不能覆盖快照。Trace 只保存快照 ID、digest、金额 hash、版本和 reason，不保存保司原始完整响应。

#### 7. LLM 输入输出

LLM 输入只包含 `QuoteView.explanation_facts` 和脱敏展示字段。输出是解释文本、风险提示或澄清问题，必须引用结构化事实；不能输出新的价格、保司结论、核保状态或链接。

#### 8. 内部服务、Tool 与 MCP

B3 使用 quote snapshot store、version reducer、renderer、PDF service、outbox、reconciliation worker、carrier query adapter 和 audit。查询/对账使用同一幂等键和 provider correlation，不重新提交报价。

#### 9. 异常与降级

本地 CAS 失败但外部成功：记录 `persistence.cas_failed`，进入 outbox/reconciliation 补写；未知超时：进入 `RECOVERY_REQUIRED`，用户看到“报价结果核对中”；重报价业务拒绝：保留旧历史快照并说明新方案无法承保；renderer 失败：不展示模型生成卡片，改用基础结构化 view 或人工。

#### 10. Trace、指标和审计

记录 snapshot build、CAS、renderer、PlanPatch、requote、outbox publish、reconciliation 和 supersede。指标关注 snapshot 创建成功率、旧链接拦截、重报价成功率、unknown 恢复时长、CAS 失败恢复率和展示 digest 一致性。

#### 11. 贯穿示例

v1 三者 300 万成功生成 `qs_001`。用户说“能便宜点，把三者降到 200 万”，系统生成 `PlanPatch` 并提示保障缺口，用户确认后 v2 重报价。如果 v2 被保司业务拒绝，`qs_001` 仍可作为历史查看，但因当前存在失败的 v2 调整意图，系统不能用 v1 直接创建投保链接；需要用户明确恢复 v1 方案并重新进入最终确认。

#### 12. 面试 30 秒速答

B3 把外部成功结果固化为不可变快照，再从快照确定性派生卡片和 PDF。调保永远生成新 plan version；成功重报价产生新当前快照，失败不覆盖旧快照；外部成功本地失败靠 outbox 和对账补写，不能重发保司请求。

#### 13. 高频追问

追问：为什么旧快照不能直接拿来下单？

回答：能否下单不只看旧快照是否成功，还看它是否当前、未过期、无 pending patch、final digest 是否匹配、state revision 是否一致。用户改变方案后，旧快照只能作为历史或明确恢复后的候选。

追问：卡片/PDF 为什么不让 LLM 生成？

回答：报价展示是交易事实载体，必须可复现、可审计、可对账。LLM 生成图片或 PDF 会引入价格、保障、税费和有效期错写风险，所以只允许确定性 renderer 使用 `QuoteView`。

#### 14. 易错点

- 原地修改成功快照。
- 重报价失败后把旧快照继续当当前待支付结果。
- LLM 生成报价卡片、PDF、价格或 quote_id。
- 本地保存失败后重新提交保司请求。

#### 15. 记忆口诀

```text
工具结果先验，成功快照不变；
展示确定渲染，解释才给模型；
调保开新版本，失败不盖历史；
未知靠对账，不重放副作用。
```

#### 16. Handoff 给 B4

B3 交给 B4 的是当前成功、未过期、无 pending patch 的 `QuoteSnapshot`、`QuoteView`、plan/request digest、state revision 和 quote history 摘要。B4 只基于当前快照创建最终确认。

### B4. 最终方案确认与投保链接

#### 1. 目标和边界

B4 从当前成功 `QuoteSnapshot` 开始，到 `OrderLinkSnapshot` 准备展示为止。它展示真实价格、保障、有效期和核保状态，获取 `FinalPlanConfirmation`，计算 `final_quote_digest`，生成 `CreateOrderLinkCommand`，经 Tool Gateway/adapter 创建链接并校验结果。

#### 2. 完整链路图

```text
当前成功 QuoteSnapshot
-> 展示真实价格/保障/有效期
-> FinalPlanConfirmation
-> final_quote_digest
-> CreateOrderLinkCommand
-> Tool Gateway / order adapter
-> OrderLinkResult verify
-> OrderLinkSnapshot READY
```

#### 3. 每个节点职责

`FinalPlanConfirmation` 绑定 snapshot、quote、carrier、plan digest、request digest、expiry、state revision 和 subject。它确认的是“按当前真实报价创建投保链接”，不是复用 B2 的提交确认。字段变更、方案调整、pending patch、报价过期、摘要不符或快照非当前都会使确认失效。

`FinalQuoteDigest` 由服务端对 quote snapshot、plan digest、request digest、carrier、expiry 和展示版本做规范化 hash。`CreateOrderLinkCommand` 只包含 quote ref、final digest、deadline 和 opaque idempotency token，不携带原始 PII。

Tool Gateway 在链接创建前再次做资源授权、QuoteStage、confirmation digest、snapshot current、expiry 和 Step Ledger 检查。重复点击使用同一 idempotency token 返回同一业务结果。

#### 4. 输入输出契约

见 0.5 的 `FinalPlanConfirmation`、`FinalQuoteDigest`、`CreateOrderLinkCommand`、`OrderLinkResult` 和 `OrderLinkSnapshot`。链接展示给用户时只使用 `link_ref` 或短期签名 URL，不把 provider token 写入普通日志。

#### 5. State、参数和上下文逐步变化

当前成功报价展示时，`QuoteStage` 为 `QUOTED`；等待最终确认时进入 `AWAITING_FINAL_PLAN_CONFIRMATION`；创建链接时进入 `CREATING_ORDER_LINK`；成功后进入 `ORDER_LINK_READY`。未知结果或本地保存失败进入 `REPAIRING`；不可自动恢复进入 `MANUAL_HANDOFF`。

#### 6. 信任、Token 和上下文边界

最终确认页只展示 `QuoteView` 确定性字段。LLM 可以解释“保费包含哪些保障”“有效期多久”，不能生成支付链接或修改卡片。链接命令不含原始 PII；PII 由保司系统根据 quote ref 关联处理。

#### 7. LLM 输入输出

LLM 输出只能是说明和边界话术，例如“请在有效期前完成投保，实际承保以保司页面与支付结果为准”。它不能生成 URL、二维码、支付金额、保单号或承保承诺。

#### 8. 内部服务、Tool 与 MCP

B4 使用 confirmation service、digest service、Tool Gateway、order adapter、order link store、Step Ledger、outbox 和 reconciliation worker。adapter 负责保司协议、签名、deadline、错误映射和同幂等查询。

#### 9. 异常与降级

报价过期、final digest 不符、存在 pending patch、snapshot 非当前或 state revision 变化时零工具调用，回到 B3/B1/B2 的相应状态。链接创建超时未知进入 `UNKNOWN_OUTCOME/RECOVERY_REQUIRED`，用同一 idempotency token 查询或对账。业务拒绝展示保司原因；只有 adapter 明确返回“外部未产生副作用”的 `TECHNICAL_FAILED`，且原确认、快照、digest、deadline 仍有效时，才允许沿用同一幂等语义做受控重试；结果未知时禁止重新创建。

#### 10. Trace、指标和审计

记录 final confirmation、final digest、order command id、idempotency token ref、gateway decision、provider order id、link snapshot、expiry 和 supersede。指标关注链接创建成功率、重复点击幂等命中、过期拦截、pending patch 拦截、unknown 恢复和旧链接失效率。

#### 11. 贯穿示例

用户看到 `qs_001` 的真实保费 4,820 元、三者 300 万和有效期 16:00，确认“就这个生成投保链接”。系统计算 final digest 并创建命令；如果用户在确认后又改手机号或调保额，state revision 和 digest 变化，旧确认立即失效，系统不会调用链接工具。

#### 12. 面试 30 秒速答

B4 不拿一个 quote_id 直接生成链接，而是让用户基于当前成功快照再次确认真实价格、保障和有效期。确认绑定 snapshot、plan、request、subject 和 revision；命令只带 quote ref 与 final digest，不带原始 PII；重复点击走同一幂等结果；过期、摘要不符、pending patch 或非当前快照时零工具调用。

#### 13. 高频追问

追问：为什么创建链接不能只传 `quote_id`？

回答：`quote_id` 不能证明用户最终选择的是哪个 plan version、报价是否仍有效、展示内容是否一致，也不能防止旧方案下单。final digest 把当前快照、方案、请求、保司、有效期和展示版本绑定起来。

追问：用户重复点击“生成链接”怎么办？

回答：命令使用 quote ref 和 final digest 派生的 opaque idempotency token。第一次成功后，后续点击返回同一 `OrderLinkSnapshot`；未知结果时查询/对账，不再创建新链接。

#### 14. 易错点

- 用旧 `QuoteSubmissionConfirmation` 代替最终方案确认。
- 链接命令携带原始 PII。
- 存在 pending patch 仍创建链接。
- 链接超时后重新发起不同幂等键。

#### 15. 记忆口诀

```text
最终看快照，确认绑摘要；
命令只带引用，PII 不进链接；
重复点同结果，未知先对账；
过期或变更，零工具调用。
```

#### 16. Handoff 给用户或后续链路

B4 输出 `OrderLinkSnapshot READY` 后，前端展示投保链接、有效期和边界说明。后续支付、承保、保单生成属于保司页面和核心系统；Agent 只跟踪链接状态、失效、对账和人工接管，不承诺保单一定生效。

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
- Intent Funnel：见 A1 的 L1/L2/L3 风险阈值、组件门控和故障降级，问答第二部分。
- TaskPlan Execution：见 A1 的 TaskPlan/Step 状态机、三阶段 PlanValidator、Capability Registry、Tool Gateway 与恢复协议，问答第二部分。
- Memory：见 A1 `load_state`、`Memory/Skill gate`，问答第二部分。
- Skill：见 A1 `Memory/Skill gate`，问答第九部分。
- PII/DLP：见 A1 `retrieval_input_DLP`，问答第七部分。
- Trace：见 A1 Trace 与指标，问答第七/八部分。
- RAG Retrieval：见 A2，问答第三部分。
- Grounded Answer：见 A3，问答第四部分。
- Entry Auth / InvocationEnvelope：见 0.4、0.5、A1。
- Resource Authorization / Tool Gateway：见 B2、B4。
- Quote Persistence / Reconciliation：见 B3、B4。
- Deterministic Rendering：见 B3 `QuoteView`。
- Quote Workflow：见 B1/B2/B3/B4，问答第五/六部分。
