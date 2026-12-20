#!/usr/bin/env python3
"""Pick a usable free model from the live catalog.

Prints JSON: {"provider": "...", "model": "..."} so the workflow can set
model.provider and model.default independently.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

CATALOG = Path(os.environ.get("FREE_MODELS_FILE", "free-models.json"))


def main() -> int:
    try:
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"catalog error: {exc}", file=sys.stderr)
        return 1

    models = [m for m in catalog.get("models") or [] if m.get("usable") and m.get("free")]
    # Prefer the model the bot already uses, routed through Kilo's free gateway.
    preferred = [
        m for m in models
        if m.get("provider") == "kilocode"
        and m.get("model") == "upstage/solar-mini-4-5-free"
    ]
    if not preferred:
        preferred = [m for m in models if m.get("provider") == "kilocode"]
    if not preferred:
        preferred = [m for m in models if m.get("provider") == "nous"]
    if not preferred:
        print("no usable free model", file=sys.stderr)
        return 2

    # Kilo's custom provider slug is configured by scripts/configure_free_catalog.py.
    if preferred[0].get("provider") == "kilocode":
        print(json.dumps({"provider": "free-kilocode", "model": preferred[0]["model"]}, ensure_ascii=False))
    else:
        print(json.dumps({"provider": "nous", "model": preferred[0]["model"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())