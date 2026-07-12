---
title: WBMK1000000 搭售产品报价规则
knowledge_type: quote_rule
business_type: quote
carrier: WBMK1000000
company_codes:
  - WBMK1000000
field_name: extSaleList
source: user-provided company_product config and quote response sample
version: 0.1.0
status: draft
sensitivity: redacted
effective_from: 2026-07-12
---

# WBMK1000000 搭售产品报价规则

本文档记录 `WBMK1000000` 的搭售产品差异，用于报价前校验 `requestData.extSaleList`，也用于报价后解释搭售产品是否可用。

## 产品与方案映射

| 保司代码 | 产品代码 | 销售中台计划代码 | 报价接口方案代码 | 座位数限制 |
| --- | --- | --- | --- | --- |
| `WBMK1000000` | `PA2H` | `P01` | `PA2H01` | `4,5,6,7` |
| `WBMK1000000` | `PA2H` | `P02` | `PA2H02` | `4,5,6,7` |
| `WBMK1000000` | `PA2H` | `P03` | `PA2H03` | `4,5,6,7` |
| `WBMK1000000` | `PA2H` | `P04` | `PA2H04` | `4,5,6,7` |
| `WBMK1000000` | `PA2H` | `P05` | `PA2H05` | `4,5,6,7` |

## 报价前校验

Agent 构建 `extSaleList` 时必须满足：

- `productCode` 等于 `PA2H`。
- `comboCode` 必须来自 `P01` 至 `P05` 的映射结果。
- 若已知车辆座位数，座位数必须为 `4`、`5`、`6` 或 `7`。
- `WBMK1000000` 当前没有 `P06` 映射，不能把其他保司的 `P06` 方案迁移到该保司。

## 样例差异结论

用户提供的样例请求中，`companyId=WBMK1000000`，但 `extSaleList` 传入：

| 字段 | 请求值 | WBMK1000000 配置 | 判断 |
| --- | --- | --- | --- |
| `productCode` | `PA2F` | `PA2H` | 不匹配 |
| `comboCode` | `PA3F06` | `PA2H01` 至 `PA2H05` | 不匹配 |

因此该样例可作为“主报价可成功，但搭售配置不匹配”的规则案例。Agent 对用户解释时应表达为：主报价结果可用，但当前搭售方案需要重新选择 WBMK 支持的产品和计划代码。

## 返回解释规则

当返回 `extSaleList[].enabledStatus=1` 且 `disabledMsg` 非空时，不应只依据 `enabledStatus` 判断搭售可用。建议解释顺序：

1. 先确认主报价是否成功。
2. 再读取搭售返回项。
3. 若 `disabledMsg` 非空，优先展示不可用原因。
4. 将 `ext_sale_status` 写为需要确认或不可用，而不是直接写成功。

当前样例的 `disabledMsg=tying plan_code is empty`，结合请求侧产品/方案不匹配，初步判断为搭售计划代码缺失或未命中保司配置。

## 切片 metadata 建议

该文档入库时建议作为 `carrier=WBMK1000000` 的保司专属规则召回。推荐 metadata：

| 字段 | 值 |
| --- | --- |
| `business_type` | `quote` |
| `carrier` | `WBMK1000000` |
| `field_name` | `extSaleList` |
| `product_code` | `PA2H` |
| `plan_codes` | `P01,P02,P03,P04,P05` |
| `source` | `company_product` |
| `version` | `0.1.0` |
