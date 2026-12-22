# Deployment

GitHub Actions is a deploy/CI runner, not an always-on server. It checks out this repo, restores state from the private `ysrg2003/hermes-state` repo, runs a 5.5-hour gateway block, and saves state back. The Hermes install and workspace are disposable per job; the durable state is the private state repo.

For a persistent runtime, run Hermes from this repo/release on an always-on VM, container, or systemd host, or use Hermes Cloud/Web. Keep sessions, vault, and secrets in the private state/host; do not put them in the public repo. Hermes Desktop is local/single-machine; it is not always-on/remote unless the machine stays on and is paired. GitHub-hosted runners are not guaranteed 24/7.

Use one runtime only. Stop/disable any old Telegram bot/instance so the patched runtime owns the bot token. The chat secrets vault (`/vault`, `vault_set`) is separate from `browser_vault` (login/payment/address). v2.0.1 makes that distinction explicit.