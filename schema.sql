-- =============================================================================
-- openGate: Supabase schema, RLS policies and RPC functions
-- Run once in the Supabase SQL editor (or with psql). Safe to re-run.
--
-- The gateway connects with the service-role key, which bypasses RLS.
-- RLS policies below are for the future dashboard (anon/authenticated keys):
-- users can read their own data but can never change credits or forge logs.
-- =============================================================================

create extension if not exists pgcrypto with schema extensions;

-- -----------------------------------------------------------------------------
-- Tables
-- -----------------------------------------------------------------------------
create table if not exists public.profiles (
    id          uuid primary key references auth.users (id) on delete cascade,
    email       text,
    credits     integer not null default 100,
    plan_tier   text not null default 'free',
    created_at  timestamptz not null default now(),
    constraint profiles_credits_non_negative check (credits >= 0),
    constraint profiles_plan_tier_valid check (plan_tier in ('free', 'starter', 'pro', 'business', 'enterprise'))
);

create table if not exists public.api_keys (
    id          uuid primary key default gen_random_uuid(),
    user_id     uuid not null references public.profiles (id) on delete cascade,
    key_hash    text not null unique,
    key_prefix  text not null,
    is_active   boolean not null default true,
    created_at  timestamptz not null default now(),
    constraint api_keys_hash_is_sha256 check (key_hash ~ '^[0-9a-f]{64}$')
);
create index if not exists api_keys_user_id_idx on public.api_keys (user_id);

create table if not exists public.user_skills (
    user_id     uuid not null references public.profiles (id) on delete cascade,
    skill_slug  text not null,
    is_enabled  boolean not null default true,
    primary key (user_id, skill_slug)
);

create table if not exists public.oauth_connections (
    id               uuid primary key default gen_random_uuid(),
    user_id          uuid not null references public.profiles (id) on delete cascade,
    provider         text not null,
    encrypted_token  text not null,
    updated_at       timestamptz not null default now(),
    constraint oauth_connections_user_provider_key unique (user_id, provider)
);

create table if not exists public.execution_logs (
    id            uuid primary key default gen_random_uuid(),
    user_id       uuid not null references public.profiles (id) on delete cascade,
    skill_slug    text not null,
    credits_used  integer not null default 0,
    status        text not null,
    created_at    timestamptz not null default now(),
    constraint execution_logs_credits_non_negative check (credits_used >= 0)
);
create index if not exists execution_logs_user_created_idx on public.execution_logs (user_id, created_at desc);

-- -----------------------------------------------------------------------------
-- Triggers
-- -----------------------------------------------------------------------------

-- Create a profile automatically when someone signs up through Supabase Auth.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.profiles (id, email)
    values (new.id, new.email)
    on conflict (id) do nothing;
    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_user();

-- Backfill profiles for users that existed before this schema was applied.
insert into public.profiles (id, email)
select u.id, u.email from auth.users u
on conflict (id) do nothing;

create or replace function public.touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at := now();
    return new;
end;
$$;

drop trigger if exists oauth_connections_touch_updated_at on public.oauth_connections;
create trigger oauth_connections_touch_updated_at
    before update on public.oauth_connections
    for each row execute function public.touch_updated_at();

-- -----------------------------------------------------------------------------
-- RPC: atomic credit deduction
-- A single conditional UPDATE takes a row lock, so concurrent calls for the
-- same user are serialised and the balance can never go below zero.
-- -----------------------------------------------------------------------------
create or replace function public.deduct_user_credits(p_user_id uuid, p_amount integer, p_skill text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_remaining integer;
begin
    if p_amount is null or p_amount < 0 then
        raise exception 'p_amount must be >= 0' using errcode = '22023';
    end if;

    update public.profiles
       set credits = credits - p_amount
     where id = p_user_id
       and credits >= p_amount
    returning credits into v_remaining;

    if not found then
        select credits into v_remaining from public.profiles where id = p_user_id;
        insert into public.execution_logs (user_id, skill_slug, credits_used, status)
        select p_user_id, p_skill, 0, 'insufficient_credits'
         where v_remaining is not null;
        return jsonb_build_object('success', false, 'remaining', coalesce(v_remaining, 0));
    end if;

    insert into public.execution_logs (user_id, skill_slug, credits_used, status)
    values (p_user_id, p_skill, p_amount, 'success');

    return jsonb_build_object('success', true, 'remaining', v_remaining);
end;
$$;

-- -----------------------------------------------------------------------------
-- RPC: create an API key. Returns the plaintext key ONCE; only its SHA-256
-- hash is stored. Signed-in users create keys for themselves; the service role
-- (SQL editor, backend) passes the user id explicitly.
-- -----------------------------------------------------------------------------
create or replace function public.create_api_key(p_user_id uuid default null)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_user uuid := coalesce(auth.uid(), p_user_id);
    v_key  text;
begin
    if v_user is null then
        raise exception 'user id required' using errcode = '22023';
    end if;
    if not exists (select 1 from public.profiles where id = v_user) then
        raise exception 'profile % not found', v_user using errcode = 'P0002';
    end if;

    v_key := 'sk_live_' || encode(extensions.gen_random_bytes(24), 'hex');

    insert into public.api_keys (user_id, key_hash, key_prefix)
    values (v_user, encode(extensions.digest(v_key, 'sha256'), 'hex'), left(v_key, 12));

    return v_key;
end;
$$;

-- Function privileges: credits can only be changed by the backend.
revoke all on function public.deduct_user_credits(uuid, integer, text) from public, anon, authenticated;
grant execute on function public.deduct_user_credits(uuid, integer, text) to service_role;

revoke all on function public.create_api_key(uuid) from public, anon;
grant execute on function public.create_api_key(uuid) to authenticated, service_role;

revoke all on function public.handle_new_user() from public, anon, authenticated;

-- Table privileges. Newer Supabase projects no longer grant table access to the
-- API roles by default, so grant it explicitly (RLS below still applies to
-- authenticated; service_role bypasses RLS).
grant select, insert, update, delete on
    public.profiles, public.api_keys, public.user_skills,
    public.oauth_connections, public.execution_logs
to service_role;
grant usage, select on all sequences in schema public to service_role;

grant select on public.profiles, public.api_keys, public.user_skills, public.execution_logs to authenticated;
grant insert, update, delete on public.user_skills to authenticated;
grant delete on public.api_keys, public.oauth_connections to authenticated;

-- -----------------------------------------------------------------------------
-- Row Level Security
-- -----------------------------------------------------------------------------
alter table public.profiles          enable row level security;
alter table public.api_keys          enable row level security;
alter table public.user_skills       enable row level security;
alter table public.oauth_connections enable row level security;
alter table public.execution_logs    enable row level security;

-- profiles: read own row only (credits/plan are changed by the backend).
drop policy if exists "profiles_select_own" on public.profiles;
create policy "profiles_select_own" on public.profiles
    for select to authenticated
    using ((select auth.uid()) = id);

-- api_keys: read and revoke/delete own keys; creation goes through create_api_key().
drop policy if exists "api_keys_select_own" on public.api_keys;
create policy "api_keys_select_own" on public.api_keys
    for select to authenticated
    using ((select auth.uid()) = user_id);

drop policy if exists "api_keys_update_own" on public.api_keys;
create policy "api_keys_update_own" on public.api_keys
    for update to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

drop policy if exists "api_keys_delete_own" on public.api_keys;
create policy "api_keys_delete_own" on public.api_keys
    for delete to authenticated
    using ((select auth.uid()) = user_id);

-- Users may only flip is_active on their keys, never rewrite hashes.
revoke update on public.api_keys from authenticated;
grant update (is_active) on public.api_keys to authenticated;

-- user_skills: users manage which skills are enabled on their account.
drop policy if exists "user_skills_select_own" on public.user_skills;
create policy "user_skills_select_own" on public.user_skills
    for select to authenticated
    using ((select auth.uid()) = user_id);

drop policy if exists "user_skills_insert_own" on public.user_skills;
create policy "user_skills_insert_own" on public.user_skills
    for insert to authenticated
    with check ((select auth.uid()) = user_id);

drop policy if exists "user_skills_update_own" on public.user_skills;
create policy "user_skills_update_own" on public.user_skills
    for update to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

drop policy if exists "user_skills_delete_own" on public.user_skills;
create policy "user_skills_delete_own" on public.user_skills
    for delete to authenticated
    using ((select auth.uid()) = user_id);

-- oauth_connections: users see which providers are connected and can disconnect.
-- Tokens are written by the backend (service role) after the OAuth callback.
drop policy if exists "oauth_connections_select_own" on public.oauth_connections;
create policy "oauth_connections_select_own" on public.oauth_connections
    for select to authenticated
    using ((select auth.uid()) = user_id);

drop policy if exists "oauth_connections_delete_own" on public.oauth_connections;
create policy "oauth_connections_delete_own" on public.oauth_connections
    for delete to authenticated
    using ((select auth.uid()) = user_id);

-- Never expose the encrypted token column to client roles.
revoke select on public.oauth_connections from anon, authenticated;
grant select (id, user_id, provider, updated_at) on public.oauth_connections to authenticated;

-- execution_logs: read-only usage history.
drop policy if exists "execution_logs_select_own" on public.execution_logs;
create policy "execution_logs_select_own" on public.execution_logs
    for select to authenticated
    using ((select auth.uid()) = user_id);
