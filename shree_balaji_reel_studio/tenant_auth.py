"""Request authentication and tenant-membership resolution for Reel Studio APIs.

The server-side Supabase client must use the service-role key. Never expose that
key to browsers. User identity is verified by Supabase Auth; tenant membership
is then checked explicitly before any tenant-scoped operation.
"""

from dataclasses import dataclass


class AuthenticationRequired(Exception):
    """Missing, invalid, or expired Supabase access token."""


class TenantAccessDenied(Exception):
    """The authenticated user cannot access the requested tenant."""


@dataclass(frozen=True)
class TenantContext:
    user_id: str
    tenant_id: str
    role: str


def resolve_tenant_context(supabase, authorization: str | None, tenant_id: str | None) -> TenantContext:
    """Validate a Supabase JWT and resolve an active membership for one tenant."""
    if not authorization or not authorization.startswith("Bearer "):
        raise AuthenticationRequired()

    token = authorization[7:].strip()
    if not token or not tenant_id:
        raise AuthenticationRequired()

    try:
        auth_response = supabase.auth.get_user(token)
        user = auth_response.user
    except Exception as exc:
        # Do not return provider details or token contents to the caller.
        raise AuthenticationRequired() from exc

    if user is None:
        raise AuthenticationRequired()

    memberships = (
        supabase.table("tenant_members")
        .select("tenant_id, role, status")
        .eq("tenant_id", tenant_id)
        .eq("user_id", str(user.id))
        .eq("status", "active")
        .limit(1)
        .execute()
        .data
    )
    if not memberships:
        raise TenantAccessDenied()

    tenants = (
        supabase.table("tenants")
        .select("id, status")
        .eq("id", tenant_id)
        .eq("status", "active")
        .limit(1)
        .execute()
        .data
    )
    if not tenants:
        raise TenantAccessDenied()

    membership = memberships[0]
    return TenantContext(
        user_id=str(user.id),
        tenant_id=str(membership["tenant_id"]),
        role=membership["role"],
    )
