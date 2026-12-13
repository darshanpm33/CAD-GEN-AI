-- CADGEN AI — Initial PostgreSQL Schema, Row Level Security & Private Storage Policies
-- Follows Supabase Postgres Best Practices:
--   - All user-owned tables enforce RLS with `TO authenticated` and `(select auth.uid())`
--   - UPDATE policies include both USING and WITH CHECK
--   - Child inserts validate ownership of parent `projects.id`
--   - Private storage bucket enforces `<user_id>/...` path isolation

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Helper trigger for updated_at timestamps
-- ---------------------------------------------------------------------------
create or replace function public.cadgen_set_updated_at()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- 2. Profiles (1-to-1 with auth.users)
-- ---------------------------------------------------------------------------
create table if not exists public.profiles (
    id uuid primary key references auth.users(id) on delete cascade,
    full_name text not null default '',
    email text not null,
    avatar_url text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

drop trigger if exists trg_profiles_updated_at on public.profiles;
create trigger trg_profiles_updated_at
before update on public.profiles
for each row execute function public.cadgen_set_updated_at();

alter table public.profiles enable row level security;
revoke all on public.profiles from anon;
grant select, insert, update on public.profiles to authenticated;

drop policy if exists "profiles_select_own" on public.profiles;
create policy "profiles_select_own"
on public.profiles for select
to authenticated
using ((select auth.uid()) = id);

drop policy if exists "profiles_insert_own" on public.profiles;
create policy "profiles_insert_own"
on public.profiles for insert
to authenticated
with check ((select auth.uid()) = id);

drop policy if exists "profiles_update_own" on public.profiles;
create policy "profiles_update_own"
on public.profiles for update
to authenticated
using ((select auth.uid()) = id)
with check ((select auth.uid()) = id);

-- Automatic profile provisioning on new auth.users signup
-- Note: runs in auth signup trigger only; execution revoked from public/anon/authenticated.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.profiles (id, full_name, email)
    values (
        new.id,
        coalesce(nullif(trim(new.raw_user_meta_data ->> 'full_name'), ''), split_part(coalesce(new.email, ''), '@', 1)),
        coalesce(new.email, '')
    )
    on conflict (id) do update
    set email = excluded.email;
    return new;
end;
$$;

revoke all on function public.handle_new_user() from public, anon, authenticated;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
after insert on auth.users
for each row execute function public.handle_new_user();

-- ---------------------------------------------------------------------------
-- 3. Projects (user-owned CAD projects)
-- ---------------------------------------------------------------------------
create table if not exists public.projects (
    id uuid primary key default gen_random_uuid(),
    legacy_project_id text unique,
    user_id uuid not null references auth.users(id) on delete cascade,
    project_name text not null check (length(trim(project_name)) > 0),
    part_type text not null,
    description text not null default '',
    parameters jsonb not null default '{}'::jsonb,
    material text not null default 'Mild Steel (AISI 1018)',
    volume double precision not null default 0 check (volume >= 0),
    mass double precision not null default 0 check (mass >= 0),
    bounding_box jsonb not null default '{}'::jsonb,
    current_revision integer not null default 1 check (current_revision >= 1),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_projects_user_updated on public.projects (user_id, updated_at desc);
create index if not exists idx_projects_user_part_type on public.projects (user_id, part_type);

drop trigger if exists trg_projects_updated_at on public.projects;
create trigger trg_projects_updated_at
before update on public.projects
for each row execute function public.cadgen_set_updated_at();

alter table public.projects enable row level security;
revoke all on public.projects from anon;
grant select, insert, update, delete on public.projects to authenticated;

drop policy if exists "projects_select_own" on public.projects;
create policy "projects_select_own"
on public.projects for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "projects_insert_own" on public.projects;
create policy "projects_insert_own"
on public.projects for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "projects_update_own" on public.projects;
create policy "projects_update_own"
on public.projects for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "projects_delete_own" on public.projects;
create policy "projects_delete_own"
on public.projects for delete
to authenticated
using ((select auth.uid()) = user_id);

-- ---------------------------------------------------------------------------
-- 4. Project Revisions (immutable revision snapshots per project)
-- ---------------------------------------------------------------------------
create table if not exists public.project_revisions (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.projects(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    revision_number integer not null check (revision_number >= 1),
    parameters jsonb not null default '{}'::jsonb,
    volume double precision not null default 0 check (volume >= 0),
    surface_area double precision not null default 0 check (surface_area >= 0),
    bounding_box jsonb not null default '{}'::jsonb,
    feature_summary jsonb not null default '[]'::jsonb,
    rule_report jsonb,
    change_description text not null default '',
    confirmed boolean not null default true,
    created_at timestamptz not null default now(),
    unique (project_id, revision_number)
);

create index if not exists idx_project_revisions_project_rev on public.project_revisions (project_id, revision_number asc);
create index if not exists idx_project_revisions_user_created on public.project_revisions (user_id, created_at desc);

alter table public.project_revisions enable row level security;
revoke all on public.project_revisions from anon;
grant select, insert, update, delete on public.project_revisions to authenticated;

drop policy if exists "revisions_select_own" on public.project_revisions;
create policy "revisions_select_own"
on public.project_revisions for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "revisions_insert_own" on public.project_revisions;
create policy "revisions_insert_own"
on public.project_revisions for insert
to authenticated
with check (
    (select auth.uid()) = user_id
    and exists (
        select 1 from public.projects p
        where p.id = project_id and p.user_id = (select auth.uid())
    )
);

drop policy if exists "revisions_update_own" on public.project_revisions;
create policy "revisions_update_own"
on public.project_revisions for update
to authenticated
using ((select auth.uid()) = user_id)
with check (
    (select auth.uid()) = user_id
    and exists (
        select 1 from public.projects p
        where p.id = project_id and p.user_id = (select auth.uid())
    )
);

drop policy if exists "revisions_delete_own" on public.project_revisions;
create policy "revisions_delete_own"
on public.project_revisions for delete
to authenticated
using ((select auth.uid()) = user_id);

-- ---------------------------------------------------------------------------
-- 5. Generation History (AI/parser audit trail)
-- ---------------------------------------------------------------------------
create table if not exists public.generation_history (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    project_id uuid references public.projects(id) on delete set null,
    input_prompt text not null,
    extracted_parameters jsonb not null default '{}'::jsonb,
    parser_used text not null,
    generation_status text not null,
    validation_status text not null,
    created_at timestamptz not null default now()
);

create index if not exists idx_generation_history_user_created on public.generation_history (user_id, created_at desc);
create index if not exists idx_generation_history_project on public.generation_history (project_id);

alter table public.generation_history enable row level security;
revoke all on public.generation_history from anon;
grant select, insert, delete on public.generation_history to authenticated;

drop policy if exists "gen_history_select_own" on public.generation_history;
create policy "gen_history_select_own"
on public.generation_history for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "gen_history_insert_own" on public.generation_history;
create policy "gen_history_insert_own"
on public.generation_history for insert
to authenticated
with check (
    (select auth.uid()) = user_id
    and (
        project_id is null
        or exists (
            select 1 from public.projects p
            where p.id = project_id and p.user_id = (select auth.uid())
        )
    )
);

drop policy if exists "gen_history_delete_own" on public.generation_history;
create policy "gen_history_delete_own"
on public.generation_history for delete
to authenticated
using ((select auth.uid()) = user_id);

-- ---------------------------------------------------------------------------
-- 6. Export History (STEP/STL/DXF/PDF/PNG/ZIP metadata + private Storage path)
-- ---------------------------------------------------------------------------
create table if not exists public.export_history (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    project_id uuid not null references public.projects(id) on delete cascade,
    revision_id uuid references public.project_revisions(id) on delete set null,
    format text not null check (format in ('STEP', 'STL', 'DXF', 'PDF', 'PNG', 'ZIP')),
    file_path text not null,
    file_size bigint not null check (file_size >= 0),
    verification_status text not null,
    created_at timestamptz not null default now()
);

create index if not exists idx_export_history_user_created on public.export_history (user_id, created_at desc);
create index if not exists idx_export_history_project_rev on public.export_history (project_id, revision_id);

alter table public.export_history enable row level security;
revoke all on public.export_history from anon;
grant select, insert, delete on public.export_history to authenticated;

drop policy if exists "export_history_select_own" on public.export_history;
create policy "export_history_select_own"
on public.export_history for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "export_history_insert_own" on public.export_history;
create policy "export_history_insert_own"
on public.export_history for insert
to authenticated
with check (
    (select auth.uid()) = user_id
    and exists (
        select 1 from public.projects p
        where p.id = project_id and p.user_id = (select auth.uid())
    )
);

drop policy if exists "export_history_delete_own" on public.export_history;
create policy "export_history_delete_own"
on public.export_history for delete
to authenticated
using ((select auth.uid()) = user_id);

-- ---------------------------------------------------------------------------
-- 7. Private Storage Bucket for Engineering Artifacts (`cadgen-artifacts`)
--    Path convention: `<user_uuid>/<project_id>/rev<NN>/<filename>`
--    Upsert requires SELECT + INSERT + UPDATE.
-- ---------------------------------------------------------------------------
insert into storage.buckets (id, name, public, file_size_limit)
values ('cadgen-artifacts', 'cadgen-artifacts', false, 52428800)
on conflict (id) do update
set public = false, file_size_limit = 52428800;

drop policy if exists "cadgen_storage_select_own" on storage.objects;
create policy "cadgen_storage_select_own"
on storage.objects for select
to authenticated
using (
    bucket_id = 'cadgen-artifacts'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists "cadgen_storage_insert_own" on storage.objects;
create policy "cadgen_storage_insert_own"
on storage.objects for insert
to authenticated
with check (
    bucket_id = 'cadgen-artifacts'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists "cadgen_storage_update_own" on storage.objects;
create policy "cadgen_storage_update_own"
on storage.objects for update
to authenticated
using (
    bucket_id = 'cadgen-artifacts'
    and (storage.foldername(name))[1] = (select auth.uid())::text
)
with check (
    bucket_id = 'cadgen-artifacts'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists "cadgen_storage_delete_own" on storage.objects;
create policy "cadgen_storage_delete_own"
on storage.objects for delete
to authenticated
using (
    bucket_id = 'cadgen-artifacts'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);
