import React, { useCallback, useEffect, useState } from 'react';
import {
  Check,
  Copy,
  FileText,
  Flame,
  UserPlus,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  BootcampDetailResponse,
  BootcampNightlyReport,
  BootcampSummary,
  BootcampTier,
  CoachClassItem,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';
import { StudentPoolPickerModal } from './StudentPoolPickerModal';

const AWARD_OPTIONS = [
  { value: 'gesp_1', label: 'GESP 1 级过级' },
  { value: 'gesp_2', label: 'GESP 2 级过级' },
  { value: 'gesp_3', label: 'GESP 3 级过级' },
  { value: 'gesp_4', label: 'GESP 4 级过级' },
  { value: 'gesp_5', label: 'GESP 5 级过级' },
  { value: 'gesp_6', label: 'GESP 6 级过级' },
  { value: 'gesp_7', label: 'GESP 7 级高分' },
  { value: 'gesp_8', label: 'GESP 8 级高分' },
  { value: 'csp_j_2', label: 'CSP-J 二等奖' },
  { value: 'csp_j_1', label: 'CSP-J 一等奖' },
  { value: 'csp_s_2', label: 'CSP-S 二等奖' },
  { value: 'csp_s_1', label: 'CSP-S 一等奖' },
  { value: 'noip_2', label: 'NOIP 二等奖' },
  { value: 'noip_1', label: 'NOIP 一等奖' },
  { value: 'provincial', label: '省选进队' },
];

const FEASIBILITY_BADGE: Record<string, { label: string; cls: string }> = {
  reachable: {
    label: '🟢 冲刺可达',
    cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
  borderline: {
    label: '🟡 临界冲刺',
    cls: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  },
  foundation: {
    label: '🟠 跨阶筑基',
    cls: 'bg-orange-50 text-orange-700 dark:bg-orange-950/60 dark:text-orange-300',
  },
};

export const TeacherBootcampsPage: React.FC = () => {
  const [classes, setClasses] = useState<CoachClassItem[]>([]);
  const [bootcamps, setBootcamps] = useState<BootcampSummary[]>([]);
  const [selectedCampId, setSelectedCampId] = useState('');
  const [campDetail, setCampDetail] = useState<BootcampDetailResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [pageNotice, setPageNotice] = useState<string | null>(null);

  // Quick camp creator form
  const [campName, setCampName] = useState('');
  const [campDays, setCampDays] = useState(15);
  const [campHours, setCampHours] = useState(6);
  const [campAward, setCampAward] = useState('csp_j_1');
  const [campProvince, setCampProvince] = useState<'strong' | 'normal' | 'light'>('normal');
  const [campClassId, setCampClassId] = useState('');
  const [campCreating, setCampCreating] = useState(false);

  // Enroll students modal
  const [pickerOpen, setPickerOpen] = useState(false);

  // Tier override loading state
  const [tierSavingUserId, setTierSavingUserId] = useState<string | null>(null);

  // Nightly report
  const [reportDay, setReportDay] = useState(1);
  const [reportLoading, setReportLoading] = useState(false);
  const [nightlyReport, setNightlyReport] = useState<BootcampNightlyReport | null>(null);
  const [copiedReport, setCopiedReport] = useState(false);

  const loadBootcamps = useCallback(async (preferredId?: string) => {
    setPageError(null);
    try {
      const list = await api.getBootcamps();
      setBootcamps(list || []);
      if (list && list.length > 0) {
        setSelectedCampId((prev) => {
          if (preferredId && list.some((c) => c.id === preferredId)) return preferredId;
          if (prev && list.some((c) => c.id === prev)) return prev;
          return list[0].id;
        });
      } else {
        setSelectedCampId('');
        setCampDetail(null);
      }
    } catch (err) {
      setPageError(err instanceof ApiError ? err.message : '加载集训营列表失败');
    }
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    Promise.all([
      loadBootcamps(),
      api
        .getCoachClasses()
        .then((cls) => {
          if (active) setClasses(cls || []);
        })
        .catch(() => {}),
    ]).finally(() => {
      if (active) setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [loadBootcamps]);

  const loadCampDetail = useCallback(async (campId: string) => {
    if (!campId) {
      setCampDetail(null);
      return;
    }
    setDetailLoading(true);
    setPageError(null);
    try {
      const res = await api.getBootcampDetail(campId);
      setCampDetail(res);
    } catch (err) {
      setCampDetail(null);
      setPageError(err instanceof ApiError ? err.message : '加载集训营花名册失败');
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!selectedCampId) return;
    setNightlyReport(null);
    setReportDay(1);
    loadCampDetail(selectedCampId);
  }, [selectedCampId, loadCampDetail]);

  const handleCreateBootcamp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (campCreating) return;
    setCampCreating(true);
    setPageError(null);
    setPageNotice(null);
    try {
      const awardLabel =
        AWARD_OPTIONS.find((o) => o.value === campAward)?.label || campAward.toUpperCase();
      const created = await api.createBootcamp({
        name: campName.trim() || `${campDays}天 ${awardLabel}集训营`,
        class_id: campClassId || null,
        days: campDays,
        daily_hours: campHours,
        target_award: campAward,
        province_tier: campProvince,
      });
      setCampName('');
      setPageNotice(`已创建集训营「${created.name}」`);
      await loadBootcamps(created.id);
      setSelectedCampId(created.id);
    } catch (err) {
      setPageError(err instanceof ApiError ? err.message : '开营失败');
    } finally {
      setCampCreating(false);
    }
  };

  const handleEnrollBatch = async (studentIds: string[]) => {
    if (!selectedCampId || studentIds.length === 0) return;
    const res = await api.enrollBootcampBatch(selectedCampId, studentIds);
    setPageNotice(`已批量入营 ${res.enrolled_count} 名学员`);
    await Promise.all([loadBootcamps(selectedCampId), loadCampDetail(selectedCampId)]);
  };

  const handleTierOverride = async (userId: string, tier: BootcampTier) => {
    if (!selectedCampId || tierSavingUserId) return;
    setTierSavingUserId(userId);
    setPageError(null);
    try {
      await api.overrideBootcampTier(selectedCampId, userId, tier, '教练手动调班');
      await loadCampDetail(selectedCampId);
    } catch (err) {
      setPageError(err instanceof ApiError ? err.message : '调整分班失败');
    } finally {
      setTierSavingUserId(null);
    }
  };

  const handleLoadNightlyReport = async () => {
    if (!selectedCampId || reportLoading) return;
    setReportLoading(true);
    setPageError(null);
    try {
      const report = await api.getBootcampNightlyReport(selectedCampId, reportDay);
      setNightlyReport(report);
    } catch (err) {
      setPageError(err instanceof ApiError ? err.message : '生成每日战报失败');
    } finally {
      setReportLoading(false);
    }
  };

  const handleCopyReport = async () => {
    if (!nightlyReport) return;
    try {
      await navigator.clipboard.writeText(nightlyReport.share_text_md);
      setCopiedReport(true);
      window.setTimeout(() => setCopiedReport(false), 1600);
    } catch {
      setPageError('复制失败，请手动选中战报内容复制');
    }
  };

  if (loading) return <PageLoader />;

  const greenRatePct = campDetail
    ? Math.round(
        campDetail.benchmark.target_green_rate <= 1
          ? campDetail.benchmark.target_green_rate * 100
          : campDetail.benchmark.target_green_rate
      )
    : 0;

  return (
    <div className="max-w-[1440px] w-full mx-auto px-6 py-6 space-y-5 text-xs">
      {/* Page Title */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Flame className="w-4 h-4 text-amber-500" />
          <h1 className="text-base font-bold text-slate-900 dark:text-white">AI 智能集训营</h1>
        </div>
        <span className="text-slate-400 tabular-nums">{bootcamps.length} 个营期</span>
      </div>

      {/* Transient Error / Notice */}
      {(pageError || pageNotice) && (
        <div
          className={`rounded-xl border px-4 py-2.5 flex items-center justify-between gap-2 ${
            pageError
              ? 'border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300'
              : 'border-emerald-200 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 font-medium'
          }`}
        >
          <span>{pageError || pageNotice}</span>
          <button
            type="button"
            onClick={() => {
              setPageError(null);
              setPageNotice(null);
            }}
            className="opacity-70 hover:opacity-100"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* 3-Parameter Quick Camp Creator */}
      <form
        onSubmit={handleCreateBootcamp}
        className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-3"
      >
        <div className="flex items-center justify-between">
          <span className="text-sm font-bold text-slate-900 dark:text-white">一键开营</span>
          <span className="font-mono text-[11px] text-slate-400 tabular-nums">
            预计总工时 {campDays * campHours}h
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-2.5">
          <input
            type="text"
            value={campName}
            onChange={(e) => setCampName(e.target.value)}
            placeholder="集训营名称（留空自动命名）"
            className="lg:col-span-3 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
          />

          <div className="lg:col-span-1 flex items-center gap-1">
            <input
              type="number"
              min={3}
              max={60}
              value={campDays}
              onChange={(e) => setCampDays(Math.max(1, Number(e.target.value)))}
              aria-label="天数"
              className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-slate-900 dark:text-white"
            />
            <span className="text-slate-400 shrink-0">天</span>
          </div>

          <div className="lg:col-span-2 flex items-center gap-1">
            <input
              type="number"
              min={1}
              max={14}
              step={0.5}
              value={campHours}
              onChange={(e) => setCampHours(Math.max(1, Number(e.target.value)))}
              aria-label="每日小时"
              className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-slate-900 dark:text-white"
            />
            <span className="text-slate-400 shrink-0">h/天</span>
          </div>

          <select
            aria-label="目标奖项"
            value={campAward}
            onChange={(e) => setCampAward(e.target.value)}
            className="lg:col-span-2 h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100"
          >
            {AWARD_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>

          <select
            aria-label="省份梯队"
            value={campProvince}
            onChange={(e) =>
              setCampProvince(e.target.value as 'strong' | 'normal' | 'light')
            }
            className="lg:col-span-1 h-9 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100"
          >
            <option value="strong">强省</option>
            <option value="normal">常规省</option>
            <option value="light">弱省</option>
          </select>

          <select
            aria-label="关联班级（可选）"
            value={campClassId}
            onChange={(e) => setCampClassId(e.target.value)}
            className="lg:col-span-2 h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-200"
          >
            <option value="">不预设班级（自由选人）</option>
            {classes.map((c) => (
              <option key={c.id} value={c.id}>
                关联：{c.name} ({c.student_count}人)
              </option>
            ))}
          </select>

          <button
            type="submit"
            disabled={campCreating}
            className="lg:col-span-1 h-9 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold transition-colors"
          >
            {campCreating ? '创建中' : '开营'}
          </button>
        </div>
      </form>

      {/* Bootcamp Selector Pills + Prominent Enroll & Report Actions */}
      {bootcamps.length === 0 ? (
        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 py-16 text-center text-slate-400 shadow-card">
          暂无集训营，请在上方一键开营
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {bootcamps.map((c) => {
                const active = c.id === selectedCampId;
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setSelectedCampId(c.id)}
                    className={`px-3.5 py-2 rounded-lg border font-semibold transition-colors inline-flex items-center gap-1.5 ${
                      active
                        ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                        : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 hover:border-slate-300'
                    }`}
                  >
                    <span>{c.name}</span>
                    {c.member_count !== undefined && (
                      <span className="text-[11px] font-mono opacity-75 tabular-nums">
                        {c.member_count}人
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {selectedCampId && (
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => setPickerOpen(true)}
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-1.5 shadow-sm transition-colors"
                >
                  <UserPlus className="w-3.5 h-3.5" />
                  挑选学生入营
                </button>

                <div className="inline-flex items-center rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 overflow-hidden">
                  <select
                    aria-label="战报天数"
                    value={reportDay}
                    onChange={(e) => setReportDay(Number(e.target.value))}
                    className="h-9 px-2 bg-transparent text-slate-600 dark:text-slate-300 border-r border-slate-200 dark:border-slate-700 font-mono focus:outline-none"
                  >
                    {Array.from(
                      { length: Math.max(1, campDetail?.days || 15) },
                      (_, i) => i + 1
                    ).map((d) => (
                      <option key={d} value={d}>
                        Day {d}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={reportLoading}
                    onClick={handleLoadNightlyReport}
                    className="h-9 px-3.5 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
                  >
                    <FileText className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                    {reportLoading ? '生成中...' : '生成每日战报'}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* A/B/C Tiering Roster */}
          <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            {detailLoading ? (
              <PageLoader compact />
            ) : !campDetail ? (
              <div className="py-14 text-center text-slate-400">未加载到集训营数据</div>
            ) : (
              <>
                <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
                  <div className="font-bold text-sm text-slate-900 dark:text-white">
                    {campDetail.name} · A/B/C 分班花名册
                  </div>
                  <div className="flex flex-wrap items-center gap-3 text-slate-500 font-mono tabular-nums">
                    <span>{campDetail.members.length} 名学员</span>
                    <span>总工时 {campDetail.total_hours}h</span>
                    <span>目标 R{campDetail.benchmark.target_rating}</span>
                    <span>绿灯 ≥{greenRatePct}%</span>
                  </div>
                </div>

                {campDetail.members.length === 0 ? (
                  <div className="py-14 text-center space-y-3">
                    <div className="text-slate-400">暂无参营学员</div>
                    <button
                      type="button"
                      onClick={() => setPickerOpen(true)}
                      className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-1.5"
                    >
                      <UserPlus className="w-3.5 h-3.5" />
                      挑选学生入营
                    </button>
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/30 text-slate-400">
                          <th className="py-2.5 pl-5 pr-3">学员</th>
                          <th className="py-2.5 px-3 w-28">层级分班</th>
                          <th className="py-2.5 px-3 w-32">可行性评估</th>
                          <th className="py-2.5 px-3 w-32">拿奖达成度</th>
                          <th className="py-2.5 px-3">阶段子目标</th>
                          <th className="py-2.5 pl-3 pr-5">升班建议</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {campDetail.members.map((m) => {
                          const f = m.feasibility ? FEASIBILITY_BADGE[m.feasibility] : null;
                          const readiness = Math.max(0, Math.min(100, Math.round(m.award_readiness)));
                          return (
                            <tr
                              key={m.user_id}
                              className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                            >
                              <td className="py-3 pl-5 pr-3">
                                <div className="font-semibold text-slate-900 dark:text-white">
                                  {m.display_name}
                                </div>
                                <div className="text-[11px] font-mono text-slate-400">
                                  @{m.username}
                                </div>
                              </td>
                              <td className="py-3 px-3">
                                <select
                                  aria-label={`${m.display_name} 分班`}
                                  disabled={tierSavingUserId === m.user_id}
                                  value={m.tier || 'B'}
                                  onChange={(e) =>
                                    handleTierOverride(m.user_id, e.target.value as BootcampTier)
                                  }
                                  className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-bold text-slate-800 dark:text-slate-100 disabled:opacity-50"
                                >
                                  <option value="A">A 班</option>
                                  <option value="B">B 班</option>
                                  <option value="C">C 班</option>
                                </select>
                              </td>
                              <td className="py-3 px-3">
                                {f ? (
                                  <span className={`px-2 py-0.5 rounded font-semibold ${f.cls}`}>
                                    {f.label}
                                  </span>
                                ) : (
                                  <span className="text-slate-400">待定级测</span>
                                )}
                              </td>
                              <td className="py-3 px-3">
                                <div className="flex items-center gap-2">
                                  <div className="flex-1 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden min-w-[48px]">
                                    <div
                                      className={`h-full rounded-full ${
                                        readiness >= 80
                                          ? 'bg-emerald-500'
                                          : readiness >= 50
                                          ? 'bg-blue-600'
                                          : 'bg-amber-500'
                                      }`}
                                      style={{ width: `${readiness}%` }}
                                    />
                                  </div>
                                  <span className="font-bold tabular-nums text-slate-800 dark:text-slate-100 w-9 text-right">
                                    {readiness}%
                                  </span>
                                </div>
                              </td>
                              <td className="py-3 px-3 text-slate-600 dark:text-slate-300 max-w-[260px] truncate">
                                {m.sub_goal || '—'}
                              </td>
                              <td className="py-3 pl-3 pr-5 text-blue-600 dark:text-blue-400 font-medium">
                                {m.promotion_suggestion || '—'}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </section>

          {/* Nightly Parent-Group Report Card */}
          {nightlyReport && (
            <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-3.5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="font-bold text-sm text-slate-900 dark:text-white">
                    Day {nightlyReport.day_index} 每日战报
                  </span>
                  <span className="text-slate-500 tabular-nums">
                    活跃 {nightlyReport.active_students} 人 · 均达成度{' '}
                    <strong className="text-slate-900 dark:text-white">
                      {Math.round(nightlyReport.avg_readiness)}%
                    </strong>
                  </span>
                  {nightlyReport.tier_distribution && (
                    <div className="flex items-center gap-1.5 font-mono text-[11px]">
                      {Object.entries(nightlyReport.tier_distribution).map(([tier, cnt]) => (
                        <span
                          key={tier}
                          className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
                        >
                          {tier}班 {cnt}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  onClick={handleCopyReport}
                  className="h-8 px-3.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-1.5 transition-colors"
                >
                  {copiedReport ? (
                    <Check className="w-3.5 h-3.5" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                  {copiedReport ? '已复制' : '复制家长群战报'}
                </button>
              </div>

              {nightlyReport.promotion_suggestions &&
                nightlyReport.promotion_suggestions.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {nightlyReport.promotion_suggestions.map((ps) => (
                      <span
                        key={ps.student_id}
                        className="px-2.5 py-1 rounded-lg bg-emerald-50 dark:bg-emerald-950/50 border border-emerald-200/80 dark:border-emerald-900 text-emerald-700 dark:text-emerald-300 font-medium"
                      >
                        {ps.display_name}：{ps.current_tier} → {ps.suggested_tier}（{ps.reason}）
                      </span>
                    ))}
                  </div>
                )}

              <pre className="rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200/80 dark:border-slate-800 p-4 font-mono whitespace-pre-wrap text-slate-700 dark:text-slate-200 leading-relaxed">
                {nightlyReport.share_text_md}
              </pre>
            </section>
          )}
        </div>
      )}

      {/* Student Pool Picker Modal for Bootcamp */}
      <StudentPoolPickerModal
        open={pickerOpen}
        title={campDetail ? `挑选学生加入「${campDetail.name}」` : '挑选学生入营'}
        excludeBootcampId={selectedCampId || undefined}
        onClose={() => setPickerOpen(false)}
        onConfirm={handleEnrollBatch}
      />
    </div>
  );
};

export default TeacherBootcampsPage;
