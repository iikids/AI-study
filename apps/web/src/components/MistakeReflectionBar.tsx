import React, { useState } from 'react';
import { Check, X } from 'lucide-react';

export interface ReflectionTagOption {
  code: string;
  label: string;
}

export const REFLECTION_TAGS: ReflectionTagOption[] = [
  { code: 'idea_stuck', label: '思路没转过来' },
  { code: 'boundary_bug', label: '边界细节错' },
  { code: 'overflow_oob', label: '忘开 long long 或越界' },
  { code: 'complexity_tle', label: '复杂度超时' },
];

interface MistakeReflectionBarProps {
  onSelect: (tagCode: string, tagLabel: string) => Promise<void> | void;
  onDismiss: () => void;
}

export const MistakeReflectionBar: React.FC<MistakeReflectionBarProps> = ({
  onSelect,
  onDismiss,
}) => {
  const [submitting, setSubmitting] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const handlePick = async (opt: ReflectionTagOption) => {
    if (submitting) return;
    setSubmitting(opt.code);
    try {
      await onSelect(opt.code, opt.label);
      setDone(true);
      window.setTimeout(onDismiss, 900);
    } finally {
      setSubmitting(null);
    }
  };

  return (
    <div className="rounded-lg border border-blue-200/80 dark:border-blue-900 bg-blue-50/60 dark:bg-blue-950/30 px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
      {done ? (
        <span className="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-300 font-medium">
          <Check className="w-3.5 h-3.5" />
          已记入避坑清单
        </span>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-slate-600 dark:text-slate-300 font-medium mr-1">
              上次卡点：
            </span>
            {REFLECTION_TAGS.map((opt) => (
              <button
                key={opt.code}
                type="button"
                disabled={submitting !== null}
                onClick={() => handlePick(opt)}
                className="px-2.5 py-1 rounded-full bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 hover:border-blue-500 hover:text-blue-600 dark:hover:text-blue-400 text-slate-700 dark:text-slate-200 font-medium transition-colors disabled:opacity-50"
              >
                {opt.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={onDismiss}
            className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
            aria-label="关闭"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </>
      )}
    </div>
  );
};

export default MistakeReflectionBar;
