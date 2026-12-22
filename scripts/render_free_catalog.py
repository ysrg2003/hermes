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
    verified_by_provider: dict[str, int] = {}
    for model in models:
        provider = str(model.get("provider") or "")
        verified_by_provider[provider] = verified_by_provider.get(provider, 0) + 1
    candidate_counts = catalog.get("free_candidate_counts")
    if not isinstance(candidate_counts, dict):
        candidate_counts = dict(verified_by_provider)
    providers = sorted(set(candidate_counts) | set(verified_by_provider))
    lines = [
        "## Live-verified free models",
        "",
        f"Models generated: {catalog['generated_at']}",
        f"Provider policies checked: {catalog.get('policy_checked_at', 'unknown')}",
        "",
        "Candidate counts include advertised models that pass each provider's free-eligibility rules; entries with "
        "unknown eligibility are excluded. A model is selectable only after it passes "
        "a live chat probe with the provider's required credentials. Kilo is restricted to Nemotron 3 Ultra (free) "
        "and Nemotron 3.5 Super VL (free); keyed-provider candidate counts remain visible before keys are configured. "
        "Nous OAuth is not probed here. "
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
        for label, field in (
            ("quota", "quota_source_url"),
            ("compatibility", "compatibility_source_url"),
            ("model API", "model_api_source_url"),
        ):
            extra_source = policy.get(field)
            if extra_source and extra_source != policy["source_url"]:
                source += f" · [{label}]({extra_source})"
        lines.append(
            f"| {source} | {policy['free_evidence']} | {key} | "
            f"{policy['auth_requirement']} | {policy['published_limit']} ({policy['quota_scope']}) | "
            f"{policy['reset_window']} — {policy['reset_timezone']} | {policy['on_limit']} |"
        )

    lines.extend([
        "",
        f"- Live-verified free models: {len(models)}",
        "",
        "| Provider | Free candidates | Live-verified models |",
        "| --- | ---: | ---: |",
    ])
    for provider in providers:
        candidates = max(0, int(candidate_counts.get(provider, verified_by_provider.get(provider, 0))))
        lines.append(f"| {provider} | {candidates} | {verified_by_provider.get(provider, 0)} |")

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
