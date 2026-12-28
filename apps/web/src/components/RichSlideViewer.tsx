import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Maximize2,
  Minimize2,
  Pause,
  Play,
  XCircle,
} from 'lucide-react';
import type { V5DryRunStep, V5Slide, V5SlideLesson, V5SlideTheme } from '@/types/v5';
import { highlightCppLine } from '@/lib/cppHighlight';

const BASE_W = 1280;
const BASE_H = 720;

interface RichSlideViewerProps {
  lesson: V5SlideLesson;
  initialSlide?: number;
  forcedSlideIndex?: number;
  forcedDryRunStep?: number;
  exportMode?: boolean;
  onSlideChange?: (index: number) => void;
}

function isLightTheme(theme: V5SlideTheme): boolean {
  return theme === 'clean_light' || theme === 'bright_blocks';
}

function sanitizeSvg(raw: string): string {
  return raw
    .replace(/<script[\s\S]*?<\/script>/gi, '')
    .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '')
    .replace(/javascript:/gi, '');
}

function stripLeadingSymbol(text: string): string {
  return text.replace(/^[❌✖✗×✅✔✓⚠\s]+/, '').trim();
}

// =========================================================================
// 6 Focused Minimalist "One Slide = One Idea" Layouts
// =========================================================================

const CoverLayout: React.FC<{
  slide: V5Slide;
  lesson: V5SlideLesson;
  light: boolean;
}> = ({ slide, lesson, light }) => {
  const stageBadge = lesson.stage_label || lesson.exam_badge || slide.chapter || slide.eyebrow;
  const bullets = (slide.bullets || []).slice(0, 3);

  return (
    <div className="flex-1 flex flex-col justify-center max-w-[980px] mx-auto w-full px-6">
      {stageBadge && (
        <div className="mb-6">
          <span
            className={`inline-flex items-center px-4 py-1.5 rounded-full text-[15px] font-semibold tracking-wide border ${
              light
                ? 'bg-blue-50 text-blue-700 border-blue-200/80'
                : 'bg-sky-500/10 text-sky-300 border-sky-400/25'
            }`}
          >
            {stageBadge}
          </span>
        </div>
      )}

      <h1
        className={`text-[54px] font-extrabold leading-[1.18] tracking-tight mb-5 ${
          light ? 'text-[#1E293B]' : 'text-[#F8FAFC]'
        }`}
      >
        {slide.title}
      </h1>

      {slide.subtitle && (
        <p
          className={`text-[23px] leading-[1.6] max-w-[820px] ${
            light ? 'text-slate-600' : 'text-slate-300'
          }`}
        >
          {slide.subtitle}
        </p>
      )}

      {bullets.length > 0 ? (
        <div
          className={`mt-10 pt-8 border-t space-y-3.5 ${
            light ? 'border-slate-200' : 'border-slate-800'
          }`}
        >
          {bullets.map((b, idx) => (
            <div key={idx} className="flex items-center gap-3.5">
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  light ? (idx === 0 ? 'bg-[#2563EB]' : 'bg-[#EA580C]') : 'bg-[#38BDF8]'
                }`}
              />
              <span
                className={`text-[19px] font-medium ${
                  light ? 'text-slate-700' : 'text-slate-200'
                }`}
              >
                {b}
              </span>
            </div>
          ))}
        </div>
      ) : slide.focus_point ? (
        <div
          className={`mt-10 pt-7 border-t space-y-5 ${
            light ? 'border-slate-200' : 'border-slate-800'
          }`}
        >
          <p
            className={`text-[19px] font-semibold leading-relaxed ${
              light ? 'text-[#2563EB]' : 'text-[#38BDF8]'
            }`}
          >
            {slide.focus_point}
          </p>
          {lesson.steps && lesson.steps.length > 0 && (
            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              {lesson.steps.map((st, idx) => (
                <React.Fragment key={idx}>
                  <span
                    className={`px-3 py-1 rounded-lg text-[14px] font-medium border ${
                      light
                        ? 'bg-slate-50 border-slate-200 text-slate-600'
                        : 'bg-slate-900/80 border-slate-800 text-slate-300'
                    }`}
                  >
                    {st}
                  </span>
                  {idx < lesson.steps!.length - 1 && (
                    <span className="text-slate-400 text-[13px]">→</span>
                  )}
                </React.Fragment>
              ))}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
};

const ConceptFocusLayout: React.FC<{
  slide: V5Slide;
  light: boolean;
}> = ({ slide, light }) => {
  const safeSvg = useMemo(
    () => (slide.diagram?.svg ? sanitizeSvg(slide.diagram.svg) : null),
    [slide.diagram?.svg],
  );
  const pc = slide.problem_card;
  const cmp = slide.comparison;
  const cards = slide.cards || [];

  return (
    <div className="flex-1 flex flex-col justify-center gap-5 min-h-0">
      {/* Mode 0: Luogu / OI-Wiki Style Template Problem Card (optionally paired with Comparison) */}
      {pc ? (
        <div className={cmp ? 'grid grid-cols-12 gap-6 items-stretch' : 'w-full'}>
          <div
            className={`${cmp ? 'col-span-7' : ''} rounded-2xl border p-7 flex flex-col justify-between gap-4 ${
              light
                ? 'bg-white border-slate-200 shadow-[0_2px_12px_rgba(15,23,42,0.04)]'
                : 'bg-[#131D31] border-slate-700/75'
            }`}
          >
            <div className="space-y-3">
              {pc.title && (
                <div
                  className={`text-[17px] font-bold ${
                    light ? 'text-[#2563EB]' : 'text-[#38BDF8]'
                  }`}
                >
                  {pc.title}
                </div>
              )}
              <p
                className={`text-[20px] leading-[1.6] font-medium ${
                  light ? 'text-[#1E293B]' : 'text-[#F8FAFC]'
                }`}
              >
                {pc.statement}
              </p>
              {pc.constraints && pc.constraints.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {pc.constraints.map((c, idx) => (
                    <span
                      key={idx}
                      className={`px-3 py-1 rounded-lg font-mono text-[14px] font-semibold border ${
                        light
                          ? 'bg-slate-50 border-slate-200 text-slate-700'
                          : 'bg-[#0B1220] border-slate-700 text-sky-300'
                      }`}
                    >
                      {c}
                    </span>
                  ))}
                </div>
              )}
            </div>

            {(pc.sample_in || pc.sample_out) && (
              <div className="grid grid-cols-2 gap-3 pt-1">
                {pc.sample_in && (
                  <div
                    className={`rounded-xl border px-4 py-3 font-mono ${
                      light
                        ? 'bg-slate-50 border-slate-200 text-slate-700'
                        : 'bg-[#0B1220] border-slate-800 text-slate-200'
                    }`}
                  >
                    <div className="text-[12px] font-sans font-semibold text-slate-400 mb-1">
                      样例输入
                    </div>
                    <pre className="whitespace-pre-wrap text-[14px] leading-snug">{pc.sample_in}</pre>
                  </div>
                )}
                {pc.sample_out && (
                  <div
                    className={`rounded-xl border px-4 py-3 font-mono ${
                      light
                        ? 'bg-slate-50 border-slate-200 text-emerald-700'
                        : 'bg-[#0B1220] border-slate-800 text-emerald-300'
                    }`}
                  >
                    <div className="text-[12px] font-sans font-semibold text-slate-400 mb-1">
                      样例输出
                    </div>
                    <pre className="whitespace-pre-wrap text-[14px] leading-snug">{pc.sample_out}</pre>
                  </div>
                )}
              </div>
            )}
          </div>

          {cmp && (
            <div className="col-span-5 flex flex-col justify-between gap-4">
              <div
                className={`flex-1 rounded-2xl border p-6 flex flex-col justify-between gap-2 ${
                  light
                    ? 'bg-slate-50 border-slate-200 text-slate-700'
                    : 'bg-[#131D31]/75 border-rose-500/35 text-slate-200'
                }`}
              >
                <div className="text-[15px] font-semibold text-slate-400">{cmp.left_title}</div>
                <div className="text-[32px] font-extrabold font-mono text-rose-400">
                  {cmp.left_value}
                </div>
                <p className="text-[15px] text-slate-400 leading-snug">{cmp.left_desc}</p>
              </div>
              <div
                className={`flex-1 rounded-2xl border-2 p-6 flex flex-col justify-between gap-2 ${
                  light
                    ? 'bg-white border-[#2563EB]'
                    : 'bg-[#131D31] border-[#38BDF8]'
                }`}
              >
                <div
                  className={`text-[15px] font-bold ${
                    light ? 'text-[#2563EB]' : 'text-[#38BDF8]'
                  }`}
                >
                  {cmp.right_title}
                </div>
                <div
                  className={`text-[32px] font-extrabold font-mono ${
                    light ? 'text-[#EA580C]' : 'text-[#38BDF8]'
                  }`}
                >
                  {cmp.right_value}
                </div>
                <p
                  className={`text-[15px] leading-snug ${
                    light ? 'text-slate-700' : 'text-slate-200'
                  }`}
                >
                  {cmp.right_desc}
                </p>
              </div>
            </div>
          )}
        </div>
      ) : safeSvg ? (
        <div
          className={`flex-1 min-h-0 rounded-2xl border p-6 flex flex-col items-center justify-center ${
            light
              ? 'bg-white border-slate-200/90 shadow-[0_2px_12px_rgba(15,23,42,0.04)]'
              : 'bg-[#131D31] border-slate-700/70'
          }`}
        >
          <div
            className="w-full h-full flex items-center justify-center [&>svg]:max-h-[340px] [&>svg]:w-auto [&>svg]:max-w-full"
            dangerouslySetInnerHTML={{ __html: safeSvg }}
          />
          {slide.diagram?.caption && (
            <p
              className={`mt-3 text-[16px] text-center max-w-[900px] ${
                light ? 'text-slate-600' : 'text-slate-300'
              }`}
            >
              {slide.diagram.caption}
            </p>
          )}
        </div>
      ) : cmp ? (
        /* Mode B: Clean 2-Side Intuitive Comparison */
        <div className="grid grid-cols-2 gap-8 items-stretch">
          <div
            className={`rounded-2xl border p-8 flex flex-col justify-between gap-5 ${
              light
                ? 'bg-slate-50/90 border-slate-200 text-slate-700'
                : 'bg-[#131D31]/75 border-slate-700/70 text-slate-300'
            }`}
          >
            <div className="text-[18px] font-semibold text-slate-500 dark:text-slate-400">
              {cmp.left_title}
            </div>
            <div
              className={`text-[44px] font-extrabold font-mono tracking-tight ${
                light ? 'text-slate-700' : 'text-slate-200'
              }`}
            >
              {cmp.left_value}
            </div>
            <p className={`text-[18px] leading-relaxed ${light ? 'text-slate-600' : 'text-slate-400'}`}>
              {cmp.left_desc}
            </p>
          </div>

          <div
            className={`rounded-2xl border-2 p-8 flex flex-col justify-between gap-5 ${
              light
                ? 'bg-white border-[#2563EB] shadow-[0_4px_20px_rgba(37,99,235,0.08)]'
                : 'bg-[#131D31] border-[#38BDF8]'
            }`}
          >
            <div
              className={`text-[18px] font-bold ${
                light ? 'text-[#2563EB]' : 'text-[#38BDF8]'
              }`}
            >
              {cmp.right_title}
            </div>
            <div
              className={`text-[44px] font-extrabold font-mono tracking-tight ${
                light ? 'text-[#EA580C]' : 'text-[#38BDF8]'
              }`}
            >
              {cmp.right_value}
            </div>
            <p className={`text-[18px] leading-relaxed ${light ? 'text-slate-700' : 'text-slate-100'}`}>
              {cmp.right_desc}
            </p>
          </div>
        </div>
      ) : cards.length > 0 ? (
        /* Fallback for 2-3 clean cards */
        <div
          className={`grid gap-6 ${
            cards.length === 2 ? 'grid-cols-2' : cards.length === 3 ? 'grid-cols-3' : 'grid-cols-2'
          }`}
        >
          {cards.slice(0, 4).map((c, idx) => (
            <div
              key={idx}
              className={`rounded-2xl border p-7 space-y-3 ${
                light
                  ? 'bg-white border-slate-200 shadow-[0_2px_10px_rgba(15,23,42,0.04)]'
                  : 'bg-[#131D31] border-slate-700/70'
              }`}
            >
              {c.tag && (
                <div
                  className={`text-[13px] font-semibold ${
                    light ? 'text-[#2563EB]' : 'text-[#38BDF8]'
                  }`}
                >
                  {c.tag}
                </div>
              )}
              <h3
                className={`text-[22px] font-bold leading-snug ${
                  light ? 'text-[#1E293B]' : 'text-[#F8FAFC]'
                }`}
              >
                {c.title}
              </h3>
              <p className={`text-[17px] leading-relaxed ${light ? 'text-slate-600' : 'text-slate-300'}`}>
                {c.body}
              </p>
            </div>
          ))}
        </div>
      ) : null}

      {/* One Single Crisp Focus Takeaway Line */}
      {(slide.focus_point || (slide.bullets && slide.bullets.length > 0)) && (
        <div
          className={`rounded-xl border-l-4 px-6 py-4 text-[19px] font-semibold leading-relaxed ${
            light
              ? 'bg-blue-50/70 border-[#2563EB] text-[#1E293B]'
              : 'bg-slate-800/70 border-[#38BDF8] text-slate-100'
          }`}
        >
          {slide.focus_point || slide.bullets?.[0]}
        </div>
      )}
    </div>
  );
};

const CodeFocusLayout: React.FC<{
  slide: V5Slide;
  light: boolean;
}> = ({ slide, light }) => {
  const code = slide.code;
  const lines = code?.lines || [];
  const hlSet = new Set(code?.highlight_lines || []);
  const hasAnyHl = hlSet.size > 0;
  const annotations = (code?.annotations || []).slice(0, 3);
  const hasStdin = Boolean(code?.stdin && code.stdin.trim().length > 0);
  const hasStdout = Boolean(code?.stdout && code.stdout.trim().length > 0);

  const maxLineLen = lines.reduce((m, l) => Math.max(m, l.length), 0);
  const codeTextClass =
    lines.length >= 14 || maxLineLen > 54
      ? 'py-3 text-[15px] leading-[1.52]'
      : lines.length >= 10 || maxLineLen > 44
      ? 'py-4 text-[17px] leading-[1.64]'
      : 'py-5 text-[19px] leading-[1.78]';

  return (
    <div className="flex-1 grid grid-cols-12 gap-8 items-center min-h-0">
      {/* Left 7 Cols: Minimal Spotlight Code Frame (dim non-focus lines to 35%!) */}
      <div
        className={`col-span-7 rounded-2xl overflow-hidden border flex flex-col ${
          light
            ? 'bg-[#111827] border-slate-800 shadow-[0_8px_28px_-10px_rgba(15,23,42,0.22)]'
            : 'bg-[#0B1220] border-slate-700/80'
        }`}
      >
        <div className="px-5 py-2.5 bg-slate-900/90 border-b border-slate-800/90 flex items-center justify-between text-[13px] font-mono text-slate-400">
          <span>main.cpp</span>
          <span className="text-slate-500">C++</span>
        </div>

        <div className={`font-mono overflow-hidden ${codeTextClass}`}>
          {lines.map((line, idx) => {
            const lineNum = idx + 1;
            const isHl = hlSet.has(lineNum);
            return (
              <div
                key={idx}
                className={`px-5 flex items-start gap-4 transition-opacity ${
                  isHl
                    ? light
                      ? 'bg-amber-400/16 border-l-[3px] border-amber-400 opacity-100'
                      : 'bg-sky-400/14 border-l-[3px] border-sky-400 opacity-100'
                    : hasAnyHl
                    ? 'border-l-[3px] border-transparent opacity-35'
                    : 'border-l-[3px] border-transparent opacity-100'
                }`}
              >
                <span
                  className={`w-6 text-right select-none shrink-0 text-[13px] pt-0.5 tabular-nums ${
                    isHl
                      ? light
                        ? 'text-amber-300 font-bold'
                        : 'text-sky-300 font-bold'
                      : 'text-slate-600'
                  }`}
                >
                  {lineNum}
                </span>
                <span className="whitespace-pre text-slate-100 flex-1 overflow-hidden">
                  {highlightCppLine(line)}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Right 5 Cols: 1-2 Calm Plain-Chinese Explanations + Crisp Output */}
      <div className="col-span-5 flex flex-col justify-center gap-5 min-h-0">
        {annotations.length > 0 && (
          <div className="space-y-4">
            {annotations.map((ann, idx) => (
              <div
                key={idx}
                className={`rounded-xl border-l-4 px-5 py-4 space-y-1.5 ${
                  light
                    ? 'bg-white border-[#EA580C] shadow-[0_2px_10px_rgba(15,23,42,0.05)]'
                    : 'bg-[#131D31] border-[#38BDF8]'
                }`}
              >
                <div
                  className={`font-mono text-[13px] font-bold ${
                    light ? 'text-[#EA580C]' : 'text-[#38BDF8]'
                  }`}
                >
                  聚焦第 {ann.line} 句
                </div>
                <p
                  className={`text-[18px] leading-[1.55] font-medium ${
                    light ? 'text-[#1E293B]' : 'text-slate-100'
                  }`}
                >
                  {ann.text}
                </p>
              </div>
            ))}
          </div>
        )}

        {slide.focus_point && (
          <p
            className={`text-[17px] leading-relaxed font-medium px-1 ${
              light ? 'text-slate-600' : 'text-slate-300'
            }`}
          >
            {slide.focus_point}
          </p>
        )}

        {(hasStdout || hasStdin) && (
          <div
            className={`rounded-xl border px-5 py-4 font-mono space-y-2 ${
              light
                ? 'bg-slate-900 border-slate-800 text-emerald-300'
                : 'bg-[#090F1A] border-slate-700/80 text-emerald-300'
            }`}
          >
            <div className="text-[12px] font-sans font-semibold text-slate-400">屏幕运行结果</div>
            {hasStdin && (
              <div className="text-[13px] text-slate-400 border-b border-slate-800 pb-1.5">
                输入：{code?.stdin}
              </div>
            )}
            {hasStdout && (
              <pre className="whitespace-pre-wrap text-[17px] leading-relaxed text-emerald-300">
                {code?.stdout}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

const StepDryRunLayout: React.FC<{
  slide: V5Slide;
  light: boolean;
  forcedStep?: number;
  exportMode?: boolean;
}> = ({ slide, light, forcedStep, exportMode }) => {
  const steps: V5DryRunStep[] = slide.dryrun_steps || [];
  const [stepIdx, setStepIdx] = useState(0);
  const [autoPlay, setAutoPlay] = useState(false);

  useEffect(() => {
    setStepIdx(0);
    setAutoPlay(false);
  }, [slide.id]);

  useEffect(() => {
    if (!autoPlay || steps.length <= 1) return;
    const id = window.setInterval(() => {
      setStepIdx((prev) => (prev + 1) % steps.length);
    }, 1800);
    return () => window.clearInterval(id);
  }, [autoPlay, steps.length]);

  const activeIdx =
    forcedStep !== undefined
      ? Math.max(0, Math.min(steps.length - 1, forcedStep))
      : Math.max(0, Math.min(steps.length - 1, stepIdx));
  const current = steps[activeIdx];

  if (!current) {
    return (
      <div className="flex-1 flex items-center justify-center text-slate-400 text-[18px]">
        暂无推演步骤
      </div>
    );
  }

  const arr = current.array || [];
  const elimSet = new Set(current.eliminated || []);
  const hlSet = new Set(current.highlight_idx || []);
  const varsEntries = Object.entries(current.vars || {});

  return (
    <div className="flex-1 flex flex-col justify-between gap-5 min-h-0">
      {/* Top Step Label & Controls */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 flex-wrap">
          <span
            className={`px-3.5 py-1 rounded-full font-mono text-[14px] font-bold ${
              light ? 'bg-[#2563EB] text-white' : 'bg-[#38BDF8] text-slate-950'
            }`}
          >
            第 {current.step} / {steps.length} 步
          </span>
          <span
            className={`text-[22px] font-bold ${light ? 'text-[#1E293B]' : 'text-[#F8FAFC]'}`}
          >
            {current.label}
          </span>
          {current.target !== undefined && (
            <span
              className={`px-3 py-0.5 rounded-full font-mono text-[14px] font-semibold border ${
                light
                  ? 'bg-orange-50 text-[#EA580C] border-orange-200'
                  : 'bg-slate-800 text-sky-300 border-slate-700'
              }`}
            >
              目标值 = {current.target}
            </span>
          )}
        </div>

        {!exportMode && steps.length > 1 && (
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              disabled={activeIdx === 0}
              onClick={() => {
                setAutoPlay(false);
                setStepIdx((i) => Math.max(0, i - 1));
              }}
              className={`h-9 px-3 rounded-lg border text-[13px] font-semibold disabled:opacity-35 inline-flex items-center gap-1 ${
                light
                  ? 'bg-white border-slate-200 text-slate-700 hover:border-blue-400'
                  : 'bg-slate-900 border-slate-700 text-slate-200 hover:border-sky-400'
              }`}
            >
              <ChevronLeft className="w-4 h-4" />
              上一步
            </button>
            <button
              type="button"
              onClick={() => setAutoPlay((p) => !p)}
              className={`h-9 px-3.5 rounded-lg text-[13px] font-semibold inline-flex items-center gap-1.5 ${
                light
                  ? 'bg-[#2563EB] hover:bg-blue-700 text-white'
                  : 'bg-[#38BDF8] hover:bg-sky-300 text-slate-950'
              }`}
            >
              {autoPlay ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
              {autoPlay ? '暂停' : '自动播放'}
            </button>
            <button
              type="button"
              disabled={activeIdx >= steps.length - 1}
              onClick={() => {
                setAutoPlay(false);
                setStepIdx((i) => Math.min(steps.length - 1, i + 1));
              }}
              className={`h-9 px-3 rounded-lg border text-[13px] font-semibold disabled:opacity-35 inline-flex items-center gap-1 ${
                light
                  ? 'bg-white border-slate-200 text-slate-700 hover:border-blue-400'
                  : 'bg-slate-900 border-slate-700 text-slate-200 hover:border-sky-400'
              }`}
            >
              下一步
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>

      {/* Main Clean Dry-Run Stage */}
      <div
        className={`flex-1 rounded-2xl border px-8 py-6 flex flex-col justify-center items-center gap-6 ${
          light
            ? 'bg-white border-slate-200/90 shadow-[0_2px_12px_rgba(15,23,42,0.04)]'
            : 'bg-[#131D31] border-slate-700/70'
        }`}
      >
        {arr.length > 0 ? (
          <div className="w-full flex items-end justify-center gap-3.5">
            {arr.map((val, idx) => {
              const isL = current.l === idx;
              const isR = current.r === idx;
              const isMid = current.mid === idx;
              const isEliminated =
                elimSet.has(idx) ||
                (current.l !== undefined &&
                  current.r !== undefined &&
                  (idx < current.l || idx > current.r));
              const isHit =
                (isMid &&
                  current.target !== undefined &&
                  String(val) === String(current.target) &&
                  current.l === current.r) ||
                (current.l === current.r && isL);
              const isFocus = isMid || hlSet.has(idx);

              return (
                <div
                  key={idx}
                  className="flex flex-col items-center gap-2"
                  style={{ width: arr.length > 8 ? '94px' : '112px' }}
                >
                  {/* Quiet Pointer Tags */}
                  <div className="h-7 flex items-center justify-center gap-1">
                    {isL && (
                      <span className="px-2 py-0.5 rounded bg-sky-500 text-white font-mono text-[12px] font-bold">
                        L
                      </span>
                    )}
                    {isMid && (
                      <span className="px-2 py-0.5 rounded bg-amber-400 text-slate-950 font-mono text-[12px] font-bold">
                        mid
                      </span>
                    )}
                    {isR && (
                      <span className="px-2 py-0.5 rounded bg-rose-500 text-white font-mono text-[12px] font-bold">
                        R
                      </span>
                    )}
                  </div>

                  {/* Array Box */}
                  <div
                    className={`w-full h-24 rounded-xl border-2 flex items-center justify-center font-mono text-[30px] font-bold transition-all ${
                      isHit
                        ? light
                          ? 'bg-emerald-50 border-emerald-500 text-emerald-700'
                          : 'bg-emerald-500/18 border-emerald-400 text-emerald-200'
                        : isFocus
                        ? light
                          ? 'bg-orange-50 border-[#EA580C] text-[#EA580C]'
                          : 'bg-sky-500/18 border-[#38BDF8] text-white'
                        : isEliminated
                        ? light
                          ? 'bg-slate-100 border-slate-200 text-slate-400 opacity-30'
                          : 'bg-slate-900 border-slate-800 text-slate-500 opacity-25'
                        : light
                        ? 'bg-blue-50/50 border-blue-200 text-[#1E293B]'
                        : 'bg-slate-800/80 border-slate-600 text-slate-100'
                    }`}
                  >
                    {val}
                  </div>

                  <span
                    className={`font-mono text-[13px] tabular-nums ${
                      isEliminated ? 'text-slate-500/40' : 'text-slate-400'
                    }`}
                  >
                    [{idx}]
                  </span>
                </div>
              );
            })}
          </div>
        ) : (
          /* Clean Linear Execution Steps for Non-Array Trace */
          <div className="w-full flex items-center justify-center gap-3">
            {steps.map((st, idx) => {
              const isCurrent = idx === activeIdx;
              const isPast = idx < activeIdx;
              return (
                <React.Fragment key={st.step}>
                  <button
                    type="button"
                    onClick={() => {
                      setAutoPlay(false);
                      setStepIdx(idx);
                    }}
                    className={`flex-1 max-w-[260px] rounded-xl border-2 px-5 py-4 text-left transition-all ${
                      isCurrent
                        ? light
                          ? 'bg-blue-50/70 border-[#2563EB]'
                          : 'bg-sky-500/12 border-[#38BDF8]'
                        : isPast
                        ? light
                          ? 'bg-slate-50 border-slate-200 opacity-60'
                          : 'bg-slate-800/50 border-slate-700 opacity-55'
                        : light
                        ? 'bg-white border-slate-200 opacity-35'
                        : 'bg-slate-900/50 border-slate-800 opacity-35'
                    }`}
                  >
                    <div
                      className={`font-mono text-[12px] font-bold mb-1 ${
                        isCurrent
                          ? light
                            ? 'text-[#2563EB]'
                            : 'text-[#38BDF8]'
                          : 'text-slate-400'
                      }`}
                    >
                      STEP 0{st.step}
                    </div>
                    <div
                      className={`text-[16px] font-bold leading-snug ${
                        light ? 'text-[#1E293B]' : 'text-white'
                      }`}
                    >
                      {st.label}
                    </div>
                  </button>
                  {idx < steps.length - 1 && (
                    <ChevronRight className="w-4 h-4 shrink-0 text-slate-400" />
                  )}
                </React.Fragment>
              );
            })}
          </div>
        )}

        {/* Quiet Variable Readout */}
        {varsEntries.length > 0 && (
          <div className="flex flex-wrap items-center justify-center gap-3">
            {varsEntries.map(([k, v]) => (
              <div
                key={k}
                className={`px-4 py-1.5 rounded-lg border font-mono text-[15px] flex items-center gap-2 ${
                  light
                    ? 'bg-slate-50 border-slate-200 text-slate-700'
                    : 'bg-[#0B1220] border-slate-700 text-slate-200'
                }`}
              >
                <span className={light ? 'text-[#2563EB] font-semibold' : 'text-[#38BDF8] font-semibold'}>
                  {k}
                </span>
                <span className="text-slate-400">=</span>
                <span className="font-bold">{String(v)}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Bottom Explanation */}
      <div
        className={`rounded-xl border-l-4 px-6 py-4 flex items-center justify-between gap-6 ${
          light
            ? 'bg-blue-50/70 border-[#2563EB] text-[#1E293B]'
            : 'bg-slate-800/75 border-[#38BDF8] text-slate-100'
        }`}
      >
        <p className="text-[19px] font-medium leading-snug">{current.note}</p>
        <div className="flex items-center gap-1.5 shrink-0">
          {steps.map((s, idx) => (
            <button
              key={s.step}
              type="button"
              onClick={() => {
                setAutoPlay(false);
                setStepIdx(idx);
              }}
              aria-label={`第 ${idx + 1} 步`}
              className={`h-2 rounded-full transition-all ${
                idx === activeIdx
                  ? light
                    ? 'w-7 bg-[#2563EB]'
                    : 'w-7 bg-[#38BDF8]'
                  : light
                  ? 'w-2 bg-slate-300'
                  : 'w-2 bg-slate-600'
              }`}
            />
          ))}
        </div>
      </div>
    </div>
  );
};

const PitfallSingleLayout: React.FC<{
  slide: V5Slide;
  light: boolean;
}> = ({ slide, light }) => {
  const pf = slide.pitfall;
  if (!pf) return null;

  const badLines = pf.bad_code.split('\n');
  const goodLines = pf.good_code.split('\n');
  const maxLen = Math.max(
    ...badLines.map((l) => l.length),
    ...goodLines.map((l) => l.length),
    0,
  );
  const codeSize = maxLen > 42 ? 'text-[14.5px] leading-7' : 'text-[17px] leading-8';

  const isCompact = Math.max(badLines.length, goodLines.length) <= 2;

  return (
    <div
      className={`flex-1 grid grid-cols-2 gap-8 min-h-0 ${
        isCompact ? 'items-center' : 'items-stretch'
      }`}
    >
      {/* Left: Wrong */}
      <div
        className={`rounded-2xl border border-t-4 border-t-rose-500 p-7 flex flex-col justify-between gap-6 ${
          light
            ? 'bg-white border-slate-200 shadow-[0_2px_12px_rgba(15,23,42,0.04)]'
            : 'bg-[#131D31] border-slate-700/70'
        }`}
      >
        <div className="space-y-4">
          <div className="flex items-center gap-2.5">
            <XCircle className="w-6 h-6 text-rose-500 shrink-0" />
            <h3
              className={`text-[21px] font-bold leading-snug ${
                light ? 'text-rose-700' : 'text-rose-300'
              }`}
            >
              {stripLeadingSymbol(pf.bad_title)}
            </h3>
          </div>

          <div
            className={`rounded-xl bg-[#161118] border border-rose-500/25 p-5 font-mono overflow-hidden ${codeSize}`}
          >
            {badLines.map((line, idx) => (
              <div key={idx} className="whitespace-pre text-rose-100">
                {highlightCppLine(line)}
              </div>
            ))}
          </div>
        </div>

        <p
          className={`rounded-xl px-5 py-4 text-[17px] leading-relaxed ${
            light
              ? 'bg-rose-50/80 text-rose-900'
              : 'bg-rose-950/40 text-rose-200'
          }`}
        >
          {pf.bad_why}
        </p>
      </div>

      {/* Right: Correct */}
      <div
        className={`rounded-2xl border border-t-4 border-t-emerald-500 p-7 flex flex-col justify-between gap-5 ${
          light
            ? 'bg-white border-slate-200 shadow-[0_2px_12px_rgba(15,23,42,0.04)]'
            : 'bg-[#131D31] border-slate-700/70'
        }`}
      >
        <div className="space-y-4">
          <div className="flex items-center gap-2.5">
            <CheckCircle2 className="w-6 h-6 text-emerald-500 shrink-0" />
            <h3
              className={`text-[21px] font-bold leading-snug ${
                light ? 'text-emerald-700' : 'text-emerald-300'
              }`}
            >
              {stripLeadingSymbol(pf.good_title)}
            </h3>
          </div>

          <div
            className={`rounded-xl bg-[#0D1716] border border-emerald-500/25 p-5 font-mono overflow-hidden ${codeSize}`}
          >
            {goodLines.map((line, idx) => (
              <div key={idx} className="whitespace-pre text-emerald-100">
                {highlightCppLine(line)}
              </div>
            ))}
          </div>
        </div>

        <p
          className={`rounded-xl px-5 py-4 text-[17px] leading-relaxed ${
            light
              ? 'bg-emerald-50/80 text-emerald-900'
              : 'bg-emerald-950/40 text-emerald-200'
          }`}
        >
          {pf.good_tip}
        </p>
      </div>
    </div>
  );
};

function renderInlineCode(text: string, light: boolean): React.ReactNode {
  if (!text || !text.includes('`')) return text;
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code
          key={idx}
          className={`font-mono px-1.5 py-0.5 mx-0.5 rounded text-[0.9em] ${
            light
              ? 'bg-slate-200/80 text-blue-700'
              : 'bg-slate-800/95 text-sky-300 border border-slate-700/70'
          }`}
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

const SummaryTakeawayLayout: React.FC<{
  slide: V5Slide;
  light: boolean;
}> = ({ slide, light }) => {
  const points =
    slide.summary?.points ||
    slide.bullets ||
    (slide.cards || []).map((c) => `${c.title}：${c.body}`);
  const quiz = slide.summary?.think_question || slide.quiz;
  const [chosen, setChosen] = useState<string | null>(null);
  const [revealed, setRevealed] = useState(false);

  useEffect(() => {
    setChosen(null);
    setRevealed(false);
  }, [slide.id]);

  const expectedKey = quiz ? quiz.answer.trim().toUpperCase().slice(0, 1) : '';
  const showAnswer = Boolean(chosen) || revealed;
  const compact = Boolean(quiz);

  return (
    <div
      className={`flex-1 flex flex-col justify-center min-h-0 ${
        compact ? 'gap-2.5 pb-2' : 'gap-6'
      }`}
    >
      {/* 3 Calm Typographic Takeaways */}
      {points.length > 0 && (
        <div
          className={`rounded-2xl border divide-y ${
            light
              ? 'bg-white border-slate-200 divide-slate-100 shadow-[0_2px_12px_rgba(15,23,42,0.04)]'
              : 'bg-[#131D31] border-slate-700/70 divide-slate-800'
          }`}
        >
          {points.slice(0, 3).map((pt, idx) => (
            <div
              key={idx}
              className={`flex items-baseline gap-4 ${compact ? 'px-5 py-2' : 'px-7 py-5'}`}
            >
              <span
                className={`font-mono font-extrabold shrink-0 ${
                  compact ? 'text-[15px]' : 'text-[18px]'
                } ${light ? 'text-[#2563EB]' : 'text-[#38BDF8]'}`}
              >
                0{idx + 1}
              </span>
              <p
                className={`font-semibold leading-snug ${
                  compact ? 'text-[16.5px]' : 'text-[21px]'
                } ${light ? 'text-[#1E293B]' : 'text-slate-100'}`}
              >
                {renderInlineCode(pt, light)}
              </p>
            </div>
          ))}
        </div>
      )}

      {/* Collapsed-by-Default Active Thinking Question (Think Before Reveal) */}
      {quiz && (
        <div
          className={`rounded-2xl border px-5 py-3 space-y-2 ${
            light
              ? 'bg-amber-50/55 border-amber-200/90'
              : 'bg-[#131D31]/90 border-amber-400/35'
          }`}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-baseline gap-2.5 min-w-0">
              <span
                className={`text-[12px] font-bold px-2.5 py-0.5 rounded shrink-0 ${
                  light ? 'bg-amber-600 text-white' : 'bg-amber-400 text-slate-950'
                }`}
              >
                先别翻页 · 想一想
              </span>
              <p
                className={`text-[15.5px] font-bold leading-snug ${
                  light ? 'text-[#1E293B]' : 'text-white'
                }`}
              >
                {renderInlineCode(quiz.question, light)}
              </p>
            </div>

            <button
              type="button"
              onClick={() => setRevealed((r) => !r)}
              className={`shrink-0 px-3 py-1 rounded-lg text-[12px] font-semibold border ${
                showAnswer
                  ? light
                    ? 'bg-white border-slate-200 text-slate-600 hover:border-slate-300'
                    : 'bg-slate-900 border-slate-700 text-slate-300 hover:border-slate-500'
                  : light
                  ? 'bg-amber-600 border-amber-600 text-white hover:bg-amber-700'
                  : 'bg-amber-400 border-amber-400 text-slate-950 hover:bg-amber-300'
              }`}
            >
              {showAnswer ? '收起解析' : '我已想好，查看解析'}
            </button>
          </div>

          {quiz.options && quiz.options.length > 0 && (
            <div className="grid grid-cols-2 gap-2">
              {quiz.options.map((opt, idx) => {
                const key = opt.trim().toUpperCase().slice(0, 1) || String.fromCharCode(65 + idx);
                const isSelected = chosen === key;
                const isCorrect = key === expectedKey;
                let cls = light
                  ? 'bg-white border-slate-200 text-slate-800 hover:border-blue-400'
                  : 'bg-[#0B1220] border-slate-700 text-slate-200 hover:border-sky-400';
                if (showAnswer) {
                  if (isCorrect) {
                    cls = light
                      ? 'bg-emerald-50 border-emerald-500 text-emerald-900 font-semibold'
                      : 'bg-emerald-500/18 border-emerald-400 text-emerald-200 font-semibold';
                  } else if (isSelected) {
                    cls = light
                      ? 'bg-rose-50 border-rose-400 text-rose-900'
                      : 'bg-rose-500/18 border-rose-400 text-rose-200';
                  } else {
                    cls += ' opacity-45';
                  }
                }
                return (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => {
                      setChosen(key);
                      setRevealed(true);
                    }}
                    className={`px-3 py-1.5 rounded-xl border text-left font-mono text-[13px] leading-snug ${cls}`}
                  >
                    {renderInlineCode(opt, light)}
                  </button>
                );
              })}
            </div>
          )}

          {showAnswer && (
            <div
              className={`rounded-xl px-3.5 py-2 text-[13.5px] leading-snug border ${
                light
                  ? 'bg-emerald-50/85 border-emerald-200 text-slate-800'
                  : 'bg-emerald-950/35 border-emerald-500/35 text-slate-100'
              }`}
            >
              <span
                className={`font-bold mr-1.5 ${
                  light ? 'text-emerald-700' : 'text-emerald-300'
                }`}
              >
                {chosen
                  ? chosen === expectedKey
                    ? '回答正确：'
                    : `正确答案 ${expectedKey}：`
                  : `参考答案 ${expectedKey}：`}
              </span>
              {renderInlineCode(quiz.explanation, light)}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

// =========================================================================
// Main Minimalist RichSlideViewer Component
// =========================================================================

export const RichSlideViewer: React.FC<RichSlideViewerProps> = ({
  lesson,
  initialSlide = 0,
  forcedSlideIndex,
  forcedDryRunStep,
  exportMode = false,
  onSlideChange,
}) => {
  const slides = lesson.slides || [];
  const total = slides.length;
  const light = isLightTheme(lesson.theme);

  const [currentIdx, setCurrentIdx] = useState(() =>
    Math.max(0, Math.min(Math.max(0, total - 1), initialSlide)),
  );
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [scale, setScale] = useState(1);

  const outerRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setCurrentIdx(Math.max(0, Math.min(Math.max(0, total - 1), initialSlide)));
  }, [lesson.node_code, initialSlide, total]);

  const activeIdx = forcedSlideIndex !== undefined ? forcedSlideIndex : currentIdx;
  const safeIdx = Math.max(0, Math.min(Math.max(0, total - 1), activeIdx));
  const slide = slides[safeIdx];

  const goTo = useCallback(
    (idx: number) => {
      const clamped = Math.max(0, Math.min(Math.max(0, total - 1), idx));
      setCurrentIdx(clamped);
      onSlideChange?.(clamped);
    },
    [total, onSlideChange],
  );

  const goPrev = useCallback(() => goTo(safeIdx - 1), [goTo, safeIdx]);
  const goNext = useCallback(() => goTo(safeIdx + 1), [goTo, safeIdx]);

  const toggleFullscreen = useCallback(async () => {
    try {
      if (!document.fullscreenElement && outerRef.current) {
        await outerRef.current.requestFullscreen();
      } else if (document.fullscreenElement) {
        await document.exitFullscreen();
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const onFs = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFs);
    return () => document.removeEventListener('fullscreenchange', onFs);
  }, []);

  useEffect(() => {
    if (exportMode) return;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') {
        e.preventDefault();
        goNext();
      } else if (e.key === 'ArrowLeft' || e.key === 'PageUp') {
        e.preventDefault();
        goPrev();
      } else if (e.key === 'f' || e.key === 'F') {
        e.preventDefault();
        void toggleFullscreen();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [exportMode, goNext, goPrev, toggleFullscreen]);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const update = () => {
      const w = el.clientWidth;
      if (w > 0) setScale(w / BASE_W);
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  if (!slide) {
    return (
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 p-10 text-center text-sm text-slate-400">
        暂无课件内容
      </div>
    );
  }

  const chapterLabel = slide.chapter || slide.eyebrow;

  const renderBody = () => {
    switch (slide.layout) {
      case 'cover':
        return <CoverLayout slide={slide} lesson={lesson} light={light} />;
      case 'template_problem':
      case 'concept_focus':
      case 'story_card':
      case 'diagram':
      case 'bento_grid':
        return <ConceptFocusLayout slide={slide} light={light} />;
      case 'code_focus':
      case 'code_spotlight':
        return <CodeFocusLayout slide={slide} light={light} />;
      case 'step_dryrun':
        return (
          <StepDryRunLayout
            slide={slide}
            light={light}
            forcedStep={forcedDryRunStep}
            exportMode={exportMode}
          />
        );
      case 'pitfall_single':
      case 'pitfall_vs':
        return <PitfallSingleLayout slide={slide} light={light} />;
      case 'summary_takeaway':
      case 'quiz_card':
        return <SummaryTakeawayLayout slide={slide} light={light} />;
      default:
        return <ConceptFocusLayout slide={slide} light={light} />;
    }
  };

  return (
    <div
      ref={outerRef}
      className={`w-full flex flex-col ${
        isFullscreen ? 'bg-slate-950 h-screen justify-center p-4' : ''
      }`}
    >
      {/* Clean 16:9 Canonical 1280x720 Stage */}
      <div
        ref={stageRef}
        className={`relative w-full aspect-[16/9] overflow-hidden select-none ${
          exportMode
            ? ''
            : light
            ? 'rounded-2xl border border-slate-200/90 shadow-[0_12px_36px_-18px_rgba(15,23,42,0.16)]'
            : 'rounded-2xl border border-slate-800 shadow-[0_16px_42px_-18px_rgba(0,0,0,0.6)]'
        }`}
      >
        <div
          style={{
            width: BASE_W,
            height: BASE_H,
            transform: `scale(${scale})`,
            transformOrigin: 'top left',
          }}
          className={`relative overflow-hidden flex flex-col ${
            light ? 'bg-[#FFFDF9] text-[#1E293B]' : 'bg-[#0F172A] text-[#F8FAFC]'
          }`}
        >
          {/* Subtle single-color top accent hairline (2px, zero rainbow clutter) */}
          <div
            className={`h-[3px] w-full shrink-0 ${
              light ? 'bg-[#2563EB]' : 'bg-[#38BDF8]'
            }`}
          />

          {/* Spacious Slide Content Area */}
          <div className="flex-1 flex flex-col px-14 pt-8 pb-7 min-h-0">
            {/* Quiet Header + V5.2 Minimalist Step Ribbon for Non-Cover Slides */}
            {slide.layout !== 'cover' && (
              <div className="mb-5 shrink-0">
                <div className="flex items-center justify-between gap-4 mb-2.5">
                  {lesson.steps && lesson.steps.length > 0 && slide.step_index !== undefined ? (
                    <div className="flex items-center gap-2 flex-wrap">
                      {lesson.steps.map((stepLabel, sIdx) => {
                        const isActive = sIdx === slide.step_index;
                        const isDone = sIdx < (slide.step_index ?? 0);
                        return (
                          <React.Fragment key={sIdx}>
                            <span
                              className={`px-2.5 py-0.5 rounded-md text-[13px] ${
                                isActive
                                  ? light
                                    ? 'bg-blue-50 text-[#2563EB] font-bold'
                                    : 'bg-sky-500/15 text-[#38BDF8] font-bold'
                                  : isDone
                                  ? light
                                    ? 'text-slate-500 font-medium'
                                    : 'text-slate-400 font-medium'
                                  : light
                                  ? 'text-slate-400/75 font-normal'
                                  : 'text-slate-600 font-normal'
                              }`}
                            >
                              {stepLabel}
                            </span>
                            {sIdx < lesson.steps!.length - 1 && (
                              <span
                                className={light ? 'text-slate-300 text-[12px]' : 'text-slate-700 text-[12px]'}
                              >
                                ·
                              </span>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </div>
                  ) : (
                    <span
                      className={`text-[14px] font-semibold tracking-wide ${
                        light ? 'text-[#2563EB]' : 'text-[#38BDF8]'
                      }`}
                    >
                      {chapterLabel || lesson.title}
                    </span>
                  )}
                  <span className="font-mono text-[14px] text-slate-400 tabular-nums shrink-0">
                    {String(safeIdx + 1).padStart(2, '0')} / {String(total).padStart(2, '0')}
                  </span>
                </div>
                <h2
                  className={`text-[34px] font-extrabold tracking-tight leading-tight ${
                    light ? 'text-[#1E293B]' : 'text-[#F8FAFC]'
                  }`}
                >
                  {slide.title}
                </h2>
                {slide.subtitle && (
                  <p
                    className={`mt-1.5 text-[18px] leading-snug ${
                      light ? 'text-slate-500' : 'text-slate-400'
                    }`}
                  >
                    {slide.subtitle}
                  </p>
                )}
              </div>
            )}

            {/* Focused Single-Idea Body */}
            <div className="flex-1 flex flex-col min-h-0">{renderBody()}</div>

            {/* Quiet Footer */}
            <div className="pt-4 mt-2 flex items-center justify-between shrink-0">
              <span className="text-[13px] text-slate-400">
                智竞学堂 · {lesson.title}
              </span>
              <div className="flex items-center gap-1.5">
                {slides.map((s, idx) => (
                  <span
                    key={s.id}
                    className={`h-1.5 rounded-full transition-all ${
                      idx === safeIdx
                        ? light
                          ? 'w-6 bg-[#2563EB]'
                          : 'w-6 bg-[#38BDF8]'
                        : light
                        ? 'w-1.5 bg-slate-200'
                        : 'w-1.5 bg-slate-700'
                    }`}
                  />
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Minimal Interactive Navigation Bar (Hidden in exportMode) */}
      {!exportMode && (
        <div className="mt-3 flex items-center justify-between gap-3 px-1">
          <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 max-w-[72%]">
            {slides.map((s, idx) => (
              <button
                key={s.id}
                type="button"
                onClick={() => goTo(idx)}
                className={`px-2.5 py-1 rounded-lg text-xs font-medium transition-colors whitespace-nowrap border ${
                  idx === safeIdx
                    ? 'bg-blue-600 text-white border-blue-600'
                    : light
                    ? 'bg-white text-slate-600 border-slate-200 hover:border-blue-400'
                    : 'bg-slate-900 text-slate-400 border-slate-800 hover:border-sky-500/60 hover:text-slate-200'
                }`}
              >
                <span className="font-mono opacity-70 mr-1">{idx + 1}.</span>
                {s.title.length > 10 ? `${s.title.slice(0, 10)}…` : s.title}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              disabled={safeIdx === 0}
              onClick={goPrev}
              className="h-8 w-8 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 disabled:opacity-35 flex items-center justify-center text-slate-700 dark:text-slate-200"
              aria-label="上一页"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="font-mono text-xs font-semibold text-slate-600 dark:text-slate-300 tabular-nums min-w-[48px] text-center">
              {safeIdx + 1} / {total}
            </span>
            <button
              type="button"
              disabled={safeIdx >= total - 1}
              onClick={goNext}
              className="h-8 w-8 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 disabled:opacity-35 flex items-center justify-center text-slate-700 dark:text-slate-200"
              aria-label="下一页"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => void toggleFullscreen()}
              className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1"
              title={isFullscreen ? '退出全屏 (Esc)' : '全屏放映 (F)'}
            >
              {isFullscreen ? (
                <Minimize2 className="w-3.5 h-3.5" />
              ) : (
                <Maximize2 className="w-3.5 h-3.5" />
              )}
              <span className="hidden md:inline">{isFullscreen ? '退出' : '全屏'}</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default RichSlideViewer;
