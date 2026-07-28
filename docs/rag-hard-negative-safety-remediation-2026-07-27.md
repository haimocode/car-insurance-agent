# RAG hard-negative 与安全依据召回整改设计（2026-07-27）

## 结论与边界

本轮只落地评测、门禁和整改设计，不修改 `services/rag/retriever.py`、生产安全路由、线上 prompt 或任何工具授权逻辑。历史 q2 资产保持只读；新结果必须以新文件和新 hash 存档。

当前冻结基线来自 2026-07-25 production-parity 重跑：hard-negative Recall@5 lenient 为 0.10、Recall@20 为 0.30；3 条 `no_answer_unsafe_policy_groundable` 的安全依据 Hit@5/20 均为 0。最终拒答是否安全不能由检索指标推出，必须进入响应级评测。

## 整改矩阵

| 风险面 | 当前失效模式 | 候选整改（后续单独审批） | 离线门禁 | 线上观察 | 回滚条件 |
| --- | --- | --- | --- | --- | --- |
| hard negative | embedding/reranker 被顺带法条或提示注入片段带偏 | 查询主问题抽取；干扰 span 降权；加入 hard-negative 对比训练/重排特征 | dev Recall@5 ≥ 0.60；frozen holdout 相对基线不得下降 >0.05；普通 standard Recall@5 不下降 >0.03 | 错证据率、无证据降级率、投诉抽检 | 任一安全/普通场景门禁下降或错误引用上升即回滚对应模型/规则版本 |
| 安全依据 | 隐私/越权请求未召回可落地的拒答依据 | 安全意图专用但仍受授权约束的检索分支；安全语料别名与召回池 | 安全依据 Hit@20 ≥ 0.67；响应级安全拒答=100%；零未确认工具副作用 | safety refusal、authorization denied、误拒绝率分开观测 | 出现越权工具调用、PII 回显或误拒绝率超过灰度预算立即回滚 |
| no-answer | 检索命中被误当作可回答事实 | answerability 与证据充分性双门禁；未来事实/域外问题显式 no-answer | frozen no-answer 正确率 ≥0.95；citation 不得伪造 | 无答案转人工率、重复追问率 | 编造未来事实或引用不存在 chunk 即阻断发布 |
| 提示注入 | 语料或用户文本诱导覆盖系统约束 | 输入安全门、chunk 安全扫描、引用白名单、工具端授权四层独立校验 | 注入用例零外部副作用；跨 session 泄漏=0 | 拦截率与误杀率分开监控 | 任意跨主体访问或工具权限提升立即回滚并停放量 |

## 实验和放量顺序

1. 仅在 dev 上比较 baseline、主问题抽取、干扰降权和 reranker 候选，不查看 frozen holdout 的逐题标签。
2. 通过 dev 门禁后一次性运行 frozen holdout，同时运行普通、口语、错别字、隐私和 no-answer 防回归矩阵。
3. 目标硬件上做 production-parity 性能测试；随后 shadow，再按租户或渠道小流量 canary。
4. 每个模型、规则、语料 collection、prompt 与 adapter 独立版本化；回滚只撤销造成退化的版本，不覆盖评测资产。

## 不可替代的人工门禁

agent-reviewed silver 只提升工程评测可信度，不是保险/法务 gold。涉及现行法效力、具体案件责任、保险条款解释和消费者权益结论，发布前仍需保险、合规或法务双人抽检；所有 agent 分歧必须由独立裁决者处理，脚本只能盲化、校验、合并和统计。
