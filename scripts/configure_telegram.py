#!/usr/bin/env python3
"""Persist Telegram credentials with Hermes' secure environment writer."""
from __future__ import annotations

import os

from hermes_cli.config import save_env_value_secure


def main() -> None:
    save_env_value_secure("TELEGRAM_BOT_TOKEN", os.environ["TELEGRAM_BOT_TOKEN"])
    save_env_value_secure("TELEGRAM_ALLOWED_USERS", os.environ["ALLOWED_CHAT_ID"])


if __name__ == "__main__":
    main()
