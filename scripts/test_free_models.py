#!/usr/bin/env python3
"""Offline tests for free-model pricing, credential, quota, and rate-limit metadata."""
from __future__ import annotations

import email.message
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import urllib.error

import free_models
import free_model
import render_free_catalog
import configure_free_catalog
import export_provider_keys


class FreeModelPolicyTests(unittest.TestCase):
    def test_native_nous_portal_is_not_excluded_from_model_picker(self):
        excluded = configure_free_catalog.excluded_builtin_providers(
            ["openai", "nous", "nous-portal", "nousresearch"]
        )
        self.assertEqual(excluded, ["openai"])

    def test_provider_policies_distinguish_api_keys_from_other_auth(self):
        policies = free_models.PROVIDER_POLICIES
        self.assertFalse(policies["kilocode"]["api_key_required"])
        self.assertFalse(policies["nous"]["api_key_required"])
        self.assertIn("OAuth", policies["nous"]["auth_requirement"])
        for provider in ("openrouter", "opencode", "google", "cloudflare"):
            self.assertTrue(policies[provider]["api_key_required"])
            self.assertTrue(policies[provider]["api_key_env"])
        self.assertEqual(policies["google"]["api_key_env"], "GEMINI_API_KEY")
        self.assertEqual(policies["cloudflare"]["api_key_env"], "CLOUDFLARE_API_TOKEN")
        self.assertIn("10,000 Neurons/day", policies["cloudflare"]["published_limit"])
        self.assertIn("$0.011 per 1,000", policies["cloudflare"]["published_limit"])
        self.assertIn("unknown eligibility are excluded", policies["cloudflare"]["free_evidence"])
        self.assertEqual(policies["cloudflare"]["reset_timezone"], "UTC midnight")
        self.assertNotIn("nvidia", policies)
        self.assertNotIn("groq", policies)
        for policy in policies.values():
            self.assertIn("reset_window", policy)
            self.assertIn("on_limit", policy)
            self.assertIn("source_url", policy)

    def test_kilo_uses_documented_anonymous_gateway_endpoint(self):
        self.assertEqual(free_models.KILO_URL, "https://ai-gateway.kilo.ai/api/v1/models")
        self.assertEqual(
            free_models.KILO_CHAT,
            "https://ai-gateway.kilo.ai/api/v1/chat/completions",
        )
        kilo = configure_free_catalog.ENDPOINTS["kilocode"]
        self.assertEqual(kilo["base_url"], "https://ai-gateway.kilo.ai/api/v1")
        self.assertIsNone(kilo["api_key_env"])
        self.assertEqual(kilo["extra_headers"], {"Authorization": ""})

        model = "nvidia/nemotron-3-ultra-550b-a55b:free"
        with mock.patch.object(free_models, "_post_json", return_value=(True, "OK")) as post:
            self.assertEqual(
                free_models._verify({"provider": "kilocode", "model": model}, {}),
                (True, "chat ok: OK"),
            )
        post.assert_called_once_with(
            free_models.KILO_CHAT,
            {
                "model": model,
                "messages": [{"role": "user", "content": "Reply only with the word OK."}],
                "max_tokens": 500,
            },
            timeout=25,
        )

    def test_old_probe_results_are_not_treated_as_live_verified(self):
        stale_result = {
            "provider": "kilocode",
            "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
            "free": True,
            "usable": True,
            "verified": True,
            "verification": "chat ok: None",
            "verification_method": "live chat request",
        }
        self.assertFalse(free_models.is_live_verified_free_model(stale_result))

    def test_oauth_only_nous_is_not_reported_as_live_verified(self):
        ok, detail = free_models._verify({"provider": "nous", "model": "listed:free"}, {})
        self.assertFalse(ok)
        self.assertIn("not tested", detail)

    def test_positive_prices_in_any_dimension_disqualify_free_model(self):
        self.assertFalse(free_models._has_positive_price({"prompt": "0", "image": "0"}))
        self.assertTrue(free_models._has_positive_price({"prompt": "0", "web_search": "0.01"}))
        self.assertTrue(free_models._has_positive_price({"nested": {"completion": 1}}))

    def test_google_candidates_are_free_tier_models_and_key_filters_availability(self):
        self.assertEqual(len(free_models._google_models({})), len(free_models.GOOGLE_AI_STUDIO_FREE_MODELS))
        returned = [
            {"name": f"models/{model}", "supportedGenerationMethods": ["generateContent"]}
            for model in ("gemini-4-hydrogen", "gemini-3.1-pro")
        ]
        with mock.patch.object(free_models, "_json", return_value={"models": returned}) as models_list:
            found = free_models._google_models({"GEMINI_API_KEY": "test-key"})
        models_list.assert_called_once_with(
            free_models.GOOGLE_MODELS_URL,
            headers={"x-goog-api-key": "test-key"},
        )
        self.assertEqual([item["model"] for item in found], ["gemini-4-hydrogen"])
        self.assertTrue(found[0]["requires_key"])

    def test_cloudflare_discovery_filters_paid_unknown_and_non_chat_rows(self):
        returned = [
            {
                "id": "@cf/meta/llama-3.1-8b-instruct",
                "task": {"name": "Text Generation"},
                "properties": [{"property_id": "require_workers_paid", "value": False}],
            },
            {"id": "@cf/moonshotai/kimi-k2.6", "task": {"name": "Text Generation"}, "properties": {"free": True}},
            {"id": "@cf/meta/paid-model", "task": {"name": "Text Generation"}, "properties": {"requires_paid_plan": True}},
            {"id": "@cf/meta/unknown-model", "task": {"name": "Text Generation"}},
            {"id": "@cf/meta/embedding", "task": {"name": "Text Embeddings"}, "properties": {"free": True}},
            {"id": "not-cloudflare/model", "task": {"name": "Text Generation"}, "properties": {"free": True}},
            {"id": "@cf/meta/tagged-premium", "task": {"name": "Text Generation"}, "tags": ["premium"], "properties": {"free": True}},
        ]
        with mock.patch.object(free_models, "_json", return_value={"result": returned}) as model_search:
            found = free_models._cloudflare_models({
                "CLOUDFLARE_API_TOKEN": "test-token",
                "CLOUDFLARE_ACCOUNT_ID": "account/id",
            })
        self.assertEqual([item["model"] for item in found], ["@cf/meta/llama-3.1-8b-instruct"])
        self.assertEqual(found[0]["pricing"], {"shared_daily_neurons": 10000})
        self.assertIn("10,000-Neuron daily", found[0]["note"])
        args, kwargs = model_search.call_args
        self.assertIn("/accounts/account%2Fid/ai/models/search?", args[0])
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer test-token"})

    def test_cloudflare_missing_or_unknown_eligibility_fails_closed(self):
        self.assertFalse(free_models._cloudflare_model_is_free_eligible({
            "id": "@cf/meta/unclassified",
        }))
        self.assertFalse(free_models._cloudflare_model_is_free_eligible({
            "id": "@cf/meta/premium", "tags": ["premium"], "properties": {"free": True},
        }))
        self.assertFalse(free_models._cloudflare_model_is_free_eligible({
            "id": "@cf/meta/camel-case", "properties": {"requiresPaidBilling": "true"},
        }))
        self.assertFalse(free_models._cloudflare_model_is_free_eligible({
            "id": "@cf/meta/workers-paid",
            "properties": [{"property_id": "require_workers_paid", "value": True}],
        }))
        self.assertTrue(free_models._cloudflare_model_is_free_eligible({
            "id": "@cf/meta/free-workers-plan", "properties": {"require_workers_paid": False},
        }))
        for model in free_models.CF_PAID_MODELS:
            self.assertFalse(free_models._cloudflare_model_is_free_eligible({
                "id": model, "properties": {"free": True},
            }))
        with self.assertRaisesRegex(ValueError, "CLOUDFLARE_ACCOUNT_ID"):
            free_models._cloudflare_models({"CLOUDFLARE_API_TOKEN": "test-token"})

    def test_cloudflare_live_verification_requires_a_function_call(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({
            "choices": [{"message": {"tool_calls": [{"function": {"name": "probe"}}]}}],
        }).encode()
        keys = {"CLOUDFLARE_API_TOKEN": "test-token", "CLOUDFLARE_ACCOUNT_ID": "test-account"}
        with mock.patch.object(free_models.urllib.request, "urlopen", return_value=response) as urlopen:
            ok, detail = free_models._verify({
                "provider": "cloudflare",
                "model": "@cf/meta/llama-3.1-8b-instruct",
            }, keys)
        self.assertTrue(ok)
        self.assertIn("function-call probe", detail)
        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://api.cloudflare.com/client/v4/accounts/test-account/ai/v1/chat/completions",
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertIn(b'"tool_choice": "required"', request.data)

    def test_cloudflare_provider_priority_and_custom_endpoint(self):
        catalog = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "models": [
                {
                    "provider": "cloudflare", "model": "@cf/meta/llama-3.1-8b-instruct",
                    "free": True, "usable": True, "verified": True, "requires_key": True,
                    "api_key_env": "CLOUDFLARE_API_TOKEN",
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
                {
                    "provider": "openrouter", "model": "example/free",
                    "free": True, "usable": True, "verified": True, "requires_key": True,
                    "api_key_env": "OPENROUTER_API_KEY",
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir, "catalog.json")
            path.write_text(json.dumps(catalog), encoding="utf-8")
            stdout = __import__("io").StringIO()
            with (
                mock.patch.object(free_model, "CATALOG", path),
                mock.patch.dict("os.environ", {
                    "CLOUDFLARE_API_TOKEN": "test-token",
                    "OPENROUTER_API_KEY": "test-key",
                }),
                __import__("contextlib").redirect_stdout(stdout),
            ):
                self.assertEqual(free_model.main(), 0)
            self.assertEqual(json.loads(stdout.getvalue())["provider"], "free-cloudflare")
        endpoint = configure_free_catalog.ENDPOINTS["cloudflare"]
        self.assertEqual(
            endpoint["base_url"],
            "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        )
        self.assertEqual(endpoint["api_key_env"], "CLOUDFLARE_API_TOKEN")
        self.assertEqual(endpoint["account_id_env"], "CLOUDFLARE_ACCOUNT_ID")
        self.assertIn("CLOUDFLARE_API_TOKEN", export_provider_keys.PROVIDER_KEY_ENV)

    def test_catalog_expiry_fails_closed_after_36_hours(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        recent = {"generated_at": "2026-12-21T12:00:00+00:00"}
        stale = {"generated_at": "2026-12-20T23:59:00+00:00"}
        self.assertIsNone(free_models.catalog_freshness_error(recent, now=now))
        self.assertIn("maximum 36", free_models.catalog_freshness_error(stale, now=now))
        self.assertIn("missing generated_at", free_models.catalog_freshness_error({}, now=now))

    def test_configurator_refuses_stale_catalog(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir, "catalog.json")
            path.write_text(json.dumps({"generated_at": "2020-01-01T00:00:00+00:00"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "maximum 36"):
                configure_free_catalog.load_catalog(path)

    def test_model_selector_refuses_stale_catalog(self):
        import contextlib
        import io
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir, "catalog.json")
            path.write_text(json.dumps({"generated_at": "2020-01-01T00:00:00+00:00"}), encoding="utf-8")
            stderr = io.StringIO()
            with mock.patch.object(free_model, "CATALOG", path), contextlib.redirect_stderr(stderr):
                self.assertEqual(free_model.main(), 1)
            self.assertIn("maximum 36", stderr.getvalue())

    def test_model_selector_chooses_only_live_tested_models_with_credentials(self):
        import contextlib
        import io

        catalog = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "models": [
                {
                    "provider": "nous",
                    "model": "unprobed",
                    "free": True,
                    "usable": True,
                    "verified": True,
                    "requires_key": False,
                    "verification_method": "catalog listing only; live inference not tested",
                },
                {
                    "provider": "openrouter",
                    "model": "needs-key",
                    "free": True,
                    "usable": True,
                    "verified": True,
                    "requires_key": True,
                    "api_key_env": "OPENROUTER_API_KEY",
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
                {
                    "provider": "google",
                    "model": "gemini-4-hydrogen",
                    "free": True,
                    "usable": True,
                    "verified": True,
                    "requires_key": True,
                    "api_key_env": "GEMINI_API_KEY",
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
                {
                    "provider": "kilocode",
                    "model": "nvidia/nemotron-3.5-super-vl:free",
                    "free": True,
                    "usable": True,
                    "verified": True,
                    "requires_key": False,
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
                {
                    "provider": "kilocode",
                    "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                    "free": True,
                    "usable": True,
                    "verified": True,
                    "requires_key": False,
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir, "catalog.json")
            path.write_text(json.dumps(catalog), encoding="utf-8")
            stdout = io.StringIO()
            with (
                mock.patch.object(free_model, "CATALOG", path),
                mock.patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}),
                contextlib.redirect_stdout(stdout),
            ):
                self.assertEqual(free_model.main(), 0)
            self.assertEqual(json.loads(stdout.getvalue()), {
                "provider": "free-kilocode",
                "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
            })
            stdout = io.StringIO()
            with (
                mock.patch.object(free_model, "CATALOG", path),
                mock.patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}),
                contextlib.redirect_stdout(stdout),
            ):
                self.assertEqual(free_model.main(["--model", "gemini-4-hydrogen"]), 0)
            self.assertEqual(json.loads(stdout.getvalue()), {
                "provider": "free-google",
                "model": "gemini-4-hydrogen",
            })
            stderr = io.StringIO()
            with (
                mock.patch.object(free_model, "CATALOG", path),
                mock.patch.dict("os.environ", {}, clear=True),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertEqual(free_model.main(["--model", "needs-key"]), 2)
            self.assertIn("configured credentials", stderr.getvalue())
            stdout = io.StringIO()
            with (
                mock.patch.object(free_model, "CATALOG", path),
                mock.patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}),
                contextlib.redirect_stdout(stdout),
            ):
                self.assertEqual(free_model.main(["--model", "needs-key"]), 0)
            self.assertEqual(json.loads(stdout.getvalue())["provider"], "free-openrouter")

    def test_incomplete_refresh_replaces_stale_catalog_with_live_verified_results(self):
        catalog = {
            "counts": {"total": 1, "usable": 1, "free": 1, "by_provider": {"nous": 1}},
            "errors": {"openrouter": "network unavailable"},
            "models": [{
                "provider": "openrouter",
                "model": "verified-openrouter",
                "free": True,
                "usable": True,
                "verified": True,
            }],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir, "catalog.json")
            original = json.dumps({
                "models": [{
                    "provider": "kilocode",
                    "model": "stale-kilo-model",
                    "free": True,
                    "usable": True,
                    "verified": True,
                }],
            })
            path.write_text(original, encoding="utf-8")
            with (
                mock.patch.object(free_models.argparse.ArgumentParser, "parse_args", return_value=SimpleNamespace(output=str(path))),
                mock.patch.object(free_models, "build", return_value=catalog),
            ):
                self.assertEqual(free_models.main(), 2)
            refreshed = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(
                [model["model"] for model in refreshed["models"]],
                ["verified-openrouter"],
            )
            self.assertNotIn("stale-kilo-model", str(refreshed["models"]))
            self.assertEqual(refreshed["errors"], {"openrouter": "network unavailable"})

    def test_candidate_counts_are_written_when_no_model_passes_live_probe(self):
        catalog = {
            "counts": {"total": 0, "usable": 0, "free": 0, "by_provider": {}},
            "errors": {},
            "free_candidate_counts": {"kilocode": 2, "openrouter": 5},
            "free_candidate_model_samples": {},
            "models": [],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir, "catalog.json")
            with (
                mock.patch.object(free_models.argparse.ArgumentParser, "parse_args", return_value=SimpleNamespace(output=str(path))),
                mock.patch.object(free_models, "build", return_value=catalog),
            ):
                self.assertEqual(free_models.main(), 0)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["free_candidate_counts"], {
                "kilocode": 2, "openrouter": 5,
            })

    def test_provider_catalogs_reject_free_labels_with_positive_prices(self):
        text_model = {
            "architecture": {"output_modalities": ["text"]},
            "supported_parameters": ["tools"],
        }
        kilo_rows = [
            {"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "isFree": True, "pricing": {"prompt": "0.01"}, **text_model},
            {"id": "nvidia/nemotron-3.5-super-vl:free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}, **text_model},
            {"id": "liquid/lfm-3-1.7b:free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}, **text_model},
        ]
        with mock.patch.object(free_models, "_json", return_value={"data": kilo_rows}):
            self.assertEqual(
                [m["model"] for m in free_models._kilo_models()],
                ["nvidia/nemotron-3.5-super-vl:free"],
            )

    def test_kilo_allowlist_contains_only_the_two_requested_free_models(self):
        text_model = {
            "architecture": {"output_modalities": ["text"]},
            "supported_parameters": ["tools"],
        }
        kilo_rows = [
            {"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}, **text_model},
            {"id": "nvidia/nemotron-3.5-super-vl:free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}, **text_model},
            {"id": "liquid/lfm-3-1.7b:free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}, **text_model},
        ]
        with mock.patch.object(free_models, "_json", return_value={"data": kilo_rows}):
            self.assertEqual(
                {m["model"] for m in free_models._kilo_models()},
                {
                    "nvidia/nemotron-3-ultra-550b-a55b:free",
                    "nvidia/nemotron-3.5-super-vl:free",
                },
            )

        nous_rows = [
            {"id": "paid:free", "pricing": {"prompt": "0", "completion": "0.01"}, **text_model},
            {"id": "listed:free", "pricing": {"prompt": "0", "completion": "0"}, **text_model},
        ]
        with mock.patch.object(free_models, "_json", return_value={"data": nous_rows}):
            self.assertEqual([m["model"] for m in free_models._nous_models()], ["listed:free"])

    def test_rate_limit_response_preserves_retry_headers_without_retrying(self):
        headers = email.message.Message()
        headers["Retry-After"] = "75"
        headers["x-should-retry"] = "false"
        error = urllib.error.HTTPError("https://provider.invalid", 429, "limited", headers, None)
        with mock.patch.object(free_models.urllib.request, "urlopen", side_effect=error):
            ok, detail = free_models._post_json("https://provider.invalid", {})
        self.assertFalse(ok)
        self.assertIn("HTTP 429", detail)
        self.assertIn("Retry-After=75", detail)
        self.assertIn("x-should-retry=false", detail)

    def test_live_probe_rejects_empty_assistant_content(self):
        for content in (None, ""):
            with self.subTest(content=content):
                http_response = mock.MagicMock()
                http_response.status = 200
                http_response.read.return_value = json.dumps(
                    {"choices": [{"message": {"content": content}}]}
                ).encode()
                context = mock.MagicMock()
                context.__enter__.return_value = http_response
                with mock.patch.object(
                    free_models.urllib.request, "urlopen", return_value=context
                ):
                    ok, detail = free_models._post_json("https://provider.invalid", {})
                self.assertFalse(ok)
                self.assertIn("empty response content", detail)

    def test_catalog_attaches_access_policy_to_each_model(self):
        sample = {
            "provider": "kilocode",
            "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
            "free": True,
            "tools": True,
            "requires_key": False,
        }
        with (
            mock.patch.object(free_models, "_kilo_models", return_value=[sample.copy()]),
            mock.patch.object(free_models, "_openrouter_models") as openrouter,
            mock.patch.object(free_models, "_opencode_models") as opencode,
            mock.patch.object(free_models, "_google_models", return_value=[]) as google,
            mock.patch.object(free_models, "_nous_models") as nous,
            mock.patch.object(free_models, "_verify", return_value=(True, "chat ok")),
        ):
            catalog = free_models.build({})
        for loader in (openrouter, opencode):
            loader.assert_called_once()
        google.assert_called_once_with({})
        nous.assert_not_called()
        self.assertEqual(catalog["counts"]["total"], 1)
        self.assertEqual(catalog["free_candidate_counts"]["kilocode"], 1)
        self.assertIn("google", catalog["free_candidate_counts"])
        model = catalog["models"][0]
        self.assertEqual(model["limit_policy"], "kilocode")
        self.assertIsNone(model["api_key_env"])
        self.assertEqual(model["verification_method"], free_models.LIVE_CHAT_VERIFICATION_METHOD)
        self.assertFalse(model["requires_key"])
        self.assertTrue(model["usable"])
        self.assertTrue(model["verified"])

    def test_keyed_provider_models_require_key_and_live_probe(self):
        sample = {
            "provider": "openrouter",
            "model": "example/free",
            "free": True,
            "tools": True,
            "requires_key": True,
        }
        with (
            mock.patch.object(free_models, "_kilo_models", return_value=[]),
            mock.patch.object(free_models, "_openrouter_models", return_value=[sample.copy()]) as openrouter,
            mock.patch.object(free_models, "_opencode_models") as opencode,
            mock.patch.object(free_models, "_google_models", return_value=[]) as google,
            mock.patch.object(free_models, "_verify", return_value=(True, "chat ok")) as verify,
        ):
            without_key = free_models.build({})
            with_key = free_models.build({"OPENROUTER_API_KEY": "test-key"})
            self.assertEqual(openrouter.call_count, 2)
        self.assertEqual(without_key["models"], [])
        self.assertEqual(without_key["free_candidate_counts"]["openrouter"], 1)
        self.assertEqual(len(with_key["models"]), 1)
        model = with_key["models"][0]
        self.assertEqual(model["api_key_env"], "OPENROUTER_API_KEY")
        self.assertTrue(model["requires_key"])
        self.assertTrue(model["usable"])
        self.assertEqual(opencode.call_count, 2)
        self.assertEqual(google.call_count, 2)
        self.assertEqual(verify.call_count, 1)

    def test_report_lists_policies_and_only_live_verified_models(self):
        catalog = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "policy_checked_at": "2026-01-01T00:00:00+00:00",
            "counts": {"free": 1, "usable": 1, "total": 1},
            "free_candidate_counts": {"kilocode": 2, "openrouter": 5, "opencode": 3, "google": 5},
            "provider_policies": free_models.PROVIDER_POLICIES,
            "models": [
                {
                    "provider": "kilocode",
                    "model": "example/free",
                    "free": True,
                    "usable": True,
                    "verified": True,
                    "requires_key": False,
                    "verification": "chat ok",
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
                {
                    "provider": "openrouter",
                    "model": "unverified-keyed",
                    "free": True,
                    "usable": False,
                    "verified": False,
                    "requires_key": True,
                    "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
                },
            ],
        }
        report = render_free_catalog.render(catalog)
        self.assertIn("UTC midnight", report)
        self.assertIn("OpenRouter API key", report)
        self.assertIn("10,000 Neurons/day at no charge", report)
        self.assertIn("$0.011 per 1,000 Neurons", report)
        self.assertIn("unknown eligibility are excluded", report)
        self.assertIn("workers-ai/configuration/open-ai-compatibility/", report)
        self.assertIn("### Live-verified free models", report)
        self.assertIn("| openrouter | 5 | 0 |", report)
        self.assertNotIn("### Not usable now", report)
        self.assertIn("example/free", report)
        self.assertNotIn("unverified-keyed", report)


if __name__ == "__main__":
    unittest.main()
