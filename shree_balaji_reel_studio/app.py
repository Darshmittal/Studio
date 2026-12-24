import io
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from functools import wraps
from pathlib import Path

import imageio_ffmpeg
from flask import (
    Flask, request, redirect, url_for, render_template, send_file,
    flash, session, jsonify
)
from PIL import Image, ImageDraw, ImageFont
from werkzeug.utils import secure_filename
from supabase import create_client
from tenant_auth import (
    AuthenticationRequired,
    TenantAccessDenied,
    resolve_tenant_context,
)

SHOP = "SHREE BALAJI TRADERS"
ALLOWED = {".mp4", ".mov", ".m4v", ".jpg", ".jpeg", ".png", ".webp"}
MAX_FILE_BYTES = 50 * 1024 * 1024

app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=True,
    MAX_CONTENT_LENGTH=200 * 1024 * 1024,
)

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
BUCKET = os.environ.get("SUPABASE_BUCKET", "reel-media")
APP_PASSWORD = os.environ["APP_PASSWORD"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapper


def storage_upload(path, data, content_type):
    supabase.storage.from_(BUCKET).upload(
        path, data,
        file_options={"content-type": content_type, "upsert": "false"}
    )


def load_meta(jid):
    raw = supabase.storage.from_(BUCKET).download(f"jobs/{jid}/meta.json")
    return json.loads(raw.decode("utf-8"))


def save_meta(meta):
    data = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    storage_upload(f"jobs/{meta['id']}/meta.json", data, "application/json")


def is_approved(jid):
    try:
        supabase.storage.from_(BUCKET).download(f"jobs/{jid}/approved.txt")
        return True
    except Exception:
        return False


def get_ffmpeg():
    return imageio_ffmpeg.get_ffmpeg_exe()


def font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial Bold.ttf" if bold else "/Library/Fonts/Arial.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def make_branded_image(src, dest, title, subtitle):
    im = Image.open(src).convert("RGB")
    w, h = im.size
    scale = min(1080 / w, 1450 / h)
    nw, nh = int(w * scale), int(h * scale)
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (1080, 1920), (18, 18, 22))
    canvas.paste(im, ((1080 - nw) // 2, 180 + (1450 - nh) // 2))
    d = ImageDraw.Draw(canvas)
    d.rectangle((0, 0, 1080, 150), fill=(25, 22, 20))
    d.text((55, 48), SHOP, font=font(42, True), fill=(244, 218, 170))
    d.rectangle((0, 1640, 1080, 1920), fill=(25, 22, 20))
    d.text((55, 1680), title[:48], font=font(48, True), fill=(255, 255, 255))
    d.text((55, 1760), subtitle[:65], font=font(30), fill=(235, 215, 185))
    d.text((55, 1850), "DM / WhatsApp for details", font=font(28, True), fill=(244, 218, 170))
    canvas.save(dest, quality=92)


def make_end_card(dest, contact):
    im = Image.new("RGB", (1080, 1920), (24, 22, 22))
    d = ImageDraw.Draw(im)
    d.rectangle((45, 45, 1035, 1875), outline=(205, 165, 105), width=4)
    d.text((90, 650), "NEW COLLECTION", font=font(48, True), fill=(224, 196, 151))
    d.text((90, 760), SHOP, font=font(62, True), fill="white")
    d.text((90, 900), "Wholesale Clothing", font=font(38), fill=(232, 220, 204))
    d.text((90, 1080), "DM us for catalogue & details", font=font(34), fill=(224, 196, 151))
    if contact.strip():
        d.text((90, 1170), contact[:50], font=font(32, True), fill="white")
    d.text((90, 1740), "Thank you for shopping with us", font=font(28), fill=(220, 210, 195))
    im.save(dest, quality=94)


def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-1800:])


def build_reel(jobdir, files, title, description, contact, jobid):
    ff = get_ffmpeg()
    segments = []
    for i, src in enumerate(files):
        ext = src.suffix.lower()
        segment = jobdir / f"segment_{i:02d}.mp4"
        if ext in {".jpg", ".jpeg", ".png", ".webp"}:
            branded = jobdir / f"branded_{i:02d}.jpg"
            make_branded_image(src, branded, title or "New Arrival", description or "Fresh collection available")
            run([
                ff, "-y", "-loop", "1", "-i", str(branded),
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-t", "3.2", "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
                "-r", "30", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-threads", "2", "-tune", "stillimage",
                "-c:a", "aac", "-shortest", str(segment)
            ])
        else:
            # Add a silent AAC track so every segment has the same audio
            # stream layout before concat demuxing (photo/end-card segments
            # already contain silent stereo AAC audio).
            run([
                ff, "-y", "-i", str(src),
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-map", "0:v:0", "-map", "1:a:0", "-t", "25",
                "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p",
                "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "25",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-shortest",
                "-movflags", "+faststart", str(segment)
            ])
        segments.append(segment)

    end_image = jobdir / "endcard.jpg"
    make_end_card(end_image, contact)
    end_segment = jobdir / "endcard.mp4"
    run([
        ff, "-y", "-loop", "1", "-i", str(end_image),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-t", "2.5", "-vf", "scale=1080:1920,format=yuv420p", "-r", "30",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-threads", "2", "-tune", "stillimage",
        "-c:a", "aac", "-shortest", str(end_segment)
    ])
    segments.append(end_segment)

    concat = jobdir / "concat.txt"
    concat.write_text("".join("file '" + str(p).replace("'", "'\\''") + "'\n" for p in segments))
    output = jobdir / f"{jobid}_REVIEW.mp4"
    run([ff, "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", "-movflags", "+faststart", str(output)])
    return output


def make_caption(title, description, contact):
    product = title.strip() or "New Collection"
    desc = description.strip() or "Fresh designs and styles are now available."
    cta = f"\n📲 {contact.strip()}" if contact.strip() else "\n📩 DM us for catalogue, prices & details."
    return (
        f"✨ NEW ARRIVAL at Shree Balaji Traders ✨\n\n"
        f"{product} — {desc}\n\n"
        f"Wholesale collection | Enquiries welcome.{cta}\n\n"
        "#ShreeBalajiTraders #WholesaleClothing #KotaShopping #EthnicWear #NewCollection"
    )


@app.route("/api/me", methods=["GET"])
def api_me():
    """Return the authenticated user and their membership in the selected tenant."""
    try:
        context = resolve_tenant_context(
            supabase,
            request.headers.get("Authorization"),
            request.headers.get("X-Tenant-ID"),
        )
        return jsonify({
            "user_id": context.user_id,
            "tenant_id": context.tenant_id,
            "role": context.role,
        }), 200
    except AuthenticationRequired:
        return jsonify({"error": "authentication_required"}), 401
    except TenantAccessDenied:
        return jsonify({"error": "tenant_access_denied"}), 403
    except Exception:
        app.logger.exception("Tenant identity lookup failed")
        return jsonify({"error": "identity_service_unavailable"}), 503


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password", "") == APP_PASSWORD:
            session.clear()
            session["authenticated"] = True
            destination = request.args.get("next", "")
            if not destination.startswith("/") or destination.startswith("//"):
                destination = url_for("index")
            return redirect(destination)
        flash("Incorrect password. Please try again.")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/", methods=["GET"])
@login_required
def index():
    jobs = []
    try:
        folders = supabase.storage.from_(BUCKET).list("jobs")
        for folder in folders:
            jid = folder.get("name", "")
            if not jid or "/" in jid:
                continue
            try:
                meta = load_meta(jid)
                meta["approved"] = is_approved(jid)
                jobs.append(meta)
            except Exception:
                continue
    except Exception:
        app.logger.exception("Could not list saved Reels in Supabase")
        flash("Could not load saved Reels. Please refresh in a moment.")
    jobs.sort(key=lambda j: j.get("created_at", ""), reverse=True)
    return render_template("index.html", jobs=jobs)


@app.route("/create", methods=["POST"])
@login_required
def create():
    incoming = request.files.getlist("media")
    files = [f for f in incoming if f and f.filename]
    if not files:
        flash("Please add at least one video or photo.")
        return redirect(url_for("index"))

    for f in files:
        f.stream.seek(0, os.SEEK_END)
        size = f.stream.tell()
        f.stream.seek(0)
        if size > MAX_FILE_BYTES:
            flash(f"{f.filename}: each file must be 50 MB or smaller.")
            return redirect(url_for("index"))

    jid = uuid.uuid4().hex[:10]
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    contact = request.form.get("contact", "").strip()

    with tempfile.TemporaryDirectory(prefix="reel_") as temp:
        jobdir = Path(temp)
        saved = []
        uploaded = []
        try:
            for f in files:
                original = secure_filename(f.filename)
                ext = Path(original).suffix.lower()
                if ext not in ALLOWED:
                    continue
                filename = f"{uuid.uuid4().hex[:8]}_{original}"
                local_path = jobdir / filename
                f.save(local_path)
                saved.append(local_path)
                content_type = f.mimetype or "application/octet-stream"
                storage_path = f"jobs/{jid}/inputs/{filename}"
                storage_upload(storage_path, local_path.read_bytes(), content_type)
                uploaded.append(storage_path)

            if not saved:
                flash("Supported files: MP4/MOV videos and JPG/PNG/WEBP photos.")
                return redirect(url_for("index"))

            output = build_reel(jobdir, saved, title, description, contact, jid)
            output_bytes = output.read_bytes()
            if len(output_bytes) > MAX_FILE_BYTES:
                raise ValueError("The generated Reel is larger than 50 MB. Please use a shorter or smaller source video.")
            video_path = f"jobs/{jid}/{jid}_REVIEW.mp4"
            storage_upload(video_path, output_bytes, "video/mp4")

            meta = {
                "id": jid,
                "video_path": video_path,
                "caption": make_caption(title, description, contact),
                "approved": False,
                "created_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
            }
            save_meta(meta)
            flash("Reel generated and saved. It is waiting for your approval.")
        except Exception as exc:
            app.logger.exception("Reel generation failed")
            flash(f"Could not generate the Reel: {exc}")
    return redirect(url_for("index"))


@app.route("/approve/<jid>", methods=["POST"])
@login_required
def approve(jid):
    try:
        load_meta(jid)
        if not is_approved(jid):
            storage_upload(f"jobs/{jid}/approved.txt", b"approved", "text/plain")
        flash("Approved. You can now download and post it to Instagram.")
    except Exception:
        flash("Could not approve this Reel. Please try again.")
    return redirect(url_for("index"))


@app.route("/media/<jid>")
@login_required
def media(jid):
    try:
        meta = load_meta(jid)
        data = supabase.storage.from_(BUCKET).download(meta["video_path"])
        return send_file(io.BytesIO(data), mimetype="video/mp4", download_name=f"{jid}_REVIEW.mp4")
    except Exception:
        return "Reel not found", 404


@app.route("/download/<jid>")
@login_required
def download(jid):
    try:
        meta = load_meta(jid)
        data = supabase.storage.from_(BUCKET).download(meta["video_path"])
        return send_file(io.BytesIO(data), mimetype="video/mp4", as_attachment=True, download_name=f"{jid}_REVIEW.mp4")
    except Exception:
        return "Reel not found", 404


@app.route("/caption/<jid>")
@login_required
def caption(jid):
    try:
        meta = load_meta(jid)
        return send_file(
            io.BytesIO(meta["caption"].encode("utf-8")),
            mimetype="text/plain; charset=utf-8",
            as_attachment=True,
            download_name=f"{jid}_caption.txt",
        )
    except Exception:
        return "Caption not found", 404


@app.errorhandler(413)
def too_large(_error):
    flash("The total upload is too large. Please upload fewer or smaller files.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=False)
