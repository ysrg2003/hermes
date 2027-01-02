#!/usr/bin/env python3
"""Apply the live-verified free catalog to Hermes config.

Only models that passed a live chat probe with their required credentials become
selectable. Keyed providers without configured keys and OAuth-only models are omitted.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

ENDPOINTS = {
    "kilocode": {
        "name": "free-kilocode",
        # The workflow points this at the local relay, which strips Authorization
        # because Kilo rejects any bearer (including an empty one) with HTTP 401.
        "base_url": os.environ.get("KILO_BASE_URL", "https://ai-gateway.kilo.ai/api/v1"),
        "api_key_env": None,
    },
    "openrouter": {
        "name": "free-openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
    },
    "opencode": {
        "name": "free-opencode",
        "base_url": "https://opencode.ai/zen/v1",
        "api_key_env": "OPENCODE_ZEN_API_KEY",
    },
    "google": {
        "name": "free-google",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key_env": "GEMINI_API_KEY",
    },
    "cloudflare": {
        "name": "free-cloudflare",
        "base_url": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        "api_key_env": "CLOUDFLARE_API_TOKEN",
        "account_id_env": "CLOUDFLARE_ACCOUNT_ID",
    },
}


def load_catalog(path: Path) -> dict[str, Any]:
    import json

    from free_models import catalog_freshness_error

    catalog = json.loads(path.read_text(encoding="utf-8"))
    freshness_error = catalog_freshness_error(catalog)
    if freshness_error:
        raise ValueError(freshness_error)
    return catalog


def excluded_builtin_providers(provider_registry) -> list[str]:
    """Hide other built-ins from the free picker, but keep Hermes' own Nous Portal.

    Match on the substring so registry aliases (``nous``, ``nous-portal``,
    ``nousresearch``, ``nous_portal``) cannot accidentally hide the native
    OAuth provider from ``/model``.
    """
    return [
        str(provider) for provider in provider_registry
        if "nous" not in str(provider).lower()
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", default="free-models.json")
    parser.add_argument("--config", default=None)
    args = parser.parse_args()

    catalog_path = Path(args.catalog).expanduser()
    config_path = Path(args.config).expanduser() if args.config else Path(os.environ.get("HERMES_HOME", "~/.hermes")) / "config.yaml"
    if not catalog_path.exists():
        print(f"catalog not found: {catalog_path}", file=sys.stderr)
        return 1
    if not config_path.exists():
        print(f"config not found: {config_path}", file=sys.stderr)
        return 1

    try:
        from ruamel.yaml import YAML
    except Exception:
        print("ruamel.yaml is required (pip install ruamel.yaml)", file=sys.stderr)
        return 1

    try:
        catalog = load_catalog(catalog_path)
    except (OSError, ValueError) as exc:
        print(f"catalog error: {exc}", file=sys.stderr)
        return 1
    models_by_provider: dict[str, list[str]] = {}
    from free_models import has_model_credentials, is_live_verified_free_model

    for item in catalog.get("models") or []:
        if not is_live_verified_free_model(item) or not has_model_credentials(item, os.environ):
            continue
        provider = str(item.get("provider") or "")
        model = str(item.get("model") or "").strip()
        if provider and model:
            models_by_provider.setdefault(provider, [])
            if model not in models_by_provider[provider]:
                models_by_provider[provider].append(model)

    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    config = yaml.load(config_path.read_text(encoding="utf-8")) or {}

    existing = config.get("custom_providers")
    custom = list(existing) if isinstance(existing, list) else []
    custom = [entry for entry in custom if not (isinstance(entry, dict) and str(entry.get("name", "")).startswith("free-"))]

    added: list[str] = []
    for provider, spec in ENDPOINTS.items():
        model_ids = models_by_provider.get(provider) or []
        if not model_ids:
            continue
        account_id = os.environ.get(spec.get("account_id_env", ""), "")
        if spec.get("account_id_env") and not account_id:
            continue
        entry: dict[str, Any] = {
            "name": spec["name"],
            "base_url": spec["base_url"].format(account_id=account_id),
            "discover_models": False,
            "models": {model: {} for model in model_ids},
        }
        if spec["api_key_env"]:
            entry["api_key_env"] = spec["api_key_env"]
        if spec.get("extra_headers"):
            entry["extra_headers"] = dict(spec["extra_headers"])
        custom.append(entry)
        added.append(f"{spec['name']} ({len(model_ids)})")

    config["custom_providers"] = custom

    # Hide built-in providers from /model so only verified custom free rows remain.
    try:
        from hermes_cli.auth import PROVIDER_REGISTRY

        # Nous Portal is a first-party Hermes provider, not part of the
        # external free-model allowlist. Keep it available in /model.
        excluded = excluded_builtin_providers(PROVIDER_REGISTRY)
    except Exception:
        excluded = [
            "openai", "anthropic", "azure", "bedrock", "vertex", "google", "gemini",
            "openrouter", "kilocode", "opencode-zen", "opencode-go",
            "xai", "deepseek", "zai", "minimax", "kimi-coding", "qwen", "ollama",
            "lmstudio", "novita", "fireworks", "together", "perplexity", "cowrite",
        ]
        excluded = excluded_builtin_providers(excluded)
    model_catalog = config.get("model_catalog")
    if not isinstance(model_catalog, dict):
        model_catalog = {}
        config["model_catalog"] = model_catalog
    model_catalog["excluded_providers"] = excluded

    with config_path.open("w", encoding="utf-8") as handle:
        yaml.dump(config, handle)
    print(f"catalog: {catalog_path}")
    print(f"usable models: {sum(len(v) for v in models_by_provider.values())}")
    print(f"custom providers added: {', '.join(added) if added else 'none'}")
    print(f"excluded built-in providers: {len(excluded)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())