import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Award,
  BookMarked,
  CheckCircle2,
  Compass,
  Lightbulb,
  Loader2,
  Lock,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { ChapterSummaryItem } from '@/types/api';

interface ChapterSummaryModalProps {
  open: boolean;
  initialPhase: number;
  onClose: () => void;
  onJumpToNodeCode?: (nodeCode: string) => void;
}

function formatExamAnchor(anchor: ChapterSummaryItem['exam_anchor']): string | null {
  if (!anchor) return null;
  if (typeof anchor === 'string') {
    const trimmed = anchor.trim();
    if (!trimmed) return null;
    if (trimmed.startsWith('{')) {
      const m = trimmed.match(/['"]label['"]\s*:\s*['"]([^'"]+)['"]/);
      if (m) return m[1];
    }
    return trimmed;
  }
  return anchor.label?.trim() || anchor.summary?.trim() || null;
}

export const ChapterSummaryModal: React.FC<ChapterSummaryModalProps> = ({
  open,
  initialPhase,
  onClose,
  onJumpToNodeCode,
}) => {
  const [chapters, setChapters] = useState<ChapterSummaryItem[]>([]);
  const [activePhase, setActivePhase] = useState<number>(initialPhase);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [examLocked, setExamLocked] = useState(false);

  useEffect(() => {
    if (open) {
      setActivePhase(initialPhase);
    }
  }, [open, initialPhase]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  // Always revalidate with server on open so active-exam 403 EXAM_LOCKED can never be bypassed
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setExamLocked(false);
    setChapters([]);
    api
      .getChapterSummaries()
      .then((res) => {
        if (cancelled) return;
        const list = res.chapters || res.summaries || res.items || [];
        setChapters(list);
      })
      .catch((err) => {
        if (cancelled) return;
        setChapters([]);
        if (err instanceof ApiError && (err.status === 403 || err.code === 'EXAM_LOCKED')) {
          setExamLocked(true);
          setError(err.message || '考试进行中，章节总结已锁定禁用');
        } else {
          setError(err instanceof ApiError ? err.message : '加载章节总结失败');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  const current = useMemo(() => {
    if (chapters.length === 0) return null;
    return chapters.find((c) => c.phase === activePhase) || chapters[0];
  }, [chapters, activePhase]);

  if (!open) return null;

  const anchorLabel = current ? formatExamAnchor(current.exam_anchor) : null;

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-950/55 backdrop-blur-[2px] flex justify-end"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="章节权威总结"
    >
      <div
        data-testid="chapter-summary-modal"
        className="w-full max-w-[960px] h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Header + Compact Phase Switcher */}
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/90 flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-blue-600 text-white flex items-center justify-center shrink-0">
              <BookMarked className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white leading-tight">
                六阶章节权威总结
              </h2>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                考场 3 秒选型决策表 · 高频红线 · 费曼复盘
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="inline-flex p-0.5 rounded-lg bg-slate-200/70 dark:bg-slate-800 text-xs font-mono font-semibold">
              {[0, 1, 2, 3, 4, 5].map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => setActivePhase(p)}
                  className={`px-2.5 py-1 rounded-md transition-colors ${
                    activePhase === p
                      ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-sky-400 shadow-sm'
                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  P{p}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg hover:bg-slate-200/70 dark:hover:bg-slate-800 text-slate-500 dark:text-slate-400"
              aria-label="关闭"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {loading ? (
            <div className="py-20 flex items-center justify-center gap-2 text-sm text-slate-400">
              <Loader2 className="w-4 h-4 animate-spin" />
              正在加载章节总结...
            </div>
          ) : error ? (
            <div
              data-testid={examLocked ? 'chapter-summary-exam-locked' : 'chapter-summary-error'}
              className={`rounded-xl border px-5 py-4 text-sm flex items-center gap-3 ${
                examLocked
                  ? 'bg-amber-50 dark:bg-amber-950/30 border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-200'
                  : 'bg-red-50 dark:bg-red-950/30 border-red-200 dark:border-red-900 text-red-600 dark:text-red-300'
              }`}
            >
              {examLocked && <Lock className="w-4 h-4 shrink-0" />}
              <span>{error}</span>
            </div>
          ) : !current ? (
            <div className="py-20 text-center text-sm text-slate-400">暂无该章节总结数据</div>
          ) : (
            <>
              {/* Hero Summary Banner */}
              <div className="rounded-2xl bg-gradient-to-br from-blue-50/90 to-slate-50 dark:from-blue-950/35 dark:to-slate-900 border border-blue-200/75 dark:border-blue-900/60 p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <span className="px-2.5 py-0.5 rounded-md bg-blue-600 text-white font-mono text-xs font-bold">
                      Phase {current.phase}
                    </span>
                    <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                      {current.title}
                    </h3>
                    {current.node_count !== undefined && (
                      <span className="text-xs font-mono text-slate-500 dark:text-slate-400">
                        共 {current.node_count} 节
                      </span>
                    )}
                  </div>
                  {anchorLabel && (
                    <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-amber-50 dark:bg-amber-950/50 border border-amber-200/80 dark:border-amber-800/70 text-xs font-semibold text-amber-800 dark:text-amber-300">
                      <Award className="w-3.5 h-3.5 shrink-0" />
                      {anchorLabel}
                    </span>
                  )}
                </div>

                {current.subtitle && (
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    {current.subtitle}
                  </div>
                )}

                <p className="text-[15px] font-medium text-slate-800 dark:text-slate-100 leading-relaxed">
                  {current.core_takeaway}
                </p>
              </div>

              {/* 1. 3-Second Exam Decision Table */}
              {current.decision_table && current.decision_table.length > 0 && (
                <section className="space-y-3">
                  <div className="flex items-center gap-2">
                    <Compass className="w-4 h-4 text-blue-600 dark:text-sky-400" />
                    <h4 className="text-sm font-bold text-slate-900 dark:text-white">
                      考场 3 秒选型决策表
                    </h4>
                  </div>

                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden bg-white dark:bg-slate-950/50">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="bg-slate-50 dark:bg-slate-900 border-b border-slate-200 dark:border-slate-800 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                          <th className="py-2.5 px-4 w-[42%]">看到题目特征 / 数据范围</th>
                          <th className="py-2.5 px-4 w-[28%]">首选算法 / 语法</th>
                          <th className="py-2.5 px-4 w-[18%]">复杂度</th>
                          <th className="py-2.5 px-4 w-[12%] text-right">定位</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80 text-xs">
                        {current.decision_table.map((row, idx) => (
                          <tr
                            key={idx}
                            className="hover:bg-slate-50/70 dark:hover:bg-slate-900/50 transition-colors"
                          >
                            <td className="py-3 px-4 text-slate-700 dark:text-slate-200 leading-relaxed">
                              {row.signal}
                            </td>
                            <td className="py-3 px-4 font-semibold text-blue-700 dark:text-sky-300">
                              {row.tool}
                            </td>
                            <td className="py-3 px-4 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                              {row.complexity || '—'}
                            </td>
                            <td className="py-3 px-4 text-right">
                              {row.node_code && onJumpToNodeCode ? (
                                <button
                                  type="button"
                                  onClick={() => {
                                    onJumpToNodeCode(row.node_code!);
                                    onClose();
                                  }}
                                  className="inline-flex items-center gap-0.5 text-blue-600 dark:text-sky-400 hover:underline font-semibold"
                                >
                                  精学
                                  <ArrowRight className="w-3 h-3" />
                                </button>
                              ) : (
                                <span className="text-slate-300 dark:text-slate-700">—</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              {/* 2. Top Pitfalls Redline List */}
              {current.top_pitfalls && current.top_pitfalls.length > 0 && (
                <section className="space-y-3">
                  <div className="flex items-center gap-2">
                    <AlertTriangle className="w-4 h-4 text-rose-500" />
                    <h4 className="text-sm font-bold text-slate-900 dark:text-white">
                      本章高频挂分红线榜
                    </h4>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                    {current.top_pitfalls.map((pf, idx) => (
                      <div
                        key={idx}
                        className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/50 p-4 space-y-2.5"
                      >
                        <div className="text-xs font-bold text-slate-900 dark:text-white">
                          {idx + 1}. {pf.title}
                        </div>
                        <div className="text-xs text-rose-700 dark:text-rose-300 bg-rose-50/75 dark:bg-rose-950/30 rounded-lg px-3 py-2 leading-relaxed">
                          <span className="font-semibold mr-1">易错：</span>
                          {pf.mistake}
                        </div>
                        <div className="text-xs text-emerald-800 dark:text-emerald-300 bg-emerald-50/75 dark:bg-emerald-950/30 rounded-lg px-3 py-2 leading-relaxed flex items-start gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                          <span>{pf.fix}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {/* 3. Feynman Review Playbook */}
              {current.study_playbook && current.study_playbook.length > 0 && (
                <section className="space-y-3">
                  <div className="flex items-center gap-2">
                    <Lightbulb className="w-4 h-4 text-amber-500" />
                    <h4 className="text-sm font-bold text-slate-900 dark:text-white">
                      本阶段高效复盘 3 步
                    </h4>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    {current.study_playbook.map((step, idx) => (
                      <div
                        key={idx}
                        className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/40 p-4 space-y-1.5"
                      >
                        <span className="font-mono text-xs font-bold text-blue-600 dark:text-sky-400">
                          0{idx + 1}
                        </span>
                        <p className="text-xs text-slate-700 dark:text-slate-200 leading-relaxed">
                          {step}
                        </p>
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

export default ChapterSummaryModal;
