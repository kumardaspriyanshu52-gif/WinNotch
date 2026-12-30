"""Generate the WinNotch app icon (squircle gradient + black notch + equalizer bars)."""
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
os.makedirs(ASSETS, exist_ok=True)

S = 256
SS = 4
N = S * SS

# ---------------------------------------------------------------- gradient background
yy, xx = np.mgrid[0:N, 0:N].astype(np.float32) / (N - 1)
t = np.clip((xx * 0.55 + yy * 0.75) / 1.25, 0, 1)
stops = [
    (0.00, (104, 84, 250)),
    (0.45, (150, 84, 246)),
    (0.78, (214, 92, 214)),
    (1.00, (250, 110, 168)),
]
grad = np.zeros((N, N, 3), dtype=np.float32)
for (t0, c0), (t1, c1) in zip(stops[:-1], stops[1:]):
    m = (t >= t0) & (t <= t1)
    k = ((t - t0) / (t1 - t0))[..., None]
    seg = np.array(c0, dtype=np.float32)[None, None, :] * (1 - k) + np.array(c1, dtype=np.float32)[None, None, :] * k
    grad[m] = seg[m]
# soft highlight top-left
hl = np.clip(1 - np.sqrt((xx - 0.18) ** 2 + (yy - 0.12) ** 2) / 0.55, 0, 1) ** 2
grad = grad + hl[..., None] * np.array([50, 46, 60], dtype=np.float32)
bg = Image.fromarray(np.clip(grad, 0, 255).astype(np.uint8), "RGB")

# squircle mask
def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m

MARGIN = int(8 * SS)
inner = N - 2 * MARGIN
mask = Image.new("L", (N, N), 0)
mask.paste(rounded_mask(inner, int(58 * SS)), (MARGIN, MARGIN))

icon = Image.new("RGBA", (N, N), (0, 0, 0, 0))
icon.paste(bg, (0, 0), mask)

d = ImageDraw.Draw(icon)
# inner border highlight
d.rounded_rectangle([MARGIN + 1 * SS, MARGIN + 1 * SS, N - MARGIN - 1 * SS, N - MARGIN - 1 * SS],
                    radius=int(58 * SS), outline=(255, 255, 255, 70), width=int(2.4 * SS))

# ---------------------------------------------------------------- notch shape
nx0, nx1 = int(66 * SS), int(190 * SS)
ny0, ny1 = MARGIN, int(116 * SS)
nr = int(34 * SS)
notch = Image.new("RGBA", (N, N), (0, 0, 0, 0))
nd = ImageDraw.Draw(notch)
nd.rounded_rectangle([nx0, ny0 - nr, nx1, ny1], radius=nr, fill=(7, 7, 11, 255))
nd.rectangle([nx0, ny0 - nr, nx1, ny0], fill=(7, 7, 11, 255))
# clip notch to the squircle so it follows the rounded top corners
nm = Image.new("L", (N, N), 0)
nm.paste(notch.split()[3], (0, 0))
nm = Image.composite(nm, Image.new("L", (N, N), 0), mask)
notch.putalpha(nm)

# soft shadow under notch
sh = Image.new("RGBA", (N, N), (0, 0, 0, 0))
ImageDraw.Draw(sh).rounded_rectangle([nx0, ny0, nx1, ny1 + int(5 * SS)], radius=nr, fill=(10, 4, 30, 90))
sh = sh.filter(ImageFilter.GaussianBlur(int(6 * SS)))
sh.putalpha(Image.composite(sh.split()[3], Image.new("L", (N, N), 0), mask) if False else sh.split()[3])
icon = Image.alpha_composite(icon, sh)
icon = Image.alpha_composite(icon, notch)

# ---------------------------------------------------------------- equalizer bars in the notch
d = ImageDraw.Draw(icon)
cy = int(74 * SS)
bars = [(-34, 24), (-2, 46), (30, 34)]  # (offset from center x, height), in logical px
bw = 17 * SS
for off, bh in bars:
    bx = int(128 * SS) + off * SS
    d.rounded_rectangle([bx - bw // 2, cy * 1 - int(bh * SS / 2), bx + bw // 2, cy + int(bh * SS / 2)],
                        radius=bw // 2, fill=(255, 255, 255, 255))

# final resize
icon_256 = icon.resize((S, S), Image.LANCZOS)
icon_256.save(os.path.join(ASSETS, "winnotch_256.png"))
sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
icon_256.save(os.path.join(ASSETS, "winnotch.ico"), format="ICO", sizes=sizes)
print("icon saved to", ASSETS)
