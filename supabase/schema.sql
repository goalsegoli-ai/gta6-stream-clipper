-- GTA 6 Stream Clipper — database schema.
-- Run this once in the Supabase Dashboard → SQL Editor.
--
-- The website (anon key + the signed-in user's JWT) can only read and create
-- its owner's job rows. The GitHub Actions worker updates rows (status,
-- clips, error) with the SERVICE-ROLE key, which bypasses Row Level Security
-- entirely — that is why there are deliberately NO update/delete policies
-- for regular users below.

create table if not exists public.jobs (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null references auth.users (id) on delete cascade,
  url        text not null,
  topic      text not null default 'GTA 6',
  status     text not null default 'queued'
             check (status in ('queued', 'processing', 'done', 'error')),
  clips      jsonb not null default '[]'::jsonb,  -- ["https://…/clip1.mp4", …]
  error      text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists jobs_user_created_idx
  on public.jobs (user_id, created_at desc);

-- Keep updated_at fresh on every change.
create or replace function public.touch_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists jobs_touch_updated_at on public.jobs;
create trigger jobs_touch_updated_at
  before update on public.jobs
  for each row execute function public.touch_updated_at();

-- Row Level Security: users see and create ONLY their own jobs.
alter table public.jobs enable row level security;

drop policy if exists "jobs: select own" on public.jobs;
create policy "jobs: select own"
  on public.jobs for select
  using (auth.uid() = user_id);

drop policy if exists "jobs: insert own" on public.jobs;
create policy "jobs: insert own"
  on public.jobs for insert
  with check (auth.uid() = user_id);

-- No update/delete policies on purpose: regular users cannot change or
-- remove jobs. Only the worker (service-role key) writes status/clips.
