---
title: 报价失败码与流程恢复规则
knowledge_type: quote_rule
business_type: quote
carrier: common
field_name: quote_flow
source: constructed demo failure taxonomy
version: 0.1.0
status: draft
sensitivity: redacted
effective_from: 2026-07-12
---

# 报价失败码与流程恢复规则

本文档用于 Agent 在报价失败、报价过期、搭售不可用、下单链路未满足前置条件时恢复对话。真实保司错误码接入后，应映射到本文的归一化失败码。

## 状态机

| 状态 | 含义 | 下一步 |
| --- | --- | --- |
| `quote_not_started` | 尚未报价 | 补齐车辆、关系人、险种方案。 |
| `quote_ready` | 报价参数已齐 | 调用报价工具。 |
| `quote_success` | 主报价成功 | 保存 `quote_no`、保费、有效期，允许创建下单链接。 |
| `quote_partial_success` | 主报价成功但搭售/附加服务不可用 | 展示主报价，同时解释不可用项。 |
| `quote_need_user_input` | 缺字段或需用户确认 | 只追问缺失字段。 |
| `quote_need_rebuild_plan` | 险种或搭售方案冲突 | 推荐可用方案。 |
| `quote_need_change_carrier` | 保司不支持 | 推荐换保司。 |
| `quote_retryable_failed` | 可重试系统异常 | 自动重试一次。 |
| `quote_failed_final` | 不可恢复失败 | 解释原因，转人工或结束。 |

## 工具层报价前置校验

报价方案写入或调用保司接口前，quote 工具必须执行确定性 precheck：

- 险种：校验 `riskList`、险种编码和附加险依赖；未知险种转人工确认。
- 保额：交强险不得接收用户自定义保额；三者险仅允许配置档位，不支持的档位先让用户确认修正。
- 车船税：只读取保司或税务规则返回，禁止用用户输入金额覆盖。
- 证件：校验关系人姓名、证件号完整性和格式；敏感字段确认前不得调用报价。
- OCR：车辆字段低于 `0.90`、证件字段低于 `0.95` 必须二次确认；姓名和证件号即使高置信也需要确认。

precheck 分支统一为：`need_user_input` 追问缺失字段、`need_user_confirm` 二次确认、`auto_repairable` 建议修正方案、`retryable_failed` 最多重试一次、`manual_fallback` 转人工、`guide_to_order` 报价成功后进入投保引导。
| `quote_expired` | 报价过期 | 重新报价。 |

## 失败码映射

| 归一化失败码 | 状态 | 用户话术方向 |
| --- | --- | --- |
| `QUOTE_MISSING_VEHICLE_ID` | `quote_need_user_input` | “还需要车牌号或车架号，我才能继续报价。” |
| `QUOTE_MISSING_MODEL` | `quote_need_user_input` | “车型信息不完整，我先帮你匹配车型，匹配不到再让你确认。” |
| `QUOTE_MISSING_OWNER` | `quote_need_user_input` | “需要确认车主、投保人、被保人是否一致。” |
| `QUOTE_UNSUPPORTED_AREA` | `quote_need_change_carrier` | “这家保司暂不支持该地区，可以换一家试试。” |
| `QUOTE_UNSUPPORTED_VEHICLE` | `quote_need_change_carrier` | “当前车辆条件这家保司不支持，建议换保司或人工处理。” |
| `QUOTE_RISK_CONFLICT` | `quote_need_rebuild_plan` | “当前险种组合有冲突，我给你改成可报价方案。” |
| `QUOTE_AMOUNT_INVALID` | `quote_need_rebuild_plan` | “这个保额档位不支持，我推荐使用最近的可选档位。” |
| `QUOTE_EFFECTIVE_TIME_INVALID` | `quote_need_user_input` | “起保日期不在可选范围内，需要重新选择。” |
| `QUOTE_EXT_SALE_INVALID` | `quote_need_rebuild_plan` 或 `quote_partial_success` | 报价前校验失败时降级重建方案；主报价已成功时解释为搭售不可用。 |
| `QUOTE_DUPLICATED` | `quote_ready` 或 `quote_success` | 仅当已有报价未过期、同保司、同险种方案时复用，否则重新生成流程。 |
| `QUOTE_EXPIRED` | `quote_expired` | “报价已过期，需要重新报价后再发下单链接。” |
| `QUOTE_CARRIER_REJECTED` | `quote_need_change_carrier` | “该保司拒保，建议更换保司或调整方案。” |
| `QUOTE_SYSTEM_RETRYABLE` | `quote_retryable_failed` | “接口暂时异常，我先重试一次。” |
| `QUOTE_SYSTEM_FATAL` | `quote_failed_final` | “报价接口返回不可恢复异常，需要转人工或开发排查。” |

## 流程规则

1. 报价前先检查 `quote_ready` 所需字段。
2. 报价失败后必须写入归一化失败码，而不是只保存原始 `resultMsg`。
3. 对字段缺失类失败，下一轮只追问关联字段。
4. 对方案冲突类失败，优先给出修正后的方案。
5. 对保司限制类失败，优先换保司，不重复追问用户已经给过的信息。
6. 对系统异常类失败，最多自动重试一次。
7. 对报价过期，下单链接必须阻断，先重新报价。

## 入库 metadata

| 字段 | 值 |
| --- | --- |
| `business_type` | `quote` |
| `carrier` | `common` |
| `field_name` | `quote_flow` |
| `source` | `constructed_demo_failure_taxonomy` |
| `version` | `0.1.0` |
| `priority` | `P0` |
