#!/usr/bin/env python3
"""Pick a live-verified free model that does not require an API key.

Prints JSON: {"provider": "...", "model": "..."} so the workflow can set
model.provider and model.default independently.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from free_models import catalog_freshness_error, is_live_keyless_model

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

    models = [
        model for model in catalog.get("models") or []
        if is_live_keyless_model(model)
    ]
    if not models:
        print("no live-verified free model without an API key is available", file=sys.stderr)
        return 2

    models.sort(key=lambda model: (
        model.get("model") != "upstage/solar-mini-4-5-free",
        model.get("provider") != "kilocode",
        model.get("model", ""),
    ))
    selected = models[0]
    provider = str(selected.get("provider") or "")
    provider_name = "nous" if provider == "nous" else f"free-{provider}"
    print(json.dumps({"provider": provider_name, "model": selected["model"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())