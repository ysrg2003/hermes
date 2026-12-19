#!/usr/bin/env bash
# Snapshot the Hermes home into the private state repo and optionally Supabase.
set -euo pipefail

: "${STATE_DIR:?STATE_DIR is required}"
: "${HERMES_HOME:?HERMES_HOME is required}"
: "${STATE_REPO_TOKEN:?STATE_REPO_TOKEN is required}"

mkdir -p "$STATE_DIR"

# Serialize snapshots so the final save cannot race a periodic one.
exec 9>"$STATE_DIR/.save.lock"
flock 9

for item in config.yaml state.db sessions skills memory memories auth.json; do
  if [ -e "$HERMES_HOME/$item" ]; then
    mkdir -p "$STATE_DIR"
    cp -a "$HERMES_HOME/$item" "$STATE_DIR/"
  fi
done

cd "$STATE_DIR"
git config user.name "hermes-state-bot"
git config user.email "hermes-state-bot@users.noreply.github.com"

# Rebase onto the latest remote so periodic snapshots do not reject the push.
git fetch origin main
git rebase origin/main 2>/dev/null || git reset --hard origin/main

git add -A
if git diff --cached --quiet; then
  echo "No state changes."
  exit 0
fi

git commit -m "chore: state snapshot $(date -u +%Y%m%dT%H%M%SZ)"
git push origin HEAD

if [ -n "${PUBLIC_REPO:-}" ] && [ -f "$PUBLIC_REPO/scripts/supabase_sync.py" ]; then
  python3 "$PUBLIC_REPO/scripts/supabase_sync.py" save || true
fi
