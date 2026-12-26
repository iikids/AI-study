import React, { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  Clock,
  Eye,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  Save,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Users,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  BootcampSummary,
  CoachAssignmentItem,
  CoachClassItem,
  CompetitionType,
  ProblemKind,
  ProblemListItem,
  SmartExamPreset,
  TeacherExamDetail,
  TeacherExamSummary,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { StudentPoolPickerModal } from './StudentPoolPickerModal';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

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

  const [presets, setPresets] = useState<SmartExamPreset[]>([]);
  const [teacherExams, setTeacherExams] = useState<TeacherExamSummary[]>([]);
  const [assignments, setAssignments] = useState<CoachAssignmentItem[]>([]);
  const [classes, setClasses] = useState<CoachClassItem[]>([]);
  const [bootcamps, setBootcamps] = useState<BootcampSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [pageNotice, setPageNotice] = useState<string | null>(null);

  // V4 Smart Draft Generator form
  const [draftLevel, setDraftLevel] = useState<string>('csp_j_final');
  const [draftClassId, setDraftClassId] = useState<string>('');
  const [draftTitle, setDraftTitle] = useState<string>('');
  const [draftDuration, setDraftDuration] = useState<string>('');
  const [draftGenerating, setDraftGenerating] = useState(false);

  // V4 Draft Review & 1-Click Slot Swap Drawer
  const [reviewExam, setReviewExam] = useState<TeacherExamDetail | null>(null);
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewTitle, setReviewTitle] = useState('');
  const [reviewDuration, setReviewDuration] = useState(120);
  const [reviewSlotScores, setReviewSlotScores] = useState<Record<string, number>>({});
  const [expandedSlotIdx, setExpandedSlotIdx] = useState<number | null>(null);
  const [swappingSlotIdx, setSwappingSlotIdx] = useState<number | null>(null);
  const [savingReview, setSavingReview] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);

  // V4 Publish / Targeted Push Modal
  const [publishExamTarget, setPublishExamTarget] = useState<TeacherExamSummary | null>(null);
  const [pushClassId, setPushClassId] = useState('');
  const [pushBootcampId, setPushBootcampId] = useState('');
  const [pushStudentIds, setPushStudentIds] = useState<string[]>([]);
  const [studentPickerOpen, setStudentPickerOpen] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [publishError, setPublishError] = useState<string | null>(null);

  // Manual Modal state ('exam' | 'assignment' | null)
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

  // Filterable problem picker inside manual modal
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
      const [presetList, examList, assignList, classList, campList] = await Promise.all([
        api.getTeacherExamPresets(),
        api.getTeacherExams(),
        api.getCoachAssignments(),
        api.getCoachClasses(),
        api.getBootcamps().catch(() => [] as BootcampSummary[]),
      ]);
      setPresets(presetList || []);
      setTeacherExams(examList || []);
      setAssignments(assignList || []);
      setClasses(classList || []);
      setBootcamps(campList || []);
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

  const selectedPreset = useMemo(
    () => presets.find((p) => p.exam_level === draftLevel) || presets[0],
    [presets, draftLevel]
  );

  const hydrateReviewState = (detail: TeacherExamDetail) => {
    setReviewExam(detail);
    setReviewTitle(detail.title);
    setReviewDuration(detail.duration_minutes);
    const scoreMap: Record<string, number> = {};
    for (const sl of detail.slots || []) {
      scoreMap[String(sl.slot_index)] = sl.score;
    }
    setReviewSlotScores(scoreMap);
    setReviewError(null);
  };

  const handleGenerateSmartDraft = async (e: React.FormEvent) => {
    e.preventDefault();
    if (draftGenerating) return;
    setDraftGenerating(true);
    setPageError(null);
    setPageNotice(null);
    try {
      const detail = await api.createTeacherSmartExamDraft({
        exam_level: draftLevel,
        title: draftTitle.trim() || null,
        target_class_id: draftClassId || null,
        duration_minutes: draftDuration.trim() ? Number(draftDuration) : null,
      });
      setDraftTitle('');
      setDraftDuration('');
      hydrateReviewState(detail);
      setExpandedSlotIdx(0);
      setPageNotice(`已生成考卷草稿「${detail.title}」，可直接预览或一键换题`);
      const refreshed = await api.getTeacherExams();
      setTeacherExams(refreshed || []);
    } catch (err) {
      setPageError(err instanceof ApiError ? err.message : 'AI 生成考卷草稿失败');
    } finally {
      setDraftGenerating(false);
    }
  };

  const openExamReview = async (examId: string) => {
    setReviewLoading(true);
    setReviewError(null);
    setExpandedSlotIdx(null);
    try {
      const detail = await api.getTeacherExamDetail(examId);
      hydrateReviewState(detail);
    } catch (err) {
      setPageError(err instanceof ApiError ? err.message : '加载考卷详情失败');
    } finally {
      setReviewLoading(false);
    }
  };

  const handleSwapSlot = async (slotIndex: number) => {
    if (!reviewExam || swappingSlotIdx !== null) return;
    setSwappingSlotIdx(slotIndex);
    setReviewError(null);
    try {
      const updated = await api.replaceTeacherExamSlot(reviewExam.id, {
        slot_index: slotIndex,
        replacement_problem_id: null,
      });
      hydrateReviewState(updated);
      setExpandedSlotIdx(slotIndex);
    } catch (err) {
      setReviewError(err instanceof ApiError ? err.message : '换题失败');
    } finally {
      setSwappingSlotIdx(null);
    }
  };

  const handleSaveReviewMeta = async () => {
    if (!reviewExam || savingReview) return;
    setSavingReview(true);
    setReviewError(null);
    try {
      const updated = await api.updateTeacherExam(reviewExam.id, {
        title: reviewTitle.trim() || reviewExam.title,
        duration_minutes: Math.max(15, Number(reviewDuration) || reviewExam.duration_minutes),
        slot_scores: reviewSlotScores,
      });
      hydrateReviewState(updated);
      setPageNotice(`已保存考卷「${updated.title}」的微调设置`);
      const refreshed = await api.getTeacherExams();
      setTeacherExams(refreshed || []);
    } catch (err) {
      setReviewError(err instanceof ApiError ? err.message : '保存微调失败');
    } finally {
      setSavingReview(false);
    }
  };

  const openPublishModal = (exam: TeacherExamSummary) => {
    setPublishExamTarget(exam);
    setPushClassId(exam.target_class_id || '');
    setPushBootcampId(exam.target_bootcamp_id || '');
    setPushStudentIds(exam.target_student_ids || []);
    setPublishError(null);
  };

  const handleConfirmPublish = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!publishExamTarget || publishing) return;
    if (!pushClassId && !pushBootcampId && pushStudentIds.length === 0) {
      setPublishError('请至少选择一个推送目标（班级 / 集训营 / 指定学生）');
      return;
    }
    setPublishing(true);
    setPublishError(null);
    try {
      const updated = await api.publishTeacherExam(publishExamTarget.id, {
        target_class_id: pushClassId || null,
        target_bootcamp_id: pushBootcampId || null,
        target_student_ids: pushStudentIds,
      });
      setPublishExamTarget(null);
      if (reviewExam && reviewExam.id === updated.id) {
        hydrateReviewState(updated);
      }
      setPageNotice(`已审定推送「${updated.title}」给目标学生`);
      const refreshed = await api.getTeacherExams();
      setTeacherExams(refreshed || []);
    } catch (err) {
      setPublishError(err instanceof ApiError ? err.message : '推送发布失败');
    } finally {
      setPublishing(false);
    }
  };

  // Manual problem picker effect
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
          if (active) setPickerProblems(res.items || []);
        })
        .catch(() => {
          if (active) setPickerProblems([]);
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
    setSelectedOrder((prev) =>
      prev.includes(p.id) ? prev.filter((id) => id !== p.id) : [...prev, p.id]
    );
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
    selectedOrder.forEach((id) => {
      const item = selectedMap[id];
      if (!item) return;
      if (item.kind === 'oi_objective' || item.kind === 'llm_objective') objective += 1;
      else if (item.kind === 'oi_code') code += 1;
    });
    return { objective, code, total: selectedOrder.length };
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
        setPageNotice(`已手动创建模考「${created.title}」（${selectedOrder.length} 题）`);
        const refreshed = await api.getTeacherExams();
        setTeacherExams(refreshed || []);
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
        setModalMode(null);
        setAssignments((prev) => [created, ...prev]);
        setPageNotice(`已布置靶向作业「${created.title}」（${selectedOrder.length} 题）`);
      }
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : '保存失败');
    } finally {
      setFormSaving(false);
    }
  };

  if (loading) return <PageLoader />;

  return (
    <div className="max-w-[1440px] w-full mx-auto px-5 py-6 space-y-5">
      {/* Top Bar */}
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
            <Sparkles className="w-3.5 h-3.5" />
            AI 智能组卷与模考 ({teacherExams.length})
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
            className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
          >
            <ClipboardList className="w-3.5 h-3.5" />
            布置靶向作业
          </button>
          <button
            type="button"
            onClick={() => openCreateModal('exam')}
            className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
          >
            <Plus className="w-3.5 h-3.5" />
            手动自选组卷
          </button>
        </div>
      </div>

      {pageError && (
        <div className="rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/30 px-4 py-2.5 text-xs text-red-700 dark:text-red-300 flex items-center justify-between">
          <span>{pageError}</span>
          <button type="button" onClick={() => setPageError(null)} className="font-semibold">
            关闭
          </button>
        </div>
      )}

      {pageNotice && (
        <div className="rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/30 px-4 py-2.5 text-xs text-emerald-700 dark:text-emerald-300 flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            {pageNotice}
          </span>
          <button type="button" onClick={() => setPageNotice(null)} className="font-semibold">
            关闭
          </button>
        </div>
      )}

      {/* TAB 1: AI Smart Exam Studio */}
      {activeTab === 'exams' && (
        <div className="space-y-5">
          {/* 13-Tier AI Smart Draft Form */}
          <form
            data-testid="teacher-smart-draft-form"
            onSubmit={handleGenerateSmartDraft}
            className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Sparkles className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                13 档官方考制 · AI 智能组卷台
              </div>
              {selectedPreset && (
                <div className="text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                  {selectedPreset.duration_minutes} 分钟 · 满分 {selectedPreset.total_score} ·{' '}
                  {selectedPreset.structure_summary}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3 text-xs">
              <div className="lg:col-span-3">
                <label className="block text-[11px] text-slate-500 mb-1">官方考制档位</label>
                <select
                  aria-label="选择官方考制"
                  value={draftLevel}
                  onChange={(e) => setDraftLevel(e.target.value)}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-semibold text-slate-800 dark:text-slate-100"
                >
                  {presets.map((p) => (
                    <option key={p.exam_level} value={p.exam_level}>
                      {p.name} ({p.duration_minutes}分 / {p.total_score}分)
                    </option>
                  ))}
                </select>
              </div>

              <div className="lg:col-span-3">
                <label className="block text-[11px] text-slate-500 mb-1">
                  定向班级薄弱点（可选 30% 配比）
                </label>
                <select
                  aria-label="选择目标班级"
                  value={draftClassId}
                  onChange={(e) => setDraftClassId(e.target.value)}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-200"
                >
                  <option value="">通用官方分布</option>
                  {classes.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.student_count}人)
                    </option>
                  ))}
                </select>
              </div>

              <div className="lg:col-span-3">
                <label className="block text-[11px] text-slate-500 mb-1">考卷标题（留空自动命名）</label>
                <input
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                  placeholder={selectedPreset ? `${selectedPreset.name} · 班测` : '自定义考卷名'}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
              </div>

              <div className="lg:col-span-1">
                <label className="block text-[11px] text-slate-500 mb-1">时长(分)</label>
                <input
                  type="number"
                  min={20}
                  max={360}
                  value={draftDuration}
                  onChange={(e) => setDraftDuration(e.target.value)}
                  placeholder={String(selectedPreset?.duration_minutes || 120)}
                  className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
              </div>

              <div className="lg:col-span-2 flex items-end">
                <button
                  type="submit"
                  disabled={draftGenerating}
                  className="w-full h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold inline-flex items-center justify-center gap-1.5 shadow-sm"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  {draftGenerating ? '抽题中...' : '一键生成草稿'}
                </button>
              </div>
            </div>
          </form>

          {/* Draft & Published Exams List */}
          <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                考卷草稿与已推送模考
              </h2>
              <span className="text-xs text-slate-400 tabular-nums">
                共 {teacherExams.length} 份
              </span>
            </div>

            {teacherExams.length === 0 ? (
              <div className="py-14 text-center text-xs text-slate-400">
                暂无考卷，点击上方「一键生成草稿」开始智能组卷
              </div>
            ) : (
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {teacherExams.map((ex) => {
                  const isDraft = ex.status === 'draft';
                  const studentTargetCount = ex.target_student_ids?.length || 0;
                  return (
                    <div
                      key={ex.id}
                      className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-4 hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors text-xs"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`px-2 py-0.5 rounded font-semibold text-[11px] ${
                              isDraft
                                ? 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                                : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                            }`}
                          >
                            {isDraft ? '待审草稿' : '已推送'}
                          </span>
                          {ex.exam_level_label && (
                            <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-medium">
                              {ex.exam_level_label}
                            </span>
                          )}
                          <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
                            {ex.title}
                          </span>
                        </div>

                        <div className="flex flex-wrap items-center gap-3 text-slate-400 tabular-nums">
                          <span className="inline-flex items-center gap-1">
                            <Clock className="w-3 h-3" />
                            {ex.duration_minutes} 分钟
                          </span>
                          <span>
                            {ex.problem_count} 题 · 满分 {ex.total_score}
                          </span>
                          {ex.target_class_name && (
                            <span className="text-blue-600 dark:text-blue-400 font-medium">
                              班级：{ex.target_class_name}
                            </span>
                          )}
                          {studentTargetCount > 0 && (
                            <span className="text-blue-600 dark:text-blue-400 font-medium">
                              定向 {studentTargetCount} 名学生
                            </span>
                          )}
                          <span>
                            已交卷 {ex.attempt_count} 人
                            {ex.avg_score != null ? ` · 均分 ${Math.round(ex.avg_score)}` : ''}
                          </span>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          type="button"
                          disabled={reviewLoading}
                          onClick={() => void openExamReview(ex.id)}
                          className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-slate-700 dark:text-slate-200 font-semibold inline-flex items-center gap-1.5"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          审阅与换题
                        </button>
                        <button
                          type="button"
                          onClick={() => openPublishModal(ex)}
                          className="h-8 px-3.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-1.5"
                        >
                          <Send className="w-3.5 h-3.5" />
                          {isDraft ? '审核并推送' : '调整推送'}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      )}

      {/* TAB 2: Targeted Assignments */}
      {activeTab === 'assignments' && (
        <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">已发布靶向作业</h2>
            <span className="text-xs text-slate-400 tabular-nums">{assignments.length} 项</span>
          </div>
          {assignments.length === 0 ? (
            <div className="py-12 text-center text-xs text-slate-400">暂无已发布作业</div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {assignments.map((a) => (
                <div
                  key={a.id}
                  className="px-5 py-3.5 flex items-center justify-between text-xs gap-4"
                >
                  <div>
                    <div className="font-semibold text-slate-900 dark:text-white">{a.title}</div>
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
      )}

      {/* ===================================================================== */}
      {/* Draft Review & 1-Click Replace Slot Drawer Modal                      */}
      {/* ===================================================================== */}
      {reviewExam && (
        <div
          data-testid="teacher-exam-review-drawer"
          className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex justify-end"
        >
          <div className="w-full max-w-4xl h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-elevated flex flex-col overflow-hidden">
            {/* Drawer Header */}
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
              <div className="flex items-center gap-2.5 min-w-0">
                <span
                  className={`px-2 py-0.5 rounded text-[11px] font-bold shrink-0 ${
                    reviewExam.status === 'draft'
                      ? 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                      : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                  }`}
                >
                  {reviewExam.status === 'draft' ? '审阅草稿' : '已推送'}
                </span>
                <h2 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                  {reviewExam.exam_level_label || '考卷审阅'} · {reviewExam.slots.length} 道位次题
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setReviewExam(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
                aria-label="关闭审阅"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Editable Title & Duration Bar */}
            <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 grid grid-cols-1 sm:grid-cols-12 gap-3 text-xs shrink-0">
              <div className="sm:col-span-8">
                <label className="block text-[11px] text-slate-400 mb-1">考卷名称</label>
                <input
                  value={reviewTitle}
                  onChange={(e) => setReviewTitle(e.target.value)}
                  className="w-full h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-semibold"
                />
              </div>
              <div className="sm:col-span-4">
                <label className="block text-[11px] text-slate-400 mb-1">考试时长（分钟）</label>
                <input
                  type="number"
                  min={15}
                  max={360}
                  value={reviewDuration}
                  onChange={(e) => setReviewDuration(Number(e.target.value))}
                  className="w-full h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-mono"
                />
              </div>
            </div>

            {reviewError && (
              <div className="px-5 py-2 bg-red-50 dark:bg-red-950/40 text-xs text-red-600 dark:text-red-400 shrink-0">
                {reviewError}
              </div>
            )}

            {/* Slot Blueprint List */}
            <div className="flex-1 overflow-y-auto p-5 space-y-3">
              {(reviewExam.slots || []).map((slot) => {
                const isExpanded = expandedSlotIdx === slot.slot_index;
                const isSwapping = swappingSlotIdx === slot.slot_index;
                const kindMeta = KIND_META[slot.kind];
                return (
                  <div
                    key={`${slot.slot_index}-${slot.problem_id}`}
                    data-testid={`exam-slot-${slot.slot_index}`}
                    className="rounded-xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-950/40 overflow-hidden"
                  >
                    <div className="px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
                      <div className="min-w-0 space-y-1 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="px-2 py-0.5 rounded bg-blue-600 text-white font-mono font-bold text-[11px]">
                            {slot.slot_label}
                          </span>
                          {kindMeta && (
                            <span className={`px-1.5 py-0.5 rounded text-[11px] font-semibold ${kindMeta.cls}`}>
                              {kindMeta.label}
                            </span>
                          )}
                          <span className="font-mono text-slate-400">{slot.pid}</span>
                          <span className="font-bold text-slate-900 dark:text-white truncate">
                            {slot.title}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2.5 text-[11px] text-slate-500 dark:text-slate-400">
                          {slot.source_series && (
                            <span className="font-mono">{slot.source_series}</span>
                          )}
                          {slot.difficulty_rating ? (
                            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                              R{slot.difficulty_rating}
                            </span>
                          ) : null}
                          {slot.target_rating_min != null && slot.target_rating_max != null && (
                            <span className="font-mono text-slate-400">
                              (目标带 {slot.target_rating_min}–{slot.target_rating_max})
                            </span>
                          )}
                          {slot.node_title && <span>· {slot.node_title}</span>}
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <div className="flex items-center gap-1">
                          <input
                            type="number"
                            min={1}
                            max={200}
                            aria-label={`${slot.slot_label} 分值`}
                            value={reviewSlotScores[String(slot.slot_index)] ?? slot.score}
                            onChange={(e) =>
                              setReviewSlotScores((prev) => ({
                                ...prev,
                                [String(slot.slot_index)]: Number(e.target.value),
                              }))
                            }
                            className="w-16 h-7 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-mono text-right"
                          />
                          <span className="text-[11px] text-slate-400">分</span>
                        </div>

                        <button
                          type="button"
                          onClick={() =>
                            setExpandedSlotIdx(isExpanded ? null : slot.slot_index)
                          }
                          className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                        >
                          {isExpanded ? (
                            <ChevronUp className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronDown className="w-3.5 h-3.5" />
                          )}
                          预览
                        </button>

                        <button
                          type="button"
                          disabled={swappingSlotIdx !== null}
                          onClick={() => void handleSwapSlot(slot.slot_index)}
                          className="h-7 px-2.5 rounded-lg border border-blue-200 dark:border-blue-800 bg-blue-50/70 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 hover:bg-blue-100 font-semibold inline-flex items-center gap-1 disabled:opacity-50"
                        >
                          <RefreshCw className={`w-3 h-3 ${isSwapping ? 'animate-spin' : ''}`} />
                          {isSwapping ? '换题中' : '换一题'}
                        </button>
                      </div>
                    </div>

                    {/* Expanded Problem Statement & Std Code Preview */}
                    {isExpanded && (
                      <div className="px-4 pb-4 pt-3 border-t border-slate-100 dark:border-slate-800 space-y-3 bg-slate-50/50 dark:bg-slate-900/50">
                        {slot.content_md && (
                          <div className="max-h-72 overflow-y-auto rounded-lg bg-white dark:bg-slate-950 border border-slate-200/80 dark:border-slate-800 p-3.5">
                            <Suspense fallback={<PageLoader compact />}>
                              <MarkdownRenderer content={slot.content_md} className="text-xs" />
                            </Suspense>
                          </div>
                        )}
                        {slot.std_code && (
                          <div className="space-y-1">
                            <div className="text-[11px] font-semibold text-slate-500">
                              参考标程（学生考试期间不可见）
                            </div>
                            <pre className="rounded-lg bg-slate-900 text-slate-100 p-3 text-xs font-mono overflow-x-auto max-h-56">
                              {slot.std_code}
                            </pre>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Drawer Footer */}
            <div className="px-5 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950 flex items-center justify-between gap-3 shrink-0">
              <span className="text-xs text-slate-500 tabular-nums">
                卷面总分：
                <strong className="text-slate-900 dark:text-white font-mono ml-1">
                  {Object.values(reviewSlotScores).reduce((acc, v) => acc + (Number(v) || 0), 0)}
                </strong>{' '}
                分
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={savingReview}
                  onClick={() => void handleSaveReviewMeta()}
                  className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  {savingReview ? '保存中...' : '保存微调'}
                </button>
                <button
                  type="button"
                  onClick={() => openPublishModal(reviewExam)}
                  className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm"
                >
                  <Send className="w-3.5 h-3.5" />
                  审核通过并推送
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ===================================================================== */}
      {/* Targeted Push Modal (Class / Bootcamp / Specific Students)            */}
      {/* ===================================================================== */}
      {publishExamTarget && (
        <div
          data-testid="teacher-exam-publish-modal"
          className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4"
        >
          <form
            onSubmit={handleConfirmPublish}
            className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                推送考卷 · {publishExamTarget.title}
              </h3>
              <button
                type="button"
                onClick={() => setPublishExamTarget(null)}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs">
              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                  推送给整个班级（可选）
                </label>
                <select
                  value={pushClassId}
                  onChange={(e) => setPushClassId(e.target.value)}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  <option value="">不按班级推送</option>
                  {classes.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.student_count}人)
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                  推送给集训营（可选）
                </label>
                <select
                  value={pushBootcampId}
                  onChange={(e) => setPushBootcampId(e.target.value)}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  <option value="">不按集训营推送</option>
                  {bootcamps.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5 flex items-center justify-between gap-2">
                <div>
                  <div className="font-semibold text-slate-800 dark:text-slate-100">
                    定向推送给指定学生
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5 tabular-nums">
                    已选 {pushStudentIds.length} 名学生
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setStudentPickerOpen(true)}
                  className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 font-semibold inline-flex items-center gap-1.5"
                >
                  <Users className="w-3.5 h-3.5 text-blue-600" />
                  挑选学生
                </button>
              </div>

              {publishError && (
                <div className="text-red-600 bg-red-50 dark:bg-red-950/40 px-3 py-2 rounded-lg">
                  {publishError}
                </div>
              )}
            </div>

            <div className="px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPublishExamTarget(null)}
                className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={publishing}
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Send className="w-3.5 h-3.5" />
                {publishing ? '推送中...' : '确认推送'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Reusable Student Pool Picker for Targeted Push */}
      <StudentPoolPickerModal
        open={studentPickerOpen}
        title="挑选要推送考卷的学生"
        onClose={() => setStudentPickerOpen(false)}
        onConfirm={async (ids) => {
          setPushStudentIds((prev) => Array.from(new Set([...prev, ...ids])));
          setStudentPickerOpen(false);
        }}
      />

      {/* ===================================================================== */}
      {/* Manual Exam / Targeted Assignment Modal                               */}
      {/* ===================================================================== */}
      {modalMode && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4">
          <form
            onSubmit={handleSubmitModal}
            className="w-full max-w-4xl max-h-[88vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated flex flex-col overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between shrink-0">
              <span className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                {modalMode === 'exam' ? (
                  <FileSpreadsheet className="w-4 h-4 text-blue-600" />
                ) : (
                  <ClipboardList className="w-4 h-4 text-blue-600" />
                )}
                {modalMode === 'exam' ? '手动自选组卷' : '布置靶向作业'}
              </span>
              <button
                type="button"
                onClick={() => setModalMode(null)}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <input
                  required
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder={modalMode === 'exam' ? '模考标题' : '作业标题'}
                  className="sm:col-span-2 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
                <select
                  value={formTrack}
                  onChange={(e) => setFormTrack(e.target.value)}
                  className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  {tracks.map((t) => (
                    <option key={t.code} value={t.code}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </div>

              {modalMode === 'assignment' ? (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <select
                    required
                    value={formClassId}
                    onChange={(e) => setFormClassId(e.target.value)}
                    className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    <option value="">选择目标班级</option>
                    {classes.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} ({c.student_count}人)
                      </option>
                    ))}
                  </select>
                  <input
                    value={formDesc}
                    onChange={(e) => setFormDesc(e.target.value)}
                    placeholder="作业说明（可选）"
                    className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  />
                  <input
                    type="datetime-local"
                    value={formDueAt}
                    onChange={(e) => setFormDueAt(e.target.value)}
                    className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  />
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-4">
                  <label className="inline-flex items-center gap-2">
                    <span className="text-slate-500">考试时长</span>
                    <input
                      type="number"
                      min={15}
                      max={360}
                      value={formDuration}
                      onChange={(e) => setFormDuration(Number(e.target.value))}
                      className="w-20 h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                    />
                    <span className="text-slate-400">分钟</span>
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={formStrict}
                      onChange={(e) => setFormStrict(e.target.checked)}
                      className="rounded border-slate-300 text-blue-600"
                    />
                    <ShieldCheck className="w-3.5 h-3.5 text-blue-600" />
                    <span>开启桌面全屏防切屏 & 禁用 AI</span>
                  </label>
                </div>
              )}

              {/* Problem Picker */}
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
                <div className="p-3 border-b border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                      <input
                        value={pickerQuery}
                        onChange={(e) => setPickerQuery(e.target.value)}
                        placeholder="搜索题号或标题..."
                        className="h-8 w-48 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                      />
                    </div>
                    <select
                      value={pickerKind}
                      onChange={(e) => setPickerKind(e.target.value)}
                      className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                    >
                      <option value="">全部题型</option>
                      <option value="oi_objective">OI 客观题</option>
                      <option value="oi_code">OI 编程题</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => setPickerTrackOnly((v) => !v)}
                      className={`h-8 px-2.5 rounded-lg border font-medium ${
                        pickerTrackOnly
                          ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                          : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-500'
                      }`}
                    >
                      {pickerTrackOnly ? '仅当前赛段' : '全库抽题'}
                    </button>
                  </div>
                  <span className="text-slate-500 tabular-nums">
                    已选 <strong>{selectedBreakdown.total}</strong> 题（客观{' '}
                    {selectedBreakdown.objective} · 编程 {selectedBreakdown.code}）
                  </span>
                </div>

                {selectedOrder.length > 0 && (
                  <div className="px-3 py-2 border-b border-slate-100 dark:border-slate-800 flex flex-wrap gap-1.5">
                    {selectedOrder.map((id) => {
                      const p = selectedMap[id];
                      return (
                        <span
                          key={id}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-medium"
                        >
                          <span className="font-mono">{p?.pid}</span>
                          <span className="truncate max-w-[140px]">{p?.title}</span>
                          <button
                            type="button"
                            onClick={() => removeSelectedProblem(id)}
                            className="hover:text-red-500"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </span>
                      );
                    })}
                  </div>
                )}

                <div className="max-h-60 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
                  {pickerLoading ? (
                    <PageLoader compact />
                  ) : pickerProblems.length === 0 ? (
                    <div className="py-8 text-center text-slate-400">暂无匹配题目</div>
                  ) : (
                    pickerProblems.map((p) => {
                      const checked = Boolean(selectedMap[p.id]);
                      const km = KIND_META[p.kind];
                      return (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => toggleProblem(p)}
                          className={`w-full px-3.5 py-2 flex items-center justify-between gap-3 text-left hover:bg-slate-50 dark:hover:bg-slate-800/40 ${
                            checked ? 'bg-blue-50/40 dark:bg-blue-950/20' : ''
                          }`}
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            {checked ? (
                              <CheckSquare className="w-4 h-4 text-blue-600 shrink-0" />
                            ) : (
                              <Square className="w-4 h-4 text-slate-300 shrink-0" />
                            )}
                            <span className="font-mono text-slate-400 shrink-0">{p.pid}</span>
                            <span className="font-medium text-slate-800 dark:text-slate-100 truncate">
                              {p.title}
                            </span>
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            {km && (
                              <span className={`px-1.5 py-0.5 rounded text-[11px] font-semibold ${km.cls}`}>
                                {km.label}
                              </span>
                            )}
                            {p.difficulty_rating ? (
                              <span className="font-mono text-slate-500 tabular-nums">
                                R{p.difficulty_rating}
                              </span>
                            ) : null}
                          </div>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>

              {formError && (
                <div className="text-red-600 bg-red-50 dark:bg-red-950/40 px-3 py-2 rounded-lg">
                  {formError}
                </div>
              )}
            </div>

            <div className="px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setModalMode(null)}
                className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={formSaving}
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
              >
                {formSaving ? '提交中...' : modalMode === 'exam' ? '发布模考' : '布置作业'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default TeacherExamsPage;
