"""Optical Liquid Glass backdrop for WinNotch.

Follows the glass pipeline of OpenPixel's "Liquid Glass" surface theme (the
Dynamic Island this notch is styled after), which renders its own backdrop
instead of relying on DWM acrylic (which cannot be clipped to a rounded
silhouette):

  * capture the desktop behind the notch at 0.65x physical resolution,
  * blur it with the same light downscale -> box blur -> upscale pass
    (``GlassBlurRadiusPx(20, clarity=60)`` = 2.77 px),
  * overlay the cool tint rgba(14, 18, 28, 22) (tint alpha scales with blur),
  * measure the raw backdrop luminance; NotchWindow then paints an adaptive
    dark legibility veil (alpha 42 on dark content up to 186 on bright/white)
    so white text stays readable while dark content stays crystal clear,
  * clip everything to the notch silhouette and stroke the thin white rim.

Captures refresh whenever the notch opens or moves to another display.  Pixels
currently covered by WinNotch's own collapsed pill / toast are patched from the
previous clean capture of the same area so the notch never blurs itself.
"""
from __future__ import annotations

from PIL import Image, ImageFilter, ImageGrab, ImageStat
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QGuiApplication, QImage, QPainter

import win_utils

CAPTURE_SCALE = 0.65    # capture at 65% of physical pixels (OpenPixel _fastCaptureScale)
BLUR_RADIUS = 20.0      # OpenPixel default glassBlurRadius
GLASS_CLARITY = 60      # OpenPixel default clarity (0 soft .. 100 clear)
TINT = (14, 18, 28)     # OpenPixel LiquidGlass backdrop tint colour
TINT_ALPHA = 36.0       # base alpha; scaled by blur strength below
SCRIM_MIN = 42          # adaptive legibility veil alpha on dark backgrounds
SCRIM_MAX = 186         # ... and on bright / white backgrounds


def _blur_px(blur_radius: float = BLUR_RADIUS, clarity: int = GLASS_CLARITY) -> float:
    """OpenPixel GlassBlurRadiusPx: light blur, capped at 7 px."""
    clarity_k = 1.0 - max(0, min(100, clarity)) / 100.0 * 0.78
    return max(0.0, min(7.0, max(0.0, blur_radius) * 0.26 * clarity_k))


def _tint_alpha(blur_radius: float = BLUR_RADIUS) -> int:
    k = 0.20 + 0.80 * max(0.0, min(1.0, blur_radius / 40.0))
    return max(0, min(255, int(round(TINT_ALPHA * k))))


class GlassBackdrop:
    """Blurred + tinted capture of the desktop behind the notch panel."""

    def __init__(self):
        self.img: QImage | None = None
        self.ok = False
        self.lum = 0.15               # backdrop luminance (0..1) from the raw capture
        self.scrim_alpha = SCRIM_MIN  # adaptive dark veil opacity for the expanded panel
        self._raw: Image.Image | None = None   # small un-blurred capture (capture rect)
        self._key = None
        self._origin = (0.0, 0.0)     # global Qt-logical top-left covered by img
        self._size = (1.0, 1.0)       # global Qt-logical size covered by img

    # ---------------------------------------------------------------- capture
    @staticmethod
    def _screen_key(screen) -> str:
        try:
            return str(screen.name())
        except Exception:
            return ""

    @staticmethod
    def _grab(screen, rect: QRect, phys, cap_w: int, cap_h: int):
        if QGuiApplication.platformName() != "windows":
            return None
        if not phys:
            return None
        l, t, r, b = phys
        if r - l < 8 or b - t < 8:
            return None
        try:
            im = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True).convert("RGB")
            if im.size != (cap_w, cap_h):
                im = im.resize((cap_w, cap_h), Image.Resampling.BILINEAR)
            return im
        except Exception as e:
            win_utils.log(f"glass capture failed: {e!r}")
            return None

    def refresh(self, screen, ox: int, oy: int, w: int, h: int, masks=()) -> bool:
        """Capture the desktop under (ox, oy, w, h) [global Qt-logical px] and blur it.

        `masks` are global logical rects covered by WinNotch's own windows (the
        collapsed pill / a toast); those pixels are copied from the previous
        clean capture of the same area so they never show up in the glass.
        """
        try:
            key = (self._screen_key(screen), int(ox), int(oy), int(w), int(h))
            prev = self._raw if (self._raw is not None and self._key == key) else None
            rect = QRect(int(ox), int(oy), int(w), int(h))
            phys = win_utils.logical_rect_to_physical(screen, rect)
            if not phys:
                return False
            pw, ph = phys[2] - phys[0], phys[3] - phys[1]
            gw = max(48, int(round(pw * CAPTURE_SCALE)))
            gh = max(24, int(round(ph * CAPTURE_SCALE)))
            raw = self._grab(screen, rect, phys, gw, gh)
            if raw is None:
                return False
            if prev is not None and prev.size == raw.size:
                for mr in masks:
                    gx0 = max(0, int(round((mr.x() - ox) / w * gw)))
                    gy0 = max(0, int(round((mr.y() - oy) / h * gh)))
                    gx1 = min(gw, int(round((mr.x() + mr.width() - ox) / w * gw)))
                    gy1 = min(gh, int(round((mr.y() + mr.height() - oy) / h * gh)))
                    if gx1 > gx0 and gy1 > gy0:
                        raw.paste(prev.crop((gx0, gy0, gx1, gy1)), (gx0, gy0))
            self._raw = raw
            self._key = key
            self._origin = (float(ox), float(oy))
            self._size = (float(w), float(h))
            self._prepare()
            return True
        except Exception as e:
            win_utils.log(f"glass refresh failed: {e!r}")
            return False

    def _prepare(self) -> None:
        if self._raw is None:
            self.img = None
            self.ok = False
            return
        raw = self._raw.convert("RGB")
        w, h = raw.size

        # Backdrop luminance from the raw capture -> adaptive legibility veil.
        gray = raw.convert("L")
        mean_l = ImageStat.Stat(gray).mean[0] / 255.0
        max_l = gray.getextrema()[1] / 255.0
        self.lum = max(0.0, min(1.0, mean_l * 0.70 + max_l * 0.30))
        t = max(0.0, min(1.0, (self.lum - 0.22) / 0.68))
        smooth = t * t * (3.0 - 2.0 * t)
        self.scrim_alpha = int(round(SCRIM_MIN + (SCRIM_MAX - SCRIM_MIN) * smooth))

        # Light one-pass blur: 1/4 downscale -> box blur -> upscale (BICUBIC).
        blur_px = _blur_px()
        sw = max(8, w // 4)
        sh = max(6, h // 4)
        small = raw.resize((sw, sh), Image.Resampling.BILINEAR)
        r = max(1, int(round(blur_px / max(1e-6, w / float(sw)))))
        small = small.filter(ImageFilter.BoxBlur(r))
        img = small.resize((w, h), Image.Resampling.BICUBIC)

        # Frosted cool tint over the blur (alpha follows blur strength).
        tint = Image.new("RGB", (w, h), TINT)
        img = Image.blend(img, tint, _tint_alpha() / 255.0)

        data = img.tobytes("raw", "RGB")
        q = QImage(data, w, h, w * 3, QImage.Format.Format_RGB888)
        self.img = q.copy()  # detach from the Python bytes buffer
        self.ok = True

    def set_raw(self, raw: Image.Image | None, ox: int, oy: int, w: int, h: int) -> None:
        """Testing/preview hook: install a raw capture directly (no screen grab)."""
        self._key = None
        self._raw = raw.convert("RGB") if raw is not None else None
        self._origin = (float(ox), float(oy))
        self._size = (float(w), float(h))
        self._prepare()

    # ---------------------------------------------------------------- painting
    def draw(self, p: QPainter, clip_path, target_rect: QRectF, panel_ox: float, panel_oy: float) -> bool:
        """Paint the blurred backdrop clipped to clip_path, aligned with the screen behind."""
        im = self.img
        if not self.ok or im is None or im.isNull():
            return False
        W, H = self._size
        if W <= 0 or H <= 0:
            return False
        iw, ih = float(im.width()), float(im.height())
        sx = (panel_ox - self._origin[0]) / W * iw
        sy = (panel_oy - self._origin[1]) / H * ih
        sw = target_rect.width() / W * iw
        sh = target_rect.height() / H * ih
        p.save()
        p.setClipPath(clip_path)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawImage(target_rect, im, QRectF(sx, sy, sw, sh))
        p.restore()
        return True
