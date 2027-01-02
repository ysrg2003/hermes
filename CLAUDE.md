# Repository agent context (Claude Code `/init` output)

This repository deploys a pinned upstream Hermes Agent through GitHub Actions.
The authoritative agent-facing rules are in [AGENTS.md](AGENTS.md); read it
first. [ARCHITECTURE.md](ARCHITECTURE.md) has the component map, workflow
sequence, function-level inventory, data flows, and trust boundaries.
[README.md](README.md) is for human operators.

Key facts:

- Active runtime: `.github/workflows/hermes.yml` → `scripts/gateway_loop.py` →
  `hermes gateway run`, with state in the private `ysrg2003/hermes-state` repo.
- `scripts/run_agent.py` (and its byte-identical copy `run_agent_current.py`) is
  a legacy polling runner and is not called by the active workflow. Its
  `session_key()` value is logged but never passed to the Hermes CLI, so no
  session is resumed.
- `scripts/free_models.py` generates the catalog; `free-models.json` and
  `free-model-catalog.md` are generated artifacts — never hand-edit them.
  Catalogs older than 36 hours fail closed.
- `patches/*.patch` modify the pinned upstream checkout
  (`HERMES_COMMIT` in `hermes.yml`); the pre-admission patch is applied last.
- `plugins/context-policy` only adds a 60% reminder; native compression/rotation
  owns context management. The workflow sets `CONTEXT_MAX_TOKENS=0`, disabling it.
- Secrets/state stay out of this public repo. Actions logs must not contain
  prompts, replies, or credentials.

Before changing code, run `python3 scripts/test_free_models.py`, and update
`AGENTS.md`, `ARCHITECTURE.md`, and `CHANGELOG.md` when behavior or
infrastructure changes. See the "Known issues" section in `AGENTS.md` for two
gaps to verify before relying on preflight or legacy session behavior.