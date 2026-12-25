-- Privileges required by the server-side tenant media API.
-- Storage bucket reel-media must remain PRIVATE. The API never accepts client
-- supplied object paths; it derives paths from the authenticated tenant/project.

begin;

grant select, insert on public.media_assets to service_role;

commit;
