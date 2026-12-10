import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Clock, RefreshCw, Sparkles, X } from 'lucide-react';
import { api } from '@/lib/api';
import type { MistakeItem, ProblemListItem } from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars, VerdictBadge } from '@/components/ui/StatusBadge';

export const MistakeBookPage: React.FC = () => {
  const { competition, trackCode } = useWorkspaceStore();

  const [items, setItems] = useState<MistakeItem[]>([]);
  const [dueCount, setDueCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [dueOnly, setDueOnly] = useState(false);

  const [variantsModal, setVariantsModal] = useState<{
    nodeTitle: string;
    variants: ProblemListItem[];
  } | null>(null);
  const [variantsLoading, setVariantsLoading] = useState(false);

  const loadMistakes = async () => {
    setLoading(true);
    try {
      const res = await api.getMistakes({
        competition,
        track_code: trackCode || undefined,
        status: statusFilter || undefined,
        due_only: dueOnly || undefined,
      });
      setItems(res.items || []);
      setDueCount(res.due_count || 0);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMistakes();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [competition, trackCode, statusFilter, dueOnly]);

  const handleResolve = async (id: string) => {
    const updated = await api.resolveMistake(id);
    setItems((prev) => prev.map((m) => (m.id === id ? updated : m)));
  };

  const openVariants = async (id: string) => {
    setVariantsLoading(true);
    try {
      const res = await api.getMistakeVariants(id);
      setVariantsModal({ nodeTitle: res.node_title, variants: res.variants || [] });
    } finally {
      setVariantsLoading(false);
    }
  };

  return (
    <div className="max-w-[1320px] w-full mx-auto px-5 py-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs">
            {[
              { key: '', label: '全部' },
              { key: 'open', label: '待订正' },
              { key: 'reviewing', label: '复刷中' },
              { key: 'resolved', label: '已掌握' },
            ].map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setStatusFilter(tab.key)}
                className={`px-3 py-1.5 rounded-md font-medium transition-all ${
                  statusFilter === tab.key
                    ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                    : 'text-slate-500 dark:text-slate-400'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setDueOnly((v) => !v)}
            className={`h-8 px-3 rounded-lg border text-xs font-medium inline-flex items-center gap-1.5 ${
              dueOnly
                ? 'border-amber-400 bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300'
                : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
            }`}
          >
            <Clock className="w-3.5 h-3.5" />
            待复刷 ({dueCount})
          </button>
        </div>

        <span className="text-xs text-slate-400 tabular-nums">{items.length} 条记录</span>
      </div>

      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        {loading ? (
          <PageLoader compact />
        ) : items.length === 0 ? (
          <div className="py-16 text-center text-sm text-slate-400">暂无错题记录</div>
        ) : (
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {items.map((m) => (
              <div
                key={m.id}
                className="px-5 py-4 flex flex-wrap items-center justify-between gap-4 hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <Link
                      to={`/problems/${m.problem_id}`}
                      className="text-sm font-semibold text-slate-900 dark:text-white hover:text-blue-600"
                    >
                      {m.problem_title}
                    </Link>
                    <VerdictBadge verdict={m.error_tag} />
                    {m.is_due && (
                      <span className="px-1.5 py-0.5 rounded text-[11px] font-medium bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300">
                        今日复刷
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-3 text-xs text-slate-400 tabular-nums">
                    <span>{m.node_title}</span>
                    <span>最近得分 {m.last_score}</span>
                    <span>已复刷 {m.review_count} 次</span>
                    {m.next_review_at && (
                      <span>
                        下次复刷 {new Date(m.next_review_at).toLocaleDateString('zh-CN')}
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <Link
                    to={`/problems/${m.problem_id}`}
                    className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium inline-flex items-center gap-1"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    重做
                  </Link>
                  <button
                    type="button"
                    disabled={variantsLoading}
                    onClick={() => openVariants(m.id)}
                    className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-blue-600" />
                    变式题
                  </button>
                  {m.status !== 'resolved' && (
                    <button
                      type="button"
                      onClick={() => handleResolve(m.id)}
                      className="h-8 px-3 rounded-lg border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/40 text-xs font-medium inline-flex items-center gap-1"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      已掌握
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Variants Modal */}
      {variantsModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/40 backdrop-blur-[1px] flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <span className="text-sm font-semibold text-slate-900 dark:text-white">
                {variantsModal.nodeTitle} · 同源变式题
              </span>
              <button
                type="button"
                onClick={() => setVariantsModal(null)}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 max-h-80 overflow-y-auto space-y-2">
              {variantsModal.variants.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-400">暂无同节点其他变式题</div>
              ) : (
                variantsModal.variants.map((v) => (
                  <Link
                    key={v.id}
                    to={`/problems/${v.id}`}
                    onClick={() => setVariantsModal(null)}
                    className="flex items-center justify-between px-3.5 py-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-sm"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono text-xs text-slate-400">{v.pid}</span>
                      <span className="font-medium text-slate-800 dark:text-slate-100 truncate">
                        {v.title}
                      </span>
                    </div>
                    <DifficultyStars level={v.difficulty} />
                  </Link>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default MistakeBookPage;
