# Repository architecture

This repository deploys Hermes Agent through GitHub Actions. It contains workflow definitions and configuration, small Python/Bash orchestration utilities, a generated free-model catalog, a context-policy plugin, a system prompt, and patch files applied to a pinned upstream Hermes checkout. The private companion repository `ysrg2003/hermes-state` holds runtime state and credentials; it is not checked into this repository.

## Active runtime sequence

The active entry point is `.github/workflows/hermes.yml`; it is triggered manually or through the `hermes-agent` repository-dispatch event. A successful run can dispatch another block when chaining is enabled.

1. The workflow checks the Telegram bot token, checks out this repository and the private state repository, and installs the pinned Hermes commit (`HERMES_COMMIT`).
2. It resets the cached Hermes source tree to the pinned commit, applies `patches/free-models.patch`, `patches/api-keys.patch`, and `patches/pending-pre-admission.patch`, runs their smoke checks, and prepares the Linux browser/toolchain dependencies.
3. It restores Hermes home data from the private state repository, enables the required Telegram toolsets (including the dedicated `secrets` group for vault/provider-key agent tools), copies and enables `plugins/context-policy`, sets Hermes' native compression threshold and `prompts/agent_prompt.md`, configures persistent Chromium state, copies in `free-models.json`, and runs `scripts/configure_free_catalog.py` to generate free custom providers and hide paid built-in providers from the picker.
4. It selects a Nous free model by default (or uses the optional `pin_model` dispatch input), configures Telegram, and starts `scripts/gateway_loop.py` from the repository workspace. That script supervises `hermes gateway run --accept-hooks --external-supervisor` with that workspace as its working directory, sends an online notice, and snapshots non-browser state every five minutes by calling `scripts/save_hermes_state.sh`.
5. On workflow completion, the final save includes `browser-profile`. The save script serializes writes with a file lock, commits changed files to the private state repository, and pushes the snapshot.

The workflow's job timeout is six hours, while the default gateway block is 19,800 seconds (5.5 hours). Chaining is a dispatch feature; there is no scheduled Telegram polling workflow.

The runner's native Linux environment is the execution host for Hermes terminal, process-management, and filesystem tools. Hermes can therefore work with the checked-out repository and other runner-visible paths during the gateway block. The hosted runner is disposable; only files in the configured private state snapshot survive between jobs. Optional/provider-specific integrations may still require their own credentials, dependencies, or platform support.

## Components and responsibilities

### Workflows

| Path | Responsibility |
| --- | --- |
| `.github/workflows/hermes.yml` | Main runtime: install and patch Hermes, enable its Telegram tool bundle, verify Linux/workspace readiness, restore state, configure model/browser/Telegram, run the gateway, save state, and optionally chain another block. |
| `.github/workflows/hermes_preflight.yml` | Manually checks Hermes installation, browser readiness, state-repository access, and a pinned free model. |
| `.github/workflows/login-nous.yml` | Manually performs Nous OAuth device login and stores `auth.json` in the private state repository. |
| `.github/workflows/free_models.yml` | Runs offline policy tests, daily/manual catalog refresh, renders provider quota/access metadata, and writes `free-models.json` plus `free-model-catalog.md` back to this repository. |
| `.github/workflows/keepalive.yml` | Monthly heartbeat commit to prevent GitHub from disabling scheduled workflows for inactivity. |
| `.github/workflows/browser_persist_test.yml` | Manual integration test that writes a browser marker to the private state repository and verifies it in a later job. |

### Runtime and maintenance code

| Path | Responsibility |
| --- | --- |
| `scripts/gateway_loop.py` | External supervisor for the active Hermes gateway process; runs Hermes with the repository workspace as its current directory, restarts it up to three times, sends a startup notice, periodically saves state, and stops at the block budget. |
| `scripts/save_hermes_state.sh` | Copies the allowed Hermes-home state files into `STATE_DIR`, serializes concurrent snapshots, and commits/pushes changes to the private state repository. Browser state is included only when `INCLUDE_BROWSER_PROFILE=1`. |
| `scripts/run_agent.py` | Standalone/legacy Telegram polling runner. It polls `getUpdates`, checks the allowlisted chat, queues and retries messages, invokes one-shot Hermes sessions, and processes cron jobs. It is not invoked by the active workflow. |
| `run_agent_current.py` | Byte-for-byte copy of `scripts/run_agent.py`; keep them synchronized if maintaining that legacy runner. |
| `scripts/verify_free_catalog.py` | Smoke-checks the patched `/model` filtering, using a fixture in unit mode and the installed runtime/catalog in integration mode. |
| `scripts/verify_api_keys.py` | Smoke-checks command registration, provider-key storage/removal, encrypted vault behavior, catalog unlocks, picker merging, and registered agent tools using a temporary Hermes home. |
| `scripts/free_models.py` | Fetches provider model lists, rejects positive price dimensions, records credentials and quota/reset/429 policies, verifies availability where possible, and emits the catalog JSON. |
| `scripts/render_free_catalog.py` | Renders model status and provider access/quota policies from the generated catalog JSON. |
| `scripts/test_free_models.py` | Offline tests for pricing filters, provider credential/reset policies, 429 retry metadata, and the rendered report. |
| `scripts/free_model.py` | Reads the catalog and selects the first usable Nous free model; fails rather than falling back to a Kilo API-key model if Nous is unavailable. |
| `scripts/configure_free_catalog.py` | Translates usable catalog entries into Hermes custom-provider configuration and excludes paid built-in providers from the model catalog. |

### Function-level map

This map names the main callables so a reader can trace the implementation without mistaking similarly named components for active workflow steps.

- `scripts/gateway_loop.py`: `log` writes runner-prefixed status; `_env_setting` reads a value from Hermes `.env` before the process environment; `_send_telegram` sends the online notice; `main` owns process startup/restart, time-budget shutdown, periodic saves, and the final loop result.
- `scripts/save_hermes_state.sh`: requires state/home/token environment values; takes an exclusive `flock`; copies the configured allowlist of state paths; rebases on the remote state branch; then commits and pushes only when files changed.
- `scripts/run_agent.py`: `utcnow`, `iso`, and `parse_iso` normalize timestamps; `redact`, `debug`, and `status` separate private diagnostics from public counters; `load_json`, `save_json`, `load_task_state`, `save_task_state`, and `mark_task` persist runner metadata. `telegram_api`, `allowed_chat`, `split_telegram`, `send_message`, and `poll_telegram` implement its Telegram transport and intake queue. `scrubbed_env`, `session_key`, and `run_hermes` invoke one-shot Hermes sessions. `load_jobs`, `job_due`, `run_job`, and `process_jobs` implement its cron job runner. `process_messages` retries queued messages; `choose_free_model` chooses from the Nous catalog; `run_cycle` combines Telegram and job work; `main` starts the polling loop. These are legacy-runner functions, not calls made by `gateway_loop.py`.
- `scripts/free_models.py`: `_get`, `_json`, and `_post_json` perform HTTP reads/checks; `_num`, `_text_only`, and `_tools` normalize and filter provider metadata. `_kilo_models`, `_openrouter_models`, `_opencode_models`, `_nvidia_models`, and `_nous_models` load provider data; `_groq_models` currently returns an empty list rather than inferring a free SKU; `html_unescape` supports NVIDIA page parsing; `_verify` probes a model with its provider credential when required; `build` deduplicates, verifies, sorts, and counts catalog entries; `main` reads optional keys and writes JSON.
- `scripts/free_model.py`: `main` reads the generated catalog and selects the first usable Nous entry, or returns an explicit error if none exists.
- `scripts/configure_free_catalog.py`: `load_catalog` parses catalog JSON; `main` groups usable free model IDs, replaces generated `free-*` custom-provider entries while preserving unrelated custom providers, updates excluded built-in providers, and writes Hermes YAML.
- `scripts/verify_free_catalog.py`: `_fixture` writes a small catalog for isolated unit mode; `main` checks the patched model-list filter in unit or integration mode.
- `scripts/verify_api_keys.py`: `_Source`, `_Event`, and `_Runner` provide minimal test doubles; `_run` executes async handlers; `main` verifies command/menu registration, key and vault operations, permission/file modes, no-echo behavior, catalog unlock/group/picker behavior, and registered tools in a temporary Hermes home.
- `plugins/context-policy/__init__.py`: `_message_text` extracts text from supported message shapes; `_approx_context_tokens` estimates prompt use including fixed overhead; `_action` maps a percentage to reminder/branch policy; `_on_pre_llm_call` adds the hook context and fails open if estimation cannot run; `register` installs the hook.
- `patches/api-keys.patch`: `SecretsVault` and `_atomic_write` implement encrypted, permission-restricted storage. `GatewayKeyCommandsMixin` and helpers normalize providers, authorize private DMs, hold expiring pending key entries, implement `/key`, test/store keys, and unlock catalog models. `GatewayVaultCommandsMixin` and helpers similarly implement `/vault` and pending-value handling. The patch also registers `/key` and `/vault`, places them in the Telegram command menu and busy/idle command paths, and adds tool handlers `_vault`, `_vault_set`, `_vault_list`, `_vault_get`, `_vault_remove`, `_vault_bind_env`, `_vault_unbind_env`, `_provider_key_set`, `_provider_key_list`, and `_provider_key_remove`. `vault_get` returns a value to the model only when selected; prompt policy reserves it for explicit requests to reveal a named value.
- `patches/free-models.patch`: `hermes_cli.free_models` provides `catalog_path`, `load_catalog`, `free_model_ids`, and `filter_provider_rows` for fail-closed filtering; `provider_groups` and `format_provider_groups` build `/model` text; `_picker_row_for` and `merge_catalog_picker_providers` include locked catalog providers with usable-model metadata. The patch connects these helpers to the CLI provider listing and gateway `/model` response/selection guard.
- `patches/pending-pre-admission.patch`: changes the inbound-message handler to consume pending vault/key replies before general message admission. This prevents a secret from entering the ordinary agent turn and avoids admission races; the workflow applies it after the API-keys patch.

### Patches and plugin

The patch files target the exact upstream Hermes revision pinned in `hermes.yml`; they are not source files imported directly from this repository.

- `patches/free-models.patch` adds catalog-aware filtering and grouping to `/model`, merges key-locked free providers into the interactive picker, and guards selection of models whose provider is not usable.
- `patches/api-keys.patch` adds `/key` and `/vault` gateway command handling, an encrypted secrets vault, agent tools for managing secrets/provider keys, Telegram command registration, and the associated tool-registry integration.
- `patches/pending-pre-admission.patch` moves pending vault/key value collection before inbound-message admission so secret values are intercepted before ordinary admission and cannot be stranded by the message/session gate. It is applied after `api-keys.patch` by the main workflow.
- `plugins/context-policy/__init__.py` estimates context size from message text and adds a reminder at the configured warning percentage and a branch/handoff instruction at the branch percentage. Hermes' native compression/rotation remains responsible for actual context branching.
- `plugins/context-policy/plugin.yaml` declares the plugin identity and its `pre_llm_call` hook.
- `prompts/agent_prompt.md` supplies the agent's secret-handling policy: check existing stores first, avoid echoing secrets, use the encrypted chat secrets vault for generic credentials, and keep it distinct from the browser login/payment/address vault.

### Configuration and catalog data

- `config/allowed_chat_id` is the allowlist file consumed by the legacy polling runner. The active workflow instead requires the `ALLOWED_CHAT_ID` Actions repository variable and writes it to Hermes' Telegram configuration.
- `jobs/example.json` documents the legacy runner's job schema (`id`, `enabled`, UTC five-field cron `schedule`, `prompt`, and optional `chat_id`). The active native-gateway workflow does not process these jobs.
- `free-models.json` is generated machine-readable catalog data. Top-level fields include generation time, source URLs, fetch errors, counts, provider credential/quota policies, and model records. Each model records provider/model ID, free/chat/tool eligibility, API-key requirement, verification status/method/details, pricing, limit-policy reference, and source metadata.
- `free-model-catalog.md` is a generated human-readable report of catalog counts, usable entries, entries not currently usable, and provider-level free/access/quota/reset/429 policies. Do not edit it as the source of truth; the daily workflow regenerates it from `free-models.json`.
- `.gitignore` excludes local Hermes state, generated runtime state, bytecode, and OS metadata from ordinary commits.
- `CHANGELOG.md` records user-visible release changes. `DEPLOYMENT.md` distinguishes the Actions runner deployment from persistent VM/container hosting and reminds operators to use only one bot runtime.

## Data flows and trust boundaries

### Free model catalog

`free_models.yml` runs offline policy tests and `scripts/free_models.py`, which fetches the Kilo, OpenRouter, OpenCode Zen, NVIDIA NIM, and Nous catalogs. Groq documentation is recorded as a source, but `_groq_models()` currently returns no entries because the published rates do not identify a free chat SKU. The script rejects positive price dimensions, records whether an API key or separate OAuth is required, attaches provider quota/reset/429 metadata, and verifies what it can using model listings and live inference probes. A Nous catalog listing is explicitly distinguished from a live inference probe because the refresh workflow has no Portal OAuth session. HTTP 429 handling records retry headers and never retries the verifier request in a tight loop. A refresh with any source error or no candidates exits before writing the output, preserving the last complete catalog. The workflow renders `free-model-catalog.md` and commits both files only after a complete refresh. Model selection and custom-provider configuration fail closed when the catalog is over 36 hours old. This metadata is guidance only: the active deployment currently pins Nous and does not automatically fail over when live inference is rate-limited.

At runtime, `hermes.yml` copies the catalog into Hermes home and calls `configure_free_catalog.py`. The patch uses that same catalog to filter model rows and expose provider groups in `/model`. Free models lacking a needed key can remain visible as locked choices, but only usable entries are configured for selection; choosing a locked model returns key guidance. `/key` adds/removes supported provider API keys, while `/vault` and the agent tools manage arbitrary encrypted secrets.

### Durable state and credentials

The private state repository is the durable store for Hermes configuration/database, sessions, skills, memory, auth, vault, `.env`, logs/outputs, and the persistent browser profile. The main workflow checks it out using `STATE_REPO_TOKEN`. Public repository Actions secrets supply the Telegram token, state-repository token, and optional model-catalog provider keys; `NOUS_PORTAL_API_KEY` is only used by the legacy runner, while the active gateway uses Nous OAuth `auth.json`.

The active `gateway_loop.py` launches Hermes with a copy of its process environment. The main workflow supplies `STATE_REPO_TOKEN` to that step, and the Telegram token is present in the environment and Hermes `.env`; therefore the active gateway process is trusted with both credentials. Scope the state token to the private state repository and treat the gateway, plugins, and tools as trusted. The legacy polling runner has a separate `scrubbed_env()` implementation that excludes the Telegram and state-repository tokens from its one-shot Hermes child. The chat secrets vault encrypts generic secret values under Hermes home. The browser vault is a separate Hermes feature limited to saved website logins, payment methods, and addresses.

### Legacy polling runner

`scripts/run_agent.py` is an alternative runner, not part of the current `hermes.yml` path. It reads Telegram updates into `state/telegram-state.json`, tracks per-message task metadata, retries failed messages, and runs Hermes one-shot commands with model-scoped per-chat session IDs. It also reads enabled `jobs/*.json` files, evaluates cron schedules, runs at most one due job per cycle, and writes job state/output under the state directory. `config/allowed_chat_id` is its fallback allowlist source. Use one runtime per bot token to avoid competing Telegram consumers.

## Validation and operator entry points

- Start or chain the gateway with the `Hermes Agent` workflow.
- Use `Hermes Preflight` to check the required runtime prerequisites before relying on a deployment.
- Use `Nous OAuth Login` to refresh private `auth.json`.
- Use `Browser Profile Persistence Test` to check cross-job Chromium profile restoration.
- The main workflow runs both Hermes smoke modules after applying patches. `free_models.yml` is the catalog refresh, not a bot runtime.

The deployment environment is intentionally assembled at workflow runtime. Local execution of the smoke modules requires a compatible installed Hermes checkout with the repository patches applied.
