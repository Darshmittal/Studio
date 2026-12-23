import os, uuid, subprocess, shutil, textwrap
from pathlib import Path
from flask import Flask, request, redirect, url_for, render_template, send_from_directory, flash
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent.resolve()
UPLOADS = ROOT / "uploads"
OUTPUTS = ROOT / "outputs"
UPLOADS.mkdir(exist_ok=True); OUTPUTS.mkdir(exist_ok=True)
ALLOWED = {".mp4", ".mov", ".m4v", ".jpg", ".jpeg", ".png", ".webp"}
SHOP = "SHREE BALAJI TRADERS"
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-before-deploying")

def ffmpeg():
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("FFmpeg is not installed. Install FFmpeg and ensure it is on PATH.")
    return path

def font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial Bold.ttf" if bold else "/Library/Fonts/Arial.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf"
    ]
    for f in candidates:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()

def make_branded_image(src, dest, title, subtitle):
    im = Image.open(src).convert("RGB")
    w, h = im.size
    # Fill a 1080x1920 canvas while preserving the article in the center.
    scale = min(1080 / w, 1450 / h)
    nw, nh = int(w * scale), int(h * scale)
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (1080, 1920), (18, 18, 22))
    canvas.paste(im, ((1080-nw)//2, 180 + (1450-nh)//2))
    d = ImageDraw.Draw(canvas)
    d.rectangle((0,0,1080,150), fill=(25,22,20))
    d.text((55,48), SHOP, font=font(42, True), fill=(244,218,170))
    d.rectangle((0,1640,1080,1920), fill=(25,22,20))
    d.text((55,1680), title[:48], font=font(48, True), fill=(255,255,255))
    d.text((55,1760), subtitle[:65], font=font(30), fill=(235,215,185))
    d.text((55,1850), "DM / WhatsApp for details", font=font(28, True), fill=(244,218,170))
    canvas.save(dest, quality=92)

def make_end_card(dest, contact):
    im = Image.new("RGB", (1080,1920), (24,22,22))
    d = ImageDraw.Draw(im)
    d.rectangle((45,45,1035,1875), outline=(205,165,105), width=4)
    d.text((90,650), "NEW COLLECTION", font=font(48, True), fill=(224,196,151))
    d.text((90,760), SHOP, font=font(62, True), fill="white")
    d.text((90,900), "Wholesale Clothing", font=font(38), fill=(232,220,204))
    d.text((90,1080), "DM us for catalogue & details", font=font(34), fill=(224,196,151))
    if contact.strip():
        d.text((90,1170), contact[:50], font=font(32, True), fill="white")
    d.text((90,1740), "Thank you for shopping with us", font=font(28), fill=(220,210,195))
    im.save(dest, quality=94)

def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[-1800:])

def build_reel(jobdir, files, title, description, contact, jobid):
    ff = ffmpeg()
    segments = []
    for i, f in enumerate(files):
        ext = f.suffix.lower()
        seg = jobdir / f"segment_{i:02d}.mp4"
        if ext in {".jpg",".jpeg",".png",".webp"}:
            branded = jobdir / f"branded_{i:02d}.jpg"
            make_branded_image(f, branded, title or "New Arrival", description or "Fresh collection available")
            run([ff, "-y", "-loop","1","-i",str(branded),"-f","lavfi","-i","anullsrc=channel_layout=stereo:sample_rate=44100",
                 "-t","3.2","-vf","scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
                 "-r","30","-c:v","libx264","-preset","veryfast","-tune","stillimage","-c:a","aac","-shortest",str(seg)])
        else:
            run([ff,"-y","-i",str(f),"-t","25","-vf","scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p",
                 "-an","-c:v","libx264","-preset","veryfast","-crf","23","-f","mp4",str(seg)])
        segments.append(seg)
    end = jobdir / "endcard.jpg"
    make_end_card(end, contact)
    endseg = jobdir / "endcard.mp4"
    run([ff,"-y","-loop","1","-i",str(end),"-f","lavfi","-i","anullsrc=channel_layout=stereo:sample_rate=44100",
         "-t","2.5","-vf","scale=1080:1920,format=yuv420p","-r","30","-c:v","libx264","-preset","veryfast","-tune","stillimage","-c:a","aac","-shortest",str(endseg)])
    segments.append(endseg)
    concat = jobdir / "concat.txt"
    concat.write_text("".join("file '"+str(s).replace("'","'\\''")+"'\n" for s in segments))
    output = OUTPUTS / f"{jobid}_REVIEW.mp4"
    run([ff,"-y","-f","concat","-safe","0","-i",str(concat),"-c","copy","-movflags","+faststart",str(output)])
    return output

def make_caption(title, description, contact):
    product = title.strip() or "New Collection"
    desc = description.strip() or "Fresh designs and styles are now available."
    cta = f"\n📲 {contact.strip()}" if contact.strip() else "\n📩 DM us for catalogue, prices & details."
    return (f"✨ NEW ARRIVAL at Shree Balaji Traders ✨\n\n"
            f"{product} — {desc}\n\n"
            f"Wholesale collection | Enquiries welcome.{cta}\n\n"
            "#ShreeBalajiTraders #WholesaleClothing #KotaShopping #EthnicWear #NewCollection")

@app.route("/", methods=["GET"])
def index():
    jobs = []
    for p in sorted(OUTPUTS.glob("*_REVIEW.mp4"), key=lambda x:x.stat().st_mtime, reverse=True):
        jid = p.name.replace("_REVIEW.mp4","")
        meta = OUTPUTS / f"{jid}.txt"
        caption = meta.read_text() if meta.exists() else ""
        approved = (OUTPUTS / f"{jid}.approved").exists()
        jobs.append({"id":jid,"video":p.name,"caption":caption,"approved":approved})
    return render_template("index.html", jobs=jobs)

@app.route("/create", methods=["POST"])
def create():
    incoming = request.files.getlist("media")
    files = [f for f in incoming if f and f.filename]
    if not files:
        flash("Please add at least one video or photo.")
        return redirect(url_for("index"))
    jid = uuid.uuid4().hex[:10]
    jobdir = UPLOADS / jid; jobdir.mkdir()
    saved=[]
    for f in files:
        name = secure_filename(f.filename)
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED:
            continue
        dest = jobdir / f"{uuid.uuid4().hex[:8]}_{name}"
        f.save(dest); saved.append(dest)
    if not saved:
        shutil.rmtree(jobdir, ignore_errors=True)
        flash("Supported files: MP4/MOV videos and JPG/PNG/WEBP photos.")
        return redirect(url_for("index"))
    title=request.form.get("title","")
    desc=request.form.get("description","")
    contact=request.form.get("contact","")
    try:
        output=build_reel(jobdir,saved,title,desc,contact,jid)
        caption=make_caption(title,desc,contact)
        (OUTPUTS/f"{jid}.txt").write_text(caption, encoding="utf-8")
        flash(f"Reel generated. It is waiting for your approval.")
    except Exception as e:
        flash(f"Could not generate the Reel: {e}")
    return redirect(url_for("index"))

@app.route("/approve/<jid>", methods=["POST"])
def approve(jid):
    if (OUTPUTS/f"{jid}_REVIEW.mp4").exists():
        (OUTPUTS/f"{jid}.approved").write_text("Approved by shop owner")
        flash("Approved. You can now download and post it to Instagram.")
    return redirect(url_for("index"))

@app.route("/download/<path:name>")
def download(name):
    return send_from_directory(OUTPUTS, name, as_attachment=True)

@app.route("/caption/<jid>")
def caption(jid):
    p=OUTPUTS/f"{jid}.txt"
    if not p.exists(): return "Caption not found",404
    return send_from_directory(OUTPUTS,p.name,as_attachment=True)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT","5000")), debug=False)
