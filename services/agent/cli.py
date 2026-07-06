from __future__ import annotations

import argparse

from agent_core.react_agent import AutoInsuranceReActAgent


def main() -> None:
    parser = argparse.ArgumentParser(description="车险 ReAct AI 智能助手 demo")
    parser.add_argument("message", nargs="?", default="我想给沪A12345续保，帮我报价")
    parser.add_argument("--session-id", default="demo-session")
    args = parser.parse_args()

    agent = AutoInsuranceReActAgent()
    steps = agent.run(args.session_id, args.message)

    for index, step in enumerate(steps, start=1):
        print(f"Step {index}")
        print(f"Thought: {step.thought}")
        print(f"Action: {step.action}")
        print(f"Observation: {step.observation}")
        print()


if __name__ == "__main__":
    main()
