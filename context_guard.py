#!/usr/bin/env python3
"""Native context-branch guard for the Hermes Telegram runner.

Policy:
  < 60%  continue
  60-69% remind the user that branching is advisable
  >=70%  mandatory branch: write a handoff ledger, start a new branch,
         and continue there

The guard is deliberately dependency-free and testable.  Usage comes from
`hermes --usage-file` (input/output/total tokens) plus the model context limit.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

WARN_PERCENT = 60
BRANCH_PERCENT = 70


def percent(used: int, maximum: int) -> float:
    if maximum <= 0:
        return 0.0
    return max(0.0, min(100.0, used / maximum * 100.0))


def evaluate(used: int, maximum: int) -> str:
    value = percent(used, maximum)
    if value >= BRANCH_PERCENT:
        return "branch"
    if value >= WARN_PERCENT:
        return "remind"
    return "continue"


def evaluate_usage(usage: dict[str, Any], maximum: int) -> str:
    """Use the largest available usage count as the context pressure."""
    if not isinstance(usage, dict):
        return "continue"
    used = 0
    for key in ("input_tokens", "total_tokens", "total_including_auxiliary"):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            used = max(used, int(value))
    return evaluate(used, maximum)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def write_handoff(
    path: str | Path,
    *,
    chat_id: str | int,
    branch: int,
    usage: dict[str, Any],
    maximum: int,
    goal: str = "",
    current_step: str = "",
    decisions: list[str] | None = None,
    files: list[str] | None = None,
    next_step: str = "",
    blockers: list[str] | None = None,
) -> dict[str, Any]:
    record = {
        "branch": branch,
        "chat_id": str(chat_id),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "context_percent": round(percent(int(usage.get("input_tokens") or 0), maximum), 2),
        "usage": usage,
        "context_max": maximum,
        "goal": goal,
        "current_step": current_step,
        "decisions": decisions or [],
        "files": files or [],
        "next_step": next_step,
        "blockers": blockers or [],
        "note": "Continue from this handoff in the new branch; do not repeat completed steps.",
    }
    _write_json(Path(path), record)
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hermes 60/70 context-branch guard")
    sub = parser.add_subparsers(dest="command", required=True)

    ev = sub.add_parser("evaluate", help="print continue/remind/branch for token counts")
    ev.add_argument("--used", type=int, required=True)
    ev.add_argument("--max", dest="maximum", type=int, required=True)

    usage = sub.add_parser("usage", help="evaluate a Hermes --usage-file JSON")
    usage.add_argument("--usage-file", required=True)
    usage.add_argument("--max", dest="maximum", type=int, required=True)

    hand = sub.add_parser("handoff", help="write a branch handoff ledger")
    hand.add_argument("--path", required=True)
    hand.add_argument("--chat-id", required=True)
    hand.add_argument("--branch", type=int, default=1)
    hand.add_argument("--usage-file")
    hand.add_argument("--max", dest="maximum", type=int, default=0)
    hand.add_argument("--goal", default="")
    hand.add_argument("--current-step", default="")
    hand.add_argument("--next-step", default="")
    hand.add_argument("--decision", action="append", default=[])
    hand.add_argument("--file", action="append", default=[])
    hand.add_argument("--blocker", action="append", default=[])

    args = parser.parse_args(argv)

    if args.command == "evaluate":
        print(evaluate(args.used, args.maximum))
        return 0

    if args.command == "usage":
        try:
            usage_data = json.loads(Path(args.usage_file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(evaluate_usage(usage_data, args.maximum))
        return 0

    if args.command == "handoff":
        usage_data: dict[str, Any] = {}
        maximum = args.maximum
        if args.usage_file:
            try:
                usage_data = json.loads(Path(args.usage_file).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                usage_data = {}
        if not maximum:
            maximum = int(os.environ.get("CONTEXT_MAX_TOKENS", "0") or 0)
        if not maximum:
            print("error: --max or CONTEXT_MAX_TOKENS is required", file=sys.stderr)
            return 2
        record = write_handoff(
            args.path,
            chat_id=args.chat_id,
            branch=args.branch,
            usage=usage_data,
            maximum=maximum,
            goal=args.goal,
            current_step=args.current_step,
            decisions=args.decision,
            files=args.file,
            next_step=args.next_step,
            blockers=args.blocker,
        )
        print(json.dumps(record, ensure_ascii=False, indent=2, default=str))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
