# Hermes Agent on GitHub Actions

This repository runs the Hermes native Telegram gateway on GitHub Actions. A manually dispatched workflow (or a chained `repository_dispatch`) starts a gateway block, restores its durable state from a private companion repository, runs the gateway under an external supervisor, and saves state back. GitHub-hosted runners are disposable, so state must remain in the private repository between blocks.

Your computer does not need to be on. GitHub's runners do the work.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the repository map, workflow sequence, runtime data flows, and the distinction between the active gateway and the legacy polling runner.

## Important limitations

GitHub Actions is an on-demand runner, not an always-on server:

- Each job runs on a disposable VM. The gateway block defaults to 5.5 hours; the workflow job timeout is 6 hours.
- Start the gateway with Actions -> Hermes Agent -> Run workflow. Optional chaining dispatches another block after a successful run. GitHub cron is used for catalog refresh and keepalive, not to poll Telegram.
- GitHub cron schedules can start late, often by 10-30+ minutes, especially at the top of the hour. This affects the catalog refresh and keepalive, not gateway startup.
- GitHub can disable a scheduled workflow after 60 days without repository activity. The included monthly keepalive workflow makes a commit to prevent that.
- Free-model usage limits are separate from GitHub Actions limits. The Nous Portal free plan has an unpublished usage allowance and roughly 50 requests/minute per API key.
- This is not a replacement for a persistent gateway if you need instant, always-on messaging. For that, a small always-on VM or Hermes Cloud is the correct tool.

If you need guaranteed 24/7 responsiveness, use a free-tier always-on VM (Oracle Cloud Always Free or GCP e2-micro) running Hermes under systemd, with this repository as the deploy/config source.

## How the pieces fit

```
GitHub Actions (manual dispatch or chained dispatch)
        |
        |-- checkout public repo (workflow, code, configuration, model catalog)
        |-- checkout private repo ysrg2003/hermes-state (Hermes state and credentials)
        |-- install the pinned Hermes commit and apply repository patches
        |-- restore ~/.hermes state and configure the free-model catalog
        |-- run Hermes' native Telegram gateway under scripts/gateway_loop.py
        |-- save ~/.hermes state periodically and at shutdown
```

The active gateway is Hermes's native gateway, not `scripts/run_agent.py`. The latter is a standalone/legacy polling runner; it implements its own Telegram queue and scheduled-job processing and is not called by `.github/workflows/hermes.yml`.

The gateway runs directly on the Ubuntu GitHub-hosted runner. Its Hermes Telegram tool bundle includes native terminal/process and file tools; the gateway is launched with the repository as its working directory, so those tools can inspect and operate on the checked-out workspace when the task needs it. This is the runner's temporary Linux environment, not a persistent VM: installed packages and other machine changes disappear at the end of the job, while only explicitly saved Hermes state survives. Provider-specific or platform-gated integrations still require their relevant credentials, dependencies, and configuration.

## Repository layout

| Path | What it is |
| --- | --- |
| `.github/workflows/hermes.yml` | Active gateway deployment: install/patch Hermes, restore state, configure catalog/model/Telegram, run the gateway, save state, optionally chain the next block. |
| `.github/workflows/free_models.yml` | Daily/manual catalog refresh: offline tests, `free_models.py`, report rendering, commit/publish. |
| `.github/workflows/hermes_preflight.yml` | Manual pre-deploy check: install/browser/state readiness and live-verified Kilo selection. |
| `.github/workflows/login-nous.yml` | Manual Nous OAuth login that stores `auth.json` in the private state repo. |
| `.github/workflows/browser_persist_test.yml` | Manual cross-job Chromium profile persistence test. |
| `.github/workflows/keepalive.yml` | Monthly commit that prevents GitHub from disabling scheduled workflows. |
| `scripts/gateway_loop.py` | Supervisor for the active gateway: restart, startup notice, periodic saves, block budget. |
| `scripts/save_hermes_state.sh` | Snapshot/commit/push of Hermes home into the private state repo. |
| `scripts/free_models.py` | Live catalog generator: discovery, provider policy metadata, and per-model verification. |
| `scripts/configure_free_catalog.py` | Writes verified free custom providers into `config.yaml` and hides other built-ins (keeping Nous Portal). |
| `scripts/free_model.py` | Picks the preferred verified model or validates a pinned catalog ID. |
| `scripts/render_free_catalog.py` | Renders `free-models.json` as `free-model-catalog.md`. |
| `scripts/verify_free_catalog.py`, `scripts/verify_api_keys.py` | Smoke checks run against the patched Hermes install in the workflow. |
| `scripts/run_agent.py` + `run_agent_current.py` | Legacy Telegram polling runner (not called by the active workflow). |
| `plugins/context-policy/` | Optional 60% context reminder; Hermes native compression/rotation owns actual context management. |
| `prompts/agent_prompt.md` | Agent secrets/vault policy (what to store, what not to ask for). |
| `patches/*.patch` | Patches applied to the pinned upstream Hermes checkout on every run. |
| `free-models.json`, `free-model-catalog.md` | Generated catalog data and its human report. Never hand-edit. |
| `jobs/example.json`, `config/allowed_chat_id` | Legacy runner job schema and allowlist examples. |

See [AGENTS.md](AGENTS.md) for the agent-facing rules and `/init` regeneration
procedure, and [ARCHITECTURE.md](ARCHITECTURE.md) for the full component,
function-level, data-flow, and trust-boundary map.

## Database

The durable database is the private companion repository `ysrg2003/hermes-state`, not Supabase. Every run checks out that repo and restores Hermes files such as `config.yaml`, `state.db`, `sessions/`, `skills/`, `memory/`, `memories/`, `auth.json`, `vault/`, `.env`, and the persistent Chromium `browser-profile`, then saves them back. During a gateway block the non-browser state is pushed every 5 minutes; the final snapshot after the gateway stops also includes `browser-profile`, so cookies/logins and browser session survive between blocks. Keep `hermes-state` private: it contains chat history, sessions, logs, and browser cookies.

The public repo contains no secrets. Secrets are GitHub Actions secrets:

| Secret | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token from BotFather |
| `NOUS_PORTAL_API_KEY` | Optional legacy-runner auth; the active Hermes gateway uses Nous Portal OAuth from `/login` and keeps Nous models in `/model` |
| `STATE_REPO_TOKEN` | Fine-grained PAT with read/write access only to `ysrg2003/hermes-state` |
| `OPENROUTER_API_KEY` | Optional; enables daily discovery/probing and runtime use of free OpenRouter models |
| `OPENCODE_ZEN_API_KEY` | Optional; enables daily discovery/probing and runtime use of free OpenCode Zen models |
| `GEMINI_API_KEY` | Optional; enables daily discovery/probing and runtime use of Google AI Studio free-tier Gemini models |
| `CLOUDFLARE_API_TOKEN` | Optional; Cloudflare API token with Workers AI Read and Edit permissions for the configured account |

Set the repository Actions variable `ALLOWED_CHAT_ID` to the numeric Telegram chat ID allowed to use the active gateway. The current workflow requires this variable and writes it to Hermes' `TELEGRAM_ALLOWED_USERS` setting; messages from other chats are ignored. `config/allowed_chat_id` is read by the standalone legacy runner, not used as a fallback by the active workflow.

For Cloudflare Workers AI, also set the non-secret repository Actions variable `CLOUDFLARE_ACCOUNT_ID`. The provider uses this account ID with `CLOUDFLARE_API_TOKEN` for model discovery and inference; the token may instead be added privately through `/key cloudflare`.

The workflow enables the required built-in toolsets available locally and fails the run if any required one is missing. The active gateway process inherits the environment of the workflow step that launches it, including the Telegram token and `STATE_REPO_TOKEN`; the Telegram token is also written to Hermes' `.env`. Treat the gateway, plugins, and connected tools as trusted with these credentials, scope the state token to the private state repository, and do not forward untrusted content that could induce credential access. The legacy one-shot runner has a separate scrubbed environment and does not pass those two tokens to its Hermes child.

On startup the bot offers the optional `/tutorial`; `/login tutorial` opens the same guided setup. In Telegram, choose **Start quick setup** to receive one step at a time with buttons. Each button runs the same `/login`, `/key`, or `/model` handler as typing that command; after adding a key, continue to the model picker to see only free models that pass a live test. If buttons are unavailable, the guide shows the equivalent commands. Nous Portal remains a first-party provider in `/model`, and Cloudflare Workers AI is shown there as an option to configure even before its account has discovered a free model. Google account passwords must not be sent to chat or stored in the secrets vault. Gemini API keys only enable Gemini model access; they do not authorize Gmail, Drive, Calendar, or other Workspace APIs. Workspace access needs a separately configured Google OAuth connector and explicit user consent, which this deployment does not currently provide. GitHub's Hermes OAuth connector is likewise not configured here; `/github` and the tutorial offer GitHub CLI's official device authorization as a separate fallback. The bot must send the temporary code before asking you to enter it at GitHub's device page, and verifies the saved CLI account after approval. If GitHub CLI does not produce a code promptly, the attempt ends with an explicit error so it can be retried instead of remaining indefinitely pending. Its CLI credentials persist in the private state repository's `gh-auth` directory; this authorizes GitHub CLI operations on the runner, not a Hermes-hosted GitHub connector. The same connection helper reports tool errors for other hosted connectors and checks connection status before advancing; no client can guarantee that every external provider is always available.

## Releases

- `v2.0.0`: vault-first setup with `/key`, `/vault`, `/login` in the Telegram menu, two-step secure vault entry, agent vault policy, and startup notice.
- `v2.0.1`: explicit vault policy — browser vault for logins/payment/address only; use `/vault`/`vault_set` for API tokens/generic secrets.
- `v1.0.0`: approved Nous login-only release.

See `CHANGELOG.md` for details.

## Free models

A daily GitHub Actions workflow (`Free Model Catalog`, 03:00 UTC) checks exactly two Kilo offers—Nemotron 3 Ultra and Nemotron 3.5 Super VL—and keeps either only when the listing is still free and a live inference probe succeeds. It also discovers free candidates from OpenRouter and OpenCode Zen. Google AI Studio candidates are limited to Gemini 4 Hydrogen, Gemini 3.8 Flash, Gemini 3.6 Flash, Gemini 3.5 Flash-Lite, and Gemini 3.1 Flash-Lite, which Google documents as free-tier models. Cloudflare Workers AI candidates are discovered for the configured account, excluding models that require paid billing; Cloudflare's free allowance is shared across models and is not an unlimited per-model tier. These keyed-provider candidates remain informational until a provider credential is available and each model passes a live chat probe that receives nonempty assistant text. Keys may be supplied as repository Actions secrets or added securely through ordinary chat. Chat-added keys are stored in the private Hermes state `.env`, restored and masked on later runs, and used to refresh the live catalog before model selection. Nous Portal is not probed by this catalog because it uses Hermes OAuth rather than an API key; its native provider and authenticated models remain available through `/model`. Positive published price dimensions disqualify external catalog entries, and HTTP 429 responses preserve `Retry-After`/`x-should-retry`. On any provider fetch error, the catalog script writes only the current live-verified subset and exits nonzero: the scheduled publishing workflow stops before changing the checked-in snapshot, while the runtime workflow deliberately continues with that verified subset. Model selection/configuration fail closed when the catalog is more than 36 hours old.

Credential and quota rules are provider-level unless the live model page/account dashboard says otherwise:

| Provider | API key needed? | Quota/reset known from official docs |
| --- | --- | --- |
| Kilo | No for anonymous free models; signed-in account optional | Shared free-model allowance per account or anonymous source IP. Exact amount/reset is not published; HTTP 429 says not to retry immediately. |
| OpenRouter | Yes: `OPENROUTER_API_KEY` | Free models share an account-wide allowance: 50 requests/day by default, or 1,000/day after at least $10 in credits have been purchased. Resets at 00:00 UTC. |
| OpenCode Zen | Yes: `OPENCODE_ZEN_API_KEY` | Zen labels some models free, but does not publish a fixed free-request allowance or reset time. Honor `Retry-After`, otherwise back off/use another provider; do not assume a daily reset. |
| Hermes/Nous | No provider API key; Hermes/Nous Portal OAuth is required at runtime | A fixed free-tier request allowance/reset is not published for this endpoint. Honor `Retry-After`; otherwise back off rather than inventing a reset time. |
| Google AI Studio | Yes: `GEMINI_API_KEY` | Selected Gemini models have free-tier access; quotas vary by model and Google Cloud project. Check the current [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits); do not assume one shared reset window. |
| Cloudflare Workers AI | Yes: `CLOUDFLARE_API_TOKEN` and the non-secret `CLOUDFLARE_ACCOUNT_ID` | 10,000 Neurons per account per day at no charge, resetting at 00:00 UTC. On Workers Free, requests fail after that allowance; on Workers Paid, excess usage costs $0.011 per 1,000 Neurons. Some models require a paid billing method and are excluded. This is shared model usage, not a per-model request cap. |

The catalog is a timestamped snapshot, not a guarantee of uninterrupted service: providers can change pricing, availability, and quotas, and a live-verified model can later be rate-limited. `/model` shows free-candidate counts for providers, but only lists or allows selecting external catalog models that are free, passed the live chat probe, and have their required credentials available. The probe requires nonempty assistant text so an empty response cannot incorrectly mark a model usable. Nous Portal is an exception: Hermes' native provider remains visible and uses the account's own Portal authorization and model entitlements. For this Telegram deployment, use `/login` to connect Nous and `/model` to select the free models available on the account. Hermes' separate no-account `nous/welcome` trial is offered only during first-run interactive desktop/terminal setup; upstream intentionally does not claim it in CI, containers, or scripted installs. Cloudflare Workers AI remains an option in `/model` even with zero discovered candidates; choose its setup entry to securely add a token, and set the non-secret `CLOUDFLARE_ACCOUNT_ID` Actions variable. The provider catalog is refreshed and only models that pass their live probe become selectable. Cloudflare's free neurons are shared across account usage, and consumption above the allowance can incur charges on a paid plan. Kilo is restricted to the two named Nemotron offers; other Kilo catalog entries are never surfaced. Kilo uses its documented OpenAI-compatible endpoint at `https://ai-gateway.kilo.ai/api/v1`; its free models allow anonymous requests, and the deployment probes that endpoint without an API key. Hermes' custom-provider client normally supplies a placeholder bearer for keyless endpoints, so Kilo's config explicitly overrides that header to empty to preserve anonymous access. The active workflow prefers Nemotron 3 Ultra, then Nemotron 3.5 Super VL, followed by verified Google AI Studio and other keyed-provider models. It does not automatically retry another model after a later 429. Respect `Retry-After` and the provider guidance above. The generated `free-model-catalog.md` report shows candidate counts, verified counts, and policy timestamps. Sources: [Kilo authentication](https://kilo.ai/docs/gateway/authentication), [Kilo usage/billing](https://kilo.ai/docs/gateway/usage-and-billing), [Kilo models](https://kilo.ai/docs/gateway/models-and-providers), [OpenRouter FAQ](https://openrouter.ai/docs/faq), [OpenCode Zen](https://opencode.ai/docs/zen/), [Google AI Studio pricing](https://aistudio.google.com/docs/pricing), [Google Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [Cloudflare Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/), [Cloudflare Workers AI OpenAI compatibility](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/), and [Hermes model setup](https://hermes-agent.nousresearch.com/docs/user-guide/configuring-models).

`/model` displays free-candidate counts, while external catalog-model selection is limited to free models that passed the live chat probe and have their required credentials available. Existing catalog entries from the older probe format are ignored until a fresh probe succeeds. Nous Portal remains the native Hermes provider and uses its normal OAuth/model entitlement flow. Kilo's two Nemotron models need no key. To enable OpenRouter, OpenCode Zen, Google AI Studio Gemini, or Cloudflare Workers AI, either add the matching Actions secret or securely provide the key in ordinary chat when prompted. Cloudflare additionally needs the `CLOUDFLARE_ACCOUNT_ID` Actions variable. A chat-added provider key is saved in the private state `.env`; the workflow restores it for future catalog refreshes. External candidate models do not become selectable until they pass a live probe.

Other external providers' access and quota policies are listed for reference; their models are included only after configuring their Actions secret and passing the free-price and live-probe checks. Nous Portal is the built-in Hermes OAuth provider, not an API-key catalog provider.

### Using saved credentials in chat

The browser vault is for saved page logins, not provider API keys. In a private Telegram DM, you can simply ask the assistant to use or save a credential in ordinary language; it checks the appropriate store, asks only for missing information, and uses the secret without echoing it. For example, say "Use my OpenRouter key for this task" or "Save this as my deployment token." If the agent asks for a value, send it as the next ordinary message; you do not need to type `/key` or `/vault`. The assistant uses `vault_bind_env` for task execution and only reads a stored value into chat when you explicitly ask for that named value. Direct `/key` and `/vault` commands remain optional for manual administration; they are DM/admin-only, and pending entries expire after five minutes.

`/key` and `/vault` are registered native gateway commands and are also available as assistant tools in the dedicated Telegram `secrets` toolset. Users do not need to type these commands: in normal chat, ask the assistant to use a saved credential, and it checks the vault and binds the matching secret for the task. If the needed value is missing, it asks for the name/purpose and then the value as ordinary messages, stores it, and uses it without echoing it. `/vault list` shows names only, never values. The assistant may use `vault_get` only when the current message explicitly asks to reveal one specific value in the private chat; permission is not carried into later turns. A follow-up such as "what about tert?" is ambiguous and must not repeat a value previously shown in the conversation. For normal tasks, it uses `vault_bind_env` so the value need not be returned in a response. For explicit manual management, `/vault set <name>` then the value in the next message (or `/vault set <name> <value>` one-step), `/vault list`, `/vault env <name> <ENV_VAR>`, `/vault unenv <name>`, and `/vault remove <name>` remain available. Values are encrypted at rest under `$HERMES_HOME/vault/` with a 0600 key and 0700 directory; after the next-message value is captured once, the pending prompt is cleared so following conversation is not consumed as another secret. `/vault cancel` cancels a pending capture without storing the command text. A one-step value may remain in the chat log, and an explicitly retrieved value can enter chat history; prefer the two-step form and env binding. Manual commands are DM/admin-only and pending entries expire after five minutes.

The browser vault (`hermes vault add`) is different: it only accepts `--kind login|payment|address` for saved page logins, payment methods, and addresses. Do not use it for API tokens or generic secrets; use `/vault set <name>`/`vault_set` for those, which is the encrypted chat secrets vault under `$HERMES_HOME/vault/secrets.json.enc` + `secrets.key`.

## One-time setup

1. Create the public repository `ysrg2003/hermes` from this directory.

2. Create a private companion repository `ysrg2003/hermes-state`. It must have at least one commit (for example, a `README.md`) so the first checkout has a branch.

3. Create a fine-grained GitHub token:
   - GitHub -> Settings -> Developer settings -> Fine-grained tokens -> Generate new token
   - Repository access: only `ysrg2003/hermes-state`
   - Permissions: Contents: Read and write (Metadata: Read, automatic)
   - Copy the token.

4. In `ysrg2003/hermes`, go to Settings -> Secrets and variables -> Actions and add:
   - `TELEGRAM_BOT_TOKEN`
   - `NOUS_PORTAL_API_KEY` (optional; only for the standalone legacy runner)
   - `STATE_REPO_TOKEN` (the fine-grained token)

5. Create a Telegram bot with @BotFather and send it a message. Get your numeric chat ID:
   - message your bot, then open
   - `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`
   - read `result[0].message.chat.id`
   - add that number as the `ALLOWED_CHAT_ID` repository variable under Settings -> Secrets and variables -> Actions -> Variables.
   Do not configure a Telegram webhook; the Hermes Telegram gateway uses polling.

6. No model-provider key is required for Kilo's Nemotron 3 Ultra and Nemotron 3.5 Super VL offers. Nous Portal is also available through Hermes' native OAuth login and appears in `/model`. Other external providers remain visible with free-candidate counts; add a provider key as an Actions secret, or select its setup entry in `/model` and provide the requested key in your next private message. Google AI Studio uses `GEMINI_API_KEY`; Cloudflare Workers AI also requires `CLOUDFLARE_ACCOUNT_ID`. Keys are validated and free candidates are live-tested before becoming selectable. Use `/tutorial` for the optional button-driven setup guide.

7. Commit this repository and push it to GitHub. Then go to Actions -> Hermes Agent -> Run workflow. The first run creates the Hermes config and state; later runs restore them.

8. Message your bot on Telegram. It should reply. Check the run log for counters; prompts and replies are written only to the private state repo's `logs/` directory.

## Scheduled jobs in the legacy runner

`jobs/*.json` files are read by the standalone `scripts/run_agent.py` polling runner. The active `Hermes Agent` workflow launches the native gateway and does not execute this job scheduler, so adding a job file alone will not schedule work in the active deployment. The example schema is in `jobs/example.json`:

```json
{
  "id": "my-job",
  "enabled": true,
  "schedule": "0 9 * * *",
  "prompt": "What should the agent do every day at 09:00?",
  "chat_id": null
}
```

- `schedule` is standard 5-field cron in UTC.
- `chat_id: null` writes the reply to `outputs/<id>.md` in the private state repo.
- Set `chat_id` to a numeric Telegram chat ID to send the reply there.
- The legacy runner processes at most one due job per cycle. It persists job timing and outputs under the private state directory.

## Changing the model or provider

By default, the active workflow prefers `nvidia/nemotron-3-ultra-550b-a55b:free`, then `nvidia/nemotron-3.5-super-vl:free`, followed by other currently verified free models whose credentials are available. Set the `pin_model` input only to an exact model ID present in the current catalog; the selector resolves its provider and verifies required credentials before configuring Hermes. The legacy runner has separate `MODEL` and `PROVIDER` environment variables in `scripts/run_agent.py` and still uses its own Nous authentication flow.

## Updating Hermes

The active workflow pins Hermes with `HERMES_COMMIT` in `.github/workflows/hermes.yml` and applies `patches/free-models.patch`, `patches/api-keys.patch`, `patches/tutorial.patch`, and `patches/pending-pre-admission.patch` to that upstream revision on each run. To upgrade, change the commit deliberately and verify that the applied patches and smoke checks still work. Free models and Hermes releases can change; check `hermes model` and the release notes.

## Refreshing the catalog

`Free Model Catalog` (`.github/workflows/free_models.yml`, daily 03:00 UTC or
manual) runs the offline suite, then `scripts/free_models.py --output
free-models.json`, then `scripts/render_free_catalog.py`. It commits and pushes
only when the two generated files change.

A provider fetch error makes `free_models.py` exit nonzero after writing the
current verified subset. The publishing workflow stops before rendering/committing,
so the checked-in snapshot stays unchanged; the `Hermes Agent` runtime step
tolerates the nonzero exit and continues with whatever verified subset was
written. `configure_free_catalog.py` and `free_model.py` both refuse catalogs
older than 36 hours, so a stale snapshot cannot silently select a model.

## Verification

Offline, no network:

```bash
python3 scripts/test_free_models.py
```

Patched-runtime checks (run in the workflow after the pinned Hermes checkout and
patches are applied; they need Hermes internals, so they are not standalone
imports):

- `verify_free_catalog` — fixture mode (`VERIFY_FREE_UNIT=1`) checks the `/model`
  filter/merge helpers and Nous Portal retention; integration mode checks the
  `free-kilocode` custom provider, its empty `Authorization` header (Kilo must
  stay anonymous), picker rows, and that only usable models appear.
- `verify_api_keys` — command/menu registration (including the 60-slot Telegram
  menu), busy/idle commands, tutorial/guide/start routing, `/key` and `/vault`
  pending capture and one-turn rules, the dedicated `secrets` toolset owning the
  vault/provider-key tools, and credential-aware `/model` filtering.

Manual checks: **Hermes Preflight** (install/browser/state repo/Kilo selection)
and **Browser Profile Persistence Test** (marker written in one job, read back
after a state restore). `Nous OAuth Login` refreshes `auth.json`.

Known caveats: preflight asserts an older `verification_method` string than the
generator writes, so it can fail after selecting a valid model (see
[AGENTS.md](AGENTS.md) → Known issues). A catalog with zero verified models makes
`free_model.py` exit nonzero and stops the run; the workflow's `if: always()`
final save still executes.

## Security notes

- Keep `hermes-state` private. It contains chat history, sessions, and logs.
- Use a fine-grained PAT scoped only to the state repo, not a classic token with full repo access.
- The public repo's Actions logs are public. The runner prints only counters; do not add `set -x` or print prompts, replies, or secret values.
- Pin third-party actions to full commit SHAs if you need stronger supply-chain guarantees. The example uses version tags for simplicity.
- Anyone who can push to the public repository can change the workflow. Treat repository write access as trusted.