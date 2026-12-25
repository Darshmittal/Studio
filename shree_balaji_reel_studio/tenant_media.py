"""Tenant-scoped media APIs for Reel Studio.

All Storage operations use server credentials only after resolving the caller's
Supabase JWT and active tenant membership. Clients never supply a Storage path.
"""
import uuid
from pathlib import PurePosixPath

from flask import Blueprint, current_app, jsonify, request
from werkzeug.utils import secure_filename

from tenant_auth import (
    AuthenticationRequired,
    TenantAccessDenied,
    resolve_tenant_context,
)

MAX_MEDIA_BYTES = 50 * 1024 * 1024
SIGNED_URL_TTL_SECONDS = 300
ALLOWED_MEDIA = {
    ".jpg": ("image/jpeg", "source_image"),
    ".jpeg": ("image/jpeg", "source_image"),
    ".png": ("image/png", "source_image"),
    ".webp": ("image/webp", "source_image"),
    ".mp4": ("video/mp4", "source_video"),
    ".mov": ("video/quicktime", "source_video"),
    ".m4v": ("video/x-m4v", "source_video"),
}


def register_tenant_media_routes(app, supabase, bucket):
    bp = Blueprint("tenant_media", __name__)

    def tenant_context():
        try:
            context = resolve_tenant_context(
                supabase,
                request.headers.get("Authorization"),
                request.headers.get("X-Tenant-ID"),
            )
            return context, None
        except AuthenticationRequired:
            return None, (jsonify({"error": "authentication_required"}), 401)
        except TenantAccessDenied:
            return None, (jsonify({"error": "tenant_access_denied"}), 403)
        except Exception:
            current_app.logger.exception("Tenant media authorization failed")
            return None, (jsonify({"error": "identity_service_unavailable"}), 503)

    def project_belongs_to_tenant(project_id, tenant_id):
        rows = (
            supabase.table("reel_projects")
            .select("id")
            .eq("id", project_id)
            .eq("tenant_id", tenant_id)
            .limit(1)
            .execute()
            .data
        )
        return bool(rows)

    @bp.route("/api/projects/<project_id>/media", methods=["POST"])
    def upload_project_media(project_id):
        context, error = tenant_context()
        if error:
            return error
        if context.role not in {"owner", "admin", "editor"}:
            return jsonify({"error": "insufficient_role"}), 403

        try:
            project_id = str(uuid.UUID(project_id))
        except (ValueError, TypeError, AttributeError):
            return jsonify({"error": "invalid_project_id"}), 400

        if "file" not in request.files:
            return jsonify({"error": "file_required"}), 400
        uploaded_file = request.files["file"]
        if not uploaded_file or not uploaded_file.filename:
            return jsonify({"error": "file_required"}), 400

        safe_name = secure_filename(uploaded_file.filename)
        extension = PurePosixPath(safe_name).suffix.lower()
        media_spec = ALLOWED_MEDIA.get(extension)
        if not safe_name or not media_spec:
            return jsonify({"error": "unsupported_file_type"}), 400
        expected_content_type, asset_kind = media_spec
        supplied_content_type = (uploaded_file.mimetype or "").lower()
        if supplied_content_type != expected_content_type:
            return jsonify({"error": "content_type_mismatch"}), 400

        data = uploaded_file.stream.read(MAX_MEDIA_BYTES + 1)
        if not data:
            return jsonify({"error": "empty_file"}), 400
        if len(data) > MAX_MEDIA_BYTES:
            return jsonify({"error": "file_too_large", "max_bytes": MAX_MEDIA_BYTES}), 413

        try:
            if not project_belongs_to_tenant(project_id, context.tenant_id):
                return jsonify({"error": "project_not_found"}), 404

            asset_id = str(uuid.uuid4())
            storage_path = (
                f"{context.tenant_id}/projects/{project_id}/"
                f"{asset_id}/{safe_name}"
            )
            supabase.storage.from_(bucket).upload(
                storage_path,
                data,
                file_options={
                    "content-type": expected_content_type,
                    "upsert": "false",
                },
            )
            try:
                response = (
                    supabase.table("media_assets")
                    .insert({
                        "id": asset_id,
                        "tenant_id": context.tenant_id,
                        "project_id": project_id,
                        "uploaded_by": context.user_id,
                        "asset_kind": asset_kind,
                        "storage_bucket": bucket,
                        "storage_path": storage_path,
                        "original_filename": safe_name,
                        "content_type": expected_content_type,
                        "size_bytes": len(data),
                    })
                    .execute()
                )
                if not response.data:
                    raise RuntimeError("media asset metadata insert returned no row")
            except Exception:
                try:
                    supabase.storage.from_(bucket).remove([storage_path])
                except Exception:
                    current_app.logger.exception("Failed to clean up orphaned media upload")
                raise

            asset = response.data[0]
            return jsonify({
                "asset": {
                    "id": asset_id,
                    "tenant_id": context.tenant_id,
                    "project_id": project_id,
                    "asset_kind": asset_kind,
                    "content_type": expected_content_type,
                    "size_bytes": len(data),
                    "created_at": asset.get("created_at"),
                }
            }), 201
        except Exception:
            current_app.logger.exception("Tenant media upload failed")
            return jsonify({"error": "media_upload_failed"}), 503

    @bp.route("/api/projects/<project_id>/media", methods=["GET"])
    def list_project_media(project_id):
        context, error = tenant_context()
        if error:
            return error
        try:
            project_id = str(uuid.UUID(project_id))
        except (ValueError, TypeError, AttributeError):
            return jsonify({"error": "invalid_project_id"}), 400

        try:
            if not project_belongs_to_tenant(project_id, context.tenant_id):
                return jsonify({"error": "project_not_found"}), 404
            response = (
                supabase.table("media_assets")
                .select("id, project_id, asset_kind, original_filename, content_type, size_bytes, created_at")
                .eq("tenant_id", context.tenant_id)
                .eq("project_id", project_id)
                .order("created_at", desc=True)
                .limit(100)
                .execute()
            )
            return jsonify({"assets": response.data or []}), 200
        except Exception:
            current_app.logger.exception("Tenant media listing failed")
            return jsonify({"error": "media_service_unavailable"}), 503

    @bp.route("/api/media/<asset_id>/signed-url", methods=["GET"])
    def create_media_signed_url(asset_id):
        context, error = tenant_context()
        if error:
            return error
        try:
            asset_id = str(uuid.UUID(asset_id))
        except (ValueError, TypeError, AttributeError):
            return jsonify({"error": "invalid_asset_id"}), 400

        try:
            rows = (
                supabase.table("media_assets")
                .select("id, storage_bucket, storage_path")
                .eq("id", asset_id)
                .eq("tenant_id", context.tenant_id)
                .limit(1)
                .execute()
                .data
            )
            if not rows:
                return jsonify({"error": "media_not_found"}), 404
            asset = rows[0]
            if asset["storage_bucket"] != bucket:
                return jsonify({"error": "media_not_found"}), 404
            signed = supabase.storage.from_(bucket).create_signed_url(
                asset["storage_path"], SIGNED_URL_TTL_SECONDS
            )
            signed_url = signed.get("signedURL") or signed.get("signedUrl")
            if not signed_url:
                raise RuntimeError("Storage did not return a signed URL")
            return jsonify({
                "asset_id": asset_id,
                "signed_url": signed_url,
                "expires_in": SIGNED_URL_TTL_SECONDS,
            }), 200
        except Exception:
            current_app.logger.exception("Tenant media signed URL creation failed")
            return jsonify({"error": "media_service_unavailable"}), 503

    app.register_blueprint(bp)
