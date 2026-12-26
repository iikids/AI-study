import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  ClipboardList,
  Copy,
  FileText,
  Flame,
  Plus,
  ShieldAlert,
  Unlock,
  Users,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  BootcampDetailResponse,
  BootcampNightlyReport,
  BootcampSummary,
  BootcampTier,
  CoachAssignmentItem,
  CoachClassItem,
  CoachHeatmapResponse,
  CoachStudentDetail,
  CompetitionType,
  ProblemListItem,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { VerdictBadge } from '@/components/ui/StatusBadge';

function heatCellClass(score: number): string {
  if (score <= 0) return 'bg-slate-100 text-slate-400 dark:bg-slate-800/70 dark:text-slate-500';
  if (score < 60) return 'bg-red-100 text-red-700 dark:bg-red-950/70 dark:text-red-300';
  if (score < 80) return 'bg-amber-100 text-amber-700 dark:bg-amber-950/70 dark:text-amber-300';
  return 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300';
}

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

export const CoachDashboardPage: React.FC = () => {
  const tracks = useWorkspaceStore((s) => s.tracks);

  const [coachTab, setCoachTab] = useState<'class' | 'bootcamp' | 'assignments'>('class');
  const [classes, setClasses] = useState<CoachClassItem[]>([]);
  const [selectedClassId, setSelectedClassId] = useState<string>('');
  const [selectedTrack, setSelectedTrack] = useState<string>('');
  const [heatmap, setHeatmap] = useState<CoachHeatmapResponse | null>(null);
  const [assignments, setAssignments] = useState<CoachAssignmentItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [studentId, setStudentId] = useState<string | null>(null);
  const [studentDetail, setStudentDetail] = useState<CoachStudentDetail | null>(null);
  const [studentLoading, setStudentLoading] = useState(false);
  const [unlockMsg, setUnlockMsg] = useState<string | null>(null);

  // Review state inside student drawer
  const [reviewSubId, setReviewSubId] = useState<string | null>(null);
  const [reviewScore, setReviewScore] = useState('');
  const [reviewComment, setReviewComment] = useState('');
  const [reviewSaving, setReviewSaving] = useState(false);

  // Modal: Assignment / Exam creation
  const [modalMode, setModalMode] = useState<'assignment' | 'exam' | null>(null);
  const [availableProblems, setAvailableProblems] = useState<ProblemListItem[]>([]);
  const [formTitle, setFormTitle] = useState('');
  const [formDesc, setFormDesc] = useState('');
  const [formDuration, setFormDuration] = useState(60);
  const [formStrict, setFormStrict] = useState(true);
  const [formProblemIds, setFormProblemIds] = useState<string[]>([]);
  const [formSaving, setFormSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Bootcamp Management Tab State
  const [bootcamps, setBootcamps] = useState<BootcampSummary[]>([]);
  const [selectedCampId, setSelectedCampId] = useState('');
  const [campDetail, setCampDetail] = useState<BootcampDetailResponse | null>(null);
  const [campName, setCampName] = useState('');
  const [campDays, setCampDays] = useState(15);
  const [campHours, setCampHours] = useState(6);
  const [campAward, setCampAward] = useState('csp_j_1');
  const [campProvince, setCampProvince] = useState<'strong' | 'normal' | 'light'>('normal');
  const [campCreating, setCampCreating] = useState(false);
  const [nightlyReport, setNightlyReport] = useState<BootcampNightlyReport | null>(null);
  const [copiedReport, setCopiedReport] = useState(false);
  const [campError, setCampError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    Promise.all([api.getCoachClasses(), api.getCoachAssignments()])
      .then(([cls, assigns]) => {
        if (!active) return;
        setClasses(cls || []);
        setAssignments(assigns || []);
        if (cls && cls.length > 0) {
          setSelectedClassId(cls[0].id);
          setSelectedTrack(cls[0].track_code);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedClassId) return;
    let active = true;
    api
      .getClassHeatmap(selectedClassId, selectedTrack || undefined)
      .then((res) => {
        if (active) setHeatmap(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [selectedClassId, selectedTrack]);

  useEffect(() => {
    if (!studentId) {
      setStudentDetail(null);
      setUnlockMsg(null);
      return;
    }
    let active = true;
    setStudentLoading(true);
    api
      .getCoachStudent(studentId)
      .then((res) => {
        if (active) setStudentDetail(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setStudentLoading(false);
      });
    return () => {
      active = false;
    };
  }, [studentId]);

  const loadBootcamps = useCallback(async () => {
    try {
      const list = await api.getBootcamps();
      setBootcamps(list || []);
      if (list && list.length > 0) {
        setSelectedCampId((prev) => prev || list[0].id);
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    if (coachTab === 'bootcamp') {
      loadBootcamps();
    }
  }, [coachTab, loadBootcamps]);

  useEffect(() => {
    if (coachTab !== 'bootcamp' || !selectedCampId) return;
    api
      .getBootcampDetail(selectedCampId)
      .then(setCampDetail)
      .catch(() => setCampDetail(null));
    setNightlyReport(null);
  }, [coachTab, selectedCampId]);

  const handleCreateBootcamp = async (e: React.FormEvent) => {
    e.preventDefault();
    setCampCreating(true);
    setCampError(null);
    try {
      const created = await api.createBootcamp({
        name: campName.trim() || `${campDays}天 ${campAward.toUpperCase()} 集训营`,
        class_id: selectedClassId || null,
        days: campDays,
        daily_hours: campHours,
        target_award: campAward,
        province_tier: campProvince,
      });
      setCampName('');
      await loadBootcamps();
      setSelectedCampId(created.id);
    } catch (err) {
      setCampError(err instanceof ApiError ? err.message : '开营失败');
    } finally {
      setCampCreating(false);
    }
  };

  const handleTierOverride = async (userId: string, tier: BootcampTier) => {
    if (!selectedCampId) return;
    setCampError(null);
    try {
      await api.overrideBootcampTier(selectedCampId, userId, tier, '教练手动调班');
      const refreshed = await api.getBootcampDetail(selectedCampId);
      setCampDetail(refreshed);
    } catch (err) {
      setCampError(err instanceof ApiError ? err.message : '调班失败');
    }
  };

  const handleLoadNightlyReport = async () => {
    if (!selectedCampId) return;
    setCampError(null);
    try {
      const report = await api.getBootcampNightlyReport(selectedCampId, 1);
      setNightlyReport(report);
    } catch (err) {
      setCampError(err instanceof ApiError ? err.message : '生成战报失败');
    }
  };

  const handleCoachUnlock = async (nodeId: string, nodeTitle: string) => {
    if (!studentId) return;
    setUnlockMsg(null);
    try {
      await api.coachUnlockNode(studentId, nodeId, '教练一键放行');
      setUnlockMsg(`已放行「${nodeTitle}」`);
    } catch (err) {
      setUnlockMsg(err instanceof ApiError ? err.message : '放行失败');
    }
  };

  const openModal = async (mode: 'assignment' | 'exam') => {
    setModalMode(mode);
    setFormTitle('');
    setFormDesc('');
    setFormDuration(60);
    setFormStrict(true);
    setFormProblemIds([]);
    setFormError(null);
    try {
      const res = await api.getProblems({
        track_code: selectedTrack || undefined,
        page_size: 60,
      });
      setAvailableProblems(res.items || []);
    } catch {
      setAvailableProblems([]);
    }
  };

  const toggleProblemId = (id: string) => {
    setFormProblemIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleModalSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formTitle.trim()) return;
    setFormSaving(true);
    setFormError(null);
    try {
      if (modalMode === 'assignment') {
        const created = await api.createCoachAssignment({
          class_id: selectedClassId,
          title: formTitle.trim(),
          description: formDesc.trim(),
          track_code: selectedTrack || 'oi_csp_j',
          problem_ids: formProblemIds,
        });
        setAssignments((prev) => [created, ...prev]);
      } else if (modalMode === 'exam') {
        if (formProblemIds.length === 0) {
          setFormError('请至少选择 1 道题目');
          setFormSaving(false);
          return;
        }
        const trackObj = tracks.find((t) => t.code === selectedTrack);
        const comp: CompetitionType = trackObj?.competition || 'oi';
        await api.createCoachExam({
          title: formTitle.trim(),
          competition: comp,
          track_code: selectedTrack || 'oi_csp_j',
          duration_minutes: formDuration,
          problem_ids: formProblemIds,
          strict_fullscreen: formStrict,
        });
      }
      setModalMode(null);
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : '操作失败');
    } finally {
      setFormSaving(false);
    }
  };

  const handleReviewSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reviewSubId || !reviewComment.trim()) return;
    setReviewSaving(true);
    try {
      await api.reviewSubmission(reviewSubId, {
        override_score: reviewScore !== '' ? Number(reviewScore) : undefined,
        coach_comment: reviewComment.trim(),
      });
      setReviewSubId(null);
      setReviewScore('');
      setReviewComment('');
      if (studentId) {
        const refreshed = await api.getCoachStudent(studentId);
        setStudentDetail(refreshed);
      }
    } finally {
      setReviewSaving(false);
    }
  };

  if (loading) return <PageLoader />;

  return (
    <div className="max-w-[1440px] w-full mx-auto px-5 py-6 space-y-5">
      {/* Top Tabs + Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex p-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setCoachTab('class')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              coachTab === 'class'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Users className="w-3.5 h-3.5" />
            班级闭环督学
          </button>
          <button
            type="button"
            onClick={() => setCoachTab('bootcamp')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              coachTab === 'bootcamp'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Flame className="w-3.5 h-3.5 text-amber-500" />
            AI 智能集训营
          </button>
          <button
            type="button"
            onClick={() => setCoachTab('assignments')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              coachTab === 'assignments'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <ClipboardList className="w-3.5 h-3.5" />
            作业与模考
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => openModal('assignment')}
            className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
          >
            <ClipboardList className="w-3.5 h-3.5" />
            布置靶向作业
          </button>
          <button
            type="button"
            onClick={() => openModal('exam')}
            className="h-9 px-3.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Plus className="w-3.5 h-3.5" />
            发布模考
          </button>
        </div>
      </div>

      {/* TAB 1: Class Closed-Loop Heatmap & Supervision */}
      {coachTab === 'class' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2.5">
            <select
              aria-label="选择班级"
              value={selectedClassId}
              onChange={(e) => {
                const cls = classes.find((c) => c.id === e.target.value);
                setSelectedClassId(e.target.value);
                if (cls) setSelectedTrack(cls.track_code);
              }}
              className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold text-slate-800 dark:text-slate-100"
            >
              {classes.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.student_count}人)
                </option>
              ))}
            </select>

            <select
              aria-label="选择赛段"
              value={selectedTrack}
              onChange={(e) => setSelectedTrack(e.target.value)}
              className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              {tracks.map((t) => (
                <option key={t.code} value={t.code}>
                  {t.name}
                </option>
              ))}
            </select>
          </div>

          <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                班级知识点掌握矩阵
              </h2>
              <div className="flex items-center gap-3 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1">
                  <span className="w-2.5 h-2.5 rounded-sm bg-red-100 dark:bg-red-900" />
                  &lt;60
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="w-2.5 h-2.5 rounded-sm bg-amber-100 dark:bg-amber-900" />
                  60–79
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="w-2.5 h-2.5 rounded-sm bg-emerald-100 dark:bg-emerald-900" />
                  ≥80
                </span>
              </div>
            </div>

            {!heatmap || heatmap.students.length === 0 ? (
              <div className="py-14 text-center text-sm text-slate-400">暂无班级学生数据</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 text-slate-500">
                      <th className="py-2.5 pl-5 pr-3 sticky left-0 bg-slate-50 dark:bg-slate-900 z-10 min-w-[140px]">
                        学生
                      </th>
                      <th className="py-2.5 px-3 text-center w-20">均分</th>
                      <th className="py-2.5 px-3 text-center w-16">已解</th>
                      {heatmap.nodes.map((node) => (
                        <th
                          key={node.id}
                          className="py-2.5 px-2 text-center font-medium min-w-[96px]"
                          title={node.title}
                        >
                          <div className="truncate max-w-[100px] mx-auto">{node.title}</div>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {heatmap.students.map((stu) => (
                      <tr
                        key={stu.user_id}
                        onClick={() => setStudentId(stu.user_id)}
                        className="hover:bg-blue-50/40 dark:hover:bg-blue-950/20 cursor-pointer transition-colors"
                      >
                        <td className="py-2.5 pl-5 pr-3 sticky left-0 bg-white dark:bg-slate-900 font-medium text-slate-900 dark:text-slate-100">
                          <div className="flex items-center gap-2">
                            <span
                              className={`w-2 h-2 rounded-full shrink-0 ${
                                stu.risk_level === 'high'
                                  ? 'bg-red-500'
                                  : stu.risk_level === 'medium'
                                  ? 'bg-amber-500'
                                  : 'bg-emerald-500'
                              }`}
                            />
                            <span className="truncate">{stu.display_name}</span>
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-center font-semibold tabular-nums">
                          {Math.round(stu.avg_mastery)}%
                        </td>
                        <td className="py-2.5 px-3 text-center text-slate-500 tabular-nums">
                          {stu.solved_count}
                        </td>
                        {heatmap.nodes.map((node) => {
                          const val = Math.round(stu.scores?.[node.id] ?? 0);
                          return (
                            <td key={node.id} className="py-2 px-1.5 text-center">
                              <span
                                className={`inline-block w-12 py-1 rounded font-semibold tabular-nums ${heatCellClass(
                                  val
                                )}`}
                              >
                                {val}
                              </span>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}

      {/* TAB 2: AI Smart Bootcamp Management */}
      {coachTab === 'bootcamp' && (
        <div className="space-y-5 text-xs">
          {/* 3-Parameter Quick Camp Creator */}
          <form
            onSubmit={handleCreateBootcamp}
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-3"
          >
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                <Flame className="w-4 h-4 text-amber-500" />
                一键开营
              </span>
              {campError && <span className="text-red-600">{campError}</span>}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2.5">
              <input
                value={campName}
                onChange={(e) => setCampName(e.target.value)}
                placeholder="集训营名称（如 暑假 CSP-J 15 天营）"
                className="lg:col-span-2 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              />
              <div className="flex items-center gap-1.5">
                <input
                  type="number"
                  min={3}
                  max={60}
                  value={campDays}
                  onChange={(e) => setCampDays(Number(e.target.value))}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
                <span className="text-slate-400 shrink-0">天</span>
              </div>
              <div className="flex items-center gap-1.5">
                <input
                  type="number"
                  min={1}
                  max={14}
                  step={0.5}
                  value={campHours}
                  onChange={(e) => setCampHours(Number(e.target.value))}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
                <span className="text-slate-400 shrink-0">h/天</span>
              </div>
              <select
                value={campAward}
                onChange={(e) => setCampAward(e.target.value)}
                className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              >
                {AWARD_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
              <div className="flex gap-2">
                <select
                  value={campProvince}
                  onChange={(e) =>
                    setCampProvince(e.target.value as 'strong' | 'normal' | 'light')
                  }
                  className="w-24 h-9 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  <option value="strong">强省</option>
                  <option value="normal">常规省</option>
                  <option value="light">弱省</option>
                </select>
                <button
                  type="submit"
                  disabled={campCreating}
                  className="flex-1 h-9 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold"
                >
                  {campCreating ? '创建中' : '开营'}
                </button>
              </div>
            </div>
          </form>

          {/* Bootcamp Selector & Roster */}
          {bootcamps.length > 0 && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  {bootcamps.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setSelectedCampId(c.id)}
                      className={`px-3 py-1.5 rounded-lg border font-semibold ${
                        c.id === selectedCampId
                          ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                          : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600'
                      }`}
                    >
                      {c.name}
                    </button>
                  ))}
                </div>

                {selectedCampId && (
                  <button
                    type="button"
                    onClick={handleLoadNightlyReport}
                    className="h-8 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 font-semibold inline-flex items-center gap-1.5"
                  >
                    <FileText className="w-3.5 h-3.5 text-blue-600" />
                    生成每日战报
                  </button>
                )}
              </div>

              {campDetail && (
                <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
                  <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
                    <div className="font-semibold text-sm text-slate-900 dark:text-white">
                      {campDetail.name} · A/B/C 分班花名册
                    </div>
                    <div className="flex items-center gap-3 text-slate-500 font-mono tabular-nums">
                      <span>总工时 {campDetail.total_hours}h</span>
                      <span>目标 R{campDetail.benchmark.target_rating}</span>
                      <span>
                        绿灯 ≥
                        {Math.round(
                          campDetail.benchmark.target_green_rate <= 1
                            ? campDetail.benchmark.target_green_rate * 100
                            : campDetail.benchmark.target_green_rate
                        )}
                        %
                      </span>
                    </div>
                  </div>

                  {campDetail.members.length === 0 ? (
                    <div className="py-12 text-center text-slate-400">暂无参营学员</div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left border-collapse">
                        <thead>
                          <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-400">
                            <th className="py-2.5 pl-5 pr-3">学员</th>
                            <th className="py-2.5 px-3">层级分班</th>
                            <th className="py-2.5 px-3">可行性评估</th>
                            <th className="py-2.5 px-3">拿奖达成度</th>
                            <th className="py-2.5 px-3">阶段子目标</th>
                            <th className="py-2.5 pl-3 pr-5">升班建议</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                          {campDetail.members.map((m) => {
                            const f = m.feasibility ? FEASIBILITY_BADGE[m.feasibility] : null;
                            return (
                              <tr key={m.user_id}>
                                <td className="py-2.5 pl-5 pr-3 font-semibold text-slate-900 dark:text-white">
                                  {m.display_name}
                                </td>
                                <td className="py-2.5 px-3">
                                  <select
                                    value={m.tier || 'B'}
                                    onChange={(e) =>
                                      handleTierOverride(m.user_id, e.target.value as BootcampTier)
                                    }
                                    className="h-7 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-bold"
                                  >
                                    <option value="A">A 班</option>
                                    <option value="B">B 班</option>
                                    <option value="C">C 班</option>
                                  </select>
                                </td>
                                <td className="py-2.5 px-3">
                                  {f ? (
                                    <span className={`px-2 py-0.5 rounded font-semibold ${f.cls}`}>
                                      {f.label}
                                    </span>
                                  ) : (
                                    <span className="text-slate-400">待定级测</span>
                                  )}
                                </td>
                                <td className="py-2.5 px-3 font-bold tabular-nums">
                                  {Math.round(m.award_readiness)}%
                                </td>
                                <td className="py-2.5 px-3 text-slate-600 dark:text-slate-300 max-w-[240px] truncate">
                                  {m.sub_goal || '—'}
                                </td>
                                <td className="py-2.5 pl-3 pr-5 text-blue-600 dark:text-blue-400">
                                  {m.promotion_suggestion || '—'}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}

              {nightlyReport && (
                <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-sm text-slate-900 dark:text-white">
                      Day {nightlyReport.day_index} 每日战报 · 均达成度{' '}
                      {Math.round(nightlyReport.avg_readiness)}%
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard?.writeText(nightlyReport.share_text_md).then(() => {
                          setCopiedReport(true);
                          setTimeout(() => setCopiedReport(false), 1500);
                        });
                      }}
                      className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-1.5"
                    >
                      {copiedReport ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                      {copiedReport ? '已复制' : '复制家长群战报'}
                    </button>
                  </div>
                  <pre className="rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3.5 font-mono whitespace-pre-wrap text-slate-700 dark:text-slate-200 leading-relaxed">
                    {nightlyReport.share_text_md}
                  </pre>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: Assignments */}
      {coachTab === 'assignments' && (
        <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">已发布靶向作业</h2>
            <span className="text-xs text-slate-400 tabular-nums">{assignments.length} 项</span>
          </div>
          {assignments.length === 0 ? (
            <div className="py-12 text-center text-xs text-slate-400">暂无已发布作业</div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {assignments.map((a) => (
                <div
                  key={a.id}
                  className="px-5 py-3 flex items-center justify-between text-xs gap-4"
                >
                  <div>
                    <div className="font-semibold text-slate-800 dark:text-slate-100">
                      {a.title}
                    </div>
                    {a.description && <div className="text-slate-400 mt-0.5">{a.description}</div>}
                  </div>
                  <div className="flex items-center gap-3 text-slate-400 tabular-nums shrink-0">
                    <span>{a.problem_ids.length} 题</span>
                    <span>{new Date(a.created_at).toLocaleDateString('zh-CN')}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Student Detail Drilldown Drawer (with 1-click Unlock Node!) */}
      {studentId && (
        <div className="fixed inset-0 z-50 bg-slate-950/35 flex justify-end">
          <div className="w-full max-w-[540px] h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-elevated flex flex-col">
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <div>
                <div className="text-sm font-bold text-slate-900 dark:text-white">
                  {studentDetail?.student.display_name || '学生详情'}
                </div>
                {studentDetail && (
                  <div className="text-xs text-slate-400">
                    @{studentDetail.student.username} · 未订正错题{' '}
                    {studentDetail.mistakes_open_count}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => setStudentId(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
              {studentLoading || !studentDetail ? (
                <PageLoader compact />
              ) : (
                <>
                  {unlockMsg && (
                    <div className="px-3 py-2 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 font-medium">
                      {unlockMsg}
                    </div>
                  )}

                  {/* Node Mastery + 1-Click Coach Unlock */}
                  {heatmap && heatmap.nodes.length > 0 && (
                    <div>
                      <h3 className="font-semibold text-slate-500 mb-2 flex items-center gap-1.5">
                        <Unlock className="w-3.5 h-3.5" />
                        知识点掌握与一键放行 ({heatmap.nodes.length})
                      </h3>
                      <div className="max-h-64 overflow-y-auto pr-1 grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {heatmap.nodes.map((n) => {
                          const mRow = studentDetail.mastery.find((m) => m.node_id === n.id);
                          const score = Math.round(mRow?.mastery_score ?? 0);
                          return (
                            <div
                              key={n.id}
                              className="rounded-lg border border-slate-200 dark:border-slate-800 px-3 py-2 flex items-center justify-between gap-2"
                            >
                              <div className="min-w-0">
                                <div className="font-medium text-slate-800 dark:text-slate-100 truncate">
                                  {n.title}
                                </div>
                                <div className="text-[11px] text-slate-400 tabular-nums">
                                  掌握 {score}%
                                </div>
                              </div>
                              <button
                                type="button"
                                onClick={() => handleCoachUnlock(n.id, n.title)}
                                className="h-6 px-2 rounded border border-blue-200 dark:border-blue-800 text-blue-600 dark:text-blue-400 hover:bg-blue-50 text-[11px] font-medium shrink-0"
                              >
                                放行
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Exam Anti-Cheat Logs */}
                  <div>
                    <h3 className="font-semibold text-slate-500 mb-2 flex items-center gap-1.5">
                      <ShieldAlert className="w-3.5 h-3.5" />
                      模考与切屏审计
                    </h3>
                    {studentDetail.exam_attempts.length === 0 ? (
                      <div className="text-slate-400">暂无模考记录</div>
                    ) : (
                      <div className="space-y-2.5">
                        {studentDetail.exam_attempts.map((ex) => (
                          <div
                            key={ex.attempt_id}
                            className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2"
                          >
                            <div className="flex items-center justify-between">
                              <span className="font-semibold text-slate-800 dark:text-slate-100">
                                {ex.exam_title}
                              </span>
                              <span className="tabular-nums font-semibold">
                                {ex.score}/{ex.max_score}
                              </span>
                            </div>
                            <div className="flex items-center justify-between text-[11px] text-slate-400">
                              <span>{new Date(ex.started_at).toLocaleString('zh-CN')}</span>
                              <span
                                className={
                                  ex.focus_loss_count > 0
                                    ? 'text-red-600 font-semibold inline-flex items-center gap-1'
                                    : ''
                                }
                              >
                                {ex.focus_loss_count > 0 && (
                                  <AlertTriangle className="w-3 h-3" />
                                )}
                                切屏 {ex.focus_loss_count} 次
                              </span>
                            </div>
                            {ex.events && ex.events.length > 0 && (
                              <div className="pt-1.5 border-t border-slate-100 dark:border-slate-800 space-y-1">
                                {ex.events.map((ev, idx) => (
                                  <div
                                    key={idx}
                                    className="flex items-center justify-between text-[11px] text-red-600 dark:text-red-400"
                                  >
                                    <span>
                                      {ev.event_type} · {ev.detail}
                                    </span>
                                    <span className="tabular-nums text-slate-400">
                                      {new Date(ev.created_at).toLocaleTimeString('zh-CN')}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Recent Submissions + Coach Review */}
                  <div>
                    <h3 className="font-semibold text-slate-500 mb-2">最近提交与复核</h3>
                    {studentDetail.recent_submissions.length === 0 ? (
                      <div className="text-slate-400">暂无提交记录</div>
                    ) : (
                      <div className="space-y-2">
                        {studentDetail.recent_submissions.map((sub) => (
                          <div
                            key={sub.id}
                            className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium text-slate-800 dark:text-slate-100 truncate">
                                {sub.problem_title}
                              </span>
                              <div className="flex items-center gap-2 shrink-0">
                                <VerdictBadge verdict={sub.verdict} />
                                <span className="font-semibold tabular-nums">
                                  {sub.score}/{sub.max_score}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setReviewSubId(sub.id);
                                    setReviewScore(String(sub.score));
                                    setReviewComment(
                                      sub.coach_comment || sub.details?.coach_comment || ''
                                    );
                                  }}
                                  className="text-blue-600 hover:underline"
                                >
                                  批注
                                </button>
                              </div>
                            </div>
                            {reviewSubId === sub.id && (
                              <form
                                onSubmit={handleReviewSubmit}
                                className="pt-2 border-t border-slate-100 dark:border-slate-800 space-y-2"
                              >
                                <div className="flex items-center gap-2">
                                  <input
                                    type="number"
                                    min={0}
                                    max={100}
                                    value={reviewScore}
                                    onChange={(e) => setReviewScore(e.target.value)}
                                    placeholder="覆写分数"
                                    className="w-24 h-8 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                                  />
                                  <input
                                    type="text"
                                    required
                                    value={reviewComment}
                                    onChange={(e) => setReviewComment(e.target.value)}
                                    placeholder="教练评语"
                                    className="flex-1 h-8 px-2.5 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                                  />
                                  <button
                                    type="submit"
                                    disabled={reviewSaving}
                                    className="h-8 px-3 rounded bg-blue-600 text-white font-medium"
                                  >
                                    保存
                                  </button>
                                </div>
                              </form>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Assignment / Exam Creation Modal */}
      {modalMode && (
        <div className="fixed inset-0 z-50 bg-slate-950/40 flex items-center justify-center p-4">
          <form
            onSubmit={handleModalSubmit}
            className="w-full max-w-lg rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated overflow-hidden"
          >
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <span className="text-sm font-semibold text-slate-900 dark:text-white">
                {modalMode === 'assignment' ? '布置靶向作业' : '发布全真模考'}
              </span>
              <button
                type="button"
                onClick={() => setModalMode(null)}
                className="p-1 text-slate-400 hover:text-slate-700"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-3.5 text-xs">
              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                  标题
                </label>
                <input
                  type="text"
                  required
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder={modalMode === 'assignment' ? '如：二分专项补弱' : '如：CSP-J 模考 #2'}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
              </div>

              {modalMode === 'assignment' ? (
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    说明
                  </label>
                  <input
                    type="text"
                    value={formDesc}
                    onChange={(e) => setFormDesc(e.target.value)}
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  />
                </div>
              ) : (
                <div className="flex items-center gap-4">
                  <div className="flex-1">
                    <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                      时长（分钟）
                    </label>
                    <input
                      type="number"
                      min={5}
                      max={300}
                      value={formDuration}
                      onChange={(e) => setFormDuration(Number(e.target.value))}
                      className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                    />
                  </div>
                  <label className="flex items-center gap-2 pt-5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={formStrict}
                      onChange={(e) => setFormStrict(e.target.checked)}
                    />
                    <span>开启防切屏与 AI 锁</span>
                  </label>
                </div>
              )}

              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                  选择题目 ({formProblemIds.length})
                </label>
                <div className="max-h-48 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700 divide-y divide-slate-100 dark:divide-slate-800">
                  {availableProblems.map((p) => (
                    <label
                      key={p.id}
                      className="px-3 py-2 flex items-center gap-2.5 hover:bg-slate-50 dark:hover:bg-slate-800/50 cursor-pointer"
                    >
                      <input
                        type="checkbox"
                        checked={formProblemIds.includes(p.id)}
                        onChange={() => toggleProblemId(p.id)}
                      />
                      <span className="font-mono text-slate-400">{p.pid}</span>
                      <span className="flex-1 truncate text-slate-800 dark:text-slate-200">
                        {p.title}
                      </span>
                    </label>
                  ))}
                </div>
              </div>

              {formError && <div className="text-red-600">{formError}</div>}
            </div>

            <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setModalMode(null)}
                className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-xs"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={formSaving}
                className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold disabled:opacity-50"
              >
                {formSaving ? '发布中...' : '确认发布'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default CoachDashboardPage;
