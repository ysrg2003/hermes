#!/usr/bin/env python3
"""Render the generated free-model JSON catalog as a readable Markdown report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def render(catalog: dict) -> str:
    counts = catalog["counts"]
    lines = [
        "## Free model catalog",
        "",
        f"Models generated: {catalog['generated_at']}",
        f"Provider policies checked: {catalog.get('policy_checked_at', 'unknown')}",
        "",
        "Free status comes from each provider's live catalog/pricing metadata; `usable` is separate from zero-price eligibility. "
        "Most providers receive a live chat probe. Nous is catalog-checked only because this refresh has no Portal OAuth session. "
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
        f"- Free models: {counts['free']}",
        f"- Verified/usable with configured access: {counts['usable']}",
        "",
        "| Provider | Free | Usable |",
        "| --- | ---: | ---: |",
    ])
    by_provider = {}
    for model in catalog["models"]:
        row = by_provider.setdefault(model["provider"], {"free": 0, "usable": 0})
        row["free"] += 1
        if model.get("usable"):
            row["usable"] += 1
    for provider in sorted(by_provider):
        lines.append(f"| {provider} | {by_provider[provider]['free']} | {by_provider[provider]['usable']} |")

    lines.extend(["", "### Usable with configured access", ""])
    usable = [model for model in catalog["models"] if model.get("usable")]
    if usable:
        for model in usable:
            lines.append(
                f"- `{model['provider']}/{model['model']}` — "
                f"{model.get('verification', '')[:160]} "
                f"(verification: {model.get('verification_method', 'unknown')})"
            )
    else:
        lines.append("- none")

    lines.extend(["", "### Not usable now", ""])
    unavailable = [model for model in catalog["models"] if model.get("free") and not model.get("usable")]
    for model in unavailable[:40]:
        lines.append(
            f"- `{model['provider']}/{model['model']}` — "
            f"{model.get('verification', '')[:160]} "
            f"(verification: {model.get('verification_method', 'unknown')})"
        )
    if len(unavailable) > 40:
        lines.append(f"- … and {len(unavailable) - 40} more")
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
