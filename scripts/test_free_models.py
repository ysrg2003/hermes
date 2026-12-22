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


class FreeModelPolicyTests(unittest.TestCase):
    def test_provider_policies_distinguish_api_keys_from_other_auth(self):
        policies = free_models.PROVIDER_POLICIES
        self.assertFalse(policies["kilocode"]["api_key_required"])
        self.assertFalse(policies["nous"]["api_key_required"])
        self.assertIn("OAuth", policies["nous"]["auth_requirement"])
        for provider in ("openrouter", "opencode", "nvidia"):
            self.assertTrue(policies[provider]["api_key_required"])
            self.assertTrue(policies[provider]["api_key_env"])
        for policy in policies.values():
            self.assertIn("reset_window", policy)
            self.assertIn("on_limit", policy)
            self.assertIn("source_url", policy)

    def test_positive_prices_in_any_dimension_disqualify_free_model(self):
        self.assertFalse(free_models._has_positive_price({"prompt": "0", "image": "0"}))
        self.assertTrue(free_models._has_positive_price({"prompt": "0", "web_search": "0.01"}))
        self.assertTrue(free_models._has_positive_price({"nested": {"completion": 1}}))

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

    def test_incomplete_refresh_preserves_existing_catalog(self):
        catalog = {
            "counts": {"total": 1, "usable": 1, "free": 1, "by_provider": {"nous": 1}},
            "errors": {"openrouter": "network unavailable"},
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir, "catalog.json")
            original = '{"existing":"catalog"}\n'
            path.write_text(original, encoding="utf-8")
            with (
                mock.patch.object(free_models.argparse.ArgumentParser, "parse_args", return_value=SimpleNamespace(output=str(path))),
                mock.patch.object(free_models, "build", return_value=catalog),
            ):
                self.assertEqual(free_models.main(), 2)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_provider_catalogs_reject_free_labels_with_positive_prices(self):
        text_model = {
            "architecture": {"output_modalities": ["text"]},
            "supported_parameters": ["tools"],
        }
        kilo_rows = [
            {"id": "bad/free", "isFree": True, "pricing": {"prompt": "0.01"}, **text_model},
            {"id": "good/free", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}, **text_model},
        ]
        with mock.patch.object(free_models, "_json", return_value={"data": kilo_rows}):
            self.assertEqual([m["model"] for m in free_models._kilo_models()], ["good/free"])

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

    def test_catalog_attaches_access_policy_to_each_model(self):
        sample = {
            "provider": "openrouter",
            "model": "example/free",
            "free": True,
            "tools": True,
            "requires_key": True,
        }
        with (
            mock.patch.object(free_models, "_kilo_models", return_value=[]),
            mock.patch.object(free_models, "_openrouter_models", return_value=[sample.copy()]),
            mock.patch.object(free_models, "_opencode_models", return_value=[]),
            mock.patch.object(free_models, "_nvidia_models", return_value=[]),
            mock.patch.object(free_models, "_groq_models", return_value=[]),
            mock.patch.object(free_models, "_nous_models", return_value=[]),
            mock.patch.object(free_models, "_verify", return_value=(False, "OPENROUTER_API_KEY not set")),
        ):
            catalog = free_models.build({})
        model = catalog["models"][0]
        self.assertEqual(model["limit_policy"], "openrouter")
        self.assertEqual(model["api_key_env"], "OPENROUTER_API_KEY")
        self.assertEqual(model["verification_method"], "live chat request")
        self.assertTrue(catalog["provider_policies"]["openrouter"]["api_key_required"])
        self.assertFalse(model["usable"])

    def test_report_lists_auth_quota_and_unavailable_models(self):
        catalog = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "policy_checked_at": "2026-01-01T00:00:00+00:00",
            "counts": {"free": 1, "usable": 0},
            "provider_policies": free_models.PROVIDER_POLICIES,
            "models": [{
                "provider": "openrouter",
                "model": "example/free",
                "free": True,
                "usable": False,
                "verification": "OPENROUTER_API_KEY not set",
                "verification_method": "live chat request",
            }],
        }
        report = render_free_catalog.render(catalog)
        self.assertIn("UTC midnight", report)
        self.assertIn("OPENROUTER_API_KEY", report)
        self.assertIn("### Not usable now", report)
        self.assertIn("example/free", report)


if __name__ == "__main__":
    unittest.main()
