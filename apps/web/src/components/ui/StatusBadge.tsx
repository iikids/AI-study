import React from 'react';

const VERDICT_STYLES: Record<string, string> = {
  AC: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800',
  ACCEPTED: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800',
  PASS: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800',
  OK: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800',
  WA: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950/60 dark:text-red-300 dark:border-red-800',
  FAIL: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950/60 dark:text-red-300 dark:border-red-800',
  OBJ_WRONG: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950/60 dark:text-red-300 dark:border-red-800',
  TLE: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800',
  MLE: 'bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-950/60 dark:text-orange-300 dark:border-orange-800',
  RE: 'bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-950/60 dark:text-purple-300 dark:border-purple-800',
  OLE: 'bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-950/60 dark:text-orange-300 dark:border-orange-800',
  CE: 'bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
  PARTIAL: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800',
  UNSUBMITTED: 'bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700',
  UNANSWERED: 'bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700',
  PENDING: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800',
  RUNNING: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800',
  JUDGING: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800',
};

const VERDICT_LABELS: Record<string, string> = {
  AC: '通过 AC',
  ACCEPTED: '通过 AC',
  PASS: '通过',
  OK: '运行正常',
  WA: '答案错误 WA',
  FAIL: '未通过',
  OBJ_WRONG: '选择题错题',
  TLE: '超时 TLE',
  MLE: '超内存 MLE',
  RE: '运行错 RE',
  OLE: '输出超限 OLE',
  CE: '语法错 CE',
  PARTIAL: '部分得分',
  UNSUBMITTED: '未作答',
  UNANSWERED: '未作答',
  PENDING: '排队中',
  RUNNING: '运行中',
  JUDGING: '评测中',
  SKIPPED: '已跳过',
};

export const VerdictBadge: React.FC<{
  verdict: string;
  compact?: boolean;
  className?: string;
}> = ({ verdict, compact = false, className = '' }) => {
  const key = (verdict || 'PENDING').toUpperCase();
  const style =
    VERDICT_STYLES[key] ||
    'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700';
  const label = compact ? key : VERDICT_LABELS[key] || key;

  return (
    <span
      data-verdict={key}
      title={key}
      className={`inline-flex items-center px-2 py-0.5 text-xs font-semibold rounded border tabular-nums whitespace-nowrap ${style} ${className}`}
    >
      {label}
    </span>
  );
};

export function getMasteryTier(score: number): {
  label: string;
  colorClass: string;
  dotClass: string;
  hex: string;
} {
  if (score <= 0) {
    return {
      label: '未学习',
      colorClass: 'text-slate-500 bg-slate-100 dark:bg-slate-800 dark:text-slate-400',
      dotClass: 'bg-slate-400',
      hex: '#94A3B8',
    };
  }
  if (score < 60) {
    return {
      label: '薄弱',
      colorClass: 'text-red-700 bg-red-50 dark:bg-red-950/60 dark:text-red-300',
      dotClass: 'bg-red-500',
      hex: '#EF4444',
    };
  }
  if (score < 80) {
    return {
      label: '进阶',
      colorClass: 'text-amber-700 bg-amber-50 dark:bg-amber-950/60 dark:text-amber-300',
      dotClass: 'bg-amber-500',
      hex: '#F59E0B',
    };
  }
  return {
    label: '已掌握',
    colorClass: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950/60 dark:text-emerald-300',
    dotClass: 'bg-emerald-500',
    hex: '#10B981',
  };
}

export const DifficultyStars: React.FC<{ level: number }> = ({ level }) => {
  const safe = Math.max(1, Math.min(5, Math.round(level || 1)));
  return (
    <span className="inline-flex items-center gap-0.5 text-xs font-medium text-slate-500 dark:text-slate-400 tabular-nums">
      L{safe}
    </span>
  );
};
