from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
import re
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional local dependency

    def load_dotenv() -> bool:
        return False


try:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from agent_core.react_agent import AutoInsuranceReActAgent
    from agent_core.observability import setup_observability
    from agent_core.state import UserStore
except ModuleNotFoundError:  # pragma: no cover - package import path
    from .agent_core.react_agent import AutoInsuranceReActAgent
    from .agent_core.observability import setup_observability
    from .agent_core.state import UserStore


USER_ID_PATTERN = re.compile(r"^\d{6}$")


def _message_requests_new_user(message: str) -> bool:
    lowered = message.lower()
    return "new user" in lowered or "new customer" in lowered or "新用户" in message


def _print_steps(steps) -> None:
    for index, step in enumerate(steps, start=1):
        print(f"Step {index}")
        print(f"Thought: {step.thought}")
        print(f"Action: {step.action}")
        print(f"Observation: {step.observation}")
        print()


def _print_trace_json(result) -> None:
    print(json.dumps({
        "status": result.status,
        "trace_id": result.trace_id,
        "error_type": result.error_type,
        "consultation_result": asdict(result.consultation_result) if result.consultation_result is not None else None,
        "steps": [
            {
                "action": step.action,
                "observation": step.observation,
                "business_action": step.business_action,
                "reason_code": step.reason_code,
            }
            for step in result.steps
        ],
        "execution_trace": result.execution_trace,
    }, ensure_ascii=False, allow_nan=False))


def _load_case_turns(path: Path) -> list[str]:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".jsonl":
        records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    else:
        data = json.loads(raw)
        records = data.get("turns", data) if isinstance(data, dict) else data
    turns: list[str] = []
    for item in records:
        if isinstance(item, str):
            turns.append(item)
        elif isinstance(item, dict):
            if isinstance(item.get("turns"), list):
                for nested in item["turns"]:
                    if isinstance(nested, str):
                        turns.append(nested)
                    elif isinstance(nested, dict):
                        message = nested.get("message") or nested.get("text") or nested.get("user")
                        if message:
                            turns.append(str(message))
                continue
            message = item.get("message") or item.get("text") or item.get("user")
            if message:
                turns.append(str(message))
    return turns


def main() -> None:
    load_dotenv()
    setup_observability()
    parser = argparse.ArgumentParser(description="Auto insurance ReAct agent demo")
    parser.add_argument("message", nargs="?", default="quote for plate HU-A12345")
    parser.add_argument("--session-id")
    parser.add_argument("--user-id", help="Six-digit user identity id, for example 123456.")
    parser.add_argument("--tenant-id", default=None, help="Trusted tenant identity; required unless AGENT_TENANT_ID is set.")
    parser.add_argument("--runtime-mode", choices=("production", "local", "test"), default=None,
                        help="local/test enables the explicit CLI adapter; production requires a gateway envelope.")
    parser.add_argument("--new-user", action="store_true", help="Create a new six-digit user id before chatting.")
    parser.add_argument("--interactive", action="store_true", help="Run a multi-turn loop with one Agent instance.")
    parser.add_argument("--case-file", type=Path, help="Replay a JSON or JSONL case file with one Agent instance.")
    parser.add_argument("--trace-json", action="store_true", help="Print the structured execution trace as JSON.")
    args = parser.parse_args()
    if args.runtime_mode:
        os.environ["AGENT_RUNTIME_MODE"] = args.runtime_mode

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
    if args.case_file:
        for turn_index, message in enumerate(_load_case_turns(args.case_file), start=1):
            print(f"Turn {turn_index}: {message}")
            if args.trace_json:
                _print_trace_json(agent.run_detailed(session_id, message, user_id=user_id, tenant_id=args.tenant_id))
            else:
                _print_steps(agent.run(session_id, message, user_id=user_id, tenant_id=args.tenant_id))
        return

    if args.interactive:
        print("Interactive mode. Type exit, quit, 退出, or Ctrl+Z/Ctrl+C to stop.")
        while True:
            try:
                message = input("> ")
            except (EOFError, KeyboardInterrupt):
                print()
                return
            if message.strip().lower() in {"exit", "quit"} or message.strip() == "退出":
                return
            if not message.strip():
                continue
            if args.trace_json:
                _print_trace_json(agent.run_detailed(session_id, message, user_id=user_id, tenant_id=args.tenant_id))
            else:
                _print_steps(agent.run(session_id, message, user_id=user_id, tenant_id=args.tenant_id))
        return

    if args.trace_json:
        _print_trace_json(agent.run_detailed(session_id, args.message, user_id=user_id, tenant_id=args.tenant_id))
    else:
        _print_steps(agent.run(session_id, args.message, user_id=user_id, tenant_id=args.tenant_id))


if __name__ == "__main__":
    main()
