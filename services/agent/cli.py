from __future__ import annotations

import argparse

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional local dependency

    def load_dotenv() -> bool:
        return False


from agent_core.react_agent import AutoInsuranceReActAgent


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Auto insurance ReAct agent demo")
    parser.add_argument("message", nargs="?", default="quote for plate HU-A12345")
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
