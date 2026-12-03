"""Montaj: telefonda yozilgan "Eng katta shajaralar" videosi -> Instagram Reels (1080x1920).

    python marketing/video/montaj_eng_katta.py "C:/.../20261203_123238.mp4"

Natija: marketing/video/eng-katta-reels.mp4 (ovozsiz, musiqani Instagram'da qo'ying).
"""

import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "eng-katta-reels.mp4")
FFMPEG = os.environ.get("FFMPEG", r"C:\Program Files (x86)\UDL\Client\4.8.2.744\ffmpeg.exe")
LOGO = os.path.join(HERE, "..", "..", "profil-rasm", "eshajara-dumaloq.png")
FONT_DIR = r"C:\Windows\Fonts"
FONTS = {"serif": "georgiab.ttf", "semi": "seguisb.ttf", "bold": "segoeuib.ttf", "black": "seguibl.ttf"}

W, H, FPS = 1080, 1920, 30
SPEED = 1.15          # video biroz tezroq
CROP_H = 1360         # pastdagi stol/taskbar kesiladi
VX, VY, VW = 40, 380, 1000
VH = round(CROP_H * VW / 1080 / 2) * 2
END = 3.6             # yakuniy kadr davomiyligi

DARK = (14, 38, 31)
GOLD = (233, 200, 105)
CREAM = (246, 239, 224)
SOFT = (176, 202, 188)


def font(name, size):
    return ImageFont.truetype(os.path.join(FONT_DIR, FONTS[name]), size)


def text_layer(lines, top):
    """lines: [(text, font, size, color)] — markazlashgan, soyali."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y = top
    for text, f, size, color in lines:
        fnt = font(f, size)
        w = d.textlength(text, font=fnt)
        x = (W - w) / 2
        d.text((x + 3, y + 4), text, font=fnt, fill=(0, 0, 0, 110))
        d.text((x, y), text, font=fnt, fill=color + (255,))
        y += int(size * 1.22)
    return im


def glow(cx, cy, r, strength):
    """Yumshoq radial yashil nur (RGBA qatlam)."""
    from PIL import ImageFilter
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse((cx - r, cy - r * 0.7, cx + r, cy + r * 0.7), fill=int(255 * strength))
    m = m.filter(ImageFilter.GaussianBlur(r * 0.35))
    layer = Image.new("RGBA", (W, H), (34, 130, 78, 0))
    layer.putalpha(m)
    return layer


def frame_layer():
    im = Image.new("RGBA", (W, H), DARK + (255,))
    im.alpha_composite(glow(W // 2, 120, 900, 0.55))
    hole = Image.new("L", (W, H), 0)
    ImageDraw.Draw(hole).rounded_rectangle((VX, VY, VX + VW, VY + VH), 34, fill=255)
    im.putalpha(Image.eval(hole, lambda v: 255 - v))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((VX - 3, VY - 3, VX + VW + 3, VY + VH + 3), 37, outline=GOLD + (200,), width=4)
    return im


def end_card():
    im = Image.new("RGBA", (W, H), DARK + (255,))
    im.alpha_composite(glow(W // 2, 640, 820, 0.6))
    logo = Image.open(LOGO).convert("RGBA").resize((360, 360), Image.LANCZOS)
    im.alpha_composite(logo, ((W - 360) // 2, 430))
    im.alpha_composite(text_layer([
        ("Sizning oilangiz", "serif", 84, CREAM),
        ("ro‘yxatga kira oladimi?", "serif", 84, CREAM),
    ], 870))
    im.alpha_composite(text_layer([("e-shajara.uz", "black", 112, GOLD)], 1150))
    im.alpha_composite(text_layer([
        ("Bepul  ·  qarindoshlar bilan birga", "semi", 46, SOFT),
        ("Havola profilda", "bold", 50, CREAM),
    ], 1330))
    return im


def main(src):
    dur = float(subprocess.run(
        [os.path.join(os.path.dirname(FFMPEG), "ffprobe.exe"), "-v", "error", "-show_entries",
         "format=duration", "-of", "csv=p=0", src], capture_output=True, text=True).stdout)
    vdur = dur / SPEED
    total = vdur + END

    tmp = tempfile.mkdtemp()
    def save(im, name):
        p = os.path.join(tmp, name)
        im.save(p)
        return p

    frame = save(frame_layer(), "frame.png")
    brand = save(text_layer([("e-shajara.uz", "black", 64, GOLD),
                             ("o‘zbek oilalari shajarasi", "semi", 36, SOFT)], VY + VH + 60).crop((0, VY + VH, W, H)), "brand.png")
    # yuqoridagi almashinuvchi sarlavhalar: (matnlar, boshlanish, tugash)
    caps = [
        ([("O‘zbekistondagi", "semi", 54, SOFT), ("ENG KATTA shajaralar", "black", 82, GOLD)], 0.0, 4.6),
        ([("Samarqand yetakchi:", "semi", 54, SOFT), ("122 kishilik oila", "black", 82, CREAM)], 4.6, 9.4),
        ([("239 ta oila", "black", 82, GOLD), ("allaqachon shajara tuzdi", "semi", 54, SOFT)], 9.4, 14.2),
        ([("Sizning viloyatingiz", "semi", 54, SOFT), ("nechanchi o‘rinda?", "black", 82, CREAM)], 14.2, vdur),
    ]
    cap_files = [(save(text_layer(lines, 95).crop((0, 60, W, 340)), f"cap{i}.png"), a, b)
                 for i, (lines, a, b) in enumerate(caps)]
    end = save(end_card(), "end.png")

    inputs = ["-threads", "2", "-i", src, "-loop", "1", "-t", f"{total}", "-i", frame,
              "-loop", "1", "-t", f"{total}", "-i", brand]
    for p, a, b in cap_files:
        inputs += ["-loop", "1", "-t", f"{total}", "-i", p]
    inputs += ["-loop", "1", "-t", f"{END}", "-i", end]
    n_end = 3 + len(cap_files)

    fc = [
        f"color=c=0x0e261f:s={W}x{H}:r={FPS}:d={total}[bg]",
        f"[0:v]setpts=PTS/{SPEED},fps={FPS},deshake=rx=48:ry=48:edge=mirror,crop=1020:{CROP_H - 40}:30:36,"
        f"scale={VW}:{VH},eq=contrast=1.06:saturation=1.12,format=yuva420p[v]",
        f"[bg][v]overlay={VX}:{VY}:eof_action=pass[a0]",
        "[1:v]format=rgba[fr]", "[a0][fr]overlay=0:0[a1]",
        "[2:v]format=rgba,fade=in:st=0.3:d=0.5:alpha=1[br]", f"[a1][br]overlay=0:{VY + VH}[a2]",
    ]
    last = "a2"
    for i, (_, a, b) in enumerate(cap_files):
        k = 3 + i
        fc.append(f"[{k}:v]format=rgba,fade=in:st={a}:d=0.35:alpha=1,"
                  f"fade=out:st={b - 0.3:.2f}:d=0.3:alpha=1[c{i}]")
        fc.append(f"[{last}][c{i}]overlay=0:60:enable='between(t,{a},{b})'[o{i}]")
        last = f"o{i}"
    fc.append(f"[{n_end}:v]format=rgba,fade=in:st=0:d=0.45:alpha=1,setpts=PTS+{vdur - 0.2:.3f}/TB[e]")
    fc.append(f"[{last}][e]overlay=0:0:eof_action=pass,format=yuv420p[out]")

    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *inputs,
           "-filter_threads", "1", "-filter_complex", ";".join(fc), "-map", "[out]", "-t", f"{total}",
           "-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-threads", "2",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", OUT]
    r = subprocess.run(cmd)
    if r.returncode:
        sys.exit("ffmpeg xato bilan tugadi")
    print(OUT, f"{total:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1])
