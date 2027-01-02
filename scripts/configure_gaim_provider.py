#!/usr/bin/env python3
"""Add or replace the `gaim` custom provider in the Hermes config.

The Google AI Mode proxy exposes an OpenAI-compatible endpoint. This helper
records the per-block temporary Base URL and model so /model can list/select
it, without changing the bot's default model.
"""
import argparse
from pathlib import Path

from ruamel.yaml import YAML


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", default="google-ai-mode")
    args = parser.parse_args()

    path = Path(args.config)
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    config = yaml.load(path.read_text(encoding="utf-8")) or {}

    custom = config.get("custom_providers")
    custom = list(custom) if isinstance(custom, list) else []
    custom = [entry for entry in custom if not (isinstance(entry, dict) and entry.get("name") == "gaim")]
    custom.append(
        {
            "name": "gaim",
            "base_url": args.base_url.rstrip("/"),
            "api_key_env": "GAIM_API_KEY",
            "discover_models": False,
            "models": {args.model: {}},
        }
    )
    config["custom_providers"] = custom
    path.write_text(yaml.dump(config), encoding="utf-8")
    print(f"gaim provider configured: {args.base_url} (model {args.model})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())