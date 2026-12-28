"""V5.2 Lightweight Server-Side 1080p MP4 Exporter (Pillow + FFmpeg, ZERO Chromium).

Designed strictly for 2 vCPU / 1.7 GiB RAM production hosts:
- Global asyncio.Semaphore(1) concurrency cap (no concurrent ffmpeg CPU/RAM spikes).
- Deterministic content-hash cache in UPLOAD_ROOT/videos/vibe/.
- Automatic 500 MB LRU disk cleanup before storing new exports.
- Crisp 1920x1080 dark-slate classroom frame rendering aligned 100% with the exact
  V5.2 Vibe JSON schema (`vibe_samples_2.json` / `vibe_scripts_68_v5.json`) for all
  6 scene types:
    title_intro, concept_visual (pipeline / compare), array_dryrun,
    code_walkthrough, pitfall_fix, summary_close.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.core.config import get_settings

VIDEO_WIDTH = 1920
VIDEO_HEIGHT = 1080
MAX_VIDEO_CACHE_BYTES = 500 * 1024 * 1024  # 500 MB LRU cap
MAX_STORED_JOBS = 200

# Color palette (clean dark slate optimized for classroom projectors)
BG_MAIN = (11, 18, 32)
BG_CARD = (17, 28, 49)
BG_CARD_ALT = (23, 37, 64)
BG_DIMMED = (14, 21, 35)
BG_SUBTITLE = (9, 14, 26)
BORDER_SUBTLE = (38, 56, 86)
BORDER_DIMMED = (28, 40, 62)
TEXT_PRIMARY = (248, 250, 252)
TEXT_SECONDARY = (203, 213, 225)
TEXT_MUTED = (148, 163, 184)
TEXT_DIMMED = (71, 85, 105)
ACCENT_SKY = (56, 189, 248)
ACCENT_BLUE = (59, 130, 246)
ACCENT_EMERALD = (52, 211, 153)
ACCENT_AMBER = (251, 191, 36)
ACCENT_ROSE = (251, 113, 133)
ACCENT_VIOLET = (167, 139, 250)

_EXPORT_SEM = asyncio.Semaphore(1)
_EXPORT_JOBS: dict[str, dict[str, Any]] = {}
_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()

_CJK_REGULAR_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
)
_CJK_BOLD_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
)
_MONO_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/msyh.ttc",
)
_MONO_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "C:/Windows/Fonts/consolab.ttf",
    "C:/Windows/Fonts/consola.ttf",
)

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}
_STEP_PREFIX_RE = re.compile(r"^[①②③④⑤⑥⑦⑧⑨⑩]\s*")


def _find_first_existing(candidates: tuple[str, ...]) -> str | None:
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _get_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (kind, size)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached

    if kind == "bold":
        path = _find_first_existing(_CJK_BOLD_CANDIDATES) or _find_first_existing(_CJK_REGULAR_CANDIDATES)
    elif kind == "mono":
        path = _find_first_existing(_MONO_REGULAR_CANDIDATES) or _find_first_existing(_CJK_REGULAR_CANDIDATES)
    elif kind == "mono_bold":
        path = _find_first_existing(_MONO_BOLD_CANDIDATES) or _find_first_existing(_MONO_REGULAR_CANDIDATES)
    else:
        path = _find_first_existing(_CJK_REGULAR_CANDIDATES)

    font: ImageFont.FreeTypeFont | ImageFont.ImageFont
    if path:
        try:
            font = ImageFont.truetype(path, size=size)
        except Exception:
            font = ImageFont.load_default()
    else:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _has_non_ascii(text: str) -> bool:
    return any(ord(ch) > 127 for ch in text)


def _font_for_text(kind: str, size: int, text: str) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Use monospace for pure ASCII, and seamlessly switch to CJK font when CJK/fullwidth chars appear."""
    if kind in ("mono", "mono_bold") and _has_non_ascii(text):
        return _get_font("bold" if kind == "mono_bold" else "regular", size)
    return _get_font(kind, size)


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: Any) -> float:
    if not text:
        return 0.0
    try:
        box = draw.textbbox((0, 0), text, font=font)
        return float(box[2] - box[0])
    except Exception:
        return float(len(text) * 16)


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: Any,
    max_width: int,
    max_lines: int = 4,
) -> list[str]:
    """CJK-aware greedy line wrapper for crisp slide cards and subtitles."""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if not cleaned:
        return []
    lines: list[str] = []
    cur = ""
    for ch in cleaned:
        trial = cur + ch
        if _text_width(draw, trial, font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur.strip())
            cur = ch.lstrip()
            if len(lines) >= max_lines - 1:
                break
    if cur:
        if len(lines) == max_lines - 1:
            rem_idx = sum(len(x) for x in lines)
            tail = cleaned[rem_idx:].strip() if rem_idx < len(cleaned) else cur
            if _text_width(draw, tail, font) > max_width:
                while len(tail) > 1 and _text_width(draw, tail + "…", font) > max_width:
                    tail = tail[:-1]
                tail = tail + "…"
            lines.append(tail)
        else:
            lines.append(cur.strip())
    return lines[:max_lines]


def _draw_rounded_card(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    fill: tuple[int, int, int] = BG_CARD,
    outline: tuple[int, int, int] = BORDER_SUBTLE,
    radius: int = 20,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _draw_step_ribbon(
    draw: ImageDraw.ImageDraw,
    steps: list[str],
    active_step: int,
    stage_label: str,
    node_code: str,
) -> None:
    """Top 4-Step Progress Ribbon (①②③④) without duplicating existing circled numerals."""
    draw.rectangle((0, 0, VIDEO_WIDTH, 96), fill=(13, 22, 39))
    draw.line((0, 96, VIDEO_WIDTH, 96), fill=BORDER_SUBTLE, width=2)

    badge_font = _get_font("bold", 22)
    step_font = _get_font("bold", 22)
    step_muted_font = _get_font("regular", 21)

    display_steps = [str(s) for s in (steps or ["① 是什么", "② 怎么写", "③ 看例子", "④ 避坑"])[:4]]
    x = 56
    nums = ["①", "②", "③", "④"]
    for idx, raw_label in enumerate(display_steps):
        lbl = raw_label.strip()
        if _STEP_PREFIX_RE.match(lbl):
            short_lbl = lbl[:16]
        else:
            short_lbl = f"{nums[idx]} {lbl[:14]}"
        is_active = idx == active_step
        is_done = idx < active_step
        fnt = step_font if is_active else step_muted_font
        w = int(_text_width(draw, short_lbl, fnt)) + 40
        fill = (24, 58, 96) if is_active else ((18, 44, 42) if is_done else (20, 31, 52))
        outline = ACCENT_SKY if is_active else (ACCENT_EMERALD if is_done else BORDER_SUBTLE)
        txt_col = TEXT_PRIMARY if is_active else (ACCENT_EMERALD if is_done else TEXT_MUTED)
        _draw_rounded_card(draw, (x, 22, x + w, 74), fill=fill, outline=outline, radius=24, width=2)
        draw.text((x + 20, 34), short_lbl, font=fnt, fill=txt_col)
        x += w + 16
        if x > 1420:
            break

    right_txt = stage_label or node_code
    if right_txt:
        rw = int(_text_width(draw, right_txt, badge_font)) + 44
        rx1 = max(1450, VIDEO_WIDTH - 56 - rw)
        _draw_rounded_card(
            draw,
            (rx1, 22, VIDEO_WIDTH - 56, 74),
            fill=(26, 39, 68),
            outline=ACCENT_VIOLET,
            radius=20,
            width=2,
        )
        draw.text((rx1 + 22, 34), right_txt, font=badge_font, fill=ACCENT_VIOLET)


def _draw_subtitle_bar(draw: ImageDraw.ImageDraw, subtitle: str, chapter_title: str) -> None:
    """High-contrast bottom subtitle bar readable from the back row of a classroom."""
    _draw_rounded_card(
        draw,
        (56, 902, VIDEO_WIDTH - 56, 1044),
        fill=BG_SUBTITLE,
        outline=(44, 70, 112),
        radius=20,
        width=2,
    )
    if chapter_title:
        cf = _get_font("bold", 20)
        draw.text((88, 916), f"> {chapter_title}", font=cf, fill=ACCENT_SKY)
    sub_font = _get_font("bold", 32)
    lines = _wrap_text(
        draw,
        subtitle or chapter_title or "智竞学堂 OI 精学微课",
        sub_font,
        VIDEO_WIDTH - 190,
        max_lines=2,
    )
    y = 948 if chapter_title else 938
    for line in lines:
        draw.text((88, y), line, font=sub_font, fill=TEXT_PRIMARY)
        y += 42


def _draw_caption_strip(
    draw: ImageDraw.ImageDraw,
    caption: str,
    *,
    y1: int = 786,
    y2: int = 868,
    accent: tuple[int, int, int] = ACCENT_SKY,
) -> None:
    if not caption:
        return
    _draw_rounded_card(draw, (88, y1, VIDEO_WIDTH - 88, y2), fill=BG_CARD_ALT, outline=accent, radius=18, width=2)
    draw.text((124, y1 + 24), f">  {caption[:74]}", font=_get_font("bold", 28), fill=TEXT_PRIMARY)


def _draw_title_intro(
    draw: ImageDraw.ImageDraw,
    script: dict[str, Any],
    scene: dict[str, Any],
    beat: dict[str, Any],
) -> None:
    """V5.2 `title_intro`: reads visual.{badge, headline, subtitle, hooks/bullets} & focus.reveal."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    reveal = str(focus.get("reveal") or "all").lower()

    badge = str(vis.get("badge") or script.get("stage_label") or "OI 竞赛精讲")
    headline = str(vis.get("headline") or vis.get("title") or script.get("title") or scene.get("chapter_title") or "OI 精学微课")
    subtitle = str(vis.get("subtitle") or vis.get("tagline") or "")
    hooks = vis.get("hooks") or vis.get("bullets") or vis.get("highlights") or []
    if isinstance(hooks, str):
        hooks = [hooks]
    if not hooks and reveal == "all" and script.get("steps"):
        hooks = [str(s) for s in script.get("steps", [])[:4]]

    _draw_rounded_card(draw, (88, 150, VIDEO_WIDTH - 88, 860), fill=BG_CARD, outline=ACCENT_SKY, radius=28, width=3)
    draw.rectangle((88, 150, 108, 860), fill=ACCENT_SKY)

    badge_font = _get_font("bold", 28)
    title_font = _get_font("bold", 66)
    sub_font = _get_font("regular", 34)
    body_font = _get_font("bold", 28)

    bw = int(_text_width(draw, badge, badge_font)) + 48
    _draw_rounded_card(draw, (156, 200, min(VIDEO_WIDTH - 156, 156 + bw), 258), fill=(24, 52, 88), outline=ACCENT_SKY, radius=18, width=2)
    draw.text((180, 212), badge, font=badge_font, fill=ACCENT_SKY)

    y = 296
    for ln in _wrap_text(draw, headline, title_font, 1580, max_lines=2):
        draw.text((156, y), ln, font=title_font, fill=TEXT_PRIMARY)
        y += 88

    if subtitle and reveal != "badge_only":
        for ln in _wrap_text(draw, subtitle, sub_font, 1580, max_lines=2):
            draw.text((156, y + 14), ln, font=sub_font, fill=TEXT_SECONDARY)
            y += 52

    # Show 4-step pills horizontally when reveal == "all"
    if reveal != "badge" and hooks:
        pill_y = max(y + 52, 600)
        n = min(4, len(hooks))
        gap = 24
        avail = VIDEO_WIDTH - 312
        pw = (avail - gap * (n - 1)) // max(1, n)
        for idx, hk in enumerate(hooks[:4]):
            px1 = 156 + idx * (pw + gap)
            px2 = px1 + pw
            _draw_rounded_card(
                draw,
                (px1, pill_y, px2, pill_y + 116),
                fill=BG_CARD_ALT,
                outline=ACCENT_SKY if idx == 0 else BORDER_SUBTLE,
                radius=18,
                width=2,
            )
            ty = pill_y + 26
            for ln in _wrap_text(draw, str(hk), body_font, pw - 36, max_lines=2):
                draw.text((px1 + 18, ty), ln, font=body_font, fill=TEXT_PRIMARY)
                ty += 38


def _draw_concept_visual(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.2 `concept_visual`: supports exact `compare.{left,right}` + `pipeline.nodes` + `focus.{highlight_side, active_node_id, caption}`."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    cmp_obj = vis.get("compare") if isinstance(vis.get("compare"), dict) else None
    mode = str(vis.get("mode") or ("compare" if (cmp_obj or (vis.get("left") and vis.get("right"))) else "pipeline")).lower()
    heading = str(vis.get("heading") or scene.get("chapter_title") or "核心模型可视化")
    caption = str(focus.get("caption") or vis.get("caption") or "")

    draw.text((88, 124), heading, font=_get_font("bold", 40), fill=TEXT_PRIMARY)

    if mode == "compare":
        left = (cmp_obj.get("left") if cmp_obj else vis.get("left")) or {}
        right = (cmp_obj.get("right") if cmp_obj else vis.get("right")) or {}
        active_side = str(focus.get("highlight_side") or focus.get("side") or focus.get("highlight") or "").lower()
        panels = [
            ("left", left, (88, 198, 932, 756), ACCENT_ROSE, "常规 / 朴素做法"),
            ("right", right, (988, 198, 1832, 756), ACCENT_EMERALD, "核心优化做法"),
        ]
        card_title_font = _get_font("bold", 34)
        sub_font = _get_font("regular", 30)
        for side_key, data, box, color, default_title in panels:
            is_hi = active_side == side_key
            is_dim = bool(active_side) and not is_hi
            _draw_rounded_card(
                draw,
                box,
                fill=(24, 38, 66) if is_hi else (BG_DIMMED if is_dim else BG_CARD),
                outline=color if is_hi else (BORDER_DIMMED if is_dim else BORDER_SUBTLE),
                radius=24,
                width=4 if is_hi else 2,
            )
            draw.line((box[0] + 28, box[1] + 84, box[2] - 28, box[1] + 84), fill=BORDER_DIMMED if is_dim else BORDER_SUBTLE, width=2)
            p_title = str(data.get("label") or data.get("title") or default_title)
            draw.text((box[0] + 36, box[1] + 24), p_title, font=card_title_font, fill=color if not is_dim else TEXT_MUTED)

            val_str = str(data.get("value") or data.get("metric") or data.get("complexity") or "")
            sub_str = str(data.get("sub") or data.get("desc") or "")
            cy = box[1] + 132
            if val_str:
                mf = _font_for_text("mono_bold", 68, val_str)
                draw.text((box[0] + 36, cy), val_str[:22], font=mf, fill=TEXT_PRIMARY if not is_dim else TEXT_MUTED)
                cy += 116
            if sub_str:
                for ln in _wrap_text(draw, sub_str, sub_font, (box[2] - box[0]) - 72, max_lines=3):
                    draw.text((box[0] + 36, cy), ln, font=sub_font, fill=TEXT_SECONDARY if not is_dim else TEXT_DIMMED)
                    cy += 46
                cy += 14

            items = data.get("points") or data.get("bullets") or data.get("items") or []
            if isinstance(items, str):
                items = [items]
            for it in items[:4]:
                for ln in _wrap_text(draw, f"• {it}", sub_font, (box[2] - box[0]) - 72, max_lines=2):
                    draw.text((box[0] + 36, cy), ln, font=sub_font, fill=TEXT_PRIMARY if not is_dim else TEXT_DIMMED)
                    cy += 42
                cy += 8
                if cy > box[3] - 32:
                    break

        _draw_caption_strip(
            draw,
            caption,
            accent=ACCENT_EMERALD if active_side == "right" else (ACCENT_ROSE if active_side == "left" else ACCENT_SKY),
        )
        return

    # Pipeline mode: reads V5.2 vis["nodes"] ({id, label, sub}) + focus["active_node_id"] + focus["caption"]
    stages = vis.get("nodes") or vis.get("stages") or vis.get("steps") or []
    if not isinstance(stages, list) or not stages:
        stages = [{"id": "s1", "label": "输入约束", "sub": "明确数据范围"}, {"id": "s2", "label": heading, "sub": "核心处理"}, {"id": "s3", "label": "结果输出", "sub": "验证边界"}]
    stages = stages[:5]
    active_node_id = str(focus.get("active_node_id") or "")
    active_stage = focus.get("stage")
    if isinstance(active_stage, str) and active_stage.isdigit():
        active_stage = int(active_stage)

    n = len(stages)
    gap = 46
    total_w = VIDEO_WIDTH - 176
    box_w = (total_w - gap * (n - 1)) // n
    st_title_font = _get_font("bold", 34)
    st_desc_font = _get_font("regular", 26)

    for idx, st in enumerate(stages):
        st_obj = st if isinstance(st, dict) else {"id": str(idx), "label": str(st), "sub": ""}
        x1 = 88 + idx * (box_w + gap)
        x2 = x1 + box_w
        y1, y2 = 224, 736
        nid_str = str(st_obj.get("id") or "")
        lbl_str = str(st_obj.get("label") or st_obj.get("title") or "")
        is_hi = (
            (bool(active_node_id) and active_node_id == nid_str)
            or (active_stage == idx)
            or (isinstance(active_stage, str) and active_stage in (nid_str, lbl_str))
        )
        _draw_rounded_card(
            draw,
            (x1, y1, x2, y2),
            fill=(24, 54, 92) if is_hi else BG_CARD,
            outline=ACCENT_SKY if is_hi else BORDER_SUBTLE,
            radius=24,
            width=4 if is_hi else 2,
        )
        draw.text((x1 + 28, y1 + 30), f"STEP {idx + 1}", font=_get_font("bold", 24), fill=ACCENT_SKY if is_hi else TEXT_MUTED)
        ty = y1 + 88
        for ln in _wrap_text(draw, lbl_str, st_title_font, box_w - 56, max_lines=3):
            draw.text((x1 + 28, ty), ln, font=st_title_font, fill=TEXT_PRIMARY)
            ty += 48
        desc = str(st_obj.get("sub") or st_obj.get("desc") or st_obj.get("detail") or "")
        if desc:
            ty += 22
            for ln in _wrap_text(draw, desc, st_desc_font, box_w - 56, max_lines=5):
                draw.text((x1 + 28, ty), ln, font=st_desc_font, fill=TEXT_SECONDARY)
                ty += 38
        if idx < n - 1:
            ax = x2 + 8
            ay = (y1 + y2) // 2
            draw.text((ax, ay - 22), "→", font=_get_font("bold", 38), fill=ACCENT_SKY)

    _draw_caption_strip(draw, caption, accent=ACCENT_SKY)


def _draw_array_dryrun(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.2 `array_dryrun`: supports visual.{array, target} + focus.{l, r, mid, eliminated, status, caption}."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    heading = str(vis.get("heading") or scene.get("chapter_title") or "分步手模推演")
    draw.text((88, 124), heading, font=_get_font("bold", 40), fill=TEXT_PRIMARY)

    # Top-right target & status badges
    target_val = vis.get("target")
    status_str = str(focus.get("status") or "").lower()
    if target_val is not None:
        t_chip = f"target = {target_val}"
        tf = _get_font("mono_bold", 28)
        tw = int(_text_width(draw, t_chip, tf)) + 44
        tx1 = VIDEO_WIDTH - 88 - tw
        _draw_rounded_card(draw, (tx1, 120, VIDEO_WIDTH - 88, 174), fill=(24, 52, 88), outline=ACCENT_SKY, radius=16, width=2)
        draw.text((tx1 + 22, 132), t_chip, font=tf, fill=ACCENT_SKY)

    arr = focus.get("array") or vis.get("array") or vis.get("values") or [2, 5, 8, 12, 16, 23, 38]
    if not isinstance(arr, list) or not arr:
        arr = [1, 3, 5, 7, 9]
    arr = arr[:12]

    eliminated: set[int] = {int(v) for v in (focus.get("eliminated") or []) if isinstance(v, int)}
    active_indices: set[int] = set()
    for key in ("active_indices", "highlight_indices"):
        vals = focus.get(key) or vis.get(key)
        if isinstance(vals, list):
            for v in vals:
                if isinstance(v, int):
                    active_indices.add(v)

    pointers: dict[str, int] = {}
    for pk in ("l", "r", "mid", "i", "j", "target_idx", "ans"):
        val = focus.get(pk)
        if isinstance(val, int) and 0 <= val < len(arr):
            pointers[pk] = val
    if isinstance(focus.get("pointers"), dict):
        for pk, val in focus["pointers"].items():
            if isinstance(val, int) and 0 <= val < len(arr):
                pointers[str(pk)] = val

    cell_w = min(148, (VIDEO_WIDTH - 240) // max(1, len(arr)) - 14)
    gap = 14
    total_w = len(arr) * cell_w + (len(arr) - 1) * gap
    start_x = (VIDEO_WIDTH - total_w) // 2
    cell_y = 304
    cell_h = 140

    idx_font = _get_font("mono", 22)
    val_font = _get_font("mono_bold", 44)
    ptr_font = _get_font("bold", 24)

    for idx, val in enumerate(arr):
        cx1 = start_x + idx * (cell_w + gap)
        cx2 = cx1 + cell_w
        is_elim = idx in eliminated
        is_mid = pointers.get("mid") == idx
        is_found = status_str == "found" and (is_mid or pointers.get("l") == idx)
        is_act = (idx in active_indices or is_mid) and not is_elim

        if is_found:
            fill, outline, v_col = (16, 62, 52), ACCENT_EMERALD, TEXT_PRIMARY
        elif is_elim:
            fill, outline, v_col = BG_DIMMED, BORDER_DIMMED, TEXT_DIMMED
        elif is_mid:
            fill, outline, v_col = (34, 62, 110), ACCENT_AMBER, TEXT_PRIMARY
        elif is_act:
            fill, outline, v_col = (24, 58, 72), ACCENT_SKY, TEXT_PRIMARY
        else:
            fill, outline, v_col = BG_CARD, BORDER_SUBTLE, TEXT_PRIMARY

        _draw_rounded_card(
            draw,
            (cx1, cell_y, cx2, cell_y + cell_h),
            fill=fill,
            outline=outline,
            radius=18,
            width=4 if (is_found or is_mid or is_act) else 2,
        )
        draw.text((cx1 + cell_w // 2 - 16, cell_y - 34), f"[{idx}]", font=idx_font, fill=TEXT_DIMMED if is_elim else TEXT_MUTED)
        v_str = str(val)
        vw = _text_width(draw, v_str, val_font)
        draw.text((cx1 + (cell_w - vw) / 2, cell_y + 44), v_str, font=val_font, fill=v_col)
        if is_elim:
            draw.line((cx1 + 18, cell_y + cell_h - 20, cx2 - 18, cell_y + 20), fill=(120, 48, 66), width=3)

        ptrs_here = [k for k, v in pointers.items() if v == idx]
        py = cell_y + cell_h + 18
        for p_name in ptrs_here[:3]:
            p_col = ACCENT_EMERALD if is_found else (ACCENT_AMBER if p_name == "mid" else (ACCENT_SKY if p_name in ("l", "i") else ACCENT_ROSE))
            _draw_rounded_card(draw, (cx1 + 12, py, cx2 - 12, py + 40), fill=(20, 32, 54), outline=p_col, radius=12, width=2)
            pw = _text_width(draw, p_name, ptr_font)
            draw.text((cx1 + (cell_w - pw) / 2, py + 5), p_name, font=ptr_font, fill=p_col)
            py += 46

    # State variables & V5.2 focus.caption panel
    state_vars = dict(focus.get("vars") or focus.get("state") or vis.get("vars") or {})
    for k in ("l", "r", "mid"):
        if focus.get(k) is not None and k not in state_vars:
            state_vars[k] = focus[k]
    caption = str(focus.get("caption") or focus.get("note") or focus.get("callout") or vis.get("caption") or "")
    panel_outline = ACCENT_EMERALD if status_str == "found" else BORDER_SUBTLE
    _draw_rounded_card(draw, (88, 650, VIDEO_WIDTH - 88, 864), fill=BG_CARD, outline=panel_outline, radius=22, width=3 if status_str == "found" else 2)
    var_font = _get_font("mono_bold", 26)
    note_font = _get_font("bold", 30)

    vx = 124
    if state_vars:
        for k, v in list(state_vars.items())[:6]:
            chip = f"{k} = {v}"
            cw = int(_text_width(draw, chip, var_font)) + 34
            _draw_rounded_card(draw, (vx, 676, vx + cw, 728), fill=BG_CARD_ALT, outline=ACCENT_SKY, radius=14, width=2)
            draw.text((vx + 17, 687), chip, font=var_font, fill=ACCENT_SKY)
            vx += cw + 16
            if vx > 1520:
                break
    if status_str:
        st_labels = {
            "init": ("初始区间", ACCENT_SKY),
            "narrow_right": ("淘汰左半（红区）", ACCENT_ROSE),
            "narrow_left": ("收紧右界（蓝区）", ACCENT_SKY),
            "found": ("√ 命中目标答案", ACCENT_EMERALD),
        }
        st_lbl, st_col = st_labels.get(status_str, (status_str, ACCENT_AMBER))
        st_font = _get_font("bold", 25)
        sw = int(_text_width(draw, st_lbl, st_font)) + 36
        _draw_rounded_card(draw, (VIDEO_WIDTH - 124 - sw, 676, VIDEO_WIDTH - 124, 728), fill=BG_CARD_ALT, outline=st_col, radius=14, width=2)
        draw.text((VIDEO_WIDTH - 124 - sw + 18, 687), st_lbl, font=st_font, fill=st_col)

    if caption:
        ny = 758 if (state_vars or status_str) else 704
        for ln in _wrap_text(draw, caption, note_font, VIDEO_WIDTH - 250, max_lines=2):
            draw.text((124, ny), ln, font=note_font, fill=TEXT_PRIMARY)
            ny += 44


def _draw_code_walkthrough(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.2 `code_walkthrough`: reads visual.{lines, stdout_lines} + focus.{reveal_lines, highlight_lines, callout, show_stdout_count}."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    heading = str(vis.get("heading") or scene.get("chapter_title") or "C++17 核心代码精讲")
    draw.text((88, 124), heading, font=_get_font("bold", 40), fill=TEXT_PRIMARY)

    raw_lines = vis.get("lines")
    if isinstance(raw_lines, list) and raw_lines:
        code_lines = [str(x) for x in raw_lines][:18]
    else:
        raw_code = str(vis.get("code") or vis.get("code_snippet") or "")
        code_lines = raw_code.splitlines()[:18]

    reveal_lines = focus.get("reveal_lines")
    if isinstance(reveal_lines, int) and reveal_lines > 0:
        visible_limit = min(len(code_lines), reveal_lines)
    else:
        visible_limit = len(code_lines)

    hi_lines: set[int] = set()
    for key in ("highlight_lines", "lines"):
        vals = focus.get(key)
        if isinstance(vals, list):
            for v in vals:
                if isinstance(v, int):
                    hi_lines.add(v)
    if isinstance(focus.get("line"), int):
        hi_lines.add(int(focus["line"]))

    # Left code window
    _draw_rounded_card(draw, (88, 192, 1260, 868), fill=(13, 20, 36), outline=BORDER_SUBTLE, radius=22, width=2)
    lno_font = _get_font("mono", 22)
    y = 220
    row_h = 36
    for idx, line in enumerate(code_lines[:visible_limit], start=1):
        if idx in hi_lines:
            draw.rectangle((96, y - 4, 1252, y + row_h - 4), fill=(26, 56, 94))
            draw.rectangle((96, y - 4, 105, y + row_h - 4), fill=ACCENT_SKY)
        draw.text((118, y), f"{idx:2d}", font=lno_font, fill=ACCENT_SKY if idx in hi_lines else TEXT_MUTED)
        lf = _font_for_text("mono", 25, line)
        draw.text((170, y), line[:66], font=lf, fill=TEXT_PRIMARY if idx in hi_lines else TEXT_SECONDARY)
        y += row_h

    # Right column: top Callout Card + bottom Simulated Stdout Console
    stdout_all = [str(s) for s in (vis.get("stdout_lines") or [])]
    show_stdout_cnt = int(focus.get("show_stdout_count") or 0)
    has_console = bool(stdout_all)
    callout_bottom = 560 if has_console else 868

    _draw_rounded_card(draw, (1296, 192, VIDEO_WIDTH - 88, callout_bottom), fill=BG_CARD, outline=ACCENT_SKY, radius=22, width=2)
    draw.text((1332, 224), "逐行要点拆解", font=_get_font("bold", 30), fill=ACCENT_SKY)
    callout = str(focus.get("callout") or focus.get("explanation") or beat.get("subtitle") or "")
    notes = vis.get("notes") or vis.get("annotations") or []
    if isinstance(notes, str):
        notes = [notes]
    cy = 282
    body_font = _get_font("regular", 26)
    if callout:
        for ln in _wrap_text(draw, callout, _get_font("bold", 29), 468, max_lines=5):
            draw.text((1332, cy), ln, font=_get_font("bold", 29), fill=TEXT_PRIMARY)
            cy += 44
        cy += 18
    for nt in notes[:4]:
        if cy > callout_bottom - 44:
            break
        for ln in _wrap_text(draw, f"• {nt}", body_font, 468, max_lines=2):
            draw.text((1332, cy), ln, font=body_font, fill=TEXT_SECONDARY)
            cy += 36
        cy += 8

    if has_console:
        _draw_rounded_card(draw, (1296, 588, VIDEO_WIDTH - 88, 868), fill=(10, 22, 24), outline=ACCENT_EMERALD if show_stdout_cnt > 0 else BORDER_SUBTLE, radius=22, width=2)
        draw.text((1332, 614), "> 运行输出（stdout）", font=_get_font("bold", 24), fill=ACCENT_EMERALD)
        sy = 664
        if show_stdout_cnt > 0:
            for out_line in stdout_all[:show_stdout_cnt][:5]:
                txt = f"$ {out_line[:36]}"
                draw.text((1332, sy), txt, font=_font_for_text("mono_bold", 26, txt), fill=ACCENT_EMERALD)
                sy += 38
        else:
            draw.text((1332, sy), "（等待运行输出...）", font=_get_font("regular", 24), fill=TEXT_MUTED)


def _draw_pitfall_fix(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.2 `pitfall_fix`: reads visual.{bad_code, bad_reason, good_code, good_tip} + focus.stage (bad|why|fix)."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    stage = str(focus.get("stage") or "fix").lower()
    heading = str(vis.get("heading") or scene.get("chapter_title") or "高频避坑对比：错因定位与修正")
    draw.text((88, 124), heading, font=_get_font("bold", 40), fill=TEXT_PRIMARY)

    raw_bad = vis.get("bad_code") or vis.get("wrong_code") or vis.get("buggy_code") or []
    bad_lines = [str(x) for x in raw_bad][:12] if isinstance(raw_bad, list) else str(raw_bad).splitlines()[:12]

    raw_good = vis.get("good_code") or vis.get("right_code") or vis.get("fixed_code") or []
    good_lines = [str(x) for x in raw_good][:12] if isinstance(raw_good, list) else str(raw_good).splitlines()[:12]

    bad_reason = str(vis.get("bad_reason") or vis.get("reason") or "")
    good_tip = str(vis.get("good_tip") or vis.get("fix_tip") or vis.get("mantra") or "")

    # Left: bad code (rose)
    bad_hi = stage in ("bad", "why")
    _draw_rounded_card(
        draw,
        (88, 198, 932, 728),
        fill=(42, 18, 30) if bad_hi else (30, 16, 26),
        outline=ACCENT_ROSE,
        radius=22,
        width=4 if bad_hi else 2,
    )
    draw.text((120, 226), "× 易错写法（高频挂分点）", font=_get_font("bold", 30), fill=ACCENT_ROSE)
    y = 286
    for ln in bad_lines:
        draw.text((120, y), ln[:46], font=_font_for_text("mono", 25, ln), fill=TEXT_PRIMARY)
        y += 38
    if bad_reason and stage in ("why", "fix"):
        y = max(y + 24, 520)
        draw.text((120, y), "错因解析：", font=_get_font("bold", 25), fill=ACCENT_AMBER)
        y += 38
        for rln in _wrap_text(draw, bad_reason, _get_font("regular", 25), 770, max_lines=3):
            draw.text((120, y), rln, font=_get_font("regular", 25), fill=TEXT_SECONDARY)
            y += 36

    # Right: good code (emerald)
    show_good = stage == "fix"
    _draw_rounded_card(
        draw,
        (988, 198, 1832, 728),
        fill=(15, 44, 38) if show_good else BG_DIMMED,
        outline=ACCENT_EMERALD if show_good else BORDER_DIMMED,
        radius=22,
        width=4 if show_good else 2,
    )
    draw.text(
        (1020, 226),
        "√ 正确写法（稳健 AC 规范）" if show_good else "思考：应该如何修正？",
        font=_get_font("bold", 30),
        fill=ACCENT_EMERALD if show_good else TEXT_MUTED,
    )
    if show_good:
        y = 286
        for ln in good_lines:
            draw.text((1020, y), ln[:46], font=_font_for_text("mono", 25, ln), fill=TEXT_PRIMARY)
            y += 38
    else:
        draw.text((1020, 320), "先定位左侧代码中的语法或边界漏洞...", font=_get_font("regular", 28), fill=TEXT_MUTED)

    # Bottom tip strip
    tip_text = good_tip if show_good and good_tip else (bad_reason or beat.get("subtitle") or "")
    tip_prefix = "避坑口诀：" if show_good else "排错提示："
    tip_col = ACCENT_EMERALD if show_good else ACCENT_AMBER
    _draw_rounded_card(draw, (88, 758, 1832, 868), fill=BG_CARD, outline=tip_col, radius=18, width=2)
    draw.text((120, 792), f"{tip_prefix}{tip_text[:68]}", font=_get_font("bold", 28), fill=tip_col)


def _draw_summary_close(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.2 `summary_close`: reads visual.{points, closing} + focus.{visible_count, show_closing}."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    heading = str(vis.get("heading") or scene.get("chapter_title") or "本节核心复盘与通关清单")
    draw.text((88, 124), heading, font=_get_font("bold", 40), fill=TEXT_PRIMARY)

    raw_pts = vis.get("points") or vis.get("takeaways") or vis.get("checklist") or vis.get("bullets") or []
    if isinstance(raw_pts, str):
        raw_pts = [raw_pts]
    items = [str(x) for x in raw_pts[:4]]
    vis_cnt = focus.get("visible_count")
    if isinstance(vis_cnt, int) and vis_cnt > 0:
        visible_items = items[:vis_cnt]
    else:
        visible_items = items

    colors = [ACCENT_SKY, ACCENT_EMERALD, ACCENT_AMBER, ACCENT_VIOLET]
    t_font = _get_font("bold", 30)

    if len(items) <= 3:
        # Clean vertical stacked cards for 3-point V5.2 summary
        y = 204
        card_h = 166
        for idx, text in enumerate(visible_items):
            col = colors[idx % len(colors)]
            _draw_rounded_card(draw, (88, y, VIDEO_WIDTH - 88, y + card_h), fill=BG_CARD, outline=col, radius=22, width=3)
            draw.text((124, y + 54), f"0{idx + 1}", font=_get_font("bold", 44), fill=col)
            ty = y + 38
            for ln in _wrap_text(draw, text, t_font, VIDEO_WIDTH - 340, max_lines=2):
                draw.text((220, ty), ln, font=t_font, fill=TEXT_PRIMARY)
                ty += 46
            y += card_h + 24
    else:
        card_w = 844
        card_h = 256
        coords = [(88, 206), (988, 206), (88, 492), (988, 492)]
        for idx, text in enumerate(visible_items):
            x, y = coords[idx]
            col = colors[idx % len(colors)]
            _draw_rounded_card(draw, (x, y, x + card_w, y + card_h), fill=BG_CARD, outline=col, radius=22, width=3)
            draw.text((x + 32, y + 26), f"0{idx + 1}", font=_get_font("bold", 38), fill=col)
            ty = y + 88
            for ln in _wrap_text(draw, text, t_font, card_w - 64, max_lines=3):
                draw.text((x + 32, ty), ln, font=t_font, fill=TEXT_PRIMARY)
                ty += 44

    show_closing = focus.get("show_closing", True)
    closing = str(vis.get("closing") or "完成随堂检验与例题实操，即可解锁本节实战练题！")
    if show_closing and closing:
        _draw_rounded_card(draw, (88, 782, 1832, 868), fill=(19, 46, 42), outline=ACCENT_EMERALD, radius=18, width=2)
        draw.text((124, 808), closing[:68], font=_get_font("bold", 28), fill=ACCENT_EMERALD)


def render_vibe_beat_frame(
    script: dict[str, Any],
    scene: dict[str, Any],
    beat: dict[str, Any],
    out_path: Path,
) -> Path:
    """Render a single 1920x1080 PNG frame for a V5.2 Vibe script beat."""
    img = Image.new("RGB", (VIDEO_WIDTH, VIDEO_HEIGHT), BG_MAIN)
    draw = ImageDraw.Draw(img)

    steps = list(script.get("steps") or [])
    step_idx = int(scene.get("step_index") or 0)
    stage_label = str(script.get("stage_label") or "")
    node_code = str(script.get("node_code") or "")
    _draw_step_ribbon(draw, steps, step_idx, stage_label, node_code)

    scene_type = str(scene.get("type") or "title_intro").lower()
    if scene_type == "title_intro":
        _draw_title_intro(draw, script, scene, beat)
    elif scene_type == "concept_visual":
        _draw_concept_visual(draw, scene, beat)
    elif scene_type == "array_dryrun":
        _draw_array_dryrun(draw, scene, beat)
    elif scene_type == "code_walkthrough":
        _draw_code_walkthrough(draw, scene, beat)
    elif scene_type == "pitfall_fix":
        _draw_pitfall_fix(draw, scene, beat)
    else:
        _draw_summary_close(draw, scene, beat)

    _draw_subtitle_bar(
        draw,
        subtitle=str(beat.get("subtitle") or beat.get("tts_text") or ""),
        chapter_title=str(scene.get("chapter_title") or ""),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=False)
    return out_path


def compute_script_hash(script: dict[str, Any]) -> str:
    canonical = json.dumps(script, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _video_cache_dir() -> Path:
    d = (Path(get_settings().UPLOAD_ROOT) / "videos" / "vibe").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def enforce_video_cache_lru(
    cache_dir: Path | None = None,
    *,
    max_bytes: int = MAX_VIDEO_CACHE_BYTES,
    exclude_path: Path | None = None,
) -> list[str]:
    """Delete oldest cached .mp4 files until directory size <= max_bytes (500 MB default)."""
    target_dir = cache_dir or _video_cache_dir()
    if not target_dir.exists():
        return []
    files: list[tuple[float, int, Path]] = []
    total = 0
    for p in target_dir.glob("*.mp4"):
        if not p.is_file():
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        total += st.st_size
        files.append((st.st_mtime, st.st_size, p))

    removed: list[str] = []
    if total <= max_bytes:
        return removed

    files.sort(key=lambda x: x[0])
    ex_res = exclude_path.resolve() if exclude_path else None
    for _, sz, p in files:
        if total <= max_bytes:
            break
        if ex_res is not None and p.resolve() == ex_res:
            continue
        try:
            p.unlink(missing_ok=True)
            total -= sz
            removed.append(p.name)
        except OSError:
            continue
    return removed


def _resolve_audio_path(node_code: str, vibe_audio_url: str | None) -> Path | None:
    upload_root = Path(get_settings().UPLOAD_ROOT).resolve()
    candidates: list[Path] = []
    if vibe_audio_url:
        url_clean = vibe_audio_url.strip()
        if url_clean.startswith("/uploads/"):
            rel = url_clean[len("/uploads/"):].lstrip("/")
            candidates.append((upload_root / rel).resolve())
        elif not url_clean.startswith(("http://", "https://")):
            candidates.append(Path(url_clean).resolve())
    safe_code = re.sub(r"[^a-zA-Z0-9_-]", "", node_code)
    if safe_code:
        candidates.append((upload_root / "audio" / "vibe" / f"{safe_code}.mp3").resolve())

    for cand in candidates:
        try:
            cand.relative_to(upload_root)
            if cand.exists() and cand.is_file() and cand.stat().st_size > 0:
                return cand
        except ValueError:
            continue
    return None


def _flatten_beats(script: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any], float]]:
    """Extract (scene, beat, duration_sec) tuples from V5.2 vibe script."""
    out: list[tuple[dict[str, Any], dict[str, Any], float]] = []
    for scene in script.get("scenes") or []:
        if not isinstance(scene, dict):
            continue
        beats = scene.get("beats") or []
        if not beats:
            dur_ms = int(scene.get("duration_ms") or 3000)
            out.append((scene, {"subtitle": scene.get("chapter_title") or ""}, max(0.5, dur_ms / 1000.0)))
            continue
        for b in beats:
            if not isinstance(b, dict):
                continue
            dur_ms = int(b.get("duration_ms") or 0)
            if dur_ms <= 0 and b.get("end_ms") and b.get("start_ms") is not None:
                dur_ms = int(b["end_ms"]) - int(b["start_ms"])
            if dur_ms <= 0:
                dur_ms = 2500
            out.append((scene, b, max(0.4, dur_ms / 1000.0)))
    if not out:
        out.append(
            (
                {"type": "title_intro", "step_index": 0, "chapter_title": script.get("title") or "精学微课", "visual": {}},
                {"subtitle": script.get("title") or "智竞学堂微课"},
                3.0,
            )
        )
    return out


async def _run_ffmpeg_mux(
    concat_file: Path,
    audio_path: Path | None,
    output_path: Path,
    total_duration_sec: float,
) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFMPEG_NOT_AVAILABLE: 服务器未检测到 ffmpeg 可执行程序")

    cmd: list[str] = [
        ffmpeg_bin,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
    ]
    if audio_path is not None:
        cmd.extend(["-i", str(audio_path)])
    else:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-t",
                f"{max(1.0, total_duration_sec):.2f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
            ]
        )

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "30",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr_bytes = await proc.communicate()
    if proc.returncode != 0:
        err_tail = stderr_bytes.decode("utf-8", errors="ignore")[-400:]
        raise RuntimeError(f"FFMPEG_RENDER_FAILED (code={proc.returncode}): {err_tail}")


def _public_job_view(job: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in job.items() if not k.startswith("_")}


def _prune_old_jobs() -> None:
    if len(_EXPORT_JOBS) <= MAX_STORED_JOBS:
        return
    ordered = sorted(_EXPORT_JOBS.items(), key=lambda kv: kv[1].get("created_at", ""))
    for jid, _ in ordered[: len(_EXPORT_JOBS) - MAX_STORED_JOBS]:
        _EXPORT_JOBS.pop(jid, None)


async def _execute_export_job(
    job_id: str,
    *,
    node_code: str,
    script: dict[str, Any],
    vibe_audio_url: str | None,
    include_narration: bool,
    target_path: Path,
) -> None:
    job = _EXPORT_JOBS.get(job_id)
    if job is None:
        return
    try:
        async with _EXPORT_SEM:
            job["status"] = "rendering"
            job["stage"] = "rendering_frames"
            job["progress"] = 10

            beats = _flatten_beats(script)
            total_sec = sum(d for _, _, d in beats)

            with tempfile.TemporaryDirectory(prefix=f"vibe_{node_code}_") as tmp_dir_str:
                tmp_dir = Path(tmp_dir_str)
                frame_entries: list[tuple[Path, float]] = []
                total_beats = len(beats)
                for idx, (scene, beat, dur_sec) in enumerate(beats):
                    frame_path = tmp_dir / f"frame_{idx:04d}.png"
                    await asyncio.to_thread(render_vibe_beat_frame, script, scene, beat, frame_path)
                    frame_entries.append((frame_path, dur_sec))
                    job["progress"] = min(65, 10 + int(((idx + 1) / total_beats) * 55))

                concat_lines: list[str] = []
                for fpath, dur in frame_entries:
                    escaped = fpath.as_posix().replace("'", "'\\''")
                    concat_lines.append(f"file '{escaped}'")
                    concat_lines.append(f"duration {dur:.3f}")
                last_escaped = frame_entries[-1][0].as_posix().replace("'", "'\\''")
                concat_lines.append(f"file '{last_escaped}'")
                concat_file = tmp_dir / "concat.txt"
                concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

                job["stage"] = "muxing_audio"
                job["progress"] = 72
                audio_path = _resolve_audio_path(node_code, vibe_audio_url) if include_narration else None

                tmp_mp4 = tmp_dir / "out.mp4"
                await _run_ffmpeg_mux(concat_file, audio_path, tmp_mp4, total_sec)

                target_path.parent.mkdir(parents=True, exist_ok=True)
                staging = target_path.with_suffix(".tmp.mp4")
                shutil.copy2(tmp_mp4, staging)
                os.replace(staging, target_path)
                enforce_video_cache_lru(target_path.parent, exclude_path=target_path)

            file_size = target_path.stat().st_size if target_path.exists() else 0
            api_dl = f"/api/v1/teacher/courseware/export-jobs/{job_id}/download"
            job["status"] = "completed"
            job["stage"] = "completed"
            job["progress"] = 100
            job["file_size_bytes"] = file_size
            job["duration_ms"] = int(script.get("total_duration_ms") or round(total_sec * 1000))
            job["download_url"] = api_dl
            job["api_download_url"] = api_dl
            job["completed_at"] = datetime.now(timezone.utc).isoformat()
            job["_file_path"] = str(target_path)
    except Exception as exc:
        job["status"] = "failed"
        job["stage"] = "failed"
        job["error"] = str(exc)[:400]
        job["completed_at"] = datetime.now(timezone.utc).isoformat()


def start_mp4_export_job(
    *,
    tenant_id: str,
    node_id: str,
    node_code: str,
    title: str,
    vibe_script: dict[str, Any],
    vibe_audio_url: str | None = None,
    force_rebuild: bool = False,
    include_narration: bool = True,
) -> dict[str, Any]:
    """Queue or return cached 1080p MP4 export job immediately."""
    _prune_old_jobs()
    safe_code = re.sub(r"[^a-zA-Z0-9_-]", "", node_code) or "lesson"
    script_hash = compute_script_hash(vibe_script)
    mode_tag = "nar" if include_narration else "sfx"
    cache_path = _video_cache_dir() / f"{safe_code}_{script_hash[:10]}_{mode_tag}.mp4"
    job_id = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).isoformat()

    if not force_rebuild and cache_path.exists() and cache_path.stat().st_size > 0:
        try:
            os.utime(cache_path, None)
        except OSError:
            pass
        api_dl = f"/api/v1/teacher/courseware/export-jobs/{job_id}/download"
        job = {
            "job_id": job_id,
            "tenant_id": tenant_id,
            "node_id": node_id,
            "node_code": node_code,
            "title": title,
            "status": "completed",
            "stage": "cached_hit",
            "progress": 100,
            "cached": True,
            "file_size_bytes": cache_path.stat().st_size,
            "duration_ms": int(vibe_script.get("total_duration_ms") or 0),
            "download_url": api_dl,
            "api_download_url": api_dl,
            "error": None,
            "created_at": now_iso,
            "completed_at": now_iso,
            "_file_path": str(cache_path),
        }
        _EXPORT_JOBS[job_id] = job
        return _public_job_view(job)

    job = {
        "job_id": job_id,
        "tenant_id": tenant_id,
        "node_id": node_id,
        "node_code": node_code,
        "title": title,
        "status": "queued",
        "stage": "queued",
        "progress": 0,
        "cached": False,
        "file_size_bytes": 0,
        "duration_ms": int(vibe_script.get("total_duration_ms") or 0),
        "download_url": None,
        "api_download_url": None,
        "error": None,
        "created_at": now_iso,
        "completed_at": None,
        "_file_path": str(cache_path),
    }
    _EXPORT_JOBS[job_id] = job
    task = asyncio.create_task(
        _execute_export_job(
            job_id,
            node_code=node_code,
            script=vibe_script,
            vibe_audio_url=vibe_audio_url,
            include_narration=include_narration,
            target_path=cache_path,
        )
    )
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return _public_job_view(job)


def get_export_job(job_id: str, *, tenant_id: str) -> dict[str, Any] | None:
    job = _EXPORT_JOBS.get(job_id)
    if job is None or job.get("tenant_id") != tenant_id:
        return None
    return _public_job_view(job)


def get_export_job_file(job_id: str, *, tenant_id: str) -> tuple[Path, str] | None:
    job = _EXPORT_JOBS.get(job_id)
    if job is None or job.get("tenant_id") != tenant_id or job.get("status") != "completed":
        return None
    fpath = Path(str(job.get("_file_path") or "")).resolve()
    upload_root = Path(get_settings().UPLOAD_ROOT).resolve()
    try:
        fpath.relative_to(upload_root)
    except ValueError:
        return None
    if not fpath.exists() or not fpath.is_file():
        return None
    safe_code = re.sub(r"[^a-zA-Z0-9_-]", "", str(job.get("node_code") or "lesson"))
    return fpath, f"{safe_code}_1080p.mp4"
