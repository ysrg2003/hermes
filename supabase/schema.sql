-- Supabase schema for the Hermes GitHub runner.
-- Run this once in the Supabase SQL editor. The runner uses the service_role key
-- (stored in GitHub Secrets), which bypasses RLS. Do not expose the service_role
-- key to the anon/publishable key.
create table if not exists public.hermes_state (
  key text primary key,
  payload jsonb not null,
  updated_at timestamptz not null default now()
);

alter table public.hermes_state enable row level security;

-- Optional: no anon policies are added. The runner uses service_role.
