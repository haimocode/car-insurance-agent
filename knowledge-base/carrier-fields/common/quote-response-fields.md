---
title: 保司报价返回字段说明
knowledge_type: carrier_field
business_type: quote
carrier: common
field_name: quote_response
source: user-provided redacted WBMK quote response sample, constructed demo field rules
version: 0.1.0
status: draft
sensitivity: redacted
effective_from: 2026-07-12
---

# 保司报价返回字段说明

本文档是知识库第三部分“保司返回字段”。它用于 Agent 解析报价接口返回、写入会话 state、回答用户报价结果问题，并为后续下单链接工具提供必要字段。

用户提供的样例中包含车牌、VIN、发动机号、姓名或证件号形态的信息。知识库只保留脱敏字段含义、占位符示例和业务解释，不保存原始敏感值。

## 顶层返回结构

| 字段 | 类型 | 说明 | Agent 处理 |
| --- | --- | --- | --- |
| `requestType` | string | 接口类型，报价接口为 `wesure.car.quote`。 | 用于确认返回属于报价流程。 |
| `requestId` | string | 请求唯一编号。 | 写入 trace，定位本次请求。 |
| `responseTime` | string | 返回时间，格式 `yyyyMMddHHmmss`。 | 可用于日志展示，不直接用于报价有效期判断。 |
| `companyId` | string | 保司代码。 | 写入 `carrier`。 |
| `resultCode` | string | 结果码。 | `000000` 视为主报价成功。 |
| `resultMsg` | string | 结果描述。 | 成功时可展示；失败时映射归一化失败码。 |
| `responseData` | object | 业务返回数据。 | 成功时解析详情，失败时可为空。 |

## `responseData.basicInfo`

| 字段 | 类型 | 说明 | Agent 处理 |
| --- | --- | --- | --- |
| `totalPremium` | number | 本次报价总保费。样例为交强险保费加车船税。 | 写入 `quote_total_premium`，展示给用户。 |
| `comprehensiveScore` | string | 综合评分或质量分。 | 可作为内部排序参考，不向用户过度解释。 |
| `quoteExpiredTime` | string | 报价失效时间，格式 `yyyyMMddHHmmss`。 | 写入 `quote_expired_time`；发下单链接前必须检查。 |

## `responseData.carInfo`

| 字段 | 类型 | 说明 | Agent 处理 |
| --- | --- | --- | --- |
| `licenceNo` | string | 车牌号。 | 只在会话中使用，知识库和日志展示应脱敏。 |
| `vin` | string | 车架号。 | 只在会话中使用，知识库和失败案例必须脱敏。 |
| `engineNo` | string | 发动机号。 | 只在会话中使用，知识库和失败案例必须脱敏。 |
| `modelName` | string | 车型名称。 | 可用于用户确认车型。 |
| `modelDifferFlag` | string | 车型是否存在差异。 | 若表示差异，需要触发车型确认或失败恢复。 |
| `firstRegisterDate` | string | 初登日期，格式 `yyyyMMdd`。 | 可更新车辆槽位。 |
| `licenceType` | string | 号牌类型。 | 系统字段，只透传，不做枚举问答。 |

## `responseData.riskList`

`riskList` 是报价结果的险种数组。每个险种可写入报价摘要。

| 字段 | 类型 | 说明 | Agent 处理 |
| --- | --- | --- | --- |
| `riskCode` | string | 险种代码。 | 用于匹配报价规则和产品需求。 |
| `riskName` | string | 险种名称。 | 展示给用户。 |
| `quoteNo` | string | 保司报价号。 | 后续下单链接的关键字段，写入 `quote_no`。 |
| `effectiveTime` | string | 起保时间，格式 `yyyyMMddHHmmss`。 | 展示保障起期。 |
| `expiredTime` | string | 终保时间，格式 `yyyyMMddHHmmss`。 | 展示保障止期。 |
| `sumPremium` | number | 险种含税保费。 | 汇总进 `risk_summary`。 |
| `sumPremiumVatExclu` | number | 险种不含税保费。 | 内部财务或解释字段，不默认展示。 |
| `clauseTypeCode` | string | 条款代码。 | 用于字段追踪。 |
| `claimAdjustRatio` | number | 理赔调整系数。 | 可用于解释保费调整，不做承诺。 |
| `riskItemScore` | string | 险种评分。 | 内部排序或质量参考。 |
| `kindItemList` | array | 责任明细。 | 展示保额和责任保费。 |

### `riskList[].kindItemList[]`

| 字段 | 类型 | 说明 | Agent 处理 |
| --- | --- | --- | --- |
| `kindCode` | string | 责任代码。 | 对齐产品需求中的责任项。 |
| `kindName` | string | 责任名称。 | 展示给用户。 |
| `sumAmount` | number | 责任保额。 | 展示保障额度。 |
| `premium` | number | 责任含税保费。 | 展示或汇总。 |
| `premiumVatExclu` | number | 责任不含税保费。 | 默认不展示。 |
| `kindItemScore` | string | 责任评分。 | 内部参考。 |

## `responseData.extSaleList`

搭售返回不能等同于主报价成功。Agent 必须单独维护 `ext_sale_status`。

| 字段 | 类型 | 说明 | Agent 处理 |
| --- | --- | --- | --- |
| `productCode` | string | 搭售产品代码。 | 对齐 `company_product` 配置。 |
| `comboCode` | string | 搭售方案代码。 | 对齐计划映射。 |
| `enabledStatus` | number | 返回的启用状态。 | 只作参考，不单独判定成功。 |
| `disabledMsg` | string | 不可用原因。 | 非空时优先解释为搭售不可用或需重选。 |

判定规则：

- 主报价成功且 `disabledMsg` 为空，才可把搭售视为可用。
- 主报价成功但 `disabledMsg` 非空，写入 `quote_status=success` 和 `ext_sale_status=unavailable`。
- 报价前搭售校验失败时，不调用或不传无效搭售，降级为不含搭售报价。

## `responseData.vehicleTaxation`

| 字段 | 类型 | 说明 | Agent 处理 |
| --- | --- | --- | --- |
| `taxationTypeCode` | string | 车船税类型代码。 | 系统字段，只透传，不维护枚举。 |
| `annualTaxAmount` | number | 年税额。 | 可解释税额来源。 |
| `sumTaxAmount` | number | 本次应缴税额。 | 写入 `tax_summary`。 |
| `taxStartDate` | string | 税款起期，格式 `yyyyMMdd`。 | 展示税期。 |
| `taxEndDate` | string | 税款止期，格式 `yyyyMMdd`。 | 展示税期。 |

## `responseData.extInfo`

`extInfo` 是扩展字段对象。当前样例为空。后续保司差异字段应放入保司专属文档，不在通用文档硬编码。

## State 写入规则

| state 字段 | 来源 | 说明 |
| --- | --- | --- |
| `quote_status` | `resultCode` | 成功写 `success`，失败写归一化状态。 |
| `carrier` | `companyId` | 当前报价保司。 |
| `quote_id` | `riskList[0].quoteNo` | 兼容旧工具字段。 |
| `quote_no` | `riskList[0].quoteNo` | 保司报价号。 |
| `quote_total_premium` | `basicInfo.totalPremium` | 总保费。 |
| `quote_expired_time` | `basicInfo.quoteExpiredTime` | 报价失效时间。 |
| `risk_summary` | `riskList` | 险种、保额、保费摘要。 |
| `tax_summary` | `vehicleTaxation` | 车船税摘要。 |
| `ext_sale_status` | `extSaleList` | `available`、`unavailable`、`not_requested`。 |
| `underwriting_status` | 报价后核保状态 | 报价成功后默认 `not_started`。 |
| `order_link_status` | 下单链接状态 | 报价成功后默认 `not_created`。 |
| `carrier_response` | 脱敏后的完整返回 | 用于调试和后续工具，不包含真实 PII。 |

## 下单前置检查

创建下单链接前必须同时满足：

- `quote_status=success`
- `quote_no` 或 `quote_id` 存在
- `quote_expired_time` 未过期
- `order_link_status` 不是 `created`

如果 `quote_expired_time` 已过期，Agent 必须先重新报价，不得直接调用下单链接工具。

## Trace 与日志脱敏

报价工具可以在会话 state 中保存实时调用所需槽位，但 trace、知识库、失败案例和 `carrier_response` 必须使用脱敏字段。

必须脱敏：

- 车牌号
- VIN
- 发动机号
- 身份证号或其他证件号
- 姓名
- 手机号、地址等联系方式

trace 中展示工具参数时，应展示 nested quote request 的结构，但敏感值替换为 `<plate_no>`、`<vin>`、`<id_no>`、`<name>` 等占位符。

## 用户解释规则

- 报价成功时，优先展示总保费、险种保费、车船税和报价有效期。
- 展示 `quoteNo` 时可完整展示或部分展示，视前端安全策略而定。
- 车牌、VIN、发动机号不在聊天中完整复述。
- 搭售不可用时，不说“报价失败”，而说“主报价已成功，搭售方案当前不可用”。
- `comprehensiveScore`、`riskItemScore`、`kindItemScore` 只作为内部评分，不向用户做绝对承诺。

## RAG metadata 建议

| 片段主题 | `business_type` | `carrier` | `field_name` | `priority` |
| --- | --- | --- | --- | --- |
| 顶层结构 | `quote` | `common` | `quote_response` | `P0` |
| 基础报价 | `quote` | `common` | `basicInfo` | `P0` |
| 车辆返回 | `quote` | `common` | `carInfo` | `P0` |
| 险种返回 | `quote` | `common` | `riskList` | `P0` |
| 责任返回 | `quote` | `common` | `kindItemList` | `P0` |
| 搭售返回 | `quote` | `common` | `extSaleList` | `P0` |
| 车船税返回 | `quote` | `common` | `vehicleTaxation` | `P1` |
| State 映射 | `quote` | `common` | `state_mapping` | `P0` |
