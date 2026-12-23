# Shree Balaji Traders — Reel Studio (MVP)

A small mobile-friendly upload and review app. Upload a product video and/or photos, generate a vertical 9:16 MP4, receive a Hinglish caption, preview it, approve it, and download it for manual Instagram posting.

## Requirements
- Python 3.10+
- FFmpeg installed and available as `ffmpeg` on PATH

## Run locally
```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
python app.py
```
Open http://localhost:5000 on your phone/computer (same Wi-Fi for phone access; use your computer's LAN IP instead of localhost).

## Use
1. Choose one video and 2–3 product photos (or photos only).
2. Optionally enter the product name, details and shop contact.
3. Click Generate.
4. Preview the video and caption.
5. Click Approve for posting, then download and post manually to Instagram.

## Important MVP limitations
- This is a functional local prototype, not a hosted public website.
- It uses FFmpeg for simple clean cuts, branded photo slides and a branded end card; it does not yet use generative AI to infer product details or add AI voice/music.
- Video audio is removed in this MVP. Add licensed music in Instagram after downloading.
- Approval is an internal status marker; posting remains manual.
- Before internet deployment, add authentication, HTTPS, file-size limits, persistent/cloud storage, cleanup, and secure secrets. Do not expose the development server directly to the public internet.
- Shop logo, Instagram handle and verified contact details can be added once supplied.
