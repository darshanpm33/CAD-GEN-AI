-- CADGEN AI — Conversational CAD Design Assistant Persistence (Optional Dedicated Table)
-- Enforces strict Supabase Row Level Security with `(select auth.uid()) = user_id`.

create table if not exists public.chat_conversations (
    id text primary key,
    user_id uuid not null references auth.users(id) on delete cascade,
    title text not null default 'New CAD Design',
    project_id uuid references public.projects(id) on delete set null,
    state_json jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_chat_conversations_user_updated
on public.chat_conversations (user_id, updated_at desc);

drop trigger if exists trg_chat_conversations_updated_at on public.chat_conversations;
create trigger trg_chat_conversations_updated_at
before update on public.chat_conversations
for each row execute function public.cadgen_set_updated_at();

alter table public.chat_conversations enable row level security;
revoke all on public.chat_conversations from anon;
grant select, insert, update, delete on public.chat_conversations to authenticated;

drop policy if exists "chat_select_own" on public.chat_conversations;
create policy "chat_select_own"
on public.chat_conversations for select
to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "chat_insert_own" on public.chat_conversations;
create policy "chat_insert_own"
on public.chat_conversations for insert
to authenticated
with check ((select auth.uid()) = user_id);

drop policy if exists "chat_update_own" on public.chat_conversations;
create policy "chat_update_own"
on public.chat_conversations for update
to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

drop policy if exists "chat_delete_own" on public.chat_conversations;
create policy "chat_delete_own"
on public.chat_conversations for delete
to authenticated
using ((select auth.uid()) = user_id);
