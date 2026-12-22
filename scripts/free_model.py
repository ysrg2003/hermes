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

from free_models import catalog_freshness_error

CATALOG = Path(os.environ.get("FREE_MODELS_FILE", "free-models.json"))


def main() -> int:
    try:
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"catalog error: {exc}", file=sys.stderr)
        return 1

    freshness_error = catalog_freshness_error(catalog)
    if freshness_error:
        print(f"catalog error: {freshness_error}", file=sys.stderr)
        return 1

    models = [m for m in catalog.get("models") or [] if m.get("usable") and m.get("free")]
    # The agreed path is Nous OAuth login (no API key). Kilo is a custom gateway
    # that requires an API key, so it must never be the default or a fallback.
    preferred = [m for m in models if m.get("provider") == "nous"]
    if not preferred:
        print("no usable Nous free model; /login is required (refusing Kilo API-key fallback)", file=sys.stderr)
        return 2

    print(json.dumps({"provider": "nous", "model": preferred[0]["model"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())