"""Smoke-test the free-model /model patch against the Hermes runtime.

Run through the Hermes launcher so the installed bootstrap, sys.path and
dependencies are the same ones the bot uses:

    hermes --run-module verify_free_catalog

With VERIFY_FREE_UNIT=1 it uses a tiny fixture catalog, so the patch can be
checked before the daily catalog has been copied into HERMES_HOME.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _fixture() -> Path:
    path = Path(os.environ["GITHUB_WORKSPACE"]) / "free-models-fixture.json"
    path.write_text(
        json.dumps(
            {
                "counts": {"total": 2, "free": 1, "usable": 1},
                "models": [
                    {"provider": "openai", "model": "openai/gpt-5", "free": False, "usable": False},
                    {
                        "provider": "kilocode",
                        "model": "kilo-test-free",
                        "free": True,
                        "usable": True,
                        "verified": True,
                        "requires_key": False,
                        "verification_method": "live chat response with nonempty assistant text",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def main() -> int:
    from hermes_cli.free_models import filter_provider_rows

    unit = os.environ.get("VERIFY_FREE_UNIT") == "1"
    if unit:
        os.environ["HERMES_FREE_MODELS_FILE"] = str(_fixture())
        rows = [
            {"slug": "test", "models": ["openai/gpt-5", "kilo-test-free"]},
            {"slug": "nous", "models": ["nous/native-model"]},
        ]
        filtered = filter_provider_rows(rows, usable_only=True)
        by_slug = {row["slug"]: row for row in filtered}
        assert by_slug["test"]["models"] == ["kilo-test-free"], filtered
        assert by_slug["nous"]["models"] == ["nous/native-model"], filtered
        print("free /model filter OK (fixture)")
        return 0

    from hermes_cli.config import load_config
    from hermes_cli.model_switch_providers import list_picker_providers

    cfg = load_config()
    custom = cfg.get("custom_providers") or []
    kilo_entry = next(
        (entry for entry in custom if isinstance(entry, dict) and entry.get("name") == "free-kilocode"),
        None,
    )
    if kilo_entry:
        assert kilo_entry.get("base_url") == "https://ai-gateway.kilo.ai/api/v1", kilo_entry
        assert kilo_entry.get("extra_headers") == {"Authorization": ""}, (
            "Kilo must override Hermes' no-key placeholder so the gateway receives an anonymous request"
        )
        import httpx
        from openai import OpenAI
        from hermes_cli.config import apply_custom_provider_extra_headers_to_client_kwargs

        client_kwargs = {
            "api_key": "no-key-required",
            "base_url": kilo_entry["base_url"],
        }
        apply_custom_provider_extra_headers_to_client_kwargs(
            client_kwargs,
            kilo_entry["base_url"],
            custom_providers=custom,
            provider_name="free-kilocode",
        )
        seen = {}

        def inspect_request(request):
            seen["authorization"] = request.headers.get("authorization")
            return httpx.Response(200, json={
                "choices": [{
                    "message": {"role": "assistant", "content": "OK"},
                    "finish_reason": "stop",
                }],
            })

        with httpx.Client(transport=httpx.MockTransport(inspect_request)) as http_client:
            client_kwargs["http_client"] = http_client
            with OpenAI(**client_kwargs) as client:
                client.chat.completions.create(
                    model="nvidia/nemotron-3.5-super-vl:free",
                    messages=[{"role": "user", "content": "Reply OK"}],
                    max_tokens=1,
                )
        assert not seen.get("authorization"), (
            "Kilo request must not carry the Hermes no-key placeholder as an Authorization bearer"
        )
        print("Kilo anonymous auth header override OK")
    excluded = (cfg.get("model_catalog") or {}).get("excluded_providers") or []
    catalog_path = Path(os.environ["HERMES_HOME"]) / "free-models.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    usable = {
        str(m["model"])
        for m in catalog["models"]
        if m.get("free")
        and m.get("usable")
        and m.get("verified")
        and m.get("verification_method") == "live chat response with nonempty assistant text"
        and (
            not m.get("requires_key")
            or os.environ.get(str(m.get("api_key_env") or ""))
        )
    }
    print("usable free models:", len(usable))
    print("custom providers:", [(p.get("name"), len(p.get("models") or {})) for p in custom if isinstance(p, dict)])
    rows = list_picker_providers(
        current_provider="free-kilocode",
        current_model=next(iter(usable), ""),
        custom_providers=custom,
        excluded_providers=excluded,
    )
    print("rows:", [(r.get("slug"), len(r.get("models") or [])) for r in rows])
    assert rows, "no free provider rows"
    assert any(str(row.get("slug") or "").lower() == "nous" for row in rows), "Nous Portal missing from /model"
    for row in rows:
        if str(row.get("slug") or "").lower() in {"nous", "nous-portal", "nousresearch"}:
            continue
        bad = [m for m in (row.get("models") or []) if m not in usable]
        assert not bad, f"non-free model leaked: {bad}"
    print("free /model filter ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())