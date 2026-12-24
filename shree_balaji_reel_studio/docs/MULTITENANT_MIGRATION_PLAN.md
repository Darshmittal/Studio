# Multi-tenant foundation — migration plan

## Status
Design and schema draft only. This migration has **not** been applied to Supabase and the live Render service has not been changed.

## Scope
The first SaaS foundation introduces:
- tenants and tenant memberships
- business brand profiles
- optional product catalogue
- tenant-owned Reel projects and media metadata
- rendering jobs and idempotency keys
- approval history
- usage records and audit logs
- PostgreSQL RLS policies and authenticated tenant-creation RPC

## Current MVP observations
The existing Flask app uses:
- one shared `APP_PASSWORD` for every user
- Flask session flag `authenticated`, with no authenticated Supabase user identity
- Supabase Storage objects under `jobs/{job_id}/...`
- `meta.json` and `approved.txt` as persistence for projects and approvals
- synchronous FFmpeg rendering inside `POST /create`
- hardcoded Shree Balaji Traders branding and caption text

Therefore, the new RLS policies do not secure the current Flask application by themselves. The current app uses a Supabase secret/service-role key, which bypasses RLS. Tenant authorization must be implemented in the backend before any second business is onboarded.

## Safe migration sequence
1. Back up the Supabase database and confirm Storage object retention.
2. Apply the schema in a non-production Supabase project first.
3. Review and test RLS with two distinct authenticated users and two tenants.
4. Add a tenant-aware application identity layer using Supabase Auth JWT verification.
5. Create a tenant for Shree Balaji Traders and a membership for its owner.
6. Migrate legacy jobs and media metadata in a controlled, repeatable script.
7. Verify generated videos, captions, approvals and downloads against the migrated records.
8. Switch the app to tenant-scoped queries and tenant-prefixed private Storage paths.
9. Only after isolation tests pass, enable sign-up and onboarding for external businesses.

## Legacy data mapping
- Existing shop: create one tenant named Shree Balaji Traders, category `clothing`, country `IN`, timezone `Asia/Kolkata`.
- Existing `jobs/{job_id}/meta.json`: create one `reel_projects` row per valid metadata record.
- Existing `jobs/{job_id}/{job_id}_REVIEW.mp4`: create a `media_assets` row for the rendered video.
- Existing `jobs/{job_id}/inputs/*`: create `media_assets` rows for each source file where the object still exists.
- Existing `approved.txt`: create an `approvals` row and set project status to `approved`.
- Preserve original Storage objects during migration. Do not rename or delete them until parity checks and backups are complete.

## Important implementation notes
- The migration is additive and does not copy or delete Storage objects.
- `create_tenant` creates the tenant and owner membership atomically.
- Membership and editor helper functions use SECURITY DEFINER with a fixed search_path; review ownership and grants in the target Supabase project.
- The initial policies intentionally do not let browser users directly create memberships, render jobs, usage records or audit records. These operations belong in authenticated backend code.
- A server-side service-role key bypasses RLS. Treat it as privileged infrastructure: validate the user's JWT, resolve their active tenant membership, and scope every read/write in application code.
- Storage bucket policies must separately enforce tenant prefixes. Database RLS does not secure Storage objects.
- For approvals, enforce owner/admin/editor rules in the API; the database policy is a baseline, not the complete workflow.
- The current app's shared password login is not compatible with multi-user SaaS. Do not onboard additional businesses until it is replaced.
- The current synchronous FFmpeg request should later become a queued background job. The `render_jobs` table prepares for that transition; it does not implement a queue worker.

## Validation checklist before production
- User A cannot select, update, approve, preview or download User B's tenant resources.
- A user with no active membership cannot access a tenant.
- Viewer cannot create or modify projects.
- Editor can create projects but cannot administer memberships.
- Tenant IDs cannot be spoofed by changing request parameters.
- Signed media URLs are short-lived and generated only after tenant authorization.
- Render worker validates tenant/project ownership before processing.
- Duplicate render requests with the same idempotency key do not create duplicate work.
- Failed migration or partial media migration can be safely retried.
