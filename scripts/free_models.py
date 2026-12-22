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
KILO_CHAT = "https://api.kilo.ai/api/gateway/chat/completions"
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
OPENROUTER_CHAT = "https://openrouter.ai/api/v1/chat/completions"
OPENCODE_URL = "https://opencode.ai/zen/v1/models"
OPENCODE_CHAT = "https://opencode.ai/zen/v1/chat/completions"
NVIDIA_PAGES = [
    "https://build.nvidia.com/models?filters=nimType%3Anim_type_preview&page=1",
    "https://build.nvidia.com/models?filters=nimType%3Anim_type_preview&page=2",
]
NOUS_URL = "https://inference-api.nousresearch.com/v1/models"
GROQ_DOCS = "https://console.groq.com/docs/models"
MAX_CATALOG_AGE = timedelta(hours=36)
MAX_PICKER_CANDIDATE_SAMPLES = 5
KILO_ALLOWED_FREE_MODELS = {
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
}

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
    "nvidia": {
        "free_evidence": "NVIDIA Build model page labels the endpoint Free; free access is for prototyping",
        "api_key_required": True,
        "api_key_env": "NVIDIA_API_KEY",
        "auth_requirement": "NVIDIA API key",
        "quota_scope": "Per model/account; dashboard shows the account-specific limit",
        "published_limit": "Up to 40 requests/minute for most models; individual limits vary",
        "reset_window": "Per-minute rate window; model/account exceptions may apply",
        "reset_timezone": "Not applicable to the published per-minute rate window",
        "on_limit": "Honor Retry-After when present; otherwise back off for at least 60 seconds and consult the NVIDIA dashboard before retrying.",
        "source_url": "https://build.nvidia.com/api/runtime/content/help-center-faq.yaml",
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
    "groq": {
        "free_evidence": "No free chat model currently passes the catalog's pricing criteria",
        "api_key_required": True,
        "api_key_env": "GROQ_API_KEY",
        "auth_requirement": "Groq API key",
        "quota_scope": "Account/model; depends on Groq plan",
        "published_limit": "No $0 chat SKU is currently included in this catalog",
        "reset_window": "Not applicable until a free model is listed",
        "reset_timezone": "Not applicable until a free model is listed",
        "on_limit": "No free catalog model is enabled; recheck official model/pricing documentation on refresh.",
        "source_url": GROQ_DOCS,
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
        and item.get("verification_method") == "live chat request"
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
        return True, str(choices[0].get("message", {}).get("content", ""))[:80]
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


_NVIDIA_CHAT_NAMES = {
    "nemotron-3-ultra-550b-a55b", "nemotron-3.5-bolt-e4b", "nemotron-3.5-lightning-30b-a3b",
    "nemotron-3.5-super-vl-120b-a12b", "nemotron-3-nano-omni-30b-a3b-reasoning",
    "inkling-2-mini", "inkling-2-small", "kimi-k3_1-pro", "glm-5-3-flash",
    "minimax-m3.1-flash", "step-5-preview", "laguna-xs-2.1",
}
_NVIDIA_EXCLUDE = re.compile(
    r"(image|video|audio|speech|pose|detection|tabular|decision|translation|embed|rerank|guard|classif|segment|edit|diffusion|gan|rlhf|policy|reward|summar|ocr|parse|extract|search|retriev|vision-language|vision language)",
    re.I,
)


def _nvidia_models() -> list[dict[str, Any]]:
    """Parse the two public NIM pages, keeping free chat/text models only."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for page in NVIDIA_PAGES:
        try:
            html_text = _get(page, timeout=45).decode("utf-8", "ignore")
        except Exception:
            continue
        for chunk in re.split(r'<li class="flex"', html_text):
            if "Free Endpoint" not in chunk or "artifact-card" not in chunk:
                continue
            match = re.search(r'data-nvtrack-nav-object="artifact-card"[^>]*href="/([^/]+)/([^"]+)"', chunk)
            if not match:
                continue
            publisher, model_id = match.group(1), match.group(2)
            full_model_id = model_id if model_id.startswith(f"{publisher}/") else f"{publisher}/{model_id}"
            desc_match = re.search(r'data-testid="nv-text">([^<]{0,500})</span>', chunk, re.S)
            description = html_unescape(re.sub(r"\s+", " ", desc_match.group(1))) if desc_match else ""
            low = f"{publisher}/{model_id} {description}".lower()
            if _NVIDIA_EXCLUDE.search(low):
                continue
            if model_id not in _NVIDIA_CHAT_NAMES and not re.search(
                r"(language model|text and image|text out|agentic|reasoning|tool calling|chat)", low
            ):
                continue
            key = (publisher, full_model_id)
            if key in out:
                continue
            out[key] = {
                "provider": "nvidia",
                "model": full_model_id,
                "source": "nvidia",
                "url": page,
                "free": True,
                "chat": True,
                "tools": True,
                "requires_key": True,
                "pricing": {"prompt": 0, "completion": 0},
                "note": description[:240],
            }
    return list(out.values())


def html_unescape(value: str) -> str:
    import html as _html
    return _html.unescape(value)


def _groq_models() -> list[dict[str, Any]]:
    # Groq's docs publish paid rates; do not invent a free SKU. The workflow
    # reports the page check separately if the table changes.
    return []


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


def _verify(item: dict[str, Any], keys: dict[str, str]) -> tuple[bool, str]:
    provider = item["provider"]
    model = item["model"]
    if provider == "kilocode":
        ok, detail = _post_json(KILO_CHAT, {"model": model, "messages": [{"role": "user", "content": "reply OK"}], "max_tokens": 1}, timeout=25)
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
    if provider == "nvidia":
        key = keys.get("NVIDIA_API_KEY", "")
        if not key:
            return False, "NVIDIA_API_KEY not set"
        ok, detail = _post_json("https://integrate.api.nvidia.com/v1/chat/completions", {"model": model, "messages": [{"role": "user", "content": "reply OK"}], "max_tokens": 1}, {"Authorization": f"Bearer {key}"}, 25)
        return ok, ("chat ok: " + detail) if ok else detail
    if provider == "groq":
        key = keys.get("GROQ_API_KEY", "")
        if not key:
            return False, "GROQ_API_KEY not set"
        ok, detail = _post_json("https://api.groq.com/openai/v1/chat/completions", {"model": model, "messages": [{"role": "user", "content": "reply OK"}], "max_tokens": 1}, {"Authorization": f"Bearer {key}"}, 25)
        return ok, ("chat ok: " + detail) if ok else detail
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
        "nvidia": 0,
        "groq": 0,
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
    add("nvidia", _nvidia_models)
    add("groq", _groq_models)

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
        "nvidia": "NVIDIA_API_KEY",
        "groq": "GROQ_API_KEY",
    }
    verified_models: list[dict[str, Any]] = []
    for item in unique:
        if item.get("requires_key") and not keys.get(key_for.get(item["provider"], ""), ""):
            continue
        ok, detail = _verify(item, keys)
        item["verified"] = ok
        item["verification"] = detail[:400]
        item["verification_method"] = (
            "catalog listing only; live inference not tested"
            if item["provider"] == "nous" else "live chat request"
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

    priority = {"kilocode": 0, "openrouter": 1, "opencode": 2, "nvidia": 3, "groq": 4}
    verified_models.sort(key=lambda m: (priority.get(m["provider"], 99), m["model"]))
    return {
        "generated_at": verified_at,
        "sources": {
            "kilo": KILO_URL,
            "openrouter": OPENROUTER_URL,
            "opencode": OPENCODE_URL,
            "nvidia": NVIDIA_PAGES[0],
            "groq": GROQ_DOCS,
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
        "NVIDIA_API_KEY": os.environ.get("NVIDIA_API_KEY", ""),
        "GROQ_API_KEY": os.environ.get("GROQ_API_KEY", ""),
    }
    catalog = build(keys)
    print(json.dumps(catalog["counts"], ensure_ascii=False))
    for provider, rows in catalog["errors"].items():
        print(f"{provider} error: {rows}", file=sys.stderr)
    if catalog["errors"]:
        print("catalog refresh incomplete; leaving existing output untouched", file=sys.stderr)
        return 2
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(catalog, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())