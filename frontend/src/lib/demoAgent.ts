export type Intent = "bind_vehicle" | "quote" | "send_order_link" | "query_policy";

export type AgentStep = {
  id: Intent;
  title: string;
  status: "done" | "active" | "waiting";
  message: string;
};

export const agentSteps: AgentStep[] = [
  {
    id: "bind_vehicle",
    title: "完善信息绑定车辆",
    status: "done",
    message: "已识别车牌、VIN、车主证件与行驶证影像，缺失项会进入补充问询。"
  },
  {
    id: "quote",
    title: "报价",
    status: "active",
    message: "根据车型、城市、保司规则和历史失败原因召回知识片段，生成多保司报价建议。"
  },
  {
    id: "send_order_link",
    title: "发送下单链接",
    status: "waiting",
    message: "报价确认后调用保司或中台接口生成支付/投保链接，并推送给用户。"
  },
  {
    id: "query_policy",
    title: "查保单",
    status: "waiting",
    message: "支持按手机号、车牌、证件号或订单号查询电子保单与承保状态。"
  }
];

export const mockMessages = [
  { role: "user", text: "我想给沪A12345续保，帮我看看今年怎么买。" },
  { role: "assistant", text: "可以。我先核验车辆和车主信息，再为你拉取可报价方案。" },
  { role: "assistant", text: "当前意图：报价。已召回 8 条产品规则、4 条保司字段映射、2 条历史失败原因。" }
] as const;
