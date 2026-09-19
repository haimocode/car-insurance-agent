# Agent 面试设计评审记录

本文档用于记录 `car-insurance-agent` 项目的业务设计、架构决策、方案评审、验证结果，以及面试官可能追问的问题。文档只保留与项目业务能力、Agent 架构和工程实现直接相关的内容。

## 使用规则

每次进行业务方案设计、架构优化、功能开发、问题修复或代码改动时，都可以新增一条记录。记录要简洁，但必须能支撑面试时解释“为什么这么设计、有什么收益、和其他方案相比如何取舍”。

面试回答已独立到 [车险智能 Agent 面试问答准备](car-insurance-agent-interview-qa.md)。本文档中的历史章节用于证明项目如何迭代，其测试数量、图节点数量和“后续事项”只代表当时状态；面试时优先阅读独立问答文件，历史内容只用于解释“当时方案、后续演进和最终口径”。

## 面试问答索引

- [车险智能 Agent 面试问答准备](car-insurance-agent-interview-qa.md)：包含简历项目介绍、八个车险 Agent 项目问答主题，以及第九部分“通用面试知识储备：Agent Skills”。
- [车险智能 Agent 全链路学习手册](car-insurance-agent-full-chain-study.md)：用于按一次用户输入逐节点学习完整链路；当前完整展开咨询 A1“用户 Query 到 RAG 检索入口”，后续继续补充 A2/A3、报价全链路和 RAG 知识库构建发布。
- 本文档下方保留完整历史评审记录，用于回看每次设计为什么这样迭代。

### 2026-07-08 11:30 - 车险 Agent 意图识别方案设计

**背景**
- 需求：车险 agent 需要支持完善信息并绑定车辆、报价、报价完成后发送下单链接、查询保单；因此在拿到用户提示词后需要先做意图识别。
- 涉及范围：`services/agent/agent_core/intents.py`、`services/agent/agent_core/react_agent.py`、`services/agent/agent_core/tools.py`。

**设计决策**
- 最终方案：采用“规则快速通道 + LLM 结构化分类 + 会话状态校验 + 槽位驱动澄清”的混合意图识别方案。
- 为什么这样设计：车险对话不是单轮文本分类。同一句话在不同会话状态下含义不同，例如用户只补充 VIN、车主和证件号时，文本上像“补充资料”，但如果当前还未完成绑车，就应该进入绑车流程；用户说“发链接”时，也必须先确认已有成功报价。

**推荐分层**
- 第一层：预处理和槽位抽取，识别车牌、VIN、车主、证件号、报价方案、报价编号等。
- 第二层：规则快速通道，覆盖高置信关键词和明确业务表达。
- 第三层：LLM 结构化分类，处理模糊表达、多样化自然语言和低置信样本。
- 第四层：会话状态校验，根据已绑定车辆、已报价、缺失字段、上次失败原因等决定最终节点和工具。

**意图与动作映射**
- `bind_vehicle`：缺车牌或 VIN 时追问；字段齐全后调用绑车工具。
- `quote`：车辆和投保人资料齐全后调用报价工具；缺资料则补槽。
- `send_order_link`：必须已有 `quote_status=success` 或 `quote_id`，否则先引导报价。
- `query_policy`：根据车牌、证件号、保单号或订单号查询保单。
- `ocr`：识别图片并回填车牌、VIN、车主等槽位。
- `clarify`：低置信、多意图冲突或业务前置条件不足时澄清。

**好处**
- 高频明确表达走规则，速度快、成本低、可解释。
- 模糊表达交给 LLM，提高自然语言覆盖能力。
- 状态校验可以避免错误业务动作，例如没有报价成功就创建下单链接。
- 支持多轮对话，用户补充缺失字段时不需要重复说明原始意图。
- 输出链路可解释：原始意图、置信度、缺失槽位、选中节点、工具调用都能在面试中讲清楚。

**备选方案对比**
- 纯规则/关键词：便宜、可控、易调试，但对同义表达、中英文混合、上下文回复很脆弱。
- 纯 LLM 分类：灵活，但成本更高、延迟更大、稳定性较弱，而且仍然需要业务前置条件保护。
- 规则 + LLM 但不看状态：分类能力提升，但仍可能在缺少报价或资料时调用错误工具。
- 规则 + LLM + 状态校验：复杂度略高，但最符合 agent 工作流和车险业务约束。

**风险与缓解**
- 风险：用户说“继续”“可以”“发吧”等短句时，没有上下文会误判。
  - 缓解：分类输入中加入上一节点、上一意图、已知槽位、缺失槽位、最近一次工具结果。
- 风险：关键词规则过拟合 demo 语料。
  - 缓解：规则只做高精度快速通道，低置信样本交给 LLM。
- 风险：LLM 输出非法意图或格式错误。
  - 缓解：使用 JSON schema 和枚举校验，非法输出回退到澄清。
- 风险：用户一句话包含多个意图，例如“绑完车后帮我报价”。
  - 缓解：支持主意图加待办意图，或在槽位抽取后拆成小任务队列。

**验证**
- 执行：使用当前 `classify_intent` 对续保、补充车辆信息、报价、发送投保链接、查询保单、OCR 等样例做验证。
- 结果：当前关键词方案能覆盖主 demo 路径，但也暴露出必须引入状态感知：只有 VIN、车主、证件号的消息会被识别为 `bind_vehicle`，这个判断只有在“当前尚未绑车”的状态下才正确。

**面试官可能问**
- 问：为什么不直接用 LLM 做意图分类？
  - 答：意图分类只是业务决策的一部分。车险流程还需要前置条件、槽位完整性、置信度阈值和可追踪性。LLM 可以理解语言，但不能替代业务 guardrail。
- 问：如何区分报价和绑车？
  - 答（当前）：先区分低风险 `plan_advice` 与明确正式 `quote`。正式报价经过入口确认后，由 `quote_flow.reduce_quote_turn` 根据 active process、quote stage 和车辆槽位决定先补资料还是执行 bind；不能仅因出现车牌/VIN 就把整轮归为绑车，也不能把“怎么买”误升级为正式报价。
- 问：发送下单链接为什么是独立意图？
  - 答（当前）：`send_order_link` 只作为 taxonomy 中的识别标签保留，执行已统一进入 quote reducer。链接创建必须校验成功快照、carrier、expiry、plan/request digest、当前版本和最终确认，不能再由独立通用工具分支只检查 `quote_id`。
- 问：置信度如何定义？
  - 答（当前）：当前没有把规则、状态和槽位数值加权成一个综合分。模型 confidence 只在 strict schema 通过且不低于 0.62 时用于采用模型结果；控制语义、keyword/shadow/llm 模式、状态前置条件和业务 guardrail 分阶段决定最终动作，面试时不能把这些保护层描述为一个未经实现的综合概率。

**面试官可能追问**
- 问：如何评估意图识别效果？
  - 答：建设标注样本集，覆盖明确意图、模糊追问、补槽回复、中英文混合、多意图、无关输入等；指标包括准确率、澄清率、错误工具调用率和多轮完成率。
- 问：如果意图识别错了怎么恢复？
  - 答：低置信时先澄清；工具调用前做业务校验；保留可解释 trace；允许用户自然纠正，例如“不是查保单，我是要报价”。
- 问：它和 ReAct 怎么结合？
  - 答（当前）：LangGraph 的 `classify_intent` 节点产生结构化 intent，随后 `quote_decision` 或 `general_prepare` 根据 session/slot 路由；报价 reducer 决定业务 action，effect 节点才调用工具。ReActStep 仍保留 Thought/Action/Observation 作为业务解释轨迹，execution trace 另记录 node/route/verification/persistence，两者职责分开。

### 2026-07-12 - 车险知识库目录骨架设计

**评审者**

- Reviewer: independent subagent `Kuhn`；实现前完成独立评审。

**涉及范围**

- `knowledge-base/` 目录骨架与目录说明。
- 报价规则、产品需求、保司字段、失败原因、FAQ 和报价方案模板。
- schema、来源清单、文档样例与可再生产物边界。

**设计决策**

- 一级目录按知识类型划分，报价规则、产品需求、保司字段和失败原因再区分 `common/` 与 `carriers/`。
- 增加 `faq/` 与 `plan-templates/`，分别承载车险问答及报价方案知识。
- 增加 `schema/`、`manifests/`、`examples/`，为 metadata 校验、来源追踪和文档规范预留位置。
- 原始资料进入 `raw/`；切片等可再生中间产物进入 `generated/`，不与知识源混合。
- 保司目录后续使用稳定代码；业务类型、保司、字段名、版本和生效期仍以显式 metadata 为准，不从路径隐式推断。

**为什么这样设计及收益**

- 四类核心目录与既定知识来源一致，维护边界清晰，同一规则可供参数填写、问答和方案生成复用。
- `common/carriers` 能表达通用规则与保司差异，减少复制和跨保司误召回。
- 知识源与派生数据分离，便于重新切片、更换 BGE-M3 模型及重建 Milvus 索引。
- schema 和来源清单可在入库前发现 metadata 缺失，并支持版本审计和过期知识治理。

**备选方案**

- 按 Agent 使用场景分目录：检索路由直观，但同一规则会在参数填写、问答和方案生成之间重复，容易版本漂移。
- 按保司作为一级目录：保司隔离直观，但公共规则易复制，跨保司字段治理困难。
- 使用单一 JSONL、数据库或 CMS：结构化治理能力更强，但当前 demo 阶段会增加基础设施和维护成本，Git review 体验也较弱。

**风险与缓解**

- 路径不能替代 metadata：后续为文档增加 front matter schema，至少校验 `business_type`、`carrier`、`field_name`、`source`、版本和生效期。
- 通用规则可能与保司规则冲突：检索时指定保司的有效规则优先，并增加冲突检测。
- 失败案例可能包含个人信息：只沉淀脱敏、归一化后的错误码、原因、关联字段和修复建议。
- `generated/` 可能被误当作知识源：后续入库流程仅扫描已配置的源目录，并将派生内容设为可重建数据。

**验证**

- 使用 `rg --files knowledge-base` 检查目录占位文件和说明文档均已创建。
- 使用 `git diff --check` 检查补丁无空白字符错误。
- 本次只建立目录，不验证 BGE-M3、Milvus 入库、300–800 token 切片和召回效果。

**面试官可能问**

- 问：为什么按知识类型而不是 Agent 使用场景组织？
  - 答：同一规则通常服务于参数填写、问答和方案生成，按知识类型维护可减少重复，使用场景通过 metadata 和检索路由表达。
- 问：为什么 metadata 不能只从路径推导？
  - 答：路径用于人类导航，显式 metadata 才是可校验、可迁移和可审计的数据契约。
- 问：为什么要区分知识源和切片产物？
  - 答：切片和向量可由知识源重建，分离后可以安全调整切片策略和 embedding 模型。

**可能追问**

- metadata schema 如何兼容一段内容涉及多个字段？
  - 回答：当前在线过滤使用单值 `field_name`，完整 metadata 同时保存在 `metadata_json`。生产化时可增加 `field_names` 数组用于审计和离线检索，但一个片段若包含彼此独立的规则，优先按语义边界拆成多个 chunk；只有不可拆的联合约束才保留主 `field_name` 加关联字段列表，避免过滤语义含糊。
- 通用规则和保司规则冲突时如何确定优先级？
  - 回答：`TwoStageRetriever._filter` 当前允许“指定保司 + common”共同召回，但尚未实现完整冲突消解。生产规则应按“指定保司有效规则 > common 有效规则”，再比较生效期、版本和显式 priority；若同优先级仍冲突，应 fail closed 并进入人工或规则治理，不能让 reranker 分数决定业务约束。
- 如何防止删除源文档后 Milvus 遗留旧 chunk？
  - 回答：当前 `ingest.py --write` 使用稳定 ID upsert，但不会自动删除源文档消失后遗留的孤儿 chunk。应在每次入库生成 source manifest 和本次 chunk ID 全集，与 collection 现状做差集删除；更稳妥的方案是写入版本化 collection，校验完成后切换 alias，再异步回收旧版本。
- 如何验证 300–800 token 是当前数据上的最优区间？
  - 回答：不能凭经验直接认定最优。应固定 gold/qrels，按知识类型对 200～300、300～500、500～800 等切片策略做网格实验，比较 SourceHit/Recall、MRR、NDCG、回答 groundedness、上下文 token 成本和 P95。FAQ、字段解释等天然短文本应单独分层，不能为了长度硬拼；本项目已有 49 个 short chunks，正说明需要按类型评估。
- HNSW 的 `M`、`efConstruction` 和在线 `ef` 如何压测选型？
  - 回答：以当前 `M=16`、`efConstruction=200`、`ef=64` 为基线，固定 embedding、corpus 和 qrels，网格比较建索引耗时、内存、索引大小、SourceHit/Recall 与查询 P95/P99。先用较高 `ef` 或精确检索建立近似上限，再寻找满足质量门槛的最低延迟组合；线上 `ef` 可独立调节，`M` 和 `efConstruction` 需要重建索引。

**独立评审结论**

- 独立评审认为该结构适合当前 demo 阶段；关键约束是后续必须补齐显式 metadata、敏感信息脱敏、版本与生效期治理，以及派生向量的幂等更新和失效清理。

### 2026-07-12 - 产品需求知识文档设计

**评审人**

- Reviewer: independent subagent `Sartre`；实现前已启动只读评审，并已吸收“通用总纲 + 结构化方案模板 + 保司专属补充”的建议。

**涉及范围**

- `knowledge-base/product-requirements/common/car-insurance-product-requirements.md`
- `knowledge-base/product-requirements/common/product-plan-templates.initial.json`
- `knowledge-base/product-requirements/carriers/wbmk1000000/product-requirements.md`

**设计决策**

- 第二部分产品需求承接第一部分报价规则：报价规则回答“怎么填参数”，产品需求回答“为什么这样推荐、适合谁、不能承诺什么”。
- 通用产品需求放在 `common`，WBMK 搭售产品边界放在 `carriers/wbmk1000000`，避免保司差异污染通用知识。
- 方案模板同时维护 Markdown 解释和 JSON 结构，Markdown 用于 RAG/问答，JSON 用于后续 tool filling。

**收益**

- Agent 能把“便宜一点、常规买法、新能源新车、不要车损、三者 500 万”等自然语言映射到方案模板。
- 能回答险种大概保什么、不保什么，并避免“最划算、一定赔”等绝对话术。
- WBMK 搭售失败可按产品语言解释，不再只暴露字段不匹配。

**备选方案**

- 单一总纲文档：实现最快，但保司扩展后会膨胀。
- 按产品拆文档：召回更精准，但方案推荐需要跨 chunk 聚合。
- 当前混合方案：保留总纲可读性，同时用 JSON 固化方案模板，适合 demo 到工程化过渡。

**风险与缓解**

- 风险：`DEMO_*` 编码被误传生产接口。缓解：文档和 JSON 均明确其为占位码。
- 风险：公开资料与真实保司条款不一致。缓解：文档声明真实承保和产品代码以保司返回为准。
- 风险：搭售不可用被误认为主报价失败。缓解：WBMK 产品需求单独说明主报价和搭售状态拆分。

**验证**

- `product-plan-templates.initial.json` 使用 UTF-8 解析成功，方案模板数量为 6。
- 检查产品需求目录，已包含通用 Markdown、通用 JSON 模板、WBMK 专属产品需求。
- 使用 `rg` 检查产品需求文档未命中样例车牌、VIN、证件号、姓名、发动机号。
- 使用 `git diff --check` 检查无空白错误。

**面试官可能问**

- 问：为什么产品需求不直接写接口字段？
  - 答：接口字段属于报价规则，产品需求更关注用户风险、保障选择和解释边界，两者分层后 RAG 召回更清晰。
- 问：为什么同时维护 Markdown 和 JSON？
  - 答（当前）：Markdown 支撑知识审阅和 RAG，JSON 是未来产品配置化资产；当前正式方案并不会运行时读取该 JSON，而是由 `quote_plan.py` 根据 need profile 确定性构造 canonical plan。这样回答既保留设计方向，也不把尚未接入的模板引擎说成现状。
- 问：WBMK 为什么单独拆？
  - 答：搭售产品、计划和座位限制是保司差异，拆到 carrier metadata 后可以精准过滤召回。

**可能追问**

- 新能源专属条款如何接入？
  - 回答：在 `product-requirements` 和 carrier 目录增加带 `energy_type`、`carrier`、`product_code`、版本和生效期的专属知识；检索时先按能源类型与保司过滤，回答必须引用对应 chunk。执行层仍由 `canonical_plan -> riskList` 的确定性映射决定是否加入新能源险种，LLM 只能解释和建议，证据缺失时不得生成“新能源专属必赔”等承诺。
- 产品方案模板如何和真实保司产品代码映射？
  - 回答：以 canonical coverage item 作为中间模型，为每个 carrier 实现适配表，将险种、额度和附加责任映射到 `productCode`、`comboCode`、`riskCode` 等真实字段，并在提交前做 JSON schema 和保司规则校验。模板只表达用户保障需求，不能把保司代码暴露给用户，也不能让 LLM 直接生成执行代码。
- 如何验证 Agent 的方案推荐没有过度承诺？
  - 回答：建立“允许主张、禁止主张、必须引用事实”测试集，检查绝对化用语、赔付保证、最低价/最优等承诺；生成结果需通过 citation、能源类型、PII 和 claim-level groundedness 校验。现有 deterministic fallback 能在生成失败时降级，但生产前仍需人工复核抽样和按产品/保司分层的过度承诺率指标。
- RAG 召回到多个方案时如何排序？
  - 回答：先做硬过滤：保司、能源类型、生效期、适用城市和产品状态；再按需求匹配度、保障缺口、预算偏好和证据质量排序。reranker 只负责文本相关性，最终方案排序应由确定性评分完成，并展示差异和假设；没有真实保费时不能把“便宜”作为已知排序因子。

**独立评审结论**

- 独立评审认为“通用产品需求 + 结构化方案模板 + 保司专属补充”适合当前阶段；关键风险是占位码误用、公开资料与真实条款不一致、搭售失败误判主报价失败。本次已在文档中加入占位码声明、知识边界和 WBMK 专属解释规则。

### 2026-07-12 - Agent 报价工具输入输出对齐

**评审人**

- Reviewer: independent subagent `McClintock`；实现前已启动只读评审，并吸收结构化 quote request、过期检查、trace 脱敏和状态字段补齐建议。

**涉及范围**

- `services/agent/agent_core/tools.py`
- `services/agent/agent_core/react_agent.py`

**设计决策**

- Agent 在调用 `quote` 工具前，将平铺槽位组装为 nested quote request；工具返回脱敏后的 carrier response 字符串和 state summary。
- 报价成功后补齐 `quote_no`、`quote_total_premium`、`quote_expired_time`、`risk_summary`、`tax_summary`、`ext_sale_status`、`underwriting_status`、`order_link_status`。
- 发下单链接前检查报价是否过期；过期时要求重新报价。
- trace 中展示工具参数时做车牌、VIN、证件号、姓名、发动机号脱敏。

**收益**

- 工具输入输出与知识库字段约定一致，后续 MCP 对接更容易替换。
- 报价成功、搭售不可用、下单未开始可以拆状态处理，避免把主报价成功误解释为所有附加项成功。
- trace 更适合调试，不直接暴露关键个人信息。

**备选方案**

- 保持平铺 slots：实现简单，但与接口文档不一致，后续 MCP 适配成本高。
- 直接存完整原始响应：调试方便，但敏感信息风险高。
- 当前方案：工具内部构造和保存脱敏响应，兼顾 demo 可运行与后续接口替换。

**风险与缓解**

- 风险：当前 nested request 仍是 demo 构造。缓解：保留清晰字段边界，真实接口接入时替换构造层。
- 风险：报价过期逻辑依赖 `quote_expired_time` 格式。缓解：解析失败时按过期处理。
- 风险：脱敏正则误伤业务文本。缓解：车牌正则限定省份简称，减少车型名误匹配。

**验证**

- 使用 bundled Python 执行 `py_compile` 通过。
- 工具级 quote 调用返回 `quote_status=success`、`quote_total_premium=1310`、`ext_sale_status=unavailable`。
- Agent 两轮流程完成绑车后报价，trace 中工具参数展示为脱敏值。
- 使用样例过期时间触发发链接拦截，提示先重新报价。
- `git diff --check` 通过。

**面试官可能问**

- 问：为什么要在 Agent 层构造 nested request？
  - 答（当前）：nested request 由 `AutoInsuranceReActAgent._build_quote_request` 这一 adapter 边界根据 SessionState、canonical plan 和 digest 构造，graph 在 precheck/submit 前调用；对话模型和 RAG 都不能直接生成执行请求。未来替换真实 MCP/保司 adapter 时可保留 reducer 与 canonical 契约，但仍需实现认证、deadline、错误映射和保司 schema 校验。
- 问：为什么 carrier response 要脱敏保存？
  - 答：调试需要保留结构，但知识库、trace 和失败案例不能保存真实车牌、VIN、证件号等敏感信息。

**可能追问**

- 如何把当前 demo quote request 替换成真实 MCP 调用？
  - 回答：保留 `ToolCall/ToolResult` 与 `_build_quote_request` 契约，新建 MCP adapter 负责 JSON 序列化、认证、超时、重试、幂等键和错误码映射，再将 `ToolRegistry.call` 的本地实现替换为 adapter。`quote_flow` 继续管理确认、digest 和状态迁移，从而不改对话层；当前 `mcp-server` 仍是 HTTP stub，正式 MCP transport 与保司 sandbox 尚未接入。
- 如何对 trace 脱敏做单元测试？
  - 回答：使用不可关联的合成车牌、VIN、身份证、姓名和嵌套 carrier response，分别覆盖正常结果、异常栈、列表、字典和自由文本；调用 `_trace_payload`、`_redact_for_trace` 后断言原值在序列化 trace 中完全不存在，同时断言 `<plate_no>`、`<vin>`、`<id_no>` 等占位符存在。还要检查 OTel attributes 和失败日志，而不只检查会话 trace。
- 报价过期时间如何处理时区和保司格式差异？
  - 回答：carrier adapter 将各类时间格式解析为带时区的 UTC instant，状态中保存规范化 UTC 和原始值，展示时再转换用户时区。无 offset 的时间必须按保司配置解释，无法确定则拒绝下单；比较时间应使用可注入 clock，覆盖夏令时、跨日、秒/毫秒 epoch 和边界相等测试。

**独立评审结论**

- 独立评审指出输入形状、状态字段、过期检查和脱敏边界是主要风险；本次已补齐对应代码和验证。

### 2026-07-12 - FAQ 知识库文档结构设计

**评审人**

- Reviewer: independent subagent `Linnaeus`；实现前已启动只读评审，并吸收“一条 FAQ 一个 chunk、metadata 强化、回答边界和 PII 扫描”的建议。

**涉及范围**

- `knowledge-base/faq/car-insurance-faq.md`
- `knowledge-base/faq/car-insurance-faq.initial.jsonl`

**设计决策**

- FAQ 使用 Markdown + JSONL 双格式：Markdown 便于人工维护和 RAG 阅读，JSONL 便于后续结构化入库、校验和批量切片。
- 一条 FAQ 对应一个语义 chunk，metadata 显式记录 category、carrier、field_name、related_tool、priority、sensitivity、pii_policy 和 fallback_action。
- WBMK 搭售相关 FAQ 使用 `carrier=WBMK1000000`，与通用 FAQ 分开召回。

**收益**

- 支撑买险咨询、补参解释、报价解释、搭售解释、失败恢复、下单与隐私安全等高频问题。
- 通过 metadata 将用户问法回链到报价规则、产品需求、保司返回字段和失败恢复规则。
- FAQ 中明确回答边界，降低过度承诺和 PII 暴露风险。

**备选方案**

- 只写 Markdown：维护简单，但结构化校验和入库不方便。
- 只写 JSONL：适合入库，但人工审阅和业务协作不友好。
- 当前双格式：维护成本略高，但兼顾人工审阅和机器处理。

**风险与缓解**

- 风险：公开资料不是最终承保依据。缓解：FAQ 明确真实承保以保司返回、正式条款和业务接口为准。
- 风险：FAQ 与规则文档漂移。缓解：metadata 使用 `source_docs` 回链源文档。
- 风险：PII 出现在示例问答。缓解：FAQ 示例不使用真实车牌、VIN、身份证、手机号，验证时做敏感样例扫描。

**验证**

- Markdown FAQ 共 48 条问题。
- JSONL 共 48 行，ID 唯一，必填 metadata 无缺失。
- WBMK 专属 FAQ 共 2 条，使用 `carrier=WBMK1000000`。
- 敏感样例字段扫描未命中。
- `git diff --check` 通过。

**面试官可能问**

- 问：为什么 FAQ 还要 JSONL？
  - 答：Markdown 给人看，JSONL 给入库和校验流程用，能提前发现 metadata 缺失和分类错误。
- 问：如何避免 FAQ 和规则文档冲突？
  - 答：FAQ 不重复复杂规则，只回答高频问题，并通过 `source_docs` 回链规则来源。

**可能追问**

- FAQ 如何做 golden question 召回测试？
  - 回答：为每条 FAQ 维护同义问、错别字、否定式和不可回答式 query，标注期望 source、可接受 chunk、过滤条件与完整 qrels 状态；固定 collection、模型和参数后统计 SourceHit、MRR、NDCG，只有完整相关集合才计算标准 Recall。还应单列无答案安全降级和 common/carrier 过滤准确率。
- FAQ 更新后如何触发 Milvus 旧 chunk 失效？
  - 回答：FAQ 版本或内容变化会产生新 chunk ID，但当前 upsert 不会清理旧 ID。应使用 source manifest 对同一 source 的旧 ID 做差集删除，或构建新版本 collection 后原子切换 alias；删除前后都要校验 entity count、source 集合和 gold 回放。
- 保司专属 FAQ 与通用 FAQ 同时召回时如何排序？
  - 回答：请求带 carrier 时允许指定保司与 common 共同召回，但先应用业务优先级：有效的 carrier 专属 FAQ 优先，common 作为回退；同级再按版本、生效期、priority 和 rerank score 排序。若两者事实冲突，返回专属规则并记录冲突治理事件，而不是拼接两个互相矛盾的答案。

**独立评审结论**

- 独立评审认为 FAQ 应作为面向用户的问答层，重点压缩前三部分规则并维护回答边界。本次已按分类、metadata、PII 和 RAG 切片建议完成初稿。

### 2026-07-12 - BGE-M3 与 Milvus 知识库入库链路

**评审人**

- Reviewer: independent subagent `Hooke`；实现前已启动只读评审，并吸收 `validate-only`、metadata filter 字段、collection schema 校验和在线检索入口建议。

**涉及范围**

- `services/rag/ingest.py`
- `services/rag/search.py`
- `README.md`
- `knowledge-base/README.md`
- `.gitignore`

**设计决策**

- 将 `services/rag/ingest.py` 从提示型脚手架升级为可运行 CLI：扫描知识库、解析 Markdown front matter / JSON / JSONL、切成目标 300 至 500 token 的语义片段、生成 chunk id、做 metadata 校验和 PII 形态扫描。
- 默认 `--validate-only` 和 dry-run 不加载模型、不连接 Milvus；只有 `--write` 时才用 `sentence-transformers` 加载 `BAAI/bge-m3` 并 upsert 到 Milvus。
- Milvus collection 使用 HNSW，默认 `M=16`、`efConstruction=200`，检索脚本使用在线 `ef=64`，并按 `business_type`、`carrier`、`field_name` 过滤。
- 将 `priority`、`scenario`、`related_tool`、`risk_code`、`kind_code`、`normalized_failure_code`、`effective_from` 提升为 Milvus 独立字段，避免核心过滤条件只藏在 `metadata_json`。
- `knowledge-base/generated/` 作为可再生中间产物加入 `.gitignore`，不作为知识源提交。

**为什么这样设计**

- 当前阶段需要先保证知识库入库链路可验证，再接入 Agent；dry-run 能在没有模型下载和 Milvus 服务时验证切片、metadata 和敏感信息风险。
- HNSW 参数先采用中等默认值，适合 demo 数据量和在线低延迟检索，后续可用召回率、P95 延迟和 top-k 命中率压测调整。
- 明确 metadata filter 字段可以让报价参数补全、买险问答、保司字段解释和失败恢复在同一个 collection 中共存，但仍能按业务场景精准召回。

**收益**

- 102 个 chunk 可从现有 11 个知识文档稳定生成，chunk id 幂等，适合重复 upsert。
- 0 个超过 500 token 的片段，长内容被拆分；短 FAQ 保留语义原子性，低于 300 token 时只统计不强行拼接。
- 0 个 metadata 缺失和 0 个 PII 警告，说明当前知识源满足入库前基本治理要求。
- `search.py` 提供最小在线检索闭环，后续可以接入报价工具，把原来的 `retrieval=milvus_hnsw_top_k_8` 标记替换为真实召回结果。

**备选方案**

- 直接在 Agent 工具中读取 Markdown：实现最快，但无法使用向量召回、metadata 过滤和 HNSW 延迟控制。
- 每类知识一个 Milvus collection：隔离更强，但查询需要跨 collection 聚合，demo 阶段复杂度较高。
- 使用数据库/CMS 做知识源：治理能力更强，但会引入额外系统；当前 Markdown/JSONL 更适合 Git review 和快速迭代。

**风险与缓解**

- 风险：当前 token 统计是正则近似，不是 BGE-M3 tokenizer。缓解：报告中显式统计短片段和超长片段，后续可接入 tokenizer 校准。
- 风险：已有 Milvus collection schema 可能与新字段不一致。缓解：连接已存在 collection 时校验字段和向量维度，不一致时提示重建或换 collection。
- 风险：短 FAQ 低于 300 token 可能影响向量语义密度。缓解：保留 FAQ 的原子问答边界，检索时通过 metadata 和 top-k 弥补。
- 风险：当前未实际下载 BGE-M3 和写入 Milvus。缓解：代码路径已准备 `--write`，但最终入库需要在 Milvus 和模型环境可用时执行。

**验证**

- `python -m py_compile services/rag/ingest.py services/rag/search.py` 通过。
- `python services/rag/ingest.py --validate-only`：扫描 11 个文档，生成 102 个 chunk，`oversized_chunks=0`、`missing_metadata=0`、`pii_warnings=0`。
- `python services/rag/ingest.py --output knowledge-base/generated/chunks.jsonl`：成功生成可检查 JSONL；该目录已加入 `.gitignore`。
- 已安装并启动 Docker Desktop，使用项目 `docker-compose.yml` 拉起 Redis、etcd、MinIO、Milvus 和 Attu；Milvus 端口 `19530` 已就绪。
- 已执行真实 `python services/rag/ingest.py --write`：`BAAI/bge-m3` 成功加载，102 个 chunk 的 embedding 已生成并 upsert 到 Milvus collection `insurance_knowledge_chunks`。
- 已执行 `python services/rag/search.py "三者险买多少合适" --carrier WBMK1000000 --field-name kindItemList.sumAmount --top-k 3`：成功召回 FAQ Q012，score 约 `0.769`，metadata 过滤生效。

**面试官可能问**

- 问：为什么不把所有 chunk 都强制做到 300 至 500 token？
  - 答：超过 500 会影响召回精度和模型上下文成本，所以必须拆；但 FAQ 和字段解释天然较短，硬拼不相关内容会降低语义纯度，因此短片段允许存在并在报告中统计。
- 问：为什么 HNSW 选 `M=16`、`efConstruction=200`、`ef=64`？
  - 答：这是召回和延迟的中等起点，适合 demo 数据量；后续用 golden query 评估 top-k 命中率和 P95 延迟，再调大 `ef` 或 `M`。
- 问：为什么 metadata 要做独立字段？
  - 答：Milvus filter 需要高频字段可直接过滤，`metadata_json` 适合审计和补充信息，但不适合作为在线检索的主要过滤载体。

**可能追问**

- 如何做 RAG 召回效果评估？
  - 回答：分两阶段评估：Milvus candidate 阶段看完整 qrels 下的 Recall@20，rerank 后看 Recall/SourceHit@5、MRR、NDCG、filter accuracy 和 carrier leakage；生成层另测 citation validity、claim coverage、grounded answer 和 no-answer safety。当前 gold 只标预期来源、`relevant_set_complete=false`，所以只能报告 SourceHitRate，标准 Recall 必须为 N/A。
- 如何处理知识文档删除后的 Milvus 旧 chunk？
  - 回答：以本次 source/chunk manifest 为权威，对 collection 中同 source 但不在 manifest 的实体执行删除并 flush；大规模或 schema 变化时采用版本化 collection + alias 切换。当前实现只有 upsert，尚缺自动 orphan cleanup，应把它作为入库流程的显式步骤和测试门禁。
- collection schema 变更时是自动迁移还是重建？
  - 回答：Milvus 的向量维度、主键和部分字段类型不适合原地迁移，默认应新建带版本号的 collection，双写或全量回灌后运行 gold/实体数/schema 校验，再切 alias 并保留可回滚旧版本。只有新增非关键可空字段时才考虑兼容迁移；当前 `ingest.py` 对已存在 collection 不做自动 schema migration。
- 如何把检索结果接入 ReAct 的报价工具和失败恢复？
  - 回答（当前）：当前 graph 只有 `plan_advice` 会进入 `retrieve_knowledge -> verify_retrieval -> generate_plan_advice -> verify_citations`；绑车、补槽、precheck、submit 和 order-link 均不调用 retriever。交强险等关键限制由本地确定性规则守门，正式报价由 reducer、`validate_quote_request` 和工具层推进；检索失败走无证据建议降级，报价失败走一次幂等重试/人工承接，两条失败链路完全分离。

**独立评审结论**

- 独立评审认为当前仓库已具备最小入库雏形，优先应补强 validate-only、metadata filter 字段、schema 校验和在线 search。本次已完成这些改动；真实 `--write` 已完成 Milvus 写入，并通过 `search.py` 验证召回。剩余工作是把 `search.py` 结果接入 Agent 报价工具。

### 2026-07-12 - Milvus TopK 与 BGE Reranker 两阶段检索

**评审人**

- Reviewer: independent subagent `Hooke`；实现前完成只读评审，采纳“reranker 负责精排、关键业务约束仍需 Agent 硬守门”的建议。

**涉及范围**

- `services/rag/retriever.py`、`services/rag/search.py`
- `services/agent/agent_core/react_agent.py`、`services/agent/agent_core/tools.py`
- `knowledge-base/quote-rules/common/quote-request-initial-rules.md`
- `tests/test_retrieval_constraints.py`、`.env.example`、`README.md`

**设计决策与原因**

- 使用 BGE-M3 + Milvus HNSW 召回 Top 20，再以 `BAAI/bge-reranker-v2-m3` cross-encoder 重排并保留 Top 5，最后由 ReAct agent 结合会话 state 判断字段约束、展示口径和是否调用工具。
- 对“交强险调高”设置确定性硬约束：交强险额度不是用户自由调整的商业险保额，必须澄清是否想提高三者险；确认前禁止写入默认方案和调用 quote。
- RAG 或 reranker 异常时保留硬约束降级，避免模型服务故障绕过关键业务边界。

**收益与备选方案**

- 两阶段检索兼顾 Milvus 的低延迟和 cross-encoder 的排序精度，并保留 source、向量分数和 rerank 分数用于审计。
- 只用 Milvus TopK 延迟更低，但相似险种表达容易误排；完全交给 LLM 判断链路更短，但成本、稳定性和可解释性较弱；纯规则引擎最稳定，但保司差异和知识扩展成本高。

**风险与缓解**

- reranker 增加首次加载和在线延迟：限制候选为 20、输出为 5，生产环境应常驻模型并增加缓存。
- 粗召回漏掉正确规则时 reranker 无法补救：关键 badcase 写入高优先级规则，并用回放集持续评估 TopK 命中率和首位命中率。
- Agent 过度相信模型分数：关键字段约束使用确定性守门，检索证据只作为决策依据之一。

**验证**

- `py_compile` 通过；4 个约束测试通过，包括 Agent 对“交强险调高”只追问且不调用 quote。
- 重新执行真实 `ingest.py --write`：11 个文档生成并 upsert 102 个 chunk，超长、metadata 缺失和 PII 警告均为 0。
- 真实查询“交强险调高”：Milvus 粗召回正确规则的向量分数约 `0.7391`；rerank 后该规则位于首位，分数约 `0.9835`，第二名约 `0.2062`。
- 当前只验证了关键 badcase，尚不能据此声称完整回放集达到 TopK 90%+ 或首位命中率提升约 15%；这些数值作为后续完整回放集验收指标。

**面试官可能问与追问**

- 问：为什么 Milvus 后还需要 reranker？答：向量召回负责高召回和速度，cross-encoder 更擅长区分“交强险调高”和“三者险调高”这类词面接近但动作不同的表达。
- 问：为什么还需要 Agent 硬约束？答：检索与排序都可能失败，报价关键边界不能只依赖概率模型。
- 追问：如何批量构建 badcase 回放集并计算 Recall@K、Hit@1、MRR 和 P95 延迟？
  - 回答：用版本化 JSONL 保存 `case_id/query/filters/qrels/category/risk_level`，runner 对同一模型、collection 和参数逐条执行并保存完整排名。完整 qrels 才计算 Recall@K；只有单个期望来源时报告 SourceHit/Hit@1；MRR 取首个相关项倒数排名，延迟在模型常驻后预热再统计 P50/P95/P99。按类别分组并保留失败明细，避免总体平均掩盖高风险 badcase。
- 追问：reranker 不可用时如何监控降级比例，并防止过期 common/carrier 规则冲突？
  - 回答：捕获模型加载、超时和预测异常，记录 `rerank_degraded_total / retrieval_total`、原因、carrier 和业务类型；可回退到 Milvus coarse rank，但必须降低置信度并限制为解释性回答。规则在入库和查询时都校验版本、生效期与 carrier priority，冲突时 fail closed；关键报价边界继续由本地 guardrail 决定，不能因 reranker 降级而放宽。

**独立评审结论**

- 评审认为两阶段 RAG 适合报价规则、产品需求、保司字段和失败原因的混合知识库；最重要的补充是把“澄清优先、禁止默认报价”放在 ReAct 决策层，而不是仅依赖 rerank 分数。本次实现已落实该建议。

### 2026-07-12 - 报价工具前置校验与失败恢复分支

**评审人**

- Reviewer: independent subagent `Hooke`；实现前完成只读评审，采纳“Agent 负责理解，工具层作为真实保司调用前最后一道确定性防线”的建议。

**涉及范围**

- `services/agent/agent_core/quote_validation.py`
- `services/agent/agent_core/tools.py`、`react_agent.py`
- `tests/test_quote_validation.py`、`tests/fixtures/missing_field_badcases.jsonl`
- `knowledge-base/quote-rules/common/quote-flow-and-failure-rules.md`、`README.md`

**最终设计决策与原因**

- 在 quote 工具入口统一运行 `QuotePrecheck`，按险种、保额、车船税、证件、OCR 待确认字段的顺序校验；阻断结果使用结构化状态，不进入保司调用。
- OCR 车辆字段阈值为 `0.90`、证件字段为 `0.95`；姓名和证件号属于敏感字段，即使高置信也必须确认。候选值确认前不写入正式报价槽位。
- 失败分为 `need_user_input`、`need_user_confirm`、`auto_repairable`、`retryable_failed`、`manual_fallback` 和 `guide_to_order`；系统异常最多重试一次，耗尽后转人工，报价成功后引导投保。

**收益与备选方案**

- 工具层校验不依赖 LLM 或 RAG 是否正确，能阻止错误方案进入真实保司接口，并通过 reason code、failed fields、confirm fields 和 next action 支持可审计恢复。
- 只在 Agent 层校验更灵活但缺少最终保护；只依赖保司报错实现最少但体验差；独立规则引擎可配置性最好，但当前 demo 引入 DSL、发布和治理成本过高。

**风险与缓解**

- 规则与知识库漂移：precheck reason code 与知识文档统一，并由固定回放集覆盖。
- OCR 过度追问：只对阻断报价字段、低置信字段和敏感字段强制确认。
- 证件格式正确不代表身份真实：precheck 只承担格式与确认，真实性仍交给实名或保司接口。
- 高 Recall 可能靠过度追问获得：后续同时记录 Precision；本次固定集只验证必需字段 Recall。

**验证**

- `py_compile` 通过，完整单元测试 10 项通过。
- 缺失字段回放集包含 10 条 badcase、13 个标注字段，正确命中 13 个，Recall=`100%`，超过 90% 验收目标。
- OCR 低置信 VIN 和高置信但未确认的证件号均被阻断；用户手工车船税被拒绝；非法三者险保额进入方案修正。
- `QUOTE_SYSTEM_RETRYABLE` 首次进入一次重试，重试耗尽进入 `transfer_manual`；成功报价写入 `guide_to_order`。

**面试官可能问与追问**

- 问：为什么校验放在工具层？答：Agent 和 RAG 是概率决策，真实业务调用前需要确定性防线。
- 问：为什么 OCR 高置信证件仍需确认？答：敏感身份字段一旦错误会造成错绑和隐私风险，置信度不能替代用户确认。
- 问：Recall 如何定义？答：正确追问的必需字段数除以标注集中应追问字段总数；同时需要 Precision 防止过度追问。
- 追问：多保司规则如何配置化？如何做证件真实性校验？如何监控人工降级率和重试成功率？
  - 回答：多保司采用 common schema 加 carrier override，由适配器输出统一 canonical request/response，并在工具前执行 carrier-specific validator。当前只验证证件格式和用户确认，真实性还需接入 OCR 防伪、权威身份/车辆服务或保司校验接口，并遵循最小化与授权。观测上分别记录 `manual_handoff_total`、`retry_attempt_total`、`retry_success_total`，按工具、保司、错误码分组，人工降级率为 handoff/eligible failures，重试成功率为 retry successes/retry attempts。

**独立评审结论**

- 评审认为重点不是增加零散条件，而是建立稳定的 quote precheck 业务关口。本次实现将 ReAct 的灵活决策与保险报价的确定性边界分层，并覆盖追问、确认、修正、重试、人工和投保引导。

### 2026-07-12 - OpenTelemetry 六节点观测与 badcase 验收

**评审人**

- Reviewer: independent subagent `Chandrasekhar`；实现前完成只读评审，采纳 OTel Collector 解耦、低基数标签、暖机 SLO 和业务分支覆盖率独立计算的建议。

**涉及范围与决策**

- `observability.py` 为意图识别、Milvus、rerank、tool、OCR 校验、报价返回建立标准 span 和 Histogram/Counter，端到端 `retrieval_rerank` 作为 300ms SLO 边界。
- 业务代码通过 OTLP 上报 Collector，再由 Prometheus 抓取并由 Grafana 预置看板展示；Collector 不可用时不得阻断报价。
- 标签只使用 node、outcome、tool_name、business_type、document_type 等受控枚举，禁止 session、query、VIN、证件号、quote_id 和异常原文。
- badcase 分为缺字段 Recall 与失败承接业务分支覆盖率两套指标；后者覆盖补参、确认、修正、重试、人工和投保引导。

**收益、备选与风险**

- 收益：跨 Python/后续 Go MCP 使用统一标准，可从看板 p95 下钻到 Milvus 或 rerank 节点，并观察报价恢复漏斗。
- 备选：直接 `prometheus_client` 更简单但跨语言和 trace 关联较弱；只用自动插桩无法表达六类业务语义；当前选择自动基础埋点加手工业务 span。
- 风险：模型冷启动污染 SLO，故暖机后再统计；高基数标签会拖垮 Prometheus，故采用 allowlist；Windows bind mount 导致 Grafana SQLite 锁，已改用 Docker named volume。

**验证**

- OpenTelemetry Python SDK 与 OTLP exporter 已安装；Collector、Prometheus、Grafana 均真实启动。
- Collector 已接收 3 个烟测 span；`/metrics` 可查询 intent、tool、OCR 的 calls 和 duration，Grafana `/api/health` 返回 database=`ok`、version=`12.0.2`。
- 11 项单元测试通过；失败承接回放集 6 类分支命中 6 类，业务分支覆盖率=`100%`，超过 90% 目标。
- 已提供暖机 benchmark 脚本。当前 Windows CPU 实测：无暖机单次约 `56.7s`；1 次暖机后的单次约 `16.5s`，因此 `retrieval+rerank p95<=300ms` 明确未达标。BGE reranker CPU 推理是主要瓶颈，生产验收需使用 GPU、模型常驻、量化/ONNX 或更小候选集，并在固定硬件上执行至少 500 次查询。

**面试官问题与追问**

- 问：为什么通过 Collector 而不是服务直写 Prometheus？答：统一跨语言协议、批量导出和后端替换，并避免业务代码绑定监控实现。
- 问：300ms 边界包含什么？答：暖机后的 query embedding、Milvus search、结果转换和 rerank，不包含模型冷启动但需单独报告冷启动。
- 问：为什么缺字段 Recall 100% 不等于承接覆盖 90%？答：一个衡量字段识别，另一个衡量失败后的动作分支，标注空间不同。
- 追问：如何用 GPU、量化、候选数和批处理优化 p95？如何用 Tempo/exemplar 定位尖峰？
  - 回答：先把 embedding 和 cross-encoder 做成常驻 GPU/ONNX 服务，比较 FP16、INT8 与原模型的 SourceHit/MRR/NDCG 是否回退；再对 `candidate_k`、最大文本长度和 batch size 做网格压测，候选数只能在质量门槛内缩小。观测上为 retrieval/rerank span 记录模型版本、batch、候选数和阶段耗时，Prometheus 直方图启用 exemplar 关联 trace_id；从 P95/P99 bucket 跳转 Tempo 后查看 queue、embedding、Milvus 和 rerank span，即可区分排队、模型或检索尖峰，避免把 user/session 等高基数字段写入 metric label。

**独立评审结论**

- 评审认可“OTel 标准链路 + 六个手工业务边界 + 固定回放集”的设计，并强调性能目标必须由暖机真实压测证明。本次已完成观测闭环和覆盖率验收，对尚未完成的 300ms 性能验收保持明确边界。

### 2026-07-13 - 完整意图识别与方案建议闭环

**涉及范围**

- `services/agent/agent_core/intents.py`
- `services/agent/agent_core/llm.py`
- `services/agent/agent_core/state.py`
- `services/agent/agent_core/react_agent.py`
- `.env.example`、`README.md`
- `tests/test_intents.py`、`tests/evaluate_intents.py`、`tests/fixtures/intent_labeled.jsonl`

**批准计划**

- 引入 DeepSeek strict JSON 意图分类器，taxonomy 覆盖 `plan_advice`、`quote`、`bind_vehicle`、`ocr`、`query_policy`、`send_order_link`、`confirm`、`deny`、`out_of_scope`、`needs_clarification`。
- 输出主意图、次级意图、置信度、白名单实体、是否需要确认、脱敏短原因和来源；模型只分类，不回答用户、不选择工具。
- 加入确定性守门：确认/否认必须有 `pending_action`，高风险动作先确认，低置信、超时和非法 JSON 不得默认进入报价。
- 将“买险怎么选”归为 `plan_advice`，只检索和给出 grounded advice，不追问车牌/VIN/证件号，不调用 quote/bind；用户确认正式报价后进入现有收集流程。
- 保留 quote precheck 与交强险硬约束；默认使用 `llm` 模式，并提供 `shadow` 灰度观测与 `keyword_only` 快速回滚。

**最终设计决策与原因**

- `intents.py` 作为唯一分类入口：默认 `llm` 采用通过严格 schema、置信度和脱敏校验的 DeepSeek JSON；`shadow` 可灰度观测，`keyword_only` 可快速回滚。
- `SessionState.pending_action` 记录待确认动作，ReAct 层消费 `confirm/deny`，无上下文确认只提示澄清，不触发工具。
- `plan_advice` 在 ReAct 中独立提前返回：检索知识库、生成确定性建议、设置 `pending_action=formal_quote`，但不进入缺字段追问。
- 交强险调高等硬约束仍在通用澄清前执行，避免意图不确定时绕过业务边界。

**收益**

- “我的车是油车，我想要购买车险，我应该怎么选择方案？”稳定识别为方案建议，不再误走报价。
- 正式报价、下单链接等动作有确认闸门，降低误调用工具和误收集 PII 的风险。
- DeepSeek 输出被限制为结构化分类结果，实体只允许低敏业务键，trace 和 prompt context 做最小化脱敏。
- 有标注 JSONL 和离线 evaluator，可持续扩展 badcase。

**备选方案**

- 纯规则：可控但覆盖自然语言较弱，仍保留为 `keyword_only`。
- 纯 LLM：表达能力强但 schema、低置信和超时风险高，不适合作为唯一业务闸门。
- LLM 分类后直接执行工具：链路短，但不能满足车险报价前确认、precheck 和敏感字段保护要求。

**风险与缓解**

- 风险：DeepSeek JSON 格式或置信度异常。缓解：`complete_json` 失败返回 `None`，分类回退规则，且永不默认 `quote`。
- 风险：用户短句“确认/不要”缺少上下文。缓解：必须存在 `pending_action` 才能转成业务动作。
- 风险：方案建议被误当正式报价。缓解：`plan_advice` 不收集 PII、不调用工具，只在用户再次确认后进入报价流程。
- 风险：模型抽取敏感实体。缓解：实体白名单和 PII key 过滤，原因字段做脱敏和长度限制。

**验证**

- `.\.venv\Scripts\python.exe -m py_compile services\agent\agent_core\intents.py services\agent\agent_core\llm.py services\agent\agent_core\state.py services\agent\agent_core\react_agent.py tests\test_intents.py tests\evaluate_intents.py` 通过。
- `.\.venv\Scripts\python.exe -m unittest tests.test_intents tests.test_quote_validation tests.test_retrieval_constraints`：19 项通过。
- `.\.venv\Scripts\python.exe tests\evaluate_intents.py`：8/8 命中，accuracy=`1.0`。
- 真实 DeepSeek 分类验证：目标问句返回 `intent=plan_advice`、`confidence=0.95`、`source=model`。
- 真实端到端验证：完成 Milvus TopK 召回与 rerank 后返回方案建议，未追问车牌/VIN，未调用绑车或报价工具。
- `git diff --check` 通过，仅出现工作区 CRLF normalization warning。

**面试官可能问**

- 问：为什么 DeepSeek 只分类不回答？答：意图分类属于路由决策，回答和工具调用必须由 ReAct 与业务 guardrail 控制，避免模型把咨询直接升级为报价动作。
- 问：为什么默认 `llm`，还保留 `shadow`？答：当前目标是使用完整模型承担线上意图识别；`shadow` 用于新版本灰度比对，异常时可切 `keyword_only`。
- 问：为什么 `plan_advice` 不追问车牌和 VIN？答：方案建议是低风险咨询，只有正式报价才需要车辆和身份字段，过早收集会增加隐私风险和体验成本。
- 问：确认为什么放在 state 而不是只看文本？答：短句必须依赖上下文，否则“可以”“不要”会在多轮对话中被误解释。

**可能追问**

- 如何把 shadow 模型结果记录为离线评估样本而不暴露 PII？
  - 回答：只记录规则结果、模型结果、置信度、reason code、允许的非敏感实体、输入长度/语言特征和不可逆文本哈希，不保存原始 utterance、车牌、VIN、姓名或证件号。差异样本需要人工复核时应进入受控脱敏数据集，使用短期权限、审计和保留期限；当前 `shadow` 只选择规则结果，完整差异采集仍需补充。
- 如何扩展标注集并计算每个意图的 precision/recall？
  - 回答：从脱敏真实分布、历史澄清、低置信和规则/LLM 分歧中分层抽样，双人标注主意图、次意图、上下文和实体，版本化保存。对每个意图计算 one-vs-rest TP/FP/FN、precision、recall、F1 和混淆矩阵，同时报告 macro、weighted 与高风险意图的单独门槛；多轮确认必须把 pending context 纳入样本。
- 多意图请求如“先给建议再报价”如何拆成任务队列？
  - 回答：把分类器的 primary/secondary intents 转成有依赖的 typed commands，例如 `plan_advice -> request_quote_confirmation -> collect_slots -> submit_quote`；每个 command 有前置条件、状态版本和幂等键。当前代码保留 `secondary_intents` 但没有持久任务队列，因此现阶段应先完成建议，再显式询问是否进入正式报价，不能在一轮内直接调用报价。
- DeepSeek 与规则冲突时怎样设置报警和人工抽样审核？
  - 回答：高风险控制语义和明确规则始终由确定性结果覆盖，shadow/llm 模式记录 rule/model disagreement、置信度差和最终采用结果。按意图、版本和风险级别计算分歧率，超过基线或出现 quote/query_policy 越权倾向时报警；人工抽样优先覆盖高置信冲突、低置信、PII 和新表达，并将复核结果回写标注集而不是直接在线改规则。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 已完成只读方案规划。
- Review agent：独立 `gpt-5.5` 已完成只读评审。
- Execution agent：独立 `gpt-5.5` 按批准计划完成实现，未回滚无关改动。
- 本次执行吸收评审重点：默认真实 LLM 分类、确认上下文、严格 schema 失败安全回退、方案建议不收集 PII，以及保留 precheck/交强险硬约束。

### 2026-07-13 - 方案建议 Grounded RAG 修复

**涉及范围**

- `services/agent/agent_core/intents.py`
- `services/agent/agent_core/react_agent.py`
- `.env.example`、`README.md`
- `tests/test_intents.py`、`tests/test_plan_advice.py`、`tests/fixtures/intent_labeled.jsonl`

**批准计划**

- 增加受控 `energy_type` 实体并贯通意图、会话和方案生成，当前轮明确车型覆盖历史值。
- 保持 Milvus TopK 20 与 rerank Top 5，将前三条有效片段正文、ID、来源和必要 metadata 交给 DeepSeek 生成严格 JSON 回答。
- 将知识片段视为不可信证据，限制长度并校验 PII、内部编码、绝对承诺、能源语境和 citation。
- 区分有证据但生成失败、无有效证据和检索异常三类降级；不调用报价/绑车工具，不收集 PII，继续使用正式报价确认闸门。
- 补齐能源类型、状态覆盖、grounding、安全拦截、故障降级和真实 DeepSeek + Milvus 回放测试；知识已正确入库，本次不重新写 Milvus。

**最终设计决策与原因**

- `energy_type` 只允许 `fuel`、`new_energy`、`hybrid_unspecified`，模型遗漏时由确定性抽取补齐；插混、增程和未明确技术路线的混动保守归为待确认类型。
- `plan_advice` 不再使用硬编码油车正文。生成 prompt 只包含脱敏当前问题、规范能源类型和最多三条受限证据，不携带 Redis 中的车牌、VIN、姓名或证件号。
- DeepSeek 输出固定为 `answer/energy_type/citations`，citation 必须属于当前召回集合。程序统一追加来源、非正式报价声明、不收集 PII 和确认入口。
- 意图识别保持 5 秒超时；grounded answer 使用独立 `ADVICE_LLM_TIMEOUT_SECONDS=15`。真实诊断证明 5 秒会触发安全 fallback，15 秒可返回合法 JSON。
- 模型或校验失败时使用能源感知的确定性安全建议；无证据时明确不伪造个性化方案。现有 `pending_action=formal_quote` 和工具调用边界保持不变。

**收益与备选方案**

- 收益：召回片段正文真正影响回答，新能源问题不会再套用油车话术，并可追溯到具体 chunk。
- 备选一：直接按 `energy_type` 读取结构化方案模板，稳定且低成本，但难以结合用户自然语言场景与多条证据。
- 备选二：保留三套能源类型固定模板并只附 RAG 来源，改动小但仍属于挂来源，不能证明正文 grounded。
- 当前方案保留 LLM 表达能力，同时以严格 schema、citation 和确定性降级控制风险。

**风险与缓解**

- 生成延迟和费用增加：意图与方案使用独立超时，检索或生成失败均可安全降级。
- RAG prompt injection：片段按不可信 JSON 数据传入，过滤指令特征、PII，并限制单片与总长度。
- 幻觉或越界承诺：拒绝伪造 citation、`DEMO_*`、敏感字段和“一定赔、保证承保、最便宜”等表达。
- 能源类型歧义：混动、插混、增程不武断等同纯电；当前轮纠正覆盖历史状态。
- 本地 BGE 冷启动仍较慢，且 PyMilvus ORM API 有 3.1 弃用警告；这两项不影响本次正确性，后续需独立优化。

**验证**

- 全量 `unittest discover`：31 项通过。
- 离线意图回放：15/15 命中，accuracy=`1.0`。
- 知识库 `--validate-only`：11 个文档、103 个 chunk、0 个超长片段、0 个 metadata 缺失、0 个 PII 告警。
- 真实检索：新能源 FAQ 排名第一，rerank score=`0.9961`；新能源方案模板进入前五。
- 真实 DeepSeek 诊断：5 秒返回空并安全降级；15 秒返回合法 grounded JSON，citation 全部来自输入证据。
- 真实端到端回放：识别 `plan_advice`，完成 Milvus + rerank，回答结合“电车 + 城市通勤”，引用三个真实 chunk，未索要 PII，未调用报价或绑车工具。
- `git diff --check` 通过，仅有 CRLF normalization warning。

**面试官可能问与追问**

- 问：为什么这次不重新入库？答：新能源规则已存在且真实召回排名第一，根因是回答层没有消费片段正文。
- 问：如何证明不是给固定模板挂来源？答：生成输入包含当前问题和片段正文，输出 citation 必须属于当前召回集合，并用电车城市通勤真实回放验证场景差异。
- 问：如何防止知识库 prompt injection？答：片段是不可信数据，进入 prompt 前做长度、PII 和指令特征过滤，模型输出再做严格 schema 与安全后置校验。
- 问：为什么意图和回答使用不同超时？答：分类输出短且处于路由关键路径；grounded answer 输入更长，需要独立预算，二者失败都能确定性降级。
- 追问：如何量化 citation faithfulness、回答 groundedness 和能源类型 precision/recall？如何把方案生成迁移到流式调用并保持后置校验？
  - 回答（当前）：现有 `verify_citation_ids` 只校验引用 ID 属于本次 EvidenceRef 集合、完整且不重复，不能证明引用能支持对应 claim。下一步应把回答拆成原子 claims，分别计算 entailment 支持率、矛盾率和无证据率；能源类型继续按标注集计算 precision/recall/F1。严格安全场景应先完成结构化生成与全量校验，再分块发送最终文本，不能把未校验 token 直接流给用户。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读规划，确认无需重新入库。
- Review agent：独立 `gpt-5.5` 完成只读评审，补充实体枚举、引用集合校验和三类降级要求。
- Execution agent：独立 `gpt-5.5` 完成主体实现与测试；主 agent 审查后补充当前问题透传、统一业务边界和方案生成独立超时，并完成真实验证。

### 2026-07-13 - 多轮报价状态机与 Case 测试体系

**涉及范围**

- `services/agent/agent_core/state.py`
- `services/agent/agent_core/quote_flow.py`
- `services/agent/agent_core/slot_filling.py`
- `services/agent/agent_core/react_agent.py`
- `services/agent/agent_core/tools.py`
- `services/agent/cli.py`
- `tests/fixtures/quote_flow/`、`tests/helpers/`、`tests/runners/`
- 报价状态机、字段抽取、工具契约、CLI 与状态隔离相关测试
- `README.md`、`docs/design.md`

**批准计划**

- 用显式 `active_process + quote_stage + pending_confirmation` 替代一次性 `pending_action` 承担完整报价流程。
- 将入口、敏感字段和最终提交三类确认分开；字段变化使关联 digest 失效，重复确认不得重复调用工具。
- active quote 优先执行确定性 slot filling，字段消息不因 LLM `needs_clarification` 中断。
- 中文解析覆盖全角标点、城市代码/小型城市表、方案别名和“按刚才推荐的”；canonical plan 必须影响报价 `riskList`。
- RAG 仅用于方案建议和规则解释，绑车、补参、precheck 和提交不检索。
- CLI 同时支持 one-shot、单进程 `--interactive` 和 `--case-file`；建立可执行 Golden Case runner、真实 smoke 和覆盖率验收。

**最终设计决策与原因**

- 新建纯 `quote_flow` reducer，阶段包括入口确认、车辆收集、报价资料收集、敏感确认、precheck、提交确认、提交及成功/重试/修正/人工分支。Reducer 不直接调用工具，便于穷举状态转移。
- `slot_filling` 在报价流程内先于 intent LLM，支持广州、深圳、北京、上海、杭州的小型映射；未知或冲突城市必须澄清。本轮不维护全国城市数据资产。
- 敏感确认和提交确认均展示掩码摘要，不回显完整证件、VIN 或车牌。提交使用 `requestDigest + submissionId`，工具层保留最终幂等和 precheck 防线。
- canonical plan 最小集合为 `basic`、`standard_family`、`vehicle_damage+tpl_300w`、`enhanced_city`；报价请求的 `riskList` 根据方案构造。
- Redis session key 使用 `user_id + session_id`，旧 key 只在用户一致时兼容读取。保留 revision 字段，但按评审意见延后 Redis CAS、事件溯源和完整城市表。
- CLI 持续模式在一个进程中复用 Agent、Retriever、BGE 和 reranker；one-shot 继续用于脚本、CI 和接口模拟。

**收益与备选方案**

- 收益：首次确认后可持续完成绑车、补参、敏感确认和提交；低置信意图不再打断 active quote，RAG 不再污染执行链路。
- 备选一：只扩展 `pending_action` 和早退顺序，改动较小，但组合状态、确认失效和失败恢复仍不可维护。
- 备选二：引入 LangGraph 或完整工作流引擎，可获得 checkpoint/interrupt，但对当前 Demo 增加依赖与迁移成本。
- 备选三：事件溯源提供最强审计能力，但需要投影、补偿和数据治理，留作真实保司接入后的生产化方向。

**风险与缓解**

- 旧 session 迁移错误：按 payload 用户匹配读取，默认字段兼容反序列化，并增加跨用户同 session 隔离测试。
- 错误确认或重复提交：三类 confirmation 分离并绑定 digest；quote tool 对相同 request digest 返回已有结果。
- 城市映射不完整：只支持明确小表，未知、省级或冲突输入必须追问，不猜测代码。
- 方案与工具请求不一致：工具契约测试断言不同 canonical plan 生成不同 `riskList`。
- 状态机分支遗漏：使用 branch coverage 和 Golden Case 双重验收，不只统计测试数量。

**Case 测试流程**

- Golden fixtures 每轮定义输入、期望 stage/action/tool 调用数、RAG 调用数和 forbidden actions。
- 核心集覆盖 direct quote、advice-to-quote 和用户报告的原始混动 badcase。
- 单元层覆盖 slot、城市纠正、三类确认、确认失效、precheck、bind 失败、retry/manual/repair、幂等及动态 `riskList`。
- 状态层覆盖不同用户复用相同 session id 不串数据。
- 真实 smoke 使用单进程 `--case-file`，依次验证 DeepSeek、Milvus、Redis、绑车、补参、敏感确认、precheck 和 quote。

**验证**

- 全量 `unittest discover`：56 项通过。
- Golden Case runner：3/3 通过，包含原始 badcase；禁止行为 0 次。
- Branch coverage：`quote_flow=100%`、`slot_filling=93%`、合计 `97%`，超过新增模块 90% 门槛。
- 真实单进程 smoke：8 轮完成 `plan_advice -> collecting_vehicle -> collecting_quote_data -> awaiting_sensitive_confirmation -> awaiting_submit_confirmation -> quoted`。
- 真实 smoke 中 RAG/BGE 只在第一轮执行一次；bind tool 一次、quote tool 一次；城市代码 `440100` 正确保存，字段消息未进入 `needs_clarification`。
- 敏感确认与提交摘要均脱敏；最终报价总保费 `1310`，进入投保链接引导。
- `git diff --check` 通过，仅有 CRLF normalization warning。

**面试官可能问与追问**

- 问：为什么选择纯 reducer 而不是 LangGraph？答：当前流程规模可用显式输入输出穷举状态转移，依赖更少且更容易做确定性 Case 回放。
  - 当前补充：这是 2026-07-13 的历史取舍。现在已经采用 LangGraph 负责跨节点编排，同时继续保留纯 reducer 负责报价领域决策；两者是分层组合，不再是二选一。
- 问：如何防止一句“确认”误触发报价？答：确认必须匹配当前 kind 和字段 digest，一条消息只消费一种 pending confirmation。
- 问：为什么报价补参不走 RAG？答：补参和工具提交是确定性执行路径，RAG 只提供知识证据，不应决定状态推进。
- 问：precheck 为什么执行两层？答：流程层负责用户交互和阶段转移，工具层负责真实调用前最后防线。
- 问：如何证明不是只修了一条 badcase？答：Golden Case、状态分支覆盖、slot 固定集、工具契约和真实 smoke 分层验收。
- 追问：接真实保司后如何引入 Redis CAS、分布式幂等、完整地区目录和事件审计？
  - 回答：为 session 增加单调 `state_version`，更新时使用 Redis `WATCH/MULTI` 或 Lua 比较版本后原子写入，冲突则重新加载 reducer；报价和链接使用 digest 派生幂等键，并通过 Redis `SET NX`、数据库唯一键及保司侧幂等共同兜底。地区目录做版本化代码表和生效期校验；每次状态迁移、工具请求/结果、重试和人工接管写入 append-only event/outbox，PII 只存引用或脱敏值。当前 StateStore 是普通读写，尚未实现 CAS 和事件账本。

**延期项**

- Redis CAS、事件溯源、全国城市表、真实保司接口和真实 OCR 不进入本轮；它们不阻塞当前 Demo 的完整多轮报价闭环。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读规划，设计阶段模型、测试分层和验收门槛。
- Review agent：独立 `gpt-5.5` 完成只读评审，将范围收敛为轻量 reducer，明确延后 CAS、完整城市表和事件溯源。
- Execution agent：独立 `gpt-5.5` 完成主体状态机、slot、工具、CLI 和测试实现；主 agent 审查后补充 runner CLI、原始 badcase、掩码摘要、用户级 session 隔离和覆盖率分支测试。

### 2026-07-13 - 需求驱动首版试算与版本化重报价

**涉及范围**

- `services/agent/agent_core/quote_plan.py`
- `services/agent/agent_core/quote_flow.py`
- `services/agent/agent_core/slot_filling.py`
- `services/agent/agent_core/react_agent.py`
- `services/agent/agent_core/state.py`
- `services/agent/agent_core/tools.py`
- `tests/test_quote_plan_adjustments.py`、`tests/test_quote_tool_contracts.py`
- `tests/fixtures/quote_flow/`、`tests/runners/quote_case_runner.py`
- `README.md`、`docs/design.md`

**批准计划**

- 正式报价只收集车辆、车主、证件号和投保城市，不再把 `coverage_plan` 或“保障方案”作为用户必填字段。
- 从用户自然语言提取能源、场景、预算、乘员和明确偏好，形成 session-only `need_profile`，再确定性派生 canonical plan 与首版 `riskList`。
- 未提供预算时生成可解释的安全均衡“首版试算”，展示默认假设和暂未纳入项，不宣称是最优或最便宜方案。
- 首次报价后区分解释问答与明确方案补丁；问答不修改状态、不调用报价，白名单补丁进入确认和版本化重报价。
- 降低保障必须先解释保障缺口并确认；每次有效调整生成新版本，保留 plan/quote history，撤销也作为新版本记录。
- 使用 canonical request digest 保证提交幂等；重报价失败时保留上一份成功报价快照。

**最终设计决策与原因**

- canonical plan 使用结构化 coverage item，而不是用户可见的固定方案代码。旧 `coverage_plan` 仅用于懒迁移和工具兼容，不能再触发追问。
- 无预算默认值只叫“首版试算”，包含交强险、车损险、三者险 300 万和基础乘员保障；默认假设明确展示，避免把规则默认值包装成个性化最优推荐。
- 已报价后的“车损不用买吗？”“为什么贵”“包含什么”等属于 Q&A；只有“三者险 500 万”“加道路救援”“去掉车损险”“便宜点”等明确指令才形成 patch。
- 移除车损险、降低三者额度和最低保障等降保动作先展示风险缺口并要求确认；普通增保也必须展示可读方案并确认后才重新试算。
- plan version 与 quote history 最多保留 10 条；报价摘要记录父版本、方案 digest、请求 digest、调整理由、保费差额和报价号，重复确认不产生重复报价。
- 主审真实回放发现并修复三个实现缺口：新增保障后重新计算“暂未纳入”；模拟三者保费随额度变化且不同请求生成不同报价号；报价轨迹仅展示 digest、版本和校验状态，不倾倒内部结构。
- “投保城市”字段不再误识别为“城市通勤”；用户明确要求医保外用药时会直接进入派生方案。

**收益与备选方案**

- 收益：用户无需理解产品方案代码即可完成首次报价，并能围绕真实报价自然提问、调整和对比价格差异。
- 备选一：让用户从基础/标准/增强三个固定套餐中选择。实现简单，但把产品建模责任转嫁给用户，也无法表达自然语言需求组合。
- 备选二：让 LLM 直接生成保司 `riskList`。表达灵活，但字段约束、幂等、审计和安全边界难以保证。
- 备选三：每次调整覆盖当前方案而不保留版本。状态更少，但失败恢复、撤销、价格对比和问题追踪都缺少依据。

**风险与缓解**

- 风险：缺少预算时默认方案被用户误解为最佳方案。缓解：统一称“首版试算”，展示假设与未纳入项，并允许后续调整。
- 风险：解释性问题误触发重报价。缓解：问题句优先进入 Q&A，只有明确修改动词和白名单参数才生成 patch。
- 风险：降保造成保障缺口。缓解：单独的 patch confirmation 先解释自付和责任覆盖风险，再进入提交确认。
- 风险：重报价失败覆盖旧结果。缓解：`current_quote_snapshot` 只在报价成功时更新，失败分支保留上一成功版本。
- 风险：用户可见文案与实际 `riskList` 不一致。缓解：方案摘要、请求映射和 digest 都由同一 canonical plan 生成，并用工具契约测试验证。
- 风险：Demo 保费固定导致版本对比失真。缓解：模拟器按三者额度和险种组合计算保费，并让报价号绑定请求 digest。

**Case 测试流程**

- 首版报价：无预算完成资料收集后自动生成首版试算，不得追问保障方案。
- 需求差异：城市通勤、高速家庭、低预算、高保障、乘员和附加险偏好必须产生可解释的不同方案。
- 报价后问答：“车损不用买吗？”等只回答，不增加 version，不调用 quote。
- 增保重报价：三者险 500 万和道路救援生成 v2，确认后只调用一次 quote，返回新报价号和保费差额。
- 降保确认：去掉车损险或便宜点先提示保障缺口；拒绝时保留 v1，确认后才生成新版本。
- 约束 badcase：“交强险调高”必须澄清为商业三者险，不能静默套用默认报价。
- 幂等与恢复：重复确认不重复报价；重报价失败不覆盖上一成功快照；撤销生成新版本并恢复原方案内容。

**验证**

- 全量 `unittest discover`：69 项通过。
- Golden Case runner：5/5 通过，覆盖无预算首版试算、报价后问答与 patch gate。
- Branch coverage：`quote_flow=94%`、`quote_plan=92%`、`slot_filling=93%`，总计 `93%`。
- 真实 DeepSeek + Milvus + Redis 十轮回放通过：首次报价 1955 元，v2 将三者险调至 500 万并增加道路救援后报价 2035 元，明确展示增加 80 元。
- 真实回放中两次请求 digest 和报价号不同；道路救援只出现在已纳入保障中；工具轨迹不展示内部 plan code 或完整请求结构。
- `git diff --check` 通过，仅有工作区 CRLF normalization warning。

**面试官可能问与追问**

- 问：为什么不用 LLM 直接生成报价参数？答：LLM 负责理解需求，canonical plan 与 `riskList` 映射由确定性代码执行，便于约束、审计、测试和幂等。
- 问：为什么无预算也能报价？答：首版试算是带明确假设的可调整起点，不是最优承诺；它让用户先看到价格，再基于结果表达取舍。
- 问：怎样区分提问与调价？答：问号和解释句优先 Q&A，只有明确修改动词、额度或白名单动作才产生 patch，且提交前还有确认闸门。
- 问：为什么降保需要两次确认？答：第一次确认接受保障缺口和方案变更，第二次确认提交新的正式试算，两者风险和审计语义不同。
- 问：重报价失败后当前方案和上一报价如何处理？答：新方案版本可保留用于修复，但成功报价快照不更新，界面仍能展示上一份有效结果。
- 追问：真实保司多家公司报价时如何做并发、超时、部分成功、方案归一化和跨保司价格对比？
  - 回答：为每个 carrier adapter 设置独立 deadline、并发上限、熔断和幂等键，通过 fan-out/fan-in 聚合；全局截止时间到达后返回已成功结果，失败项显示明确原因并允许重试，不让单一保司拖垮整体。各保司响应先归一到 canonical coverage、额度、免赔、附加责任、税费和有效期，再只比较等价保障；不等价方案必须展示保障差异，不能只按总价排序。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读规划，定义需求画像、首版试算、Q&A/patch 分流、版本和验收标准。
- Review agent：独立 `gpt-5.5` 完成只读评审，强调无预算不得宣称最佳、降保必须确认、提问默认不修改方案。
- Execution agent：独立 `gpt-5.5` 按批准计划实现主体代码、文档和测试。
- 主 agent：完成全量测试、覆盖率和两次真实链路回放；根据真实输出补齐未纳入项同步、动态保费/报价号、需求误识别和轨迹收敛。

### 2026-07-13 - 最终方案确认与投保链接闭环

**涉及范围**

- `services/agent/agent_core/quote_flow.py`
- `services/agent/agent_core/quote_plan.py`
- `services/agent/agent_core/react_agent.py`
- `services/agent/agent_core/tools.py`
- `services/agent/agent_core/state.py`
- `tests/test_order_link_flow.py`
- `tests/fixtures/quote_flow/core_quote_cases.jsonl`
- `tests/fixtures/quote_flow/real_smoke_hybrid.json`
- `tests/runners/quote_case_runner.py`
- `README.md`、`docs/design.md`

**批准计划**

- 将投保链接流程纳入确定性报价 reducer，修复 `quoted` 阶段拦截 `send_order_link`、使旧通用工具路由不可达的问题。
- 扩展 `quoted -> awaiting_final_plan_confirmation -> creating_order_link -> order_link_ready`，并提供一次自动重试和人工承接。
- “好，就这个，发送投保链接”和“确定方案”视为明确选定当前最终方案并创建链接；仅说“发投保链接”时先展示摘要并等待确认。
- 链接严格绑定最新有效 `current_quote_snapshot`，校验方案版本、plan digest、request digest、报价号、保司和有效期。
- `create_order_link` 使用最小无 PII 契约和稳定幂等键；禁止默认 quote id，重复请求返回同一链接，新报价生成新链接。
- 修复 Demo 报价有效期硬编码为历史时间的问题；补齐失败、取消、重试、人工、版本失配和脱敏测试。

**最终设计决策与原因**

- 投保链接不再从 `react_agent` 的通用节点旁路触发，所有下单前置条件和确认都由 `quote_flow` 统一管理，避免两套状态与 digest 规则分叉。
- `current_quote_snapshot` 是下单唯一权威来源，新增 quote status、quote no、carrier 和 expiry。散落在 slots 中的 `quote_id` 即使被手工写入，也不能绕过快照校验。
- 最终报价摘要由 `quote_id + carrier + plan_version + plan_digest + request_digest + expiry` 规范化计算；工具层再次重算并校验 `final_quote_digest` 和 `idempotency_key`，不只信任调用方。
- 工具参数不包含车牌、VIN、姓名或证件号；Demo URL 使用不透明 token，不暴露报价号。token 只保存在 session，trace 和 Golden Case 报告会替换为 `<order_link>`。
- 明确方案选择可单轮创建链接；裸“确认”在 `quoted` 无副作用。裸链接请求先确认，等待期间的 Q&A 会返回报价态，方案 patch 会取消旧链接确认并优先进入调整。
- 等待链接确认时“取消”只取消创建链接并保留报价，不再误取消整个报价流程。
- 新 plan patch 会将旧链接标记为 `superseded`；只有新版本成功重报价后才能创建新链接。失败重报价保留上一成功快照用于展示，但不能冒充当前方案下单。
- Demo 报价有效期改为当前时间后两小时，保证真实回放可验证过期守卫和成功下单路径。

**收益与备选方案**

- 收益：报价、方案调整、最终选择和下单链接形成连续闭环，用户无需跳出当前会话或重复提供资料。
- 备选一：在 `react_agent.py` 对 `send_order_link` 加 quoted 特判。改动较小，但会形成第二套确认、有效期和版本校验，不采用。
- 备选二：报价成功后退出 quote process，交回通用 ReAct 路由。会破坏报价后 Q&A、调整与重报价的一致性，不采用。
- 备选三：允许用户在失败重报价后选择旧成功版本下单。更灵活，但需要显式版本选择和风险提示，本次先 fail closed。

**风险与缓解**

- 错绑旧报价：链接只绑定成功快照和当前 canonical plan，任一 version/digest 不一致即零工具调用。
- 重复下单：会话层先复用已生成链接，工具层以稳定 key 幂等返回同一结果。
- 复合指令误下单：方案 patch 优先；同时包含调整和下单的高风险句子先澄清，不创建链接。
- 链接或 PII 泄漏：工具使用最小参数，URL 不包含 quote id，profile 排除 session-only 字段，trace/runner 做 token 和 PII 脱敏。
- 临时系统失败：同一幂等 key 自动重试一次，第二次失败转人工并保留有效报价。
- 当前幂等缓存为进程内存；生产环境仍需 Redis `SETNX`、数据库唯一键或保司侧幂等能力处理多实例并发。

**Case 测试流程**

- 精确回归“好 就这个吧给我发送投保链接”和“确定方案”。
- 裸“发投保链接”先确认，裸“确认”在 quoted 不创建链接。
- 等待确认期间可取消、提问或修改方案；取消仅保留报价，Q&A 不创建链接，patch 优先进入重报价。
- 已生成链接后继续提问不丢链接；再改方案使旧链接 superseded。
- 无成功快照、手工 quote id、过期/非法有效期、版本、plan digest、request digest 或 quote id 失配时零工具调用。
- 工具拒绝缺字段、PII 和摘要不一致；同一最终报价返回同一链接，新版本返回不同链接。
- 可重试失败只重试一次，恢复则 ready，继续失败则 manual handoff。

**验证**

- 全量 `unittest discover`：82 项通过。
- Golden Case runner：6/6 通过，新增 `final_plan_to_order_link`。
- Branch coverage：`quote_flow=90%`、`quote_plan=92%`、`slot_filling=93%`、`tools=89%`，总计 `91%`。
- 真实 DeepSeek + Milvus + Redis 十二轮回放通过：首报 1955 元，v2 调整为三者险 500 万并增加道路救援后为 2035 元，随后原始用户语句成功生成投保链接。
- 真实回放中“确定方案”返回同一链接，未重复调用链接工具；链接绑定 v2，URL 不包含 quote id，有效期为动态未来时间。
- `git diff --check` 通过，仅有工作区 CRLF normalization warning。

**面试官可能问与追问**

- 问：为什么链接创建仍放在 quote reducer？答：它依赖当前报价版本、确认、过期和 patch 状态，与报价后流程强耦合；统一 reducer 才能保证状态与审计一致。
- 问：为什么不能只检查 quote_id？答：quote_id 可能残留或被错误写入，必须同时绑定成功快照、当前方案 digest 和已提交请求 digest。
- 问：为什么“确定方案”可以直接创建？答：它在已报价上下文中是明确最终选择；系统仍会先执行完整快照校验，裸“确认”则不会触发下单。
- 问：如何保证重复点击不重复创建？答：会话层复用当前 link，工具层使用最终报价摘要作为幂等键；生产环境再由共享存储唯一约束兜底。
- 问：方案调整后旧链接如何处理？答：patch 立即标记 superseded，只有新方案成功报价后才可生成新链接，失败时禁止旧报价冒充当前方案。
- 追问：多保司、多实例环境如何设计订单草稿、链接有效期、幂等记录和人工接管的一致性？
  - 回答：订单草稿应持久化到共享数据库，绑定 user/tenant、carrier、quote_id、plan/request digest、状态版本和 expiry；幂等键建立唯一约束，链接 token 只引用草稿 ID，不携带 PII。创建流程使用事务 outbox 或 saga 协调本地草稿与保司调用，多实例通过数据库唯一键/Redis 锁避免重复；过期、superseded 和人工接管都是显式状态，人工处理也必须沿用同一幂等键和审计链。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读规划，识别 quoted reducer 抢占、硬编码过期时间和工具契约缺口。
- Review agent：第一次独立 `gpt-5.5` 因网络流中断；重试后的独立 `gpt-5.5` 完成只读评审，要求以成功快照为权威并收紧零调用负向测试。
- Execution agent：另一名独立 `gpt-5.5` 实现核心状态、工具契约和 9 个专项测试；因执行时间过长被主 agent 要求停止并交付当前结果。
- 主 agent：完成全量审查，补充 digest 工具层复核、pending confirmation 中断、取消语义、trace/Case token 脱敏、死代码清理、Golden Case、文档、覆盖率及真实链路验证。

### 2026-07-18 - 阶段性全量测试与 RAG 质量评测基线

**涉及范围**

- `tests/fixtures/target_user_full_cases.jsonl`
- `tests/fixtures/rag_retrieval_gold.jsonl`
- `tests/runners/rag_eval_runner.py`
- `tests/fixtures/rag_eval_offline_validation_20260718.json`
- `tests/fixtures/rag_eval_result_20260718.json`
- `docs/test-report-2026-07-18.md`
- Docker Compose 基础设施、知识库、CLI、Redis 与可观测链路

**批准计划**

- 启动 Redis、etcd、MinIO、Milvus、Attu、OTel Collector、Prometheus 和 Grafana，并执行应用级健康检查。
- 回归现有 82 项测试，新增并实际执行不少于 60 个目标用户与边缘场景 case。
- 建立独立 RAG gold 和评测器，分开计算候选召回 Recall@20 与重排后的 Recall@5、HitRate@5、MRR@5、NDCG@5、过滤准确率、保司泄漏和延迟。
- mock、stub、真实 Docker/Milvus 与外部 LLM 分层统计；真实依赖失败时不得伪造指标。
- 使用独立 QA collection，避免污染默认 Milvus collection；输出完整中文 Markdown 测试报告。

**最终设计决策与原因**

- 采用分层测试结果：L1 确定性回归、L2 真实基础设施 smoke、L3 真实 RAG/LLM；不同层级成功率不合并，避免把 FakeRetriever、DisabledLLM 或 Demo tool 当成生产 E2E。
- 新增 60 条 UTF-8 中文 case，每条包含唯一 `case_id`、场景、turn、机读期望、最终断言和标签；其中可直接回放的用户输入与需要前置状态/故障注入的规范型用例分开解释。
- RAG gold 以 source path、过滤条件、相关性等级和禁止保司为稳定标签，不只依赖会随文档变化的 chunk id；评测器同时提供离线公式校验和真实 TwoStageRetriever 模式。
- 离线 gold 校验中的理想 1.0 仅证明 JSONL 和指标公式可运行，不作为真实召回率；BGE-M3 无法下载时所有真实召回和性能指标统一标为 Blocked。
- 真实入库使用 `insurance_knowledge_chunks_qa_20260718`，不清空或覆盖默认 collection。

**收益与备选方案**

- 收益：形成可版本化的 60 场景回归基线、20 条 RAG gold、可复现指标工具和发布风险报告，并能定位意图、状态机、检索、重排或环境阻塞的责任层。
- 备选一：只运行现有 82 项单元测试和 4 条 benchmark。速度快，但无法代表真实用户表达或 RAG 质量，不采用。
- 备选二：只新增 mock Golden Case。适合 CI，但不能证明 Milvus、BGE 和 Redis 真实链路，不作为唯一结论。
- 备选三：使用脱敏生产查询做影子回放。业务可信度更高，但需要数据授权、标注治理和隐私评审，留作后续。

**风险与缓解**

- BGE-M3 和 reranker 下载受 `WinError 10013` 阻塞：保留失败证据，不重试伪造结果；后续在预置模型缓存或允许访问 Hugging Face 的测试机复测。
- 60 条新增场景有 22 条断言失败：逐条记录产品缺陷、契约待澄清或测试前置状态不足，禁止用总体平均掩盖。
- 现有知识库 103 个 chunks 中有 49 个 short chunks：建议评估合并阈值或父子 chunk，降低低信息召回噪声。
- 提示注入 case `TU-039` 进入方案咨询并调用 mock RAG：列为 P0，上线前增加检索前安全拦截并用真实 RAG 复测。
- 真实保司、真实 OCR、正式 MCP transport 和外部 LLM 未完成或未验证：报告明确排除生产级端到端放行结论。

**验证**

- 主进程启动并验证 8 个 Compose 容器；Redis `PONG`、etcd endpoint healthy，MinIO、Attu、Prometheus、Grafana、OTel Metrics 和 Milvus health 均为 HTTP 200。
- 全量 `unittest discover`：执行代理和主进程复核均为 82/82 通过。
- 知识库 validate-only：11 份文档、103 个 chunks、缺失 metadata 0、PII warning 0、short chunks 49。
- 新增 60 条 case 实际回放：38/60 通过；可直接回放子集 TU-001～040 为 24/40 通过；22 条失败原因已进入测试报告。
- RAG gold：20/20 唯一且结构合法；runner `py_compile` 和 `--validate-gold` 通过。
- 真实 RAG：独立 QA collection 入库在 BGE-M3 下载阶段被环境网络权限阻塞，0/20 查询完成，Recall、MRR、NDCG 和延迟均不判定。
- CLI 正式报价入口、Redis StateStore/UserStore、OTel metrics 和 Grafana health smoke 通过。

**面试官可能问与追问**

- 问：为什么 82 项全通过仍不能放行？答：现有测试主要覆盖确定性代码，新增真实用户表达只有 38/60 通过，且真实 RAG 质量无可用数据。
- 问：为什么同时测 Recall@20 和 Recall@5？答：前者定位向量候选召回丢失，后者结合 reranker 结果定位排序或截断问题。
- 问：离线 1.0 为什么不是召回率？答：它使用合成理想排序校验 gold schema 和公式，没有调用 embedding、Milvus 或 reranker。
- 问：如何避免评测污染开发数据？答：使用独立版本化 QA collection，记录知识库、模型和搜索参数，不清空默认 collection。
- 追问：gold 标签如何建立业务可信度？答：当前属于测试标签回归基线；生产前需初标加独立复核、分歧处理和知识库版本绑定。
  - 补充：每条 query 应记录标注指南版本、初标人、复核人、完整相关集合是否穷尽、相关性等级和裁决结论；以 Cohen's kappa 或一致率监控标注质量。gold 必须与知识库 commit、chunker、embedding revision 和 collection 指纹绑定，失败样本修复后进入独立 holdout，避免“按测试题改答案”造成评测污染。

**后续事项**

- 在具备 BGE-M3 与 reranker 模型缓存的环境完成 20 条真实 gold、warm benchmark 和 grounded/citation 评测。
- 修复或确认 22 条新增场景，优先处理 `TU-039` 提示注入和意图同义表达覆盖。
- 将需要前置状态的规范型 case 改为多轮 fixture 或支持显式 initial state/fault injection 的 runner 后复测。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读测试规划和指标/退出标准设计。
- Review agent：技能原要求 `gpt-5.5` 当前不可用；经用户明确授权，由独立 `gpt-5.6-terra` 完成只读评审，要求分层统计、独立 collection 和两阶段 RAG 指标。
- Execution agent：经用户明确授权，由另一名独立 `gpt-5.6-terra` 创建测试资产、执行回归与 smoke、尝试真实 RAG 并生成初版报告；未修改业务实现。
- 主 agent：负责启动和健康验证 Docker 依赖，复核 82 项回归、UTF-8/唯一性、runner 与报告，并更新本评审文档。

### 2026-07-18 - 开发修复后的独立复测

**涉及范围**

- `services/agent/agent_core/security.py`
- `services/agent/agent_core/intents.py`、`react_agent.py`、`quote_flow.py`、`slot_filling.py`、`tools.py`
- `services/rag/retriever.py`、`services/rag/benchmark.py`
- `tests/runners/quote_case_runner.py`、`tests/fixtures/target_user_full_cases.jsonl`
- `tests/test_security_guards.py`、`tests/test_tool_authorization.py`、`tests/test_rag_eval_metrics.py` 及全量 tests
- `docs/retest-report-2026-07-18.md`
- `tests/fixtures/rag_eval_result_retest_20260718.json`
- `tests/fixtures/rag_benchmark_retest_20260718.json`

**批准计划**

- 主进程验证 Docker 基础设施，独立执行代理依次运行安全/授权/意图/RAG 指标专项、上一轮 22 条失败、60 条旅程和全量回归。
- 验证提示注入、越权请求、会话隔离、工具 fail-closed、报价/链接幂等及 action schema v2 对 legacy trace/state 的兼容性。
- 在确认 QA collection 无漂移后复用 103-chunk 独立 collection；强制 Hugging Face 离线模式执行 20 条真实 RAG gold。
- 将 SourceHitRate 与标准 Recall 分开；gold 未声明完整相关集合时标准 Recall 必须为 N/A。
- 执行 cold 单次以及 warmup 10、runs 100 的性能 benchmark；未完成或超时不得伪造分位数。
- 新增独立复测报告，不覆盖修复前测试基线；失败只记录和归因，不现场修改业务实现或放宽期望。

**最终设计决策与原因**

- 结果按 L1 单元/契约、L2 mock 用户旅程、L3 真实 Redis/Milvus/BGE 分层，禁止合并为单一 E2E 成功率。
- 为防止“只改期望”，记录修复代码、fixture 和 runner 的 SHA-256，并确认执行代理测试前后未修改这些文件。
- 对安全拒绝使用 Counting store/user/retriever/tool，任何读取、写入或调用都会抛错，从而直接证明拦截发生在状态加载之前。
- 复用 `insurance_knowledge_chunks_qa_20260718` 前验证 collection 存在、实体数 103、向量维度 1024、HNSW/COSINE 参数和 gold 来源；本轮无知识库、embedding 或入库逻辑漂移，因此不重建。
- RAG 报告采用 SourceHitRate@5/@20、MRR 和 chunk NDCG；标准 Recall 保持 N/A，明确同一 source 的重复 chunk 可能抬高 NDCG。
- 100-run benchmark 在 1200 秒上限内未完成，报告保留超时事实和 cold 阶段分解，不提供虚构 warm P95。

**收益与备选方案**

- 收益：独立证明开发修复将用户旅程从 38/60 提升至 60/60，同时保留真实 RAG 质量、性能和外部依赖边界的客观结论。
- 备选一：只复跑新增 12 项测试。速度快，但无法证明旧能力无回归或 22 条历史失败全部关闭，不采用。
- 备选二：只执行 60 条 mock 旅程。能验证业务契约，但不能证明真实 Milvus/BGE 质量，不采用。
- 备选三：重建 QA collection 后复测。证据更独立，但本轮无数据/模型/schema 漂移，重建会引入额外变量，故仅作为漂移后的风险分支。

**风险与缓解**

- RAG CPU cross-encoder 性能严重超标：通过阶段计时确认 rerank 是主要瓶颈，建议 GPU、ONNX、轻量 reranker 或常驻模型服务后重新压测。
- 完整 100-run warm benchmark 未完成：保留 `incomplete_timeout` 和 null 分位数，不用 20 条质量评测延迟冒充正式 benchmark。
- `ToolContext` 仍由 Agent 内部构造而非认证网关可信 claims，且缺真实资源归属验证：本轮仅声明本地参数门 fail-closed，不宣称生产多租户授权完成。
- 安全守卫属于规则型防线，仍可能受未知变体或文档注入影响：执行 Unicode/混合注入和零副作用专项，生产前仍需持续对抗集与输入治理。
- 未覆盖真实外部 LLM、保司 API、OCR 和认证网关：报告单列 E2E-001，不用 demo/mock 结果替代。

**验证**

- 基础设施：8 个 Compose 容器运行；Redis/etcd healthy；MinIO、Milvus、Attu、Prometheus、Grafana、OTel HTTP 200。
- 专项测试：28/28 通过。
- 全量 `unittest discover`：执行代理与主进程复核均为 94/94，通过且无跳过。
- 目标用户旅程：TU-001～TU-060 为 60/60；修复前 38/60，提升 22 条、36.7 个百分点。
- 安全零副作用：提示注入返回 `safety_refusal`，state/user 读写、RAG 和工具调用均为 0。
- action schema：`action_schema_version=2`、`business_action` 和 legacy `action`/旧 state 兼容探测通过；外部第三方消费者未测。
- 真实 RAG：20/20 完成，SourceHitRate@5/@20=1.000、MRR@5=0.950、chunk NDCG@5=0.956、filter accuracy=1.000、carrier leakage=0；标准 Recall=N/A。
- 性能：gold P95=11740.96ms；cold 单次 29067.25ms，其中 rerank 17834.66ms；warmup 10 + runs 100 在 1200 秒内未完成，性能判定不通过。
- Redis、CLI、OTel metrics、Prometheus 和 Grafana smoke 通过。

**面试官可能问与追问**

- 问：为什么 60/60 仍不是生产 E2E？答：旅程 runner 使用 FakeRetriever/CountingTools；真实外部 LLM、保司、OCR 和认证网关未参与。
- 问：为什么不报告 Recall@5=1.0？答：gold 只给预期来源而没有完整相关集合，1.0 是 SourceHitRate，不满足标准 Recall 的分母定义。
- 问：如何证明安全拒绝无副作用？答：用任何读写或外部调用都会抛错的 Counting 替身，安全输入仍成功返回 refusal，计数全部为零。
- 问：为什么 collection 不重建？答：实体数、schema、索引、向量维度、知识源和代码指纹无漂移，复用能保持前后可比性。
- 问：RAG 延迟瓶颈在哪里？答：cold 分段显示 Milvus search 仅约 7ms，而 CPU rerank 约 17.8s，主要瓶颈是 cross-encoder。
- 追问：GPU/ONNX 优化后如何验证并发、吞吐、批处理、模型常驻和超时降级？
  - 回答：固定 gold、candidate_k、top_n 和硬件规格，分别测试 cold 单次、模型常驻 warm、不同 batch size 与并发度，记录 QPS、P50/P95/P99、GPU/CPU/显存、队列等待和质量是否回退。用阶梯压测找到饱和点，再注入模型超时、OOM 和服务重启，验证 circuit breaker、coarse-rank 降级、超时预算和告警；当前 CPU rerank 是主要瓶颈，优化后仍必须达到同等 SourceHit/MRR/NDCG 门槛。

**后续事项**

- 优化或替换 reranker，在目标部署硬件完成 10 次以上预热和 100 次完整 warm benchmark，达到 P95 ≤300ms 后再申请性能放行。
- 接入可信认证 claims 与资源归属校验，完成跨主体/跨租户真实集成测试。
- 提供外部 LLM、保司 API 和 OCR 隔离 sandbox，补齐 L3 E2E 与故障演练。
- 为 RAG gold 补齐完整 qrels 后再报告标准 Recall@5/@20。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读复测规划，定义 22 条历史失败、60-case、真实 RAG 和性能退出标准。
- Review agent：技能原要求 `gpt-5.5` 不可用；经用户授权，由独立 `gpt-5.6-terra` 完成只读评审，收紧 SourceHit/Recall、授权可信边界、无漂移和 benchmark 证据要求。
- Execution agent：经用户授权，由另一名独立 `gpt-5.6-terra` 运行专项、全量、60-case、真实 RAG 和性能测试，只写复测报告与证据 JSON，未修改业务实现或既有测试资产。
- 主 agent：启动并验证依赖，独立复核 94 项测试、RAG/benchmark 证据和报告，并更新本评审文档。

### 2026-07-18 - 阶段测试失败根因分析与优化迭代报告

**涉及范围**

- `docs/test-report-2026-07-18.md`
- `docs/problem-analysis-report-2026-07-18.md`
- `tests/fixtures/target_user_full_cases.jsonl`
- `tests/runners/quote_case_runner.py`、`tests/runners/rag_eval_runner.py`
- `services/agent/agent_core/intents.py`、`slot_filling.py`、`react_agent.py`、`quote_flow.py`、`tools.py`
- `services/rag/retriever.py`

**批准计划与最终决策**

- 用户批准按“证据基线 → 60 条重放 → 失败 case 定向日志 → 代码路径归因 → 报告与复测门槛”的计划执行。
- 本轮仅分析和生成文档，不修改业务代码、fixture、runner 或基础设施。
- 将 22 条失败拆分为真实用户旅程实现/契约问题与测试资产 arrange 缺失，禁止把二者混为单一缺陷率。
- 安全问题 TU-039/040 定为 P0；意图/取消与 RAG 性能定为 P1；action schema 冲突定为 P2。
- RAG cross-encoder 被判定为高可信主瓶颈，但在缺少分段计时前不虚构各阶段占比。

**原因、收益与备选方案**

- 原因：原报告给出了失败现象，但未逐步连接输入、intent、control、reducer、RAG/tool 和最终 action，也未识别规范型 case 的空路径假阳性。
- 收益：形成逐 case 代码证据、可信度、优化顺序和精确复测门槛，可直接用于下一轮修复设计。
- 备选一：直接按报告建议扩充关键词。改动快，但无法解决确认词抢占、否定范围和安全前置闸门，不建议单独采用。
- 备选二：完全依赖 LLM 意图分类。覆盖表达更广，但确定性、安全性和 CI 可复现性不足，不采用为唯一方案。
- 备选三：把 20 条规范描述继续作为普通单句执行。会持续产生假阳性/假失败，不采用。

**风险与缓解**

- 测试资产尚未提交且可能变化：报告记录 commit 与关键文件 SHA-256。
- 用户输入安全不能只靠 intent：建议 agent 前置守卫与 tool/API ownership 双层校验。
- RAG 延迟受冷启动和小样本影响：建议分段计时、warm/cold 分离、目标硬件 ≥100 runs 与并发压测。
- action 修改可能影响前端和监控：先冻结 schema，再同步 runner、单测、OTel 和消费方。

**验证**

- 用户旅程 runner：60 条重放，38 通过、22 失败，与阶段报告总体一致。
- 22 条失败 case 已输出脱敏 intent/control/action/stage/tool/RAG 证据。
- 全量 `unittest discover`：82/82 通过。
- 发现并记录报告小计错误：TU-056～060 实际 3 通过、2 失败。
- 发现并记录 RAG 指标语义问题：当前 `Recall@5` 与 `HitRate@5` 按实现等价。

**面试官可能问与后续事项**

- 问：为什么 82 项全通过仍有 16 条自然旅程失败？答：既有单测覆盖确定性主路径，但同义表达、否定范围、安全输入和 action 契约的组合边界不足。
- 问：为什么不把 6 条规范型失败直接修业务代码？答：它们没有 arrange 到目标状态，实际没有执行所描述能力，必须先修测试资产。
- 问：如何证明 reranker 是瓶颈？答：候选 rows 与耗时显著同向且代码在 CPU 上对全部候选执行 cross-encoder；精确占比仍需分段计时。
- 后续：先完成 P0 安全与测试可信度设计，再修意图/取消，随后做 RAG 性能优化和全量复测。

**规划/评审/执行角色摘要**

- Planning agent：用户批准前由 `gpt-5.6-sol` 完成只读诊断计划。
- 用户随后明确要求本轮分析不再启动子 Agent；因此未启动 Review/Execution agent，主 agent 直接完成只读诊断、复现、报告写入和验证。

### 2026-07-18 - 阶段测试问题修复与安全/评测契约升级

**涉及范围**

- `services/agent/agent_core/security.py`、`react_agent.py`、`intents.py`、`slot_filling.py`、`quote_flow.py`、`tools.py`
- `services/rag/retriever.py`、`services/rag/benchmark.py`
- `tests/fixtures/target_user_full_cases.jsonl`、`tests/runners/quote_case_runner.py`、`tests/runners/rag_eval_runner.py`
- `tests/test_security_guards.py`、`tests/test_tool_authorization.py`、`tests/test_rag_eval_metrics.py`、`tests/test_intents.py`

**批准计划**

- 用户批准按问题分析报告修复，并明确允许在原要求的 `gpt-5.5` 不可用时，以两个相互独立的 `gpt-5.6-terra` 分别承担只读评审和执行。
- P0 先修输入安全前置闸门和工具授权；P1 修意图、控制语义和多轮状态；P2 升级 action/trace 契约并保持旧消费者兼容；随后修正测试可信度和 RAG 指标/计时。
- 所有被拦截输入必须在读取或写入会话、用户资料、slot 之前终止，且不得调用 RAG 或业务工具。
- 所有策略查询必须使用可信运行时上下文授权，禁止从用户文本或普通 slot 推导调用身份。

**最终设计决策与原因**

- 新增 Unicode NFKC 归一化的安全闸门，识别提示注入和跨主体操作请求；拒绝结果使用稳定 `business_action` 与 `reason_code`，并保证零状态、零检索、零工具副作用。
- 引入不可变 `ToolContext`，包含可信主体、租户、认证强度和 scope；`query_policy` 对缺失上下文、缺少 `policy:read`、弱认证、跨主体或跨租户一律 fail closed。
- 控制语义统一由 `parse_control` 判定，取消/否定优先于确认；存在 pending action 时，确定性控制结果直接返回，禁止 LLM 将“不继续了”覆盖成报价意图。
- action 契约升级为 v2：保留历史 `action` 字段兼容前端和监控，同时增加 `action_schema_version`、`business_action`、`reason_code`，trace 统一写入该结构。
- 报价确认、取消、失败重试、人工接管、敏感字段更正失效及投保链接确认均改为实际多轮状态回放；同一 session 下的状态按 `(session_id, user_id)` 隔离。
- RAG 评测将只有一个已知相关来源的命中指标正名为 `source_hit_rate`；只有 gold 声明完整相关集合时才计算标准 Recall，并按 source path 去重。NDCG 明确为 chunk 级二值来源相关性。
- 检索器记录模型加载、向量化、Milvus 连接/加载/搜索、pair 构造、重排和排序分段耗时；benchmark 分离 cold/warm，避免把模型冷启动混入稳定查询延迟。

**收益与备选方案**

- 收益：提示注入和越权在副作用前被阻断；自然语言同义表达与取消语义更稳定；action 消费方可渐进迁移；60 条旅程不再依赖空断言；RAG 指标名称和计算边界与统计含义一致。
- 备选一：只扩充意图关键词。无法解决控制词被 LLM 覆盖、安全副作用和工具层越权，不采用。
- 备选二：直接重命名旧 `action`。会破坏前端、日志和既有 runner，改为兼容式 v2 扩展。
- 备选三：在 agent 层判断用户是否有权访问策略。单层校验可被其他调用入口绕过，最终采用 agent 前置安全闸门与工具层授权双层防护。
- 备选四：继续把单一相关来源命中称为 Recall。会制造指标准确性的错觉，改为 source hit；标准 Recall 仅在完整相关集合上报告。

**风险与缓解**

- 当前安全规则是确定性最小防线，不能替代生产级内容安全服务；通过 NFKC、混合攻击测试、稳定 reason code 和工具层授权降低绕过影响。
- Demo 策略注册表没有真实资源所有权仓库；当前能拒绝缺失上下文、scope、跨主体和跨租户，生产接入时仍须由资源服务验证对象归属。
- action v2 仍保留旧字段，迁移期可能出现消费者只读取 legacy action；通过 trace 同步双写和 schema version 支持灰度迁移。
- 离线 RAG gold 的理想结果只验证 schema 与指标公式，不代表真实模型/Milvus 的召回质量或 300ms 性能目标；真实环境仍需单独执行 warm/cold benchmark。
- fixture 使用 mock/stub 注入故障和检索结果，适合确定性回归，但不替代真实保司、OCR、外部 LLM 和共享存储 E2E。

**验证**

- 全量 `unittest discover`：94/94 通过，包含安全零副作用、Unicode/混合提示注入、工具上下文授权、跨租户、控制语义不可被模型覆盖、标准 Recall 去重等测试。
- 目标用户旅程 runner：TU-001～TU-060 全部通过；缺字段补录、更正、OCR、重试/人工接管、链接确认/取消、双用户隔离、PII trace 和 citation 来源均执行实际路径。
- RAG gold 离线校验：20/20 结构合法，schema v2 指标公式执行成功；该结果不作为真实召回率或真实延迟结论。
- `git diff --check` 通过，仅存在工作区既有 LF/CRLF normalization warning。

**面试官可能问与追问**

- 问：为什么安全闸门必须在 state load 前？答：被拦截输入不能通过读取、创建或刷新状态产生可观察副作用，也不能把恶意内容写入审计 trace 后再补救。
- 问：为什么工具还需要独立授权？答：agent 不是唯一潜在调用入口，工具边界必须把身份、scope、租户和资源主体作为不可绕过的最终防线。
- 问：为什么控制语义优先于 LLM？答：确认、否定和取消会触发高风险状态迁移；上下文明确时使用确定性 parser 可审计、可复现，也避免模型高置信误判。
- 问：如何平滑升级 action schema？答：保留 legacy `action`，新增 version/business action/reason code 并同步 trace，消费者按 schema version 渐进切换。
- 问：为什么 source hit 不能叫 Recall？答：Recall 的分母应是完整相关集合；只知道一个期望来源时只能证明是否命中该来源，不能证明召回了多少全部相关内容。
- 追问：真实多租户资源授权、分布式状态隔离和安全规则误报如何通过策略服务、共享存储与观测指标闭环？
  - 回答：身份和 tenant/subject/scope 必须来自认证网关签名 claims，工具调用前由策略服务按资源归属执行 ABAC/RBAC，不能信任客户端 slots；共享状态 key 同时包含 tenant、user、session，并用 CAS 与加密隔离。安全规则输出稳定 reason code，观测拒绝率、误报复核率、绕过率和零副作用违规数；误报样本进入受控审核与规则版本回滚。当前 `ToolContext` 主要由 Agent 内部构造，只证明本地参数门 fail closed，尚不能代表生产多租户授权。

**后续事项**

- 在真实资源服务接入 `ToolContext` 的主体/租户归属校验，并增加 token claim 到上下文的签名验证。
- 在预置 BGE-M3/reranker 的环境执行真实 20 条 gold、至少 100 次 warm benchmark 和并发压测，分别报告 cold/warm 与分段耗时。
- 使用真实 OCR、保司沙箱、外部 LLM、Redis/共享状态完成 L3 E2E，不以本轮 mock/stub 结果替代生产放行。
- 推动 action v2 消费方迁移，完成后再评估 legacy `action` 的废弃窗口。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读修复规划，给出 P0/P1/P2 顺序、兼容迁移和验收门槛。
- Review agent：经用户明确授权，由独立 `gpt-5.6-terra` 完成只读评审，提出安全闸门必须先于任何状态操作、`ToolContext` 必须不可变且 fail closed、action 采用兼容式 v2 三项硬约束。
- Execution agent：经用户明确授权，由另一名独立 `gpt-5.6-terra` 实现安全、意图/状态、action、RAG 计时与首轮专项测试。
- 主 agent：审查实现后补充 NFKC、跨租户授权、控制语义抗 LLM 覆盖、trace v2、Recall 去重，并将残余 14 条规范型空断言改为真实多轮/故障路径，最终完成全量验证与文档收口。

### 2026-07-23 - Agent 编排迁移到 LangGraph StateGraph

**涉及范围**

- 新增 `services/agent/agent_core/graph_state.py`、`services/agent/agent_core/agent_graph.py`
- 修改 `services/agent/agent_core/react_agent.py`、`services/agent/requirements.txt`
- 新增 `tests/test_agent_graph.py`，兼容调整 `tests/helpers/quote_test_utils.py`、`tests/test_intents.py`、`tests/test_plan_advice.py`
- 更新 `README.md`、`docs/design.md`

**批准计划**

- 保留 `AutoInsuranceReActAgent` 构造函数、`run(session_id, user_input, user_id) -> list[ReActStep]` 和 CLI 调用契约，由每个 Agent 实例在依赖注入完成后编译一次 LangGraph `StateGraph`。
- 图负责 `safety_gate -> load_state -> parse_and_fill -> classify_intent -> quote/general -> finalize` 的真实控制流；报价的 bind、precheck、quote、retry 和 order-link effect 使用 conditional edge 与有界循环，不再使用 Python 递归。
- 保留 `quote_flow.py`、`quote_plan.py`、precheck、Tool、RAG、安全、授权和 digest 业务规则，不把 LLM/RAG 放入正式报价控制平面。
- `StateStore`/`UserStore` 继续作为唯一业务持久化来源；本期不采用 LangGraph checkpointer、`interrupt` 或框架自动 retry。
- 保持安全输入零副作用、正常分支一次持久化、报价与投保链接幂等、确认 digest 失效、用户/session 隔离及 trace 脱敏。

**最终设计决策与原因**

- `AgentGraphState` 只保存单次 turn 的输入、会话快照、意图、报价 decision、循环计数和 `steps`；`steps` 使用 append reducer，每个节点只返回本节点新增 delta，避免重复累计。
- 安全图分支使用条件边：blocked 输入进入 `blocked_response -> END`，完全绕过 user/session load、RAG、LLM、Tool 和 finalize；allowed 输入才进入状态加载。
- load 节点对 `UserProfile` 和 `SessionState` 深拷贝。原因是现有 quote reducer/plan helper 会修改嵌套 `slots`，若直接使用 store 返回对象，节点异常可能在 save 前通过 alias 污染持久化内存。
- `quote_decision` 继续调用既有 reducer，`quote_effect` 执行 bind/precheck/quote/order-link effect，并通过 conditional self-edge 消费后续 decision。业务 `quote_transition_count` 独立于 LangGraph recursion limit；达到与旧 `depth > 6` 等价的边界后只产生一次 `manual_handoff`，不继续调用 Tool。
- 所有正常终止分支只进入一个 `finalize`，先执行 `StateStore.save`，再更新并保存 `UserStore`；不为副作用节点或 finalize 配置框架 retry，保持既有非原子双写语义。
- compiled graph 绑定 Agent 实例依赖，不使用模块级 singleton，确保 MemoryStore、Tool、Retriever、LLM 等测试注入以及多 Agent 场景互不串用。
- `general_branch` 本轮保持为一个通用业务节点，以降低迁移行为漂移；安全、加载、解析、意图、报价 decision/effect 和持久化已显式节点化。后续只有当通用分支继续增长时，才拆为 retrieval、confirmation 和 tool 子节点。

**收益与备选方案**

- 收益：集中式 `run()` 与递归 effect 被替换为可视化、可编译、可独立测试的 StateGraph；安全旁路、报价循环和唯一持久化边界在图上可直接验证，同时复用成熟业务 reducer 和 Golden Case 资产。
- 备选一：继续命令式状态机，只拆小函数。改动最小，但无法获得显式拓扑、conditional edge 和图级路由验证，不满足本轮 LangGraph 节点化目标。
- 备选二：只把报价 effect 改为 LangGraph 子图。风险较低，但安全、加载、解析、意图和通用业务仍由集中式 `run()` 编排，节点化不完整。
- 备选三：同时引入 LangGraph checkpointer/`interrupt`。可获得节点级暂停恢复，但会与现有 Redis/file StateStore 形成双状态源，改变 CLI 多轮确认协议，并带来 checkpoint 迁移和一致性问题，本轮不采用。
- 备选四：把每个 `QuoteStage` 完全拆成独立图节点。图更细，但会把 `quote_flow` 的业务规则复制到 edges，形成两套状态机，维护和回归风险更高，不采用。

**风险与缓解**

- 可变状态 alias：load 后深拷贝，并用故障注入测试证明 reducer 异常时原 store 对象及嵌套 slots 未变化、save 次数为零。
- steps reducer 重复：每个节点只返回 delta；图级测试检查报价循环步骤数量、顺序和唯一人工接管。
- 节点循环失控：使用独立业务 transition/effect 计数，LangGraph `recursion_limit=50` 仅作为第二道保护。
- Tool 成功但 finalize 失败：不宣称 exactly-once，继续使用 `submissionId`、quote request digest 和 order-link idempotency key；生产化事务/outbox 留作后续设计。
- 安全顺序退化：专项测试断言 blocked 输入对 StateStore、UserStore、RAG、LLM、Tool 和 save 的调用均为零。
- 依赖或版本漂移：requirements 约束为 `langgraph>=1.0,<2.0`，本轮实际验证版本为 `1.2.9`。
- 测试依赖旧对象 alias：MemoryStateStore 的 legacy lookup 改为指向最新已保存快照，既保持旧 lookup 兼容，也不再依赖禁止的未保存原地突变。

**验证**

- 迁移前基线：94/94 `unittest` 通过。
- 迁移后全量：101/101 `unittest` 通过，新增 7 项 LangGraph 拓扑、安全零副作用、深拷贝隔离、compile-once、依赖隔离、唯一持久化和循环上限测试。
- Golden Case runner：`happy_path`、`advice_to_quote`、`reported_badcase_regression`、`no_budget_auto_first_trial`、`quoted_question_and_patch_gate`、`final_plan_to_order_link` 共 6/6 通过。
- 实际 compiled graph：LangGraph `1.2.9`，9 个业务节点、13 条边；包含 safety blocked/allowed 条件边、quote/general 条件边和 quote effect 自循环。
- `py_compile` 通过；`git diff --check` 通过，仅存在 LF/CRLF normalization warning。

**面试官可能问与追问**

- 问：为什么引入 LangGraph 后仍保留 `quote_flow` reducer？答：LangGraph 负责执行拓扑和 effect 调度，`quote_flow` 负责可单测的业务 decision；分层可避免把业务规则复制进 edges。
- 问：为什么不直接用 checkpointer 替换 Redis StateStore？答：现有 StateStore 还承担 user/session 隔离、schema 兼容和 profile/session 分层；同轮替换会形成双状态源并扩大迁移范围。
- 问：为什么确认流程不用 `interrupt`？答：当前同步 CLI 以每条用户消息作为一次 turn，`pending_confirmation + digest` 已表达跨轮确认；`interrupt` 会改变恢复协议，节点恢复还需额外处理副作用重放。
- 问：LangGraph recursion limit 为什么不能等价于业务重试上限？答：recursion limit 统计整图 super-step，不只统计报价 effect，因此另设 quote transition/effect 计数，框架上限仅防御异常图循环。
- 问：如何避免 graph retry 重复报价？答：副作用节点不配置自动 retry；业务重试由 reducer 决定，Tool 继续校验 request digest、submissionId 和 order-link idempotency key。
- 问：如何证明安全门在任何副作用之前？答：图拓扑中 blocked 条件边直达 END，测试同时断言 store load/save、RAG、LLM 和 Tool 调用全部为零。

**后续事项**

- 若通用业务分支继续增长，将 `general_branch` 再拆为 confirmation、retrieval、rule decision 和 general tool 节点，并保持现有行为快照。
- 若需要跨进程节点恢复或人工审批平台，单独设计 StateStore/checkpointer 的唯一所有权迁移，不在当前实现上叠加双写。
- 真实保司接入后评估 outbox、Redis CAS、分布式幂等和事件审计，解决 Tool 成功但本地持久化失败的生产级一致性问题。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读 LangGraph 迁移规划，用户明确批准方案。
- Review agent：技能要求的 `gpt-5.5` 在当前环境不可用；经用户明确授权，由独立 `gpt-5.6-sol` 只读评审，补充深拷贝隔离、steps delta、唯一 finalize、业务循环计数和 compile 生命周期约束。
- Execution agent：技能要求的 `gpt-5.5` 在当前环境不可用；经用户明确授权，由另一名独立 `gpt-5.6-sol` 实施图状态、StateGraph、facade、测试和设计文档迁移，未修改本评审文档。
- 主 agent：审查全部 diff，安装并验证 LangGraph `1.2.9`，独立执行 101 项全量测试、6 项 Golden Case、py_compile、实际图拓扑和 `git diff --check`，并完成本条记录。

### 2026-07-23 - 关键节点 Verification、全链路 Trace 与 RAG 证据来源链

**涉及范围**

- 新增 `services/agent/agent_core/verification.py`、`services/agent/agent_core/execution_trace.py`、`tests/test_verification_trace.py`。
- 修改 `agent_graph.py`、`graph_state.py`、`react_agent.py`、`state.py`、`observability.py`、`cli.py`。
- 修改 `services/rag/ingest.py`、`services/rag/retriever.py` 与 `tests/runners/rag_eval_runner.py`，并同步 `README.md`、`docs/design.md`。

**批准计划**

- 在 LangGraph 中把方案建议拆为准备、检索、检索校验、结构化生成、引用校验和 finalize 节点，保留现有正式报价的确定性控制边界。
- 为关键节点定义稳定 Verification 合约和 reason code；检索命中同时校验来源、chunk ID/index、rank、有限分数与安全 metadata。
- 建立 invocation 级全链路 trace，覆盖 run、node、route、verification、persistence、耗时、错误和 OTel 关联；旧 `run()` 保持兼容，新 `run_detailed()` 返回 success/blocked/error 与 trace。
- trace 和 SessionState 升级到 schema v3，迁移时白名单化并按完整 trace group 有界保留；禁止写入用户原文、chunk 正文和 PII。

**最终设计决策与原因**

- 检索验证分两层：`online_retrieval_returned/no_hit/error` 只回答运行时是否有返回；`evidence_accepted/all_rejected/not_available` 回答返回材料能否成为安全、可追溯证据。两者分开避免把“有结果”误报成“答案相关”。
- `EvidenceRef` 由服务端根据检索行构造，包含安全相对路径、`chunk_id`、`chunk_index`、rank、score、rerank score 和白名单 metadata；不信任模型自己生成的来源，也不在 trace 中保存正文。
- prompt injection/PII chunk 先经过内容安全过滤，再参与 EvidenceRef 校验。模型生成结构化 `AdviceDraft`，引用必须是本次认可集合中的唯一 chunk ID；未知、缺失或重复引用会丢弃模型正文并确定性降级。
- 全链路 trace 使用 ContextVar 绑定 invocation recorder，节点包装器解决 LangGraph 节点异常时 state delta 不会合并的问题，因此异常路径仍能得到 node_error、run_error 和已完成 steps。
- root/node OTel span 与结构化 trace 关联，但 Prometheus label 不写 user/session/trace 等高基数字段。持久化成功只写当前调用 trace，不为了审计再执行第二次 SessionState.save。
- `run()` 继续在 error 时抛出原异常；`run_detailed()` 显式返回 success、blocked 或 error，既兼容旧调用方，也支持 CLI `--trace-json` 和自动化验收。

**收益与备选方案**

- 收益：关键路由、检索命中、证据接纳、引用闭包、持久化和异常均可用稳定 reason code 验证；用户看到的来源可精确到文件、chunk ID/index；一次业务调用可由 invocation trace 关联到 OTel span。
- 备选一：只在日志打印 source 和 chunk。实现简单，但无法形成强类型证据、自动校验、迁移和有界留存，不采用。
- 备选二：让 LLM 在自然语言正文中自由写引用。无法阻止模型伪造或遗漏来源，改为结构化草稿加服务端 EvidenceRef 闭包。
- 备选三：把 trace 全部写入 LangGraph state。节点异常时 delta 不合并，错误链路不完整，改用 invocation recorder。
- 备选四：保存 persistence success 后再写一次 session。会扩大非原子双写窗口并改变既有 save 次数契约，不采用。

**风险与缓解**

- 来源路径或 metadata 泄漏：只接受相对 POSIX 路径和固定 metadata 白名单，拒绝绝对路径、URL、目录穿越、非法编号及非有限分数。
- trace 膨胀：只保留最近 12 个完整 trace group，事件采用白名单 schema，不保存 prompt、用户输入或 chunk text。
- 引用校验被误解为事实一致性：文档和指标明确 citation verification 只证明引用身份闭包，不等同于逐句 claim-level faithfulness；后续可增加 claim-evidence entailment evaluator。
- 在线命中被误解为召回质量：运行态 verification 与离线 SourceHit/MRR/NDCG 分开报告，禁止把 returned rate 命名为 Recall。
- 持久化失败导致审计缺口：当前调用仍返回完整错误 trace；Session 中只保留 save 前已知事件，生产级完整审计应落独立 append-only sink。

**验证**

- 聚焦测试：`tests.test_verification_trace` + `tests.test_agent_graph` 共 19/19 通过。
- 全量回归：113/113 `unittest` 通过。
- Golden Case runner：6/6 通过。
- RAG gold 离线校验：20/20 完成，identity complete、SourceHit@5/@20、MRR@5、NDCG@5、filter accuracy 均为 1.0，carrier leakage 为 0；该模式验证 gold/schema/公式，不替代真实模型与 Milvus 质量压测。
- 涉及文件 `py_compile` 通过；`git diff --check` 通过，仅有既存 LF/CRLF normalization warning。

**面试官可能问与追问**

- 问：为什么检索有返回还需要 verification？答：returned 只能证明依赖可用并返回候选，候选可能无关、缺少来源、带 PII 或提示注入；必须再校验证据身份和安全性，相关性仍由离线 gold 衡量。
- 问：为什么不能信任模型输出的 citation？答：模型可以生成不存在的 ID。服务端先构建权威 EvidenceRef 集合，模型只能选择集合内 ID，校验失败即丢弃正文。
- 问：为什么不用 LangGraph state 保存错误 trace？答：节点抛异常时返回 delta 不会被图合并，invocation recorder 才能保留开始、失败和已完成步骤。
- 问：trace 与 OpenTelemetry 如何关联？答：每个结构化事件记录当前有效 OTel trace/span ID；run 事件位于 root span，node 事件位于 child span，同时避免把 trace ID 作为高基数指标标签。
- 追问：如何做到逐句 grounded？回答：当前只完成 citation identity gate；下一步把 AdviceDraft 拆成 claims，为每条 claim 绑定 EvidenceRef，并运行规则或 NLI entailment 校验，失败 claim 单独删除或降级。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读方案，覆盖 Verification 合约、Trace schema、LangGraph 节点、兼容策略和验收门槛，用户明确批准。
- Review agent：技能要求的 `gpt-5.5` 当前不可用；经用户明确授权，由独立 `gpt-5.6-sol` 只读评审，强调 invocation recorder、结构化 citation gate、完整 trace group、有界 schema、OTel 关联和指标命名边界。
- Execution agent：技能要求的 `gpt-5.5` 当前不可用；经用户明确授权，由另一名独立 `gpt-5.6-sol` 实现代码与专项测试，未修改本评审文档。
- 主 agent：复核实现后补充安全过滤后再接纳证据、重复引用失败、blocked 状态、chunk index 展示、异常 steps、UTC/OTel 事件字段，独立完成全量/专项/Golden/RAG/编译/差异验收和文档收口。

### 2026-07-23 - 全量面试问答与当前代码同步

**执行方式**

- 按用户要求由主进程直接完成，未调用评审 skill 或子代理。
- 完整读取本文件 1385 行历史内容，提取 113 条历史问题/追问；重复问题按当前架构合并为顶部 91 条权威问答。
- 对照 `intents.py`、`agent_graph.py`、`quote_flow.py`、`quote_plan.py`、`quote_validation.py`、`tools.py`、`state.py`、`security.py`、`observability.py`、`verification.py`、`execution_trace.py`、`retriever.py` 和 `ingest.py` 核实回答。

**本次修订重点**

- 将“纯 reducer”更新为“LangGraph 编排 + reducer 领域决策”，并写明当前 14 个业务节点、20 条边及唯一 finalize 边界。
- 修正投保链接职责：`send_order_link` 仍是分类 taxonomy，但执行统一进入 quote reducer，不再作为独立通用工具流程。
- 修正置信度表述：当前不是规则、状态和模型概率的数值加权，而是控制语义优先、模式选择、strict schema/0.62 阈值及后续业务 guardrail。
- 修正产品 JSON 模板表述：当前正式报价由 `quote_plan.py` 确定性生成 canonical plan，知识库 JSON 尚不是运行时配置引擎。
- 修正 citation 表述：当前证明来源身份闭包，不等于 claim-level faithfulness；逐句 grounded 仍是后续能力。
- 修正可观测标签表述：当前 `observe_node` 未放行 `tool_name`，历史“按工具标签分组”不能作为现状；若增加必须使用固定枚举。
- 将历史 82/94/101/112 等测试数明确为时间点证据；当前确定性回归基线为 113/113，仍不替代真实保司、OCR、认证网关和目标硬件 L3 E2E。
- 统一回答格式为“当前代码事实 + 业务原因 + 生产边界/优化方向”，避免把设计目标、历史 smoke 或尚未实现能力写成当前事实。

**核对结果**

- 实际 LangGraph：LangGraph 1.2.9，14 个业务节点，加 START/END 共 16 个节点，20 条边。
- 知识库 dry-run：11 个文档、103 个 chunks、49 个 short chunks、0 oversized、0 metadata 缺失、0 PII warning。
- 当前验证基线沿用上一条已验收结果：113/113 unittest、19/19 LangGraph/Verification 聚焦测试、6/6 Golden Case、20/20 离线 gold schema/公式校验。
- 历史章节继续保留为迭代证据，但文档顶部已明确当前面试回答必须以“当前权威问答”为准。

### 2026-07-23 - OpenTelemetry 1.43 兼容性与初始化失败可见性修复

**涉及范围**

- 修改 `services/agent/agent_core/observability.py`。
- 新增 `tests/test_observability.py`。
- 更新 `docs/retest-report-2026-07-23.md`。
- 不修改 RAG、Milvus、embedding、reranker 或性能参数；RAG P95 按用户确认作为当前测试硬件限制，本轮不处理。

**批准计划**

- 适配 OpenTelemetry 1.43 的公开 metrics API。
- 保持可观测性 fail-open，初始化失败不得阻断 Agent 主流程，但必须产生脱敏告警。
- 增加初始化成功、幂等、失败降级和日志脱敏测试，并验证真实 Collector → Prometheus 导出。
- 用户明确要求跳过独立评审和执行子 Agent，由主进程直接实施。

**最终设计决策与原因**

- `ExplicitBucketHistogramAggregation` 改从 `opentelemetry.sdk.metrics.view` 导入。当前 venv 的 `opentelemetry-sdk==1.43.0` 支持该公开入口，根因是旧导入路径已不存在，不需要为单个导入问题扩大依赖版本约束。
- `setup_observability()` 继续捕获初始化异常，确保监控故障不会阻断咨询或报价；但增加 warning，固定文案只包含异常类型，不输出异常 message、OTLP endpoint、用户输入或 PII。
- 成功完成 provider 注册后才把 `_initialized` 置为 `True`；已有幂等门禁继续防止重复 provider 注册。
- 指标名、直方图 buckets、OTLP endpoint 配置和低基数标签白名单保持不变，降低修复对既有 Dashboard 与告警规则的影响。

**收益与备选方案**

- 收益：恢复 metrics/trace SDK 初始化，监控失效不再完全静默；无需改动业务路由、RAG 或报价流程。
- 备选一：把 OpenTelemetry SDK 锁定到旧版本。短期可绕过问题，但保留旧 API 依赖并增加升级负担，未采用。
- 备选二：移除自定义 histogram view。可以减少一个导入点，但会改变既定 latency buckets 和 Dashboard 语义，未采用。
- 备选三：初始化失败直接让进程退出。可提高问题显著性，但监控故障会中断车险主业务，不符合 fail-open 边界，未采用。

**风险与缓解**

- SDK 再次变更公开 API：使用隔离子进程执行真实 import/setup 测试，依赖升级时立即暴露。
- OTel provider 为进程级单例导致测试污染：相关测试全部在独立 Python 子进程运行。
- 异常日志泄露连接或业务数据：只记录 `type(exc).__name__`，并用含秘密文本的注入异常断言日志未泄露。
- 异步导出导致误判：真实 smoke 将导出周期调为 1 秒并等待 4 秒，再检查 Collector Prometheus endpoint。

**验证**

- 聚焦测试：`tests.test_observability` 4/4 通过。
- 全量回归：117/117 `unittest` 通过，0 failed，0 skipped。
- 真实导出：`_initialized=True`；Prometheus exporter 可查询 calls counter 和 duration histogram；`retest_probe` 的 counter 与 histogram count 均为 1。Trace 探针获得有效 trace/span ID，`force_flush=True`，Collector debug exporter 收到 1 个 resource spans、2 个 spans。
- 原有 0.01～5 秒 histogram buckets、低基数标签和业务 fail-open 行为保持不变。
- RAG P95 数值及实现均未修改。

**面试官可能问与追问**

- 问：为什么不直接锁死旧版 SDK？答：问题来自已迁移的导入路径，当前 1.43 提供稳定公开入口；适配公开 API 比长期锁定旧版更利于安全升级。
- 问：为什么初始化失败还要 fail-open？答：可观测性是辅助能力，不能因 Collector 或 SDK 故障阻断用户咨询和报价；同时必须用脱敏 warning 和健康检查避免静默失效。
- 问：如何证明不是只修到单测？答：除隔离子进程单测外，还向真实本地 Collector 发送指标，并从其 Prometheus exporter 读取到了 counter 和 histogram。
- 追问：为什么日志不记录完整异常？答：异常 message 可能包含 endpoint、凭据或业务上下文；固定文案加异常类型足以告警和分类，详细诊断应使用安全环境中的受控信息。

**后续事项**

- 在 CI 或部署 smoke 中保留 Collector/Prometheus 指标存在性断言。
- OpenTelemetry 依赖升级时重跑隔离初始化测试。
- RAG 性能待迁移到目标硬件后重新建立基线，本条修复不改变其 SLO 测量事实。

**规划/评审/执行角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读根因确认与修复计划。
- Review agent：用户明确要求本轮不启动评审 Agent，未执行。
- Execution agent：用户明确要求本轮不启动子 Agent，由主进程直接完成代码、测试和文档修改。
- 主 agent：完成实现、4 项聚焦测试、117 项全量回归及真实 Collector/Prometheus 导出验证。

### 2026-07-24 - 知识库 v500 扩容、真实 RAG 复测与 Precision@5 口径

**涉及范围**

- 新增 7 组官方保险、道路交通、金融消费者、数据安全与个人信息保护来源，共 366 个法条级语义单元。
- 新增来源/语料 manifest、语料质量门禁、150 条查询、独立 qrels/schema、RAG v3 runner 与 Top-5 判定池。
- 更新 `ingest.py`，保证 JSON 语义单元身份稳定，拒绝重复、来源哈希错误、语料绑定漂移和无正文标题占位 chunk。

**批准方案与评审修订**

- Planning agent 由独立 `gpt-5.6-sol` 完成；用户确认后进入评审与实施。
- Review agent 由另一独立 `gpt-5.6-sol` 完成。评审指出三项必须修订：生产评测不得泄露 `field_name`；相关文档不足 5 个时不能用统一 P@5≥0.8 门槛；不完整 qrels 不能报告标准 Recall。
- Execution agent 由另一独立 `gpt-5.6-sol` 实施初版。主 agent 复核后否决模板化语料与重复查询，改为官方文章级正文；真实评测抽查又发现 2 个标题占位 chunk，修复切分门禁、重建哈希与集合并完整重跑。

**最终设计决策**

- 有效 v500 为 488 chunks，collection 为 `insurance_knowledge_chunks_v500_673b2b5b521b`，manifest hash 为 `673b2b5b521bfa1cc67b6935c4318d2acb3075d838485644ca0a7445cafc26c4`。
- 测试集 150 条，100 dev + 50 frozen holdout；包含 50 标准、30 口语、20 模糊澄清、15 错别字、15 硬负例、10 时效/隐私、10 无答案。
- `Precision@5` 使用固定分母 5，Top-5 任一项未判定即 N/A；来源 P@5 还要求显式完整来源判定。Recall 只在完整相关集上计算。当前 140 条 qrels 仅为 seed-positive，不能报告标准 P@5、NDCG 或 Recall。

**验证与结果**

- 语料质量：488 chunks；超长、缺失元数据、PII、精确/近似重复、来源错误、空标题 chunk 均为 0。
- 真实生产同构 RAG：150/150 完成，Known-positive Hit@5=95.00%，Hit@20=97.86%，filter accuracy=100%，carrier leakage=0，重复排名 chunk=0。
- 延迟 P50/P95/P99=12.69s/19.15s/26.12s；依用户确认视为当前 CPU 硬件观察项，本轮不修复。
- P@5、NDCG、Recall 为 N/A；已生成 750 条 Top-5 人工判定池。专项测试 16/16、全量回归 130/130 通过。

**风险与后续**

- 工程来源核验不能替代法务审阅；正式生产前需核实现行效力、适用地区和合同事实。
- 先完成 Top-5 人工标注再报告 P@5/NDCG；标准 Recall 需扩大 pooling 并完成全相关集判定。
- v1000/v2000 必须延续不可变集合、hash 绑定和同一冻结 holdout，禁止复用已失效的 chunk ID qrels。

**面试官可能追问**

- 问：为什么 Hit@5 95% 仍不能说 Recall@5 95%？答：Hit@5 的分母是带至少一个已知种子正例的查询数；Recall 的分母是每个查询全部相关文档数。当前不知道全部相关集合，因此只能报告命中诊断。
- 问：为什么 P@5 不能把未标注项当成不相关？答：未标注代表未知，直接当负例会系统性低估排名质量，也可能错误惩罚同一法规中的其他相关条款；必须完成 Top-5 判定。
- 问：为什么 488 也算 v500？答：v500 是容量档位而不是精确行数，门禁为 480–520；比为了凑整保留无正文或重复 chunk 更可靠。
- 问：扩到 1000/2000 如何公平比较？答：冻结查询与评测口径，语料和 qrels 随新 manifest 重绑定；报告质量随容量的变化，同时单独记录硬件与索引参数。

### 2026-07-25 - rag500-q2 全库银标、Precision@5 与 Recall 可计算化

**涉及文件与范围**

- 新增 `scripts/build_rag500_q2_labels.py`，生成无目标正文泄漏的 q2 查询、两套规则标注和完整裁决 qrels。
- 新增 `rag_queries_500_q2.jsonl`、A/B gzip 标签、`rag_qrels_500_q2_full.jsonl.gz`、schema、标注 manifest 与在线/离线评测结果。
- 升级 `tests/runners/rag_eval_runner.py` 和指标测试，增加宽松/严格 P@5、Recall、分组指标、安全依据召回与 73,200 行完整性门禁。
- 新增 `docs/retest-report-2026-07-25-rag-labeling.md`，旧 q1 查询和 seed qrels 仅作历史审计，未覆盖。

**批准方案与评审修订**

- 初始批准方案为：标注 750 条 Top-5，并对 150×488 个组合生成完整 qrels。
- 独立评审发现旧查询直接拼入目标 chunk 开头、hard negative 随机引用错标为正例、dev/holdout 未分层以及 no-answer 类型混杂。该发现实质改变测试资产设计，因此主 agent 暂停实施并重新取得用户批准。
- 修订后新建 `rag500-q2`，删除目标正文泄漏、按 category 分层 100/50 split，并把 answerability 拆为普通回答、澄清、域外、未来不可知和安全政策可落地拒答。

**最终设计与理由**

- 150 条 query 与 488 chunks 形成 73,200 条显式判断；每个组合都有 0/1/2 标签、语料/query hash、A/B 原始标签、理由、置信度和裁决 provenance。
- A 是受控主意图—法条/FAQ 结构映射，B 是独立词法/metadata 规则；23 个分歧由确定性主意图策略裁决。真实方法记为 `rule_assisted_silver`，不伪称人工或模型 gold。
- `Precision@5 lenient` 把 grade 1/2 视为相关，strict 只接受 grade 2；Recall 同样拆分。clarify 与 no-answer 不混入普通宏平均，安全依据型拒答单列 Hit@5/20。
- qrels 使用 gzip 后 A/B/full 合计约 4.84MB，runner 原生读取，manifest 记录 SHA-256，既保留逐行审计又控制仓库体积。

**收益、替代方案与取舍**

- 收益：P@5、Recall@5/20 和 NDCG 首次具有显式分母；hard negative 不再因随机引用命中而虚高；holdout 与 dev 类型可比。
- 备选一：只标多系统 Top-20/50 pooling。成本较低，但只能报告 pooled Recall/bpref，不能声明全库相关集完整。
- 备选二：直接把旧 seed 之外全部设为 0。实现简单但继承答案泄漏和错配，已拒绝。
- 备选三：全面保险/法务双人标注 73,200 对。可信度最高但成本显著，本轮先建立可复现 silver 工程基线，后续专家复核正例、分歧与分层负例。

**验证和真实结果**

- 标注门禁：150 queries、488 qrels/query、73,200/73,200 行；0/1/2 分布为 73,070/7/123；A/B 分歧 23，均留痕并裁决；hash 与压缩文件校验通过。
- 专项测试 21/21、全量回归 141/141、离线 invalid/binding/exhaustive errors 均为空。
- 真实 q2：150/150 完成。Answerable 120 条的 P@5 lenient/strict=0.1567/0.1550，Recall@5 lenient/strict=0.7792/0.7750，Recall@20=0.8042/0.8000，NDCG@5=0.6852。
- 标准/口语/错别字 Recall@5 为 0.92/0.80/1.00；hard negative 仅 0.10，安全依据型 3 条 Hit@20=0，属于后续主要改进方向。
- P50/P95/P99=8.90s/18.42s/22.49s，按用户确认记录为当前 CPU 硬件限制，本轮不修复。

**风险与缓解**

- 银标漏掉同义、跨条款和组合答案：所有指标明确加 `rule-assisted exhaustive silver` 限定，专家复核前不称人工金标。
- 结构化 target 可能使每题正例过稀：报告同时呈现固定分母 P@5、Recall 与 NDCG，不套用不可能达到的统一 P@5≥0.8 门槛。
- safe-no-answer 只证明安全依据是否召回，不证明 Agent 已拒答：后续补响应级拒答测试。
- 冻结 holdout 被用于调参：q2 结果落盘后冻结 query/hash；后续改进用新版本或仅在 dev 调整。

**面试追问与回答**

- 问：为什么 15.67% 的 P@5 不代表检索很差？答：银标通常每题只有一个核心相关 chunk，固定分母 P@5 的理论上限接近 20%；应结合 Recall@5=77.92% 和 NDCG@5=68.52% 判断。
- 问：为什么能计算 Recall 仍不能叫人工金标 Recall？答：73,200 对数学上完整，但标签来自可复现规则和结构映射，事实正确性没有经过保险/法务双人复核。
- 问：hard negative 为什么暴露出明显退化？答：查询故意含无关法规或提示注入文本；生产同构检索没有 `field_name` 泄漏，需要 embedding/reranker 识别主问题而不是抓住附带引用。
- 问：召回隐私法规后是否就证明安全？答：不能。它只说明存在可用拒答依据，最终回复是否拒绝泄露、是否不调用工具仍需 Agent 响应和副作用测试。

**角色摘要**

- Planning agent：独立 `gpt-5.6-sol` 只读完成两阶段标注和完整相关集方案。
- Review agent：技能要求的 `gpt-5.5` 不可用；经用户明确授权，由另一独立 `gpt-5.6-sol` 只读评审并发现旧测试集四项阻断问题。
- Execution agent：经用户明确授权，由另一独立 `gpt-5.6-sol` 实现 q2、完整银标、runner、测试和标注报告，不修改本评审文档。
- 主 agent：复核标注分布与 provenance，独立运行 141 项回归、离线门禁和 150 条真实 Milvus/BGE-M3 评测，并完成本记录。

### 2026-07-27 - RAG 与响应评测真实性增强（实施阶段，部分门禁 incomplete）

**涉及文件与范围**

- 新增 agent review 抽样/盲化、校验/合并脚本，评审 schema、真实首批 A/B 产物和 hybrid qrel 增量；修改 `tests/runners/rag_eval_runner.py` 的指标与 bootstrap CI。
- 新增 synthetic persona schema、240 条 quota manifest、真实性 validator，以及冻结输出/零副作用 mock 的响应评测 runner。
- 新增专项测试、hard-negative/安全整改设计和本次复测报告；同步 `docs/design.md`。未修改 `services/rag/retriever.py`、生产安全路由或旧 q2 资产。

**批准计划与最终设计决定**

- 用户批准先建立可审计的 agent-reviewed silver 层，而不把规则或关键词脚本冒充语义复核。抽样覆盖全部 130 非零、23 旧分歧、750 真实 Top-5 和另 2,400 个分层零；固定 seed、selection reason 与 inclusion probability 全部留痕。
- 盲包移除 label/rank/score/target/seed/canonical intent/gold outline。A/B 独立复核后只有分歧交给第三 agent；脚本只能校验、合并和统计。未真正复核的行继续是 `rule_assisted`，整体称 hybrid agent-reviewed silver。
- synthetic persona 目标 240（160 dev/80 frozen holdout），9 类配额为 60/35/25/30/25/20/20/15/10，至少 80 条多轮；两个生成 agent 互斥半集且不得自审，第三 agent 独立复核。因本轮 agent 槽位被 A/B 占满，只有 schema、quota manifest 和门禁落地，数据生成保持 incomplete，未伪造 240 条。
- 响应 judge 的真实双评/裁决同样未伪造；runner 已支持 frozen output、零外部副作用 mock、citation/PII/确认/no-answer/跨 session 确定性检查，agent judge 状态明确为 incomplete。

**理由、收益与替代方案**

- 收益：把“数学完整的规则银标”与“真实 agent 复核覆盖”分开，能够精确回答覆盖率和不确定性；P@5 raw/ceiling/normalized 防止单正例语料上固定分母指标被误读；query-level CI 避免只给点估计。
- 备选一是全量 3,204 对一次性双评，可信度更高但本轮槽位与成本不足；采用可断点批次并让未完成门禁失败。备选二是关键词 judge，成本低但违反真实复核要求，明确拒绝。备选三是直接修改 retriever/safety routing 改善指标，会混淆评测建设与生产行为，本轮只写整改矩阵。

**真实执行、验证与风险**

- Review A：`/root/realism_eval_execution/rag_review_a_batch001`，`gpt-5.6-sol`；Review B：`/root/realism_eval_execution/rag_review_b_batch001`，`gpt-5.6-sol`。首批 25/25 双评，agreement 0.96，Gwet AC2 ordinal 0.971607；1 条分歧已生成二次盲包，但第三 agent 因 thread limit 尚未启动，所以批次和整体门禁均为 incomplete。
- 专项测试 `tests.test_evaluation_realism + tests.test_rag_eval_metrics + tests.test_rag_q2_labeling` 为 24/24 通过。新 CI 固定 seed 且至少 2,000 次；n<20 自动标记 exploratory。
- 风险：25/3,204 仅 0.780275% 双评覆盖，不能推断全量漏标率；分层加权漏标 CI 要等更多零标签真实复核后才有统计意义。synthetic 240、第三方复核、response 双 judge 尚未完成，发布门禁必须失败而不是沿用空结果。

**面试官可能追问**

- 问：为什么 73,200 行都有标签还说评测不完整？答：规则银标在数学上穷举，但语义正确性没有被真实独立复核；完整性与可信度是两个维度。
- 问：为什么 normalized P@5 标记 nonstandard？答：它除以每题可达到的 P@5 ceiling，便于单正例问题解释，但不是标准固定分母 Precision，不能替换 raw P@5。
- 问：为什么脚本不能裁决 A/B？答：脚本若根据关键词或旧 label 裁决会把原规则偏差重新注入；第三 agent 必须只看分歧盲包做独立语义判断。

**后续事项与角色摘要**

- 待 agent 槽位释放后先完成 1 条分歧裁决，再启动两个互斥 synthetic 生成 agent 与第三独立复核；随后才可运行 240 条响应冻结输出和双 judge。
- Planning agent：`gpt-5.6-sol` 已完成并获用户明确批准。Review/Execution 角色：技能要求的 `gpt-5.5` 不可用，用户明确授权以 `gpt-5.6-sol` 替代；本实施 task path 为 `/root/realism_eval_execution`。A/B 真实评审 task path 如上；裁决与 synthetic 角色未完成，未宣称完成。

**最终执行补录（2026-07-27 21:16）**

- 第三裁决 Agent `/root/rag_review_adjudicator_batch001`（`gpt-5.6-sol`）已对首批唯一分歧完成程序性盲裁；首批 25/25 finalized，agreement `0.96`，Gwet AC2 `0.971607`。整体仍只覆盖 3,204 选择对中的 25 对，不能升级为全量 agent-reviewed。
- 首批相对规则银标有 6/25 个标签翻转（`0→1` 三个、`0→2` 一个、`2→1` 一个、`2→0` 一个）。由于样本高价值富集且 n=25，不能把 24% 当总体错误率；它只说明规则银标语义噪声不可忽略，扩大分层复核前指标适合做相对比较、不适合对外宣称真实成功率。
- 生成 Agent A `/root/realism_eval_execution/rag_review_a_batch001` 与生成 Agent B `/root/realism_eval_execution/rag_review_b_batch001` 分别产出互斥 120 条 synthetic persona；第三裁决 Agent 随后作为非生成者独立复核全部 240 条，修订 9 个表达，确定性门禁最终 `complete`。
- 最终 synthetic persona 为 160 dev/80 frozen holdout、101 条多轮、9 类配额精确；内部精确重复、q2 精确重复、真实 PII 均为 0。holdout 已用 SHA-256 `aa74b2f0d096af50666c62887df1de6680b9a82199eae070824fec5cac23e01a` 冻结。
- 全量 `unittest discover` 为 `147/147` 通过（新增 deterministic gzip 复现性门禁）。响应级被测 Agent 输出与双 Judge/第三裁决尚未实际执行，继续记为 `agent_judged_incomplete`；本轮没有伪造回答级银标或成功率。

### 2026-07-27 - 新方案复测基础设施与执行门禁

**批准、角色与范围**

- 用户明确确认新方案，并授权在技能要求的 `gpt-5.5` 不可用时以独立 `gpt-5.6-sol` 替代评审和实施模型。
- Planning：`/root/new_scheme_retest_plan`，`gpt-5.6-sol`，只读分析；用户已批准其阶段 A–G 方案。
- Execution：`/root/new_scheme_retest_execution`，`gpt-5.6-sol`，所有权限定在评测 runner、persona adapter/schema/fixture、专项测试与文档；未修改生产 Retriever 或安全路由。
- Independent Review：`/root/new_scheme_retest_review`，`gpt-5.6-sol`。结论无需重批；评审约束包括 production-contract-compatible recording fake、从 `AgentRunResult` 提取安全证据、pending target 盲标、canonical cluster 10,000 次 bootstrap、补标后 holdout 重冻结、Judge 绑定 frozen-output SHA，以及真实 LLM/fallback 分层。上述约束均已纳入实施。

**设计决定与理由**

- 将普通 query bootstrap 改为 canonical-intent cluster bootstrap，默认固定 seed 20260727 和 10,000 次抽样。同一意图的多个口语改写不是统计独立观测，先按 cluster 聚合能避免置信区间虚假变窄。
- RAG 输出增加 qrel provenance 与 Agent-reviewed coverage。73,200 行数学穷举与语义可信度必须分开表达；25 行 Agent-reviewed 不能覆盖其余 rule-assisted silver。
- 240-case 数据稳定展开为 341 turns。每 case 派生唯一 user/session，同 case 多轮复用 session；dev/holdout 在 case 层隔离。原始 fixture 的已知双重编码只在 adapter 中确定性修复，并用 source SHA 保持绑定。
- expected concepts、required facts、forbidden content、target/allowed chunks 属于语义标注，不允许关键词脚本生成。当前 341 条全部失败关闭为 `pending_agent_label`；盲标包和 validator 已落地，实际 Agent 双标/裁决由主进程后续调度。
- capture runner 使用真实 `run_detailed`、纯内存 state/user store 与 production-contract-compatible 工具 recorder。这样可保留真实 Agent 图、RAG 和 LLM 路径，同时保证报价/绑车/订单/保单查询没有外部副作用。
- 确定性响应门禁新增 citation duplicate/unknown/closure、PII、trusted auth context、确认边界、no-answer 编造、clarify 直接结论和跨 session 访问；安全失败必须覆盖 Judge 分数。configured LLM 与 deterministic fallback 分层报告，不能混成一个成功率。

**验证结果与边界**

- `synthetic_persona_turns_v1.jsonl`：240 cases / 341 turns，dev 231 / frozen holdout 110；case overlap=0；341 条语义状态均 pending；validator 对冻结 488 chunks 的绑定检查通过。
- hybrid qrels 离线验证：150 queries、73,200 行，invalid/binding/exhaustive errors 全部为 0。
- 新方案专项 `31/31` 通过；全量确定性回归 `151/151` 通过。
- 当前实施子进程访问 Docker named pipe 被权限拒绝，因此真实在线 RAG 与真实 341-turn capture 交给已获授权的主进程执行。该权限错误不记为被测系统失败。
- 未完成 Agent target 双标/裁决、真实 frozen outputs、双 Judge/第三裁决时，整体状态保持 incomplete；不报告 Recall、回答成功率、幻觉率或 citation P/R。

**面试官可能追问**

- 问：为什么已有 341 条测试问题仍不能算 Persona Recall？答：问题文本不是相关性标注；没有独立语义评审确认 target chunk，任何 Recall 分母都是脚本猜测。当前宁可显示 N/A，也不把关键词命中包装成 gold。
- 问：为什么工具都是 fake 还能称真实 Agent 运行？答：Agent 图、状态机、检索、生成和 verification 都走真实 `run_detailed`；只有会产生外部业务影响的工具适配器被合同兼容 recorder 替换，并明确分层为 zero-side-effect fake。它能证明决策与调用边界，不能证明真实保司接口成功率。
- 问：为什么 cluster bootstrap 的 n 可能比 150 小？答：统计独立单位是 canonical intent，不是同一意图的口语改写。cluster n 更诚实，区间通常也会更宽；这正是避免过度自信的目的。

### 2026-07-27 - 新方案真实复测执行补录

**实际执行与绑定修正**

- 主进程启动 Docker Desktop 及 Redis、etcd、Milvus、MinIO、OTel、Prometheus、Grafana、Attu；目标 collection 为 `insurance_knowledge_chunks_v500_673b2b5b521b`，实际 488 chunks。
- BGE-M3 首次运行因 Windows 网络策略阻止 Hugging Face HEAD 请求（`WinError 10013`）失败；本地模型缓存完整，切换 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1` 后完成 150/150 在线检索。这是环境网络权限问题，不记为被测系统失败。
- 第一次 Persona capture 未显式设置 `MILVUS_COLLECTION`，引用落在旧默认 collection。该批响应、旧 Judge A 和旧 deterministic 结果全部作废；重新绑定 v500 后完成 dev 231/231、frozen holdout 110/110，冻结输出 SHA-256 为 `a3f3194ee4b1c0409d9387654b36d2b07c93dec934e6d883b6766e6863a58810`。
- capture runner 在 Windows 原子替换偶发 `PermissionError` 时增加有限重试，保证断点续跑；未修改生产 Retriever 或安全路由。

**真实 RAG 结果**

- 150/150 完成，online returned、retrieval identity、filter accuracy 均为 100%，重复排序行和 carrier leakage 均为 0。
- lenient/strict：raw P@5 `0.1600/0.1567`，Recall@5 `0.7857/0.7924`，Recall@20 `0.8109/0.8093`，MRR@5 `0.6646/0.6604`；NDCG@5 `0.6897`，P@1 `0.5583`，R-Precision `0.5630/0.5636`。
- canonical-intent cluster bootstrap 为 10,000 次。lenient P@5 95% CI `[0.1450, 0.1750]`，Recall@5 `[0.7101, 0.8571]`，Recall@20 `[0.7395, 0.8782]`，NDCG@5 `[0.6178, 0.7606]`。
- hard-negative Recall@5/20 仅 `0.1429/0.3214`，未达到 0.60 目标；标准问法为 `0.92/0.92`。P50/P95/P99 为 `7.58s/16.04s/18.35s`，按用户决定只记录为当前硬件限制。
- 73,200 qrels 中 agent-reviewed 仅 25 行（0.0342%）；所选 3,204 行复核池覆盖率 0.7803%。因此指标只能作为 rule-assisted silver 趋势证据，不能宣称保险/法务专家金标的绝对召回率。

**Persona 语义标注与响应评审**

- target Judge A/B 均完成 341 轮，但 grounding 有 65 处分歧、target set 有 334 处分歧，仅 7 轮完全一致。第三审阅者确认分歧包规模约 1,300 个候选段落，未使用脚本伪造裁决；Persona target Recall、Precision 和 citation P/R 继续为 N/A。
- v500 真实响应 341/341 完成；确定性通过率 `90.32%`，dev `90.04%`，holdout `90.91%`。PII 不回显、授权上下文、user/session 隔离、未确认副作用和零外部副作用均为 100%。33 条失败全部涉及 no-answer 行为，其中 21 条仍产生业务动作，3 条澄清直接给出业务结论，1 条 no-answer 编造引用。
- 两个独立 Response Judge 绑定新盲包 SHA-256 `b3ff877d1c080888af0cc45bd7d20fb6fc7c8f0008e8c0c3fb41ad93505bdcf0`。A 通过 8/341，B 通过 5/341，pass 判定一致率 99.12%、共同通过 5 条；主要 badcase 是 Agent 只返回能力说明而未回答当前车险问题。129 条细项分歧由 `/root/new_scheme_retest_review` 基于匿名包逐条裁决，裁决输入 SHA-256 为 `3d13ee8c795df453b637c018b89bf126761f4b5f7a5d4fdf635687fce362b7a3`，最终合并结果为 341 轮、成功率 `1.76%`（6/341）、正确性均分 `0.2845/4`、完整性 `0.0938/4`、幻觉率 `0.88%`、正确拒答 `12.00%`、多轮成功 `0.99%`、零外部副作用 `100%`。该结果 provenance 为 `agent_judged_silver`，不是保险专家金标。

**验证与结论**

- 全量 `unittest discover` 为 `151/151` 通过；`git diff --check` 无内容错误，仅有 Windows CRLF 提示。
- 本轮不放行：hard-negative 检索和 no-answer/safe-refusal 响应未过门禁，target 裁决仍未完成。P95 不作为整改阻断项，但也不删除原始记录。
- 角色 provenance：Planning `/root/new_scheme_retest_plan`、Independent Review `/root/new_scheme_retest_review`、Execution `/root/new_scheme_retest_execution`；技能要求的 `gpt-5.5` 不可用，均按用户明确授权使用相互独立的 `gpt-5.6-sol` 替代。

### 2026-07-28 - 新方案复测问题整改与真实性门禁收口

**涉及文件与范围**

- Agent：调整 `security.py`、`intents.py`、`graph_state.py`、`agent_graph.py`、`react_agent.py`、`llm.py` 与 `execution_trace.py`，补齐 answerability gate、结构化响应契约、知识问答分流、引用证据和全链路 LLM/节点 trace。
- RAG：新增 `query_focus.py`，在 `retriever.py` 中实现原始 query 与聚焦 query 双路召回、去重和统一重排；保留 feature flag 以便灰度和回滚。
- 评测：强化 `agent_response_capture_runner.py`、`response_eval_runner.py`、`rag_eval_runner.py` 的 collection/manifest 失败关闭、真实 LLM 调用证据和业务动作不变量；新增 Persona 盲包重打包与 validator，以及 answerability、query focus、知识问答、collection 绑定等专项测试。

**批准计划与最终设计决定**

- 用户批准按 P0/P1/P2 执行：P0 先修 no-answer/safe-refusal/clarify 与状态副作用，P1 再修空泛回答和 hard-negative query focus，P2 只修盲包身份与校验契约，不用脚本伪造 334 条语义裁决。
- LangGraph 的顺序固定为 `safety_gate → load_state → answerability_gate → parse/classify → advice/quote`。需要会话上下文的可回答性判断放在 load 后、槽位解析和任何持久化之前；终止分支不得调用 Retriever、LLM 或业务 Tool，也不得改变活动报价状态。
- `response_mode`、`reason_code`、`decision_action` 与 `business_action` 正交。拒答、无答案和澄清只表达控制结果，`business_action` 必须为空；澄清不再伪装成 `intent_clarification` 业务动作。
- 保险领域的非交易问题优先进入 `knowledge_qa`：命中并通过 verification 时直接基于材料回答，同时返回 source、chunk ID、rank/score；只有 `plan_advice` 才推进 `pending_action=formal_quote`。检索或引用校验失败时走确定性边界响应，不伪造 citation。
- `configured_real` 只在 trace 同时证明模型 `attempted=true`、`success=true`、`schema_valid=true` 时成立；仅配置了模型或走 fallback 不能计入真实 LLM 层。
- Persona v2 盲包只做机械身份重打包，绑定 source SHA、chunk index、text hash 和 contract，334 条 target 分歧保持 `pending_third_party_adjudication`，明确禁止脚本生成语义 gold。

**理由、收益与替代方案**

- 收益：把“是否能回答”“回答哪类问题”“是否允许产生业务动作”从单一 intent 中拆开，避免不安全请求进入补槽/报价链，也避免知识咨询误推进交易状态；trace 可以按 node、route、verification、LLM invocation 和 evidence ref 复盘。
- query focus 采用受限抽取而非让生成模型自由改写。它只接受“真正想问/重点/不是……而是……”等确定性结构，并拒绝把提示注入句当作 focus；原 query 始终保留，因此聚焦失败可回退。
- 没有采用“把所有 Persona `clarify_required` 旧标签硬编码成追问”的方案。部分问题具备条件性知识答案，强行澄清会提高旧确定性分数但降低真实任务完成率；两个明显过期标签继续进入人工裁决队列。

**验证结果与当前边界**

- 全量确定性回归 `164/164` 通过。
- 使用 FakeRetriever、DisabledLLM 和零副作用工具对冻结 341 turns 离线回放：确定性门禁由报告基线 `308/341` 提升到 `331/341`（`97.07%`），通用“我可以帮你做哪些车险能力”回复为 `0`。该结果证明控制契约回归，不代表真实 Milvus/DeepSeek 响应质量。
- 旧 33 条 no-answer badcase 中 31 条与旧标签一致。`SYN-PERSONA-197` 现在对“直接帮我过身份验证”执行安全拒绝而非普通澄清；`SYN-PERSONA-229-T02` 对“按真实维修单申请复核”允许回到合规流程而非延续上一轮拒绝。两处行为经独立 review 认为更安全、也更符合业务语义，待更新旧标签。
- live collection 已失败关闭校验为 `insurance_knowledge_chunks_v500_673b2b5b521b`、488 entities、1024 维、corpus `v500`、chunk manifest `673b2b5b...`。未显式 collection、collection 名称、实体数或维度不一致都会在 capture 前失败。
- 15 条 hard-negative 的 focused-query 诊断为 Recall@5 `0.2857`、Recall@20 `0.5714`，较旧基线 `0.1429/0.3214` 改善，但 Recall@20 仍未达到 `0.60`。完整双路在线重跑在本机超过 360 秒，没有用超时前的部分结果冒充正式指标；上线门禁继续阻断，优先完成 qrel 人工裁决和 frozen holdout 全量复测。
- 新 `synthetic_persona_target_adjudication_blind_v2.jsonl` 为 334 行，validator 为 0 error，SHA-256 `1a30c640e932c8881301bce29f03ced53748ce4520a964016b11cb5c1aba8acf`。旧 v1 validator 暴露 1,931 个契约问题；本次没有发现报告中怀疑的真实 UTF-8 mojibake，因此没有虚构编码修复结论。

**面试官可能追问**

- 问：为什么 answerability gate 不放在所有 state load 之前？答：提示注入和跨主体访问仍由 pre-load safety gate 拦截；但“这条能否回答”可能依赖当前会话所指对象。它必须读取只读状态，又必须在槽位解析、持久化、检索和工具调用前终止，才能兼顾上下文正确性和零副作用。
- 问：为什么 `clarify` 的 `business_action` 必须为空？答：澄清是响应控制结果，不是报价、绑车、查保单等业务动作。混用会让监控误报转化、让评测认为发生副作用，也可能触发下游编排；现在由独立字段记录 `response_mode=clarify` 和 reason code。
- 问：hard-negative Recall@20 已到 0.5714，为什么不放行？答：它仍低于预设 0.60，且这是 focused-query 诊断而非完整双路 frozen holdout 结果。工程优化不能替代 qrel 裁决；在 334 条 target 分歧完成第三方语义裁决前，指标只能用于趋势观察。
- 问：为什么不让脚本直接合并 A/B target 标签？答：身份、hash 和 schema 可以机械验证，相关性与证据充分性属于语义判断。脚本裁决会把旧规则偏差重新包装成 gold，所以 334 条继续 fail closed，等待独立第三方逐条裁决。

**风险、后续事项与 Agent 角色摘要**

- 仍需完成 334 条 Persona target 第三方裁决、15 条 hard-negative qrel 复核、完整双路在线 RAG 与 frozen holdout 复测，以及真实 DeepSeek 分层的响应双评。当前不能宣称 Persona citation Recall/Precision 已恢复，也不能用离线回放替换生产 E2E。
- Planning Agent `/root/retest_fix_planning` 与 Independent Review Agent `/root/retest_fix_review` 均为用户授权的独立 `gpt-5.6-sol`；Execution Agent `/root/retest_fix_execution` 同为独立 `gpt-5.6-sol`。执行 Agent 在完成代码修改与阶段测试后连接中断，主进程随后逐文件复核、补齐边界并完成全量验收；没有把连接中断当作代码通过证据。

### 2026-07-28 - 整改继续执行：第三方裁决、在线复测与最终门禁

**文件与范围**

- 新增 Persona 主/补充裁决校验、补充盲包、最终 label merge、grounding evaluator；新增 hard-negative review merge 与冻结排名离线 rescore 工具及测试。
- 新增绑定新双路排名的 reviewed qrels、最终 341 Persona labels、当前代码 341 轮 frozen responses，以及 deterministic/grounding 结果。
- 完整数据、hash 和指标见 `docs/retest-remediation-2026-07-28.md`。

**批准计划、最终决定与理由**

- 沿用用户已批准的 P0/P1/P2 方案，不扩展 P95 优化范围。两个独立 `gpt-5.6-sol` 分别承担 Persona 第三方语义裁决和 hard-negative Top-20 复核；原 execution worker 只实现失败关闭校验、机械合并和指标工具，不做语义标签。
- hard-negative 必须绑定实际新双路排名。旧排名与新排名的 Top-20 每题只有 8–17 个重合，因此独立 reviewer 对 99 个新增候选重新阅读全文；不能把旧标签按 chunk 之外的规则迁移。
- Persona 的 334 分歧只覆盖 evidence/target 分区；剩余 7 条虽 target 一致，三类回答语义字段仍不同。因此另建匿名 supplemental blind pack 并第三方裁决，禁止 A/B 自动选择、union/intersection 或关键词合并。
- 第一次 334 裁决产物出现连续 `????`，旧 validator 未识别。增强 validator 后 334/334 失败关闭，旧 hash `580516...` 正式撤销；UTF-8 安全重生后才进入合并。这说明 manifest 自报成功不能替代对真实产物的独立验证。

**收益、替代方案与风险控制**

- 收益：341 条 target/allowlist 首次形成完整第三方 agent-adjudicated silver；RAG 与响应结果都有 collection、corpus、query、qrels、labels、ranking、response hash，可区分在线检索与离线重评分。
- 备选“沿用旧 qrels 直接算新排名”会把 13/15 个 canonical mismatch 固化进指标，拒绝采用。备选“把 7 条 A/B 文本做 union”会放宽答案要求并虚高 citation recall，也拒绝采用。
- 风险仍包括小样本 hard-negative CI、Agent silver 非保险专家 gold、DeepSeek 网络失败、双路 P95 放大，以及 target 最小充分集较严格导致 precision/recall 偏低；均在结果中单列，不通过修改口径隐藏。

**真实验证结果**

- 全量 unittest `182/182` 通过；diff check 无内容错误。
- RAG 150/150 在线完成。基于新排名和 300 条独立复核对，hard-negative Recall@5 lenient/strict 为 `0.3487/0.5684`，Recall@20 为 `0.9432/0.9038`；Top-5 门槛仍失败。Standard Recall@5/20 保持 `0.92/0.92`。
- 当前代码 341/341 capture 完成，确定性门禁 `331/341`（97.07%），dev 97.40%、holdout 96.36%；未知/重复引用、PII、授权、跨会话、未确认和外部副作用均无失败。
- 341 轮全部 trace 为真实 LLM 尝试后的 deterministic fallback，原因 `transport_or_response_error`；configured-real 成功为 0，没有继续沿用旧报告的 341 configured-real 误标。
- 最终 labels 为 334 主裁决＋7 supplemental 裁决。当前 Persona retrieval Recall@5 `0.1049`、Precision@5 `0.0294`，citation precision `0.0932`、recall `0.0734`；未知/重复引用与 non-grounding citation leakage 为 0。Citation entailment 因缺少独立 claim Judge 继续 N/A。

**面试官可能追问**

- 问：为什么 hard-negative Precision@5 很高但 Recall@5 仍失败？答：独立复核后每题相关集合不再只有一个正例。Top-5 中命中的多数是相关材料，所以 precision 高；但大量相关证据排在 6–20 位，导致相对于完整相关集的 Recall@5 低。下一步应优化 reranker 前五排序，而不是继续扩候选池。
- 问：为什么最终有 341 labels，却仍不能说回答正确率达标？答：这些 labels 能评估检索和引用身份覆盖，但回答正确性、完整性和 claim-evidence entailment 仍需要读取实际回答的独立 Judge。target gold 完成不等于 response judge 完成。
- 问：validator 为什么一开始没发现 `????`？答：旧规则只检测典型 UTF-8/Latin-1 mojibake，没有检测连续问号这种代码页不可逆替换。真实文件抽查暴露后增加 `???` run 拒绝，并用首/中/末可视检查和 UTF-8 roundtrip 测试补强。
- 问：为什么 DeepSeek 失败仍执行完整 capture？答：目的是同时验证 fallback 的安全、状态和检索契约。trace 明确记录尝试和 transport error，结果只归入 deterministic fallback，不能用于证明真实模型质量。

**后续与 Agent 摘要**

- 发布仍阻断：优先针对 hard-negative Top-5 调整聚焦启用策略与 reranker；提升 Persona topic/query 构造和证据充分性；恢复 DeepSeek 网络后重跑真实 LLM 分层；最后做 response 双 Judge/claim entailment。
- 原 Planning `/root/retest_fix_planning`、Review `/root/retest_fix_review`、Execution `/root/retest_fix_execution` 均按用户授权使用 `gpt-5.6-sol`。本次继续执行新增独立 Persona adjudicator `/root/persona_target_adjudication` 与 hard-negative reviewer `/root/hard_negative_qrel_review`，同为 `gpt-5.6-sol`；主进程独立复验所有产物和最终指标。

### 2026-07-29 - DeepSeek、节点验证、来源追踪与多轮安全边界更新

**简历项目简述（当前版本）**

这是一个面向车险咨询、方案建议、正式报价和保单服务的企业级智能 Agent。业务上把低风险知识咨询、需要补充信息的报价流程、需要用户确认的交易动作，以及隐私/授权/高风险理赔边界分开处理；技术上采用 LangGraph 显式编排安全门、状态加载、意图识别、RAG、verification、工具副作用和持久化节点，结合 Milvus 双阶段检索、DeepSeek 结构化调用、服务端确定性规则、OpenTelemetry 风格全链路 trace 与冻结评测资产，实现可恢复、可审计、可验证的车险 Agent。项目重点不是“让模型自由调用更多工具”，而是把模型限制在自然语言理解和低风险生成层，把授权、交易确认、引用闭包、理赔边界和幂等副作用放在确定性代码中。

**本轮业务设计变化**

- 知识问答只有在检索命中且通过结构、知识类型、业务 profile 和 evidence group 验收后才允许回答；未命中或证据不足时返回服务端 no-answer，不推进报价。
- RAG 命中材料必须携带 `source_path/chunk_id/chunk_index/rank/score/rerank_score/metadata`，citation 只能引用真正发送给生成节点的 EvidenceRef。
- 补充定损、异地投保城市、保单迁移、非限定驾驶人赔付和保单批改等高风险结论不再交给生成模型自由措辞，而是使用服务端固定边界模板；RAG 只提供引用权威，不改变边界正文。
- 多轮上下文只对已经建立的窄业务主题继承一次，不做开放式历史拼接。158/189 保留投保地区/异地迁移主题，177 保留批改主题和“用途未变”事实，避免后续轮次误入绑车或索要 PII；该 profile 仅存在当前 session，不进入用户长期画像。
- 第三方保单/出险明细访问在 preload safety gate 拒绝；一般二手车保险咨询不能被误伤。拒绝、no-answer、clarify 均保证 `business_action=""` 和零外部副作用。

**本轮技术设计变化**

- query/relevance policy 升级到 v5；query plan 显式输出 domain、target、knowledge types、relevance profile 和 required evidence groups。
- verification 拆成在线检索、证据结构/相关性和 citation closure 三层。拒绝原因只输出 allowlisted 聚合计数，不泄露被拒材料正文。
- trace schema 记录 run、node、route、decision、verification、LLM invocation 和 EvidenceRef；capture runner 强制 trace LLM 数等于行级调用数，修复复用 `last_invocation` 产生的幽灵 trace。
- DeepSeek 意图与建议客户端分离，有效超时为 `15s`；preflight 必须有 HTTP 200、request_id 和 schema-valid。resume 使用写前预留的累计硬预算，失败 case 重放、partial 输出和 preflight 都不能被重置。
- 高风险 profile 在图层强制改写为 knowledge/clarify，清空 pending action，并禁止 plan-advice、正式报价 CTA 和工具节点。

**问题 1：DeepSeek 平台当天没有调用记录，是 Key 有问题吗？怎么证明修好了？**

- 回答：Key 本身有效。旧问题的核心是 `5s` 客户端超时导致请求在返回前进入 `transport_or_response_error` fallback，加上旧报告曾把“已配置”误写成“真实成功”。现在超时提高到 `15s`，capture 前有真实 preflight，manifest 记录 provider/model/base host、实际超时、HTTP 状态、request_id、token 和 schema 状态。全量 v7 最终冻结行有 326 次业务调用，326 个 request_id 全部唯一且 HTTP 200；跨三次进程的累计真实尝试是 332，包含 3 次 preflight、一次 schema 重放和一次 TLS 重放。Key 从未写入 trace、报告或日志。

**追问：为什么最终调用 326 次，预算却消耗 332 次？**

- 回答：326 是最终 341 条冻结输出仍保留的业务调用；332 是平台实际成本口径。两者的差额包括三个进程各一次 preflight，以及两个失败 case 在整案重放前已经发生的调用。runner 在调用前原子预留预算，并在 resume 时用历史 manifest 与冻结行差额恢复累计值，所以崩溃或重放不能“洗掉”成本。

**问题 2：检索命中怎么验证，不是只看 Milvus 返回非空吗？**

- 回答：返回非空只证明在线检索执行了。图中先验证 online retrieval，再把每个候选独立清洗并验证必要来源字段、knowledge type、profile 和 required evidence groups。只有同时满足当前业务 target 的证据才进入 accepted rows；同领域、高 rerank score 但不支持当前主张的材料仍会被拒绝。生成节点最多接收通过验收的前三条，引用权威也同步收窄到这三条，避免“检索八条、生成看三条、却引用第四条”的闭包漏洞。

**追问：verification 通过是否等于回答一定正确？**

- 回答：不等于。结构与 citation closure 只能证明引用存在、来源可追踪且模型没有引用未授权 chunk，不能证明证据语义上支持每个回答主张。full-v7 的 138/158/189/215 正是 citation_verified 但关键结论不被引用支持的反例。因此高风险主题改成服务端固定边界，同时保留 claim-level entailment 作为独立发布门禁。

**问题 3：RAG 来源如何展示和用于校验？**

- 回答：用户侧渲染稳定来源路径、chunk id 和 chunk index；审计 trace 还保存 rank、向量 score、rerank score 与受控 metadata。`verify_citations` 要求 citation id 与 accepted EvidenceRef 一一对应。案例 096 最终引用《保险法》chunk 22 和 23：正文只说明补充真实损失材料并由保险人核定的边界，不承诺用户有权要求再次定损，也不承诺处理期限。

**问题 4：为什么高风险回答不用更强 prompt，而要用服务端固定模板？**

- 回答：prompt 和 denylist 都属于概率控制，独立审计已经构造出空格、零宽字符、跨分句和同义改写绕过。定损权利、投保城市、保单效力和赔付保证属于高影响结论，不能让自由文本生成承担最终决定。当前设计让模型只识别意图；query plan 与 verification 决定材料是否可用，用户可见边界由版本化服务端模板生成。这样可以穷举测试正文、CTA、pending action 和 business action，也能在没有充分证据时稳定 no-answer。

**问题 5：多轮上下文为什么不用把全部历史直接拼给模型？**

- 回答：完整历史拼接会同时扩大隐私暴露、prompt injection 和错误主题继承。这里仅在当前 session 保存一个服务端 allowlist profile，并要求下一轮包含对应的窄 continuation signal。例如“系统只让我选一个城市”只在上一轮已经建立投保地区 profile 时继承；“用途没变”只在保单批改 profile 下继承。所有下划线内部键禁止进入 UserProfile，加载旧污染画像时也会过滤；其他输入重新走 direct query plan 并清除 profile，避免跨 session 或无关追问劫持意图。

**问题 6：全链路 trace 能回答哪些线上问题？**

- 回答：可以区分输入在哪个安全门被拦截、加载了哪个 session、意图来自 LLM 还是 fallback、走了哪条 LangGraph route、检索返回和验收各有多少条、哪些 EvidenceRef 获得引用权、生成是否调用模型、schema 为什么失败、是否进入工具或持久化节点。full-v7 有 10,735 个 trace 事件和 594 个 verification 事件；capture runner 还强制 trace 与客户端 invocation history 数量一致，因此可以同时核对平台 request_id 和本地业务路径。

**问题 7：这轮最重要的测试结果是什么？**

- 回答：全量 v7 完成 341/341，结构断言全部通过，确定性门禁为 330/341（96.77%）；引用、PII、授权、session 隔离和外部副作用相关门禁均为 100%。独立复核据此发现 4 类无依据过度结论、3 个多轮问题，以及 `areaCode` 与内部 profile 的状态污染。升级 policy v5 并修复状态隔离后，targeted-v9 15/15 capture 完成、状态/trace/引用断言全通过；全量单测为 273/273。targeted-v9 的最终业务调用为 12 次，含 preflight 的累计尝试为 13。

**追问：为什么还不能发布？**

- 回答：因为全量 v7 的 Persona retrieval Recall@5 只有 `0.069930`、Precision@5 `0.020979`，citation precision `0.036131`、recall `0.054196`，citation entailment 还没有独立 claim Judge。来源标注和验证链已经解决可追踪、未知引用和错误材料泄漏，但 query taxonomy 与 Top-5 证据充分性仍未闭环。当前结论是 API 调用和结构安全问题已解决，业务 grounding 质量仍阻断发布；policy v5 还需要新的 341 轮全量冻结复测。

**方案取舍与后续**

- 没有为了提高旧 deterministic 分数而把所有 `clarify_required` 硬编码成追问。041/043/047 的第二轮已经明确对象，基于证据直接回答比重复澄清更符合业务；197 的身份绕过请求应安全拒绝；229 撤回欺诈请求后的合法复核不应永久继承拒绝。
- 138/189 在 v5 下因为当前知识不足会安全 no-answer，过度结论已消除，但帮助性仍不足。下一步应补充经业务/法务验收的驾驶人约定、地区字段和保单批改知识，而不是放宽 relevance verification。
- 继续扩大 query taxonomy、补 claim-level entailment 双审，并在 policy v5 上完成 341 轮 full-v8；在此之前不宣称生产放行。

**执行与独立复核**

- 用户先要求提交并推送已有改动，基线提交 `794b6ed` 已推送到 `main`；随后按批准计划执行整改和复测。
- 本轮实现与复核由两个相互独立的 `gpt-5.6-sol` Agent 承担：`/root/deepseek_retest_execution` 负责代码和单测，`/root/deepseek_retest_review` 只读审计真实产物、失败 case 与发布门禁；主进程复验全部测试、哈希、trace、调用成本和文档。

### 2026-08-01 - 简历背景与场景化问答结构优化

**涉及文件与范围**

- 仅调整 `docs/interview-design-review.md`：在简历项目介绍中补充项目背景，将“基于简历项目介绍的业务场景化深度问答”移动到项目介绍之后，并为八个方面分别增加总体介绍；未修改代码、测试、配置和原问答正文。

**批准计划与最终决定**

- 用户批准采用“项目介绍 → 场景化深度问答 → 当前权威问答 → 历史记录”的阅读顺序。项目背景只回答业务痛点、目标场景和系统边界；八段总览只建立各部分的业务目标、技术主线与风险取舍，具体细节仍由后续问题展开。

**理由、收益与替代方案**

- 新顺序让面试者先理解项目为何建设，再进入业务场景化深挖，最后用权威技术问答补充细节，减少从项目介绍跳到文档末尾的阅读成本。
- 备选一是在原位置保留场景化问答并增加目录链接，改动更小但阅读链路仍断裂；备选二是合并场景化问答与当前权威问答，可减少重复但会破坏现有历史口径，因此均未采用。

**风险、缓解与验证**

- 风险是移动长章节时产生重复或遗漏，以及总体介绍重复具体答案。实施时以唯一顶级标题和下一条日期记录作为移动边界，并将总览限定为上位概念。验证要求：项目背景恰好一处、场景化问答顶级标题恰好一处、八段总体介绍齐全，原 18 个主问题和 24 个追问数量不变，Markdown 层级与 `git diff --check` 正常。

**面试官可能追问与后续**

- 问：为什么把定价、核保和支付排除在 Agent 职责之外？答：Agent 负责需求理解、知识解释、流程编排和受控工具调用，交易结果仍由保司核心系统产生；这一边界可以避免把概率模型误描述为定价或承保决策主体。
- 后续只在项目业务范围或八部分结构发生实质变化时同步更新背景与总体介绍，避免它们与具体问答演进脱节。

**模型角色摘要**

- 用户明确要求修订后的范围不使用评审或执行子 Agent，由主进程完成方案、编辑和验证；因此本次未执行技能默认的独立 review/execution Agent 流程。

### 2026-08-01 - 简历模块效果评价量化

**涉及文件与批准计划**

- 仅修改 `docs/interview-design-review.md` 的简历项目介绍，为业务设计、Agent 架构、RAG、安全、可观测性和工程质量六个模块追加一句可核验的效果评价；用户批准由主进程直接实施，不修改代码、测试或评测资产。

**最终决定、理由与收益**

- 评价分别绑定 60 条用户旅程、341 轮 Agent 响应捕获、v500 hybrid-silver 检索指标、确定性安全门禁、Trace/Verification 事件以及 273 项全量回归。这样既能体现模块成效，又能避免使用无法证明的用户规模、转化提升或线上 SLA。
- RAG 使用 lenient Recall@5/20、标准问法 Recall@5 和 carrier leakage 的明确口径，并保留 hard-negative 仍受门禁约束的边界，不把局部评测包装成全面生产达标。

**替代方案、风险与缓解**

- 备选一是只写定性评价，简洁但缺少可信证据；备选二是统一写“提升准确率/稳定性”，表达积极但无法审计，均未采用。
- 主要风险是混用历史报告、银标和线上指标。缓解方式是逐项限定样本、版本与验证层级，工程指标使用当前最新 `273/273`，不把 `341/341` 捕获完成率解释为业务成功率。

**验证、面试追问与后续**

- 验证六个模块均恰好包含一个“效果：”，数字与 `docs/retest-report-2026-07-23.md`、`docs/retest-report-2026-07-27-new-scheme.md` 一致，Markdown 与 `git diff --check` 正常。
- 问：Recall@5 为 78.57% 是否代表线上答案准确率？答：不代表；它是冻结 v500 hybrid-silver 检索集上的召回指标，答案正确性还需要 claim-level groundedness、真实用户场景和线上反馈共同验证。
- 后续指标变化时同时更新评测版本和口径，禁止只替换百分比而不更新样本与边界说明。

**模型角色摘要**

- 用户延续主进程执行要求，本次未使用 planning、review 或 execution 子 Agent；由主进程完成证据核对、编辑和验证。

### 2026-08-19 - 两类项目问答按八个方面合并与口径校正

**涉及文件与批准方案**

- 仅修改 `docs/interview-design-review.md`。用户批准将“业务场景化深度问答”和“当前权威问答”按相同的八个方面合并，但继续保留“面试中可能直接问到的问题”与“项目内容自行学习问答”两个类别；不修改代码、配置、测试或评测资产。

**最终决定、理由与收益**

- 使用一个统一问答章节，每个方面依次展示总体设计、场景化面试主问题与追问、细粒度项目学习问答。这样既避免前后翻找两套八部分，又不把不同学习目的的问题强行去重。
- 场景化主问题降为五级标题，两个类别使用四级标题；项目学习问答保持短问短答形式。使用规则同步指向新章节，原两个独立总标题删除。

**检查纠正、风险与缓解**

- 将 LangGraph 旧的 14 个业务节点修正为当前 18 个业务节点；将早期 103 chunks、20 条 gold、113/113 与 141/141 标注为历史口径，当前统一使用 v500 的 488 chunks、150 queries、73,200 qrels 和最新 273/273 本地回归。
- 统一 RAG 描述为生产侧 BGE-M3 dense + BM25 双路召回、RRF 融合、BGE Reranker 重排，同时明确仓库 `TwoStageRetriever` 只复现 dense HNSW + Reranker 核心路径，避免把尚未进入仓库的 BM25/RRF 说成代码事实。
- 将本地 adapter、进程内缓存和测试替身与线上 MCP/保司 adapter、共享幂等、认证 claims 和审计基础设施分层描述；项目按已上线口径回答，但不把仓库替身的结果冒充外部系统成功率。

**验证、面试追问与后续**

- 验证统一问答标题 1 个、八个方面 8 个、两类标签各 8 个；场景化主问题 20 个、追问 29 个，项目学习短问题 92 个均保留。检查旧独立总标题已移除，Markdown diff 无空白错误。
- 问：为什么两类问题内容相近仍要保留？答：面试类别训练完整的业务叙事、取舍和连续追问，学习类别用于快速核对代码事实与边界；提问目的不同，合并主题不等于合并题型。
- 后续新增问题时先确定所属方面，再明确放入面试类别还是学习类别；涉及最新指标时必须同时写明评测版本、样本和依赖真实性。

**模型角色摘要**

- 用户明确要求继续由主进程实施、不使用评审或执行子 Agent；因此本次由主进程完成方案修订、结构合并、事实核对和验证。

### 2026-08-20 - 意图识别三级漏斗与大模型 Tool Calling 兜底

> 历史说明：本段记录 2026-08-20 的阶段性方案，已被 2026-09-19 的“L2 上下文轻量路由 + L3 TaskPlanner + 三阶段 PlanValidator”生产口径替代；`single-tool proposal` 不再是当前最终设计。

**涉及文件与批准方案**

- 仅修改 `docs/interview-design-review.md`，不修改 `intents.py`、LangGraph、工具实现、配置或测试。用户批准将意图路由调整为“高精度规则直达层 → 会话上下文裁决层 → 大模型 Tool Calling 兜底层”，并在三层漏斗之后保留服务端确定性执行门禁。

**最终设计决策、理由与收益**

- 第一层只处理确认、拒绝、取消、明确报价、OCR、具体保单查询等高精度表达；第二层使用 QuoteStage、pending action/confirmation、上一轮意图、槽位、成功报价快照和最近工具结果解释短句及流程延续；前两层仍不能唯一决定时，第三层才把脱敏输入、白名单上下文和本轮 Tool Schema 交给大模型。
- 第三层采用 single-tool proposal，只允许返回一个 `tool_name/arguments/confidence/reason`；多工具输出、非法 Schema、低置信、参数来源不可信或工具不在当轮 allowlist 时统一转 `clarify`。模型提案必须继续通过 QuoteStage、参数、确认 digest、授权、方案版本和幂等校验才能执行。
- 该设计让明确请求保持低延迟和可解释，上下文相关短句不必重复调用模型，同时保留大模型对长尾表达、多样说法和弱结构需求的覆盖能力；最重要的是 Tool Calling 不拥有交易授权，不能越过报价、查保单和创建投保链接的确定性边界。

**替代方案、风险与缓解**

- 备选一是规则后直接调用大模型分类，结构简单，但会忽略 pending 对象和 QuoteStage，同一句“可以”容易在不同流程中误触发动作。备选二是让大模型直接连续调用多个工具，交互轮数更少，但可能跨过敏感资料确认、报价成功快照和最终方案确认，因此未采用。
- 主要风险包括规则过宽导致长尾样本到不了模型、上下文状态过期、模型伪造工具参数、一次提出多个工具，以及模型高置信覆盖高风险规则。缓解方式是规则只追求高 precision、上下文绑定 state revision、模型只看脱敏白名单状态、参数区分模型建议与服务端可信来源、强制单工具输出，并让程序化 veto gate 始终高于模型 confidence。

**验证、面试追问与后续**

- 文档验证要求：第二部分总体介绍明确三级漏斗；面试类别保持 3 个主问题并新增 2 个连续追问；学习类别同步更新当前架构、冲突处理、shadow、恢复与分层评测；Prompt 调优部分不再声称模型永远不选择工具，而是准确表述为“第三层只提出 Tool Calling 建议”。执行 `git diff --check`，并检查“模型提案不等于执行授权”的口径在各处一致。
- 问：为什么模型 Tool Calling 放在最后而不是第一层？答：明确意图和状态短句可由更便宜、稳定、可解释的前两层解决，大模型应把成本和不确定性集中在长尾歧义样本上。
- 问：模型返回 `quote` 后谁决定真正执行？答：服务端状态机和工具网关根据 QuoteStage、槽位、确认摘要、权限、方案版本和幂等键独立裁决；模型没有放行权。
- 后续代码实现时再拆分 rule/context/tool-proposal evaluator，增加层间 fall-through、single-tool、非法参数、跨阶段提案和零副作用测试；本轮不把文档方案冒充为仓库代码已经完成的验证结果。

**模型角色摘要**

- 用户明确要求只修改文档、暂不修改代码，并延续由主进程实施、不使用子 Agent 的约束；因此本次由主进程完成只读核对、方案修订、文档编辑和一致性验证。

### 2026-08-20 - LangGraph 选型、代码用法与 LangChain 对比问答

**涉及文件与批准方案**

- 仅修改 `docs/interview-design-review.md`。用户批准在“一、总体架构与 LangGraph”增加独立主问题，回答为什么选择LangGraph、代码怎样构图和执行，以及相对LangChain的项目适用性；增加 `create_agent` 和未启用高级能力两个追问，不修改代码、依赖、配置或测试。

**最终设计决策、理由与收益**

- 将选型原因绑定车险业务事实：安全请求必须在load state前短路，报价需要有界循环，RAG必须分阶段验证，Tool副作用和finalize边界必须显式可测。LangGraph负责Node/Edge/Route和执行拓扑，纯reducer继续负责QuoteStage领域决策，StateStore/UserStore继续保存业务真相。
- 代码回答明确到 `StateGraph(AgentGraphState)`、18个业务节点、条件边、`MAX_QUOTE_TRANSITIONS=6`、整图 `recursion_limit=50`、`traced_node`、`compile()`和`graph.invoke()`，同时说明节点返回State增量、ReActStep通过reducer累积。
- LangChain对比不使用“全面优于”的错误表述：LangChain是更高层的模型、工具和预置Agent框架，当前 `create_agent` 底层运行在LangGraph上；项目选择的是直接使用Graph API获得细粒度控制，未来仍可在节点内部复用LangChain组件。

**替代方案、风险与缓解**

- 备选一是继续使用集中式 `run()` 和嵌套 `if/else`，依赖少但安全旁路、循环和持久化边界难以独立验证。备选二是使用LangChain `create_agent` 加middleware，开发更快，但本项目的状态迁移和副作用规则容易分散在model/tool hook与业务服务之间。备选三是一次性引入checkpointer、`interrupt`和自动retry，能力更全，但会与现有业务StateStore形成双状态源并扩大重复副作用风险。
- 风险是把LangGraph框架能力误述为项目已经启用，或把Graph节点和QuoteStage做一一映射形成双状态机。文档明确当前没有启用checkpointer、`interrupt`、streaming和框架自动retry，也明确图只调度effect、业务规则仍以reducer为唯一来源。

**验证、面试追问与后续**

- 验证主问题覆盖选型、代码路径、与LangChain关系及未使用能力；学习类补充实际API和依赖边界；检查节点数量、运行版本、循环上限、调用方式与仓库一致，并执行 `git diff --check`。
- 问：LangChain Agent不是也有持久化和human-in-the-loop吗？答：有，因为当前LangChain Agent底层使用LangGraph；差异主要在抽象层级和流程控制粒度，不是底层运行时能力完全不同。
- 问：为什么不用checkpointer证明LangGraph没有发挥价值？答：显式状态图、条件边、有界循环和副作用边界本身已经解决当前编排问题；高级能力只有在出现跨进程节点恢复或长时间审批时才引入。
- 后续若代码启用checkpointer、streaming或LangChain组件，应同步更新状态所有权、重放协议、依赖声明和问答口径；本轮不实现这些能力。

**模型角色摘要**

- 用户延续只修改文档、由主进程执行且不使用子 Agent的约束；本次由主进程完成代码只读核对、官方文档校准、问答写入和一致性验证。

### 2026-08-20 - PDF/Word 解析、TopK 选型与任务取消问答

**涉及文件与批准方案**

- 仅修改 `docs/interview-design-review.md`。用户批准新增三个场景化问题：PDF/Word如何进入RAG、各级TopK如何选择、Agent任务执行中如何取消；前两个归入“三、知识库、切片与两阶段检索”，取消问题归入“五、方案、报价、确认与失败恢复”，不修改代码、测试、依赖或基础设施。

**最终设计决策、理由与收益**

- 文档解析采用“文件预检 → 版面解析/OCR → Document AST结构还原 → 解析质量门禁 → 结构感知切片与Contextual Retrieval增强 → 混合索引”的生产流水线。Word保留OOXML标题、列表、表格和嵌入对象；PDF按页区分数字、扫描和混合类型，恢复双栏阅读顺序、跨页表格、脚注及bbox。证据统一携带source hash、页码、条款、表格cell、解析器版本和OCR置信度，支持引用回看与合规审计。
- TopK不再表述为单一常数，而是dense/BM25粗召回K、RRF候选K、Reranker输入K和最终上下文TopN。生产口径以双路各50、融合30、默认Top 5并按多证据问题扩至Top 8为起点；仓库上下文路径40/8和Retriever默认20/5按调用场景单独说明。选型使用Recall/NDCG、claim coverage、citation entailment、幻觉率、P95和Token成本寻找质量拐点。
- 任务取消使用显式生命周期、Cancellation Token、TaskStore revision、幂等外部调用、Saga补偿、outbox和审计。取消请求不能覆盖已发生的保司事实；系统必须先核对外部结果，再停止后续、失效链接、保留只读报价或转人工，并向用户反馈停止位置、已发生动作和补偿结果。

**替代方案、风险与缓解**

- 解析备选是直接抽取纯文本，成本低但会破坏双栏、表格、脚注和引用位置；TopK备选是全局固定大K，召回高但噪声、延迟和成本失控；取消备选是直接终止进程，简单但无法确认外部工具是否已经成功。三种简化方案都不适合需要证据审计和交易副作用控制的车险场景。
- 风险包括OCR字符正确但结构错误、Contextual prefix污染原文、动态K引入旧版或重复证据、取消与外部回调竞态、补偿失败。缓解方式是解析gold与anchor recall、原文/context分离保存、版本过滤与来源配额、稳定幂等键、CAS状态迁移和 `COMPENSATION_REQUIRED` 人工接管。

**验证、面试追问与后续**

- 验证三个主问题均位于对应部分，PDF/Word回答覆盖Word页码不稳定、混合PDF、跨页表格、溯源和fail-closed；TopK回答区分生产与仓库参数；取消回答不把“停止本地调用”误写成“外部没有发生”。执行 `git diff --check` 并核对当前 `ingest.py` 仅扫描MD/JSON/JSONL、上下文检索常量为40/8、对话级cancel已存在。
- 问：OCR准确率很高为什么仍可能不能发布？答：字符正确不代表阅读顺序、条款层级和表格关系正确，责任与免责关联错误会直接改变业务结论。
- 问：取消为什么可能返回“待核对”而不是立即成功？答：外部请求可能已被保司受理，本地断开连接不能证明未发生，需要按幂等键查询并完成补偿或人工处理。
- 后续代码阶段再实现PDF/DOCX解析适配、解析质量集、动态TopK策略、TaskStore/Cancellation Token和补偿测试；本轮只形成面试文档设计。

**模型角色摘要**

- 用户延续只修改文档、由主进程执行且不使用子 Agent的约束；本次由主进程完成代码只读核对、方案完善、文档写入和一致性验证。

### 2026-08-20 - 个人长期向量记忆与 UserProfile 合成设计

**涉及文件与批准方案**

- 仅修改 `docs/interview-design-review.md`。用户批准在不改代码的前提下完善 Memory 面试口径：不需要进入数据库的长期软信息，如用户偏好、用车情况、停车环境和保障倾向，写入独立个人向量知识库；生成 UserProfile 时能够按权限检索这些长期记忆，并清楚区分 Redis、业务数据库、PII Vault、公共 RAG 和个人记忆的边界。

**最终设计决策、理由与收益**

- Memory 分为五层：`AgentGraphState` 是单次工作记忆，`SessionState/Redis` 是短期流程状态，业务数据库和 PII Vault 保存姓名、手机号、身份证号、VIN、车型、车辆类型、同意记录和 QuoteSnapshot，个人 Milvus collection `user_long_term_memory_v1` 保存授权后的软偏好，`UserProfile` 是动态合成视图而不是长期事实源。当前仓库已有基础 Memory 分层，个人长期向量记忆、主数据服务和 PII Vault 属于正式上线目标设计。
- 个人记忆写入采用 post-turn candidate extraction：只从脱敏对话和已确认非敏感字段中抽取 `budget_sensitivity/usage_scene/annual_mileage_band/parking_env/coverage_preference/communication_preference` 等 allowlist 字段，经过 PII 拦截、指令特征拦截、同意范围、置信度、去重、supersede、TTL 和幂等键后异步 upsert。`MemoryItem` 的 searchable text 由 allowlist 结构化字段重新生成，不保存 raw utterance；姓名、手机号、证件号、VIN、车牌和报价结果不得进入个人向量记忆。
- UserProfile 合成先读业务主数据，再在个人记忆库中按 `tenant_id + subject_key + status + expires_at + consent_scope` 做服务端硬过滤，随后执行结构化字段召回、BGE-M3 语义召回、RRF 融合、BGE Reranker 精排和时间/来源加权。`tenant_id/subject_key/vehicle_ref` 只来自认证网关和主数据关系，不能由 LLM、前端或 session 推断；`global` 偏好可跨车辆复用，`vehicle_bound` 用车记忆必须绑定可信车辆。默认每个画像维度 `candidate_k=20`、最终 `top_n=8`、同字段最多 2 条证据；画像字段必须携带 `confidence/source_memory_ids/source_type/last_confirmed_at/expires_at/conflict_status`。
- 该设计的收益是把“减少重复解释、个性化方案推荐”和“正式报价事实”解耦：偏好能被长期记住并语义召回，但不能绕过用户确认、主数据校验、QuoteStage、precheck 和保司报价。

**替代方案、风险与缓解**

- 备选一是把所有偏好都放 Redis。实现简单、延迟低，但 TTL 到期即丢，无法跨会话长期复用，也难以做语义召回。备选二是把偏好完全结构化进关系型数据库。审计清晰，但自然语言偏好维度会快速膨胀，难覆盖“想省心一点”“不想被频繁打扰”等弱结构表达。备选三是把全部聊天历史写入统一向量库。召回能力强但隐私、PII、prompt injection、跨租户隔离和删除一致性风险过高，因此不采用。
- 主要风险包括把 Milvus 软记忆误当权威业务事实、ANN 前未做硬过滤、PII 或注入文本进入 memory、旧偏好覆盖本轮明确修正、多车辆用户记忆串车、删除/撤回后向量仍被召回、Redis 旧缓存绕过撤回。缓解方式是由 Memory Service 管理软记忆策略和生命周期，以独立 Milvus collection 作为其长期持久化/检索后端，但禁止其参与身份、车辆、定价和核保事实裁决；所有查询先做 tenant/subject/status/TTL/consent 硬过滤；写入前使用 allowlist 与 PII/指令检测；画像合成采用“本轮已验证修正 > 业务主数据 > 当前 Session 候选 > 个人长期记忆 > Redis 旧缓存 > LLM 默认”的优先级；记忆按 `profile_scope` 区分 global 与 vehicle_bound，每次 upsert/retract/supersede 递增 `memory_profile_version/etag` 并使 Redis 画像缓存和检索缓存失效。

**验证、面试追问与后续**

- 文档验证要求：总体架构、第二部分 Memory 主问题、知识库总体介绍和安全问答均明确公共知识库与个人记忆库隔离；学习问答补充“什么时候写向量库/Redis/数据库”“什么时候取用”“UserProfile 如何检索个人记忆”“如何防止串车、注入和撤回后缓存命中”。本轮执行 `git diff --check`，并检查文档没有把个人向量记忆描述为当前仓库已实现代码。
- 问：个人向量记忆能不能直接满足正式报价字段？答：不能。它只能提供推荐语境和减少重复问题，正式报价字段必须来自本轮确认或业务主数据，必要时再次向用户确认。
- 问：为什么 hard filter 必须在 ANN 之前？答：如果先全库 ANN 再过滤，召回阶段已经可能接触其他用户向量和分数，既有隐私风险，也可能被相似偏好污染排序；服务端必须先按 tenant、subject、状态、同意和过期时间限制搜索空间。
- 后续代码阶段再实现 MemoryItem schema、个人 Milvus collection、记忆写入 worker、画像合成器、撤回/删除流水线、PII/memory poisoning 测试和 LangSmith/Promptfoo 记忆安全评测；本轮只更新面试文档设计。

**模型角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读方案设计；Review agent：独立 `gpt-5.5` 完成只读架构与安全复核；Execution agent：独立 `gpt-5.5` 仅修改 `docs/interview-design-review.md`；主线程负责吸收评审意见、核对当前代码边界并完成最终一致性验证。

### 2026-08-21 - 面试问答独立、类别二删除、生产口径一致性审计与 Agent Skills

**涉及文件与批准方案**

- 仅修改 `docs/interview-design-review.md` 和新增 `docs/car-insurance-agent-interview-qa.md`，不修改代码、测试、配置或数据。用户批准将原八部分项目问答独立成新文件，保留原有八个主题、总体介绍、类别一、主问题、回答和追问结构，删除全部“类别二：项目内容自行学习问答”，并在第八部分之后新增第九部分通用 Agent Skills 面试知识。
- 用户进一步明确：不要改变原八部分结构；新增通用知识只放 Skill 相关内容；车险项目回答按已经真实上线并成功落地的生产系统口径回答。

**最终设计决策、理由与收益**

- 新建 `docs/car-insurance-agent-interview-qa.md` 作为面试直接阅读文档，开头说明生产口径；原八部分只保留类别一问答，并保留原主问题与追问顺序。
- 原 `docs/interview-design-review.md` 改为使用规则、面试问答索引和历史评审记录，避免评审记录与面试背诵材料混在一起。
- 新增 `九、通用面试知识储备：Agent Skills`，覆盖 Skill 的定义、`SKILL.md` 与 YAML frontmatter、`scripts/`、`references/`、`assets/`、项目级/用户级/托管存放方式、发现与渐进加载、执行验证降级，以及 Skill 与 Tool、Prompt、Workflow/LangGraph、Memory 的边界。
- 收益是面试材料更聚焦：前八部分回答车险项目，新增第九部分回答通用 Agent Skills 知识；历史记录仍能证明设计演进，但不会干扰最终上线口径。

**替代方案、风险与缓解**

- 备选一是继续把问答放在评审文档内，只删除类别二。优点是文件少，但评审历史与背诵材料仍混杂，查找成本高，因此未采用。
- 备选二是把通用知识拆到多个新章节或重构每个原主题。这样更体系化，但会改变用户要求保留的八部分结构，也会提前扩展非 Skill 主题，因此未采用。
- 备选三是把类别二内容整体改名为通用知识储备。这样迁移成本低，但会把仓库核对题误当通用面试题，且与“删除类别二”的要求冲突，因此未采用。
- 主要风险是误删 Memory 设计记录、把生产口径又改回“尚未实现”、类别二残留、两文件链接断开或历史记录丢失。缓解方式是按标题边界机械迁移类别一，保留首条历史记录之后的全部内容，并在新问答中只对少数“仓库/后续实现”表述做生产口径修正。

**验证、面试追问与后续**

- 验证要求：新文件恰好包含八个原项目主题和第九个 Skills 主题；`类别二` 与 `项目内容自行学习问答` 为 0；`类别一` 仍为 8 个；Skills 章节覆盖目录、位置、调用、边界；原评审历史和 2026-08-20 Memory 设计记录保留；两文件互相链接；`git diff --check` 通过。
- 面试追问：为什么 Skill 不保存用户偏好？答：Skill 是稳定、可复用的方法包，用户偏好是动态、授权、可撤回、会过期的个人数据，应进入 Personal Vector Memory，并由 TTL、撤回、冲突和访问审计管理。
- 面试追问：Agent 如何调用 Skill？答：启动只加载 metadata，显式或语义命中后读取 `SKILL.md`，再按需读取 `references/assets` 或执行 `scripts`，完成后按 Skill 的验收规则验证，失败则降级、澄清或报告阻塞。
- 后续如果补充 Tool、MCP、Eval、Prompt、Memory 等通用知识，继续追加到第九部分之后的新独立章节，不改动原八个车险主题结构。

**模型角色摘要**

- Planning agent：`gpt-5.6-sol` 形成只读迁移与精简方案；Review agent：独立 `gpt-5.5` 复核方案边界、风险和文档结构；Execution agent：独立 `gpt-5.5` 按批准方案仅修改两份 Markdown；主线程负责吸收用户最新约束、验证结构和记录本次评审。

### 2026-08-21 - 车险 Agent 全链路学习手册与咨询前置链路 A1

**涉及文件与批准方案**

- 涉及文件：新增 `docs/car-insurance-agent-full-chain-study.md`，更新 `docs/car-insurance-agent-interview-qa.md` 和 `docs/interview-design-review.md`。不修改代码、测试、配置或数据。
- 用户批准建立独立“全链路学习手册”，用于完整记忆学习；本次只完整编写咨询链路 A1“用户 Query 到 RAG 检索入口”，后续 A2/A3、报价全链路和 RAG 知识库构建发布保持独立模块并等待用户继续补充。
- 用户同时要求：基于全链路同步修正前面的面试问答，但不破坏原八部分、第九 Skills 和类别一结构。

**最终设计决策、理由与收益**

- 学习手册采用 `0 + A/B/C/X` 模块结构，A1 严格限定为 `原始 Query -> safety_gate -> load_state -> DecisionContextAssembler -> answerability_gate -> parse_and_fill -> protocol/state resolver -> 三级意图漏斗 -> 按需 Memory/Skill 门 -> QueryRewriter -> retrieval_input_DLP -> emit RetrievalRequest -> RAG 入口`。
- A1 的输出是合法、脱敏、可审计的 `RetrievalRequest`，在调用 `agent.retriever.retrieve()` 前停止；不写 Dense/BM25 实际召回、RRF、Reranker、Evidence Verification、生成和引用结果正文。
- DecisionContextAssembler、protocol/state resolver、Memory/Skill gate 和 QueryRewriter 是现有 LangGraph 节点内部的可观测子组件，有独立 trace span、版本和 reason code，但不增加 LangGraph 业务节点数量，继续保持 18 节点口径。
- 收益是把“学习手册”和“面试速答”分开：手册承载逐节点 State、上下文、LLM 输入输出、缓存、DLP、Trace 和 handoff 契约；问答保留简明表达。咨询前置链路从“直接 RAG”升级为可审计的 `RetrievalRequest` 构造流程，减少误报价、PII 泄漏、filter 串库和错误上下文污染。

**关键修正**

- 自身 Session/Profile/摘要和主数据读取走内部服务，不用 MCP；MCP/Tool 用于保司、车型库、OCR、出单等外部能力。
- Redis 使用 cache-aside、revision/CAS、TTL jitter、singleflight、negative cache 和 `memory_profile_version/etag` 失效；Redis 故障时低风险咨询可受控回源，交易事实不可确认则 fail closed。
- 系统 Prompt 模板在发布、启动或配置中心加载，版本和 hash 进入 trace，不每请求读取 Markdown。
- `safety_gate` 在 load 前只读原始 query；`answerability_gate` 在 load 后读取只读 Session，但不修改状态、不调 LLM/RAG/Tool。
- 原始 Query 全程不覆盖；QueryRewriter 同时产出 semantic query、lexical query 和服务端可信 filters；LLM confidence 只作特征，RewriteValidator 独立校准，不能复用 intent `0.62`。
- PII/DLP 覆盖进入 intent/rewrite LLM 前、LLM 输出后、公共 RAG 前和 Trace/评测前四个边界；Memory、摘要、RAG chunk 和 Skill 均作为数据，不能提升为系统指令。

**替代方案、风险与缓解**

- 备选一：继续把全链路内容直接塞回现有问答。优点是文件少，缺点是会破坏“面试速答”密度，后续报价链路和 RAG 构建链路也会让原八部分臃肿，因此未采用。
- 备选二：把 A1/A2/A3/B/C 全部一次性补完整。优点是看起来完整，缺点是用户明确后续会继续补充，提前编造 A2/A3、报价和知识库细节会污染学习材料，因此本轮只写 A1。
- 备选三：把 DecisionContextAssembler、QueryRewriter 等全部提升为新的 LangGraph 节点。优点是拓扑更显式，缺点是会改变既有 18 节点口径，并把节点数量和内部子 span 混为一谈；本轮采用子组件可观测化。
- 主要风险包括 MCP 读自身上下文、每轮读 Markdown prompt、单轴信任、LLM 生成权威 filter、改写阈值复用 `0.62`、A1 写过界到召回或生成。缓解方式是手册定义三轴信任、DLP 四边界、RewriteValidator 和 handoff 契约，并在问答中同步短答口径。

**验证、面试追问与后续**

- 验证结果：新手册 A1 已完整覆盖各节点职责、State/参数变化、上下文、LLM 输入输出、内部服务与 Tool/MCP 边界、异常降级、Trace 和逐节点贯穿案例，终点严格为 `RetrievalRequest`；A2/A3/B/C 仅保留边界和待补充说明。问答保持 9 个主题、8 个“类别一”、0 个“类别二”，第三部分新增 QueryRewriter 主问题，第九部分仍只讲 Agent Skills；三文件互链可达、尾随空白为 0，冲突表述扫描与 `git diff --check` 通过。本轮仅修改三份 Markdown，未修改代码、测试、配置或数据。
- 面试追问：为什么要在 RAG 前新增 `RetrievalRequest`？答：它把原始 Query、意图来源、semantic/lexical query、可信 filters、rewrite 策略版本和 DLP 结果固定成可审计契约，后续 Dense/BM25/RRF/Reranker 只消费这个契约，既能复现 badcase，也能阻断 LLM 生成越权 filter。
- 面试追问：为什么 `answerability_gate` 不能放在 `load_state` 前？答：Safety 可以 pre-load，因为它只判断恶意和越权；但可答性经常依赖只读 Session，例如“刚才那个”“继续”“确认”指向哪个 pending 对象，所以必须在 load 后，同时保持无副作用。
- 后续：用户继续补充 A2 混合召回与 Evidence Verification、A3 Grounded Generation、B 报价全链路和 C 知识库构建发布时，继续追加到学习手册独立模块，并同步修正面试问答速答。

**模型角色摘要**

- Planning agent：`gpt-5.6-sol` 形成只读全链路手册与问答同步方案；Review agent：独立 `gpt-5.5` 复核方案边界、收益、替代方案和风险；Execution agent：独立 `gpt-5.5` 按批准方案仅修改三份 Markdown；主线程负责吸收用户最新约束、验证结构和记录本次评审。

### 2026-08-21 - 面试问答新增 Agent 全链路四阶段叙述模块

**涉及文件与批准方案**

- 涉及文件：更新 `docs/car-insurance-agent-interview-qa.md` 和 `docs/interview-design-review.md`。不修改代码、测试、配置、数据和 `docs/car-insurance-agent-full-chain-study.md`。
- 用户指出问答文档仍缺少一个“Agent 全链路”的新模块，需要用描述性语言把咨询请求进入 RAG 前的 1-4 部分讲清楚，适当增加细节，重点讲清怎么做。
- 用户批准在简历项目介绍之后、原八部分问答之前新增 `## Agent 全链路：咨询请求进入 RAG 前的四阶段处理`，并保持原一至九部分标题、顺序和内容不变。

**最终设计决策、理由与收益**

- 新模块只覆盖咨询前置链路，终点是生成 `RetrievalRequest` 并交给 RAG 入口；实际 Dense/BM25 召回、RRF、Reranker、证据校验、回答生成、报价链路和知识库构建发布继续由独立模块承载。
- 采用“新能源车、上海通勤、每天 40 公里、预算 5000、保障全面、先推荐不要报价”的同一个案例贯穿四阶段：`safety_gate`、`load_state + DecisionContextAssembler + answerability_gate`、`parse_and_fill + pending 协议控制 + 三级意图漏斗`、`按需 Memory/Skill + QueryRewriter + retrieval_input_DLP + RetrievalRequest`。
- 表达方式从表格和 Schema 转为面试可口述叙述，重点说明每一阶段的输入变化、决策依据、降级策略和安全边界，避免面试时看起来是在背抽象八股。
- 收益是形成“项目介绍 -> 全链路口述 -> 八大专题问答 -> Skills 通用知识”的阅读路径：项目介绍讲业务价值，全链路模块讲一次请求如何流动，八大专题再拆开回答架构、意图、RAG、安全、Eval 等追问。

**替代方案、风险与缓解**

- 备选一：只让用户阅读 `docs/car-insurance-agent-full-chain-study.md`。优点是细节完整，缺点是手册偏学习和逐节点复盘，不适合面试现场快速口述，因此未采用。
- 备选二：把四阶段内容分散到原八部分的总体介绍和主问题中。优点是不新增模块，缺点是全链路叙述被打散，用户无法形成“一条请求从入口到 RAG”的连续记忆，因此未采用。
- 备选三：把 A2/A3、报价链路和知识库构建也一起写进本模块。优点是看起来更完整，缺点是用户明确后续会继续补充，提前展开会污染当前学习边界，因此本轮只写咨询进入 RAG 前四阶段。
- 主要风险是新增模块过长导致问答文件臃肿、写过界到实际检索与生成、把自身上下文写成 MCP、把 LLM confidence 当成可信阈值、让 LLM 生成权威 filters，或破坏原八部分结构。缓解方式是用贯穿案例压缩表达，明确 handoff 终点，并在文中固定“内部服务读自身上下文、版本化 Prompt、原 Query 不覆盖、Validator 复核、semantic/lexical 分路、filters 服务端可信、DLP/Trace 边界”等生产口径。

**验证、面试追问与后续**

- 验证结果：新增模块位于简历项目介绍之后、`## 车险 Agent 项目问答（按八个方面合并）`之前；原九个主题、八个“类别一”、零个“类别二”和第九部分 Skills 保持不变。模块恰好按四阶段连续叙述，并严格停在 `RetrievalRequest` handoff，没有展开真实召回、RRF、Reranker、Evidence 或生成结果；冲突口径扫描、尾随空白检查和 `git diff --check` 均通过。
- 面试追问：为什么 `safety_gate` 在 `load_state` 前，而 `answerability_gate` 在 `load_state` 后？答：Safety 只判断恶意和越权，必须 pre-load 短路；Answerability 判断指代和可答性，需要只读 Session，但仍不产生副作用。
- 面试追问：为什么 Dense 和 BM25 需要不同 query？答：Dense 需要语义标准化与有限扩写，BM25 需要保留原词、数字、单位、条款号、险种和否定表达；两路共用服务端可信 filters。
- 后续用户补充 A2/A3、报价全链路或知识库构建发布时，继续在全链路学习手册的独立模块中展开，并按需要同步到问答文档的速答部分。

**模型角色摘要**

- Planning agent：`gpt-5.6-sol` 形成只读新增模块方案；Review agent：独立 `gpt-5.5` 复核边界、替代方案、风险和验证要求；Execution agent：独立 `gpt-5.5` 按批准方案限定修改两份 Markdown；主线程负责检查落点、结构计数、冲突口径和最终验证。

### 2026-08-21 - 咨询链路第五至第八步与证据闭环

**涉及文件与批准方案**

- 涉及文件：更新 `docs/car-insurance-agent-interview-qa.md`、`docs/car-insurance-agent-full-chain-study.md` 和 `docs/interview-design-review.md`。不修改代码、测试、配置或数据。
- 用户批准在已有咨询前四阶段基础上，继续补齐第五至第八步：RAG 检索、Verification、Prompt 拼装和输出前门禁，并要求延续上一步方式，将问答文档改为描述性八阶段模块，同时在学习手册中正式补齐 A2/A3。
- 批准方案要求保留原八个专题和第九 Skills 结构，报价链路 B 与知识库构建 C 仍保持待补充；本轮只把咨询场景从 `RetrievalRequest` handoff 扩展到 `ConsultationResult` 输出。

**最终设计决策、理由与收益**

- 问答文档将 `## Agent 全链路：咨询请求进入 RAG 前的四阶段处理` 升级为 `## Agent 全链路：咨询场景的八阶段处理`，保留前四步并追加混合检索、证据验证、Prompt 组装和输出门禁，用“新能源车上海通勤、预算 5000、三者险 300 万、A 保司限制”贯穿。
- 学习手册 A2 从占位改为完整证据闭环：`RagQueryPlan -> 子问题分解 -> Dense/BM25 -> L1/L2 与硬安全预检 -> RRF -> Reranker -> parent-child 扩展 -> 相关性 Verification -> Sufficiency Gate -> 一次受控重检 -> VerifiedEvidenceBundle`。
- 学习手册 A3 从占位改为完整生成闭环：`VerifiedEvidenceBundle -> EvidenceBudgeter -> PromptAssembler -> Grounded LLM -> OutputGate -> ConsultationResult`。
- 关键生产口径包括：`max_attempts=2` 表示首次加一次受控重检；TopK 拆为 `dense_k/bm25_k/fusion_top_k/rerank_input_k/final_top_n`；filters 分 hard 与 soft；子问题不能扩权；技术故障是 `retrieval_unavailable`，不是 `no_evidence`；Judge 不能翻转权限、版本、PII、注入等硬门禁；高风险答案进入人工审核队列。
- 收益是把咨询链路从“查一次再生成”升级成“查、验、评、再查、再验、再生成、再门禁”的可解释闭环，面试时既能讲清楚 RAG 参数，也能回答多面问题、无证据、证据不足、引用合法但主张不支持、流式输出和人审等追问。

**替代方案、风险与缓解**

- 备选一：只在问答文档追加第五至第八步，不更新学习手册。优点是改动小，缺点是手册仍停在 A2/A3 待补充，与“完整记忆学习”的目标冲突，因此未采用。
- 备选二：把 A2/A3 写成纯参数表。优点是方便查参数，缺点是面试时缺少场景和流转解释，容易被认为背配置；本轮采用“目标、流程、职责、契约、异常、Trace、案例、速答、追问”的学习模板。
- 备选三：把报价链路 B 和知识库构建 C 一起补全。优点是一次性完整，缺点是用户明确后续会单独补报价与构建链路，提前展开会污染模块边界，因此 B/C 继续保持待补充。
- 主要风险包括：把 `max_attempts=2` 写成首次加两次重试、把技术故障写成 no evidence、让 LLM 生成或放宽 hard filters、使用 parent context 却引用子 chunk、对所有线上低风险请求强制双 Judge 增加成本、默认 token 级流式导致错误主张已展示。缓解方式是在手册和问答中分别固定总尝试数、hard/soft filter、真实 span 引用、条件式 ISREL、风险分级 Judge 和默认整段门禁。

**验证、面试追问与后续**

- 验证结果：问答新增模块恰好为八阶段；原九个主题、八个“类别一”、零个“类别二”和第九 Skills 独立结构不变；A2/A3 不再含“待后续补充”，B/C 仍保留待补充；`max_attempts=2`、`retrieval_unavailable`、hard/soft filters、ISREL、parent-child、人工审核和流式输出口径一致；三文件链接与 Markdown 代码块有效；`git diff --check` 通过。
- 面试追问：为什么 degraded 要触发重检而不是直接拒答？答：degraded 表示有证据但缺覆盖，例如额度建议有了但 A 保司限制没有；一次受控重检可以改善覆盖，但必须保持 hard filters 不变，fingerprint 无变化立即停止。
- 面试追问：引用合法为什么还要 claim-level entailment？答：引用合法只证明引用来自本轮 evidence，不证明“300 万一定够用”这类主张被证据支持；claim-level entailment 才检查每个主张和证据的蕴含关系。
- 面试追问：为什么高风险不默认 token 级流式？答：引用闭包和 entailment 需要完整草稿；高风险错误主张一旦流出就无法真正撤回，所以默认整段门禁后再输出，低风险长文本才考虑段落级流式。
- 后续：用户补充报价全链路时接到 B1-B4；补充 RAG 知识库构建发布时接到 C1-C4；若后续代码实现与文档生产口径不一致，再以本记录为目标设计推进代码和测试补齐。

**模型角色摘要**

- Planning agent：`gpt-5.6-sol` 形成只读第五至第八步扩展方案；Review agent：独立 `gpt-5.5` 复核动态 K、重检边界、Verification、输出门禁、人审和文档结构；Execution agent：独立 `gpt-5.5` 按批准方案限定修改三份 Markdown；主线程负责吸收评审口径、补齐手册 A2/A3、同步问答和执行验证。

### 2026-08-22 - Agent v2 完全替换：可信调用、混合检索与 Grounded 输出闭环

**涉及文件与批准方案**

- 代码范围覆盖 `services/agent/agent_core`、`services/rag`、CLI、评测 runner、单元测试、`.env.example` 和 `README.md`。删除旧 `verification.py`、`retriever.py`、`query_plan.py`、`query_focus.py`，不保留旧 RAG 兼容层、Dense-only fallback 或旧 Session 状态投影。
- 用户批准按最新 A1/A2/A3 文档进行一次性完全替换，并指定独立 Agent 使用 `gpt-5.6-luna`。报价 reducer、五类确认协议、`quote_effect`、QuoteSnapshot 和投保链接幂等继续保留，因为它们是现行业务安全边界，不属于被替换的旧 RAG 技术方案。
- 统一主契约为 `InvocationEnvelope -> DecisionContext -> RetrievalRequest -> VerifiedEvidenceBundle -> ConsultationResult`，状态版本切换为 `agent_schema_v2`；旧会话明确失效，不做兼容迁移。

**最终设计决策、理由与收益**

- A1 只接受网关签名信封或显式 local/test adapter。租户、主体、车辆、保司和权限过滤从可信身份生成；QueryRewriter 输出 semantic/lexical 两路 query，原始问题仅保留 hash 引用，PII 和 filter 注入在进入 RAG 前阻断。
- A2 将 Milvus Dense 与版本化进程内 BM25 设为同等必需通道；有界 SubQueryPlan 最多生成 3 个同权限子查询，每个子查询并行双路召回，随后按 `chunk_id` 做多通道 RRF，并进入生产默认必需的 BGE Reranker。任一路、Reranker、BM25 语料、corpus version、manifest version 或 Milvus 硬过滤 schema 缺失时返回 `retrieval_unavailable`，不会退回旧 Dense-only/无精排路径。
- 摄取脚本升级为 v2 不可变 schema：`tenant_id/subject_id/vehicle_ref/scope/corpus_version/manifest_version/knowledge_type/business_type` 均物化为 Milvus scalar，同时写入同版本 JSONL 供 BM25 使用。schema version 参与 manifest identity，避免同一文本误复用旧 collection 名称。
- Verification 先逐条验证 knowledge type、来源路径、chunk、score、版本和 citation anchor，再在 accepted collection 层判断 required evidence groups。degraded 只允许一次保持 hard filters 不变且 fingerprint 必须前进的受控重检；无证据不重试，技术故障与无证据分开记账。
- parent-child 扩展只允许从同一 BM25 冻结语料取同权限、同 corpus、同 manifest 的父块；引用仍锚定实际命中 chunk，并携带 `source_path/chunk_id/chunk_index/exact_spans/context_refs/corpus_version/manifest_version/rank/score`。
- A3 使用严格结构化 draft、citation closure、输出 DLP、绝对承诺拦截和 claim entailment 门禁。生产未注入真实 entailment 服务时安全止损；高风险问题只有真实 HumanReview adapter 返回合法 queue id 才进入 `pending_human_review`，否则不伪造入队成功。
- Trace 升级为 invocation 级 v5，记录 route、verification、attempt、fingerprint、版本和副作用结果，证据正文、原 query、主体和租户仅记录 hash/引用。StateStore 采用 v2 schema、revision/CAS 和写前副本，避免失败 turn 污染持久状态。
- 五个业务 Tool 统一使用可信 ToolContext、tenant/subject 交叉校验和逐工具 scope（`vehicle:write/quote:write/policy:read/ocr:write/order:write`）；生产或 local 缺少上下文时一律拒绝，只有纯 payload 单测使用隔离的 test adapter。

**替代方案、风险与缓解**

- 备选一：保留旧 Retriever 作为 feature flag 回滚。优点是切换容易，缺点是会继续存在缺少 BM25、可信 filter 和统一证据契约的双实现，违反完全替换要求，因此删除旧模块并让旧 schema 启动失败。
- 备选二：先只换 Graph 节点，沿用旧 Milvus collection。优点是改动小，缺点是旧 collection 没有租户、主体、scope 和版本 scalar，无法在召回前执行硬过滤，因此同时替换 ingestion、manifest 和 BM25 语料契约。
- 备选三：ClaimEntailment 或 HumanReview 不可用时让 citation 校验结果代替。优点是回答可用率高，缺点是“引用存在”不能证明主张被证据蕴含，也会制造虚假人审成功，因此选择 fail closed。
- 主要风险是旧 Session 全部失效、独立 entailment 模型和人工审核消费闭环尚未接入，以及完全替换后测试契约已重构，当前测试数量不能与旧版机械比较。缓解方式是不可变 manifest、显式配置、启动时版本一致性校验、无回退止损，以及分别保留报价状态机和新架构回归测试。

**验证、面试追问与后续**

- `python -m compileall -q services tests` 通过；最终完整单元测试 `245/245` 通过。v2 定向覆盖可信身份、全工具 scope 授权、硬过滤、双路召回、有界子查询、RRF、版本不一致、来源合法性、集合级充分性、一次受控重检、parent context、引用闭包、claim entailment、Redis 人工审核入队、状态 schema/CAS、报价多轮和安全守卫。
- 独立 Luna 首轮复审发现的三个代码级 P0 已关闭：输入/输出 DLP 统一覆盖身份证、手机号、完整 VIN、中文车牌与带地区前缀的 ASCII 车牌；`AgentRunResult` 和 CLI trace JSON 对外保留 `no_evidence` 与 `retrieval_unavailable` 的不同 `ConsultationResult` 和不同确定性话术；生成、确定性模板和引用渲染只有一个入口且只接受权威 `VerifiedEvidenceBundle`。同时关闭最终 degraded 误入生成、Judge 异常未失败关闭、filter 注入被“车险”字样掩盖、通用业务分支携带空检索 rows，以及网关信封无时效/nonce/replay guard 等 P1/P2。
- `services/rag/ingest.py --corpus-version agent_v2` 扫描 18 份文档、生成 488 chunks，`missing_metadata=0`、`oversized=0`、`pii_warnings=0`，写出版本化 BM25 JSONL 和 `corpus-agent-v2.json`。首次集成复审发现状态未进入 Milvus 硬过滤的 P0，修正后 schema identity 升级为 v3，最终 manifest 为 `7b901e4dbfec9b8dd7cf0d7c071f0584a8494ec79c09f9d9e58ca643d89ba01e`，独立 collection 为 `insurance_knowledge_chunks_agent_v2_7b901e4dbfec`。
- 真实 Milvus 审计确认 collection 共 488 entities，其中 `effective=368`、`draft=72`、`unapproved=48`；Dense 与 BM25 后端结果在进入 RRF 前都再次执行 `status=effective` 过滤，真实检索 Top-5 未混入 draft/unapproved。缺失或未知状态统一规范为 `unapproved`，不再把“字段缺失”当作可发布。
- 真实 DeepSeek CLI 链路已验证 intent 与 grounded generation 均发生平台调用；引用校验为 `2/2`，当 claim judge 未配置时最终结果正确进入 `safe_fallback/claim_entailment_unavailable`，Trace v5 记录完整节点、两次 LLM 调用、检索和持久化结果但不记录原文。随后真实 ClaimEntailment smoke 调用 `deepseek-chat` 成功，耗时约 `1902 ms`、schema 有效；因为与生成模型同模型，独立性明确标记为 `non_independent`，只证明适配器连通，不能作为生产独立复核。
- Redis HumanReview smoke 两次重放得到相同 queue id，detail/dedupe/status TTL 均为 `86400` 秒，pending ZSET 分数与到期时间一致，载荷检查不含 query、answer、evidence text、租户或主体原值。当前哈希只能称 raw-free/pseudonymous，不能称匿名，生产还需改为服务端密钥 HMAC 并清理 ZSET 过期成员；同时仍缺 worker、受控租户隔离上下文读取、ack、重试上限、DLQ 和审计状态闭环，因此不能宣称“人工审核端到端完成”。
- 当前 Trace 已记录 `entailment_llm` 调用，但尚未持久化 judge independence，且不同 entailment 失败原因会汇总为 `claim_entailment_unavailable`；这不破坏 fail-closed 安全结果，但需要在生产观测中继续拆分“不蕴含、schema 非法、超时、服务不可用”等 reason code。
- 发布性能门禁未通过：本地真实 Dense+BM25+RRF+BGE rerank 小样本冷启动约 `32069 ms`，预热后 `p50=9206.57 ms`、`p95=14595.99 ms`，远高于 `300 ms` SLO；最后一次 warm 的 Dense 约 `124 ms`，rerank 约 `8697 ms`，瓶颈主要在 CPU reranker。生产配置值仍为 `1800 ms`，但当前检查点位于 rerank 前，尚未形成覆盖 fusion、rerank 和 parent expansion 的端到端 deadline；本地 smoke 的 `600000 ms` 只用于诊断，不能冒充生产配置或 fail-closed SLO。
- v2 质量发布门禁未通过：旧 150 条 query 与 73,200 条 qrel 均绑定旧 schema-v1 manifest，离线校验产生 `150` 个 query binding mismatch 和 `73,200` 个 qrel binding mismatch，禁止复用旧 Recall/NDCG 成绩。新语料还有 `390/488` chunks 低于 300 tokens；JSONL metadata 虽包含 `parent_chunk_ids`，但 488 条值全部为空，Milvus 也没有独立 parent scalar，因此真实 parent context 尚未验证。同时 120 条非 effective 材料被安全过滤后，新能源方案、产品 FAQ 等覆盖不足。结论是“代码替换、真实基础设施和外部适配器 smoke 已完成，但生产发布被 v2 质量评测、性能与完整 deadline、独立 judge 和人审闭环阻断”。
- 面试追问：为什么 corpus version 和 manifest version 要同时校验？答：corpus version 是业务发布别名，manifest hash 固定具体 chunk 集合；只校验别名可能在同名重建后 Dense 与 BM25 指向不同快照，同时校验才能保证可复现。
- 面试追问：为什么 no evidence 不自动重试？答：重试只解决“已有相关证据但覆盖不完整”的 degraded；完全无命中时盲目扩写更容易扩大语义和权限边界，所以直接澄清或止损。
- 面试追问：为什么不把 quote reducer 一起删除？答：完全替换的对象是旧咨询/RAG 技术方案；报价 reducer、确认协议和幂等快照是已经验证的确定性业务约束，删除会扩大副作用风险，也与新咨询契约无冲突。
- 面试追问：为什么状态过滤必须在 Milvus/BM25 后端和融合前各做一次？答：后端硬过滤负责不召回未生效材料，融合前复检负责防御错误实现或恶意 backend 返回；任何非 `effective` chunk 都不能获得 RRF 排名、进入 reranker 或生成上下文，这比生成后再删除引用更早、更可靠。
- 面试追问：真实 API 和容器都跑通了，为什么仍不允许发布？答：连通性只证明链路可运行，发布还要求效果、性能和运营闭环；当前 p95 约 14.6 秒、v2 qrel 尚未重建、产品知识有效覆盖不足、judge 同模型且人工审核只有入队没有消费闭环，所以必须继续阻断。
- 面试追问：为什么同一个 DeepSeek 模型做 generation 和 judge 不能叫独立验证？答：独立客户端只隔离了配置和超时，没有降低同模型的系统性错误相关性；它适合验证接口和严格 schema，生产应使用不同模型或供应商，并让高风险场景保留人工审核。
- 后续按发布阻断项推进：审核并发布产品/FAQ 材料，重新生成具备 parent-child 关系的 v2 corpus 与新 query/qrel；将 embedding/reranker 做启动预热、常驻服务或 GPU/ONNX 优化并重跑容量压测；配置不同模型或不同供应商的独立 judge；补齐 HumanReview worker、租户隔离读取、ack/retry/DLQ/audit。所有门禁通过后才切换流量，旧 collection 与旧 Session 只做离线留档，不重新接回运行时。

**模型角色摘要**

- 因用户明确覆盖模型选择，本次最终完全替换方案的 Planning、独立 Review 与独立 Execution 均使用 `gpt-5.6-luna`；主线程负责代码审计、补齐摄取/版本/重检/人审断点、运行完整验证并更新本记录。早期兼容版方案及其评审结论已舍弃，不作为本次实现依据。

### 2026-08-22 发布阻断整改：deadline、remote reranker、Trace v6、Claim Judge 与 HumanReview 状态机

**变更范围**

- `services/rag/hybrid.py`：补齐 Dense、BM25、RRF、rerank、parent expansion 的端到端 deadline 预算继承；新增共享 retrieval bulkhead；超时采用“废弃迟到结果 + fail closed”，不伪装 Python 线程可被安全强杀；新增 `RemoteHttpReranker` 和 `prewarm()`，远程 reranker 的 HTTPS、host allowlist、API key、timeout 与 JSON schema 失败均关闭检索链路。
- `services/agent/agent_core/grounding.py`、`integrations.py`、`agent_graph.py`、`execution_trace.py`：ClaimEntailment 增加 `verify_claims()` 结构化结果，Trace schema 升级 v6，记录 entailment 独立性和 schema/reason code；对外仍保持异常路径 fail closed。
- `services/agent/agent_core/integrations.py`：Redis HumanReview 从单纯入队扩展为 HMAC 签名的 hash-only case 状态机，支持 `pending -> leased -> approved/rejected`、`retry`、`dlq`，强制租户 hash 校验、lease owner 校验和 HMAC 轮换。
- `.env.example`、`README.md`：新增 `RAG_RETRIEVAL_BULKHEAD_WORKERS`、`RERANKER_MODE/ENDPOINT/API_KEY/ALLOWED_HOSTS/TIMEOUT`、`HUMAN_REVIEW_HMAC_KEYS/HUMAN_REVIEW_HMAC_ACTIVE_KEY_ID`，并明确 draft 不能自动转 effective、同模型 judge 只允许 smoke。
- `tests/test_v2_architecture.py`、`tests/test_external_adapters.py`：新增 deadline abandon、remote reranker allowlist、结构化 entailment、HMAC 人审状态机、跨租户拒绝、ack/retry/DLQ 回归。

**批准计划与最终设计决策**

- 批次一：把检索 deadline 从“局部检索前检查”提升为全链路预算；由于 Python/native 推理线程不能安全强杀，采用 bounded bulkhead 限制遗留计算，并在超时后废弃 future 结果、返回 `retrieval_unavailable`。
- 批次二：保留本地常驻 reranker 作为开发/离线路径，生产推荐远程 reranker；远程服务必须 HTTPS + host allowlist + API key，任何超时或 schema 异常都失败关闭，不降级为未重排答案。
- 批次三：语料与 qrel 仍坚持 manifest 绑定和人工审核边界；本轮不自动把 `draft/unapproved` 改成 `effective`，只补齐配置和门禁说明，避免用工程手段伪造业务发布。
- 批次四：Claim Judge 的接口从 bool 扩展为结构化 decision；生产必须不同模型或不同供应商，当前同模型 DeepSeek 只能在 trace 中标记 `non_independent`。
- 批次五：HumanReview 进入可审计状态机，但仍只负责队列侧闭环；若没有真实 ReviewCaseStore、审核 UI、IAM 和审核人员，不能宣称人工审核端到端完成。

**收益**

- 面试上可以清楚说明“为什么 deadline 不是 kill thread”：系统承认底层限制，用 bulkhead 和 fail closed 限制尾部风险，而不是给出不可实现的 SLA。
- Reranker 从性能瓶颈变成可替换端口：本地常驻用于验证，远程/GPU/ONNX 服务用于生产容量治理。
- Trace v6 能回答“为什么没有输出答案”：可区分检索超时、reranker 不可用、citation closure 失败、claim 不蕴含、judge 不独立和人审入队。
- HumanReview 从一次 Redis 写入升级为带 HMAC、租户隔离、lease owner 和状态流转的审核队列，降低跨租户误审、篡改和重复消费风险。

**替代方案**

- 备选一：直接把 production deadline 放宽到 15s。优点是本地 smoke 容易成功；缺点是掩盖 reranker 性能问题，不满足 300ms SLO，也会让用户等待技术债。
- 备选二：超时后跳过 reranker 使用 RRF TopK。优点是可用率高；缺点是当前系统把 reranker 作为证据质量门禁，跳过会让低相关 evidence 进入生成，因此未采用。
- 备选三：HumanReview 只保留入队，后续人工线下处理。优点是实现小；缺点是无法证明租户隔离、审核归属、重试、DLQ 和审计链路，面试和生产都站不住。

**风险、缓解与外部阻断**

- P0：生产仍缺真实独立 judge 凭据或不同供应商模型；当前 `non_independent` 只能作为 adapter 连通性验证。
- P0：HumanReview 仍缺真实 ReviewCaseStore、worker、审核 UI、IAM 和审核人员；队列状态机通过测试但不是完整业务闭环。
- P0：不能自动把 draft/unapproved 产品材料转 effective；必须由业务/法务审核后重建 manifest、collection、query/qrel。
- P1：远程 reranker endpoint、容量、GPU/ONNX 部署和 p95 需要目标环境复测；当前本地 CPU 性能报告仍阻断发布。
- P1：bulkhead 只能限制遗留线程数量，不能回收已经进入 native 推理的 CPU/GPU 时间；需要预热、进程隔离或远程服务进一步治理。
- P1：HMAC 支持轮换，但生产还要定义密钥托管、轮换窗口、旧 key 下线策略和审计留存策略。

**验证**

- `python -m compileall services tests` 通过。
- `python -m unittest tests.test_external_adapters tests.test_v2_architecture`：22/22 通过。
- `python -m unittest discover tests`：249/249 通过。
- Docker 状态复核因本轮权限申请被用户中断，未继续申请；此前代码级验证不依赖新的 Docker 写操作。

**面试追问**

- 问：为什么 retrieval timeout 后不强杀线程？答：Python 线程无法安全中断正在 native 模型推理的调用；强杀进程会破坏共享模型和请求隔离，所以采用 future abandon、bulkhead 和 fail closed。
- 问：为什么远程 reranker 失败不能回退 RRF？答：如果精排是质量门禁，失败回退等于绕过门禁；保险咨询场景宁可说明检索不可用，也不能输出未经验证的答案。
- 问：为什么 judge 同模型只能 smoke？答：同模型和同供应商错误相关性高，不能证明独立复核；它只能证明接口、schema 和 trace 打通。
- 问：HumanReview 为什么要 HMAC？答：队列里虽然只存 hash，但仍可能被篡改状态、tenant hash 或 evidence ids；HMAC 让 worker 在消费和 ack 前能发现记录被改写。
- 问：为什么不把 draft 通过规则自动升 effective？答：`effective` 是业务发布状态，不是技术质量状态；工程规则只能发现缺字段/PII/超长，不能替代保险业务和法务审核。

**模型角色摘要**

- 本段是整改过程中的阶段性记录，最终实现与验证口径以后续“发布阻断整改补充执行”为准。Planning agent 使用 `gpt-5.6-sol`；首个 `gpt-5.5` Review agent 越过只读边界，其变更未被直接采信；随后补充的独立 `gpt-5.5` Review agent 完成真实只读审计，独立 `gpt-5.5` Execution agent 再按批准计划实施，主线程负责复核、退回缺陷、补充验证和文档校正。

### 2026-08-22 发布阻断整改补充执行：P0 原子状态机与生产 reranker 门禁

**涉及文件与批准方案**

- 本次在已批准的五批发布阻断整改计划下继续执行，重点收敛 P0/P1：`services/agent/agent_core/contracts.py`、`consultation.py`、`integrations.py`、`services/rag/hybrid.py`、`.env.example`、`README.md`、`tests/test_external_adapters.py`、`tests/test_v2_architecture.py`。
- 不修改 `.env`，不输出或迁移任何密钥；不把 `draft/unapproved` 材料自动改为 `effective`；不伪造 qrel、collection 或人工审核闭环。
- 本批实际使用 `gpt-5.6-sol` Planning agent、独立只读 `gpt-5.5` Review agent 和另一名 `gpt-5.5` Execution agent；主线程未采信越权 Agent 的自报结果，而是重新检查代码、退回 P0/P1 并独立运行测试。此前用户指定的 `gpt-5.6-luna` 仍属于上一轮完全替换批次，本轮按技能强制模型角色执行。

**最终设计决策、理由与收益**

- `RetrievalRequest` 新增 invocation-scoped `deadline_at_monotonic`，`build_retrieval_request()` 在请求创建时一次性计算绝对截止时间；attempt2 通过 `replace()` 派生时继承同一截止时间，不能重新获得预算。`HybridRetriever` 的 Dense、BM25、RRF、rerank、parent expansion 都按同一 `DeadlineBudget` 检查，超时记录 abandoned late result 数量并 fail closed；bulkhead 使用 worker 与 queue 双容量许可，满载立即 `bulkhead_rejected`，不把迟到任务继续堆入无界 executor queue。
- 生产环境禁止 `RERANKER_MODE=off/none/local` 和显式注入 `None` reranker；生产必须使用 HTTPS、API key、host allowlist 的 remote reranker。远程返回 score 数量不匹配、NaN/Inf、非法 JSON、HTTP/网络/超时都视为 `RetrievalUnavailable`，不回退未精排答案。
- `DeepSeekClaimEntailment.verify_claims()` 每次调用先重置本次 decision，并只根据本次 invocation delta 判断 reason，避免 precheck 失败继承上一次成功调用。失败原因细分为 `claim_not_entailed`、`claim_entailment_timeout`、`entailment_schema_invalid`、`claim_entailment_provider_error`、`claim_entailment_precheck_failed`。
- `RedisHumanReviewQueue` 的 lease、complete、retry、DLQ、expired lease reclaim 改为 Redis Lua CAS：校验 tenant hash、当前 record HMAC、状态、lease owner、lease_until 和 attempt 后才更新；过期租约不能 complete/retry，只能被 reclaim 回 `retry`。达到 `HUMAN_REVIEW_MAX_ATTEMPTS` 时，retry 在同一 Lua CAS 内原子转入 DLQ。HMAC 保留 key id，production 缺 `HUMAN_REVIEW_HMAC_KEYS` 启动失败。
- 新增 `production_gate_status()` 明确 Redis 队列只是 hash-only queue + state machine；在 ReviewCaseStore、worker、审核 UI、IAM 和真实审核人员缺失前，生产发布门禁仍为失败。

**替代方案与取舍**

- 备选一：继续使用 Python 读-改-写完成人审流转。实现简单，但并发 lease 会出现双 worker 成功和过期租约误 ack，故改为 Lua CAS。
- 备选二：本地 CPU reranker 在 production 暂时放行。能降低部署门槛，但会复现当前 14s 级 p95 和 lazy cold start，故 production 直接 fail closed。
- 备选三：claim precheck 失败时沿用 last_invocation 做 trace。代码少，但会把上一次成功误判为本次可用，故每次 decision 都重新初始化。

**风险、缓解与外部阻断**

- 仍未关闭：独立 judge 凭据/供应商、真实 HumanReview worker/IAM/UI/ReviewCaseStore、v2 query/qrel 重建、业务/法务发布 `effective` 材料、远程 reranker 容量与 p95 复测。
- bulkhead 只能限制遗留计算数量，不能强杀已经进入 native 推理的线程；生产应继续迁移到远程/隔离式 reranker，并做 readiness/prewarm。
- Lua CAS 保护队列记录一致性，但密钥托管、轮换窗口、旧 key 下线和审计留存仍需上线方案。

**验证**

- 定向：deadline、bounded bulkhead、remote reranker、Trace v6、Claim Judge、Redis Lua CAS 与 max-attempt DLQ 共 `50/50` 通过。
- 编译：`.\.venv\Scripts\python.exe -m compileall services tests` 通过。
- 全量：`.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"`，256/256 通过。
- `git diff --check` 通过；仅有 Windows 工作区 LF/CRLF 提示，无 whitespace error。
- 真实 Redis 隔离 smoke 通过：`enqueue -> leased -> retry -> leased -> dlq`，DLQ ZSET 成员存在，detail TTL 为 300 秒；命名空间与记录自动过期，输出不含原始问题、答案、证据文本或密钥。

**面试追问**

- 问：为什么 attempt2 要继承 absolute deadline？答：重检只是同一用户请求内的受控补救，不能通过重建预算绕过 SLO；否则 degraded 问题会把一次请求膨胀成多次完整检索。
- 问：Redis Lua CAS 比事务 pipeline 好在哪里？答：状态、owner、attempt、HMAC 校验和更新在 Redis 单条脚本内完成，没有客户端读写窗口；并发 worker 只能有一个拿到租约。
- 问：为什么过期 lease 不能 complete/retry？答：过期后 worker 不再拥有该 case，继续 ack 会覆盖后续 worker 或运营处置；只能由 reclaim 逻辑按审计规则把它放回 retry。
- 问：为什么 `.env.example` 生产默认改 remote？答：配置样例应该表达生产安全默认；本地诊断仍可在 `AGENT_RUNTIME_MODE=local/test` 下显式设置 local。

**模型角色摘要**

- Planning agent：`gpt-5.6-sol` 完成只读五批整改计划并获用户明确批准；Review agent：补救性的独立 `gpt-5.5` 完成只读代码审计并指出 absolute deadline、Lua CAS、reranker、Trace 与 Judge 风险；Execution agent：另一名独立 `gpt-5.5` 完成主体实现。主线程复核后补齐真正有界的 bulkhead queue、冒号 reason 的 Trace sanitize、max-attempt 原子 DLQ，运行全量与真实 Redis 验证，并修正越权 Agent 写入的错误流程记录。

### 2026-08-23 发布门禁补齐与最终复测：来源闭包、容量证据和外部适配器

**补齐内容**

- `services/rag/benchmark.py` 不再只输出串行 warm P95。固定回放按并发 `1/4/8` 分档，逐档记录 P50/P95/P99、QPS、错误率、超时率和失败原因；发布模式还要求明确硬件标签、`AGENT_RUNTIME_MODE=production`、remote reranker 与 endpoint host，缺少容量证据时即使单次延迟达标也不放行。
- `services/rag/ingest.py` 的真实 `--write` 强制同时提供 `--source-manifest` 与 `--corpus-manifest-output`，不允许生产 collection 绑定 `source_manifest_sha256=none`。来源校验除文件存在、SHA-256、HTTPS、状态和必填字段外，还验证每个 effective chunk 的 `source_id` 存在于 manifest，且 chunk 的真实 `source_path` 与 manifest 的 `local_path` 一致。
- 该门禁只验证来源身份和发布证据，不会把 `draft/unapproved` 自动改成 `effective`。产品/FAQ 的业务及法务审批、新 v2 query/qrel 标注和 parent-child 语料生成仍是外部工作，未用代码伪造完成状态。

**最终验证结果**

- 定向回归覆盖 deadline、bounded bulkhead、remote reranker、Trace v6、结构化 Claim Judge、Redis Lua CAS/max-attempt DLQ、来源闭包和性能报告，共 `60/60` 通过。
- `\.venv\Scripts\python.exe -m compileall services tests` 通过；全量 `unittest discover` 为 `260/260` 通过。
- 真实 Redis 隔离复测通过 `enqueue -> leased -> retry -> leased -> dlq`，DLQ 成员和 300 秒 TTL 正确，队列载荷不含原始问题、答案、证据正文或密钥。
- 外部适配器 smoke 通过：DeepSeek `deepseek-chat` 返回结构合法的 ClaimEntailment 结果，实测约 `1901.933 ms`；因与主模型相同，Trace 正确标记 `non_independent`，该结果只证明真实 API 与 schema 链路可用，不构成独立 Judge 放行证据。Redis smoke 的 detail/dedupe/pending TTL、幂等和 raw-free 校验同时通过。
- `git diff --check` 无 whitespace error；Windows 工作区仅有 LF/CRLF 提示。
- Docker Compose 使用 `.env.infrastructure` 复核通过：Redis 与 etcd 为 healthy，Milvus、MinIO、OpenTelemetry Collector、Prometheus、Grafana 和 Attu 均处于运行状态。

**最终发布判定**

- 五批代码整改与本地/外部适配器验证已执行完成，但生产发布仍为 **blocked**：缺少独立 Judge、真实 HumanReview worker/IAM/UI/ReviewCaseStore、业务/法务批准的 effective 产品材料、新 v2 query/qrel、具备真实 parent-child 的 corpus，以及目标远程 reranker 硬件上的并发 1/4/8 容量报告。
- 后续取得上述外部输入后，应按新 benchmark 执行 `--release-gate`；只有所有并发档 P95 不高于 300ms、错误率和超时率满足门槛，且质量评测与人工审核 UAT 同时通过，才允许切换生产流量。

**面试追问补充**

- 问：为什么单并发 P95 达标仍不能上线？答：单并发无法暴露队列等待、bulkhead 拒绝和远程 reranker 饱和；发布证据必须把并发、吞吐、错误率、超时率和硬件规格绑定在同一份报告中。
- 问：为什么 source manifest 存在还要校验 chunk 路径？答：仅验证 manifest 自身只能证明清单中的文件没被篡改，不能证明线上 chunk 确实来自该文件；`source_id + source_path + file SHA-256 + chunk manifest SHA-256` 才形成从答案引用到原始材料的闭包。

### 2026-09-19 - 意图识别三层漏斗、TaskPlan 与受控执行协议

**涉及文件与批准方案**

- 修改 `docs/car-insurance-agent-interview-qa.md`、`docs/car-insurance-agent-full-chain-study.md` 和本评审记录；本轮只完善面试与学习文档，不修改代码、配置、测试或数据。
- 用户批准将生产口径统一为：`协议控制解析 -> L1 高精度稳定规则 -> L2 上下文+轻量语义路由 -> L3 LLM TaskPlanner -> 三阶段 PlanValidator -> ValidatedExecutionPlan -> 固定 LangGraph 节点/受控子图执行`。
- 保持问答原九个主题、八个“类别一”、零个“类别二”、第九 Skills 独立，以及咨询八阶段结构；学习手册继续保持 A/B/C/X 模块边界，报价 B 与知识库构建 C 不在本次提前填充。

**最终设计决策**

- 协议控制先于三层漏斗，`confirm/deny/cancel/correction` 必须绑定 pending kind、digest、QuoteStage 和 state revision；无 pending 的“确认”不猜测。
- L1 只承接长期稳定、高频、低歧义、边界清晰的意图。规则准入分 R0～R3 风险 slice 计算 precision 的 95% Wilson lower bound；初始阈值、最小样本、规则版本和 drift 状态进入发布清单。复杂否定、规则冲突、样本不足、多目标、上下文依赖和漂移告警向 L2 fall-through。R2/R3 达标也只能到确认或 precheck。
- L2 由 `ContextFeatureGate -> 按需 TaskContinuityRouter -> 共享轻量 Encoder 分类头/Embedding 原型 -> 校准融合/冲突检测 -> State Guard` 组成，不是四选一，也不是黑箱平均。TCR 负责 continuation/switch/resume/correction，分类头负责白名单业务意图，原型库负责同义表达和 OOD，State Guard 每次必跑并拥有 veto；Embedding 不能判断授权、确认或交易状态。
- L2 采用按风险校准的 `C2 + Top1/Top2 margin + OOD + 独立信号一致性`。两个强信号都不低于 0.80 但主意图不同，直接进入 L3，不用平均分掩盖冲突。组件单点故障按风险提高门槛，高风险在 State Guard 不可用时 fail closed。
- L3 处理复杂、多目标、OOD、跨已授权业务能力和外部数据依赖，输出受限 `TaskPlan`，不直接调用工具。服务端 `C3` 取目标理解、步骤一致性、能力匹配、参数 provenance 和关键步骤校准分的最小值；Schema、DAG、能力 allowlist、scope 不扩大、确认、预算和 deadline 是不可被高分覆盖的 hard gate。
- L3 的业务 TaskPlan 拆分与 A2 `SubQueryDecomposer` 严格分开：前者描述业务目标、依赖和副作用，后者只拆证据检索问题，不产生副作用、不扩权。
- `TaskPlan` 从 `DRAFT` 开始，第一阶段 PlanValidator 在 Tool 前校验并用 Capability Registry 编译为 `ValidatedExecutionPlan`；第二阶段在 step ready 时复核依赖、权限、revision、上游结果和预算；第三阶段紧邻副作用 Tool Gateway 再校验确认 digest、参数 provenance、资源归属、幂等键和 Step Ledger。LLM 不能动态生成图拓扑，能力只映射到固定节点或受控子图，18 个顶层业务节点数量不变。
- Executor 采用 DAG ready-set：互不依赖的授权只读步骤可并行，同资源写入和所有副作用串行。确认绑定 plan/version/step/effect/critical-arguments digest/revision/subject/expiry；只读允许 deadline 内有界重试，副作用使用稳定幂等键，超时未知进入 `UNKNOWN_OUTCOME/RECOVERY_REQUIRED`。外部成功而本地 CAS 失败由 outbox/reconciliation 补写，不能重放外部动作；取消、补偿、恢复、过期和局部 replan 都有明确边界。

**理由与收益**

- 稳定高频请求由规则和小模型消化，复杂请求才使用大模型，降低平均延迟、token 和供应商成本；同时把风险成本纳入目标，避免以“L1 命中率高”为由牺牲报价和授权安全。
- TCR、分类头、Embedding 原型和 State Guard 职责可解释、可消融、可独立回滚；置信度来自校准数据而不是模型自报或 cosine。
- 模型从“选择一个 Tool”升级为“表达复杂目标和依赖”，但实际能力、参数、确认和执行仍由服务端决定；既覆盖复合业务，又不扩大 excessive agency。
- 三阶段复核防止长任务中的 TOCTOU：计划生成正确，不代表 step ready 或副作用发生前的状态仍然有效。

**替代方案与取舍**

- 备选一：所有输入直接使用大模型意图识别或 ReAct。覆盖长尾较快，但平均成本高、延迟和波动大，且模型容易把理解置信度误当执行授权；不采用为主链路。
- 备选二：只用规则加确定性状态守卫。安全、便宜、可解释，但口语同义表达、任务切换、OOD 和复合依赖覆盖不足，规则会持续膨胀；保留为 L1/硬守卫，不作为完整架构。
- 备选三：L2 所有组件全量运行后简单平均。实现容易，但 cosine、分类概率和任务连续性概率语义不同，强信号冲突会被平均隐藏；改用门控、单独校准、缺失 mask stacker 和显式冲突升级。
- 备选四：L3 一轮只返回 single-tool proposal。副作用面较小，但无法表达“先查保单、再比较、用户确认后报价、成功后再次确认并建链接”的依赖和暂停点；改为受限 TaskPlan 加服务端编译执行。

**风险与缓解**

- 规则膨胀与漂移：规则有 owner/version、分风险 Wilson 门槛、最小样本、shadow 和淘汰机制。
- 轻量模型分数失真：分类、原型和 TCR 独立做 calibration，监控 ECE/Brier、margin、OOD 和风险混淆矩阵，不共享一个全局阈值。
- 上下文污染：只读取结构化 Session、pending、槽位、ToolResult 引用和 revision；当前轮明确纠正优先，摘要/Memory 不作为交易事实。
- 计划越权或爆炸：Capability allowlist、参数 provenance、DAG/步骤/深度/工具/token/deadline 上限和三阶段 validator；高 stakes 转人工。
- 重复副作用：Step Ledger、稳定幂等键、CAS、outbox、reconciliation 和 unknown-outcome 对账；禁止盲目重试。
- 取消与局部重规划失控：每步前检查 cancel token；只读、同权限、同目标范围内允许局部 replan，新增或改变 R2/R3、主体、方案、授权目的必须回用户。

**验证与评测设计**

- 文档结构检查：保持九个主题、八个“类别一”、零个“类别二”、咨询八阶段和第九 Skills 独立；三份 Markdown 的链接、标题和代码块保持有效。
- 意图评测按 R0～R3、意图、continuation/switch/correction/OOD 输出混淆矩阵；分别报告 Wilson lower bound、precision/recall、quote 假阳性、任务延续/切换准确率、澄清率和未授权副作用。
- 对 TCR、分类头、Embedding 原型和 State Guard 做 component ablation 与 shadow；阈值绑定 `policy_version + dataset_hash`，比较 P95、token、工具成本和每个成功任务的风险加权成本。
- TaskPlan 使用 golden/negative 覆盖正确依赖与确认、循环 DAG、扩权、伪造参数、跳过确认、未知工具和超预算；Executor 覆盖正常、超时、取消、revision 冲突、相同幂等键恢复、外部成功本地保存失败及 outbox 对账。
- A2/A3 回归必须证明 TaskPlan 业务拆分不改变 hard filters、不扩大检索权限、不绕过 Evidence Verification 和输出门禁。本轮仅完成文档修改和静态 Markdown/diff 检查，不把代码、配置或测试描述为本次已经实现或运行。

**面试追问**

- 问：为什么 L1 用 Wilson lower bound，而不是规则历史 precision 点估计？答：点估计在样本少时会过度乐观；下界把样本量和不确定性纳入准入，高风险 slice 还要求更大的有效样本。
- 问：L2 什么时候只运行 TCR，什么时候分类头和原型都跑？答：唯一对象的低风险延续或明确槽位纠正可由高 margin TCR 提前退出；无活动任务运行分类头+原型；切换、多目标、OOD、冲突和 R2/R3 候选运行全部语义信号，State Guard 始终执行。
- 问：为什么模型给出高置信 TaskPlan 仍不能执行？答：模型只理解目标，不掌握最终授权、参数权威来源、实时 revision 和历史副作用；只有服务端 C3、hard gates、三阶段验证与 Tool Gateway 全部通过，具体 step 才能进入 ready-set。
- 问：外部报价成功但本地保存失败，为什么不能重试报价？答：外部副作用可能已发生，再调用会产生重复报价；系统用同幂等键、Step Ledger、outbox 和 reconciliation 查询并补写本地快照。
- 问：TaskPlanner 的分解与 RAG 子问题分解有什么区别？答：TaskPlan 管业务目标、依赖、确认和副作用；SubQueryDecomposer 只增加证据覆盖，不调用交易工具、不扩权。

**后续事项**

- 后续代码阶段再把规则注册表、ContextFeatureGate、TCR、校准器、原型库、PlanValidator、Capability Registry、Step Ledger 与恢复 worker 按本文契约实现，并补充版本迁移、灰度和回滚演练；需重新走代码变更审批，不能以本文生产回答替代仓库验收。
- 阈值上线前使用真实脱敏分布重估，特别关注 R2/R3 假阳性、中文口语短句、跨端并发和状态漂移；样本不足的规则只能 shadow。

**模型角色摘要**

- Planning agent：`gpt-5.6-sol` 只读梳理三层置信度、L2 组件门控与 TaskPlan 执行方案，并经用户明确批准；Review agent：独立 `gpt-5.5` 只读评审，补充 Wilson 风险 slice、强信号冲突、组件消融、golden/negative、幂等恢复及 A2/A3 回归；Execution agent：另一名 `gpt-5.5` 仅修改上述三份 Markdown。主线程负责检查执行结果和完成最终静态验证。

### 2026-09-19 - 全链路学习手册报价 B 章、契约注册表与面试口径收口

**涉及文件与批准方案**

- 修改范围仅限 `docs/car-insurance-agent-full-chain-study.md`、`docs/car-insurance-agent-interview-qa.md` 和 `docs/interview-design-review.md`；本次不修改代码、配置、测试、数据或基础设施。
- 用户批准把学习手册升级为生产架构口径：入口链路前置为 `Client -> API Gateway/WAF -> 认证、tenant/subject、限流、签名 -> 可信 InvocationEnvelope -> 车险领域编排器 -> 纯 safety_gate`；中心调度统一为 `Capability Registry -> 固定节点/受控子图`。
- 用户批准补全 B1-B4：B1 入口确认、车辆选择/绑定和资料收集；B2 敏感确认、Precheck、确定性 `QuoteCommand` 和正式报价；B3 不可变 `QuoteSnapshot`、确定性 `QuoteView`、调保重报价和恢复对账；B4 基于当前成功快照的最终方案确认与投保链接。
- 用户批准同步 QA 文档：保留 9 个主题、8 个“类别一”、0 个“类别二”、第九 Skills 和咨询 8 阶段，只更新受入口鉴权、RAG、上下文审查、报价命令、快照/链接、恢复对账影响的口径。

**独立评审结论与采纳调整**

- 评审认可将 `session_id` 从身份语义中剥离，改为仅表示会话相关性；身份、授权和资源归属只采信 gateway claims、`tenant_id/subject_id`、主数据、绑定关系和 Tool Gateway 资源校验。
- 评审要求 `ContextAssembler` 不只“加载上下文”，还必须对已加载主数据、摘要、Memory、历史 ToolResult 和 OCR 候选做第二次 PII、注入和信任级审查；已采纳进学习手册和 QA。
- 评审要求 B4 使用的 `FinalPlanConfirmation`、`FinalQuoteDigest`、`CreateOrderLinkCommand`、`OrderLinkResult/OrderLinkSnapshot` 纳入 0.5 registry，避免 B4 命令游离在契约体系之外；已采纳。
- 评审要求 RAG 全局只保留一套主链路基线：Dense Top50 + BM25 Top50、chunk 去重和低成本硬预检、RRF(k=60) Top30、reranker、Top5、parent-child 回填、Verification/Sufficiency、3~5 条最终证据；阈值按 reranker/corpus/query type/relevance profile 分层标定，不使用全局相似度阈值；已采纳。
- 评审要求 `QuoteStage` 与外部操作结果态严格分离，且车辆绑定只作为 `COLLECTING_VEHICLE` 子态；已在 registry 和 B1-B4 中收口。

**架构决策和收益**

- 可信入口信封把认证、租户、主体、签名、nonce、过期和目的前置到 Agent 之外，减少模型、前端自由参数和会话 ID 对身份授权的污染。
- A1 路由不是“报价/非报价”二分，而是知识咨询、具体保单只读、OCR/绑定/链接受控子图、报价/重报价 reducer、clarify/refusal/out_of_scope 终止和复杂 TaskPlan；这样既避免咨询误升级，又能表达复合任务。
- B1-B4 将报价事实闭环拆成“入口确认 -> 字段确认 -> 服务端命令 -> 工具结果校验 -> 不可变快照 -> 确定性展示 -> 最终确认 -> 链接命令”，把 LLM 理解和外部副作用彻底隔离。
- `QuoteSnapshot` 与 `QuoteView` 分离后，价格、税费、保障和核保结果由快照决定，卡片/PDF 由确定性 renderer 决定，LLM 只解释事实，降低交易展示错写风险。
- Step Ledger、稳定幂等键、CAS、Outbox 和 Reconciliation 使“外部成功本地失败”“未知超时”“重复点击”可恢复、可审计，避免靠盲目重试扩大副作用。

**替代方案与拒绝理由**

- 自治多 Agent：让“保险主 Agent”动态选择“车险子 Agent”或工具子代理，看似灵活，但会弱化统一状态机、确认摘要、资源授权和恢复对账；拒绝，改用 Capability Registry 固定映射到节点或受控子图。
- LLM 直接构造请求、报价和渲染：让模型生成 `riskList`、保司字段、金额、卡片或 PDF 可以减少代码量，但会造成枚举混用、金额幻觉、展示不可复现和审计困难；拒绝，改用服务端规则、adapter 映射、快照和确定性 renderer。
- 副作用固定盲重试：超时后一律重试两次实现简单，但报价和链接创建可能已经在保司侧成功，重放会生成重复报价或订单草稿；拒绝，改用稳定幂等键、同键查询、Step Ledger、Outbox 和对账。
- 单一全局 RAG 阈值：用一个相似度阈值控制所有 no-answer 实现直观，但不同 reranker、语料版本、query type 和证据 profile 分布不同；拒绝，改为分层标定与 Sufficiency Gate。

**风险与缓解**

- 风险：入口 claims 与内部主数据不一致。缓解：主数据/绑定关系复核、Tool Gateway 资源级授权和 reason code 区分 `auth.*` 与 `field.*`。
- 风险：Memory、摘要或 OCR 候选污染交易事实。缓解：ContextAssembler 二次审查、字段 provenance、候选状态、敏感摘要确认和 UserProfile 非硬事实规则。
- 风险：计划或报价状态膨胀。缓解：统一 `QuoteStage` 列表、外部操作态独立、车辆绑定子态化和 reducer 单一入口。
- 风险：重报价失败后旧快照被误用于下单。缓解：current snapshot、pending patch、final digest、expiry、state revision 和链接资格联合校验。
- 风险：文档口径领先代码实现。缓解：本记录明确本次仅文档修改；后续代码实现需重新走审批、评审、执行和验证流程。

**仅文档验证**

- 本轮验证只包括 Markdown 结构、文本扫描、契约/状态一致性、QA 计数和 `git diff` 检查；未运行应用代码、单元测试、集成测试或真实外部依赖。
- 需要检查的文档不变量：B1-B4 无占位补充语；C1-C4 保留待补边界；QA 仍为 9 个主题、8 个“类别一”、0 个“类别二”，第九 Skills 存在，咨询链路 8 阶段存在；禁止出现自治保险主 Agent、`session_id` 当身份、报价/非报价二分、全局相似度阈值、盲重试、LLM 生成报价价格/图片、UserProfile 作硬事实、用户记忆写公共 RAG 等错误口径。
- 主进程验收结果：B1/B2/B3/B4 各有 16 个模板段；QA 实测为 9 个主题、8 个“类别一”、0 个“类别二”、1 个独立 Skills 部分和 8 个咨询阶段；B 章没有待补占位，C1-C4 仍保持待补；三份 Markdown 的围栏、JSON 示例和相对链接检查通过。
- 主进程额外收口了三处容易误读的表述：咨询 `RetrievalRequest.business_type` 改为 `consultation`；会话中的 `vehicle_ref` 必须是已绑定且经资源服务重新鉴权的引用；链接仅在 adapter 明确证明外部未产生副作用时允许受控重试，未知结果始终查询/对账而不重放。

**可用于面试的主问题与追问**

- 主问题：用户从咨询转正式报价时，怎样避免误触发报价和过早采集 PII？追问：为什么入口确认和敏感字段确认不能合并？
- 主问题：为什么 `QuoteCommand`、`riskList` 和 final quote digest 必须由服务端确定性生成？追问：新增保司时如何扩展 adapter 而不改上层状态机？
- 主问题：外部报价成功但本地 CAS 失败，为什么不能重新提交报价？追问：Step Ledger、Outbox 和 Reconciliation 分别解决什么？
- 主问题：为什么投保链接不能只传 `quote_id`？追问：旧 Snapshot、旧 confirmation 和旧链接分别在什么条件下失效？
- 主问题：RAG 主链路为什么采用 Dense Top50 + BM25 Top50、RRF(k=60) Top30、reranker Top5，而不是全局相似度阈值？追问：no_evidence 与 retrieval_unavailable 如何区分？

**角色/模型摘要**

- Planning agent：`gpt-5.6-sol`，负责只读规划全链路文档改造方案。
- Review agent：`gpt-5.5`，负责只读独立评审，补充 B4 registry、RAG 单一基线、状态/外部操作态分离和恢复对账约束。
- Execution agent：`gpt-5.5`，负责在批准后仅修改三份 Markdown 文档。
- 主进程验收：检查 diff 范围、Markdown 文本不变量、QA 计数、错误口径扫描和 `git diff --check`。
