---
title: WBMK1000000 产品需求与搭售解释规则
knowledge_type: product_requirement
business_type: quote
carrier: WBMK1000000
company_codes:
  - WBMK1000000
field_name: product_requirements
source: WBMK ext sale quote rules, company_product config
version: 0.1.0
status: draft
sensitivity: redacted
effective_from: 2026-07-12
---

# WBMK1000000 产品需求与搭售解释规则

本文档用于 Agent 在用户选择 `WBMK1000000` 报价时，解释该保司的搭售产品边界、计划选择和降级策略。通用险种需求仍以 `product-requirements/common/car-insurance-product-requirements.md` 为准。

## 适用范围

- 保司代码：`WBMK1000000`
- 搭售产品代码：`PA2H`
- 支持计划：`P01`、`P02`、`P03`、`P04`、`P05`
- 支持座位数：`4`、`5`、`6`、`7`
- 不支持计划：当前配置未提供 `P06`

## 用户需求解释

| 用户表达 | Agent 判断 | 处理方式 |
| --- | --- | --- |
| “加一个搭售/增值产品” | 需要选择 WBMK 支持的计划 | 引导选择 `P01` 至 `P05`，再映射为 `PA2H01` 至 `PA2H05`。 |
| “我要 P06” | WBMK 当前不支持 | 说明 WBMK 没有 `P06`，可改选 `P01` 至 `P05` 或不含搭售报价。 |
| “用 PA3F06” | 与 WBMK 产品不匹配 | 说明该方案不属于 WBMK 当前产品配置，主报价可继续。 |
| “为什么搭售失败” | 产品/计划/座位数可能未命中 | 优先解释不匹配字段，不把主报价说成失败。 |
| “不要搭售” | 用户明确不选 | `extSaleList` 不传或置空，继续主报价。 |

## 报价参数映射

| 用户选择 | `productCode` | `comboCode` |
| --- | --- | --- |
| `P01` | `PA2H` | `PA2H01` |
| `P02` | `PA2H` | `PA2H02` |
| `P03` | `PA2H` | `PA2H03` |
| `P04` | `PA2H` | `PA2H04` |
| `P05` | `PA2H` | `PA2H05` |

## 降级策略

当搭售配置不匹配时：

1. 不阻断主报价。
2. 将 `ext_sale_status` 写为 `unavailable` 或 `need_user_selection`。
3. 给出可选计划范围，避免让用户继续选择无效计划。
4. 如果用户不关心搭售，直接改为不含搭售报价。
5. 如果用户坚持搭售，提示可更换计划或更换保司后再试。

## 禁止话术

- 不说“搭售成功”，除非产品代码、计划代码、座位数和保司返回都支持。
- 不说“报价失败”，除非主报价失败；搭售不可用只能说明附加产品不可用。
- 不承诺搭售产品的保障内容，除非后续补充了正式产品说明。
- 不把 `PA3F06` 迁移解释为 WBMK 的可用计划。

## RAG metadata 建议

| 字段 | 值 |
| --- | --- |
| `knowledge_type` | `product_requirement` |
| `business_type` | `quote` |
| `carrier` | `WBMK1000000` |
| `field_name` | `extSaleList` |
| `product_code` | `PA2H` |
| `plan_codes` | `P01,P02,P03,P04,P05` |
| `priority` | `P1` |
| `source` | `company_product` |
| `version` | `0.1.0` |
