-- Reel Notes: paste this into Supabase → SQL Editor → New query → Run. Safe to run more than once.

create table if not exists public.reels (
  id          text primary key,
  created_at  timestamptz not null default now(),
  folder      text not null,
  title       text not null,
  data        jsonb not null
);
create index if not exists reels_folder_idx on public.reels (folder, created_at desc);

create table if not exists public.settings (
  key    text primary key,
  value  jsonb not null
);

-- Lock both tables: only the app's server (secret key) can read or write.
alter table public.reels enable row level security;
alter table public.settings enable row level security;

-- Newer Supabase projects don't auto-grant table access to the secret (service_role) key, so grant it.
grant usage on schema public to service_role;
grant select, insert, update, delete on public.reels, public.settings to service_role;

-- Private bucket for the key pictures and thumbnails.
insert into storage.buckets (id, name, public)
values ('reel-images', 'reel-images', false)
on conflict (id) do nothing;
