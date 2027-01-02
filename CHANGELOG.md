# Changelog

## Unreleased — reliable service connection setup

- Make GitHub CLI device authorization headless-safe, explicitly deliver its device code, and fail visibly when no code arrives within 60 seconds instead of leaving a stale pending request.
- Report thrown or unavailable hosted-connection tool errors without exposing internal exception details; do not tell users that a code was sent unless it was received.
- Apply a built-in-first connection policy: use Hermes-native connectors/providers/MCPs when available, otherwise the simplest official method (documented OAuth/API key/MCP config), with step-by-step chat/guide guidance, AI troubleshooting, vault-only secrets, and verification before claiming success.

## Unreleased — free-model quota and credential audit

- Record whether each provider requires an API key, separate OAuth, published quota/reset windows, and provider-specific 429 handling guidance.
- Reject free model catalog entries with any positive published price dimension and retain `Retry-After`/`x-should-retry` on verifier 429 responses.
- Render access/quota policy alongside the daily model catalog and add offline tests for pricing, credentials, rate limits, and reporting.
- Fail incomplete catalog refreshes before writing output, preserving the last complete snapshot when a provider is unreachable.
- Refuse model selection/configuration when the checked-in pricing and availability snapshot is older than 36 hours.
- Restrict Kilo to the two requested free Nemotron models; query other supported providers only when their Actions API key is configured, then include only free models that pass a live chat probe.
- Pass configured provider credentials to model selection, runtime configuration, and `/model`; reject pinned models unless they are currently verified and usable.
- Prefer Nemotron 3 Ultra, then Nemotron 3.5 Super VL, while retaining Hermes' native Nous Portal provider and authenticated models in `/model`.
- Show free-candidate counts for other providers and allow users to add a provider key through private chat; persist it securely, refresh the provider catalog, and expose only models that pass live probes.
- Remove NVIDIA and Groq as supported model providers; add Google AI Studio Gemini free-tier discovery, key capture, catalog verification, and runtime configuration.
- Add an optional button-driven `/tutorial` and `/login tutorial` guide, with each step invoking the existing login, key, or model command handler.
- Add Cloudflare Workers AI discovery and live verification for account models available under its shared free daily Neuron allowance; exclude models requiring paid billing and document token/account-ID setup and quota limits.
- Keep Cloudflare Workers AI visible in `/model` with an explicit setup action even when its account has not discovered free models yet.

## Unreleased — one-turn vault disclosure authorization

- Require an explicit request in the current message before revealing a named vault value; ambiguous follow-ups no longer inherit permission from earlier turns.
- Clarify that `/vault list` exposes names only and that values from prior disclosures must not be repeated from conversation history.

## Unreleased — Telegram vault tool availability

- Register vault and provider-key agent tools under a dedicated configurable `secrets` toolset, and enable/verify it on Telegram after restoring persisted configuration.
- Extend the API-key smoke check to confirm the `secrets` toolset resolves for Telegram and owns each vault/provider-key tool.

## Unreleased — native Linux runtime integration

- Enable Hermes' standard Telegram tool groups, including native terminal/process and filesystem capabilities, after restoring persisted configuration.
- Launch the native gateway with the checked-out repository as its working directory and verify Linux/workspace readiness before startup.

## Unreleased — explicit vault retrieval

- Add the `vault_get` agent tool so an explicitly requested named secret can be retrieved; ordinary listings and confirmations still omit values.
- Direct the agent to bind secrets for task use and retrieve a value only on an explicit request in the private chat.
- Make natural-language vault use the default: check saved entries proactively, ask only for missing details, and save/bind user-provided values without requiring slash commands.

## v2.0.1 — explicit vault policy

- Clarify that the browser vault (`hermes vault add`, login/payment/address) is not for API tokens or generic secrets.
- Direct agents to `/vault`/`vault_set` for arbitrary secrets, encrypted under `$HERMES_HOME/vault/secrets.json.enc` with `secrets.key`.

## v2.0.0 — vault-first Hermes on GitHub Actions

- `/key` and `/vault` are first-class chat commands and are pinned into the Telegram command menu (60-slot cap) alongside `/login`.
- `/vault` uses a two-step secure entry (`/vault set <name>` then the value in the next message) that is intercepted before the agent/LLM and written to the encrypted vault; it is not echoed.
- The agent policy directs it to check `/key`/`/vault`/vault tools proactively, bind secrets to env for tool use, and tell the user to put a missing secret into the vault instead of asking for the value in chat.
- The agent can fetch/use arbitrary vault secrets with least-privilege provider key support; `/key` remains for Hermes provider catalogs.
- The gateway loop sends a startup notice to the configured Telegram chat, and the shutdown/online notices remain paired by Hermes.
- Free-model filtering, Nous login default, and the pinned Hermes commit/state restore remain in place.

## v1.0.0 — approved Nous login-only release

- Nous login default with no Kilo/API-key fallback.
- `/key`, `/vault`, and `/model` chat command integration.
- Pinned install/commit with private state/auth/vault restore.
