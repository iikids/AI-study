import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ClipboardList,
  Plus,
  ShieldAlert,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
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

export const CoachDashboardPage: React.FC = () => {
  const tracks = useWorkspaceStore((s) => s.tracks);

  const [classes, setClasses] = useState<CoachClassItem[]>([]);
  const [selectedClassId, setSelectedClassId] = useState<string>('');
  const [selectedTrack, setSelectedTrack] = useState<string>('');
  const [heatmap, setHeatmap] = useState<CoachHeatmapResponse | null>(null);
  const [assignments, setAssignments] = useState<CoachAssignmentItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [studentId, setStudentId] = useState<string | null>(null);
  const [studentDetail, setStudentDetail] = useState<CoachStudentDetail | null>(null);
  const [studentLoading, setStudentLoading] = useState(false);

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
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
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

      {/* Class Mastery Heatmap Matrix */}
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

      {/* Published Assignments */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card">
        <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">靶向作业</h2>
          <span className="text-xs text-slate-400 tabular-nums">{assignments.length} 项</span>
        </div>
        {assignments.length === 0 ? (
          <div className="py-10 text-center text-xs text-slate-400">暂无已发布作业</div>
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
                  {a.description && (
                    <div className="text-slate-400 mt-0.5">{a.description}</div>
                  )}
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

      {/* Student Detail Drilldown Drawer */}
      {studentId && (
        <div className="fixed inset-0 z-50 bg-slate-950/35 flex justify-end">
          <div className="w-full max-w-[520px] h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-elevated flex flex-col">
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
                                    setReviewComment(sub.coach_comment || sub.details?.coach_comment || '');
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
