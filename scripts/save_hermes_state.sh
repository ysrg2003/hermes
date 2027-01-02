#!/usr/bin/env bash
# Snapshot the Hermes home into the private state repo (the durable database).
set -euo pipefail

: "${STATE_DIR:?STATE_DIR is required}"
: "${HERMES_HOME:?HERMES_HOME is required}"
: "${STATE_REPO_TOKEN:?STATE_REPO_TOKEN is required}"

mkdir -p "$STATE_DIR"

# Serialize snapshots so the final save cannot race a periodic one.
exec 9>"$STATE_DIR/.save.lock"
flock 9

ITEMS=(config.yaml state.db sessions skills memory memories auth.json vault .env gh-auth)
if [ "${INCLUDE_BROWSER_PROFILE:-0}" = "1" ]; then
  ITEMS+=(browser-profile)
fi
for item in "${ITEMS[@]}"; do
  if [ -e "$HERMES_HOME/$item" ]; then
    mkdir -p "$STATE_DIR"
    cp -a "$HERMES_HOME/$item" "$STATE_DIR/"
  fi
done

cd "$STATE_DIR"
git config user.name "hermes-state-bot"
git config user.email "hermes-state-bot@users.noreply.github.com"

# Use the remote's default branch instead of assuming "main".
STATE_BRANCH="$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null | sed 's|^origin/||' || true)"
if [ -z "${STATE_BRANCH:-}" ]; then
  for candidate in main master; do
    if git show-ref --verify --quiet "refs/remotes/origin/$candidate"; then
      STATE_BRANCH="$candidate"
      break
    fi
  done
fi
if [ -z "${STATE_BRANCH:-}" ]; then
  echo "unable to determine the state repo branch" >&2
  exit 1
fi

git fetch origin "$STATE_BRANCH"

# Stage and commit before rebasing: rebasing a dirty tree fails, and the old
# reset --hard fallback discarded the freshly copied snapshot.
git add -A -- . ':(exclude).save.lock'
if git diff --cached --quiet; then
  echo "No state changes."
  exit 0
fi
git commit -m "chore: state snapshot $(date -u +%Y%m%dT%H%M%SZ)"

if ! git rebase "origin/$STATE_BRANCH"; then
  git rebase --abort || true
  echo "could not rebase snapshot onto origin/$STATE_BRANCH; snapshot left local" >&2
  exit 1
fi
git push origin HEAD
