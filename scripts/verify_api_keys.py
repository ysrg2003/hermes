"""Smoke-test the chat API-key command without touching real credentials.

Run through the Hermes launcher after the /key patch is applied:

    hermes --run-module verify_api_keys

The test uses a temporary HERMES_HOME, disables network verification, and
asserts that the key is written to .env, hidden from /key list, and removable.
"""
from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import tempfile
import types
from unittest import mock
from pathlib import Path

public_repo = os.environ.get("PUBLIC_REPO")
if public_repo:
    sys.path.insert(0, str(Path(public_repo) / "scripts"))
import free_models

from gateway.slash_commands_keys import API_KEYS, GatewayKeyCommandsMixin
from gateway.slash_commands_keys import normalize_provider
from gateway.slash_commands_login import GatewayLoginCommandsMixin
from gateway.run_busy import GatewayBusySessionMixin
from gateway.slash_commands_vault import GatewayVaultCommandsMixin
from gateway.slash_commands_tutorial import GatewayTutorialCommandsMixin
from gateway.secrets_vault import SecretsVault
from agent.prompt_builder import SERVICE_CONNECTION_GUIDANCE
from agent.system_prompt import _tool_guidance_block
from hermes_cli.commands import COMMAND_REGISTRY
from hermes_cli.commands_platforms import telegram_menu_commands
from tools.connectors.tool import MANAGE_CONNECTIONS_SCHEMA
from tools.connectors.targets import normalize_targets, validate_action
from hermes_cli.free_models import filter_provider_rows, format_provider_groups, merge_catalog_picker_providers, provider_groups
from tools.registry import registry as tool_registry
from tools.toolsets import _get_platform_tools, resolve_toolset
import tools.secrets_tools as secrets_tools


class _Source:
    platform = "telegram"
    chat_type = "dm"
    chat_id = "12345"
    user_id = "12345"


class _Event:
    def __init__(self, content: str) -> None:
        self.source = _Source()
        self.content = content

    def get_command_args(self) -> str:
        return self.content.split(None, 1)[1] if " " in self.content else ""


class _Runner(GatewayTutorialCommandsMixin, GatewayKeyCommandsMixin, GatewayVaultCommandsMixin):
    def __init__(self) -> None:
        self._key_pending: dict = {}
        self._vault_pending: dict = {}
        self.adapter = None

    def _delivery_adapter_for(self, source):
        return self.adapter

    def _session_key_for_source(self, source):
        return "test-session"

    def _reply_metadata(self, event):
        return None

    def _key_allowed(self, source) -> bool:
        return True

    def _vault_allowed(self, source) -> bool:
        return True


class _TutorialAdapter:
    def __init__(self) -> None:
        self.pickers = []
        self.messages = []

    async def send_choice_picker(self, **kwargs):
        self.pickers.append(kwargs)
        return types.SimpleNamespace(success=True)

    async def send(self, chat_id, text, metadata=None):
        self.messages.append((chat_id, text))
        return types.SimpleNamespace(success=True)


def _run(coro):
    return asyncio.run(coro)


def main() -> int:
    # The vault must be a real registered plain command, not only a handler method.
    registry = COMMAND_REGISTRY
    registry_names = set(registry) if isinstance(registry, dict) else {getattr(c, "name") for c in registry}
    assert "vault" in registry_names, "vault missing from COMMAND_REGISTRY"
    assert "key" in registry_names, "key missing from COMMAND_REGISTRY"
    assert "login" in registry_names, "login missing from COMMAND_REGISTRY"
    assert "tutorial" in registry_names, "tutorial missing from COMMAND_REGISTRY"
    assert "guide" in registry_names, "guide missing from COMMAND_REGISTRY"
    assert "start" in registry_names, "start missing from COMMAND_REGISTRY"
    assert "github" in registry_names, "github missing from COMMAND_REGISTRY"
    assert _tool_guidance_block(types.SimpleNamespace(
        valid_tool_names={"manage_connections"}
    )) == SERVICE_CONNECTION_GUIDANCE
    assert _tool_guidance_block(types.SimpleNamespace(valid_tool_names={"clarify"})) is None
    assert "https://mcp.vercel.com" in MANAGE_CONNECTIONS_SCHEMA["description"]
    managed_targets, mcp_targets, target_error = normalize_targets([{
        "name": "vercel", "mcp": True, "url": "https://mcp.vercel.com", "auth": "oauth",
    }])
    assert target_error is None, target_error
    assert validate_action("install", managed_targets, mcp_targets) is None
    assert normalize_provider("Google AI Studio") == "google"
    assert normalize_provider("gemini") == "google"
    assert normalize_provider("cloudflare") == "cloudflare"
    assert normalize_provider("cloudflare-workers-ai") == "cloudflare"
    assert API_KEYS["cloudflare"] == ("CLOUDFLARE_API_TOKEN", "Cloudflare Workers AI")
    assert normalize_provider("nvidia") is None
    assert normalize_provider("groq") is None
    saved_account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    os.environ.pop("CLOUDFLARE_ACCOUNT_ID", None)
    try:
        assert GatewayKeyCommandsMixin._test_api_key(
            _Runner(), "cloudflare", "test-token"
        )[1].startswith("CLOUDFLARE_ACCOUNT_ID is unset")
        os.environ["CLOUDFLARE_ACCOUNT_ID"] = "test-account"
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b"{}"
        with mock.patch("gateway.slash_commands_keys.urllib.request.urlopen", return_value=response) as urlopen:
            ok, detail = GatewayKeyCommandsMixin._test_api_key(
                _Runner(), "cloudflare", "test-token"
            )
        assert ok and "HTTP 200" in detail
        request = urlopen.call_args.args[0]
        assert request.full_url == "https://api.cloudflare.com/client/v4/accounts/test-account/ai/models/search"
        assert request.get_header("Authorization") == "Bearer test-token"
        assert "test-token" not in detail
    finally:
        if saved_account_id is None:
            os.environ.pop("CLOUDFLARE_ACCOUNT_ID", None)
        else:
            os.environ["CLOUDFLARE_ACCOUNT_ID"] = saved_account_id
    # The Telegram menu caps at 60 slots; key/vault must survive the cap.
    menu, _hidden = telegram_menu_commands(60)
    menu_names = {name for name, _desc in menu}
    assert "key" in menu_names, "key missing from Telegram command menu"
    assert "vault" in menu_names, "vault missing from Telegram command menu"
    assert "login" in menu_names, "login missing from Telegram command menu"
    assert "tutorial" in menu_names, "tutorial missing from Telegram command menu"
    assert "guide" in menu_names, "guide missing from Telegram command menu"
    assert "start" in menu_names, "start missing from Telegram command menu"
    assert "github" in menu_names, "github missing from Telegram command menu"
    assert "vault" in GatewayBusySessionMixin._PLAIN_COMMANDS, "vault missing from busy plain commands"
    assert "vault" in GatewayBusySessionMixin._IDLE_COMMANDS, "vault missing from idle commands"
    assert "tutorial" in GatewayBusySessionMixin._PLAIN_COMMANDS, "tutorial missing from busy commands"
    assert "tutorial" in GatewayBusySessionMixin._IDLE_COMMANDS, "tutorial missing from idle commands"
    assert "guide" in GatewayBusySessionMixin._PLAIN_COMMANDS, "guide missing from busy commands"
    assert "guide" in GatewayBusySessionMixin._IDLE_COMMANDS, "guide missing from idle commands"
    assert "start" in GatewayBusySessionMixin._PLAIN_COMMANDS, "start missing from busy commands"
    assert "start" in GatewayBusySessionMixin._IDLE_COMMANDS, "start missing from idle commands"
    assert "github" in GatewayBusySessionMixin._PLAIN_COMMANDS, "github missing from busy commands"
    assert "github" in GatewayBusySessionMixin._IDLE_COMMANDS, "github missing from idle commands"

    old_home = os.environ.get("HERMES_HOME")
    temp = tempfile.TemporaryDirectory(prefix="hermes-key-test-")
    os.environ["HERMES_HOME"] = temp.name
    os.environ["HERMES_KEY_VERIFY"] = "0"
    try:
        runner = _Runner()
        tutorial = GatewayTutorialCommandsMixin._handle_tutorial_command.__get__(runner, GatewayTutorialCommandsMixin)
        tutorial_text = _run(tutorial(_Event("/tutorial")))
        assert "/login" in tutorial_text and "/key google" in tutorial_text, tutorial_text
        assert "لا ترسل كلمات المرور هنا" in tutorial_text, tutorial_text
        login_tutorial = GatewayLoginCommandsMixin._handle_login_command.__get__(runner, GatewayLoginCommandsMixin)
        login_tutorial_text = _run(login_tutorial(_Event("/login tutorial")))
        assert login_tutorial_text == tutorial_text, login_tutorial_text
        for command in ("guide", "start"):
            handler = getattr(GatewayTutorialCommandsMixin, f"_handle_{command}_command")
            assert _run(handler.__get__(runner, GatewayTutorialCommandsMixin)(_Event(f"/{command}"))) == tutorial_text

        available = mock.Mock(return_value=True)
        connector_config = types.ModuleType("tools.connectors.gateway.config")
        connector_config.connectors_available = available
        connector_gateway = types.ModuleType("tools.connectors.gateway")
        connector_gateway.config = connector_config
        connector_tool = types.ModuleType("tools.connectors.tool")
        connector_tool.manage_connections = mock.Mock(
            return_value='{"connectors":[{"connector":"gmail","connected":false}]}',
        )
        with mock.patch.dict(sys.modules, {
            "tools.connectors.gateway": connector_gateway,
            "tools.connectors.gateway.config": connector_config,
            "tools.connectors.tool": connector_tool,
        }):
            native_result = _run(GatewayTutorialCommandsMixin._tutorial_manage_connections(
                runner, {"action": "status", "kind": "hosted"}
            ))
            assert native_result["connectors"][0]["connector"] == "gmail"
            assert connector_tool.manage_connections.call_args.args[0] == {"action": "status", "kind": "hosted"}
            assert connector_tool.manage_connections.call_args.kwargs["connectors_available"] is available

            # Keep the error path inside the mock patch: outside it, the real
            # manage_connections returns a connector list and the error branch is skipped.
            connector_tool.manage_connections.side_effect = RuntimeError("simulated connector failure")
            connection_error = _run(GatewayTutorialCommandsMixin._tutorial_manage_connections(
                runner, {"action": "status", "kind": "hosted"}
            ))
            assert connection_error["error"].startswith(
                "Hermes connection action failed (RuntimeError)."
            )
            assert "simulated connector failure" not in connection_error["error"]

        # When Hermes has no GitHub connector, use the registered official CLI alternative.
        runner.adapter = _TutorialAdapter()

        async def no_hosted_connectors(args):
            return {"connectors": []}

        runner._tutorial_manage_connections = no_hosted_connectors
        runner._tutorial_existing_github_auth = mock.AsyncMock(return_value=None)
        runner._tutorial_github_cli_fallback = mock.AsyncMock()
        with mock.patch("gateway.approval_actor.opener_authority", return_value=None):
            awaitable = GatewayTutorialCommandsMixin._tutorial_service_step.__get__(
                runner, GatewayTutorialCommandsMixin
            )(_Event("/guide"), _Source.chat_id, "github")
            _run(awaitable)
            github_fallback = runner.adapter.pickers[-1]
            assert {choice["value"] for choice in github_fallback["choices"]} == {
                "github_cli", "continue",
            }
            _run(github_fallback["on_choice_selected"](_Source.chat_id, "github_cli"))
            runner._tutorial_github_cli_fallback.assert_awaited_once()

        # Existing Hermes GitHub credentials take precedence over an additional login.
        runner.adapter = _TutorialAdapter()
        runner._tutorial_existing_github_auth = mock.AsyncMock(return_value="github-app")
        with mock.patch("gateway.approval_actor.opener_authority", return_value=None):
            _run(GatewayTutorialCommandsMixin._tutorial_service_step.__get__(
                runner, GatewayTutorialCommandsMixin
            )(_Event("/guide"), _Source.chat_id, "github"))
        assert any("github-app" in text for _, text in runner.adapter.messages)
        assert runner.adapter.pickers, "existing GitHub auth did not advance the guide"
        runner._tutorial_github_cli_fallback.reset_mock()
        _run(GatewayTutorialCommandsMixin._handle_github_command.__get__(
            runner, GatewayTutorialCommandsMixin
        )(_Event("/github")))
        assert any("اتصال GitHub موجودًا داخل Hermes" in text for _, text in runner.adapter.messages)
        runner._tutorial_github_cli_fallback.assert_not_awaited()

        # The CLI login uses an isolated, private config directory, not Actions' service token.
        with mock.patch.dict(os.environ, {
            "HERMES_HOME": temp.name,
            "GH_TOKEN": "actions-token",
            "GITHUB_TOKEN": "actions-token",
        }), mock.patch(
            "gateway.slash_commands_tutorial.shutil.which",
            side_effect=lambda name: "/usr/bin/gh" if name == "gh" else None,
        ):
            gh, gh_env = GatewayTutorialCommandsMixin._tutorial_github_cli_env()
        assert gh
        assert "GH_TOKEN" not in gh_env and "GITHUB_TOKEN" not in gh_env
        assert "BROWSER" not in gh_env
        assert gh_env["GH_CONFIG_DIR"] == str(Path(temp.name, "gh-auth"))
        assert stat.S_IMODE(Path(temp.name, "gh-auth").stat().st_mode) == 0o700

        unsafe_home = Path(temp.name, "unsafe-home")
        unsafe_home.mkdir()
        redirect_target = Path(temp.name, "redirect-target")
        redirect_target.mkdir()
        (unsafe_home / "gh-auth").symlink_to(redirect_target, target_is_directory=True)
        with mock.patch.dict(os.environ, {"HERMES_HOME": str(unsafe_home)}):
            try:
                GatewayTutorialCommandsMixin._tutorial_github_cli_env()
            except OSError:
                pass
            else:
                raise AssertionError("GitHub CLI config followed a symlink")
        assert not list(redirect_target.iterdir()), "symlink target was modified"

        runner.adapter = _TutorialAdapter()
        with mock.patch.object(
            GatewayTutorialCommandsMixin, "_tutorial_github_cli_env", side_effect=OSError("unsafe path")
        ), mock.patch("gateway.slash_commands_tutorial.logger.warning"):
            _run(GatewayTutorialCommandsMixin._tutorial_github_cli_fallback(
                runner, _Event("/guide"), _Source.chat_id
            ))
        assert any("تعذر تجهيز مساحة آمنة" in text for _, text in runner.adapter.messages)

        # The worker relays only the official device URL/code, then checks the resulting account.
        fake_gh = Path(temp.name, "fake-gh")
        github_auth_marker = Path(temp.name, "github-auth-continued")
        fake_gh.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys, time\n"
            "if sys.argv[1:3] == ['auth', 'login']:\n"
            " if '--clipboard=false' not in sys.argv: sys.exit(9)\n"
            " print('Your one-time code is: ABCD-EFGH', flush=True)\n"
            " sys.stdin.readline()\n"
            " open(os.environ['GITHUB_AUTH_MARKER'], 'w').close()\n"
            " time.sleep(0.2)\n"
            "elif sys.argv[1:3] == ['api', 'user']:\n"
            " print('test-account')\n",
            encoding="utf-8",
        )
        fake_gh.chmod(0o700)

        async def run_fake_github_auth():
            runner.adapter = _TutorialAdapter()
            runner._tutorial_next_account_step = mock.AsyncMock()
            auth_lock = __import__("threading").Lock()
            auth_active = {_Source.chat_id}
            await asyncio.to_thread(
                GatewayTutorialCommandsMixin._tutorial_github_cli_worker,
                runner, _Event("/guide"), _Source.chat_id, str(fake_gh),
                {**gh_env, "GITHUB_AUTH_MARKER": str(github_auth_marker)},
                asyncio.get_running_loop(), auth_lock, auth_active,
            )
            assert any("github.com/login/device" in text and "ABCD-EFGH" in text
                       for _, text in runner.adapter.messages)
            assert github_auth_marker.exists(), "GitHub CLI stayed blocked at its terminal prompt"
            assert any("test-account" in text for _, text in runner.adapter.messages)
            runner._tutorial_next_account_step.assert_awaited_once()
            assert not auth_active

        _run(run_fake_github_auth())
        del runner._tutorial_next_account_step

        runner.adapter = _TutorialAdapter()
        runner._tutorial_github_auth_lock = __import__("threading").Lock()
        runner._tutorial_github_auth_active = {_Source.chat_id}
        with mock.patch.object(
            GatewayTutorialCommandsMixin, "_tutorial_github_cli_env",
            return_value=(str(fake_gh), gh_env),
        ), mock.patch.object(
            GatewayTutorialCommandsMixin, "_tutorial_github_cli_identity",
            return_value=None,
        ):
            _run(GatewayTutorialCommandsMixin._tutorial_github_cli_fallback.__get__(
                runner, GatewayTutorialCommandsMixin
            )(_Event("/github"), _Source.chat_id))
        assert any("لم أتأكد بعد من إرسال رمز الجهاز" in text for _, text in runner.adapter.messages)
        assert not any("أكمل الرمز الذي أرسلته لك" in text for _, text in runner.adapter.messages)
        del runner._tutorial_github_auth_lock
        del runner._tutorial_github_auth_active

        # The guide advances only after login is verified and uses Hermes' hosted OAuth connectors.
        runner.adapter = _TutorialAdapter()

        async def fake_login(event):
            return "LOGIN FLOW STARTED"

        runner._handle_login_command = fake_login
        with mock.patch("gateway.approval_actor.opener_authority", return_value=None):
            assert _run(tutorial(_Event("/tutorial"))) is None
            welcome = runner.adapter.pickers[-1]
            assert {choice["value"] for choice in welcome["choices"]} == {"start", "skip_login"}
            _run(welcome["on_choice_selected"](_Source.chat_id, "start"))
            login_step = runner.adapter.pickers[-1]
            assert "الخطوة 1" in login_step["title"]
            _run(login_step["on_choice_selected"](_Source.chat_id, "login"))
            assert any("LOGIN FLOW STARTED" in text for _, text in runner.adapter.messages)
            login_wait = runner.adapter.pickers[-1]
            assert {choice["value"] for choice in login_wait["choices"]} == {"check", "skip"}
            assert "تحقق" in login_wait["title"]

            # A login check that fails keeps the user in the login step; success advances.
            with mock.patch("hermes_cli.anon_auth.current_nous_state", return_value=object()), \
                    mock.patch("hermes_cli.anon_auth.holds_signed_in_account", return_value=False):
                _run(login_wait["on_choice_selected"](_Source.chat_id, "check"))
            assert runner.adapter.pickers[-1]["title"].startswith("أكمل تسجيل الدخول")

            google_calls = []
            google_connected = False

            async def fake_connections(args):
                nonlocal google_connected
                google_calls.append(args)
                if args["action"] == "status" and args.get("connectors"):
                    google_connected = True
                    return {"connectors": [{"connector": "gmail", "name": "Gmail", "connected": True}]}
                if args["action"] == "status":
                    return {"connectors": [
                        {"connector": "gmail", "name": "Gmail", "connected": google_connected},
                        {"connector": "google_drive", "name": "Google Drive", "connected": True},
                        {"connector": "github", "name": "GitHub", "connected": True},
                    ]}
                return {"targets": [{
                    "name": "gmail",
                    "state": "initiated",
                    "connect_url": "https://accounts.google.com/o/oauth2/auth?state=verified",
                }]}

            runner._tutorial_manage_connections = fake_connections
            with mock.patch("hermes_cli.anon_auth.current_nous_state", return_value=object()), \
                    mock.patch("hermes_cli.anon_auth.holds_signed_in_account", return_value=True):
                _run(runner.adapter.pickers[-1]["on_choice_selected"](_Source.chat_id, "check"))
            google_picker = runner.adapter.pickers[-1]
            assert "Google" in google_picker["title"]
            assert {choice["value"] for choice in google_picker["choices"]} == {"gmail", "continue", "back"}
            _run(google_picker["on_choice_selected"](_Source.chat_id, "gmail"))
            assert any("accounts.google.com" in text for _, text in runner.adapter.messages)
            assert any("لا ترسل كلمة المرور" in text for _, text in runner.adapter.messages)
            check_picker = runner.adapter.pickers[-1]
            assert {choice["value"] for choice in check_picker["choices"]} == {"check", "back"}
            _run(check_picker["on_choice_selected"](_Source.chat_id, "check"))
            assert google_calls[-1]["action"] == "status"
            assert any("تم التحقق من اتصال" in text for _, text in runner.adapter.messages)
            provider_step = runner.adapter.pickers[-1]
            assert "cloudflare" in {choice["value"] for choice in provider_step["choices"]}
            assert "google" in {choice["value"] for choice in provider_step["choices"]}
            assert "github" in {choice["value"] for choice in provider_step["choices"]}

            # The status callback also discovers GitHub rather than claiming it is unavailable.
            github_connected = False

            async def fake_github_connections(args):
                nonlocal github_connected
                if args["action"] == "status" and args.get("connectors"):
                    github_connected = True
                    return {"connectors": [{"connector": "github", "name": "GitHub", "connected": True}]}
                if args["action"] == "status":
                    return {"connectors": [{"connector": "github", "name": "GitHub", "connected": github_connected}]}
                return {"targets": [{
                    "name": "github",
                    "state": "initiated",
                    "connect_url": "https://github.com/login/oauth/authorize?state=verified",
                }]}

            runner._tutorial_manage_connections = fake_github_connections
            _run(provider_step["on_choice_selected"](_Source.chat_id, "github"))
            github_picker = runner.adapter.pickers[-1]
            assert {choice["value"] for choice in github_picker["choices"]} == {"github", "continue", "back"}
            _run(github_picker["on_choice_selected"](_Source.chat_id, "github"))
            assert any("github.com/login/oauth/authorize" in text for _, text in runner.adapter.messages)
            _run(runner.adapter.pickers[-1]["on_choice_selected"](_Source.chat_id, "check"))
            provider_step = runner.adapter.pickers[-1]
            assert any("تم التحقق من اتصال" in text for _, text in runner.adapter.messages)

            saved_cf_key = os.environ.pop("CLOUDFLARE_API_TOKEN", None)
            saved_cf_account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
            os.environ["CLOUDFLARE_ACCOUNT_ID"] = "test-account"
            try:
                _run(provider_step["on_choice_selected"](_Source.chat_id, "cloudflare"))
            finally:
                if saved_cf_key is not None:
                    os.environ["CLOUDFLARE_API_TOKEN"] = saved_cf_key
                if saved_cf_account_id is None:
                    os.environ.pop("CLOUDFLARE_ACCOUNT_ID", None)
                else:
                    os.environ["CLOUDFLARE_ACCOUNT_ID"] = saved_cf_account_id
            assert runner._key_pending, "Cloudflare tutorial button did not invoke /key"
            assert "CLOUDFLARE_ACCOUNT_ID" in runner.adapter.pickers[-1]["title"]

        # Unbound calls keep the test independent of GatewayRunner construction.
        handle = GatewayKeyCommandsMixin._handle_key_command.__get__(runner, GatewayKeyCommandsMixin)
        pending_reply = GatewayKeyCommandsMixin._hm_pending_key_reply.__get__(runner, GatewayKeyCommandsMixin)
        vault_handle = GatewayVaultCommandsMixin._handle_vault_command.__get__(runner, GatewayVaultCommandsMixin)
        vault_pending = GatewayVaultCommandsMixin._hm_pending_vault_reply.__get__(runner, GatewayVaultCommandsMixin)

        start = _Event("/key openrouter")
        first = _run(handle(start))
        assert "الرسالة التالية" in first, first
        assert not Path(temp.name, ".env").exists() or "OPENROUTER_API_KEY" not in Path(temp.name, ".env").read_text()

        key = "sk-test-1234567890"
        second = _Event(key)
        stored = _run(pending_reply(second, second.source))
        assert "تم حفظ" in stored, stored
        assert key not in stored, stored
        env_path = Path(temp.name, ".env")
        assert env_path.exists(), ".env was not created"
        assert f"OPENROUTER_API_KEY={key}" in env_path.read_text(), "key not written to .env"

        listed = _run(handle(_Event("/key list")))
        assert "مضبوط" in listed, listed
        assert key not in listed, "key leaked in /key list"

        removed = _run(handle(_Event("/key remove openrouter")))
        assert "تم حذف" in removed, removed
        assert f"OPENROUTER_API_KEY={key}" not in env_path.read_text(), "key still present after remove"

        multiline_start = _Event("/key openrouter")
        _run(handle(multiline_start))
        multiline_reply = _run(pending_reply(_Event("line one\nline two"), multiline_start.source))
        assert "سطر واحد" in multiline_reply, multiline_reply
        assert not runner._key_pending, "invalid provider key remained pending"
        assert "OPENROUTER_API_KEY=" not in env_path.read_text(), "multiline provider key was saved"

        # A general vault entry must be encrypted, hidden from list, bindable to an env
        # var, and removable without leaking the value.
        vault_start = _Event("/vault set github_token")
        vault_first = _run(vault_handle(vault_start))
        assert "الرسالة التالية" in vault_first, vault_first
        vault_secret = "  ***  "
        vault_stored = _run(vault_pending(_Event(vault_secret), vault_start.source))
        assert "تم حفظ" in vault_stored, vault_stored
        assert vault_secret not in vault_stored, "vault value leaked in reply"
        assert not runner._vault_pending, "pending vault capture was not cleared after saving"
        unrelated = _Event("ممتاز، أخبرني قيمة سر github_token")
        assert _run(vault_pending(unrelated, unrelated.source)) is None
        assert SecretsVault().get("github_token") == vault_secret, "stored secret changed or whitespace was lost"
        vault_listed = _run(vault_handle(_Event("/vault list")))
        assert "github_token" in vault_listed, vault_listed
        assert vault_secret not in vault_listed, "vault value leaked in /vault list"
        get_result = json.loads(secrets_tools._vault_get({"name": "github_token"}))
        assert get_result == {"success": True, "name": "github_token", "value": vault_secret}
        missing_result = secrets_tools._vault_get({"name": "missing_secret"})
        assert "No secret named" in missing_result
        vault_dir = Path(temp.name, "vault")
        blob = (vault_dir / "secrets.json.enc").read_bytes()
        assert vault_secret.encode() not in blob, "vault plaintext found in ciphertext"
        if os.name == "posix":
            assert stat.S_IMODE((vault_dir / "secrets.json.enc").stat().st_mode) == 0o600
            assert stat.S_IMODE((vault_dir / "secrets.key").stat().st_mode) == 0o600
            assert stat.S_IMODE(vault_dir.stat().st_mode) == 0o700
        bound = _run(vault_handle(_Event("/vault env github_token GITHUB_TOKEN")))
        assert "GITHUB_TOKEN" in bound, bound
        assert vault_secret not in bound, "vault value leaked in /vault env"
        assert os.environ.get("GITHUB_TOKEN") == vault_secret
        vault_removed = _run(vault_handle(_Event("/vault remove github_token")))
        assert "تم حذف" in vault_removed, vault_removed
        assert "github_token" not in _run(vault_handle(_Event("/vault list")))
        assert "GITHUB_TOKEN" not in os.environ

        # Pending vault collection must not swallow commands or persist a cancel message as a secret.
        pending_event = _Event("/vault set pending_test")
        first = _run(vault_handle(pending_event))
        assert "الرسالة التالية" in first, first
        vault_pending = GatewayVaultCommandsMixin._hm_pending_vault_reply.__get__(runner, GatewayVaultCommandsMixin)
        cancel = _Event("/vault cancel")
        assert _run(vault_pending(cancel, cancel.source)) is None, "pending /vault cancel was swallowed"
        assert not runner._vault_pending, "pending vault capture survived cancel"
        assert "ألغيت" in _run(vault_handle(cancel))
        assert SecretsVault().get("pending_test") is None, "cancel text was stored as a secret"

        # A provider key cannot make an unprobed model selectable.
        os.environ["PUBLIC_REPO"] = ""  # skip the external configure script in the unit test
        previous_openrouter_key = os.environ.pop("OPENROUTER_API_KEY", None)
        catalog = Path(temp.name, "free-models.json")
        catalog.write_text(json.dumps({"models": [
            {
                "provider": "openrouter", "model": "openrouter/free", "free": True,
                "requires_key": True, "api_key_env": "OPENROUTER_API_KEY",
                "verified": False, "usable": False,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
            {
                "provider": "kilocode", "model": "kilo-auto/free", "free": True,
                "requires_key": False, "verified": True, "usable": True,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
        ], "free_candidate_counts": {"kilocode": 1, "openrouter": 1, "cloudflare": 0},
            "provider_policies": free_models.PROVIDER_POLICIES,
            "free_candidate_model_samples": {"kilocode": ["kilo-auto/free"], "openrouter": ["openrouter/free"], "cloudflare": []}}), encoding="utf-8")
        groups = provider_groups()
        group_text = chr(10).join(format_provider_groups(groups, "free-kilocode"))
        assert "Kilo" in group_text and "OpenRouter" in group_text, group_text
        assert "Cloudflare Workers AI" in group_text, group_text
        assert "1 free candidates; 0 live-verified" in group_text, group_text
        assert "openrouter/free" not in group_text, group_text
        pending_picker = merge_catalog_picker_providers([
            {"slug": "free-openrouter", "models": ["openrouter/free"], "total_models": 1},
        ])
        openrouter_picker = [provider for provider in pending_picker if provider["slug"] == "free-openrouter"]
        assert len(openrouter_picker) == 1 and openrouter_picker[0]["needs_key"], pending_picker
        assert openrouter_picker[0]["usable_models"] == [], pending_picker
        _run(handle(_Event("/key openrouter")))
        second_key = "sk-test-2"
        stored2 = _run(pending_reply(_Event(second_key), _Event(second_key).source))
        assert "تم حفظ" in stored2, stored2
        assert not runner._key_pending, "provider-key follow-up remained pending after capture"
        unlocked = json.loads(catalog.read_text(encoding="utf-8"))["models"]
        assert next(m for m in unlocked if m["provider"] == "openrouter").get("usable") is False
        assert next(m for m in unlocked if m["provider"] == "kilocode").get("usable") is True
        groups = provider_groups()
        group_text = chr(10).join(format_provider_groups(groups, "free-kilocode"))
        assert "Kilo" in group_text and "OpenRouter" in group_text, group_text
        assert "1 free candidates; 0 live-verified" in group_text, group_text
        assert "kilo-auto/free" in group_text and "openrouter/free" not in group_text, group_text

        # The interactive picker must expose only live-verified entries whose
        # required credentials are available to this runtime.
        catalog.write_text(json.dumps({"models": [
            {
                "provider": "kilocode", "model": "kilo-auto/free", "free": True,
                "requires_key": False, "verified": True, "usable": True,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
            {
                "provider": "kilocode", "model": "upstage/solar-mini-4-5-free", "free": True,
                "requires_key": False, "verified": False, "usable": False,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
            {
                "provider": "openrouter", "model": "google/gemma-4-26b-a4b-it:free", "free": True,
                "requires_key": True, "verified": False, "usable": False,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
            {
                "provider": "google", "model": "gemini-4-hydrogen", "free": True,
                "requires_key": True, "api_key_env": "GEMINI_API_KEY",
                "verified": False, "usable": False,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
            {
                "provider": "opencode", "model": "big-pickle", "free": True,
                "requires_key": True, "verified": False, "usable": False,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
            {
                "provider": "nous", "model": "upstage/solar-mini-4-5:free", "free": True,
                "requires_key": False, "verified": False, "usable": False,
                "verification_method": "catalog listing only; live inference not tested",
            },
        ]}), encoding="utf-8")
        fake_providers = [
            {"slug": "free-kilocode", "name": "free-kilocode", "models": ["kilo-auto/free", "upstage/solar-mini-4-5-free"], "total_models": 2, "is_current": True},
            {"slug": "kilocode", "name": "Kilo Code", "models": ["kilo-auto/free", "upstage/solar-mini-4-5-free"], "total_models": 2},
            {"slug": "free-openrouter", "name": "free-openrouter", "models": ["openrouter/free"], "total_models": 1},
            {"slug": "free-google", "name": "free-google", "models": ["gemini-4-hydrogen"], "total_models": 1},
            {"slug": "nous", "name": "Nous", "models": ["upstage/solar-mini-4-5:free"], "total_models": 1},
        ]
        merged = merge_catalog_picker_providers(fake_providers)
        by_slug = {p["slug"]: p for p in merged}
        assert len(by_slug) == len(merged), "duplicate picker provider rows"
        assert {"free-kilocode", "nous", "free-cloudflare"}.issubset(by_slug), by_slug
        assert by_slug["free-kilocode"]["models"] == ["kilo-auto/free"]
        assert set(by_slug["free-kilocode"]["usable_models"]) == {"kilo-auto/free"}
        assert by_slug["kilocode"]["models"] == ["kilo-auto/free"]
        assert set(by_slug["kilocode"]["usable_models"]) == {"kilo-auto/free"}
        regular_kilo_rows = filter_provider_rows([{
            "slug": "kilocode", "models": ["kilo-auto/free", "upstage/solar-mini-4-5-free"],
        }])
        assert regular_kilo_rows == [{
            "slug": "kilocode", "models": ["kilo-auto/free"],
            "usable_models": ["kilo-auto/free"], "total_models": 1,
        }], regular_kilo_rows
        assert by_slug["nous"]["models"] == ["upstage/solar-mini-4-5:free"]
        assert by_slug["free-cloudflare"]["setup_action"]

        # A keyed provider is included only when its API key is configured and
        # the catalog records a successful live probe.
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        catalog.write_text(json.dumps({"models": [
            {
                "provider": "kilocode", "model": "kilo-auto/free", "free": True,
                "requires_key": False, "verified": True, "usable": True,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
            {
                "provider": "openrouter", "model": "openrouter/free", "free": True,
                "requires_key": True, "api_key_env": "OPENROUTER_API_KEY",
                "verified": True, "usable": True,
                "verification_method": free_models.LIVE_CHAT_VERIFICATION_METHOD,
            },
        ]}), encoding="utf-8")
        groups = provider_groups()
        group_text = chr(10).join(format_provider_groups(groups, "free-kilocode"))
        assert "Kilo" in group_text and "OpenRouter" in group_text, group_text
        merged = merge_catalog_picker_providers(fake_providers)
        by_slug = {p["slug"]: p for p in merged}
        assert set(by_slug) == {"free-kilocode", "kilocode", "free-openrouter", "nous", "free-cloudflare"}, by_slug
        assert by_slug["free-openrouter"]["models"] == ["openrouter/free"]
        if previous_openrouter_key is None:
            os.environ.pop("OPENROUTER_API_KEY", None)
        else:
            os.environ["OPENROUTER_API_KEY"] = previous_openrouter_key

        secret_tools = {
            "vault_set", "vault_list", "vault_get", "vault_remove", "vault_bind_env",
            "vault_unbind_env", "provider_key_set", "provider_key_list", "provider_key_remove",
        }
        telegram_toolset_names = {
            "secrets", "web", "browser", "terminal", "file", "code_execution",
            "vision", "image_gen", "tts", "skills", "todo", "memory",
            "session_search", "connections", "clarify", "delegation", "cronjob",
            "computer_use",
        }
        telegram_toolsets = _get_platform_tools(
            {"platform_toolsets": {"telegram": sorted(telegram_toolset_names)}},
            "telegram",
            include_default_mcp_servers=False,
        )
        assert telegram_toolset_names <= telegram_toolsets, (
            f"Telegram toolsets missing: {sorted(telegram_toolset_names - telegram_toolsets)}"
        )
        assert secret_tools <= set(resolve_toolset("secrets")), "secret toolset is incomplete"
        expected_tools_by_toolset = {
            "secrets": secret_tools,
            "web": {"web_search", "web_extract"},
            "browser": {"browser_exec", "browser_cdp", "browser_dialog", "browser_vault"},
            "terminal": {"terminal", "process_manage"},
            "file": {"read_file", "write_file", "patch", "search_files"},
            "code_execution": {"execute_code"},
            "vision": {"vision_analyze"},
            "image_gen": {"image_generate"},
            "tts": {"text_to_speech"},
            "skills": {"skills_list", "skill_view", "skill_manage"},
            "todo": {"todo_list"},
            "memory": {"memory"},
            "session_search": {"session_search"},
            "connections": {"manage_connections"},
            "clarify": {"clarify"},
            "delegation": {"delegate_task"},
            "cronjob": {"cronjob_manage"},
            "computer_use": {"computer_use"},
        }
        for toolset_name, expected_tools in expected_tools_by_toolset.items():
            resolved = set(resolve_toolset(toolset_name))
            assert expected_tools <= resolved, (
                f"{toolset_name} missing tools: {sorted(expected_tools - resolved)}"
            )
            assert toolset_name in telegram_toolsets, f"{toolset_name} missing for Telegram"
        for tool_name in secret_tools:
            entry = tool_registry.get_entry(tool_name)
            assert entry is not None, f"agent tool missing: {tool_name}"
            assert entry.toolset == "secrets", f"agent tool uses wrong toolset: {tool_name}"
        print("API key chat command OK (store/list/remove, vault, verified credential-aware catalog filtering, tools, no echo)")
        return 0
    finally:
        if old_home is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = old_home
        temp.cleanup()


if __name__ == "__main__":
    sys.exit(main())