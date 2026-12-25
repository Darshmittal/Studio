# Tenant project API (staging)

These endpoints are additive. The legacy browser UI and its shared-password routes are unchanged.

## Authentication contract

Every request requires:
- `Authorization: Bearer <Supabase user access token>`
- `X-Tenant-ID: <tenant UUID>`
- `Content-Type: application/json` for project creation

Use the user's Supabase access token, never the service-role key. The server verifies the JWT and checks an active membership before querying project data.

## List projects

```bash
curl -i 'https://YOUR-STAGING-HOST/api/projects' \
  -H 'Authorization: Bearer USER_ACCESS_TOKEN' \
  -H 'X-Tenant-ID: TENANT_A_UUID'
```

Returns at most 100 projects, newest first. The database query always includes the verified tenant ID.

## Create a draft project

```bash
curl -i -X POST 'https://YOUR-STAGING-HOST/api/projects' \
  -H 'Authorization: Bearer USER_ACCESS_TOKEN' \
  -H 'X-Tenant-ID: TENANT_A_UUID' \
  -H 'Content-Type: application/json' \
  -d '{
    "title": "New summer collection",
    "description": "Fresh styles now available",
    "language": "hi",
    "template_key": "clothing-classic",
    "contact_details": {
      "whatsapp": "+91XXXXXXXXXX"
    }
  }'
```

A successful create returns HTTP 201 and a project in `draft` status. The server supplies `tenant_id` and `created_by`; callers cannot override either or set workflow status.

## Expected authorization behavior

| Scenario | Expected result |
|---|---:|
| Active member lists own tenant projects | 200 |
| Active editor creates a project | 201 |
| Viewer attempts project creation | 403 `insufficient_role` |
| Missing/invalid/expired access token | 401 |
| User requests a tenant where they have no active membership | 403 |
| Database/service unavailable | 503 |

## Staging isolation test

Use the two staging test users and tenant IDs already created:
1. User A + Tenant A: list and create; expect 200 and 201.
2. User A + Tenant B: expect 403.
3. User B + Tenant B: list and create; expect 200 and 201.
4. User B + Tenant A: expect 403.
5. Send no Authorization header: expect 401.
6. Change User A's role to viewer in staging, then POST: expect 403. Restore the role after the test.

Do not paste access tokens into chat, GitHub issues, or logs. Run tests against the staging Render service only.

## Current limitations

This is the project metadata API only. It does not yet upload media, enqueue rendering, approve, preview, or download tenant assets. Those routes remain legacy shared-password endpoints and must not be exposed as a SaaS workflow. The server uses the service-role client, so every future endpoint must explicitly verify membership and scope every query by tenant ID.
