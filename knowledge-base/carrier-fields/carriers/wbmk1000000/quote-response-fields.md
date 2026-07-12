---
title: WBMK1000000 报价返回字段说明
knowledge_type: carrier_field
business_type: quote
carrier: WBMK1000000
company_codes:
  - WBMK1000000
field_name: quote_response
source: user-provided redacted WBMK quote response sample
version: 0.1.0
status: draft
sensitivity: redacted
effective_from: 2026-07-12
---

# WBMK1000000 报价返回字段说明

本文档记录 `WBMK1000000` 样例返回中的保司差异和 Agent 解释规则。通用字段含义以 `carrier-fields/common/quote-response-fields.md` 为准。

## 样例业务结论

- 顶层 `resultCode=000000`、`resultMsg=成功`，主报价成功。
- `basicInfo.totalPremium=1310`，由交强险保费 `950` 加车船税 `360` 构成。
- `riskList[0].quoteNo` 是后续下单链路的关键字段。
- `extSaleList` 中产品和方案与 WBMK 配置不匹配，且 `disabledMsg` 非空，因此搭售不可用。

## 脱敏字段

| 原字段 | 知识库表达 | 处理 |
| --- | --- | --- |
| `carInfo.licenceNo` | `<plate_no>` | 不保存原始车牌。 |
| `carInfo.vin` | `<vin>` | 不保存原始 VIN。 |
| `carInfo.engineNo` | `<engine_no>` | 不保存原始发动机号。 |
| `riskList[].quoteNo` | `WBMK_QUOTE_NO_SAMPLE` | 可保存脱敏 quoteNo 形态。 |

## WBMK 搭售返回解释

样例返回：

| 字段 | 样例结论 |
| --- | --- |
| `productCode` | 请求中为非 WBMK 当前配置产品。 |
| `comboCode` | 请求中为非 WBMK 当前配置方案。 |
| `enabledStatus` | 不单独作为搭售成功依据。 |
| `disabledMsg` | 非空，应优先解释搭售不可用原因。 |

Agent 话术建议：

```text
主报价已经成功，总保费为 1310 元，其中交强险 950 元，车船税 360 元。
但当前搭售方案没有命中 WBMK 支持的产品计划，因此搭售暂不可用。
可以改选 WBMK 支持的 P01 至 P05，或者继续使用不含搭售的报价。
```

## State 映射

| state 字段 | 样例值 |
| --- | --- |
| `carrier` | `WBMK1000000` |
| `quote_status` | `success` |
| `quote_total_premium` | `1310` |
| `quote_no` | `WBMK_QUOTE_NO_SAMPLE` |
| `quote_expired_time` | `20260616235959` |
| `ext_sale_status` | `unavailable` |
| `last_failure_reason` | 不写主报价失败；可写 `QUOTE_EXT_SALE_INVALID` 到搭售上下文。 |

## RAG metadata 建议

| 字段 | 值 |
| --- | --- |
| `business_type` | `quote` |
| `carrier` | `WBMK1000000` |
| `field_name` | `quote_response` |
| `product_code` | `PA2H` |
| `source` | `quote_response_sample` |
| `priority` | `P0` |
