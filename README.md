# Hermes Agent on GitHub Actions

This repository runs Hermes Agent on GitHub Actions. The gateway runs in chained blocks (default 5.5 hours) and, within a block, it:

1. checks Telegram for new messages (polling, no webhook),
2. asks Hermes to answer each new message, keeping a separate Hermes session per chat,
3. runs any scheduled job whose cron time is due,
4. saves Hermes state back to a private companion repository.

Your computer does not need to be on. GitHub's runners do the work.

## Important limitations

GitHub Actions is a scheduled runner, not an always-on server:

- Each job runs on a disposable VM. The gateway block defaults to 5.5 hours; the workflow job timeout is 6 hours.
- GitHub cron schedules can start late, often by 10-30+ minutes, especially at the top of the hour. Replies are therefore near-real-time, not instant.
- GitHub can disable a scheduled workflow after 60 days without repository activity. The included monthly keepalive workflow makes a commit to prevent that.
- Free-model usage limits are separate from GitHub Actions limits. The Nous Portal free plan has an unpublished usage allowance and roughly 50 requests/minute per API key.
- This is not a replacement for a persistent gateway if you need instant, always-on messaging. For that, a small always-on VM or Hermes Cloud is the correct tool.

If you need guaranteed 24/7 responsiveness, use a free-tier always-on VM (Oracle Cloud Always Free or GCP e2-micro) running Hermes under systemd, with this repository as the deploy/config source.

## How the pieces fit

```
GitHub Actions (ubuntu-latest, every 10 minutes)
        |
        |-- checkout public repo (this repo: code, jobs, workflow)
        |-- checkout private repo ysrg2003/hermes-state (Hermes state, queue, offsets)
        |-- install Hermes (latest stable, Linux x86_64)
        |-- restore ~/.hermes state from the private repo
        |-- Telegram getUpdates -> pending queue
        |-- Hermes one-shot runs per chat / per job
        |-- Telegram sendMessage replies
        |-- save ~/.hermes state back to the private repo
```

## Database

The durable database is the private companion repository `ysrg2003/hermes-state`, not Supabase. Every run checks out that repo, restores `config.yaml`, `state.db`, `sessions/`, `skills/`, `memory/`, `auth.json`, the persistent Chromium `browser-profile`, and any `handoffs/`/`outputs/` state, then saves it back. During a gateway block the non-browser state is pushed every 5 minutes; the final snapshot after the gateway stops also includes `browser-profile`, so cookies/logins and browser session survive between blocks. Keep `hermes-state` private: it contains chat history, sessions, logs, and browser cookies.

The public repo contains no secrets. Secrets are GitHub Actions secrets:

| Secret | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token from BotFather |
| `NOUS_PORTAL_API_KEY` | Nous Portal API key for the free model |
| `STATE_REPO_TOKEN` | Fine-grained PAT with read/write access only to `ysrg2003/hermes-state` |

A repository variable `ALLOWED_CHAT_ID` can also be set. If it is empty, the runner reads `config/allowed_chat_id` (put your numeric Telegram chat ID there). Messages from any other chat are ignored.

The workflow enables the same 17 built-in toolsets available locally and fails the run if any required one is missing. The runner gives Hermes a scrubbed environment. Hermes does not receive the Telegram token or the state-repo token. Hermes still receives the Nous API key because it needs it, so treat the bot as trusted-only: do not forward untrusted content that tries to make the agent exfiltrate its own API key.

## Releases

- `v2.0.0`: vault-first setup with `/key`, `/vault`, `/login` in the Telegram menu, two-step secure vault entry, agent vault policy, and startup notice.
- `v2.0.1`: explicit vault policy — browser vault for logins/payment/address only; use `/vault`/`vault_set` for API tokens/generic secrets.
- `v1.0.0`: approved Nous login-only release.

See `CHANGELOG.md` for details.

## Free models

A daily GitHub Actions workflow (`Free Model Catalog`, 03:00 UTC) re-fetches the live lists from Kilo, OpenRouter, OpenCode, NVIDIA NIM, Groq, and the Hermes/Nous catalog. It keeps only free chat models, verifies what it can (Kilo works without a key; the others are verified when their GitHub secret is present), and writes `free-models.json`. This is a live catalog, not a hardcoded list.

`/model` sends a text grouping of every free catalog entry by provider (Kilo, OpenRouter, NVIDIA, OpenCode, ...), showing each provider's models and its usable/key-needed count, then sends a picker that merges every free catalog provider: Kilo, Nous/Hermes, OpenRouter, OpenCode Zen, and NVIDIA, with locked providers marked `(key needed)`. The picker includes all free catalog models; selecting a locked model returns guidance instead of switching, and adding the key refreshes it. Only free catalog models are offered. The bot configures custom `free-*` providers for the verified providers and hides the paid built-in rows (Nous stays, filtered to its free model). Models that need an API key are listed in the catalog but stay hidden from the picker until the key is added and verification passes. Adding a key with `/key` also marks that provider's free catalog entries usable and refreshes the matching `free-*` custom provider (when the chat command can reach the catalog updater); `/reload` or `/restart` picks it up if the gateway had already loaded its config.

To unlock more, add these GitHub Actions secrets and re-run the workflow: `OPENROUTER_API_KEY`, `OPENCODE_ZEN_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY`. Groq's published catalog currently has no $0 chat model, so it contributes none.

### Adding provider keys from chat

The browser vault is for saved page logins, not provider API keys. From a private Telegram DM with the bot, send `/key openrouter` and then the key in the next message (or `/key openrouter <key>` in one message). The gateway stores it in `$HERMES_HOME/.env` with mode 0600 through Hermes' normal credential lifecycle, adds it to the running process, and never echoes it. Use `/key list` to see which providers are set (names only) and `/key remove <provider>` to delete one. The command is DM/admin-only; a pending key entry expires after five minutes. If a provider was configured before the key arrived and the gateway does not pick it up live, `/restart` or the next 5.5-hour chain applies it.

`/key` and `/vault` are registered native gateway slash commands (Telegram command menu and `/help`) and are also available to the assistant as tools (`vault_set`, `vault_list`, `vault_remove`, `vault_bind_env`, `vault_unbind_env`, `provider_key_set`). The assistant should ask the user for the value, then call the tool; it never guesses or echoes a secret. For arbitrary secrets (GitHub tokens, corporate APIs, future providers), use `/vault` instead of guessing a provider: `/vault set <name>` then the value in the next message (or `/vault set <name> <value>` one-step), `/vault list` for names/env bindings only, `/vault env <name> <ENV_VAR>` to expose a value to the running gateway process, `/vault unenv <name>` to unbind, and `/vault remove <name>` to delete. Values are encrypted at rest under `$HERMES_HOME/vault/` with a 0600 key and 0700 directory; the gateway never echoes them. A one-step value may remain in the chat log, so prefer the two-step form. `/vault` is DM/admin-only and pending entries expire after five minutes.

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
   - `NOUS_PORTAL_API_KEY`
   - `STATE_REPO_TOKEN` (the fine-grained token)

5. Create a Telegram bot with @BotFather and send it a message. Get your numeric chat ID:
   - message your bot, then open
   - `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`
   - read `result[0].message.chat.id`
   - put that number in `config/allowed_chat_id` and commit it.
   Do not set a Telegram webhook; this design uses polling. If a webhook exists, the runner deletes it automatically.

6. Nous Portal free model:
   - Use the free plan or a free account.
   - The workflow uses `upstage/solar-mini-4-5:free` with provider `nous`.
   - API keys normally bill pay-as-you-go; the `:free` model is priced at $0, but verify the model and limits in your Portal account. Free models can change.
   - The one-time `nous/welcome` free model is not used in CI/scripted runs.

7. Commit this repository and push it to GitHub. Then go to Actions -> Hermes Agent -> Run workflow. The first run creates the Hermes config and state; later runs restore them.

8. Message your bot on Telegram. It should reply. Check the run log for counters; prompts and replies are written only to the private state repo's `logs/` directory.

## Adding a scheduled job

Add a JSON file under `jobs/`, for example `jobs/my-job.json`:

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
- The workflow runs at most one due job per run, so a burst of due jobs is spread across runs.

## Changing the model or provider

Edit the `MODEL` and `PROVIDER` values at the top of `.github/workflows/hermes.yml`, or pass a different model in a job's prompt/tool setup. For another provider, set the corresponding API key secret and change the provider/model arguments in `scripts/run_agent.py`.

## Updating Hermes

The workflow installs the latest stable Hermes from the official installer. To pin a version, replace the install command with a pinned release/commit and test it before relying on it. Free models and Hermes releases can change; check `hermes model` and the release notes.

## Security notes

- Keep `hermes-state` private. It contains chat history, sessions, and logs.
- Use a fine-grained PAT scoped only to the state repo, not a classic token with full repo access.
- The public repo's Actions logs are public. The runner prints only counters; do not add `set -x` or print prompts, replies, or secret values.
- Pin third-party actions to full commit SHAs if you need stronger supply-chain guarantees. The example uses version tags for simplicity.
- Anyone who can push to the public repository can change the workflow. Treat repository write access as trusted.