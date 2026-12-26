from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

# Commercial academic palette (智竞学堂 V3)
NAVY_HEADER = RGBColor(0x1E, 0x3A, 0x8A)  # #1E3A8A
NAVY_DARK = RGBColor(0x0F, 0x17, 0x2A)    # #0F172A
ACCENT_BLUE = RGBColor(0x25, 0x63, 0xEB)  # #2563EB
ACCENT_CYAN = RGBColor(0x38, 0xBD, 0xF8)  # #38BDF8
SLATE_BG = RGBColor(0xF8, 0xFA, 0xFC)     # #F8FAFC
CARD_BG = RGBColor(0xFF, 0xFF, 0xFF)      # #FFFFFF
CARD_BORDER = RGBColor(0xCB, 0xD5, 0xE1)  # #CBD5E1
ZEBRA_ROW = RGBColor(0xF1, 0xF5, 0xF9)    # #F1F5F9
TEXT_DARK = RGBColor(0x0F, 0x17, 0x2A)    # #0F172A
TEXT_BODY = RGBColor(0x1E, 0x29, 0x3B)    # #1E293B
TEXT_MUTED = RGBColor(0x64, 0x74, 0x8B)   # #64748B
CODE_BG = RGBColor(0x0F, 0x17, 0x2A)      # #0F172A
CODE_HEADER = RGBColor(0x1E, 0x29, 0x3B)  # #1E293B
CODE_FG = RGBColor(0xE2, 0xE8, 0xF0)      # #E2E8F0
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
SOFT_BLUE = RGBColor(0xDB, 0xEA, 0xFE)    # #DBEAFE


def _clean_inline_md(text: str) -> str:
    """Clean markdown inline artifacts while keeping mathematical readability."""
    s = text.strip()
    s = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.replace("`", "")
    # Clean common LaTeX wrappers for PowerPoint readability
    s = re.sub(r"\$\$([^$]+)\$\$", r"\1", s)
    s = re.sub(r"\$([^$]+)\$", r"\1", s)
    s = (
        s.replace(r"\le", "≤")
        .replace(r"\ge", "≥")
        .replace(r"\times", "×")
        .replace(r"\cdot", "·")
        .replace(r"\sim", "~")
        .replace(r"\rightarrow", "→")
        .replace(r"\to", "→")
        .replace(r"\ne", "≠")
        .replace(r"\infty", "∞")
    )
    return s.strip()


def _estimate_visual_lines(text: str, chars_per_line: int) -> int:
    if not text:
        return 1
    # CJK chars roughly take ~1.7x width of ASCII
    weighted = 0.0
    for ch in text:
        weighted += 1.75 if ord(ch) > 127 else 1.0
    return max(1, math.ceil(weighted / max(12, chars_per_line)))


def _parse_markdown_table(lines: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for ln in lines:
        raw = ln.strip().strip("|")
        cells = [_clean_inline_md(c) for c in raw.split("|")]
        if not cells:
            continue
        # Skip separator line like --- | :---: | ---
        if all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in cells if c):
            continue
        rows.append(cells)
    if not rows:
        return []
    col_cnt = max(len(r) for r in rows)
    return [r + [""] * (col_cnt - len(r)) for r in rows]


def _split_slides(slides_md: str, fallback_title: str) -> list[dict[str, Any]]:
    raw = (slides_md or "").strip()
    if not raw:
        return [{"title": fallback_title, "bullets": ["智竞学堂标准课堂课件"], "code": "", "table": []}]

    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3 and ("marp:" in parts[1].lower() or "theme:" in parts[1].lower()):
            raw = parts[2].strip()

    chunks = [c.strip() for c in re.split(r"\n\s*---\s*\n", raw) if c.strip()]
    slides: list[dict[str, Any]] = []

    for idx, chunk in enumerate(chunks):
        code_blocks = re.findall(r"```[a-zA-Z0-9_+-]*\n([\s\S]*?)```", chunk)
        code_text = "\n\n".join(b.rstrip() for b in code_blocks if b.strip())
        no_code = re.sub(r"```[a-zA-Z0-9_+-]*\n[\s\S]*?```", "", chunk)

        title = ""
        bullets: list[str] = []
        table_lines: list[str] = []
        in_table = False

        for line in no_code.splitlines():
            s = line.strip()
            if not s:
                if in_table:
                    in_table = False
                continue
            if s.startswith("|") and s.count("|") >= 2:
                table_lines.append(s)
                in_table = True
                continue
            in_table = False
            if s.startswith("#"):
                cleaned = _clean_inline_md(s.lstrip("#").strip())
                if not title:
                    title = cleaned
                else:
                    bullets.append(f"**{cleaned}**")
            elif s.startswith(("- ", "* ", "+ ")):
                bullets.append(_clean_inline_md(s[2:].strip()))
            elif re.match(r"^\d+[.)]\s+", s):
                bullets.append(_clean_inline_md(s))
            elif s.startswith(">"):
                bullets.append(_clean_inline_md(s.lstrip("> ").strip()))
            else:
                bullets.append(_clean_inline_md(s))

        table = _parse_markdown_table(table_lines) if table_lines else []
        slide_title = title or (fallback_title if idx == 0 else f"{fallback_title} ({idx + 1})")

        # Overflow guard: split long code blocks or overly dense bullet lists cleanly into continuation slides
        code_lines = code_text.splitlines() if code_text else []
        if len(code_lines) > 22:
            # Put bullets + first 20 lines on primary slide, remainder on continuation slide
            first_code = "\n".join(code_lines[:20])
            rest_code = "\n".join(code_lines[20:42])
            slides.append(
                {
                    "title": slide_title,
                    "bullets": bullets[:6],
                    "code": first_code,
                    "table": table[:6],
                    "is_cover": idx == 0,
                }
            )
            if rest_code.strip():
                slides.append(
                    {
                        "title": f"{slide_title}（代码续）",
                        "bullets": bullets[6:10],
                        "code": rest_code,
                        "table": [],
                        "is_cover": False,
                    }
                )
            continue

        # Bullet pagination guard so zero text ever overflows past 7.5 in
        cpl = 44 if code_text else 78
        max_visual_lines = 13 if (code_text or table) else 15
        if bullets:
            cur_batch: list[str] = []
            cur_lines = 0
            batches: list[list[str]] = []
            for b in bullets:
                est = _estimate_visual_lines(b.replace("**", ""), cpl) + 1
                if cur_batch and (cur_lines + est > max_visual_lines or len(cur_batch) >= 8):
                    batches.append(cur_batch)
                    cur_batch = [b]
                    cur_lines = est
                else:
                    cur_batch.append(b)
                    cur_lines += est
            if cur_batch:
                batches.append(cur_batch)

            for bi, batch in enumerate(batches):
                slides.append(
                    {
                        "title": slide_title if bi == 0 else f"{slide_title}（续）",
                        "bullets": batch,
                        "code": code_text if bi == 0 else "",
                        "table": table[:7] if bi == 0 else [],
                        "is_cover": (idx == 0 and bi == 0),
                    }
                )
        else:
            slides.append(
                {
                    "title": slide_title,
                    "bullets": [],
                    "code": code_text,
                    "table": table[:8],
                    "is_cover": idx == 0,
                }
            )

    return slides or [{"title": fallback_title, "bullets": [], "code": "", "table": [], "is_cover": True}]


def _add_formatted_bullet_paragraph(tf, text: str, *, is_first: bool, font_size: int, color: RGBColor) -> None:
    p = tf.paragraphs[0] if is_first else tf.add_paragraph()
    p.space_after = Pt(8)
    p.line_spacing = 1.22

    # Render bullet prefix
    r_dot = p.add_run()
    r_dot.text = "▪  "
    r_dot.font.size = Pt(font_size)
    r_dot.font.bold = True
    r_dot.font.color.rgb = ACCENT_BLUE

    # Parse **bold** segments cleanly
    parts = re.split(r"(\*\*[^*]+\*\*)", text)
    for seg in parts:
        if not seg:
            continue
        run = p.add_run()
        if seg.startswith("**") and seg.endswith("**") and len(seg) > 4:
            run.text = seg[2:-2]
            run.font.bold = True
            run.font.color.rgb = NAVY_DARK
        else:
            run.text = seg.replace("**", "")
            run.font.bold = False
            run.font.color.rgb = color
        run.font.size = Pt(font_size)
        run.font.name = "Microsoft YaHei"


def _render_cover_slide(slide, sdata: dict[str, Any], deck_title: str, total_slides: int) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = SLATE_BG

    # Full-width commercial navy hero band
    hero = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(3.85))
    hero.fill.solid()
    hero.fill.fore_color.rgb = NAVY_HEADER
    hero.line.fill.background()

    # Accent vertical strip on left
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.22), Inches(7.5))
    bar.fill.solid()
    bar.fill.fore_color.rgb = ACCENT_CYAN
    bar.line.fill.background()

    # Brand badge pill
    badge = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.85), Inches(0.65), Inches(3.35), Inches(0.45))
    badge.fill.solid()
    badge.fill.fore_color.rgb = ACCENT_BLUE
    badge.line.fill.background()
    btf = badge.text_frame
    btf.vertical_anchor = MSO_ANCHOR.MIDDLE
    bp = btf.paragraphs[0]
    bp.text = "智竞学堂 · OI 竞赛精品课堂"
    bp.alignment = PP_ALIGN.CENTER
    bp.font.size = Pt(13)
    bp.font.bold = True
    bp.font.name = "Microsoft YaHei"
    bp.font.color.rgb = WHITE

    # Main cover title
    tb = slide.shapes.add_textbox(Inches(0.85), Inches(1.35), Inches(11.6), Inches(2.15))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = str(sdata["title"])
    p.font.size = Pt(38 if len(str(sdata["title"])) <= 22 else 32)
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.font.color.rgb = WHITE

    # White info card below hero
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.85), Inches(4.15), Inches(11.65), Inches(2.55))
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    card.line.color.rgb = CARD_BORDER
    card.line.width = Pt(1)

    bullets = list(sdata.get("bullets") or [])
    if not bullets:
        bullets = [f"本节专题：{deck_title}", "结构：痛点引入 → 核心推导 → 手模演示 → C++17 模板 → 经典母题与避坑"]

    ctf = card.text_frame
    ctf.word_wrap = True
    ctf.margin_left = Inches(0.35)
    ctf.margin_right = Inches(0.35)
    ctf.margin_top = Inches(0.25)
    ctf.margin_bottom = Inches(0.2)
    f_size = 18 if len(bullets) <= 4 else 15
    for bi, btxt in enumerate(bullets[:6]):
        _add_formatted_bullet_paragraph(ctf, btxt, is_first=(bi == 0), font_size=f_size, color=TEXT_BODY)

    # Clean footer
    fb = slide.shapes.add_textbox(Inches(0.85), Inches(6.95), Inches(11.65), Inches(0.35))
    fp = fb.text_frame.paragraphs[0]
    fp.text = f"智竞学堂 · 68 节点标准 OI 课程体系  |  1 / {total_slides}"
    fp.font.size = Pt(11)
    fp.font.name = "Microsoft YaHei"
    fp.font.color.rgb = TEXT_MUTED


def _render_table(slide, table_data: list[list[str]], left, top, width, height) -> None:
    rows = min(len(table_data), 7)
    cols = min(len(table_data[0]), 6)
    if rows <= 0 or cols <= 0:
        return
    shape = slide.shapes.add_table(rows, cols, left, top, width, height)
    tbl = shape.table
    for r_idx in range(rows):
        for c_idx in range(cols):
            cell = tbl.cell(r_idx, c_idx)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if r_idx == 0:
                cell.fill.fore_color.rgb = NAVY_HEADER
            else:
                cell.fill.fore_color.rgb = CARD_BG if r_idx % 2 == 1 else ZEBRA_ROW
            p = cell.text_frame.paragraphs[0]
            p.text = str(table_data[r_idx][c_idx])[:60]
            p.font.name = "Microsoft YaHei"
            p.font.size = Pt(13 if r_idx == 0 else 12)
            p.font.bold = (r_idx == 0)
            p.font.color.rgb = WHITE if r_idx == 0 else TEXT_BODY


def _render_code_card(slide, code: str, left, top, width, height) -> None:
    # Dark code container
    cbox = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    cbox.fill.solid()
    cbox.fill.fore_color.rgb = CODE_BG
    cbox.line.color.rgb = CODE_HEADER
    cbox.line.width = Pt(1)

    # Top macOS-style title bar strip inside code card
    hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, Inches(0.36))
    hdr.fill.solid()
    hdr.fill.fore_color.rgb = CODE_HEADER
    hdr.line.fill.background()
    htf = hdr.text_frame
    htf.vertical_anchor = MSO_ANCHOR.MIDDLE
    htf.margin_left = Inches(0.18)
    hp = htf.paragraphs[0]
    hp.text = "C++17 / 算法核心实现"
    hp.font.size = Pt(11)
    hp.font.bold = True
    hp.font.name = "Consolas"
    hp.font.color.rgb = ACCENT_CYAN

    # Code body text
    code_tb = slide.shapes.add_textbox(left + Inches(0.18), top + Inches(0.42), width - Inches(0.36), height - Inches(0.52))
    ctf = code_tb.text_frame
    ctf.word_wrap = True
    lines = code.splitlines()[:22]
    font_pt = 13 if len(lines) <= 13 else (11 if len(lines) <= 18 else 10)
    for li, line in enumerate(lines):
        cp = ctf.paragraphs[0] if li == 0 else ctf.add_paragraph()
        cp.text = line[:96]
        cp.font.name = "Consolas"
        cp.font.size = Pt(font_pt)
        cp.font.color.rgb = CODE_FG
        cp.line_spacing = 1.12


def generate_pptx_from_slides(slides_md: str, title: str, output_path: Path) -> int:
    """Render Marp-style slides_md into a commercial 16:9 classroom .pptx deck with overflow guards."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    slides = _split_slides(slides_md, title)
    total = len(slides)

    for idx, sdata in enumerate(slides):
        slide = prs.slides.add_slide(blank_layout)
        if sdata.get("is_cover"):
            _render_cover_slide(slide, sdata, title, total)
            continue

        # Crisp slate background
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = SLATE_BG

        # Commercial navy header bar (#1E3A8A)
        hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(1.02))
        hdr.fill.solid()
        hdr.fill.fore_color.rgb = NAVY_HEADER
        hdr.line.fill.background()

        # Thin cyan accent line under header
        subline = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(1.02), Inches(13.333), Inches(0.05))
        subline.fill.solid()
        subline.fill.fore_color.rgb = ACCENT_CYAN
        subline.line.fill.background()

        # Header title
        tb = slide.shapes.add_textbox(Inches(0.65), Inches(0.16), Inches(9.8), Inches(0.72))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        title_str = str(sdata["title"])
        p.text = title_str
        p.font.size = Pt(24 if len(title_str) <= 28 else 20)
        p.font.bold = True
        p.font.name = "Microsoft YaHei"
        p.font.color.rgb = WHITE

        # Top-right chapter pill
        pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(10.65), Inches(0.28), Inches(2.05), Inches(0.46))
        pill.fill.solid()
        pill.fill.fore_color.rgb = ACCENT_BLUE
        pill.line.fill.background()
        ptf = pill.text_frame
        ptf.vertical_anchor = MSO_ANCHOR.MIDDLE
        pp = ptf.paragraphs[0]
        pp.text = f"Slide {idx + 1} / {total}"
        pp.alignment = PP_ALIGN.CENTER
        pp.font.size = Pt(12)
        pp.font.bold = True
        pp.font.name = "Microsoft YaHei"
        pp.font.color.rgb = WHITE

        bullets: list[str] = list(sdata.get("bullets") or [])
        code: str = str(sdata.get("code") or "")
        table: list[list[str]] = list(sdata.get("table") or [])

        content_top = Inches(1.28)
        content_h = Inches(5.42)

        if code and bullets:
            # Two-column layout: White bullets card (left) + Dark code card (right)
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), content_top, Inches(5.45), content_h)
            card.fill.solid()
            card.fill.fore_color.rgb = CARD_BG
            card.line.color.rgb = CARD_BORDER
            card.line.width = Pt(1)
            ctf = card.text_frame
            ctf.word_wrap = True
            ctf.margin_left = Inches(0.26)
            ctf.margin_right = Inches(0.22)
            ctf.margin_top = Inches(0.22)
            f_pt = 16 if len(bullets) <= 5 else 14
            for bi, btxt in enumerate(bullets):
                _add_formatted_bullet_paragraph(ctf, btxt, is_first=(bi == 0), font_size=f_pt, color=TEXT_BODY)

            _render_code_card(slide, code, Inches(6.32), content_top, Inches(6.38), content_h)

        elif code:
            _render_code_card(slide, code, Inches(0.65), content_top, Inches(12.05), content_h)

        elif table and bullets:
            # Top bullets card + Bottom styled table
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), content_top, Inches(12.05), Inches(2.15))
            card.fill.solid()
            card.fill.fore_color.rgb = CARD_BG
            card.line.color.rgb = CARD_BORDER
            card.line.width = Pt(1)
            ctf = card.text_frame
            ctf.word_wrap = True
            ctf.margin_left = Inches(0.28)
            ctf.margin_top = Inches(0.18)
            for bi, btxt in enumerate(bullets[:4]):
                _add_formatted_bullet_paragraph(ctf, btxt, is_first=(bi == 0), font_size=15, color=TEXT_BODY)
            _render_table(slide, table, Inches(0.65), Inches(3.60), Inches(12.05), Inches(3.05))

        elif table:
            _render_table(slide, table, Inches(0.65), content_top, Inches(12.05), Inches(4.8))

        elif bullets:
            # Full-width white academic content card
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), content_top, Inches(12.05), content_h)
            card.fill.solid()
            card.fill.fore_color.rgb = CARD_BG
            card.line.color.rgb = CARD_BORDER
            card.line.width = Pt(1)
            ctf = card.text_frame
            ctf.word_wrap = True
            ctf.margin_left = Inches(0.36)
            ctf.margin_right = Inches(0.36)
            ctf.margin_top = Inches(0.28)
            total_est = sum(_estimate_visual_lines(b.replace("**", ""), 74) for b in bullets)
            f_pt = 19 if total_est <= 8 else (17 if total_est <= 12 else 15)
            for bi, btxt in enumerate(bullets):
                _add_formatted_bullet_paragraph(ctf, btxt, is_first=(bi == 0), font_size=f_pt, color=TEXT_BODY)

        # Crisp footer strip
        fline = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.65), Inches(6.88), Inches(12.05), Inches(0.015))
        fline.fill.solid()
        fline.fill.fore_color.rgb = CARD_BORDER
        fline.line.fill.background()

        fb = slide.shapes.add_textbox(Inches(0.65), Inches(6.95), Inches(9.5), Inches(0.35))
        fp = fb.text_frame.paragraphs[0]
        fp.text = f"智竞学堂 · {title}"
        fp.font.size = Pt(11)
        fp.font.name = "Microsoft YaHei"
        fp.font.color.rgb = TEXT_MUTED

        pb = slide.shapes.add_textbox(Inches(10.5), Inches(6.95), Inches(2.2), Inches(0.35))
        pp2 = pb.text_frame.paragraphs[0]
        pp2.text = f"{idx + 1} / {total}"
        pp2.alignment = PP_ALIGN.RIGHT
        pp2.font.size = Pt(11)
        pp2.font.bold = True
        pp2.font.name = "Microsoft YaHei"
        pp2.font.color.rgb = NAVY_HEADER

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return total
