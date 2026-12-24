-- Reel Studio SaaS: tenant foundation
-- Additive migration. Does not modify or delete legacy Storage objects under jobs/{job_id}/.
-- Apply only after reviewing the migration plan and taking a database backup.

begin;

create table if not exists public.tenants (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(trim(name)) between 2 and 120),
  slug text not null unique,
  business_category text not null default 'other',
  country_code char(2) not null default 'IN',
  timezone text not null default 'Asia/Kolkata',
  status text not null default 'active' check (status in ('active', 'suspended', 'deleted')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.tenant_members (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null default 'owner' check (role in ('owner', 'admin', 'editor', 'viewer')),
  status text not null default 'active' check (status in ('active', 'invited', 'disabled')),
  created_at timestamptz not null default now(),
  unique (tenant_id, user_id),
  unique (tenant_id, id)
);

create index if not exists idx_tenant_members_user
  on public.tenant_members(user_id, status);

create table if not exists public.brand_profiles (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null unique references public.tenants(id) on delete cascade,
  display_name text not null,
  logo_path text,
  primary_color text,
  secondary_color text,
  default_language text not null default 'hi',
  instagram_handle text,
  contact_details jsonb not null default '{}'::jsonb,
  brand_voice text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id)
);

create table if not exists public.products (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  name text not null,
  description text,
  category text,
  sku text,
  attributes jsonb not null default '{}'::jsonb,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id)
);

create index if not exists idx_products_tenant_created
  on public.products(tenant_id, created_at desc);

create table if not exists public.reel_projects (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  product_id uuid,
  created_by uuid references auth.users(id) on delete set null,
  title text,
  description text,
  contact_details jsonb not null default '{}'::jsonb,
  language text not null default 'hi',
  template_key text,
  status text not null default 'draft'
    check (status in ('draft', 'queued', 'rendering', 'ready_for_review', 'changes_requested', 'approved', 'failed', 'archived')),
  caption text,
  approved_at timestamptz,
  approved_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, product_id)
    references public.products(tenant_id, id) on delete restrict
);

create index if not exists idx_reel_projects_tenant_created
  on public.reel_projects(tenant_id, created_at desc);
create index if not exists idx_reel_projects_tenant_status
  on public.reel_projects(tenant_id, status);

create table if not exists public.media_assets (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  project_id uuid,
  uploaded_by uuid references auth.users(id) on delete set null,
  asset_kind text not null check (asset_kind in ('source_image', 'source_video', 'rendered_video', 'thumbnail', 'brand_logo', 'other')),
  storage_bucket text not null default 'reel-media',
  storage_path text not null unique,
  original_filename text,
  content_type text,
  size_bytes bigint check (size_bytes is null or size_bytes >= 0),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, project_id)
    references public.reel_projects(tenant_id, id) on delete cascade
);

create index if not exists idx_media_assets_project
  on public.media_assets(tenant_id, project_id);

create table if not exists public.render_jobs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  project_id uuid not null,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
  queue_name text not null default 'reel-render',
  idempotency_key text,
  attempt_count integer not null default 0 check (attempt_count >= 0),
  max_attempts integer not null default 3 check (max_attempts between 1 and 10),
  progress_percent smallint not null default 0 check (progress_percent between 0 and 100),
  error_code text,
  error_message text,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (tenant_id, project_id)
    references public.reel_projects(tenant_id, id) on delete cascade
);

create unique index if not exists idx_render_jobs_idempotency
  on public.render_jobs(tenant_id, idempotency_key)
  where idempotency_key is not null;
create index if not exists idx_render_jobs_queue
  on public.render_jobs(status, created_at)
  where status in ('queued', 'running');

create table if not exists public.approvals (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  project_id uuid not null,
  version integer not null default 1 check (version > 0),
  decision text not null check (decision in ('approved', 'changes_requested')),
  comment text,
  decided_by uuid references auth.users(id) on delete set null,
  decided_at timestamptz not null default now(),
  foreign key (tenant_id, project_id)
    references public.reel_projects(tenant_id, id) on delete cascade,
  unique (tenant_id, project_id, version)
);

create table if not exists public.usage_records (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  project_id uuid,
  usage_type text not null check (usage_type in ('reel_render', 'ai_generation', 'storage_bytes')),
  quantity numeric(14,2) not null check (quantity >= 0),
  unit text not null,
  billing_period date not null default date_trunc('month', now())::date,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, project_id)
    references public.reel_projects(tenant_id, id) on delete cascade
);

create index if not exists idx_usage_records_tenant_period
  on public.usage_records(tenant_id, billing_period, usage_type);

create table if not exists public.audit_logs (
  id bigint generated always as identity primary key,
  tenant_id uuid references public.tenants(id) on delete set null,
  actor_user_id uuid references auth.users(id) on delete set null,
  action text not null,
  resource_type text,
  resource_id text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_audit_logs_tenant_created
  on public.audit_logs(tenant_id, created_at desc);

-- Membership checks run with the function owner's privileges to avoid RLS recursion
-- when policies need to inspect tenant_members.
create or replace function public.is_tenant_member(p_tenant_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.tenant_members tm
    where tm.tenant_id = p_tenant_id
      and tm.user_id = auth.uid()
      and tm.status = 'active'
  );
$$;

create or replace function public.is_tenant_editor(p_tenant_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.tenant_members tm
    where tm.tenant_id = p_tenant_id
      and tm.user_id = auth.uid()
      and tm.status = 'active'
      and tm.role in ('owner', 'admin', 'editor')
  );
$$;

revoke all on function public.is_tenant_member(uuid) from public;
revoke all on function public.is_tenant_editor(uuid) from public;
grant execute on function public.is_tenant_member(uuid) to authenticated;
grant execute on function public.is_tenant_editor(uuid) to authenticated;

-- Secure tenant creation: the authenticated caller automatically becomes its owner.
create or replace function public.create_tenant(p_name text, p_business_category text default 'other')
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
  v_user_id uuid := auth.uid();
  v_tenant_id uuid;
  v_slug text;
begin
  if v_user_id is null then
    raise exception 'Authentication required';
  end if;

  if p_name is null or char_length(trim(p_name)) not between 2 and 120 then
    raise exception 'Business name must be between 2 and 120 characters';
  end if;

  v_slug := trim(both '-' from regexp_replace(lower(trim(p_name)), '[^a-z0-9]+', '-', 'g'));
  if v_slug = '' then
    v_slug := 'business';
  end if;
  v_slug := left(v_slug, 48) || '-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 8);

  insert into public.tenants(name, slug, business_category)
  values (trim(p_name), v_slug, coalesce(nullif(trim(p_business_category), ''), 'other'))
  returning id into v_tenant_id;

  insert into public.tenant_members(tenant_id, user_id, role, status)
  values (v_tenant_id, v_user_id, 'owner', 'active');

  return v_tenant_id;
end;
$$;

revoke all on function public.create_tenant(text, text) from public;
grant execute on function public.create_tenant(text, text) to authenticated;

-- RLS is enabled for all tenant-owned data. Membership is checked on every query.
alter table public.tenants enable row level security;
alter table public.tenant_members enable row level security;
alter table public.brand_profiles enable row level security;
alter table public.products enable row level security;
alter table public.reel_projects enable row level security;
alter table public.media_assets enable row level security;
alter table public.render_jobs enable row level security;
alter table public.approvals enable row level security;
alter table public.usage_records enable row level security;
alter table public.audit_logs enable row level security;

create policy tenants_select_member on public.tenants
  for select to authenticated using (public.is_tenant_member(id));
create policy tenants_update_admin on public.tenants
  for update to authenticated
  using (exists (select 1 from public.tenant_members tm where tm.tenant_id = tenants.id and tm.user_id = auth.uid() and tm.role in ('owner','admin') and tm.status = 'active'))
  with check (exists (select 1 from public.tenant_members tm where tm.tenant_id = tenants.id and tm.user_id = auth.uid() and tm.role in ('owner','admin') and tm.status = 'active'));

create policy tenant_members_select_member on public.tenant_members
  for select to authenticated using (public.is_tenant_member(tenant_id));

create policy brand_profiles_select_member on public.brand_profiles
  for select to authenticated using (public.is_tenant_member(tenant_id));
create policy brand_profiles_write_editor on public.brand_profiles
  for all to authenticated using (public.is_tenant_editor(tenant_id))
  with check (public.is_tenant_editor(tenant_id));

create policy products_select_member on public.products
  for select to authenticated using (public.is_tenant_member(tenant_id));
create policy products_write_editor on public.products
  for all to authenticated using (public.is_tenant_editor(tenant_id))
  with check (public.is_tenant_editor(tenant_id));

create policy reel_projects_select_member on public.reel_projects
  for select to authenticated using (public.is_tenant_member(tenant_id));
create policy reel_projects_write_editor on public.reel_projects
  for all to authenticated using (public.is_tenant_editor(tenant_id))
  with check (public.is_tenant_editor(tenant_id));

create policy media_assets_select_member on public.media_assets
  for select to authenticated using (public.is_tenant_member(tenant_id));
create policy media_assets_write_editor on public.media_assets
  for all to authenticated using (public.is_tenant_editor(tenant_id))
  with check (public.is_tenant_editor(tenant_id));

create policy render_jobs_select_member on public.render_jobs
  for select to authenticated using (public.is_tenant_member(tenant_id));
create policy approvals_select_member on public.approvals
  for select to authenticated using (public.is_tenant_member(tenant_id));
create policy approvals_insert_editor on public.approvals
  for insert to authenticated with check (public.is_tenant_editor(tenant_id));
create policy usage_records_select_member on public.usage_records
  for select to authenticated using (public.is_tenant_member(tenant_id));
create policy audit_logs_select_admin on public.audit_logs
  for select to authenticated using (
    exists (
      select 1 from public.tenant_members tm
      where tm.tenant_id = audit_logs.tenant_id
        and tm.user_id = auth.uid()
        and tm.role in ('owner','admin')
        and tm.status = 'active'
    )
  );


-- Explicit API privileges. RLS policies above still decide which rows/actions are allowed.
grant select, update on public.tenants to authenticated;
grant select on public.tenant_members to authenticated;
grant select, insert, update, delete on public.brand_profiles to authenticated;
grant select, insert, update, delete on public.products to authenticated;
grant select, insert, update, delete on public.reel_projects to authenticated;
grant select, insert, update, delete on public.media_assets to authenticated;
grant select on public.render_jobs to authenticated;
grant select, insert on public.approvals to authenticated;
grant select on public.usage_records to authenticated;
grant select on public.audit_logs to authenticated;

commit;
