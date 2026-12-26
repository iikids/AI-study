import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Building2,
  CalendarPlus,
  CheckCircle2,
  Cpu,
  Database,
  GraduationCap,
  HardDrive,
  Library,
  RefreshCw,
  Server,
  ShieldAlert,
  Users,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { ConsoleAuditLogItem, ConsoleOverviewResponse, ConsoleUserItem } from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';

const PURPOSE_LABELS: Record<string, string> = {
  authoring: '出题与课件',
  author: '出题与课件',
  tutor: '学生伴学',
  judge: '自动评阅',
  general: '通用兜底',
};

function isHealthOk(status: string | undefined): boolean {
  if (!status) return false;
  const normalized = status.toLowerCase();
  return normalized === 'ok' || normalized === 'healthy' || normalized === 'up';
}

function formatShortTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace('T', ' ');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${mm}-${dd} ${hh}:${mi}`;
}

function formatAuditDetail(detail: ConsoleAuditLogItem['detail']): string {
  if (!detail) return '—';
  if (typeof detail === 'string') return detail;
  const entries = Object.entries(detail);
  if (entries.length === 0) return '—';
  return entries
    .slice(0, 4)
    .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
    .join(' · ');
}

export const ConsoleOverviewPage: React.FC = () => {
  const [data, setData] = useState<ConsoleOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [renewingId, setRenewingId] = useState<string | null>(null);

  const loadOverview = useCallback(async (isRefresh = false) => {
    if (isRefresh) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const res = await api.getConsoleOverview();
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载总控大盘失败');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadOverview(false);
  }, [loadOverview]);

  const handleQuickRenew = async (student: ConsoleUserItem) => {
    setRenewingId(student.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.renewConsoleUser(student.id, { season_years: 1 });
      const newDate = updated.expires_at ? updated.expires_at.slice(0, 10) : '';
      setNotice(`已为 ${student.display_name}（${student.username}）续期 +1 赛年${newDate ? `，新到期日 ${newDate}` : ''}`);
      await loadOverview(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '续期失败');
    } finally {
      setRenewingId(null);
    }
  };

  if (loading && !data) {
    return (
      <div className="max-w-[1360px] w-full mx-auto px-6 py-6">
        <PageLoader />
      </div>
    );
  }

  const counts = data?.counts;
  const health = data?.system_health;
  const aiUsage = data?.ai_usage;
  const expiringStudents = data?.expiring_students || [];
  const recentLogs = data?.recent_audit_logs || [];
  const totalPurposeTokens =
    aiUsage?.by_purpose.reduce((acc, item) => acc + item.tokens, 0) || 0;

  const diskPct = Math.min(100, Math.max(0, health?.disk_used_pct ?? 0));
  const diskBarColor =
    diskPct >= 90 ? 'bg-red-500' : diskPct >= 75 ? 'bg-amber-500' : 'bg-blue-600';

  return (
    <div className="max-w-[1360px] w-full mx-auto px-6 py-6 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
            总控大盘
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/console/users"
            className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 transition-colors"
          >
            <Users className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
            账号管理
          </Link>
          <button
            type="button"
            disabled={refreshing}
            onClick={() => loadOverview(true)}
            className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 disabled:opacity-50 transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
            刷新
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/30 px-4 py-3 text-xs text-red-700 dark:text-red-300 flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            {error}
          </span>
          <button
            type="button"
            onClick={() => setError(null)}
            className="font-semibold hover:underline"
          >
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
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="font-semibold hover:underline"
          >
            关闭
          </button>
        </div>
      )}

      {/* Top KPI Stat Grid */}
      {counts && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
          <Link
            to="/console/campuses"
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card hover:border-blue-300 dark:hover:border-blue-800 transition-colors"
          >
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>校区数</span>
              <Building2 className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {counts.campuses}
            </div>
            <div className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
              {counts.classes} 班级 · {counts.active_bootcamps} 集训营
            </div>
          </Link>

          <Link
            to="/console/users"
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card hover:border-blue-300 dark:hover:border-blue-800 transition-colors"
          >
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>老师数</span>
              <GraduationCap className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {counts.teachers}
            </div>
            <div className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
              教练与教研作者
            </div>
          </Link>

          <Link
            to="/console/users"
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card hover:border-blue-300 dark:hover:border-blue-800 transition-colors"
          >
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>活跃学生数</span>
              <Users className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {counts.active_students}
            </div>
            <div className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
              总计 {counts.students} 名学生
            </div>
          </Link>

          <Link
            to="/console/users"
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card hover:border-amber-300 dark:hover:border-amber-800 transition-colors"
          >
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>30天临期 / 已到期</span>
              <ShieldAlert
                className={`w-4 h-4 ${
                  counts.expired_students > 0
                    ? 'text-red-500'
                    : counts.expiring_30d > 0
                    ? 'text-amber-500'
                    : 'text-slate-400'
                }`}
              />
            </div>
            <div className="mt-2 flex items-baseline gap-1.5 tabular-nums">
              <span
                className={`text-2xl font-bold ${
                  counts.expiring_30d > 0
                    ? 'text-amber-600 dark:text-amber-400'
                    : 'text-slate-900 dark:text-white'
                }`}
              >
                {counts.expiring_30d}
              </span>
              <span className="text-slate-300 dark:text-slate-700 font-semibold">/</span>
              <span
                className={`text-xl font-bold ${
                  counts.expired_students > 0
                    ? 'text-red-600 dark:text-red-400'
                    : 'text-slate-500 dark:text-slate-400'
                }`}
              >
                {counts.expired_students}
              </span>
            </div>
            <div className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
              赛年 12.31 有效期预警
            </div>
          </Link>

          <Link
            to="/console/copyright"
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card hover:border-blue-300 dark:hover:border-blue-800 transition-colors"
          >
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>题库洁净数</span>
              <Library className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {counts.active_clean_problems.toLocaleString()}
            </div>
            <div className="mt-1.5 flex items-center gap-2 text-[11px] tabular-nums">
              <span className="text-amber-600 dark:text-amber-400 font-medium">
                待审 {counts.quarantined_problems}
              </span>
              <span className="text-slate-300 dark:text-slate-700">·</span>
              <span className="text-slate-500 dark:text-slate-400">
                模考保留 {counts.exam_reserved_problems}
              </span>
            </div>
          </Link>

          <Link
            to="/console/ops"
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card hover:border-blue-300 dark:hover:border-blue-800 transition-colors"
          >
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>24h 判题量</span>
              <Activity className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {counts.submissions_24h.toLocaleString()}
            </div>
            <div className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
              累计 {counts.total_submissions.toLocaleString()} 次提交
            </div>
          </Link>
        </div>
      )}

      {/* 30-Day Expiring Accounts Table */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              30天临期账号预警
            </h2>
            <span
              className={`px-2 py-0.5 rounded-full text-[11px] font-semibold tabular-nums ${
                expiringStudents.length > 0
                  ? 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200/80 dark:border-amber-800/60'
                  : 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300'
              }`}
            >
              {expiringStudents.length}
            </span>
          </div>
          <Link
            to="/console/users"
            className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline inline-flex items-center gap-1"
          >
            前往账号中心
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>

        {expiringStudents.length === 0 ? (
          <div className="px-5 py-8 text-center text-xs text-slate-500 dark:text-slate-400 flex items-center justify-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-500" />
            当前无 30 天内临期或已到期的学生账号
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-500 dark:text-slate-400 bg-slate-50/60 dark:bg-slate-950/40">
                  <th className="py-2.5 px-5 font-medium">账号</th>
                  <th className="py-2.5 px-4 font-medium">姓名</th>
                  <th className="py-2.5 px-4 font-medium">校区</th>
                  <th className="py-2.5 px-4 font-medium">赛年到期日</th>
                  <th className="py-2.5 px-4 font-medium">剩余天数</th>
                  <th className="py-2.5 px-5 font-medium text-right">快捷续期</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {expiringStudents.map((u) => {
                  const days = u.days_until_expiry;
                  const expired = u.is_expired || (days !== null && days <= 0);
                  return (
                    <tr
                      key={u.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-3 px-5 font-mono text-slate-700 dark:text-slate-300">
                        {u.username}
                      </td>
                      <td className="py-3 px-4 font-semibold text-slate-900 dark:text-white">
                        {u.display_name}
                      </td>
                      <td className="py-3 px-4 text-slate-600 dark:text-slate-300">
                        {u.campus_name || '未分配'}
                      </td>
                      <td className="py-3 px-4 font-mono tabular-nums text-slate-700 dark:text-slate-300">
                        {u.expires_at ? u.expires_at.slice(0, 10) : '—'}
                      </td>
                      <td className="py-3 px-4">
                        <span
                          className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold tabular-nums ${
                            expired
                              ? 'bg-red-50 dark:bg-red-950/50 text-red-700 dark:text-red-300 border border-red-200/80 dark:border-red-900/60'
                              : 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200/80 dark:border-amber-900/60'
                          }`}
                        >
                          {expired
                            ? days !== null && days < 0
                              ? `已到期 ${Math.abs(days)} 天`
                              : '已到期'
                            : days !== null
                            ? `剩 ${days} 天`
                            : '临期'}
                        </span>
                      </td>
                      <td className="py-3 px-5 text-right">
                        <button
                          type="button"
                          disabled={renewingId === u.id}
                          onClick={() => handleQuickRenew(u)}
                          className="h-7 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1 transition-colors"
                        >
                          <CalendarPlus className="w-3.5 h-3.5" />
                          {renewingId === u.id ? '续期中...' : '+1赛年续期'}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Lower Two-Column Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left: System Health & AI Usage */}
        <div className="lg:col-span-5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-5">
          {/* System Health */}
          <div className="space-y-3.5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                系统健康状态
              </h2>
              <Link
                to="/console/ops"
                className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline"
              >
                运维详情
              </Link>
            </div>

            <div className="grid grid-cols-3 gap-2.5 text-xs">
              {[
                { label: 'PostgreSQL', value: health?.db, icon: Database },
                { label: 'Redis', value: health?.redis, icon: Server },
                { label: 'Hydro Judge', value: health?.judge, icon: Cpu },
              ].map((svc) => {
                const ok = isHealthOk(svc.value);
                return (
                  <div
                    key={svc.label}
                    className="rounded-lg border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3 space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <svc.icon className="w-3.5 h-3.5 text-slate-400" />
                      <span
                        className={`w-2 h-2 rounded-full ${
                          ok ? 'bg-emerald-500' : 'bg-red-500'
                        }`}
                      />
                    </div>
                    <div className="font-semibold text-slate-800 dark:text-slate-100 truncate">
                      {svc.label}
                    </div>
                    <div
                      className={`text-[11px] font-mono ${
                        ok
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : 'text-red-600 dark:text-red-400'
                      }`}
                    >
                      {svc.value || 'unknown'}
                    </div>
                  </div>
                );
              })}
            </div>

            {health && (
              <div className="rounded-lg border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-medium text-slate-700 dark:text-slate-200">
                    <HardDrive className="w-3.5 h-3.5 text-slate-400" />
                    服务器磁盘
                  </span>
                  <span className="font-mono tabular-nums text-slate-600 dark:text-slate-300">
                    可用 {health.disk_free_gb.toFixed(1)} / {health.disk_total_gb.toFixed(1)} GB（
                    {diskPct.toFixed(1)}%）
                  </span>
                </div>
                <div className="h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all ${diskBarColor}`}
                    style={{ width: `${diskPct}%` }}
                  />
                </div>
              </div>
            )}
          </div>

          <hr className="border-slate-100 dark:border-slate-800" />

          {/* AI Usage */}
          <div className="space-y-3.5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                AI Token 用量
              </h2>
              <Link
                to="/console/ai"
                className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline"
              >
                网关配置
              </Link>
            </div>

            {aiUsage && (
              <>
                <div className="grid grid-cols-3 gap-2.5 text-xs">
                  <div className="rounded-lg border border-slate-200/80 dark:border-slate-800 p-2.5">
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">24h Tokens</div>
                    <div className="mt-1 text-base font-bold text-slate-900 dark:text-white tabular-nums">
                      {aiUsage.total_tokens_24h.toLocaleString()}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200/80 dark:border-slate-800 p-2.5">
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">24h 调用</div>
                    <div className="mt-1 text-base font-bold text-slate-900 dark:text-white tabular-nums">
                      {aiUsage.calls_24h.toLocaleString()}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200/80 dark:border-slate-800 p-2.5">
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">7日 Tokens</div>
                    <div className="mt-1 text-base font-bold text-slate-900 dark:text-white tabular-nums">
                      {aiUsage.total_tokens_7d.toLocaleString()}
                    </div>
                  </div>
                </div>

                {aiUsage.by_purpose.length === 0 ? (
                  <div className="text-xs text-slate-400 py-2">暂无近期 AI 调用记录</div>
                ) : (
                  <div className="space-y-2.5 text-xs">
                    {aiUsage.by_purpose.map((row) => {
                      const pct =
                        totalPurposeTokens > 0
                          ? Math.round((row.tokens / totalPurposeTokens) * 100)
                          : 0;
                      return (
                        <div key={row.purpose} className="space-y-1">
                          <div className="flex items-center justify-between">
                            <span className="font-medium text-slate-700 dark:text-slate-200">
                              {PURPOSE_LABELS[row.purpose] || row.purpose}
                              <span className="ml-1.5 font-mono text-[11px] text-slate-400">
                                {row.purpose}
                              </span>
                            </span>
                            <span className="tabular-nums text-slate-600 dark:text-slate-300">
                              {row.tokens.toLocaleString()} tokens · {row.calls} 次
                            </span>
                          </div>
                          <div className="h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                            <div
                              className="h-full rounded-full bg-blue-600 dark:bg-blue-500"
                              style={{ width: `${Math.max(pct, row.tokens > 0 ? 4 : 0)}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </div>
        </div>

        {/* Right: Recent Audit Logs */}
        <div className="lg:col-span-7 rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden flex flex-col">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              近期安全审计日志
            </h2>
            <Link
              to="/console/ops"
              className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline inline-flex items-center gap-1"
            >
              全部日志
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>

          {recentLogs.length === 0 ? (
            <div className="flex-1 flex items-center justify-center py-12 text-xs text-slate-400">
              暂无审计记录
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-500 dark:text-slate-400 bg-slate-50/60 dark:bg-slate-950/40">
                    <th className="py-2.5 px-4 font-medium">时间</th>
                    <th className="py-2.5 px-3 font-medium">操作人</th>
                    <th className="py-2.5 px-3 font-medium">动作</th>
                    <th className="py-2.5 px-4 font-medium">详情</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {recentLogs.map((log) => (
                    <tr
                      key={log.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-2.5 px-4 font-mono text-[11px] text-slate-500 dark:text-slate-400 whitespace-nowrap tabular-nums">
                        {formatShortTime(log.created_at)}
                      </td>
                      <td className="py-2.5 px-3 font-mono font-medium text-slate-700 dark:text-slate-200 whitespace-nowrap">
                        {log.actor_username}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono text-[11px] text-slate-700 dark:text-slate-300">
                          {log.action}
                        </span>
                      </td>
                      <td className="py-2.5 px-4 text-slate-600 dark:text-slate-400 max-w-[280px] truncate">
                        {log.target_type}
                        {log.target_id ? `#${log.target_id.slice(0, 8)}` : ''} ·{' '}
                        {formatAuditDetail(log.detail)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default ConsoleOverviewPage;
