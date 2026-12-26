import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Lock,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { CopyrightQueueItem, CopyrightQueueResponse } from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';

type QueueStatusFilter = 'review_required' | 'archived' | 'all';
type ResolveAction = 'archive' | 'approve_clean' | 'keep_quarantined';

const ACTION_LABELS: Record<ResolveAction, string> = {
  archive: '归档隐藏',
  approve_clean: '审核放行',
  keep_quarantined: '保留隔离',
};

const TIER_BADGE_CLASS: Record<string, string> = {
  S: 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border-blue-200/80 dark:border-blue-800',
  A: 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200/80 dark:border-emerald-800',
  B: 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200/80 dark:border-slate-700',
};

function renderCopyrightBadge(item: CopyrightQueueItem) {
  if (item.is_archived) {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-semibold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
        已归档
      </span>
    );
  }
  if (item.copyright_status === 'review_required') {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-semibold bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200/80 dark:border-amber-900/60">
        待审隔离
      </span>
    );
  }
  if (item.copyright_status === 'clean' || item.copyright_status === 'approved') {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-semibold bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200/80 dark:border-emerald-900/60">
        干净放行
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-mono bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
      {item.copyright_status}
    </span>
  );
}

export const ConsoleCopyrightPage: React.FC = () => {
  const [statusFilter, setStatusFilter] = useState<QueueStatusFilter>('review_required');
  const [searchInput, setSearchInput] = useState('');
  const [queryText, setQueryText] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 25;

  const [data, setData] = useState<CopyrightQueueResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [resolvingKey, setResolvingKey] = useState<string | null>(null);

  const loadQueue = useCallback(
    async (isRefresh = false) => {
      if (isRefresh) setRefreshing(true);
      else setLoading(true);
      setError(null);
      try {
        const res = await api.getConsoleCopyrightQueue({
          status: statusFilter,
          q: queryText.trim() || undefined,
          page,
          page_size: pageSize,
        });
        setData(res);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : '加载版权审核队列失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [statusFilter, queryText, page]
  );

  useEffect(() => {
    loadQueue(false);
  }, [loadQueue]);

  const handleResolve = async (item: CopyrightQueueItem, action: ResolveAction) => {
    const key = `${item.id}:${action}`;
    setResolvingKey(key);
    setError(null);
    setNotice(null);
    try {
      await api.resolveCopyrightItem(item.id, { action });
      setNotice(`已对 ${item.pid}「${item.title}」执行：${ACTION_LABELS[action]}`);
      await loadQueue(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '版权处置失败');
    } finally {
      setResolvingKey(null);
    }
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    setQueryText(searchInput);
  };

  const summary = data?.summary;
  const items = data?.items || [];
  const total = data?.total || 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="max-w-[1360px] w-full mx-auto px-6 py-6 space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
          版权与题库总控
        </h1>
        <button
          type="button"
          disabled={refreshing}
          onClick={() => loadQueue(true)}
          className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          刷新队列
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/30 px-4 py-3 text-xs text-red-700 dark:text-red-300 flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            {error}
          </span>
          <button type="button" onClick={() => setError(null)} className="font-semibold hover:underline">
            关闭
          </button>
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/30 px-4 py-3 text-xs text-emerald-700 dark:text-emerald-300 flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice(null)} className="font-semibold hover:underline">
            关闭
          </button>
        </div>
      )}

      {/* 4 Compact Summary Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>待审版权</span>
            <ShieldAlert className="w-4 h-4 text-amber-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-amber-600 dark:text-amber-400 tabular-nums">
            {(summary?.review_required_count ?? 0).toLocaleString()}
          </div>
        </div>

        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>已归档隐藏</span>
            <Archive className="w-4 h-4 text-slate-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
            {(summary?.archived_count ?? 0).toLocaleString()}
          </div>
        </div>

        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>模考防泄题保留池</span>
            <Lock className="w-4 h-4 text-blue-600 dark:text-blue-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-blue-600 dark:text-blue-400 tabular-nums">
            {(summary?.exam_reserved_count ?? 0).toLocaleString()}
          </div>
        </div>

        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>干净活跃题库</span>
            <ShieldCheck className="w-4 h-4 text-emerald-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
            {(summary?.clean_active_count ?? 0).toLocaleString()}
          </div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="inline-flex p-1 rounded-lg bg-slate-100 dark:bg-slate-800 font-medium">
          {(
            [
              { key: 'review_required', label: '待审队列' },
              { key: 'archived', label: '已归档' },
              { key: 'all', label: '全部' },
            ] as Array<{ key: QueueStatusFilter; label: string }>
          ).map((pill) => (
            <button
              key={pill.key}
              type="button"
              onClick={() => {
                setStatusFilter(pill.key);
                setPage(1);
              }}
              className={`px-3.5 py-1.5 rounded-md transition-all ${
                statusFilter === pill.key
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              {pill.label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSearchSubmit} className="relative w-full sm:w-72">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="搜索题号、标题或来源..."
            className="w-full h-9 pl-8 pr-16 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 focus:outline-none focus:border-blue-500"
          />
          <button
            type="submit"
            className="absolute right-1.5 top-1/2 -translate-y-1/2 h-6 px-2.5 rounded-md bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-[11px] font-medium"
          >
            搜索
          </button>
        </form>
      </div>

      {/* Queue Table */}
      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        {loading && !data ? (
          <PageLoader compact />
        ) : items.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400">当前筛选下无题目记录</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-500 dark:text-slate-400 bg-slate-50/60 dark:bg-slate-950/40">
                  <th className="py-3 px-4 font-medium">题号</th>
                  <th className="py-3 px-3 font-medium">题目名称</th>
                  <th className="py-3 px-3 font-medium">来源系列</th>
                  <th className="py-3 px-3 font-medium">分层</th>
                  <th className="py-3 px-3 font-medium">关联节点</th>
                  <th className="py-3 px-3 font-medium">版权 / 归档状态</th>
                  <th className="py-3 px-4 font-medium text-right">审核处置</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {items.map((item) => {
                  const rowBusy = resolvingKey?.startsWith(`${item.id}:`) ?? false;
                  const tierClass =
                    TIER_BADGE_CLASS[item.quality_tier] || TIER_BADGE_CLASS.B;

                  return (
                    <tr
                      key={item.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-3 px-4 font-mono font-semibold text-slate-700 dark:text-slate-200 whitespace-nowrap">
                        {item.pid}
                      </td>
                      <td className="py-3 px-3 max-w-[260px]">
                        <div className="font-semibold text-slate-900 dark:text-white truncate">
                          {item.title}
                        </div>
                        <div className="font-mono text-[11px] text-slate-400 truncate">
                          {item.slug}
                        </div>
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono text-[11px] text-slate-700 dark:text-slate-300">
                          {item.source_series || '—'}
                        </span>
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <span
                          className={`inline-flex items-center justify-center w-6 h-6 rounded-md border font-bold text-[11px] ${tierClass}`}
                        >
                          {item.quality_tier || 'B'}
                        </span>
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300 max-w-[180px] truncate">
                        {item.node_title || '—'}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        {renderCopyrightBadge(item)}
                      </td>
                      <td className="py-3 px-4 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={rowBusy}
                            onClick={() => handleResolve(item, 'archive')}
                            className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-red-300 hover:bg-red-50 dark:hover:bg-red-950/30 hover:text-red-700 dark:hover:text-red-300 text-slate-700 dark:text-slate-200 font-medium disabled:opacity-40 transition-colors"
                          >
                            {resolvingKey === `${item.id}:archive` ? '处理中...' : '归档隐藏'}
                          </button>
                          <button
                            type="button"
                            disabled={rowBusy}
                            onClick={() => handleResolve(item, 'approve_clean')}
                            className="h-7 px-2.5 rounded-md border border-emerald-200 dark:border-emerald-800 bg-emerald-50/70 dark:bg-emerald-950/40 hover:bg-emerald-100 dark:hover:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300 font-semibold disabled:opacity-40 transition-colors"
                          >
                            {resolvingKey === `${item.id}:approve_clean` ? '处理中...' : '审核放行'}
                          </button>
                          <button
                            type="button"
                            disabled={rowBusy}
                            onClick={() => handleResolve(item, 'keep_quarantined')}
                            className="h-7 px-2.5 rounded-md border border-amber-200 dark:border-amber-800/80 bg-amber-50/60 dark:bg-amber-950/30 hover:bg-amber-100/80 dark:hover:bg-amber-950/60 text-amber-700 dark:text-amber-300 font-medium disabled:opacity-40 transition-colors"
                          >
                            {resolvingKey === `${item.id}:keep_quarantined`
                              ? '处理中...'
                              : '保留隔离'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        <div className="px-4 py-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
          <span className="tabular-nums">
            共 {total} 题 · 第 {page} / {totalPages} 页
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={page <= 1 || loading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              上一页
            </button>
            <button
              type="button"
              disabled={page >= totalPages || loading}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              下一页
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default ConsoleCopyrightPage;
