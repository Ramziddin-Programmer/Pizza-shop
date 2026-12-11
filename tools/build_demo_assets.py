"""
Dizayn maketidan (Проект _Пицца_.png) va eski loyihaning public/ papkasidan
sayt uchun WebP rasmlarni tayyorlaydi.

    python tools/build_demo_assets.py

Natija:
  static/img/...                — doimiy dizayn elementlari (hero, dekoratsiyalar, banner, about)
  apps/core/seed/products/...   — boshlang'ich pitsalar (dumaloq, shaffof fon) → `seed_menu` buyrug'i ishlatadi
  apps/core/seed/events/...     — boshlang'ich Events rasmlari
"""
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

Image.MAX_IMAGE_PIXELS = None

ROOT = Path(__file__).resolve().parent.parent          # pizzashop/
LEGACY = ROOT.parent                                    # eski React loyiha (Pizza/)
DESIGN = LEGACY / "Проект _Пицца_.png"
PUBLIC = LEGACY / "public"
STATIC = ROOT / "static" / "img"
SEED = ROOT / "apps" / "core" / "seed"

design = Image.open(DESIGN).convert("RGB")
S = design.width / 635  # maket koordinatalari 635px kenglikdagi ko'rinishdan olingan


def crop(box_display=None, box_px=None):
    if box_display:
        box_px = [round(v * S) for v in box_display]
    return design.crop(box_px)


def save(img, path, quality=86, max_side=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if max_side and max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    img.save(path, "WEBP", quality=quality, method=6)
    print(f"  {path.relative_to(ROOT)}  {img.size[0]}x{img.size[1]}")


def circle_cut(img, bg_threshold=55):
    """Qorong'i fondagi pitsani topib, dumaloq shaffof PNG/WebP qilib kesadi."""
    gray = img.convert("L").point(lambda v: 255 if v > bg_threshold else 0)
    l, t, r, b = gray.getbbox()
    size = max(r - l, b - t)
    cx, cy = (l + r) / 2, (t + b) / 2
    box = (round(cx - size / 2), round(cy - size / 2), round(cx + size / 2), round(cy + size / 2))
    sq = img.crop(box).convert("RGBA")
    # 4x katta niqob → silliq chet
    big = size * 4
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((6, 6, big - 6, big - 6), fill=255)
    mask = mask.resize(sq.size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.6))
    sq.putalpha(mask)
    return sq


def main():
    print("Pitsalar (Menu + Most popular):")
    names = ["italian", "venecia", "meat", "cheese", "argentina", "gribnaya", "tomato", "italian-x2"]
    i = 0
    for y in (527, 910):
        for x in (114, 247, 381, 515):
            img = crop((x - 38, y - 38, x + 38, y + 38))
            save(circle_cut(img), SEED / "products" / f"{names[i]}.webp", quality=90)
            i += 1

    print("Hero va dekoratsiyalar:")
    save(Image.open(PUBLIC / "pizza_png.png").convert("RGBA"), STATIC / "hero-pizza.webp", quality=88)
    save(Image.open(PUBLIC / "pizza_1.png").convert("RGBA"), STATIC / "decor" / "slice.webp")
    save(Image.open(PUBLIC / "fries_1.png").convert("RGBA"), STATIC / "decor" / "fries.webp")
    fluent = ROOT / "tools" / "fluent"
    for src, dst in [("bacon_3d", "bacon"), ("cooking_3d", "egg"), ("burrito_3d", "burrito"), ("hot_beverage_3d", "coffee")]:
        save(Image.open(fluent / f"{src}.png").convert("RGBA"), STATIC / "decor" / f"{dst}.webp", quality=90)

    print("Banner, About, video poster:")
    save(Image.open(PUBLIC / "Pizza_7_min-Cover.jpg").convert("RGB"), STATIC / "banner-popular.webp", max_side=1600)
    about = crop((350, 1520, 620, 1795))
    w, h = about.size
    # Yon tomondagi bo'lak va fri dekoratsiyalarini chetlab o'tamiz (ular alohida qo'yiladi)
    save(about.crop((round(w * 0.12), round(h * 0.145), round(w * 0.853), round(h * 0.885))), STATIC / "about-pizza.webp")
    # About bo'limidagi 4 ta pitsa qatori uchun — yuqoridagi dumaloq pitsalardan foydalaniladi

    print("Events:")
    ev = crop((50, 1120, 590, 1480))  # 1928x1286 atrofida
    sx, sy = ev.width / 1928, ev.height / 1286

    def ev_crop(x1, y1, x2, y2):
        return ev.crop((round(x1 * sx), round(y1 * sy), round(x2 * sx), round(y2 * sy)))

    save(Image.open(PUBLIC / "Pizza_7_min-Cover.jpg").convert("RGB"), SEED / "events" / "how-we-cooking.webp", max_side=900)
    save(Image.open(PUBLIC / "Homemade-Pizza.jpg").convert("RGB"), SEED / "events" / "our-blog.webp", max_side=900)
    save(ev_crop(290, 452, 940, 725), SEED / "events" / "two-pizza.webp")
    save(ev_crop(1330, 452, 1785, 836), SEED / "events" / "kitchen-tour.webp")
    save(Image.open(PUBLIC / "Papperoni.jpg").convert("RGB"), SEED / "events" / "free-coffee.webp", max_side=900)
    save(ev_crop(930, 880, 1260, 1150), SEED / "events" / "instagram.webp")
    save(ev_crop(1640, 905, 1878, 1240), SEED / "events" / "why-us.webp")


def build_video():
    """Videoni veb uchun siqadi (metadata boshida → darhol o'ynaydi va seeking ishlaydi) va muqova kadrini oladi."""
    if not shutil.which("ffmpeg"):
        print("  ffmpeg topilmadi — video o'tkazib yuborildi")
        return
    out = SEED / "video" / "cooking-process.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(PUBLIC / "mini_pizza.mp4"), "-c:v", "libx264", "-preset", "slow",
                    "-crf", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "3", "-i", str(out), "-frames:v", "1", "-vf", "scale=900:-1",
                    "-c:v", "libwebp", "-quality", "85", str(STATIC / "video-poster.webp")], check=True)
    print(f"  {out.relative_to(ROOT)}  {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
    print("Video:")
    build_video()
