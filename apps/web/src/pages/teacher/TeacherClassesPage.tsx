import { ClassAttention } from '@/components/ClassAttention';
import React, { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Copy,
  ExternalLink,
  Link2,
  Plus,
  ShieldAlert,
  Trash2,
  Unlock,
  UserMinus,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CoachClassItem,
  CoachHeatmapResponse,
  CoachStudentDetail,
  ExamReadinessResponse,
  LearningPace,
  ParentReportLinkItem,
  RadarPoint,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { ExamReadinessCard } from '@/components/ExamReadinessCard';
import { StudentPoolPickerModal } from './StudentPoolPickerModal';

const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

type ExtendedStudentInfo = CoachStudentDetail['student'] & {
  oi_rating?: number;
  stage_label?: string;
  learning_pace?: LearningPace;
  assigned_track_code?: string | null;
};

type ExtendedCoachStudentDetail = CoachStudentDetail & {
  student: ExtendedStudentInfo;
  radar_5dim?: RadarPoint[];
};

type ExtendedHeatmapStudent = CoachHeatmapResponse['students'][number] & {
  oi_rating?: number;
  stage_label?: string;
};

const PACE_OPTIONS: Array<{ value: LearningPace; label: string }> = [
  { value: 'primary', label: '小学稳步' },
  { value: 'junior', label: '初中标准' },
  { value: 'senior', label: '高中提速' },
];

function heatCellClass(score: number): string {
  if (score <= 0) return 'bg-slate-100 text-slate-400 dark:bg-slate-800/70 dark:text-slate-500';
  if (score < 60) return 'bg-red-100 text-red-700 dark:bg-red-950/70 dark:text-red-300';
  if (score < 80) return 'bg-amber-100 text-amber-700 dark:bg-amber-950/70 dark:text-amber-300';
  return 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300';
}

function formatDateShort(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString('zh-CN');
}

export const TeacherClassesPage: React.FC = () => {
  const tracks = useWorkspaceStore((s) => s.tracks);
  const tracksLoaded = useWorkspaceStore((s) => s.tracksLoaded);
  const loadTracks = useWorkspaceStore((s) => s.loadTracks);

  const [classes, setClasses] = useState<CoachClassItem[]>([]);
  const [selectedClassId, setSelectedClassId] = useState('');
  const [selectedTrack, setSelectedTrack] = useState('');
  const [loadedHeatmap, setHeatmap] = useState<CoachHeatmapResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [heatmapLoading, setHeatmapLoading] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);

  const heatmap = loadedHeatmap?.class_info.id === selectedClassId ? loadedHeatmap : null;
  const classRequest = useRef(0);
  const heatmapRequest = useRef(0);
  const classView = useRef(0);
  const [membershipVersion, refreshMembership] = useState(0);

  // Create class modal
  const [createClassOpen, setCreateClassOpen] = useState(false);
  const [newClassName, setNewClassName] = useState('');
  const [newClassTrack, setNewClassTrack] = useState('oi_csp_j');
  const [creatingClass, setCreatingClass] = useState(false);
  const [createClassError, setCreateClassError] = useState<string | null>(null);

  // Student pool picker modal
  const [pickerOpen, setPickerOpen] = useState(false);

  // Remove student inline confirm
  const [confirmRemoveId, setConfirmRemoveId] = useState<string | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);

  // Student detail drawer
  const [studentId, setStudentId] = useState<string | null>(null);
  const [loadedStudent, setStudentDetail] = useState<ExtendedCoachStudentDetail | null>(null);
  const [studentReadiness, setStudentReadiness] = useState<ExamReadinessResponse | null>(null);
  const [studentLoading, setStudentLoading] = useState(false);
  const [drawerError, setDrawerError] = useState<string | null>(null);
  const [drawerNotice, setDrawerNotice] = useState<string | null>(null);

  const studentDetail = loadedStudent?.student.id === studentId ? loadedStudent : null;
  const drawerRequest = useRef(0);

  // Inline stage edit form
  const [stageTrack, setStageTrack] = useState('');
  const [stagePace, setStagePace] = useState<LearningPace>('junior');
  const [stageRating, setStageRating] = useState<string>('');
  const [stageSaving, setStageSaving] = useState(false);

  // Parent report links
  const [parentLinks, setParentLinks] = useState<ParentReportLinkItem[]>([]);
  const [linksLoading, setLinksLoading] = useState(false);
  const [creatingLink, setCreatingLink] = useState(false);
  const [revokingLinkId, setRevokingLinkId] = useState<string | null>(null);
  const [copiedLinkId, setCopiedLinkId] = useState<string | null>(null);

  // Unlock node
  const [unlockingNodeId, setUnlockingNodeId] = useState<string | null>(null);

  // Submission review
  const [reviewSubId, setReviewSubId] = useState<string | null>(null);
  const [reviewScore, setReviewScore] = useState('');
  const [reviewComment, setReviewComment] = useState('');
  const [reviewSaving, setReviewSaving] = useState(false);

  useEffect(() => {
    if (!tracksLoaded) {
      loadTracks().catch(() => {});
    }
  }, [tracksLoaded, loadTracks]);

  const fetchClasses = useCallback(async (preferredClassId?: string) => {
    const request = ++classRequest.current;
    setPageError(null);
    try {
      const list = await api.getCoachClasses();
      if (request !== classRequest.current) return;
      setClasses(list || []);
      if (list && list.length > 0) {
        const target =
          (preferredClassId && list.find((c) => c.id === preferredClassId)) ||
          list[0];
        setSelectedClassId((prev) => {
          if (preferredClassId) return target.id;
          if (prev && list.some((c) => c.id === prev)) return prev;
          return target.id;
        });
        setSelectedTrack((prev) => {
          if (preferredClassId) return target.track_code;
          return prev || target.track_code;
        });
      } else {
        setSelectedClassId('');
        setHeatmap(null);
      }
    } catch (err) {
      if (request === classRequest.current) setPageError(err instanceof ApiError ? err.message : '加载班级列表失败');
    }
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    fetchClasses().finally(() => {
      if (active) setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [fetchClasses]);

  const fetchHeatmap = useCallback(async (classId: string, trackCode?: string) => {
    const request = ++heatmapRequest.current;
    if (!classId) {
      setHeatmap(null);
      setHeatmapLoading(false);
      return;
    }
    setHeatmapLoading(true);
    setPageError(null);
    try {
      const res = await api.getClassHeatmap(classId, trackCode || undefined);
      if (request !== heatmapRequest.current) return;
      setHeatmap(res);
    } catch (err) {
      if (request !== heatmapRequest.current) return;
      setHeatmap(null);
      setPageError(err instanceof ApiError ? err.message : '加载班级学情矩阵失败');
    } finally {
      if (request === heatmapRequest.current) setHeatmapLoading(false);
    }
  }, []);

  // Invalidate requests before the next class is painted, even on A -> B -> A.
  useLayoutEffect(() => {
    setHeatmap(null);
    setStudentId(null);
    setConfirmRemoveId(null);
    void fetchHeatmap(selectedClassId, selectedTrack);
    return () => {
      ++classView.current;
      ++classRequest.current;
      ++heatmapRequest.current;
    };
  }, [selectedClassId, selectedTrack, fetchHeatmap]);

  const loadStudentDrawer = useCallback(async (id: string) => {
    const request = ++drawerRequest.current;
    setStudentLoading(true);
    setLinksLoading(true);
    setDrawerError(null);
    setDrawerNotice(null);
    setReviewSubId(null);
    try {
      const [detailRes, linksRes, readinessRes] = await Promise.all([
        api.getCoachStudent(id),
        api.getParentReportLinks(id).catch(() => [] as ParentReportLinkItem[]),
        api.getTeacherStudentExamReadiness(id).catch(() => null),
      ]);
      if (request !== drawerRequest.current) return;
      const ext = detailRes as ExtendedCoachStudentDetail;
      if (ext.student.id !== id) throw new Error('学生已切换');
      setStudentDetail(ext);
      setStudentReadiness(readinessRes);
      setStageTrack(
        ext.student.assigned_track_code || ext.student.target_track_code || 'oi_csp_j'
      );
      setStagePace(ext.student.learning_pace || 'junior');
      setStageRating(
        ext.student.oi_rating !== undefined ? String(ext.student.oi_rating) : ''
      );
      setParentLinks((linksRes || []).filter((l) => l.student_id === id && !l.revoked));
    } catch (err) {
      if (request !== drawerRequest.current) return;
      setStudentDetail(null);
      setDrawerError(err instanceof ApiError ? err.message : '加载学生详情失败');
    } finally {
      if (request === drawerRequest.current) {
        setStudentLoading(false);
        setLinksLoading(false);
      }
    }
  }, []);

  useLayoutEffect(() => {
    setStudentDetail(null);
    setStudentReadiness(null);
    setParentLinks([]);
    setDrawerError(null);
    setDrawerNotice(null);
    setReviewSubId(null);
    setReviewScore('');
    setReviewComment('');
    setReviewSaving(false);
    setStageSaving(false);
    setCreatingLink(false);
    setRevokingLinkId(null);
    setCopiedLinkId(null);
    setUnlockingNodeId(null);
    if (studentId) void loadStudentDrawer(studentId);
    return () => { ++drawerRequest.current; };
  }, [studentId, loadStudentDrawer]);

  const handleCreateClass = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newClassName.trim() || creatingClass) return;
    setCreatingClass(true);
    setCreateClassError(null);
    try {
      const created = await api.createCoachClass({
        name: newClassName.trim(),
        track_code: newClassTrack || tracks[0]?.code || 'oi_csp_j',
      });
      setCreateClassOpen(false);
      setNewClassName('');
      await fetchClasses(created.id);
    } catch (err) {
      setCreateClassError(err instanceof ApiError ? err.message : '新建班级失败');
    } finally {
      setCreatingClass(false);
    }
  };

  const handleAddStudentsBatch = async (ids: string[]) => {
    if (!selectedClassId || ids.length === 0) return;
    const view = classView.current;
    await api.addStudentsToClassBatch(selectedClassId, ids);
    if (classView.current !== view) return;
    refreshMembership(n => n + 1);
    await Promise.all([
      fetchClasses(),
      fetchHeatmap(selectedClassId, selectedTrack),
    ]);
  };

  const handleRemoveStudent = async (userId: string) => {
    if (!selectedClassId || removingId) return;
    setRemovingId(userId);
    setPageError(null);
    const view = classView.current;
    try {
      await api.removeStudentFromClass(selectedClassId, userId);
      if (classView.current !== view) return;
      ++heatmapRequest.current;
      refreshMembership(n => n + 1);
      setHeatmap(null);
      setConfirmRemoveId(null);
      if (studentId === userId) setStudentId(null);
      await Promise.all([
        fetchClasses(),
        fetchHeatmap(selectedClassId, selectedTrack),
      ]);
    } catch (err) {
      if (view === classView.current) setPageError(err instanceof ApiError ? err.message : '移出学生失败');
    } finally {
      setRemovingId(null);
    }
  };

  const handleUpdateStage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!studentDetail) return;
    const request = drawerRequest.current;
    if (!studentId || stageSaving) return;
    setStageSaving(true);
    setDrawerError(null);
    setDrawerNotice(null);
    try {
      const parsedRating = stageRating.trim() !== '' ? Number(stageRating) : null;
      const res = await api.updateStudentStage(studentId, {
        assigned_track_code: stageTrack || undefined,
        learning_pace: stagePace,
        oi_rating: parsedRating !== null && !Number.isNaN(parsedRating) ? parsedRating : null,
      });
      if (request !== drawerRequest.current) return;
      setStudentDetail((prev) =>
        prev
          ? {
              ...prev,
              student: {
                ...prev.student,
                assigned_track_code: res.assigned_track_code,
                target_track_code: res.assigned_track_code,
                oi_rating: res.oi_rating,
                stage_label: res.stage_label,
                learning_pace: stagePace,
              },
            }
          : prev
      );
      setDrawerNotice(`已更新目标赛段 · ${res.stage_label} (R${res.oi_rating})`);
      if (selectedClassId) {
        fetchHeatmap(selectedClassId, selectedTrack);
      }
    } catch (err) {
      if (request !== drawerRequest.current) return;
      setDrawerError(err instanceof ApiError ? err.message : '更新目标赛段失败');
    } finally {
      if (request === drawerRequest.current) setStageSaving(false);
    }
  };

  const handleCreateParentLink = async () => {
    if (!studentDetail) return;
    const request = drawerRequest.current;
    if (!studentId || creatingLink) return;
    setCreatingLink(true);
    setDrawerError(null);
    try {
      const created = await api.createParentReportLink(studentId, 30);
      if (request !== drawerRequest.current || created.student_id !== studentId) return;
      setParentLinks((prev) => [created, ...prev.filter((l) => l.id !== created.id)]);
    } catch (err) {
      if (request !== drawerRequest.current) return;
      setDrawerError(err instanceof ApiError ? err.message : '生成家长学情链接失败');
    } finally {
      if (request === drawerRequest.current) setCreatingLink(false);
    }
  };

  const handleRevokeParentLink = async (linkId: string) => {
    if (!studentDetail) return;
    const request = drawerRequest.current;
    if (revokingLinkId) return;
    setRevokingLinkId(linkId);
    setDrawerError(null);
    try {
      await api.revokeParentReportLink(linkId);
      if (request !== drawerRequest.current) return;
      setParentLinks((prev) => prev.filter((l) => l.id !== linkId));
    } catch (err) {
      if (request !== drawerRequest.current) return;
      setDrawerError(err instanceof ApiError ? err.message : '撤销链接失败');
    } finally {
      if (request === drawerRequest.current) setRevokingLinkId(null);
    }
  };

  const handleCopyParentUrl = async (linkId: string, fullUrl: string) => {
    if (!studentDetail) return;
    const request = drawerRequest.current;
    try {
      await navigator.clipboard.writeText(fullUrl);
      if (request !== drawerRequest.current) return;
      setCopiedLinkId(linkId);
      window.setTimeout(() => {
        if (request === drawerRequest.current) setCopiedLinkId(id => id === linkId ? null : id);
      }, 1600);
    } catch {
      if (request !== drawerRequest.current) return;
      setDrawerError('复制失败，请手动选中链接复制');
    }
  };

  const handleCoachUnlock = async (nodeId: string, nodeTitle: string) => {
    if (!studentDetail) return;
    const request = drawerRequest.current;
    if (!studentId || unlockingNodeId) return;
    setUnlockingNodeId(nodeId);
    setDrawerError(null);
    setDrawerNotice(null);
    try {
      await api.coachUnlockNode(studentId, nodeId, '教练一键放行');
      if (request !== drawerRequest.current) return;
      setDrawerNotice(`已解锁「${nodeTitle}」`);
    } catch (err) {
      if (request !== drawerRequest.current) return;
      setDrawerError(err instanceof ApiError ? err.message : '解锁节点失败');
    } finally {
      if (request === drawerRequest.current) setUnlockingNodeId(null);
    }
  };

  const handleReviewSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!studentDetail) return;
    const request = drawerRequest.current;
    if (!reviewSubId || !reviewComment.trim() || reviewSaving) return;
    setReviewSaving(true);
    setDrawerError(null);
    try {
      await api.reviewSubmission(reviewSubId, {
        override_score: reviewScore.trim() !== '' ? Number(reviewScore) : undefined,
        coach_comment: reviewComment.trim(),
      });
      if (request !== drawerRequest.current) return;
      setReviewSubId(null);
      setReviewScore('');
      setReviewComment('');
      if (studentId) {
        const refreshed = (await api.getCoachStudent(studentId)) as ExtendedCoachStudentDetail;
        if (request !== drawerRequest.current || refreshed.student.id !== studentId) return;
        setStudentDetail(refreshed);
        setDrawerNotice('提交批改已保存');
      }
    } catch (err) {
      if (request !== drawerRequest.current) return;
      setDrawerError(err instanceof ApiError ? err.message : '保存批改失败');
    } finally {
      if (request === drawerRequest.current) setReviewSaving(false);
    }
  };

  if (loading) return <PageLoader />;

  const selectedClass = classes.find((c) => c.id === selectedClassId) || null;
  const isOiClass = selectedClass?.track_code?.startsWith('oi');
  const drawerNodes =
    heatmap && heatmap.nodes.length > 0
      ? heatmap.nodes.map((n) => {
          const row = studentDetail?.mastery.find((m) => m.node_id === n.id);
          return {
            id: n.id,
            title: n.title,
            score: Math.round(row?.mastery_score ?? 0),
          };
        })
      : (studentDetail?.mastery || []).map((m) => ({
          id: m.node_id,
          title: m.node_title,
          score: Math.round(m.mastery_score ?? 0),
        }));

  return (
    <div className="max-w-[1440px] w-full mx-auto px-6 py-6 space-y-5">
      {/* Top Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-2 pr-2">
            <Users className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            <h1 className="text-base font-bold text-slate-900 dark:text-white">我的班级</h1>
          </div>

          <select
            aria-label="选择班级"
            value={selectedClassId}
            onChange={(e) => {
              const cls = classes.find((c) => c.id === e.target.value);
              setSelectedClassId(e.target.value);
              setConfirmRemoveId(null);
              if (cls) setSelectedTrack(cls.track_code);
            }}
            className="h-9 min-w-[180px] px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold text-slate-800 dark:text-slate-100 focus:outline-none focus:border-blue-500"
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

          <select
            aria-label="筛选赛段"
            value={selectedTrack}
            onChange={(e) => setSelectedTrack(e.target.value)}
            className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200 focus:outline-none focus:border-blue-500"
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

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setNewClassName('');
              setNewClassTrack(selectedTrack || tracks[0]?.code || 'oi_csp_j');
              setCreateClassError(null);
              setCreateClassOpen(true);
            }}
            className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            新建班级
          </button>

          <button
            type="button"
            disabled={!selectedClassId}
            onClick={() => setPickerOpen(true)}
            className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-45 text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm transition-colors"
          >
            <UserPlus className="w-3.5 h-3.5" />
            挑选学生
          </button>
        </div>
      </div>

      {pageError && (
        <div className="rounded-xl border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 text-xs text-red-700 dark:text-red-300 flex items-center justify-between gap-2">
          <span>{pageError}</span>
          <button
            type="button"
            onClick={() => setPageError(null)}
            className="text-red-500 hover:text-red-700"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {selectedClassId && isOiClass &&
        <ClassAttention key={selectedClassId + ':' + membershipVersion} id={selectedClassId} inspect={setStudentId} />}

      {/* Class Mastery Heatmap Matrix */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              {selectedClass ? `${selectedClass.name} · 知识点掌握矩阵` : '班级知识点掌握矩阵'}
            </h2>
            {heatmap && (
              <span className="text-xs text-slate-400 tabular-nums">
                {heatmap.students.length} 人 · {heatmap.nodes.length} 节点
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-500 dark:text-slate-400">
            {isOiClass && <span>按本课程节数统计，横线表示暂无分数</span>}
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

        {heatmapLoading ? (
          <PageLoader compact />
        ) : !selectedClassId ? (
          <div className="py-16 text-center space-y-3">
            <div className="text-sm text-slate-400">尚未创建班级</div>
            <button
              type="button"
              onClick={() => setCreateClassOpen(true)}
              className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <Plus className="w-3.5 h-3.5" />
              新建第一个班级
            </button>
          </div>
        ) : !heatmap || heatmap.students.length === 0 ? (
          <div className="py-16 text-center space-y-3">
            <div className="text-sm text-slate-400">当前班级暂无学生</div>
            <button
              type="button"
              onClick={() => setPickerOpen(true)}
              className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <UserPlus className="w-3.5 h-3.5" />
              挑选学生入班
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 text-slate-500">
                  <th className="py-2.5 pl-5 pr-3 sticky left-0 bg-slate-50 dark:bg-slate-900 z-10 min-w-[190px]">
                    学生
                  </th>
                  <th className="py-2.5 px-3 text-center min-w-[82px]">{isOiClass ? '已掌握' : '均分'}</th>
                  <th className="py-2.5 px-3 text-center min-w-[82px]">{isOiClass ? '有记录' : '已解'}</th>
                  {heatmap.nodes.map((node) => (
                    <th
                      key={node.id}
                      className="py-2.5 px-2 text-center font-medium min-w-[96px]"
                      title={`${node.code} · ${node.title}`}
                    >
                      <div className="truncate max-w-[100px] mx-auto">{node.title}</div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {(heatmap.students as ExtendedHeatmapStudent[]).map((stu) => {
                  const isConfirming = confirmRemoveId === stu.user_id;
                  const values = heatmap.nodes.map(n => stu.scores?.[n.id] ?? 0);
                  return (
                    <tr
                      key={stu.user_id}
                      onClick={() => setStudentId(stu.user_id)}
                      className="group hover:bg-blue-50/40 dark:hover:bg-blue-950/20 cursor-pointer transition-colors"
                    >
                      <td className="py-2.5 pl-5 pr-3 sticky left-0 bg-white dark:bg-slate-900 group-hover:bg-blue-50/40 dark:group-hover:bg-slate-800/80 font-medium text-slate-900 dark:text-slate-100">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <span
                              className={`w-2 h-2 rounded-full shrink-0 ${
                                isOiClass ? 'hidden' : stu.risk_level === 'high'
                                  ? 'bg-red-500'
                                  : stu.risk_level === 'medium'
                                  ? 'bg-amber-500'
                                  : 'bg-emerald-500'
                              }`}
                            />
                            <div className="min-w-0">
                              <div className="truncate">{stu.display_name}</div>
                              {stu.oi_rating ? (
                                <div className="text-[10px] font-mono text-slate-400">
                                  R{stu.oi_rating}
                                </div>
                              ) : null}
                            </div>
                          </div>

                          <div
                            className="shrink-0 flex items-center gap-1"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {isConfirming ? (
                              <>
                                <button
                                  type="button"
                                  disabled={removingId === stu.user_id}
                                  onClick={() => handleRemoveStudent(stu.user_id)}
                                  className="px-1.5 py-0.5 rounded bg-red-600 text-white text-[10px] font-semibold hover:bg-red-700"
                                >
                                  {removingId === stu.user_id ? '...' : '移出'}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setConfirmRemoveId(null)}
                                  className="px-1 py-0.5 rounded text-slate-400 hover:text-slate-700 text-[10px]"
                                >
                                  取消
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                onClick={() => setConfirmRemoveId(stu.user_id)}
                                className="p-1 rounded text-slate-300 dark:text-slate-600 opacity-0 group-hover:opacity-100 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950/40 transition-all"
                                title="从班级移出"
                                aria-label={`移出 ${stu.display_name}`}
                              >
                                <UserMinus className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-center font-semibold tabular-nums text-slate-800 dark:text-slate-100">
                        {isOiClass ? values.filter(v => v >= 80).length : Math.round(stu.avg_mastery) + '%'}
                      </td>
                      <td className="py-2.5 px-3 text-center text-slate-500 tabular-nums">
                        {isOiClass ? values.filter(v => v > 0).length : stu.solved_count}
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
                              {isOiClass && !val ? '—' : val}
                            </span>
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Student Detail Drilldown Drawer */}
      {studentId && (
        <div className="fixed inset-0 z-50 bg-slate-950/35 flex justify-end">
          <div className="w-full max-w-[600px] h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-elevated flex flex-col">
            {/* Drawer Header */}
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
                    {studentDetail?.student.display_name || '学生详情'}
                  </span>
                  {studentDetail?.student.stage_label && (
                    <span className="px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 text-[11px] font-semibold shrink-0">
                      {studentDetail.student.stage_label}
                    </span>
                  )}
                  {studentDetail?.student.oi_rating !== undefined && (
                    <span className="font-mono text-xs font-bold text-slate-700 dark:text-slate-200 tabular-nums shrink-0">
                      R{studentDetail.student.oi_rating}
                    </span>
                  )}
                </div>
                {studentDetail && (
                  <div className="text-xs text-slate-400 mt-0.5">
                    @{studentDetail.student.username} · 未订正错题{' '}
                    {studentDetail.mistakes_open_count}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => setStudentId(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
                aria-label="关闭抽屉"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Drawer Body */}
            <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
              {studentLoading ? (
                <PageLoader compact />
              ) : !studentDetail ? (
                <div className="py-12 text-center text-slate-400">
                  {drawerError || '暂无学生详情'}
                </div>
              ) : (
                <>
                  {drawerError && (
                    <div className="px-3.5 py-2.5 rounded-lg bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 text-red-700 dark:text-red-300">
                      {drawerError}
                    </div>
                  )}
                  {drawerNotice && (
                    <div className="px-3.5 py-2.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900 text-emerald-700 dark:text-emerald-300 font-medium">
                      {drawerNotice}
                    </div>
                  )}

                  {/* Real-Time Competition Exam Readiness */}
                  {studentReadiness && (
                    <ExamReadinessCard data={studentReadiness} compact readOnly />
                  )}

                  {/* 5-Dim Radar Chart (if available) */}
                  {studentDetail.radar_5dim && studentDetail.radar_5dim.length >= 3 && (
                    <div className="rounded-xl border border-slate-200/80 dark:border-slate-800 p-3.5">
                      <div className="font-semibold text-slate-600 dark:text-slate-300 mb-1">
                        五维能力画像
                      </div>
                      <Suspense fallback={<PageLoader compact />}>
                        <MasteryRadarChart data={studentDetail.radar_5dim} height={210} />
                      </Suspense>
                    </div>
                  )}

                  {/* Inline Target Stage Form */}
                  <form
                    onSubmit={handleUpdateStage}
                    className="rounded-xl border border-slate-200/80 dark:border-slate-800 p-4 space-y-3"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800 dark:text-slate-100">
                        调整目标赛段
                      </span>
                      <button
                        type="submit"
                        disabled={stageSaving}
                        className="h-7 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold transition-colors"
                      >
                        {stageSaving ? '保存中...' : '保存调整'}
                      </button>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                      <div>
                        <label className="block text-[11px] text-slate-400 mb-1">目标赛段</label>
                        <select
                          value={stageTrack}
                          onChange={(e) => setStageTrack(e.target.value)}
                          className="w-full h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100"
                        >
                          {!tracks.some((t) => t.code === 'oi_cpp_0') && (
                            <option value="oi_cpp_0">Phase 0 · 零基础启蒙</option>
                          )}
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

                      <div>
                        <label className="block text-[11px] text-slate-400 mb-1">学习节奏</label>
                        <select
                          value={stagePace}
                          onChange={(e) => setStagePace(e.target.value as LearningPace)}
                          className="w-full h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100"
                        >
                          {PACE_OPTIONS.map((p) => (
                            <option key={p.value} value={p.value}>
                              {p.label}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="block text-[11px] text-slate-400 mb-1">OI Rating</label>
                        <input
                          type="number"
                          min={400}
                          max={3000}
                          step={50}
                          value={stageRating}
                          onChange={(e) => setStageRating(e.target.value)}
                          placeholder="如 1000"
                          className="w-full h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-slate-800 dark:text-slate-100"
                        />
                      </div>
                    </div>
                  </form>

                  {/* Parent Read-Only Report Links */}
                  <div className="rounded-xl border border-slate-200/80 dark:border-slate-800 p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-800 dark:text-slate-100 inline-flex items-center gap-1.5">
                        <Link2 className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                        家长只读学情报告链接
                      </span>
                      <button
                        type="button"
                        disabled={creatingLink}
                        onClick={handleCreateParentLink}
                        className="h-7 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold inline-flex items-center gap-1"
                      >
                        <Plus className="w-3 h-3" />
                        {creatingLink ? '生成中...' : '生成家长学情链接'}
                      </button>
                    </div>

                    {linksLoading ? (
                      <div className="text-slate-400 py-2">加载链接中...</div>
                    ) : parentLinks.length === 0 ? (
                      <div className="text-slate-400 py-1">暂无有效分享链接</div>
                    ) : (
                      <div className="space-y-2">
                        {parentLinks.map((link) => {
                          const fullUrl = `${window.location.origin}${link.share_path}`;
                          const isCopied = copiedLinkId === link.id;
                          return (
                            <div
                              key={link.id}
                              className="rounded-lg bg-slate-50/80 dark:bg-slate-950 border border-slate-200/80 dark:border-slate-800 p-2.5 space-y-2"
                            >
                              <div className="font-mono text-[11px] text-slate-700 dark:text-slate-200 break-all select-all">
                                {fullUrl}
                              </div>
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="text-[11px] text-slate-400 tabular-nums">
                                  有效期至 {formatDateShort(link.expires_at)}
                                </span>
                                <div className="flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    onClick={() => handleCopyParentUrl(link.id, fullUrl)}
                                    className="h-6 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                                  >
                                    {isCopied ? (
                                      <Check className="w-3 h-3 text-emerald-500" />
                                    ) : (
                                      <Copy className="w-3 h-3" />
                                    )}
                                    {isCopied ? '已复制' : '复制'}
                                  </button>
                                  <a
                                    href={fullUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="h-6 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                                  >
                                    <ExternalLink className="w-3 h-3" />
                                    打开
                                  </a>
                                  <button
                                    type="button"
                                    disabled={revokingLinkId === link.id}
                                    onClick={() => handleRevokeParentLink(link.id)}
                                    className="h-6 px-2 rounded border border-red-200 dark:border-red-900/70 text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40 inline-flex items-center gap-1"
                                  >
                                    <Trash2 className="w-3 h-3" />
                                    撤销
                                  </button>
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* Knowledge Mastery Chips + 1-Click Unlock */}
                  {drawerNodes.length > 0 && (
                    <div>
                      <h3 className="font-semibold text-slate-600 dark:text-slate-300 mb-2 flex items-center gap-1.5">
                        <Unlock className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                        知识点掌握与一键解锁 ({drawerNodes.length})
                      </h3>
                      <div className="max-h-60 overflow-y-auto pr-1 grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {drawerNodes.map((n) => (
                          <div
                            key={n.id}
                            className="rounded-lg border border-slate-200/80 dark:border-slate-800 px-3 py-2 flex items-center justify-between gap-2"
                          >
                            <div className="min-w-0">
                              <div className="font-medium text-slate-800 dark:text-slate-100 truncate">
                                {n.title}
                              </div>
                              <div className="mt-0.5 flex items-center gap-1.5">
                                <span
                                  className={`px-1.5 py-0.5 rounded text-[10px] font-semibold tabular-nums ${heatCellClass(
                                    n.score
                                  )}`}
                                >
                                  {n.score}%
                                </span>
                              </div>
                            </div>
                            <button
                              type="button"
                              disabled={unlockingNodeId === n.id}
                              onClick={() => handleCoachUnlock(n.id, n.title)}
                              className="h-6 px-2.5 rounded border border-blue-200 dark:border-blue-800 text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950/40 text-[11px] font-semibold shrink-0 disabled:opacity-50"
                            >
                              {unlockingNodeId === n.id ? '...' : '解锁'}
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Recent Submissions + Inline Review */}
                  <div>
                    <h3 className="font-semibold text-slate-600 dark:text-slate-300 mb-2">
                      最近提交与批改评分
                    </h3>
                    {studentDetail.recent_submissions.length === 0 ? (
                      <div className="text-slate-400">暂无提交记录</div>
                    ) : (
                      <div className="space-y-2">
                        {studentDetail.recent_submissions.map((sub) => {
                          const existingComment =
                            sub.coach_comment || sub.details?.coach_comment || '';
                          return (
                            <div
                              key={sub.id}
                              className="rounded-lg border border-slate-200/80 dark:border-slate-800 p-3 space-y-2"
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
                                      if (reviewSubId === sub.id) {
                                        setReviewSubId(null);
                                      } else {
                                        setReviewSubId(sub.id);
                                        setReviewScore(String(sub.score));
                                        setReviewComment(existingComment);
                                      }
                                    }}
                                    className="text-blue-600 dark:text-blue-400 font-semibold hover:underline"
                                  >
                                    批改/评分
                                  </button>
                                </div>
                              </div>

                              {existingComment && reviewSubId !== sub.id && (
                                <div className="text-[11px] text-slate-500 dark:text-slate-400">
                                  评语：{existingComment}
                                </div>
                              )}

                              {reviewSubId === sub.id && (
                                <form
                                  onSubmit={handleReviewSubmit}
                                  className="pt-2 border-t border-slate-100 dark:border-slate-800 space-y-2"
                                >
                                  <div className="flex items-center gap-2">
                                    <input
                                      type="number"
                                      min={0}
                                      max={sub.max_score || 100}
                                      value={reviewScore}
                                      onChange={(e) => setReviewScore(e.target.value)}
                                      placeholder="分数"
                                      className="w-20 h-8 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                                    />
                                    <input
                                      type="text"
                                      required
                                      value={reviewComment}
                                      onChange={(e) => setReviewComment(e.target.value)}
                                      placeholder="输入批改评语"
                                      className="flex-1 h-8 px-2.5 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                                    />
                                    <button
                                      type="submit"
                                      disabled={reviewSaving}
                                      className="h-8 px-3 rounded bg-blue-600 hover:bg-blue-700 text-white font-semibold disabled:opacity-50"
                                    >
                                      {reviewSaving ? '...' : '保存'}
                                    </button>
                                  </div>
                                </form>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* Exam Attempts & Focus-Loss Violation Logs */}
                  <div>
                    <h3 className="font-semibold text-slate-600 dark:text-slate-300 mb-2 flex items-center gap-1.5">
                      <ShieldAlert className="w-3.5 h-3.5 text-slate-500" />
                      模考记录与切屏审计
                    </h3>
                    {studentDetail.exam_attempts.length === 0 ? (
                      <div className="text-slate-400">暂无模考记录</div>
                    ) : (
                      <div className="space-y-2.5">
                        {studentDetail.exam_attempts.map((ex) => (
                          <div
                            key={ex.attempt_id}
                            className="rounded-lg border border-slate-200/80 dark:border-slate-800 p-3 space-y-2"
                          >
                            <div className="flex items-center justify-between gap-2">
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
                                    ? 'text-red-600 dark:text-red-400 font-semibold inline-flex items-center gap-1'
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
                                    className="flex items-center justify-between gap-2 text-[11px] text-red-600 dark:text-red-400"
                                  >
                                    <span className="truncate">
                                      {ev.event_type} · {ev.detail}
                                    </span>
                                    <span className="tabular-nums text-slate-400 shrink-0">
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
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Create Class Modal */}
      {createClassOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 flex items-center justify-center p-4">
          <form
            onSubmit={handleCreateClass}
            className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <span className="text-sm font-bold text-slate-900 dark:text-white">新建班级</span>
              <button
                type="button"
                onClick={() => setCreateClassOpen(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-4 text-xs">
              <div>
                <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1.5">
                  班级名称
                </label>
                <input
                  type="text"
                  required
                  value={newClassName}
                  onChange={(e) => setNewClassName(e.target.value)}
                  placeholder="如：2026 秋季 CSP-J 冲刺 1 班"
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-600 dark:text-slate-300 mb-1.5">
                  默认赛道
                </label>
                <select
                  value={newClassTrack}
                  onChange={(e) => setNewClassTrack(e.target.value)}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-blue-500"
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
              {createClassError && <div className="text-red-600">{createClassError}</div>}
            </div>
            <div className="px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setCreateClassOpen(false)}
                className="h-8 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs text-slate-600 dark:text-slate-300"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={creatingClass || !newClassName.trim()}
                className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
              >
                {creatingClass ? '创建中...' : '确认创建'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Student Pool Picker Modal */}
      <StudentPoolPickerModal
        open={pickerOpen}
        title={selectedClass ? `挑选学生加入「${selectedClass.name}」` : '挑选学生加入班级'}
        excludeClassId={selectedClassId || undefined}
        onClose={() => setPickerOpen(false)}
        onConfirm={handleAddStudentsBatch}
      />
    </div>
  );
};

export default TeacherClassesPage;
