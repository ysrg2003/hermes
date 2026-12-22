#!/usr/bin/env python3
"""Load configured provider keys into later GitHub Actions steps without logging values."""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROVIDER_KEY_ENV = (
    "OPENROUTER_API_KEY",
    "OPENCODE_ZEN_API_KEY",
    "GEMINI_API_KEY",
    "CLOUDFLARE_API_TOKEN",
)


def main() -> int:
    home = Path(os.environ["HERMES_HOME"])
    install = home / "hermes-agent"
    if not install.is_dir():
        print("Hermes install is unavailable; cannot read saved provider keys.", file=sys.stderr)
        return 1
    sys.path.insert(0, str(install))
    try:
        from hermes_cli.config_env_routing import read_env_setting
    except ImportError as exc:
        print(f"Hermes environment reader is unavailable: {type(exc).__name__}.", file=sys.stderr)
        return 1

    github_env = os.environ.get("GITHUB_ENV")
    if not github_env:
        print("GITHUB_ENV is unavailable; cannot pass provider keys to later steps.", file=sys.stderr)
        return 1

    available: list[str] = []
    exports: list[str] = []
    for name in PROVIDER_KEY_ENV:
        value = os.environ.get(name)
        if not value:
            try:
                value = read_env_setting(name)
            except Exception as exc:
                print(f"Could not read saved provider key {name}: {type(exc).__name__}.", file=sys.stderr)
                return 1
        if not value:
            continue
        value = str(value)
        if "\n" in value or "\r" in value:
            print(f"{name} contains a newline and cannot be exported safely.", file=sys.stderr)
            return 1
        masked = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::add-mask::{masked}")
        exports.append(f"{name}={value}\n")
        available.append(name)

    with Path(github_env).open("a", encoding="utf-8") as handle:
        handle.writelines(exports)
    print("Provider keys available to this run: " + (", ".join(available) or "none"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
