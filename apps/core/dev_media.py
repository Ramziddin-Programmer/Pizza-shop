"""
Faqat DEBUG yoki SERVE_MEDIA=True (bitta kompyuter + Cloudflare tunnel, tools/start_all.ps1) uchun: media fayllarni HTTP Range qo'llab-quvvatlagan holda beradi.
Djangoning standart `static.serve` Range'ni bilmaydi, shuning uchun brauzer videoni
oldinga/orqaga o'tkaza olmaydi. Production'da media fayllarni Nginx beradi (u Range'ni biladi).
"""
import mimetypes
import re
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.utils._os import safe_join

RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
# Windows reyestrida bu turlar ko'pincha yo'q — aks holda application/octet-stream qaytadi
for _type, _ext in (("image/webp", ".webp"), ("video/mp4", ".mp4"), ("video/webm", ".webm"), ("image/avif", ".avif")):
    mimetypes.add_type(_type, _ext)


def serve_media(request, path):
    try:
        full = Path(safe_join(settings.MEDIA_ROOT, path))
    except Exception:  # SuspiciousFileOperation — MEDIA_ROOT dan tashqariga chiqishga urinish
        raise Http404
    if not full.is_file():
        raise Http404
    size = full.stat().st_size
    content_type = mimetypes.guess_type(full.name)[0] or "application/octet-stream"

    match = RANGE_RE.fullmatch(request.headers.get("Range", "").strip())
    if not match or not any(match.groups()):
        response = FileResponse(full.open("rb"), content_type=content_type)
        response["Accept-Ranges"] = "bytes"
        return response

    start_s, end_s = match.groups()
    if start_s:
        start = int(start_s)
        # Ochiq so'rovni ("bytes=0-") 4 MB bo'laklarga cheklaymiz — brauzer qolganini o'zi so'raydi
        end = min(int(end_s), size - 1) if end_s else min(size - 1, start + 4 * 1024 * 1024 - 1)
    else:  # "bytes=-500" — oxirgi 500 bayt
        start = max(size - int(end_s), 0)
        end = size - 1
    if start > end or start >= size:
        response = HttpResponse(status=416)
        response["Content-Range"] = f"bytes */{size}"
        return response

    with full.open("rb") as f:
        f.seek(start)
        data = f.read(end - start + 1)
    response = HttpResponse(data, status=206, content_type=content_type)
    response["Content-Range"] = f"bytes {start}-{end}/{size}"
    response["Accept-Ranges"] = "bytes"
    response["Content-Length"] = str(len(data))
    return response
