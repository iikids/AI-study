import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Database,
  HardDrive,
  Presentation,
  RefreshCw,
  Search,
  Server,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  BatchBuildPptxResponse,
  ConsoleAuditLogItem,
  ConsoleOverviewResponse,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';

const AUDIT_ACTION_SUGGESTIONS = [
  'user.create',
  'user.update',
  'user.renew',
  'user.reset_password',
  'user.batch_import',
  'campus.create',
  'campus.update',
  'copyright.resolve',
  'ai_provider.create',
  'ai_provider.update',
  'ai_provider.delete',
  'pptx.batch_build',
];

function isHealthOk(status: string | undefined): boolean {
  if (!status) return false;
  const s = status.toLowerCase();
  return s === 'ok' || s === 'healthy' || s === 'up';
}

function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 19).replace('T', ' ');
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  const ss = String(d.getSeconds()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}:${ss}`;
}

function formatJsonCompact(detail: ConsoleAuditLogItem['detail']): string {
  if (detail === null || detail === undefined) return '{}';
  if (typeof detail === 'string') return detail || '{}';
  try {
    return JSON.stringify(detail);
  } catch {
    return String(detail);
  }
}

export const ConsoleOpsPage: React.FC = () => {
  const [health, setHealth] = useState<ConsoleOverviewResponse['system_health'] | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Batch PPTX Pre-generation
  const [buildingPptx, setBuildingPptx] = useState(false);
  const [pptxResult, setPptxResult] = useState<BatchBuildPptxResponse | null>(null);

  // Audit Logs Filters & Data
  const [actorInput, setActorInput] = useState('');
  const [actionInput, setActionInput] = useState('');
  const [actorQuery, setActorQuery] = useState('');
  const [actionQuery, setActionQuery] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 25;
  const [logsData, setLogsData] = useState<{
    items: ConsoleAuditLogItem[];
    total: number;
    page: number;
    page_size: number;
  } | null>(null);
  const [logsLoading, setLogsLoading] = useState(true);

  const loadHealth = useCallback(async () => {
    setHealthLoading(true);
    try {
      const ov = await api.getConsoleOverview();
      setHealth(ov.system_health);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '获取系统健康状态失败');
    } finally {
      setHealthLoading(false);
    }
  }, []);

  const loadLogs = useCallback(async () => {
    setLogsLoading(true);
    try {
      const res = await api.getConsoleAuditLogs({
        actor_username: actorQuery.trim() || undefined,
        action: actionQuery.trim() || undefined,
        page,
        page_size: pageSize,
      });
      setLogsData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载安全审计日志失败');
    } finally {
      setLogsLoading(false);
    }
  }, [actorQuery, actionQuery, page]);

  useEffect(() => {
    loadHealth();
  }, [loadHealth]);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  const handleBatchBuildPptx = async (onlyMissing: boolean) => {
    setBuildingPptx(true);
    setError(null);
    setPptxResult(null);
    try {
      const res = await api.batchBuildPptx({ only_missing: onlyMissing });
      setPptxResult(res);
      await loadLogs();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '批量预生成 PPTX 失败');
    } finally {
      setBuildingPptx(false);
    }
  };

  const handleFilterSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    setActorQuery(actorInput);
    setActionQuery(actionInput);
  };

  const handleResetFilters = () => {
    setActorInput('');
    setActionInput('');
    setActorQuery('');
    setActionQuery('');
    setPage(1);
  };

  const diskPct = Math.min(100, Math.max(0, health?.disk_used_pct ?? 0));
  const diskBarColor =
    diskPct >= 90 ? 'bg-red-500' : diskPct >= 75 ? 'bg-amber-500' : 'bg-blue-600';

  const logs = logsData?.items || [];
  const totalLogs = logsData?.total || 0;
  const totalPages = Math.max(1, Math.ceil(totalLogs / pageSize));

  return (
    <div className="max-w-[1360px] w-full mx-auto px-6 py-6 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
          系统运维与审计
        </h1>
        <button
          type="button"
          disabled={healthLoading || logsLoading}
          onClick={() => {
            loadHealth();
            loadLogs();
          }}
          className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 disabled:opacity-50"
        >
          <RefreshCw
            className={`w-3.5 h-3.5 ${healthLoading || logsLoading ? 'animate-spin' : ''}`}
          />
          刷新状态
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

      {/* Live Infrastructure Health Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { label: 'PostgreSQL', status: health?.db, icon: Database },
          { label: 'Redis', status: health?.redis, icon: Server },
          { label: 'Hydro Judge', status: health?.judge, icon: Cpu },
        ].map((svc) => {
          const ok = isHealthOk(svc.status);
          return (
            <div
              key={svc.label}
              className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card space-y-3"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-2">
                  <svc.icon className="w-4 h-4 text-slate-400" />
                  {svc.label}
                </span>
                <span
                  className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                    ok
                      ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300'
                      : 'bg-red-50 dark:bg-red-950/50 text-red-700 dark:text-red-300'
                  }`}
                >
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${
                      ok ? 'bg-emerald-500' : 'bg-red-500'
                    }`}
                  />
                  {ok ? '健康' : '异常'}
                </span>
              </div>
              <div className="font-mono text-xs text-slate-500 dark:text-slate-400">
                status: {svc.status || (healthLoading ? 'checking...' : 'unknown')}
              </div>
            </div>
          );
        })}

        {/* Disk Card */}
        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-2">
              <HardDrive className="w-4 h-4 text-slate-400" />
              服务器磁盘
            </span>
            <span className="font-mono text-xs font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
              {health ? `${diskPct.toFixed(1)}%` : '—'}
            </span>
          </div>
          <div className="h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${diskBarColor}`}
              style={{ width: `${diskPct}%` }}
            />
          </div>
          <div className="font-mono text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
            {health
              ? `可用 ${health.disk_free_gb.toFixed(1)} GB / 共 ${health.disk_total_gb.toFixed(1)} GB`
              : '读取中...'}
          </div>
        </div>
      </div>

      {/* Courseware PPTX Batch Pre-generation Card */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-lg bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
              <Presentation className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                68 节标准课件 PPTX 预生成
              </h2>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                为全部 68 个 OI 知识节点批量编译可下载 `.pptx` 课件包
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={buildingPptx}
              onClick={() => handleBatchBuildPptx(true)}
              className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 text-xs font-semibold text-slate-700 dark:text-slate-200"
            >
              仅补齐缺失
            </button>
            <button
              type="button"
              disabled={buildingPptx}
              onClick={() => handleBatchBuildPptx(false)}
              className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${buildingPptx ? 'animate-spin' : ''}`} />
              {buildingPptx ? '批量预生成中...' : '批量预生成全部 68 节 PPTX'}
            </button>
          </div>
        </div>

        {pptxResult && (
          <div className="rounded-lg border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50/50 dark:bg-emerald-950/20 px-4 py-3 text-xs space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-emerald-700 dark:text-emerald-300 tabular-nums">
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4" />
                生成完成：新生成 {pptxResult.built_count} 节 · 跳过 {pptxResult.skipped_count} 节 · 共{' '}
                {pptxResult.total_lessons} 节
              </span>
              {pptxResult.results.length > 0 && (
                <span className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400">
                  合计{' '}
                  {pptxResult.results
                    .reduce((acc, r) => acc + r.slide_count, 0)
                    .toLocaleString()}{' '}
                  页幻灯片
                </span>
              )}
            </div>
          </div>
        )}
      </section>

      {/* Security Audit Logs Table */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            安全审计日志
          </h2>

          <form onSubmit={handleFilterSubmit} className="flex flex-wrap items-center gap-2 text-xs">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                value={actorInput}
                onChange={(e) => setActorInput(e.target.value)}
                placeholder="操作人账号 (actor)"
                className="h-8 w-44 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono focus:outline-none focus:border-blue-500"
              />
            </div>
            <input
              list="console-audit-actions"
              value={actionInput}
              onChange={(e) => setActionInput(e.target.value)}
              placeholder="动作筛选 (action)"
              className="h-8 w-44 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono focus:outline-none focus:border-blue-500"
            />
            <datalist id="console-audit-actions">
              {AUDIT_ACTION_SUGGESTIONS.map((act) => (
                <option key={act} value={act} />
              ))}
            </datalist>
            <button
              type="submit"
              className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold"
            >
              筛选
            </button>
            {(actorQuery || actionQuery) && (
              <button
                type="button"
                onClick={handleResetFilters}
                className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
              >
                重置
              </button>
            )}
          </form>
        </div>

        {logsLoading && !logsData ? (
          <PageLoader compact />
        ) : logs.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400">暂无匹配的审计日志</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-500 dark:text-slate-400 bg-slate-50/60 dark:bg-slate-950/40">
                  <th className="py-3 px-4 font-medium">时间</th>
                  <th className="py-3 px-3 font-medium">操作人</th>
                  <th className="py-3 px-3 font-medium">动作</th>
                  <th className="py-3 px-3 font-medium">目标对象</th>
                  <th className="py-3 px-4 font-medium">JSON 详情</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {logs.map((log) => {
                  const detailStr = formatJsonCompact(log.detail);
                  return (
                    <tr
                      key={log.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-3 px-4 font-mono text-[11px] text-slate-500 dark:text-slate-400 whitespace-nowrap tabular-nums">
                        {formatDateTime(log.created_at)}
                      </td>
                      <td className="py-3 px-3 font-mono font-semibold text-slate-800 dark:text-slate-100 whitespace-nowrap">
                        {log.actor_username}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <span className="px-2 py-0.5 rounded-md bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-mono text-[11px] font-medium">
                          {log.action}
                        </span>
                      </td>
                      <td className="py-3 px-3 font-mono text-[11px] text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        <span>{log.target_type}</span>
                        {log.target_id && (
                          <span
                            title={log.target_id}
                            className="ml-1 text-slate-400"
                          >
                            #{log.target_id.length > 12 ? log.target_id.slice(0, 12) : log.target_id}
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-4 max-w-[420px]">
                        <code
                          title={detailStr}
                          className="block truncate rounded bg-slate-50 dark:bg-slate-950 border border-slate-200/70 dark:border-slate-800 px-2 py-1 font-mono text-[11px] text-slate-600 dark:text-slate-300"
                        >
                          {detailStr}
                        </code>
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
            共 {totalLogs} 条 · 第 {page} / {totalPages} 页
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={page <= 1 || logsLoading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              上一页
            </button>
            <button
              type="button"
              disabled={page >= totalPages || logsLoading}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              下一页
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </section>
    </div>
  );
};

export default ConsoleOpsPage;
