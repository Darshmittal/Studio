-- Tenant-isolated render orchestration privileges.
-- Apply only to the staging Supabase project for this PR.
begin;

grant select, insert, update on public.render_jobs to service_role;
grant update on public.reel_projects to service_role;
grant select on public.brand_profiles, public.tenants to service_role;
grant select, insert on public.media_assets to service_role;

commit;
