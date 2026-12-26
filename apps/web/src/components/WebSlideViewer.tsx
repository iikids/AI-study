import React, { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Download,
  Maximize2,
  Minimize2,
} from 'lucide-react';
import { PageLoader } from '@/components/ui/PageLoader';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

interface WebSlideViewerProps {
  slidesMd: string;
  title?: string;
  pptxDownloadUrl?: string | null;
  onDownloadPptx?: () => void;
}

/**
 * Splits Marp/Markdown slides on `---` dividers while ignoring YAML frontmatter
 * and fenced code blocks.
 */
export function parseSlidesMarkdown(raw: string): string[] {
  if (!raw || !raw.trim()) return [];
  let text = raw.replace(/\r\n/g, '\n').trim();

  // Strip optional YAML frontmatter at top
  if (text.startsWith('---\n')) {
    const endFrontmatter = text.indexOf('\n---\n', 4);
    if (endFrontmatter !== -1) {
      const header = text.slice(4, endFrontmatter);
      if (/^[a-zA-Z0-9_-]+\s*:/m.test(header)) {
        text = text.slice(endFrontmatter + 5).trim();
      }
    }
  }

  const lines = text.split('\n');
  const slides: string[] = [];
  let buf: string[] = [];
  let inFence = false;

  for (const line of lines) {
    if (/^\s*```/.test(line)) {
      inFence = !inFence;
      buf.push(line);
      continue;
    }
    if (!inFence && /^\s*---\s*$/.test(line)) {
      const chunk = buf.join('\n').trim();
      if (chunk) slides.push(chunk);
      buf = [];
      continue;
    }
    buf.push(line);
  }
  const tail = buf.join('\n').trim();
  if (tail) slides.push(tail);

  return slides;
}

export const WebSlideViewer: React.FC<WebSlideViewerProps> = ({
  slidesMd,
  title,
  pptxDownloadUrl,
  onDownloadPptx,
}) => {
  const slides = useMemo(() => parseSlidesMarkdown(slidesMd), [slidesMd]);
  const [index, setIndex] = useState(0);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const stageRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setIndex(0);
  }, [slidesMd]);

  const total = slides.length;
  const safeIdx = Math.min(index, Math.max(0, total - 1));

  const goPrev = useCallback(() => {
    setIndex((i) => Math.max(0, i - 1));
  }, []);

  const goNext = useCallback(() => {
    setIndex((i) => Math.min(Math.max(0, total - 1), i + 1));
  }, [total]);

  const toggleFullscreen = useCallback(async () => {
    const el = stageRef.current;
    if (!el) return;
    try {
      if (!document.fullscreenElement) {
        await el.requestFullscreen();
      } else {
        await document.exitFullscreen();
      }
    } catch {
      // Ignore fullscreen denial in restricted browsers
    }
  }, []);

  useEffect(() => {
    const onFsChange = () => {
      setIsFullscreen(Boolean(document.fullscreenElement));
    };
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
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
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [goNext, goPrev, toggleFullscreen]);

  if (total === 0) {
    return (
      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 py-16 text-center text-sm text-slate-400">
        暂无 PPT 讲义
      </div>
    );
  }

  return (
    <div
      ref={stageRef}
      className={`rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 shadow-card flex flex-col overflow-hidden ${
        isFullscreen ? 'fixed inset-0 z-50 rounded-none border-none' : ''
      }`}
    >
      {/* Slide Canvas */}
      <div
        className={`flex-1 flex flex-col justify-center overflow-y-auto px-8 sm:px-14 py-8 sm:py-12 ${
          isFullscreen ? 'max-w-5xl w-full mx-auto' : 'min-h-[460px]'
        }`}
      >
        <Suspense fallback={<PageLoader compact />}>
          <MarkdownRenderer
            content={slides[safeIdx]}
            className={isFullscreen ? 'text-lg leading-relaxed' : 'text-[15.5px] leading-relaxed'}
          />
        </Suspense>
      </div>

      {/* Progress Hairline */}
      <div className="h-0.5 w-full bg-slate-100 dark:bg-slate-800">
        <div
          className="h-full bg-blue-600 transition-all duration-200"
          style={{ width: `${((safeIdx + 1) / total) * 100}%` }}
        />
      </div>

      {/* Bottom Controls */}
      <div className="px-4 h-11 bg-slate-50/80 dark:bg-slate-900 border-t border-slate-200/80 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
        <div className="text-xs text-slate-500 dark:text-slate-400 truncate max-w-[40%]">
          {title || ''}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={safeIdx === 0}
            onClick={goPrev}
            className="h-7 w-7 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 disabled:opacity-35 flex items-center justify-center text-slate-700 dark:text-slate-200"
            aria-label="上一页"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <span className="text-xs font-mono font-semibold text-slate-700 dark:text-slate-200 tabular-nums min-w-[56px] text-center">
            {safeIdx + 1} / {total}
          </span>
          <button
            type="button"
            disabled={safeIdx >= total - 1}
            onClick={goNext}
            className="h-7 w-7 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 disabled:opacity-35 flex items-center justify-center text-slate-700 dark:text-slate-200"
            aria-label="下一页"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          {(onDownloadPptx || pptxDownloadUrl) && (
            <button
              type="button"
              onClick={() => {
                if (onDownloadPptx) {
                  onDownloadPptx();
                } else if (pptxDownloadUrl) {
                  window.open(pptxDownloadUrl, '_blank', 'noopener');
                }
              }}
              className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1"
              title="下载 PPTX"
            >
              <Download className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">PPTX</span>
            </button>
          )}
          <button
            type="button"
            onClick={toggleFullscreen}
            className="h-7 w-7 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 flex items-center justify-center text-slate-600 dark:text-slate-300"
            title={isFullscreen ? '退出全屏 (Esc)' : '全屏放映 (F)'}
            aria-label="切换全屏"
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
  );
};

export default WebSlideViewer;
