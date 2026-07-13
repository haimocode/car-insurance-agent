from __future__ import annotations

import argparse
import re

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional local dependency

    def load_dotenv() -> bool:
        return False


from agent_core.react_agent import AutoInsuranceReActAgent
from agent_core.observability import setup_observability
from agent_core.state import UserStore


USER_ID_PATTERN = re.compile(r"^\d{6}$")


def _message_requests_new_user(message: str) -> bool:
    lowered = message.lower()
    return "new user" in lowered or "new customer" in lowered or "新用户" in message


def main() -> None:
    load_dotenv()
    setup_observability()
    parser = argparse.ArgumentParser(description="Auto insurance ReAct agent demo")
    parser.add_argument("message", nargs="?", default="quote for plate HU-A12345")
    parser.add_argument("--session-id")
    parser.add_argument("--user-id", help="Six-digit user identity id, for example 123456.")
    parser.add_argument("--new-user", action="store_true", help="Create a new six-digit user id before chatting.")
    args = parser.parse_args()

    user_store = UserStore()
    if args.new_user or _message_requests_new_user(args.message):
        user = user_store.create()
        print(f"User ID: {user.user_id}")
        user_id = user.user_id
    else:
        if not args.user_id:
            parser.error("Please provide --user-id with a six-digit id, or use --new-user for a new user.")
        if not USER_ID_PATTERN.fullmatch(args.user_id):
            parser.error("--user-id must be exactly six digits.")
        user_id = args.user_id

    session_id = args.session_id or f"user-{user_id}"

    agent = AutoInsuranceReActAgent(user_store=user_store)
    steps = agent.run(session_id, args.message, user_id=user_id)

    for index, step in enumerate(steps, start=1):
        print(f"Step {index}")
        print(f"Thought: {step.thought}")
        print(f"Action: {step.action}")
        print(f"Observation: {step.observation}")
        print()


if __name__ == "__main__":
    main()
