import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  Captions,
  CheckCircle2,
  Maximize2,
  Minimize2,
  Pause,
  Play,
  RotateCcw,
  Volume2,
  VolumeX,
  XCircle,
} from 'lucide-react';
import type { VibeBeat, VibeBeatFocus, VibeLessonVideo, VibeScene } from '@/types/v5';
import { highlightCppLine } from '@/lib/cppHighlight';
import { vibeSfx } from '@/lib/vibeSfxEngine';

const BASE_W = 1280;
const BASE_H = 720;
const CROSSFADE_MS = 320;
const RATES = [0.75, 1, 1.25, 1.5, 2];

interface VibeVideoPlayerProps {
  video: VibeLessonVideo;
  /** Deterministic timestamp in ms for 30fps MP4 frame capture. */
  forcedTimeMs?: number;
  /** Hides bottom player controls for clean 1920x1080 export. */
  exportMode?: boolean;
  onTimeUpdate?: (timeMs: number) => void;
}

function clamp01(x: number): number {
  return x < 0 ? 0 : x > 1 ? 1 : x;
}

function easeOutCubic(x: number): number {
  const t = clamp01(x);
  return 1 - Math.pow(1 - t, 3);
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * clamp01(t);
}

function formatMs(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(s / 60);
  const sec = s % 60;
  return `${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

function resolveBeatInScene(
  scene: VibeScene,
  timeMs: number,
): { beat: VibeBeat | null; prevBeat: VibeBeat | null; beatIdx: number; beatLocalMs: number } {
  const beats = scene.beats || [];
  if (beats.length === 0) {
    return { beat: null, prevBeat: null, beatIdx: 0, beatLocalMs: Math.max(0, timeMs - scene.start_ms) };
  }
  let idx = beats.findIndex((b) => timeMs >= b.start_ms && timeMs < b.end_ms);
  if (idx === -1) {
    idx = timeMs >= beats[beats.length - 1].end_ms ? beats.length - 1 : 0;
  }
  const beat = beats[idx];
  const prevBeat = idx > 0 ? beats[idx - 1] : beat;
  return {
    beat,
    prevBeat,
    beatIdx: idx,
    beatLocalMs: Math.max(0, timeMs - beat.start_ms),
  };
}

// =========================================================================
// 6 Calm, Focused, 0ms Beat-Synced Scene Renderers
// =========================================================================

interface SceneRenderProps {
  scene: VibeScene;
  beat: VibeBeat | null;
  prevBeat: VibeBeat | null;
  beatLocalMs: number;
  accentWarm: boolean;
  stageLabel?: string;
}

const TitleIntroScene: React.FC<SceneRenderProps> = ({
  scene,
  beat,
  beatLocalMs,
  accentWarm,
  stageLabel,
}) => {
  const v = (scene.visual || {}) as {
    headline?: string;
    subtitle?: string;
    badge?: string;
  };
  const focus = (beat?.focus || {}) as VibeBeatFocus;
  const reveal = focus.reveal || 'all';
  const enterT = easeOutCubic(beatLocalMs / 280);

  // Always show badge + headline crisply from frame 0 (no blank dark void at t=0 / Beat 1)
  const showSubtitle = reveal === 'all';
  const badgeText = v.badge || stageLabel;

  return (
    <div className="flex-1 flex flex-col items-center justify-center text-center px-20 pb-16">
      {badgeText && (
        <div
          className={`mb-7 px-5 py-1.5 rounded-full text-[16px] font-semibold tracking-wide border ${
            accentWarm
              ? 'bg-amber-400/10 text-amber-300 border-amber-400/30'
              : 'bg-sky-400/10 text-sky-300 border-sky-400/30'
          }`}
        >
          {badgeText}
        </div>
      )}

      <h1 className="text-[56px] font-extrabold text-[#F8FAFC] leading-[1.18] tracking-tight max-w-[960px]">
        {v.headline || scene.chapter_title || scene.title}
      </h1>

      {v.subtitle && (
        <p
          style={{
            opacity: showSubtitle ? enterT : 0,
            transform: `translateY(${showSubtitle ? lerp(10, 0, enterT) : 10}px)`,
          }}
          className="mt-6 text-[23px] text-slate-300 leading-relaxed max-w-[780px]"
        >
          {v.subtitle}
        </p>
      )}
    </div>
  );
};

const ConceptVisualScene: React.FC<SceneRenderProps> = ({
  scene,
  beat,
  beatLocalMs,
  accentWarm,
}) => {
  const v = (scene.visual || {}) as {
    mode?: 'compare' | 'pipeline';
    compare?: {
      left?: { label?: string; value?: string; sub?: string };
      right?: { label?: string; value?: string; sub?: string };
    };
    nodes?: Array<{ id?: string; label?: string; sub?: string }>;
  };
  const focus = (beat?.focus || {}) as VibeBeatFocus;
  const captionT = easeOutCubic(beatLocalMs / 240);
  const mode = v.mode || (v.nodes && v.nodes.length > 0 ? 'pipeline' : 'compare');

  return (
    <div className="flex-1 flex flex-col justify-center gap-8 px-16 pb-16">
      {scene.chapter_title && (
        <div className="text-center">
          <h2 className="text-[34px] font-bold text-[#F8FAFC] tracking-tight">
            {scene.chapter_title}
          </h2>
        </div>
      )}

      {mode === 'compare' && v.compare ? (
        <div className="grid grid-cols-2 gap-8 max-w-[1040px] mx-auto w-full items-stretch">
          {(['left', 'right'] as const).map((side) => {
            const item = v.compare?.[side];
            if (!item) return null;
            const hlSide = focus.highlight_side || 'both';
            const active = hlSide === 'both' || hlSide === side;
            const isRight = side === 'right';
            return (
              <div
                key={side}
                style={{
                  opacity: active ? 1 : 0.28,
                  transform: `scale(${active ? 1 : 0.98})`,
                }}
                className={`rounded-2xl border-2 p-9 flex flex-col justify-between gap-5 ${
                  active
                    ? isRight
                      ? accentWarm
                        ? 'bg-[#131D31] border-amber-400/80'
                        : 'bg-[#131D31] border-[#38BDF8]'
                      : 'bg-[#131D31] border-slate-500'
                    : 'bg-[#0F172A] border-slate-800'
                }`}
              >
                <div className="text-[19px] font-semibold text-slate-300">{item.label}</div>
                <div
                  className={`text-[48px] font-extrabold font-mono tracking-tight ${
                    isRight
                      ? accentWarm
                        ? 'text-amber-300'
                        : 'text-[#38BDF8]'
                      : 'text-slate-200'
                  }`}
                >
                  {item.value}
                </div>
                {item.sub && (
                  <p className="text-[18px] text-slate-400 leading-relaxed">{item.sub}</p>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        /* Pipeline Mode: Clean anchored horizontal cards with quiet directional arrows */
        <div className="flex items-center justify-center gap-4 max-w-[1120px] mx-auto w-full">
          {(v.nodes || []).map((node, idx, arr) => {
            const hasFocus = Boolean(focus.active_node_id);
            const isActive = !hasFocus || focus.active_node_id === node.id;
            return (
              <React.Fragment key={node.id || idx}>
                <div
                  style={{
                    opacity: isActive ? 1 : 0.3,
                    transform: `translateY(${isActive && hasFocus ? -4 : 0}px)`,
                  }}
                  className={`flex-1 max-w-[270px] rounded-2xl border-2 px-6 py-7 text-center space-y-2.5 ${
                    isActive
                      ? accentWarm
                        ? 'bg-[#152036] border-amber-400/85'
                        : 'bg-[#152036] border-[#38BDF8]'
                      : 'bg-[#0F172A] border-slate-800'
                  }`}
                >
                  <div
                    className={`font-mono text-[13px] font-semibold ${
                      isActive
                        ? accentWarm
                          ? 'text-amber-300'
                          : 'text-[#38BDF8]'
                        : 'text-slate-500'
                    }`}
                  >
                    0{idx + 1}
                  </div>
                  <div className="text-[24px] font-bold text-[#F8FAFC] leading-snug">
                    {node.label}
                  </div>
                  {node.sub && (
                    <div className="text-[16px] text-slate-400 leading-relaxed">{node.sub}</div>
                  )}
                </div>
                {idx < arr.length - 1 && (
                  <ArrowRight className="w-5 h-5 text-slate-600 shrink-0" />
                )}
              </React.Fragment>
            );
          })}
        </div>
      )}

      {/* Calm Single-Line Beat Caption */}
      {focus.caption && (
        <div
          style={{ opacity: captionT }}
          className="mx-auto max-w-[880px] text-center px-6 py-3 rounded-xl bg-slate-900/80 border border-slate-800 text-[20px] font-medium text-slate-200"
        >
          {focus.caption}
        </div>
      )}
    </div>
  );
};

const CodeWalkthroughScene: React.FC<SceneRenderProps> = ({
  scene,
  beat,
  beatLocalMs,
  accentWarm,
}) => {
  const v = (scene.visual || {}) as {
    lang?: string;
    lines?: string[];
    stdout_lines?: string[];
  };
  const focus = (beat?.focus || {}) as VibeBeatFocus;
  const lines = v.lines || [];
  const stdoutLines = v.stdout_lines || [];

  const revealCount =
    focus.reveal_lines !== undefined ? Math.max(0, Math.min(lines.length, focus.reveal_lines)) : lines.length;
  const hlSet = new Set(focus.highlight_lines || []);
  const hasAnyHl = hlSet.size > 0;
  const stdoutCount = Math.max(0, Math.min(stdoutLines.length, focus.show_stdout_count ?? 0));
  const beatT = easeOutCubic(beatLocalMs / 240);

  const maxLen = lines.reduce((m, l) => Math.max(m, l.length), 0);
  const codeTextCls =
    lines.length >= 13 || maxLen > 52
      ? 'py-3 text-[15px] leading-[1.52]'
      : lines.length >= 9 || maxLen > 42
      ? 'py-4 text-[17.5px] leading-[1.66]'
      : 'py-5 text-[20px] leading-[1.8]';

  return (
    <div className="flex-1 flex flex-col justify-center gap-6 px-14 pb-16">
      {scene.chapter_title && (
        <div className="flex items-baseline justify-between">
          <h2 className="text-[30px] font-bold text-[#F8FAFC] tracking-tight">
            {scene.chapter_title}
          </h2>
          <span className="font-mono text-[13px] text-slate-500">main.cpp</span>
        </div>
      )}

      <div className="grid grid-cols-12 gap-8 items-center">
        {/* Left 7 Cols: Stationary Anchored Code Window (Spotlight Subtraction) */}
        <div className="col-span-7 rounded-2xl bg-[#070C16] border border-slate-800 overflow-hidden">
          <div className={`font-mono ${codeTextCls}`}>
            {lines.map((line, idx) => {
              const lineNum = idx + 1;
              const isVisible = idx < revealCount;
              const isHl = hlSet.has(lineNum);
              return (
                <div
                  key={idx}
                  style={{
                    opacity: !isVisible ? 0 : !hasAnyHl || isHl ? 1 : 0.28,
                  }}
                  className={`px-5 flex items-start gap-4 ${
                    isVisible && isHl
                      ? accentWarm
                        ? 'bg-amber-400/12 border-l-[3px] border-amber-400'
                        : 'bg-sky-400/12 border-l-[3px] border-[#38BDF8]'
                      : 'border-l-[3px] border-transparent'
                  }`}
                >
                  <span
                    className={`w-6 text-right select-none shrink-0 text-[13px] pt-0.5 tabular-nums ${
                      isHl
                        ? accentWarm
                          ? 'text-amber-300 font-bold'
                          : 'text-[#38BDF8] font-bold'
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

        {/* Right 5 Cols: Focused Beat Explanation + Synced Output */}
        <div className="col-span-5 flex flex-col justify-center gap-5">
          {focus.callout && (
            <div
              style={{
                opacity: beatT,
                transform: `translateY(${lerp(8, 0, beatT)}px)`,
              }}
              className={`rounded-2xl border-l-4 px-6 py-5 bg-[#131D31] ${
                accentWarm ? 'border-amber-400' : 'border-[#38BDF8]'
              }`}
            >
              {focus.highlight_lines && focus.highlight_lines.length > 0 && (
                <div
                  className={`font-mono text-[13px] font-bold mb-1.5 ${
                    accentWarm ? 'text-amber-300' : 'text-[#38BDF8]'
                  }`}
                >
                  聚焦代码 · 第 {focus.highlight_lines.join('、')} 句
                </div>
              )}
              <p className="text-[20px] text-[#F8FAFC] leading-[1.6] font-medium">
                {focus.callout}
              </p>
            </div>
          )}

          {stdoutCount > 0 && (
            <div
              style={{ opacity: beatT }}
              className="rounded-2xl bg-[#070C16] border border-emerald-500/35 px-6 py-4 font-mono space-y-1.5"
            >
              <div className="text-[12px] font-sans font-semibold text-emerald-400/90">
                屏幕运行输出
              </div>
              {stdoutLines.slice(0, stdoutCount).map((outLine, i) => (
                <div key={i} className="text-[19px] text-emerald-300 whitespace-pre">
                  {outLine}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

const ArrayDryRunScene: React.FC<SceneRenderProps> = ({
  scene,
  beat,
  prevBeat,
  beatLocalMs,
}) => {
  const v = (scene.visual || {}) as {
    array?: number[];
    target?: number;
  };
  const arr = v.array || [2, 5, 8, 12, 16, 23, 38, 56];
  const target = v.target ?? 23;

  const curr = (beat?.focus || {}) as VibeBeatFocus;
  const prev = (prevBeat?.focus || curr) as VibeBeatFocus;

  const currL = curr.l ?? 0;
  const currR = curr.r ?? arr.length - 1;
  const prevL = prev.l ?? currL;
  const prevR = prev.r ?? currR;

  const glideT = easeOutCubic(beatLocalMs / 280);
  const lPos = lerp(prevL, currL, glideT);
  const rPos = lerp(prevR, currR, glideT);

  const hasMid = curr.mid !== null && curr.mid !== undefined;
  const prevMid = prev.mid !== null && prev.mid !== undefined ? prev.mid : curr.mid ?? 0;
  const midPos = hasMid ? lerp(prevMid, curr.mid as number, glideT) : 0;

  const elimSet = new Set(curr.eliminated || []);
  const isFound = curr.status === 'found';

  const cellW = 118;
  const gap = 14;
  const totalW = arr.length * cellW + (arr.length - 1) * gap;
  const posToLeft = (idx: number) => idx * (cellW + gap) + cellW / 2;

  const closeLR = Math.abs(lPos - rPos) < 0.72;
  const lOffset = closeLR ? -34 : 0;
  const rOffset = closeLR ? 34 : 0;

  return (
    <div className="flex-1 flex flex-col justify-center items-center gap-8 px-12 pb-16">
      {/* Header Row */}
      <div className="w-full max-w-[1060px] flex items-center justify-between">
        <h2 className="text-[30px] font-bold text-[#F8FAFC] tracking-tight">
          {scene.chapter_title || '分步演示'}
        </h2>
        <div className="flex items-center gap-3">
          <span className="px-4 py-1.5 rounded-full bg-[#131D31] border border-slate-700 text-[#38BDF8] font-mono text-[16px] font-bold">
            目标值 = {target}
          </span>
          {isFound && (
            <span className="px-4 py-1.5 rounded-full bg-emerald-500/20 border border-emerald-400/50 text-emerald-300 text-[15px] font-bold">
              命中目标
            </span>
          )}
        </div>
      </div>

      {/* Stationary Array Arena with Smoothly Gliding L / mid / R Pointers */}
      <div className="relative pt-14 pb-2" style={{ width: totalW }}>
        <div
          style={{ left: posToLeft(lPos) + lOffset }}
          className="absolute top-3 -translate-x-1/2 px-3 py-0.5 rounded-md bg-sky-500 text-white font-mono text-[14px] font-bold"
        >
          L={currL}
        </div>

        {hasMid && (
          <div
            style={{ left: posToLeft(midPos) }}
            className="absolute -top-5 -translate-x-1/2 px-3 py-0.5 rounded-md bg-amber-400 text-slate-950 font-mono text-[14px] font-bold"
          >
            mid={curr.mid}
          </div>
        )}

        <div
          style={{ left: posToLeft(rPos) + rOffset }}
          className="absolute top-3 -translate-x-1/2 px-3 py-0.5 rounded-md bg-rose-500 text-white font-mono text-[14px] font-bold"
        >
          R={currR}
        </div>

        <div className="flex items-center" style={{ gap }}>
          {arr.map((val, idx) => {
            const isElim = elimSet.has(idx);
            const isMid = hasMid && idx === curr.mid;
            const hit = isFound && (isMid || idx === currL);

            return (
              <div
                key={idx}
                style={{ width: cellW }}
                className="flex flex-col items-center gap-2.5"
              >
                <div
                  className={`w-full h-28 rounded-2xl border-2 flex items-center justify-center font-mono text-[34px] font-bold ${
                    hit
                      ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200 scale-[1.04]'
                      : isMid
                      ? 'bg-amber-400/15 border-amber-400 text-amber-200 scale-[1.03]'
                      : isElim
                      ? 'bg-[#090F1A] border-slate-800/80 text-slate-600 opacity-25'
                      : 'bg-[#131D31] border-slate-600 text-slate-100'
                  }`}
                >
                  {val}
                </div>
                <span
                  className={`font-mono text-[14px] ${
                    isElim ? 'text-slate-600 opacity-40' : 'text-slate-400'
                  }`}
                >
                  [{idx}]
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Focused Single-Line Caption */}
      {curr.caption && (
        <div
          style={{ opacity: easeOutCubic(beatLocalMs / 220) }}
          className={`w-full max-w-[940px] rounded-xl border px-7 py-4 text-center text-[20px] font-medium ${
            isFound
              ? 'bg-emerald-950/35 border-emerald-500/40 text-emerald-200'
              : 'bg-[#131D31] border-slate-700/80 text-slate-100'
          }`}
        >
          {curr.caption}
        </div>
      )}
    </div>
  );
};

const PitfallFixScene: React.FC<SceneRenderProps> = ({ scene, beat, beatLocalMs }) => {
  const v = (scene.visual || {}) as {
    bad_code?: string[];
    bad_reason?: string;
    good_code?: string[];
    good_tip?: string;
  };
  const focus = (beat?.focus || {}) as VibeBeatFocus;
  const stage = focus.stage || 'fix';
  const revealT = easeOutCubic(beatLocalMs / 260);

  const badLines = v.bad_code || [];
  const goodLines = v.good_code || [];
  const maxLen = Math.max(
    ...badLines.map((l) => l.length),
    ...goodLines.map((l) => l.length),
    0,
  );
  const monoCls = maxLen > 38 ? 'text-[15px] leading-7' : 'text-[18px] leading-8';

  const leftOpacity = stage === 'fix' ? 0.38 : 1;
  const showWhy = stage === 'why' || stage === 'fix';
  const showRight = stage === 'fix';

  return (
    <div className="flex-1 flex flex-col justify-center gap-7 px-14 pb-16">
      {scene.chapter_title && (
        <h2 className="text-[32px] font-bold text-[#F8FAFC] text-center tracking-tight">
          {scene.chapter_title}
        </h2>
      )}

      <div className="grid grid-cols-2 gap-8 items-stretch">
        {/* Left: Easy-to-Hit Pitfall */}
        <div
          style={{ opacity: leftOpacity }}
          className="rounded-2xl border border-slate-700/80 border-t-4 border-t-rose-500 bg-[#131D31] p-7 flex flex-col justify-between gap-5"
        >
          <div className="space-y-4">
            <div className="flex items-center gap-2.5 text-rose-300 text-[21px] font-bold">
              <XCircle className="w-6 h-6 text-rose-400 shrink-0" />
              <span>容易写错</span>
            </div>
            <div
              className={`rounded-xl bg-[#090D16] border border-rose-500/25 p-5 font-mono overflow-hidden ${monoCls}`}
            >
              {badLines.map((line, i) => (
                <div key={i} className="whitespace-pre text-rose-100">
                  {highlightCppLine(line)}
                </div>
              ))}
            </div>
          </div>

          {v.bad_reason && (
            <div
              style={{ opacity: showWhy ? (stage === 'why' ? revealT : 1) : 0 }}
              className="rounded-xl bg-rose-950/40 border border-rose-500/25 px-5 py-4 text-[17px] text-rose-200 leading-relaxed"
            >
              {v.bad_reason}
            </div>
          )}
        </div>

        {/* Right: Clean Correct Fix */}
        <div
          style={{
            opacity: showRight ? revealT : 0.16,
            transform: `translateY(${showRight ? lerp(8, 0, revealT) : 8}px)`,
          }}
          className="rounded-2xl border border-slate-700/80 border-t-4 border-t-emerald-500 bg-[#131D31] p-7 flex flex-col justify-between gap-5"
        >
          <div className="space-y-4">
            <div className="flex items-center gap-2.5 text-emerald-300 text-[21px] font-bold">
              <CheckCircle2 className="w-6 h-6 text-emerald-400 shrink-0" />
              <span>正确写法</span>
            </div>
            <div
              className={`rounded-xl bg-[#071014] border border-emerald-500/25 p-5 font-mono overflow-hidden ${monoCls}`}
            >
              {goodLines.map((line, i) => (
                <div key={i} className="whitespace-pre text-emerald-100">
                  {highlightCppLine(line)}
                </div>
              ))}
            </div>
          </div>

          {v.good_tip && (
            <div className="rounded-xl bg-emerald-950/40 border border-emerald-500/25 px-5 py-4 text-[17px] text-emerald-200 leading-relaxed">
              {v.good_tip}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

const SummaryCloseScene: React.FC<SceneRenderProps> = ({
  scene,
  beat,
  beatLocalMs,
  accentWarm,
}) => {
  const v = (scene.visual || {}) as {
    points?: string[];
    closing?: string;
  };
  const focus = (beat?.focus || {}) as VibeBeatFocus;
  const points = v.points || [];
  const visibleCount =
    focus.visible_count !== undefined
      ? Math.max(0, Math.min(points.length, focus.visible_count))
      : points.length;
  const revealT = easeOutCubic(beatLocalMs / 260);

  return (
    <div className="flex-1 flex flex-col justify-center gap-7 px-20 pb-16 max-w-[1040px] mx-auto w-full">
      {scene.chapter_title && (
        <h2 className="text-[34px] font-bold text-[#F8FAFC] text-center tracking-tight">
          {scene.chapter_title}
        </h2>
      )}

      <div className="space-y-4">
        {points.map((pt, idx) => {
          const isShown = idx < visibleCount;
          const isNewest = idx === visibleCount - 1 && !focus.show_closing;
          return (
            <div
              key={idx}
              style={{
                opacity: !isShown ? 0 : isNewest ? revealT : 0.82,
                transform: `translateY(${!isShown ? 12 : isNewest ? lerp(12, 0, revealT) : 0}px)`,
              }}
              className={`rounded-2xl border px-7 py-5 flex items-baseline gap-5 ${
                isNewest
                  ? accentWarm
                    ? 'bg-[#152036] border-amber-400/75'
                    : 'bg-[#152036] border-[#38BDF8]'
                  : 'bg-[#131D31] border-slate-800'
              }`}
            >
              <span
                className={`font-mono text-[18px] font-bold shrink-0 ${
                  accentWarm ? 'text-amber-300' : 'text-[#38BDF8]'
                }`}
              >
                0{idx + 1}
              </span>
              <p className="text-[22px] text-[#F8FAFC] font-medium leading-snug">{pt}</p>
            </div>
          );
        })}
      </div>

      {v.closing && focus.show_closing && (
        <div
          style={{
            opacity: revealT,
            transform: `translateY(${lerp(8, 0, revealT)}px)`,
          }}
          className={`mx-auto px-7 py-3 rounded-full text-[19px] font-semibold border ${
            accentWarm
              ? 'bg-amber-400/12 text-amber-200 border-amber-400/35'
              : 'bg-sky-400/12 text-sky-200 border-sky-400/35'
          }`}
        >
          {v.closing}
        </div>
      )}
    </div>
  );
};

// =========================================================================
// Main 0ms Beat-Synced VibeVideoPlayer Component
// =========================================================================

export const VibeVideoPlayer: React.FC<VibeVideoPlayerProps> = ({
  video,
  forcedTimeMs,
  exportMode = false,
  onTimeUpdate,
}) => {
  const scenes = video.scenes || [];
  const totalDurationMs = useMemo(() => {
    const last = scenes[scenes.length - 1];
    const lastEnd = last ? last.start_ms + last.duration_ms : 0;
    const declared =
      video.total_duration_ms && video.total_duration_ms > 0 ? video.total_duration_ms : 0;
    return Math.max(declared, lastEnd, 10000);
  }, [video.total_duration_ms, scenes]);

  const accentWarm = video.phase <= 1;
  const stageLabel = video.stage_label || video.exam_badge;

  const [playing, setPlaying] = useState(false);
  const [currentTimeMs, setCurrentTimeMs] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  /** Toggle: false = 旁白开 (YunjianNeural + subtle SFX); true = 纯音效极客模式 */
  const [geekSfxOnly, setGeekSfxOnly] = useState(false);
  const [showSubtitles, setShowSubtitles] = useState(true);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [scale, setScale] = useState(1);

  const outerRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const rafRef = useRef<number | null>(null);
  const lastFrameTsRef = useRef<number>(0);
  const lastBeatIdRef = useRef<string | null>(null);
  const timeRef = useRef<number>(0);

  useEffect(() => {
    setPlaying(false);
    setCurrentTimeMs(0);
    timeRef.current = 0;
    lastBeatIdRef.current = null;
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
    }
  }, [video.node_code]);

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

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.playbackRate = playbackRate;
    audio.muted = geekSfxOnly;
  }, [playbackRate, geekSfxOnly]);

  const activeTimeMs =
    forcedTimeMs !== undefined
      ? Math.max(0, Math.min(totalDurationMs, forcedTimeMs))
      : currentTimeMs;

  // Resolve active scene + optional outgoing scene for 320ms smooth crossfade
  const { activeScene, prevScene, crossfadeT } = useMemo(() => {
    if (scenes.length === 0) {
      return {
        activeScene: null as VibeScene | null,
        prevScene: null as VibeScene | null,
        crossfadeT: 1,
      };
    }
    let idx = scenes.findIndex(
      (s) => activeTimeMs >= s.start_ms && activeTimeMs < s.start_ms + s.duration_ms,
    );
    if (idx === -1) {
      idx = activeTimeMs >= totalDurationMs ? scenes.length - 1 : 0;
    }
    const sc = scenes[idx];
    const elapsedInScene = Math.max(0, activeTimeMs - sc.start_ms);
    const inCrossfade = idx > 0 && elapsedInScene < CROSSFADE_MS;
    return {
      activeScene: sc,
      prevScene: inCrossfade ? scenes[idx - 1] : null,
      crossfadeT: inCrossfade ? easeOutCubic(elapsedInScene / CROSSFADE_MS) : 1,
    };
  }, [scenes, activeTimeMs, totalDurationMs]);

  const activeBeatInfo = useMemo(() => {
    if (!activeScene) {
      return { beat: null as VibeBeat | null, prevBeat: null as VibeBeat | null, beatIdx: 0, beatLocalMs: 0 };
    }
    return resolveBeatInScene(activeScene, activeTimeMs);
  }, [activeScene, activeTimeMs]);

  const prevSceneEndBeatInfo = useMemo(() => {
    if (!prevScene) return null;
    return resolveBeatInScene(prevScene, prevScene.start_ms + prevScene.duration_ms);
  }, [prevScene]);

  // Trigger restrained SFX strictly on atomic beat transitions in live playback
  useEffect(() => {
    if (exportMode || forcedTimeMs !== undefined || !playing || !activeBeatInfo.beat) return;
    const beat = activeBeatInfo.beat;
    if (lastBeatIdRef.current !== beat.id) {
      lastBeatIdRef.current = beat.id;
      if (beat.sfx) {
        vibeSfx.playNamed(beat.sfx);
      }
    }
  }, [exportMode, forcedTimeMs, playing, activeBeatInfo.beat]);

  // 60fps master clock synced to <audio>
  useEffect(() => {
    if (!playing || forcedTimeMs !== undefined) {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      return;
    }

    lastFrameTsRef.current = performance.now();
    const tick = (now: number) => {
      const dt = (now - lastFrameTsRef.current) * playbackRate;
      lastFrameTsRef.current = now;

      const audio = audioRef.current;
      let nextMs: number;
      if (audio && !audio.paused && Number.isFinite(audio.currentTime) && audio.readyState >= 2) {
        nextMs = audio.currentTime * 1000;
      } else {
        nextMs = timeRef.current + dt;
      }

      if (nextMs >= totalDurationMs) {
        timeRef.current = totalDurationMs;
        setCurrentTimeMs(totalDurationMs);
        onTimeUpdate?.(totalDurationMs);
        setPlaying(false);
        if (audio && !audio.paused) audio.pause();
        return;
      }

      timeRef.current = nextMs;
      setCurrentTimeMs(nextMs);
      onTimeUpdate?.(nextMs);
      rafRef.current = requestAnimationFrame(tick);
    };

    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [playing, playbackRate, totalDurationMs, forcedTimeMs, onTimeUpdate]);

  const togglePlay = useCallback(() => {
    const audio = audioRef.current;
    if (playing) {
      setPlaying(false);
      audio?.pause();
      return;
    }
    if (timeRef.current >= totalDurationMs - 80) {
      timeRef.current = 0;
      setCurrentTimeMs(0);
      if (audio) audio.currentTime = 0;
    }
    setPlaying(true);
    if (audio && video.audio_url) {
      audio.currentTime = timeRef.current / 1000;
      audio.muted = geekSfxOnly;
      audio.playbackRate = playbackRate;
      void audio.play().catch(() => {});
    }
  }, [playing, totalDurationMs, video.audio_url, geekSfxOnly, playbackRate]);

  const seekTo = useCallback(
    (ms: number) => {
      const clamped = Math.max(0, Math.min(totalDurationMs, ms));
      timeRef.current = clamped;
      setCurrentTimeMs(clamped);
      lastBeatIdRef.current = null;
      if (audioRef.current) {
        audioRef.current.currentTime = clamped / 1000;
      }
      onTimeUpdate?.(clamped);
    },
    [totalDurationMs, onTimeUpdate],
  );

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

  const renderSceneContent = (
    scene: VibeScene,
    beat: VibeBeat | null,
    prevBeat: VibeBeat | null,
    beatLocalMs: number,
  ) => {
    const props: SceneRenderProps = {
      scene,
      beat,
      prevBeat,
      beatLocalMs,
      accentWarm,
      stageLabel,
    };
    switch (scene.type) {
      case 'title_intro':
      case 'title_burst':
        return <TitleIntroScene {...props} />;
      case 'concept_visual':
      case 'pain_point_split':
      case 'memory_machine':
      case 'flow_branch_loop':
        return <ConceptVisualScene {...props} />;
      case 'code_walkthrough':
      case 'code_typewriter':
        return <CodeWalkthroughScene {...props} />;
      case 'array_dryrun':
      case 'algo_visualizer':
        return <ArrayDryRunScene {...props} />;
      case 'pitfall_fix':
      case 'pitfall_alert':
        return <PitfallFixScene {...props} />;
      case 'summary_close':
      case 'takeaway_cards':
        return <SummaryCloseScene {...props} />;
      default:
        return <TitleIntroScene {...props} />;
    }
  };

  const progressPct = clamp01(activeTimeMs / Math.max(1, totalDurationMs)) * 100;
  const activeSubtitle = activeBeatInfo.beat?.subtitle || activeScene?.narration || '';
  const subtitleFade =
    activeTimeMs === 0 ? 1 : easeOutCubic(Math.min(1, (activeBeatInfo.beatLocalMs + 20) / 130));

  return (
    <div
      ref={outerRef}
      className={`w-full flex flex-col ${
        isFullscreen ? 'bg-[#060911] h-screen justify-center p-4' : ''
      }`}
    >
      {/* Hidden Edge-TTS Audio Track */}
      {!exportMode && video.audio_url && (
        <audio ref={audioRef} src={video.audio_url} preload="auto" />
      )}

      {/* Clean Matte 16:9 Canonical 1280x720 Video Stage */}
      <div
        ref={stageRef}
        className={`relative w-full aspect-[16/9] overflow-hidden select-none bg-[#0B1220] ${
          exportMode
            ? ''
            : 'rounded-2xl border border-slate-800 shadow-[0_18px_48px_-20px_rgba(0,0,0,0.75)]'
        }`}
      >
        <div
          style={{
            width: BASE_W,
            height: BASE_H,
            transform: `scale(${scale})`,
            transformOrigin: 'top left',
          }}
          className="relative overflow-hidden bg-[#0B1220] text-[#F8FAFC] flex flex-col"
        >
          {/* Ultra-Quiet Top Step Ribbon (V5.2 Structured Roadmap, Zero Clutter) */}
          <div className="relative z-20 px-12 pt-5 pb-2 flex items-center justify-between gap-4 text-[14px] text-slate-400 shrink-0">
            <div className="flex items-center gap-2.5 min-w-0">
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  accentWarm ? 'bg-amber-400' : 'bg-[#38BDF8]'
                }`}
              />
              <span className="text-slate-300 font-medium shrink-0">{video.title}</span>
              {video.steps &&
              video.steps.length > 0 &&
              activeScene?.step_index !== undefined ? (
                <div className="flex items-center gap-1.5 ml-2 overflow-hidden">
                  {video.steps.map((stepLabel, sIdx) => {
                    const isActive = sIdx === activeScene.step_index;
                    const isDone = sIdx < (activeScene.step_index ?? 0);
                    return (
                      <React.Fragment key={sIdx}>
                        <span
                          className={`px-2 py-0.5 rounded text-[13px] whitespace-nowrap ${
                            isActive
                              ? accentWarm
                                ? 'bg-amber-400/15 text-amber-300 font-semibold'
                                : 'bg-sky-400/15 text-[#38BDF8] font-semibold'
                              : isDone
                              ? 'text-slate-400'
                              : 'text-slate-600'
                          }`}
                        >
                          {stepLabel}
                        </span>
                        {sIdx < video.steps!.length - 1 && (
                          <span className="text-slate-700 text-[12px]">·</span>
                        )}
                      </React.Fragment>
                    );
                  })}
                </div>
              ) : activeScene?.chapter_title ? (
                <>
                  <span className="text-slate-600">·</span>
                  <span className="text-slate-400 truncate">{activeScene.chapter_title}</span>
                </>
              ) : null}
            </div>
            <span className="font-mono text-[13px] text-slate-500 tabular-nums shrink-0">
              {formatMs(activeTimeMs)} / {formatMs(totalDurationMs)}
            </span>
          </div>

          {/* Seamless 320ms Crossfade Scene Layer */}
          <div className="relative flex-1 flex flex-col min-h-0">
            {prevScene && prevSceneEndBeatInfo && (
              <div
                style={{ opacity: 1 - crossfadeT }}
                className="absolute inset-0 flex flex-col pointer-events-none"
              >
                {renderSceneContent(
                  prevScene,
                  prevSceneEndBeatInfo.beat,
                  prevSceneEndBeatInfo.prevBeat,
                  prevSceneEndBeatInfo.beatLocalMs,
                )}
              </div>
            )}

            {activeScene && (
              <div
                style={{ opacity: crossfadeT }}
                className="relative z-10 flex-1 flex flex-col min-h-0"
              >
                {renderSceneContent(
                  activeScene,
                  activeBeatInfo.beat,
                  activeBeatInfo.prevBeat,
                  activeBeatInfo.beatLocalMs,
                )}
              </div>
            )}
          </div>

          {/* 0ms Beat-Locked Clean Subtitle Bar */}
          {showSubtitles && activeSubtitle && (
            <div className="absolute bottom-6 inset-x-0 z-30 flex justify-center px-16 pointer-events-none">
              <div
                style={{ opacity: subtitleFade }}
                className="px-7 py-2.5 rounded-xl bg-[#050811]/88 border border-slate-700/55 text-[23px] font-medium text-[#F8FAFC] tracking-wide leading-snug text-center max-w-[1060px]"
              >
                {activeSubtitle}
              </div>
            </div>
          )}

          {/* Subtle Bottom Progress Hairline */}
          <div className="absolute bottom-0 inset-x-0 h-[3px] bg-slate-800/80 z-30">
            <div
              style={{ width: `${progressPct}%` }}
              className={`h-full ${accentWarm ? 'bg-amber-400' : 'bg-[#38BDF8]'}`}
            />
          </div>
        </div>
      </div>

      {/* Minimal Interactive Player Controls (Hidden in exportMode) */}
      {!exportMode && (
        <div className="mt-3 rounded-xl bg-slate-950 border border-slate-800 px-4 py-3 space-y-2.5">
          {/* Segmented Chapter Scrubber */}
          <div className="flex items-center gap-1.5">
            {scenes.map((sc, idx) => {
              const widthPct = (sc.duration_ms / Math.max(1, totalDurationMs)) * 100;
              const segProg = clamp01(
                (activeTimeMs - sc.start_ms) / Math.max(1, sc.duration_ms),
              );
              return (
                <button
                  key={sc.id}
                  type="button"
                  title={`${idx + 1}. ${sc.chapter_title || sc.title || ''}`}
                  onClick={(e) => {
                    const rect = e.currentTarget.getBoundingClientRect();
                    const ratio = clamp01((e.clientX - rect.left) / Math.max(1, rect.width));
                    seekTo(sc.start_ms + ratio * sc.duration_ms);
                  }}
                  style={{ width: `${widthPct}%` }}
                  className="group relative h-2 rounded-full bg-slate-800 overflow-hidden cursor-pointer hover:h-2.5 transition-all"
                >
                  <div
                    style={{ width: `${segProg * 100}%` }}
                    className={`h-full rounded-full ${
                      accentWarm ? 'bg-amber-400' : 'bg-[#38BDF8]'
                    }`}
                  />
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-300">
            {/* Left Transport */}
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={togglePlay}
                className={`h-8 px-3.5 rounded-lg font-semibold inline-flex items-center gap-1.5 text-slate-950 ${
                  accentWarm
                    ? 'bg-amber-400 hover:bg-amber-300'
                    : 'bg-[#38BDF8] hover:bg-sky-300'
                }`}
              >
                {playing ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                <span>{playing ? '暂停' : '播放'}</span>
              </button>

              <button
                type="button"
                onClick={() => seekTo(0)}
                className="h-8 w-8 rounded-lg border border-slate-700 hover:border-slate-500 flex items-center justify-center text-slate-300"
                title="重新播放"
                aria-label="重新播放"
              >
                <RotateCcw className="w-3.5 h-3.5" />
              </button>

              <span className="font-mono text-slate-400 tabular-nums">
                {formatMs(activeTimeMs)} / {formatMs(totalDurationMs)}
              </span>

              {activeScene?.chapter_title && (
                <span className="hidden md:inline text-slate-400 truncate max-w-[260px]">
                  · {activeScene.chapter_title}
                </span>
              )}
            </div>

            {/* Right Controls */}
            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-lg bg-slate-900 border border-slate-800 p-0.5">
                {RATES.map((r) => (
                  <button
                    key={r}
                    type="button"
                    onClick={() => setPlaybackRate(r)}
                    className={`px-2 py-1 rounded-md font-mono text-[11px] font-semibold transition-colors ${
                      playbackRate === r
                        ? 'bg-slate-700 text-white'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {r}x
                  </button>
                ))}
              </div>

              <button
                type="button"
                onClick={() => setGeekSfxOnly((v) => !v)}
                className={`h-8 px-2.5 rounded-lg border font-medium inline-flex items-center gap-1.5 transition-colors ${
                  geekSfxOnly
                    ? 'bg-sky-500/15 border-sky-400/50 text-sky-300'
                    : 'bg-slate-900 border-slate-700 text-slate-200 hover:border-slate-500'
                }`}
                title="切换老师旁白或纯音效极客模式"
              >
                {geekSfxOnly ? (
                  <>
                    <VolumeX className="w-3.5 h-3.5" />
                    <span>纯音效极客模式</span>
                  </>
                ) : (
                  <>
                    <Volume2 className="w-3.5 h-3.5" />
                    <span>旁白开</span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => setShowSubtitles((s) => !s)}
                className={`h-8 px-2.5 rounded-lg border inline-flex items-center gap-1 ${
                  showSubtitles
                    ? 'border-slate-600 text-white bg-slate-800'
                    : 'border-slate-800 text-slate-500'
                }`}
                title="字幕开关"
              >
                <Captions className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">字幕</span>
              </button>

              <button
                type="button"
                onClick={() => void toggleFullscreen()}
                className="h-8 w-8 rounded-lg border border-slate-700 hover:border-slate-500 flex items-center justify-center text-slate-300"
                title="全屏播放"
                aria-label="全屏播放"
              >
                {isFullscreen ? (
                  <Minimize2 className="w-3.5 h-3.5" />
                ) : (
                  <Maximize2 className="w-3.5 h-3.5" />
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default VibeVideoPlayer;
