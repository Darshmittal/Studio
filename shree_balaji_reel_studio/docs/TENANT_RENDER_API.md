# Tenant Render API

## Scope

This slice adds authenticated, tenant-scoped rendering to the existing Flask renderer.
Rendering is synchronous in this first vertical slice; the API records a `render_jobs`
row so the worker can be moved behind Redis/Celery without changing the client contract.
Do not expose the legacy shared-password routes as the SaaS workflow.

## Endpoint contract

### POST /api/projects/{project_id}/render

Headers:
- `Authorization: Bearer <Supabase access token>`
- `X-Tenant-ID: <tenant UUID>`
- Optional `Idempotency-Key: <client-generated stable key>`

Owner, admin, and editor roles may start a render. The API verifies the project and
source media assets belong to the selected tenant, downloads only those assets from
the private Storage bucket, invokes the existing renderer, and writes the rendered
MP4 under:

`{tenant_id}/projects/{project_id}/renders/{render_job_id}/review.mp4`

The rendered file is registered as a `media_assets` row with kind `rendered_video`. Brand text and captions use the tenant's `brand_profiles.display_name`, falling back to the tenant name; the legacy Shree Balaji Traders label is never used for another tenant.
The project transitions to `rendering`, then `ready_for_review` on success or
`failed` on failure. Caption text is stored on the project.

### GET /api/render-jobs/{render_job_id}

Returns status and progress only when the job belongs to the selected tenant.
A job ID from another tenant returns 404.

## State model

`queued -> running -> succeeded | failed`

Project states used here: `draft/changes_requested -> rendering -> ready_for_review`
or `failed`.

## Staging validation

1. Editor creates a project and uploads at least one image/video using the media API.
2. Editor starts a render; expect 201 and a render-job ID.
3. Poll job status; expect `succeeded`, progress 100.
4. Confirm project status is `ready_for_review` and a rendered_video asset exists.
5. Confirm the generated video and caption use Tenant A's brand name, not the Shree Balaji Traders default.
6. Confirm Tenant B renders with Tenant B's own brand name.
7. Tenant B cannot start a render for Tenant A's project.
8. Tenant B cannot retrieve Tenant A's render-job status.
9. Viewer cannot start a render (403).
10. Missing/invalid token returns 401.
11. Repeat the same idempotency key; it must not create a second job.

## Operational note

This is deliberately synchronous to validate tenant data flow before adding a queue.
Do not treat it as the final scaling architecture. The next iteration should enqueue
jobs and run FFmpeg in a dedicated worker, with retries, timeouts, and dead-letter
handling. Keep the API contract and tenant-scoped Storage paths unchanged.
