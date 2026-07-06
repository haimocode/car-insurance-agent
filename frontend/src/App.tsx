import { Bot, Car, FileSearch, Link2, ShieldCheck, Sparkles } from "lucide-react";
import { agentSteps, mockMessages } from "./lib/demoAgent";

const iconMap = {
  bind_vehicle: Car,
  quote: Sparkles,
  send_order_link: Link2,
  query_policy: FileSearch
};

export function App() {
  return (
    <main className="appShell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brandMark">
            <ShieldCheck size={24} />
          </div>
          <div>
            <h1>车险AI智能助手</h1>
            <p>Agent Demo</p>
          </div>
        </div>

        <nav className="navList" aria-label="业务流程">
          {agentSteps.map((step) => {
            const Icon = iconMap[step.id];
            return (
              <button className={`navItem ${step.status}`} key={step.id} type="button" title={step.title}>
                <Icon size={18} />
                <span>{step.title}</span>
              </button>
            );
          })}
        </nav>
      </aside>

      <section className="workspace">
        <header className="topbar">
          <div>
            <p className="eyebrow">会话状态：Redis · 知识检索：Milvus/BGE-M3 · 工具协议：MCP</p>
            <h2>续保报价工作台</h2>
          </div>
          <button className="primaryAction" type="button">
            <Bot size={18} />
            模拟运行
          </button>
        </header>

        <div className="contentGrid">
          <section className="panel chatPanel" aria-label="Agent 对话">
            <div className="panelHeader">
              <h3>Agent 对话</h3>
              <span>intent: quote</span>
            </div>
            <div className="messages">
              {mockMessages.map((message, index) => (
                <div className={`message ${message.role}`} key={`${message.role}-${index}`}>
                  {message.text}
                </div>
              ))}
            </div>
            <div className="composer">
              <input value="上传行驶证并继续报价" readOnly aria-label="输入消息" />
              <button type="button">发送</button>
            </div>
          </section>

          <section className="panel" aria-label="当前报价">
            <div className="panelHeader">
              <h3>报价候选</h3>
              <span>3 家保司</span>
            </div>
            <div className="quoteList">
              {["平安产险", "人保财险", "太保产险"].map((company, index) => (
                <article className="quoteItem" key={company}>
                  <div>
                    <strong>{company}</strong>
                    <p>交强险 + 车损险 + 三者 300 万</p>
                  </div>
                  <span>¥{[4380, 4520, 4690][index]}</span>
                </article>
              ))}
            </div>
          </section>

          <section className="panel flowPanel" aria-label="MCP 工具链">
            <div className="panelHeader">
              <h3>MCP 工具链</h3>
              <span>Go Server</span>
            </div>
            {agentSteps.map((step) => (
              <div className="flowItem" key={step.id}>
                <span className={step.status} />
                <div>
                  <strong>{step.title}</strong>
                  <p>{step.message}</p>
                </div>
              </div>
            ))}
          </section>
        </div>
      </section>
    </main>
  );
}
