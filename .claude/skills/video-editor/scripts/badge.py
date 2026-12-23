#!/usr/bin/env python3
"""Channel credit for the owner's clips.
badge.py --narrator DIR --tag "วัดฮาเซเดระ · นารา" --bg raw/p01.jpg [--end "เซฟไว้ แล้วไปด้วยกันนะ"] [--out .]
-> credit.png  (plan: "logo": {"src": "credit.png", "pos": "tl", "scale": 1.0, "opacity": 1.0}; 1080-wide 9:16)
-> endcard.jpg (last clip, about 2 s; end the logo and stickers when it starts)
DIR holds the narrator poses (great.png for the round portrait, sadhu.png for the end card)."""
import argparse, os
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps
ap = argparse.ArgumentParser()
ap.add_argument("--narrator", required=True); ap.add_argument("--tag", required=True); ap.add_argument("--bg", required=True)
ap.add_argument("--name", default="มหาเฉินเล่าเรื่อง"); ap.add_argument("--end", default="เซฟไว้ แล้วไปด้วยกันนะ"); ap.add_argument("--out", default=".")
A = ap.parse_args()
F = os.path.expanduser("~/.local/share/fonts/thai/")
CREAM, GREEN, MINT, WHITE = (255, 246, 229, 255), (45, 74, 60, 255), (122, 195, 158, 255), (255, 255, 255, 255)
FACE = (0.452, 0.292, 0.405)          # circle on great.png: cx/width, cy/height, r/width


def portrait(px):
    im = Image.open(os.path.join(A.narrator, "great.png")).convert("RGBA")
    R, x, y, S = FACE[2] * im.width, FACE[0] * im.width, FACE[1] * im.height, px * 4
    im = im.crop((int(x - R), int(y - R), int(x + R), int(y + R))).resize((S, S), Image.LANCZOS)
    bg = Image.new("RGBA", (S, S), (191, 231, 208, 255)); bg.alpha_composite(im)
    m = Image.new("L", (S, S), 0); ImageDraw.Draw(m).ellipse((0, 0, S - 1, S - 1), fill=255)
    bg.putalpha(m); return bg.resize((px, px), Image.LANCZOS)


def pill(k):
    s = lambda v: int(round(v * k))
    f1, f2 = ImageFont.truetype(F + "Kanit-Bold.ttf", s(36)), ImageFont.truetype(F + "Kanit-Medium.ttf", s(26))
    w2 = f2.getlength(A.tag); W = int(s(152) + max(f1.getlength(A.name), w2 + s(32)) + s(34)); H, p = s(142), s(12)
    im = Image.new("RGBA", (W + 2 * p, H + 2 * p), (0, 0, 0, 0)); sh = im.copy()
    ImageDraw.Draw(sh).rounded_rectangle((p, p + s(5), p + W, p + H + s(5)), H // 2, fill=(0, 0, 0, 110))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(s(5)))); d = ImageDraw.Draw(im)
    d.rounded_rectangle((p, p, p + W, p + H), H // 2, fill=CREAM, outline=GREEN, width=s(4))
    D, P, x = s(122), s(110), p + s(10)
    d.ellipse((x, x, x + D, x + D), fill=WHITE, outline=GREEN, width=max(1, s(2)))
    im.alpha_composite(portrait(P), (x + (D - P) // 2, x + (D - P) // 2)); tx = p + s(146)
    d.text((tx, p + s(45)), A.name, font=f1, fill=GREEN, anchor="lm")
    d.rounded_rectangle((tx, p + s(78), tx + w2 + s(32), p + s(120)), s(21), fill=MINT)
    d.text((tx + s(16), p + s(99)), A.tag, font=f2, fill=GREEN, anchor="lm")
    return im, p


b, p = pill(1); m = 43                 # edit.py puts the logo at a 43 px margin; the badge sits 40/220 px in
c = Image.new("RGBA", (1080, 400), (0, 0, 0, 0)); c.alpha_composite(b, (0, 220 - m - p)); c.save(os.path.join(A.out, "credit.png"))
bg = ImageOps.fit(ImageOps.exif_transpose(Image.open(A.bg)).convert("RGB"), (1080, 1920)).filter(ImageFilter.GaussianBlur(14))
bg = Image.blend(bg, Image.new("RGB", bg.size, (28, 46, 38)), .45).convert("RGBA")
n = Image.open(os.path.join(A.narrator, "sadhu.png")).convert("RGBA"); n = n.resize((int(n.width * 640 / n.height), 640), Image.LANCZOS)
B, p = pill(1.75)
bg.alpha_composite(n, ((1080 - n.width) // 2, 310)); bg.alpha_composite(B, ((1080 - B.width) // 2, 925))
ImageDraw.Draw(bg).text((540, 1270), A.end, font=ImageFont.truetype(F + "Kanit-Medium.ttf", 58), fill=WHITE, anchor="mm")
bg.convert("RGB").save(os.path.join(A.out, "endcard.jpg"), quality=95)
