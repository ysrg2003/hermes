"""Smoke-test the chat API-key command without touching real credentials.

Run through the Hermes launcher after the /key patch is applied:

    hermes --run-module verify_api_keys

The test uses a temporary HERMES_HOME, disables network verification, and
asserts that the key is written to .env, hidden from /key list, and removable.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

from gateway.slash_commands_keys import GatewayKeyCommandsMixin


class _Source:
    platform = "telegram"
    chat_type = "dm"
    chat_id = "12345"
    user_id = "12345"


class _Event:
    def __init__(self, content: str) -> None:
        self.source = _Source()
        self.content = content

    def get_command_args(self) -> str:
        return self.content.split(None, 1)[1] if " " in self.content else ""


class _Runner(GatewayKeyCommandsMixin):
    def __init__(self) -> None:
        self._key_pending: dict = {}

    def _key_allowed(self, source) -> bool:
        return True


def _run(coro):
    return asyncio.run(coro)


def main() -> int:
    old_home = os.environ.get("HERMES_HOME")
    temp = tempfile.TemporaryDirectory(prefix="hermes-key-test-")
    os.environ["HERMES_HOME"] = temp.name
    os.environ["HERMES_KEY_VERIFY"] = "0"
    try:
        runner = _Runner()
        # Unbound calls keep the test independent of GatewayRunner construction.
        handle = GatewayKeyCommandsMixin._handle_key_command.__get__(runner, GatewayKeyCommandsMixin)
        pending_reply = GatewayKeyCommandsMixin._hm_pending_key_reply.__get__(runner, GatewayKeyCommandsMixin)

        start = _Event("/key openrouter")
        first = _run(handle(start))
        assert "الرسالة التالية" in first, first
        assert not Path(temp.name, ".env").exists() or "OPENROUTER_API_KEY" not in Path(temp.name, ".env").read_text()

        key = "sk-test-1234567890"
        second = _Event(key)
        stored = _run(pending_reply(second, second.source))
        assert "تم حفظ" in stored, stored
        assert key not in stored, stored
        env_path = Path(temp.name, ".env")
        assert env_path.exists(), ".env was not created"
        assert f"OPENROUTER_API_KEY={key}" in env_path.read_text(), "key not written to .env"

        listed = _run(handle(_Event("/key list")))
        assert "مضبوط" in listed, listed
        assert key not in listed, "key leaked in /key list"

        removed = _run(handle(_Event("/key remove openrouter")))
        assert "تم حذف" in removed, removed
        assert f"OPENROUTER_API_KEY={key}" not in env_path.read_text(), "key still present after remove"
        print("API key chat command OK (store/list/remove, no echo)")
        return 0
    finally:
        if old_home is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = old_home
        temp.cleanup()


if __name__ == "__main__":
    sys.exit(main())