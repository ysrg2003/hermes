#!/usr/bin/env python3
"""Render the generated free-model JSON catalog as a readable Markdown report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from free_models import is_live_verified_free_model


def render(catalog: dict) -> str:
    models = [
        model for model in catalog.get("models") or []
        if is_live_verified_free_model(model)
    ]
    lines = [
        "## Live-verified free models",
        "",
        f"Models generated: {catalog['generated_at']}",
        f"Provider policies checked: {catalog.get('policy_checked_at', 'unknown')}",
        "",
        "Only models that are free and passed a live chat probe with configured credentials are included below. "
        "Kilo is restricted to Nemotron 3 Ultra (free) and Nemotron 3.5 Super VL (free). "
        "Keyed-provider models are omitted until their key is configured; Nous OAuth is not probed here. "
        "The active workflow rejects model catalogs older than 36 hours. Limits may vary by account and can change. "
        "See each linked provider policy for current details.",
        "",
        "### Provider access and quota policy",
        "",
        "| Provider | Free check | API key | Other access requirement | Quota / scope | Reset | On limit |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for provider, policy in sorted(catalog.get("provider_policies", {}).items()):
        key = "Yes" if policy["api_key_required"] else "No"
        source = f"[{provider}]({policy['source_url']})"
        quota_source = policy.get("quota_source_url")
        if quota_source and quota_source != policy["source_url"]:
            source += f" · [quota]({quota_source})"
        lines.append(
            f"| {source} | {policy['free_evidence']} | {key} | "
            f"{policy['auth_requirement']} | {policy['published_limit']} ({policy['quota_scope']}) | "
            f"{policy['reset_window']} — {policy['reset_timezone']} | {policy['on_limit']} |"
        )

    lines.extend([
        "",
        f"- Live-verified free models: {len(models)}",
        "",
        "| Provider | Live-verified models |",
        "| --- | ---: |",
    ])
    by_provider = {}
    for model in models:
        row = by_provider.setdefault(model["provider"], 0)
        by_provider[model["provider"]] = row + 1
    for provider in sorted(by_provider):
        lines.append(f"| {provider} | {by_provider[provider]} |")

    lines.extend(["", "### Live-verified free models", ""])
    if models:
        for model in models:
            lines.append(
                f"- `{model['provider']}/{model['model']}` — "
                f"{model.get('verification', '')[:160]} "
                f"(API key required: {'yes' if model.get('requires_key') else 'no'})"
            )
    else:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", default="free-models.json")
    parser.add_argument("--output", default="free-model-catalog.md")
    args = parser.parse_args()
    catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8"))
    Path(args.output).write_text(render(catalog), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
