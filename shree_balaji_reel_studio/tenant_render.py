"""Tenant-scoped Reel rendering API.

The current renderer runs synchronously as a first vertical slice. The persisted
render_jobs contract is designed to move execution to a background worker later.
"""
import tempfile
import uuid
from pathlib import Path, PurePosixPath

from flask import Blueprint, current_app, jsonify, request
from tenant_auth import (
    AuthenticationRequired,
    TenantAccessDenied,
    resolve_tenant_context,
)

MAX_RENDER_BYTES = 50 * 1024 * 1024


def register_tenant_render_routes(app, supabase, bucket, build_reel, make_caption):
    bp = Blueprint("tenant_render", __name__)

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
            current_app.logger.exception("Tenant render authorization failed")
            return None, (jsonify({"error": "identity_service_unavailable"}), 503)

    def project_for_tenant(project_id, tenant_id):
        rows = (
            supabase.table("reel_projects")
            .select("id, title, description, contact_details, status")
            .eq("id", project_id)
            .eq("tenant_id", tenant_id)
            .limit(1)
            .execute()
            .data
        )
        return rows[0] if rows else None

    @bp.route("/api/projects/<project_id>/render", methods=["POST"])
    def start_project_render(project_id):
        context, error = tenant_context()
        if error:
            return error
        if context.role not in {"owner", "admin", "editor"}:
            return jsonify({"error": "insufficient_role"}), 403

        try:
            project_id = str(uuid.UUID(project_id))
        except (ValueError, TypeError, AttributeError):
            return jsonify({"error": "invalid_project_id"}), 400

        idempotency_key = request.headers.get("Idempotency-Key", "").strip() or None
        if idempotency_key and len(idempotency_key) > 160:
            return jsonify({"error": "invalid_idempotency_key"}), 400

        try:
            project = project_for_tenant(project_id, context.tenant_id)
            if not project:
                return jsonify({"error": "project_not_found"}), 404

            if idempotency_key:
                existing = (
                    supabase.table("render_jobs")
                    .select("id, project_id, status, progress_percent")
                    .eq("tenant_id", context.tenant_id)
                    .eq("idempotency_key", idempotency_key)
                    .limit(1)
                    .execute()
                    .data
                )
                if existing:
                    if existing[0].get("project_id") != project_id:
                        return jsonify({"error": "idempotency_key_conflict"}), 409
                    return jsonify({"render_job": existing[0], "idempotent_replay": True}), 200

            if project.get("status") not in {"draft", "changes_requested", "failed"}:
                return jsonify({"error": "project_not_renderable", "status": project.get("status")}), 409

            assets = (
                supabase.table("media_assets")
                .select("id, storage_bucket, storage_path, original_filename, content_type, asset_kind")
                .eq("tenant_id", context.tenant_id)
                .eq("project_id", project_id)
                .in_("asset_kind", ["source_image", "source_video"])
                .order("created_at")
                .limit(20)
                .execute()
                .data
            )
            if not assets:
                return jsonify({"error": "source_media_required"}), 400
            if any(item.get("storage_bucket") != bucket for item in assets):
                return jsonify({"error": "invalid_source_media"}), 409

            job_id = str(uuid.uuid4())
            job_payload = {
                "id": job_id,
                "tenant_id": context.tenant_id,
                "project_id": project_id,
                "status": "running",
                "idempotency_key": idempotency_key,
                "attempt_count": 1,
                "progress_percent": 5,
            }
            from datetime import datetime, timezone
            job_payload["started_at"] = datetime.now(timezone.utc).isoformat()
            created = supabase.table("render_jobs").insert(job_payload).execute()
            if not created.data:
                raise RuntimeError("render job insert returned no row")

            supabase.table("reel_projects").update({"status": "rendering"}).eq(
                "id", project_id
            ).eq("tenant_id", context.tenant_id).execute()

            with tempfile.TemporaryDirectory(prefix="tenant_reel_") as temp_dir:
                workdir = Path(temp_dir)
                local_files = []
                for index, asset in enumerate(assets):
                    raw = supabase.storage.from_(bucket).download(asset["storage_path"])
                    original = Path(PurePosixPath(asset.get("original_filename") or "").name).name
                    suffix = Path(original).suffix.lower()
                    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".m4v"}:
                        raise ValueError("unsupported_source_media")
                    local_path = workdir / f"source_{index:02d}{suffix}"
                    local_path.write_bytes(raw)
                    local_files.append(local_path)

                brand_rows = (
                    supabase.table("brand_profiles")
                    .select("display_name")
                    .eq("tenant_id", context.tenant_id)
                    .limit(1)
                    .execute()
                    .data
                )
                tenant_rows = (
                    supabase.table("tenants")
                    .select("name, business_category")
                    .eq("id", context.tenant_id)
                    .limit(1)
                    .execute()
                    .data
                )
                tenant = tenant_rows[0] if tenant_rows else {}
                brand_name = (
                    brand_rows[0]["display_name"]
                    if brand_rows and brand_rows[0].get("display_name")
                    else tenant.get("name", "Your Business")
                )
                category = (tenant.get("business_category") or "other").strip().lower()
                category_labels = {
                    "clothing": "Fashion & Apparel",
                    "apparel": "Fashion & Apparel",
                    "jewellery": "Jewellery",
                    "jewelry": "Jewellery",
                    "footwear": "Footwear",
                    "restaurant": "Food & Dining",
                    "food": "Food & Dining",
                    "salon": "Beauty & Wellness",
                    "beauty": "Beauty & Wellness",
                }
                category_label = category_labels.get(category, "Your Collection")

                details = project.get("contact_details") or {}
                if isinstance(details, dict):
                    contact = str(details.get("whatsapp") or details.get("phone") or details.get("contact") or "")
                else:
                    contact = str(details)
                title = project.get("title") or "New Collection"
                description = project.get("description") or "Fresh collection available"
                output = build_reel(workdir, local_files, title, description, contact, job_id, brand_name, category_label)
                output_bytes = output.read_bytes()
                if len(output_bytes) > MAX_RENDER_BYTES:
                    raise ValueError("render_too_large")

                output_path = (
                    f"{context.tenant_id}/projects/{project_id}/renders/{job_id}/review.mp4"
                )
                supabase.storage.from_(bucket).upload(
                    output_path,
                    output_bytes,
                    file_options={"content-type": "video/mp4", "upsert": "false"},
                )
                try:
                    asset_result = supabase.table("media_assets").insert({
                        "tenant_id": context.tenant_id,
                        "project_id": project_id,
                        "uploaded_by": context.user_id,
                        "asset_kind": "rendered_video",
                        "storage_bucket": bucket,
                        "storage_path": output_path,
                        "original_filename": f"{job_id}_REVIEW.mp4",
                        "content_type": "video/mp4",
                        "size_bytes": len(output_bytes),
                    }).execute()
                    if not asset_result.data:
                        raise RuntimeError("rendered media metadata insert returned no row")
                except Exception:
                    try:
                        supabase.storage.from_(bucket).remove([output_path])
                    except Exception:
                        current_app.logger.exception("Failed to clean up orphaned rendered video")
                    raise

                caption = make_caption(title, description, contact, brand_name)
                supabase.table("reel_projects").update({
                    "status": "ready_for_review",
                    "caption": caption,
                }).eq("id", project_id).eq("tenant_id", context.tenant_id).execute()

                from datetime import datetime, timezone
                finished_at = datetime.now(timezone.utc).isoformat()
                supabase.table("render_jobs").update({
                    "status": "succeeded",
                    "progress_percent": 100,
                    "finished_at": finished_at,
                }).eq("id", job_id).eq("tenant_id", context.tenant_id).execute()

            return jsonify({
                "render_job": {
                    "id": job_id,
                    "project_id": project_id,
                    "status": "succeeded",
                    "progress_percent": 100,
                },
                "rendered_asset_id": asset_result.data[0]["id"],
                "project_status": "ready_for_review",
                "caption": caption,
            }), 201

        except Exception as exc:
            current_app.logger.exception("Tenant Reel rendering failed")
            try:
                if "job_id" in locals():
                    from datetime import datetime, timezone
                    supabase.table("render_jobs").update({
                        "status": "failed",
                        "error_code": "render_failed",
                        "error_message": str(exc)[:500],
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                    }).eq("id", job_id).eq("tenant_id", context.tenant_id).execute()
                    supabase.table("reel_projects").update({"status": "failed"}).eq(
                        "id", project_id
                    ).eq("tenant_id", context.tenant_id).execute()
            except Exception:
                current_app.logger.exception("Failed to persist render failure state")
            return jsonify({"error": "render_failed"}), 503

    @bp.route("/api/render-jobs/<job_id>", methods=["GET"])
    def get_render_job(job_id):
        context, error = tenant_context()
        if error:
            return error
        try:
            job_id = str(uuid.UUID(job_id))
        except (ValueError, TypeError, AttributeError):
            return jsonify({"error": "invalid_render_job_id"}), 400
        try:
            rows = (
                supabase.table("render_jobs")
                .select("id, project_id, status, progress_percent, attempt_count, error_code, created_at, started_at, finished_at")
                .eq("id", job_id)
                .eq("tenant_id", context.tenant_id)
                .limit(1)
                .execute()
                .data
            )
            if not rows:
                return jsonify({"error": "render_job_not_found"}), 404
            return jsonify({"render_job": rows[0]}), 200
        except Exception:
            current_app.logger.exception("Tenant render-job lookup failed")
            return jsonify({"error": "render_job_service_unavailable"}), 503

    app.register_blueprint(bp)
