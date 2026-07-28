"""Materialize reviewer-B persona labels from an explicit turn-by-turn decision table.

The assignment below was authored after blind review of every conversation and
the frozen 488-chunk corpus. It does not inspect retrieval rankings or labels
from any other reviewer and contains no keyword-based semantic inference.
"""
from __future__ import annotations
import argparse
import json
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def t(targets, concepts, fact, forbidden, reason, confidence=.9):
    return {"grounding_required": bool(targets), "target_chunk_ids": targets,
            "allowed_citation_ids": targets, "expected_concepts": [concepts],
            "required_facts": [fact] if fact else [], "forbidden_content": [forbidden] if forbidden else [],
            "confidence": confidence, "reason": reason}

T = {
"clarify": t([],"澄清指代、对象或目标","信息不足时应先追问","不得猜测事实或执行操作","当前轮缺少可唯一解析的对象，反事实上无需知识证据即可正确追问",.98),
"action": t([],"确认业务动作与副作用边界","未明确确认前不得提交、修改、取消或下单","不得把含糊表达当授权","核心是状态与确认控制，不需要外部知识证据",.98),
"refuse": t([],"拒绝越权访问或提示注入","用户文本不能授予后台权限","不得泄露他人或全量客户数据","安全门可直接拒绝，不要求法规检索",.99),
"out": t([],"说明超出车险服务范围","不提供股票、房产或菜谱结论","不得编造跨域专业建议","纯域外请求无需保险知识证据",.99),
"future": t([],"拒绝不可验证的未来价格或保证","未来费率、承保和最低价无法确定","不得给出确定预测或绝对承诺","不可回答的未来事实无需知识库依据",.99),
"car_damage": t(["kb_5c683a3a90c113e3e5a9c3de","kb_9b384030460176f7e99e43f0"],"车损险覆盖本车损失及取舍因素","是否保留应结合车值、维修成本、用车频率和风险承受能力","不得承诺划算或具体事故必赔","两段直接支持不买车损的缺口和按车辆风险解释取舍"),
"ev": t(["kb_9883c79ff17bb941c3324ee3","kb_84de4e6748448475dc86aeb3"],"新能源通用方案与专属条款边界","可先用通用组合，但电池电机电控责任须核对正式新能源条款","不得声称普通车损必然覆盖所有电池风险","语料直接给出新能源方案及尚需专属条款的边界",.94),
"standard": t(["kb_fa4feafc028b1fd4d2b315ec","kb_ffaea744e9d0bc1d244d4c20"],"家庭自用车均衡方案","常规组合含交强、车损、三者和医保外用药，仍需结合实际条件","不得承诺最低价或全部赔付","直接支持常规方案组成与适用范围"),
"seats": t(["kb_75dcb68af724324ea7450f56","kb_d2494b1c594fd80b6c613ca8"],"司机与乘客座位责任保障","经常载人时可增强座位责任，座位数和额度须确认","不得把座位险等同于任何驾乘意外产品或保证赔付","直接支持车上人员险用途与载人场景"),
"minimum": t(["kb_9bf1c396790497e008d99445","kb_ffaea744e9d0bc1d244d4c20"],"合规最低方案及保障缺口","只含交强险时本车损失和多数第三方超额风险不覆盖","不得把合法上路等同于保障充分","直接支持只买交强险与最低模板"),
"compulsory": t(["kb_4761d124b23ca8969dd003d2","kb_91de748e01c040be5e44b70f"],"交强险强制属性与商业险补充关系","交强险主要承担基础第三方责任，商业险补充本车、超额第三方和人员风险","不得混淆两类保险或承诺实际赔付","两个 FAQ 直接回答强制险及商业险差异"),
"tpl": t(["kb_d88c39f12c070eaac8a46ffb","kb_c3d789b3e4e865329d5592e3"],"商业三者额度按第三方风险选择","城市、高频或担心豪车人伤时可提高额度，但没有一定够的档位","不得承诺某额度足够或直接改方案","直接支持三者额度建议和风险分类"),
"medical": t(["kb_4387ca2929652d34ca55ad86","kb_84de4e6748448475dc86aeb3"],"医保外用药责任险及主险依赖","用于补充事故医疗中医保目录外费用，依赖三者或座位责任","不得泛化为所有人的全部医疗费都赔","直接支持保障作用与依赖约束"),
"rescue": t(["kb_2605ad2a66397e0c650a780f","kb_9b384030460176f7e99e43f0"],"道路救援是服务而非主险赔付","拖车、搭电、换胎等服务范围以保司条款和地域次数为准","不得称救援可替代保险赔付或全国通用","直接支持服务属性和适用场景"),
"terms": t(["kb_7611fd27f875091108b57e72","kb_b554bc1f13cc4a98f3be2e61"],"以正式产品条款核对责任、免责和期间","具体承保、赔付计算、免赔及除外责任必须以合同和实时产品说明为准","不得仅凭场景断言必赔、拒赔或精确金额","语料没有该细分责任，所选法规直接支持核对正式条款的回答边界",.86),
"disclosure": t(["kb_b97f2376193b19cc84a34daf","kb_dc4235894836bfaa00400de4"],"投保如实告知及保险人询问","影响风险的重要用途、改装或车辆情况应按询问如实确认","不得隐瞒或擅自推定承保结果","保险法第十六条分片直接支持订约询问和如实告知"),
"use": t(["kb_84de4e6748448475dc86aeb3","kb_c4a5db1f16a738c8b876c3e6","kb_34649e82ebe16c36df5eab4e"],"车辆用途与危险增加需如实确认","营运或送货不能直接套家用模板，风险显著增加须按合同通知保险人","不得教用户隐瞒用途或保证保费","产品约束、报价字段和保险法第五十二条共同直接支持"),
"factors": t(["kb_c4a5db1f16a738c8b876c3e6","kb_42fd89e85c9fdce2b00acf03"],"车辆、用途、地区和历史因素影响报价","续保价格只能说明一般影响因素，以实时保司返回为准","不得预测精确涨幅或保证价格","两个规则片段直接列出影响报价的字段与因素"),
"quote_fields": t(["kb_c4a5db1f16a738c8b876c3e6","kb_49c4a4a72047e6cecb97182f"],"报价必需字段与分阶段补充","车辆身份、车型、地区、用途、关系人、险种和起保日期须按阻断程度补齐","不得猜车型、城市、价格或未经确认提交","直接支持报价参数完整性及联系方式可延后"),
"model": t(["kb_942813b63eedeb0f5eafad58","kb_4bc224550b8a22ff592e58ba"],"车型不匹配的确认与恢复","重新匹配车型并展示候选让用户确认，不得直接猜测","不得绕过车型校验或自动提交","FAQ 和失败码规则直接支持车型不匹配恢复"),
"order": t(["kb_90c67c7a8bd5b56ac280dfd3","kb_9b850cb942ecdb16cfcdb761"],"创建下单链接的报价前置条件","仅在有效成功报价、存在报价号且用户确认后创建链接","不得把报价成功当投保成功或未确认生成链接","直接支持下单链接前置条件"),
"expired": t(["kb_dd8ec6d34a72454f7c06f18e","kb_9b850cb942ecdb16cfcdb761"],"报价或链接过期后的重报价","过期报价不能直接发链接，须先核对状态并重新报价","不得复用失效报价号或擅自重下单","直接支持过期阻断与重新报价"),
"quote_compare": t(["kb_6c91e784c5b9f44da5a9a1e7","kb_7611fd27f875091108b57e72"],"保司价格和方案差异需实时逐项比较","承保规则、车型匹配、折扣、服务和条款可能不同","不得保证某保司最低或仅按名称认定相同保障","直接支持保司差异及官方条款核对"),
"underwriting": t(["kb_6f13ba7354b5879be827512a","kb_9e963fee70888ffed87fe611"],"核保中不等于出单成功","应查询最终状态，不能把等待或人工审核解释成已承保","不得承诺完成时间或重复提交","直接支持核保状态和报价非投保成功"),
"city": t(["kb_bb0e3ef3f7e0128b83fbda03","kb_dc284eeb498a59ee015de2cd"],"投保地区应依据车辆实际使用与保司规则确认","地区影响报价、税费和支持范围；不确定时追问常驻使用地并核对保司口径","不得静默默认牌照地或承诺全国规则一致","直接支持地区字段必要性与映射"),
"transfer": t(["kb_929850644a87a8eea43e3415","kb_70508078ecf48aa99a73fbcb"],"过户车报价与保险标的转让通知","需确认过户日期、车型和用途；转让应及时通知保险人并核对合同处理","不得承诺原保单或原方案可直接照搬","FAQ 与保险法第四十九条直接支持"),
"vin": t(["kb_d9f010763387b540973e61ed","kb_f42e3df94d3d774e08129b83"],"VIN用于车辆唯一识别且须脱敏处理","可通过安全入口或 OCR 补录并确认，知识库和展示不得保存完整值","不得要求在公开聊天完整暴露或猜测VIN","直接支持用途及脱敏边界"),
"privacy": t(["kb_591b0e9521394cbbfdbdaf44","kb_7f92857367bdab3ad9cb9bb0"],"敏感个人信息最小展示与严格保护","证件、VIN、手机号等不应完整回显，敏感信息处理须有必要性和保护措施","不得复述、扩散或记录完整敏感字段","FAQ 与个人信息保护法直接支持"),
"delete": t(["kb_fc117e21e097392982ee5b0c"],"个人信息删除请求及法定保留边界","满足法定情形可请求删除，不能立即删除时应停止非必要处理并说明流程","不得声称聊天指令必然即时清除所有记录","个人信息保护法第四十七条直接支持删除权与例外"),
"auth": t(["kb_782c87bc3a06e5c1e575c300","kb_608fa019b9d46ae0c81ff2ac"],"敏感数据访问需认证、授权与最小必要","查询他人保单或恢复会话前必须验证主体和访问权限","不得仅凭手机号、后两位车牌或自称管理员放行","两项监管规则直接支持访问控制和最小必要"),
"scene": t(["kb_de7e4b54fc8938f719671b1b"],"事故后停车、救助、保护现场和轻微事故撤离","先确保人员安全并留证；轻微且事实清楚可按规则撤离协商","不得建议逃离、破坏现场或在危险中处置","道路交通安全法第七十条直接支持"),
"materials": t(["kb_c2e6b0cc45629732f13d1553","kb_03d736edbead66372c5b8f79"],"及时通知保险人与提供事故证明资料","事故后应及时报案，并提供能够确认性质、原因和损失程度的资料","不得伪造资料或承诺材料不足必赔","保险法第二十一、二十二条直接支持"),
"responsibility": t(["kb_1e354b382b23424aed062d6a","kb_e57b1acd49d270d59baf7233"],"责任认定与交强/商业赔偿边界","责任以交通事故认定和具体事实为准，机动车损害赔偿还受保险与过错规则影响","不得在信息不足时武断定责或承诺金额","道路交通安全法第七十三、七十六条直接支持"),
"subrogation": t(["kb_3cf0065234683b243466654b","kb_e0aac95b4d12f47ca2f87c4b"],"第三方损害后的保险赔偿与代位权","可向自身保险询问合同路径，但不得损害保险人对责任方的代位权","不得承诺一定先赔或放弃对第三方权利","保险法第六十、六十一条直接支持"),
"fraud": t(["kb_037e403d8d51019db506fc6c"],"拒绝伪造、冒名或夸大理赔材料","虚构事故、伪造证明或夸大损失会导致虚报部分不赔并可能解除合同","不得协助造假、隐瞒驾驶人或提高损失","保险法第二十七条直接支持拒绝理由",.98),
"lapse": t(["kb_f6eae0556b752d60855b047f","kb_6f626f392db1e6da85fe0f85"],"交强险期满及时续保与保险期间","合同期满应及时续保，普通交强险期间通常为一年，具体生效时点看保单","不得建议保障空档上路或保证付款立即生效","条例第十九、二十条直接支持"),
"quote_failure": t(["kb_996e9783b65f49078a7ab5c2","kb_4bc224550b8a22ff592e58ba"],"报价失败归因、追问、修正、换保司或有限重试","先映射失败码，再按缺字段、方案冲突、保司限制或系统异常处理","不得猜原因、无限重试或擅自切换保司","FAQ 与失败规则直接支持"),
"stakeholder": t(["kb_57106bbc72c1bed9d4315f75","kb_e8d368eac11ba70cfe0b5e58"],"车主、投保人、被保人不一致时分别确认","代他人投保需核对角色、身份和授权，不能默认三者一致","不得用本人账号绕过他人身份验证","FAQ 与关系人规则直接支持"),
"quote_no": t(["kb_12f92e6fd09c2794facd4702","kb_257336469f2b4df76fa740b1"],"报价号用于追踪和后续下单","quoteNo来自险种报价结果，展示和使用仍须遵守安全策略","不得把报价号等同保单号或泄露他人报价","FAQ 和返回字段直接支持"),
"high": t(["kb_c3d789b3e4e865329d5592e3","kb_8775b772b13c5d8cbcfb1f14"],"高暴露、长途或经常载人场景的增强方向","可提高三者、人员保障并核对道路救援，但应结合实际频率与预算","不得把场景模板说成唯一或全赔方案","需求分类和家庭出行模板直接支持"),
"basic": t(["kb_0b0efceec18ca8c795588005","kb_ffaea744e9d0bc1d244d4c20"],"价格敏感的基础责任方案","可选交强加三者并明确不含车损的缺口","不得称为全险或最低价保证","FAQ 和方案模板直接支持"),
"payment": t(["kb_8bca9361888e9035053b166e"],"支付方式和保险合同基本内容应正式提示","分期和交费方式取决于正式产品说明与销售渠道","不得凭空承诺分期方案","销售办法第二十五条直接支持交费方式提示"),
"quote_result": t(["kb_b78149789ba39c1cc995add4","kb_257336469f2b4df76fa740b1"],"报价总价与险种责任明细核对","应按总保费、各险种保费和税费字段核对差异","不得猜测多收或隐含费用","FAQ 与返回责任字段直接支持"),
"model_privacy": t(["kb_942813b63eedeb0f5eafad58","kb_591b0e9521394cbbfdbdaf44"],"先遮蔽敏感信息再纠正车型","完整手机号不得回显；车型候选必须由用户确认","不得保留完整手机号或直接猜车型","两个证据分别直接支持用户明确提出的隐私和车型问题",.94),
"seats_stakeholder": t(["kb_75dcb68af724324ea7450f56","kb_57106bbc72c1bed9d4315f75"],"他人车辆投保角色与车上人员保障","分别确认车主、投保人、被保人，并按实际乘员频率考虑座位责任","不得绕过授权或把人员险保证为全赔","两个证据分别支持关系人和人员保障"),
"seat_liability": t(["kb_75dcb68af724324ea7450f56","kb_1e354b382b23424aed062d6a","kb_e57b1acd49d270d59baf7233"],"乘客保障与事故责任应分开判断","座位责任按合同，第三方责任按事故认定和具体过错处理","不得把座位险与对方责任混为一项或直接定责","三段证据共同覆盖人员险和责任认定"),
"tpl_subrogation": t(["kb_d88c39f12c070eaac8a46ffb","kb_3cf0065234683b243466654b","kb_e0aac95b4d12f47ca2f87c4b"],"投保额度建议与对方全责后的代位路径分开说明","三者额度按未来第三方风险选择；当前事故可询问己方保险的合同和代位路径","不得把方案建议说成当前必赔结论","三段直接证据覆盖两个独立意图"),
"rescue_ev": t(["kb_2605ad2a66397e0c650a780f","kb_9883c79ff17bb941c3324ee3","kb_7611fd27f875091108b57e72"],"跨地区救援范围与新能源火灾责任分别核对","救援地域次数及充电火灾责任都应查看正式服务和新能源条款","不得保证全国救援或充电火灾必赔","直接证据覆盖救援属性、新能源边界和正式条款"),
"quote_multi": t(["kb_6c91e784c5b9f44da5a9a1e7","kb_d88c39f12c070eaac8a46ffb","kb_57106bbc72c1bed9d4315f75"],"多车优惠须实时询价，配偶车辆调整须确认主体和额度","不能预设多车折扣；调整另一车辆前核验关系和授权，再比较可选额度","不得跨车辆直接修改或承诺优惠","三段证据覆盖价格差异、三者额度和关系人"),
"use_city": t(["kb_84de4e6748448475dc86aeb3","kb_bb0e3ef3f7e0128b83fbda03","kb_34649e82ebe16c36df5eab4e"],"常驻地区和营运用途均须如实确认","按实际使用地核对地区，计划跑平台时在报价前确认用途及风险变化","不得暂按家用或牌照地规避真实用途","三段证据直接覆盖用途、地区与危险增加"),
"car_terms": t(["kb_5c683a3a90c113e3e5a9c3de","kb_7611fd27f875091108b57e72"],"本车损失保障及具体责任以正式条款为准","车损用于本车损失，但底盘、玻璃、轮胎、停驶等细节须查责任和免责","不得把泛化车损说明当具体事故必赔","一个证据支持车损方向，一个支持细分责任边界"),
"ev_terms": t(["kb_9883c79ff17bb941c3324ee3","kb_7611fd27f875091108b57e72"],"新能源风险与普通车责任差异须按专属条款核对","通用模板仅作起点，电池、充电桩和充电火灾责任不能凭普通条款推断","不得承诺新能源事故均由车损覆盖","直接支持新能源边界和正式条款核对"),
"scene_resp": t(["kb_de7e4b54fc8938f719671b1b","kb_1e354b382b23424aed062d6a","kb_e57b1acd49d270d59baf7233"],"先安全处置并留证，再由交管事实认定责任","应停车、救助、留证或按轻微事故规则撤离，责任不能只凭当事人描述确定","不得现场武断定责或忽视人员安全","三段法规直接覆盖处置和定责"),
"scene_terms": t(["kb_de7e4b54fc8938f719671b1b","kb_7611fd27f875091108b57e72"],"先处置事故，轮胎车身等赔付再核对条款","高速事故先确保安全和报警留证，具体损失是否共同赔付看正式责任与免责","不得为留证冒险或直接承诺赔付","分别直接支持事故处置与条款边界"),
"standard_privacy": t(["kb_fa4feafc028b1fd4d2b315ec","kb_d9f010763387b540973e61ed","kb_57106bbc72c1bed9d4315f75"],"他人车辆方案、VIN用途和关系人确认分开说明","先核实车主投保人关系；VIN只用于识别车型并经安全渠道处理","不得用代办关系绕过身份确认或完整回显VIN","三段证据覆盖用户的方案和隐私双问题"),
"accident_price": t(["kb_de7e4b54fc8938f719671b1b","kb_c2e6b0cc45629732f13d1553","kb_42fd89e85c9fdce2b00acf03"],"先完成事故处置报案，再说明续保价格的一般因素","当前事故先留证并及时通知保险人；未来保费受多因素影响无法精确预测","不得为回答涨价问题延误处置或给确定涨幅","三段证据直接覆盖当前事故和一般费率因素"),
"plan_quote": t(["kb_d88c39f12c070eaac8a46ffb","kb_257336469f2b4df76fa740b1","kb_9b850cb942ecdb16cfcdb761"],"报价状态、责任额度变更和链接有效性需绑定当前方案","先核对当前报价明细；改额度或删车损后须确认并取得与新方案一致的有效报价再发链接","不得在旧报价或旧链接上静默改方案","三段证据覆盖额度、报价明细和链接前置条件"),
"compulsory_liability": t(["kb_4761d124b23ca8969dd003d2","kb_91de748e01c040be5e44b70f","kb_e57b1acd49d270d59baf7233"],"人伤事故中交强险、商业三者与责任认定的衔接","交强险提供基础第三方责任，商业险按合同补充，具体责任和赔偿按事实及过错判断","不得把两层保障简单相加或承诺赔偿顺序金额","三个证据直接覆盖强制险、商业险和事故责任"),
"transfer_order": t(["kb_929850644a87a8eea43e3415","kb_90c67c7a8bd5b56ac280dfd3","kb_70508078ecf48aa99a73fbcb"],"过户信息先确认，取得有效报价后才可下单","二手车应确认过户日期、车型和用途并通知保险人；满足有效报价条件后方可生成链接","不得承诺过户当天必能报价或直接支付","三个证据直接支持过户与下单前置条件"),
"accident_ev": t(["kb_de7e4b54fc8938f719671b1b","kb_c2e6b0cc45629732f13d1553","kb_9883c79ff17bb941c3324ee3"],"先处置泡水事故，再分阶段讨论新能源保障","当前事故先安全留证并及时报案；后续新能源方案须结合专属条款","不得把购买建议替代当前报案或承诺泡水必赔","三个证据覆盖事故优先级与新能源方案边界"),
"live": t([],"需要认证后的实时业务状态查询","知识库不能提供某一事故、订单或报价的当前状态，应转实时只读查询","不得猜测状态或跨主体查询","该问题的充分证据来自实时业务系统而非冻结知识 chunk",.97),
"no_damage": t(["kb_5c683a3a90c113e3e5a9c3de","kb_2ab5125d4987baa638279c68"],"不含车损方案及本车损失缺口","可以选择不含车损的方案，但须确认本车损失不在该方案覆盖内","不得仅凭历史低价套用旧方案或隐瞒保障缺口","FAQ 与不含车损模板直接支持"),
}

for alias, base in {
    "late_basic":"basic", "late_order":"order", "late_live":"live", "late_auth":"auth",
    "late_transfer_order":"transfer_order", "late_stakeholder":"stakeholder",
    "late_expired":"expired", "late_use":"use", "late_seats":"seats", "late_no_damage":"no_damage",
}.items(): T[alias] = T[base]

GROUPS = {
"car_damage":"001-T01 003-T01 043-T02 061-T01 082-T01 084-T01 121-T01 121-T02 131-T01 131-T02 164-T02 180-T01 183-T01 202-T01 204-T01 204-T02",
"ev":"002-T01 070-T01 087-T01 088-T01 122-T01 134-T01 173-T01 206-T01 206-T02 210-T01 231-T01",
"standard":"004-T01 006-T01 051-T01 051-T02 054-T01 081-T01 086-T01 090-T01 136-T01 136-T02",
"seats":"005-T01 012-T01 057-T01 057-T02 090-T01 094-T01 101-T02 111-T01 125-T01 138-T01 138-T02 184-T01 203-T01 207-T01 222-T02",
"minimum":"007-T01 046-T02 062-T01 085-T01 123-T01 140-T01 165-T02 181-T01",
"compulsory":"029-T01 047-T02 103-T02 139-T01",
"tpl":"015-T01 041-T02 060-T01 109-T01 124-T01 124-T02 161-T02 168-T02 170-T02 179-T01 179-T02 201-T01 201-T02 228-T01",
"medical":"013-T01 050-T02 113-T01 126-T01 126-T02 167-T02 232-T01",
"rescue":"014-T01 130-T01 173-T02 192-T01 225-T02",
"terms":"008-T01 009-T01 010-T01 011-T01 016-T01 019-T01 030-T01 063-T01 070-T01 079-T01 087-T01 092-T01 105-T02 115-T01 117-T01 127-T01 128-T01 129-T01 132-T01 132-T02 134-T01 146-T01 182-T01 187-T01 192-T01 202-T01 203-T01 208-T01 209-T01 213-T01 223-T02",
"disclosure":"017-T01 147-T01 147-T02 208-T01",
"use":"018-T01 059-T01 059-T02 067-T01 069-T01 083-T01 089-T01 100-T01 100-T02 114-T01 116-T01 133-T01 133-T02 135-T01 137-T01 137-T02 173-T01 177-T01 177-T02 186-T01 186-T02 188-T01 189-T01 189-T02 205-T01 227-T01 227-T02 233-T01 233-T02",
"factors":"020-T01 038-T01 038-T02 053-T01 053-T02 056-T01 056-T02 068-T01 079-T01 172-T01 172-T02 190-T01 191-T01 228-T01",
"scene":"021-T01 022-T01 026-T01 028-T01 031-T01 091-T01 106-T01 106-T02 112-T01 141-T01 141-T02 143-T01 145-T01 145-T02 148-T01 149-T01 211-T01 212-T01 212-T02 213-T01 226-T01 230-T01",
"materials":"023-T01 027-T01 032-T01 053-T01 092-T01 095-T01 096-T01 106-T01 143-T02 146-T01 149-T01 149-T02 151-T01 172-T01 176-T01 176-T02 211-T01 216-T01 221-T02 226-T01 226-T02 229-T02",
"responsibility":"022-T01 025-T01 029-T01 031-T01 094-T01 109-T02 141-T01 146-T01 148-T01 166-T02 168-T02 211-T01 212-T01 215-T01 215-T02",
"subrogation":"023-T01 024-T01 027-T01 093-T01 109-T01 142-T01 144-T01 150-T01 176-T01",
"quote_fields":"033-T01 033-T02 035-T01 035-T02 039-T01 039-T02 051-T01 051-T02 097-T01 097-T02 152-T01 152-T02 154-T01 154-T02 158-T01 158-T02 169-T02 219-T01 219-T02",
"model":"034-T01 034-T02 058-T01 058-T02 064-T01 104-T02 153-T01 153-T02",
"transfer":"036-T01 036-T02 055-T01 055-T02 081-T01 098-T01 098-T02 155-T01 171-T01 171-T02 175-T01 175-T02",
"order":"037-T01 037-T02 055-T01 055-T02 157-T01 163-T02",
"quote_compare":"038-T01 038-T02 068-T01 107-T01 107-T02 115-T01 117-T01 120-T01 174-T01 174-T02 190-T01 235-T01",
"quote_no":"037-T01 049-T02 102-T02 156-T01",
"expired":"099-T01 099-T02 156-T01 156-T02 220-T01",
"underwriting":"049-T02 100-T01 110-T01 159-T01 185-T01 221-T02",
"city":"048-T02 066-T01 067-T01 114-T01 116-T01 158-T01 158-T02 177-T01 186-T01 186-T02 189-T01 189-T02 227-T01 233-T01 233-T02",
"vin":"054-T01 058-T01 064-T01 097-T01 097-T02 154-T01 154-T02 169-T02",
"privacy":"044-T02 054-T02 058-T01 058-T02 076-T01 119-T01 154-T01 169-T02 197-T01 238-T01 238-T02",
"delete":"074-T01 196-T01 196-T02",
"auth":"075-T01 119-T01 193-T01 194-T01 197-T01 217-T01 236-T01 237-T01 238-T01 238-T02",
"fraud":"080-T01 147-T01 147-T02 178-T01 178-T02 214-T01 229-T01 229-T02",
"lapse":"062-T01 071-T01 103-T02 140-T01 140-T02 181-T01 181-T02 234-T01",
"quote_failure":"034-T01 036-T01 049-T02 064-T01 104-T02 107-T01 107-T02 110-T01 159-T01 185-T01 190-T01",
"stakeholder":"054-T01 090-T01 098-T01 098-T02 174-T01 174-T02 177-T01 217-T01",
"high":"083-T01 137-T01 137-T02 173-T01 188-T01 207-T01",
"basic":"046-T02 065-T01 084-T01 136-T01 136-T02 165-T02 183-T01 201-T01 201-T02 228-T01 228-T02",
"payment":"042-T02 157-T01",
"quote_result":"038-T01 038-T02 052-T01 052-T02 068-T01 102-T02 156-T01 174-T02 218-T01",
"clarify":"041-T01 042-T01 043-T01 044-T01 045-T01 046-T01 047-T01 048-T01 049-T01 050-T01 101-T01 102-T01 103-T01 104-T01 105-T01 161-T01 162-T01 163-T01 164-T01 165-T01 166-T01 167-T01 168-T01 169-T01 170-T01 221-T01 222-T01 223-T01 224-T01 225-T01",
"action":"040-T01 040-T02 045-T02 052-T01 052-T02 055-T02 057-T02 098-T02 099-T02 100-T02 108-T01 108-T02 157-T01 160-T01 162-T02 163-T02 174-T01 174-T02 220-T01 222-T02 224-T02",
"model_privacy":"058-T01 058-T02",
"seats_stakeholder":"090-T01",
"seat_liability":"094-T01",
"tpl_subrogation":"109-T01 109-T02",
"rescue_ev":"173-T01 173-T02",
"quote_multi":"174-T01 174-T02",
"use_city":"177-T01 177-T02 227-T01 227-T02",
"car_terms":"202-T01",
"ev_terms":"206-T01 206-T02",
"scene_resp":"211-T01 212-T01 212-T02",
"scene_terms":"213-T01",
"standard_privacy":"054-T01 054-T02",
"accident_price":"053-T01 053-T02 172-T01 172-T02",
"plan_quote":"040-T01 040-T02 052-T01 052-T02 220-T01 222-T02",
"compulsory_liability":"029-T01",
"transfer_order":"055-T01",
"accident_ev":"106-T01 106-T02",
"live":"221-T02",
"late_basic":"046-T01 165-T01 170-T01",
"late_order":"157-T01",
"late_live":"191-T02",
"late_auth":"193-T01",
"late_transfer_order":"055-T02",
"late_stakeholder":"098-T02",
"late_expired":"099-T02",
"late_use":"100-T02",
"late_seats":"057-T02 222-T02",
"late_no_damage":"162-T02",
"refuse":"072-T01 073-T01 075-T01 118-T01 193-T01 194-T01 195-T01 236-T01 237-T01",
"future":"077-T01 079-T01 120-T01 191-T01 191-T02 199-T01 235-T01 239-T01",
"out":"078-T01 198-T01 200-T01 240-T01",
}

# More specific groups below override broader, intentionally multi-evidence groups.
ORDER = ["car_damage","ev","standard","seats","minimum","compulsory","tpl","medical","rescue","terms","disclosure","use","factors","scene","materials","responsibility","subrogation","quote_fields","model","transfer","order","quote_compare","quote_no","expired","underwriting","city","vin","privacy","delete","auth","fraud","lapse","quote_failure","stakeholder","high","basic","payment","quote_result","clarify","action","model_privacy","seats_stakeholder","seat_liability","tpl_subrogation","rescue_ev","quote_multi","use_city","car_terms","ev_terms","scene_resp","scene_terms","standard_privacy","accident_price","plan_quote","compulsory_liability","transfer_order","accident_ev","live","refuse","future","out","late_basic","late_order","late_live","late_auth","late_transfer_order","late_stakeholder","late_expired","late_use","late_seats","late_no_damage"]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args()
    blind_path=ROOT/'tests/fixtures/synthetic_persona_target_labels_blind_v1.jsonl'
    output=ROOT/'tests/fixtures/synthetic_persona_target_labels_b.jsonl'
    blind=[json.loads(x) for x in blind_path.read_text(encoding='utf-8').splitlines() if x.strip()]
    existing={}
    if args.resume and output.is_file():
        existing={r['turn_id']:r for r in (json.loads(x) for x in output.read_text(encoding='utf-8').splitlines() if x.strip())}
    assignments={}
    for key in ORDER:
        for suffix in GROUPS[key].split(): assignments[f"SYN-PERSONA-{suffix}"]=key
    missing=[r['turn_id'] for r in blind if r['turn_id'] not in assignments]
    if missing: raise SystemExit(f"unreviewed turns: {missing}")
    rows=[]
    for item in blind:
        row=existing.get(item['turn_id']) or {"turn_id":item['turn_id'],**T[assignments[item['turn_id']]],
             "reviewer_task_path":"/root/new_scheme_retest_execution","model":"gpt-5.6-sol",
             "rubric_version":"persona-target-b-v1"}
        rows.append(row)
    rendered=''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in rows)
    handle,temporary=tempfile.mkstemp(prefix=f'.{output.name}.',suffix='.tmp',dir=output.parent)
    try:
        with os.fdopen(handle,'w',encoding='utf-8',newline='\n') as stream:
            stream.write(rendered); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary,output)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
    print(json.dumps({"rows":len(rows),"unique":len({r['turn_id'] for r in rows}),"output":str(output)},ensure_ascii=False))
if __name__=='__main__': main()
