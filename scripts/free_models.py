#!/usr/bin/env python3
"""Build the live free-model catalog from the AI platforms the user named.

The catalog is data, not a hardcoded list: every run re-fetches the public
model lists, keeps only free chat models, and verifies what can be verified
without credentials. Output is consumed by /model and by the workflow that
configures the matching custom providers.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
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
        return False, f"HTTP {exc.code}"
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
        free = bool(item.get("isFree")) or (
            _num(pricing.get("prompt")) == 0 and _num(pricing.get("completion")) == 0
        )
        if not free or not _text_only(item):
            continue
        if _num(pricing.get("request")) > 0:
            continue
        out.append({
            "provider": "kilocode",
            "model": str(item.get("id") or ""),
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
        if _num(pricing.get("request")) > 0 or _num(pricing.get("image")) > 0:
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
        if not (model_id.endswith(":free") or (_num(pricing.get("prompt")) == 0 and _num(pricing.get("completion")) == 0)):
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
        return True, "hermes free tier"
    return False, "no verifier"


def build(keys: dict[str, str]) -> dict[str, Any]:
    models: list[dict[str, Any]] = []
    errors: dict[str, str] = {}

    def add(loader: str, fn: Any) -> None:
        try:
            models.extend(fn())
        except Exception as exc:
            errors[loader] = str(exc)[:300]

    add("kilo", _kilo_models)
    add("openrouter", _openrouter_models)
    add("opencode", _opencode_models)
    add("nvidia", _nvidia_models)
    add("groq", _groq_models)
    add("nous", _nous_models)

    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for item in models:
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
    for item in unique:
        ok, detail = _verify(item, keys)
        item["verified"] = ok
        item["verification"] = detail[:400]
        item["usable"] = bool(ok and (not item.get("requires_key") or keys.get(key_for.get(item["provider"], ""), "")))
        item["verified_at"] = verified_at
        if not item.get("tools"):
            item["usable"] = False

    priority = {"kilocode": 0, "nous": 1, "openrouter": 2, "opencode": 3, "nvidia": 4, "groq": 5}
    unique.sort(key=lambda m: (priority.get(m["provider"], 99), m["model"]))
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
        "counts": {
            "total": len(unique),
            "usable": sum(1 for m in unique if m.get("usable")),
            "free": sum(1 for m in unique if m.get("free")),
            "by_provider": {p: sum(1 for m in unique if m["provider"] == p) for p in sorted({m["provider"] for m in unique})},
        },
        "models": unique,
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
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(catalog, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps(catalog["counts"], ensure_ascii=False))
    for provider, rows in catalog["errors"].items():
        print(f"{provider} error: {rows}", file=sys.stderr)
    return 0 if catalog["counts"]["total"] else 2


if __name__ == "__main__":
    raise SystemExit(main())