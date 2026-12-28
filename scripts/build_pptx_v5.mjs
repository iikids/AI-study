/**
 * V5.2 Dual-Track Structured Minimalist Native-Editable PPTX Exporter (PptxGenJS + Resvg HiDPI SVG).
 *
 * Design philosophy:
 *   - Grammar Track (Phase 0-1) & Algorithm Template-Problem Track (Phase 2-5)
 *   - Top minimalist Step Ribbon (`lesson.steps` + active `slide.step_index`) on every slide
 *   - Clean Template Problem Card (`slide.problem_card`) + Brute-Force vs Optimal Comparison
 *   - One Slide = One Idea, generous whitespace, calm readable typography, zero rainbow bars,
 *     zero neon glows, zero fake English badges, 100% native editable <a:t> text.
 *
 * Outputs:
 *   packages/shared-specs/v5/samples/p0_01_computer_env_v5_2.pptx
 *   packages/shared-specs/v5/samples/p2_04_binary_search_v5_2.pptx
 *
 * Usage:
 *   node scripts/build_pptx_v5.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import PptxGenJS from 'pptxgenjs';
import { Resvg } from '@resvg/resvg-js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '..');
const SAMPLES_DIR = path.join(ROOT, 'packages', 'shared-specs', 'v5', 'samples');
const INPUT_JSON = path.join(SAMPLES_DIR, 'slides_samples_2.json');

const FONT_ZH = 'Microsoft YaHei';
const FONT_CODE = 'Consolas';

const THEMES = {
  clean_light: {
    bg: 'FFFDF9',
    card: 'FFFFFF',
    cardSubtle: 'F8FAFC',
    border: 'E2E8F0',
    title: '1E293B',
    body: '334155',
    muted: '64748B',
    primary: '2563EB',
    primarySoft: 'EFF6FF',
    accent: 'EA580C',
    accentSoft: 'FFF7ED',
    bad: 'DC2626',
    badSoft: 'FEF2F2',
    good: '059669',
    goodSoft: 'ECFDF5',
    codeBg: '1E293B',
    codeText: 'F8FAFC',
    codeDim: '64748B',
    codeHiBg: '263B59',
    codeHiBar: '38BDF8',
  },
  clean_dark: {
    bg: '0F172A',
    card: '162033',
    cardSubtle: '1C2840',
    border: '26344B',
    title: 'F8FAFC',
    body: 'CBD5E1',
    muted: '94A3B8',
    primary: '38BDF8',
    primarySoft: '122B43',
    accent: '38BDF8',
    accentSoft: '122B43',
    bad: 'F87171',
    badSoft: '2A1A22',
    good: '34D399',
    goodSoft: '122A25',
    codeBg: '0B1120',
    codeText: 'F1F5F9',
    codeDim: '475569',
    codeHiBg: '152E47',
    codeHiBar: '38BDF8',
  },
};

function svgToPngDataUri(svgStr, width = 1720) {
  const resvg = new Resvg(svgStr, {
    fitTo: { mode: 'width', value: width },
    font: { loadSystemFonts: true, defaultFontFamily: 'Microsoft YaHei' },
  });
  return `image/png;base64,${Buffer.from(resvg.render().asPng()).toString('base64')}`;
}

function addMinimalChrome(pptx, slide, T, lesson, pageIdx, totalPages) {
  slide.background = { color: T.bg };
  slide.addShape(pptx.ShapeType.line, {
    x: 0.72, y: 6.98, w: 11.89, h: 0,
    line: { color: T.border, pt: 0.75 },
  });
  const trackLabel = lesson.track === 'grammar' ? '语法课' : lesson.track === 'algorithm' ? '算法模板课' : '';
  const footerLeft = [trackLabel, lesson.title, lesson.stage_label].filter(Boolean).join('  ·  ');
  slide.addText(footerLeft, {
    x: 0.72, y: 7.04, w: 9.6, h: 0.34,
    fontFace: FONT_ZH, fontSize: 10.5, color: T.muted, valign: 'middle',
  });
  slide.addText(`${pageIdx + 1} / ${totalPages}`, {
    x: 11.2, y: 7.04, w: 1.41, h: 0.34,
    fontFace: FONT_CODE, fontSize: 10.5, bold: true, color: T.muted, align: 'right', valign: 'middle',
  });
}

function addStepRibbon(pptx, slide, T, lesson, activeStepIdx, y = 0.28) {
  const steps = lesson.steps || [];
  if (!steps.length) return;
  const totalW = 11.89;
  const gap = 0.16;
  const pillW = (totalW - gap * (steps.length - 1)) / steps.length;
  const pillH = 0.32;

  steps.forEach((label, idx) => {
    const x = 0.72 + idx * (pillW + gap);
    const isActive = idx === activeStepIdx;
    slide.addShape(pptx.ShapeType.roundRect, {
      x, y, w: pillW, h: pillH, rectRadius: 0.12,
      fill: { color: isActive ? T.primarySoft : T.card },
      line: { color: isActive ? T.primary : T.border, pt: isActive ? 1.2 : 0.6 },
    });
    slide.addText(label, {
      x, y, w: pillW, h: pillH,
      fontFace: FONT_ZH,
      fontSize: 10.5,
      bold: isActive,
      color: isActive ? T.primary : T.muted,
      align: 'center',
      valign: 'middle',
      fit: 'shrink',
    });
  });
}

function addSlideHeader(pptx, slide, T, lesson, s) {
  addStepRibbon(pptx, slide, T, lesson, typeof s.step_index === 'number' ? s.step_index : 0, 0.26);

  slide.addText(s.title || '', {
    x: 0.72, y: 0.72, w: 11.89, h: 0.58,
    fontFace: FONT_ZH, fontSize: 25.5, bold: true, color: T.title, valign: 'middle', fit: 'shrink',
  });
  if (s.subtitle) {
    slide.addText(s.subtitle, {
      x: 0.72, y: 1.32, w: 11.89, h: 0.38,
      fontFace: FONT_ZH, fontSize: 13.8, color: T.muted, valign: 'middle', fit: 'shrink',
    });
  }
}

function renderCover(pptx, slide, T, lesson, s) {
  // Spacious, calm editorial cover with clear 4-step lesson roadmap
  const badgeText = lesson.stage_label || s.chapter || '';
  slide.addShape(pptx.ShapeType.roundRect, {
    x: 0.9, y: 1.05, w: 3.9, h: 0.4, rectRadius: 0.16,
    fill: { color: T.primarySoft }, line: { color: T.primary, pt: 1 },
  });
  slide.addText(badgeText, {
    x: 0.9, y: 1.05, w: 3.9, h: 0.4,
    fontFace: FONT_ZH, fontSize: 12, bold: true, color: T.primary, align: 'center', valign: 'middle',
  });

  slide.addText(s.title || lesson.title, {
    x: 0.9, y: 1.66, w: 11.5, h: 1.32,
    fontFace: FONT_ZH, fontSize: 38, bold: true, color: T.title, valign: 'middle', wrap: true, fit: 'shrink',
  });

  if (s.subtitle) {
    slide.addText(s.subtitle, {
      x: 0.9, y: 3.08, w: 10.8, h: 0.78,
      fontFace: FONT_ZH, fontSize: 16.5, color: T.body, wrap: true, valign: 'top',
    });
  }

  // 4-step structured roadmap preview right on cover
  const steps = lesson.steps || [];
  if (steps.length) {
    const gap = 0.2;
    const sw = (11.5 - gap * (steps.length - 1)) / steps.length;
    steps.forEach((st, idx) => {
      const sx = 0.9 + idx * (sw + gap);
      slide.addShape(pptx.ShapeType.roundRect, {
        x: sx, y: 4.18, w: sw, h: 0.66, rectRadius: 0.14,
        fill: { color: idx === 0 ? T.primarySoft : T.card },
        line: { color: idx === 0 ? T.primary : T.border, pt: idx === 0 ? 1.3 : 1 },
      });
      slide.addText(st, {
        x: sx + 0.1, y: 4.18, w: sw - 0.2, h: 0.66,
        fontFace: FONT_ZH, fontSize: 13.5, bold: idx === 0,
        color: idx === 0 ? T.primary : T.title, align: 'center', valign: 'middle', fit: 'shrink',
      });
    });
  }

  if (s.focus_point) {
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.9, y: 5.24, w: 11.5, h: 0.96, rectRadius: 0.14,
      fill: { color: T.card }, line: { color: T.border, pt: 1.1 },
    });
    slide.addShape(pptx.ShapeType.rect, {
      x: 0.9, y: 5.24, w: 0.1, h: 0.96,
      fill: { color: T.accent }, line: { type: 'none' },
    });
    slide.addText(s.focus_point, {
      x: 1.24, y: 5.24, w: 10.9, h: 0.96,
      fontFace: FONT_ZH, fontSize: 15, bold: true, color: T.title, valign: 'middle', wrap: true, fit: 'shrink',
    });
  }
}

function renderConceptFocus(pptx, slide, T, lesson, s) {
  addSlideHeader(pptx, slide, T, lesson, s);

  if (s.problem_card && s.comparison) {
    // Algorithm Step 1: Template Problem Card (top) + Brute-Force vs Optimal Comparison (middle)
    const pc = s.problem_card;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.72, y: 1.82, w: 11.89, h: 1.94, rectRadius: 0.14,
      fill: { color: T.card }, line: { color: T.primary, pt: 1.3 },
    });
    slide.addText(pc.title || '模板题', {
      x: 1.0, y: 1.94, w: 7.4, h: 0.34,
      fontFace: FONT_ZH, fontSize: 14, bold: true, color: T.primary, valign: 'middle',
    });
    const constraintText = (pc.constraints || []).join('   ·   ');
    if (constraintText) {
      slide.addText(constraintText, {
        x: 7.2, y: 1.94, w: 5.15, h: 0.34,
        fontFace: FONT_CODE, fontSize: 10.5, bold: true, color: T.muted, align: 'right', valign: 'middle', fit: 'shrink',
      });
    }
    slide.addText(pc.statement || '', {
      x: 1.0, y: 2.34, w: 11.35, h: 0.78,
      fontFace: FONT_ZH, fontSize: 13.5, color: T.title, wrap: true, valign: 'top', fit: 'shrink',
    });
    if (pc.sample_in || pc.sample_out) {
      slide.addShape(pptx.ShapeType.roundRect, {
        x: 1.0, y: 3.18, w: 11.35, h: 0.44, rectRadius: 0.08,
        fill: { color: T.codeBg }, line: { type: 'none' },
      });
      slide.addText(`样例：${pc.sample_in || ''}    →    输出：${pc.sample_out || ''}`, {
        x: 1.18, y: 3.18, w: 11.0, h: 0.44,
        fontFace: FONT_CODE, fontSize: 11.5, color: 'E2E8F0', valign: 'middle', fit: 'shrink',
      });
    }

    const cmp = s.comparison;
    const w = 5.76;
    const h = 1.92;
    const cy = 3.94;
    // Left: Brute Force
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.72, y: cy, w, h, rectRadius: 0.14,
      fill: { color: T.card }, line: { color: T.bad, pt: 1.3 },
    });
    slide.addText(cmp.left_title || '', {
      x: 1.0, y: cy + 0.16, w: w - 0.56, h: 0.34,
      fontFace: FONT_ZH, fontSize: 13.5, bold: true, color: T.muted,
    });
    slide.addText(cmp.left_value || '', {
      x: 1.0, y: cy + 0.52, w: w - 0.56, h: 0.62,
      fontFace: FONT_CODE, fontSize: 28, bold: true, color: T.bad, valign: 'middle',
    });
    slide.addText(cmp.left_desc || '', {
      x: 1.0, y: cy + 1.18, w: w - 0.56, h: 0.62,
      fontFace: FONT_ZH, fontSize: 12.5, color: T.body, wrap: true, valign: 'top', fit: 'shrink',
    });

    // Right: Binary Search Target
    const rx = 6.85;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: rx, y: cy, w, h, rectRadius: 0.14,
      fill: { color: T.card }, line: { color: T.primary, pt: 1.6 },
    });
    slide.addText(cmp.right_title || '', {
      x: rx + 0.28, y: cy + 0.16, w: w - 0.56, h: 0.34,
      fontFace: FONT_ZH, fontSize: 13.5, bold: true, color: T.primary,
    });
    slide.addText(cmp.right_value || '', {
      x: rx + 0.28, y: cy + 0.52, w: w - 0.56, h: 0.62,
      fontFace: FONT_CODE, fontSize: 28, bold: true, color: T.primary, valign: 'middle',
    });
    slide.addText(cmp.right_desc || '', {
      x: rx + 0.28, y: cy + 1.18, w: w - 0.56, h: 0.62,
      fontFace: FONT_ZH, fontSize: 12.5, color: T.title, wrap: true, valign: 'top', fit: 'shrink',
    });
  } else if (s.diagram && s.diagram.svg) {
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.72, y: 1.86, w: 11.89, h: 3.85, rectRadius: 0.16,
      fill: { color: T.card }, line: { color: T.border, pt: 1.1 },
    });
    slide.addImage({
      data: svgToPngDataUri(s.diagram.svg, 1720),
      x: 1.05, y: 2.02, w: 11.2, h: 3.52,
      sizing: { type: 'contain', w: 11.2, h: 3.52 },
    });
  } else if (s.comparison) {
    const cmp = s.comparison;
    const w = 5.72;
    const h = 3.7;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.72, y: 1.92, w, h, rectRadius: 0.16,
      fill: { color: T.card }, line: { color: T.border, pt: 1.2 },
    });
    slide.addText(cmp.left_title || '', {
      x: 1.05, y: 2.2, w: w - 0.66, h: 0.45,
      fontFace: FONT_ZH, fontSize: 15.5, bold: true, color: T.muted,
    });
    slide.addText(cmp.left_value || '', {
      x: 1.05, y: 2.8, w: w - 0.66, h: 1.05,
      fontFace: FONT_ZH, fontSize: 36, bold: true, color: T.bad, valign: 'middle',
    });
    slide.addText(cmp.left_desc || '', {
      x: 1.05, y: 4.02, w: w - 0.66, h: 1.2,
      fontFace: FONT_ZH, fontSize: 14.5, color: T.body, wrap: true, valign: 'top',
    });

    const rx = 6.89;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: rx, y: 1.92, w, h, rectRadius: 0.16,
      fill: { color: T.card }, line: { color: T.primary, pt: 1.8 },
    });
    slide.addText(cmp.right_title || '', {
      x: rx + 0.33, y: 2.2, w: w - 0.66, h: 0.45,
      fontFace: FONT_ZH, fontSize: 15.5, bold: true, color: T.primary,
    });
    slide.addText(cmp.right_value || '', {
      x: rx + 0.33, y: 2.8, w: w - 0.66, h: 1.05,
      fontFace: FONT_ZH, fontSize: 36, bold: true, color: T.primary, valign: 'middle',
    });
    slide.addText(cmp.right_desc || '', {
      x: rx + 0.33, y: 4.02, w: w - 0.66, h: 1.2,
      fontFace: FONT_ZH, fontSize: 14.5, color: T.title, wrap: true, valign: 'top',
    });
  }

  const bottomText = s.focus_point || (s.diagram && s.diagram.caption) || (s.bullets && s.bullets[0]) || '';
  if (bottomText) {
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.72, y: 6.02, w: 11.89, h: 0.78, rectRadius: 0.12,
      fill: { color: T.primarySoft }, line: { color: T.primary, pt: 1 },
    });
    slide.addText(bottomText, {
      x: 1.0, y: 6.02, w: 11.35, h: 0.78,
      fontFace: FONT_ZH, fontSize: 14.5, bold: true, color: T.title, valign: 'middle', wrap: true, fit: 'shrink',
    });
  }
}

function renderCodeFocus(pptx, slide, T, lesson, s) {
  addSlideHeader(pptx, slide, T, lesson, s);
  const code = s.code || {};
  const lines = code.lines || [];
  const hiSet = new Set(code.highlight_lines || []);

  const cx = 0.72;
  const cy = 1.86;
  const cw = 7.35;
  const ch = 4.92;
  slide.addShape(pptx.ShapeType.roundRect, {
    x: cx, y: cy, w: cw, h: ch, rectRadius: 0.16,
    fill: { color: T.codeBg }, line: { color: T.border, pt: 1 },
  });

  const availH = ch - 0.36;
  const lineH = Math.min(0.44, availH / Math.max(1, lines.length));
  const fSize = lines.length <= 9 ? 15.5 : lines.length <= 14 ? 13 : 11.4;

  lines.forEach((ln, idx) => {
    const lineNo = idx + 1;
    const y = cy + 0.18 + idx * lineH;
    const isHi = hiSet.size === 0 || hiSet.has(lineNo);
    if (hiSet.has(lineNo)) {
      slide.addShape(pptx.ShapeType.rect, {
        x: cx + 0.08, y, w: cw - 0.16, h: lineH,
        fill: { color: T.codeHiBg }, line: { type: 'none' },
      });
      slide.addShape(pptx.ShapeType.rect, {
        x: cx + 0.08, y, w: 0.08, h: lineH,
        fill: { color: T.codeHiBar }, line: { type: 'none' },
      });
    }
    slide.addText(`${String(lineNo).padStart(2, ' ')}`, {
      x: cx + 0.2, y, w: 0.38, h: lineH,
      fontFace: FONT_CODE, fontSize: Math.max(9.5, fSize - 2),
      color: isHi ? T.primary : T.codeDim, align: 'right', valign: 'middle',
    });
    slide.addText(ln || ' ', {
      x: cx + 0.7, y, w: cw - 0.88, h: lineH,
      fontFace: FONT_CODE, fontSize: fSize, bold: hiSet.has(lineNo),
      color: isHi ? T.codeText : T.codeDim, valign: 'middle',
    });
  });

  const rx = 8.38;
  const rw = 4.23;
  const anns = code.annotations || [];
  let curY = cy;

  anns.slice(0, 3).forEach((a) => {
    const cardH = anns.length <= 2 ? 1.44 : 1.08;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: rx, y: curY, w: rw, h: cardH, rectRadius: 0.14,
      fill: { color: T.card }, line: { color: T.primary, pt: 1.3 },
    });
    slide.addText(`第 ${a.line} 行`, {
      x: rx + 0.24, y: curY + 0.12, w: rw - 0.48, h: 0.28,
      fontFace: FONT_ZH, fontSize: 11.5, bold: true, color: T.primary,
    });
    slide.addText(a.text, {
      x: rx + 0.24, y: curY + 0.42, w: rw - 0.48, h: cardH - 0.5,
      fontFace: FONT_ZH, fontSize: 13.5, color: T.title, wrap: true, valign: 'top', fit: 'shrink',
    });
    curY += cardH + 0.16;
  });

  if (code.stdout) {
    const outY = cy + ch - 1.25;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: rx, y: outY, w: rw, h: 1.25, rectRadius: 0.14,
      fill: { color: T.codeBg }, line: { color: T.good, pt: 1.3 },
    });
    slide.addText('运行输出', {
      x: rx + 0.24, y: outY + 0.1, w: rw - 0.48, h: 0.26,
      fontFace: FONT_ZH, fontSize: 11, bold: true, color: T.good,
    });
    slide.addText(code.stdout, {
      x: rx + 0.24, y: outY + 0.4, w: rw - 0.48, h: 0.76,
      fontFace: FONT_CODE, fontSize: 13.5, color: 'A7F3D0', valign: 'top', wrap: true,
    });
  }
}

function renderStepDryrun(pptx, slide, T, lesson, s) {
  addSlideHeader(pptx, slide, T, lesson, s);
  const steps = s.dryrun_steps || [];
  const hasArray = steps.some((st) => Array.isArray(st.array) && st.array.length > 0);
  const isLight = T === THEMES.clean_light;

  if (hasArray) {
    const rowH = 1.1;
    steps.slice(0, 4).forEach((st, idx) => {
      const y = 1.86 + idx * (rowH + 0.15);
      const isFinal = idx === steps.length - 1;
      slide.addShape(pptx.ShapeType.roundRect, {
        x: 0.72, y, w: 11.89, h: rowH, rectRadius: 0.12,
        fill: { color: T.card }, line: { color: isFinal ? T.good : T.border, pt: isFinal ? 1.6 : 1 },
      });
      slide.addText(`第 ${st.step} 步`, {
        x: 0.92, y: y + 0.14, w: 1.2, h: 0.34,
        fontFace: FONT_ZH, fontSize: 12.5, bold: true, color: isFinal ? T.good : T.primary,
      });
      slide.addText(`l=${st.l}  r=${st.r}\nmid=${st.mid}`, {
        x: 0.92, y: y + 0.5, w: 1.35, h: 0.48,
        fontFace: FONT_CODE, fontSize: 10.5, color: T.muted,
      });

      const arr = st.array || [];
      const boxW = 0.62;
      const startX = 2.38;
      arr.forEach((val, ai) => {
        const bx = startX + ai * (boxW + 0.08);
        const by = y + 0.16;
        const inWin = typeof st.l === 'number' && typeof st.r === 'number' ? (ai >= st.l && ai <= st.r) : true;
        const isMid = ai === st.mid;
        let fillC = T.cardSubtle;
        let lineC = T.border;
        let txtC = T.title;
        if (isFinal && isMid) {
          fillC = T.goodSoft; lineC = T.good; txtC = T.good;
        } else if (isMid) {
          fillC = T.primarySoft; lineC = T.primary; txtC = T.primary;
        } else if (!inWin) {
          fillC = isLight ? 'F1F5F9' : '0B1120'; lineC = isLight ? 'E2E8F0' : '1E293B'; txtC = T.muted;
        }
        slide.addShape(pptx.ShapeType.roundRect, {
          x: bx, y: by, w: boxW, h: 0.52, rectRadius: 0.08,
          fill: { color: fillC }, line: { color: lineC, pt: isMid ? 1.8 : 0.9 },
        });
        slide.addText(String(val), {
          x: bx, y: by, w: boxW, h: 0.52,
          fontFace: FONT_CODE, fontSize: 13.5, bold: isMid || inWin, color: txtC, align: 'center', valign: 'middle',
        });
        const ptrs = [];
        if (ai === st.l) ptrs.push('l');
        if (ai === st.mid) ptrs.push('mid');
        if (ai === st.r) ptrs.push('r');
        slide.addText(ptrs.length ? ptrs.join('/') : String(ai), {
          x: bx, y: by + 0.56, w: boxW, h: 0.24,
          fontFace: FONT_CODE, fontSize: 9, bold: ptrs.length > 0,
          color: ptrs.length ? (isFinal ? T.good : T.primary) : T.muted, align: 'center', valign: 'middle',
        });
      });

      slide.addText(st.note || st.label, {
        x: 8.15, y: y + 0.08, w: 4.26, h: rowH - 0.16,
        fontFace: FONT_ZH, fontSize: 12, color: T.body, valign: 'middle', wrap: true, fit: 'shrink',
      });
    });
  } else {
    const gap = 0.25;
    const w = (11.89 - gap * 3) / 4;
    steps.slice(0, 4).forEach((st, idx) => {
      const x = 0.72 + idx * (w + gap);
      const y = 1.92;
      slide.addShape(pptx.ShapeType.roundRect, {
        x, y, w, h: 4.78, rectRadius: 0.16,
        fill: { color: T.card }, line: { color: T.border, pt: 1.2 },
      });
      slide.addText(`第 ${st.step} 步`, {
        x: x + 0.24, y: y + 0.24, w: w - 0.48, h: 0.34,
        fontFace: FONT_ZH, fontSize: 13, bold: true, color: T.primary,
      });
      slide.addText(st.label, {
        x: x + 0.24, y: y + 0.64, w: w - 0.48, h: 0.68,
        fontFace: FONT_ZH, fontSize: 15, bold: true, color: T.title, wrap: true,
      });
      const vtxt = Object.entries(st.vars || {}).map(([k, v]) => `${k}：${v}`).join('\n');
      slide.addShape(pptx.ShapeType.roundRect, {
        x: x + 0.2, y: y + 1.48, w: w - 0.4, h: 1.5, rectRadius: 0.1,
        fill: { color: T.codeBg }, line: { type: 'none' },
      });
      slide.addText(vtxt, {
        x: x + 0.3, y: y + 1.58, w: w - 0.6, h: 1.3,
        fontFace: FONT_CODE, fontSize: 10.5, color: 'E2E8F0', wrap: true, valign: 'top', fit: 'shrink',
      });
      slide.addText(st.note || '', {
        x: x + 0.24, y: y + 3.16, w: w - 0.48, h: 1.4,
        fontFace: FONT_ZH, fontSize: 12.8, color: T.body, wrap: true, valign: 'top',
      });
    });
  }
}

function renderPitfallSingle(pptx, slide, T, lesson, s) {
  addSlideHeader(pptx, slide, T, lesson, s);
  const pf = s.pitfall || {};
  const w = 5.72;
  const h = 4.86;
  const y = 1.9;

  // Left: Bad
  slide.addShape(pptx.ShapeType.roundRect, {
    x: 0.72, y, w, h, rectRadius: 0.16,
    fill: { color: T.card }, line: { color: T.bad, pt: 1.6 },
  });
  slide.addText(`×  ${pf.bad_title || '容易写错'}`, {
    x: 1.0, y: y + 0.24, w: w - 0.56, h: 0.46,
    fontFace: FONT_ZH, fontSize: 16.5, bold: true, color: T.bad, valign: 'middle',
  });
  slide.addShape(pptx.ShapeType.roundRect, {
    x: 1.0, y: y + 0.88, w: w - 0.56, h: 2.1, rectRadius: 0.12,
    fill: { color: T.codeBg }, line: { type: 'none' },
  });
  slide.addText(pf.bad_code || '', {
    x: 1.22, y: y + 1.0, w: w - 1.0, h: 1.86,
    fontFace: FONT_CODE, fontSize: 13.5, color: 'FCA5A5', valign: 'middle', wrap: true, fit: 'shrink',
  });
  slide.addShape(pptx.ShapeType.roundRect, {
    x: 1.0, y: y + 3.18, w: w - 0.56, h: 1.4, rectRadius: 0.12,
    fill: { color: T.badSoft }, line: { type: 'none' },
  });
  slide.addText(pf.bad_why || '', {
    x: 1.22, y: y + 3.28, w: w - 1.0, h: 1.2,
    fontFace: FONT_ZH, fontSize: 13.5, color: T.title, valign: 'middle', wrap: true, fit: 'shrink',
  });

  // Right: Good
  const rx = 6.89;
  slide.addShape(pptx.ShapeType.roundRect, {
    x: rx, y, w, h, rectRadius: 0.16,
    fill: { color: T.card }, line: { color: T.good, pt: 1.6 },
  });
  slide.addText(`✓  ${pf.good_title || '正确写法'}`, {
    x: rx + 0.28, y: y + 0.24, w: w - 0.56, h: 0.46,
    fontFace: FONT_ZH, fontSize: 16.5, bold: true, color: T.good, valign: 'middle',
  });
  slide.addShape(pptx.ShapeType.roundRect, {
    x: rx + 0.28, y: y + 0.88, w: w - 0.56, h: 2.1, rectRadius: 0.12,
    fill: { color: T.codeBg }, line: { type: 'none' },
  });
  slide.addText(pf.good_code || '', {
    x: rx + 0.5, y: y + 1.0, w: w - 1.0, h: 1.86,
    fontFace: FONT_CODE, fontSize: 13.5, color: 'A7F3D0', valign: 'middle', wrap: true, fit: 'shrink',
  });
  slide.addShape(pptx.ShapeType.roundRect, {
    x: rx + 0.28, y: y + 3.18, w: w - 0.56, h: 1.4, rectRadius: 0.12,
    fill: { color: T.goodSoft }, line: { type: 'none' },
  });
  slide.addText(pf.good_tip || '', {
    x: rx + 0.5, y: y + 3.28, w: w - 1.0, h: 1.2,
    fontFace: FONT_ZH, fontSize: 13.8, bold: true, color: T.title, valign: 'middle', wrap: true, fit: 'shrink',
  });
}

function renderSummaryTakeaway(pptx, slide, T, lesson, s) {
  addSlideHeader(pptx, slide, T, lesson, s);
  const sum = s.summary || {};
  const pts = sum.points || [];

  pts.slice(0, 3).forEach((pt, idx) => {
    const y = 1.9 + idx * 0.98;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.72, y, w: 11.89, h: 0.82, rectRadius: 0.12,
      fill: { color: T.card }, line: { color: T.border, pt: 1.1 },
    });
    slide.addText(`0${idx + 1}`, {
      x: 0.95, y, w: 0.6, h: 0.82,
      fontFace: FONT_CODE, fontSize: 16, bold: true, color: T.primary, valign: 'middle',
    });
    slide.addText(pt, {
      x: 1.62, y, w: 10.75, h: 0.82,
      fontFace: FONT_ZH, fontSize: 14.8, bold: true, color: T.title, valign: 'middle', wrap: true, fit: 'shrink',
    });
  });

  if (sum.think_question) {
    const tq = sum.think_question;
    slide.addShape(pptx.ShapeType.roundRect, {
      x: 0.72, y: 4.98, w: 11.89, h: 1.8, rectRadius: 0.14,
      fill: { color: T.primarySoft }, line: { color: T.primary, pt: 1.2 },
    });
    slide.addText(tq.question || '', {
      x: 1.0, y: 5.08, w: 11.35, h: 0.5,
      fontFace: FONT_ZH, fontSize: 13.6, bold: true, color: T.title, valign: 'middle', wrap: true, fit: 'shrink',
    });
    slide.addText((tq.options || []).join('     '), {
      x: 1.0, y: 5.62, w: 11.35, h: 0.46,
      fontFace: FONT_CODE, fontSize: 11.4, color: T.body, valign: 'middle', wrap: true, fit: 'shrink',
    });
    slide.addText(`参考答案 ${tq.answer}：${tq.explanation || ''}`, {
      x: 1.0, y: 6.16, w: 11.35, h: 0.52,
      fontFace: FONT_ZH, fontSize: 12.2, bold: true, color: T.good, valign: 'middle', wrap: true, fit: 'shrink',
    });
  }
}

async function buildLesson(lesson, outDir, suffix) {
  const pptx = new PptxGenJS();
  pptx.layout = 'LAYOUT_WIDE';
  pptx.author = '智竞学堂 V5.3 OI Slide Designer';
  pptx.title = lesson.title;
  pptx.subject = lesson.stage_label || '';

  const T = THEMES[lesson.theme] || THEMES.clean_dark;
  const slides = lesson.slides || [];

  slides.forEach((s, idx) => {
    const slide = pptx.addSlide();
    addMinimalChrome(pptx, slide, T, lesson, idx, slides.length);
    switch (s.layout) {
      case 'cover':
        renderCover(pptx, slide, T, lesson, s);
        break;
      case 'concept_focus':
        renderConceptFocus(pptx, slide, T, lesson, s);
        break;
      case 'code_focus':
        renderCodeFocus(pptx, slide, T, lesson, s);
        break;
      case 'step_dryrun':
        renderStepDryrun(pptx, slide, T, lesson, s);
        break;
      case 'pitfall_single':
        renderPitfallSingle(pptx, slide, T, lesson, s);
        break;
      case 'summary_takeaway':
        renderSummaryTakeaway(pptx, slide, T, lesson, s);
        break;
      default:
        renderConceptFocus(pptx, slide, T, lesson, s);
    }
  });

  fs.mkdirSync(outDir, { recursive: true });
  const finalPath = path.join(outDir, `${lesson.node_code}${suffix}.pptx`);
  await pptx.writeFile({ fileName: finalPath });
  const stat = fs.statSync(finalPath);
  console.log(`[PPTX V5.2] Built ${path.basename(finalPath)} (${slides.length} slides, ${stat.size.toLocaleString()} bytes)`);
  return { node_code: lesson.node_code, outPath: finalPath, slides: slides.length, bytes: stat.size };
}

async function main() {
  const args = process.argv.slice(2);
  const isBatch = args.includes('--batch');
  const inputPath = isBatch
    ? path.join(ROOT, 'packages', 'shared-specs', 'v5', 'slides_68_v5.json')
    : INPUT_JSON;
  const outDir = isBatch
    ? path.join(ROOT, 'packages', 'shared-specs', 'v5', 'pptx_68')
    : SAMPLES_DIR;
  const suffix = isBatch ? '' : '_v5_2';
  const filterCodes = new Set(args.filter((a) => !a.startsWith('--')));

  const raw = JSON.parse(fs.readFileSync(inputPath, 'utf-8'));
  const lessonList = Array.isArray(raw.lessons) ? raw.lessons : Object.values(raw.lessons);
  const results = [];
  for (const lesson of lessonList) {
    if (filterCodes.size > 0 && !filterCodes.has(lesson.node_code)) continue;
    results.push(await buildLesson(lesson, outDir, suffix));
  }
  console.log(`[PPTX V5.2] Done: ${results.length} decks built in ${outDir}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
