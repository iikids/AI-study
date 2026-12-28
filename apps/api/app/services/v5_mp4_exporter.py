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
import math
import os
import re
import shutil
import tempfile
import uuid
import xml.etree.ElementTree as ET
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


def _has_think_prompt(beat: dict[str, Any]) -> bool:
    return bool(str(beat.get("think_prompt") or "").strip())


def _visual_cols(text: str) -> int:
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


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

    card_bottom = 770 if _has_think_prompt(beat) else 860
    _draw_rounded_card(draw, (88, 150, VIDEO_WIDTH - 88, card_bottom), fill=BG_CARD, outline=ACCENT_SKY, radius=28, width=3)
    draw.rectangle((88, 150, 108, card_bottom), fill=ACCENT_SKY)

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

        if not _has_think_prompt(beat):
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

    if not _has_think_prompt(beat):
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
        tf = _font_for_text("mono_bold", 28, t_chip)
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
        vf = _font_for_text("mono_bold", 44, v_str)
        vw = _text_width(draw, v_str, vf)
        draw.text((cx1 + (cell_w - vw) / 2, cell_y + 44), v_str, font=vf, fill=v_col)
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
    has_think = _has_think_prompt(beat)
    panel_y1 = 632 if has_think else 650
    panel_y2 = 772 if has_think else 864
    panel_outline = ACCENT_EMERALD if status_str == "found" else BORDER_SUBTLE
    _draw_rounded_card(draw, (88, panel_y1, VIDEO_WIDTH - 88, panel_y2), fill=BG_CARD, outline=panel_outline, radius=22, width=3 if status_str == "found" else 2)
    note_font = _get_font("bold", 26 if has_think else 30)

    vx = 124
    chip_y1 = panel_y1 + 14 if has_think else 676
    chip_y2 = chip_y1 + (44 if has_think else 52)
    if state_vars:
        var_sz = 24 if has_think else 26
        for k, v in list(state_vars.items())[:6]:
            chip = f"{k} = {v}"
            cf = _font_for_text("mono_bold", var_sz, chip)
            cw = int(_text_width(draw, chip, cf)) + 34
            _draw_rounded_card(draw, (vx, chip_y1, vx + cw, chip_y2), fill=BG_CARD_ALT, outline=ACCENT_SKY, radius=14, width=2)
            draw.text((vx + 17, chip_y1 + 8), chip, font=cf, fill=ACCENT_SKY)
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
        st_font = _get_font("bold", 23 if has_think else 25)
        sw = int(_text_width(draw, st_lbl, st_font)) + 36
        _draw_rounded_card(draw, (VIDEO_WIDTH - 124 - sw, chip_y1, VIDEO_WIDTH - 124, chip_y2), fill=BG_CARD_ALT, outline=st_col, radius=14, width=2)
        draw.text((VIDEO_WIDTH - 124 - sw + 18, chip_y1 + 8), st_lbl, font=st_font, fill=st_col)

    if caption:
        ny = (chip_y2 + 14) if (state_vars or status_str) else (panel_y1 + 40)
        max_l = 1 if has_think else 2
        for ln in _wrap_text(draw, caption, note_font, VIDEO_WIDTH - 250, max_lines=max_l):
            draw.text((124, ny), ln, font=note_font, fill=TEXT_PRIMARY)
            ny += 40


def _draw_code_walkthrough(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.2/V5.3 `code_walkthrough`: auto-scales long C++ lines without chopping & clamps above think_prompt banner."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    has_think = _has_think_prompt(beat)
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

    # Auto-scale monospace font by max visual columns so 78-char C++ templates NEVER clip!
    shown_lines = code_lines[:visible_limit]
    max_cols = max((_visual_cols(ln) for ln in shown_lines), default=40)
    code_size = 25 if max_cols <= 60 else (21 if max_cols <= 74 else (19 if max_cols <= 86 else 17))
    row_h = min(36, code_size + 11)
    if has_think and len(shown_lines) > 14:
        row_h = max(26, (772 - 230) // max(1, len(shown_lines)))

    # Left code window (clamped cleanly above y=784 think banner when active)
    panel_bottom = 772 if has_think else 868
    _draw_rounded_card(draw, (88, 192, 1260, panel_bottom), fill=(13, 20, 36), outline=BORDER_SUBTLE, radius=22, width=2)
    lno_font = _get_font("mono", min(22, code_size))
    code_inner_w = 1074
    y = 216
    for idx, line in enumerate(shown_lines, start=1):
        if y + row_h > panel_bottom - 12:
            break
        lf = _font_for_text("mono", code_size, line)
        wrapped = _wrap_text(draw, line, lf, code_inner_w, max_lines=2) if _text_width(draw, line, lf) > code_inner_w else [line]
        block_h = row_h * len(wrapped)
        if idx in hi_lines:
            draw.rectangle((96, y - 4, 1252, min(panel_bottom - 8, y + block_h - 4)), fill=(26, 56, 94))
            draw.rectangle((96, y - 4, 105, min(panel_bottom - 8, y + block_h - 4)), fill=ACCENT_SKY)
        draw.text((116, y), f"{idx:2d}", font=lno_font, fill=ACCENT_SKY if idx in hi_lines else TEXT_MUTED)
        for w_idx, wln in enumerate(wrapped):
            if y + row_h > panel_bottom - 10:
                break
            draw.text((168 + (16 if w_idx > 0 else 0), y), wln, font=lf, fill=TEXT_PRIMARY if idx in hi_lines else TEXT_SECONDARY)
            y += row_h

    # Right column: top Callout Card + bottom Simulated Stdout Console
    stdout_all = [str(s) for s in (vis.get("stdout_lines") or [])]
    show_stdout_cnt = int(focus.get("show_stdout_count") or 0)
    has_console = bool(stdout_all)
    callout_bottom = (504 if has_think else 560) if has_console else panel_bottom

    _draw_rounded_card(draw, (1296, 192, VIDEO_WIDTH - 88, callout_bottom), fill=BG_CARD, outline=ACCENT_SKY, radius=22, width=2)
    draw.text((1332, 220), "逐行要点拆解", font=_get_font("bold", 30), fill=ACCENT_SKY)
    callout = str(focus.get("callout") or focus.get("explanation") or beat.get("subtitle") or "")
    notes = vis.get("notes") or vis.get("annotations") or []
    if isinstance(notes, str):
        notes = [notes]
    cy = 276
    body_font = _get_font("regular", 25)
    if callout:
        for ln in _wrap_text(draw, callout, _get_font("bold", 28), 468, max_lines=4 if has_think else 5):
            if cy > callout_bottom - 42:
                break
            draw.text((1332, cy), ln, font=_get_font("bold", 28), fill=TEXT_PRIMARY)
            cy += 42
        cy += 14
    for nt in notes[:4]:
        if cy > callout_bottom - 42:
            break
        for ln in _wrap_text(draw, f"• {nt}", body_font, 468, max_lines=2):
            draw.text((1332, cy), ln, font=body_font, fill=TEXT_SECONDARY)
            cy += 34
        cy += 6

    if has_console:
        console_top = 524 if has_think else 588
        _draw_rounded_card(draw, (1296, console_top, VIDEO_WIDTH - 88, panel_bottom), fill=(10, 22, 24), outline=ACCENT_EMERALD if show_stdout_cnt > 0 else BORDER_SUBTLE, radius=22, width=2)
        draw.text((1332, console_top + 22), "> 运行输出（stdout）", font=_get_font("bold", 24), fill=ACCENT_EMERALD)
        sy = console_top + 68
        if show_stdout_cnt > 0:
            for out_line in stdout_all[:show_stdout_cnt][:5]:
                if sy > panel_bottom - 38:
                    break
                txt = f"$ {out_line[:36]}"
                draw.text((1332, sy), txt, font=_font_for_text("mono_bold", 25, txt), fill=ACCENT_EMERALD)
                sy += 36
        else:
            draw.text((1332, sy), "（等待运行输出...）", font=_get_font("regular", 24), fill=TEXT_MUTED)


def _draw_pitfall_fix(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.2/V5.3 `pitfall_fix`: reads visual.{bad_code, bad_reason, good_code, good_tip} + focus.stage with long-line auto-scaling/wrapping."""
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

    def _visual_cols(s: str) -> int:
        return sum(2 if ord(ch) > 127 else 1 for ch in s)

    max_cols = max((_visual_cols(ln) for ln in (*bad_lines, *good_lines)), default=30)
    code_size = 24 if max_cols <= 42 else (20 if max_cols <= 56 else (18 if max_cols <= 70 else 16))
    line_step = code_size + 12
    card_inner_w = 778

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
    draw.text((120, 224), "× 易错写法（高频挂分点）", font=_get_font("bold", 30), fill=ACCENT_ROSE)
    y = 282
    for ln in bad_lines:
        fnt = _font_for_text("mono", code_size, ln)
        wrapped = _wrap_text(draw, ln, fnt, card_inner_w, max_lines=2) if _text_width(draw, ln, fnt) > card_inner_w else [ln]
        for wln in wrapped:
            if y > 496:
                break
            draw.text((120, y), wln, font=fnt, fill=TEXT_PRIMARY)
            y += line_step
    if bad_reason and stage in ("why", "fix"):
        y = max(y + 20, 520)
        draw.text((120, y), "错因解析：", font=_get_font("bold", 25), fill=ACCENT_AMBER)
        y += 38
        for rln in _wrap_text(draw, bad_reason, _get_font("regular", 24), 772, max_lines=3):
            draw.text((120, y), rln, font=_get_font("regular", 24), fill=TEXT_SECONDARY)
            y += 35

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
        (1020, 224),
        "√ 正确写法（稳健 AC 规范）" if show_good else "思考：应该如何修正？",
        font=_get_font("bold", 30),
        fill=ACCENT_EMERALD if show_good else TEXT_MUTED,
    )
    if show_good:
        y = 282
        for ln in good_lines:
            fnt = _font_for_text("mono", code_size, ln)
            wrapped = _wrap_text(draw, ln, fnt, card_inner_w, max_lines=2) if _text_width(draw, ln, fnt) > card_inner_w else [ln]
            for wln in wrapped:
                if y > 690:
                    break
                draw.text((1020, y), wln, font=fnt, fill=TEXT_PRIMARY)
                y += line_step
    else:
        draw.text((1020, 320), "先定位左侧代码中的语法或边界漏洞...", font=_get_font("regular", 28), fill=TEXT_MUTED)

    # Bottom tip strip (suppressed cleanly when V5.3 think_prompt banner occupies y=784..880)
    if not _has_think_prompt(beat):
        tip_text = good_tip if show_good and good_tip else (bad_reason or beat.get("subtitle") or "")
        tip_prefix = "避坑口诀：" if show_good else "排错提示："
        tip_col = ACCENT_EMERALD if show_good else ACCENT_AMBER
        _draw_rounded_card(draw, (88, 758, 1832, 868), fill=BG_CARD, outline=tip_col, radius=18, width=2)
        tip_lines = _wrap_text(draw, f"{tip_prefix}{tip_text}", _get_font("bold", 26), 1690, max_lines=2)
        ty = 774 if len(tip_lines) > 1 else 796
        for tln in tip_lines:
            draw.text((120, ty), tln, font=_get_font("bold", 26), fill=tip_col)
            ty += 38


def _parse_hex_color(raw: str | None, default: tuple[int, int, int]) -> tuple[int, int, int]:
    if not raw or not isinstance(raw, str):
        return default
    s = raw.strip()
    if s.startswith("#") and len(s) == 7:
        try:
            return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16))
        except ValueError:
            return default
    return default


def _draw_mini_svg_primitives(
    draw: ImageDraw.ImageDraw,
    svg_str: str,
    target_box: tuple[int, int, int, int],
) -> bool:
    """Lightweight Pillow renderer for clean 420x240 V5.3 problem_brief diagram SVGs (0 Chromium)."""
    if not svg_str or "<svg" not in svg_str:
        return False
    try:
        root = ET.fromstring(svg_str)
    except Exception:
        return False

    vb = (root.attrib.get("viewBox") or "0 0 420 240").replace(",", " ").split()
    try:
        vb_x, vb_y, vb_w, vb_h = float(vb[0]), float(vb[1]), max(1.0, float(vb[2])), max(1.0, float(vb[3]))
    except Exception:
        vb_x, vb_y, vb_w, vb_h = 0.0, 0.0, 420.0, 240.0

    tx1, ty1, tx2, ty2 = target_box
    pad = 10
    avail_w = max(10.0, (tx2 - tx1) - 2 * pad)
    avail_h = max(10.0, (ty2 - ty1) - 2 * pad)
    scale = min(avail_w / vb_w, avail_h / vb_h)
    ox = tx1 + pad + (avail_w - vb_w * scale) / 2.0
    oy = ty1 + pad + (avail_h - vb_h * scale) / 2.0

    def sx(x: float) -> float:
        return ox + (x - vb_x) * scale

    def sy(y: float) -> float:
        return oy + (y - vb_y) * scale

    def _walk(elem: ET.Element, inherited: dict[str, str]) -> None:
        attrs = dict(inherited)
        attrs.update(elem.attrib)
        tag = elem.tag.split("}")[-1].lower()

        if tag == "rect":
            x = float(attrs.get("x", 0))
            y = float(attrs.get("y", 0))
            w = float(attrs.get("width", 0))
            h = float(attrs.get("height", 0))
            rx = int(float(attrs.get("rx", 0)) * scale)
            fill_s = attrs.get("fill")
            stroke_s = attrs.get("stroke")
            fill_c = None if fill_s == "none" else _parse_hex_color(fill_s, (15, 23, 42))
            stroke_c = None if (not stroke_s or stroke_s == "none") else _parse_hex_color(stroke_s, BORDER_SUBTLE)
            sw = max(1, int(round(float(attrs.get("stroke-width", 1)) * scale)))
            draw.rounded_rectangle(
                (sx(x), sy(y), sx(x + w), sy(y + h)),
                radius=max(0, rx),
                fill=fill_c,
                outline=stroke_c,
                width=sw if stroke_c else 0,
            )
        elif tag == "line":
            x1 = float(attrs.get("x1", 0))
            y1 = float(attrs.get("y1", 0))
            x2 = float(attrs.get("x2", 0))
            y2 = float(attrs.get("y2", 0))
            col = _parse_hex_color(attrs.get("stroke"), ACCENT_SKY)
            sw = max(2, int(round(float(attrs.get("stroke-width", 2)) * scale)))
            draw.line((sx(x1), sy(y1), sx(x2), sy(y2)), fill=col, width=sw)
        elif tag == "polygon":
            pts_raw = re.findall(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", attrs.get("points", ""))
            pts = [(sx(float(px)), sy(float(py))) for px, py in pts_raw]
            if len(pts) >= 3:
                col = _parse_hex_color(attrs.get("fill"), ACCENT_SKY)
                draw.polygon(pts, fill=col)
        elif tag == "circle":
            cx = float(attrs.get("cx", 0))
            cy = float(attrs.get("cy", 0))
            r = float(attrs.get("r", 10)) * scale
            fill_c = _parse_hex_color(attrs.get("fill"), BG_CARD)
            stroke_c = _parse_hex_color(attrs.get("stroke"), ACCENT_SKY)
            sw = max(2, int(round(float(attrs.get("stroke-width", 2)) * scale)))
            draw.ellipse((sx(cx) - r, sy(cy) - r, sx(cx) + r, sy(cy) + r), fill=fill_c, outline=stroke_c, width=sw)
        elif tag == "text":
            txt = (elem.text or "").strip()
            if txt:
                tx = sx(float(attrs.get("x", 0)))
                ty = sy(float(attrs.get("y", 0)))
                fsize = max(12, int(round(float(attrs.get("font-size", 14)) * scale)))
                col = _parse_hex_color(attrs.get("fill"), TEXT_PRIMARY)
                fnt = _font_for_text("mono_bold", fsize, txt)
                tw = _text_width(draw, txt, fnt)
                anchor = attrs.get("text-anchor", "start")
                dx = -tw / 2.0 if anchor == "middle" else (-tw if anchor == "end" else 0.0)
                draw.text((tx + dx, ty - fsize * 0.85), txt, font=fnt, fill=col)

        for child in elem:
            _walk(child, attrs)

    _walk(root, {})
    return True


def _draw_problem_brief(
    draw: ImageDraw.ImageDraw,
    script: dict[str, Any],
    scene: dict[str, Any],
    beat: dict[str, Any],
) -> None:
    """V5.3 `problem_brief`: Luogu/editorial-style problem statement + constraints + concrete sample card."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    stage = str(focus.get("stage") or "all").lower()

    badge = str(vis.get("badge") or script.get("stage_label") or "经典模板题")
    title = str(vis.get("title") or vis.get("problem_title") or script.get("title") or scene.get("chapter_title") or "经典模板题")
    statement = str(vis.get("statement") or "")
    io_summary = str(vis.get("io_summary") or "")
    constraints = [str(c) for c in (vis.get("constraints") or [])]
    sample_in = str(vis.get("sample_in") or "")
    sample_out = str(vis.get("sample_out") or "")
    sample_explain = str(vis.get("sample_explain") or "")
    highlight_seq = vis.get("highlight_seq") or []
    highlight_indices = {int(i) for i in (vis.get("highlight_indices") or []) if isinstance(i, int)}
    diagram_svg = str(vis.get("diagram_svg") or "")

    # Header bar (badge pill + title)
    bf = _get_font("bold", 22)
    bw = int(_text_width(draw, badge, bf)) + 36
    _draw_rounded_card(draw, (88, 118, min(680, 88 + bw), 166), fill=(24, 52, 88), outline=ACCENT_SKY, radius=14, width=2)
    draw.text((106, 128), badge[:30], font=bf, fill=ACCENT_SKY)
    title_x = min(704, 108 + bw)
    draw.text((title_x, 118), title[:32], font=_get_font("bold", 38), fill=TEXT_PRIMARY)

    st_hi = stage in ("statement", "all")
    con_hi = stage in ("constraints", "all")
    smp_hi = stage in ("sample", "all")

    # Left Top: Statement Card
    _draw_rounded_card(
        draw,
        (88, 190, 956, 540),
        fill=(20, 35, 62) if st_hi else BG_DIMMED,
        outline=ACCENT_SKY if st_hi else BORDER_DIMMED,
        radius=22,
        width=4 if st_hi else 2,
    )
    draw.text((120, 214), "题目描述（大白话精简版）", font=_get_font("bold", 26), fill=ACCENT_SKY if st_hi else TEXT_MUTED)
    sy = 264
    st_font = _get_font("regular", 28)
    for ln in _wrap_text(draw, statement, st_font, 800, max_lines=5):
        draw.text((120, sy), ln, font=st_font, fill=TEXT_PRIMARY if st_hi else TEXT_DIMMED)
        sy += 42
    if io_summary:
        _draw_rounded_card(draw, (120, 466, 924, 520), fill=BG_CARD_ALT if st_hi else (16, 24, 40), outline=BORDER_SUBTLE, radius=12, width=1)
        io_lines = _wrap_text(draw, io_summary, _get_font("regular", 22), 776, max_lines=1)
        if io_lines:
            draw.text((136, 480), io_lines[0], font=_get_font("regular", 22), fill=TEXT_SECONDARY if st_hi else TEXT_DIMMED)

    # Left Bottom: Constraints Card
    _draw_rounded_card(
        draw,
        (88, 560, 956, 764),
        fill=(38, 32, 20) if con_hi else BG_DIMMED,
        outline=ACCENT_AMBER if con_hi else BORDER_DIMMED,
        radius=22,
        width=4 if con_hi else 2,
    )
    draw.text((120, 584), "数据规模与时限（决定算法复杂度上限）", font=_get_font("bold", 25), fill=ACCENT_AMBER if con_hi else TEXT_MUTED)
    cx, cy = 120, 636
    for c_item in constraints[:6]:
        cf = _font_for_text("mono_bold", 24, c_item)
        cw = int(_text_width(draw, c_item, cf)) + 36
        if cx + cw > 928:
            cx = 120
            cy += 58
        if cy > 710:
            break
        _draw_rounded_card(
            draw,
            (cx, cy, cx + cw, cy + 48),
            fill=(52, 40, 18) if con_hi else (18, 26, 42),
            outline=ACCENT_AMBER if con_hi else BORDER_DIMMED,
            radius=14,
            width=2,
        )
        draw.text((cx + 18, cy + 10), c_item, font=cf, fill=ACCENT_AMBER if con_hi else TEXT_DIMMED)
        cx += cw + 14

    # Right Card: Concrete Sample + Sequence / Mini Graph + Explain
    _draw_rounded_card(
        draw,
        (988, 190, 1832, 764),
        fill=(14, 38, 36) if smp_hi else BG_DIMMED,
        outline=ACCENT_EMERALD if smp_hi else BORDER_DIMMED,
        radius=22,
        width=4 if smp_hi else 2,
    )
    draw.text((1020, 214), "肉眼秒懂小样例（全程复用这一组）", font=_get_font("bold", 26), fill=ACCENT_EMERALD if smp_hi else TEXT_MUTED)

    # Sample In / Out side-by-side boxes
    in_lines = [ln for ln in sample_in.splitlines() if ln.strip()][:6]
    out_lines = [ln for ln in sample_out.splitlines() if ln.strip()][:4]
    has_visual = bool(highlight_seq) or bool(diagram_svg)
    io_box_h = 164 if has_visual else 280
    io_y1, io_y2 = 258, 258 + io_box_h

    _draw_rounded_card(draw, (1020, io_y1, 1460, io_y2), fill=(11, 18, 32), outline=BORDER_SUBTLE, radius=14, width=1)
    draw.text((1038, io_y1 + 10), "输入 Input", font=_get_font("bold", 20), fill=TEXT_MUTED)
    iy = io_y1 + 40
    in_sz = 20 if len(in_lines) <= 4 else 17
    for ln in in_lines:
        draw.text((1038, iy), ln[:32], font=_font_for_text("mono", in_sz, ln), fill=TEXT_PRIMARY if smp_hi else TEXT_DIMMED)
        iy += in_sz + 4

    _draw_rounded_card(draw, (1480, io_y1, 1800, io_y2), fill=(11, 24, 24), outline=ACCENT_EMERALD if smp_hi else BORDER_DIMMED, radius=14, width=2)
    draw.text((1498, io_y1 + 10), "输出 Output", font=_get_font("bold", 20), fill=ACCENT_EMERALD if smp_hi else TEXT_MUTED)
    oy = io_y1 + 48
    for ln in out_lines:
        draw.text((1498, oy), ln[:20], font=_font_for_text("mono_bold", 30, ln), fill=ACCENT_EMERALD if smp_hi else TEXT_DIMMED)
        oy += 38

    # Optional visual highlight_seq OR SVG diagram
    vis_y1, vis_y2 = io_y2 + 16, 636
    if highlight_seq:
        seq = list(highlight_seq)[:10]
        cell_w = min(96, (780 - (len(seq) - 1) * 12) // max(1, len(seq)))
        gap = 12
        tot_w = len(seq) * cell_w + (len(seq) - 1) * gap
        sx = 1020 + (780 - tot_w) // 2
        cy_box = vis_y1 + 44
        for idx, val in enumerate(seq):
            is_h = idx in highlight_indices
            c_fill = (16, 62, 52) if (is_h and smp_hi) else BG_CARD
            c_out = ACCENT_EMERALD if (is_h and smp_hi) else BORDER_SUBTLE
            _draw_rounded_card(draw, (sx, cy_box, sx + cell_w, cy_box + 88), fill=c_fill, outline=c_out, radius=14, width=3 if is_h else 1)
            vs = str(val)
            vf = _font_for_text("mono_bold", 34, vs)
            vw = _text_width(draw, vs, vf)
            draw.text((sx + (cell_w - vw) / 2, cy_box + 22), vs, font=vf, fill=TEXT_PRIMARY if (is_h or smp_hi) else TEXT_DIMMED)
            sx += cell_w + gap
    elif diagram_svg:
        _draw_mini_svg_primitives(draw, diagram_svg, (1020, vis_y1, 1800, vis_y2))

    # Sample Explain strip at bottom of right card
    if sample_explain:
        _draw_rounded_card(draw, (1020, 646, 1800, 742), fill=(12, 26, 36), outline=BORDER_SUBTLE, radius=14, width=1)
        ey = 658
        for ln in _wrap_text(draw, f"手算说明：{sample_explain}", _get_font("regular", 23), 748, max_lines=2):
            draw.text((1038, ey), ln, font=_get_font("regular", 23), fill=TEXT_SECONDARY if smp_hi else TEXT_DIMMED)
            ey += 36

    if not _has_think_prompt(beat):
        _draw_caption_strip(draw, str(focus.get("caption") or ""), y1=784, y2=866, accent=ACCENT_SKY)


def _draw_dp_dryrun(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.3 `dp_dryrun`: aligned a[i] / dp[i] table with active cell, predecessors, best_prev arrow, formula & ans."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    heading = str(vis.get("heading") or scene.get("chapter_title") or "动态规划状态表手算推演")
    draw.text((88, 118), heading, font=_get_font("bold", 38), fill=TEXT_PRIMARY)

    meaning = str(vis.get("dp_meaning") or vis.get("rule_hint") or "")
    if meaning:
        draw.text((88, 170), meaning[:68], font=_get_font("regular", 24), fill=TEXT_SECONDARY)

    # Top-right ans badge
    ans_val = focus.get("ans")
    is_done = bool(focus.get("done")) or str(focus.get("status") or "").lower() == "done"
    if ans_val is not None:
        goal_lbl = str(vis.get("goal_label") or "当前最优 ans")
        chip = f"{goal_lbl} = {ans_val}"
        af = _get_font("bold", 26)
        aw = int(_text_width(draw, chip, af)) + 44
        ax1 = VIDEO_WIDTH - 88 - aw
        a_col = ACCENT_EMERALD if is_done else ACCENT_AMBER
        _draw_rounded_card(draw, (ax1, 118, VIDEO_WIDTH - 88, 174), fill=(18, 48, 42) if is_done else (48, 36, 16), outline=a_col, radius=16, width=3)
        draw.text((ax1 + 22, 130), chip, font=af, fill=a_col)

    arr = list(vis.get("array") or [2, 5, 3, 4, 7])[:12]
    dp_raw = focus.get("dp") if focus.get("dp") is not None else (focus.get("dp_values") or [])
    dp_vals = list(dp_raw) + [None] * max(0, len(arr) - len(dp_raw))
    active_idx = focus.get("active_idx")
    preds = {int(i) for i in (focus.get("predecessors") or []) if isinstance(i, int)}
    best_prev = focus.get("best_prev")
    idx_base = int(vis.get("index_base") or 0)

    arr_lbl = str(vis.get("array_label") or "a[i]")
    dp_lbl = str(vis.get("dp_label") or "dp[i]")

    label_col_w = 220
    gap = 14
    avail_w = (VIDEO_WIDTH - 176) - label_col_w - 20
    cell_w = min(164, (avail_w - gap * max(0, len(arr) - 1)) // max(1, len(arr)))
    row_x0 = 88 + label_col_w + 20

    # Row Y positions
    y_idx = 248
    y_arr = 294
    h_arr = 104
    y_dp = 418
    h_dp = 112

    draw.text((88, y_arr + 34), arr_lbl[:12], font=_get_font("bold", 26), fill=TEXT_SECONDARY)
    draw.text((88, y_dp + 38), dp_lbl[:12], font=_get_font("bold", 26), fill=ACCENT_SKY)

    cell_centers: dict[int, int] = {}
    for idx, val in enumerate(arr):
        cx1 = row_x0 + idx * (cell_w + gap)
        cx2 = cx1 + cell_w
        cell_centers[idx] = (cx1 + cx2) // 2

        is_act = active_idx == idx
        is_best = best_prev == idx
        is_pred = idx in preds

        # Index label
        idx_s = f"[{idx + idx_base}]"
        iw = _text_width(draw, idx_s, _get_font("mono", 22))
        draw.text((cell_centers[idx] - iw / 2, y_idx), idx_s, font=_get_font("mono", 22), fill=ACCENT_SKY if is_act else TEXT_MUTED)

        # Row 1: a[i]
        a_fill = (24, 52, 86) if is_act else ((44, 34, 18) if is_best else BG_CARD)
        a_out = ACCENT_SKY if is_act else (ACCENT_AMBER if is_best else (ACCENT_VIOLET if is_pred else BORDER_SUBTLE))
        _draw_rounded_card(draw, (cx1, y_arr, cx2, y_arr + h_arr), fill=a_fill, outline=a_out, radius=16, width=3 if (is_act or is_best) else 2)
        vs = str(val)
        vf = _font_for_text("mono_bold", 38, vs)
        vw = _text_width(draw, vs, vf)
        draw.text((cx1 + (cell_w - vw) / 2, y_arr + 28), vs, font=vf, fill=TEXT_PRIMARY)

        # Row 2: dp[i]
        dv = dp_vals[idx]
        d_str = "—" if dv is None else str(dv)
        if is_act:
            d_fill, d_out, d_col = (16, 62, 52) if is_done else (22, 58, 96), ACCENT_EMERALD if is_done else ACCENT_SKY, TEXT_PRIMARY
        elif is_best:
            d_fill, d_out, d_col = (52, 38, 16), ACCENT_AMBER, ACCENT_AMBER
        elif is_pred:
            d_fill, d_out, d_col = (30, 26, 54), ACCENT_VIOLET, TEXT_PRIMARY
        elif dv is not None:
            d_fill, d_out, d_col = BG_CARD_ALT, BORDER_SUBTLE, TEXT_PRIMARY
        else:
            d_fill, d_out, d_col = BG_DIMMED, BORDER_DIMMED, TEXT_DIMMED

        _draw_rounded_card(draw, (cx1, y_dp, cx2, y_dp + h_dp), fill=d_fill, outline=d_out, radius=16, width=4 if (is_act or is_best) else 2)
        df = _font_for_text("mono_bold", 42, d_str)
        dw = _text_width(draw, d_str, df)
        draw.text((cx1 + (cell_w - dw) / 2, y_dp + 30), d_str, font=df, fill=d_col)

        # Small tag beneath dp[i]
        if is_act:
            lbl = "当前 i"
            lw = _text_width(draw, lbl, _get_font("bold", 20))
            draw.text((cell_centers[idx] - lw / 2, y_dp + h_dp + 10), lbl, font=_get_font("bold", 20), fill=ACCENT_EMERALD if is_done else ACCENT_SKY)
        elif is_best:
            lbl = "最优前驱"
            lw = _text_width(draw, lbl, _get_font("bold", 20))
            draw.text((cell_centers[idx] - lw / 2, y_dp + h_dp + 10), lbl, font=_get_font("bold", 20), fill=ACCENT_AMBER)

    # Stepped transition connector from best_prev -> active_idx
    if isinstance(best_prev, int) and isinstance(active_idx, int) and best_prev in cell_centers and active_idx in cell_centers and best_prev != active_idx:
        x1 = cell_centers[best_prev]
        x2 = cell_centers[active_idx]
        y_top = y_dp + h_dp + 44
        y_bot = y_top + 28
        draw.line((x1, y_top - 4, x1, y_bot), fill=ACCENT_AMBER, width=4)
        draw.line((x1, y_bot, x2, y_bot), fill=ACCENT_AMBER, width=4)
        draw.line((x2, y_bot, x2, y_top + 6), fill=ACCENT_AMBER, width=4)
        draw.polygon([(x2, y_top - 4), (x2 - 9, y_top + 10), (x2 + 9, y_top + 10)], fill=ACCENT_AMBER)

    # Bottom Formula + Caption Card (clamped cleanly above y=784 when think_prompt banner is active)
    has_think = _has_think_prompt(beat)
    formula = str(focus.get("formula") or "")
    caption = str(focus.get("caption") or "")
    card_y1 = 620 if has_think else 636
    card_y2 = 772 if has_think else 864
    _draw_rounded_card(draw, (88, card_y1, VIDEO_WIDTH - 88, card_y2), fill=BG_CARD, outline=ACCENT_EMERALD if is_done else ACCENT_SKY, radius=22, width=3 if is_done else 2)
    fy = card_y1 + (22 if has_think else 32)
    if formula:
        ff = _font_for_text("mono_bold", 30 if has_think else 36, formula)
        draw.text((124, fy), formula[:68], font=ff, fill=ACCENT_AMBER if not is_done else ACCENT_EMERALD)
        fy += 48 if has_think else 66
    if caption:
        cap_font = _get_font("bold", 26 if has_think else 30)
        for ln in _wrap_text(draw, caption, cap_font, VIDEO_WIDTH - 250, max_lines=1 if has_think else 2):
            draw.text((124, fy), ln, font=cap_font, fill=TEXT_PRIMARY)
            fy += 38


def _draw_graph_dryrun(draw: ImageDraw.ImageDraw, scene: dict[str, Any], beat: dict[str, Any]) -> None:
    """V5.3 `graph_dryrun`: parametric weighted graph + arrows + live dist[] diff & min-heap pills."""
    vis = scene.get("visual") or {}
    focus = beat.get("focus") or {}
    heading = str(vis.get("heading") or scene.get("chapter_title") or "图论算法分步推演")
    draw.text((88, 120), heading, font=_get_font("bold", 38), fill=TEXT_PRIMARY)

    nodes = [n for n in (vis.get("nodes") or []) if isinstance(n, dict)]
    edges = [e for e in (vis.get("edges") or []) if isinstance(e, dict)]
    directed = bool(vis.get("directed", True))
    source_id = str(vis.get("source") if vis.get("source") is not None else vis.get("source_node", ""))

    settled = {str(x) for x in (focus.get("settled_nodes") or [])}
    active_node = str(focus.get("active_node")) if focus.get("active_node") is not None else ""
    raw_ae = focus.get("active_edge")
    active_edge: tuple[str, str] | None = None
    if isinstance(raw_ae, (list, tuple)) and len(raw_ae) >= 2:
        active_edge = (str(raw_ae[0]), str(raw_ae[1]))
    elif isinstance(raw_ae, dict) and raw_ae.get("u") is not None and raw_ae.get("v") is not None:
        active_edge = (str(raw_ae["u"]), str(raw_ae["v"]))

    dist_map = {str(k): v for k, v in (focus.get("dist") or {}).items()}
    prev_dist_map = {str(k): v for k, v in (focus.get("prev_dist") or {}).items()}
    raw_upd = focus.get("updated_nodes")
    updated_set: set[str] = set()
    updated_diff_text: dict[str, str] = {}
    if isinstance(raw_upd, dict):
        for k, v in raw_upd.items():
            updated_set.add(str(k))
            updated_diff_text[str(k)] = str(v)
    elif isinstance(raw_upd, list):
        for x in raw_upd:
            updated_set.add(str(x))

    # Left Graph Canvas
    gx1, gy1, gx2, gy2 = 88, 190, 1080, 764
    _draw_rounded_card(draw, (gx1, gy1, gx2, gy2), fill=(13, 21, 37), outline=BORDER_SUBTLE, radius=22, width=2)

    pos_map: dict[str, tuple[float, float]] = {}
    if nodes:
        xs = [float(n.get("x", 0)) for n in nodes]
        ys = [float(n.get("y", 0)) for n in nodes]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max(1.0, max_x - min_x)
        span_y = max(1.0, max_y - min_y)
        pad_x, pad_y = 110.0, 96.0
        avail_w = (gx2 - gx1) - 2 * pad_x
        avail_h = (gy2 - gy1) - 2 * pad_y
        for n in nodes:
            nid = str(n.get("id"))
            nx = gx1 + pad_x + ((float(n.get("x", 0)) - min_x) / span_x) * avail_w if max_x > min_x else (gx1 + gx2) / 2.0
            ny = gy1 + pad_y + ((float(n.get("y", 0)) - min_y) / span_y) * avail_h if max_y > min_y else (gy1 + gy2) / 2.0
            pos_map[nid] = (nx, ny)

    node_r = 36.0
    # Draw edges first
    for e in edges:
        u, v = str(e.get("u")), str(e.get("v"))
        if u not in pos_map or v not in pos_map:
            continue
        x1, y1 = pos_map[u]
        x2, y2 = pos_map[v]
        dx, dy = x2 - x1, y2 - y1
        dist_len = math.hypot(dx, dy) or 1.0
        ux, uy = dx / dist_len, dy / dist_len
        sx, sy = x1 + ux * (node_r + 3), y1 + uy * (node_r + 3)
        ex, ey = x2 - ux * (node_r + 5), y2 - uy * (node_r + 5)

        is_act_e = active_edge is not None and (active_edge == (u, v) or (not directed and active_edge == (v, u)))
        is_set_e = u in settled and v in settled
        e_col = ACCENT_AMBER if is_act_e else (ACCENT_SKY if is_set_e else (86, 108, 140))
        e_w = 5 if is_act_e else (3 if is_set_e else 2)
        draw.line((sx, sy, ex, ey), fill=e_col, width=e_w)

        if directed:
            ah_len = 16.0
            ah_w = 8.0
            bx, by = ex - ux * ah_len, ey - uy * ah_len
            px, py = -uy * ah_w, ux * ah_w
            draw.polygon([(ex, ey), (bx + px, by + py), (bx - px, by - py)], fill=e_col)

        # Edge weight pill at midpoint
        if e.get("w") is not None:
            mx, my = (sx + ex) / 2.0, (sy + ey) / 2.0
            ws = str(e["w"])
            wf = _font_for_text("mono_bold", 22, ws)
            ww = max(34, int(_text_width(draw, ws, wf)) + 18)
            _draw_rounded_card(
                draw,
                (int(mx - ww / 2), int(my - 17), int(mx + ww / 2), int(my + 17)),
                fill=(48, 36, 14) if is_act_e else (18, 34, 58),
                outline=e_col,
                radius=10,
                width=2,
            )
            tw = _text_width(draw, ws, wf)
            draw.text((mx - tw / 2, my - 13), ws, font=wf, fill=ACCENT_AMBER if is_act_e else TEXT_PRIMARY)

    # Draw nodes
    for n in nodes:
        nid = str(n.get("id"))
        if nid not in pos_map:
            continue
        nx, ny = pos_map[nid]
        lbl = str(n.get("label") or nid)
        is_act = nid == active_node
        is_set = nid in settled
        is_upd = nid in updated_set

        if is_act:
            fill, out, sw = (22, 64, 108), ACCENT_SKY, 5
        elif is_set:
            fill, out, sw = (16, 56, 48), ACCENT_EMERALD, 4
        elif is_upd:
            fill, out, sw = (48, 36, 16), ACCENT_AMBER, 4
        else:
            fill, out, sw = BG_CARD_ALT, BORDER_SUBTLE, 2

        if is_act:
            draw.ellipse((nx - node_r - 7, ny - node_r - 7, nx + node_r + 7, ny + node_r + 7), outline=ACCENT_AMBER, width=3)
        draw.ellipse((nx - node_r, ny - node_r, nx + node_r, ny + node_r), fill=fill, outline=out, width=sw)
        nf = _font_for_text("mono_bold", 30, lbl)
        nw = _text_width(draw, lbl, nf)
        draw.text((nx - nw / 2, ny - 18), lbl, font=nf, fill=TEXT_PRIMARY)

        if nid == source_id:
            sf = _get_font("bold", 19)
            sw_txt = _text_width(draw, "起点", sf)
            draw.text((nx - sw_txt / 2, ny + node_r + 8), "起点", font=sf, fill=ACCENT_SKY)

    # Right Top: dist[] table
    rx1, rx2 = 1112, 1832
    _draw_rounded_card(draw, (rx1, 190, rx2, 502), fill=BG_CARD, outline=BORDER_SUBTLE, radius=22, width=2)
    dist_title = str(vis.get("dist_label") or "最短路表 dist[]")
    draw.text((rx1 + 28, 212), dist_title, font=_get_font("bold", 26), fill=ACCENT_SKY)

    node_ids_ordered = [str(n.get("id")) for n in nodes] or sorted(dist_map.keys())
    dy = 264
    row_h = min(54, 224 // max(1, len(node_ids_ordered)))
    for nid in node_ids_ordered[:6]:
        is_set = nid in settled
        is_upd = nid in updated_set
        cur_v = dist_map.get(nid)
        cur_s = "∞" if cur_v is None else str(cur_v)

        if nid in updated_diff_text:
            val_txt = updated_diff_text[nid]
        elif is_upd and nid in prev_dist_map and prev_dist_map[nid] != cur_v:
            prev_s = "∞" if prev_dist_map[nid] is None else str(prev_dist_map[nid])
            val_txt = f"{prev_s} -> {cur_s}"
        else:
            val_txt = cur_s

        r_fill = (44, 34, 16) if is_upd else ((16, 44, 38) if is_set else BG_CARD_ALT)
        r_out = ACCENT_AMBER if is_upd else (ACCENT_EMERALD if is_set else BORDER_SUBTLE)
        _draw_rounded_card(draw, (rx1 + 28, dy, rx2 - 28, dy + row_h - 8), fill=r_fill, outline=r_out, radius=12, width=2)
        tag_s = f"点 {nid}" + ("  √已定" if is_set else "")
        draw.text((rx1 + 48, dy + 10), tag_s, font=_get_font("bold", 22), fill=ACCENT_EMERALD if is_set else TEXT_PRIMARY)
        vf = _font_for_text("mono_bold", 26, val_txt)
        vw = _text_width(draw, val_txt, vf)
        draw.text((rx2 - 52 - vw, dy + 8), val_txt, font=vf, fill=ACCENT_AMBER if is_upd else (ACCENT_EMERALD if is_set else TEXT_PRIMARY))
        dy += row_h

    # Right Bottom: Min-Heap / Queue / State Tracker pills
    _draw_rounded_card(draw, (rx1, 522, rx2, 764), fill=BG_CARD, outline=BORDER_SUBTLE, radius=22, width=2)
    heap_items = list(focus.get("heap") or [])
    is_structured_heap = any(isinstance(item, (dict, list, tuple)) for item in heap_items) or ("最短路" in dist_title)
    heap_title = str(vis.get("heap_label") or ("小根堆 priority_queue（堆顶最小）" if is_structured_heap else "当前队列 / 状态追踪"))
    draw.text((rx1 + 28, 544), heap_title, font=_get_font("bold", 24), fill=ACCENT_VIOLET)
    if not heap_items:
        empty_msg = "（堆已空 · 全部可达点最短路已确定）" if is_structured_heap else "（推演步骤已全部完成）"
        draw.text((rx1 + 28, 616), empty_msg, font=_get_font("regular", 24), fill=TEXT_MUTED)
    else:
        hx, hy = rx1 + 28, 598
        max_pill_w = (rx2 - 28) - (rx1 + 28)
        for h_idx, h_item in enumerate(heap_items[:8]):
            if isinstance(h_item, dict):
                h_txt = f"(d={h_item.get('dist')}, #{h_item.get('node')})"
                if h_idx == 0:
                    h_txt = f"TOP {h_txt}"
            elif isinstance(h_item, (list, tuple)) and len(h_item) >= 2:
                h_txt = f"({h_item[0]}, #{h_item[1]})"
                if h_idx == 0:
                    h_txt = f"TOP {h_txt}"
            else:
                h_txt = str(h_item)
            hf = _font_for_text("mono_bold", 22, h_txt)
            hw = int(_text_width(draw, h_txt, hf)) + 30
            if hw > max_pill_w:
                hf = _font_for_text("mono_bold", 19, h_txt)
                hw = min(max_pill_w, int(_text_width(draw, h_txt, hf)) + 26)
            if hx > rx1 + 28 and hx + hw > rx2 - 28:
                hx = rx1 + 28
                hy += 56
            if hy > 704:
                break
            _draw_rounded_card(
                draw,
                (hx, hy, hx + hw, hy + 46),
                fill=(24, 52, 88) if h_idx == 0 else BG_CARD_ALT,
                outline=ACCENT_SKY if h_idx == 0 else BORDER_SUBTLE,
                radius=14,
                width=3 if h_idx == 0 else 1,
            )
            draw.text((hx + 15, hy + 10), h_txt, font=hf, fill=ACCENT_SKY if h_idx == 0 else TEXT_SECONDARY)
            hx += hw + 12

    if not _has_think_prompt(beat):
        _draw_caption_strip(draw, str(focus.get("caption") or ""), y1=784, y2=866, accent=ACCENT_EMERALD if focus.get("done") else ACCENT_SKY)


def _draw_think_prompt_banner(draw: ImageDraw.ImageDraw, beat: dict[str, Any]) -> None:
    """V5.3 active thinking prompt banner rendered cleanly above subtitle bar during think_pause_ms."""
    prompt = str(beat.get("think_prompt") or "").strip()
    if not prompt:
        return
    pause_ms = int(beat.get("think_pause_ms") or 0)
    _draw_rounded_card(
        draw,
        (88, 784, VIDEO_WIDTH - 88, 880),
        fill=(48, 33, 12),
        outline=ACCENT_AMBER,
        radius=18,
        width=3,
    )
    badge = f"思考留白 {pause_ms / 1000.0:.1f}s" if pause_ms > 0 else "停下来想一想"
    bf = _get_font("bold", 22)
    bw = int(_text_width(draw, badge, bf)) + 34
    _draw_rounded_card(
        draw,
        (114, 804, 114 + bw, 858),
        fill=(84, 54, 14),
        outline=ACCENT_AMBER,
        radius=14,
        width=2,
    )
    draw.text((131, 816), badge, font=bf, fill=ACCENT_AMBER)

    tx = 132 + bw
    max_w = (VIDEO_WIDTH - 114) - tx
    pf = _get_font("bold", 27)
    lines = _wrap_text(draw, prompt, pf, max_w, max_lines=2)
    ty = 800 if len(lines) > 1 else 814
    for ln in lines:
        draw.text((tx, ty), ln, font=pf, fill=TEXT_PRIMARY)
        ty += 36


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
    if show_closing and closing and not _has_think_prompt(beat):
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
    elif scene_type == "problem_brief":
        _draw_problem_brief(draw, script, scene, beat)
    elif scene_type == "concept_visual":
        _draw_concept_visual(draw, scene, beat)
    elif scene_type == "array_dryrun":
        _draw_array_dryrun(draw, scene, beat)
    elif scene_type == "dp_dryrun":
        _draw_dp_dryrun(draw, scene, beat)
    elif scene_type == "graph_dryrun":
        _draw_graph_dryrun(draw, scene, beat)
    elif scene_type == "code_walkthrough":
        _draw_code_walkthrough(draw, scene, beat)
    elif scene_type == "pitfall_fix":
        _draw_pitfall_fix(draw, scene, beat)
    else:
        _draw_summary_close(draw, scene, beat)

    _draw_think_prompt_banner(draw, beat)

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
