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

-- =============================================================================
-- Admin panel (dashboard /admin)
-- Make yourself an admin once, in the SQL editor:
--   update public.profiles set is_admin = true where email = 'you@example.com';
-- Users can read their own is_admin flag but can never change it (no UPDATE
-- grant on profiles for client roles).
-- =============================================================================
alter table public.profiles add column if not exists is_admin boolean not null default false;

create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select coalesce((select p.is_admin from public.profiles p where p.id = auth.uid()), false);
$$;
revoke all on function public.is_admin() from public, anon;
grant execute on function public.is_admin() to authenticated, service_role;

-- One row per /mcp request, written by the gateway (traffic charts).
create table if not exists public.request_logs (
    id           bigint generated always as identity primary key,
    created_at   timestamptz not null default now(),
    user_id      uuid references public.profiles (id) on delete set null,
    http_method  text not null default 'POST',
    rpc_method   text,               -- tools/list, tools/call, initialize, ...
    tool_name    text,
    skill_slug   text,
    http_status  integer not null,
    outcome      text not null,      -- ok | error | timeout | denied | auth_error
    duration_ms  integer not null default 0,
    error        text
);
create index if not exists request_logs_created_idx on public.request_logs (created_at desc);
create index if not exists request_logs_skill_created_idx on public.request_logs (skill_slug, created_at desc);

-- Admin edits to the skill catalog. Skills themselves are code (skills/<slug>/);
-- a row here overrides skill.yaml values that are not null, can switch a skill
-- off for everyone, or (is_planned) lists a skill that has no code yet.
create table if not exists public.skill_settings (
    slug         text primary key,
    is_enabled   boolean not null default true,
    is_planned   boolean not null default false,
    name         text,
    description  text,
    category     text,
    icon         text,
    credit_cost  integer,
    updated_at   timestamptz not null default now(),
    updated_by   uuid references public.profiles (id) on delete set null,
    constraint skill_settings_slug_valid check (slug ~ '^[a-z][a-z0-9_]{1,63}$'),
    constraint skill_settings_cost_valid check (credit_cost is null or credit_cost between 0 and 10000),
    constraint skill_settings_icon_valid check (icon is null or icon ~ '^[a-z0-9-]{1,40}$'),
    constraint skill_settings_name_len check (name is null or char_length(name) between 1 and 120),
    constraint skill_settings_category_len check (category is null or char_length(category) between 1 and 60)
);

drop trigger if exists skill_settings_touch_updated_at on public.skill_settings;
create trigger skill_settings_touch_updated_at
    before update on public.skill_settings
    for each row execute function public.touch_updated_at();

grant select, insert, update, delete on public.request_logs, public.skill_settings to service_role;
grant usage, select on all sequences in schema public to service_role;
grant select on public.request_logs to authenticated;
grant select, insert, update, delete on public.skill_settings to authenticated;

alter table public.request_logs   enable row level security;
alter table public.skill_settings enable row level security;

-- Admins read everything; everyone else is unaffected (policies are OR-ed).
drop policy if exists "profiles_select_admin" on public.profiles;
create policy "profiles_select_admin" on public.profiles
    for select to authenticated using ((select public.is_admin()));

drop policy if exists "execution_logs_select_admin" on public.execution_logs;
create policy "execution_logs_select_admin" on public.execution_logs
    for select to authenticated using ((select public.is_admin()));

drop policy if exists "request_logs_select_admin" on public.request_logs;
create policy "request_logs_select_admin" on public.request_logs
    for select to authenticated using ((select public.is_admin()));

drop policy if exists "skill_settings_admin_all" on public.skill_settings;
create policy "skill_settings_admin_all" on public.skill_settings
    for all to authenticated
    using ((select public.is_admin()))
    with check ((select public.is_admin()));

-- RPC: everything the admin overview needs, aggregated in one round trip.
create or replace function public.admin_stats(p_days integer default 14)
returns jsonb
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
    v_days  integer := least(greatest(coalesce(p_days, 14), 1), 90);
    v_since timestamptz := date_trunc('day', now()) - make_interval(days => v_days - 1);
    v_out   jsonb;
begin
    if not public.is_admin() then
        raise exception 'admins only' using errcode = '42501';
    end if;

    select jsonb_build_object(
        'days', v_days,
        'users_total',   (select count(*) from public.profiles),
        'users_new',     (select count(*) from public.profiles where created_at >= v_since),
        'users_active',  (select count(distinct user_id) from public.request_logs where created_at >= v_since and user_id is not null),
        'keys_active',   (select count(*) from public.api_keys where is_active),
        'requests',      (select count(*) from public.request_logs where created_at >= v_since),
        'requests_failed', (select count(*) from public.request_logs where created_at >= v_since and outcome <> 'ok'),
        'tool_calls',    (select count(*) from public.request_logs where created_at >= v_since and rpc_method = 'tools/call'),
        'credits_used',  (select coalesce(sum(credits_used), 0) from public.execution_logs where created_at >= v_since),
        'avg_ms',        (select coalesce(round(avg(duration_ms)), 0) from public.request_logs where created_at >= v_since),
        'daily', (
            select coalesce(jsonb_agg(jsonb_build_object(
                'day', to_char(d.day, 'YYYY-MM-DD'),
                'signups',  (select count(*) from public.profiles p where p.created_at >= d.day and p.created_at < d.day + interval '1 day'),
                'requests', (select count(*) from public.request_logs r where r.created_at >= d.day and r.created_at < d.day + interval '1 day'),
                'errors',   (select count(*) from public.request_logs r where r.created_at >= d.day and r.created_at < d.day + interval '1 day' and r.outcome <> 'ok')
            ) order by d.day), '[]'::jsonb)
            from generate_series(v_since, date_trunc('day', now()), interval '1 day') as d(day)
        ),
        'by_method', (
            select coalesce(jsonb_agg(jsonb_build_object('method', m.method, 'count', m.n) order by m.n desc), '[]'::jsonb)
            from (select coalesce(rpc_method, '(none)') as method, count(*) as n
                    from public.request_logs where created_at >= v_since group by 1) m
        ),
        'by_skill', (
            select coalesce(jsonb_agg(jsonb_build_object(
                'skill', s.skill_slug, 'calls', s.calls, 'errors', s.errors, 'avg_ms', s.avg_ms,
                'credits', coalesce((select sum(e.credits_used) from public.execution_logs e
                                      where e.skill_slug = s.skill_slug and e.created_at >= v_since), 0)
            ) order by s.calls desc), '[]'::jsonb)
            from (select skill_slug, count(*) as calls, count(*) filter (where outcome <> 'ok') as errors,
                         round(avg(duration_ms)) as avg_ms
                    from public.request_logs
                   where created_at >= v_since and skill_slug is not null
                   group by skill_slug) s
        ),
        'recent_errors', (
            select coalesce(jsonb_agg(x order by x.created_at desc), '[]'::jsonb)
            from (select r.created_at, r.rpc_method, r.tool_name, r.skill_slug, r.http_status, r.outcome, r.error, p.email
                    from public.request_logs r left join public.profiles p on p.id = r.user_id
                   where r.outcome <> 'ok'
                   order by r.created_at desc limit 25) x
        )
    ) into v_out;
    return v_out;
end;
$$;

-- RPC: users with key and activity counts.
create or replace function public.admin_users(p_limit integer default 200)
returns jsonb
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
    if not public.is_admin() then
        raise exception 'admins only' using errcode = '42501';
    end if;
    return (
        select coalesce(jsonb_agg(u order by u.created_at desc), '[]'::jsonb)
        from (
            select p.id, p.email, p.credits, p.plan_tier, p.is_admin, p.created_at,
                   (select count(*) from public.api_keys k where k.user_id = p.id and k.is_active) as active_keys,
                   (select count(*) from public.user_skills s where s.user_id = p.id and s.is_enabled) as skills_on,
                   (select count(*) from public.request_logs r where r.user_id = p.id and r.created_at >= now() - interval '30 days') as requests_30d,
                   (select max(r.created_at) from public.request_logs r where r.user_id = p.id) as last_seen
              from public.profiles p
             order by p.created_at desc
             limit least(greatest(coalesce(p_limit, 200), 1), 1000)
        ) u
    );
end;
$$;

-- RPC: give (or take back) credits, e.g. for testers. Never below zero.
create or replace function public.admin_adjust_credits(p_user_id uuid, p_amount integer)
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_credits integer;
begin
    if not public.is_admin() then
        raise exception 'admins only' using errcode = '42501';
    end if;
    if p_amount is null or abs(p_amount) > 1000000 then
        raise exception 'invalid amount' using errcode = '22023';
    end if;
    update public.profiles set credits = greatest(credits + p_amount, 0)
     where id = p_user_id
    returning credits into v_credits;
    if not found then
        raise exception 'user not found' using errcode = 'P0002';
    end if;
    return v_credits;
end;
$$;

revoke all on function public.admin_stats(integer) from public, anon;
revoke all on function public.admin_users(integer) from public, anon;
revoke all on function public.admin_adjust_credits(uuid, integer) from public, anon;
grant execute on function public.admin_stats(integer) to authenticated;
grant execute on function public.admin_users(integer) to authenticated;
grant execute on function public.admin_adjust_credits(uuid, integer) to authenticated;

-- =============================================================================
-- Community skill hub (core/hub.py, docs/community-skills.md)
-- Creators publish skills from a GitHub repo; each one is a remote MCP server
-- the creator hosts. The gateway (service role) writes every row: it checks
-- repo ownership and lists the server's tools first. Admins approve through
-- the gateway's /admin/hub endpoints. Users enable approved ones in
-- user_skills like any other skill; credits are charged with the same
-- deduct_user_credits RPC, so execution_logs.skill_slug = the community slug.
-- =============================================================================
create table if not exists public.community_skills (
    slug              text primary key,
    owner_id          uuid not null references public.profiles (id) on delete cascade,
    owner_login       text,
    name              text not null,
    category          text not null,
    description       text not null,
    icon              text not null default 'puzzle',
    credit_cost       integer not null default 1,
    timeout_seconds   numeric not null default 30,
    endpoint_url      text not null,
    repo_full_name    text not null,
    repo_url          text,
    commit_sha        text,
    tools             jsonb not null default '[]'::jsonb,
    status            text not null default 'pending',
    review_note       text,
    secret_encrypted  text not null,
    created_at        timestamptz not null default now(),
    updated_at        timestamptz not null default now(),
    reviewed_at       timestamptz,
    reviewed_by       uuid references public.profiles (id) on delete set null,
    constraint community_skills_slug_valid check (slug ~ '^[a-z][a-z0-9_]{1,63}$'),
    constraint community_skills_status_valid check (status in ('pending', 'approved', 'rejected', 'disabled')),
    constraint community_skills_cost_valid check (credit_cost between 0 and 1000),
    constraint community_skills_timeout_valid check (timeout_seconds > 0 and timeout_seconds <= 120),
    constraint community_skills_endpoint_valid check (endpoint_url ~ '^https?://')
);
create index if not exists community_skills_owner_idx on public.community_skills (owner_id);
create index if not exists community_skills_status_idx on public.community_skills (status);

drop trigger if exists community_skills_touch_updated_at on public.community_skills;
create trigger community_skills_touch_updated_at
    before update on public.community_skills
    for each row execute function public.touch_updated_at();

grant select, insert, update, delete on public.community_skills to service_role;
alter table public.community_skills enable row level security;

-- Signed-in users can read approved skills, their own, and (admins) all of
-- them, but never the encrypted secret column. Only the gateway writes.
revoke all on public.community_skills from anon, authenticated;
grant select (slug, owner_id, owner_login, name, category, description, icon, credit_cost,
              timeout_seconds, endpoint_url, repo_full_name, repo_url, commit_sha, tools,
              status, review_note, created_at, updated_at, reviewed_at)
    on public.community_skills to authenticated;

drop policy if exists "community_skills_select" on public.community_skills;
create policy "community_skills_select" on public.community_skills
    for select to authenticated
    using (status = 'approved' or owner_id = (select auth.uid()) or (select public.is_admin()));

-- =============================================================================
-- Credit purchases (core/billing.py)
-- The gateway creates a Razorpay order per purchase and records it here. Once
-- the payment is verified (browser callback or webhook), complete_credit_purchase
-- marks the row paid and adds the credits in one transaction. The status check
-- in its UPDATE makes it idempotent: a second call for the same order adds nothing.
-- =============================================================================
create table if not exists public.credit_purchases (
    id            uuid primary key default gen_random_uuid(),
    user_id       uuid not null references public.profiles (id) on delete cascade,
    order_id      text not null unique,
    payment_id    text unique,
    pack          text not null,
    credits       integer not null,
    amount_paise  integer not null,
    currency      text not null default 'INR',
    status        text not null default 'created',
    created_at    timestamptz not null default now(),
    paid_at       timestamptz,
    constraint credit_purchases_credits_positive check (credits > 0),
    constraint credit_purchases_amount_positive check (amount_paise > 0),
    constraint credit_purchases_status_valid check (status in ('created', 'paid'))
);
create index if not exists credit_purchases_user_created_idx on public.credit_purchases (user_id, created_at desc);

create or replace function public.complete_credit_purchase(p_order_id text, p_payment_id text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_user    uuid;
    v_credits integer;
    v_balance integer;
begin
    update public.credit_purchases
       set status = 'paid', payment_id = p_payment_id, paid_at = now()
     where order_id = p_order_id
       and status = 'created'
    returning user_id, credits into v_user, v_credits;

    if not found then
        return jsonb_build_object('applied', false);
    end if;

    update public.profiles
       set credits = credits + v_credits
     where id = v_user
    returning credits into v_balance;

    return jsonb_build_object('applied', true, 'credits', v_credits, 'balance', v_balance);
end;
$$;

revoke all on function public.complete_credit_purchase(text, text) from public, anon, authenticated;
grant execute on function public.complete_credit_purchase(text, text) to service_role;

grant select, insert, update, delete on public.credit_purchases to service_role;
revoke all on public.credit_purchases from anon, authenticated;
grant select on public.credit_purchases to authenticated;
alter table public.credit_purchases enable row level security;

drop policy if exists "credit_purchases_select_own" on public.credit_purchases;
create policy "credit_purchases_select_own" on public.credit_purchases
    for select to authenticated
    using (user_id = (select auth.uid()) or (select public.is_admin()));
