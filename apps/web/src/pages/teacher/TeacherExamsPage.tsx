import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  CheckSquare,
  ClipboardList,
  Clock,
  FileSpreadsheet,
  Plus,
  Search,
  ShieldCheck,
  Square,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CoachAssignmentItem,
  CoachClassItem,
  CompetitionType,
  ExamListItem,
  ProblemKind,
  ProblemListItem,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';

type ExamsTab = 'exams' | 'assignments';

const KIND_META: Record<ProblemKind, { label: string; cls: string }> = {
  oi_objective: {
    label: 'OI 客观',
    cls: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
  },
  oi_code: {
    label: 'OI 编程',
    cls: 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
  },
  llm_objective: {
    label: 'AI 理论',
    cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
  llm_prompt: {
    label: 'Prompt',
    cls: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  },
};

function parseTab(raw: string | null): ExamsTab {
  return raw === 'assignments' ? 'assignments' : 'exams';
}

export const TeacherExamsPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab: ExamsTab = parseTab(searchParams.get('tab'));

  const setActiveTab = (tab: ExamsTab) => {
    const next = new URLSearchParams(searchParams);
    next.set('tab', tab);
    setSearchParams(next, { replace: true });
  };

  const tracks = useWorkspaceStore((s) => s.tracks);
  const tracksLoaded = useWorkspaceStore((s) => s.tracksLoaded);
  const loadTracks = useWorkspaceStore((s) => s.loadTracks);

  const [exams, setExams] = useState<ExamListItem[]>([]);
  const [assignments, setAssignments] = useState<CoachAssignmentItem[]>([]);
  const [classes, setClasses] = useState<CoachClassItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [pageNotice, setPageNotice] = useState<string | null>(null);

  // Modal state ('exam' | 'assignment' | null)
  const [modalMode, setModalMode] = useState<'exam' | 'assignment' | null>(null);
  const [formTitle, setFormTitle] = useState('');
  const [formDesc, setFormDesc] = useState('');
  const [formTrack, setFormTrack] = useState('oi_csp_j');
  const [formClassId, setFormClassId] = useState('');
  const [formDueAt, setFormDueAt] = useState('');
  const [formDuration, setFormDuration] = useState(120);
  const [formStrict, setFormStrict] = useState(true);
  const [formSaving, setFormSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Filterable problem picker inside modal
  const [pickerQuery, setPickerQuery] = useState('');
  const [pickerKind, setPickerKind] = useState<string>('');
  const [pickerTrackOnly, setPickerTrackOnly] = useState(false);
  const [pickerLoading, setPickerLoading] = useState(false);
  const [pickerProblems, setPickerProblems] = useState<ProblemListItem[]>([]);
  const [selectedMap, setSelectedMap] = useState<Record<string, ProblemListItem>>({});
  const [selectedOrder, setSelectedOrder] = useState<string[]>([]);

  useEffect(() => {
    if (!tracksLoaded) {
      loadTracks().catch(() => {});
    }
  }, [tracksLoaded, loadTracks]);

  const loadAllData = useCallback(async () => {
    setPageError(null);
    try {
      const [examList, assignList, classList] = await Promise.all([
        api.getExams({}),
        api.getCoachAssignments(),
        api.getCoachClasses(),
      ]);
      setExams(examList || []);
      setAssignments(assignList || []);
      setClasses(classList || []);
    } catch (err) {
      setPageError(err instanceof ApiError ? err.message : '加载考试与作业数据失败');
    }
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    loadAllData().finally(() => {
      if (active) setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [loadAllData]);

  // Fetch problems when modal picker filters change
  useEffect(() => {
    if (!modalMode) return;
    let active = true;
    const timer = window.setTimeout(() => {
      setPickerLoading(true);
      const trackObj = tracks.find((t) => t.code === formTrack);
      const comp: CompetitionType | undefined = trackObj?.competition;
      api
        .getProblems({
          competition: pickerKind ? undefined : comp,
          track_code: pickerTrackOnly ? formTrack || undefined : undefined,
          kind: pickerKind || undefined,
          q: pickerQuery.trim() || undefined,
          page: 1,
          page_size: 50,
        })
        .then((res) => {
          if (!active) return;
          setPickerProblems(res.items || []);
        })
        .catch(() => {
          if (!active) return;
          setPickerProblems([]);
        })
        .finally(() => {
          if (active) setPickerLoading(false);
        });
    }, 150);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [modalMode, formTrack, pickerKind, pickerQuery, pickerTrackOnly, tracks]);

  const openCreateModal = (mode: 'exam' | 'assignment') => {
    setModalMode(mode);
    setFormTitle('');
    setFormDesc('');
    const defaultClass = classes[0];
    setFormClassId(defaultClass?.id || '');
    setFormTrack(defaultClass?.track_code || tracks[0]?.code || 'oi_csp_j');
    setFormDueAt('');
    setFormDuration(120);
    setFormStrict(true);
    setFormError(null);
    setPickerQuery('');
    setPickerKind('');
    setPickerTrackOnly(false);
    setSelectedMap({});
    setSelectedOrder([]);
  };

  const toggleProblem = (p: ProblemListItem) => {
    setSelectedOrder((prev) => {
      if (prev.includes(p.id)) {
        return prev.filter((id) => id !== p.id);
      }
      return [...prev, p.id];
    });
    setSelectedMap((prev) => {
      if (prev[p.id]) {
        const next = { ...prev };
        delete next[p.id];
        return next;
      }
      return { ...prev, [p.id]: p };
    });
  };

  const removeSelectedProblem = (id: string) => {
    setSelectedOrder((prev) => prev.filter((x) => x !== id));
    setSelectedMap((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
  };

  const selectedBreakdown = useMemo(() => {
    let objective = 0;
    let code = 0;
    let other = 0;
    selectedOrder.forEach((id) => {
      const item = selectedMap[id];
      if (!item) return;
      if (item.kind === 'oi_objective' || item.kind === 'llm_objective') objective += 1;
      else if (item.kind === 'oi_code') code += 1;
      else other += 1;
    });
    return { objective, code, other, total: selectedOrder.length };
  }, [selectedOrder, selectedMap]);

  const handleSubmitModal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formTitle.trim() || formSaving) return;
    if (selectedOrder.length === 0) {
      setFormError('请至少选择 1 道题目');
      return;
    }

    setFormSaving(true);
    setFormError(null);
    setPageNotice(null);
    try {
      if (modalMode === 'exam') {
        const trackObj = tracks.find((t) => t.code === formTrack);
        const comp: CompetitionType = trackObj?.competition || 'oi';
        const created = await api.createCoachExam({
          title: formTitle.trim(),
          competition: comp,
          track_code: formTrack || 'oi_csp_j',
          duration_minutes: formDuration,
          problem_ids: selectedOrder,
          strict_fullscreen: formStrict,
        });
        setModalMode(null);
        setPageNotice(`已发布模考「${created.title}」（${selectedOrder.length} 题）`);
        const refreshedExams = await api.getExams({});
        setExams(refreshedExams || []);
      } else if (modalMode === 'assignment') {
        if (!formClassId) {
          setFormError('请先选择目标班级');
          setFormSaving(false);
          return;
        }
        const created = await api.createCoachAssignment({
          class_id: formClassId,
          title: formTitle.trim(),
          description: formDesc.trim(),
          track_code: formTrack || 'oi_csp_j',
          problem_ids: selectedOrder,
          due_at: formDueAt ? new Date(formDueAt).toISOString() : null,
        });
        setAssignments((prev) => [created, ...prev]);
        setModalMode(null);
        setPageNotice(`已布置靶向作业「${created.title}」（${selectedOrder.length} 题）`);
      }
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : '提交失败');
    } finally {
      setFormSaving(false);
    }
  };

  const classNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    classes.forEach((c) => {
      map[c.id] = c.name;
    });
    return map;
  }, [classes]);

  const trackNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    tracks.forEach((t) => {
      map[t.code] = t.name;
    });
    return map;
  }, [tracks]);

  if (loading) return <PageLoader />;

  const selectedTrackComp =
    tracks.find((t) => t.code === formTrack)?.competition || 'oi';

  const kindFilterPills =
    selectedTrackComp === 'llm'
      ? [
          { value: '', label: '全部题型' },
          { value: 'llm_objective', label: 'AI 理论' },
          { value: 'llm_prompt', label: 'Prompt 实验' },
        ]
      : [
          { value: '', label: '全部题型' },
          { value: 'oi_objective', label: 'OI 客观题' },
          { value: 'oi_code', label: 'OI 编程题' },
        ];

  return (
    <div className="max-w-[1400px] w-full mx-auto px-6 py-6 space-y-5">
      {/* Header Tabs + Contextual Primary Action */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex p-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setActiveTab('exams')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              activeTab === 'exams'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            模考管理 ({exams.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('assignments')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              activeTab === 'assignments'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <ClipboardList className="w-3.5 h-3.5" />
            靶向作业 ({assignments.length})
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => openCreateModal('assignment')}
            className={`h-9 px-3.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition-colors ${
              activeTab === 'assignments'
                ? 'bg-blue-600 hover:bg-blue-700 text-white shadow-sm'
                : 'border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200'
            }`}
          >
            <ClipboardList className="w-3.5 h-3.5" />
            布置靶向作业
          </button>

          <button
            type="button"
            onClick={() => openCreateModal('exam')}
            className={`h-9 px-4 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition-colors ${
              activeTab === 'exams'
                ? 'bg-blue-600 hover:bg-blue-700 text-white shadow-sm'
                : 'border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200'
            }`}
          >
            <Plus className="w-3.5 h-3.5" />
            发布混合模考
          </button>
        </div>
      </div>

      {/* Transient Error / Notice */}
      {(pageError || pageNotice) && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs flex items-center justify-between gap-2 ${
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

      {/* TAB 1: Mock Exams List */}
      {activeTab === 'exams' && (
        <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">已发布模考</h2>
            <span className="text-xs text-slate-400 tabular-nums">{exams.length} 场</span>
          </div>

          {exams.length === 0 ? (
            <div className="py-16 text-center space-y-3">
              <div className="text-sm text-slate-400">暂无已发布模考</div>
              <button
                type="button"
                onClick={() => openCreateModal('exam')}
                className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" />
                发布首场混合模考
              </button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-400">
                    <th className="py-3 pl-5 pr-3">模考名称</th>
                    <th className="py-3 px-3 w-36">归属赛道</th>
                    <th className="py-3 px-3 w-24 text-center">题量</th>
                    <th className="py-3 px-3 w-28 text-center">考试时长</th>
                    <th className="py-3 pl-3 pr-5 w-36 text-right">监考模式</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {exams.map((ex) => (
                    <tr
                      key={ex.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-3 pl-5 pr-3">
                        <div className="font-semibold text-sm text-slate-900 dark:text-white">
                          {ex.title}
                        </div>
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300">
                        <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-medium">
                          {trackNameMap[ex.track_code] || ex.track_code}
                        </span>
                      </td>
                      <td className="py-3 px-3 text-center font-mono font-semibold tabular-nums text-slate-800 dark:text-slate-100">
                        {ex.problem_count} 题
                      </td>
                      <td className="py-3 px-3 text-center text-slate-600 dark:text-slate-300 tabular-nums">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3.5 h-3.5 text-slate-400" />
                          {ex.duration_minutes} 分钟
                        </span>
                      </td>
                      <td className="py-3 pl-3 pr-5 text-right">
                        {ex.strict_fullscreen ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-semibold">
                            <ShieldCheck className="w-3 h-3" />
                            防切屏 + AI 锁
                          </span>
                        ) : (
                          <span className="text-slate-400">普通模式</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* TAB 2: Targeted Assignments List */}
      {activeTab === 'assignments' && (
        <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">已布置靶向作业</h2>
            <span className="text-xs text-slate-400 tabular-nums">{assignments.length} 项</span>
          </div>

          {assignments.length === 0 ? (
            <div className="py-16 text-center space-y-3">
              <div className="text-sm text-slate-400">暂无已布置靶向作业</div>
              <button
                type="button"
                onClick={() => openCreateModal('assignment')}
                className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" />
                布置靶向作业
              </button>
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {assignments.map((a) => (
                <div
                  key={a.id}
                  className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-4 text-xs hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm text-slate-900 dark:text-white">
                        {a.title}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-medium">
                        {classNameMap[a.class_id] || '班级'}
                      </span>
                      {a.track_code && (
                        <span className="text-slate-400">
                          {trackNameMap[a.track_code] || a.track_code}
                        </span>
                      )}
                    </div>
                    {a.description && (
                      <div className="text-slate-500 dark:text-slate-400 mt-1">{a.description}</div>
                    )}
                  </div>

                  <div className="flex items-center gap-4 text-slate-400 tabular-nums shrink-0">
                    <span className="font-semibold text-slate-700 dark:text-slate-200">
                      {a.problem_ids.length} 题
                    </span>
                    {a.due_at && (
                      <span>截止 {new Date(a.due_at).toLocaleDateString('zh-CN')}</span>
                    )}
                    <span>发布于 {new Date(a.created_at).toLocaleDateString('zh-CN')}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Create Mixed Exam / Targeted Assignment Modal */}
      {modalMode && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4">
          <form
            onSubmit={handleSubmitModal}
            className="w-full max-w-3xl max-h-[88vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated flex flex-col overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between shrink-0">
              <span className="text-sm font-bold text-slate-900 dark:text-white">
                {modalMode === 'exam' ? '发布混合模考（客观 + 编程）' : '布置靶向作业'}
              </span>
              <button
                type="button"
                disabled={formSaving}
                onClick={() => setModalMode(null)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              {/* Metadata Inputs */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className={modalMode === 'exam' ? 'sm:col-span-2' : ''}>
                  <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">
                    {modalMode === 'exam' ? '模考名称' : '作业标题'}
                  </label>
                  <input
                    type="text"
                    required
                    value={formTitle}
                    onChange={(e) => setFormTitle(e.target.value)}
                    placeholder={
                      modalMode === 'exam'
                        ? '如：CSP-J 2026 综合全真模考 #1'
                        : '如：二分与前缀和专项补弱'
                    }
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                  />
                </div>

                {modalMode === 'assignment' && (
                  <div>
                    <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">
                      目标班级
                    </label>
                    <select
                      required
                      value={formClassId}
                      onChange={(e) => {
                        const cid = e.target.value;
                        setFormClassId(cid);
                        const cls = classes.find((c) => c.id === cid);
                        if (cls) setFormTrack(cls.track_code);
                      }}
                      className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100"
                    >
                      {classes.length === 0 ? (
                        <option value="">暂无班级</option>
                      ) : (
                        classes.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name} ({c.student_count}人)
                          </option>
                        ))
                      )}
                    </select>
                  </div>
                )}

                <div>
                  <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">
                    归属赛道
                  </label>
                  <select
                    value={formTrack}
                    onChange={(e) => {
                      setFormTrack(e.target.value);
                      setPickerKind('');
                    }}
                    className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100"
                  >
                    {tracks.length > 0 ? (
                      tracks.map((t) => (
                        <option key={t.code} value={t.code}>
                          {t.name}
                        </option>
                      ))
                    ) : (
                      <>
                        <option value="oi_csp_j">CSP-J 普及组</option>
                        <option value="oi_csp_s">CSP-S 提高组</option>
                        <option value="oi_noip">NOIP 冲刺</option>
                      </>
                    )}
                  </select>
                </div>

                {modalMode === 'exam' ? (
                  <div className="flex items-end gap-4">
                    <div className="flex-1">
                      <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">
                        时长（分钟）
                      </label>
                      <input
                        type="number"
                        min={5}
                        max={300}
                        value={formDuration}
                        onChange={(e) => setFormDuration(Math.max(5, Number(e.target.value)))}
                        className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-slate-900 dark:text-white"
                      />
                    </div>
                    <label className="h-9 inline-flex items-center gap-2 cursor-pointer text-slate-700 dark:text-slate-300 shrink-0">
                      <input
                        type="checkbox"
                        checked={formStrict}
                        onChange={(e) => setFormStrict(e.target.checked)}
                        className="rounded border-slate-300 text-blue-600"
                      />
                      <span>防切屏 + AI 锁</span>
                    </label>
                  </div>
                ) : (
                  <div>
                    <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">
                      截止时间（可选）
                    </label>
                    <input
                      type="datetime-local"
                      value={formDueAt}
                      onChange={(e) => setFormDueAt(e.target.value)}
                      className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100"
                    />
                  </div>
                )}

                {modalMode === 'assignment' && (
                  <div className="sm:col-span-2">
                    <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">
                      作业说明（可选）
                    </label>
                    <input
                      type="text"
                      value={formDesc}
                      onChange={(e) => setFormDesc(e.target.value)}
                      placeholder="如：请独立完成，重点关注边界特判"
                      className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
                    />
                  </div>
                )}
              </div>

              {/* Selected Problems Summary Strip */}
              <div className="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                    已选 {selectedBreakdown.total} 题
                    {selectedBreakdown.total > 0 && (
                      <span className="ml-2 font-normal text-slate-500">
                        客观 {selectedBreakdown.objective} · 编程 {selectedBreakdown.code}
                        {selectedBreakdown.other > 0 ? ` · 其他 ${selectedBreakdown.other}` : ''}
                      </span>
                    )}
                  </div>
                  {selectedBreakdown.total > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedOrder([]);
                        setSelectedMap({});
                      }}
                      className="text-slate-400 hover:text-red-600"
                    >
                      清空已选
                    </button>
                  )}
                </div>

                {selectedOrder.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
                    {selectedOrder.map((id, idx) => {
                      const p = selectedMap[id];
                      if (!p) return null;
                      const km = KIND_META[p.kind];
                      return (
                        <span
                          key={id}
                          className="inline-flex items-center gap-1.5 pl-2 pr-1 py-0.5 rounded-md bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-[11px]"
                        >
                          <span className="font-mono text-slate-400">{idx + 1}.</span>
                          {km && (
                            <span className={`px-1 rounded text-[10px] font-semibold ${km.cls}`}>
                              {km.label}
                            </span>
                          )}
                          <span className="max-w-[140px] truncate text-slate-800 dark:text-slate-100">
                            {p.title}
                          </span>
                          <button
                            type="button"
                            onClick={() => removeSelectedProblem(id)}
                            className="p-0.5 text-slate-400 hover:text-red-600"
                            aria-label={`移除 ${p.title}`}
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </span>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Filterable Problem Picker (Mixed Objective + Coding) */}
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {kindFilterPills.map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => setPickerKind(opt.value)}
                        className={`px-2.5 py-1 rounded-lg border font-medium transition-colors ${
                          pickerKind === opt.value
                            ? 'border-blue-600 bg-blue-600 text-white'
                            : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center gap-2">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        value={pickerQuery}
                        onChange={(e) => setPickerQuery(e.target.value)}
                        placeholder="搜索题号或标题"
                        className="h-8 w-44 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs focus:outline-none focus:border-blue-500"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={() => setPickerTrackOnly((v) => !v)}
                      className={`h-8 px-2.5 rounded-lg border font-medium ${
                        pickerTrackOnly
                          ? 'border-blue-500 bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300'
                          : 'border-slate-200 dark:border-slate-700 text-slate-500'
                      }`}
                    >
                      {pickerTrackOnly ? '仅当前赛道' : '全库抽题'}
                    </button>
                  </div>
                </div>

                <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 divide-y divide-slate-100 dark:divide-slate-800">
                  {pickerLoading ? (
                    <PageLoader compact />
                  ) : pickerProblems.length === 0 ? (
                    <div className="py-10 text-center text-slate-400">暂无匹配题目</div>
                  ) : (
                    pickerProblems.map((p) => {
                      const checked = Boolean(selectedMap[p.id]);
                      const km = KIND_META[p.kind];
                      return (
                        <div
                          key={p.id}
                          onClick={() => toggleProblem(p)}
                          className={`px-3.5 py-2.5 flex items-center gap-2.5 cursor-pointer transition-colors ${
                            checked
                              ? 'bg-blue-50/60 dark:bg-blue-950/30'
                              : 'hover:bg-slate-50 dark:hover:bg-slate-800/40'
                          }`}
                        >
                          {checked ? (
                            <CheckSquare className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
                          ) : (
                            <Square className="w-4 h-4 text-slate-300 dark:text-slate-600 shrink-0" />
                          )}
                          <span className="font-mono text-slate-400 w-20 shrink-0 truncate">
                            {p.pid}
                          </span>
                          {km && (
                            <span
                              className={`px-1.5 py-0.5 rounded text-[10px] font-semibold shrink-0 ${km.cls}`}
                            >
                              {km.label}
                            </span>
                          )}
                          <span className="flex-1 truncate font-medium text-slate-800 dark:text-slate-100">
                            {p.title}
                          </span>
                          {p.quality_tier && (
                            <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px] font-bold text-slate-600 dark:text-slate-300 shrink-0">
                              {p.quality_tier}
                            </span>
                          )}
                          {p.difficulty_rating ? (
                            <span className="font-mono text-[11px] text-slate-400 tabular-nums shrink-0">
                              R{p.difficulty_rating}
                            </span>
                          ) : null}
                        </div>
                      );
                    })
                  )}
                </div>
              </div>

              {formError && (
                <div className="rounded-lg bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 px-3 py-2 text-red-700 dark:text-red-300">
                  {formError}
                </div>
              )}
            </div>

            <div className="px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 flex items-center justify-end gap-2 shrink-0">
              <button
                type="button"
                disabled={formSaving}
                onClick={() => setModalMode(null)}
                className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs text-slate-600 dark:text-slate-300"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={formSaving || selectedOrder.length === 0}
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-45 text-white text-xs font-semibold transition-colors"
              >
                {formSaving
                  ? '提交中...'
                  : modalMode === 'exam'
                  ? `发布模考 (${selectedOrder.length} 题)`
                  : `布置作业 (${selectedOrder.length} 题)`}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default TeacherExamsPage;
