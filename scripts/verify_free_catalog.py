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
public_repo = os.environ.get("PUBLIC_REPO")
if public_repo:
    sys.path.insert(0, str(Path(public_repo) / "scripts"))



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
        from hermes_cli.free_models import merge_catalog_picker_providers

        native_rows = merge_catalog_picker_providers([
            {"slug": "nous", "name": "Nous Portal", "models": ["nous/native-model"]},
        ])
        native_nous = next(row for row in native_rows if row["slug"] == "nous")
        assert native_nous["models"] == ["nous/native-model"], native_nous
        assert not native_nous.get("nous_login_action"), native_nous
        picker_rows = merge_catalog_picker_providers([
            {"slug": "nous", "name": "Nous Portal", "models": []},
        ])
        nous_row = next(row for row in picker_rows if row["slug"] == "nous")
        assert nous_row["models"] == ["nous:login"], nous_row
        assert nous_row["nous_login_action"] is True, nous_row
        picker_rows = merge_catalog_picker_providers([])
        assert any(row["slug"] == "nous" and row.get("nous_login_action") for row in picker_rows), picker_rows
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
        assert kilo_entry.get("base_url") in (
            "https://ai-gateway.kilo.ai/api/v1",
            "http://127.0.0.1:8787/api/v1",
        ), kilo_entry
        assert kilo_entry.get("extra_headers") in (None, {}), (
            "Kilo must not inject an Authorization header; an empty value is still sent and Kilo returns 401"
        )
        assert not kilo_entry.get("api_key") and not kilo_entry.get("key_env"), (
            "Kilo must stay keyless; a stored key would defeat the anonymous relay"
        )
        if kilo_entry["base_url"] == "http://127.0.0.1:8787/api/v1":
            from contextlib import contextmanager
            from unittest import mock

            import kilo_proxy

            seen = {}

            class _Response:
                status = 200
                headers = {"content-type": "application/json"}

                def read(self):
                    return b"{}"

            @contextmanager
            def fake_urlopen(request, timeout=None):
                seen["authorization"] = (
                    request.headers.get("Authorization") or request.headers.get("authorization")
                )
                yield _Response()

            with mock.patch.object(kilo_proxy, "urlopen", fake_urlopen):
                status, _, _ = kilo_proxy.forward_request(
                    "POST",
                    "/api/v1/chat/completions",
                    {"authorization": "Bearer no-key-required", "content-type": "application/json"},
                    b"{}",
                )
            assert status == 200, status
            assert seen.get("authorization") is None, (
                "Kilo relay forwarded an Authorization header to Kilo"
            )
            print("Kilo relay strips Authorization before forwarding")
        else:
            import httpx
            from openai import OpenAI
            from agent.agent_init import _apply_openai_header_policy
            from types import SimpleNamespace

            seen = {}

            def inspect_request(request):
                seen["authorization"] = request.headers.get("authorization")
                return httpx.Response(200, json={
                    "choices": [{
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }],
                })

            main_runtime = SimpleNamespace(
                provider="custom:free-kilocode",
                requested_provider="custom:free-kilocode",
                model="nvidia/nemotron-3.5-super-vl:free",
                base_url=kilo_entry["base_url"],
                _apply_user_default_headers=lambda: None,
            )
            client_kwargs = {"api_key": "no-key-required", "base_url": kilo_entry["base_url"]}
            _apply_openai_header_policy(main_runtime, client_kwargs)
            with httpx.Client(transport=httpx.MockTransport(inspect_request)) as http_client:
                client_kwargs["http_client"] = http_client
                with OpenAI(**client_kwargs) as client:
                    client.chat.completions.create(
                        model=main_runtime.model,
                        messages=[{"role": "user", "content": "Reply OK"}],
                        max_tokens=1,
                    )
            assert seen.get("authorization") is None, (
                "Hermes main-agent Kilo request sent an Authorization header to Kilo; the anonymous route must omit it"
            )
            print("Hermes main-agent Kilo request omits Authorization")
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
    from hermes_cli.free_models import merge_catalog_picker_providers

    rows = merge_catalog_picker_providers(rows)
    print("rows:", [(r.get("slug"), len(r.get("models") or [])) for r in rows])
    assert rows, "no free provider rows"
    nous_row = next(
        (row for row in rows if str(row.get("slug") or "").lower() in {"nous", "nous-portal", "nousresearch"}),
        None,
    )
    assert nous_row is not None, "Nous Portal missing from /model"
    assert nous_row.get("models"), f"Nous Portal has neither models nor a login action: {nous_row}"
    if nous_row.get("nous_login_action"):
        assert "nous:login" in nous_row["models"], nous_row
    for row in rows:
        if (
            str(row.get("slug") or "").lower() in {"nous", "nous-portal", "nousresearch"}
            or row.get("needs_key")
            or row.get("setup_action")
        ):
            continue
        bad = [m for m in (row.get("models") or []) if m not in usable]
        assert not bad, f"non-free model leaked: {bad}"
    print("free /model filter ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())