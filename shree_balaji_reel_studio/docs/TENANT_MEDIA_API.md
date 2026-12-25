# Tenant-scoped media API

These endpoints are available only to authenticated tenant members. Send the
Supabase access token as a Bearer token and the selected workspace UUID in
`X-Tenant-ID`. Never send the service-role key to a client.

## Storage layout

Objects are written to server-generated paths:

`{tenant_id}/projects/{project_id}/{asset_id}/{safe_filename}`

The `reel-media` bucket must remain private. The API verifies active tenant
membership and verifies that the project belongs to that tenant before upload.
Media metadata is stored in `public.media_assets` with both tenant and project
IDs. Listing and signed-URL lookup always filter by the authenticated tenant.

Signed URLs expire after 5 minutes. Do not persist or log them.

## Apply staging migration

Run `supabase/migrations/202612240002_tenant_media_api.sql` in the staging
Supabase SQL Editor before testing.

## Endpoints

### Upload

```bash
curl -i -X POST "https://STAGING_HOST/api/projects/PROJECT_ID/media" \
  -H "Authorization: Bearer USER_ACCESS_TOKEN" \
  -H "X-Tenant-ID: TENANT_ID" \
  -F "file=@/path/to/product-photo.jpg"
```

Expected: `201 Created` and an asset ID.

Allowed types: JPEG, PNG, WEBP, MP4, MOV, M4V. Maximum 50 MiB per file.

### List assets for a project

```bash
curl -i "https://STAGING_HOST/api/projects/PROJECT_ID/media" \
  -H "Authorization: Bearer USER_ACCESS_TOKEN" \
  -H "X-Tenant-ID: TENANT_ID"
```

### Create a short-lived download URL

```bash
curl -i "https://STAGING_HOST/api/media/ASSET_ID/signed-url" \
  -H "Authorization: Bearer USER_ACCESS_TOKEN" \
  -H "X-Tenant-ID: TENANT_ID"
```

## Isolation test matrix

1. Tenant A member uploads to a Tenant A project: 201.
2. Tenant A member lists Tenant A project assets: 200.
3. Tenant A member requests a Tenant A asset signed URL: 200.
4. Tenant A member attempts to upload to a Tenant B project: 404.
5. Tenant A member attempts to list a Tenant B project: 404.
6. Tenant A member requests a Tenant B asset signed URL: 404.
7. Viewer attempts upload: 403.
8. Missing/invalid Bearer token: 401.

The server uses the service-role key for Storage and database operations, so
membership checks and tenant filters in these routes are mandatory. The
legacy browser routes still use the old shared-password/global `jobs/{job_id}`
workflow and are not tenant-isolated; do not expose those routes as the SaaS
tenant workflow until they are replaced.
