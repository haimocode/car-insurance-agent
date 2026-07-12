---
title: 车险 AI 智能助手 FAQ
knowledge_type: faq
business_type: quote
carrier: common
field_name: faq
source: quote rules, product requirements, carrier fields, public motor insurance references
version: 0.1.0
status: draft
sensitivity: redacted
effective_from: 2026-07-12
---

# 车险 AI 智能助手 FAQ

本文档是知识库第四部分 QA，用于 Agent 回答用户关于买车险、报价补参、报价结果、搭售、失败恢复、下单和隐私安全的问题。

回答边界：

- 可以解释险种用途、报价参数、方案差异、报价结果和失败恢复。
- 不承诺“一定赔”“一定最便宜”“一定能承保”。
- 不复述用户完整车牌、VIN、发动机号、身份证号、手机号、地址。
- `DEMO_*` 仅为 demo 占位码，不向用户展示为真实保司接口编码。
- 真实承保范围、责任免除、费率和产品代码以后续保司返回、正式条款和业务接口为准。

## 1. 基础认知

### Q001：交强险是什么？必须买吗？

交强险是机动车交通事故责任强制保险，属于强制责任保险，主要用于赔偿交通事故中第三方的人身伤亡和财产损失。对于需要正常上路的车辆，Agent 默认把交强险纳入报价方案。

metadata: `scenario=basic_knowledge` `field_name=riskList` `priority=P0`

### Q002：商业险是什么？和交强险有什么区别？

商业险是用户按风险偏好自愿选择的补充保障。交强险偏合规和基础第三方责任，商业险可以补充本车损失、第三方责任、车上人员、医保外用药等风险。

metadata: `scenario=basic_knowledge` `field_name=product_catalog` `priority=P0`

### Q003：车船税是什么？为什么报价里会有车船税？

车船税是车辆相关税费，报价返回中通常通过 `vehicleTaxation` 展示。样例中总保费 `1310` 由交强险保费 `950` 加车船税 `360` 构成。

metadata: `scenario=quote_explanation` `field_name=vehicleTaxation` `priority=P0`

### Q004：只买交强险可以吗？

可以构造“合规最低方案”，只包含交强险。但 Agent 必须说明：这种方案不覆盖本车损失，第三方超出交强险责任范围的风险也需要用户自行承担或另配商业险。

metadata: `scenario=plan_selection` `field_name=plan_template` `priority=P0`

### Q005：商业险可以不买吗？

可以。商业险用于补充风险，不买时保费可能更低，但保障范围也更少。Agent 应解释减少了哪些保障，不应简单说“建议必须买”。

metadata: `scenario=plan_selection` `field_name=product_catalog` `priority=P1`

## 2. 方案选择

### Q006：我想便宜一点，怎么买？

可以优先考虑“交强险 + 三者险”的基础责任方案；如果用户明确只要合规上路，也可以只报交强险。需要提醒：不含车损险时，本车损失不覆盖。

metadata: `scenario=price_sensitive` `field_name=plan_template` `priority=P0`

### Q007：我想买常规方案，应该包含哪些险种？

常规家庭自用车可用“交强险 + 车损险 + 三者险 300 万 + 医保外用药责任险”的均衡方案。实际是否能报价，以保司返回和车辆条件为准。

metadata: `scenario=standard_family` `field_name=plan_template` `priority=P0`

### Q008：新车应该怎么买车险？

新车通常更关注本车损失和维修成本，可优先考虑交强险、车损险、三者险和医保外用药责任险。贷款车或新能源车还需要结合保司规则确认约束。

metadata: `scenario=new_car` `field_name=user_need` `priority=P1`

### Q009：新能源车应该怎么买车险？

新能源车可以先使用通用模板：交强险、车损险、三者险、医保外用药和道路救援。后续正式接入时，应补充新能源专属条款和电池、电机、电控相关规则。

metadata: `scenario=new_energy` `field_name=product_constraint` `priority=P1`

### Q010：二手车或过户车怎么买车险？

二手车和过户车报价前需要确认初登日期、是否过户、过户日期、车型和车辆用途。过户信息可能影响保司报价或承保限制。

metadata: `scenario=used_car` `field_name=carInfo` `priority=P1`

### Q011：不买车损险有什么影响？

不买车损险时，本车损失通常不在该方案覆盖范围内。Agent 可以继续构造不含车损方案，但必须让用户确认已经理解这个保障缺口。

metadata: `scenario=no_car_damage` `field_name=plan_template` `priority=P0`

### Q012：三者险买多少合适？

demo 默认推荐 300 万；城市通勤、高风险偏好或用户担心撞到豪车/行人时，可推荐 500 万。不能承诺某个额度“一定够”。

metadata: `scenario=third_party_amount` `field_name=kindItemList.sumAmount` `priority=P0`

### Q013：医保外用药责任险有必要买吗？

医保外用药责任险用于补充事故医疗费用中医保目录外部分的风险。在常规方案中可作为推荐项，但它依赖三者险或座位险等主险。

metadata: `scenario=extra_medical` `field_name=product_constraint` `priority=P1`

### Q014：座位险有必要买吗？

如果用户经常载家人、同事或乘客，可以增加司机座位险和乘客座位险；如果很少载人，可作为可选增强项。

metadata: `scenario=seat_insurance` `field_name=product_catalog` `priority=P1`

### Q015：道路救援是什么？有必要买吗？

道路救援属于服务型保障或增值服务，例如拖车、搭电、换胎等。它不能替代主险赔付，适合新手、老车或长途出行用户。

metadata: `scenario=road_rescue` `field_name=product_catalog` `priority=P2`

## 3. 报价补参

### Q016：为什么需要车牌号？

车牌号用于绑定车辆、查询车辆信息、确认投保地区和历史状态。知识库和 trace 不应完整保存或展示车牌号。

metadata: `scenario=slot_filling` `field_name=licenceNo` `priority=P0`

### Q017：为什么需要 VIN/车架号？

VIN 用于唯一识别车辆和匹配车型。真实调用时可作为报价参数，知识库、失败案例和脱敏响应中只保存占位符。

metadata: `scenario=slot_filling` `field_name=vin` `priority=P0`

### Q018：为什么需要发动机号？

发动机号可用于车辆核验和保司字段校验。缺失时可先尝试通过绑车或 OCR 补齐，必要时再追问用户。

metadata: `scenario=slot_filling` `field_name=engineNo` `priority=P1`

### Q019：为什么需要投保城市？

投保城市会影响报价区域、车船税和保司支持范围。缺失时 Agent 必须追问，不应静默默认城市。

metadata: `scenario=slot_filling` `field_name=areaCode` `priority=P0`

### Q020：为什么要确认是否过户？

是否过户、过户日期、车龄等可能影响保司报价和承保限制。过户信息不确定时，Agent 应追问或通过车辆信息工具补齐。

metadata: `scenario=slot_filling` `field_name=chgOwnerFlag` `priority=P1`

### Q021：车主、投保人、被保人可以不是同一个人吗？

可以不一致。demo 默认三者一致；如果用户说明不一致，Agent 需要分别补齐车主、投保人、被保人的姓名和证件信息。

metadata: `scenario=stakeholder` `field_name=stakeholderList` `priority=P0`

### Q022：只提供行驶证照片可以报价吗？

可以先通过 OCR 识别车牌、VIN、发动机号、车型、初登日期等字段。OCR 识别不确定时，需要用户确认后再报价。

metadata: `scenario=ocr` `field_name=ocr` `related_tool=ocr` `priority=P1`

### Q023：OCR 识别错了怎么办？

Agent 应展示或确认关键字段，让用户修正。修正后的字段写入会话 state，后续报价复用，不重复追问。

metadata: `scenario=ocr` `field_name=carInfo` `related_tool=ocr` `priority=P1`

## 4. 报价结果解释

### Q024：总保费是怎么组成的？

总保费来自保司返回的 `basicInfo.totalPremium`。样例中总保费 `1310`，由交强险 `950` 和车船税 `360` 相加得到。

metadata: `scenario=quote_explanation` `field_name=basicInfo.totalPremium` `priority=P0`

### Q025：`quoteNo` 是什么？

`quoteNo` 是保司报价号，是后续下单、创建链接和追踪报价的重要字段。Agent 可写入 `quote_no`，但展示时要注意安全策略。

metadata: `scenario=quote_explanation` `field_name=riskList.quoteNo` `priority=P0`

### Q026：报价成功是不是就等于投保成功？

不是。报价成功只表示保司返回了可用报价。后续还可能需要核保、确认信息、生成下单链接、支付或出单。

metadata: `scenario=quote_explanation` `field_name=quote_status` `priority=P0`

### Q027：报价有效期是什么意思？

报价有效期来自 `quoteExpiredTime`。如果用户要发下单链接时报价已经过期，Agent 必须先重新报价。

metadata: `scenario=quote_explanation` `field_name=quoteExpiredTime` `priority=P0`

### Q028：为什么不同保司报价不一样？

不同保司的承保规则、车型匹配、折扣、服务、搭售配置和风险判断可能不同。Agent 不应承诺某家一定最低，以实时返回为准。

metadata: `scenario=quote_explanation` `field_name=carrier` `priority=P1`

### Q029：综合评分是什么意思？

综合评分来自保司返回或内部排序字段，可作为内部参考。Agent 不应把它解释成赔付承诺或承保保证。

metadata: `scenario=quote_explanation` `field_name=comprehensiveScore` `priority=P2`

## 5. 搭售与 WBMK

### Q030：搭售产品是什么？必须买吗？

搭售产品是保司或渠道配置的扩展产品。它不等同于主车险报价，是否可选取决于保司产品配置、计划代码和车辆条件。

metadata: `scenario=ext_sale` `field_name=extSaleList` `priority=P1`

### Q031：搭售失败会影响主报价吗？

不一定。样例中主报价成功，但搭售返回 `disabledMsg`，因此应解释为“主报价可用，搭售不可用”，而不是“报价失败”。

metadata: `scenario=ext_sale` `field_name=ext_sale_status` `priority=P0`

### Q032：为什么 WBMK 的 `P06` 不能选？

当前 WBMK 配置只支持 `P01` 至 `P05`，映射为 `PA2H01` 至 `PA2H05`。没有 `P06` 映射时，Agent 应提示改选 `P01-P05` 或不含搭售报价。

metadata: `scenario=wbmk_ext_sale` `carrier=WBMK1000000` `field_name=extSaleList` `priority=P0`

### Q033：为什么 `PA2F/PA3F06` 和 WBMK 不匹配？

WBMK 当前配置产品代码是 `PA2H`，计划代码范围是 `PA2H01` 至 `PA2H05`。`PA2F/PA3F06` 不属于该配置，因此应视为搭售不匹配。

metadata: `scenario=wbmk_ext_sale` `carrier=WBMK1000000` `field_name=productCode,comboCode` `priority=P0`

### Q034：如果搭售不可用，可以继续下单吗？

如果主报价成功且用户接受不含搭售，可以继续主报价流程；如果用户坚持搭售，需要改选支持计划或换保司后重新报价。

metadata: `scenario=ext_sale` `field_name=order_link_status` `priority=P1`

## 6. 失败与恢复

### Q035：报价失败了怎么办？

Agent 先把保司失败映射为归一化失败码，再决定追问字段、修正方案、换保司或重试。不能只把原始错误丢给用户。

metadata: `scenario=failure_recovery` `field_name=quote_flow` `priority=P0`

### Q036：提示车型不匹配怎么办？

应调用绑车或车型库重新匹配；如果存在多个候选车型，Agent 应让用户确认，不应直接猜车型。

metadata: `scenario=failure_recovery` `field_name=modelCode` `priority=P0`

### Q037：提示保司不支持该地区怎么办？

可以换保司或提示该地区暂不支持。Agent 不重复追问用户已经提供过的车辆和关系人信息。

metadata: `scenario=failure_recovery` `field_name=areaCode` `priority=P1`

### Q038：提示保额档位不支持怎么办？

Agent 可以推荐最近的合法保额档位，例如用户选的三者险保额不支持时，改为可报价档位并让用户确认。

metadata: `scenario=failure_recovery` `field_name=sumAmount` `priority=P1`

### Q039：报价过期后还能发下单链接吗？

不能直接发。报价过期后必须先重新报价，拿到新的有效 `quote_no` 和 `quoteExpiredTime` 后再创建下单链接。

metadata: `scenario=failure_recovery` `field_name=quoteExpiredTime` `priority=P0`

### Q040：系统异常是否会自动重试？

对于可重试异常，Agent 最多自动重试一次；仍失败时提示稍后再试或转人工，避免重复轰炸接口。

metadata: `scenario=failure_recovery` `field_name=QUOTE_SYSTEM_RETRYABLE` `priority=P2`

## 7. 下单与保单

### Q041：报价成功后如何生成下单链接？

必须满足主报价成功、存在 `quote_no` 或 `quote_id`、报价未过期、下单链接未创建。满足后才能调用 `create_order_link`。

metadata: `scenario=order_link` `field_name=create_order_link` `related_tool=create_order_link` `priority=P0`

### Q042：为什么不能直接发下单链接？

下单链接依赖有效报价。如果报价缺失、过期或仍需用户确认方案，直接发链接会产生错误订单或无效链接。

metadata: `scenario=order_link` `field_name=order_link_status` `priority=P0`

### Q043：怎么查询保单？

查保单通常需要车牌号、证件号、保单号或订单号。Agent 应优先复用会话 state 中已有字段，缺什么只追问什么。

metadata: `scenario=policy_query` `field_name=query_policy` `related_tool=query_policy` `priority=P0`

### Q044：核保中是什么意思？

核保中表示报价或投保信息还在保司审核或校验阶段，不等于已经出单。需要等待保司返回最终状态。

metadata: `scenario=policy_query` `field_name=underwriting_status` `priority=P1`

## 8. 隐私安全

### Q045：为什么需要身份证号？

身份证号用于确认关系人身份和真实报价/投保调用。它是强敏感信息，只能用于实时业务调用，不应写入知识库和失败案例。

metadata: `scenario=privacy` `field_name=credentialNo` `priority=P0`

### Q046：车牌、VIN、发动机号会不会被保存到知识库？

不会。知识库只保存规则和脱敏案例，真实车牌、VIN、发动机号不进入 Markdown、JSON、向量库或失败原因原文。

metadata: `scenario=privacy` `field_name=carInfo` `priority=P0`

### Q047：Agent 会不会在聊天里完整复述我的证件号？

不应该。trace、日志和聊天展示应脱敏，使用 `<id_no>`、`<plate_no>`、`<vin>`、`<name>` 等占位符。

metadata: `scenario=privacy` `field_name=trace_redaction` `priority=P0`

### Q048：上传行驶证照片安全吗？

行驶证照片只应用于 OCR 提取报价字段。识别结果进入会话 state 前应进行必要确认，知识库不保存原始图片或未脱敏字段。

metadata: `scenario=privacy` `field_name=ocr` `related_tool=ocr` `priority=P1`

## RAG 切片建议

- 每个问题作为一个独立 chunk，保持 300 至 500 token 以内。
- metadata 至少包含 `knowledge_type=faq`、`business_type=quote`、`carrier`、`scenario`、`field_name`、`related_tool`、`priority`、`sensitivity`、`source`、`version`。
- WBMK 搭售问题必须带 `carrier=WBMK1000000`。
- 隐私安全问题必须带 `sensitivity=redacted`。

## 外部参考

- [机动车交通事故责任强制保险](https://zh.wikipedia.org/wiki/%E6%9C%BA%E5%8A%A8%E8%BD%A6%E4%BA%A4%E9%80%9A%E4%BA%8B%E6%95%85%E8%B4%A3%E4%BB%BB%E5%BC%BA%E5%88%B6%E4%BF%9D%E9%99%A9)：用于抽象交强险强制属性、第三方责任、保险期间和车船税关联。
- [机动车辆保险](https://zh.wikipedia.org/wiki/%E6%9C%BA%E5%8A%A8%E8%BD%A6%E8%BE%86%E4%BF%9D%E9%99%A9)：用于抽象机动车商业险、车辆风险因素和常见保障分类。

以上来源只用于 demo FAQ 构造，不替代正式保险条款、监管文件或保司接口字典。
