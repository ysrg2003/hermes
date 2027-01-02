# Repository guidance

## Purpose and active entry point

This repository deploys a pinned upstream Hermes Agent through GitHub Actions. It contains workflow definitions, configuration, orchestration scripts, a prompt/plugin, generated model-catalog data, and patches applied to the upstream Hermes checkout. Durable runtime state is not checked in: the private `ysrg2003/hermes-state` repository holds Hermes home data, credentials, sessions, logs, and the persistent browser profile.

The active Telegram runtime is `.github/workflows/hermes.yml` → `scripts/gateway_loop.py` → `hermes gateway run`. `scripts/run_agent.py` and the byte-identical root copy `run_agent_current.py` are a separate legacy polling runner and are not called by the active workflow.

Use [ARCHITECTURE.md](ARCHITECTURE.md) for the component map, workflow sequence, data flows, and patch responsibilities. Use [README.md](README.md) for operator setup and provider behavior, [DEPLOYMENT.md](DEPLOYMENT.md) for hosting constraints, and [CHANGELOG.md](CHANGELOG.md) for user-visible changes.

## Change boundaries and invariants

- Keep runtime secrets and state out of this public repository. `scripts/save_hermes_state.sh` defines the paths persisted to the private state repository; browser profile data is included only when `INCLUDE_BROWSER_PROFILE=1`.
- The main workflow pins upstream Hermes in `HERMES_COMMIT`, resets the cached checkout to that commit, and reapplies the checked-in patches in workflow order. When changing a patch or pin, preserve compatibility with that exact upstream source and the workflow smoke checks.
- `patches/free-models.patch`, `patches/api-keys.patch`, `patches/tutorial.patch`, and `patches/pending-pre-admission.patch` modify the upstream checkout; they are not imported as repository modules. The pre-admission patch depends on the key/vault handlers and is applied last.
- `scripts/free_models.py` is the catalog generator. `free-models.json` is its machine-readable snapshot and `free-model-catalog.md` is generated from that snapshot; do not hand-edit generated model results. Keep `scripts/test_free_models.py` aligned with eligibility and quota policy changes.
- A selectable external catalog model must be free, usable, successfully live-verified with the expected verification method, and have its required credentials. The selector and configurator reject snapshots older than 36 hours. Nous Portal is Hermes' native OAuth provider, not a keyed external catalog provider.
- `plugins/context-policy` adds reminders only; Hermes' native compression and session rotation own actual context management. The current workflow sets `CONTEXT_MAX_TOKENS=0`, so the plugin's estimate-based warnings are disabled there.
- When changing legacy-runner code, update both `scripts/run_agent.py` and `run_agent_current.py`. Keep the legacy allowlist and scheduled-job behavior separate from the active native gateway workflow.
- Connection setup must report failed tool actions as errors, never claim success until provider/Hermes status confirms it, and use the service's official authorization path. Do not ask users to send passwords, device codes, or raw tokens in chat.
- Update architecture/operator documentation when changing workflows, persistence, credentials, providers, or patch integration. Update the changelog for user-visible behavior.

## Workflows and verification

- `hermes.yml`: active gateway deployment, state restore/save, provider/model setup, and optional chaining.
- `free_models.yml`: scheduled/manual offline policy tests, catalog refresh, report rendering, and publishing.
- `hermes_preflight.yml`, `login-nous.yml`, `browser_persist_test.yml`, and `keepalive.yml`: operator checks, OAuth state setup, browser persistence integration test, and scheduled-workflow keepalive.

Run the offline catalog policy suite from the repository root:

```bash
python3 scripts/test_free_models.py
```

The main workflow also runs `verify_free_catalog` and `verify_api_keys` through the installed Hermes launcher after applying the upstream patches. Those smoke checks require the pinned Hermes checkout and patches; run them in that prepared environment rather than as standalone repository imports. The browser persistence check is an integration workflow that reads and writes the private state repository.

Keep public Actions logs free of prompts, replies, and credential values. Avoid shell tracing or logging secret-bearing environment/configuration data.
