#!/usr/bin/env python3
"""Build the live catalog of free models that pass inference checks.

The catalog is data, not a hardcoded list: every run re-fetches the public
model lists, keeps only free chat models, and verifies each candidate using
the credentials available for its provider. Kilo candidates are allowlisted
because only its two named free offers belong in this catalog.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

KILO_URL = "https://ai-gateway.kilo.ai/api/v1/models"
KILO_CHAT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
OPENROUTER_CHAT = "https://openrouter.ai/api/v1/chat/completions"
OPENCODE_URL = "https://opencode.ai/zen/v1/models"
OPENCODE_CHAT = "https://opencode.ai/zen/v1/chat/completions"
GOOGLE_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GOOGLE_CHAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
CF_MODELS_URL = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/models/search"
CF_CHAT_URL = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions"
CF_PRICING_URL = "https://developers.cloudflare.com/workers-ai/platform/pricing/"
CF_PAID_MODELS = {
    "@cf/moonshotai/kimi-k2.6",
    "@cf/moonshotai/kimi-k2.7-code",
    "@cf/zai-org/glm-5.2",
    "@cf/zai-org/glm-5.3",
    "@cf/zai-org/glm-5.3-flash",
    "@cf/deepseek-ai/deepseek-v4-flash-0731",
    "@cf/deepseek-ai/deepseek-v4.1-flash-1017",
    "@cf/deepseek-ai/deepseek-v4.1-flash-1214",
    "@cf/deepseek-ai/deepseek-v4-pro-0813",
    "@cf/thinkingmachines/inkling-2-small",
}
GOOGLE_AI_STUDIO_FREE_MODELS = {
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
}
NOUS_URL = "https://inference-api.nousresearch.com/v1/models"
GOOGLE_AI_STUDIO_PRICING = "https://aistudio.google.com/docs/pricing"
MAX_CATALOG_AGE = timedelta(hours=36)
MAX_PICKER_CANDIDATE_SAMPLES = 5
KILO_ALLOWED_FREE_MODELS = {
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
}
LIVE_CHAT_VERIFICATION_METHOD = "live chat response with nonempty assistant text"

PROVIDER_POLICIES = {
    "kilocode": {
        "free_evidence": "Live model catalog marks the entry free or reports zero prices; positive price dimensions are rejected",
        "api_key_required": False,
        "auth_requirement": "No API key for anonymous free-model access; signed-in account optional",
        "quota_scope": "Shared free-model allowance per account when signed in, or per source IP when anonymous",
        "published_limit": "Not published",
        "reset_window": "Not published",
        "reset_timezone": "Not published",
        "on_limit": "HTTP 429; do not retry immediately. Honor Retry-After if returned; otherwise fall back to another provider and retry later.",
        "source_url": "https://kilo.ai/docs/gateway/usage-and-billing",
        "quota_source_url": "https://kilo.ai/docs/gateway/models-and-providers",
    },
    "openrouter": {
        "free_evidence": "Live model catalog reports zero for every published price dimension",
        "api_key_required": True,
        "api_key_env": "OPENROUTER_API_KEY",
        "auth_requirement": "OpenRouter API key",
        "quota_scope": "Account-wide across free models",
        "published_limit": "50 free-model requests/day by default; 1,000/day after at least $10 in credits have been purchased",
        "reset_window": "Daily",
        "reset_timezone": "UTC midnight",
        "on_limit": "Honor Retry-After when present; otherwise wait for UTC midnight or select another provider. Do not retry in a tight loop.",
        "source_url": "https://openrouter.ai/docs/faq",
        "quota_source_url": "https://openrouter.ai/docs/client-sdks/typescript/models/freemodeldailyrequests",
    },
    "opencode": {
        "free_evidence": "Live Zen catalog reports zero for all published model cost dimensions",
        "api_key_required": True,
        "api_key_env": "OPENCODE_ZEN_API_KEY",
        "auth_requirement": "OpenCode Zen API key",
        "quota_scope": "Account/provider; exact free-model quota scope not published",
        "published_limit": "Free offers are listed, but no fixed request allowance is published",
        "reset_window": "Not published",
        "reset_timezone": "Not published",
        "on_limit": "Honor Retry-After when present; otherwise back off and fall back to another provider. Do not assume a reset time.",
        "source_url": "https://opencode.ai/docs/zen/",
    },
    "google": {
        "free_evidence": "Google AI Studio model pages mark selected Gemini models Free of charge on the free tier",
        "api_key_required": True,
        "api_key_env": "GEMINI_API_KEY",
        "auth_requirement": "Google AI Studio Gemini API key",
        "quota_scope": "Per Google Cloud project and model; quotas vary by model and account tier",
        "published_limit": "Consult the current Google AI Studio rate-limit page; no single provider-wide allowance",
        "reset_window": "Model-specific rate limits; do not assume a universal reset interval",
        "reset_timezone": "Not published as a provider-wide window",
        "on_limit": "Honor Retry-After when present; otherwise back off and check the AI Studio project quota. Do not retry in a tight loop.",
        "source_url": GOOGLE_AI_STUDIO_PRICING,
        "quota_source_url": "https://ai.google.dev/gemini-api/docs/rate-limits",
    },
    "cloudflare": {
        "free_evidence": "Shared 10,000-Neuron/day allowance; only explicit free/non-paid metadata is accepted. Paid/premium IDs or markers and unknown eligibility are excluded; the search API may not expose eligibility for every model.",
        "api_key_required": True,
        "api_key_env": "CLOUDFLARE_API_TOKEN",
        "auth_requirement": "Cloudflare API token with Workers AI Read and Edit permissions, plus the account ID repository variable",
        "quota_scope": "Shared across Workers AI models per account",
        "published_limit": "10,000 Neurons/day at no charge; further usage on Workers Paid costs $0.011 per 1,000 Neurons",
        "reset_window": "Daily",
        "reset_timezone": "UTC midnight",
        "on_limit": "Workers Free requests fail after the daily allowance is exhausted; wait until 00:00 UTC. Workers Paid bills usage above the allowance at $0.011 per 1,000 Neurons.",
        "source_url": CF_PRICING_URL,
        "quota_source_url": "https://developers.cloudflare.com/workers-ai/get-started/rest-api/",
        "compatibility_source_url": "https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/",
        "model_api_source_url": "https://developers.cloudflare.com/api/typescript/resources/ai/subresources/models/methods/list/",
    },
    "nous": {
        "free_evidence": "Live model catalog uses a :free model ID or reports zero input/output prices",
        "api_key_required": False,
        "auth_requirement": "Hermes/Nous Portal OAuth login (not a provider API key)",
        "quota_scope": "Nous account/tier; public free-tier quota scope not documented",
        "published_limit": "No fixed free-tier request allowance published for this endpoint",
        "reset_window": "Not published",
        "reset_timezone": "Not published",
        "on_limit": "Honor Retry-After when present; otherwise back off and wait for provider recovery. Do not assume a reset time.",
        "source_url": "https://hermes-agent.nousresearch.com/docs/user-guide/configuring-models",
    },
}


def _get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "hermes-free-models/1", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def _json(url: str, **kw: Any) -> Any:
    return json.loads(_get(url, **kw))


def _num(value: Any) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return -1.0


def _has_positive_price(value: Any) -> bool:
    """Whether any numeric field in a provider pricing object is greater than zero."""
    if isinstance(value, dict):
        return any(_has_positive_price(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_positive_price(item) for item in value)
    parsed = _num(value)
    return parsed > 0


def catalog_freshness_error(catalog: dict[str, Any], *, now: datetime | None = None) -> str | None:
    """Return a fail-closed error when model pricing/availability evidence is stale."""
    generated_at = catalog.get("generated_at")
    if not isinstance(generated_at, str) or not generated_at.strip():
        return "catalog is missing generated_at; refresh it before using free models"
    try:
        timestamp = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    except ValueError:
        return "catalog generated_at is invalid; refresh it before using free models"
    if timestamp.tzinfo is None:
        return "catalog generated_at must include a timezone; refresh it before using free models"
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    age = reference.astimezone(timezone.utc) - timestamp.astimezone(timezone.utc)
    if age < timedelta(minutes=-5):
        return "catalog generated_at is in the future; refresh it before using free models"
    if age > MAX_CATALOG_AGE:
        hours = age.total_seconds() / 3600
        return f"catalog is {hours:.1f} hours old (maximum {MAX_CATALOG_AGE.total_seconds() / 3600:.0f}); refresh before using free models"
    return None


def is_live_verified_free_model(item: dict[str, Any]) -> bool:
    return bool(
        item.get("free")
        and item.get("usable")
        and item.get("verified")
        and item.get("verification_method") == LIVE_CHAT_VERIFICATION_METHOD
    )


def has_model_credentials(item: dict[str, Any], environment: dict[str, str]) -> bool:
    if not item.get("requires_key"):
        return True
    env_name = str(item.get("api_key_env") or "")
    return bool(env_name and environment.get(env_name))


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: float = 25) -> tuple[bool, str]:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "hermes-free-models/1", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data = json.loads(response.read() or b"{}")
        if response.status >= 300:
            return False, f"HTTP {response.status}"
        choices = data.get("choices") or []
        if not choices:
            return False, "no choices"
        message = choices[0].get("message") or {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            finish_reason = choices[0].get("finish_reason") or "unknown"
            message_fields = ",".join(sorted(message))
            return False, (
                f"empty response content (finish_reason={finish_reason}; "
                f"message_fields={message_fields or 'none'})"
            )
        return True, content[:80]
    except urllib.error.HTTPError as exc:
        detail = f"HTTP {exc.code}"
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        should_retry = exc.headers.get("x-should-retry") if exc.headers else None
        if retry_after:
            detail += f"; Retry-After={retry_after}"
        if should_retry:
            detail += f"; x-should-retry={should_retry}"
        return False, detail
    except Exception as exc:
        return False, str(exc)[:160]


def _text_only(item: dict[str, Any]) -> bool:
    arch = item.get("architecture") or {}
    outputs = arch.get("output_modalities") or []
    if outputs:
        return "text" in outputs
    if item.get("type") not in (None, "chat"):
        return False
    mods = item.get("modalities") or {}
    outs = mods.get("output") if isinstance(mods, dict) else None
    return not outs or "text" in outs


def _tools(item: dict[str, Any]) -> bool:
    params = item.get("supported_parameters") or []
    return "tools" in params or "tool_choice" in params


def _kilo_models() -> list[dict[str, Any]]:
    raw = _json(KILO_URL).get("data", [])
    out = []
    for item in raw:
        pricing = item.get("pricing") or {}
        model_id = str(item.get("id") or "")
        if model_id not in KILO_ALLOWED_FREE_MODELS:
            continue
        free = bool(item.get("isFree")) or (
            _num(pricing.get("prompt")) == 0 and _num(pricing.get("completion")) == 0
        )
        if not free or _has_positive_price(pricing) or not _text_only(item):
            continue
        if _num(pricing.get("request")) > 0:
            continue
        out.append({
            "provider": "kilocode",
            "model": model_id,
            "source": "kilo",
            "url": "https://kilo.ai/docs/gateway/models-and-providers",
            "free": True,
            "chat": True,
            "tools": _tools(item),
            "requires_key": False,
            "pricing": pricing,
        })
    return out


def _openrouter_models() -> list[dict[str, Any]]:
    raw = _json(OPENROUTER_URL).get("data", [])
    out = []
    for item in raw:
        pricing = item.get("pricing") or {}
        if _num(pricing.get("prompt")) != 0 or _num(pricing.get("completion")) != 0:
            continue
        if _has_positive_price(pricing):
            continue
        if not _text_only(item) or not _tools(item):
            continue
        out.append({
            "provider": "openrouter",
            "model": str(item.get("id") or ""),
            "source": "openrouter",
            "url": "https://openrouter.ai/models?q=free",
            "free": True,
            "chat": True,
            "tools": True,
            "requires_key": True,
            "pricing": pricing,
        })
    return out


def _opencode_models() -> list[dict[str, Any]]:
    raw = _json(OPENCODE_URL).get("data", [])
    out = []
    for item in raw:
        if item.get("type") not in (None, "chat"):
            continue
        cost = item.get("cost") or {}
        text = cost.get("text") or {}
        inp = (text.get("input") or {}).get("price")
        out_price = (text.get("output") or {}).get("price")
        if _num(inp) != 0 or _num(out_price) != 0:
            continue
        if _has_positive_price(cost):
            continue
        if not _text_only(item):
            continue
        caps = item.get("capabilities") or {}
        tools = True
        if isinstance(caps, dict):
            tools = bool((caps.get("tools") or {}).get("supported", True))
        out.append({
            "provider": "opencode",
            "model": str(item.get("id") or ""),
            "source": "opencode",
            "url": "https://opencode.ai/docs/console/models/",
            "free": True,
            "chat": True,
            "tools": tools,
            "requires_key": True,
            "pricing": {"prompt": 0, "completion": 0},
        })
    return out


def _google_models(keys: dict[str, str]) -> list[dict[str, Any]]:
    """List free-tier Gemini chat models; refresh availability when a key exists."""
    key = keys.get("GEMINI_API_KEY", "")
    available = GOOGLE_AI_STUDIO_FREE_MODELS
    if key:
        raw = _json(GOOGLE_MODELS_URL, headers={"x-goog-api-key": key}).get("models", [])
        available = {
            str(item.get("name") or "").removeprefix("models/")
            for item in raw
            if "generateContent" in (item.get("supportedGenerationMethods") or [])
        } & GOOGLE_AI_STUDIO_FREE_MODELS
    return [
        {
            "provider": "google",
            "model": model,
            "source": "google-ai-studio",
            "url": f"https://aistudio.google.com/docs/models/{model}",
            "free": True,
            "chat": True,
            "tools": True,
            "requires_key": True,
            "pricing": {"prompt": 0, "completion": 0},
        }
        for model in sorted(available)
    ]


def _nous_models() -> list[dict[str, Any]]:
    raw = _json(NOUS_URL).get("data", [])
    out = []
    for item in raw:
        model_id = str(item.get("id") or "")
        pricing = item.get("pricing") or {}
        explicitly_free = model_id.endswith(":free") or (
            _num(pricing.get("prompt")) == 0 and _num(pricing.get("completion")) == 0
        )
        if not explicitly_free or _has_positive_price(pricing):
            continue
        if not _text_only(item):
            continue
        out.append({
            "provider": "nous",
            "model": model_id,
            "source": "hermes",
            "url": NOUS_URL,
            "free": True,
            "chat": True,
            "tools": _tools(item),
            "requires_key": False,
            "pricing": pricing,
            "note": "Hermes/Nous free tier",
        })
    return out


_CF_FREE_FLAGS = (
    "free", "is_free", "free_eligible", "free_tier_eligible",
    "available_on_free", "available_on_free_plan", "free_tier",
)
_CF_PAID_FLAGS = (
    "premium", "is_premium", "premium_model", "paid", "is_paid", "is_paid_model",
    "paid_only", "requires_paid", "requires_paid_plan", "requires_paid_billing",
    "require_workers_paid", "requires_workers_paid",
)


def _cloudflare_metadata(item: dict[str, Any]) -> tuple[dict[str, Any], set[str]]:
    """Flatten Cloudflare model metadata while retaining tag labels."""
    metadata = dict(item)
    properties = item.get("properties")
    if isinstance(properties, dict):
        metadata.update(properties)
    elif isinstance(properties, list):
        for prop in properties:
            if not isinstance(prop, dict):
                continue
            name = str(prop.get("property_id") or prop.get("name") or prop.get("key") or "").lower()
            if name:
                metadata[name] = prop.get("value", prop.get("enabled"))
    tags = item.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    return metadata, {str(tag).strip().lower() for tag in tags if tag is not None}


def _cloudflare_model_is_free_eligible(item: dict[str, Any]) -> bool:
    """Require explicit free-eligibility evidence and reject paid/premium markers."""
    model_id = str(item.get("id") or "")
    if not model_id.startswith("@cf/") or model_id in CF_PAID_MODELS:
        return False
    metadata, tags = _cloudflare_metadata(item)
    normalized = {str(key).strip().lower().replace("-", "_"): value for key, value in metadata.items()}
    normalized.update({
        re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).lower().replace("-", "_"): value
        for key, value in metadata.items()
    })
    def flag_value(value: Any) -> bool | None:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        if isinstance(value, str):
            value = value.strip().lower()
            if value in {"true", "yes", "1", "paid", "premium", "required"}:
                return True
            if value in {"false", "no", "0", "free", "not_required"}:
                return False
        return None

    paid_marked = any(
        flag_value(value) is True
        for key, value in normalized.items()
        if "paid" in key or "premium" in key or "payment" in key
    )
    if paid_marked or any(flag_value(normalized.get(flag)) is True for flag in _CF_PAID_FLAGS):
        return False
    for key in (
        "billing", "billing_type", "billing_tier", "plan_requirement",
        "billing_requirement", "payment_requirement", "pricing_tier",
        "availability", "availability_tier",
    ):
        value = normalized.get(key)
        if flag_value(value) is True:
            return False
        if isinstance(value, str) and value.strip().lower() in {"free", "no-charge", "no_charge"}:
            return True
    if any("premium" in tag or "paid" in tag for tag in tags):
        return False
    if any(flag_value(normalized.get(flag)) is True for flag in _CF_FREE_FLAGS):
        return True
    if any(
        "free" in key and any(marker in key for marker in ("eligible", "available", "tier"))
        and flag_value(value) is True
        for key, value in normalized.items()
    ):
        return True
    if tags & {"free", "free-tier", "free_tier", "no-cost", "no_cost"}:
        return True
    # An explicit false paid/premium marker is positive eligibility evidence;
    # absent or non-boolean metadata stays unknown and is excluded.
    if any(flag_value(normalized.get(flag)) is False for flag in _CF_PAID_FLAGS):
        return True
    return any(
        ("paid" in key or "premium" in key or "payment" in key)
        and flag_value(value) is False
        and any(marker in key for marker in ("is_", "required", "only", "eligible", "model", "tier"))
        for key, value in normalized.items()
    )


def _cloudflare_task_name(item: dict[str, Any]) -> str:
    task = item.get("task")
    if isinstance(task, dict):
        return str(task.get("name") or task.get("id") or "").lower()
    return str(task or "").lower()


def _cloudflare_models(keys: dict[str, str]) -> list[dict[str, Any]]:
    token = keys.get("CLOUDFLARE_API_TOKEN", "")
    account_id = keys.get("CLOUDFLARE_ACCOUNT_ID", "")
    if not token:
        return []
    if not account_id:
        raise ValueError("CLOUDFLARE_ACCOUNT_ID is not set; add it as the Actions repository variable.")

    from urllib.parse import quote

    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        url = (
            CF_MODELS_URL.format(account_id=quote(account_id, safe=""))
            + f"?task=Text%20Generation&hide_experimental=true&per_page=100&page={page}"
        )
        response = _json(url, headers={"Authorization": f"Bearer {token}"})
        if response.get("success") is False or response.get("errors"):
            raise ValueError("Cloudflare model search failed; check the token and Workers AI account permissions.")
        raw = response.get("result")
        if not isinstance(raw, list):
            raise ValueError("Cloudflare model search returned an unexpected response.")
        for item in raw:
            if not isinstance(item, dict) or not _cloudflare_model_is_free_eligible(item):
                continue
            if "text generation" not in _cloudflare_task_name(item):
                continue
            arch = item.get("architecture") or {}
            output_modalities = arch.get("output_modalities") or item.get("output_modalities") or []
            if output_modalities and "text" not in [str(value).lower() for value in output_modalities]:
                continue
            rows.append({
                "provider": "cloudflare",
                "model": str(item["id"]),
                "source": "cloudflare-workers-ai",
                "url": CF_PRICING_URL,
                "free": True,
                "chat": True,
                # The live function-call probe below is authoritative for tool support.
                "tools": True,
                "requires_key": True,
                "pricing": {"shared_daily_neurons": 10000},
                "note": "Shares the account's 10,000-Neuron daily no-charge allowance; usage beyond it may be billed.",
            })
        info = response.get("result_info") or {}
        total_pages = info.get("total_pages") if isinstance(info, dict) else None
        if not total_pages and isinstance(info, dict) and info.get("total_count") is not None:
            total_pages = (int(info["total_count"]) + 99) // 100
        if total_pages and page < int(total_pages):
            page += 1
            continue
        if not total_pages and len(raw) >= 100:
            page += 1
            continue
        break
    return rows


def _verify(item: dict[str, Any], keys: dict[str, str]) -> tuple[bool, str]:
    provider = item["provider"]
    model = item["model"]
    if provider == "kilocode":
        ok, detail = _post_json(
            KILO_CHAT,
            {
                "model": model,
                "messages": [{"role": "user", "content": "Reply only with the word OK."}],
                "max_tokens": 500,
            },
            timeout=25,
        )
        return ok, ("chat ok: " + detail) if ok else detail
    if provider == "openrouter":
        key = keys.get("OPENROUTER_API_KEY", "")
        if not key:
            return False, "OPENROUTER_API_KEY not set"
        ok, detail = _post_json(OPENROUTER_CHAT, {"model": model, "messages": [{"role": "user", "content": "reply OK"}], "max_tokens": 1}, {"Authorization": f"Bearer {key}"}, 25)
        return ok, ("chat ok: " + detail) if ok else detail
    if provider == "opencode":
        key = keys.get("OPENCODE_ZEN_API_KEY", "")
        if not key:
            return False, "OPENCODE_ZEN_API_KEY not set"
        ok, detail = _post_json(OPENCODE_CHAT, {"model": model, "messages": [{"role": "user", "content": "reply OK"}], "max_tokens": 1}, {"Authorization": f"Bearer {key}"}, 25)
        return ok, ("chat ok: " + detail) if ok else detail
    if provider == "google":
        key = keys.get("GEMINI_API_KEY", "")
        if not key:
            return False, "GEMINI_API_KEY not set"
        request = urllib.request.Request(
            f"{GOOGLE_CHAT_URL}",
            data=json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": "Call the probe function with value OK."}],
                "tools": [{
                    "type": "function",
                    "function": {
                        "name": "probe",
                        "description": "Catalog tool support check",
                        "parameters": {
                            "type": "object",
                            "properties": {"value": {"type": "string"}},
                            "required": ["value"],
                        },
                    },
                }],
                "tool_choice": "required",
                "max_tokens": 32,
            }).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "hermes-free-models/1",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                data = json.loads(response.read() or b"{}")
            choices = data.get("choices") or []
            tool_calls = (choices[0].get("message") or {}).get("tool_calls") if choices else []
            if tool_calls:
                return True, "chat and function-call probe passed"
            return False, "Gemini model did not return a tool call"
        except urllib.error.HTTPError as exc:
            return False, f"HTTP {exc.code}"
        except Exception as exc:
            return False, str(exc)[:160]
    if provider == "cloudflare":
        token = keys.get("CLOUDFLARE_API_TOKEN", "")
        account_id = keys.get("CLOUDFLARE_ACCOUNT_ID", "")
        if not token:
            return False, "CLOUDFLARE_API_TOKEN not set"
        if not account_id:
            return False, "CLOUDFLARE_ACCOUNT_ID is not set; add it as the Actions repository variable."
        from urllib.parse import quote

        request = urllib.request.Request(
            CF_CHAT_URL.format(account_id=quote(account_id, safe="")),
            data=json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": "Call the probe function with value OK."}],
                "tools": [{
                    "type": "function",
                    "function": {
                        "name": "probe",
                        "description": "Catalog tool support check",
                        "parameters": {
                            "type": "object",
                            "properties": {"value": {"type": "string"}},
                            "required": ["value"],
                        },
                    },
                }],
                "tool_choice": "required",
                "max_tokens": 32,
            }).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "hermes-free-models/1",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                data = json.loads(response.read() or b"{}")
            choices = data.get("choices") or []
            tool_calls = (choices[0].get("message") or {}).get("tool_calls") if choices else []
            if tool_calls:
                return True, "chat and function-call probe passed"
            return False, "Cloudflare model did not return a tool call"
        except urllib.error.HTTPError as exc:
            return False, f"HTTP {exc.code}"
        except Exception as exc:
            return False, type(exc).__name__
    if provider == "nous":
        return False, "runtime chat was not tested because the catalog refresh has no Hermes/Nous Portal OAuth session"
    return False, "no verifier"


def build(keys: dict[str, str]) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    candidate_counts = {
        "kilocode": 0,
        "openrouter": 0,
        "opencode": 0,
        "google": 0,
        "cloudflare": 0,
    }
    candidate_samples: dict[str, list[str]] = {}

    def add(loader: str, fn: Any) -> None:
        try:
            loaded = fn()
            candidate_models = list(dict.fromkeys(
                str(item.get("model") or "") for item in loaded if item.get("model")
            ))
            candidate_counts[loader] = len(candidate_models)
            candidate_samples[loader] = candidate_models[:MAX_PICKER_CANDIDATE_SAMPLES]
            candidates.extend(loaded)
        except Exception as exc:
            errors[loader] = str(exc)[:300]

    # Discover advertised free offers even without credentials so /model can
    # show provider counts. Only probe keyed providers after their key exists.
    add("kilocode", _kilo_models)
    add("openrouter", _openrouter_models)
    add("opencode", _opencode_models)
    try:
        google_candidates = _google_models(keys)
        candidate_counts["google"] = len(google_candidates)
        candidate_samples["google"] = [item["model"] for item in google_candidates[:MAX_PICKER_CANDIDATE_SAMPLES]]
        candidates.extend(google_candidates)
    except Exception as exc:
        errors["google"] = str(exc)[:300]
    add("cloudflare", lambda: _cloudflare_models(keys))

    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for item in candidates:
        key = (item["provider"], item["model"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)

    verified_at = datetime.now(timezone.utc).isoformat()
    key_for = {
        "openrouter": "OPENROUTER_API_KEY",
        "opencode": "OPENCODE_ZEN_API_KEY",
        "google": "GEMINI_API_KEY",
        "cloudflare": "CLOUDFLARE_API_TOKEN",
    }
    verified_models: list[dict[str, Any]] = []
    for item in unique:
        if item.get("requires_key") and not keys.get(key_for.get(item["provider"], ""), ""):
            continue
        ok, detail = _verify(item, keys)
        if item["provider"] == "kilocode" and not ok:
            print(f"Kilo live probe failed for {item['model']}: {detail}", file=sys.stderr)
        item["verified"] = ok
        item["verification"] = detail[:400]
        item["verification_method"] = (
            "catalog listing only; live inference not tested"
            if item["provider"] == "nous" else LIVE_CHAT_VERIFICATION_METHOD
        )
        item["usable"] = bool(
            ok and (
                not item.get("requires_key")
                or keys.get(key_for.get(item["provider"], ""), "")
            )
        )
        item["verified_at"] = verified_at
        item["limit_policy"] = item["provider"]
        item["api_key_env"] = PROVIDER_POLICIES[item["provider"]].get("api_key_env")
        if not item.get("tools"):
            item["usable"] = False
        if is_live_verified_free_model(item):
            verified_models.append(item)

    priority = {"kilocode": 0, "google": 1, "cloudflare": 2, "openrouter": 3, "opencode": 4}
    verified_models.sort(key=lambda m: (priority.get(m["provider"], 99), m["model"]))
    return {
        "generated_at": verified_at,
        "sources": {
            "kilo": KILO_URL,
            "openrouter": OPENROUTER_URL,
            "opencode": OPENCODE_URL,
            "google": GOOGLE_MODELS_URL,
            "cloudflare": CF_MODELS_URL,
            "nous": NOUS_URL,
        },
        "errors": errors,
        "policy_checked_at": verified_at,
        "provider_policies": PROVIDER_POLICIES,
        "free_candidate_counts": candidate_counts,
        "free_candidate_model_samples": candidate_samples,
        "counts": {
            "total": len(verified_models),
            "usable": sum(1 for m in verified_models if m.get("usable")),
            "free": sum(1 for m in verified_models if m.get("free")),
            "by_provider": {
                p: sum(1 for m in verified_models if m["provider"] == p)
                for p in sorted({m["provider"] for m in verified_models})
            },
        },
        "models": verified_models,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="free-models.json")
    args = parser.parse_args()
    keys = {
        "OPENROUTER_API_KEY": os.environ.get("OPENROUTER_API_KEY", ""),
        "OPENCODE_ZEN_API_KEY": os.environ.get("OPENCODE_ZEN_API_KEY", ""),
        "GEMINI_API_KEY": os.environ.get("GEMINI_API_KEY", ""),
        "CLOUDFLARE_API_TOKEN": os.environ.get("CLOUDFLARE_API_TOKEN", ""),
        "CLOUDFLARE_ACCOUNT_ID": os.environ.get("CLOUDFLARE_ACCOUNT_ID", ""),
    }
    catalog = build(keys)
    print(json.dumps(catalog["counts"], ensure_ascii=False))
    for provider, rows in catalog["errors"].items():
        print(f"{provider} error: {rows}", file=sys.stderr)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(catalog, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    if catalog["errors"]:
        print(
            "catalog refresh incomplete; wrote only models that passed live verification",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())