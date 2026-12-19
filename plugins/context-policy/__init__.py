"""Context policy plugin for Hermes.

Hermes already owns context compression and session rotation/handoff.  This
plugin only adds the 60% user-facing reminder; the 70% branch/rotation is left
to Hermes' native compression engine so the behavior is not duplicated.
"""

from __future__ import annotations

import os
from typing import Any

WARN_PERCENT = int(os.environ.get("CONTEXT_WARN_PERCENT", "60") or 60)
BRANCH_PERCENT = int(os.environ.get("CONTEXT_BRANCH_PERCENT", "70") or 70)
CONTEXT_MAX_TOKENS = int(os.environ.get("CONTEXT_MAX_TOKENS", "0") or 0)
FIXED_OVERHEAD_TOKENS = int(os.environ.get("CONTEXT_OVERHEAD_TOKENS", "20000") or 20000)


def _message_text(message: Any) -> str:
    if isinstance(message, str):
        return message
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)
    return ""


def _approx_context_tokens(messages: list[Any]) -> int:
    # chars/4 is a rough estimate; Hermes' real compressor uses provider usage.
    # The fixed overhead approximates system prompt/tools/memory.
    total = FIXED_OVERHEAD_TOKENS
    for message in messages:
        total += len(_message_text(message)) // 4
    return total


def _action(percent: int) -> str | None:
    if percent >= BRANCH_PERCENT:
        return "branch"
    if percent >= WARN_PERCENT:
        return "remind"
    return None


def _on_pre_llm_call(**kwargs: Any) -> dict[str, str] | None:
    if CONTEXT_MAX_TOKENS <= 0:
        return None
    try:
        history = kwargs.get("conversation_history") or []
        if not isinstance(history, list):
            return None
        used = _approx_context_tokens(history)
        percent = int(max(0, min(100, used / CONTEXT_MAX_TOKENS * 100)))
        action = _action(percent)
        if action == "branch":
            return {
                "context": (
                    f"Context is at about {percent}% (mandatory branch threshold). "
                    "Start a clean branch/continue from a handoff; do not silently keep "
                    "accumulating the same transcript. Hermes' native compression/rotation "
                    "owns the actual branch/handoff. Handoff must include: goal, decisions, "
                    "constraints, exact facts/numbers, files/commands, next steps, open "
                    "questions, and sources. Use todo/memory/session_search; do not invent "
                    "facts; cite or verify critical claims; say unknown/ask when needed."
                )
            }
        if action == "remind":
            return {
                "context": (
                    f"Context is at about {percent}% (remind threshold). "
                    "Branching is recommended to preserve quality and avoid hallucination; "
                    "the user can start a clean branch when appropriate. Use todo/memory/"
                    "session_search, preserve exact facts, and do not invent or guess; "
                    "verify critical claims or ask when information is missing."
                )
            }
    except Exception:
        # Hooks must fail open; never break the turn because of context estimation.
        return None
    return None


def register(ctx) -> None:
    ctx.register_hook("pre_llm_call", _on_pre_llm_call)
