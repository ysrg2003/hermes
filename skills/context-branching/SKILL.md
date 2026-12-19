---
name: context-branching
description: Use when conversation context is high (60% remind, 70% mandatory branch) or when a new experiment needs a fresh session instead of waiting for the old one.
---

# Context branching

Purpose: preserve quality and reduce hallucination by branching before the window is
too full, without losing task state.

## Thresholds

- At ~60% context: send the user a short reminder: suggest branching the conversation
  (new session/branch) and continuing the old thread if needed.
- At ~70% context: branching is mandatory. Start a new branch/session, carry the task
  state (goal, decisions, files, next step, blockers), and continue there.
- Do not wait for the old session to finish when a new experiment/session is needed:
  stop/cancel the old session/run first, then start the new one immediately.
- Never silently continue past 70% without a branch unless the user explicitly says
  not to branch.

## How to measure

Use Hermes' real context/token metrics when available (`hermes prompt-size`, session
metadata, gateway logs). If the exact percentage is unavailable, use the closest
reliable signal and treat the guard as advisory; do not invent a precise number.

## Task handoff

Before branching, update the durable task ledger (`task_state.json` / `TASK_STATE.md`
in the state repo) with: goal, current step, decisions, files/commands, next action,
and blockers. Restore that ledger in the new branch. The periodic 5-minute state
snapshot and final snapshot remain the safety net.

## Tool check

At the start of a long block or after switching branches, verify the active toolsets
(web, browser, terminal, file, code_execution, vision, delegation, cronjob, memory,
skills, clarify) and report any missing/disabled tool before doing work that depends
on it.

## Hard constraints

- Do not break prompt caching or alter the system prompt/toolsets mid-conversation
  without context compression; branching to a new session is the supported way to
  avoid a saturated context.
- Keep message roles alternating; only tool results may repeat.
- Preserve secrets in `.env`/secret stores; do not paste credentials.
