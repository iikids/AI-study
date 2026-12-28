import React, { useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link, useSearchParams } from 'react-router-dom';
import { Clapperboard, Presentation, RefreshCw, Sparkles } from 'lucide-react';
import type { V5SlidesDataset, VibeVideoDataset } from '@/types/v5';
import { RichSlideViewer } from '@/components/RichSlideViewer';
import { VibeVideoPlayer } from '@/components/VibeVideoPlayer';

type ShowcaseMode = 'vibe' | 'ppt';

declare global {
  interface Window {
    __v5Ready?: boolean;
    __v5SetTime?: (ms: number) => void;
    __v5SetSlide?: (slideIdx: number, dryRunStep?: number) => void;
    __v5Meta?: {
      lesson: string;
      mode: ShowcaseMode;
      totalDurationMs: number;
      slideCount: number;
    };
  }
}

const LESSON_TABS_V52 = [
  {
    code: 'p0_01_computer_env',
    shortLabel: 'Phase 0 · 零基础第 1 课',
    themeHint: '清透浅色板书',
  },
  {
    code: 'p2_04_binary_search',
    shortLabel: 'Phase 2 · 二分查找',
    themeHint: '极简深色板书',
  },
] as const;

const LESSON_TABS_V53 = [
  {
    code: 'p2_12_linear_dp',
    shortLabel: 'Phase 2 · 线性 DP (LIS)',
    themeHint: 'V5.3 题解式微课',
  },
  {
    code: 'p3_07_shortest_path',
    shortLabel: 'Phase 3 · 堆优化 Dijkstra',
    themeHint: 'V5.3 题解式微课',
  },
] as const;

export const V5SampleShowcasePage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();

  const packParam = (searchParams.get('pack') || '').toLowerCase();
  const isV53 = packParam === 'v5_3' || packParam === 'v5.3';
  const lessonTabs = isV53 ? LESSON_TABS_V53 : LESSON_TABS_V52;

  const exportMode = searchParams.get('export') === '1';
  const modeParam = (searchParams.get('mode') || 'vibe').toLowerCase();
  const mode: ShowcaseMode = !isV53 && modeParam === 'ppt' ? 'ppt' : 'vibe';
  const lessonCode =
    searchParams.get('lesson') || (isV53 ? 'p2_12_linear_dp' : 'p0_01_computer_env');

  const initialSlideParam = Number.parseInt(searchParams.get('slide') || '0', 10);
  const initialStepParam = searchParams.get('step');
  const initialTimeParam = searchParams.get('t');

  const [slidesData, setSlidesData] = useState<V5SlidesDataset | null>(null);
  const [vibeData, setVibeData] = useState<VibeVideoDataset | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [forcedTimeMs, setForcedTimeMs] = useState<number | undefined>(() => {
    if (initialTimeParam !== null && !Number.isNaN(Number(initialTimeParam))) {
      return Number(initialTimeParam);
    }
    return exportMode ? 0 : undefined;
  });

  const [forcedSlideIdx, setForcedSlideIdx] = useState<number>(() =>
    Number.isNaN(initialSlideParam) ? 0 : Math.max(0, initialSlideParam),
  );
  const [forcedDryRunStep, setForcedDryRunStep] = useState<number | undefined>(() => {
    if (initialStepParam !== null && !Number.isNaN(Number(initialStepParam))) {
      return Number(initialStepParam);
    }
    return undefined;
  });

  // Sync URL query params if navigated programmatically
  useEffect(() => {
    if (initialTimeParam !== null && !Number.isNaN(Number(initialTimeParam))) {
      setForcedTimeMs(Number(initialTimeParam));
    } else if (!exportMode) {
      setForcedTimeMs(undefined);
    }
  }, [initialTimeParam, exportMode]);

  useEffect(() => {
    if (!Number.isNaN(initialSlideParam)) {
      setForcedSlideIdx(Math.max(0, initialSlideParam));
    }
  }, [initialSlideParam]);

  useEffect(() => {
    if (initialStepParam !== null && !Number.isNaN(Number(initialStepParam))) {
      setForcedDryRunStep(Number(initialStepParam));
    } else {
      setForcedDryRunStep(undefined);
    }
  }, [initialStepParam]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    window.__v5Ready = false;

    if (isV53) {
      fetch('/v5-samples-3/vibe_samples_v5_3.json', { cache: 'no-store' })
        .then((r) => {
          if (!r.ok) throw new Error(`vibe_samples_v5_3.json (${r.status})`);
          return r.json() as Promise<VibeVideoDataset>;
        })
        .then((vibe) => {
          if (cancelled) return;
          setSlidesData(null);
          setVibeData(vibe);
          setLoading(false);
        })
        .catch((err: unknown) => {
          if (cancelled) return;
          setError(err instanceof Error ? err.message : 'V5.3 样板资源加载失败');
          setLoading(false);
        });
      return () => {
        cancelled = true;
      };
    }

    Promise.all([
      fetch('/v5-samples/slides_samples_2.json', { cache: 'no-store' }).then((r) => {
        if (!r.ok) throw new Error(`slides_samples_2.json (${r.status})`);
        return r.json() as Promise<V5SlidesDataset>;
      }),
      fetch('/v5-samples/vibe_samples_2.json', { cache: 'no-store' }).then((r) => {
        if (!r.ok) throw new Error(`vibe_samples_2.json (${r.status})`);
        return r.json() as Promise<VibeVideoDataset>;
      }),
    ])
      .then(([slides, vibe]) => {
        if (cancelled) return;
        setSlidesData(slides);
        setVibeData(vibe);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : '样板资源加载失败');
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [isV53]);

  const currentSlideLesson = useMemo(() => {
    if (!slidesData?.lessons) return null;
    return (
      slidesData.lessons[lessonCode] ||
      Object.values(slidesData.lessons)[0] ||
      null
    );
  }, [slidesData, lessonCode]);

  const currentVibeVideo = useMemo(() => {
    if (!vibeData?.lessons) return null;
    return (
      vibeData.lessons[lessonCode] ||
      Object.values(vibeData.lessons)[0] ||
      null
    );
  }, [vibeData, lessonCode]);

  // Expose synchronous deterministic hooks for Playwright 1080p MP4 & PNG export
  useEffect(() => {
    if (loading || error) {
      window.__v5Ready = false;
      return;
    }
    if (mode === 'vibe' && !currentVibeVideo) return;
    if (mode === 'ppt' && !currentSlideLesson) return;

    window.__v5SetTime = (ms: number) => {
      flushSync(() => {
        setForcedTimeMs(ms);
      });
    };
    window.__v5SetSlide = (idx: number, step?: number) => {
      flushSync(() => {
        setForcedSlideIdx(Math.max(0, idx));
        setForcedDryRunStep(step);
      });
    };
    window.__v5Meta = {
      lesson: lessonCode,
      mode,
      totalDurationMs: currentVibeVideo?.total_duration_ms || 0,
      slideCount: currentSlideLesson?.slides.length || 0,
    };
    window.__v5Ready = true;

    return () => {
      window.__v5Ready = false;
    };
  }, [loading, error, mode, lessonCode, currentVibeVideo, currentSlideLesson]);

  const switchParams = (next: { lesson?: string; mode?: ShowcaseMode }) => {
    const params = new URLSearchParams(searchParams);
    if (next.lesson) params.set('lesson', next.lesson);
    if (next.mode) params.set('mode', next.mode);
    params.delete('slide');
    params.delete('step');
    params.delete('t');
    setSearchParams(params, { replace: true });
  };

  // Pure 16:9 Full-Viewport Capture Mode (`?export=1`)
  if (exportMode) {
    return (
      <div className="w-screen h-screen bg-[#090D16] overflow-hidden flex items-center justify-center">
        {loading ? (
          <div className="text-slate-400 text-sm font-mono">Loading V5 sample…</div>
        ) : error ? (
          <div className="text-rose-400 text-sm font-mono">{error}</div>
        ) : mode === 'ppt' && currentSlideLesson ? (
          <div className="w-full h-full flex items-center justify-center">
            <div className="w-full max-w-[1920px]">
              <RichSlideViewer
                lesson={currentSlideLesson}
                forcedSlideIndex={forcedSlideIdx}
                forcedDryRunStep={forcedDryRunStep}
                exportMode
              />
            </div>
          </div>
        ) : mode === 'vibe' && currentVibeVideo ? (
          <div className="w-full h-full flex items-center justify-center">
            <div className="w-full max-w-[1920px]">
              <VibeVideoPlayer
                video={currentVibeVideo}
                forcedTimeMs={forcedTimeMs ?? 0}
                exportMode
              />
            </div>
          </div>
        ) : (
          <div className="text-slate-400 text-sm font-mono">Sample not found</div>
        )}
      </div>
    );
  }

  const isDarkStage =
    mode === 'vibe' ||
    currentSlideLesson?.theme === 'clean_dark' ||
    currentSlideLesson?.theme === 'dark_geek';

  return (
    <div
      className={`min-h-screen transition-colors ${
        isDarkStage
          ? 'bg-[#070B14] text-slate-100'
          : 'bg-[#F8FAFC] text-slate-900'
      }`}
    >
      {/* Compact Top Control Bar */}
      <header
        className={`sticky top-0 z-30 border-b backdrop-blur-md ${
          isDarkStage
            ? 'bg-[#0B1120]/90 border-slate-800/80'
            : 'bg-white/90 border-slate-200'
        }`}
      >
        <div className="max-w-[1380px] mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-3">
          {/* Left: Brand + Lesson Selector */}
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex items-center gap-2 shrink-0">
              <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-blue-600 to-cyan-500 text-white flex items-center justify-center shadow-sm">
                <Sparkles className="w-4 h-4" />
              </div>
              <span className="font-bold text-sm tracking-tight hidden sm:inline">
                智竞学堂 V5
              </span>
            </div>

            <div
              className={`h-5 w-px hidden sm:block ${
                isDarkStage ? 'bg-slate-800' : 'bg-slate-200'
              }`}
            />

            <div
              className={`inline-flex p-1 rounded-xl border ${
                isDarkStage
                  ? 'bg-slate-900/90 border-slate-800'
                  : 'bg-slate-100 border-slate-200'
              }`}
            >
              {lessonTabs.map((tab) => {
                const active = lessonCode === tab.code;
                return (
                  <button
                    key={tab.code}
                    type="button"
                    onClick={() => switchParams({ lesson: tab.code })}
                    className={`px-3 py-1 rounded-lg text-xs font-semibold transition-all whitespace-nowrap ${
                      active
                        ? 'bg-blue-600 text-white shadow-sm'
                        : isDarkStage
                          ? 'text-slate-400 hover:text-slate-200'
                          : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {tab.shortLabel}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right: Mode Toggle + Login Link */}
          <div className="flex items-center gap-2.5 shrink-0">
            <div
              className={`inline-flex p-1 rounded-xl border ${
                isDarkStage
                  ? 'bg-slate-900/90 border-slate-800'
                  : 'bg-slate-100 border-slate-200'
              }`}
            >
              <button
                type="button"
                onClick={() => switchParams({ mode: 'vibe' })}
                className={`px-3 py-1 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition-all ${
                  mode === 'vibe'
                    ? 'bg-gradient-to-r from-cyan-500 to-blue-600 text-white shadow-sm'
                    : isDarkStage
                      ? 'text-slate-400 hover:text-slate-200'
                      : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Clapperboard className="w-3.5 h-3.5" />
                <span>Vibe 视频课</span>
              </button>
              <button
                type="button"
                onClick={() => switchParams({ mode: 'ppt' })}
                className={`px-3 py-1 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition-all ${
                  mode === 'ppt'
                    ? 'bg-gradient-to-r from-amber-500 to-orange-500 text-white shadow-sm'
                    : isDarkStage
                      ? 'text-slate-400 hover:text-slate-200'
                      : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Presentation className="w-3.5 h-3.5" />
                <span>富版式 PPT</span>
              </button>
            </div>

            <Link
              to="/login"
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                isDarkStage
                  ? 'border-slate-700 text-slate-300 hover:border-slate-500 hover:text-white'
                  : 'border-slate-200 text-slate-600 hover:border-slate-400 hover:text-slate-900'
              }`}
            >
              登录平台
            </Link>
          </div>
        </div>
      </header>

      {/* Main 16:9 Stage */}
      <main className="max-w-[1360px] mx-auto px-4 sm:px-6 py-5">
        {loading ? (
          <div className="aspect-[16/9] rounded-2xl border border-slate-800/40 flex items-center justify-center">
            <div className="flex items-center gap-2 text-sm text-slate-400">
              <RefreshCw className="w-4 h-4 animate-spin" />
              <span>加载 V5 课程样板…</span>
            </div>
          </div>
        ) : error ? (
          <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 p-6 text-sm text-rose-400 flex items-center justify-between">
            <span>{error}</span>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="px-3 py-1.5 rounded-lg bg-rose-500 text-white text-xs font-semibold"
            >
              重试
            </button>
          </div>
        ) : mode === 'ppt' && currentSlideLesson ? (
          <RichSlideViewer
            key={currentSlideLesson.node_code}
            lesson={currentSlideLesson}
            initialSlide={forcedSlideIdx}
            forcedDryRunStep={forcedDryRunStep}
          />
        ) : mode === 'vibe' && currentVibeVideo ? (
          <VibeVideoPlayer
            key={currentVibeVideo.node_code}
            video={currentVibeVideo}
            forcedTimeMs={forcedTimeMs}
          />
        ) : (
          <div className="rounded-2xl border border-slate-700/40 p-8 text-center text-sm text-slate-400">
            未找到课程样板：{lessonCode}
          </div>
        )}
      </main>
    </div>
  );
};

export default V5SampleShowcasePage;
