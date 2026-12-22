#!/usr/bin/env python3
"""Pick a live-verified free model with its required credentials available.

Prints JSON: {"provider": "...", "model": "..."} so the workflow can set
model.provider and model.default independently.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from free_models import (
    catalog_freshness_error,
    has_model_credentials,
    is_live_verified_free_model,
)

CATALOG = Path(os.environ.get("FREE_MODELS_FILE", "free-models.json"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="select this exact verified catalog model")
    args = parser.parse_args(argv)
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
        if is_live_verified_free_model(model)
        and has_model_credentials(model, os.environ)
    ]
    if args.model:
        models = [model for model in models if model.get("model") == args.model]
    if not models:
        requested = f" matching {args.model}" if args.model else ""
        print(f"no live-verified free model{requested} is available with configured credentials", file=sys.stderr)
        return 2

    provider_priority = {"kilocode": 0, "google": 1, "cloudflare": 2, "openrouter": 3, "opencode": 4}
    kilo_priority = {
        "nvidia/nemotron-3-ultra-550b-a55b:free": 0,
        "nvidia/nemotron-3.5-super-vl:free": 1,
    }
    models.sort(key=lambda model: (
        provider_priority.get(model.get("provider"), 99),
        kilo_priority.get(model.get("model"), 99),
        model.get("model", ""),
    ))
    selected = models[0]
    provider = str(selected.get("provider") or "")
    provider_name = "nous" if provider == "nous" else f"free-{provider}"
    print(json.dumps({"provider": provider_name, "model": selected["model"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())