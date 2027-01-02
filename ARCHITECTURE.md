# Repository architecture

This repository deploys Hermes Agent through GitHub Actions. It contains workflow definitions and configuration, small Python/Bash orchestration utilities, a generated free-model catalog, a context-policy plugin, a system prompt, and patch files applied to a pinned upstream Hermes checkout. The private companion repository `ysrg2003/hermes-state` holds runtime state and credentials; it is not checked into this repository.

## Active runtime sequence

The active entry point is `.github/workflows/hermes.yml`; it is triggered manually or through the `hermes-agent` repository-dispatch event. A successful run can dispatch another block when chaining is enabled.

1. The workflow checks the Telegram bot token, checks out this repository and the private state repository, and installs the pinned Hermes commit (`HERMES_COMMIT`).
2. It resets the cached Hermes source tree to the pinned commit, applies `patches/free-models.patch`, `patches/api-keys.patch`, `patches/tutorial.patch`, and `patches/pending-pre-admission.patch`, runs their smoke checks, and prepares the Linux browser/toolchain dependencies.
3. It restores Hermes home data from the private state repository, loads and masks persisted provider keys, enables the required Telegram toolsets (including the dedicated `secrets` group for vault/provider-key agent tools), copies and enables `plugins/context-policy`, sets Hermes' native compression threshold and `prompts/agent_prompt.md`, and configures persistent Chromium state.
4. It copies in the checked-in candidate catalog, refreshes it using restored chat keys and Actions secrets, then runs `scripts/configure_free_catalog.py` to generate only live-verified free custom providers and hide other built-in providers while retaining Nous Portal. The `/model` picker also retains a Cloudflare setup action when no candidates are discovered yet. The workflow selects a verified external free model (or uses the optional `pin_model` dispatch input), configures Telegram, and starts `scripts/gateway_loop.py` from the repository workspace. That script supervises `hermes gateway run --accept-hooks --external-supervisor` with that workspace as its working directory, sends an online notice, and snapshots non-browser state every five minutes by calling `scripts/save_hermes_state.sh`.
5. On workflow completion, the final save includes `browser-profile`. The save script serializes writes with a file lock, commits changed files to the private state repository, and pushes the snapshot.

The workflow's job timeout is six hours, while the default gateway block is 19,800 seconds (5.5 hours). Chaining is a dispatch feature; there is no scheduled Telegram polling workflow.

The runner's native Linux environment is the execution host for Hermes terminal, process-management, and filesystem tools. Hermes can therefore work with the checked-out repository and other runner-visible paths during the gateway block. The hosted runner is disposable; only files in the configured private state snapshot survive between jobs. Optional/provider-specific integrations may still require their own credentials, dependencies, or platform support.

### Gateway supervisor behavior

`scripts/gateway_loop.py` is a supervising loop, not a daemon:

- Reads `HERMES_HOME`, `STATE_DIR`, `WORKSPACE`, `HERMES_BIN`, `GATEWAY_MAX_SECONDS` (default 19,800), `GATEWAY_POLL_SECONDS` (30), and `STATE_SAVE_SECONDS` (300). The workflow passes the block budget through `GATEWAY_MAX_SECONDS`.
- Starts `hermes gateway run --accept-hooks --external-supervisor` with `WORKSPACE` as the working directory and the full process environment; stdout/stderr append to `$STATE_DIR/logs/gateway.log`.
- Waits 20 seconds after each gateway start before sending one startup notice (Arabic/English text that mentions `/tutorial`), then never sends it again for that process.
- On gateway exit, restarts it up to three times; a fourth exit returns 1. When the time budget is reached it sends SIGTERM, waits up to 30 seconds, then kills the process and returns 0. A missing workspace returns 2 before starting.
- Every `STATE_SAVE_SECONDS` it calls `scripts/save_hermes_state.sh` (without `INCLUDE_BROWSER_PROFILE`); the workflow's final save step includes the browser profile with `INCLUDE_BROWSER_PROFILE=1`.

## Components and responsibilities

### Workflows

| Path | Responsibility |
| --- | --- |
| `.github/workflows/hermes.yml` | Main runtime: install and patch Hermes, enable its Telegram tool bundle, verify Linux/workspace readiness, restore state, configure model/browser/Telegram, run the gateway, save state, and optionally chain another block. |
| `.github/workflows/hermes_preflight.yml` | Manually checks Hermes installation, browser readiness, state-repository access, and selects one of the two live-verified Kilo Nemotron models. |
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
| `scripts/configure_telegram.py` | Writes the workflow-provided Telegram token and allowlisted user ID through Hermes' secure environment writer. |
| `scripts/export_provider_keys.py` | Exports configured or saved provider keys to later Actions steps, masks them, and refuses unsafe multiline values. |
| `scripts/verify_free_catalog.py` | Smoke-checks the patched `/model` filtering, using a fixture in unit mode and the installed runtime/catalog in integration mode. |
| `scripts/verify_api_keys.py` | Smoke-checks command registration, provider-key storage/removal, encrypted vault behavior, credential-aware verified-catalog filtering, and registered agent tools using a temporary Hermes home. |
| `scripts/free_models.py` | Fetches only the two allowlisted Kilo offers and, when corresponding Actions keys exist, supported keyed-provider catalogs; rejects positive prices, live-probes each candidate, and defines provider policy metadata. |
| `scripts/render_free_catalog.py` | Renders live-verified free models and provider access/quota policies. |
| `scripts/test_free_models.py` | Offline tests for pricing filters, credential-aware live verification, freshness, rate-limit metadata, and reporting. |
| `scripts/free_model.py` | Selects the preferred live-verified free model whose required credentials are available, or validates an exact pinned ID. |
| `scripts/configure_free_catalog.py` | Translates live-verified free entries with available credentials into Hermes custom-provider configuration and excludes built-in providers. |

### Function-level map

This map names the main callables so a reader can trace the implementation without mistaking similarly named components for active workflow steps.

- `scripts/gateway_loop.py`: `log` writes runner-prefixed status; `_env_setting` reads a value from Hermes `.env` before the process environment; `_send_telegram` sends the online notice; `main` owns process startup/restart, time-budget shutdown, periodic saves, and the final loop result.
- `scripts/save_hermes_state.sh`: requires state/home/token environment values; takes an exclusive `flock`; copies the configured allowlist of state paths; commits any changes; rebases onto the remote default branch (never `reset --hard`); then pushes. A rebase failure leaves the snapshot local and exits nonzero instead of discarding it.
- `scripts/run_agent.py`: `utcnow`, `iso`, and `parse_iso` normalize timestamps; `redact`, `debug`, and `status` separate private diagnostics from public counters; `load_json`, `save_json`, `load_task_state`, `save_task_state`, and `mark_task` persist runner metadata. `telegram_api`, `allowed_chat`, `split_telegram`, `send_message`, and `poll_telegram` implement its Telegram transport and intake queue. `scrubbed_env`, `session_key`, and `run_hermes` invoke one-shot Hermes sessions. `load_jobs`, `job_due`, `run_job`, and `process_jobs` implement its cron job runner. `process_messages` retries queued messages; `choose_free_model` chooses from the Nous catalog; `run_cycle` combines Telegram and job work; `main` starts the polling loop. These are legacy-runner functions, not calls made by `gateway_loop.py`.
- `scripts/free_models.py`: `_get`/`_json` and `_post_json` perform HTTP reads and inference probes; `_num`, `_has_positive_price`, `_text_only`, and `_tools` normalize/filter provider metadata. `_kilo_models`, `_openrouter_models`, `_opencode_models`, `_google_models`, and `_cloudflare_models` discover candidates; Cloudflare metadata/eligibility/task helpers fail closed on unknown or paid access. `_verify` performs provider-specific live chat or function-call probes. `_nous_models` describes OAuth-only listings but is not called by `build`, because this API-key refresh cannot test a Hermes OAuth session. `is_live_verified_free_model` and `has_model_credentials` define shared availability checks; `build` records candidates, provider errors, policies, and only successfully verified usable models. `main` always writes the current result, then returns nonzero if any provider fetch failed.
- `scripts/free_model.py`: `main` selects the preferred catalog entry that is free, live-verified, usable, and has required credentials; `--model` additionally constrains selection to an exact catalog ID.
- `scripts/configure_free_catalog.py`: `load_catalog` parses and freshness-checks JSON; `excluded_builtin_providers` filters built-in providers while retaining Nous Portal; `main` configures only live-verified free IDs whose required credentials exist, replaces generated `free-*` custom-provider entries while preserving unrelated custom providers, and writes Hermes YAML.
- `scripts/export_provider_keys.py`: `main` prefers current process values, otherwise reads Hermes' saved environment settings, masks each value, appends it to `GITHUB_ENV`, and rejects missing integration or newline-containing values.
- `scripts/configure_telegram.py`: `main` uses Hermes' `save_env_value_secure` helper to persist the Telegram bot token and allowed-user setting.
- `scripts/render_free_catalog.py`: `render` builds the report from live-verified rows, provider policies, and candidate counts; `main` loads the JSON snapshot and writes the generated Markdown.
- `scripts/test_free_models.py`: `FreeModelPolicyTests` uses standard-library mocks and temporary files to cover catalog eligibility/pricing, provider-specific discovery and probes, credential requirements, expiry, failure behavior, selector/configurator output, rate-limit metadata, and reporting. Run it with `python3 scripts/test_free_models.py`.
- `scripts/verify_free_catalog.py`: `_fixture` creates an isolated candidate snapshot; `main` checks patched provider filtering and Nous retention in unit mode, or actual runtime configuration, picker rows, and Kilo's anonymous request-header behavior in integration mode.
- `scripts/verify_api_keys.py`: `_Source`, `_Event`, `_Runner`, and `_TutorialAdapter` provide gateway test doubles; `_run` drives async handlers; `main` verifies command/menu/tool registration, tutorial routing, provider-key and vault handling, permissions/no-echo behavior, and credential-aware model filtering in a temporary Hermes home.
- `plugins/context-policy/__init__.py`: `_message_text` extracts text from supported message shapes; `_approx_context_tokens` estimates prompt use including fixed overhead; `_action` maps a percentage to reminder/branch policy; `_on_pre_llm_call` adds the hook context and fails open if estimation cannot run; `register` installs the hook.
- `patches/api-keys.patch`: `SecretsVault` and `_atomic_write` implement encrypted, permission-restricted storage. `GatewayKeyCommandsMixin` and helpers normalize providers, authorize private DMs, hold expiring pending key entries, implement `/key`, and test/store keys without treating unprobed models as usable. `GatewayVaultCommandsMixin` and helpers similarly implement `/vault` and pending-value handling. The patch also registers `/key` and `/vault`, places them in the Telegram command menu and busy/idle command paths, and adds tool handlers `_vault`, `_vault_set`, `_vault_list`, `_vault_get`, `_vault_remove`, `_vault_bind_env`, `_vault_unbind_env`, `_provider_key_set`, `_provider_key_list`, and `_provider_key_remove`. `vault_get` returns a value to the model only when selected; prompt policy reserves it for explicit requests to reveal a named value.
- `patches/free-models.patch`: `hermes_cli.free_models` provides `catalog_path`, `load_catalog`, `free_model_ids`, and `filter_provider_rows` for fail-closed filtering to live-verified entries with available credentials while preserving Hermes' native Nous Portal models; `provider_groups` and `format_provider_groups` build `/model` text and keep Cloudflare discoverable; `merge_catalog_picker_providers` exposes verified models plus Cloudflare's explicit setup action. The patch connects these helpers to the CLI provider listing and gateway `/model` response/selection guard.
- `patches/tutorial.patch`: `/tutorial` and `/login tutorial` launch a button-driven sequence; callbacks invoke existing login, key, model, and connection handlers rather than duplicating their behavior, with typed-command fallback when choice pickers are unavailable. Shared connection calls turn thrown tool/import failures into explicit, sanitized errors. GitHub reuses an existing Hermes connector or falls back to official GitHub CLI device authorization in an isolated `gh-auth` config; it removes fake browser overrides, disables clipboard-only code handling, requires a device code within 60 seconds, waits up to 15 minutes for approval, then verifies identity. CLI credentials persist in the private state directory and do not create a Hermes OAuth connector.
- `patches/pending-pre-admission.patch`: changes the inbound-message handler to consume pending vault/key replies before general message admission. This prevents a secret from entering the ordinary agent turn and avoids admission races; the workflow applies it after the API-keys patch.

### Patches and plugin

The patch files target the exact upstream Hermes revision pinned in `hermes.yml`; they are not source files imported directly from this repository.

- `patches/free-models.patch` adds catalog-aware filtering and grouping to `/model`, retains the built-in Nous Portal row, adds Cloudflare's token/account setup action, merges only live-verified external models with available credentials into the interactive picker, and guards model selection.
- `patches/tutorial.patch` adds a step-by-step interactive onboarding guide with supported button actions that run the corresponding slash-command handlers, plus a GitHub CLI device-login fallback when no Hermes-hosted GitHub connector is available.
- `patches/api-keys.patch` adds `/key` and `/vault` gateway command handling, an encrypted secrets vault, agent tools for managing secrets/provider keys, Telegram command registration, and the associated tool-registry integration. Adding a key does not mark untested models usable.
- `patches/pending-pre-admission.patch` moves pending vault/key value collection before inbound-message admission so secret values are intercepted before ordinary admission and cannot be stranded by the message/session gate. It is applied after `api-keys.patch` by the main workflow.
- `plugins/context-policy/__init__.py` estimates context size from message text and adds a reminder at the configured warning percentage and a branch/handoff instruction at the branch percentage. Hermes' native compression/rotation remains responsible for actual context branching.
- `plugins/context-policy/plugin.yaml` declares the plugin identity and its `pre_llm_call` hook.
- `prompts/agent_prompt.md` supplies the agent's secret-handling policy: check existing stores first, avoid echoing secrets, use the encrypted chat secrets vault for generic credentials, and keep it distinct from the browser login/payment/address vault.

### Configuration and catalog data

- `config/allowed_chat_id` is the allowlist file consumed by the legacy polling runner. The active workflow instead requires the `ALLOWED_CHAT_ID` Actions repository variable and writes it to Hermes' Telegram configuration.
- `jobs/example.json` documents the legacy runner's job schema (`id`, `enabled`, UTC five-field cron `schedule`, `prompt`, and optional `chat_id`). The active native-gateway workflow does not process these jobs.
- `free-models.json` is generated machine-readable catalog data. Top-level fields include generation time, source URLs, fetch errors, counts, provider credential/quota policies, and model records. Kilo records are limited to the two requested Nemotron models; other provider records require a configured Actions secret, free pricing, and a successful live chat probe.
- `free-model-catalog.md` is a generated human-readable report of live-verified free model entries and provider-level access/quota/reset/429 policies. Do not edit it as the source of truth; the daily workflow regenerates it from `free-models.json`.
- `.gitignore` excludes local Hermes state, generated runtime state, bytecode, and OS metadata from ordinary commits.
- `CHANGELOG.md` records user-visible release changes. `DEPLOYMENT.md` distinguishes the Actions runner deployment from persistent VM/container hosting and reminds operators to use only one bot runtime.

## Data flows and trust boundaries

### Free model catalog

`.github/workflows/free_models.yml` runs offline policy tests and `scripts/free_models.py`. The active catalog fetches Kilo metadata and probes the OpenAI-compatible `https://ai-gateway.kilo.ai/api/v1` endpoint without an API key, but admits only Nemotron 3 Ultra and Nemotron 3.5 Super VL. It records free-candidate counts for OpenRouter and OpenCode Zen without credentials. Google AI Studio candidates come from a maintained allowlist of models Google documents as free tier; with a key, the catalog also checks Google's model listing for availability. Keyed-provider models enter the selectable `models` list only when a configured key permits a successful live chat probe with nonempty assistant text. Nous Portal is not probed by this API-key catalog because it uses Hermes OAuth; its built-in provider and authenticated model listing are retained separately by `/model`. Cloudflare's setup action stays visible even when no free candidates have been discovered. HTTP 429 responses retain retry headers, and probes do not retry in a tight loop. When a provider fetch fails, `scripts/free_models.py` writes the current partial catalog containing only live-verified models and exits nonzero. The scheduled publishing workflow stops before rendering/committing, leaving the checked-in snapshot unchanged; the runtime workflow handles the nonzero status and continues with only the verified subset in that run. Model selection and configuration fail closed when the snapshot is over 36 hours old.

At runtime, `hermes.yml` loads provider keys from repository Actions secrets and the restored Hermes `.env`, masks them, and refreshes the runtime catalog before selection. `/model` retains Nous Portal's native OAuth models, shows candidate counts for external providers, and allows external-model selection only for entries that passed the live probe and have available credentials. Cloudflare remains visible with a clearly labeled setup action; selecting it securely collects a missing token, and the account ID is configured as an Actions variable. A validated key is stored with Hermes' secure environment helper, then free candidates are refreshed and probed before the verified list and custom provider config are updated. The encrypted generic chat vault remains separate from provider keys.

The optional `/tutorial` guide presents one step at a time using the adapter's choice picker. Button callbacks invoke existing `/login`, `/key`, `/model`, and connection handlers, preserving their authentication, authorization, and validation behavior. Shared connection-tool failures are returned as explicit sanitized errors; the guide advances only after an explicit status check. On adapters without choice pickers, it returns the same short sequence as typed commands. It never requests Google/GitHub passwords or claims Workspace/GitHub OAuth integrations are configured. The GitHub CLI fallback removes inherited token/browser overrides, sends a parsed one-time code, fails visibly if no code is produced within 60 seconds, and clears its pending marker when the worker exits.

### Connection and integration policy

When a user asks to connect a tool, service, MCP server, or link, the agent first checks Hermes-native connectors/providers/MCP servers. If connected, it uses them; if a native connector is available but not connected, it uses that official setup flow and handles prompts/errors. If none exists, it searches official documentation and chooses the simplest supported official method (first-party OAuth/device flow, documented API key, or official MCP config), preferring first-party methods over mirrors/workarounds. It guides step by step in chat or the tutorial, anticipates the next step, and troubleshoots with the exact error/output. Secrets are never requested in chat; vault/provider-key flows and binding are used. Connections are not claimed successful until verified with a live read/test; failures are reported as errors with the next step. This applies to tools, services, MCPs, and links, through ordinary chat and the guide.

### Durable state and credentials

The private state repository is the durable store for Hermes configuration/database, sessions, skills, memory, auth, vault, `.env`, logs/outputs, and the persistent browser profile. The main workflow checks it out using `STATE_REPO_TOKEN`. Public repository Actions secrets supply the Telegram token and state-repository token; optional provider keys may be supplied as Actions secrets or stored securely through chat in the private Hermes `.env`, then are passed to catalog refresh, model selection/configuration, and the runtime gateway. Nous OAuth remains available for separate/manual Hermes use.

The active `gateway_loop.py` launches Hermes with a copy of its process environment. The main workflow supplies `STATE_REPO_TOKEN` to that step, and the Telegram token is present in the environment and Hermes `.env`; therefore the active gateway process is trusted with both credentials. Scope the state token to the private state repository and treat the gateway, plugins, and tools as trusted. The legacy polling runner has a separate `scrubbed_env()` implementation that excludes the Telegram and state-repository tokens from its one-shot Hermes child. The chat secrets vault encrypts generic secret values under Hermes home. The browser vault is a separate Hermes feature limited to saved website logins, payment methods, and addresses.

### Legacy polling runner

`scripts/run_agent.py` is an alternative runner, not part of the current `hermes.yml` path. It reads Telegram updates into `state/telegram-state.json`, tracks per-message task metadata, retries failed messages, and invokes Hermes one-shot commands. Its `session_key` helper computes a model/provider-scoped identifier that `run_hermes` logs, but `run_hermes` never passes that value (or its own `session` argument) to the CLI, so each message/job runs as a fresh one-shot process and no session is resumed. It also reads enabled `jobs/*.json` files, evaluates cron schedules, runs at most one due job per cycle, and writes job state/output under the state directory. `config/allowed_chat_id` is its fallback allowlist source. Use one runtime per bot token to avoid competing Telegram consumers.

## Verification

Four levels, from offline to deployed:

1. **Offline policy suite** — `python3 scripts/test_free_models.py` (24 tests,
   standard-library mocks and temporary files). Covers pricing/policy filters,
   provider discovery rules, 36-hour freshness, credential-aware selection,
   Cloudflare eligibility fail-closed, rate-limit header retention, selector/
   configurator output, and report rendering.
2. **Patched-runtime smoke checks** — run inside the workflow after the pinned
   checkout and patches are applied, in this order:
   - `hermes --run-module verify_free_catalog` with `VERIFY_FREE_UNIT=1` (fixture
     catalog) then without it (real config/catalog). Unit mode checks
     `filter_provider_rows` / `merge_catalog_picker_providers` and Nous retention;
     integration mode checks the `free-kilocode` custom provider sends no `Authorization` header (an empty value is still sent and returns 401), picker rows, and that only usable models leak in.
   - `hermes --run-module verify_api_keys` in a temporary `HERMES_HOME`: command
     and menu registration (including the 60-slot Telegram menu), busy/idle
     command paths, tutorial/guide/start routing, `/key` and `/vault` pending
     capture and one-turn rules, the `secrets` toolset owning the vault and
     provider-key tools, and credential-aware picker filtering.
   These modules are copied into the install and run with `hermes --run-module`;
   they are not standalone imports of this repository.
3. **Manual operator checks** — `Hermes Preflight` (installation, browser, state
   repo, Kilo selection) and `Browser Profile Persistence Test` (marker written
   in one job, read back after a state restore). `Nous OAuth Login` refreshes
   `auth.json` in the private state repo.
4. **Deployment** — the `Hermes Agent` workflow order: install/patch → smoke
   checks → toolchain → restore state → keys → toolsets → context/prompt →
   browser profile → catalog refresh/configure → `/model` verification →
   model pick → Telegram config → identity/toolset checks → gateway → final
   save (browser included) → optional chained dispatch.

Known caveats: a catalog with zero verified
models also makes `scripts/free_model.py` exit nonzero and stops the run; the
workflow's `if: always()` final save still executes.

## Documentation maintenance

- `AGENTS.md` is the `/init` artifact and the source of agent rules; keep its
  function-level map and invariants aligned with the code.
- `ARCHITECTURE.md` is the component/data-flow reference; update it when a
  workflow, persistence path, credential, provider, or patch integration changes.
- `README.md` is operator-facing: setup, secrets/variables, free-model behavior,
  vault usage, legacy jobs, updating Hermes, and security.
- `free-models.json` and `free-model-catalog.md` are generated; never hand-edit.
- Add a `CHANGELOG.md` entry under `Unreleased` for any user-visible behavior.
- Update both `scripts/run_agent.py` and `run_agent_current.py` together; they
  are byte-identical.

## Validation and operator entry points

- Start or chain the gateway with the `Hermes Agent` workflow.
- Use `Hermes Preflight` to check the required runtime prerequisites before relying on a deployment.
- Use `Nous OAuth Login` to refresh private `auth.json`.
- Use `Browser Profile Persistence Test` to check cross-job Chromium profile restoration.
- The main workflow runs both Hermes smoke modules after applying patches. `.github/workflows/free_models.yml` is the catalog refresh, not a bot runtime.
- Run the standalone offline policy suite with `python3 scripts/test_free_models.py`.

The deployment environment is intentionally assembled at workflow runtime. Local execution of the smoke modules requires a compatible installed Hermes checkout with the repository patches applied.
