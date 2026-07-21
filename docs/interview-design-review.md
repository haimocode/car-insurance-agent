# Agent 面试设计评审记录

本文档用于记录 `car-insurance-agent` 项目的业务设计、架构决策、方案评审、验证结果，以及面试官可能追问的问题。文档只保留与项目业务能力、Agent 架构和工程实现直接相关的内容。

## 使用规则

每次进行业务方案设计、架构优化、功能开发、问题修复或代码改动时，都可以新增一条记录。记录要简洁，但必须能支撑面试时解释“为什么这么设计、有什么收益、和其他方案相比如何取舍”。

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
  - 答：先抽槽并查看状态。如果车辆未绑定且车牌/VIN 不完整，就进入绑车或澄清；如果车辆和投保资料完整，且用户表达价格、续保、方案诉求，就进入报价。
- 问：发送下单链接为什么是独立意图？
  - 答：它是报价成功后的业务动作，有明确前置条件。单独建意图可以清晰校验 `quote_id`、报价状态和承保公司。
- 问：置信度如何定义？
  - 答：不是单纯模型概率，而是规则命中强度、LLM 置信度、状态一致性、槽位完整性的综合结果。

**面试官可能追问**
- 问：如何评估意图识别效果？
  - 答：建设标注样本集，覆盖明确意图、模糊追问、补槽回复、中英文混合、多意图、无关输入等；指标包括准确率、澄清率、错误工具调用率和多轮完成率。
- 问：如果意图识别错了怎么恢复？
  - 答：低置信时先澄清；工具调用前做业务校验；保留可解释 trace；允许用户自然纠正，例如“不是查保单，我是要报价”。
- 问：它和 ReAct 怎么结合？
  - 答：意图识别是 ReAct 的第一步观察到节点映射，后续由 ReAct 判断补槽还是调用工具，并把 Thought、Action、Observation 记录下来便于调试和面试解释。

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
  - 答：Markdown 支撑问答和解释，JSON 支撑确定性方案生成，减少 LLM 从长文里猜方案。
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
  - 答：这样可以让本地工具、MCP 工具和知识库字段使用同一种契约，后续替换真实保司接口时不需要重写对话层。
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
  - 回答：当前架构只在 `plan_advice` 和规则解释阶段调用 retriever，把 top evidence 交给 grounded answer；绑车、补槽、precheck 和 submit 不依赖 RAG。召回到的规则可触发解释或确定性约束判断，但真正报价仍由 reducer、`validate_quote_request` 和工具层推进；检索失败时安全降级，报价失败则走一次重试和人工承接，两条失败链路要分开。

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
  - 回答：citation faithfulness 检查引用 ID 是否属于实际 evidence 且能支持对应 claim；groundedness 按回答原子主张计算被证据支持的比例，并单列矛盾和无证据主张；能源类型按标注集计算 precision/recall/F1。严格安全场景不应把未校验 token 直接流给用户：可在服务端完成结构化生成与全量校验后再分块发送，或只流式输出低风险草稿，把险种、额度、承诺和 citation 保留到最终校验通过后发布。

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
