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

## Database

The durable database is the private companion repository `ysrg2003/hermes-state`, not Supabase. Every run checks out that repo and restores Hermes files such as `config.yaml`, `state.db`, `sessions/`, `skills/`, `memory/`, `memories/`, `auth.json`, `vault/`, `.env`, and the persistent Chromium `browser-profile`, then saves them back. During a gateway block the non-browser state is pushed every 5 minutes; the final snapshot after the gateway stops also includes `browser-profile`, so cookies/logins and browser session survive between blocks. Keep `hermes-state` private: it contains chat history, sessions, logs, and browser cookies.

The public repo contains no secrets. Secrets are GitHub Actions secrets:

| Secret | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token from BotFather |
| `NOUS_PORTAL_API_KEY` | Optional API-key auth for the standalone legacy runner; the active gateway uses Nous OAuth `auth.json` |
| `STATE_REPO_TOKEN` | Fine-grained PAT with read/write access only to `ysrg2003/hermes-state` |

Set the repository Actions variable `ALLOWED_CHAT_ID` to the numeric Telegram chat ID allowed to use the active gateway. The current workflow requires this variable and writes it to Hermes' `TELEGRAM_ALLOWED_USERS` setting; messages from other chats are ignored. `config/allowed_chat_id` is read by the standalone legacy runner, not used as a fallback by the active workflow.

The workflow enables the required built-in toolsets available locally and fails the run if any required one is missing. The active gateway process inherits the environment of the workflow step that launches it, including the Telegram token and `STATE_REPO_TOKEN`; the Telegram token is also written to Hermes' `.env`. Treat the gateway, plugins, and connected tools as trusted with these credentials, scope the state token to the private state repository, and do not forward untrusted content that could induce credential access. The legacy one-shot runner has a separate scrubbed environment and does not pass those two tokens to its Hermes child.

## Releases

- `v2.0.0`: vault-first setup with `/key`, `/vault`, `/login` in the Telegram menu, two-step secure vault entry, agent vault policy, and startup notice.
- `v2.0.1`: explicit vault policy — browser vault for logins/payment/address only; use `/vault`/`vault_set` for API tokens/generic secrets.
- `v1.0.0`: approved Nous login-only release.

See `CHANGELOG.md` for details.

## Free models

A daily GitHub Actions workflow (`Free Model Catalog`, 03:00 UTC) refreshes live catalogs from Kilo, OpenRouter, OpenCode, NVIDIA NIM, and Hermes/Nous. Groq documentation is recorded as a source, but it currently contributes no model because no free chat SKU is identified. Free eligibility is based on the live catalog's pricing/free-endpoint fields; a separate inference probe determines usability for most providers. Nous is checked against its live free-model listing, but runtime OAuth cannot be tested by this credential-free refresh workflow. Positive published price dimensions disqualify an entry. The catalog also records provider credential requirements and published quota/reset policies, and preserves `Retry-After`/`x-should-retry` on HTTP 429 responses. An incomplete refresh fails without replacing the last complete catalog; the active workflow also fails closed if that catalog is more than 36 hours old, so old model prices cannot silently remain in use. This is a live catalog, not a hardcoded model list.

Credential and quota rules are provider-level unless the live model page/account dashboard says otherwise:

| Provider | API key needed? | Quota/reset known from official docs |
| --- | --- | --- |
| Kilo | No for anonymous free models; signed-in account optional | Shared free-model allowance per account or anonymous source IP. Exact amount/reset is not published; HTTP 429 says not to retry immediately. |
| OpenRouter | Yes: `OPENROUTER_API_KEY` | Free models share an account-wide allowance: 50 requests/day by default, or 1,000/day after at least $10 in credits have been purchased. Resets at 00:00 UTC. |
| OpenCode Zen | Yes: `OPENCODE_ZEN_API_KEY` | Zen labels some models free, but does not publish a fixed free-request allowance or reset time. Honor `Retry-After`, otherwise back off/use another provider; do not assume a daily reset. |
| NVIDIA NIM | Yes: `NVIDIA_API_KEY` | Free prototyping endpoints allow up to 40 requests/minute for most models; individual limits vary and the NVIDIA dashboard is authoritative. |
| Hermes/Nous | No provider API key; Hermes/Nous Portal OAuth is required at runtime | A fixed free-tier request allowance/reset is not published for this endpoint. Honor `Retry-After`; otherwise back off rather than inventing a reset time. |
| Groq | Would require `GROQ_API_KEY` | No free chat model currently qualifies for this catalog. |

These are not guarantees of uninterrupted free service: providers can change pricing, free offers, eligibility, or account-level quotas. The checked-in model catalog is a snapshot from its `generated_at` timestamp, not proof of present-day availability. A model marked free can still be temporarily unavailable or rate-limited; `/model` usability is separate from zero-price eligibility. The catalog records each provider's known handling, but the active deployment currently pins Nous and does not automatically switch provider/model on a live inference 429. Use the provider's `Retry-After`/dashboard guidance or choose another currently usable free entry rather than retrying in a tight loop. The generated `free-model-catalog.md` report shows separate model and policy timestamps. Sources: [Kilo usage/billing](https://kilo.ai/docs/gateway/usage-and-billing), [Kilo models](https://kilo.ai/docs/gateway/models-and-providers), [OpenRouter FAQ](https://openrouter.ai/docs/faq), [OpenCode Zen](https://opencode.ai/docs/zen/), [NVIDIA Build FAQ](https://build.nvidia.com/api/runtime/content/help-center-faq.yaml), and [Hermes model setup](https://hermes-agent.nousresearch.com/docs/user-guide/configuring-models).

`/model` sends a text grouping of every free catalog entry by provider (Kilo, OpenRouter, NVIDIA, OpenCode, ...), showing each provider's models and its usable/key-needed count, then sends a picker that merges every free catalog provider: Kilo, Nous/Hermes, OpenRouter, OpenCode Zen, and NVIDIA, with locked providers marked `(key needed)`. The picker includes all free catalog models; selecting a locked model returns guidance instead of switching, and adding the key refreshes it. Only free catalog models are offered. The bot configures custom `free-*` providers for the verified providers and hides the paid built-in rows (Nous stays, filtered to its free model). Models that need an API key are listed in the catalog but stay hidden from the picker until the key is added and verification passes. Adding a key with `/key` also marks that provider's free catalog entries usable and refreshes the matching `free-*` custom provider (when the chat command can reach the catalog updater); `/reload` or `/restart` picks it up if the gateway had already loaded its config.

To unlock more, add these GitHub Actions secrets and re-run the workflow: `OPENROUTER_API_KEY`, `OPENCODE_ZEN_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY`. Groq's published catalog currently has no $0 chat model, so it contributes none.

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

6. Nous Portal free model:
   - Use the free plan or a free account.
   - Run Actions -> Nous OAuth Login and approve the device code shown in the workflow log. This stores `auth.json` in the private state repository for the active gateway.
   - The workflow uses `upstage/solar-mini-4-5:free` with provider `nous`.
   - The active gateway uses the OAuth state, not `NOUS_PORTAL_API_KEY`. API keys normally bill pay-as-you-go; the `:free` model is priced at $0, but verify the model and limits in your Portal account. Free models can change.
   - The one-time `nous/welcome` free model is not used in CI/scripted runs.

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

By default, the active workflow selects a usable free Nous model from `free-models.json`. Set the `pin_model` input when manually dispatching to choose a specific model; the workflow uses the `PROVIDER` environment setting (currently `nous`). For a different provider, update the workflow configuration and the corresponding free-catalog/provider setup. The legacy runner has separate `MODEL` and `PROVIDER` environment variables in `scripts/run_agent.py`.

## Updating Hermes

The active workflow pins Hermes with `HERMES_COMMIT` in `.github/workflows/hermes.yml` and applies `patches/free-models.patch`, `patches/api-keys.patch`, and `patches/pending-pre-admission.patch` to that upstream revision on each run. To upgrade, change the commit deliberately and verify that the applied patches and smoke checks still work. Free models and Hermes releases can change; check `hermes model` and the release notes.

## Security notes

- Keep `hermes-state` private. It contains chat history, sessions, and logs.
- Use a fine-grained PAT scoped only to the state repo, not a classic token with full repo access.
- The public repo's Actions logs are public. The runner prints only counters; do not add `set -x` or print prompts, replies, or secret values.
- Pin third-party actions to full commit SHAs if you need stronger supply-chain guarantees. The example uses version tags for simplicity.
- Anyone who can push to the public repository can change the workflow. Treat repository write access as trusted.