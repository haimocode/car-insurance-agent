---
title: 初步报价规则配置
knowledge_type: quote_rule
business_type: quote
carrier: common
request_type: wesure.car.quote
field_name: quote_request
source: user-provided quote interface sample, constructed demo rules, public motor insurance references
version: 0.2.0
status: draft
sensitivity: redacted
effective_from: 2026-07-12
---

# 初步报价规则配置

本文档用于车险 AI 智能助手在报价前补齐参数、调用报价工具、解释报价结果和构建报价方案。样例中的车牌、VIN、发动机号、姓名、证件号等均以占位符表达，正式入库前不得保留原始个人信息。

## 系统字段处理边界

本 demo 阶段不维护以下枚举字典，也不在对话中询问用户这些字段：

| 字段 | 处理方式 |
| --- | --- |
| `businessType` | 固定按报价业务写入。 |
| `licenceType` | 固定由绑车或车辆信息工具写入。 |
| `credentialType` | 固定按个人身份证场景写入；企业车后续另建规则。 |
| `roleType` | 固定使用车主、投保人、被保人的三角色结构。 |
| `chgOwnerFlag` | 由用户是否过户或绑车结果写入，不维护枚举。 |
| `timeModifiableFlag` | 由险种模板固定写入，不维护枚举。 |
| `enabledStatus` | 只作为搭售返回字段读取，不维护枚举。 |
| `taxationTypeCode` | 只作为车船税返回字段读取，不维护枚举。 |

Agent 只需要围绕能影响报价的自然语言字段追问，例如车辆、关系人、投保险种、保额、起保日期、搭售方案和保司选择。

## 请求结构

公共报文头必须包含：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `requestId` | 是 | 请求唯一编号，用于幂等、链路追踪和日志定位。 |
| `requestType` | 是 | 固定为 `wesure.car.quote`。 |
| `requestTime` | 是 | 请求时间，格式建议为 `yyyyMMddHHmmss`。 |
| `companyId` | 是 | 报价保司代码，例如 `WBMK1000000`。 |
| `requestData` | 是 | 报价业务参数。 |

`requestData` 必须包含：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `flowId` | 是 | 报价流程 ID，用于串联绑车、报价、下单链路。 |
| `businessType` | 是 | 固定报价业务值，由系统写入。 |
| `carInfo` | 是 | 车辆信息。 |
| `stakeholderList` | 是 | 车主、投保人、被保人。 |
| `riskList` | 是 | 需要报价的险种列表。 |
| `extSaleList` | 否 | 搭售产品列表，没有搭售诉求时可为空或不传。 |

## 参数完整性规则

报价前必须完成以下信息。公开车险资料显示，车辆种类、用途、新旧程度、行驶区域、排量、历史出险/违章等会影响费率；本 demo 将这些抽象为可追问或可由工具补齐的槽位。

| 信息组 | 字段 | 来源优先级 | 缺失处理 |
| --- | --- | --- | --- |
| 地区 | `areaCode` | 用户城市 > 绑车工具 | 缺失时必须问“车辆在哪个城市投保”。 |
| 车辆身份 | `licenceNo`、`vin`、`engineNo` | 用户输入 > OCR > 绑车工具 | 至少需要车牌或 VIN 启动绑车；真实调用前必须补齐。 |
| 车型 | `modelName`、`modelCode` | 绑车工具 > 车型库 > 用户确认 | 车型不确定时展示候选车型让用户确认。 |
| 登记信息 | `firstRegisterDate`、`chgOwnerFlag`、`transferDate` | 绑车工具 > 行驶证 OCR > 用户输入 | 初登日期缺失必须追问；过户信息不确定时追问。 |
| 使用属性 | `useNature`、`vehicleType`、`seatCount` | 绑车工具 > 行驶证 OCR > 用户输入 | 车辆用途、是否营运、座位数不确定时必须确认。 |
| 能源与规格 | `energyType`、`displacement`、`power`、`curbWeight` | 车型库 > 绑车工具 | 缺失时可先报价基础方案；保司拒绝时再补。 |
| 关系人 | `owner`、`applicant`、`insured` | 用户确认 > 历史 state | 默认三者一致；不一致时分别补齐姓名和证件。 |
| 联系方式 | `mobile`、`address` | 用户输入 > 历史 state | 创建订单或核保前必须补齐；纯报价阶段可延后。 |
| 险种方案 | `riskList`、保额、起保日期 | 用户选择 > 默认方案模板 | 用户只说“常规方案”时使用推荐方案模板。 |
| 搭售 | `planCode`、`productCode`、`comboCode` | 用户选择 > 保司配置 | 无搭售诉求时不传；不匹配时降级为不含搭售报价。 |

缺失字段追问策略：

- 一轮最多追问 3 个字段，优先问会阻断报价的字段。
- 可由绑车、OCR、车型库补齐的字段不先追问用户。
- 影响价格且不可推断的字段必须确认，例如城市、起保日期、商业险保额、是否过户。
- 强敏感信息只用于实时调用，不写入知识库、向量库和失败案例。

## 关系人规则

`stakeholderList` 固定生成三类角色：

| 角色 | 写入规则 |
| --- | --- |
| 车主 | 用户未声明不一致时，与投保人、被保人共用同一人信息。 |
| 投保人 | 默认与车主一致；若用户说“我帮别人买”，需要单独确认。 |
| 被保人 | 默认与车主一致；企业车、家庭成员车辆后续另建规则。 |

个人车 demo 默认使用个人身份证场景。企业车、组织机构证件、证件有效期和开户地址暂不展开，但在订单/核保前需要补齐。

## 险种构造规则

除交强险外，商业险编码在本 demo 中参照交强险结构构造，作为知识库和 Agent tool filling 的初步规则。`DEMO_*` 编码均为构造占位码，不是保司真实编码，严禁直接传入真实报价接口；接入真实接口时必须替换为保司字典。

| 险种 | `riskCode` | `riskName` | `clauseTypeCode` | 默认是否投保 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 交强险 | `PCR04` | 交强险 | `PCR0401` | 是 | 强制险，样例保额使用接口返回值。 |
| 机动车损失保险 | `DEMO_CAR_DAMAGE` | 车损险 | `DEMO_CAR_DAMAGE_CLAUSE` | 推荐 | 保障本车损失，新能源车可后续拆新能源条款。 |
| 第三者责任保险 | `DEMO_THIRD_PARTY` | 三者险 | `DEMO_THIRD_PARTY_CLAUSE` | 推荐 | 默认保额 300 万，可选 100/200/300/500 万。 |
| 车上人员责任保险-司机 | `DEMO_DRIVER_SEAT` | 司机座位险 | `DEMO_DRIVER_SEAT_CLAUSE` | 可选 | 默认每座 1 万，可选 1/2/5/10 万。 |
| 车上人员责任保险-乘客 | `DEMO_PASSENGER_SEAT` | 乘客座位险 | `DEMO_PASSENGER_SEAT_CLAUSE` | 可选 | 默认每座 1 万，座位数来自车辆信息。 |
| 医保外医疗费用责任险 | `DEMO_EXTRA_MEDICAL` | 医保外用药责任险 | `DEMO_EXTRA_MEDICAL_CLAUSE` | 推荐 | 依赖三者险或车上人员责任险。 |
| 附加法定节假日限额翻倍险 | `DEMO_HOLIDAY_DOUBLE` | 节假日翻倍险 | `DEMO_HOLIDAY_DOUBLE_CLAUSE` | 可选 | 依赖三者险，仅适合家庭自用车推荐。 |
| 道路救援服务 | `DEMO_ROAD_RESCUE` | 道路救援服务 | `DEMO_ROAD_RESCUE_CLAUSE` | 可选 | 属于增值服务或附加服务，按保司支持情况展示。 |

### 责任项构造

| 险种 | `kindCode` | `kindName` | `sumAmount` 规则 | 依赖/互斥 |
| --- | --- | --- | --- | --- |
| 交强险 | `PCR040101` | 机动车交通事故责任强制保险 | 接口返回或固定模板 | 无 |
| 车损险 | `DEMO_CAR_DAMAGE_KIND` | 机动车损失保险 | 车辆实际价值或保司车型定价 | 无 |
| 三者险 | `DEMO_THIRD_PARTY_KIND` | 第三者责任保险 | 默认 300 万 | 无 |
| 司机座位险 | `DEMO_DRIVER_SEAT_KIND` | 车上人员责任保险-司机 | 默认 1 万/座 | 无 |
| 乘客座位险 | `DEMO_PASSENGER_SEAT_KIND` | 车上人员责任保险-乘客 | 默认 1 万/座，乘客座位数为 `seatCount - 1` | 无 |
| 医保外用药责任险 | `DEMO_EXTRA_MEDICAL_KIND` | 附加医保外医疗费用责任险 | 默认跟随三者险保额档位 | 必须已投保三者险或座位险 |
| 节假日翻倍险 | `DEMO_HOLIDAY_DOUBLE_KIND` | 附加法定节假日限额翻倍险 | 跟随三者险 | 必须已投保三者险 |
| 道路救援 | `DEMO_ROAD_RESCUE_KIND` | 道路救援服务 | 不计保额或按次数 | 由保司支持决定 |

### 方案模板

### 交强险保额调整硬约束

- 交强险责任限额和费率口径由法规及保司规则确定，不能把用户的“交强险调高”直接转换为默认报价方案或可编辑 `sumAmount`。
- 用户表达“交强险调高、提高交强险额度、交强险多保一点”时，Agent 必须先澄清是否实际想提高商业三者险额度。
- 未得到用户确认前，不得写入默认 `coverage_plan`，不得调用报价工具。
- 展示口径：说明交强险额度通常不能由用户自行调高，并询问是否将三者险调整到 300 万或 500 万。

| 用户表达 | 构造方案 |
| --- | --- |
| “只买交强险” | 只传 `PCR04`，不传商业险和搭售。 |
| “基础方案” | 交强险 + 三者险 200 万。 |
| “常规方案” | 交强险 + 车损险 + 三者险 300 万 + 医保外用药责任险。 |
| “全面一点” | 交强险 + 车损险 + 三者险 500 万 + 司机/乘客座位险 + 医保外用药 + 道路救援。 |
| “不要车损” | 去掉 `DEMO_CAR_DAMAGE`，保留交强险和用户指定商业险。 |
| “三者 300 万” | 三者险 `sumAmount=3000000`，若未说明其他险种，则按基础方案补交强险。 |

## 搭售产品规则

搭售产品由 `companyId` 决定可选 `productCode` 和 `comboCode`。Agent 在构建报价方案时，应优先从结构化配置 `ext-sale-company-products.initial.json` 读取映射。

通用校验顺序：

1. 根据 `companyId` 查找 `company_product` 配置。
2. 校验 `productCode` 是否等于该保司配置的 `product_code`。
3. 将用户选择的销售中台计划代码 `P01` 至 `P06` 映射为保司可用 `comboCode`。
4. 若配置包含 `seat_count`，车辆座位数必须在支持范围内。
5. 若计划代码、产品代码、方案代码或座位数不匹配，降级为不含搭售报价，并解释原因。

当前样例的重点：

- `companyId=WBMK1000000` 的配置为 `product_code=PA2H`，支持 `P01` 至 `P05`，对应 `PA2H01` 至 `PA2H05`，座位数支持 `4,5,6,7`。
- 样例请求传入 `productCode=PA2F`、`comboCode=PA3F06`，与 `WBMK1000000` 的搭售配置不匹配。
- 样例返回 `disabledMsg=tying plan_code is empty`，说明主报价成功时搭售仍可能不可用。Agent 必须拆分主报价状态和搭售状态。

## 报价成功与状态流转

主报价成功的基础条件：

- `resultCode=000000`
- `resultMsg=成功`
- `responseData.basicInfo.totalPremium` 存在
- 至少一个 `riskList[].quoteNo` 存在

状态写入规则：

| state 字段 | 来源 |
| --- | --- |
| `quote_status` | 主报价成功写 `success`，失败写对应失败状态。 |
| `quote_total_premium` | `responseData.basicInfo.totalPremium`。 |
| `quote_expired_time` | `responseData.basicInfo.quoteExpiredTime`。 |
| `quote_no` | 优先取主险种 `riskList[].quoteNo`。 |
| `carrier` | 请求头 `companyId`。 |
| `risk_summary` | 根据 `riskList` 汇总险种、保额和保费。 |
| `tax_summary` | 根据 `vehicleTaxation` 汇总车船税。 |
| `ext_sale_status` | 根据搭售校验和返回原因单独写入。 |
| `underwriting_status` | 报价后核保状态，当前 demo 可写 `not_started`。 |
| `order_link_status` | 下单链接状态，只有报价有效且有 `quote_no` 时才允许创建。 |

报价成功后，用户要求“下单”“发链接”“继续投保”时，Agent 才能调用创建下单链接工具；若没有 `quote_no` 或报价已过期，应先重新报价。

## 失败码与恢复流程

失败码和状态机以 `quote-flow-and-failure-rules.md` 为唯一维护来源。本文只保留使用原则：

- 报价失败后先归一化失败码。
- 若失败码指向缺失字段，只追问对应字段。
- 若失败码指向可自动修正字段，例如保额档位或搭售方案，先给出修正建议。
- 若失败码指向保司限制，优先换保司或降级方案。
- 若失败码为系统异常，最多自动重试一次，避免重复轰炸接口。
- 每次失败都写入 `last_failure_reason`、`failed_fields`、`next_action` 和脱敏 trace。

## P1 方案质量规则

- 常规推荐方案优先解释“交强险 + 三者险 + 车损险 + 医保外用药责任险”的保障差异。
- 对价格敏感用户，推荐“交强险 + 三者险”，并说明不含车损险时本车损失不覆盖；不承诺一定更划算。
- 对新车、新能源车、贷款车，默认推荐车损险。
- 对家庭自用车，三者险默认推荐 300 万；一线城市或用户强调通勤风险时推荐 500 万。
- 对座位险，只有用户经常载人、网约/营运、家庭多人用车时主动推荐。
- 对搭售产品，只有配置匹配且不影响主报价解释时展示；不可用时不阻断主报价。

## P2 知识库治理规则

- 通用规则放在 `carrier=common`，保司差异放在具体保司目录。
- 结构化 JSON 按单个保司对象切片，每个 chunk 写入对应 `carrier`。
- 失败案例只保存“错误码 + 字段 + 原因 + 修复动作”，不保存原始报文。
- metadata 至少包含 `business_type`、`carrier`、`field_name`、`risk_code`、`kind_code`、`source`、`version`、`effective_from`、`priority`。
- 通用规则与保司规则冲突时，保司规则优先；同一保司多版本冲突时，生效期和版本较新的规则优先。

## 脱敏与入库限制

报价知识库只保存规则、字段含义、构造配置和脱敏后的案例结论。以下内容不得进入 Markdown、JSON、切片文本、向量库或历史失败原因原文：

- 真实车牌号
- 真实 VIN
- 真实发动机号
- 真实身份证号或其他证件号
- 真实姓名
- 手机号、地址、银行卡号
- 未脱敏的原始请求报文和原始返回报文

入库前应增加 PII 扫描；即使样例数据被标注为虚假，只要形态像个人信息，也按敏感信息处理。

## 外部参考

- 机动车交通事故责任强制保险属于强制险，公开资料显示交强险保险期间通常为一年，且最高责任限额和费率浮动有公开调整规则。
- 公开车险资料将商业车险归为车损险、第三者责任险、车上人员责任险等主险，以及医保外医疗费用责任险、节假日翻倍险、道路救援等附加险或服务。
- 公开资料还显示车险费率会受车辆种类、用途、新旧程度、行驶区域、排量、历史出险/违章等因素影响；本 demo 将这些因素抽象为参数完整性规则。
