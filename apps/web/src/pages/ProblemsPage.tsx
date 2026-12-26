import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, ChevronLeft, ChevronRight, Search } from 'lucide-react';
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

const PAGE_SIZE = 25;

export const ProblemsPage: React.FC = () => {
  const { competition, trackCode } = useWorkspaceStore();

  const [items, setItems] = useState<ProblemListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);

  const [query, setQuery] = useState('');
  const [kind, setKind] = useState('');
  const [qualityTier, setQualityTier] = useState('');
  const [cognitiveLevel, setCognitiveLevel] = useState('');
  const [sourceSeries, setSourceSeries] = useState('');
  const [scopeAllTrack, setScopeAllTrack] = useState(true);

  useEffect(() => {
    setKind('');
    setPage(1);
  }, [competition]);

  useEffect(() => {
    setPage(1);
  }, [trackCode, scopeAllTrack, kind, qualityTier, cognitiveLevel, sourceSeries, query]);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      api
        .getProblems({
          competition,
          track_code: scopeAllTrack ? undefined : trackCode || undefined,
          kind: kind || undefined,
          quality_tier: qualityTier || undefined,
          cognitive_level: cognitiveLevel || undefined,
          source_series: sourceSeries || undefined,
          q: query.trim() || undefined,
          page,
          page_size: PAGE_SIZE,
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
  }, [
    competition,
    trackCode,
    scopeAllTrack,
    kind,
    qualityTier,
    cognitiveLevel,
    sourceSeries,
    query,
    page,
  ]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const kindOptions: Array<{ value: string; label: string }> =
    competition === 'oi'
      ? [
          { value: '', label: '全部题型' },
          { value: 'oi_code', label: 'OI 编程题' },
          { value: 'oi_objective', label: 'OI 客观题' },
        ]
      : [
          { value: '', label: '全部题型' },
          { value: 'llm_objective', label: 'AI 理论题' },
          { value: 'llm_prompt', label: 'Prompt 实验' },
        ];

  return (
    <div className="max-w-[1360px] w-full mx-auto px-5 py-6 space-y-4">
      {/* Compact Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索题号或标题"
              className="h-9 w-52 pl-8 pr-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs focus:outline-none focus:border-blue-500"
            />
          </div>

          <select
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
          >
            {kindOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>

          {competition === 'oi' && (
            <>
              <select
                value={qualityTier}
                onChange={(e) => setQualityTier(e.target.value)}
                className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
              >
                <option value="">全部质量</option>
                <option value="S">S 级精品</option>
                <option value="A">A 级核心</option>
                <option value="B">B 级储备</option>
              </select>

              <select
                value={cognitiveLevel}
                onChange={(e) => setCognitiveLevel(e.target.value)}
                className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
              >
                <option value="">T1–T4</option>
                <option value="T1">T1 模板</option>
                <option value="T2">T2 变式</option>
                <option value="T3">T3 融合</option>
                <option value="T4">T4 思维</option>
              </select>

              <select
                value={sourceSeries}
                onChange={(e) => setSourceSeries(e.target.value)}
                className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
              >
                <option value="">全部题源</option>
                <option value="CCF_GESP">CCF GESP</option>
                <option value="CCF_CSP_J">CSP-J</option>
                <option value="CCF_CSP_S">CSP-S</option>
                <option value="CCF_NOIP">NOIP</option>
                <option value="Codeforces">Codeforces</option>
                <option value="AtCoder_ABC">AtCoder</option>
                <option value="CSES">CSES</option>
                <option value="USACO">USACO</option>
              </select>
            </>
          )}

          <button
            type="button"
            onClick={() => setScopeAllTrack((v) => !v)}
            className={`h-9 px-3 rounded-lg border text-xs font-medium transition-colors ${
              !scopeAllTrack
                ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
            }`}
          >
            {scopeAllTrack ? '全库' : '当前赛段'}
          </button>
        </div>

        <span className="text-xs text-slate-400 tabular-nums">{total.toLocaleString()} 题</span>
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
                  <th className="py-3 pl-5 pr-2 w-10">状态</th>
                  <th className="py-3 px-2.5 w-24">题号</th>
                  <th className="py-3 px-2.5">题目</th>
                  <th className="py-3 px-2.5 w-20">层级</th>
                  <th className="py-3 px-2.5 w-20">Rating</th>
                  <th className="py-3 px-2.5 w-16">质量</th>
                  <th className="py-3 px-2.5 w-28">题源</th>
                  <th className="py-3 px-2.5 w-40">知识点</th>
                  <th className="py-3 pl-2.5 pr-5 w-16 text-right">得分</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-sm">
                {items.map((p) => (
                  <tr
                    key={p.id}
                    className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
                  >
                    <td className="py-2.5 pl-5 pr-2">
                      {p.solved ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                      ) : (
                        <span className="inline-block w-3.5 h-3.5 rounded-full border border-slate-300 dark:border-slate-600" />
                      )}
                    </td>
                    <td className="py-2.5 px-2.5 font-mono text-xs text-slate-500 dark:text-slate-400">
                      {p.pid}
                    </td>
                    <td className="py-2.5 px-2.5">
                      <Link
                        to={`/problems/${p.id}`}
                        className="font-medium text-slate-900 dark:text-slate-100 hover:text-blue-600 dark:hover:text-blue-400"
                      >
                        {p.title}
                      </Link>
                    </td>
                    <td className="py-2.5 px-2.5">
                      {p.cognitive_level ? (
                        <span className="inline-flex px-1.5 py-0.5 rounded text-[11px] font-mono font-semibold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                          {p.cognitive_level}
                        </span>
                      ) : (
                        <span className="text-[11px] text-slate-400">
                          {KIND_LABELS[p.kind] || p.kind}
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 px-2.5 font-mono text-xs text-slate-600 dark:text-slate-300 tabular-nums">
                      {p.difficulty_rating ? p.difficulty_rating : <DifficultyStars level={p.difficulty} />}
                    </td>
                    <td className="py-2.5 px-2.5">
                      {p.quality_tier ? (
                        <span
                          className={`inline-flex px-1.5 py-0.5 rounded text-[11px] font-bold ${
                            p.quality_tier === 'S'
                              ? 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                              : p.quality_tier === 'A'
                              ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                              : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                          }`}
                        >
                          {p.quality_tier}
                        </span>
                      ) : (
                        <span className="text-xs text-slate-300">—</span>
                      )}
                    </td>
                    <td className="py-2.5 px-2.5 text-xs text-slate-500 dark:text-slate-400 truncate max-w-[120px]">
                      {p.source_series || KIND_LABELS[p.kind]}
                    </td>
                    <td className="py-2.5 px-2.5 text-xs text-slate-500 dark:text-slate-400 truncate max-w-[160px]">
                      {p.node_title || '—'}
                    </td>
                    <td className="py-2.5 pl-2.5 pr-5 text-right text-xs font-semibold tabular-nums text-slate-700 dark:text-slate-300">
                      {p.best_score > 0 ? p.best_score : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Server-Side Pagination Bar */}
        {total > PAGE_SIZE && (
          <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500">
            <span className="tabular-nums">
              第 {page} / {totalPages} 页
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 disabled:opacity-40 inline-flex items-center gap-1"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                上一页
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 disabled:opacity-40 inline-flex items-center gap-1"
              >
                下一页
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default ProblemsPage;
