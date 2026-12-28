#!/usr/bin/env python3
"""
V6 OI Handout Visual Media Generator
Generates:
  - 48 looping instructional GIFs (960x440, white textbook style, 80KB-320KB)
  - 25 high-res concept infographics (*_concept.jpg, 1280x720, 2x supersampled)
  - 37 crisp algorithm diagrams (*_diagram.png, 1200x640, 2x supersampled)
  - packages/shared-specs/v6/media_manifest.json (covering all 68 nodes)

Strict Visual & Typography Rules:
  - Zero tofu: lines containing any non-ASCII char MUST use Microsoft YaHei
    (msyhbd.ttc / msyh.ttc). Consolas (consolab.ttf / consola.ttf) is used
    ONLY for pure-ASCII code/number strings.
  - Forbidden glyphs (checkmarks, arrows, math symbols, emoji) raise immediately.
    Use crisp Chinese words ("成立", "不成立", "命中!", "跳过") and vector arrows.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "packages" / "shared-specs" / "v6" / "handout_media"
MANIFEST_PATH = REPO_ROOT / "packages" / "shared-specs" / "v6" / "media_manifest.json"
COURSEWARE_PATH = REPO_ROOT / "packages" / "shared-specs" / "v4" / "courseware_68_human.json"

WEB_PREFIX = "/uploads/images/handouts"

FONT_DIR = Path(r"C:\Windows\Fonts")
FONT_MSYH_BOLD = str(FONT_DIR / "msyhbd.ttc")
FONT_MSYH_REG = str(FONT_DIR / "msyh.ttc")
FONT_CONSOLA_BOLD = str(FONT_DIR / "consolab.ttf")
FONT_CONSOLA_REG = str(FONT_DIR / "consola.ttf")

# Pre-approved coordinator files (NEVER overwritten by generator)
COORDINATOR_LOCKED_FILES = {
    "p0_02_var_types_concept.jpg",
    "p0_03_seq_io_concept.jpg",
    "p0_04_operators_concept.jpg",
    "p0_05_branching_concept.jpg",
    "p0_07_storage_flowchart_concept.jpg",
    "p0_08_ascii_cast_concept.jpg",
    "p2_04_binary_search_concept.jpg",
    "p0_02_var_types_anim.gif",
    "p0_05_branching_anim.gif",
    "p2_04_binary_search_anim.gif",
}

# Forbidden Unicode characters that may render as tofu or broken glyphs
FORBIDDEN_CHARS = set(
    "✓✗✔✘✅❌→←↑↓↔↕⇒⇐⇔⟹≤≥≠∞∑∏∈∉∅⊂⊃∪∩∧∨¬∀∃≈≡±√∫∂★☆●○■□▲△▼▽◆◇▶◀🔥💡⚡🎯🚀👍👎🎉✨📌📝"
)

# ---------------------------------------------------------------------------
# Color Palette (Clean White Textbook Theme)
# ---------------------------------------------------------------------------

C = {
    "white": "#FFFFFF",
    "bg": "#FFFFFF",
    "stage": "#F8FAFC",
    "border": "#CBD5E1",
    "border_soft": "#E2E8F0",
    "ink": "#0F172A",
    "sub": "#334155",
    "muted": "#64748B",
    "faint": "#94A3B8",
    "gray_bg": "#F1F5F9",
    "gray_bd": "#CBD5E1",
    "blue": "#2563EB",
    "blue_dk": "#1D4ED8",
    "blue_bg": "#EFF6FF",
    "blue_bd": "#93C5FD",
    "green": "#059669",
    "green_dk": "#047857",
    "green_bg": "#ECFDF5",
    "green_bd": "#6EE7B7",
    "amber": "#D97706",
    "amber_dk": "#B45309",
    "amber_bg": "#FFFBEB",
    "amber_bd": "#FCD34D",
    "red": "#DC2626",
    "red_dk": "#B91C1C",
    "red_bg": "#FEF2F2",
    "red_bd": "#FCA5A5",
    "purple": "#7C3AED",
    "purple_dk": "#6D28D9",
    "purple_bg": "#F5F3FF",
    "purple_bd": "#C4B5FD",
    "cyan": "#0891B2",
    "cyan_bg": "#ECFEFF",
    "cyan_bd": "#67E8F9",
    "indigo": "#4F46E5",
    "indigo_bg": "#EEF2FF",
    "indigo_bd": "#A5B4FC",
    "dark": "#0F172A",
    "dark2": "#1E293B",
    "dark_hi": "#1E3A8A",
    "dark_hi_bd": "#38BDF8",
    "dark_text": "#F8FAFC",
    "dark_sub": "#94A3B8",
    "sky": "#38BDF8",
    "emerald_lt": "#34D399",
    "amber_lt": "#FBBF24",
    "rose_lt": "#FB7185",
}

THEMES = {
    "blue": (C["blue_bg"], C["blue_bd"], C["blue"]),
    "green": (C["green_bg"], C["green_bd"], C["green"]),
    "amber": (C["amber_bg"], C["amber_bd"], C["amber"]),
    "red": (C["red_bg"], C["red_bd"], C["red"]),
    "purple": (C["purple_bg"], C["purple_bd"], C["purple"]),
    "cyan": (C["cyan_bg"], C["cyan_bd"], C["cyan"]),
    "indigo": (C["indigo_bg"], C["indigo_bd"], C["indigo"]),
    "gray": (C["gray_bg"], C["gray_bd"], C["muted"]),
    "white": (C["white"], C["border"], C["ink"]),
}

# ---------------------------------------------------------------------------
# Font Cache & Strict Zero-Tofu Text Helpers
# ---------------------------------------------------------------------------

_FONT_CACHE: Dict[Tuple[str, int], ImageFont.FreeTypeFont] = {}


def assert_safe_text(text: str) -> str:
    s = str(text)
    for ch in s:
        if ch in FORBIDDEN_CHARS or ord(ch) >= 0x1F000:
            raise ValueError(f"Forbidden/tofu-risk glyph {repr(ch)} (U+{ord(ch):04X}) in text: {s!r}")
    return s


def is_pure_ascii(text: str) -> bool:
    return all(ord(ch) < 128 for ch in text)


def get_font(text: str, size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    assert_safe_text(text)
    if mono and is_pure_ascii(text):
        path = FONT_CONSOLA_BOLD if bold else FONT_CONSOLA_REG
    else:
        path = FONT_MSYH_BOLD if bold else FONT_MSYH_REG
    key = (path, max(8, int(size)))
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(path, key[1])
    return _FONT_CACHE[key]


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> Tuple[int, int]:
    if not text:
        return (0, 0)
    bbox = draw.textbbox((0, 0), text, font=font)
    return (bbox[2] - bbox[0], bbox[3] - bbox[1])


def fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_w: float,
    size: int,
    min_size: int = 10,
    bold: bool = False,
    mono: bool = False,
) -> ImageFont.FreeTypeFont:
    assert_safe_text(text)
    cur = int(size)
    while cur > min_size:
        f = get_font(text, cur, bold=bold, mono=mono)
        w, _ = text_size(draw, text, f)
        if w <= max_w:
            return f
        cur -= 1
    return get_font(text, min_size, bold=bold, mono=mono)


def draw_text_left(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    size: int,
    fill: str = C["ink"],
    bold: bool = False,
    mono: bool = False,
    max_w: Optional[float] = None,
    min_size: int = 10,
    vcenter_h: Optional[float] = None,
) -> int:
    assert_safe_text(text)
    if max_w is not None:
        f = fit_font(draw, text, max_w, size, min_size=min_size, bold=bold, mono=mono)
    else:
        f = get_font(text, size, bold=bold, mono=mono)
    bbox = draw.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    ty = y
    if vcenter_h is not None:
        ty = y + (vcenter_h - th) / 2 - bbox[1]
    else:
        ty = y - bbox[1]
    draw.text((x - bbox[0], ty), text, font=f, fill=fill)
    return tw


def draw_text_center(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    size: int,
    fill: str = C["ink"],
    bold: bool = False,
    mono: bool = False,
    max_w: Optional[float] = None,
    min_size: int = 10,
) -> int:
    assert_safe_text(text)
    if max_w is not None:
        f = fit_font(draw, text, max_w, size, min_size=min_size, bold=bold, mono=mono)
    else:
        f = get_font(text, size, bold=bold, mono=mono)
    bbox = draw.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = cx - tw / 2 - bbox[0]
    ty = cy - th / 2 - bbox[1]
    draw.text((tx, ty), text, font=f, fill=fill)
    return tw


def draw_wrapped(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    max_w: float,
    text: str,
    size: int,
    fill: str = C["sub"],
    bold: bool = False,
    mono: bool = False,
    line_gap: int = 6,
    max_lines: int = 6,
    center: bool = False,
) -> float:
    assert_safe_text(text)
    f = get_font(text, size, bold=bold, mono=mono)
    lines: List[str] = []
    for para in text.split("\n"):
        cur = ""
        for ch in para:
            cand = cur + ch
            w, _ = text_size(draw, cand, f)
            if w > max_w and cur:
                lines.append(cur)
                cur = ch
            else:
                cur = cand
        if cur:
            lines.append(cur)
    lines = lines[:max_lines]
    cur_y = y
    sample_bbox = draw.textbbox((0, 0), "测试Ag", font=f)
    line_h = sample_bbox[3] - sample_bbox[1]
    for ln in lines:
        if center:
            draw_text_center(draw, x + max_w / 2, cur_y + line_h / 2, ln, size, fill=fill, bold=bold, mono=mono)
        else:
            draw_text_left(draw, x, cur_y, ln, size, fill=fill, bold=bold, mono=mono)
        cur_y += line_h + line_gap
    return cur_y


# ---------------------------------------------------------------------------
# Vector Drawing Primitives (Scale-Aware for 2x Supersampling)
# ---------------------------------------------------------------------------

def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def rrect(
    draw: ImageDraw.ImageDraw,
    box: Tuple[float, float, float, float],
    radius: float = 12,
    fill: Optional[str] = C["white"],
    outline: Optional[str] = C["border"],
    width: int = 2,
) -> None:
    x0, y0, x1, y1 = box
    r = max(1, min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fill, outline=outline, width=width)


def pill(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    text: str,
    size: int = 14,
    fill: str = C["blue_bg"],
    outline: Optional[str] = C["blue_bd"],
    text_color: str = C["blue"],
    bold: bool = True,
    mono: bool = False,
    radius: Optional[float] = None,
    width: int = 2,
) -> None:
    rad = radius if radius is not None else (y1 - y0) / 2
    rrect(draw, (x0, y0, x1, y1), radius=rad, fill=fill, outline=outline, width=width)
    draw_text_center(
        draw,
        (x0 + x1) / 2,
        (y0 + y1) / 2,
        text,
        size=size,
        fill=text_color,
        bold=bold,
        mono=mono,
        max_w=(x1 - x0) - 10,
        min_size=9,
    )


def draw_arrow(
    draw: ImageDraw.ImageDraw,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: str = C["blue"],
    width: int = 3,
    head_len: float = 12,
    head_w: float = 8,
    dashed: bool = False,
) -> None:
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    sx2, sy2 = x2 - ux * (head_len * 0.72), y2 - uy * (head_len * 0.72)
    if dashed:
        draw_dashed_line(draw, x1, y1, sx2, sy2, color=color, width=width, dash=8, gap=6)
    else:
        draw.line([(x1, y1), (sx2, sy2)], fill=color, width=width)
    px, py = -uy, ux
    tip = (x2, y2)
    left = (x2 - ux * head_len + px * (head_w / 2), y2 - uy * head_len + py * (head_w / 2))
    right = (x2 - ux * head_len - px * (head_w / 2), y2 - uy * head_len - py * (head_w / 2))
    draw.polygon([tip, left, right], fill=color)


def draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: str = C["muted"],
    width: int = 2,
    dash: float = 8,
    gap: float = 6,
) -> None:
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(pos + dash, dist)
        draw.line(
            [(x1 + ux * pos, y1 + uy * pos), (x1 + ux * end, y1 + uy * end)],
            fill=color,
            width=width,
        )
        pos += dash + gap


def draw_curved_arrow(
    draw: ImageDraw.ImageDraw,
    x1: float,
    y1: float,
    cx: float,
    cy: float,
    x2: float,
    y2: float,
    color: str = C["blue"],
    width: int = 3,
    head_len: float = 11,
    head_w: float = 8,
    steps: int = 24,
) -> None:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1 - t
        px = mt * mt * x1 + 2 * mt * t * cx + t * t * x2
        py = mt * mt * y1 + 2 * mt * t * cy + t * t * y2
        pts.append((px, py))
    draw.line(pts[:-1], fill=color, width=width, joint="curve")
    lx, ly = pts[-3]
    draw_arrow(draw, lx, ly, x2, y2, color=color, width=width, head_len=head_len, head_w=head_w)


def draw_node(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    label: str,
    fill: str = C["white"],
    outline: str = C["blue"],
    text_color: str = C["ink"],
    width: int = 3,
    size: int = 18,
    mono: bool = True,
) -> None:
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=outline, width=width)
    draw_text_center(draw, cx, cy, label, size=size, fill=text_color, bold=True, mono=mono, max_w=r * 1.75)


def draw_var_box(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    w: float,
    h: float,
    tag: str,
    val: str,
    theme: str = "blue",
    tag_size: int = 13,
    val_size: int = 28,
    highlight: bool = False,
    ss: float = 1.0,
) -> None:
    bg, bd, fg = THEMES[theme]
    x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
    rrect(draw, (x0, y0, x1, y1), radius=14 * ss, fill=bg, outline=fg if highlight else bd, width=max(1, int(round((3.5 if highlight else 2) * ss))))
    char_w = (10 if is_pure_ascii(tag) else 15) * ss
    tw = min(w * 0.92, max(76 * ss, len(tag) * char_w + 26 * ss))
    th = 14 * ss
    pill(draw, cx - tw / 2, y0 - th, cx + tw / 2, y0 + th, tag, size=tag_size, fill=fg, outline=None, text_color=C["white"], mono=is_pure_ascii(tag))
    draw_text_center(draw, cx, cy + 7 * ss, val, size=val_size, fill=C["ink"], bold=True, mono=is_pure_ascii(val), max_w=w - 16 * ss)


# ---------------------------------------------------------------------------
# GIF Base Layout Engine (960x440 exact, rendered at 2x=1920x880 then LANCZOS)
# ---------------------------------------------------------------------------

GIF_W, GIF_H = 960, 440
GIF_SS = 2  # 2x supersampling for crisp textbook rendering


class GifFrame:
    """Wrapper providing logical 960x440 coordinates rendered cleanly at 2x."""

    def __init__(self, badge: str, title: str, subtitle: str, badge_theme: str = "blue", layout: str = "bottom"):
        self.ss = GIF_SS
        self.img = Image.new("RGB", (GIF_W * self.ss, GIF_H * self.ss), C["white"])
        self.raw_draw = ImageDraw.Draw(self.img)
        self.layout = layout
        # Outer white textbook card
        self.rrect((6, 6, 954, 434), radius=16, fill=C["white"], outline=C["border"], width=2)
        # Badge pill
        bg, bd, fg = THEMES.get(badge_theme, THEMES["blue"])
        self.pill(22, 18, 114, 46, badge, size=14, fill=bg, outline=bd, text_color=fg, radius=8, width=1.5)
        # Title
        self.text_left(126, 17, title, size=22, fill=C["ink"], bold=True, max_w=810, min_size=15)
        # Step subtitle
        self.text_left(24, 54, subtitle, size=14, fill=C["sub"], bold=False, max_w=912, min_size=11)
        # Stage container
        if layout == "bottom":
            self.rrect((22, 84, 938, 344), radius=14, fill=C["stage"], outline=C["border_soft"], width=1.5)
        elif layout == "split":
            self.rrect((22, 84, 534, 418), radius=14, fill=C["stage"], outline=C["border_soft"], width=1.5)
        elif layout == "wide_split":
            self.rrect((22, 84, 594, 418), radius=14, fill=C["stage"], outline=C["border_soft"], width=1.5)
        elif layout == "full":
            self.rrect((22, 84, 938, 418), radius=14, fill=C["stage"], outline=C["border_soft"], width=1.5)

    def _s(self, v: float) -> float:
        return v * self.ss

    def _sb(self, box: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        return (box[0] * self.ss, box[1] * self.ss, box[2] * self.ss, box[3] * self.ss)

    def rrect(self, box, radius=10, fill=C["white"], outline=C["border"], width=2):
        rrect(self.raw_draw, self._sb(box), radius=self._s(radius), fill=fill, outline=outline, width=max(1, int(round(width * self.ss))))

    def rect(self, box, fill=None, outline=None, width=1):
        self.raw_draw.rectangle(self._sb(box), fill=fill, outline=outline, width=max(1, int(round(width * self.ss))))

    def circle(self, cx, cy, r, fill=C["white"], outline=C["blue"], width=2):
        self.raw_draw.ellipse(
            [self._s(cx - r), self._s(cy - r), self._s(cx + r), self._s(cy + r)],
            fill=fill,
            outline=outline,
            width=max(1, int(round(width * self.ss))),
        )

    def line(self, x1, y1, x2, y2, fill=C["border"], width=2):
        self.raw_draw.line([(self._s(x1), self._s(y1)), (self._s(x2), self._s(y2))], fill=fill, width=max(1, int(round(width * self.ss))))

    def dashed(self, x1, y1, x2, y2, color=C["muted"], width=2, dash=7, gap=5):
        draw_dashed_line(
            self.raw_draw,
            self._s(x1), self._s(y1), self._s(x2), self._s(y2),
            color=color, width=max(1, int(round(width * self.ss))), dash=self._s(dash), gap=self._s(gap),
        )

    def poly(self, pts, fill=None, outline=None):
        spts = [(self._s(x), self._s(y)) for x, y in pts]
        self.raw_draw.polygon(spts, fill=fill, outline=outline)

    def arrow(self, x1, y1, x2, y2, color=C["blue"], width=2.5, head_len=11, head_w=7.5, dashed=False):
        draw_arrow(
            self.raw_draw,
            self._s(x1), self._s(y1), self._s(x2), self._s(y2),
            color=color, width=max(1, int(round(width * self.ss))),
            head_len=self._s(head_len), head_w=self._s(head_w), dashed=dashed,
        )

    def curved_arrow(self, x1, y1, cx, cy, x2, y2, color=C["blue"], width=2.5, head_len=10, head_w=7):
        draw_curved_arrow(
            self.raw_draw,
            self._s(x1), self._s(y1), self._s(cx), self._s(cy), self._s(x2), self._s(y2),
            color=color, width=max(1, int(round(width * self.ss))),
            head_len=self._s(head_len), head_w=self._s(head_w),
        )

    def pill(self, x0, y0, x1, y1, text, size=13, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"], bold=True, mono=False, radius=None, width=1.5):
        pill(
            self.raw_draw,
            self._s(x0), self._s(y0), self._s(x1), self._s(y1),
            text, size=int(round(size * self.ss)), fill=fill, outline=outline, text_color=text_color,
            bold=bold, mono=mono, radius=self._s(radius) if radius is not None else None,
            width=max(1, int(round(width * self.ss))),
        )

    def node(self, cx, cy, r, label, fill=C["white"], outline=C["blue"], text_color=C["ink"], width=2.5, size=16, mono=True):
        draw_node(
            self.raw_draw, self._s(cx), self._s(cy), self._s(r), label,
            fill=fill, outline=outline, text_color=text_color,
            width=max(1, int(round(width * self.ss))), size=int(round(size * self.ss)), mono=mono,
        )

    def var_box(self, cx, cy, w, h, tag, val, theme="blue", tag_size=12, val_size=26, highlight=False):
        draw_var_box(
            self.raw_draw, self._s(cx), self._s(cy), self._s(w), self._s(h), tag, val,
            theme=theme, tag_size=int(round(tag_size * self.ss)), val_size=int(round(val_size * self.ss)),
            highlight=highlight, ss=float(self.ss),
        )

    def text_left(self, x, y, text, size=14, fill=C["ink"], bold=False, mono=False, max_w=None, min_size=10, vcenter_h=None):
        draw_text_left(
            self.raw_draw, self._s(x), self._s(y), text, size=int(round(size * self.ss)),
            fill=fill, bold=bold, mono=mono,
            max_w=self._s(max_w) if max_w is not None else None,
            min_size=int(round(min_size * self.ss)),
            vcenter_h=self._s(vcenter_h) if vcenter_h is not None else None,
        )

    def text_center(self, cx, cy, text, size=14, fill=C["ink"], bold=False, mono=False, max_w=None, min_size=10):
        draw_text_center(
            self.raw_draw, self._s(cx), self._s(cy), text, size=int(round(size * self.ss)),
            fill=fill, bold=bold, mono=mono,
            max_w=self._s(max_w) if max_w is not None else None,
            min_size=int(round(min_size * self.ss)),
        )

    def bottom_bar(self, line1: str, line2: str, step: int, total: int):
        self.rrect((22, 354, 938, 418), radius=12, fill=C["dark"], outline=None, width=0)
        dots_w = max(0, total * 14 + 16)
        max_text_w = 886 - dots_w
        self.text_left(38, 363, line1, size=14, fill=C["dark_text"], bold=True, mono=is_pure_ascii(line1), max_w=max_text_w, min_size=11)
        self.text_left(38, 390, line2, size=13, fill=C["sky"], bold=True, mono=is_pure_ascii(line2), max_w=max_text_w, min_size=10)
        # Step indicator dots on right
        start_x = 922 - (total - 1) * 14
        for i in range(total):
            col = C["sky"] if i == step else "#334155"
            r = 4.5 if i == step else 3.5
            self.circle(start_x + i * 14, 386, r, fill=col, outline=None, width=0)

    def code_panel(self, header: str, lines: Sequence[Tuple[str, str]], active_idx: int, step: int, total: int, x0: float = 550):
        self.rrect((x0, 84, 938, 418), radius=14, fill=C["dark"], outline=None, width=0)
        self.text_left(x0 + 18, 98, header, size=15, fill="#94A3B8", bold=True, max_w=920 - x0)
        n = len(lines)
        avail_h = 258
        row_h = min(62, avail_h / max(1, n))
        top_y = 130
        pw = 938 - x0
        for i, (code, comment) in enumerate(lines):
            ry = top_y + i * row_h
            is_act = (i == active_idx)
            if is_act:
                self.rrect((x0 + 10, ry - 4, 928, ry + row_h - 8), radius=9, fill=C["dark_hi"], outline=C["dark_hi_bd"], width=1.8)
            self.text_left(x0 + 20, ry + 4, str(i + 1), size=13, fill="#64748B", bold=True, mono=True)
            self.text_left(
                x0 + 42, ry + 3, code, size=13,
                fill=C["white"] if is_act else "#CBD5E1",
                bold=True, mono=is_pure_ascii(code), max_w=pw - 56, min_size=10,
            )
            if comment:
                self.text_left(
                    x0 + 42, ry + 24, comment, size=11.5,
                    fill=C["emerald_lt"] if is_act else "#64748B",
                    bold=False, max_w=pw - 56, min_size=9,
                )
        # Progress dots at bottom of panel
        cx_mid = (x0 + 938) / 2
        dot_gap = 16
        start_x = cx_mid - (total - 1) * dot_gap / 2
        for i in range(total):
            col = C["sky"] if i == step else "#334155"
            self.circle(start_x + i * dot_gap, 400, 4.5 if i == step else 3.5, fill=col, outline=None, width=0)

    def render(self) -> Image.Image:
        return self.img.resize((GIF_W, GIF_H), Image.Resampling.LANCZOS)


# ---------------------------------------------------------------------------
# GIF Quantization & File-Size Guard (target 80KB - 320KB)
# ---------------------------------------------------------------------------

def _quantize_frames(frames: List[Image.Image], colors: int = 256) -> List[Image.Image]:
    """Quantize all frames to a unified crisp adaptive palette including start, mid & end frames."""
    if not frames:
        return []
    n = len(frames)
    if n <= 8:
        idxs = list(range(n))
    else:
        idxs = sorted({0, n - 1} | {int(round(i * (n - 1) / 7)) for i in range(8)})
    samples = [frames[i] for i in idxs]
    sw, sh = samples[0].size
    strip = Image.new("RGB", (sw, sh * len(samples)))
    for idx, im in enumerate(samples):
        strip.paste(im, (0, idx * sh))
    pal = strip.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    return [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in frames]


def save_gif(
    frames: List[Image.Image],
    durations: List[int],
    out_path: Path,
    min_kb: float = 80.0,
    max_kb: float = 320.0,
) -> float:
    assert len(frames) == len(durations) and len(frames) >= 2
    out_path.parent.mkdir(parents=True, exist_ok=True)

    def _write(fr: List[Image.Image], du: List[int], cols: int, opt: bool, disp: int = 1) -> float:
        q = _quantize_frames(fr, colors=cols)
        q[0].save(
            out_path,
            save_all=True,
            append_images=q[1:],
            duration=du,
            loop=0,
            optimize=opt,
            disposal=disp,
        )
        return out_path.stat().st_size / 1024.0

    # Pass 1: crisp 256-color delta-optimized GIF (disposal=1 preserves background cleanly)
    kb = _write(frames, durations, cols=256, opt=True, disp=1)

    # Pass 2: if oversized (> max_kb), step down palette colors
    if kb > max_kb:
        for cols in (128, 96, 64, 48, 32):
            kb = _write(frames, durations, cols=cols, opt=True, disp=1)
            if kb <= max_kb:
                break

    # Pass 3: still oversized? thin intermediate short (<200ms) tween frames while keeping total timing
    if kb > max_kb:
        cur_f, cur_d = list(frames), list(durations)
        for _ in range(3):
            f2, d2 = [], []
            skip = False
            for fr, du in zip(cur_f, cur_d):
                if du < 200 and skip and len(f2) > 0:
                    d2[-1] += du
                    skip = False
                else:
                    f2.append(fr)
                    d2.append(du)
                    if du < 200:
                        skip = True
            cur_f, cur_d = f2, d2
            kb = _write(cur_f, cur_d, cols=64, opt=True, disp=1)
            if kb <= max_kb:
                break

    # Pass 4: if ultra-compressed (< min_kb), try full-frame encoding if it fits <= max_kb
    if kb < min_kb:
        tmp_path = out_path.with_suffix(".tmp.gif")
        q = _quantize_frames(frames, colors=256)
        q[0].save(
            tmp_path,
            save_all=True,
            append_images=q[1:],
            duration=durations,
            loop=0,
            optimize=False,
            disposal=1,
        )
        kb2 = tmp_path.stat().st_size / 1024.0
        if min_kb <= kb2 <= max_kb:
            tmp_path.replace(out_path)
            kb = kb2
        else:
            tmp_path.unlink(missing_ok=True)

    return kb


def add_tween_sequence(
    frames: List[Image.Image],
    durations: List[int],
    render_fn: Callable[[float], Image.Image],
    steps: int = 5,
    frame_ms: int = 75,
    hold_ms: int = 1100,
) -> None:
    """Append smooth interpolated transition frames followed by a readable hold frame."""
    for i in range(steps):
        t = ease(i / max(1, steps - 1)) if steps > 1 else 1.0
        frames.append(render_fn(t))
        durations.append(hold_ms if i == steps - 1 else frame_ms)


# ---------------------------------------------------------------------------
# Static Canvas Engines (2x Supersampled for Print-Sharp Infographics)
# ---------------------------------------------------------------------------

class StaticCanvas:
    """2x supersampled logical canvas for 1280x720 concept JPG & 1200x640 diagram PNG."""

    def __init__(self, width: int, height: int, ss: int = 2, bg: str = C["white"]):
        self.w = width
        self.h = height
        self.ss = ss
        self.img = Image.new("RGB", (width * ss, height * ss), bg)
        self.raw_draw = ImageDraw.Draw(self.img)

    def _s(self, v: float) -> float:
        return v * self.ss

    def _sb(self, box):
        return (box[0] * self.ss, box[1] * self.ss, box[2] * self.ss, box[3] * self.ss)

    def rrect(self, box, radius=14, fill=C["white"], outline=C["border"], width=2):
        rrect(self.raw_draw, self._sb(box), radius=self._s(radius), fill=fill, outline=outline, width=max(1, int(round(width * self.ss))))

    def rect(self, box, fill=None, outline=None, width=1):
        self.raw_draw.rectangle(self._sb(box), fill=fill, outline=outline, width=max(1, int(round(width * self.ss))))

    def circle(self, cx, cy, r, fill=C["white"], outline=C["blue"], width=2):
        self.raw_draw.ellipse(
            [self._s(cx - r), self._s(cy - r), self._s(cx + r), self._s(cy + r)],
            fill=fill, outline=outline, width=max(1, int(round(width * self.ss))),
        )

    def line(self, x1, y1, x2, y2, fill=C["border"], width=2):
        self.raw_draw.line([(self._s(x1), self._s(y1)), (self._s(x2), self._s(y2))], fill=fill, width=max(1, int(round(width * self.ss))))

    def dashed(self, x1, y1, x2, y2, color=C["muted"], width=2, dash=8, gap=6):
        draw_dashed_line(
            self.raw_draw, self._s(x1), self._s(y1), self._s(x2), self._s(y2),
            color=color, width=max(1, int(round(width * self.ss))), dash=self._s(dash), gap=self._s(gap),
        )

    def poly(self, pts, fill=None, outline=None):
        self.raw_draw.polygon([(self._s(x), self._s(y)) for x, y in pts], fill=fill, outline=outline)

    def arrow(self, x1, y1, x2, y2, color=C["blue"], width=3, head_len=13, head_w=9, dashed=False):
        draw_arrow(
            self.raw_draw, self._s(x1), self._s(y1), self._s(x2), self._s(y2),
            color=color, width=max(1, int(round(width * self.ss))),
            head_len=self._s(head_len), head_w=self._s(head_w), dashed=dashed,
        )

    def curved_arrow(self, x1, y1, cx, cy, x2, y2, color=C["blue"], width=3, head_len=12, head_w=8):
        draw_curved_arrow(
            self.raw_draw, self._s(x1), self._s(y1), self._s(cx), self._s(cy), self._s(x2), self._s(y2),
            color=color, width=max(1, int(round(width * self.ss))),
            head_len=self._s(head_len), head_w=self._s(head_w),
        )

    def pill(self, x0, y0, x1, y1, text, size=15, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"], bold=True, mono=False, radius=None, width=2):
        pill(
            self.raw_draw, self._s(x0), self._s(y0), self._s(x1), self._s(y1),
            text, size=int(round(size * self.ss)), fill=fill, outline=outline, text_color=text_color,
            bold=bold, mono=mono, radius=self._s(radius) if radius is not None else None,
            width=max(1, int(round(width * self.ss))),
        )

    def node(self, cx, cy, r, label, fill=C["white"], outline=C["blue"], text_color=C["ink"], width=3, size=18, mono=True):
        draw_node(
            self.raw_draw, self._s(cx), self._s(cy), self._s(r), label,
            fill=fill, outline=outline, text_color=text_color,
            width=max(1, int(round(width * self.ss))), size=int(round(size * self.ss)), mono=mono,
        )

    def text_left(self, x, y, text, size=16, fill=C["ink"], bold=False, mono=False, max_w=None, min_size=11, vcenter_h=None):
        draw_text_left(
            self.raw_draw, self._s(x), self._s(y), text, size=int(round(size * self.ss)),
            fill=fill, bold=bold, mono=mono,
            max_w=self._s(max_w) if max_w is not None else None,
            min_size=int(round(min_size * self.ss)),
            vcenter_h=self._s(vcenter_h) if vcenter_h is not None else None,
        )

    def text_center(self, cx, cy, text, size=16, fill=C["ink"], bold=False, mono=False, max_w=None, min_size=11):
        draw_text_center(
            self.raw_draw, self._s(cx), self._s(cy), text, size=int(round(size * self.ss)),
            fill=fill, bold=bold, mono=mono,
            max_w=self._s(max_w) if max_w is not None else None,
            min_size=int(round(min_size * self.ss)),
        )

    def wrapped(self, x, y, max_w, text, size=15, fill=C["sub"], bold=False, mono=False, line_gap=6, max_lines=6, center=False):
        return draw_wrapped(
            self.raw_draw, self._s(x), self._s(y), self._s(max_w), text,
            size=int(round(size * self.ss)), fill=fill, bold=bold, mono=mono,
            line_gap=int(round(line_gap * self.ss)), max_lines=max_lines, center=center,
        ) / self.ss

    def save_jpg(self, path: Path, quality: int = 92) -> float:
        path.parent.mkdir(parents=True, exist_ok=True)
        out = self.img.resize((self.w, self.h), Image.Resampling.LANCZOS)
        out.save(path, format="JPEG", quality=quality, subsampling=0)
        return path.stat().st_size / 1024.0

    def save_png(self, path: Path) -> float:
        path.parent.mkdir(parents=True, exist_ok=True)
        out = self.img.resize((self.w, self.h), Image.Resampling.LANCZOS)
        out.save(path, format="PNG", optimize=True)
        return path.stat().st_size / 1024.0


def new_concept_canvas(title: str, subtitle: str, takeaway: str) -> StaticCanvas:
    """1280x720 clean white textbook concept infographic harmonizing with Nano Banana style."""
    cv = StaticCanvas(1280, 720, ss=2, bg=C["white"])
    cv.text_center(640, 56, title, size=38, fill=C["ink"], bold=True, max_w=1160)
    cv.text_center(640, 102, subtitle, size=19, fill=C["muted"], bold=False, max_w=1140)
    # Soft bottom takeaway pill
    cv.rrect((120, 636, 1160, 690), radius=14, fill=C["gray_bg"], outline=C["border_soft"], width=1.5)
    cv.text_center(640, 663, takeaway, size=18, fill=C["sub"], bold=True, max_w=1000)
    return cv


def new_diagram_canvas(badge: str, title: str, complexity: str, takeaway: str, theme: str = "blue") -> StaticCanvas:
    """1200x640 crisp algorithm architecture diagram card."""
    cv = StaticCanvas(1200, 640, ss=2, bg=C["white"])
    cv.rrect((10, 10, 1190, 630), radius=20, fill=C["white"], outline=C["border"], width=2)
    bg, bd, fg = THEMES.get(theme, THEMES["blue"])
    cv.pill(32, 28, 178, 60, badge, size=15, fill=bg, outline=bd, text_color=fg, radius=10)
    cv.text_left(194, 29, title, size=26, fill=C["ink"], bold=True, max_w=760)
    if complexity:
        cv.pill(968, 28, 1168, 60, complexity, size=14, fill=C["dark"], outline=None, text_color=C["sky"], radius=10, mono=is_pure_ascii(complexity))
    cv.rrect((30, 78, 1170, 548), radius=16, fill=C["stage"], outline=C["border_soft"], width=1.5)
    cv.rrect((30, 562, 1170, 612), radius=12, fill=C["dark"], outline=None, width=0)
    cv.text_center(600, 587, takeaway, size=16, fill=C["dark_text"], bold=True, max_w=1110)
    return cv



# ===========================================================================
# PART 2: PHASE 0 & PHASE 1 ANIMATED GIF GENERATORS (19 bespoke animators)
# ===========================================================================

GIF_ANIMATORS: Dict[str, Callable[[], Tuple[List[Image.Image], List[int]]]] = {}


def register_gif(node_code: str):
    def dec(fn):
        GIF_ANIMATORS[node_code] = fn
        return fn
    return dec


# 1. p0_01_computer_env: C++ 代码编译运行四步流水线
@register_gif("p0_01_computer_env")
def anim_p0_01() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    stages = [
        ("1. 编写源码", "main.cpp", "人类能看懂的 C++ 文字", "blue"),
        ("2. 编译器翻译", "g++ 编译", "检查语法并译成 0/1 指令", "purple"),
        ("3. 可执行程序", "main.exe", "电脑能直接跑的机器码", "amber"),
        ("4. 运行输出", "Hello, OI!", "黑框屏幕打印出结果", "green"),
    ]
    xs = [132, 358, 584, 810]
    subs = [
        "第 1 步：把 C++ 代码敲进 main.cpp 源文件，保存好。",
        "第 2 步：交给 g++ 编译器，一键把英文代码翻译成机器码。",
        "第 3 步：生成可执行文件 main.exe（就像装好电池的机器人）。",
        "第 4 步：双击/运行程序，屏幕立刻输出 Hello, OI! 完成！",
    ]
    bars = [
        ("源码文件: main.cpp", 'cout << "Hello, OI!" << endl;  // 准备交给编译器'),
        ("编译命令: g++ main.cpp -o main.exe", "语法检查通过! 正在翻译成电脑能懂的 0/1 机器指令..."),
        ("生成产物: main.exe (可执行程序)", "翻译成功! 现在不需要重新写代码，直接运行即可"),
        ("运行结果: ./main.exe", '屏幕输出: Hello, OI!   (程序正常结束 return 0;)'),
    ]

    def draw_scene(step: int, t: float) -> Image.Image:
        f = GifFrame("动态演示", "C++ 程序从写完到跑起来：编译运行流水线", subs[step], "blue", "bottom")
        # Connectors
        for i in range(3):
            x1 = xs[i] + 84
            x2 = xs[i + 1] - 84
            col = C["blue"] if i < step else C["border"]
            f.arrow(x1, 212, x2, 212, color=col, width=3.2 if i < step else 2.2)
        # Cards
        for i, (top, mid, desc, th) in enumerate(stages):
            cx = xs[i]
            active = (i == step)
            done = (i < step)
            bg, bd, fg = THEMES[th]
            fill = bg if (active or done) else C["white"]
            outline = fg if active else (bd if done else C["border"])
            w = 3.5 if active else 1.8
            y_off = -6 * (1 - abs(2 * t - 1)) if active else 0
            f.rrect((cx - 82, 134 + y_off, cx + 82, 290 + y_off), radius=14, fill=fill, outline=outline, width=w)
            f.pill(cx - 64, 146 + y_off, cx + 64, 174 + y_off, top, size=12, fill=fg if active else bg, outline=None if active else bd, text_color=C["white"] if active else fg)
            f.rrect((cx - 68, 188 + y_off, cx + 68, 234 + y_off), radius=8, fill=C["dark"] if i in (0, 3) else C["white"], outline=bd, width=1.2)
            f.text_center(cx, 211 + y_off, mid, size=15, fill=C["emerald_lt"] if i == 3 else (C["sky"] if i == 0 else fg), bold=True, mono=is_pure_ascii(mid), max_w=126)
            f.text_center(cx, 260 + y_off, desc, size=11.5, fill=C["sub"] if (active or done) else C["muted"], max_w=148)
        # Moving glowing packet on transition
        if step > 0 and t < 0.99:
            px = lerp(xs[step - 1] + 84, xs[step] - 84, t)
            f.circle(px, 212, 11, fill=C["blue"], outline=C["white"], width=2)
            f.text_center(px, 212, "01", size=9, fill=C["white"], bold=True, mono=True)
        # Bottom status badge
        if step == 3 and t > 0.7:
            f.pill(748, 304, 872, 332, "运行成功!", size=13, fill=C["green"], outline=None, text_color=C["white"])
        f.bottom_bar(bars[step][0], bars[step][1], step, 4)
        return f.render()

    for s in range(4):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s > 0 else 4, frame_ms=70, hold_ms=1150)
    return frames, durs


# 2. p0_03_seq_io: cin >> 数据流进盒子 -> 计算 -> cout << 流出屏幕
@register_gif("p0_03_seq_io")
def anim_p0_03() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    code_lines = [
        ("int a, b;", "// 准备两个空整数盒子"),
        ("cin >> a >> b;", "// 键盘输入 12 和 30 滑进盒子"),
        ("int ans = a + b;", "// 把两盒里的数加起来放进 ans"),
        ("cout << ans;", "// 把结果 42 送到屏幕显示"),
    ]
    subs = [
        "第 1 步：声明 int a, b; 桌面上摆好两个空盒子等待数据。",
        "第 2 步：cin >> a >> b; 箭头指向右边，把 12 装进 a、30 装进 b！",
        "第 3 步：顺着程序往下走，计算 a + b = 42 存入 ans 盒子。",
        "第 4 步：cout << ans; 箭头指向屏幕，把 42 送出并打印出来！",
    ]

    def draw_scene(step: int, t: float) -> Image.Image:
        f = GifFrame("动态演示", "顺序结构：cin >> 装进盒子，cout << 送出屏幕", subs[step], "green", "split")
        # Keyboard box (top-left)
        f.rrect((42, 108, 170, 174), radius=12, fill=C["blue_bg"], outline=C["blue_bd"], width=2)
        f.text_center(106, 128, "键盘输入 cin", size=13, fill=C["blue"], bold=True)
        f.text_center(106, 154, "12   30", size=16, fill=C["ink"], bold=True, mono=True)
        # Arrow keyboard -> boxes
        f.arrow(174, 141, 224, 141, color=C["blue"] if step >= 1 else C["border"], width=3)
        # Boxes a and b
        va = "12" if (step > 1 or (step == 1 and t > 0.65)) else "?"
        vb = "30" if (step > 1 or (step == 1 and t > 0.85)) else "?"
        f.var_box(286, 148, 108, 76, "int a", va, "blue", val_size=26, highlight=(step == 1))
        f.var_box(436, 148, 108, 76, "int b", vb, "purple", val_size=26, highlight=(step == 1))
        # Moving tokens in step 1
        if step == 1 and t < 0.85:
            p1x = lerp(130, 286, min(1.0, t / 0.65))
            p1y = lerp(154, 148, min(1.0, t / 0.65))
            f.circle(p1x, p1y, 18, fill=C["blue"], outline=C["white"], width=2)
            f.text_center(p1x, p1y, "12", size=14, fill=C["white"], bold=True, mono=True)
        if step == 1 and 0.25 < t < 0.95:
            u = min(1.0, (t - 0.25) / 0.6)
            p2x = lerp(150, 436, u)
            p2y = lerp(154, 148, u) - 26 * math.sin(math.pi * u)
            f.circle(p2x, p2y, 18, fill=C["purple"], outline=C["white"], width=2)
            f.text_center(p2x, p2y, "30", size=14, fill=C["white"], bold=True, mono=True)

        # Down arrows into ans box
        f.arrow(286, 192, 336, 240, color=C["amber"] if step >= 2 else C["border"], width=2.5)
        f.arrow(436, 192, 386, 240, color=C["amber"] if step >= 2 else C["border"], width=2.5)
        vans = "42" if (step > 2 or (step == 2 and t > 0.7)) else "?"
        f.var_box(361, 284, 128, 74, "int ans", vans, "amber", val_size=26, highlight=(step == 2))
        if step == 2:
            f.pill(160, 266, 276, 298, "12 + 30 = 42", size=13, fill=C["amber_bg"], outline=C["amber_bd"], text_color=C["amber_dk"], mono=True)

        # Screen box (bottom-left)
        f.arrow(290, 310, 178, 344, color=C["green"] if step >= 3 else C["border"], width=3)
        f.rrect((42, 316, 176, 396), radius=12, fill=C["dark"], outline=C["green"] if step == 3 else C["border"], width=2.5)
        f.text_center(109, 334, "屏幕输出 cout", size=12, fill=C["emerald_lt"], bold=True)
        out_txt = "42" if (step == 3 and t > 0.7) else "_"
        f.text_center(109, 368, out_txt, size=24, fill=C["white"], bold=True, mono=True)
        if step == 3 and t < 0.8:
            u = min(1.0, t / 0.75)
            ox = lerp(340, 118, u)
            oy = lerp(296, 364, u)
            f.circle(ox, oy, 18, fill=C["green"], outline=C["white"], width=2)
            f.text_center(ox, oy, "42", size=14, fill=C["white"], bold=True, mono=True)

        f.code_panel("C++ 顺序执行追踪", code_lines, step, step, 4, x0=550)
        return f.render()

    for s in range(4):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=7 if s >= 1 else 4, frame_ms=75, hold_ms=1150)
    return frames, durs


# 3. p0_04_operators: 整除 / 与取模 % 分糖果 (17颗糖分给5人)
@register_gif("p0_04_operators")
def anim_p0_04() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    subs = [
        "一共 17 颗糖果，准备平均分给 5 个小朋友，每人能拿几颗？还剩几颗？",
        "第 1 轮发糖：每人分 1 颗（发掉 5 颗，桌上还剩 12 颗）。",
        "第 2 轮发糖：每人再分 1 颗（发掉 10 颗，桌上还剩 7 颗）。",
        "第 3 轮发糖：每人再分 1 颗（发掉 15 颗，桌上只剩 2 颗不够再发一轮！）。",
        "结论：整除 17 / 5 = 3（每人拿 3 颗），取模 17 % 5 = 2（剩下的 2 颗）！",
    ]
    bars = [
        ("int total = 17, kids = 5;", "准备计算: total / kids (商) 与 total % kids (余数)"),
        ("发完第 1 轮: 每人 1 颗，剩余 12 颗", "12 >= 5，还能继续平均分！"),
        ("发完第 2 轮: 每人 2 颗，剩余 7 颗", "7 >= 5，还能继续平均分！"),
        ("发完第 3 轮: 每人 3 颗，剩余 2 颗", "2 < 5，不够 5 人分了，停止发糖！"),
        ("17 / 5 == 3 (自动舍去小数)  |  17 % 5 == 2 (余数)", "cout << total / kids << ' ' << total % kids;  // 输出 3 2"),
    ]
    candy_cols = [C["blue"], C["green"], C["purple"], C["amber"], C["cyan"]]

    def draw_scene(step: int, t: float) -> Image.Image:
        f = GifFrame("动态演示", "整除 / 与取模 %：17 颗糖分给 5 个小朋友", subs[step], "amber", "bottom")
        # 5 kid baskets at bottom of stage
        done_rounds = min(3, step if step < 4 else 3)
        prev_rounds = max(0, step - 1) if step in (1, 2, 3) else done_rounds
        # Left pile (remaining candies)
        rem = 17 - done_rounds * 5 if (step == 0 or step == 4 or t > 0.75) else 17 - prev_rounds * 5
        f.rrect((40, 106, 250, 322), radius=14, fill=C["red_bg"] if step == 4 else C["white"], outline=C["red"] if step == 4 else C["border"], width=3 if step == 4 else 1.8)
        f.pill(74, 114, 216, 142, f"桌上剩余: {rem} 颗", size=13, fill=C["red"] if step == 4 else C["amber_bg"], outline=None if step == 4 else C["amber_bd"], text_color=C["white"] if step == 4 else C["amber_dk"])
        # Draw remaining candies in grid (up to 17)
        for idx in range(rem):
            col_i = idx % 5
            row_i = idx // 5
            cx = 68 + col_i * 38
            cy = 166 + row_i * 36
            f.circle(cx, cy, 12, fill=C["red"] if step == 4 else C["amber"], outline=C["white"], width=1.5)
        if step == 4:
            f.pill(60, 272, 230, 306, "17 % 5 = 2 (余数)", size=14, fill=C["red"], outline=None, text_color=C["white"])

        # 5 kids on the right
        for k in range(5):
            kx = 340 + k * 124
            f.rrect((kx - 50, 166, kx + 50, 326), radius=12, fill=C["green_bg"] if step == 4 else C["white"], outline=C["green"] if step == 4 else C["blue_bd"], width=2.5 if step == 4 else 1.8)
            f.pill(kx - 40, 134, kx + 40, 158, f"同学 {k+1}", size=12, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
            shown = done_rounds if (step == 0 or step == 4 or t > 0.75) else prev_rounds
            for r in range(shown):
                f.circle(kx, 298 - r * 36, 12.5, fill=candy_cols[k], outline=C["white"], width=1.5)
            f.text_center(kx, 186, f"{shown} 颗", size=15, fill=C["green_dk"] if step == 4 else C["ink"], bold=True)
            # Flying candy during round distribution
            if step in (1, 2, 3) and t < 0.85:
                u = min(1.0, t / 0.8)
                fx = lerp(180, kx, u)
                fy = lerp(200, 298 - (step - 1) * 36, u) - 35 * math.sin(math.pi * u)
                f.circle(fx, fy, 11, fill=candy_cols[k], outline=C["white"], width=1.5)
        if step == 4:
            f.pill(466, 94, 710, 122, "整除 17 / 5 = 3 (每人 3 颗)", size=14, fill=C["green"], outline=None, text_color=C["white"])
        f.bottom_bar(bars[step][0], bars[step][1], step, 5)
        return f.render()

    for s in range(5):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s in (1, 2, 3) else 4, frame_ms=70, hold_ms=1150)
    return frames, durs


# 4. p0_06_single_loop: for 循环计数器 i=1..5 累加动画
@register_gif("p0_06_single_loop")
def anim_p0_06() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    code_lines = [
        ("int sum = 0;", "// 累加器清零，准备存总和"),
        ("for (int i = 1; i <= 5; i++)", "// 从 1 数到 5，每次 i 加 1"),
        ("    sum += i;", "// 把当前的 i 放进 sum 罐子"),
        ("cout << sum;", "// 循环结束，输出 15"),
    ]
    states = [
        (0, 0, 0, "开始前：先准备 sum = 0 累加罐，准备执行 for 循环。", "准备开始"),
        (1, 1, 2, "第 1 圈：i = 1 <= 5 成立！把 1 加进 sum，sum 变成 1。", "成立: sum = 0 + 1"),
        (2, 3, 2, "第 2 圈：i++ 变成 2 <= 5 成立！把 2 加进 sum，sum 变成 3。", "成立: sum = 1 + 2"),
        (3, 6, 2, "第 3 圈：i++ 变成 3 <= 5 成立！把 3 加进 sum，sum 变成 6。", "成立: sum = 3 + 3"),
        (4, 10, 2, "第 4 圈：i++ 变成 4 <= 5 成立！把 4 加进 sum，sum 变成 10。", "成立: sum = 6 + 4"),
        (5, 15, 2, "第 5 圈：i++ 变成 5 <= 5 成立！把 5 加进 sum，sum 变成 15。", "成立: sum = 10 + 5"),
        (6, 15, 3, "退出循环：i++ 变成 6，6 <= 5 不成立！跳出循环输出 15！", "不成立 -> 结束"),
    ]

    def draw_scene(idx: int, t: float) -> Image.Image:
        i_val, s_val, act_line, sub, badge_txt = states[idx]
        f = GifFrame("动态演示", "for 循环是怎么一圈一圈累加 1+2+3+4+5 的？", sub, "blue", "split")
        # Track of i = 1..6 pills
        f.text_left(44, 102, "计数器轨道 i (条件: i <= 5)", size=13, fill=C["muted"], bold=True)
        for k in range(1, 7):
            kx = 52 + (k - 1) * 76
            is_cur = (k == i_val)
            is_done = (0 < k < i_val and k <= 5)
            if k == 6:
                bg = C["red"] if is_cur else C["red_bg"]
                bd = C["red"]
                tc = C["white"] if is_cur else C["red"]
            elif is_cur:
                bg, bd, tc = C["blue"], C["blue"], C["white"]
            elif is_done:
                bg, bd, tc = C["green_bg"], C["green_bd"], C["green_dk"]
            else:
                bg, bd, tc = C["white"], C["border"], C["muted"]
            f.rrect((kx, 130, kx + 60, 178), radius=10, fill=bg, outline=bd, width=2.5 if is_cur else 1.5)
            f.text_center(kx + 30, 154, str(k), size=20, fill=tc, bold=True, mono=True)
        # Condition pill
        cond_ok = 1 <= i_val <= 5
        f.pill(
            132, 198, 422, 232, badge_txt, size=14,
            fill=C["green_bg"] if cond_ok else (C["red_bg"] if i_val == 6 else C["gray_bg"]),
            outline=C["green_bd"] if cond_ok else (C["red_bd"] if i_val == 6 else C["border"]),
            text_color=C["green_dk"] if cond_ok else (C["red"] if i_val == 6 else C["muted"]),
        )
        # Sum tank
        prev_s = states[idx - 1][1] if idx > 0 else 0
        shown_s = s_val if t > 0.7 else prev_s
        f.var_box(278, 326, 190, 114, "int sum (累加罐)", str(shown_s), "amber" if idx < 6 else "green", tag_size=13, val_size=34, highlight=(1 <= idx <= 6))
        # Visual progress bar inside sum tank
        bar_w = int(156 * (shown_s / 15.0))
        f.rrect((200, 360, 356, 372), radius=5, fill=C["gray_bg"], outline=None, width=0)
        if bar_w > 4:
            f.rrect((200, 360, 200 + bar_w, 372), radius=5, fill=C["green"] if idx == 6 else C["amber"], outline=None, width=0)
        # Flying coin from i box to sum tank
        if 1 <= idx <= 5 and t < 0.78:
            u = min(1.0, t / 0.75)
            sx = 52 + (i_val - 1) * 76 + 30
            fx = lerp(sx, 278, u)
            fy = lerp(178, 300, u)
            f.circle(fx, fy, 16, fill=C["blue"], outline=C["white"], width=2)
            f.text_center(fx, fy, f"+{i_val}", size=13, fill=C["white"], bold=True, mono=True)
        f.code_panel("C++ 循环执行追踪", code_lines, act_line, idx, len(states), x0=550)
        return f.render()

    for idx in range(len(states)):
        add_tween_sequence(frames, durs, lambda t, idx=idx: draw_scene(idx, t), steps=5 if 1 <= idx <= 5 else 3, frame_ms=70, hold_ms=950 if idx < 6 else 1400)
    return frames, durs


# 5. p0_07_storage_flowchart: 流程图顺序/分支/循环积木流
@register_gif("p0_07_storage_flowchart")
def anim_p0_07() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Positions along a clean horizontal + loop-back flowchart
    pts = [
        (110, 208),  # 0 Start oval
        (290, 208),  # 1 Process rect (cnt = cnt + 1)
        (510, 208),  # 2 Decision diamond (cnt < 2 ?)
        (770, 208),  # 3 End oval
    ]
    steps_info = [
        (0, 0, "椭圆框【开始】：任何程序都从入口出发，准备顺着箭头执行。", "顺序结构 -> 进入矩形处理框", "cnt = 0 (初始值)"),
        (1, 1, "矩形框【处理】：顺序执行语句，把计数器 cnt 加上 1，现在 cnt = 1。", "执行处理: cnt = cnt + 1 -> cnt = 1", "接下来进入菱形判断框"),
        (2, 1, "菱形框【判断】：检查 cnt < 2 是否成立？1 < 2 成立，走底部循环箭头回头！", "分支/循环判断: 1 < 2 成立!", "沿回跳箭头重新执行矩形框"),
        (1, 2, "循环第 2 次：再次经过矩形处理框，cnt 变成 2。", "执行处理: cnt = cnt + 1 -> cnt = 2", "再次来到菱形判断框检查"),
        (2, 2, "再次判断：2 < 2 不成立！退出循环，向右走向【结束】椭圆框。", "分支判断: 2 < 2 不成立 -> 出口", "顺着右侧箭头结束程序"),
        (3, 2, "椭圆框【结束】：顺序 + 分支 + 循环三大积木拼出了所有程序！", "程序正常结束! 流程图三大基本结构完成演示", "椭圆=起止 | 矩形=处理 | 菱形=判断"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        node_idx, cnt_val, sub, b1, b2 = steps_info[sidx]
        f = GifFrame("动态演示", "流程图三大基本结构：顺序、分支与循环怎么流转？", sub, "purple", "bottom")
        # Legend pills at top of stage
        f.pill(40, 96, 186, 122, "椭圆 = 开始/结束", size=11.5, fill=C["green_bg"], outline=C["green_bd"], text_color=C["green_dk"])
        f.pill(200, 96, 356, 122, "矩形 = 顺序处理", size=11.5, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
        f.pill(370, 96, 536, 122, "菱形 = 条件判断", size=11.5, fill=C["amber_bg"], outline=C["amber_bd"], text_color=C["amber_dk"])
        f.pill(748, 96, 916, 122, f"当前变量: cnt = {cnt_val}", size=12, fill=C["dark"], outline=None, text_color=C["sky"])

        # Edges
        f.arrow(176, 208, 212, 208, color=C["blue"], width=3)
        f.arrow(372, 208, 434, 208, color=C["blue"], width=3)
        f.arrow(588, 208, 698, 208, color=C["green"] if sidx >= 4 else C["border"], width=3)
        f.text_center(644, 190, "不成立", size=12, fill=C["green_dk"] if sidx >= 4 else C["muted"], bold=True)
        # Loop-back path under diamond -> process
        lp_col = C["amber"] if sidx in (2, 3) else C["border"]
        f.line(510, 260, 510, 312, fill=lp_col, width=3)
        f.line(510, 312, 290, 312, fill=lp_col, width=3)
        f.arrow(290, 312, 290, 252, color=lp_col, width=3)
        f.text_center(400, 298, "成立: 回到循环体", size=12, fill=C["amber_dk"] if sidx in (2, 3) else C["muted"], bold=True)

        # 0: Start oval
        f.rrect((46, 178, 174, 238), radius=30, fill=C["green_bg"] if node_idx == 0 else C["white"], outline=C["green"] if node_idx == 0 else C["green_bd"], width=3.5 if node_idx == 0 else 2)
        f.text_center(110, 208, "开始", size=17, fill=C["green_dk"], bold=True)
        # 1: Process rect
        f.rrect((214, 170, 370, 246), radius=10, fill=C["blue_bg"] if node_idx == 1 else C["white"], outline=C["blue"] if node_idx == 1 else C["blue_bd"], width=3.5 if node_idx == 1 else 2)
        f.text_center(292, 198, "顺序处理", size=12, fill=C["blue"], bold=True)
        f.text_center(292, 222, "cnt = cnt + 1", size=14, fill=C["ink"], bold=True, mono=True)
        # 2: Diamond decision
        dpts = [(510, 156), (586, 208), (510, 260), (434, 208)]
        f.poly(dpts, fill=C["amber_bg"] if node_idx == 2 else C["white"], outline=C["amber"] if node_idx == 2 else C["amber_bd"])
        # Draw thicker diamond outline cleanly
        for a, b in zip(dpts, dpts[1:] + dpts[:1]):
            f.line(a[0], a[1], b[0], b[1], fill=C["amber"] if node_idx == 2 else C["amber_bd"], width=3.2 if node_idx == 2 else 2)
        f.text_center(510, 208, "cnt < 2 ?", size=14, fill=C["amber_dk"], bold=True, mono=True)
        # 3: End oval
        f.rrect((702, 178, 842, 238), radius=30, fill=C["green_bg"] if node_idx == 3 else C["white"], outline=C["green"] if node_idx == 3 else C["green_bd"], width=3.5 if node_idx == 3 else 2)
        f.text_center(772, 208, "结束", size=17, fill=C["green_dk"], bold=True)

        # Glowing execution token moving along edge
        if sidx == 1:
            px, py = lerp(110, 290, t), 208
        elif sidx == 2:
            px, py = lerp(290, 510, t), 208
        elif sidx == 3:
            if t < 0.33:
                px, py = 510, lerp(260, 312, t / 0.33)
            elif t < 0.72:
                px, py = lerp(510, 290, (t - 0.33) / 0.39), 312
            else:
                px, py = 290, lerp(312, 248, (t - 0.72) / 0.28)
        elif sidx == 4:
            px, py = lerp(290, 510, t), 208
        elif sidx == 5:
            px, py = lerp(510, 772, t), 208
        else:
            px, py = 110, 208
        f.circle(px, py, 10, fill=C["purple"], outline=C["white"], width=2.5)

        f.bottom_bar(b1, b2, sidx, len(steps_info))
        return f.render()

    for sidx in range(len(steps_info)):
        add_tween_sequence(frames, durs, lambda t, s=sidx: draw_scene(s, t), steps=6 if sidx > 0 else 3, frame_ms=75, hold_ms=1050)
    return frames, durs


# 6. p0_08_ascii_cast: ASCII 码表 'A' + 32 = 'a' 与 '7' - '0' = 7
@register_gif("p0_08_ascii_cast")
def anim_p0_08() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    upper = [("A", 65), ("B", 66), ("C", 67), ("D", 68)]
    lower = [("a", 97), ("b", 98), ("c", 99), ("d", 100)]
    digits = [("0", 48), ("1", 49), ("...", 0), ("7", 55)]
    scenes = [
        ("大写字母 'A' 在电脑里其实是整数 65！", "char c = 'A';  // (int)c == 65", "每个英文字母和数字都有一张固定 ASCII 编号表"),
        ("大小写字母编号刚好相差 32：65 + 32 = 97！", "char low = 'A' + 32;  // 65 + 32 = 97 -> 'a'", "同理 'B'(66)+32='b'(98)，万能公式: c + ('a' - 'A')"),
        ("再看字符数字：'7' 的 ASCII 码是 55，不是整数 7！", "char ch = '7';  // 编号 55，减去 '0'(48) 才得到整数 7", "int num = ch - '0';  // 55 - 48 = 7 (竞赛超高频技巧!)"),
        ("强制类型转换：(char)97 变回 'a'，(int)'A' 露出编号 65！", "cout << (int)'A' << ' ' << (char)('A' + 32);  // 输出 65 a", "记住三个黄金锚点: '0'=48, 'A'=65, 'a'=97"),
    ]

    def draw_scene(step: int, t: float) -> Image.Image:
        sub, b1, b2 = scenes[step]
        f = GifFrame("动态演示", "ASCII 编码转换：为什么 'A' + 32 == 'a'？", sub, "purple", "bottom")
        # Left zone: Upper/Lower conversion
        f.text_left(44, 96, "大写字母区 (65 ~ 90)", size=13, fill=C["blue"], bold=True)
        for i, (ch, code) in enumerate(upper):
            x0 = 44 + i * 104
            hi = (i == 0 and step in (0, 1, 3))
            f.rrect((x0, 122, x0 + 92, 186), radius=10, fill=C["blue_bg"] if hi else C["white"], outline=C["blue"] if hi else C["border"], width=3 if hi else 1.5)
            f.text_center(x0 + 46, 144, f"'{ch}'", size=20, fill=C["blue"] if hi else C["ink"], bold=True, mono=True)
            f.text_center(x0 + 46, 170, str(code), size=13, fill=C["muted"], bold=True, mono=True)

        f.text_left(44, 232, "小写字母区 (97 ~ 122)", size=13, fill=C["green_dk"], bold=True)
        for i, (ch, code) in enumerate(lower):
            x0 = 44 + i * 104
            hi = (i == 0 and step in (1, 3) and (step == 3 or t > 0.6))
            f.rrect((x0, 258, x0 + 92, 322), radius=10, fill=C["green_bg"] if hi else C["white"], outline=C["green"] if hi else C["border"], width=3 if hi else 1.5)
            f.text_center(x0 + 46, 280, f"'{ch}'", size=20, fill=C["green_dk"] if hi else C["ink"], bold=True, mono=True)
            f.text_center(x0 + 46, 306, str(code), size=13, fill=C["muted"], bold=True, mono=True)

        # Animated +32 jump arrow from 'A' to 'a'
        if step in (1, 3):
            yy = lerp(188, 254, t if step == 1 else 1.0)
            f.arrow(90, 188, 90, yy, color=C["purple"], width=3.5)
            f.pill(116, 202, 240, 228, "+ 32 (65 -> 97)", size=12, fill=C["purple"], outline=None, text_color=C["white"], mono=True)

        # Right zone: Digit char - '0'
        f.line(484, 102, 484, 328, fill=C["border_soft"], width=2)
        f.text_left(508, 96, "数字字符区 ('0' = 48 ~ '9' = 57)", size=13, fill=C["amber_dk"], bold=True)
        for i, (ch, code) in enumerate(digits):
            x0 = 508 + i * 102
            hi = (step in (2, 3) and i in (0, 3))
            f.rrect((x0, 126, x0 + 90, 192), radius=10, fill=C["amber_bg"] if hi else C["white"], outline=C["amber"] if hi else C["border"], width=3 if hi else 1.5)
            f.text_center(x0 + 45, 148, f"'{ch}'" if ch != "..." else "...", size=19, fill=C["amber_dk"] if hi else C["ink"], bold=True, mono=True)
            f.text_center(x0 + 45, 174, str(code) if code else "", size=13, fill=C["muted"], bold=True, mono=True)

        # Result badge for digit conversion
        if step in (2, 3):
            u = t if step == 2 else 1.0
            f.curved_arrow(858, 196, 706, 240, 554, 196, color=C["amber"], width=3)
            f.pill(562, 244, 864, 282, f"'7'(55) - '0'(48) = {int(round(lerp(55, 7, u)))}", size=15, fill=C["amber"] if u > 0.85 else C["amber_bg"], outline=C["amber"], text_color=C["white"] if u > 0.85 else C["amber_dk"], mono=True)
            f.text_center(713, 306, "字符数字变真整数: ch - '0'", size=13, fill=C["sub"], bold=True)

        f.bottom_bar(b1, b2, step, len(scenes))
        return f.render()

    for s in range(len(scenes)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6, frame_ms=75, hold_ms=1300)
    return frames, durs


# 7. p0_09_nested_control: 双重循环打印直角三角形逐格点亮
@register_gif("p0_09_nested_control")
def anim_p0_09() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    code_lines = [
        ("for (int i = 1; i <= 4; i++) {", "// 外层循环: 控制打印第 i 行"),
        ("    for (int j = 1; j <= i; j++)", "// 内层循环: 本行打印 i 颗星"),
        ("        cout << '*';", "// 逐格点亮一个星号 *"),
        ("    cout << '\\n'; }", "// 本行打完，换行进入下一行"),
    ]
    # Sequence of (row_i, col_j, lit_cells, active_line, sub)
    seq = []
    lit: List[Tuple[int, int]] = []
    for i in range(1, 5):
        for j in range(1, i + 1):
            lit = lit + [(i, j)]
            seq.append((i, j, list(lit), 2, f"外层 i={i}（第 {i} 行），内层 j={j}：点亮第 ({i},{j}) 格星号 *！"))
        seq.append((i, i, list(lit), 3, f"第 {i} 行的 {i} 颗星打印完毕，执行换行 '\\n' 进入下一行！"))

    def draw_scene(k: int) -> Image.Image:
        ri, cj, cells, act, sub = seq[k]
        f = GifFrame("动态演示", "双重循环画星号三角形：外层管行 i，内层管列 j", sub, "blue", "split")
        # Row/Col headers + 4x4 grid
        f.text_left(136, 102, "内层列号 j = 1 .. i", size=13, fill=C["purple"], bold=True)
        for j in range(1, 5):
            f.text_center(140 + (j - 1) * 86 + 34, 132, f"j={j}", size=13, fill=C["purple"] if j == cj else C["muted"], bold=True, mono=True)
        for i in range(1, 5):
            ry = 152 + (i - 1) * 60
            f.pill(46, ry + 10, 118, ry + 42, f"i={i}", size=13, fill=C["blue"] if i == ri else C["blue_bg"], outline=None if i == ri else C["blue_bd"], text_color=C["white"] if i == ri else C["blue"], mono=True)
            for j in range(1, 5):
                rx = 140 + (j - 1) * 86
                is_last = (cells and cells[-1] == (i, j) and act == 2)
                is_lit = (i, j) in cells
                if is_last:
                    bg, bd, tc = C["amber"], C["amber_dk"], C["white"]
                elif is_lit:
                    bg, bd, tc = C["blue_bg"], C["blue"], C["blue"]
                elif j <= i:
                    bg, bd, tc = C["white"], C["border"], C["faint"]
                else:
                    bg, bd, tc = C["gray_bg"], C["border_soft"], C["border"]
                f.rrect((rx, ry, rx + 68, ry + 50), radius=10, fill=bg, outline=bd, width=3 if is_last else 1.5)
                if is_lit:
                    f.text_center(rx + 34, ry + 26, "*", size=30, fill=tc, bold=True, mono=True)
            if act == 3 and i == ri:
                f.pill(488 - 88, ry + 12, 514, ry + 40, "换行 \\n", size=11, fill=C["green"], outline=None, text_color=C["white"])
        f.code_panel("C++ 双重循环追踪", code_lines, act, min(7, k * 8 // len(seq)), 8, x0=550)
        return f.render()

    for k in range(len(seq)):
        frames.append(draw_scene(k))
        durs.append(620 if seq[k][3] == 2 else 820)
    durs[-1] = 1500
    return frames, durs


# 8. p0_10_math_funcs: while(n>0) 逐位剥离数位 %10 /10
@register_gif("p0_10_math_funcs")
def anim_p0_10() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    code_lines = [
        ("int n = 472, sum = 0;", "// 目标：求出 472 各位数字之和"),
        ("while (n > 0) {", "// 只要 n 还没剥光，就继续循环"),
        ("    sum += n % 10;", "// % 10 摘下最右边的个位数字"),
        ("    n /= 10; }", "// / 10 砍掉个位，数字右缩一位"),
    ]
    steps = [
        ("472", None, 0, 0, "初始状态：n = 472，想把 4、7、2 一位一位拆出来求和。"),
        ("472", "2", 2, 2, "第 1 轮摘末位：472 % 10 = 2，把 2 放进累加和 sum = 2！"),
        ("47", None, 2, 3, "第 1 轮砍尾巴：472 / 10 = 47（整除自动扔掉末位 2）。"),
        ("47", "7", 9, 2, "第 2 轮摘末位：47 % 10 = 7，sum = 2 + 7 = 9！"),
        ("4", None, 9, 3, "第 2 轮砍尾巴：47 / 10 = 4（还剩最后一位 4 > 0）。"),
        ("4", "4", 13, 2, "第 3 轮摘末位：4 % 10 = 4，sum = 9 + 4 = 13！"),
        ("0", None, 13, 1, "4 / 10 = 0！while (n > 0) 不成立，剥离完成，各位和为 13！"),
    ]

    def draw_scene(idx: int, t: float) -> Image.Image:
        n_str, peel, s_val, act, sub = steps[idx]
        f = GifFrame("动态演示", "while (n > 0) 数位拆解：% 10 摘个位，/ 10 砍尾巴", sub, "amber", "split")
        # Draw current n digits as big cards
        f.text_left(44, 102, "当前整数 n（每次只操作最右边个位）", size=13, fill=C["muted"], bold=True)
        dw = 78
        gap = 14
        tot_w = len(n_str) * dw + (len(n_str) - 1) * gap
        sx = 278 - tot_w / 2
        for i, ch in enumerate(n_str):
            x0 = sx + i * (dw + gap)
            is_tail = (i == len(n_str) - 1 and peel is not None)
            bg = C["amber_bg"] if is_tail else (C["red_bg"] if n_str == "0" else C["blue_bg"])
            bd = C["amber"] if is_tail else (C["red"] if n_str == "0" else C["blue"])
            f.rrect((x0, 134, x0 + dw, 218), radius=14, fill=bg, outline=bd, width=3 if is_tail else 2)
            f.text_center(x0 + dw / 2, 176, ch, size=36, fill=C["ink"], bold=True, mono=True)
            if is_tail:
                f.pill(x0 - 4, 224, x0 + dw + 4, 248, "% 10 摘下", size=11, fill=C["amber"], outline=None, text_color=C["white"])
        if act == 3:
            f.pill(168, 228, 388, 256, "n /= 10 砍掉末位！", size=13, fill=C["red_bg"], outline=C["red_bd"], text_color=C["red"])
        # Sum accumulator bowl
        prev_s = steps[idx - 1][2] if idx > 0 else 0
        shown_s = s_val if t > 0.7 else prev_s
        f.var_box(278, 344, 210, 96, "各位数字之和 sum", str(shown_s), "green" if idx == 6 else "purple", val_size=32, highlight=(peel is not None or idx == 6))
        # Flying peeled digit
        if peel is not None and t < 0.78:
            u = min(1.0, t / 0.75)
            fx = lerp(sx + (len(n_str) - 1) * (dw + gap) + dw / 2, 278, u)
            fy = lerp(196, 326, u)
            f.circle(fx, fy, 18, fill=C["amber"], outline=C["white"], width=2)
            f.text_center(fx, fy, f"+{peel}", size=14, fill=C["white"], bold=True, mono=True)
        f.code_panel("C++ 数位剥离追踪", code_lines, act, idx, len(steps), x0=550)
        return f.render()

    for idx in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, i=idx: draw_scene(i, t), steps=5 if steps[idx][1] is not None else 3, frame_ms=75, hold_ms=1050)
    return frames, durs


# 9. p0_11_char_string_intro: 字符串下标遍历与双指针反转 "HELLO" -> "OLLEH"
@register_gif("p0_11_char_string_intro")
def anim_p0_11() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Swaps on "HELLO": (0,4) -> "OELLH", (1,3) -> "OLLEH", meet at 2
    states = [
        (list("HELLO"), 0, 4, False, "字符串 s = \"HELLO\"，下标从 0 到 4（s.size() - 1）。放好左右指针 l=0, r=4。", "l = 0, r = 4 (l < r 成立)", "char t = s[l]; s[l] = s[r]; s[r] = t;"),
        (list("OELLH"), 0, 4, True, "第 1 次交换：s[0]='H' 与 s[4]='O' 互换位置 -> 变成 \"OELLH\"！", "交换 s[0] 与 s[4] 完成!", "l++; r--;  // 左右指针向中间靠拢"),
        (list("OLLEH"), 1, 3, True, "第 2 次交换：l=1, r=3，s[1]='E' 与 s[3]='L' 互换 -> 变成 \"OLLEH\"！", "交换 s[1] 与 s[3] 完成!", "l++; r--;  // 继续向中间靠拢"),
        (list("OLLEH"), 2, 2, False, "l == r == 2 相遇！l < r 不成立，反转结束：\"HELLO\" 变成 \"OLLEH\"！", "l < r 不成立 -> 反转完成!", 'cout << s;  // 输出 OLLEH'),
    ]
    xs = [192, 336, 480, 624, 768]

    def draw_scene(idx: int, t: float) -> Image.Image:
        chars, l, r, swapping, sub, b1, b2 = states[idx]
        prev_chars = states[idx - 1][0] if idx > 0 else chars
        f = GifFrame("动态演示", "字符串下标与双指针原地反转：\"HELLO\" 变 \"OLLEH\"", sub, "cyan", "bottom")
        for i in range(5):
            cx = xs[i]
            # Animate swap positions
            draw_x, draw_y = float(cx), 220.0
            ch = chars[i]
            if swapping and t < 0.85 and i in (l, r):
                u = min(1.0, t / 0.8)
                other = r if i == l else l
                draw_x = lerp(xs[i], xs[other], u)
                draw_y = 220 + (-52 if i == l else 52) * math.sin(math.pi * u)
                ch = prev_chars[i]
            hi = (i in (l, r))
            done_bg = C["green_bg"] if idx == 3 else (C["blue_bg"] if i == l else (C["purple_bg"] if i == r else C["white"]))
            done_bd = C["green"] if idx == 3 else (C["blue"] if i == l else (C["purple"] if i == r else C["border"]))
            f.rrect((draw_x - 46, draw_y - 44, draw_x + 46, draw_y + 44), radius=14, fill=done_bg, outline=done_bd, width=3 if hi or idx == 3 else 1.8)
            f.text_center(draw_x, draw_y, f"'{ch}'", size=28, fill=C["ink"], bold=True, mono=True)
            f.text_center(cx, 286, f"s[{i}]", size=14, fill=C["muted"], bold=True, mono=True)
        # Pointer pills above
        if l == r:
            f.pill(xs[l] - 42, 114, xs[l] + 42, 146, "l == r", size=14, fill=C["green"], outline=None, text_color=C["white"], mono=True)
            f.arrow(xs[l], 148, xs[l], 172, color=C["green"], width=2.5)
        else:
            f.pill(xs[l] - 32, 114, xs[l] + 32, 146, f"l={l}", size=14, fill=C["blue"], outline=None, text_color=C["white"], mono=True)
            f.arrow(xs[l], 148, xs[l], 172, color=C["blue"], width=2.5)
            f.pill(xs[r] - 32, 114, xs[r] + 32, 146, f"r={r}", size=14, fill=C["purple"], outline=None, text_color=C["white"], mono=True)
            f.arrow(xs[r], 148, xs[r], 172, color=C["purple"], width=2.5)
        f.bottom_bar(b1, b2, idx, len(states))
        return f.render()

    for idx in range(len(states)):
        add_tween_sequence(frames, durs, lambda t, i=idx: draw_scene(i, t), steps=7 if states[idx][3] else 4, frame_ms=70, hold_ms=1150)
    return frames, durs


# 10. p1_01_radix_twos_comp: 短除法十进制 13 转二进制余数倒读
@register_gif("p1_01_radix_twos_comp")
def anim_p1_01() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    rows = [
        (13, 6, 1, "第 1 步：13 / 2 = 6 ... 余 1（最低位 bit0 = 1）"),
        (6, 3, 0, "第 2 步：6 / 2 = 3 ... 余 0（次低位 bit1 = 0）"),
        (3, 1, 1, "第 3 步：3 / 2 = 1 ... 余 1（bit2 = 1）"),
        (1, 0, 1, "第 4 步：1 / 2 = 0 ... 余 1（商为 0，短除停止！）"),
        (0, 0, -1, "关键一步：从下往上【倒读余数】，得到 (13)10 = (1101)2！"),
    ]

    def draw_scene(step: int, t: float) -> Image.Image:
        sub = rows[step][3]
        f = GifFrame("动态演示", "短除法十进制转二进制：不断除以 2，余数倒着读！", sub, "indigo", "bottom")
        # Draw short division ladder on left
        shown = min(4, step + 1)
        for i in range(shown):
            val, q, rem, _ = rows[i]
            ry = 104 + i * 54
            is_cur = (i == step)
            # Divisor 2
            f.text_center(92, ry + 20, "2", size=20, fill=C["purple"], bold=True, mono=True)
            # L-shape short division bracket
            f.line(118, ry + 4, 118, ry + 42, fill=C["ink"], width=2.5)
            f.line(118, ry + 42, 236, ry + 42, fill=C["ink"], width=2.5)
            f.text_center(176, ry + 20, str(val), size=22, fill=C["blue"] if is_cur else C["ink"], bold=True, mono=True)
            f.arrow(248, ry + 20, 314, ry + 20, color=C["amber"] if is_cur else C["border"], width=2.5)
            f.pill(322, ry + 4, 434, ry + 36, f"余 {rem}", size=15, fill=C["amber"] if (is_cur or step == 4) else C["amber_bg"], outline=C["amber"], text_color=C["white"] if (is_cur or step == 4) else C["amber_dk"])
        if step >= 3:
            f.text_center(176, 104 + 4 * 54 + 4, "0 (结束)", size=16, fill=C["green_dk"], bold=True)

        # Upward reverse-read arrow
        if step == 4:
            ay_top = lerp(310, 112, t)
            f.arrow(468, 312, 468, ay_top, color=C["green"], width=4.5, head_len=14, head_w=10)
            f.pill(488, 186, 594, 224, "倒着读!", size=15, fill=C["green"], outline=None, text_color=C["white"])

        # Right side: Binary bits assembling (1 1 0 1)
        f.text_center(758, 112, "二进制结果 (高位 -> 低位)", size=14, fill=C["muted"], bold=True)
        bits = [1, 1, 0, 1]  # index 0 is bit3 (rem[3]), index 3 is bit0 (rem[0])
        weights = ["8", "4", "2", "1"]
        for bi in range(4):
            bx = 626 + bi * 74
            # bit_idx corresponds to short-div row (3 - bi)
            row_src = 3 - bi
            filled = (row_src <= min(3, step))
            hl = (step == 4) or (row_src == step)
            f.rrect((bx, 146, bx + 60, 222), radius=12, fill=C["green_bg"] if step == 4 else (C["blue_bg"] if hl else C["white"]), outline=C["green"] if step == 4 else (C["blue"] if hl else C["border"]), width=3 if hl else 1.8)
            f.text_center(bx + 30, 184, str(bits[bi]) if filled else "?", size=28, fill=C["green_dk"] if step == 4 else C["ink"], bold=True, mono=True)
            f.text_center(bx + 30, 240, f"权 {weights[bi]}", size=12, fill=C["muted"], bold=True)
        if step == 4:
            f.pill(626, 268, 908, 310, "验算: 8 + 4 + 0 + 1 = 13 !", size=15, fill=C["green"], outline=None, text_color=C["white"])

        b1 = f"短除第 {min(4, step+1)} 步: {rows[min(3, step)][0]} / 2 = {rows[min(3, step)][1]} 余 {rows[min(3, step)][2]}" if step < 4 else "最终结果: (13)10 = (1101)2"
        b2 = "while (n > 0) { bits[len++] = n % 2; n /= 2; }  // 存进数组再倒序输出"
        f.bottom_bar(b1, b2, step, 5)
        return f.render()

    for s in range(5):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s == 4 else 4, frame_ms=75, hold_ms=1150)
    return frames, durs


# 11. p1_02_bitwise_ops: 位运算 & | ^ << 逐位亮灯
@register_gif("p1_02_bitwise_ops")
def anim_p1_02() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    a, b = 10, 12  # 00001010, 00001100
    ops = [
        ("按位与 &", "全为 1 才亮灯，否则灭", a & b, "a & b = 8 (00001000)", "常用于判奇偶 (x & 1) 与提取指定二进制位", "blue", False),
        ("按位或 |", "只要有 1 就亮灯", a | b, "a | b = 14 (00001110)", "常用于把某个二进制位强制点亮成 1: x | (1 << k)", "green", False),
        ("按位异或 ^", "上下不同才亮灯，相同就灭", a ^ b, "a ^ b = 6 (00000110)", "神奇性质: x ^ x = 0, x ^ 0 = x，轻松找单独出现的数！", "purple", False),
        ("左移 << 1", "所有灯向左移 1 格，右边补 0 (等价于乘 2)", a << 1, "a << 1 = 20 (00010100)", "1 << k 就是 2 的 k 次方，速度飞快！", "amber", True),
    ]

    def draw_scene(op_idx: int, t: float) -> Image.Image:
        op_name, rule, res, b1, b2, th, is_shift = ops[op_idx]
        f = GifFrame("动态演示", f"位运算亮灯实验室：{op_name} ({rule})", f"观察 8 位二进制开关：a = 10 (00001010)，b = 12 (00001100)，结果逐位亮灯！", th, "bottom")
        bg, bd, fg = THEMES[th]
        # Bit column headers (bit 7..0)
        xs = [230 + i * 78 for i in range(8)]
        for i in range(8):
            f.text_center(xs[i], 102, f"bit{7-i}", size=11.5, fill=C["muted"], bold=True, mono=True)
        # Row A
        f.pill(40, 120, 178, 158, "a = 10", size=14, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"], mono=True)
        for i in range(8):
            bit = (a >> (7 - i)) & 1
            f.rrect((xs[i] - 26, 118, xs[i] + 26, 160), radius=10, fill=C["blue"] if bit else C["white"], outline=C["blue"] if bit else C["border"], width=2)
            f.text_center(xs[i], 139, str(bit), size=19, fill=C["white"] if bit else C["faint"], bold=True, mono=True)
        # Row B (or shift arrow row)
        if not is_shift:
            f.pill(40, 184, 178, 222, "b = 12", size=14, fill=C["purple_bg"], outline=C["purple_bd"], text_color=C["purple"], mono=True)
            for i in range(8):
                bit = (b >> (7 - i)) & 1
                f.rrect((xs[i] - 26, 182, xs[i] + 26, 224), radius=10, fill=C["purple"] if bit else C["white"], outline=C["purple"] if bit else C["border"], width=2)
                f.text_center(xs[i], 203, str(bit), size=19, fill=C["white"] if bit else C["faint"], bold=True, mono=True)
        else:
            f.pill(40, 184, 178, 222, "整体左移 1 位", size=13, fill=C["amber_bg"], outline=C["amber_bd"], text_color=C["amber_dk"])
            for i in range(1, 8):
                bit = (a >> (7 - i)) & 1
                if bit:
                    f.arrow(xs[i], 164, xs[i - 1], 246, color=C["amber"], width=3)
            f.text_center(xs[7], 204, "补 0", size=13, fill=C["amber_dk"], bold=True)

        # Divider line
        f.line(196, 238, 840, 238, fill=C["border"], width=2)
        # Result row with progressive left-to-right scan reveal
        f.pill(40, 256, 178, 304, f"{op_name} = {res}", size=13, fill=fg, outline=None, text_color=C["white"])
        reveal_cols = int(round(lerp(0, 8, t)))
        for i in range(8):
            bit = (res >> (7 - i)) & 1
            shown = i < reveal_cols
            fill = (fg if bit else C["gray_bg"]) if shown else C["white"]
            out = (fg if bit else C["border"]) if shown else C["border_soft"]
            f.rrect((xs[i] - 26, 256, xs[i] + 26, 304), radius=10, fill=fill, outline=out, width=2.5 if (shown and bit) else 1.5)
            if shown:
                f.text_center(xs[i], 280, str(bit), size=20, fill=C["white"] if bit else C["muted"], bold=True, mono=True)
        f.bottom_bar(b1, b2, op_idx, len(ops))
        return f.render()

    for oi in range(len(ops)):
        add_tween_sequence(frames, durs, lambda t, oi=oi: draw_scene(oi, t), steps=7, frame_ms=80, hold_ms=1350)
    return frames, durs


# 12. p1_03_array_string: 一维数组连续内存寻址与越界警报
@register_gif("p1_03_array_string")
def anim_p1_03() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    vals = [15, 28, 42, 7, 91]
    addrs = ["0x100", "0x104", "0x108", "0x10C", "0x110", "0x114"]
    steps = [
        (-1, "声明 int a[5] = {15, 28, 42, 7, 91}; 系统在内存里划出 5 间紧挨着的房间！", "每个 int 占 4 字节，下标严格是 0 ~ 4", "地址按 +4 规律排好: 0x100, 0x104, 0x108..."),
        (0, "访问首元素 a[0]：地址 = 首地址 + 0 * 4 = 0x100，直接拿到 15！", "a[0] 命中! 下标从 0 开始，不是从 1 开始", "O(1) 一步直达，不用从头慢慢数！"),
        (2, "访问 a[2]：电脑瞬间算出 0x100 + 2 * 4 = 0x108，一步取到 42！", "a[2] 命中! 随机访问时间复杂度 O(1)", "cout << a[2];  // 输出 42"),
        (4, "访问最后一个合法元素 a[4]：下标最大是 n - 1 = 4，安全拿到 91！", "a[4] 合法边界! 记住: 长度 5 的数组最大下标是 4", "安全范围: 0 <= i < 5"),
        (5, "危险！强行访问 a[5] 会闯进别人的内存房间，触发越界警告 (RE/WA)！", "越界警告! a[5] 不属于你的数组房间", "防越界铁律: 数组开大 10 格 (如 int a[1005])，严格检查下标"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        target, sub, b1, b2 = steps[sidx]
        f = GifFrame("动态演示", "一维数组内存地图：为什么下标从 0 开始，a[5] 会越界？", sub, "red" if target == 5 else "blue", "bottom")
        for i in range(6):
            x0 = 56 + i * 144
            is_oob = (i == 5)
            is_hi = (i == target)
            if is_oob:
                bg = C["red"] if is_hi else C["red_bg"]
                bd = C["red"]
                tc = C["white"] if is_hi else C["red"]
            elif is_hi:
                bg, bd, tc = C["green_bg"], C["green"], C["green_dk"]
            else:
                bg, bd, tc = C["white"], C["blue_bd"], C["ink"]
            f.rrect((x0, 154, x0 + 128, 256), radius=12, fill=bg, outline=bd, width=3.5 if is_hi else 1.8)
            f.text_center(x0 + 64, 134, addrs[i], size=12, fill=C["red"] if is_oob else C["muted"], bold=True, mono=True)
            f.text_center(x0 + 64, 204, "越界禁区" if is_oob else str(vals[i]), size=18 if is_oob else 28, fill=tc, bold=True, mono=not is_oob)
            f.text_center(x0 + 64, 276, f"a[{i}]", size=14, fill=C["red"] if is_oob else (C["green_dk"] if is_hi else C["blue"]), bold=True, mono=True)
        # Moving pointer arrow from top
        if target >= 0:
            prev_t = max(0, steps[sidx - 1][0]) if sidx > 0 else 0
            px = lerp(56 + prev_t * 144 + 64, 56 + target * 144 + 64, t)
            col = C["red"] if target == 5 else C["green"]
            f.pill(px - 54, 92, px + 54, 120, "越界警告!" if target == 5 else f"寻址 a[{target}]", size=12.5, fill=col, outline=None, text_color=C["white"])
            f.arrow(px, 122, px, 150, color=col, width=3)
        f.text_center(480, 314, "地址公式: &a[i] = 首地址 + i * sizeof(int)", size=13.5, fill=C["sub"], bold=True)
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s > 0 else 3, frame_ms=70, hold_ms=1150)
    return frames, durs


# 13. p1_04_enum_optimize: 暴力枚举 vs 数学消元剪枝
@register_gif("p1_04_enum_optimize")
def anim_p1_04() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Problem: x + y + z = 10, 1<=x,y,z<=10. Brute tries 10*10*10=1000, pruned computes z=10-x-y -> <=100!
    steps = [
        (1, 0, "任务：求正整数解 x + y + z = 10。先看三层暴力 vs 数学剪枝的区别！", "暴力法: 三重循环盲猜 x, y, z (1000 次)", "剪枝法: 定下 x, y 后直接算 z = 10 - x - y"),
        (1, 3, "当 x=3, y=4：暴力法傻傻从 z=1, 2 挨个试；剪枝法一步算出 z = 10 - 3 - 4 = 3！", "暴力浪费了 z=1, 2, 4..10 等 9 次无效检查", "剪枝直接命中 z = 3 (成立!)，省去整个最内层循环！"),
        (2, 6, "当 x=6, y=5：已经 x + y = 11 > 10！暴力还在试 z；剪枝立刻 break 跳过！", "可行性剪枝: if (x + y >= 10) break;", "无效分支整棵砍掉，绝不做无用功！"),
        (3, 10, "速度对比：当 N=1000 时，O(N^3)=10 亿次必超时，消元剪枝 O(N^2)=50 万次瞬间 AC！", "暴力 O(N^3) -> TLE 超时  |  剪枝优化 O(N^2) -> 5ms AC!", "枚举优化口诀: 少枚一维靠公式，超界提前 break 剪枝"),
    ]

    def draw_scene(idx: int, progress: int, t: float) -> Image.Image:
        _, _, sub, b1, b2 = steps[idx]
        f = GifFrame("动态演示", "枚举与剪枝优化：少一层循环，快 1000 倍！", sub, "green", "bottom")
        # Left card: Brute Force
        f.rrect((38, 98, 466, 330), radius=14, fill=C["white"], outline=C["red_bd"], width=2)
        f.pill(56, 110, 248, 138, "暴力三层枚举 O(N^3)", size=13, fill=C["red_bg"], outline=C["red_bd"], text_color=C["red"])
        # Grid of 4x6 dots representing brute checks
        cur_brute = int(round(lerp(0 if idx == 0 else (idx - 1) * 8, min(24, idx * 8 + 4), t)))
        for k in range(24):
            gx = 66 + (k % 8) * 48
            gy = 158 + (k // 8) * 42
            hit = (k == 10 and idx >= 1)
            if k < cur_brute:
                col = C["green"] if hit else C["red_bg"]
                bd = C["green"] if hit else C["red_bd"]
                txt = "中" if hit else "废"
                tc = C["white"] if hit else C["red"]
            else:
                col, bd, txt, tc = C["gray_bg"], C["border"], ".", C["muted"]
            f.rrect((gx, gy, gx + 38, gy + 30), radius=6, fill=col, outline=bd, width=1.5)
            f.text_center(gx + 19, gy + 15, txt, size=12, fill=tc, bold=True)
        f.text_center(252, 304, f"盲目枚举无效组合 -> 慢 (N=1000 需 10^9 次)", size=12, fill=C["red"], bold=True)

        # Right card: Pruned
        f.rrect((494, 98, 922, 330), radius=14, fill=C["white"], outline=C["green_bd"], width=2)
        f.pill(512, 110, 728, 138, "消元 + 提前剪枝 O(N^2)", size=13, fill=C["green_bg"], outline=C["green_bd"], text_color=C["green_dk"])
        # Visual formula steps
        f.rrect((518, 154, 898, 206), radius=10, fill=C["blue_bg"] if idx == 1 else C["stage"], outline=C["blue"] if idx == 1 else C["border"], width=2 if idx == 1 else 1.2)
        f.text_center(708, 180, "x=3, y=4 -> 直接算 z = 10 - 3 - 4 = 3 (命中!)", size=13.5, fill=C["blue"] if idx == 1 else C["ink"], bold=True)
        f.rrect((518, 218, 898, 270), radius=10, fill=C["amber_bg"] if idx == 2 else C["stage"], outline=C["amber"] if idx == 2 else C["border"], width=2 if idx == 2 else 1.2)
        f.text_center(708, 244, "x=6, y=5 -> x + y >= 10 -> 立刻 break 跳过!", size=13.5, fill=C["amber_dk"] if idx == 2 else C["ink"], bold=True)
        # Speed bar comparison
        bw = int(lerp(40, 320, t if idx == 3 else (0.3 if idx < 3 else 1.0)))
        f.rrect((518, 286, 898, 316), radius=8, fill=C["green_bg"], outline=C["green_bd"], width=1.5)
        f.rrect((520, 288, min(896, 520 + bw), 314), radius=7, fill=C["green"], outline=None, width=0)
        f.text_center(708, 301, "运算量锐减 99.9%，毫秒级通过!", size=13, fill=C["white"] if bw > 160 else C["green_dk"], bold=True)

        f.bottom_bar(b1, b2, idx, len(steps))
        return f.render()

    for idx in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, i=idx: draw_scene(i, steps[i][1], t), steps=6, frame_ms=75, hold_ms=1250)
    return frames, durs


# 14. p1_05_simulation: 方向数组模拟网格机器人移动
@register_gif("p1_05_simulation")
def anim_p1_05() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # 4x5 grid, robot moves: (0,0) -> R(0,1) -> R(0,2) -> D(1,2) -> D(2,2) -> L(2,1)
    path = [(0, 0), (0, 1), (0, 2), (1, 2), (2, 2), (2, 1)]
    dirs = [
        ("起点", 0, 0, "机器人站在起点 (0, 0)，方向数组 dx={0,1,0,-1}, dy={1,0,-1,0} 准备就绪！"),
        ("右 d=0", 0, 1, "指令 1 向右：x += dx[0](0), y += dy[0](+1) -> 走到 (0, 1)！"),
        ("右 d=0", 0, 1, "指令 2 向右：x += 0, y += 1 -> 走到 (0, 2)！"),
        ("下 d=1", 1, 0, "指令 3 向下：x += dx[1](+1), y += dy[1](0) -> 走到 (1, 2)！"),
        ("下 d=1", 1, 0, "指令 4 向下：x += 1, y += 0 -> 走到 (2, 2)！"),
        ("左 d=2", 0, -1, "指令 5 向左：x += dx[2](0), y += dy[2](-1) -> 到达终点 (2, 1)！"),
    ]

    def draw_scene(step: int, t: float) -> Image.Image:
        dlabel, dx, dy, sub = dirs[step]
        f = GifFrame("动态演示", "方向数组模拟：用 dx[] / dy[] 告别满屏重复 if！", sub, "cyan", "bottom")
        # Draw 4x5 grid on left
        gx0, gy0, cw, ch = 54, 114, 72, 52
        for r in range(4):
            for c in range(5):
                x0 = gx0 + c * cw
                y0 = gy0 + r * ch
                visited = (r, c) in path[:step]
                is_obs = (r, c) in [(1, 0), (1, 1), (2, 3)]
                fill = C["dark2"] if is_obs else (C["blue_bg"] if visited else C["white"])
                bd = C["dark2"] if is_obs else (C["blue_bd"] if visited else C["border"])
                f.rrect((x0 + 3, y0 + 3, x0 + cw - 3, y0 + ch - 3), radius=8, fill=fill, outline=bd, width=1.6)
                if is_obs:
                    f.text_center(x0 + cw / 2, y0 + ch / 2, "墙", size=14, fill=C["muted"], bold=True)
                else:
                    f.text_center(x0 + cw / 2, y0 + ch / 2, f"({r},{c})", size=11, fill=C["blue"] if visited else C["faint"], mono=True)
        # Draw trail lines
        for i in range(max(0, step - 1)):
            r1, c1 = path[i]
            r2, c2 = path[i + 1]
            f.line(gx0 + c1 * cw + cw / 2, gy0 + r1 * ch + ch / 2, gx0 + c2 * cw + cw / 2, gy0 + r2 * ch + ch / 2, fill=C["blue"], width=3)
        # Smooth robot position
        pr, pc = path[max(0, step - 1)]
        nr, nc = path[step]
        rx = lerp(gx0 + pc * cw + cw / 2, gx0 + nc * cw + cw / 2, t)
        ry = lerp(gy0 + pr * ch + ch / 2, gy0 + nr * ch + ch / 2, t)
        f.circle(rx, ry, 18, fill=C["cyan"], outline=C["white"], width=3)
        f.text_center(rx, ry, "R", size=16, fill=C["white"], bold=True, mono=True)

        # Right side: Direction compass + dx/dy table
        f.rrect((452, 106, 916, 326), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.text_center(684, 128, "方向数组对照表 (0:右  1:下  2:左  3:上)", size=13.5, fill=C["ink"], bold=True)
        drows = [
            ("d=0 右", "dx=0", "dy=+1", dlabel == "右 d=0"),
            ("d=1 下", "dx=+1", "dy=0", dlabel == "下 d=1"),
            ("d=2 左", "dx=0", "dy=-1", dlabel == "左 d=2"),
            ("d=3 上", "dx=-1", "dy=0", False),
        ]
        for i, (nm, sdx, sdy, act) in enumerate(drows):
            yy = 152 + i * 40
            f.rrect((474, yy, 894, yy + 32), radius=8, fill=C["cyan_bg"] if act else C["stage"], outline=C["cyan"] if act else C["border_soft"], width=2 if act else 1)
            f.text_left(492, yy, nm, size=13, fill=C["cyan"] if act else C["sub"], bold=True, vcenter_h=32)
            f.text_center(666, yy + 16, f"{sdx} , {sdy}", size=13.5, fill=C["ink"] if act else C["muted"], bold=True, mono=True)
            if act:
                f.pill(786, yy + 4, 882, yy + 28, "当前方向", size=11, fill=C["cyan"], outline=None, text_color=C["white"])
        b1 = f"当前位置: ({nr}, {nc})  |  本次位移: ({dx:+d}, {dy:+d})"
        b2 = "int nx = x + dx[d], ny = y + dy[d];  // 一行搞定四方向移动！"
        f.bottom_bar(b1, b2, step, len(path))
        return f.render()

    for s in range(len(path)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s > 0 else 3, frame_ms=70, hold_ms=1050)
    return frames, durs


# 15. p1_06_2d_array: 二维矩阵按行优先与主对角线遍历
@register_gif("p1_06_2d_array")
def anim_p1_06() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    mat = [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12]]
    steps = [
        ("row", 0, "按行优先遍历：外层 i=0 扫完第 0 行 a[0][0..3]，内存中也是紧挨着存的！", "第 0 行: a[0][0] -> a[0][1] -> a[0][2] -> a[0][3]", "for (int j = 0; j < 4; j++) sum += a[0][j];"),
        ("row", 1, "外层 i=1 扫完第 1 行 a[1][0..3]（行下标不变，列下标 j 递增）。", "第 1 行: 5 -> 6 -> 7 -> 8", "记住: 前面中括号是行 i，后面中括号是列 j！"),
        ("row", 2, "外层 i=2 扫完第 2 行 a[2][0..3]，整张二维表全部访问一遍！", "第 2 行: 9 -> 10 -> 11 -> 12", "两重循环扫全表: O(N * M)"),
        ("diag", 0, "主对角线规律：所有满足 i == j 的格子 (0,0)、(1,1)、(2,2) 排成斜线！", "主对角线: a[0][0]=1, a[1][1]=6, a[2][2]=11", "单层循环即可遍历对角线: a[i][i]"),
        ("cross", 0, "十字四邻域：以中心 a[1][1]=6 为基准，上下左右分别是 i+-1 或 j+-1！", "中心 (1,1) 的四邻居: 上(0,1)=2, 下(2,1)=10, 左(1,0)=5, 右(1,2)=7", "二维模拟高频模型: 矩阵遍历 + 对角线 + 邻域统计"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        mode, r_idx, sub, b1, b2 = steps[sidx]
        f = GifFrame("动态演示", "二维数组 a[i][j]：行优先扫描、主对角线与四邻域", sub, "blue", "bottom")
        gx0, gy0, cw, ch = 128, 130, 116, 62
        for c in range(4):
            f.text_center(gx0 + c * cw + cw / 2, 110, f"列 j={c}", size=13, fill=C["purple"], bold=True)
        for r in range(3):
            f.text_center(76, gy0 + r * ch + ch / 2, f"行 i={r}", size=13, fill=C["blue"], bold=True)
            for c in range(4):
                x0, y0 = gx0 + c * cw, gy0 + r * ch
                hi_col = None
                if mode == "row" and r == r_idx:
                    prog = int(round(lerp(0, 3, t)))
                    if c <= prog:
                        hi_col = "amber" if c == prog else "blue"
                elif mode == "row" and r < r_idx:
                    hi_col = "green"
                elif mode == "diag" and r == c:
                    prog = int(round(lerp(0, 2, t)))
                    if r <= prog:
                        hi_col = "purple"
                elif mode == "cross":
                    if (r, c) == (1, 1):
                        hi_col = "amber"
                    elif abs(r - 1) + abs(c - 1) == 1 and t > 0.35:
                        hi_col = "green"
                bg, bd, fg = THEMES[hi_col] if hi_col else (C["white"], C["border"], C["ink"])
                f.rrect((x0 + 5, y0 + 5, x0 + cw - 5, y0 + ch - 5), radius=10, fill=bg, outline=fg if hi_col else bd, width=3 if hi_col else 1.5)
                f.text_center(x0 + cw / 2, y0 + ch / 2 - 7, str(mat[r][c]), size=20, fill=fg if hi_col else C["ink"], bold=True, mono=True)
                f.text_center(x0 + cw / 2, y0 + ch / 2 + 15, f"a[{r}][{c}]", size=11, fill=C["muted"], mono=True)

        # Right explanation box
        f.rrect((636, 126, 916, 314), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.pill(676, 140, 876, 170, "二维矩阵三大核心坐标", size=13, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
        notes = [
            ("按行遍历", "i 固定, j = 0..m-1", mode == "row"),
            ("主对角线", "行号 == 列号 (i == j)", mode == "diag"),
            ("十字邻居", "(i-1,j)(i+1,j)(i,j-1)(i,j+1)", mode == "cross"),
        ]
        for i, (k, v, act) in enumerate(notes):
            yy = 186 + i * 40
            f.rrect((652, yy, 900, yy + 32), radius=8, fill=C["green_bg"] if act else C["stage"], outline=C["green"] if act else C["border_soft"], width=2 if act else 1)
            f.text_left(662, yy, f"{k}: {v}", size=11.5, fill=C["green_dk"] if act else C["sub"], bold=act, max_w=230, vcenter_h=32)
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6, frame_ms=75, hold_ms=1150)
    return frames, durs


# 16. p1_07_func_recursion: 递归调用栈压栈与逐层回溯返回 fact(4)
@register_gif("p1_07_func_recursion")
def anim_p1_07() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    code_lines = [
        ("int fact(int n) {", "// 计算 n 的阶乘 n!"),
        ("    if (n == 1) return 1;", "// 递归出口：触底反弹，绝不能忘！"),
        ("    return n * fact(n - 1);", "// 压栈等待下层结果，回来再相乘"),
        ("}  // main: fact(4) = 24", "// 后进先出，逐层弹栈返回"),
    ]
    # (stack_depth, phase, ret_val_str, act_line, sub)
    seq = [
        (1, "push", "", 2, "压栈 1：调用 fact(4)，需要等 fact(3) 的结果，暂停挂起！"),
        (2, "push", "", 2, "压栈 2：调用 fact(3)，需要等 fact(2) 的结果，继续往上叠！"),
        (3, "push", "", 2, "压栈 3：调用 fact(2)，需要等 fact(1) 的结果。"),
        (4, "base", "返回 1", 1, "触达递归出口！n == 1 成立，fact(1) 直接返回 1 开始回溯！"),
        (3, "pop", "2 * 1 = 2", 2, "弹栈回溯：fact(2) 收到 1，算出 2 * 1 = 2 并返回上层！"),
        (2, "pop", "3 * 2 = 6", 2, "弹栈回溯：fact(3) 收到 2，算出 3 * 2 = 6 并返回上层！"),
        (1, "pop", "4 * 6 = 24", 3, "全部弹栈完毕！fact(4) 算出 4 * 6 = 24，递归圆满结束！"),
    ]
    labels = ["fact(4) = 4 * ?", "fact(3) = 3 * ?", "fact(2) = 2 * ?", "fact(1) -> 出口 = 1"]
    rets = ["fact(4) = 4 * 6 = 24", "fact(3) = 3 * 2 = 6", "fact(2) = 2 * 1 = 2", "fact(1) = 1"]

    def draw_scene(idx: int, t: float) -> Image.Image:
        depth, phase, rtxt, act, sub = seq[idx]
        f = GifFrame("动态演示", "递归调用栈：先一路压栈到底，再逐层带着答案返回！", sub, "purple", "split")
        # Draw stack container U-shape
        f.line(74, 118, 74, 392, fill=C["border"], width=3)
        f.line(486, 118, 486, 392, fill=C["border"], width=3)
        f.line(74, 392, 486, 392, fill=C["border"], width=3)
        f.text_center(280, 102, "系统调用栈 (Call Stack: 后进先出)", size=13, fill=C["muted"], bold=True)
        for lv in range(depth):
            by = 330 - lv * 64
            is_top = (lv == depth - 1)
            y_anim = by - (1 - t) * 28 if (is_top and phase == "push") else by
            if phase == "base" and is_top:
                bg, bd, fg = C["green_bg"], C["green"], C["green_dk"]
                txt = rets[lv]
            elif phase == "pop" and is_top:
                bg, bd, fg = C["amber_bg"], C["amber"], C["amber_dk"]
                txt = rets[lv]
            else:
                bg, bd, fg = C["blue_bg"] if is_top else C["white"], C["blue"] if is_top else C["blue_bd"], C["blue"]
                txt = labels[lv]
            f.rrect((92, y_anim, 468, y_anim + 52), radius=10, fill=bg, outline=bd, width=3 if is_top else 1.8)
            f.text_center(280, y_anim + 26, txt, size=16, fill=fg, bold=True, mono=is_pure_ascii(txt))
        if phase in ("base", "pop"):
            f.pill(336, 112, 482, 142, rtxt, size=12.5, fill=C["green"], outline=None, text_color=C["white"])
        f.code_panel("C++ 递归执行追踪", code_lines, act, idx, len(seq), x0=550)
        return f.render()

    for idx in range(len(seq)):
        add_tween_sequence(frames, durs, lambda t, i=idx: draw_scene(i, t), steps=5, frame_ms=70, hold_ms=1000)
    return frames, durs


# 17. p1_08_pointer_ref: 指针箭头指向内存地址与引用别名
@register_gif("p1_08_pointer_ref")
def anim_p1_08() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    code_lines = [
        ("int x = 10;", "// 在内存地址 0x1004 放下 10"),
        ("int *p = &x;", "// 指针 p 存下地址 0x1004 并指向 x"),
        ("*p = 99;", "// 顺着箭头找到 x，原地改成 99！"),
        ("int &r = x; r = 200;", "// 引用 r 是 x 的外号，改 r 就是改 x！"),
    ]
    subs = [
        "第 1 步：int x = 10; 变量 x 住在内存房间 0x1004，里面放着 10。",
        "第 2 步：int *p = &x; 取地址符 & 拿到门牌 0x1004，放进指针盒子 p！",
        "第 3 步：*p = 99; 解引用 * 顺着蓝色箭头摸到 x 的房间，把 10 改写为 99！",
        "第 4 步：int &r = x; 引用 r 直接贴在 x 同一个盒子上，r = 200 立刻把 x 变成 200！",
    ]

    def draw_scene(step: int, t: float) -> Image.Image:
        f = GifFrame("动态演示", "指针与引用：地址门牌箭头 vs 变量的第二个外号", subs[step], "indigo", "split")
        # Box x at right of stage
        x_val = "10" if step < 2 else ("99" if (step == 2 and t > 0.65) or (step == 3 and t < 0.65) else ("200" if step == 3 and t >= 0.65 else "10"))
        f.text_center(404, 118, "内存门牌: 0x1004", size=13, fill=C["purple"], bold=True, mono=True)
        f.var_box(404, 214, 174, 128, "int x", x_val, "green" if step == 3 else "blue", val_size=36, highlight=(step in (0, 2, 3)))
        # Reference alias sticker on x in step 3
        if step == 3:
            sy = lerp(310, 266, t)
            f.pill(326, sy, 482, sy + 32, "外号别名: int &r", size=13, fill=C["green"], outline=None, text_color=C["white"])

        # Box p at left of stage
        if step >= 1:
            f.text_center(136, 118, "内存门牌: 0x2008", size=12, fill=C["muted"], mono=True)
            f.var_box(136, 214, 156, 112, "int *p", "0x1004", "purple", val_size=22, highlight=(step in (1, 2)))
            # Arrow from p to x
            ax2 = lerp(224, 310, t if step == 1 else 1.0)
            f.arrow(218, 214, ax2, 214, color=C["amber"] if step == 2 else C["purple"], width=3.5)
            if step == 2:
                # Pulse traveling along arrow carrying 99
                px = lerp(220, 312, min(1.0, t / 0.7))
                f.circle(px, 184, 18, fill=C["amber"], outline=C["white"], width=2)
                f.text_center(px, 184, "99", size=14, fill=C["white"], bold=True, mono=True)
                f.text_center(264, 240, "*p 顺箭改值", size=12, fill=C["amber_dk"], bold=True)
            else:
                f.text_center(264, 240, "指向 0x1004", size=12, fill=C["purple"], bold=True)
        # Summary tip inside stage bottom
        f.rrect((42, 326, 514, 396), radius=10, fill=C["white"], outline=C["border_soft"], width=1.5)
        f.text_center(278, 348, "指针 *p = 存门牌号的小本子（可改指向、可为空）", size=12.5, fill=C["purple"], bold=True)
        f.text_center(278, 374, "引用 &r = 贴在原盒上的别名标签（函数传参常用）", size=12.5, fill=C["green_dk"], bold=True)

        f.code_panel("C++ 内存模型追踪", code_lines, step, step, 4, x0=550)
        return f.render()

    for s in range(4):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s > 0 else 4, frame_ms=75, hold_ms=1250)
    return frames, durs


# 18. p1_09_bigint_basic_sort: 冒泡排序相邻比较交换动图
@register_gif("p1_09_bigint_basic_sort")
def anim_p1_09() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    arr = [5, 2, 8, 1, 4]
    # Simulate first pass + second pass key steps cleanly so animation is brisk & crystal clear
    events = [
        ([5, 2, 8, 1, 4], 0, 1, True, 5, "第 1 趟：比较 5 和 2，5 > 2 逆序！相邻交换位置。"),
        ([2, 5, 8, 1, 4], 1, 2, False, 5, "比较 5 和 8，5 < 8 已有序，不交换，指针右移！"),
        ([2, 5, 8, 1, 4], 2, 3, True, 5, "比较 8 和 1，8 > 1 逆序！大泡泡 8 继续往右浮！"),
        ([2, 5, 1, 8, 4], 3, 4, True, 5, "比较 8 和 4，8 > 4 逆序！交换后最大值 8 精准落位最右侧！"),
        ([2, 5, 1, 4, 8], 1, 2, True, 4, "第 2 趟（8 已锁定绿区）：比较 5 和 1，逆序交换 -> 5 继续右移！"),
        ([2, 1, 5, 4, 8], 2, 3, True, 4, "比较 5 和 4，5 > 4 交换！次大值 5 锁定到倒数第 2 位！"),
        ([2, 1, 4, 5, 8], 0, 1, True, 3, "第 3 趟：比较 2 和 1 交换，数组变成 [1, 2, 4, 5, 8] 全部有序！"),
        ([1, 2, 4, 5, 8], -1, -1, False, 0, "排序完成！每一趟把剩余最大值冒泡到末尾，时间复杂度 O(N^2)。"),
    ]
    xs = [160, 320, 480, 640, 800]

    def draw_scene(eidx: int, t: float) -> Image.Image:
        before, i, j, do_swap, sorted_from, sub = events[eidx]
        f = GifFrame("动态演示", "冒泡排序：相邻两两比较，大数像泡泡一样往右浮！", sub, "blue", "bottom")
        for idx, val in enumerate(before):
            cx = float(xs[idx])
            if do_swap and idx == i:
                cx = lerp(xs[i], xs[j], t)
            elif do_swap and idx == j:
                cx = lerp(xs[j], xs[i], t)
            bh = 36 + val * 18
            y1 = 314
            y0 = y1 - bh
            if idx >= sorted_from:
                bg, bd, fg = C["green_bg"], C["green"], C["green_dk"]
            elif idx in (i, j):
                bg, bd, fg = (C["amber_bg"], C["amber"], C["amber_dk"]) if do_swap else (C["blue_bg"], C["blue"], C["blue"])
            else:
                bg, bd, fg = C["white"], C["border"], C["ink"]
            f.rrect((cx - 46, y0, cx + 46, y1), radius=12, fill=bg, outline=bd, width=3 if idx in (i, j) else 1.8)
            f.text_center(cx, y0 + 26, str(val), size=24, fill=fg, bold=True, mono=True)
            f.text_center(xs[idx], 328, f"a[{idx}]", size=12, fill=C["muted"], mono=True)
        if i >= 0:
            midx = (xs[i] + xs[j]) / 2
            f.pill(midx - 74, 98, midx + 74, 128, "逆序 -> 交换!" if do_swap else "有序 -> 跳过", size=13, fill=C["amber"] if do_swap else C["blue"], outline=None, text_color=C["white"])
        else:
            f.pill(370, 98, 590, 130, "全部升序排列完成!", size=14, fill=C["green"], outline=None, text_color=C["white"])
        b1 = f"比较 a[{i}]={before[i]} 与 a[{j}]={before[j]} -> {'交换 swap' if do_swap else '保持不动'}" if i >= 0 else "最终有序数组: [1, 2, 4, 5, 8]"
        b2 = "if (a[j] > a[j + 1]) swap(a[j], a[j + 1]);  // 稳定排序 O(N^2)"
        f.bottom_bar(b1, b2, eidx, len(events))
        return f.render()

    for ei in range(len(events)):
        add_tween_sequence(frames, durs, lambda t, ei=ei: draw_scene(ei, t), steps=6 if events[ei][3] else 3, frame_ms=65, hold_ms=900 if ei < 7 else 1400)
    return frames, durs


# 19. p1_10_complexity_prefix_two_ptr: 前缀和 O(1) 区间求值 + 双指针滑动窗口
@register_gif("p1_10_complexity_prefix_two_ptr")
def anim_p1_10() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    a = [2, 1, 4, 3, 2, 5]  # 1-indexed 1..6
    pre = [0, 2, 3, 7, 10, 12, 17]
    steps = [
        ("pre_build", 0, 0, "第一步：预处理前缀和数组 pre[i] = pre[i-1] + a[i]，把前 i 项总和存好！", "pre = [0, 2, 3, 7, 10, 12, 17]", "预处理只需 O(N)，之后每次区间查询只要 O(1)！"),
        ("pre_query", 3, 5, "查询区间 [3, 5] 的和：不用循环加！直接 pre[5] - pre[2] = 12 - 3 = 9！", "sum(3..5) = pre[5] - pre[2] = 12 - 3 = 9 (命中!)", "区间和万能公式: pre[r] - pre[l - 1]"),
        ("win", 1, 3, "双指针滑动窗口（找和 <= 8 的最长子段）：右指针 r 扩到 3，窗口和 2+1+4=7 <= 8！", "窗口 [1..3], 当前和 = 7 <= 8 (成立, 长度 3)", "右指针 r 不断向右吃进新元素: sum += a[r]"),
        ("win", 1, 4, "r 继续右扩到 4：窗口 [1..4] 和变成 7+3 = 10 > 8 超标了！左指针 l 准备右缩！", "窗口 [1..4], 当前和 = 10 > 8 (超标! 收缩 l)", "while (sum > 8) { sum -= a[l]; l++; }"),
        ("win", 2, 4, "l 右移踢出 a[1]=2：窗口 [2..4] 和变成 1+4+3 = 8 <= 8 重新合法！", "窗口 [2..4], 当前和 = 8 <= 8 (成立! O(N) 双指针)", "l 和 r 都只向右走，总步数不超过 2N，轻松 O(N)！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        mode, l, r, sub, b1, b2 = steps[sidx]
        f = GifFrame("动态演示", "提速双绝技：前缀和 O(1) 区间查询 + 双指针滑动窗口", sub, "green", "bottom")
        # Draw a[1..6]
        f.text_left(44, 126, "原数组 a[1..6]", size=13, fill=C["muted"], bold=True)
        for i in range(1, 7):
            x0 = 186 + (i - 1) * 116
            in_q = (mode == "pre_query" and l <= i <= r)
            in_w = (mode == "win" and l <= i <= r)
            over = (mode == "win" and sidx == 3)
            if in_q:
                bg, bd, fg = C["green_bg"], C["green"], C["green_dk"]
            elif in_w:
                bg, bd, fg = (C["red_bg"], C["red"], C["red"]) if over else (C["blue_bg"], C["blue"], C["blue"])
            else:
                bg, bd, fg = C["white"], C["border"], C["ink"]
            f.rrect((x0, 108, x0 + 96, 162), radius=10, fill=bg, outline=bd, width=3 if (in_q or in_w) else 1.5)
            f.text_center(x0 + 48, 135, str(a[i - 1]), size=22, fill=fg, bold=True, mono=True)
            f.text_center(x0 + 48, 174, f"[{i}]", size=11, fill=C["muted"], mono=True)

        if mode.startswith("pre"):
            f.text_left(44, 224, "前缀和 pre[0..6]", size=13, fill=C["blue"], bold=True)
            for i in range(0, 7):
                x0 = 186 + (i - 1) * 116 if i > 0 else 186 - 88
                w = 96 if i > 0 else 72
                hi_r = (mode == "pre_query" and i == 5)
                hi_l = (mode == "pre_query" and i == 2)
                bg = C["green"] if hi_r else (C["amber"] if hi_l else C["blue_bg"])
                bd = C["green"] if hi_r else (C["amber"] if hi_l else C["blue_bd"])
                tc = C["white"] if (hi_r or hi_l) else C["blue"]
                shown = (mode == "pre_query") or (i <= int(round(lerp(1, 6, t))))
                f.rrect((x0, 206, x0 + w, 260), radius=10, fill=bg if shown else C["white"], outline=bd if shown else C["border"], width=2.5 if (hi_r or hi_l) else 1.5)
                f.text_center(x0 + w / 2, 233, str(pre[i]) if shown else "?", size=20, fill=tc if shown else C["faint"], bold=True, mono=True)
                f.text_center(x0 + w / 2, 274, f"pre[{i}]", size=11, fill=C["muted"], mono=True)
            if mode == "pre_query":
                f.pill(354, 296, 738, 330, "pre[5](12) - pre[2](3) = 9 = 4 + 3 + 2 !", size=14, fill=C["green"], outline=None, text_color=C["white"])
        else:
            # Draw sliding window bracket smoothly
            lx = 186 + (l - 1) * 116
            rx = 186 + (r - 1) * 116 + 96
            prev_l = steps[sidx - 1][1] if sidx > 2 else l
            prev_r = steps[sidx - 1][2] if sidx > 2 else r
            cur_lx = lerp(186 + (prev_l - 1) * 116, lx, t)
            cur_rx = lerp(186 + (prev_r - 1) * 116 + 96, rx, t)
            col = C["red"] if sidx == 3 else C["blue"]
            f.rrect((cur_lx - 4, 204, cur_rx + 4, 264), radius=12, fill=C["red_bg"] if sidx == 3 else C["blue_bg"], outline=col, width=3)
            cur_sum = sum(a[l - 1 : r])
            f.text_center((cur_lx + cur_rx) / 2, 234, f"窗口 [{l}..{r}]  和 = {cur_sum} {'(>8 超标!)' if sidx == 3 else '(<=8 合法)'}", size=15, fill=col, bold=True)
            f.pill(cur_lx - 10, 276, cur_lx + 54, 304, f"l={l}", size=13, fill=C["purple"], outline=None, text_color=C["white"], mono=True)
            f.pill(cur_rx - 54, 276, cur_rx + 10, 304, f"r={r}", size=13, fill=col, outline=None, text_color=C["white"], mono=True)

        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6, frame_ms=75, hold_ms=1200)
    return frames, durs


# ===========================================================================
# PART 3: PHASE 2 ALGORITHM ANIMATED GIF GENERATORS (12 bespoke animators)
# ===========================================================================

# 20. p2_01_struct_custom_sort: 结构体多关键字排序
@register_gif("p2_01_struct_custom_sort")
def anim_p2_01() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Cards: (name, score, id)
    # Rule: score desc, if tie then id asc
    s0 = [("小明", 90, 2), ("小红", 95, 3), ("小刚", 95, 1), ("小芳", 88, 4)]
    s1 = [("小红", 95, 3), ("小明", 90, 2), ("小刚", 95, 1), ("小芳", 88, 4)]
    s2 = [("小红", 95, 3), ("小刚", 95, 1), ("小明", 90, 2), ("小芳", 88, 4)]
    s3 = [("小刚", 95, 1), ("小红", 95, 3), ("小明", 90, 2), ("小芳", 88, 4)]
    events = [
        (s0, -1, -1, False, "4 名同学打包成 struct Stu { name, score, id }; 规则：先按成绩降序，同分按学号升序！", "bool cmp(Stu a, Stu b) { if (a.score != b.score) return a.score > b.score; return a.id < b.id; }", "准备调用 sort(a, a + 4, cmp);"),
        (s0, 0, 1, True, "第一关键字比较：小红(95) > 小明(90) -> 95 分更靠前，整体交换结构体！", "cmp(小红, 小明): score 95 > 90 -> 成立! 交换位置", "注意: 结构体整体搬家，姓名、成绩、学号绝不会错位！"),
        (s1, 1, 2, True, "第一关键字比较：小刚(95) > 小明(90) -> 95 分靠前，小刚向前交换！", "cmp(小刚, 小明): score 95 > 90 -> 成立! 交换位置", "现在前两位都是 95 分，准备触发第二关键字！"),
        (s2, 0, 1, True, "同分决胜！小红(95, id=3) vs 小刚(95, id=1)：分数相等，看第二关键字 id=1 < id=3！", "a.score == b.score == 95 -> 比学号: 1 < 3 成立! 交换", "小刚升至第 1 名，小红第 2 名！"),
        (s3, -1, -1, False, "排序完成！排名：小刚(95,#1) -> 小红(95,#3) -> 小明(90,#2) -> 小芳(88,#4)！", "最终顺序: #1小刚(95) > #3小红(95) > #2小明(90) > #4小芳(88)", "STL sort 严格弱序切记: 千万不能写成 >= 或 <=！"),
    ]
    xs = [150, 370, 590, 810]

    def draw_scene(eidx: int, t: float) -> Image.Image:
        arr, i, j, sw, sub, b1, b2 = events[eidx]
        f = GifFrame("算法动图", "结构体多关键字排序：先比成绩降序，同分再比学号升序！", sub, "blue", "bottom")
        for idx, (nm, sc, sid) in enumerate(arr):
            cx = float(xs[idx])
            cy = 222.0
            if sw and idx == i:
                cx = lerp(xs[i], xs[j], t)
                cy = 222 - 30 * math.sin(math.pi * t)
            elif sw and idx == j:
                cx = lerp(xs[j], xs[i], t)
                cy = 222 + 30 * math.sin(math.pi * t)
            hi = idx in (i, j)
            done = (eidx == 4)
            bg = C["green_bg"] if done else (C["amber_bg"] if (hi and eidx == 3) else (C["blue_bg"] if hi else C["white"]))
            bd = C["green"] if done else (C["amber"] if (hi and eidx == 3) else (C["blue"] if hi else C["border"]))
            f.rrect((cx - 86, cy - 82, cx + 86, cy + 82), radius=14, fill=bg, outline=bd, width=3 if (hi or done) else 1.8)
            f.pill(cx - 56, cy - 68, cx + 56, cy - 40, f"第 {idx+1} 名" if done else nm, size=14, fill=bd if (hi or done) else C["gray_bg"], outline=None, text_color=C["white"] if (hi or done) else C["ink"])
            if done:
                f.text_center(cx, cy - 16, nm, size=18, fill=C["ink"], bold=True)
            f.text_center(cx, cy + (14 if done else 0), f"score: {sc}", size=17, fill=C["blue"] if sc == 95 else C["sub"], bold=True, mono=True)
            f.pill(cx - 52, cy + 36, cx + 52, cy + 64, f"id = {sid}", size=13, fill=C["amber"] if (hi and eidx == 3) else C["purple_bg"], outline=None, text_color=C["white"] if (hi and eidx == 3) else C["purple"], mono=True)
        if i >= 0:
            mx = (xs[i] + xs[j]) / 2
            tag = "同分! 按 id 升序交换" if eidx == 3 else "按 score 降序交换"
            f.pill(mx - 102, 98, mx + 102, 128, tag, size=13, fill=C["amber"] if eidx == 3 else C["blue"], outline=None, text_color=C["white"])
        f.bottom_bar(b1, b2, eidx, len(events))
        return f.render()

    for ei in range(len(events)):
        add_tween_sequence(frames, durs, lambda t, ei=ei: draw_scene(ei, t), steps=7 if events[ei][3] else 3, frame_ms=70, hold_ms=1100)
    return frames, durs


# 21. p2_02_stl_containers: 栈 LIFO / 队列 FIFO / 大根堆弹顶动画
@register_gif("p2_02_stl_containers")
def anim_p2_02() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # 3 containers side by side, synchronized push 15, push 40, push 25, then pop!
    steps = [
        ([15], [15], [15], "push", 15, "第 1 步：依次把数字 15 放进三个容器（栈、队列、大根堆）。", "st.push(15); q.push(15); pq.push(15);", "三个容器现在都只有 15 一个元素"),
        ([15, 40], [15, 40], [40, 15], "push", 40, "第 2 步：放入 40！栈压在最顶，队列排在队尾，大根堆自动把 40 浮到堆顶！", "st.push(40); q.push(40); pq.push(40);", "priority_queue 内部用二叉堆 O(log n) 维护最大值在 top()"),
        ([15, 40, 25], [15, 40, 25], [40, 15, 25], "push", 25, "第 3 步：再放入 25！栈顶变成 25，队头仍是 15，大根堆顶仍是最大数 40！", "top/front 对比: 栈顶=25 | 队头=15 | 堆顶=40", "同一组数据 [15, 40, 25]，三个容器的出口完全不同！"),
        ([15, 40], [40, 25], [25, 15], "pop", 0, "第 4 步：同时弹出 pop()！栈弹后进的 25，队列弹先进的 15，堆弹最大的 40！", "弹出结果: 栈弹 25 (LIFO) | 队列弹 15 (FIFO) | 堆弹 40 (Max)", "口诀: 栈管括号回溯，队列管 BFS 层次，堆管动态最值！"),
    ]

    def draw_scene(idx: int, t: float) -> Image.Image:
        st, qu, hp, act, val, sub, b1, b2 = steps[idx]
        f = GifFrame("算法动图", "STL 三剑客对比：栈 LIFO vs 队列 FIFO vs 大根堆 Max-Heap", sub, "indigo", "bottom")
        # 1. Stack (x=42..300)
        f.rrect((42, 96, 300, 330), radius=14, fill=C["white"], outline=C["blue_bd"], width=2)
        f.pill(86, 106, 256, 134, "栈 stack (后进先出)", size=13, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
        # U-bin
        f.line(106, 166, 106, 310, fill=C["blue"], width=3)
        f.line(236, 166, 236, 310, fill=C["blue"], width=3)
        f.line(106, 310, 236, 310, fill=C["blue"], width=3)
        for k, v in enumerate(st):
            by = 266 - k * 44
            is_new = (act == "push" and k == len(st) - 1)
            yy = lerp(146, by, t) if is_new else by
            f.rrect((118, yy, 224, yy + 36), radius=8, fill=C["blue"] if k == len(st) - 1 else C["blue_bg"], outline=C["blue"], width=2)
            f.text_center(171, yy + 18, str(v), size=17, fill=C["white"] if k == len(st) - 1 else C["blue"], bold=True, mono=True)
        if act == "pop":
            py = lerp(178, 136, t)
            f.pill(232, py, 294, py + 28, "弹 25", size=12, fill=C["red"], outline=None, text_color=C["white"])

        # 2. Queue (x=330..630)
        f.rrect((330, 96, 630, 330), radius=14, fill=C["white"], outline=C["green_bd"], width=2)
        f.pill(386, 106, 574, 134, "队列 queue (先进先出)", size=13, fill=C["green_bg"], outline=C["green_bd"], text_color=C["green_dk"])
        f.line(352, 184, 608, 184, fill=C["green"], width=3)
        f.line(352, 256, 608, 256, fill=C["green"], width=3)
        f.text_center(376, 166, "队头出", size=11.5, fill=C["red"], bold=True)
        f.text_center(582, 166, "队尾进", size=11.5, fill=C["green_dk"], bold=True)
        for k, v in enumerate(qu):
            bx = 364 + k * 78
            is_new = (act == "push" and k == len(qu) - 1)
            xx = lerp(560, bx, t) if is_new else bx
            f.rrect((xx, 196, xx + 64, 244), radius=8, fill=C["green"] if k == 0 else C["green_bg"], outline=C["green"], width=2)
            f.text_center(xx + 32, 220, str(v), size=17, fill=C["white"] if k == 0 else C["green_dk"], bold=True, mono=True)
        if act == "pop":
            px = lerp(364, 334, t)
            f.pill(px, 272, px + 68, 300, "弹 15", size=12, fill=C["red"], outline=None, text_color=C["white"])

        # 3. Max-Heap (x=660..918)
        f.rrect((660, 96, 918, 330), radius=14, fill=C["white"], outline=C["amber_bd"], width=2)
        f.pill(694, 106, 884, 134, "大根堆 priority_queue", size=13, fill=C["amber_bg"], outline=C["amber_bd"], text_color=C["amber_dk"])
        pos = [(789, 184), (728, 272), (850, 272)]
        if len(hp) >= 2:
            f.line(pos[0][0], pos[0][1], pos[1][0], pos[1][1], fill=C["amber_bd"], width=2.5)
        if len(hp) >= 3:
            f.line(pos[0][0], pos[0][1], pos[2][0], pos[2][1], fill=C["amber_bd"], width=2.5)
        for k, v in enumerate(hp):
            cx, cy = pos[k]
            f.node(cx, cy, 24, str(v), fill=C["amber"] if k == 0 else C["amber_bg"], outline=C["amber"], text_color=C["white"] if k == 0 else C["amber_dk"], size=17)
        if act == "pop":
            py = lerp(164, 136, t)
            f.pill(846, py, 912, py + 28, "弹 40", size=12, fill=C["red"], outline=None, text_color=C["white"])

        f.bottom_bar(b1, b2, idx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6, frame_ms=75, hold_ms=1250)
    return frames, durs


# 22. p2_03_elem_number_theory: 埃氏筛划掉倍数动图 (2..20)
@register_gif("p2_03_elem_number_theory")
def anim_p2_03() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    nums = list(range(1, 21))
    steps = [
        (0, [], [], "初始：1 既不是质数也不是合数（灰掉），2..20 全部待筛！", "is_prime[2..20] = true; is_prime[1] = false;", "埃氏筛思路: 遇到没被划掉的数就是质数，把它的倍数全划掉！"),
        (2, [2], [4, 6, 8, 10, 12, 14, 16, 18, 20], "找到质数 2！从 2*2=4 开始，每次 +2 划掉 4, 6, 8, 10, 12, 14, 16, 18, 20！", "质数 p = 2 -> 划掉所有偶数倍数 (从 p*p = 4 起步)", "for (int j = 2 * 2; j <= 20; j += 2) vis[j] = 1;"),
        (3, [2, 3], [4, 6, 8, 9, 10, 12, 14, 15, 16, 18, 20], "找到质数 3！从 3*3=9 开始（6 已被 2 划过），划掉 9, 15！", "质数 p = 3 -> 划掉 9, 12, 15, 18 (9, 15 新增划掉)", "为什么从 p*p 开始？因为更小的倍数 k*p (k<p) 早就被更小质因子筛掉了！"),
        (5, [2, 3, 5, 7, 11, 13, 17, 19], [4, 6, 8, 9, 10, 12, 14, 15, 16, 18, 20], "5*5 = 25 > 20 筛完收工！剩下的绿色全是质数：2, 3, 5, 7, 11, 13, 17, 19！", "筛查完毕! 20 以内共 8 个质数，时间复杂度仅 O(N log log N)", "筛 10^6 以内质数不到 10 毫秒，数论题必备起手式！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        cur_p, primes, comps, sub, b1, b2 = steps[sidx]
        prev_comps = steps[sidx - 1][2] if sidx > 0 else []
        new_comps = [x for x in comps if x not in prev_comps]
        reveal = int(round(lerp(0, len(new_comps), t)))
        shown_comps = set(prev_comps + new_comps[:reveal])

        f = GifFrame("算法动图", "埃拉托斯特尼筛法：圈一个质数，划掉它所有倍数！", sub, "green", "bottom")
        for idx, val in enumerate(nums):
            r = idx // 10
            c = idx % 10
            x0 = 48 + c * 88
            y0 = 114 + r * 104
            if val == 1:
                bg, bd, tc = C["gray_bg"], C["border"], C["faint"]
            elif val == cur_p and sidx in (1, 2):
                bg, bd, tc = C["green"], C["green_dk"], C["white"]
            elif val in primes:
                bg, bd, tc = C["green_bg"], C["green"], C["green_dk"]
            elif val in shown_comps:
                is_fresh = val in new_comps[:reveal]
                bg, bd, tc = C["red_bg"], C["red"] if is_fresh else C["red_bd"], C["red"]
            else:
                bg, bd, tc = C["white"], C["border"], C["ink"]
            f.rrect((x0, y0, x0 + 74, y0 + 78), radius=12, fill=bg, outline=bd, width=3 if val == cur_p else 1.8)
            f.text_center(x0 + 37, y0 + 32, str(val), size=24, fill=tc, bold=True, mono=True)
            tag = "非质" if val == 1 else ("质数" if val in primes else ("合数" if val in shown_comps else ""))
            if tag:
                f.text_center(x0 + 37, y0 + 60, tag, size=11, fill=C["white"] if val == cur_p else tc, bold=True)
            if val in shown_comps:
                f.line(x0 + 12, y0 + 62, x0 + 62, y0 + 16, fill=C["red"], width=2)
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=7 if s in (1, 2) else 4, frame_ms=80, hold_ms=1250)
    return frames, durs


# 23. p2_05_binary_answer: 二分答案 check(mid) 切木头试探收缩
@register_gif("p2_05_binary_answer")
def anim_p2_05() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    logs = [10, 14, 18]  # Target: >= 5 pieces of length mid. Max valid mid = 6 (1+2+3=6 >= 5; mid=7 -> 1+2+2=5? wait 10//7=1,14//7=2,18//7=2 -> 5! Let's use k=6 so max=6! 10//6=1,14//6=2,18//6=3 -> 6>=6; 7 -> 5 < 6!)
    # Verify: k = 6 pieces. mid=9 -> 1+1+2=4<6 (FAIL); mid=4 -> 2+3+4=9>=6 (PASS); mid=6 -> 1+2+3=6>=6 (PASS); mid=7 -> 1+2+2=5<6 (FAIL) -> ans = 6!
    steps = [
        (1, 18, 9, 4, False, "试探 mid = 9：三根木头 [10, 14, 18] 每段切 9，共切 1+1+2 = 4 段 < 6（不成立！往左缩 r = 8）。"),
        (1, 8, 4, 9, True, "试探 mid = 4：每段切 4，共切 2+3+4 = 9 段 >= 6（成立！还能切更长，l = 4）。"),
        (4, 8, 6, 6, True, "试探 mid = 6：每段切 6，共切 1+2+3 = 6 段 >= 6（成立！更新 l = 6 继续试探）。"),
        (6, 8, 7, 5, False, "试探 mid = 7：每段切 7，共切 1+2+2 = 5 段 < 6（不成立！r = 6，区间收敛 l == r == 6）。"),
        (6, 6, 6, 6, True, "收敛命中！切出至少 6 段的最大木头长度是 ans = 6！复杂度 O(N log L)。"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        l, r, mid, cnt, ok, sub = steps[sidx]
        f = GifFrame("算法动图", "二分答案：把“求最大长度”变成猜答案 + check(mid) 验证！", sub, "blue", "bottom")
        # Top: Answer axis 1..18 with L, R, mid markers
        ax0, ax1, ay = 64, 896, 134
        f.line(ax0, ay, ax1, ay, fill=C["border"], width=4)
        def x_of(v):
            return ax0 + (v - 1) * (ax1 - ax0) / 17.0
        # Green feasible zone [1..6] & Red infeasible zone [7..18] subtle tint
        f.line(x_of(1), ay, x_of(6), ay, fill=C["green_bd"], width=8)
        f.line(x_of(7), ay, x_of(18), ay, fill=C["red_bd"], width=8)
        # Current [l, r] active bar
        f.line(x_of(l), ay, x_of(r), ay, fill=C["blue"], width=6)
        f.pill(x_of(l) - 24, 96, x_of(l) + 24, 120, f"L={l}", size=11.5, fill=C["blue"], outline=None, text_color=C["white"], mono=True)
        f.pill(x_of(r) - 24, 96, x_of(r) + 24, 120, f"R={r}", size=11.5, fill=C["purple"], outline=None, text_color=C["white"], mono=True)
        prev_mid = steps[sidx - 1][2] if sidx > 0 else mid
        mx = lerp(x_of(prev_mid), x_of(mid), t)
        f.circle(mx, ay, 10, fill=C["green"] if ok else C["red"], outline=C["white"], width=2.5)
        f.pill(mx - 40, 148, mx + 40, 174, f"mid={mid}", size=12, fill=C["green"] if ok else C["red"], outline=None, text_color=C["white"], mono=True)

        # Bottom: 3 wooden logs visually sliced into chunks of length mid
        for i, L in enumerate(logs):
            ly = 192 + i * 48
            f.text_left(48, ly + 6, f"木头{i+1} ({L})", size=13, fill=C["sub"], bold=True)
            pieces = L // mid
            px0 = 152
            scale = 26.0
            full_w = L * scale
            f.rrect((px0, ly + 2, px0 + full_w, ly + 36), radius=8, fill=C["gray_bg"], outline=C["border"], width=1.5)
            for p in range(pieces):
                sx = px0 + p * mid * scale
                ex = sx + mid * scale - 2
                f.rrect((sx, ly + 2, ex, ly + 36), radius=7, fill=C["green_bg"] if ok else C["amber_bg"], outline=C["green"] if ok else C["amber"], width=2)
                f.text_center((sx + ex) / 2, ly + 19, str(mid), size=13, fill=C["green_dk"] if ok else C["amber_dk"], bold=True, mono=True)
            f.text_left(px0 + full_w + 14, ly + 8, f"切 {pieces} 段", size=13, fill=C["green_dk"] if ok else C["red"], bold=True)

        # Right check verdict card
        f.rrect((720, 190, 916, 326), radius=14, fill=C["green_bg"] if ok else C["red_bg"], outline=C["green"] if ok else C["red"], width=2.5)
        f.text_center(818, 218, f"check({mid})", size=16, fill=C["ink"], bold=True, mono=True)
        f.text_center(818, 256, f"总段数 = {cnt} (需>=6)", size=14, fill=C["sub"], bold=True)
        f.pill(748, 282, 888, 312, "成立! 往右扩" if ok else "不成立! 往左缩", size=13, fill=C["green"] if ok else C["red"], outline=None, text_color=C["white"])

        b1 = f"区间 [{l}, {r}] | check({mid}) = {cnt} >= 6 ? -> {'成立 (l = mid)' if ok else '不成立 (r = mid - 1)'}"
        b2 = "二分答案铁律: 答案有单调性(左边全行/右边全不行)，求最大用 mid=(l+r+1)/2！"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s > 0 else 4, frame_ms=75, hold_ms=1200)
    return frames, durs


# 24. p2_06_divide_merge: 归并排序分治拆分与双指针合并
@register_gif("p2_06_divide_merge")
def anim_p2_06() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Merge two sorted halves L=[2, 6, 9] and R=[1, 5, 8] -> [1, 2, 5, 6, 8, 9]
    L, R = [2, 6, 9], [1, 5, 8]
    steps = [
        (0, 0, [], "", "分治完成：左右两半已各自排好序 L=[2, 6, 9] 与 R=[1, 5, 8]，准备双指针合并！"),
        (0, 1, [1], "R", "比较 L[0]=2 与 R[0]=1：1 更小！把 1 拉进结果数组，j 右移到 1。"),
        (1, 1, [1, 2], "L", "比较 L[0]=2 与 R[1]=5：2 更小！把 2 拉进结果数组，i 右移到 1。"),
        (1, 2, [1, 2, 5], "R", "比较 L[1]=6 与 R[1]=5：5 更小！（此时发现 6,9 都大于 5，顺手统计逆序对！）"),
        (2, 2, [1, 2, 5, 6], "L", "比较 L[1]=6 与 R[2]=8：6 更小！把 6 拉进结果数组，i 右移到 2。"),
        (2, 3, [1, 2, 5, 6, 8], "R", "比较 L[2]=9 与 R[2]=8：8 更小！把 8 拉进结果数组，右边清空！"),
        (3, 3, [1, 2, 5, 6, 8, 9], "L", "左边剩余的 9 直接接在末尾！合并完成 [1, 2, 5, 6, 8, 9]，总耗时 O(N log N)！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        pi, pj, res, picked, sub = steps[sidx]
        f = GifFrame("算法动图", "归并排序核心：两路有序数组双指针 O(N) 线性合并", sub, "indigo", "bottom")
        # Left array L
        f.text_center(240, 108, "左半有序区 L", size=14, fill=C["blue"], bold=True)
        for k, v in enumerate(L):
            x0 = 104 + k * 96
            used = (k < pi) if (sidx == 0 or t > 0.7 or picked != "L") else (k < pi - 1)
            cur = (k == pi and pi < 3)
            f.rrect((x0, 128, x0 + 78, 184), radius=10, fill=C["gray_bg"] if used else (C["blue_bg"] if cur else C["white"]), outline=C["blue"] if cur else C["border"], width=3 if cur else 1.5)
            f.text_center(x0 + 39, 156, str(v), size=22, fill=C["faint"] if used else C["blue"], bold=True, mono=True)
            if cur:
                f.pill(x0 + 16, 190, x0 + 62, 212, f"i={k}", size=11, fill=C["blue"], outline=None, text_color=C["white"], mono=True)
        # Right array R
        f.text_center(720, 108, "右半有序区 R", size=14, fill=C["purple"], bold=True)
        for k, v in enumerate(R):
            x0 = 584 + k * 96
            used = (k < pj) if (sidx == 0 or t > 0.7 or picked != "R") else (k < pj - 1)
            cur = (k == pj and pj < 3)
            f.rrect((x0, 128, x0 + 78, 184), radius=10, fill=C["gray_bg"] if used else (C["purple_bg"] if cur else C["white"]), outline=C["purple"] if cur else C["border"], width=3 if cur else 1.5)
            f.text_center(x0 + 39, 156, str(v), size=22, fill=C["faint"] if used else C["purple"], bold=True, mono=True)
            if cur:
                f.pill(x0 + 16, 190, x0 + 62, 212, f"j={k}", size=11, fill=C["purple"], outline=None, text_color=C["white"], mono=True)

        # Merged target array tmp[0..5]
        f.text_center(480, 232, "合并结果数组 tmp[]（谁小先拉谁下来）", size=13.5, fill=C["green_dk"], bold=True)
        for k in range(6):
            x0 = 156 + k * 112
            filled = (k < len(res) - 1) or (k == len(res) - 1 and (sidx == 0 or t > 0.75))
            f.rrect((x0, 254, x0 + 92, 314), radius=10, fill=C["green_bg"] if filled else C["white"], outline=C["green"] if filled else C["border"], width=2.5 if filled else 1.5)
            if filled:
                f.text_center(x0 + 46, 284, str(res[k]), size=24, fill=C["green_dk"], bold=True, mono=True)
        # Flying picked element
        if picked and t < 0.8:
            u = min(1.0, t / 0.75)
            k_dst = len(res) - 1
            dst_x = 156 + k_dst * 112 + 46
            src_x = (104 + (pi - 1) * 96 + 39) if picked == "L" else (584 + (pj - 1) * 96 + 39)
            fx, fy = lerp(src_x, dst_x, u), lerp(156, 284, u)
            col = C["blue"] if picked == "L" else C["purple"]
            f.circle(fx, fy, 20, fill=col, outline=C["white"], width=2.5)
            f.text_center(fx, fy, str(res[-1]), size=17, fill=C["white"], bold=True, mono=True)

        b1 = f"已合并 {len(res)}/6 个元素: {res}"
        b2 = "if (a[i] <= a[j]) tmp[k++] = a[i++]; else { tmp[k++] = a[j++]; inv += mid - i + 1; }"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5 if s > 0 else 3, frame_ms=70, hold_ms=950)
    return frames, durs


# 25. p2_07_greedy_models: 区间贪心按右端点排序选活动
@register_gif("p2_07_greedy_models")
def anim_p2_07() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Intervals sorted by right endpoint: (name, l, r)
    ivs = [("A1", 1, 3), ("A2", 2, 5), ("A3", 4, 6), ("A4", 5, 8), ("A5", 7, 9)]
    # Decisions: A1 pick (end=3), A2 skip (2<3), A3 pick (4>=3, end=6), A4 skip (5<6), A5 pick (7>=6, end=9)
    steps = [
        (-1, 0, [], [], "先按【结束时间 r 升序】排好 5 场活动！谁最早结束，给后面留的空间就最大！"),
        (0, 3, [0], [], "看 A1 [1, 3]：最早结束，立刻选中！更新当前结束线 last_end = 3。"),
        (1, 3, [0], [1], "看 A2 [2, 5]：开始时间 2 < last_end(3)，与 A1 冲突 -> 果断跳过！"),
        (2, 6, [0, 2], [1], "看 A3 [4, 6]：开始时间 4 >= last_end(3)，不冲突 -> 选中！last_end 更新为 6。"),
        (3, 6, [0, 2], [1, 3], "看 A4 [5, 8]：开始时间 5 < last_end(6)，与 A3 冲突 -> 跳过！"),
        (4, 9, [0, 2, 4], [1, 3], "看 A5 [7, 9]：开始时间 7 >= 6，选中！最多安排 3 场不重叠活动，贪心最优！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        cur, lend, picked, skipped, sub = steps[sidx]
        f = GifFrame("算法动图", "区间贪心（活动安排）：按右端点排序，永远选最早结束的！", sub, "green", "bottom")
        # Time axis 0..10
        x_start, x_end = 110, 880
        def tx(v):
            return x_start + v * (x_end - x_start) / 10.0
        f.line(x_start, 314, x_end, 314, fill=C["ink"], width=2)
        for v in range(11):
            xx = tx(v)
            f.line(xx, 309, xx, 319, fill=C["ink"], width=1.5)
            f.text_center(xx, 330, str(v), size=11.5, fill=C["muted"], mono=True)
        # Sweep line last_end
        prev_end = steps[sidx - 1][1] if sidx > 0 else 0
        if lend > 0:
            ex = lerp(tx(prev_end) if prev_end > 0 else tx(lend), tx(lend), t)
            f.dashed(ex, 96, ex, 314, color=C["blue"], width=2.5)
            f.pill(ex - 54, 92, ex + 54, 116, f"last_end={lend}", size=11, fill=C["blue"], outline=None, text_color=C["white"], mono=True)

        for idx, (nm, l, r) in enumerate(ivs):
            ry = 128 + idx * 34
            is_cur = (idx == cur)
            is_pick = idx in picked
            is_skip = idx in skipped
            if is_pick:
                bg, bd, fg = C["green_bg"], C["green"], C["green_dk"]
            elif is_skip:
                bg, bd, fg = C["gray_bg"], C["border"], C["muted"]
            else:
                bg, bd, fg = C["white"], C["blue_bd"], C["ink"]
            f.rrect((tx(l), ry, tx(r), ry + 26), radius=8, fill=bg, outline=bd, width=3 if is_cur else 1.8)
            f.text_center((tx(l) + tx(r)) / 2, ry + 13, f"{nm} [{l}, {r}]", size=12.5, fill=fg, bold=True, mono=True)
            if is_pick:
                f.pill(tx(r) + 10, ry + 2, tx(r) + 66, ry + 24, "选中!", size=11, fill=C["green"], outline=None, text_color=C["white"])
            elif is_skip:
                f.pill(tx(r) + 10, ry + 2, tx(r) + 78, ry + 24, "冲突跳过", size=11, fill=C["red_bg"], outline=C["red_bd"], text_color=C["red"])

        b1 = f"已选活动数 = {len(picked)}  |  当前最晚结束时间 last_end = {lend}"
        b2 = "sort 按 r 升序; if (a[i].l >= last_end) { ans++; last_end = a[i].r; }"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5 if s > 0 else 3, frame_ms=70, hold_ms=1100)
    return frames, durs


# 26. p2_08_dfs_backtrack: DFS 搜索树全排列回溯高亮
@register_gif("p2_08_dfs_backtrack")
def anim_p2_08() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Partial search tree for permutations of {1,2,3}
    nodes = {
        "root": (480, 114, "起点 []"),
        "1": (260, 184, "[1]"),
        "2": (700, 184, "[2]"),
        "12": (160, 256, "[1,2]"),
        "13": (360, 256, "[1,3]"),
        "21": (600, 256, "[2,1]"),
        "23": (800, 256, "[2,3]"),
        "123": (160, 318, "1-2-3"),
        "132": (360, 318, "1-3-2"),
        "213": (600, 318, "2-1-3"),
        "231": (800, 318, "2-3-1"),
    }
    edges = [("root", "1"), ("root", "2"), ("1", "12"), ("1", "13"), ("2", "21"), ("2", "23"), ("12", "123"), ("13", "132"), ("21", "213"), ("23", "231")]
    steps = [
        (["root", "1"], None, [], "向下试探：选 1，标记 vis[1]=1，递归进入下一层！", "path = [1]  |  vis = {1}", "不撞南墙不回头：一条路先走到最深处！"),
        (["root", "1", "12", "123"], None, ["123"], "一路深搜到底：[1] -> [1,2] -> [1,2,3]，凑齐 3 个数，命中第 1 组解！", "命中解 #1: [1, 2, 3]  |  vis = {1, 2, 3}", "搜到叶子后返回上一层，必须撤销标记恢复现场！"),
        (["root", "1"], ("12", "1"), ["123"], "关键回溯！从 [1,2] 退回 [1]，执行 vis[2] = 0 恢复现场，准备试选 3！", "回溯撤销: vis[3]=0, vis[2]=0 -> 回到 [1]", "回溯三部曲: 选它(vis=1) -> 递归 dfs -> 撤回(vis=0)"),
        (["root", "1", "13", "132"], None, ["123", "132"], "沿新分支深搜：[1] -> [1,3] -> [1,3,2]，命中第 2 组解！", "命中解 #2: [1, 3, 2]", "左半子树全部搜完，接下来回溯到起点 [] 试选 2"),
        (["root", "2", "21", "213"], ("1", "root"), ["123", "132", "213"], "退回起点 []，选 2 继续深搜 -> 依次找到 [2,1,3] 与 [2,3,1]！", "继续回溯搜遍整棵树，不重不漏找出全部 N! 组排列", "DFS 空间复杂度仅 O(N)（只需存当前路径栈）！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        active_path, back_edge, found, sub, b1, b2 = steps[sidx]
        f = GifFrame("算法动图", "DFS 深搜与回溯：一条路走到黑，退回时记得恢复现场！", sub, "purple", "bottom")
        for u, v in edges:
            x1, y1, _ = nodes[u]
            x2, y2, _ = nodes[v]
            in_act = (u in active_path and v in active_path)
            col = C["blue"] if in_act else C["border"]
            f.line(x1, y1 + 16, x2, y2 - 16, fill=col, width=3.2 if in_act else 1.8)
        # Backtrack curved arrow
        if back_edge:
            u, v = back_edge
            x1, y1, _ = nodes[u]
            x2, y2, _ = nodes[v]
            f.curved_arrow(x1 + 26, y1 - 8, (x1 + x2) / 2 + 48, (y1 + y2) / 2, x2 + 28, y2 + 6, color=C["amber"], width=3.2)
            f.pill((x1 + x2) / 2 + 26, (y1 + y2) / 2 - 14, (x1 + x2) / 2 + 126, (y1 + y2) / 2 + 12, "回溯 vis=0", size=11, fill=C["amber"], outline=None, text_color=C["white"])
        # Nodes
        for k, (nx, ny, lbl) in nodes.items():
            is_found = k in found
            is_head = (k == active_path[-1])
            in_act = (k in active_path)
            if is_found:
                bg, bd, tc = C["green"], C["green_dk"], C["white"]
            elif is_head:
                bg, bd, tc = C["blue"], C["blue_dk"], C["white"]
            elif in_act:
                bg, bd, tc = C["blue_bg"], C["blue"], C["blue"]
            else:
                bg, bd, tc = C["white"], C["border"], C["muted"]
            bw = 42 if len(lbl) > 4 else 32
            f.rrect((nx - bw, ny - 17, nx + bw, ny + 17), radius=10, fill=bg, outline=bd, width=2.8 if (is_head or is_found) else 1.5)
            f.text_center(nx, ny, lbl, size=13, fill=tc, bold=True, mono=is_pure_ascii(lbl))
        # Animated moving pulse on active tip
        if len(active_path) >= 2:
            x1, y1, _ = nodes[active_path[-2]]
            x2, y2, _ = nodes[active_path[-1]]
            px, py = lerp(x1, x2, t), lerp(y1, y2, t)
            f.circle(px, py, 8, fill=C["amber"], outline=C["white"], width=2)
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6, frame_ms=75, hold_ms=1150)
    return frames, durs


# 27. p2_09_bfs_shortest: BFS 迷宫水波逐层扩散最短路
@register_gif("p2_09_bfs_shortest")
def anim_p2_09() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # 4x6 grid, S=(0,0), T=(3,5), walls
    walls = {(0, 2), (1, 2), (2, 4), (2, 1)}
    # Precompute BFS distances
    from collections import deque
    dist = {}
    q = deque([(0, 0)])
    dist[(0, 0)] = 0
    while q:
        r, c = q.popleft()
        for dr, dc in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 4 and 0 <= nc < 6 and (nr, nc) not in walls and (nr, nc) not in dist:
                dist[(nr, nc)] = dist[(r, c)] + 1
                q.append((nr, nc))
    max_d = dist[(3, 5)]  # Let's see: (0,0)->(1,0)->(2,0)->(3,0)->(3,1)->(3,2)->(3,3)->(3,4)->(3,5) = 8! Let's make wall smaller so dist=6!
    walls = {(0, 2), (1, 2), (2, 4)}
    dist = {(0, 0): 0}
    q = deque([(0, 0)])
    while q:
        r, c = q.popleft()
        for dr, dc in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 4 and 0 <= nc < 6 and (nr, nc) not in walls and (nr, nc) not in dist:
                dist[(nr, nc)] = dist[(r, c)] + 1
                q.append((nr, nc))
    # (0,0)->(1,0)->(2,0)->(2,1)->(2,2)->(2,3)->(3,3)->(3,4)->(3,5) = 8; even nicer: make 4x5 grid!
    walls = {(0, 2), (1, 2), (2, 3)}
    dist = {(0, 0): 0}
    q = deque([(0, 0)])
    while q:
        r, c = q.popleft()
        for dr, dc in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 4 and 0 <= nc < 5 and (nr, nc) not in walls and (nr, nc) not in dist:
                dist[(nr, nc)] = dist[(r, c)] + 1
                q.append((nr, nc))
    # Shortest path (0,0)->(1,0)->(2,0)->(2,1)->(2,2)->(3,2)->(3,3)->(3,4) = 7 steps -> let's use S=(0,0), T=(3,3) -> dist=6!
    target = (3, 3)
    spath = {(0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (3, 2), (3, 3)}
    wave_cols = ["#DBEAFE", "#BFDBFE", "#93C5FD", "#60A5FA", "#3B82F6", "#2563EB", "#1D4ED8"]

    def draw_scene(layer: int, show_path: bool) -> Image.Image:
        sub = (
            f"BFS 第 {layer} 层水波扩散：队列弹出 dist={layer-1} 的格子，把相邻未访问空地标为 {layer}！"
            if not show_path and layer > 0
            else (
                "起点 S=(0,0) 入队，dist[S]=0！BFS 像水面涟漪一样一圈一圈均匀向外扩散。"
                if layer == 0
                else "水波首次触达终点 T=(3,3)！因为按层扩展，第一次碰到 T 的距离 6 一定是全局最短路！"
            )
        )
        f = GifFrame("算法动图", "BFS 广度优先搜索：队列驱动的水波扩散 = 无权图最短路！", sub, "cyan", "bottom")
        gx0, gy0, cw, ch = 66, 108, 86, 54
        for r in range(4):
            for c in range(5):
                x0, y0 = gx0 + c * cw, gy0 + r * ch
                d = dist.get((r, c), 99)
                if (r, c) in walls:
                    bg, bd, lbl, tc = C["dark2"], C["dark"], "墙", C["muted"]
                elif show_path and (r, c) in spath:
                    bg, bd, lbl, tc = C["amber"] if (r, c) == target else C["green_bg"], C["amber_dk"] if (r, c) == target else C["green"], f"T({d})" if (r, c) == target else (f"S(0)" if (r, c) == (0, 0) else str(d)), C["white"] if (r, c) == target else C["green_dk"]
                elif d <= layer:
                    is_cur = (d == layer)
                    bg = C["cyan"] if is_cur else wave_cols[min(d, len(wave_cols) - 1)]
                    bd = C["cyan"] if is_cur else C["blue"]
                    lbl = "S(0)" if (r, c) == (0, 0) else ("T!" if (r, c) == target else str(d))
                    tc = C["white"] if (is_cur or d >= 4) else C["ink"]
                else:
                    bg, bd = C["white"], C["border"]
                    lbl = "T" if (r, c) == target else ""
                    tc = C["amber_dk"]
                f.rrect((x0 + 3, y0 + 3, x0 + cw - 3, y0 + ch - 3), radius=9, fill=bg, outline=bd, width=2.8 if (d == layer or (show_path and (r, c) in spath)) else 1.5)
                if lbl:
                    f.text_center(x0 + cw / 2, y0 + ch / 2, lbl, size=18, fill=tc, bold=True, mono=is_pure_ascii(lbl))

        # Right side: Queue & wave layer indicator
        f.rrect((536, 108, 916, 326), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.pill(588, 120, 864, 150, "BFS 先进先出队列 (FIFO)", size=13.5, fill=C["cyan_bg"], outline=C["cyan_bd"], text_color=C["cyan"])
        cur_cells = sorted([k for k, v in dist.items() if v == layer])
        f.text_center(726, 174, f"当前波峰层: dist = {layer}", size=15, fill=C["ink"], bold=True)
        q_str = "  ".join(f"({r},{c})" for r, c in cur_cells[:4])
        f.rrect((556, 194, 896, 240), radius=10, fill=C["stage"], outline=C["cyan_bd"], width=1.8)
        f.text_center(726, 217, q_str if not show_path else "命中终点 T=(3,3) 最短步数 = 6!", size=14, fill=C["green_dk"] if show_path else C["cyan"], bold=True, mono=not show_path)
        f.text_center(726, 268, "为什么一定是最短路？", size=13, fill=C["muted"], bold=True)
        f.text_center(726, 294, "因为队列保证 dist=k 全走完才走 k+1！", size=13, fill=C["sub"], bold=True)

        b1 = f"当前扩散半径: {layer} 步  |  队列中本层节点数: {len(cur_cells)}" if not show_path else "最短路命中! dist[3][3] = 6 (绿格为最短路径)"
        b2 = "if (!vis[nx][ny]) { vis[nx][ny] = 1; dist[nx][ny] = dist[x][y] + 1; q.push({nx, ny}); }"
        f.bottom_bar(b1, b2, min(layer, 6) if not show_path else 7, 8)
        return f.render()

    for lv in range(7):
        frames.append(draw_scene(lv, False))
        durs.append(950)
    frames.append(draw_scene(6, True))
    durs.append(1600)
    return frames, durs


# 28. p2_10_tree_binary_tree: 二叉树前序/中序遍历点亮序列
@register_gif("p2_10_tree_binary_tree")
def anim_p2_10() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Complete binary tree 1..7
    pos = {
        1: (300, 128),
        2: (180, 206), 3: (420, 206),
        4: (120, 286), 5: (240, 286), 6: (360, 286), 7: (480, 286),
    }
    edges = [(1, 2), (1, 3), (2, 4), (2, 5), (3, 6), (3, 7)]
    pre = [1, 2, 4, 5, 3, 6, 7]
    ino = [4, 2, 5, 1, 6, 3, 7]

    def draw_scene(mode: str, step: int) -> Image.Image:
        order = pre if mode == "pre" else ino
        visited = order[: step + 1]
        cur = order[step]
        title = "二叉树遍历：前序（根->左->右）与中序（左->根->右）"
        sub = (
            f"前序遍历（先记根再下左右）：正在点亮节点 {cur}，已输出序列 {visited}！"
            if mode == "pre"
            else f"中序遍历（先左到底再记根再走右）：正在点亮节点 {cur}，已输出序列 {visited}！"
        )
        f = GifFrame("算法动图", title, sub, "blue" if mode == "pre" else "green", "bottom")
        # Draw tree on left (x=60..540)
        for u, v in edges:
            f.line(pos[u][0], pos[u][1], pos[v][0], pos[v][1], fill=C["border"], width=2.5)
        for u, (cx, cy) in pos.items():
            is_cur = (u == cur)
            is_vis = (u in visited)
            col = C["amber"] if is_cur else (C["blue"] if (is_vis and mode == "pre") else (C["green"] if is_vis else C["white"]))
            bd = C["amber_dk"] if is_cur else (C["blue"] if mode == "pre" else C["green"]) if is_vis else C["border"]
            tc = C["white"] if (is_cur or is_vis) else C["ink"]
            f.node(cx, cy, 24, str(u), fill=col, outline=bd, text_color=tc, size=18)

        # Right side: Mode card + live output sequence boxes
        f.rrect((556, 102, 916, 326), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.pill(604, 114, 868, 146, "前序: 根 -> 左 -> 右" if mode == "pre" else "中序: 左 -> 根 -> 右", size=14, fill=C["blue"] if mode == "pre" else C["green"], outline=None, text_color=C["white"])
        f.text_center(736, 174, "当前输出遍历序列", size=13.5, fill=C["muted"], bold=True)
        for i in range(7):
            bx = 574 + i * 47
            filled = i <= step
            is_last = (i == step)
            f.rrect((bx, 196, bx + 40, 244), radius=8, fill=C["amber"] if is_last else (C["blue_bg"] if (filled and mode == "pre") else (C["green_bg"] if filled else C["stage"])), outline=C["amber_dk"] if is_last else (C["blue"] if mode == "pre" else C["green"]) if filled else C["border"], width=2)
            if filled:
                f.text_center(bx + 20, 220, str(order[i]), size=18, fill=C["white"] if is_last else C["ink"], bold=True, mono=True)
        f.text_center(736, 274, "前序首位必是整棵树的根 (1)！", size=12.5, fill=C["blue"], bold=True)
        f.text_center(736, 300, "中序中 1 的左边 {4,2,5} 全是左子树！", size=12.5, fill=C["green_dk"], bold=True)

        b1 = f"{'前序' if mode == 'pre' else '中序'}第 {step+1}/7 步: 访问节点 {cur}"
        b2 = "void dfs(int u) { cout<<u; dfs(ls); dfs(rs); }  // 换一下 cout 位置就是中序/后序!" if mode == "pre" else "void dfs(int u) { dfs(ls); cout<<u; dfs(rs); }  // 二叉搜索树中序有序!"
        f.bottom_bar(b1, b2, step if mode == "pre" else step + 7, 14)
        return f.render()

    for s in range(7):
        frames.append(draw_scene("pre", s))
        durs.append(620 if s < 6 else 1200)
    for s in range(7):
        frames.append(draw_scene("in", s))
        durs.append(620 if s < 6 else 1400)
    return frames, durs


# 29. p2_11_graph_storage_traversal: 邻接表存图与 DFS 遍历
@register_gif("p2_11_graph_storage_traversal")
def anim_p2_11() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    pos = {1: (130, 148), 2: (290, 128), 3: (290, 260), 4: (130, 286), 5: (426, 194)}
    adj = {1: [2, 4], 2: [1, 3, 5], 3: [2, 4], 4: [1, 3], 5: [2]}
    edges = [(1, 2), (1, 4), (2, 3), (2, 5), (3, 4)]
    dfs_steps = [
        (1, [1], [], "从点 1 出发：标记 vis[1]=1，查看右侧邻接表 adj[1] = [2, 4]，准备走向邻居 2！"),
        (2, [1, 2], [(1, 2)], "来到点 2：vis[2]=1，扫描 adj[2] = [1(已访问跳过), 3, 5] -> 走向邻居 3！"),
        (3, [1, 2, 3], [(1, 2), (2, 3)], "来到点 3：vis[3]=1，扫描 adj[3] = [2(跳过), 4] -> 走向邻居 4！"),
        (4, [1, 2, 3, 4], [(1, 2), (2, 3), (3, 4)], "来到点 4：vis[4]=1，adj[4]=[1, 3] 全访问过 -> 回溯退回点 2！"),
        (5, [1, 2, 3, 4, 5], [(1, 2), (2, 3), (3, 4), (2, 5)], "回到点 2 走下一个邻居 5：vis[5]=1，全图遍历完成！耗时 O(V + E)。"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        cur, vis, tree_edges, sub = dfs_steps[sidx]
        f = GifFrame("算法动图", "邻接表存图 vector<int> adj[N] 与图上 DFS 遍历", sub, "blue", "bottom")
        # Left: Graph
        for u, v in edges:
            used = (u, v) in tree_edges or (v, u) in tree_edges
            f.line(pos[u][0], pos[u][1], pos[v][0], pos[v][1], fill=C["blue"] if used else C["border"], width=3.5 if used else 2)
        for u, (cx, cy) in pos.items():
            is_cur = (u == cur)
            is_vis = (u in vis)
            f.node(cx, cy, 24, str(u), fill=C["amber"] if is_cur else (C["green_bg"] if is_vis else C["white"]), outline=C["amber_dk"] if is_cur else (C["green"] if is_vis else C["border"]), text_color=C["white"] if is_cur else (C["green_dk"] if is_vis else C["ink"]), size=18)
        # Animated dot along last tree edge
        if tree_edges:
            u, v = tree_edges[-1]
            px, py = lerp(pos[u][0], pos[v][0], t), lerp(pos[u][1], pos[v][1], t)
            f.circle(px, py, 8, fill=C["blue"], outline=C["white"], width=2)

        # Right: Adjacency list table
        f.rrect((486, 100, 918, 330), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.text_center(702, 120, "邻接表 vector<int> adj[u] (只存真实存在的边)", size=13, fill=C["ink"], bold=True)
        for u in range(1, 6):
            ry = 138 + (u - 1) * 37
            hi = (u == cur)
            f.pill(504, ry, 586, ry + 28, f"adj[{u}]", size=13, fill=C["amber"] if hi else C["blue_bg"], outline=None if hi else C["blue_bd"], text_color=C["white"] if hi else C["blue"], mono=True)
            f.arrow(590, ry + 14, 622, ry + 14, color=C["amber"] if hi else C["border"], width=2)
            for k, nb in enumerate(adj[u]):
                bx = 628 + k * 70
                nb_vis = (nb in vis)
                f.rrect((bx, ry, bx + 54, ry + 28), radius=7, fill=C["green_bg"] if nb_vis else C["stage"], outline=C["green"] if nb_vis else C["border"], width=1.8)
                f.text_center(bx + 27, ry + 14, str(nb), size=14, fill=C["green_dk"] if nb_vis else C["ink"], bold=True, mono=True)
        b1 = f"当前位于点 {cur}  |  已访问序列: {vis}"
        b2 = "for (int v : adj[u]) if (!vis[v]) dfs(v);  // 稀疏图必用邻接表，空间仅 O(V + E)!"
        f.bottom_bar(b1, b2, sidx, len(dfs_steps))
        return f.render()

    for s in range(len(dfs_steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5, frame_ms=70, hold_ms=1100)
    return frames, durs


# 30. p2_12_linear_dp: LIS 最长上升子序列逐格填表
@register_gif("p2_12_linear_dp")
def anim_p2_12() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    a = [3, 1, 4, 2, 5, 3, 6]
    # dp[i] = LIS ending at i: [1, 1, 2, 2, 3, 3, 4], prev: [-1, -1, 0, 1, 2, 3, 4]
    dp = [1, 1, 2, 2, 3, 3, 4]
    prv = [-1, -1, 0, 1, 2, 3, 4]
    subs = [
        "i=0 (a[0]=3)：前面没有数，以 3 结尾的最长上升子序列就是自己 -> dp[0] = 1。",
        "i=1 (a[1]=1)：前面 3 > 1 不能接，只能另起炉灶 -> dp[1] = 1。",
        "i=2 (a[2]=4)：前面 3<4, 1<4 都能接！选最大 dp[0]+1 = 2 -> dp[2] = 2 (序列 3->4)。",
        "i=3 (a[3]=2)：只有 1<2 能接！dp[3] = dp[1] + 1 = 2 (序列 1->2)。",
        "i=4 (a[4]=5)：前面 4<5 且 dp[2]=2 最大！dp[4] = dp[2] + 1 = 3 (序列 3->4->5)。",
        "i=5 (a[5]=3)：前面 1<3, 2<3，选最大 dp[3]+1 = 3 -> dp[5] = 3 (序列 1->2->3)。",
        "i=6 (a[6]=6)：接在 5 后 dp[4]+1 = 4！全局最长上升子序列长度 = 4（如 1->2->5->6）！",
    ]
    xs = [110 + i * 122 for i in range(7)]

    def draw_scene(step: int, t: float) -> Image.Image:
        f = GifFrame("算法动图", "线性 DP（LIS 最长上升子序列）：dp[i] 存以 a[i] 结尾的最长长度", subs[step], "green", "bottom")
        f.text_left(36, 128, "a[i]", size=14, fill=C["muted"], bold=True, mono=True)
        f.text_left(32, 246, "dp[i]", size=14, fill=C["green_dk"], bold=True, mono=True)
        for i in range(7):
            cx = xs[i]
            is_cur = (i == step)
            is_prev = (i == prv[step])
            filled = (i <= step)
            # Top row a[i]
            f.rrect((cx - 42, 108, cx + 42, 166), radius=10, fill=C["amber_bg"] if is_cur else (C["blue_bg"] if is_prev else C["white"]), outline=C["amber"] if is_cur else (C["blue"] if is_prev else C["border"]), width=3 if (is_cur or is_prev) else 1.5)
            f.text_center(cx, 137, str(a[i]), size=24, fill=C["ink"], bold=True, mono=True)
            f.text_center(cx, 180, f"i={i}", size=11, fill=C["muted"], mono=True)
            # Bottom row dp[i]
            f.rrect((cx - 42, 224, cx + 42, 286), radius=10, fill=C["green"] if is_cur else (C["green_bg"] if filled else C["white"]), outline=C["green"] if filled else C["border"], width=3 if is_cur else 1.5)
            f.text_center(cx, 255, str(dp[i]) if filled else "?", size=24, fill=C["white"] if is_cur else (C["green_dk"] if filled else C["faint"]), bold=True, mono=True)
        # Transition curved arrow from prev[step] -> step
        p = prv[step]
        if p >= 0:
            x1, x2 = xs[p], xs[step]
            cur_x = lerp(x1, x2, t)
            f.curved_arrow(x1, 290, (x1 + x2) / 2, 336, x2, 290, color=C["blue"], width=3)
            f.pill((x1 + x2) / 2 - 74, 304, (x1 + x2) / 2 + 74, 330, f"a[{p}]<{a[step]}: dp+1", size=12, fill=C["blue"], outline=None, text_color=C["white"], mono=True)
            f.circle(cur_x, 292 + 16 * math.sin(math.pi * t), 7, fill=C["amber"], outline=C["white"], width=1.5)

        b1 = f"计算 dp[{step}]: a[{step}] = {a[step]} -> dp[{step}] = {dp[step]}  |  当前全局最优 = {max(dp[:step+1])}"
        b2 = "状态转移: if (a[j] < a[i]) dp[i] = max(dp[i], dp[j] + 1);  // O(N^2), 二分可优至 O(N log N)"
        f.bottom_bar(b1, b2, step, 7)
        return f.render()

    for s in range(7):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=4 if prv[s] >= 0 else 2, frame_ms=70, hold_ms=1050)
    return frames, durs


# 31. p2_13_knapsack_dp: 0-1 背包一维倒序防重复选动画
@register_gif("p2_13_knapsack_dp")
def anim_p2_13() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Capacity V=6, item (w=2, v=5), starting from previous dp=[0,0,3,3,3,3,3] (after item1 w=2,v=3)
    # Wait: starting from all-0 makes the "double-pick bug" even MORE obvious!
    # Start dp = [0, 0, 0, 0, 0, 0, 0], single item (w=2, v=5)
    # Reverse j=6..2: reads dp[4]=0 -> dp[6]=5, dp[5]=5, dp[4]=5, dp[3]=5, dp[2]=5! Everyone gets item at most ONCE!
    # Contrast final frame: if forward j=2..6, dp[2]=5 -> dp[4]=dp[2]+5=10 -> dp[6]=15 (picked 3 times = BUG!)
    steps = [
        (6, [0, 0, 0, 0, 0, 0, 5], False, "装入 1 件物品 (重 w=2, 值 v=5)，必须【倒序】从右往左刷！j=6 读旧值 dp[4]=0 -> 5。"),
        (5, [0, 0, 0, 0, 0, 5, 5], False, "继续倒序 j=5：读左边还没被改过的旧值 dp[3]=0 -> dp[5] = 0 + 5 = 5。"),
        (4, [0, 0, 0, 0, 5, 5, 5], False, "倒序 j=4：读旧值 dp[2]=0 -> dp[4] = 5（不会错把同一件物品装两次！）。"),
        (3, [0, 0, 0, 5, 5, 5, 5], False, "倒序 j=3：读旧值 dp[1]=0 -> dp[3] = 5。"),
        (2, [0, 0, 5, 5, 5, 5, 5], False, "倒序 j=2：读旧值 dp[0]=0 -> dp[2] = 5。全表每个容量最多装 1 次该物品，完美正确！"),
        (4, [0, 0, 5, 5, 10, 10, 15], True, "反面教材（若正序 j=2..6）：dp[4] 读到刚更新的 dp[2]=5 算出 10！同一件物品被错装了 3 次！"),
    ]
    xs = [110 + j * 122 for j in range(7)]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        cur_j, dp_arr, is_bug, sub = steps[sidx]
        f = GifFrame("算法动图", "0-1 背包一维优化：为什么内层容量 j 必须倒序枚举？", sub, "red" if is_bug else "blue", "bottom")
        f.pill(42, 96, 304, 126, "当前物品: 重量 w = 2, 价值 v = 5", size=13, fill=C["amber_bg"], outline=C["amber_bd"], text_color=C["amber_dk"])
        f.pill(630, 96, 916, 126, "错误示范: 正序变完全背包!" if is_bug else "正确方向: 从右往左 j = 6 -> 2", size=13, fill=C["red"] if is_bug else C["green"], outline=None, text_color=C["white"])

        for j in range(7):
            cx = xs[j]
            is_dst = (j == cur_j)
            is_src = (j == cur_j - 2)
            if is_bug:
                bg = C["red"] if j in (4, 6) else (C["red_bg"] if j >= 2 else C["white"])
                bd = C["red"] if j >= 2 else C["border"]
                tc = C["white"] if j in (4, 6) else (C["red"] if j >= 2 else C["ink"])
            else:
                bg = C["green"] if is_dst else (C["blue_bg"] if is_src else (C["green_bg"] if dp_arr[j] > 0 else C["white"]))
                bd = C["green"] if is_dst else (C["blue"] if is_src else (C["green_bd"] if dp_arr[j] > 0 else C["border"]))
                tc = C["white"] if is_dst else (C["blue"] if is_src else C["ink"])
            f.rrect((cx - 44, 156, cx + 44, 224), radius=12, fill=bg, outline=bd, width=3 if (is_dst or is_src) else 1.6)
            f.text_center(cx, 190, str(dp_arr[j]), size=26, fill=tc, bold=True, mono=True)
            f.text_center(cx, 240, f"dp[{j}]", size=12.5, fill=C["muted"], bold=True, mono=True)

        # Curved read arrow from j-2 -> j
        src_x, dst_x = xs[cur_j - 2], xs[cur_j]
        col = C["red"] if is_bug else C["blue"]
        f.curved_arrow(src_x, 256, (src_x + dst_x) / 2, 326, dst_x, 256, color=col, width=3.2)
        f.pill((src_x + dst_x) / 2 - 96, 294, (src_x + dst_x) / 2 + 96, 324, "误读新值: 5+5=10 (重装!)" if is_bug else f"读旧 dp[{cur_j-2}]=0, +5 -> 5", size=12, fill=col, outline=None, text_color=C["white"])
        f.circle(lerp(src_x, dst_x, t), 278 + 20 * math.sin(math.pi * t), 7, fill=C["amber"], outline=C["white"], width=1.5)

        b1 = "正序 j=w..V -> 同物品可无限选 (完全背包!)" if is_bug else f"倒序 j={cur_j}: dp[{cur_j}] = max(dp[{cur_j}], dp[{cur_j-2}] + 5) = 5"
        b2 = "0-1 背包铁律: for (int j = V; j >= w[i]; j--) dp[j] = max(dp[j], dp[j - w[i]] + v[i]);"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5, frame_ms=70, hold_ms=1050 if s < 5 else 1550)
    return frames, durs


# ===========================================================================
# PART 4: PHASE 3 & PHASE 4-5 ANIMATED GIF GENERATORS (17 bespoke animators)
# ===========================================================================

# 32. p3_01_dsu: 并查集合并与路径压缩
@register_gif("p3_01_dsu")
def anim_p3_01() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Positions transition smoothly from chain (1<-2<-3<-4) to star (1 <- {2,3,4})
    chain_pos = {1: (250, 128), 2: (250, 194), 3: (250, 256), 4: (250, 314), 5: (640, 194), 6: (640, 276)}
    star_pos = {1: (250, 140), 2: (126, 276), 3: (250, 276), 4: (374, 276), 5: (640, 194), 6: (640, 276)}
    steps = [
        ("init", "连续多次 merge 后形成深链 4 -> 3 -> 2 -> 1，每次找老大都要爬 3 层太慢了！", "fa = {1:1, 2:1, 3:2, 4:3, 5:5, 6:5}", "链越长，find(4) 越退化为 O(N)"),
        ("trace", "调用 find(4)：顺着父指针一路向上寻根 4 -> 3 -> 2 -> 找到老大 1！", "find(4) -> find(3) -> find(2) -> 返回老大 1!", "接下来在递归返回时，顺手施展【路径压缩】！"),
        ("compress", "路径压缩魔法：把沿途的 4、3、2 全部直接改挂到老大 1 下面！树高瞬间压成 2！", "fa[4] = fa[3] = fa[2] = 1  // 全部一步直达树根!", "int find(int x) { return fa[x] == x ? x : fa[x] = find(fa[x]); }"),
        ("merge", "再执行 merge(4, 6)：find(4)=1, find(6)=5，直接让老大 5 认 1 做老大 (fa[5] = 1)！", "merge(4, 6): fa[find(6)] = find(4) -> 两个帮派瞬间合一!", "路径压缩 + 按秩合并 -> 单次操作近乎 O(1) (均摊 O(alpha(N)))！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        mode, sub, b1, b2 = steps[sidx]
        f = GifFrame("算法动图", "并查集（DSU）：find 路径压缩拍扁长链 + merge 帮派合并", sub, "blue", "bottom")
        # Interpolate node positions
        pos = {}
        for u in range(1, 7):
            if mode == "compress":
                pos[u] = (lerp(chain_pos[u][0], star_pos[u][0], t), lerp(chain_pos[u][1], star_pos[u][1], t))
            elif mode == "merge":
                pos[u] = star_pos[u]
            else:
                pos[u] = chain_pos[u]
        # Draw parent edges
        if mode in ("init", "trace"):
            edges = [(2, 1), (3, 2), (4, 3), (6, 5)]
        elif mode == "compress":
            edges = [(2, 1), (3, 1), (4, 1), (6, 5)] if t > 0.35 else [(2, 1), (3, 2), (4, 3), (6, 5)]
        else:
            edges = [(2, 1), (3, 1), (4, 1), (6, 5), (5, 1)]
        for u, p in edges:
            x1, y1 = pos[u]
            x2, y2 = pos[p]
            dx, dy = x2 - x1, y2 - y1
            d = max(1.0, math.hypot(dx, dy))
            ux, uy = dx / d, dy / d
            col = C["green"] if (mode == "compress" and u in (3, 4)) else (C["amber"] if (mode == "merge" and (u, p) == (5, 1)) else (C["blue"] if mode == "trace" and u in (2, 3, 4) else C["muted"]))
            if mode == "merge" and (u, p) == (5, 1):
                ex, ey = lerp(x1, x2 - ux * 24, t), lerp(y1, y2 - uy * 24, t)
                f.arrow(x1 + ux * 24, y1 + uy * 24, ex, ey, color=col, width=3.5)
            else:
                f.arrow(x1 + ux * 24, y1 + uy * 24, x2 - ux * 24, y2 - uy * 24, color=col, width=3 if col != C["muted"] else 2.2)

        for u in range(1, 7):
            cx, cy = pos[u]
            is_root = (u == 1) or (u == 5 and mode != "merge")
            bg = C["amber"] if is_root else (C["green_bg"] if mode == "compress" and u in (2, 3, 4) else C["blue_bg"])
            bd = C["amber_dk"] if is_root else (C["green"] if mode == "compress" and u in (2, 3, 4) else C["blue"])
            tc = C["white"] if is_root else C["ink"]
            f.node(cx, cy, 22, str(u), fill=bg, outline=bd, text_color=tc, size=18)
        if mode == "trace":
            # Moving highlight dot climbing 4->1
            py = lerp(314, 128, t)
            f.circle(250, py, 9, fill=C["red"], outline=C["white"], width=2)
            f.pill(310, 200, 468, 232, "向上寻根 find(4)", size=13, fill=C["blue"], outline=None, text_color=C["white"])
        elif mode == "compress":
            f.pill(420, 146, 560, 178, "瞬间压扁!", size=14, fill=C["green"], outline=None, text_color=C["white"])
        elif mode == "merge":
            f.pill(410, 114, 578, 146, "fa[5] = 1 合并!", size=13.5, fill=C["amber"], outline=None, text_color=C["white"])

        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=7 if s >= 1 else 3, frame_ms=70, hold_ms=1200)
    return frames, durs


# 33. p3_02_monotonic_ds: 单调栈求右侧第一个更大元素
@register_gif("p3_02_monotonic_ds")
def anim_p3_02() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    a = [2, 5, 3, 7, 1, 6]
    # Monotonic decreasing stack (stores values for visual clarity):
    steps = [
        (0, [2], [], ["?", "?", "?", "?", "?", "?"], "i=0 (值 2)：栈空，直接入栈！栈内 [2]。"),
        (1, [5], [2], ["5", "?", "?", "?", "?", "?"], "i=1 (值 5)：5 > 栈顶 2！踢掉 2 并记 ans[0]=5，然后 5 入栈！"),
        (2, [5, 3], [], ["5", "?", "?", "?", "?", "?"], "i=2 (值 3)：3 < 栈顶 5，保持栈顶到栈底递增，直接入栈！栈内 [5, 3]。"),
        (3, [7], [3, 5], ["5", "7", "7", "?", "?", "?"], "i=3 (值 7)：7 连续踢掉栈顶 3 和 5！记 ans[2]=7, ans[1]=7，然后 7 入栈！"),
        (4, [7, 1], [], ["5", "7", "7", "?", "?", "?"], "i=4 (值 1)：1 < 栈顶 7，直接入栈！栈内 [7, 1]。"),
        (5, [7, 6], [1], ["5", "7", "7", "0", "6", "0"], "i=5 (值 6)：6 踢掉栈顶 1 记 ans[4]=6 后入栈！剩余 7, 6 右侧无更大值记 0！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        ci, st, popped, ans, sub = steps[sidx]
        f = GifFrame("算法动图", "单调栈（找右侧第一个更大数）：新来的更高，就踢掉矮栈顶！", sub, "purple", "bottom")
        # Left: Array a[] & ans[]
        f.text_left(44, 102, "输入数组 a[] 与实时答案 ans[]", size=13, fill=C["muted"], bold=True)
        for i, v in enumerate(a):
            x0 = 46 + i * 94
            is_cur = (i == ci)
            in_st = (v in st and i <= ci)
            f.rrect((x0, 130, x0 + 78, 192), radius=10, fill=C["amber"] if is_cur else (C["purple_bg"] if in_st else C["white"]), outline=C["amber_dk"] if is_cur else (C["purple"] if in_st else C["border"]), width=3 if is_cur else 1.5)
            f.text_center(x0 + 39, 161, str(v), size=24, fill=C["white"] if is_cur else C["ink"], bold=True, mono=True)
            f.text_center(x0 + 39, 206, f"i={i}", size=11, fill=C["muted"], mono=True)
            # ans box below
            got = ans[i] != "?"
            f.rrect((x0, 232, x0 + 78, 282), radius=9, fill=C["green_bg"] if got else C["stage"], outline=C["green"] if got else C["border"], width=2 if got else 1.2)
            f.text_center(x0 + 39, 257, ans[i], size=19, fill=C["green_dk"] if got else C["faint"], bold=True, mono=True)
            f.text_center(x0 + 39, 296, f"ans[{i}]", size=11, fill=C["muted"], mono=True)
        if popped:
            f.pill(46, 310, 340, 336, f"本步弹出更小栈顶: {popped} -> 结算答案!", size=12, fill=C["red_bg"], outline=C["red_bd"], text_color=C["red"])

        # Right: Stack container
        f.rrect((650, 98, 916, 332), radius=14, fill=C["white"], outline=C["purple_bd"], width=2)
        f.text_center(783, 118, "单调递减栈 (底大顶小)", size=13, fill=C["purple"], bold=True)
        f.line(710, 146, 710, 312, fill=C["purple"], width=3)
        f.line(856, 146, 856, 312, fill=C["purple"], width=3)
        f.line(710, 312, 856, 312, fill=C["purple"], width=3)
        for k, v in enumerate(st):
            by = 264 - k * 48
            is_top = (k == len(st) - 1)
            yy = lerp(142, by, t) if is_top else by
            f.rrect((724, yy, 842, yy + 38), radius=8, fill=C["purple"] if is_top else C["purple_bg"], outline=C["purple"], width=2)
            f.text_center(783, yy + 19, str(v), size=18, fill=C["white"] if is_top else C["purple"], bold=True, mono=True)
        if popped and t < 0.75:
            px = lerp(783, 886, t / 0.75)
            py = lerp(176, 134, t / 0.75)
            f.circle(px, py, 16, fill=C["red"], outline=C["white"], width=2)
            f.text_center(px, py, str(popped[-1]), size=13, fill=C["white"], bold=True, mono=True)

        b1 = f"扫描 a[{ci}]={a[ci]}  |  弹出 {popped if popped else '无'}  |  当前栈 = {st}"
        b2 = "while (!st.empty() && a[st.top()] < a[i]) { ans[st.top()] = a[i]; st.pop(); }  // 每个数最多出入各1次 -> O(N)!"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5, frame_ms=70, hold_ms=1100)
    return frames, durs


# 34. p3_03_sparse_table: ST 表倍增区间重叠 O(1) RMQ 查询
@register_gif("p3_03_sparse_table")
def anim_p3_03() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    a = [3, 7, 2, 9, 5, 8, 4, 6]  # 1-indexed 1..8
    steps = [
        (0, "第 1 步（预处理 k=0）：st[i][0] 存长度 2^0=1 的单点最大值，就是原数组 a[i]。", "st[i][0] = a[i]  (每格管辖长度 1)", "ST 表专治静态区间最值 RMQ：预处理 O(N log N)，查询 O(1)！"),
        (1, "第 2 步（倍增递推 k=1,2）：大区间由两个小一半的相邻区间拼成：st[i][k] = max(左半, 右半)！", "st[2][2] = max(st[2][1], st[4][1]) = max(7, 9) = 9  (长度 2^2 = 4)", "同理算出 st[4][2] = max(a[4..7]) = 9（每段长度都是 2 的幂次）"),
        (2, "第 3 步（查询 [2, 7] 最大值）：区间长度 6，取 k = log2(6) = 2（块长 2^2 = 4），拆出左块 [2, 5]！", "左覆盖块: st[l][k] = st[2][2] -> 覆盖 [2..5]，最大值 = 9", "一块长度 4 盖不完 6，但再来一块从右端点倒推 4 格呢？"),
        (3, "第 4 步（重叠覆盖秒出答案！）：右块 st[7-4+1][2] = st[4][2] 覆盖 [4..7]，中间 [4..5] 重叠无所谓！", "max(st[2][2], st[4][2]) = max(9, 9) = 9 (命中! 仅 O(1) 一次 max)", "因为 max(x, x) = x 允许区间重叠，所以 O(1) 极速查最值！（但区间和不能用 ST 表）"),
    ]
    xs = [92 + i * 108 for i in range(8)]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        _, sub, b1, b2 = steps[sidx]
        f = GifFrame("算法动图", "ST 表（Sparse Table）：两块 2^k 区间重叠覆盖，O(1) 查 RMQ！", sub, "blue", "bottom")
        # Draw array a[1..8]
        for i, v in enumerate(a):
            cx = xs[i]
            in_q = (sidx >= 2 and 1 <= i <= 6)  # 1-indexed [2..7]
            f.rrect((cx - 40, 108, cx + 40, 162), radius=10, fill=C["amber_bg"] if in_q else C["white"], outline=C["amber"] if in_q else C["border"], width=2.5 if in_q else 1.5)
            f.text_center(cx, 135, str(v), size=22, fill=C["ink"], bold=True, mono=True)
            f.text_center(cx, 174, f"[{i+1}]", size=11, fill=C["muted"], mono=True)

        if sidx == 0:
            for i in range(8):
                cx = xs[i]
                f.rrect((cx - 38, 206, cx + 38, 244), radius=8, fill=C["blue_bg"], outline=C["blue_bd"], width=1.8)
                f.text_center(cx, 225, f"st[{i+1}][0]={a[i]}", size=11, fill=C["blue"], bold=True, mono=True)
        elif sidx == 1:
            # Show k=1 blocks [2,3] & [4,5] merging into k=2 [2..5]
            f.rrect((xs[1] - 40, 198, xs[2] + 40, 234), radius=9, fill=C["blue_bg"], outline=C["blue"], width=2)
            f.text_center((xs[1] + xs[2]) / 2, 216, "st[2][1] = max(7,2) = 7", size=13, fill=C["blue"], bold=True, mono=True)
            f.rrect((xs[3] - 40, 198, xs[4] + 40, 234), radius=9, fill=C["purple_bg"], outline=C["purple"], width=2)
            f.text_center((xs[3] + xs[4]) / 2, 216, "st[4][1] = max(9,5) = 9", size=13, fill=C["purple"], bold=True, mono=True)
            # Merged k=2 bar
            bw = lerp(80, xs[4] - xs[1] + 80, t)
            f.rrect((xs[1] - 40, 260, xs[1] - 40 + bw, 304), radius=10, fill=C["green_bg"], outline=C["green"], width=2.8)
            f.text_center(xs[1] - 40 + bw / 2, 282, "st[2][2] = max(7, 9) = 9  (长度 2^2 = 4)", size=14, fill=C["green_dk"], bold=True)
        elif sidx >= 2:
            # Query bracket [2..7]
            f.pill(xs[1] - 40, 88, xs[6] + 40, 106, "查询目标区间 [l=2, r=7]  (len=6, k=log2(6)=2, 块长=4)", size=11, fill=C["amber"], outline=None, text_color=C["white"])
            # Left block [2..5]
            bw1 = lerp(40, xs[4] - xs[1] + 80, t if sidx == 2 else 1.0)
            f.rrect((xs[1] - 40, 200, xs[1] - 40 + bw1, 240), radius=10, fill=C["blue_bg"], outline=C["blue"], width=2.8)
            f.text_center(xs[1] - 40 + bw1 / 2, 220, "左块 st[2][2] 覆盖 [2..5] -> max=9", size=13.5, fill=C["blue"], bold=True)
            if sidx == 3:
                bw2 = lerp(40, xs[6] - xs[3] + 80, t)
                f.rrect((xs[6] + 40 - bw2, 254, xs[6] + 40, 294), radius=10, fill=C["green_bg"], outline=C["green"], width=2.8)
                f.text_center(xs[6] + 40 - bw2 / 2, 274, "右块 st[4][2] 覆盖 [4..7] -> max=9", size=13.5, fill=C["green_dk"], bold=True)
                # Highlight overlap zone [4..5]
                f.pill(xs[3] - 32, 306, xs[4] + 32, 334, "重叠区 [4..5] 取 max 无影响!", size=12, fill=C["purple"], outline=None, text_color=C["white"])

        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6, frame_ms=75, hold_ms=1250)
    return frames, durs


# 35. p3_04_fenwick_bit: 树状数组 lowbit 跳步更新与查询
@register_gif("p3_04_fenwick_bit")
def anim_p3_04() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # BIT c[1..8] spans: (i, start, end, row_level)
    spans = [
        (1, 1, 1, 0), (3, 3, 3, 0), (5, 5, 5, 0), (7, 7, 7, 0),
        (2, 1, 2, 1), (6, 5, 6, 1),
        (4, 1, 4, 2),
        (8, 1, 8, 3),
    ]
    steps = [
        ("overview", [], "树状数组结构：每个 c[i] 管辖以 i 结尾、长度为 lowbit(i) = i & -i 的一段区间！", "lowbit(i) = i & (-i)  // 提取二进制最低位的 1", "例如 c[4] 管 [1..4] (长4)，c[6] 管 [5..6] (长2)，c[7] 管 [7..7] (长1)"),
        ("add", [3], "单点修改 add(3, +5)：先加到 c[3]（3 二进制 0011，lowbit=1），准备往上爬！", "i = 3: c[3] += 5  -> 下一步 i += lowbit(3) = 3 + 1 = 4", "只修改包含位置 3 的管辖块，绝不碰无关节点！"),
        ("add", [3, 4], "向上跳到 c[4]（4 二进制 0100，lowbit=4）：c[4] += 5，下一步 4 + 4 = 8！", "i = 4: c[4] += 5  -> 下一步 i += lowbit(4) = 4 + 4 = 8", "每次 += lowbit(i) 把末尾 1 进位消掉，最多跳 log N 次！"),
        ("add", [3, 4, 8], "跳到 c[8]：c[8] += 5，8 + 8 = 16 > 8 结束！更新 3 步搞定 O(log N)！", "add(3, +5) 路径: c[3] -> c[4] -> c[8] 全部更新完毕!", "for (int i = x; i <= n; i += i & -i) c[i] += val;"),
        ("query", [7, 6, 4], "前缀查询 query(7)：从 7 不断【减去】lowbit：7(管7) -> 6(管5..6) -> 4(管1..4) -> 0！", "sum(1..7) = c[7] + c[6] + c[4]  (完美无缝拼满 [1..7]!)", "for (int i = x; i > 0; i -= i & -i) res += c[i];  // 代码仅 4 行 O(log N)!"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        mode, active_nodes, sub, b1, b2 = steps[sidx]
        f = GifFrame("算法动图", "树状数组（BIT）：利用 lowbit(i) 跳步更新与拼接前缀和！", sub, "green" if mode == "query" else "blue", "bottom")
        x_base = 82
        cw = 100
        # Bottom index ruler 1..8
        for i in range(1, 9):
            cx = x_base + (i - 1) * cw + 42
            f.text_center(cx, 324, f"[{i}]", size=12, fill=C["muted"], bold=True, mono=True)
        # Draw BIT coverage bars by level
        for idx, l, r, lv in spans:
            x0 = x_base + (l - 1) * cw + 4
            x1 = x_base + (r - 1) * cw + 84
            y0 = 266 - lv * 50
            y1 = y0 + 38
            is_act = idx in active_nodes
            is_tip = (active_nodes and idx == active_nodes[-1])
            if mode == "add" and is_act:
                bg, bd, fg = (C["amber"] if is_tip else C["blue_bg"]), (C["amber_dk"] if is_tip else C["blue"]), (C["white"] if is_tip else C["blue"])
            elif mode == "query" and is_act:
                bg, bd, fg = C["green"], C["green_dk"], C["white"]
            else:
                bg, bd, fg = C["white"], C["border"], C["sub"]
            f.rrect((x0, y0, x1, y1), radius=9, fill=bg, outline=bd, width=3 if is_act else 1.6)
            lbl = f"c[{idx}] (+5)" if (mode == "add" and is_act) else (f"c[{idx}] [{l}..{r}]" if r > l else f"c[{idx}]")
            f.text_center((x0 + x1) / 2, (y0 + y1) / 2, lbl, size=13, fill=fg, bold=True, mono=is_pure_ascii(lbl))
        # Draw jump arrows
        if mode == "add" and len(active_nodes) >= 2:
            coords = {3: (x_base + 2 * cw + 44, 285), 4: (x_base + 3 * cw + 44, 185), 8: (x_base + 7 * cw + 44, 135)}
            for a_i, b_i in zip(active_nodes, active_nodes[1:]):
                x1, y1 = coords[a_i]
                x2, y2 = coords[b_i]
                f.arrow(x1, y1 - 18, lerp(x1, x2, t if b_i == active_nodes[-1] else 1.0), lerp(y1 - 18, y2 + 18, t if b_i == active_nodes[-1] else 1.0), color=C["amber"], width=3.2)
        elif mode == "query":
            f.pill(580, 102, 916, 134, "7 -> 6 -> 4 -> 0 (无缝拼出 1..7!)", size=13, fill=C["green"], outline=None, text_color=C["white"])
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5 if s > 0 else 3, frame_ms=75, hold_ms=1150)
    return frames, durs


# 36. p3_05_segment_tree_core: 线段树区间拆分与 pushdown 懒标记
@register_gif("p3_05_segment_tree_core")
def anim_p3_05() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Segment tree for [1..8], show top 3 levels + [3,3],[4,4] leaves
    nodes = {
        "1-8": (480, 110, "[1,8]"),
        "1-4": (260, 170, "[1,4]"), "5-8": (700, 170, "[5,8]"),
        "1-2": (130, 232, "[1,2]"), "3-4": (370, 232, "[3,4]"), "5-6": (590, 232, "[5,6]"), "7-8": (820, 232, "[7,8]"),
        "3-3": (272, 306, "[3,3]"), "4-4": (468, 306, "[4,4]"),
    }
    edges = [("1-8", "1-4"), ("1-8", "5-8"), ("1-4", "1-2"), ("1-4", "3-4"), ("5-8", "5-6"), ("5-8", "7-8"), ("3-4", "3-3"), ("3-4", "4-4")]
    steps = [
        (["1-8"], [], {}, "任务 1：区间修改 [3, 6] 全部 +5！从根节点 [1,8] 开始二分向下定位。", "update([3, 6], +5): 从根 [1,8] 向左右子树递归拆分", "线段树把任何区间拆成不超过 2 log N 个树节点！"),
        (["1-8", "1-4", "5-8", "3-4", "5-6"], ["3-4", "5-6"], {"3-4": "+5", "5-6": "+5"}, "完全覆盖！[3,4] 与 [5,6] 完整落在 [3,6] 内：直接更新区间和并挂上懒标记 lazy=+5，不往下递归！", "命中完整块 [3,4] 与 [5,6] -> 贴 lazy=+5 立刻返回 (O(log N)!)", "懒标记核心哲学: 欠子树的账先记在父节点账本上，用到儿子再下传！"),
        (["1-8", "1-4", "3-4"], ["3-4", "5-6"], {"3-4": "+5", "5-6": "+5"}, "任务 2：现在要查询单点 [3, 3]！路过带有 lazy=+5 的节点 [3,4]，必须先还账！", "query([3, 3]) 经过 [3,4] -> 发现 lazy != 0，触发 pushdown!", "绝不能带着未下传的懒标记直接往下查，否则儿子还是旧值！"),
        (["3-4", "3-3", "4-4"], ["3-3", "4-4"], {"5-6": "+5", "3-3": "+5", "4-4": "+5"}, "pushdown 下传成功！[3,4] 把 +5 分别发给儿子 [3,3] 和 [4,4]，并把自己 lazy 清零！", "pushdown(p): 儿子 sum += len*lazy, lazy += lazy; 自己 lazy = 0", "之后继续查 [3,3] 拿到最新值！每次修改与查询都严格 O(log N)！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        path, cover, lazies, sub, b1, b2 = steps[sidx]
        f = GifFrame("算法动图", "线段树核心：区间二分拆分 + Lazy 懒标记与 pushdown 下传", sub, "amber" if sidx == 3 else "blue", "bottom")
        for u, v in edges:
            x1, y1, _ = nodes[u]
            x2, y2, _ = nodes[v]
            hi = (u in path and v in path)
            f.line(x1, y1 + 16, x2, y2 - 16, fill=C["amber"] if (sidx == 3 and u == "3-4") else (C["blue"] if hi else C["border"]), width=3.2 if hi else 1.8)
        if sidx == 3 and t < 0.85:
            # Animated packets flowing from 3-4 to 3-3 and 4-4
            u = min(1.0, t / 0.82)
            for dst in ("3-3", "4-4"):
                px = lerp(nodes["3-4"][0], nodes[dst][0], u)
                py = lerp(nodes["3-4"][1] + 18, nodes[dst][1] - 18, u)
                f.circle(px, py, 12, fill=C["amber"], outline=C["white"], width=2)
                f.text_center(px, py, "+5", size=10, fill=C["white"], bold=True, mono=True)
        for k, (nx, ny, lbl) in nodes.items():
            is_cov = k in cover
            in_p = k in path
            bg = C["green"] if (is_cov and sidx in (1, 3)) else (C["blue_bg"] if in_p else C["white"])
            bd = C["green_dk"] if (is_cov and sidx in (1, 3)) else (C["blue"] if in_p else C["border"])
            tc = C["white"] if (is_cov and sidx in (1, 3)) else (C["blue"] if in_p else C["ink"])
            f.rrect((nx - 42, ny - 17, nx + 42, ny + 17), radius=10, fill=bg, outline=bd, width=2.8 if (is_cov or in_p) else 1.5)
            f.text_center(nx, ny, lbl, size=14, fill=tc, bold=True, mono=True)
            if k in lazies:
                if k == "3-3":
                    f.pill(nx - 114, ny - 11, nx - 46, ny + 11, f"lazy{lazies[k]}", size=10.5, fill=C["amber"], outline=None, text_color=C["white"], mono=True)
                elif k == "4-4":
                    f.pill(nx + 46, ny - 11, nx + 114, ny + 11, f"lazy{lazies[k]}", size=10.5, fill=C["amber"], outline=None, text_color=C["white"], mono=True)
                else:
                    f.pill(nx + 32, ny - 26, nx + 102, ny - 4, f"lazy{lazies[k]}", size=10.5, fill=C["amber"], outline=None, text_color=C["white"], mono=True)
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s == 3 else 4, frame_ms=75, hold_ms=1250)
    return frames, durs


# 37. p3_06_topo_dag: 拓扑排序入度为 0 剥洋葱
@register_gif("p3_06_topo_dag")
def anim_p3_06() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    pos = {1: (120, 152), 2: (120, 274), 3: (320, 212), 4: (520, 152), 5: (520, 274)}
    edges = [(1, 3), (2, 3), (3, 4), (3, 5), (4, 5)]
    # Indegrees initially: 1:0, 2:0, 3:2, 4:1, 5:2
    steps = [
        ({1: 0, 2: 0, 3: 2, 4: 1, 5: 2}, [], [], "统计每个点的入度 in[u]：点 1 和点 2 入度为 0（没有前置课），立刻入队！"),
        ({1: 0, 2: 0, 3: 1, 4: 1, 5: 2}, [1], [(1, 3)], "弹出点 1 写入拓扑序，剥掉出边 1->3！点 3 的入度从 2 减成 1。"),
        ({1: 0, 2: 0, 3: 0, 4: 1, 5: 2}, [1, 2], [(1, 3), (2, 3)], "弹出点 2 写入拓扑序，剥掉出边 2->3！点 3 入度降为 0，立刻入队！"),
        ({1: 0, 2: 0, 3: 0, 4: 0, 5: 1}, [1, 2, 3], [(1, 3), (2, 3), (3, 4), (3, 5)], "弹出点 3，剥掉 3->4 和 3->5！点 4 入度变 0 入队，点 5 入度变 1。"),
        ({1: 0, 2: 0, 3: 0, 4: 0, 5: 0}, [1, 2, 3, 4], [(1, 3), (2, 3), (3, 4), (3, 5), (4, 5)], "弹出点 4，剥掉 4->5！点 5 入度终于归 0 入队！"),
        ({1: 0, 2: 0, 3: 0, 4: 0, 5: 0}, [1, 2, 3, 4, 5], edges, "弹出点 5！全部 5 个点均已出队，拓扑序 [1, 2, 3, 4, 5] 合法且无环！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        indeg, order, removed, sub = steps[sidx]
        f = GifFrame("算法动图", "拓扑排序（Kahn 剥洋葱）：入度为 0 就出队，顺手删出边！", sub, "green", "bottom")
        for u, v in edges:
            x1, y1 = pos[u]
            x2, y2 = pos[v]
            dx, dy = x2 - x1, y2 - y1
            d = math.hypot(dx, dy)
            ux, uy = dx / d, dy / d
            is_rem = (u, v) in removed
            f.arrow(x1 + ux * 26, y1 + uy * 26, x2 - ux * 26, y2 - uy * 26, color=C["border_soft"] if is_rem else C["blue"], width=2 if is_rem else 2.8, dashed=is_rem)
        for u, (cx, cy) in pos.items():
            done = u in order
            is_cur = (order and u == order[-1])
            ready = (not done and indeg[u] == 0)
            bg = C["green"] if is_cur else (C["green_bg"] if done else (C["amber_bg"] if ready else C["white"]))
            bd = C["green_dk"] if is_cur else (C["green"] if done else (C["amber"] if ready else C["border"]))
            tc = C["white"] if is_cur else C["ink"]
            f.node(cx, cy, 24, str(u), fill=bg, outline=bd, text_color=tc, size=18)
            f.pill(cx - 28, cy + 28, cx + 28, cy + 48, f"in={indeg[u]}", size=11, fill=C["green"] if indeg[u] == 0 else C["gray_bg"], outline=None, text_color=C["white"] if indeg[u] == 0 else C["muted"], mono=True)

        # Right panel: Topological order result
        f.rrect((612, 114, 916, 318), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.pill(664, 128, 864, 158, "拓扑排序输出序列", size=13.5, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
        for k in range(5):
            bx = 630 + k * 54
            filled = k < len(order)
            f.rrect((bx, 180, bx + 44, 228), radius=8, fill=C["green"] if (filled and k == len(order) - 1) else (C["green_bg"] if filled else C["stage"]), outline=C["green"] if filled else C["border"], width=2)
            if filled:
                f.text_center(bx + 22, 204, str(order[k]), size=18, fill=C["white"] if k == len(order) - 1 else C["green_dk"], bold=True, mono=True)
        f.text_center(764, 258, f"已出队节点数: {len(order)} / 5", size=13.5, fill=C["ink"], bold=True)
        f.text_center(764, 286, "若最终出队数 < N，则图中必有环！", size=12, fill=C["red"], bold=True)

        b1 = f"拓扑序: {order}  |  本步出队: {order[-1] if order else '准备入队 (in==0)'}"
        b2 = "if (--in[v] == 0) q.push(v);  // 拓扑序天然满足所有依赖，最适合 DAG 上 DP！"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=4, frame_ms=70, hold_ms=1050)
    return frames, durs


# 38. p3_07_shortest_path: 堆优化 Dijkstra 松弛最短路
@register_gif("p3_07_shortest_path")
def anim_p3_07() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    pos = {1: (100, 212), 2: (260, 128), 3: (260, 296), 4: (454, 212)}
    edges = [(1, 2, 4), (1, 3, 1), (3, 2, 2), (2, 4, 3), (3, 4, 8)]
    # Dijkstra from 1:
    # Step 0: init dist=[0, INF, INF, INF], pq=[(0,1)]
    # Step 1: pop 1 (d=0), relax 1->2(4), 1->3(1). dist=[0, 4, 1, INF]
    # Step 2: pop 3 (d=1), relax 3->2(1+2=3 < 4!), 3->4(1+8=9). dist=[0, 3, 1, 9]
    # Step 3: pop 2 (d=3), relax 2->4(3+3=6 < 9!). dist=[0, 3, 1, 6]
    # Step 4: pop 4 (d=6), done!
    steps = [
        (0, [], [], {1: "0", 2: "INF", 3: "INF", 4: "INF"}, "起点 dist[1]=0 入小根堆，其余距离初始化为 INF（无穷大）。"),
        (1, [1], [(1, 2), (1, 3)], {1: "0", 2: "4", 3: "1", 4: "INF"}, "弹出堆顶最小值点 1 (d=0) 锁定！松弛出边：dist[2]=4，dist[3]=1 入堆！"),
        (3, [1, 3], [(3, 2), (3, 4)], {1: "0", 2: "3", 3: "1", 4: "9"}, "弹出堆顶最小点 3 (d=1) 锁定！绕道 1->3->2 只要 1+2=3 < 4，松弛成功更新 dist[2]=3！"),
        (2, [1, 3, 2], [(2, 4)], {1: "0", 2: "3", 3: "1", 4: "6"}, "弹出点 2 (d=3) 锁定！松弛 2->4：3+3=6 < 9，刷新 dist[4] = 6！"),
        (4, [1, 3, 2, 4], [], {1: "0", 2: "3", 3: "1", 4: "6"}, "弹出点 4 (d=6) 锁定！所有点最短路求出：[0, 3, 1, 6]，复杂度 O(M log N)！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        cur, done, relax_e, dist, sub = steps[sidx]
        f = GifFrame("算法动图", "堆优化 Dijkstra：小根堆弹最小点锁定 + 贪心松弛出边！", sub, "blue", "bottom")
        for u, v, w in edges:
            x1, y1 = pos[u]
            x2, y2 = pos[v]
            dx, dy = x2 - x1, y2 - y1
            d = math.hypot(dx, dy)
            ux, uy = dx / d, dy / d
            is_rel = (u, v) in relax_e
            f.arrow(x1 + ux * 26, y1 + uy * 26, x2 - ux * 26, y2 - uy * 26, color=C["amber"] if is_rel else C["border"], width=3.5 if is_rel else 2)
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            f.pill(mx - 14, my - 12, mx + 14, my + 12, str(w), size=12, fill=C["amber"] if is_rel else C["white"], outline=C["amber"] if is_rel else C["border"], text_color=C["white"] if is_rel else C["sub"], mono=True)
            if is_rel and t < 0.9:
                px, py = lerp(x1 + ux * 26, x2 - ux * 26, t), lerp(y1 + uy * 26, y2 - uy * 26, t)
                f.circle(px, py, 7, fill=C["blue"], outline=C["white"], width=1.5)

        for u, (cx, cy) in pos.items():
            is_cur = (u == cur)
            is_done = u in done
            f.node(cx, cy, 24, str(u), fill=C["amber"] if is_cur else (C["green"] if is_done else C["white"]), outline=C["amber_dk"] if is_cur else (C["green_dk"] if is_done else C["blue"]), text_color=C["white"] if (is_cur or is_done) else C["ink"], size=18)

        # Right panel: dist[] table
        f.rrect((540, 102, 916, 326), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.pill(604, 114, 852, 144, "最短距离表 dist[1..4]", size=13.5, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
        for u in range(1, 5):
            ry = 158 + (u - 1) * 40
            is_done = u in done
            f.rrect((562, ry, 894, ry + 32), radius=8, fill=C["green_bg"] if is_done else C["stage"], outline=C["green"] if is_done else C["border_soft"], width=1.8 if is_done else 1)
            f.text_left(580, ry, f"点 {u}", size=13.5, fill=C["ink"], bold=True, vcenter_h=32)
            f.text_center(716, ry + 16, f"dist[{u}] = {dist[u]}", size=14, fill=C["green_dk"] if is_done else C["blue"], bold=True, mono=True)
            if is_done:
                f.pill(814, ry + 4, 884, ry + 28, "已锁定", size=11, fill=C["green"], outline=None, text_color=C["white"])

        b1 = f"当前弹出最小点 u={cur}  |  dist = [{dist[1]}, {dist[2]}, {dist[3]}, {dist[4]}]" if cur else "初始化: dist[1]=0, 其余为 INF，仅适用非负边权图！"
        b2 = "if (dist[u] + w < dist[v]) { dist[v] = dist[u] + w; pq.push({dist[v], v}); }"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5 if s in (1, 2, 3) else 3, frame_ms=70, hold_ms=1150)
    return frames, durs


# 39. p3_08_mst: Kruskal 按权加边避环最小生成树
@register_gif("p3_08_mst")
def anim_p3_08() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    pos = {1: (480, 126), 2: (680, 126), 3: (440, 274), 4: (600, 224), 5: (760, 274)}
    # Sorted edges: (u, v, w)
    all_edges = [(1, 3, 1), (2, 4, 2), (1, 4, 3), (3, 4, 4), (4, 5, 5), (2, 5, 7)]
    # Pick: (1,3,1), (2,4,2), (1,4,3), SKIP (3,4,4 cycle!), Pick (4,5,5) -> 4 edges, total=11!
    steps = [
        (0, [(1, 3)], [], 1, "扫描最轻边 (1,3) 权=1：1 与 3 不连通 -> 入选 MST！并查集合并！"),
        (1, [(1, 3), (2, 4)], [], 3, "扫描边 (2,4) 权=2：2 与 4 不连通 -> 入选 MST！总权 = 3。"),
        (2, [(1, 3), (2, 4), (1, 4)], [], 6, "扫描边 (1,4) 权=3：连接两大连通块 -> 入选 MST！总权 = 6。"),
        (3, [(1, 3), (2, 4), (1, 4)], [(3, 4)], 6, "扫描边 (3,4) 权=4：find(3) == find(4)，会形成环 1-3-4 -> 果断跳过！"),
        (4, [(1, 3), (2, 4), (1, 4), (4, 5)], [(3, 4)], 11, "扫描边 (4,5) 权=5：入选！已凑齐 n-1 = 4 条边，最小生成树总权 = 11！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        cur_ei, picked, rejected, tot_w, sub = steps[sidx]
        f = GifFrame("算法动图", "Kruskal 最小生成树：按边权升序扫描，不成环就加边！", sub, "green", "bottom")
        # Left sorted edge list
        f.rrect((38, 100, 344, 328), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.text_center(191, 120, "所有边按权值从小到大排序", size=13, fill=C["ink"], bold=True)
        for i, (u, v, w) in enumerate(all_edges):
            ry = 138 + i * 30
            is_cur = (i == cur_ei)
            is_p = (u, v) in picked
            is_r = (u, v) in rejected
            bg = C["green_bg"] if is_p else (C["red_bg"] if is_r else C["stage"])
            bd = C["green"] if is_p else (C["red"] if is_r else C["border_soft"])
            f.rrect((52, ry, 330, ry + 25), radius=7, fill=bg, outline=bd, width=2.2 if is_cur else 1)
            f.text_left(64, ry, f"({u} - {v})  w = {w}", size=12.5, fill=C["ink"], bold=is_cur or is_p, mono=True, vcenter_h=25)
            tag = "入选" if is_p else ("成环跳过" if is_r else ("待看" if i > cur_ei else ""))
            if tag:
                f.pill(242, ry + 2, 322, ry + 23, tag, size=10.5, fill=C["green"] if is_p else (C["red"] if is_r else C["gray_bg"]), outline=None, text_color=C["white"] if (is_p or is_r) else C["muted"])

        # Right graph
        for i, (u, v, w) in enumerate(all_edges):
            x1, y1 = pos[u]
            x2, y2 = pos[v]
            is_p = (u, v) in picked
            is_r = (u, v) in rejected
            is_cur = (i == cur_ei)
            col = C["green"] if is_p else (C["red"] if is_r else C["border"])
            if is_r:
                f.dashed(x1, y1, x2, y2, color=C["red"], width=3.2)
            else:
                f.line(x1, y1, x2, y2, fill=col, width=4.2 if is_p else 2)
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            f.pill(mx - 14, my - 11, mx + 14, my + 11, str(w), size=12, fill=col if (is_p or is_r) else C["white"], outline=col, text_color=C["white"] if (is_p or is_r) else C["sub"], mono=True)
        for u, (cx, cy) in pos.items():
            f.node(cx, cy, 22, str(u), fill=C["blue_bg"], outline=C["blue"], text_color=C["blue"], size=17)

        b1 = f"已选边数: {len(picked)} / 4  |  MST 当前总边权 = {tot_w}"
        b2 = "if (find(u) != find(v)) { merge(u, v); ans += w; cnt++; }  // 复杂度 O(M log M)"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=4, frame_ms=70, hold_ms=1150)
    return frames, durs


# 40. p3_09_tree_lca_diff: 树上倍增 LCA 同步上跳
@register_gif("p3_09_tree_lca_diff")
def anim_p3_09() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Tree of depth 4: 1 -> (2, 3); 2 -> (4, 5); 4 -> 6; 6 -> 8; 5 -> 7. Find LCA(8, 7) -> 2!
    pos = {1: (440, 108), 2: (280, 160), 3: (600, 160), 4: (180, 214), 5: (380, 214), 6: (180, 268), 7: (380, 268), 8: (180, 320)}
    edges = [(1, 2), (1, 3), (2, 4), (2, 5), (4, 6), (6, 8), (5, 7)]
    steps = [
        (8, 7, None, "目标：求树上节点 u=8 (深度 4) 与 v=7 (深度 3) 的最近公共祖先 LCA！", "dep[8]=4, dep[7]=3 -> 深度不同，先把更深的 u 拉齐到同一层！", "fa[u][k] 存 u 向上跳 2^k 步到达的祖先（倍增跳表）"),
        (6, 7, [(8, 6)], "第 1 步（跳到同深）：u=8 向上跳 2^0=1 步到 6，现在 dep[6] == dep[7] == 3！", "u = fa[8][0] = 6  |  此时 u=6, v=7 在同一深度 3", "若 dep 差 5，只需跳 2^2 + 2^0 两步，最多 O(log N) 步拉齐！"),
        (4, 5, [(6, 4), (7, 5)], "第 2 步（同步倍增上跳）：试跳 k=0：fa[6][0]=4 != fa[7][0]=5，一起跳！停在 LCA 正下方！", "fa[u][k] != fa[v][k] 时同步跳: (6,7) -> (4,5)!", "核心技巧: 只在“跳上去仍未相遇”时才跳，确保停在 LCA 的两个直属儿子上！"),
        (2, 2, [(4, 2), (5, 2)], "第 3 步（再跳一步即命中！）：fa[4][0] == fa[5][0] == 2 -> 命中最近公共祖先 LCA = 2！", "命中! LCA(8, 7) = fa[4][0] = 2  |  单次查询仅 O(log N)", "顺手可得树上两点距离: dist(u,v) = dep[u] + dep[v] - 2 * dep[lca]！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        u_cur, v_cur, jumps, sub, b1, b2 = steps[sidx]
        f = GifFrame("算法动图", "树上倍增 LCA：先拉齐深度，再 2^k 同步上跳直达公共祖先！", sub, "indigo", "bottom")
        # Depth guide lines on far left
        for lv, dy in enumerate([108, 160, 214, 268, 320]):
            f.text_left(44, dy - 8, f"dep={lv}", size=11.5, fill=C["faint"], mono=True)
            f.dashed(92, dy, 650, dy, color=C["border_soft"], width=1)
        for a, b in edges:
            f.line(pos[a][0], pos[a][1], pos[b][0], pos[b][1], fill=C["border"], width=2.4)
        if jumps:
            for a, b in jumps:
                x1, y1 = pos[a]
                x2, y2 = pos[b]
                f.curved_arrow(x1 - 20, y1, (x1 + x2) / 2 - 44, (y1 + y2) / 2, x2 - 20, y2, color=C["amber"], width=3)
        for nd, (cx, cy) in pos.items():
            is_lca = (sidx == 3 and nd == 2)
            is_u = (nd == u_cur and not is_lca)
            is_v = (nd == v_cur and not is_lca)
            bg = C["green"] if is_lca else (C["blue"] if is_u else (C["purple"] if is_v else C["white"]))
            bd = C["green_dk"] if is_lca else (C["blue"] if is_u else (C["purple"] if is_v else C["border"]))
            tc = C["white"] if (is_lca or is_u or is_v) else C["ink"]
            f.node(cx, cy, 20, str(nd), fill=bg, outline=bd, text_color=tc, size=16)
        # Right legend card
        f.rrect((672, 112, 916, 316), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.pill(716, 126, 872, 156, "倍增三步口诀", size=13.5, fill=C["indigo_bg"], outline=C["indigo_bd"], text_color=C["indigo"])
        rules = [("1. 深的先跳", "跳到同一深度", sidx == 1), ("2. 同步上跳", "祖先不同才跳", sidx == 2), ("3. 输出父亲", "fa[u][0] 即 LCA", sidx == 3)]
        for i, (k, v, act) in enumerate(rules):
            yy = 172 + i * 44
            f.rrect((688, yy, 900, yy + 36), radius=8, fill=C["green_bg"] if act else C["stage"], outline=C["green"] if act else C["border_soft"], width=2 if act else 1)
            f.text_left(698, yy, f"{k}: {v}", size=12, fill=C["green_dk"] if act else C["sub"], bold=act, vcenter_h=36)

        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5, frame_ms=75, hold_ms=1200)
    return frames, durs


# 41. p3_10_tarjan_scc_bcc: Tarjan DFS 栈与 dfn/low 缩点
@register_gif("p3_10_tarjan_scc_bcc")
def anim_p3_10() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Directed graph with cycle 1->2->3->1 and tail 2->4
    pos = {1: (136, 178), 2: (316, 128), 3: (316, 286), 4: (500, 128)}
    edges = [(1, 2), (2, 3), (3, 1), (2, 4)]
    steps = [
        ({1: (1, 1), 2: (2, 2)}, [1, 2], [], None, "DFS 沿 1 -> 2 推进：依次打上时间戳 (dfn, low) 并压入栈 [1, 2]。"),
        ({1: (1, 1), 2: (2, 2), 4: (3, 3)}, [1, 2], [[4]], None, "访问叶子点 4 (dfn=3, low=3)：无出边，dfn==low 弹栈自成一个 SCC {4}！"),
        ({1: (1, 1), 2: (2, 2), 3: (4, 1), 4: (3, 3)}, [1, 2, 3], [[4]], (3, 1), "走到点 3 发现返祖边 3 -> 1（1 仍在栈中）！更新 low[3] = min(4, dfn[1]) = 1！"),
        ({1: (1, 1), 2: (2, 1), 3: (4, 1), 4: (3, 3)}, [], [[4], [1, 2, 3]], (3, 1), "回溯传播 low=1 回到点 1：dfn[1]==low[1]==1！从栈弹出 {3, 2, 1} 缩成一个超级点！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        meta, stack, sccs, back_e, sub = steps[sidx]
        f = GifFrame("算法动图", "Tarjan 强连通分量：DFS 栈 + (dfn, low) 精准揪出有向环缩点！", sub, "purple", "bottom")
        # Draw SCC hull highlight when formed
        if len(sccs) >= 2:
            f.rrect((82, 96, 376, 330), radius=24, fill=C["green_bg"], outline=C["green"], width=2.5)
            f.pill(110, 294, 260, 322, "缩成 SCC #2 {1,2,3}", size=11.5, fill=C["green"], outline=None, text_color=C["white"])
        for u, v in edges:
            x1, y1 = pos[u]
            x2, y2 = pos[v]
            dx, dy = x2 - x1, y2 - y1
            d = math.hypot(dx, dy)
            ux, uy = dx / d, dy / d
            is_back = (back_e == (u, v))
            f.arrow(x1 + ux * 26, y1 + uy * 26, x2 - ux * 26, y2 - uy * 26, color=C["amber"] if is_back else C["blue"], width=3.6 if is_back else 2.2)
            if is_back:
                f.pill(144, 240, 264, 266, "返祖边 low=1!", size=11.5, fill=C["amber"], outline=None, text_color=C["white"])

        for u, (cx, cy) in pos.items():
            in_scc = any(u in grp for grp in sccs)
            in_st = u in stack
            bg = C["green"] if in_scc else (C["blue_bg"] if in_st else C["white"])
            bd = C["green_dk"] if in_scc else (C["blue"] if in_st else C["border"])
            tc = C["white"] if in_scc else C["ink"]
            f.node(cx, cy, 24, str(u), fill=bg, outline=bd, text_color=tc, size=18)
            if u in meta:
                dn, lw = meta[u]
                f.pill(cx - 42, cy + 28, cx + 42, cy + 50, f"d:{dn} l:{lw}", size=11, fill=C["amber"] if lw < dn else C["dark"], outline=None, text_color=C["white"], mono=True)

        # Right panel: Tarjan Stack
        f.rrect((614, 102, 916, 326), radius=14, fill=C["white"], outline=C["purple_bd"], width=1.8)
        f.text_center(765, 122, "Tarjan 当前 DFS 栈", size=13.5, fill=C["purple"], bold=True)
        for k, v in enumerate(stack):
            by = 276 - k * 42
            f.rrect((672, by, 858, by + 34), radius=8, fill=C["purple_bg"], outline=C["purple"], width=2)
            f.text_center(765, by + 17, f"节点 {v}  (in_stack=1)", size=13, fill=C["purple"], bold=True)
        if not stack and sidx == 3:
            f.pill(654, 198, 876, 236, "栈清空! 已缩出 2 个 SCC", size=13.5, fill=C["green"], outline=None, text_color=C["white"])

        b1 = f"已发现 SCC 缩点: {sccs if sccs else '搜索中...'}  |  当前栈: {stack}"
        b2 = "if (dfn[u] == low[u]) { /* 弹栈直到 u，构成一个强连通分量 SCC */ }  // O(V + E)"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5, frame_ms=75, hold_ms=1250)
    return frames, durs


# 42. p3_11_interval_dp: 区间 DP 按长度枚举切点合并 (石子合并)
@register_gif("p3_11_interval_dp")
def anim_p3_11() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Stones [3, 4, 6, 5], prefix [0, 3, 7, 13, 18]
    # len=1: dp[i][i]=0
    # len=2: [1,2]=7, [2,3]=10, [3,4]=11
    # len=3: [1,3]=min(0+10,7+0)+13=20; [2,4]=min(0+11,10+0)+15=25
    # len=4: [1,4]=min([1,1]+[2,4]=25, [1,2]+[3,4]=18, [1,3]+[4,4]=20)+18 = 36!
    stones = [3, 4, 6, 5]
    steps = [
        (1, None, {(1, 1): 0, (2, 2): 0, (3, 3): 0, (4, 4): 0}, "阶段 len=1：单堆石子不用合并，主对角线 dp[i][i] = 0！", "必须按【区间长度 len 从小到大】填表，保证算大区间时左右小区间都算好了！"),
        (2, (1, 2, 1), {(1, 1): 0, (2, 2): 0, (3, 3): 0, (4, 4): 0, (1, 2): 7, (2, 3): 10, (3, 4): 11}, "阶段 len=2：相邻两堆直接合！[1,2]=7，[2,3]=10，[3,4]=11（填满第 2 条斜线）。", "dp[l][r] = min(dp[l][k] + dp[k+1][r]) + sum(l..r)"),
        (3, (1, 3, 2), {(1, 1): 0, (2, 2): 0, (3, 3): 0, (4, 4): 0, (1, 2): 7, (2, 3): 10, (3, 4): 11, (1, 3): 20, (2, 4): 25}, "阶段 len=3：切点 k=2 把 [1,3] 分为 [1,2](7) + [3,3](0) 再加石子和 13 -> dp[1][3]=20！", "枚举断点 k=1(0+10=10) vs k=2(7+0=7)，选更小的 7 + 13 = 20！"),
        (4, (1, 4, 2), {(1, 1): 0, (2, 2): 0, (3, 3): 0, (4, 4): 0, (1, 2): 7, (2, 3): 10, (3, 4): 11, (1, 3): 20, (2, 4): 25, (1, 4): 36}, "阶段 len=4：最优切点 k=2 -> [1,2](7) + [3,4](11) + 总和 18 = 36！右上角即最终答案！", "最终答案 dp[1][4] = 36! 区间 DP 三层循环: len -> l -> k，复杂度 O(N^3)"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        cur_len, split_info, tbl, sub, b2 = steps[sidx]
        f = GifFrame("算法动图", "区间 DP（石子合并）：按区间长度 len 沿对角线填表 + 枚举切点 k！", sub, "amber", "bottom")
        # Left: Stone piles visual & split bracket
        f.text_center(220, 112, "石子数组 [3, 4, 6, 5] 与切点 k", size=13.5, fill=C["ink"], bold=True)
        for i, w in enumerate(stones):
            bx = 56 + i * 86
            in_l = split_info and split_info[0] <= i + 1 <= split_info[2]
            in_r = split_info and split_info[2] < i + 1 <= split_info[1]
            bg = C["blue_bg"] if in_l else (C["green_bg"] if in_r else C["white"])
            bd = C["blue"] if in_l else (C["green"] if in_r else C["border"])
            f.rrect((bx, 146, bx + 70, 214), radius=12, fill=bg, outline=bd, width=2.8 if (in_l or in_r) else 1.5)
            f.text_center(bx + 35, 180, str(w), size=24, fill=C["ink"], bold=True, mono=True)
            f.text_center(bx + 35, 228, f"堆 {i+1}", size=11.5, fill=C["muted"])
        if split_info:
            l, r, k = split_info
            kx = 56 + k * 86 - 8
            f.dashed(kx, 134, kx, 240, color=C["red"], width=3)
            f.pill(kx - 44, 248, kx + 44, 276, f"切点 k={k}", size=12, fill=C["red"], outline=None, text_color=C["white"])
            f.pill(72, 290, 368, 322, f"[{l}..{k}] + [{k+1}..{r}] + sum({l}..{r})", size=13, fill=C["amber_bg"], outline=C["amber_bd"], text_color=C["amber_dk"], mono=True)

        # Right: 4x4 Upper-triangular DP table
        f.text_center(688, 108, "dp[l][r] 上三角矩阵 (按斜线 len=1..4 填充)", size=13, fill=C["ink"], bold=True)
        gx0, gy0, cw, ch = 534, 138, 86, 46
        for c in range(1, 5):
            f.text_center(gx0 + (c - 1) * cw + cw / 2, 128, f"r={c}", size=11, fill=C["muted"], mono=True)
        for r in range(1, 5):
            f.text_center(gx0 - 24, gy0 + (r - 1) * ch + ch / 2, f"l={r}", size=11, fill=C["muted"], mono=True)
            for c in range(1, 5):
                x0, y0 = gx0 + (c - 1) * cw, gy0 + (r - 1) * ch
                if c < r:
                    f.rrect((x0 + 3, y0 + 3, x0 + cw - 3, y0 + ch - 3), radius=6, fill=C["gray_bg"], outline=C["border_soft"], width=1)
                    continue
                val = tbl.get((r, c))
                is_diag = (c - r + 1 == cur_len)
                bg = C["amber"] if (is_diag and val is not None) else (C["green_bg"] if val is not None else C["white"])
                bd = C["amber_dk"] if (is_diag and val is not None) else (C["green"] if val is not None else C["border"])
                tc = C["white"] if (is_diag and val is not None) else (C["green_dk"] if val is not None else C["faint"])
                f.rrect((x0 + 3, y0 + 3, x0 + cw - 3, y0 + ch - 3), radius=8, fill=bg, outline=bd, width=2.5 if is_diag else 1.5)
                f.text_center(x0 + cw / 2, y0 + ch / 2, str(val) if val is not None else "-", size=17, fill=tc, bold=True, mono=True)

        b1 = f"当前枚举区间长度 len = {cur_len}  |  {'已完成全表! 答案 dp[1][4]=36' if cur_len == 4 else '从短区间向长区间推进'}"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=4, frame_ms=75, hold_ms=1250)
    return frames, durs


# 43. p3_12_tree_reroot_dp: 树形 DP 自底向上汇总
@register_gif("p3_12_tree_reroot_dp")
def anim_p3_12() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Tree: 1(w=5) -> 2(w=4), 3(w=6); 2 -> 4(w=7), 5(w=3); 3 -> 6(w=8)
    # Max independent set (pick/no-pick):
    # Leaf 4:(0,7), 5:(0,3), 6:(0,8)
    # Node 2: dp[2][0]=7+3=10, dp[2][1]=4+0+0=4
    # Node 3: dp[3][0]=8, dp[3][1]=6+0=6
    # Root 1: dp[1][0]=max(10,4)+max(8,6)=18, dp[1][1]=5+10+8=23! -> Answer = 23!
    pos = {1: (300, 122), 2: (166, 206), 3: (434, 206), 4: (96, 294), 5: (236, 294), 6: (434, 294)}
    w = {1: 5, 2: 4, 3: 6, 4: 7, 5: 3, 6: 8}
    edges = [(1, 2), (1, 3), (2, 4), (2, 5), (3, 6)]
    steps = [
        ({4: (0, 7), 5: (0, 3), 6: (0, 8)}, [4, 5, 6], [], "第 1 层（叶子初始化）：DFS 潜到底部叶子 4, 5, 6：不选=0，选自己=点权 w[u]！"),
        ({4: (0, 7), 5: (0, 3), 6: (0, 8), 2: (10, 4)}, [2], [(4, 2), (5, 2)], "自底向上汇总节点 2：不选 2 可随便选孩子 max=7+3=10；选 2 只能不选孩子=4+0=4！"),
        ({4: (0, 7), 5: (0, 3), 6: (0, 8), 2: (10, 4), 3: (8, 6)}, [3], [(6, 3)], "自底向上汇总节点 3：不选 3 得 max(0,8)=8；选 3 只能不选 6 得 6+0=6！"),
        ({4: (0, 7), 5: (0, 3), 6: (0, 8), 2: (10, 4), 3: (8, 6), 1: (18, 23)}, [1], [(2, 1), (3, 1)], "汇总根节点 1：不选 1 得 10+8=18；选 1 必须不选 2,3 得 5+10+8=23！最优答案 = 23！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        dp_map, active, up_edges, sub = steps[sidx]
        f = GifFrame("算法动图", "树形 DP（树上最大独立集）：DFS 后序自底向上汇总子树！", sub, "green", "bottom")
        for u, v in edges:
            f.line(pos[u][0], pos[u][1], pos[v][0], pos[v][1], fill=C["border"], width=2.4)
        for child, par in up_edges:
            x1, y1 = pos[child]
            x2, y2 = pos[par]
            ex, ey = lerp(x1, x2, t), lerp(y1, y2, t)
            f.arrow(x1, y1 - 22, ex, ey + 22, color=C["green"], width=3.5)
        for u, (cx, cy) in pos.items():
            is_act = u in active
            done = u in dp_map
            f.node(cx, cy, 22, f"{u}({w[u]})", fill=C["amber"] if is_act else (C["green_bg"] if done else C["white"]), outline=C["amber_dk"] if is_act else (C["green"] if done else C["border"]), text_color=C["white"] if is_act else C["ink"], size=13)
            if done:
                d0, d1 = dp_map[u]
                f.pill(cx - 48, cy + 25, cx + 48, cy + 46, f"0:{d0} | 1:{d1}", size=10.5, fill=C["dark"] if is_act else C["blue_bg"], outline=None, text_color=C["sky"] if is_act else C["blue"], mono=True)

        # Right panel: Tree DP equations
        f.rrect((546, 102, 916, 326), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.pill(612, 114, 850, 144, "树形 DP 状态转移方程", size=13.5, fill=C["green_bg"], outline=C["green_bd"], text_color=C["green_dk"])
        f.text_left(568, 162, "dp[u][0] = 不选 u 的子树最大权", size=13, fill=C["blue"], bold=True)
        f.text_left(568, 188, "  += max(dp[v][0], dp[v][1])", size=13, fill=C["ink"], bold=True, mono=True)
        f.text_left(568, 226, "dp[u][1] = 选 u 的子树最大权", size=13, fill=C["amber_dk"], bold=True)
        f.text_left(568, 252, "  += dp[v][0]  (父子不可同选)", size=13, fill=C["ink"], bold=True)
        if sidx == 3:
            f.pill(580, 286, 882, 316, "最终答案: max(18, 23) = 23 !", size=14, fill=C["green"], outline=None, text_color=C["white"])

        b1 = "树形 DP 模板: 先递归 dfs(v) 算完所有儿子，回溯时汇总进 dp[u]！"
        b2 = "for (int v : adj[u]) { dfs(v); dp[u][0] += max(dp[v][0], dp[v][1]); dp[u][1] += dp[v][0]; }"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5, frame_ms=75, hold_ms=1200)
    return frames, durs


# 44. p3_13_bitmask_dp: 状压 DP 二进制位枚举转移
@register_gif("p3_13_bitmask_dp")
def anim_p3_13() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # 4 cities (0, 1, 2, 3), bitmask 0001 -> 0101 -> 0111 -> 1111
    cpos = {0: (116, 152), 1: (286, 134), 2: (146, 282), 3: (306, 282)}
    steps = [
        (0b0001, 0, -1, 0, "起点在城市 0：把访问集合 {0} 压成一个整数 mask = (0001)2 = 1！"),
        (0b0101, 2, 0, 4, "检查城市 2 未去过 (!(mask>>2 & 1))：从 0 走到 2，新状态 mask | (1<<2) = (0101)2 = 5！"),
        (0b0111, 1, 2, 9, "从城市 2 走向未访问城市 1：点亮第 1 位，mask | (1<<1) = (0111)2 = 7！"),
        (0b1111, 3, 1, 14, "最后走向城市 3：mask 变成全 1 (1111)2 = 15 = (1<<4)-1，全城访问完成！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        mask, cur_u, prev_u, cost, sub = steps[sidx]
        f = GifFrame("算法动图", "状压 DP：把“去过哪些点”压成一个二进制数 mask 做数组下标！", sub, "purple", "bottom")
        # Left: 4-city graph
        all_e = [(0, 1), (0, 2), (2, 1), (1, 3), (2, 3)]
        for a, b in all_e:
            f.line(cpos[a][0], cpos[a][1], cpos[b][0], cpos[b][1], fill=C["border"], width=2)
        if prev_u >= 0:
            x1, y1 = cpos[prev_u]
            x2, y2 = cpos[cur_u]
            f.arrow(x1, y1, lerp(x1, x2, t), lerp(y1, y2, t), color=C["purple"], width=3.5)
        for u, (cx, cy) in cpos.items():
            vis = (mask >> u) & 1
            is_cur = (u == cur_u)
            f.node(cx, cy, 24, f"C{u}", fill=C["amber"] if is_cur else (C["green"] if vis else C["white"]), outline=C["amber_dk"] if is_cur else (C["green_dk"] if vis else C["border"]), text_color=C["white"] if (is_cur or vis) else C["ink"], size=16)

        # Right: Binary bitmask lamps [bit3, bit2, bit1, bit0]
        f.rrect((406, 102, 916, 326), radius=14, fill=C["white"], outline=C["purple_bd"], width=1.8)
        f.text_center(661, 126, f"二进制状态灯带 mask = {mask}  (0b{mask:04b})", size=15, fill=C["purple"], bold=True)
        for b in range(3, -1, -1):
            bx = 446 + (3 - b) * 112
            on = (mask >> b) & 1
            just_lit = (b == cur_u and sidx > 0)
            f.rrect((bx, 152, bx + 92, 224), radius=12, fill=C["amber"] if just_lit else (C["green"] if on else C["gray_bg"]), outline=C["amber_dk"] if just_lit else (C["green_dk"] if on else C["border"]), width=3 if just_lit else 1.8)
            f.text_center(bx + 46, 188, str(on), size=30, fill=C["white"] if on else C["faint"], bold=True, mono=True)
            f.text_center(bx + 46, 240, f"城市 C{b}", size=12, fill=C["ink"] if on else C["muted"], bold=True)
        f.pill(446, 266, 876, 306, f"当前状态 dp[0b{mask:04b}][C{cur_u}] = {cost}  (适用 N <= 20)", size=14, fill=C["purple_bg"], outline=C["purple_bd"], text_color=C["purple"], mono=False)

        b1 = f"状态转移: mask({mask}) -> mask | (1 << v)  |  当前总代价 = {cost}"
        b2 = "if (!(mask >> v & 1)) dp[mask | (1 << v)][v] = min(..., dp[mask][u] + w[u][v]);"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=5 if s > 0 else 3, frame_ms=75, hold_ms=1200)
    return frames, durs


# 45. p4_01_segtree_advanced: 扫描线矩形面积并 + 线段树覆盖计数
@register_gif("p4_01_segtree_advanced")
def anim_p4_01() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Two overlapping rectangles: R1=[1,4]x[1,4], R2=[3,6]x[2,5]
    # Sweep events: x=1 (+1 on [1,4], len=3), x=3 (+1 on [2,5], len=4, area+=2*3=6),
    # x=4 (-1 on [1,4], len=3, area+=1*4=10), x=6 (-1 on [2,5], len=0, area+=2*3=16!)
    steps = [
        (1.0, 3, 0, [1, 1, 1, 0], "扫描线来到 x=1（矩形1入边）：y 区间 [1,4] 覆盖次数 +1，当前覆盖长 len = 3。"),
        (3.0, 4, 6, [1, 2, 2, 1], "扫到 x=3（矩形2入边）：累加条带面积 dx*len = 2*3 = 6！同时 [2,5] 计数 +1 -> len 变 4！"),
        (4.0, 3, 10, [0, 1, 1, 1], "扫到 x=4（矩形1出边）：累加面积 1*4 = 4 (总=10)！[1,4] 计数 -1，重叠区仍被 R2 盖着 -> len=3！"),
        (6.0, 0, 16, [0, 0, 0, 0], "扫到 x=6（矩形2出边）：累加面积 2*3 = 6 -> 面积并总计 = 16！复杂度 O(N log N)！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        x_ev, cov_len, area, seg_cnts, sub = steps[sidx]
        prev_x = steps[sidx - 1][0] if sidx > 0 else x_ev
        cur_x = lerp(prev_x, x_ev, t)
        f = GifFrame("算法动图", "扫描线 + 线段树求矩形面积并：面积 = 每次扫过 dx * 被覆盖总长 len", sub, "indigo", "bottom")
        # Coordinate system on left (x=0..7, y=0..6)
        ox, oy = 76, 306
        sx, sy = 64.0, 36.0
        f.arrow(ox, oy, ox + 468, oy, color=C["ink"], width=2)
        f.arrow(ox, oy, ox, 98, color=C["ink"], width=2)
        for xv in range(1, 7):
            f.text_center(ox + xv * sx, oy + 16, f"x={xv}", size=11, fill=C["muted"], mono=True)
        # Draw swept filled strips cleanly
        if sidx >= 1:
            f.rect((ox + 1 * sx, oy - 4 * sy, ox + min(3.0, cur_x) * sx, oy - 1 * sy), fill="#DBEAFE")
        if sidx >= 2:
            f.rect((ox + 3 * sx, oy - 5 * sy, ox + min(4.0, cur_x) * sx, oy - 1 * sy), fill="#A7F3D0")
        if sidx >= 3:
            f.rect((ox + 4 * sx, oy - 5 * sy, ox + cur_x * sx, oy - 2 * sy), fill="#DDD6FE")
        # Rectangles outlines
        f.rect((ox + 1 * sx, oy - 4 * sy, ox + 4 * sx, oy - 1 * sy), fill=None, outline=C["blue"], width=2.5)
        f.rect((ox + 3 * sx, oy - 5 * sy, ox + 6 * sx, oy - 2 * sy), fill=None, outline=C["purple"], width=2.5)
        # Moving red sweep line
        slx = ox + cur_x * sx
        f.line(slx, 102, slx, oy + 4, fill=C["red"], width=3.5)
        f.pill(slx - 30, 92, slx + 30, 114, f"x={cur_x:.1f}", size=11, fill=C["red"], outline=None, text_color=C["white"], mono=True)

        # Right panel: Y-axis Segment Tree coverage counts
        f.rrect((576, 100, 916, 328), radius=14, fill=C["white"], outline=C["border"], width=1.8)
        f.text_center(746, 120, "线段树维护 y 轴各段覆盖次数 cnt", size=13, fill=C["ink"], bold=True)
        yranges = ["y in [4,5]", "y in [3,4]", "y in [2,3]", "y in [1,2]"]
        for i, yr in enumerate(yranges):
            cnt = seg_cnts[3 - i]
            ry = 140 + i * 36
            f.rrect((594, ry, 898, ry + 28), radius=7, fill=C["green_bg"] if cnt > 0 else C["stage"], outline=C["green"] if cnt > 0 else C["border_soft"], width=1.8 if cnt > 0 else 1)
            f.text_left(608, ry, yr, size=12.5, fill=C["ink"], bold=True, mono=True, vcenter_h=28)
            f.pill(782, ry + 3, 888, ry + 25, f"cnt = {cnt}", size=11.5, fill=C["green"] if cnt > 0 else C["gray_bg"], outline=None, text_color=C["white"] if cnt > 0 else C["muted"], mono=True)
        f.pill(604, 290, 888, 320, f"有效覆盖长 len = {cov_len}  |  面积并 = {area}", size=13, fill=C["indigo"], outline=None, text_color=C["white"])

        b1 = f"扫描事件 x={int(x_ev)}  |  当前覆盖长度 len = {cov_len}  |  累计总面积 = {area}"
        b2 = "ans += (e[i].x - e[i-1].x) * tr[1].len;  // 线段树无需 pushdown，仅凭 cnt>0 维护 len！"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s > 0 else 3, frame_ms=70, hold_ms=1200)
    return frames, durs


# 46. p4_07_string_kmp_ac: KMP next 数组失配精准回跳
@register_gif("p4_07_string_kmp_ac")
def anim_p4_07() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    text = "ABABABCAB"
    pat = "ABABC"
    # next for "ABABC": [0, 0, 1, 2, 0]
    # Shift=0: align at 0, matches 0..3 ("ABAB"), mismatch at text[4]='A' vs pat[4]='C'!
    # Jump! j = next[3] = 2 -> pat shifts right by 2 (align at 2), keeping text[2..3]=="AB" == pat[0..1]!
    # Match text[4..6]=="ABC" -> FULL MATCH at index 2!
    steps = [
        (0, 4, False, True, "位置对齐 0：前 4 位 \"ABAB\" 全匹配，第 5 位失配（文本 'A' != 模式 'C'）！"),
        (2, 2, True, False, "KMP 核心回跳！文本指针 i=4 绝不后退！查 next[3]=2，模式串平滑右滑直接对齐前缀 \"AB\"！"),
        (2, 4, False, False, "从 j=2 继续向右比对：'A'=='A'，'B'=='B'，'C'=='C'，一路绿灯匹配！"),
        (2, 5, False, False, "完全命中！在下标 2 找到 \"ABABC\"！i 从不回退，总时间严格线性 O(N + M)！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        shift, j_pos, is_jump, is_mis, sub = steps[sidx]
        cur_shift = lerp(0.0, 2.0, t) if is_jump else float(shift)
        f = GifFrame("算法动图", "KMP 字符串匹配：失配时 i 不回退，模式串按 next[j] 精准右滑！", sub, "red" if is_mis else "green", "bottom")
        cw = 84
        sx0 = 104
        # Text row
        f.text_left(34, 134, "文本 T", size=13, fill=C["muted"], bold=True)
        for i, ch in enumerate(text):
            x0 = sx0 + i * cw
            is_i = (i == 4 and sidx <= 1) or (sidx == 2 and i == 5) or (sidx == 3 and 2 <= i <= 6)
            bg = C["red_bg"] if (is_mis and i == 4) else (C["green_bg"] if (sidx == 3 and 2 <= i <= 6) else (C["blue_bg"] if (sidx == 1 and i in (2, 3)) else C["white"]))
            bd = C["red"] if (is_mis and i == 4) else (C["green"] if (sidx == 3 and 2 <= i <= 6) else (C["blue"] if (sidx == 1 and i in (2, 3)) else C["border"]))
            f.rrect((x0, 114, x0 + 70, 170), radius=10, fill=bg, outline=bd, width=2.8 if is_i else 1.5)
            f.text_center(x0 + 35, 142, ch, size=24, fill=C["ink"], bold=True, mono=True)
            f.text_center(x0 + 35, 102, str(i), size=11, fill=C["muted"], mono=True)

        # Pattern row (sliding!)
        f.text_left(34, 224, "模式 P", size=13, fill=C["blue"], bold=True)
        for k, ch in enumerate(pat):
            x0 = sx0 + (cur_shift + k) * cw
            mis = (is_mis and k == 4)
            ok = (sidx == 0 and k < 4) or (sidx == 1 and k < 2) or (sidx == 2 and k < 4) or (sidx == 3)
            bg = C["red"] if mis else (C["green"] if (sidx == 3) else (C["green_bg"] if ok else C["white"]))
            bd = C["red_dk"] if mis else (C["green"] if ok else C["border"])
            tc = C["white"] if (mis or sidx == 3) else (C["green_dk"] if ok else C["ink"])
            f.rrect((x0, 204, x0 + 70, 260), radius=10, fill=bg, outline=bd, width=2.8 if (mis or ok) else 1.5)
            f.text_center(x0 + 35, 232, ch, size=24, fill=tc, bold=True, mono=True)
            f.text_center(x0 + 35, 274, f"nxt={ [0,0,1,2,0][k] }", size=11, fill=C["purple"], bold=True, mono=True)

        if is_mis:
            f.pill(sx0 + 4 * cw - 20, 294, sx0 + 4 * cw + 110, 324, "失配! 查 next[3]=2", size=12, fill=C["red"], outline=None, text_color=C["white"])
        elif is_jump:
            f.pill(sx0 + 2 * cw - 20, 294, sx0 + 4 * cw + 120, 324, "已匹配 \"AB\" 直接复用，省去重复比较!", size=12, fill=C["blue"], outline=None, text_color=C["white"])
        elif sidx == 3:
            f.pill(sx0 + 2 * cw + 40, 294, sx0 + 6 * cw + 30, 326, "完全命中位置 2 !", size=14, fill=C["green"], outline=None, text_color=C["white"])

        b1 = "while (j > 0 && s[i] != p[j]) j = nxt[j - 1];  // j 沿着最长相等前后缀回跳"
        b2 = "文本指针 i 永不回退，j 最多回跳 N 次 -> 总复杂度严格线性 O(N + M)！"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=7 if s == 1 else 4, frame_ms=75, hold_ms=1250)
    return frames, durs


# 47. p5_01_bst_persistent: 主席树历史版本共享节点
@register_gif("p5_01_bst_persistent")
def anim_p5_01() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    # Version 0 tree (left-center) & Version 1 new path nodes (right) sharing untouched subtrees!
    v0 = {
        "r0": (250, 122, "R0 [1,4]"),
        "l0": (146, 206, "[1,2]"), "m0": (354, 206, "[3,4]"),
        "a0": (92, 292, "[1]"), "b0": (200, 292, "[2]"), "c0": (300, 292, "[3]"), "d0": (408, 292, "[4]"),
    }
    v1 = {
        "r1": (650, 122, "R1 [1,4]"),
        "m1": (740, 206, "[3,4]'"),
        "c1": (680, 292, "[3] +1"),
    }
    steps = [
        (0, "版本 0（历史根 R0）：一棵完整的 7 节点值域线段树，记录历史前缀状态！"),
        (1, "现在修改位置 3 (+1) 生成版本 1：不复制整棵树！只新建根节点 R1，左儿子直接复用旧 [1,2]！"),
        (2, "继续向下新建 [3,4]'：右儿子不动，直接拉蓝色指针共享旧 [4]！只需新建左儿子 [3]！"),
        (3, "版本 1 完成！两棵树共存且互不干扰，每次修改仅新增 O(log N) = 3 个橙色节点！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        _, sub = steps[sidx]
        f = GifFrame("算法动图", "主席树（可持久化线段树）：每次修改只建一条新链，其余子树全共享！", sub, "amber", "bottom")
        # Draw V0 edges & nodes
        for u, v in [("r0", "l0"), ("r0", "m0"), ("l0", "a0"), ("l0", "b0"), ("m0", "c0"), ("m0", "d0")]:
            f.line(v0[u][0], v0[u][1] + 16, v0[v][0], v0[v][1] - 16, fill=C["blue_bd"], width=2.2)
        for k, (nx, ny, lbl) in v0.items():
            shared = (sidx >= 1 and k == "l0") or (sidx >= 2 and k == "d0")
            f.rrect((nx - 42, ny - 17, nx + 42, ny + 17), radius=9, fill=C["blue_bg"] if shared else C["white"], outline=C["blue"] if shared else C["border"], width=2.6 if shared else 1.5)
            f.text_center(nx, ny, lbl, size=12, fill=C["blue"] if shared else C["ink"], bold=True, mono=True)
        # Draw V1 incremental new path + blue sharing pointers
        if sidx >= 1:
            # Shared pointer r1 -> l0
            x1, y1 = v1["r1"][0] - 42, v1["r1"][1] + 8
            x2, y2 = v0["l0"][0] + 42, v0["l0"][1] - 8
            f.arrow(x1, y1, lerp(x1, x2, t if sidx == 1 else 1.0), lerp(y1, y2, t if sidx == 1 else 1.0), color=C["blue"], width=3, dashed=True)
            f.pill(386, 134, 526, 160, "共享旧左子树 [1,2]", size=11, fill=C["blue"], outline=None, text_color=C["white"])
            nx, ny, lbl = v1["r1"]
            f.rrect((nx - 46, ny - 18, nx + 46, ny + 18), radius=9, fill=C["amber"], outline=C["amber_dk"], width=2.5)
            f.text_center(nx, ny, lbl, size=12.5, fill=C["white"], bold=True, mono=True)
        if sidx >= 2:
            f.arrow(v1["r1"][0] + 22, v1["r1"][1] + 18, v1["m1"][0] - 10, v1["m1"][1] - 18, color=C["amber"], width=3)
            # Shared pointer m1 -> d0
            x1, y1 = v1["m1"][0] - 42, v1["m1"][1] + 10
            x2, y2 = v0["d0"][0] + 42, v0["d0"][1] - 10
            f.arrow(x1, y1, lerp(x1, x2, t if sidx == 2 else 1.0), lerp(y1, y2, t if sidx == 2 else 1.0), color=C["blue"], width=3, dashed=True)
            nx, ny, lbl = v1["m1"]
            f.rrect((nx - 44, ny - 18, nx + 44, ny + 18), radius=9, fill=C["amber"], outline=C["amber_dk"], width=2.5)
            f.text_center(nx, ny, lbl, size=12.5, fill=C["white"], bold=True, mono=True)
        if sidx >= 3:
            f.arrow(v1["m1"][0] - 10, v1["m1"][1] + 18, v1["c1"][0] + 10, v1["c1"][1] - 18, color=C["amber"], width=3)
            nx, ny, lbl = v1["c1"]
            f.rrect((nx - 44, ny - 18, nx + 44, ny + 18), radius=9, fill=C["green"], outline=C["green_dk"], width=2.5)
            f.text_center(nx, ny, lbl, size=12.5, fill=C["white"], bold=True, mono=True)
            f.pill(748, 276, 916, 308, "仅增 3 个新点!", size=12.5, fill=C["green"], outline=None, text_color=C["white"])

        b1 = "核心原理: 版本 i 对应前缀 [1..i]，区间 [l, r] 第 k 小 = 树 R[r] 减去 树 R[l-1]！"
        b2 = "int rt = ++tot; tr[rt] = tr[pre];  // 拷贝旧指针，仅顺着修改路径开 O(log N) 个新点！"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s in (1, 2) else 4, frame_ms=75, hold_ms=1250)
    return frames, durs


# 48. p5_03_network_flow: Dinic 分层图增广流
@register_gif("p5_03_network_flow")
def anim_p5_03() -> Tuple[List[Image.Image], List[int]]:
    frames: List[Image.Image] = []
    durs: List[int] = []
    pos = {"S": (106, 212), "A": (340, 134), "B": (340, 290), "C": (600, 134), "D": (600, 290), "T": (834, 212)}
    levels = {"S": 0, "A": 1, "B": 1, "C": 2, "D": 2, "T": 3}
    # Edges: (u, v, cap)
    base_e = [("S", "A", 6), ("S", "B", 5), ("A", "C", 4), ("A", "D", 3), ("B", "D", 4), ("C", "T", 5), ("D", "T", 5)]
    # Step 0: BFS level graph
    # Step 1: Augment S->A->C->T by 4 (total=4)
    # Step 2: Augment S->A->D->T by 2 (total=6)
    # Step 3: Augment S->B->D->T by 3 (total=9! D->T saturated 5/5!) -> Max Flow = 9!
    steps = [
        ({}, [], False, 0, "第 1 步（BFS 分层）：从源点 S 出发按残量边标出层次 L=0,1,2,3，DFS 只允许走向 L+1 层！"),
        ({("S", "A"): 4, ("A", "C"): 4, ("C", "T"): 4}, [("S", "A"), ("A", "C"), ("C", "T")], True, 4, "第 2 步（多路增广 1）：沿 S->A->C->T 推送瓶颈流量 +4，同时给反向残量边加 +4（允许后悔）！"),
        ({("S", "A"): 6, ("A", "C"): 4, ("C", "T"): 4, ("A", "D"): 2, ("D", "T"): 2}, [("S", "A"), ("A", "D"), ("D", "T")], True, 6, "第 3 步（多路增广 2）：同一张分层图继续推 S->A->D->T 流量 +2（S->A 满载 6/6！总流=6）。"),
        ({("S", "A"): 6, ("A", "C"): 4, ("C", "T"): 4, ("A", "D"): 2, ("D", "T"): 5, ("S", "B"): 3, ("B", "D"): 3}, [("S", "B"), ("B", "D"), ("D", "T")], False, 9, "第 4 步（多路增广 3）：沿 S->B->D->T 再推 +3（D->T 满载 5/5！），无法再达 T -> 最大流 = 9！"),
    ]

    def draw_scene(sidx: int, t: float) -> Image.Image:
        flows, aug_path, show_rev, tot_flow, sub = steps[sidx]
        f = GifFrame("算法动图", "Dinic 最大流：BFS 建分层图 + DFS 当前弧多路增广 + 反向后悔边", sub, "blue", "bottom")
        # Layer bands
        for lv, lx in [(0, 106), (1, 340), (2, 600), (3, 834)]:
            f.pill(lx - 34, 92, lx + 34, 114, f"L = {lv}", size=11, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"], mono=True)
        for u, v, cap in base_e:
            x1, y1 = pos[u]
            x2, y2 = pos[v]
            dx, dy = x2 - x1, y2 - y1
            d = math.hypot(dx, dy)
            ux, uy = dx / d, dy / d
            fl = flows.get((u, v), 0)
            in_aug = (u, v) in aug_path
            full = (fl == cap)
            col = C["amber"] if in_aug else (C["green"] if full else (C["blue"] if fl > 0 else C["border"]))
            f.arrow(x1 + ux * 26, y1 + uy * 26, x2 - ux * 26, y2 - uy * 26, color=col, width=3.8 if in_aug else (2.8 if fl > 0 else 2))
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            f.pill(mx - 22, my - 11, mx + 22, my + 11, f"{fl}/{cap}", size=11.5, fill=col if (in_aug or full) else C["white"], outline=col, text_color=C["white"] if (in_aug or full) else C["ink"], mono=True)
            if in_aug and t < 0.9:
                px, py = lerp(x1 + ux * 26, x2 - ux * 26, t), lerp(y1 + uy * 26, y2 - uy * 26, t)
                f.circle(px, py, 7, fill=C["red"], outline=C["white"], width=1.5)
        if show_rev:
            # Show clean dashed reverse residual edge above/below without colliding with A->D
            f.curved_arrow(574, 150, 488, 174, 368, 148, color=C["purple"], width=2.2)
            f.pill(424, 154, 560, 176, "反向残量边 (可退流)", size=10.5, fill=C["purple_bg"], outline=C["purple_bd"], text_color=C["purple"])

        for nm, (cx, cy) in pos.items():
            is_st = nm in ("S", "T")
            f.node(cx, cy, 24, nm, fill=C["green"] if nm == "T" else (C["blue"] if nm == "S" else C["white"]), outline=C["green_dk"] if nm == "T" else C["blue"], text_color=C["white"] if is_st else C["ink"], size=18)

        b1 = f"当前最大流 MaxFlow = {tot_flow}  |  {'增广完成! 最大流 = 最小割 = 9' if sidx == 3 else '边标注: 当前流量 / 边容量'}"
        b2 = "Dinic 提速关键: 当前弧优化 cur[u] + 反向边编号 e^1 同步加减流！"
        f.bottom_bar(b1, b2, sidx, len(steps))
        return f.render()

    for s in range(len(steps)):
        add_tween_sequence(frames, durs, lambda t, s=s: draw_scene(s, t), steps=6 if s > 0 else 3, frame_ms=70, hold_ms=1200)
    return frames, durs


# ===========================================================================
# PART 5A: 25 BESPOKE 1280x720 CONCEPT INFOGRAPHICS (*_concept.jpg)
# Harmonizes with Nano Banana pure-white clean modern OI textbook style
# ===========================================================================

CONCEPT_BUILDERS: Dict[str, Callable[[], StaticCanvas]] = {}


def register_concept(node_code: str):
    def dec(fn):
        CONCEPT_BUILDERS[node_code] = fn
        return fn
    return dec


def _draw_pipeline_boxes(cv: StaticCanvas, items: List[Tuple[str, str, str, str, str]], y0: float = 190, h: float = 340):
    """Draw 3-5 clean illustrated textbook cards connected by crisp arrows."""
    n = len(items)
    gap = 46 if n <= 4 else 28
    margin = 70 if n <= 4 else 48
    cw = (1280 - 2 * margin - (n - 1) * gap) / n
    for i, (badge, big, sub1, sub2, th) in enumerate(items):
        x0 = margin + i * (cw + gap)
        cx = x0 + cw / 2
        bg, bd, fg = THEMES[th]
        cv.rrect((x0, y0, x0 + cw, y0 + h), radius=22, fill=bg, outline=bd, width=2.5)
        cv.pill(x0 + 22, y0 + 24, x0 + cw - 22, y0 + 62, badge, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.rrect((x0 + 20, y0 + 90, x0 + cw - 20, y0 + 208), radius=16, fill=C["white"], outline=bd, width=1.8)
        cv.text_center(cx, y0 + 149, big, size=30 if len(big) <= 8 else 22, fill=C["ink"], bold=True, mono=is_pure_ascii(big), max_w=cw - 56)
        cv.text_center(cx, y0 + 248, sub1, size=18, fill=C["ink"], bold=True, max_w=cw - 30)
        cv.text_center(cx, y0 + 288, sub2, size=15, fill=C["muted"], bold=False, max_w=cw - 30)
        if i < n - 1:
            cv.arrow(x0 + cw + 6, y0 + h / 2, x0 + cw + gap - 6, y0 + h / 2, color=C["blue"], width=4, head_len=14, head_w=10)


@register_concept("p0_01_computer_env")
def concept_p0_01() -> StaticCanvas:
    cv = new_concept_canvas(
        "C++ 程序诞生记：从代码到屏幕输出",
        "写代码、编译翻译、运行结果，认识你的第一套 OI 装备",
        "核心口诀：先写 main.cpp -> 点编译检查语法 -> 运行看黑框输出 -> 最后 return 0; 礼貌退场",
    )
    _draw_pipeline_boxes(cv, [
        ("1. 编写源码", "main.cpp", "C++ 英文代码", "人看得懂的指令", "blue"),
        ("2. 编译器", "g++ 编译", "翻译成 0/1 机器码", "红字报错先修分号", "purple"),
        ("3. 运行程序", "main.exe", "CPU 逐行执行", "速度每秒上亿次", "amber"),
        ("4. 看到结果", "Hello, OI!", "黑框打印输出", "return 0 正常结束", "green"),
    ])
    return cv


@register_concept("p0_06_single_loop")
def concept_p0_06() -> StaticCanvas:
    cv = new_concept_canvas(
        "for 循环四步齿轮：让电脑替你重复干活",
        "初始化只做一次，后面不断【查条件 -> 干活 -> 步进】转圈",
        "避坑铁律：写完循环立刻检查“会不会死循环”以及“有没有少跑或多跑 1 圈”",
    )
    # Top C++ formula banner
    cv.rrect((160, 146, 1120, 224), radius=18, fill=C["dark"], outline=None, width=0)
    cv.text_center(640, 185, "for ( int i = 1 ;   i <= 5 ;   i++ )   {  sum += i;  }", size=26, fill=C["sky"], bold=True, mono=True)
    # 4 connected cycle cards symmetrically centered inside x=80..1200
    cards = [
        (195, 310, "1. 起点初始化", "int i = 1", "只执行 1 次", "blue"),
        (492, 310, "2. 检查条件", "i <= 5 ?", "成立进循环 / 否则退出", "amber"),
        (788, 310, "3. 执行循环体", "sum += i;", "把当前 i 放进总和", "green"),
        (1085, 310, "4. 计数器步进", "i++", "i 加 1 后回去再查条件", "purple"),
    ]
    for cx, cy, t1, code, desc, th in cards:
        bg, bd, fg = THEMES[th]
        cv.rrect((cx - 115, cy - 66, cx + 115, cy + 124), radius=18, fill=bg, outline=bd, width=2.5)
        cv.pill(cx - 90, cy - 48, cx + 90, cy - 14, t1, size=15, fill=fg, outline=None, text_color=C["white"])
        cv.rrect((cx - 92, cy + 6, cx + 92, cy + 62), radius=12, fill=C["white"], outline=bd, width=1.6)
        cv.text_center(cx, cy + 34, code, size=20, fill=C["ink"], bold=True, mono=True)
        cv.text_center(cx, cy + 94, desc, size=14, fill=C["sub"], bold=True, max_w=210)
    cv.arrow(314, 340, 373, 340, color=C["blue"], width=4)
    cv.arrow(611, 340, 669, 340, color=C["amber"], width=4)
    cv.arrow(907, 340, 966, 340, color=C["green"], width=4)
    # Loop back arrow from step 4 -> step 2
    cv.line(1085, 438, 1085, 520, fill=C["purple"], width=4)
    cv.line(1085, 520, 492, 520, fill=C["purple"], width=4)
    cv.arrow(492, 520, 492, 438, color=C["purple"], width=4)
    cv.pill(664, 502, 914, 538, "回到第 2 步继续检查条件!", size=15, fill=C["purple"], outline=None, text_color=C["white"])
    # Exit branch from step 2
    cv.arrow(492, 438, 286, 560, color=C["red"], width=3.5)
    cv.pill(144, 548, 396, 588, "条件不成立 (i=6) -> 退出循环!", size=14, fill=C["red_bg"], outline=C["red"], text_color=C["red"])
    return cv


@register_concept("p0_09_nested_control")
def concept_p0_09() -> StaticCanvas:
    cv = new_concept_canvas(
        "双重循环的秘密：外层时钟走 1 格，内层秒针跑 1 整圈",
        "就像画格子或背九九乘法表：外层 i 决定第几行，内层 j 决定这一行画几列",
        "总执行次数 = 外层次数 * 内层次数；画图形时先找规律：第 i 行有几个空格、几个星号？",
    )
    # Left: 4x4 visual grid of stars
    cv.rrect((90, 152, 600, 596), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.pill(195, 170, 495, 206, "直角三角形图案 (i=1..4, j=1..i)", size=16, fill=C["blue"], outline=None, text_color=C["white"])
    for r in range(4):
        ry = 240 + r * 80
        cv.pill(116, ry + 12, 198, ry + 52, f"i = {r+1}", size=16, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"], mono=True)
        for c in range(4):
            rx = 224 + c * 84
            lit = c <= r
            cv.rrect((rx, ry, rx + 70, ry + 64), radius=12, fill=C["amber_bg"] if lit else C["white"], outline=C["amber"] if lit else C["border_soft"], width=2.5 if lit else 1.5)
            cv.text_center(rx + 35, ry + 32, "*" if lit else "-", size=32 if lit else 18, fill=C["amber_dk"] if lit else C["faint"], bold=True, mono=True)
    # Right: 3 Golden Tips cards
    tips = [
        ("外层变量 i 管行号", "每走完一轮内层循环，末尾必须 cout << '\\n'; 换行！", "blue"),
        ("内层变量 j 管列号", "千万别把内层变量也叫 i，否则两层循环互相打架！", "purple"),
        ("乘积决定总次数", "100 行 * 100 列 = 10,000 次，轻松在 1 秒内跑完！", "green"),
    ]
    for idx, (h1, desc, th) in enumerate(tips):
        yy = 166 + idx * 144
        bg, bd, fg = THEMES[th]
        cv.rrect((650, yy, 1190, yy + 120), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(674, yy + 18, 886, yy + 52, h1, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.text_left(676, yy + 70, desc, size=17, fill=C["ink"], bold=True, max_w=492)
    return cv


@register_concept("p0_10_math_funcs")
def concept_p0_10() -> StaticCanvas:
    cv = new_concept_canvas(
        "数位拆解与常用数学工具箱 (<cmath>)",
        "把任意多位整数拆成一个个数字，外加竞赛最高频的 4 个数学函数",
        "记住万能口诀：% 10 摘个位，/ 10 砍尾巴，while (n > 0) 剥到 0 为止！",
    )
    # Top strip: 472 -> peel 2, 7, 4
    cv.rrect((80, 148, 1200, 368), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.pill(110, 166, 396, 202, "数位拆解三步曲 (以 n = 472 为例)", size=16, fill=C["amber"], outline=None, text_color=C["white"])
    steps = [("n = 472", "% 10 -> 2", "/ 10 -> 47"), ("n = 47", "% 10 -> 7", "/ 10 -> 4"), ("n = 4", "% 10 -> 4", "/ 10 -> 0"), ("n == 0", "停止循环!", "和=2+7+4=13")]
    for i, (top, m1, m2) in enumerate(steps):
        x0 = 112 + i * 276
        col = "green" if i == 3 else "blue"
        bg, bd, fg = THEMES[col]
        cv.rrect((x0, 224, x0 + 224, 344), radius=16, fill=bg, outline=bd, width=2)
        cv.text_center(x0 + 112, 254, top, size=22, fill=fg, bold=True, mono=True)
        cv.text_center(x0 + 112, 290, m1, size=16, fill=C["amber_dk"] if i < 3 else C["green_dk"], bold=True)
        cv.text_center(x0 + 112, 320, m2, size=15, fill=C["sub"], bold=True)
        if i < 3:
            cv.arrow(x0 + 230, 284, x0 + 270, 284, color=C["amber"], width=3.5)
    # Bottom strip: 4 cmath tools
    tools = [
        ("abs(x)", "求绝对值", "abs(-7) == 7", "blue"),
        ("sqrt(x)", "求平方根", "sqrt(25) == 5", "green"),
        ("max / min", "取大 / 取小", "max(3, 9) == 9", "purple"),
        ("ceil / floor", "向上/向下取整", "ceil(2.1) == 3", "cyan"),
    ]
    for i, (fn, nm, ex, th) in enumerate(tools):
        x0 = 80 + i * 288
        bg, bd, fg = THEMES[th]
        cv.rrect((x0, 404, x0 + 260, 594), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(x0 + 24, 424, x0 + 236, 462, fn, size=18, fill=fg, outline=None, text_color=C["white"], mono=True)
        cv.text_center(x0 + 130, 502, nm, size=20, fill=C["ink"], bold=True)
        cv.text_center(x0 + 130, 548, ex, size=17, fill=fg, bold=True, mono=True)
    return cv


@register_concept("p0_11_char_string_intro")
def concept_p0_11() -> StaticCanvas:
    cv = new_concept_canvas(
        "字符 char 与字符串 std::string：文字也能按编号排队！",
        "string 就像一列挂满字母的小火车，每节车厢都有从 0 开始的下标编号",
        "高频必备：s.size() 查长度 | s[i] 取第 i 个字符 | getline(cin, s) 读含空格的一整行",
    )
    # Visual train of "HELLO!"
    word = "HELLO!"
    cv.rrect((90, 154, 1190, 388), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.pill(122, 174, 444, 210, 'string s = "HELLO!";  (s.size() == 6)', size=16, fill=C["blue"], outline=None, text_color=C["white"], mono=True)
    for i, ch in enumerate(word):
        x0 = 136 + i * 170
        cv.rrect((x0, 234, x0 + 136, 332), radius=16, fill=C["white"], outline=C["blue"], width=2.5)
        cv.text_center(x0 + 68, 282, f"'{ch}'", size=34, fill=C["ink"], bold=True, mono=True)
        cv.pill(x0 + 26, 342, x0 + 110, 372, f"s[{i}]", size=14, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"], mono=True)
        if i < len(word) - 1:
            cv.line(x0 + 136, 282, x0 + 170, 282, fill=C["blue_bd"], width=4)
    # 3 Bottom feature cards
    feats = [
        ("单引号 vs 双引号", "'A' 是单个 char，\"A\" 是字符串 string！", "amber"),
        ("cin vs getline", "cin 遇空格就停；整行带空格必须用 getline(cin, s)！", "purple"),
        ("拼接与比较", "支持直接 s1 + s2 拼起来，也能用 == 判相等！", "green"),
    ]
    for i, (t1, d1, th) in enumerate(feats):
        x0 = 90 + i * 374
        bg, bd, fg = THEMES[th]
        cv.rrect((x0, 424, x0 + 350, 596), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(x0 + 24, 444, x0 + 244, 480, t1, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(x0 + 24, 502, 302, d1, size=17, fill=C["ink"], bold=True, line_gap=8)
    return cv


@register_concept("p0_12_p0_capstone")
def concept_p0_12() -> StaticCanvas:
    cv = new_concept_canvas(
        "Phase 0 语法启蒙全景地图 · 冲刺 GESP 1-2 级",
        "四大基石融会贯通：数据类型 + 顺序输入输出 + 分支选择 + 单双层循环",
        "考场防丢分四件套：1. 防 int 溢出用 long long  2. 整数除法防舍小数  3. 防死循环  4. 对齐样例格式",
    )
    _draw_pipeline_boxes(cv, [
        ("基石 1: 数据", "int / ll", "变量与 ASCII 编码", "范围超 2e9 用 long long", "blue"),
        ("基石 2: 流程", "if / else", "条件判断与逻辑运算", "判相等写 == 别写 =", "green"),
        ("基石 3: 重复", "for/while", "单层累加与双重图案", "数位拆解 %10 与 /10", "amber"),
        ("基石 4: 字符串", "string s", "下标遍历与模拟处理", "带空格输入用 getline", "purple"),
    ])
    return cv


@register_concept("p1_01_radix_twos_comp")
def concept_p1_01() -> StaticCanvas:
    cv = new_concept_canvas(
        "进制转换与计算机补码：电脑只认识 0 和 1！",
        "十进制转 R 进制用【短除倒读余数】，R 进制转十进制用【按位加权展开】",
        "补码核心：正数原反补相同；负数补码 = 反码 + 1，让减法直接变成加法！",
    )
    # Left box: Dec <-> Bin
    cv.rrect((70, 154, 620, 594), radius=22, fill=C["blue_bg"], outline=C["blue_bd"], width=2.5)
    cv.pill(110, 178, 410, 218, "十进制 <-> 二进制双向转换", size=18, fill=C["blue"], outline=None, text_color=C["white"])
    cv.rrect((104, 244, 586, 392), radius=16, fill=C["white"], outline=C["blue_bd"], width=1.8)
    cv.text_center(345, 282, "短除 2 倒读余数:  (13)10 -> (1101)2", size=20, fill=C["blue"], bold=True)
    cv.text_center(345, 336, "13/2=6余1 -> 6/2=3余0 -> 3/2=1余1 -> 1/2=0余1", size=16, fill=C["sub"], bold=True)
    cv.rrect((104, 418, 586, 562), radius=16, fill=C["white"], outline=C["green_bd"], width=1.8)
    cv.text_center(345, 456, "按权展开转十进制:  (1101)2 -> (13)10", size=20, fill=C["green_dk"], bold=True)
    cv.text_center(345, 510, "1*8 + 1*4 + 0*2 + 1*1 = 13", size=22, fill=C["ink"], bold=True, mono=True)
    # Right box: Two's Complement (8-bit example -5)
    cv.rrect((660, 154, 1210, 594), radius=22, fill=C["purple_bg"], outline=C["purple_bd"], width=2.5)
    cv.pill(700, 178, 1020, 218, "负数补码三步变形 (以 -5 为例)", size=18, fill=C["purple"], outline=None, text_color=C["white"])
    rows = [("原码 (符号位=1)", "1 0 0 0 0 1 0 1", "最高位 1 代表负号"),
            ("反码 (数值取反)", "1 1 1 1 1 0 1 0", "符号位不变，其余 0/1 互换"),
            ("补码 (反码 + 1)", "1 1 1 1 1 0 1 1", "电脑真实存储格式!")]
    for i, (lbl, bits, note) in enumerate(rows):
        ry = 246 + i * 112
        cv.rrect((694, ry, 1176, ry + 92), radius=14, fill=C["white"], outline=C["purple"] if i == 2 else C["purple_bd"], width=2.8 if i == 2 else 1.5)
        cv.text_left(716, ry + 14, lbl, size=15, fill=C["purple"], bold=True)
        cv.text_left(716, ry + 48, bits, size=22, fill=C["ink"], bold=True, mono=True)
        cv.text_left(966, ry + 50, note, size=13.5, fill=C["muted"], bold=True, max_w=200)
    return cv


@register_concept("p1_02_bitwise_ops")
def concept_p1_02() -> StaticCanvas:
    cv = new_concept_canvas(
        "位运算六大招：直接操作 0/1 开关的极速魔法",
        "与(&)、或(|)、异或(^)、取反(~)、左移(<<)、右移(>>)，运算快如闪电",
        "竞赛必背三连：判奇偶 (x & 1) | 2的k次方 (1LL << k) | 最低位1 lowbit = x & (-x)",
    )
    cards = [
        ("& 按位与", "1010 & 1100 = 1000", "两位全 1 才为 1", "判奇偶: x & 1", "blue"),
        ("| 按位或", "1010 | 1100 = 1110", "有 1 就变 1", "点亮第 k 位: x|(1<<k)", "green"),
        ("^ 按位异或", "1010 ^ 1100 = 0110", "不同为 1，相同为 0", "找落单数: x ^ x = 0", "purple"),
        ("<< / >> 移位", "5 << 1 = 10, 5 >> 1 = 2", "左移乘 2，右移除 2", "切记优先加括号!", "amber"),
    ]
    _draw_pipeline_boxes(cv, cards, y0=176, h=390)
    return cv


@register_concept("p1_03_array_string")
def concept_p1_03() -> StaticCanvas:
    cv = new_concept_canvas(
        "一维数组内存模型：紧挨着的一排带编号储物柜",
        "声明 int a[N] 会在内存中开辟连续空间，凭下标 0 .. N-1 一步直达",
        "防翻车三条铁律：1. 大数组开在 main() 外面防爆栈  2. 空间多开 +10 格  3. 下标绝不越界",
    )
    vals = [18, 25, 42, 7, 93, 11]
    cv.rrect((80, 156, 1200, 412), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.text_center(640, 188, "int a[6] = {18, 25, 42, 7, 93, 11};   (每格 4 字节连续排列)", size=20, fill=C["blue"], bold=True)
    for i, v in enumerate(vals):
        x0 = 122 + i * 174
        cv.rrect((x0, 224, x0 + 150, 336), radius=16, fill=C["blue_bg"] if i == 2 else C["white"], outline=C["blue"] if i == 2 else C["border"], width=3 if i == 2 else 2)
        cv.text_center(x0 + 75, 280, str(v), size=36, fill=C["blue"] if i == 2 else C["ink"], bold=True, mono=True)
        cv.pill(x0 + 30, 350, x0 + 120, 384, f"a[{i}]", size=16, fill=C["blue"] if i == 2 else C["gray_bg"], outline=None, text_color=C["white"] if i == 2 else C["sub"], mono=True)
    # Two comparison boxes below
    cv.rrect((80, 444, 620, 598), radius=18, fill=C["green_bg"], outline=C["green_bd"], width=2)
    cv.text_left(108, 464, "全局数组 (推荐写在 main 外面)", size=19, fill=C["green_dk"], bold=True)
    cv.text_left(108, 504, "- 自动全部清零初始化为 0", size=16, fill=C["ink"], bold=True)
    cv.text_left(108, 538, "- 可开到百万级 (如 int a[1000005]) 不爆栈！", size=16, fill=C["ink"], bold=True)
    cv.rrect((660, 444, 1200, 598), radius=18, fill=C["red_bg"], outline=C["red_bd"], width=2)
    cv.text_left(688, 464, "局部数组 (写在 main 里面要小心)", size=19, fill=C["red"], bold=True)
    cv.text_left(688, 504, "- 默认装着随机垃圾值，必须手动清零！", size=16, fill=C["ink"], bold=True)
    cv.text_left(688, 538, "- 栈空间很小，开 100 万极易直接 RE 崩溃！", size=16, fill=C["ink"], bold=True)
    return cv


@register_concept("p1_04_enum_optimize")
def concept_p1_04() -> StaticCanvas:
    cv = new_concept_canvas(
        "枚举优化三板斧：暴力不丢人，懂得剪枝才叫高手！",
        "先确定枚举对象与范围，再通过【缩小上下界 / 公式消元 / 提前 break】成百倍提速",
        "1 秒内安全计算量约 10^8 次：看到 N=1000 就要把 O(N^3) 优化成 O(N^2)！",
    )
    _draw_pipeline_boxes(cv, [
        ("招式 1: 缩范围", "i*i <= n", "枚举因子只扫到 sqrt(n)", "10^12 瞬间降到 10^6", "blue"),
        ("招式 2: 消一维", "z = S-x-y", "最后一个数靠公式算出来", "三层循环变两层!", "green"),
        ("招式 3: 提前剪枝", "if(...) break", "明显无解立刻退出循环", "砍掉 90% 无效尝试", "amber"),
    ], y0=176, h=390)
    return cv


@register_concept("p1_05_simulation")
def concept_p1_05() -> StaticCanvas:
    cv = new_concept_canvas(
        "精细模拟建模：把题目规则翻译成清晰的状态机",
        "模拟题不考高深定理，考的是【数据结构选得对 + 边界条件零遗漏】",
        "黄金秘诀：画一张状态流转草图，用方向数组 dx/dy 代替重复 if，拆成小步逐个验证！",
    )
    # Left: 4-direction compass visual
    cv.rrect((80, 156, 560, 594), radius=22, fill=C["cyan_bg"], outline=C["cyan_bd"], width=2.5)
    cv.pill(165, 178, 475, 218, "方向数组指南针 (dx / dy)", size=18, fill=C["cyan"], outline=None, text_color=C["white"])
    cx, cy = 320, 396
    cv.node(cx, cy, 42, "(x,y)", fill=C["white"], outline=C["cyan"], text_color=C["cyan"], size=18)
    # Up, Down, Left, Right arrows + pills
    cv.arrow(cx, cy - 44, cx, cy - 112, color=C["blue"], width=4)
    cv.pill(cx - 72, cy - 150, cx + 72, cy - 116, "上 (-1, 0)", size=15, fill=C["blue"], outline=None, text_color=C["white"])
    cv.arrow(cx, cy + 44, cx, cy + 112, color=C["green"], width=4)
    cv.pill(cx - 72, cy + 118, cx + 72, cy + 152, "下 (+1, 0)", size=15, fill=C["green"], outline=None, text_color=C["white"])
    cv.arrow(cx - 44, cy, cx - 116, cy, color=C["purple"], width=4)
    cv.pill(cx - 216, cy - 18, cx - 120, cy + 18, "左 (0,-1)", size=14, fill=C["purple"], outline=None, text_color=C["white"])
    cv.arrow(cx + 44, cy, cx + 116, cy, color=C["amber"], width=4)
    cv.pill(cx + 120, cy - 18, cx + 216, cy + 18, "右 (0,+1)", size=14, fill=C["amber"], outline=None, text_color=C["white"])
    # Right: 3 Simulation steps
    steps = [
        ("第一步: 抽离状态变量", "明确每时刻要维护什么：坐标(x,y)、朝向d、当前时间t、分数score。", "blue"),
        ("第二步: 统一周期与边界", "转向用 d = (d + 1) % 4 取模防越界；先判出界再访问数组！", "amber"),
        ("第三步: 造极小样例手算", "亲手跑完 3 步样例，核对“0-based 还是 1-based”、“边界包不包含”。", "green"),
    ]
    for i, (h1, desc, th) in enumerate(steps):
        yy = 166 + i * 144
        bg, bd, fg = THEMES[th]
        cv.rrect((610, yy, 1200, yy + 124), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(634, yy + 18, 916, yy + 52, h1, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(636, yy + 66, 540, desc, size=16, fill=C["ink"], bold=True, line_gap=6)
    return cv


@register_concept("p1_06_2d_array")
def concept_p1_06() -> StaticCanvas:
    cv = new_concept_canvas(
        "二维数组与矩阵变换：棋盘、地图与表格的万能容器",
        "a[i][j] 代表第 i 行、第 j 列；掌握主副对角线与顺时针 90 度旋转公式",
        "矩阵顺时针转 90 度秒记：b[j][n - 1 - i] = a[i][j]（行变列，列倒序）！",
    )
    # Left 3x3 matrix
    cv.rrect((80, 160, 560, 588), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.text_center(320, 196, "矩阵坐标地图 a[i][j] (0-indexed)", size=19, fill=C["blue"], bold=True)
    for r in range(3):
        for c in range(3):
            x0, y0 = 136 + c * 126, 234 + r * 106
            is_main = (r == c)
            is_anti = (r + c == 2)
            bg = C["blue_bg"] if is_main else (C["purple_bg"] if is_anti else C["white"])
            bd = C["blue"] if is_main else (C["purple"] if is_anti else C["border"])
            cv.rrect((x0, y0, x0 + 112, y0 + 90), radius=14, fill=bg, outline=bd, width=2.5 if (is_main or is_anti) else 1.6)
            cv.text_center(x0 + 56, y0 + 45, f"({r},{c})", size=22, fill=bd if (is_main or is_anti) else C["ink"], bold=True, mono=True)
    # Right formula cards
    forms = [
        ("主对角线 (蓝格)", "i == j  (左上到右下)", "blue"),
        ("副对角线 (紫格)", "i + j == n - 1  (右上到左下)", "purple"),
        ("矩阵转置 (行列互换)", "b[j][i] = a[i][j]", "green"),
        ("顺时针旋转 90 度", "b[j][n - 1 - i] = a[i][j]", "amber"),
    ]
    for i, (k, v, th) in enumerate(forms):
        yy = 166 + i * 108
        bg, bd, fg = THEMES[th]
        cv.rrect((610, yy, 1200, yy + 90), radius=16, fill=bg, outline=bd, width=2.2)
        cv.pill(632, yy + 24, 846, yy + 64, k, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.text_left(868, yy, v, size=19, fill=C["ink"], bold=True, mono=is_pure_ascii(v), max_w=310, vcenter_h=90)
    return cv


@register_concept("p1_07_func_recursion")
def concept_p1_07() -> StaticCanvas:
    cv = new_concept_canvas(
        "函数封装与递归思维：把大问题拆成一模一样的小问题",
        "写递归只盯两件事：① 递归出口（何时停下） ② 递推关系（如何靠小问题算出大问题）",
        "防超时警告：裸写斐波那契递归会重复算无数遍，加上记忆化数组 memo[] 立马变 O(N)！",
    )
    # Left: Recursion Tree fib(4)
    cv.rrect((70, 152, 650, 594), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.pill(165, 172, 555, 210, "递归分解树：大任务层层交给小任务", size=17, fill=C["purple"], outline=None, text_color=C["white"])
    tpos = {"4": (360, 266), "3": (240, 376), "2a": (480, 376), "2b": (170, 494), "1a": (310, 494), "1b": (426, 494), "0": (540, 494)}
    for u, v in [("4", "3"), ("4", "2a"), ("3", "2b"), ("3", "1a"), ("2a", "1b"), ("2a", "0")]:
        cv.line(tpos[u][0], tpos[u][1], tpos[v][0], tpos[v][1], fill=C["purple_bd"], width=3)
    lbls = {"4": "f(4)", "3": "f(3)", "2a": "f(2)", "2b": "f(2)", "1a": "f(1)", "1b": "f(1)", "0": "f(0)"}
    for k, (x, y) in tpos.items():
        is_leaf = k in ("1a", "1b", "0", "2b")
        cv.node(x, y, 34, lbls[k], fill=C["green_bg"] if is_leaf else C["purple_bg"], outline=C["green"] if is_leaf else C["purple"], text_color=C["green_dk"] if is_leaf else C["purple"], size=17)
    cv.text_center(360, 562, "绿圈 = 递归出口直接返回，绝不无限往下挖！", size=16, fill=C["green_dk"], bold=True)
    # Right: Function anatomy + 2 recursion laws
    cv.rrect((690, 152, 1210, 356), radius=20, fill=C["blue_bg"], outline=C["blue_bd"], width=2.2)
    cv.pill(720, 174, 960, 210, "值传递 vs 引用传递", size=16, fill=C["blue"], outline=None, text_color=C["white"])
    cv.text_left(722, 232, "void f(int x)   -> 复印一份，改不动原变量", size=17, fill=C["ink"], bold=True)
    cv.text_left(722, 282, "void f(int &x)  -> 绑定真身，函数里改外面也变!", size=17, fill=C["green_dk"], bold=True)
    cv.rrect((690, 384, 1210, 594), radius=20, fill=C["amber_bg"], outline=C["amber_bd"], width=2.2)
    cv.pill(720, 406, 974, 442, "递归必写两大铁律", size=16, fill=C["amber"], outline=None, text_color=C["white"])
    cv.text_left(722, 464, "1. 边界出口: if (n <= 1) return 1; (放最前面!)", size=17, fill=C["ink"], bold=True)
    cv.text_left(722, 514, "2. 缩小规模: 每次递归必须严格向出口靠近!", size=17, fill=C["ink"], bold=True)
    return cv


@register_concept("p1_08_pointer_ref")
def concept_p1_08() -> StaticCanvas:
    cv = new_concept_canvas(
        "指针 *p 与引用 &r：看懂内存门牌号不再发懵！",
        "每个变量在内存里都有独一无二的地址门牌号：指针存门牌，引用贴外号",
        "一句分清：& 在变量前是【取地址】，在类型后是【声明引用】；* 在类型后是【指针】，在指针前是【顺箭找值】！",
    )
    cv.rrect((80, 158, 1200, 422), radius=22, fill=C["stage"], outline=C["border"], width=2)
    # Left box: pointer p
    cv.text_center(270, 198, "门牌: 0x2008", size=16, fill=C["muted"], bold=True, mono=True)
    cv.rrect((140, 224, 400, 372), radius=18, fill=C["purple_bg"], outline=C["purple"], width=3)
    cv.pill(200, 206, 340, 240, "int *p", size=17, fill=C["purple"], outline=None, text_color=C["white"], mono=True)
    cv.text_center(270, 304, "0x1004", size=34, fill=C["purple"], bold=True, mono=True)
    cv.text_center(270, 348, "存的是 x 的地址", size=15, fill=C["sub"], bold=True)
    # Big arrow p -> x
    cv.arrow(410, 298, 650, 298, color=C["purple"], width=5, head_len=18, head_w=12)
    cv.pill(444, 244, 616, 280, "*p 顺着箭头改值", size=15, fill=C["amber"], outline=None, text_color=C["white"])
    # Right box: variable x + alias &r
    cv.text_center(850, 198, "门牌: 0x1004", size=16, fill=C["blue"], bold=True, mono=True)
    cv.rrect((666, 224, 1034, 372), radius=18, fill=C["blue_bg"], outline=C["blue"], width=3)
    cv.pill(720, 206, 840, 240, "int x", size=17, fill=C["blue"], outline=None, text_color=C["white"], mono=True)
    cv.pill(860, 206, 1006, 240, "别名 int &r", size=16, fill=C["green"], outline=None, text_color=C["white"])
    cv.text_center(850, 304, "99", size=48, fill=C["ink"], bold=True, mono=True)
    cv.text_center(850, 352, "改 x、改 *p、改 r，动的全是这一格！", size=15, fill=C["green_dk"], bold=True)
    # Bottom comparison
    cv.rrect((80, 452, 620, 596), radius=18, fill=C["purple_bg"], outline=C["purple_bd"], width=2)
    cv.text_left(108, 474, "指针 (Pointer): int *p = &x;", size=19, fill=C["purple"], bold=True)
    cv.text_left(108, 518, "可以为空 nullptr，也能中途改指向别的变量。", size=16, fill=C["ink"], bold=True)
    cv.rrect((660, 452, 1200, 596), radius=18, fill=C["green_bg"], outline=C["green_bd"], width=2)
    cv.text_left(688, 474, "引用 (Reference): int &r = x;", size=19, fill=C["green_dk"], bold=True)
    cv.text_left(688, 518, "出生就必须绑定某变量，不能换绑，OI 传参超好用！", size=16, fill=C["ink"], bold=True)
    return cv


@register_concept("p1_09_bigint_basic_sort")
def concept_p1_09() -> StaticCanvas:
    cv = new_concept_canvas(
        "高精度大整数与三大基础排序全家桶",
        "数字超过 10^18 用数组倒序存每一位；小数据排序掌握冒泡、选择与插入",
        "高精度核心：低位放下标 0（方便进位）；排序实战：理解 O(N^2) 原理，考场直接用 O(N log N) 的 sort()！",
    )
    _draw_pipeline_boxes(cv, [
        ("高精度加法", "a[i]+b[i]+c", "倒序存入数组竖式相加", "逢 10 进位: c=s/10", "amber"),
        ("冒泡排序", "相邻逆序交换", "每趟把最大值浮到最右", "O(N^2) · 稳定排序", "blue"),
        ("选择排序", "挑最小放前面", "每次找未排区最小元素", "O(N^2) · 交换最少", "purple"),
        ("插入排序", "像整理扑克牌", "抓新牌插进前面有序区", "近乎有序时极快 O(N)", "green"),
    ], y0=176, h=390)
    return cv


@register_concept("p1_10_complexity_prefix_two_ptr")
def concept_p1_10() -> StaticCanvas:
    cv = new_concept_canvas(
        "告别超时 TLE：时间复杂度 + 前缀和 + 差分 + 双指针",
        "同样算 10 万次区间和，暴力循环要 10^10 步超时，前缀和只需 10 万步瞬间 AC！",
        "三大 O(N) 加速神器：区间查和用前缀和 | 区间加减用差分 | 单调区间维护用双指针！",
    )
    _draw_pipeline_boxes(cv, [
        ("前缀和 Prefix", "pre[r]-pre[l-1]", "预处理 O(N) 存前 i 项和", "每次区间求和 O(1)!", "blue"),
        ("差分 Diff", "d[l]+=v, d[r+1]-=v", "把整段加减缩成改 2 个点", "最后做前缀和还原!", "amber"),
        ("双指针 Two-Ptr", "while(sum>K) l++", "左右指针同向不回头扫描", "两层循环压成 O(N)!", "green"),
    ], y0=176, h=390)
    return cv


# Flagship Phase 2-5 Concept Infographics (9 nodes per #349)

@register_concept("p2_07_greedy_models")
def concept_p2_07() -> StaticCanvas:
    cv = new_concept_canvas(
        "贪心核心模型：只看眼前最好，怎样才能保证全局最优？",
        "贪心不是靠猜！必须满足【贪心选择性 + 最优子结构】，并用交换论证法证明",
        "考场高频四大贪心套路：区间按右端点排 | 排队打水短任务先做 | 反悔贪心配堆 | 哈夫曼合并最小两堆",
    )
    # Visual sorted intervals on left + 3 proof/model cards on right
    cv.rrect((70, 152, 690, 594), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.pill(160, 174, 600, 212, "经典区间调度：按结束时间 r 升序排", size=17, fill=C["green"], outline=None, text_color=C["white"])
    bars = [("活动 1 [1,3]", 110, 270, True), ("活动 2 [2,5]", 190, 410, False), ("活动 3 [4,6]", 320, 480, True), ("活动 4 [5,8]", 390, 610, False), ("活动 5 [7,9]", 510, 650, True)]
    for i, (nm, x0, x1, ok) in enumerate(bars):
        ry = 248 + i * 64
        cv.rrect((x0, ry, x1, ry + 42), radius=10, fill=C["green_bg"] if ok else C["gray_bg"], outline=C["green"] if ok else C["border"], width=2.5 if ok else 1.5)
        cv.text_center((x0 + x1) / 2, ry + 21, nm, size=14, fill=C["green_dk"] if ok else C["muted"], bold=True)
    # Right 3 cards
    items = [
        ("验证法宝: 邻项交换法", "假设把最优解相邻两项交换，看答案会不会变差 -> 直接推导出排序公式！", "blue"),
        ("警惕伪贪心陷阱", "0-1 背包按性价比贪心是错的！有后效性时立刻转 DP！", "red"),
        ("反悔贪心进阶", "先贪心选着，遇到更优选项用 priority_queue 把最差旧选项踢出去！", "purple"),
    ]
    for i, (h1, desc, th) in enumerate(items):
        yy = 160 + i * 148
        bg, bd, fg = THEMES[th]
        cv.rrect((726, yy, 1210, yy + 128), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(748, yy + 18, 998, yy + 52, h1, size=15.5, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(750, yy + 66, 440, desc, size=15.5, fill=C["ink"], bold=True, line_gap=6)
    return cv


@register_concept("p2_08_dfs_backtrack")
def concept_p2_08() -> StaticCanvas:
    cv = new_concept_canvas(
        "DFS 深度优先搜索与回溯剪枝模型",
        "不撞南墙不回头：一条分支走到底，撞墙或找到解就原路退回并【恢复现场】",
        "回溯万能模板：标记现场(vis=1) -> 递归深入 dfs(step+1) -> 撤回现场(vis=0)；剪枝能提速万倍！",
    )
    # Left: Search tree + backtrack arrow
    cv.rrect((70, 152, 680, 594), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.pill(210, 172, 540, 210, "DFS 决策搜索树与回溯", size=17, fill=C["purple"], outline=None, text_color=C["white"])
    pts = {"r": (375, 260), "a": (230, 366), "b": (520, 366), "a1": (150, 488), "a2": (310, 488), "b1": (450, 488), "b2": (590, 488)}
    for u, v in [("r", "a"), ("r", "b"), ("a", "a1"), ("a", "a2"), ("b", "b1"), ("b", "b2")]:
        cv.line(pts[u][0], pts[u][1], pts[v][0], pts[v][1], fill=C["purple_bd"], width=3)
    cv.curved_arrow(176, 466, 250, 434, 240, 398, color=C["amber"], width=4)
    cv.pill(242, 404, 386, 436, "回溯恢复现场!", size=13.5, fill=C["amber"], outline=None, text_color=C["white"])
    labels = {"r": "起点", "a": "选1", "b": "选2", "a1": "命中", "a2": "剪枝", "b1": "分支", "b2": "分支"}
    for k, (x, y) in pts.items():
        bg = C["green"] if k == "a1" else (C["red_bg"] if k == "a2" else C["purple_bg"])
        bd = C["green_dk"] if k == "a1" else (C["red"] if k == "a2" else C["purple"])
        tc = C["white"] if k == "a1" else (C["red"] if k == "a2" else C["purple"])
        cv.node(x, y, 32, labels[k], fill=bg, outline=bd, text_color=tc, size=15, mono=False)
    # Right: 3 Pruning strategies
    prunes = [
        ("最优性剪枝", "当前代价已经 >= 已知最优解 ans？立刻 return，后面不可能更好！", "blue"),
        ("可行性剪枝", "剩下全选最大也凑不够目标值？直接放弃当前分支！", "amber"),
        ("排除等效冗余", "组合数按升序枚举 (i = start..n)，避免把 {1,2} 和 {2,1} 算两遍！", "green"),
    ]
    for i, (h1, desc, th) in enumerate(prunes):
        yy = 160 + i * 148
        bg, bd, fg = THEMES[th]
        cv.rrect((720, yy, 1210, yy + 128), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(744, yy + 18, 932, yy + 52, h1, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(746, yy + 66, 444, desc, size=15.5, fill=C["ink"], bold=True, line_gap=6)
    return cv


@register_concept("p2_09_bfs_shortest")
def concept_p2_09() -> StaticCanvas:
    cv = new_concept_canvas(
        "BFS 广度优先搜索：水波逐层扩散 = 边权全 1 最短路！",
        "借助先进先出队列 queue，按距离 0 -> 1 -> 2 -> 3 逐圈外扩；0-1 边权用双端队列 deque",
        "关键细节：一定要在【入队瞬间】立刻标记 vis[nx][ny]=1，切勿等出队才标，否则同一格会重复入队爆内存！",
    )
    # Left: Concentric ripple rings
    cv.rrect((70, 152, 640, 594), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cx, cy = 355, 384
    for r, col, lbl in [(196, "#DBEAFE", "dist=3"), (144, "#93C5FD", "dist=2"), (92, "#3B82F6", "dist=1")]:
        cv.circle(cx, cy, r, fill=col, outline=C["blue"], width=2)
        cv.text_center(cx, cy - r + 22, lbl, size=15, fill=C["ink"] if r > 120 else C["white"], bold=True, mono=True)
    cv.node(cx, cy, 40, "S (0)", fill=C["blue_dk"], outline=C["white"], text_color=C["white"], size=17)
    cv.node(cx + 150, cy + 78, 28, "T!", fill=C["amber"], outline=C["white"], text_color=C["white"], size=18)
    # Right: BFS vs DFS vs 0-1 BFS comparison
    rows = [
        ("普通 BFS (queue)", "边权全为 1：首次到达终点即全局最短路，复杂度 O(V+E)。", "cyan"),
        ("0-1 BFS (deque)", "边权只有 0 和 1：走 0 权边放队头 push_front，走 1 权放队尾 push_back！", "blue"),
        ("多源 BFS 技巧", "多个起点同时入队 (dist=0)，一次 BFS 求出所有点到最近起点的距离！", "green"),
    ]
    for i, (h1, desc, th) in enumerate(rows):
        yy = 160 + i * 148
        bg, bd, fg = THEMES[th]
        cv.rrect((680, yy, 1210, yy + 128), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(704, yy + 18, 954, yy + 52, h1, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(706, yy + 66, 484, desc, size=15.5, fill=C["ink"], bold=True, line_gap=6)
    return cv


@register_concept("p2_12_linear_dp")
def concept_p2_12() -> StaticCanvas:
    cv = new_concept_canvas(
        "动态规划四步法：把指数级搜索压缩成多项式填表！",
        "DP 的本质 = 记住算过的子问题答案（无后效性 + 最优子结构 + 重叠子问题）",
        "写不出 DP 时默念四问：① dp[i] 定义是什么？ ② 怎么从前面转移？ ③ 初始边界？ ④ 答案在哪一格？",
    )
    _draw_pipeline_boxes(cv, [
        ("1. 定状态", "dp[i]", "明确下标与值的中文含义", "如: 以 a[i] 结尾的最长 LIS", "blue"),
        ("2. 写转移", "max/min", "枚举最后一步怎么来的", "dp[i]=max(dp[j]+1)", "green"),
        ("3. 设初值", "dp[0]=1", "最小子问题先填进表格", "求 min 时初值设 INF!", "amber"),
        ("4. 找答案", "max(dp)", "答案未必是最后一格!", "LIS 需扫全表取 max", "purple"),
    ], y0=176, h=390)
    return cv


@register_concept("p2_13_knapsack_dp")
def concept_p2_13() -> StaticCanvas:
    cv = new_concept_canvas(
        "三大经典背包模型：一条循环方向决定 0-1 还是完全背包！",
        "状态定义统一为 dp[j] = 容量不超过 j 时能装下的最大价值，全部压成一维滚动数组",
        "一秒区分：0-1 背包【倒序 j=V..w】防重选 | 完全背包【正序 j=w..V】允许多选 | 多重背包用二进制拆分变 0-1！",
    )
    _draw_pipeline_boxes(cv, [
        ("0-1 背包", "j = V -> w", "每件物品最多选 1 次", "内层必须倒序防重复选!", "blue"),
        ("完全背包", "j = w -> V", "每件物品有无限多个", "内层正序正好允许叠加!", "green"),
        ("多重背包", "1,2,4,8 拆分", "每件物品限量 s[i] 个", "二进制打包成 O(log s) 件 0-1!", "amber"),
    ], y0=176, h=390)
    return cv


@register_concept("p3_01_dsu")
def concept_p3_01() -> StaticCanvas:
    cv = new_concept_canvas(
        "并查集（DSU）：帮派认老大 + 路径压缩的近 O(1) 神器",
        "支持动态连通性查询与集合合并；进阶支持带权并查集（维护相对关系）与扩展域（种类敌对）",
        "核心两行代码：find(x) 顺手把沿途全挂到树根；merge(u,v) 让老大认老大 -> 均摊 O(alpha(N))！",
    )
    # Left: Before vs After compression
    cv.rrect((70, 154, 650, 594), radius=22, fill=C["stage"], outline=C["border"], width=2)
    cv.pill(140, 174, 580, 212, "路径压缩：长链一秒拍扁成菊花图", size=17, fill=C["blue"], outline=None, text_color=C["white"])
    # Chain left
    for i, cy in enumerate([266, 354, 442, 530]):
        cv.node(190, cy, 26, str(i + 1), fill=C["amber"] if i == 0 else C["blue_bg"], outline=C["amber_dk"] if i == 0 else C["blue"], text_color=C["white"] if i == 0 else C["ink"], size=18)
        if i > 0:
            cv.arrow(190, cy - 28, 190, cy - 60, color=C["muted"], width=3)
    cv.arrow(260, 400, 356, 400, color=C["green"], width=5, head_len=16, head_w=11)
    cv.text_center(308, 370, "find(4)", size=16, fill=C["green_dk"], bold=True, mono=True)
    # Star right
    cv.node(500, 286, 30, "1", fill=C["amber"], outline=C["amber_dk"], text_color=C["white"], size=20)
    for k, sx in enumerate([400, 500, 600]):
        cv.node(sx, 484, 26, str(k + 2), fill=C["green_bg"], outline=C["green"], text_color=C["green_dk"], size=18)
        cv.arrow(sx, 456, 500 + (sx - 500) * 0.16, 318, color=C["green"], width=3)
    # Right: 3 DSU variants
    modes = [
        ("普通并查集", "维护连通块个数、判图是否有环、Kruskal 最小生成树标配。", "blue"),
        ("带权并查集", "维护 d[x] 表示 x 到父节点的相对偏移量（路径压缩时同步累加 d[x]+=d[fa[x]]）。", "purple"),
        ("扩展域 (种类并查集)", "把每个点拆成【同类 x】与【天敌 x+n】，轻松秒杀食物链/关押罪犯！", "amber"),
    ]
    for i, (h1, desc, th) in enumerate(modes):
        yy = 160 + i * 148
        bg, bd, fg = THEMES[th]
        cv.rrect((690, yy, 1210, yy + 128), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(714, yy + 18, 964, yy + 52, h1, size=16, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(716, yy + 66, 474, desc, size=15.5, fill=C["ink"], bold=True, line_gap=6)
    return cv


@register_concept("p3_05_segment_tree_core")
def concept_p3_05() -> StaticCanvas:
    cv = new_concept_canvas(
        "线段树核心架构：二分拆分区间 + Lazy 懒标记欠账本",
        "把长 N 的数组建成平衡二叉树，任意区间修改与查询都能拆成不超过 2 log N 个节点",
        "四大函数定乾坤：build 建树 | pushup 儿子汇总给父亲 | pushdown 懒标记下传 | update / query 递归！",
    )
    # Left: Segment tree visual
    cv.rrect((70, 152, 700, 594), radius=22, fill=C["stage"], outline=C["border"], width=2)
    nodes = {"1": (385, 224, "[1,8]"), "2": (235, 344, "[1,4]"), "3": (535, 344, "[5,8]"), "4": (155, 476, "[1,2]"), "5": (315, 476, "[3,4]"), "6": (455, 476, "[5,6]"), "7": (615, 476, "[7,8]")}
    for u, v in [("1", "2"), ("1", "3"), ("2", "4"), ("2", "5"), ("3", "6"), ("3", "7")]:
        cv.line(nodes[u][0], nodes[u][1] + 24, nodes[v][0], nodes[v][1] - 24, fill=C["blue_bd"], width=3)
    for k, (x, y, lbl) in nodes.items():
        cov = k in ("5", "6")
        cv.rrect((x - 56, y - 24, x + 56, y + 24), radius=12, fill=C["green"] if cov else C["white"], outline=C["green_dk"] if cov else C["blue"], width=3 if cov else 2)
        cv.text_center(x, y, lbl, size=18, fill=C["white"] if cov else C["ink"], bold=True, mono=True)
        if cov:
            cv.pill(x - 44, y + 32, x + 44, y + 58, "lazy=+5", size=13, fill=C["amber"], outline=None, text_color=C["white"], mono=True)
    cv.text_center(385, 562, "数组大小必须开 4 * N 防止越界！", size=16, fill=C["red"], bold=True)
    # Right: pushup vs pushdown
    blocks = [
        ("pushup(p) 向上汇总", "tr[p].sum = tr[p<<1].sum + tr[p<<1|1].sum;\n儿子改完后，回来立刻刷新父亲！", "blue"),
        ("pushdown(p) 向下还账", "继续往左右儿子递归前，先下发 lazy 标记并清零自己！", "amber"),
        ("加乘双懒标记顺序", "先乘后加！(a*mul + add) 下传时儿子的 add 也要先乘上父亲的 mul！", "purple"),
    ]
    for i, (h1, desc, th) in enumerate(blocks):
        yy = 160 + i * 148
        bg, bd, fg = THEMES[th]
        cv.rrect((736, yy, 1210, yy + 128), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(760, yy + 16, 1020, yy + 50, h1, size=15.5, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(762, yy + 62, 430, desc, size=14.5, fill=C["ink"], bold=True, line_gap=5)
    return cv


@register_concept("p3_07_shortest_path")
def concept_p3_07() -> StaticCanvas:
    cv = new_concept_canvas(
        "最短路算法全家桶选型地图：什么时候用 Dijkstra / Floyd / SPFA？",
        "看清三个条件：单源还是多源？有没有负权边？图的点数 N 与边数 M 有多大？",
        "选型铁律：非负单源无脑堆优化 Dijkstra O(M log N) | 多源 N<=400 用 Floyd | 负权判负环才用 SPFA！",
    )
    _draw_pipeline_boxes(cv, [
        ("堆优化 Dijkstra", "O(M log N)", "非负权单源最短路首选", "严禁含负权边!", "blue"),
        ("Floyd 三重循环", "O(N^3)", "全源任意两点最短路", "中转点 k 必须放最外层!", "green"),
        ("SPFA / Bellman", "O(NM) 最坏", "支持负权边 & 判负环", "正权图容易被卡 TLE!", "red"),
        ("分层图最短路", "状态 (u, k)", "免费走 k 条边 / 换乘", "建 k+1 层图跑 Dijkstra!", "purple"),
    ], y0=176, h=390)
    return cv


@register_concept("p5_03_network_flow")
def concept_p5_03() -> StaticCanvas:
    cv = new_concept_canvas(
        "网络流核心模型：最大流 Dinic、最小割等价定理与费用流",
        "把流量问题画成管道网：源点 S 发水、汇点 T 收水、反向边允许退流反悔",
        "省选建模灵魂：最大流 = 最小割（二者必选其一拆点割边）| 二分图最大匹配 = 单位容量最大流！",
    )
    # Left: S -> mid -> T flow diagram
    cv.rrect((70, 152, 680, 594), radius=22, fill=C["stage"], outline=C["border"], width=2)
    p = {"S": (146, 374), "A": (316, 254), "B": (316, 494), "C": (486, 254), "D": (486, 494), "T": (616, 374)}
    for u, v, lb in [("S", "A", "6/6"), ("S", "B", "3/5"), ("A", "C", "4/4"), ("A", "D", "2/3"), ("B", "D", "3/4"), ("C", "T", "4/5"), ("D", "T", "5/5")]:
        x1, y1 = p[u]
        x2, y2 = p[v]
        dx, dy = x2 - x1, y2 - y1
        d = math.hypot(dx, dy)
        ux, uy = dx / d, dy / d
        full = lb.split("/")[0] == lb.split("/")[1]
        cv.arrow(x1 + ux * 30, y1 + uy * 30, x2 - ux * 30, y2 - uy * 30, color=C["green"] if full else C["blue"], width=4 if full else 2.5)
        cv.pill((x1 + x2) / 2 - 26, (y1 + y2) / 2 - 14, (x1 + x2) / 2 + 26, (y1 + y2) / 2 + 14, lb, size=13, fill=C["green"] if full else C["white"], outline=C["green"] if full else C["blue_bd"], text_color=C["white"] if full else C["ink"], mono=True)
    # Min-cut dashed curve
    cv.dashed(396, 174, 540, 574, color=C["red"], width=3.5)
    cv.pill(400, 174, 566, 206, "最小割 = 最大流 = 9", size=14, fill=C["red"], outline=None, text_color=C["white"])
    for nm, (x, y) in p.items():
        cv.node(x, y, 28, nm, fill=C["blue"] if nm == "S" else (C["green"] if nm == "T" else C["white"]), outline=C["blue"], text_color=C["white"] if nm in ("S", "T") else C["ink"], size=18)
    # Right: 3 pillars
    pillars = [
        ("Dinic 算法 O(V^2 E)", "BFS 分层 + DFS 多路增广 + 当前弧优化 cur[u]，二分图上高达 O(E sqrt(V))！", "blue"),
        ("最小割建模思想", "S 集合代表选方案 A，T 集合代表选方案 B；不可共存连 INF 边，割掉有限边即付出代价！", "red"),
        ("最小费用最大流 MCMF", "把 BFS 换成 SPFA/Dijkstra(势能) 按单位费用找最短增广路！", "purple"),
    ]
    for i, (h1, desc, th) in enumerate(pillars):
        yy = 160 + i * 148
        bg, bd, fg = THEMES[th]
        cv.rrect((716, yy, 1210, yy + 128), radius=18, fill=bg, outline=bd, width=2.2)
        cv.pill(740, yy + 16, 1020, yy + 50, h1, size=15.5, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(742, yy + 64, 448, desc, size=15, fill=C["ink"], bold=True, line_gap=5)
    return cv


# ===========================================================================
# PART 5B: 37 BESPOKE 1200x640 ALGORITHM ARCHITECTURE DIAGRAMS (*_diagram.png)
# ===========================================================================

DIAGRAM_BUILDERS: Dict[str, Callable[[], StaticCanvas]] = {}


def register_diagram(node_code: str):
    def dec(fn):
        DIAGRAM_BUILDERS[node_code] = fn
        return fn
    return dec


def _draw_three_pillars_diagram(
    badge: str,
    title: str,
    complexity: str,
    takeaway: str,
    theme: str,
    pillars: List[Tuple[str, str, List[str], str]],
) -> StaticCanvas:
    """Crisp 3-column structured architecture card inside 1200x640 DiagramCanvas."""
    cv = new_diagram_canvas(badge, title, complexity, takeaway, theme=theme)
    n = len(pillars)
    gap = 24
    margin = 52
    cw = (1200 - 2 * margin - (n - 1) * gap) / n
    for i, (head, formula, bullets, th) in enumerate(pillars):
        x0 = margin + i * (cw + gap)
        bg, bd, fg = THEMES[th]
        cv.rrect((x0, 102, x0 + cw, 524), radius=18, fill=C["white"], outline=bd, width=2.4)
        cv.rrect((x0, 102, x0 + cw, 160), radius=16, fill=bg, outline=bd, width=2)
        cv.text_center(x0 + cw / 2, 131, head, size=19, fill=fg, bold=True, max_w=cw - 24)
        # Code/Formula pill block
        cv.rrect((x0 + 18, 178, x0 + cw - 18, 242), radius=12, fill=C["dark"], outline=None, width=0)
        cv.text_center(x0 + cw / 2, 210, formula, size=15.5, fill=C["sky"], bold=True, mono=is_pure_ascii(formula), max_w=cw - 56, min_size=11)
        # Clean bullet cards
        cur_y = 262
        for b in bullets:
            cv.rrect((x0 + 18, cur_y, x0 + cw - 18, cur_y + 70), radius=10, fill=C["stage"], outline=C["border_soft"], width=1.4)
            cv.wrapped(x0 + 30, cur_y + 12, cw - 60, b, size=14.5, fill=C["ink"], bold=True, line_gap=5, max_lines=3)
            cur_y += 82
    return cv


# --- 17 Primary Non-GIF Nodes (Bespoke Custom Visual Geometry!) ---

@register_diagram("p0_12_p0_capstone")
def diag_p0_12() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 0 · 综合地图",
        "GESP 1-2 级语法通关路线与考场零失误清单",
        "Phase 0 闭环",
        "考场四查：数据范围查 long long | 除法查整除/浮点 | 循环查边界 | 输出查空格与换行",
        "blue",
    )
    nodes = [
        ("1. 变量与类型", "int / long long\ndouble / char", "blue"),
        ("2. 顺序与运算", "cin/cout\n/ 整除与 % 取模", "cyan"),
        ("3. 分支选择", "if / else if\n&& || ! 逻辑", "green"),
        ("4. 循环与字符", "for / while\n嵌套与 string", "purple"),
    ]
    for i, (t1, t2, th) in enumerate(nodes):
        x0 = 64 + i * 278
        bg, bd, fg = THEMES[th]
        cv.rrect((x0, 114, x0 + 236, 290), radius=18, fill=bg, outline=bd, width=2.4)
        cv.pill(x0 + 22, 132, x0 + 214, 168, t1, size=15, fill=fg, outline=None, text_color=C["white"])
        cv.wrapped(x0 + 24, 192, 188, t2, size=17, fill=C["ink"], bold=True, line_gap=8, center=True)
        if i < 3:
            cv.arrow(x0 + 240, 202, x0 + 274, 202, color=C["blue"], width=3.5)
    # Bottom checklist bar
    cv.rrect((64, 326, 1136, 524), radius=18, fill=C["white"], outline=C["amber_bd"], width=2.2)
    cv.pill(94, 344, 384, 378, "GESP 1-2 级高频失分排雷区", size=15, fill=C["amber"], outline=None, text_color=C["white"])
    traps = [
        "1. 忘写 return 0; 或分号用成中文全角；",
        "2. 判相等写成 if (a = b)（少写一个等号变成赋值！）",
        "3. 10^5 * 10^5 超出 int 上限 2.1e9，未开 long long",
        "4. 小数除法写成 1 / 2 得到 0，忘写成 1.0 / 2",
    ]
    for i, tr in enumerate(traps):
        col = i % 2
        row = i // 2
        cv.rrect((94 + col * 516, 396 + row * 58, 590 + col * 516, 442 + row * 58), radius=10, fill=C["amber_bg"], outline=C["amber_bd"], width=1.4)
        cv.text_left(110 + col * 516, 396 + row * 58, tr, size=14.5, fill=C["ink"], bold=True, max_w=468, vcenter_h=46)
    return cv


@register_diagram("p2_14_cspj_prelim_exam_craft")
def diag_p2_14() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 2 · 考场实战",
        "CSP-J 考场策略全景：时间分配 + 暴力骗分 + 自动对拍流水线",
        "冲刺 CSP-J 一等",
        "考场铁律：T1 30 分钟稳切 -> T2 50 分钟拿满 -> T3/T4 先拿 40-60 分暴力再冲正解，绝不死磕 0 分！",
        "green",
    )
    # Top timeline bar (3.5 hours = 210 min)
    cv.text_left(64, 98, "CSP-J 复赛 3.5 小时黄金时间轴 (210 分钟)", size=16, fill=C["ink"], bold=True)
    segs = [
        ("读全题 15m", 0.08, "gray"),
        ("稳切 T1 30m", 0.16, "green"),
        ("攻克 T2 50m", 0.26, "blue"),
        ("T3 暴力+正解 55m", 0.27, "purple"),
        ("T4 骗分+复查 40m", 0.23, "amber"),
    ]
    cur_x = 64.0
    tot_w = 1072.0
    for lbl, frac, th in segs:
        w = tot_w * frac
        bg, bd, fg = THEMES[th]
        cv.rrect((cur_x + 2, 134, cur_x + w - 2, 188), radius=10, fill=fg if th != "gray" else C["dark2"], outline=None, width=0)
        cv.text_center(cur_x + w / 2, 161, lbl, size=14, fill=C["white"], bold=True, max_w=w - 10)
        cur_x += w

    # Bottom Stress-Testing (对拍) pipeline visual
    cv.rrect((64, 224, 1136, 524), radius=18, fill=C["white"], outline=C["blue_bd"], width=2)
    cv.pill(92, 242, 386, 276, "考场防 WA 终极武器：自动对拍", size=15, fill=C["blue"], outline=None, text_color=C["white"])
    # gen -> (brute, std) -> diff
    cv.rrect((100, 336, 290, 444), radius=14, fill=C["amber_bg"], outline=C["amber"], width=2.2)
    cv.text_center(195, 372, "gen.cpp", size=18, fill=C["amber_dk"], bold=True, mono=True)
    cv.text_center(195, 408, "随机造小数据 in.txt", size=14, fill=C["sub"], bold=True)
    cv.arrow(294, 372, 412, 334, color=C["blue"], width=3)
    cv.arrow(294, 408, 412, 446, color=C["purple"], width=3)
    cv.rrect((416, 292, 650, 372), radius=14, fill=C["green_bg"], outline=C["green"], width=2.2)
    cv.text_center(533, 320, "brute.cpp (必对暴力)", size=15, fill=C["green_dk"], bold=True)
    cv.text_center(533, 348, "输出 ans_brute.txt", size=13, fill=C["sub"], mono=False)
    cv.rrect((416, 408, 650, 488), radius=14, fill=C["blue_bg"], outline=C["blue"], width=2.2)
    cv.text_center(533, 436, "std.cpp (高速正解)", size=15, fill=C["blue"], bold=True)
    cv.text_center(533, 464, "输出 ans_std.txt", size=13, fill=C["sub"], mono=False)
    cv.arrow(654, 334, 770, 374, color=C["green"], width=3)
    cv.arrow(654, 446, 770, 406, color=C["blue"], width=3)
    cv.rrect((774, 326, 1104, 454), radius=16, fill=C["dark"], outline=None, width=0)
    cv.text_center(939, 362, "fc / diff 自动比对", size=18, fill=C["sky"], bold=True)
    cv.text_center(939, 398, "完全一致 -> 继续跑下一组", size=14, fill=C["emerald_lt"], bold=True)
    cv.text_center(939, 428, "发现差异 -> 立刻停机抓最小反例!", size=14, fill=C["rose_lt"], bold=True)
    return cv


@register_diagram("p3_14_advanced_search")
def diag_p3_14() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 3 · 进阶搜索",
        "搜索提速三剑客：折半搜索 Meet-in-the-Middle、双向 BFS 与 IDA*",
        "指数减半 O(2^(N/2))",
        "当 N=40 裸搜 2^40 超时时，切两半各搜 2^20=10^6 再排序二分合并，瞬间变快一百万倍！",
        "purple",
    )
    # Left visual: Meet-in-the-middle / Bi-BFS dual waves meeting in center
    cv.rrect((54, 102, 626, 524), radius=18, fill=C["white"], outline=C["purple_bd"], width=2.2)
    cv.pill(116, 120, 564, 154, "双向搜索 / 折半搜索：把一棵巨树拆成两棵小树", size=15, fill=C["purple"], outline=None, text_color=C["white"])
    # Two opposite circles/cones meeting at middle
    cv.circle(210, 320, 112, fill=C["blue_bg"], outline=C["blue"], width=2.5)
    cv.circle(470, 320, 112, fill=C["green_bg"], outline=C["green"], width=2.5)
    cv.node(148, 320, 26, "起点S", fill=C["blue"], outline=C["white"], text_color=C["white"], size=13, mono=False)
    cv.node(532, 320, 26, "终点T", fill=C["green"], outline=C["white"], text_color=C["white"], size=13, mono=False)
    cv.pill(270, 294, 410, 346, "中间相遇!\n2^(N/2) + 2^(N/2)", size=13, fill=C["amber"], outline=None, text_color=C["white"])
    cv.text_center(340, 466, "单向深度 d: 分支 b^d  vs  双向各走 d/2: 仅 2 * b^(d/2)！", size=14.5, fill=C["ink"], bold=True)
    cv.text_center(340, 496, "例如 N=40 凑目标和: 2^40(10^12 必爆) -> 2 * 2^20(200 万秒过)", size=13.5, fill=C["purple"], bold=True)

    # Right: IDA* & A* panel
    cv.rrect((654, 102, 1146, 524), radius=18, fill=C["white"], outline=C["blue_bd"], width=2.2)
    cv.pill(748, 120, 1052, 154, "IDA* 迭代加深 + 乐观估价函数", size=15, fill=C["blue"], outline=None, text_color=C["white"])
    cv.rrect((682, 178, 1118, 250), radius=12, fill=C["dark"], outline=None, width=0)
    cv.text_center(900, 202, "估价剪枝公式:  if (g + h(state) > max_depth) return;", size=14.5, fill=C["sky"], bold=True, mono=True)
    cv.text_center(900, 232, "g = 已走步数  |  h(state) = 到终点的最少乐观步数", size=13, fill=C["emerald_lt"], bold=True)
    notes = [
        ("1. 迭代加深 IDDFS", "从小到大枚举深度上限 maxd=1,2,3... 既有 BFS 的最短解，又只占 DFS 的 O(d) 内存！", "blue"),
        ("2. h(state) 必须乐观", "估价 h 绝不能大于真实剩余步数（如曼哈顿距离），否则会误剪掉最优解！", "amber"),
        ("3. 经典适用场景", "十五数码/骑士精神/埃及分数/N<=40 子集和，CSP-S 暴力神器！", "green"),
    ]
    for i, (h1, desc, th) in enumerate(notes):
        yy = 270 + i * 80
        bg, bd, fg = THEMES[th]
        cv.rrect((682, yy, 1118, yy + 68), radius=10, fill=bg, outline=bd, width=1.6)
        cv.text_left(698, yy + 8, h1, size=14, fill=fg, bold=True)
        cv.text_left(698, yy + 34, desc, size=12.5, fill=C["ink"], bold=False, max_w=408)
    return cv


@register_diagram("p3_15_combinatorics_mod")
def diag_p3_15() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 3 · 组合数学",
        "组合数学三大基石：费马逆元、杨辉三角组合数与容斥原理",
        "O(N) 预处理 / O(1) 查 C(n,m)",
        "模素数 P 下除以 x 等价于乘 x^(P-2) mod P；预处理 fac[] 与 inv[] 后 O(1) 秒算 C(n, m)！",
        "blue",
    )
    # Left: Venn diagram for Inclusion-Exclusion
    cv.rrect((54, 102, 584, 524), radius=18, fill=C["white"], outline=C["blue_bd"], width=2.2)
    cv.pill(144, 120, 494, 154, "容斥原理：奇加偶减，不重不漏！", size=15, fill=C["blue"], outline=None, text_color=C["white"])
    cv.circle(254, 286, 86, fill="#DBEAFE", outline=C["blue"], width=2.8)
    cv.circle(384, 286, 86, fill="#D1FAE5", outline=C["green"], width=2.8)
    cv.circle(319, 366, 86, fill="#FEF3C7", outline=C["amber"], width=2.8)
    cv.text_center(220, 268, "集合 A", size=15, fill=C["blue"], bold=True)
    cv.text_center(418, 268, "集合 B", size=15, fill=C["green_dk"], bold=True)
    cv.text_center(319, 412, "集合 C", size=15, fill=C["amber_dk"], bold=True)
    cv.text_center(319, 314, "A&B&C", size=13, fill=C["red"], bold=True, mono=True)
    cv.rrect((78, 466, 560, 508), radius=10, fill=C["dark"], outline=None, width=0)
    cv.text_center(319, 487, "|A U B U C| = |A|+|B|+|C| - |A&B|-|B&C|-|A&C| + |A&B&C|", size=12.5, fill=C["sky"], bold=True, mono=True)

    # Right: Combinatorics + Fermat Inverse + Lucas
    cv.rrect((614, 102, 1146, 524), radius=18, fill=C["white"], outline=C["purple_bd"], width=2.2)
    cv.pill(716, 120, 1044, 154, "竞赛高频组合与模逆元公式卡", size=15, fill=C["purple"], outline=None, text_color=C["white"])
    cards = [
        ("1. 阶乘逆元 O(1) 求 C(n, m)", "C(n, m) = fac[n] * inv[m] % P * inv[n-m] % P", "蓝桥/CSP-S 标配，P=1e9+7 或 998244353", "blue"),
        ("2. 费马小定理快速幂逆元", "inv(a) = qpow(a, P - 2, P)  (P 必须为质数)", "线性递推 inv[i] = (P - P/i) * inv[P%i] % P", "green"),
        ("3. 隔板法与卡特兰数", "Cat(n) = C(2n, n) / (n + 1)  (合法括号/出栈序)", "n 个相同球放 m 个非空盒: C(n - 1, m - 1)", "amber"),
    ]
    for i, (h1, fml, desc, th) in enumerate(cards):
        yy = 176 + i * 112
        bg, bd, fg = THEMES[th]
        cv.rrect((638, yy, 1122, yy + 98), radius=12, fill=bg, outline=bd, width=1.8)
        cv.text_left(656, yy + 10, h1, size=14.5, fill=fg, bold=True)
        cv.text_left(656, yy + 38, fml, size=13.5, fill=C["ink"], bold=True, mono=is_pure_ascii(fml), max_w=454)
        cv.text_left(656, yy + 68, desc, size=12.5, fill=C["muted"], bold=True, max_w=454)
    return cv


@register_diagram("p3_16_hash_trie_csps_subtask")
def diag_p3_16() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 3 · 字符串与 Subtask",
        "双模字符串哈希、Trie 字典树与 CSP-S Subtask 分档策略",
        "O(1) 子串比对 / O(|S|) Trie",
        "字符串哈希把子串变成 O(1) 整数比对（双模防卡）；Trie 树共享公共前缀，01-Trie 秒杀最大异或对！",
        "indigo",
    )
    # Left: Trie tree diagram storing "cat", "car", "dog"
    cv.rrect((54, 102, 574, 524), radius=18, fill=C["white"], outline=C["indigo_bd"], width=2.2)
    cv.pill(144, 120, 484, 154, "Trie 字典树：公共前缀只存一份！", size=15, fill=C["indigo"], outline=None, text_color=C["white"])
    tp = {"rt": (314, 206), "c": (214, 294), "d": (414, 294), "a": (214, 382), "o": (414, 382), "t": (144, 466), "r": (284, 466), "g": (414, 466)}
    for u, v, ch in [("rt", "c", "c"), ("rt", "d", "d"), ("c", "a", "a"), ("d", "o", "o"), ("a", "t", "t"), ("a", "r", "r"), ("o", "g", "g")]:
        cv.line(tp[u][0], tp[u][1], tp[v][0], tp[v][1], fill=C["indigo_bd"], width=3)
        mx, my = (tp[u][0] + tp[v][0]) / 2, (tp[u][1] + tp[v][1]) / 2
        cv.pill(mx - 14, my - 12, mx + 14, my + 12, ch, size=13, fill=C["indigo_bg"], outline=C["indigo"], text_color=C["indigo"], mono=True)
    for k, (x, y) in tp.items():
        end = k in ("t", "r", "g")
        lbl = "root" if k == "rt" else ("end" if end else k)
        cv.node(x, y, 22, lbl, fill=C["green"] if end else C["white"], outline=C["green_dk"] if end else C["indigo"], text_color=C["white"] if end else C["ink"], size=12)
    cv.text_center(314, 504, "绿点标记单词结尾 (cat / car / dog)；01-Trie 按二进制位贪心走异位！", size=12.5, fill=C["green_dk"], bold=True)

    # Right: Rolling Hash + Subtask Strategy
    cv.rrect((604, 102, 1146, 304), radius=18, fill=C["blue_bg"], outline=C["blue_bd"], width=2)
    cv.pill(630, 118, 920, 150, "前缀滚动哈希 O(1) 查任意子串", size=14.5, fill=C["blue"], outline=None, text_color=C["white"])
    cv.rrect((630, 164, 1120, 214), radius=10, fill=C["dark"], outline=None, width=0)
    cv.text_center(875, 189, "H(l, r) = (h[r] - h[l-1] * P^(r-l+1) % M + M) % M", size=13.5, fill=C["sky"], bold=True, mono=True)
    cv.text_left(632, 232, "防 Hack 铁律：使用双质数模 (1e9+7, 1e9+9) + 基数 131/13331！", size=14, fill=C["ink"], bold=True, max_w=490)
    cv.text_left(632, 264, "可配合二分求 LCP (最长公共前缀) 或回文子串！", size=13.5, fill=C["sub"], bold=True)

    cv.rrect((604, 324, 1146, 524), radius=18, fill=C["amber_bg"], outline=C["amber_bd"], width=2)
    cv.pill(630, 340, 938, 372, "CSP-S Subtask 分档拿高分策略", size=14.5, fill=C["amber"], outline=None, text_color=C["white"])
    cv.text_left(632, 392, "- 特殊性质 A (如树退化成链 / 边权全同): 单独特判白捡 20-30 分！", size=14, fill=C["ink"], bold=True, max_w=492)
    cv.text_left(632, 430, "- 小数据档 (N<=20 状压 / N<=1000 暴力): 写分段函数 namespace 拼盘！", size=14, fill=C["ink"], bold=True, max_w=492)
    cv.text_left(632, 468, "- 捆绑测试注意: 错 1 个点全档 0 分，必测极限边界 (N=1, 全 0, 全等)！", size=14, fill=C["red"], bold=True, max_w=492)
    return cv


@register_diagram("p4_02_sqrt_mo")
def diag_p4_02() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 4 · 根号算法",
        "分块思想（优雅的暴力）与离线莫队奇偶排序",
        "O(N sqrt(N))",
        "把长度 N 切成 sqrt(N) 块：整块打懒标记 O(1)，两端散块直接暴力 O(sqrt(N))；莫队按 (l所在块, r) 排序！",
        "amber",
    )
    # Top visual: Sqrt array with whole blocks + partial edges
    cv.text_left(64, 96, "1. 分块结构：区间 [L, R] = 左侧散块(暴力) + 中间整块(打 tag) + 右侧散块(暴力)", size=15, fill=C["ink"], bold=True)
    for b in range(4):
        bx = 64 + b * 270
        is_mid = b in (1, 2)
        cv.rrect((bx, 134, bx + 252, 238), radius=14, fill=C["green_bg"] if is_mid else C["amber_bg"], outline=C["green"] if is_mid else C["amber"], width=2.4)
        cv.text_center(bx + 126, 160, f"第 {b+1} 块 (长 B=sqrt(N))", size=13.5, fill=C["green_dk"] if is_mid else C["amber_dk"], bold=True)
        for k in range(4):
            cx = bx + 16 + k * 58
            in_q = (b == 0 and k >= 2) or is_mid or (b == 3 and k <= 1)
            cv.rrect((cx, 182, cx + 48, 224), radius=7, fill=C["green"] if (is_mid) else (C["amber"] if in_q else C["white"]), outline=C["border"], width=1.2)
            cv.text_center(cx + 24, 203, "整" if is_mid else ("散" if in_q else "."), size=13, fill=C["white"] if in_q else C["faint"], bold=True)
    cv.text_center(600, 260, "每次区间操作最多经过 2 个散块 (2*B) + N/B 个整块 -> 取 B = sqrt(N) 达到最优平衡！", size=14, fill=C["sub"], bold=True)

    # Bottom visual: Offline Mo's algorithm pointer expansion + odd-even block sort
    cv.rrect((64, 294, 1136, 524), radius=18, fill=C["white"], outline=C["blue_bd"], width=2)
    cv.pill(92, 312, 434, 344, "2. 离线莫队算法：双指针 O(1) 转移 + 奇偶排序", size=14.5, fill=C["blue"], outline=None, text_color=C["white"])
    cv.rrect((92, 362, 600, 502), radius=12, fill=C["dark"], outline=None, width=0)
    mo_lines = [
        "while (l > q[i].l) add(--l);  // 左指针左扩",
        "while (r < q[i].r) add(++r);  // 右指针右扩",
        "while (l < q[i].l) del(l++);  // 左指针右缩",
        "while (r > q[i].r) del(r--);  // 右指针左缩",
    ]
    for i, ln in enumerate(mo_lines):
        cv.text_left(112, 374 + i * 30, ln, size=14, fill=C["sky"] if i < 2 else C["emerald_lt"], bold=True, mono=False)
    cv.rrect((626, 362, 1110, 502), radius=12, fill=C["purple_bg"], outline=C["purple_bd"], width=1.8)
    cv.text_left(646, 378, "奇偶化排序黑科技 (提速 30%~50%!):", size=15, fill=C["purple"], bold=True)
    cv.text_left(646, 412, "- 奇数块按右端点 r 从小到大排 (右扫)", size=14, fill=C["ink"], bold=True)
    cv.text_left(646, 442, "- 偶数块按右端点 r 从大到小排 (蛇形折返!)", size=14, fill=C["ink"], bold=True)
    cv.text_left(646, 472, "- 切记: 务必先扩区间(add)再缩区间(del)防 l>r 负计数!", size=13.5, fill=C["red"], bold=True)
    return cv


@register_diagram("p4_03_dp_ds_opt")
def diag_p4_03() -> StaticCanvas:
    return _draw_three_pillars_diagram(
        "Phase 4 · DP 优化",
        "数据结构优化 DP：把 O(N^2) 决策扫描压成 O(N) / O(N log N)",
        "O(N^2) -> O(N log N)",
        "优化 DP 的本质：先写出朴素转移方程，分离出只跟 j 有关的项，识别决策集合的几何特征后选数据结构维护！",
        "blue",
        [
            ("1. 单调队列优化 O(N)", "dp[i] = max(dp[j] - g(j)) + f(i)", [
                "适用场景：决策范围 j in [i-k, i-1] 是固定长度滑动窗口！",
                "队头检查：while (q.front() < i - k) q.pop_front(); 剔除过期决策。",
                "队尾维护单调性：新决策更优且更晚过期，踢掉前面又老又差的决策！",
            ], "blue"),
            ("2. 树状数组/线段树优化", "dp[i] = max{dp[j] | a[j] < a[i]} + w", [
                "适用场景：决策区间不单调，但满足权值/下标范围限制（如偏序 LIS）！",
                "离散化权值后，把 dp[j] 挂到权值线段树 / 树状数组对应位置。",
                "每次转移变成一次 O(log N) 区间最值查询 + 单点更新！",
            ], "green"),
            ("3. 前缀和与矩阵快速幂", "dp[i] = sum(dp[i-k..i-1])", [
                "求方案数转移区间和：直接维护前缀和数组 pre[]，O(1) 一步搞定！",
                "若 N 高达 10^18 且转移为定常线性递推：写转移矩阵，快速幂 O(K^3 log N)！",
                "避坑：先验证朴素 O(N^2) 正确性，再对拍替换数据结构优化！",
            ], "purple"),
        ],
    )


@register_diagram("p4_04_prob_exp_dp")
def diag_p4_04() -> StaticCanvas:
    return _draw_three_pillars_diagram(
        "Phase 4 · 概率期望 DP",
        "概率与期望 DP 建模：顺推概率 vs 倒推期望 + 期望线性性",
        "E[X+Y] = E[X] + E[Y]",
        "黄金法则：求“到达终点的期望步数”几乎一律【倒推】：f[终点]=0，f[u] = sum(p * f[v]) + 1！",
        "purple",
    [
        ("1. 概率顺推 (起点 -> 终点)", "p[v] += p[u] * prob(u -> v)", [
            "初值设起点 p[start] = 1.0，按拓扑序顺着转移累加概率。",
            "校验不变量：同一阶段所有状态概率之和必须严格等于 1！",
            "常见坑点：若存在自环，移项解方程 p = p_self * p + other！",
        ], "blue"),
        ("2. 期望倒推 (终点 -> 起点)", "f[u] = 1 + sum(p_uv * f[v])", [
            "定义 f[u] = 从状态 u 出发到达终点的期望代价，设 f[终点] = 0。",
            "为什么倒推？因为从 u 出发所有出边概率之和天然为 1，绝不用除条件概率！",
            "带环图期望转移：列出 N 个线性方程，高斯消元 O(N^3) 求解！",
        ], "purple"),
        ("3. 期望线性性大杀器", "E[X1 + X2 + ... + Xn] = sum E[Xi]", [
            "即使随机变量 X1, X2 彼此不独立，期望的和依然严格等于和的期望！",
            "例：把总收益拆成每个元素/每条边被选中的概率贡献分别累加！",
            "取模期望题：实数除法全换成费马小定理逆元 (p * inv(q) % MOD)！",
        ], "green"),
    ])


@register_diagram("p4_05_digit_dp")
def diag_p4_05() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 4 · 数位 DP",
        "数位 DP 通用记忆化搜索框架：按位填数 + 贴合上界 tight 剪枝",
        "O(位数 * 状态数 * 10)",
        "区间 [L, R] 计数一律转成前缀差分 solve(R) - solve(L - 1)；仅在 !tight && !lead 时读写记忆化表！",
        "cyan",
    )
    # Top: Prefix subtraction + Digit slots for R = 3 4 2 7
    cv.pill(64, 98, 444, 134, "第一步: 区间 [L, R] = solve(R) - solve(L - 1)", size=14.5, fill=C["cyan"], outline=None, text_color=C["white"])
    cv.pill(510, 98, 1136, 134, "第二步: 把上界 R 拆成十进制数位数组 dig[]，从高位往低位递归填数", size=14.5, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
    digs = [("pos=3 (千位)", "3", "0..3"), ("pos=2 (百位)", "4", "紧贴时 0..4\n放松时 0..9"), ("pos=1 (十位)", "2", "紧贴时 0..2\n放松时 0..9"), ("pos=0 (个位)", "7", "填完返回 1")]
    for i, (p_lbl, d, rng) in enumerate(digs):
        x0 = 72 + i * 276
        cv.rrect((x0, 158, x0 + 232, 314), radius=16, fill=C["white"], outline=C["cyan"] if i == 0 else C["border"], width=2.4 if i == 0 else 1.8)
        cv.pill(x0 + 24, 170, x0 + 208, 200, p_lbl, size=13, fill=C["cyan_bg"], outline=C["cyan_bd"], text_color=C["cyan"])
        cv.text_center(x0 + 116, 236, d, size=34, fill=C["ink"], bold=True, mono=True)
        cv.wrapped(x0 + 16, 266, 200, rng, size=12.5, fill=C["sub"], bold=True, center=True, line_gap=4)
        if i < 3:
            cv.arrow(x0 + 236, 236, x0 + 272, 236, color=C["cyan"], width=3.5)

    # Bottom: 4 DFS parameters anatomy
    params = [
        ("pos", "当前填到第几位 (从高到低)", "blue"),
        ("state", "题目要求维护的特征 (如前一位/数位和)", "purple"),
        ("tight", "是否贴着上界？决定本位上限 up = tight ? dig[pos] : 9", "amber"),
        ("lead", "是否仍处前导零状态？处理含 0 限制时必带！", "green"),
    ]
    for i, (nm, desc, th) in enumerate(params):
        col = i % 2
        row = i // 2
        x0 = 72 + col * 540
        y0 = 344 + row * 94
        bg, bd, fg = THEMES[th]
        cv.rrect((x0, y0, x0 + 516, y0 + 78), radius=14, fill=bg, outline=bd, width=2)
        cv.pill(x0 + 18, y0 + 20, x0 + 126, y0 + 58, nm, size=16, fill=fg, outline=None, text_color=C["white"], mono=True)
        cv.wrapped(x0 + 144, y0 + 16, 356, desc, size=14.5, fill=C["ink"], bold=True, line_gap=5)
    return cv


@register_diagram("p4_06_graph_advanced")
def diag_p4_06() -> StaticCanvas:
    return _draw_three_pillars_diagram(
        "Phase 4 · 图论进阶",
        "图论三大高阶建模：差分约束、欧拉路径与 2-SAT 逻辑图",
        "最短路 / Hierholzer / Tarjan",
        "图论高阶核心在于【转化建模】：不等式转边权、一笔画转度数栈、布尔约束转 Tarjan 缩点！",
        "indigo",
        [
            ("1. 差分约束系统", "x_v - x_u <= w  ==>  u -> v (权 w)", [
                "三角不等式 dist[v] <= dist[u] + w 与差分约束完全同构！",
                "求最大值跑最短路 (<= 连边)，求最小值跑最长路 (>= 连边)。",
                "建立超级源点向所有点连 0 权边，SPFA 发现负环即无解！",
            ], "blue"),
            ("2. 欧拉路径/回路", "Hierholzer 栈 O(V + E)", [
                "无向图存在欧拉回路充要条件：连通且所有点度数为偶数！",
                "有向图欧拉回路：连通且所有点 入度 == 出度（路径允许一对 +-1）。",
                "核心避坑：当前弧删边后，在回溯【离开节点时】才压入答案栈，最后倒序输出！",
            ], "green"),
            ("3. 2-SAT 布尔可满足性", "A or B  ==>  !A->B 且 !B->A", [
                "每个布尔变量拆成两个点：真点 x 与假点 x+n，画蕴含推导边。",
                "跑 Tarjan 强连通分量缩点：若 x 与 x+n 在同一 SCC 则无解！",
                "构造方案铁律：优先选拓扑序更靠后（即 Tarjan scc 编号更小）的值！",
            ], "purple"),
        ],
    )


@register_diagram("p4_08_number_theory_adv")
def diag_p4_08() -> StaticCanvas:
    return _draw_three_pillars_diagram(
        "Phase 4 · 数论进阶",
        "竞赛数论核心链条：扩欧 exgcd -> CRT 同余 -> 欧拉函数与反演",
        "O(log N) / O(sqrt N)",
        "ax + by = gcd(a,b) 是解同余方程的钥匙；数论分块 floor(n/i) 把 O(N) 枚举瞬间压到 O(sqrt N)！",
        "amber",
        [
            ("1. 扩展欧几里得 exgcd", "a*x + b*y = gcd(a, b)", [
                "有解充要条件：c 能被 g = gcd(a, b) 整除！",
                "最小非负整数解：x0 = (x % mod + mod) % mod，其中 mod = b / g。",
                "任意互质模数求逆元：解 a*x + m*y = 1（不要求 m 是质数！）。",
            ], "amber"),
            ("2. 中国剩余定理 CRT/exCRT", "x = a_i (mod m_i)", [
                "模数两两互质用 CRT 直接构造；不互质用 exCRT 两两合并同余方程！",
                "合并核心：把 x = r1 + k1*m1 代入第二式，用 exgcd 解出 k1。",
                "高危防爆：大模数乘法极易爆 long long，务必使用 __int128 或龟速乘！",
            ], "blue"),
            ("3. 欧拉函数与莫比乌斯反演", "sum_{d|n} mu(d) = [n == 1]", [
                "线性筛 O(N) 同时筛出质数、欧拉函数 phi(n) 与莫比乌斯函数 mu(n)。",
                "扩展欧拉定理降幂：当 b >= phi(m) 时，a^b = a^(b % phi(m) + phi(m))。",
                "数论分块：for(l=1; l<=n; l=r+1) r = n/(n/l)，只需 2*sqrt(N) 段！",
            ], "purple"),
        ],
    )


@register_diagram("p4_09_constructive_game")
def diag_p4_09() -> StaticCanvas:
    return _draw_three_pillars_diagram(
        "Phase 4 · 构造与博弈",
        "构造思维破局法与组合博弈论（Nim 异或和 & SG 定理）",
        "a1 ^ a2 ^ ... ^ an != 0",
        "构造题从小样例找不变量与奇偶对称；公平博弈一律拆成独立子游戏求 SG 值再全部异或！",
        "green",
        [
            ("1. 构造题四大破局视角", "不变量 / 奇偶性 / 对称 / 归纳", [
                "先找无解必要条件（如总和奇偶性、上界限制），通常充分性直接可构造！",
                "极小手玩：把 n=1,2,3,4 答案手写出来，观察递归增量或黑白染色规律。",
                "贪心调整法：先造一个简单初始解，再通过局部交换逐步满足所有约束！",
            ], "green"),
            ("2. Nim 博弈经典结论", "先手必胜 <=> a1 ^ a2 ^ ... ^ an != 0", [
                "若异或和 S = 0：无论先手怎么取，至少某一位变 1，必然留给后手 S != 0。",
                "若 S != 0：找 S 最高位为 1 的那堆石子 a_i，把它减到 a_i ^ S 即可必胜！",
                "阶梯 Nim：只看奇数层石子的异或和，偶数层移动等价于垃圾桶！",
            ], "blue"),
            ("3. Sprague-Grundy (SG) 函数", "SG(u) = mex { SG(v) | u -> v }", [
                "终止必败态 SG = 0；mex 是集合里未出现的最小非负整数。",
                "SG 定理：多个独立子游戏合起来的 SG 值 = 各子游戏 SG 的异或和！",
                "考场神技：写暴力打表算出 SG(0..30)，30 秒直接看出循环节规律！",
            ], "purple"),
        ],
    )


@register_diagram("p4_10_noip_sprint")
def diag_p4_10() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 4 · NOIP 冲刺",
        "NOIP 4.5 小时省一冲刺作战图：分配、决策树与防翻车红线",
        "目标 230 ~ 310+ 分",
        "省一铁律：T1 100 分 + T2 100 分 + T3/T4 扎实暴力与特殊性质 70~110 分 = 稳稳省一！",
        "red",
    )
    # 4.5 hour (270 min) bar
    cv.text_left(64, 96, "NOIP 270 分钟标准作战节奏", size=16, fill=C["ink"], bold=True)
    segs = [
        ("通读4题 20m", 0.08, "gray"),
        ("T1 稳切+对拍 45m", 0.19, "green"),
        ("T2 攻坚 75m", 0.28, "blue"),
        ("T3+T4 拼盘拿满档 95m", 0.32, "purple"),
        ("查文件/编译 35m", 0.13, "red"),
    ]
    cx = 64.0
    for lbl, frac, th in segs:
        w = 1072.0 * frac
        _, _, fg = THEMES[th]
        cv.rrect((cx + 2, 130, cx + w - 2, 184), radius=10, fill=fg if th != "gray" else C["dark2"], outline=None, width=0)
        cv.text_center(cx + w / 2, 157, lbl, size=13.5, fill=C["white"], bold=True, max_w=w - 10)
        cx += w

    # Decision tree + Redline checklist side-by-side
    cv.rrect((64, 212, 588, 524), radius=18, fill=C["white"], outline=C["blue_bd"], width=2)
    cv.pill(92, 230, 386, 264, "NOIP 题型快速建模路由", size=14.5, fill=C["blue"], outline=None, text_color=C["white"])
    routes = [
        ("最优化 + 单调性", "优先想二分答案 / 贪心反悔 / DP"),
        ("树上路径/子树维护", "树形 DP / 倍增 LCA / 树上差分 / DFN序"),
        ("区间修改与统计", "前缀和 / 线段树 / 树状数组 / 离线扫描线"),
        ("小数据 N <= 20", "状压 DP / 折半搜索 / 暴搜拿稳基础档"),
    ]
    for i, (k, v) in enumerate(routes):
        yy = 282 + i * 56
        cv.pill(88, yy, 272, yy + 42, k, size=13, fill=C["blue_bg"], outline=C["blue_bd"], text_color=C["blue"])
        cv.arrow(278, yy + 21, 306, yy + 21, color=C["blue"], width=2.5)
        cv.text_left(316, yy, v, size=13.5, fill=C["ink"], bold=True, max_w=258, vcenter_h=42)

    cv.rrect((616, 212, 1136, 524), radius=18, fill=C["red_bg"], outline=C["red_bd"], width=2)
    cv.pill(644, 230, 964, 264, "考场最后 15 分钟防零分红线", size=14.5, fill=C["red"], outline=None, text_color=C["white"])
    reds = [
        "1. freopen 文件名与读写方向严格核对，严禁注释忘删！",
        "2. 静态数组总内存不得超限（如 256MB 约 6e7 个 int）！",
        "3. 用 -Wall -Wextra -fsanitize=address,undefined 编译自测！",
        "4. 多测清空数组用 for(1..n)，严禁每组 memset 整张大表超时！",
    ]
    for i, rd in enumerate(reds):
        yy = 282 + i * 56
        cv.rrect((640, yy, 1112, yy + 44), radius=10, fill=C["white"], outline=C["red_bd"], width=1.4)
        cv.text_left(654, yy, rd, size=13.5, fill=C["ink"], bold=True, max_w=448, vcenter_h=44)
    return cv


@register_diagram("p5_02_hld_centroid")
def diag_p5_02() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 5 · 树上高级算法",
        "重链剖分（树链拍成连续区间）与树上点分治（重心分治）",
        "路径修改 O(log^2 N) / 点分 O(N log N)",
        "重链剖分把任意树路径拆成 <= log N 条连续 DFS 序区间交给线段树；点分治每次找重心砍树保证递归 <= log N 层！",
        "green",
    )
    # Left: HLD Tree -> Continuous DFS array
    cv.rrect((54, 102, 650, 524), radius=18, fill=C["white"], outline=C["blue_bd"], width=2.2)
    cv.pill(116, 120, 588, 154, "1. 重链剖分：优先走重儿子，树链映射到连续下标", size=14.5, fill=C["blue"], outline=None, text_color=C["white"])
    hp = {1: (320, 198), 2: (220, 268), 3: (440, 268), 4: (160, 342), 5: (280, 342), 6: (440, 342)}
    # Heavy edges (thick blue): 1-2, 2-4, 3-6; Light edges (dashed gray): 1-3, 2-5
    for u, v, heavy in [(1, 2, True), (2, 4, True), (1, 3, False), (2, 5, False), (3, 6, True)]:
        if heavy:
            cv.line(hp[u][0], hp[u][1], hp[v][0], hp[v][1], fill=C["blue"], width=5)
        else:
            cv.dashed(hp[u][0], hp[u][1], hp[v][0], hp[v][1], color=C["muted"], width=2.5)
    dfn_lbl = {1: "1(d1)", 2: "2(d2)", 4: "4(d3)", 5: "5(d4)", 3: "3(d5)", 6: "6(d6)"}
    for u, (x, y) in hp.items():
        cv.node(x, y, 24, dfn_lbl[u], fill=C["blue_bg"] if u in (1, 2, 4) else C["green_bg"], outline=C["blue"] if u in (1, 2, 4) else C["green"], text_color=C["ink"], size=11)
    # Mapped DFS array strip
    cv.text_center(352, 404, "DFS 序映射数组（每条重链严格连续！）", size=13.5, fill=C["blue"], bold=True)
    seq = [("1", "blue"), ("2", "blue"), ("4", "blue"), ("5", "amber"), ("3", "green"), ("6", "green")]
    for i, (v, th) in enumerate(seq):
        bx = 96 + i * 86
        bg, bd, fg = THEMES[th]
        cv.rrect((bx, 426, bx + 76, 474), radius=9, fill=bg, outline=fg, width=2.2)
        cv.text_center(bx + 38, 450, f"点 {v}", size=14, fill=fg, bold=True)
        cv.text_center(bx + 38, 492, f"dfn={i+1}", size=11.5, fill=C["muted"], mono=True)

    # Right: Centroid Decomposition
    cv.rrect((678, 102, 1146, 524), radius=18, fill=C["white"], outline=C["green_bd"], width=2.2)
    cv.pill(748, 120, 1076, 154, "2. 树上点分治：选重心砍成小子树", size=14.5, fill=C["green"], outline=None, text_color=C["white"])
    cv.node(912, 246, 32, "重心 G", fill=C["amber"], outline=C["amber_dk"], text_color=C["white"], size=14, mono=False)
    for sx, lbl in [(766, "子树 1\n<= N/2"), (912, "子树 2\n<= N/2"), (1058, "子树 3\n<= N/2")]:
        cv.dashed(912, 278, sx, 340, color=C["red"], width=2.5)
        cv.rrect((sx - 56, 344, sx + 56, 412), radius=12, fill=C["green_bg"], outline=C["green"], width=2)
        cv.wrapped(sx - 50, 354, 100, lbl, size=13, fill=C["green_dk"], bold=True, center=True, line_gap=4)
    cv.rrect((706, 434, 1118, 504), radius=12, fill=C["stage"], outline=C["border_soft"], width=1.4)
    cv.wrapped(720, 444, 384, "统计【经过重心 G 的所有路径】后删去 G，递归分治各子树。因为每块 <= N/2，深度严格 <= log N！", size=13, fill=C["ink"], bold=True, line_gap=5)
    return cv


@register_diagram("p5_04_dp_convex_wqs")
def diag_p5_04() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 5 · 高阶 DP 优化",
        "高阶 DP 三大杀招：斜率优化下凸壳、决策单调性与 WQS 二分",
        "O(N^2) -> O(N) / O(N log V)",
        "斜率优化把转移写成 y = kx + b 用切线扫凸壳；WQS 二分给选段加罚权 -mid 去掉“恰选 k 段”维数限制！",
        "purple",
    )
    # Left: Lower Convex Hull & Tangent line geometry plot
    cv.rrect((54, 102, 620, 524), radius=18, fill=C["white"], outline=C["purple_bd"], width=2.2)
    cv.pill(116, 120, 558, 154, "1. 斜率优化 (CHT)：用斜率 k[i] 的直线从下往上切凸壳", size=14, fill=C["purple"], outline=None, text_color=C["white"])
    # Axes
    ox, oy = 110, 446
    cv.arrow(ox, oy, 574, oy, color=C["ink"], width=2.5)
    cv.arrow(ox, oy, ox, 180, color=C["ink"], width=2.5)
    cv.text_left(554, oy + 10, "X(j)", size=13, fill=C["muted"], bold=True, mono=True)
    cv.text_left(ox + 10, 178, "Y(j)", size=13, fill=C["muted"], bold=True, mono=True)
    # Convex hull points
    hull = [(160, 400), (244, 376), (344, 330), (446, 260), (520, 198)]
    for a, b in zip(hull, hull[1:]):
        cv.line(a[0], a[1], b[0], b[1], fill=C["blue"], width=3.5)
    # Discarded interior point above hull
    cv.circle(280, 290, 9, fill=C["red_bg"], outline=C["red"], width=2)
    cv.text_left(294, 280, "被弹掉的非凸点", size=12, fill=C["red"], bold=True)
    # Tangent line touching hull[2] = (344, 330)
    cv.line(150, 442, 540, 218, fill=C["amber"], width=3)
    cv.pill(362, 344, 542, 374, "切点 = 最小截距 b!", size=12.5, fill=C["amber"], outline=None, text_color=C["white"])
    for idx, (hx, hy) in enumerate(hull):
        is_opt = (idx == 2)
        cv.circle(hx, hy, 10 if is_opt else 7, fill=C["amber"] if is_opt else C["blue"], outline=C["white"], width=2)
    cv.text_center(337, 488, "截距 b = Y(j) - k(i)*X(j) 最小 <=> 切点两侧斜率夹住 k(i)！", size=13.5, fill=C["ink"], bold=True)

    # Right: Quadrangle Inequality & WQS Binary Search
    cv.rrect((648, 102, 1146, 304), radius=18, fill=C["blue_bg"], outline=C["blue_bd"], width=2)
    cv.pill(674, 118, 998, 150, "2. 决策单调性 (四边形不等式)", size=14.5, fill=C["blue"], outline=None, text_color=C["white"])
    cv.text_left(676, 168, "若代价满足交叉 <= 包含 (w(a,c)+w(b,d) <= w(a,d)+w(b,c))：", size=13.5, fill=C["ink"], bold=True, max_w=454)
    cv.text_left(676, 202, "- 最优决策点 p[i] 单调不降: p[1] <= p[2] <= ... <= p[n]！", size=14, fill=C["blue"], bold=True)
    cv.text_left(676, 236, "- 分层转移用【分治 solve(l, r, optL, optR)】O(K N log N)！", size=14, fill=C["ink"], bold=True)
    cv.text_left(676, 266, "- 1D/1D 转移用【单调队列 + 二分拐点】O(N log N)！", size=14, fill=C["ink"], bold=True)

    cv.rrect((648, 324, 1146, 524), radius=18, fill=C["green_bg"], outline=C["green_bd"], width=2)
    cv.pill(674, 340, 1018, 372, "3. WQS 带权二分 (凸函数降维神器)", size=14.5, fill=C["green"], outline=None, text_color=C["white"])
    cv.text_left(676, 390, "场景: 恰选 K 个物品/分 K 段最大收益，且 g(k) 关于 k 为凸函数！", size=13.5, fill=C["ink"], bold=True, max_w=454)
    cv.text_left(676, 424, "- 去掉 K 维限制！每选 1 次额外扣罚金 mid，跑 O(N) 无限制 DP。", size=13.5, fill=C["green_dk"], bold=True, max_w=454)
    cv.text_left(676, 458, "- 二分罚金 mid 让最优段数卡在 K，最后加回 K * mid 还原答案！", size=13.5, fill=C["ink"], bold=True, max_w=454)
    cv.text_left(676, 488, "- 共线防坑: DP 收益相同时固定优先选段数最少(或最多)！", size=13, fill=C["red"], bold=True)
    return cv


@register_diagram("p5_05_sam_suffix")
def diag_p5_05() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 5 · 后缀结构",
        "后缀自动机（SAM：DAG 转移 + Parent 树）与后缀数组 SA",
        "O(N) 线性构树 / O(N log N) SA",
        "SAM 把一个串的所有子串压缩进最多 2N-1 个等价类节点！沿 Parent 树累加 siz 即得子串出现次数！",
        "blue",
    )
    # Left: SAM Dual Structure visual (Blue DAG solid edges + Amber dashed Parent links)
    cv.rrect((54, 102, 668, 524), radius=18, fill=C["white"], outline=C["blue_bd"], width=2.2)
    cv.pill(110, 120, 612, 154, "SAM 双图合一：蓝色字符转移 DAG + 橙色虚线 Parent 树", size=14, fill=C["blue"], outline=None, text_color=C["white"])
    sp = {"0": (132, 314), "1": (272, 232), "2": (428, 232), "3": (576, 314), "4": (350, 398)}
    # DAG transitions (solid blue)
    for u, v, ch in [("0", "1", "a"), ("1", "2", "b"), ("2", "3", "b"), ("0", "4", "b"), ("4", "3", "b")]:
        x1, y1 = sp[u]
        x2, y2 = sp[v]
        dx, dy = x2 - x1, y2 - y1
        d = math.hypot(dx, dy)
        ux, uy = dx / d, dy / d
        cv.arrow(x1 + ux * 28, y1 + uy * 28, x2 - ux * 28, y2 - uy * 28, color=C["blue"], width=3)
        cv.pill((x1 + x2) / 2 - 14, (y1 + y2) / 2 - 12, (x1 + x2) / 2 + 14, (y1 + y2) / 2 + 12, ch, size=12.5, fill=C["blue_bg"], outline=C["blue"], text_color=C["blue"], mono=True)
    # Parent links (dashed amber)
    for u, v in [("1", "0"), ("4", "0"), ("2", "4"), ("3", "4")]:
        x1, y1 = sp[u]
        x2, y2 = sp[v]
        cv.curved_arrow(x1, y1 + 24, (x1 + x2) / 2, (y1 + y2) / 2 + 38, x2, y2 + 24, color=C["amber"], width=2.4)
    lbls = {"0": "根\nlen=0", "1": "{a}\nlen=1", "2": "{ab}\nlen=2", "4": "{b}\nlen=1", "3": "{abb,bb}\nlen=3"}
    for k, (x, y) in sp.items():
        cv.node(x, y, 28, k, fill=C["blue"] if k == "0" else C["white"], outline=C["blue"], text_color=C["white"] if k == "0" else C["ink"], size=16)
        cv.text_center(x, y - 40, lbls[k].replace("\n", " "), size=11.5, fill=C["sub"], bold=True)
    cv.text_center(361, 492, "本质不同子串总数 = sum( len[u] - len[link[u]] )  (线性能求!)", size=14, fill=C["green_dk"], bold=True)

    # Right: SAM vs SA quick decision guide
    cv.rrect((694, 102, 1146, 524), radius=18, fill=C["white"], outline=C["purple_bd"], width=2.2)
    cv.pill(772, 120, 1068, 154, "SAM 与后缀数组 SA 实战对比", size=14.5, fill=C["purple"], outline=None, text_color=C["white"])
    items = [
        ("SAM 核心性质", "每个节点 u 代表一段连续长度的同 endpos 后缀：(len[link[u]], len[u]]。空间开 2*N！", "blue"),
        ("后缀数组 SA + Height", "倍增 O(N log N) 把所有后缀按字典序排好；height[i] = LCP(sa[i], sa[i-1])。", "green"),
        ("任意两后缀 LCP", "LCP(i, j) = min(height[rk[i]+1 .. rk[j]]) -> 接 ST 表 O(1) 极速查询！", "amber"),
    ]
    for i, (h1, desc, th) in enumerate(items):
        yy = 176 + i * 112
        bg, bd, fg = THEMES[th]
        cv.rrect((716, yy, 1124, yy + 98), radius=12, fill=bg, outline=bd, width=1.8)
        cv.text_left(734, yy + 10, h1, size=14.5, fill=fg, bold=True)
        cv.wrapped(734, yy + 38, 376, desc, size=13, fill=C["ink"], bold=True, line_gap=5)
    return cv


@register_diagram("p5_06_linear_basis_gf")
def diag_p5_06() -> StaticCanvas:
    cv = new_diagram_canvas(
        "Phase 5 · 线性基与多项式",
        "异或线性基（高斯消元上三角基底）与多项式 / 生成函数框架",
        "线性基 O(log V) / FFT O(N log N)",
        "线性基用最多 60 个数张成原数组全部异或和空间；多项式 FFT/NTT 用点值表示法把卷积加速到 O(N log N)！",
        "indigo",
    )
    # Left: Upper-triangular XOR Linear Basis matrix visual
    cv.rrect((54, 102, 614, 524), radius=18, fill=C["white"], outline=C["indigo_bd"], width=2.2)
    cv.pill(116, 120, 552, 154, "1. 异或线性基：按最高位 1 排成上三角基底 p[k]", size=14.5, fill=C["indigo"], outline=None, text_color=C["white"])
    rows = [
        ("p[4]", [1, 0, 1, 1, 0]),
        ("p[3]", [0, 1, 0, 1, 1]),
        ("p[2]", [0, 0, 1, 0, 1]),
        ("p[1]", [0, 0, 0, 0, 0]),
        ("p[0]", [0, 0, 0, 0, 1]),
    ]
    for r, (nm, bits) in enumerate(rows):
        ry = 178 + r * 52
        cv.pill(78, ry + 4, 146, ry + 38, nm, size=13.5, fill=C["indigo_bg"], outline=C["indigo_bd"], text_color=C["indigo"], mono=True)
        for c, b in enumerate(bits):
            bx = 166 + c * 82
            is_piv = (r == c and b == 1)
            cv.rrect((bx, ry + 2, bx + 68, ry + 40), radius=8, fill=C["amber"] if is_piv else (C["blue_bg"] if b == 1 else C["gray_bg"]), outline=C["amber_dk"] if is_piv else (C["blue"] if b == 1 else C["border_soft"]), width=2 if is_piv else 1.2)
            cv.text_center(bx + 34, ry + 21, str(b), size=18, fill=C["white"] if is_piv else (C["blue"] if b == 1 else C["faint"]), bold=True, mono=True)
    cv.rrect((78, 444, 590, 504), radius=12, fill=C["dark"], outline=None, width=0)
    cv.text_center(334, 464, "查最大异或和: 从高位往低位贪心 if ((ans ^ p[i]) > ans) ans ^= p[i];", size=12.5, fill=C["sky"], bold=True)
    cv.text_center(334, 488, "插入 x: 从高位扫若第 i 位为 1，无基则 p[i]=x 结束，有基则 x^=p[i]！", size=12, fill=C["emerald_lt"], bold=True)

    # Right: Polynomial FFT/NTT & Generating Functions
    cv.rrect((644, 102, 1146, 524), radius=18, fill=C["white"], outline=C["purple_bd"], width=2.2)
    cv.pill(716, 120, 1074, 154, "2. 生成函数 OGF/EGF 与 FFT/NTT 卷积", size=14.5, fill=C["purple"], outline=None, text_color=C["white"])
    # FFT Pipeline: Coeff -> DFT -> Pointwise Mult -> IDFT -> Coeff
    cv.rrect((672, 174, 1118, 286), radius=14, fill=C["purple_bg"], outline=C["purple_bd"], width=1.8)
    cv.text_center(895, 198, "多项式乘法 O(N log N) 蝶形变换管线", size=14.5, fill=C["purple"], bold=True)
    steps_fft = [("系数表示", "A(x), B(x)"), ("DFT/NTT", "转点值 O(N log N)"), ("点值相乘", "O(N) 逐点乘"), ("IDFT/INTT", "逆变回系数")]
    for i, (t1, t2) in enumerate(steps_fft):
        fx = 684 + i * 108
        cv.rrect((fx, 218, fx + 96, 274), radius=8, fill=C["white"], outline=C["purple"], width=1.6)
        cv.text_center(fx + 48, 236, t1, size=12, fill=C["purple"], bold=True)
        cv.text_center(fx + 48, 258, t2, size=10, fill=C["sub"], bold=True)
        if i < 3:
            cv.arrow(fx + 96, 246, fx + 108, 246, color=C["purple"], width=2)
    gfs = [
        ("普通生成函数 OGF", "F(x) = sum a_n x^n -> 无标号组合计数（背包/分拆数）", "blue"),
        ("指数生成函数 EGF", "F(x) = sum a_n x^n / n! -> 有标号排列计数（乘积自动带 C(n,k)）", "green"),
        ("NTT 黄金模数 998244353", "998244353 = 119 * 2^23 + 1，原根 g = 3，零浮点误差！", "amber"),
    ]
    for i, (k, v, th) in enumerate(gfs):
        yy = 306 + i * 70
        bg, bd, fg = THEMES[th]
        cv.rrect((672, yy, 1118, yy + 58), radius=10, fill=bg, outline=bd, width=1.6)
        cv.text_left(688, yy + 8, k, size=13.5, fill=fg, bold=True)
        cv.text_left(688, yy + 32, v, size=12.5, fill=C["ink"], bold=True, max_w=420)
    return cv


# --- 20 Supplementary Phase 2-5 Architecture Diagrams (for nodes that also have GIFs) ---

EXTRA_DIAGRAM_SPECS: List[Tuple[str, str, str, str, str, str, List[Tuple[str, str, List[str], str]]]] = [
    ("p2_01_struct_custom_sort", "Phase 2 · 排序建模", "结构体建模与自定义比较函数 cmp 规范", "sort O(N log N)", "切记严格弱序规则：相等元素 cmp(a, b) 必须返回 false（严禁写 >= 或 <=）！", "blue", [
        ("1. struct 打包数据", "struct Node { int score, id; };", ["把同一对象的多个属性捆在一起，排序时整体搬家绝不错位。", "支持直接赋值与放入 vector<Node> / priority_queue。"], "blue"),
        ("2. 多关键字 cmp", "if (a.s != b.s) return a.s > b.s;", ["先判主关键字是否不等，不等就直接分出胜负。", "主关键字相等时才比较第二、第三关键字（如学号升序）。"], "green"),
        ("3. 运算符重载/Lambda", "sort(a, a+n, [](auto &x, auto &y){...});", ["C++17 Lambda 写法紧凑，或结构体内部写 bool operator<。", "大数据传参务必加 const Node& 避免反复拷贝超时！"], "purple"),
    ]),
    ("p2_02_stl_containers", "Phase 2 · STL 容器", "竞赛高频 STL 容器选型速查表", "O(1) ~ O(log N)", "写题不造轮子：动态数组 vector、队列 BFS、栈配对、堆取最值、map/set 红黑树有序去重！", "indigo", [
        ("线性容器", "vector / stack / queue / deque", ["vector 动态扩容 O(1) 均摊尾插；deque 两头都能 O(1) 进出。", "stack 后进先出管括号与单调栈；queue 先进先出专管 BFS。"], "blue"),
        ("有序关联容器", "set / map / multiset  O(log N)", ["红黑树自动按 key 升序维护，支持 lower_bound 二分查前驱后继。", "multiset 删除单个元素务必 s.erase(s.find(x))，直接 erase(x) 会全删！"], "green"),
        ("堆与哈希表", "priority_queue / unordered_map", ["priority_queue 默认大根堆；小根堆写 priority_queue<int,vector<int>,greater<int>>。", "unordered_map 期望 O(1)，但在 Codeforces 可能被卡哈希碰撞！"], "amber"),
    ]),
    ("p2_03_elem_number_theory", "Phase 2 · 初等数论", "初等数论四件套：GCD、埃氏/欧拉筛与质因数分解", "O(log N) / O(N)", "辗转相除求最大公约数，lcm 先除后乘防溢出：a / gcd(a, b) * b；欧拉线性筛每合数只筛 1 次！", "green", [
        ("GCD 与 LCM", "gcd(a, b) = gcd(b, a % b)", ["时间复杂度 O(log min(a, b))，C++17 可直接调用 std::gcd。", "防溢出必记：lcm = a / gcd(a, b) * b，切勿先算 a * b！"], "blue"),
        ("埃氏筛与线性筛", "O(N log log N) -> O(N)", ["埃氏筛从 p*p 开始划倍数；欧拉线性筛加 if (i % p == 0) break。", "线性筛保证每个合数只被它的【最小质因子】筛掉一次！"], "green"),
        ("试除法质因数分解", "for (i = 2; i * i <= n; i++)", ["遇到整除就 while (n % i == 0) 除干净，记录指数。", "循环结束后若 n > 1，剩下的 n 本身就是最后一个大质因子！"], "amber"),
    ]),
    ("p2_05_binary_answer", "Phase 2 · 二分答案", "二分答案建模模板：最大化最小值 vs 最小化最大值", "O(N log V)", "看到“最大值最小”或“最小值最大”，90% 是二分答案！关键在于写出 O(N) 贪心 check(mid)！", "blue", [
        ("1. 识别单调性", "可行区 [1..ans] | 不可行区 [ans+1..R]", ["答案越大越容易（或越难），数轴天然分成红蓝两半！", "把棘手的直接构造，降维成简单的是/否判定题 check(mid)。"], "blue"),
        ("2. 两套防死循环模板", "求最大: mid=(l+r+1)/2; l=mid", ["求最大可行值（蓝在左）：mid 向上取整 +1，check 成立令 l = mid。", "求最小可行值（蓝在右）：mid 向下取整，check 成立令 r = mid。"], "amber"),
        ("3. 实数二分防死循环", "for (int it = 0; it < 100; it++)", ["浮点二分别写 while(r - l > eps)，直接固定迭代 100 次零死循环！", "100 次后精度可达 (R-L) / 2^100，远超题目 1e-6 要求！"], "green"),
    ]),
    ("p2_06_divide_merge", "Phase 2 · 分治归并", "分治思想、归并排序与 O(N log N) 逆序对计数", "O(N log N)", "归并排序三步曲：二分拆半 -> 递归排左右 -> 双指针线性合并，右半出列时顺手累加 mid - i + 1 个逆序对！", "indigo", [
        ("1. 分治递归树", "T(N) = 2T(N/2) + O(N)", ["树高 log2(N) 层，每层合并总工作量严格为 O(N)。", "最坏情况下也是稳定 O(N log N)，且相等元素相对顺序不变！"], "blue"),
        ("2. 双指针合并", "if (a[i] <= a[j]) tmp[k++]=a[i++];", ["必须写 <= 才能保证排序稳定性且不误算相等元素的逆序对。", "最后把左右剩余元素扫进 tmp[]，再拷回原数组 a[l..r]。"], "green"),
        ("3. 逆序对神器", "else { tmp[k++]=a[j++]; ans += mid-i+1; }", ["因为左半 [i..mid] 已有序，a[j] < a[i] 意味着它比左边剩下全小！", "注意：N=5e5 时逆序对总数高达 1.25e11，ans 必须开 long long！"], "amber"),
    ]),
    ("p2_10_tree_binary_tree", "Phase 2 · 树与二叉树", "树与二叉树遍历性质及知二求一还原规律", "O(N)", "前序首元素是根、后序末元素是根；中序用来把根两侧切成左子树与右子树！", "green", [
        ("三大 DFS 遍历", "前(根左右) / 中(左根右) / 后(左右根)", ["完全二叉树堆式编号：节点 p 的左儿子 2p、右儿子 2p+1、父亲 p/2。", "N 个节点的树恰好有 N-1 条边，任意两点之间有且仅有 1 条简单路径。"], "blue"),
        ("知二求一还原树", "前序+中序 或 后序+中序 -> 唯一确定", ["前序找根 -> 在中序定位根位置 -> 切分左右子树长度递归！", "注意：只给前序和后序无法唯一确定一棵二叉树！"], "green"),
        ("满/完全二叉树公式", "深度 k 最多 2^k - 1 个节点", ["叶子节点数 n0 = 度为 2 的节点数 n2 + 1（初赛高频必考！）。", "层序遍历直接用 queue 按 BFS 顺序逐层访问。"], "purple"),
    ]),
    ("p2_11_graph_storage_traversal", "Phase 2 · 图论基础", "图的三种存法对比与 DFS/BFS 遍历框架", "O(V + E)", "竞赛 95% 图题用 vector<Edge> adj[N] 邻接表或链式前向星存图；稠密小图 (N<=500) 才用邻接矩阵！", "blue", [
        ("邻接矩阵 g[u][v]", "空间 O(V^2) | 查边 O(1)", ["优点：写起来极简，Floyd 最短路标配。", "缺点：N=10^5 时 10^10 空间直接 MLE 爆内存！"], "red"),
        ("vector 邻接表", "空间 O(V + E) | 极简推荐", ["vector<pair<int,int>> adj[N] 存终点与边权，无向图正反各存一条。", "现代竞赛最推荐写法，缓存友好且不易写错下标！"], "green"),
        ("链式前向星", "head[] + nxt[] + to[] + w[]", ["静态数组模拟链表，网络流中 e 与 e^1 互为反向边极方便！", "注意：边数数组需开 2 * M（无向图）且 head 初始化 -1。"], "purple"),
    ]),
    ("p3_02_monotonic_ds", "Phase 3 · 单调结构", "单调栈与单调队列：每个元素最多进出 1 次的 O(N) 魔法", "均摊 O(N)", "口诀：单调栈找【左右首个更大/更小值】，单调队列维护【固定窗口滑动最值】！", "purple", [
        ("单调栈模板", "while (!st.empty() && a[st.top()] < a[i])", ["栈中一般存【下标】而不是数值，方便同时算值与距离！", "经典应用：直方图最大矩形面积、每日温度、视野总和。"], "purple"),
        ("单调队列模板", "队头踢过期 + 队尾踢更劣", ["用 deque 同时操作两端：先弹超出 [i-k+1, i] 窗口的队头。", "再从队尾弹出不如当前元素优的旧候选，队头永远是当前窗口最值！"], "blue"),
        ("为何严格 O(N)?", "势能分析: 总 push = N, 总 pop <= N", ["虽然 for 里套着 while，但每个元素一生只入队 1 次、出队最多 1 次。", "所以总操作次数严格 <= 2N，绝不会退化成 O(N^2)！"], "green"),
    ]),
    ("p3_03_sparse_table", "Phase 3 · ST 表", "ST 表倍增架构：静态可重复贡献区间 O(1) 查询", "预 O(N log N) / 查 O(1)", "适用运算必须满足 f(x, x) = x（max/min/gcd/按位与/按位或）；预处理外层枚举 k，内层枚举 i！", "blue", [
        ("倍增状态定义", "st[i][k] = 区间 [i, i + 2^k - 1] 最值", ["长度永远是 2 的幂次，由两半 [i..i+2^(k-1)-1] 与后半拼出。", "数组第二维开 20 足够覆盖 N <= 10^6 (2^20 > 10^6)。"], "blue"),
        ("O(1) 重叠查询", "k = lg[r - l + 1]; max(st[l][k], st[r-(1<<k)+1][k])", ["预先递推好 lg[i] = lg[i>>1] + 1，避免每次调浮点 log2 拖慢速度。", "两段长 2^k 的区间中间重叠，取 max/min/gcd 结果完全不变！"], "green"),
        ("选型边界提醒", "静态不变 -> ST 表 | 有修改 -> 线段树", ["不支持单点/区间修改（修改要重构）。", "区间和不支持重叠（会重复加中间段），区间和请用前缀和/BIT！"], "amber"),
    ]),
    ("p3_04_fenwick_bit", "Phase 3 · 树状数组", "树状数组（BIT）架构：4 行代码征服动态前缀和与逆序对", "O(log N) / 极小常数", "lowbit(x) = x & (-x)；单点加向上跳 i += lowbit(i)，查前缀向下跳 i -= lowbit(i)，切记下标从 1 开始！", "green", [
        ("lowbit 几何意义", "c[i] 管辖 [i - lowbit(i) + 1 .. i]", ["i 末尾有 k 个零，c[i] 就管辖长度为 2^k 的一段区间。", "严禁传入 i = 0，因为 lowbit(0) = 0 会立刻导致死循环！"], "blue"),
        ("差分 + BIT 进阶", "区间修改 + 单点查 / 双 BIT 区间和", ["在差分数组上建树状数组，区间加 [l,r]+v 只需 add(l, v) 与 add(r+1, -v)！", "维护 d[i] 与 i*d[i] 两个 BIT，可 10 行实现区间加 + 区间和！"], "green"),
        ("权值 BIT 秒逆序对", "离散化 -> 倒序插入 -> query(rk-1)", ["统计右边比自己小的数个数，代码比归并更短、常数比线段树小 5 倍！", "还能在 BIT 上直接倍增 O(log N) 查全局第 k 小！"], "amber"),
    ]),
    ("p3_06_topo_dag", "Phase 3 · 拓扑与 DAG", "有向无环图（DAG）拓扑排序与 DAG 上动态规划", "O(V + E)", "DAG 天然无环，按拓扑序转移就是最自然的动态规划！同时拓扑排序是判有向图有无环的最快方法！", "green", [
        ("Kahn 队列算法", "入度为 0 入队 -> 删出边 -> --in[v]", ["若要求字典序最小的拓扑序，把普通 queue 换成小根堆 priority_queue！", "结束时若出队点数 < N，说明剩余点里必然存在有向环！"], "blue"),
        ("DAG 最长路 / 计数", "dp[v] = max(dp[v], dp[u] + w)", ["每弹出点 u 立刻向所有出边邻点 v 刷表转移。", "拓扑序保证了更新 v 时，所有指向 v 的前驱 u 早已全部算完！"], "green"),
        ("与 Tarjan 联用", "任意有向图 -> 缩点成 DAG -> 拓扑 DP", ["带环有向图先用 Tarjan 把每个强连通分量缩成 1 个超级点。", "缩完点的新图必为 DAG，立刻接上拓扑排序 DP 拿满分！"], "purple"),
    ]),
    ("p3_08_mst", "Phase 3 · 最小生成树", "最小生成树体系：Kruskal、Prim 与最大边权最小瓶颈路", "O(M log M)", "稀疏图无脑 Kruskal（排边+并查集）；稠密完全图 (M ~ N^2) 选朴素 Prim O(N^2)！", "green", [
        ("Kruskal 算法", "按边权排序 + 并查集判环 O(M log M)", ["代码极简且天然适合所有边表题目，选满 n - 1 条边即连通。", "若扫完所有边仍不足 n - 1 条，说明原图不连通无生成树！"], "green"),
        ("Prim 算法", "维护到已选集合的最小距 O(N^2)", ["类似 Dijkstra，但更新的是边权 w(u,v) 而非起点累计距离！", "平面完全图 (N<=5000, M=2.5e7) 存不下边时，Prim 唯一正解！"], "blue"),
        ("瓶颈路与次小生成树", "两点路径最大边权最小 = MST 唯一路径!", ["最小生成树同时也是最小瓶颈生成树（货车运输经典结论）。", "严格次小生成树：枚举每条非树边，替换树上路径最大/次大边！"], "purple"),
    ]),
    ("p3_09_tree_lca_diff", "Phase 3 · 树上核心", "树上四大武器：树直径、树重心、倍增 LCA 与树上差分", "O(N log N) / O(log N)", "树上点差分 u+, v+, lca-, fa[lca]-；边差分 u+, v+, 2*lca-；一次 DFS 子树求和还原全部覆盖次数！", "indigo", [
        ("树直径与重心", "两遍 DFS 求直径 (正权) / DP 通用", ["任意点出发找最远点 A，再从 A 找最远点 B，AB 即为树直径！", "树重心性质：删去重心后最大连通块 <= N/2，且到所有点距离和最小！"], "blue"),
        ("倍增 LCA 跳表", "fa[u][k] = fa[fa[u][k-1]][k-1]", ["预处理 O(N log N)，每次查 LCA(u,v) 先拉平深度再同步跳 O(log N)。", "路径长度公式：dist(u, v) = dep[u] + dep[v] - 2 * dep[lca]！"], "indigo"),
        ("树上差分 (点/边)", "点差分: d[u]++,d[v]++,d[l]--,d[fa[l]]--", ["把树上路径 (u->v) 统一 +1 修改压缩成 O(1) 改 4 个点！", "边差分下放给深端点: d[u]++, d[v]++, d[lca]-=2；最后 DFS 汇总子树！"], "green"),
    ]),
    ("p3_10_tarjan_scc_bcc", "Phase 3 · Tarjan 连通", "Tarjan 体系：强连通缩点 SCC、割点与桥 (BCC)", "O(V + E)", "有向图求 SCC 靠栈与 in_stack；无向图求割点判 low[v] >= dfn[u]，求桥（割边）判 low[v] > dfn[u]！", "purple", [
        ("有向图 SCC 缩点", "dfn[u] == low[u] -> 弹栈缩点", ["非树边更新 low[u] 前必须确认 v 仍在栈中 (in_stack[v] == 1)！", "缩完点的新图天然无环 (DAG)，直接做拓扑 DP 或统计出入度！"], "purple"),
        ("无向图割点判断", "low[v] >= dfn[u] (根节点需 >=2 儿子)", ["若子树 v 无法绕过 u 回到更早祖先，则删掉 u 会导致图分裂！", "切记对根节点特判：只有 DFS 树上子树个数 >= 2 才是割点！"], "amber"),
        ("无向图割边 (桥)", "low[v] > dfn[u] (严格大于!)", ["注意有重边时不能只判 v == parent，要按【边的编号 ^ 1】防走回头路！", "删去所有桥后剩下的各连通块就是【边双连通分量 e-BCC】！"], "blue"),
    ]),
    ("p3_11_interval_dp", "Phase 3 · 区间 DP", "区间 DP 结构与破环成链技巧", "O(N^3)", "外层枚举长度 len=2..n，中层枚举左端点 l，内层枚举切点 k；环形问题一律复制数组成 2N 拆链！", "amber", [
        ("标准转移框架", "dp[l][r] = min(dp[l][k] + dp[k+1][r]) + w", ["为什么外层必须按 len 递增？确保左右两个更短子区间早已算好！", "初始化：单点 dp[i][i] = 0 (或初始权)，其余设 INF 防污染 min。"], "amber"),
        ("破环成链大法", "复制 a[i+n] = a[i]，扫 1..2n", ["环形石子合并/能量项链：复制一倍接在后面，跑一遍长度 <= n 的区间 DP。", "最后答案取 min{ dp[i][i + n - 1] | 1 <= i <= n }！"], "green"),
        ("回文/两端扩展型", "if (s[l] == s[r]) dp[l][r] = dp[l+1][r-1]", ["另一类区间 DP 从区间两端收缩转移（如最长回文子序列）。", "注意检查边界 len=2 时 l+1 > r-1 的初值是否合法为 0！"], "blue"),
    ]),
    ("p3_12_tree_reroot_dp", "Phase 3 · 树形与换根 DP", "树形 DP、树上背包与二次扫描换根 DP", "O(N) / O(N*M)", "普通树形 DP 一次后序 DFS 搞定；需要“以每个点为根求答案”时，用二次扫描换根 DP O(N) 秒杀！", "green", [
        ("基础树形 DP", "后序遍历: 先 dfs(v) 再汇总给 u", ["常见状态：dp[u][0/1]（选或不选 u）、dp[u][k]（子树内选 k 个）。", "树上背包枚举体积时用上下界优化 (min(siz[u], M)) 可降至 O(NM)！"], "green"),
        ("换根 DP (二次扫描)", "第 1 遍算根 1 -> 第 2 遍从 u 推给儿子 v", ["第 1 遍 DFS：算出子树大小 siz[u] 与以 1 为根的答案 ans[1]。", "第 2 遍 DFS：根从 u 移到儿子 v，v 子树全近 1 步、外部全远 1 步：ans[v]=ans[u]-siz[v]+(n-siz[v])！"], "blue"),
        ("避坑提醒", "无向树遍历务必传 fa 防止死循环!", ["void dfs(int u, int fa) { for (int v : adj[u]) if (v != fa) ... }", "若转移含前缀/后缀积防除 0，预先维护每个节点儿子的前后缀数组！"], "amber"),
    ]),
    ("p3_13_bitmask_dp", "Phase 3 · 状压 DP", "状态压缩 DP 与高效子集枚举技巧", "O(N^2 * 2^N) / O(3^N)", "看到 N <= 20 立刻联想到状压 DP！把集合压成二进制整数 mask，子集枚举 for(sub=S; sub; sub=(sub-1)&S) 总和仅 O(3^N)！", "purple", [
        ("位运算状态工具", "查位 (S>>i)&1 | 置位 S|(1<<i)", ["全集是 (1 << n) - 1；切记位运算优先级极低，外面永远套括号！", "适用规模：N <= 20 (2^20 约 10^6)，或棋盘轮廓线宽 M <= 12。"], "purple"),
        ("两类高频状压", "集合 TSP / 棋盘按行铺砖", ["哈密顿路径 dp[mask][u]：记录走过的点集 mask 与当前落脚点 u。", "棋盘摆放 (如互不侵犯国王)：先预处理所有行内合法状态，再逐行转移！"], "blue"),
        ("3^N 子集枚举黑科技", "for (int s = mask; s; s = (s-1) & mask)", ["只遍历 mask 真正包含的二进制子集，不浪费哪怕 1 次判断！", "所有 2^N 个状态的子集个数之和严格等于 (1+2)^N = 3^N (N<=15 秒过)！"], "green"),
    ]),
    ("p4_01_segtree_advanced", "Phase 4 · 线段树进阶", "线段树进阶三绝技：动态开点、线段树合并与扫描线", "O(N log V)", "值域 10^9 开不下 4V 数组？用动态开点随用随建！树上子树统计用线段树合并均摊 O(N log N)！", "indigo", [
        ("1. 动态开点线段树", "ls[p], rs[p] 代替 p<<1, p<<1|1", ["只在真正访问到的节点才 ++tot 分配编号，空间复杂度 O(Q log V)。", "每次修改须按引用传根 void update(int &p, l, r, ...)。"], "blue"),
        ("2. 线段树合并", "if (!a || !b) return a + b;", ["把两棵同结构值域线段树同步递归合并：某边为空直接返回另一边！", "势能证明：每合并一次重节点必少一个节点，总复杂度严格 O(N log N)！"], "green"),
        ("3. 扫描线求面积并", "按 x 排序入边(+1) / 出边(-1)", ["把矩形拆成左右两条竖线，离散化 y 坐标后在线段树上维护 cnt 与 len。", "因为成对出现 +1/-1，父节点无需 pushdown，仅凭 cnt > 0 即可 pushup！"], "purple"),
    ]),
    ("p4_07_string_kmp_ac", "Phase 4 · 字符串进阶", "字符串三大线性神器：KMP、Manacher 与 AC 自动机", "O(N + M)", "单模式匹配 KMP、最长回文 Manacher、多模式同时匹配 AC 自动机（Trie + Fail 失配指针）！", "green", [
        ("1. KMP 前缀函数", "next[i] = 最长相等真前后缀长度", ["失配时 j 沿 next 链回跳，文本指针 i 永不后退，严格 O(N + M)。", "最小周期定理：若 len % (len - next[len]) == 0，则最小循环节即 len - next[len]！"], "blue"),
        ("2. Manacher 回文 O(N)", "插入 '#' 统一奇偶回文 + 维护最右边界 R", ["利用已知最右回文对称性直接复用半径 p[2*C - i]，再暴力向右扩。", "右端点 R 只增不减，总扩展次数 <= N，轻松 O(N) 求全部回文半径！"], "purple"),
        ("3. AC 自动机 (多模式)", "Trie 树 + BFS 建 Fail 指针 (Trie 图)", ["把所有模式串插入一棵 Trie，BFS 构建失配跳转指针 fail[v] = ch[fail[u]][c]。", "进阶防超时：不在匹配时暴力跳 fail 链，而是建 Fail 树最后一次拓扑汇总！"], "green"),
    ]),
    ("p5_01_bst_persistent", "Phase 5 · 平衡树与主席树", "无旋 Treap（FHQ-Treap）与可持久化主席树架构", "O(log N) 空间/时间", "FHQ-Treap 仅靠 split + merge 两大原子操作支持区间翻转；主席树借前缀差分秒杀静态区间第 k 小！", "amber", [
        ("1. FHQ-Treap (无旋)", "只靠 split (分裂) 与 merge (合并)", ["不用写头疼的左旋右旋！维护 BST 性质 + 随机堆优先级保证树高 O(log N)。", "按大小分裂 split_sz 可直接实现文艺平衡树区间翻转（挂 rev 懒标记）！"], "blue"),
        ("2. 主席树 (历史版本)", "tr[rt] = tr[pre]; 仅新建 O(log N) 链", ["每个前缀 [1..i] 对应一棵权值线段树根 root[i]，共享未改旧子树。", "区间 [l, r] 内的值域计数 = 树 root[r] 减去 树 root[l - 1]！"], "amber"),
        ("3. 在线查区间第 k 小", "lcnt = cnt(R.ls) - cnt(L.ls)", ["同步在 root[r] 和 root[l-1] 两棵树上二分：k <= lcnt 往左走，否则 k -= lcnt 往右走！", "注意内存池需开 N * 25 ~ 35 倍节点，值域大时先离散化！"], "green"),
    ]),
]

for _spec in EXTRA_DIAGRAM_SPECS:
    _nc, _bg, _tt, _cx, _tk, _th, _pl = _spec
    DIAGRAM_BUILDERS[_nc] = (lambda b=_bg, t=_tt, c=_cx, k=_tk, th=_th, p=_pl: _draw_three_pillars_diagram(b, t, c, k, th, p))


# ===========================================================================
# PART 6: MANIFEST GENERATOR & CLI RUNNER
# ===========================================================================

def load_all_68_nodes() -> List[Dict[str, Any]]:
    with open(COURSEWARE_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data["lessons"]


def build_manifest() -> Dict[str, Any]:
    lessons = load_all_68_nodes()
    nodes_map: Dict[str, Dict[str, Any]] = {}
    counts = {"concept": 0, "anim": 0, "diagram": 0, "total_files": 0, "covered_nodes": 0}

    for item in lessons:
        nc = item["node_code"]
        entry: Dict[str, Any] = {
            "node_code": nc,
            "phase": item.get("phase"),
            "title": item.get("title"),
            "concept_url": None,
            "anim_url": None,
            "diagram_url": None,
            "files": [],
        }
        c_file = f"{nc}_concept.jpg"
        a_file = f"{nc}_anim.gif"
        d_file = f"{nc}_diagram.png"
        if (OUT_DIR / c_file).exists():
            entry["concept_url"] = f"{WEB_PREFIX}/{c_file}"
            entry["files"].append(c_file)
            counts["concept"] += 1
        if (OUT_DIR / a_file).exists():
            entry["anim_url"] = f"{WEB_PREFIX}/{a_file}"
            entry["files"].append(a_file)
            counts["anim"] += 1
        if (OUT_DIR / d_file).exists():
            entry["diagram_url"] = f"{WEB_PREFIX}/{d_file}"
            entry["files"].append(d_file)
            counts["diagram"] += 1
        if entry["files"]:
            counts["covered_nodes"] += 1
        counts["total_files"] += len(entry["files"])
        nodes_map[nc] = entry

    manifest = {
        "version": "v6.0",
        "web_prefix": WEB_PREFIX,
        "summary": counts,
        "nodes": nodes_map,
    }
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Generate V6 OI handout visual media assets")
    parser.add_argument("--only", nargs="*", help="Only generate for specified node_code prefixes (e.g. p0_01 p2_09)")
    parser.add_argument("--type", choices=["all", "gif", "concept", "diagram"], default="all")
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    def matches(nc: str) -> bool:
        if not args.only:
            return True
        return any(nc.startswith(p) for p in args.only)

    gif_stats: List[Tuple[str, float, int]] = []
    concept_stats: List[Tuple[str, float]] = []
    diagram_stats: List[Tuple[str, float]] = []

    # 1. Animated GIFs
    if args.type in ("all", "gif"):
        for nc, fn in sorted(GIF_ANIMATORS.items()):
            if not matches(nc):
                continue
            fname = f"{nc}_anim.gif"
            if fname in COORDINATOR_LOCKED_FILES:
                continue
            out_path = OUT_DIR / fname
            if args.skip_existing and out_path.exists():
                continue
            frames, durs = fn()
            kb = save_gif(frames, durs, out_path, min_kb=80.0, max_kb=320.0)
            gif_stats.append((fname, kb, len(frames)))
            print(f"[GIF] {fname:42s} {kb:6.1f} KB  ({len(frames):2d} frames)", flush=True)

    # 2. Concept Infographics (.jpg)
    if args.type in ("all", "concept"):
        for nc, fn in sorted(CONCEPT_BUILDERS.items()):
            if not matches(nc):
                continue
            fname = f"{nc}_concept.jpg"
            if fname in COORDINATOR_LOCKED_FILES:
                continue
            out_path = OUT_DIR / fname
            if args.skip_existing and out_path.exists():
                continue
            cv = fn()
            kb = cv.save_jpg(out_path, quality=92)
            concept_stats.append((fname, kb))
            print(f"[JPG] {fname:42s} {kb:6.1f} KB", flush=True)

    # 3. Algorithm Architecture Diagrams (.png)
    if args.type in ("all", "diagram"):
        for nc, fn in sorted(DIAGRAM_BUILDERS.items()):
            if not matches(nc):
                continue
            fname = f"{nc}_diagram.png"
            out_path = OUT_DIR / fname
            if args.skip_existing and out_path.exists():
                continue
            cv = fn()
            kb = cv.save_png(out_path)
            diagram_stats.append((fname, kb))
            print(f"[PNG] {fname:42s} {kb:6.1f} KB", flush=True)

    manifest = build_manifest()
    dt = time.time() - t0
    print("\n=== V6 HANDOUT MEDIA GENERATION SUMMARY ===")
    print(f"Elapsed: {dt:.1f}s")
    print(f"Manifest summary: {json.dumps(manifest['summary'], ensure_ascii=False)}")
    if gif_stats:
        min_g = min(gif_stats, key=lambda x: x[1])
        max_g = max(gif_stats, key=lambda x: x[1])
        over = [x for x in gif_stats if x[1] > 320.0]
        under = [x for x in gif_stats if x[1] < 80.0]
        print(f"Generated GIFs: {len(gif_stats)} | min={min_g[1]:.1f}KB ({min_g[0]}) | max={max_g[1]:.1f}KB ({max_g[0]})")
        print(f"Size guard (>320KB): {len(over)} | (<80KB): {len(under)}")
        if over:
            print("  OVERSIZED:", over)
        if under:
            print("  UNDERSIZED:", under)


if __name__ == "__main__":
    main()
