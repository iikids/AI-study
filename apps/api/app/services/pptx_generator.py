from __future__ import annotations

import re
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt


def _split_slides(slides_md: str, fallback_title: str) -> list[dict[str, object]]:
    raw = (slides_md or "").strip()
    if not raw:
        return [{"title": fallback_title, "bullets": ["智竞学堂标准交互课件"], "code": ""}]

    # Strip optional YAML frontmatter (Marp header)
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3 and ("marp:" in parts[1].lower() or "theme:" in parts[1].lower()):
            raw = parts[2].strip()

    chunks = [c.strip() for c in re.split(r"\n\s*---\s*\n", raw) if c.strip()]
    slides: list[dict[str, object]] = []
    for idx, chunk in enumerate(chunks):
        code_blocks = re.findall(r"```[a-zA-Z0-9_+-]*\n([\s\S]*?)```", chunk)
        code_text = "\n\n".join(b.strip() for b in code_blocks if b.strip())
        no_code = re.sub(r"```[a-zA-Z0-9_+-]*\n[\s\S]*?```", "", chunk)

        title = ""
        bullets: list[str] = []
        for line in no_code.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("#"):
                cleaned = s.lstrip("#").strip()
                if not title:
                    title = cleaned
                else:
                    bullets.append(cleaned)
            elif s.startswith(("- ", "* ", "+ ")):
                bullets.append(s[2:].strip())
            elif re.match(r"^\d+[.)]\s+", s):
                bullets.append(s)
            elif not s.startswith(">"):
                bullets.append(s)
            else:
                bullets.append(s.lstrip("> ").strip())

        slides.append(
            {
                "title": title or (fallback_title if idx == 0 else f"{fallback_title} ({idx + 1})"),
                "bullets": bullets[:10],
                "code": code_text[:1500],
            }
        )
    return slides or [{"title": fallback_title, "bullets": [], "code": ""}]


def generate_pptx_from_slides(slides_md: str, title: str, output_path: Path) -> int:
    """Render Marp-style slides_md into a clean 16:9 academic .pptx file."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    bg_color = RGBColor(0xF8, 0xFA, 0xFC)
    accent_color = RGBColor(0x1D, 0x4E, 0xD8)
    text_dark = RGBColor(0x0F, 0x17, 0x2A)
    text_muted = RGBColor(0x47, 0x55, 0x69)
    code_bg = RGBColor(0x0F, 0x17, 0x2A)
    code_fg = RGBColor(0xE2, 0xE8, 0xF0)

    slides = _split_slides(slides_md, title)
    for idx, sdata in enumerate(slides):
        slide = prs.slides.add_slide(blank_layout)
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = bg_color

        # Top accent stripe
        stripe = slide.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(0.12))
        stripe.fill.solid()
        stripe.fill.fore_color.rgb = accent_color
        stripe.line.fill.background()

        # Title box
        tb = slide.shapes.add_textbox(Inches(0.8), Inches(0.45), Inches(11.7), Inches(0.95))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = str(sdata["title"])
        p.font.size = Pt(34 if idx == 0 else 28)
        p.font.bold = True
        p.font.color.rgb = accent_color if idx == 0 else text_dark

        bullets = list(sdata["bullets"])  # type: ignore[arg-type]
        code = str(sdata["code"])

        if code:
            # Left bullets + Right code panel
            if bullets:
                bb = slide.shapes.add_textbox(Inches(0.8), Inches(1.55), Inches(5.4), Inches(5.2))
                btf = bb.text_frame
                btf.word_wrap = True
                for bi, btxt in enumerate(bullets):
                    bp = btf.paragraphs[0] if bi == 0 else btf.add_paragraph()
                    bp.text = f"• {btxt}"
                    bp.font.size = Pt(17)
                    bp.font.color.rgb = text_dark
                    bp.space_after = Pt(10)
                code_left, code_w = Inches(6.45), Inches(6.1)
            else:
                code_left, code_w = Inches(0.8), Inches(11.7)

            cbox = slide.shapes.add_shape(1, code_left, Inches(1.55), code_w, Inches(5.2))
            cbox.fill.solid()
            cbox.fill.fore_color.rgb = code_bg
            cbox.line.fill.background()
            ctf = cbox.text_frame
            ctf.word_wrap = True
            ctf.margin_left = Inches(0.2)
            ctf.margin_top = Inches(0.2)
            cp = ctf.paragraphs[0]
            cp.text = code
            cp.font.name = "Consolas"
            cp.font.size = Pt(12)
            cp.font.color.rgb = code_fg
        elif bullets:
            bb = slide.shapes.add_textbox(Inches(0.8), Inches(1.6), Inches(11.7), Inches(5.1))
            btf = bb.text_frame
            btf.word_wrap = True
            for bi, btxt in enumerate(bullets):
                bp = btf.paragraphs[0] if bi == 0 else btf.add_paragraph()
                bp.text = f"• {btxt}"
                bp.font.size = Pt(20)
                bp.font.color.rgb = text_dark
                bp.space_after = Pt(12)

        # Footer page number
        fb = slide.shapes.add_textbox(Inches(0.8), Inches(6.95), Inches(11.7), Inches(0.35))
        ftf = fb.text_frame
        fp = ftf.paragraphs[0]
        fp.text = f"智竞学堂 · {title}  |  {idx + 1} / {len(slides)}"
        fp.font.size = Pt(11)
        fp.font.color.rgb = text_muted

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return len(slides)
