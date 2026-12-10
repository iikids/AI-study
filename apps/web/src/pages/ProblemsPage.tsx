import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Search } from 'lucide-react';
import { api } from '@/lib/api';
import type { ProblemKind, ProblemListItem } from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { DifficultyStars } from '@/components/ui/StatusBadge';
import { PageLoader } from '@/components/ui/PageLoader';

const KIND_LABELS: Record<ProblemKind, string> = {
  oi_objective: 'OI 客观',
  oi_code: 'OI 编程',
  llm_objective: 'AI 理论',
  llm_prompt: 'Prompt 实验',
};

export const ProblemsPage: React.FC = () => {
  const { competition, trackCode } = useWorkspaceStore();

  const [items, setItems] = useState<ProblemListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);

  const [query, setQuery] = useState('');
  const [kind, setKind] = useState<string>('');
  const [difficulty, setDifficulty] = useState<string>('');
  const [scopeAllTrack, setScopeAllTrack] = useState(false);

  useEffect(() => {
    setKind('');
  }, [competition]);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      api
        .getProblems({
          competition,
          track_code: scopeAllTrack ? undefined : trackCode || undefined,
          kind: kind || undefined,
          difficulty: difficulty ? Number(difficulty) : undefined,
          q: query.trim() || undefined,
          page: 1,
          page_size: 50,
        })
        .then((res) => {
          if (!active) return;
          setItems(res.items || []);
          setTotal(res.total || 0);
        })
        .catch(() => {})
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 150);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [competition, trackCode, scopeAllTrack, kind, difficulty, query]);

  const kindOptions: Array<{ value: string; label: string }> =
    competition === 'oi'
      ? [
          { value: '', label: '全部题型' },
          { value: 'oi_objective', label: 'OI 客观题' },
          { value: 'oi_code', label: 'OI 编程题' },
        ]
      : [
          { value: '', label: '全部题型' },
          { value: 'llm_objective', label: 'AI 理论题' },
          { value: 'llm_prompt', label: 'Prompt 实验' },
        ];

  return (
    <div className="max-w-[1320px] w-full mx-auto px-5 py-6 space-y-4">
      {/* Compact Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索题号或标题"
              className="h-9 w-56 pl-8 pr-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs focus:outline-none focus:border-blue-500"
            />
          </div>

          <select
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200 focus:outline-none focus:border-blue-500"
          >
            {kindOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>

          <select
            value={difficulty}
            onChange={(e) => setDifficulty(e.target.value)}
            className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200 focus:outline-none focus:border-blue-500"
          >
            <option value="">全部难度</option>
            <option value="1">L1</option>
            <option value="2">L2</option>
            <option value="3">L3</option>
            <option value="4">L4</option>
            <option value="5">L5</option>
          </select>

          <button
            type="button"
            onClick={() => setScopeAllTrack((v) => !v)}
            className={`h-9 px-3 rounded-lg border text-xs font-medium transition-colors ${
              scopeAllTrack
                ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
            }`}
          >
            {scopeAllTrack ? '全部赛段' : '当前赛段'}
          </button>
        </div>

        <span className="text-xs text-slate-400 tabular-nums">{total} 题</span>
      </div>

      {/* Table */}
      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        {loading ? (
          <PageLoader compact />
        ) : items.length === 0 ? (
          <div className="py-16 text-center text-sm text-slate-400">暂无匹配题目</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800 text-[11px] font-semibold text-slate-400 uppercase">
                  <th className="py-3 pl-5 pr-3 w-12">状态</th>
                  <th className="py-3 px-3 w-24">题号</th>
                  <th className="py-3 px-3">题目</th>
                  <th className="py-3 px-3 w-28">类型</th>
                  <th className="py-3 px-3 w-44">知识点</th>
                  <th className="py-3 px-3 w-16">难度</th>
                  <th className="py-3 pl-3 pr-5 w-24 text-right">得分</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-sm">
                {items.map((p) => (
                  <tr
                    key={p.id}
                    className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
                  >
                    <td className="py-3 pl-5 pr-3">
                      {p.solved ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                      ) : (
                        <span className="inline-block w-3.5 h-3.5 rounded-full border border-slate-300 dark:border-slate-600" />
                      )}
                    </td>
                    <td className="py-3 px-3 font-mono text-xs text-slate-500 dark:text-slate-400">
                      {p.pid}
                    </td>
                    <td className="py-3 px-3">
                      <Link
                        to={`/problems/${p.id}`}
                        className="font-medium text-slate-900 dark:text-slate-100 hover:text-blue-600 dark:hover:text-blue-400"
                      >
                        {p.title}
                      </Link>
                    </td>
                    <td className="py-3 px-3">
                      <span className="inline-flex px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                        {KIND_LABELS[p.kind] || p.kind}
                      </span>
                    </td>
                    <td className="py-3 px-3 text-xs text-slate-500 dark:text-slate-400 truncate max-w-[180px]">
                      {p.node_title || '—'}
                    </td>
                    <td className="py-3 px-3">
                      <DifficultyStars level={p.difficulty} />
                    </td>
                    <td className="py-3 pl-3 pr-5 text-right text-xs font-semibold tabular-nums text-slate-700 dark:text-slate-300">
                      {p.best_score > 0 ? p.best_score : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};

export default ProblemsPage;
