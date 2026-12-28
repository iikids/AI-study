import React, { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  Clapperboard,
  Download,
  Edit3,
  Eye,
  Film,
  Layers,
  Loader2,
  Presentation,
  Save,
  Search,
  Sparkles,
  Upload,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  Curriculum68Node,
  Curriculum68Response,
  LessonDetail,
  TeacherExportMp4Job,
} from '@/types/api';
import type { V5SlideLesson, VibeLessonVideo } from '@/types/v5';
import { PageLoader } from '@/components/ui/PageLoader';
import { WebSlideViewer, parseSlidesMarkdown } from '@/components/WebSlideViewer';
import { GoldenExampleCard } from '@/components/GoldenExampleCard';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const RichSlideViewer = lazy(() => import('@/components/RichSlideViewer'));
const VibeVideoPlayer = lazy(() => import('@/components/VibeVideoPlayer'));

type StudioTab = 'slides' | 'vibe' | 'lecture' | 'edit';

export const TeacherCoursewarePage: React.FC = () => {
  const [curriculum, setCurriculum] = useState<Curriculum68Response | null>(null);
  const [treeLoading, setTreeLoading] = useState(true);
  const [treeError, setTreeError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState('');
  const [phaseFilter, setPhaseFilter] = useState<number | null>(null);
  const [collapsedPhases, setCollapsedPhases] = useState<Record<number, boolean>>({});

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [lesson, setLesson] = useState<LessonDetail | null>(null);
  const [lessonLoading, setLessonLoading] = useState(false);

  const [studioTab, setStudioTab] = useState<StudioTab>('slides');
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Batch build 68 PPTX
  const [batchBuilding, setBatchBuilding] = useState(false);

  // Upload & Download PPTX + Async 1080p MP4 Export
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploadingPptx, setUploadingPptx] = useState(false);
  const [downloadingPptx, setDownloadingPptx] = useState(false);
  const [exportJob, setExportJob] = useState<TeacherExportMp4Job | null>(null);
  const [exportStarting, setExportStarting] = useState(false);
  const autoDownloadedJobRef = useRef<string | null>(null);

  // AI Generate / Redo PPT modal
  const [aiModalOpen, setAiModalOpen] = useState(false);
  const [aiFocusNotes, setAiFocusNotes] = useState('');
  const [aiTargetSlides, setAiTargetSlides] = useState(12);
  const [aiRebuildKnowledge, setAiRebuildKnowledge] = useState(true);
  const [aiGenerating, setAiGenerating] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);

  // Online Editor state
  const [editTitle, setEditTitle] = useState('');
  const [editSlidesMd, setEditSlidesMd] = useState('');
  const [previewSlidesMd, setPreviewSlidesMd] = useState('');
  const [editKnowledgeMd, setEditKnowledgeMd] = useState('');
  const [knowledgePreview, setKnowledgePreview] = useState(false);
  const [savingLesson, setSavingLesson] = useState(false);

  const loadCurriculum = useCallback(async (keepSelection = true) => {
    setTreeError(null);
    try {
      const res = await api.getTeacherCurriculum68();
      setCurriculum(res);
      const flatNodes = (res.phases || []).flatMap((p) => p.nodes || []);
      setSelectedNodeId((prev) => {
        if (keepSelection && prev && flatNodes.some((n) => n.id === prev)) {
          return prev;
        }
        const preferred =
          (res.current_node_id && flatNodes.find((n) => n.id === res.current_node_id)) ||
          flatNodes.find((n) => Boolean(n.lesson_id)) ||
          flatNodes[0];
        return preferred ? preferred.id : null;
      });
    } catch (err) {
      setTreeError(err instanceof ApiError ? err.message : '加载 68 节课程树失败');
    }
  }, []);

  useEffect(() => {
    let active = true;
    setTreeLoading(true);
    loadCurriculum(false).finally(() => {
      if (active) setTreeLoading(false);
    });
    return () => {
      active = false;
    };
  }, [loadCurriculum]);

  const allNodes = useMemo(
    () => (curriculum?.phases || []).flatMap((p) => p.nodes || []),
    [curriculum]
  );

  const selectedNode: Curriculum68Node | null = useMemo(
    () => allNodes.find((n) => n.id === selectedNodeId) || null,
    [allNodes, selectedNodeId]
  );

  const syncEditorFromLesson = useCallback((l: LessonDetail | null) => {
    const nextSlides = l?.slides_md || '';
    setEditTitle(l?.title || '');
    setEditSlidesMd(nextSlides);
    setPreviewSlidesMd(nextSlides);
    setEditKnowledgeMd(l?.knowledge_md || l?.content_md || '');
  }, []);

  const loadSelectedLesson = useCallback(
    async (lessonId: string | null) => {
      if (!lessonId) {
        setLesson(null);
        syncEditorFromLesson(null);
        return;
      }
      setLessonLoading(true);
      setActionError(null);
      try {
        const detail = await api.getLesson(lessonId);
        setLesson(detail);
        syncEditorFromLesson(detail);
      } catch (err) {
        setLesson(null);
        setActionError(err instanceof ApiError ? err.message : '加载课件内容失败');
      } finally {
        setLessonLoading(false);
      }
    },
    [syncEditorFromLesson]
  );

  useEffect(() => {
    setActionNotice(null);
    setExportJob(null);
    loadSelectedLesson(selectedNode?.lesson_id || null);
  }, [selectedNode?.lesson_id, loadSelectedLesson]);

  // Poll active async 1080p MP4 export job until completed/failed
  useEffect(() => {
    if (!exportJob || (exportJob.status !== 'queued' && exportJob.status !== 'rendering')) {
      return;
    }
    let cancelled = false;
    const timer = window.setInterval(async () => {
      try {
        const updated = await api.getTeacherExportMp4Job(exportJob.job_id);
        if (cancelled) return;
        setExportJob(updated);
        if (updated.status === 'completed') {
          window.clearInterval(timer);
          if (autoDownloadedJobRef.current !== updated.job_id) {
            autoDownloadedJobRef.current = updated.job_id;
            const filename = `${updated.node_code || 'vibe_lesson'}_1080p.mp4`;
            setActionNotice(
              `1080p 视频已就绪${updated.cached ? '（命中缓存秒下）' : ''}，正在下载 ${filename}`
            );
            void api.downloadTeacherExportMp4(updated.job_id, filename).catch((e) => {
              setActionError(e instanceof ApiError ? e.message : '视频下载失败');
            });
          }
        } else if (updated.status === 'failed') {
          window.clearInterval(timer);
          setActionError(updated.error || '1080p 视频导出失败');
        }
      } catch (err) {
        if (!cancelled) {
          window.clearInterval(timer);
          setActionError(err instanceof ApiError ? err.message : '查询导出进度失败');
        }
      }
    }, 1200);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [exportJob]);

  const handleExportMp4 = async () => {
    if (!selectedNode || exportStarting) return;
    setExportStarting(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const job = await api.startTeacherExportMp4(selectedNode.id, {
        force_rebuild: false,
        include_narration: true,
      });
      setExportJob(job);
      if (job.status === 'completed') {
        autoDownloadedJobRef.current = job.job_id;
        const filename = `${job.node_code || selectedNode.code}_1080p.mp4`;
        setActionNotice(
          `1080p 视频已就绪${job.cached ? '（命中缓存秒下）' : ''}，正在下载 ${filename}`
        );
        await api.downloadTeacherExportMp4(job.job_id, filename);
      } else if (job.status === 'failed') {
        setActionError(job.error || '1080p 视频导出失败');
      }
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : '启动 1080p 视频导出失败');
    } finally {
      setExportStarting(false);
    }
  };

  // Smoothly debounce live slide preview while editing slides_md
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setPreviewSlidesMd(editSlidesMd);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [editSlidesMd]);

  const filteredPhases = useMemo(() => {
    if (!curriculum) return [];
    const q = searchQuery.trim().toLowerCase();
    return curriculum.phases
      .filter((p) => phaseFilter === null || p.phase === phaseFilter)
      .map((p) => ({
        ...p,
        nodes: (p.nodes || []).filter((n) => {
          if (!q) return true;
          return (
            n.title.toLowerCase().includes(q) ||
            n.code.toLowerCase().includes(q) ||
            (n.lesson_title || '').toLowerCase().includes(q)
          );
        }),
      }))
      .filter((p) => p.nodes.length > 0);
  }, [curriculum, phaseFilter, searchQuery]);

  const handleBatchBuildPptx = async () => {
    if (batchBuilding) return;
    setBatchBuilding(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await api.batchBuildPptx({ only_missing: false });
      setActionNotice(
        `批量构建完成：已生成 ${res.built_count} / ${res.total_lessons} 节 PPTX`
      );
      await loadCurriculum(true);
      if (selectedNode?.lesson_id) {
        await loadSelectedLesson(selectedNode.lesson_id);
      }
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : '批量生成 PPTX 失败');
    } finally {
      setBatchBuilding(false);
    }
  };

  const handleDownloadPptx = async () => {
    if (!lesson || downloadingPptx) return;
    setDownloadingPptx(true);
    setActionError(null);
    try {
      const prefix = selectedNode?.code ? `${selectedNode.code}_` : '';
      const safeTitle = (lesson.title || 'slides').replace(/[\\/:*?"<>|]/g, '_');
      await api.downloadLessonPptx(lesson.id, `${prefix}${safeTitle}.pptx`);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : '下载 PPTX 失败');
    } finally {
      setDownloadingPptx(false);
    }
  };

  const handleUploadFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !lesson || uploadingPptx) return;
    setUploadingPptx(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await api.uploadLessonPptx(lesson.id, file);
      setActionNotice(`已上传 PPTX（${res.slide_count} 页）`);
      await Promise.all([loadCurriculum(true), loadSelectedLesson(lesson.id)]);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : '上传 .pptx 失败');
    } finally {
      setUploadingPptx(false);
    }
  };

  const handleAiGeneratePpt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!lesson || aiGenerating) return;
    setAiGenerating(true);
    setAiError(null);
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await api.aiGenerateLessonPpt(lesson.id, {
        focus_notes: aiFocusNotes.trim(),
        target_slides: aiTargetSlides,
        rebuild_knowledge: aiRebuildKnowledge,
        rebuild_pptx: true,
      });
      setAiModalOpen(false);
      setActionNotice(`AI 已生成 ${res.slides_count} 页课件（${res.provider_used}）`);
      setLesson((prev) =>
        prev
          ? {
              ...prev,
              title: res.title || prev.title,
              slides_md: res.slides_md,
              knowledge_md: res.knowledge_md || prev.knowledge_md,
              has_pptx: true,
              pptx_download_url: res.pptx_download_url,
            }
          : prev
      );
      setEditTitle(res.title || lesson.title);
      setEditSlidesMd(res.slides_md || '');
      setPreviewSlidesMd(res.slides_md || '');
      if (res.knowledge_md) {
        setEditKnowledgeMd(res.knowledge_md);
      }
      await loadCurriculum(true);
    } catch (err) {
      setAiError(err instanceof ApiError ? err.message : 'AI 生成课件失败');
    } finally {
      setAiGenerating(false);
    }
  };

  const handleSaveLesson = async () => {
    if (!lesson || savingLesson) return;
    setSavingLesson(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await api.saveTeacherLesson(lesson.id, {
        title: editTitle.trim() || lesson.title,
        slides_md: editSlidesMd,
        knowledge_md: editKnowledgeMd,
        rebuild_pptx: true,
      });
      setLesson((prev) =>
        prev
          ? {
              ...prev,
              title: res.title,
              slides_md: editSlidesMd,
              knowledge_md: editKnowledgeMd,
              has_pptx: res.has_pptx,
              pptx_download_url: res.pptx_download_url,
            }
          : prev
      );
      setActionNotice(`已保存并重建 PPTX（${res.slides_count} 页）`);
      await loadCurriculum(true);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : '保存课件失败');
    } finally {
      setSavingLesson(false);
    }
  };

  const togglePhase = (phaseNum: number) => {
    setCollapsedPhases((prev) => ({ ...prev, [phaseNum]: !prev[phaseNum] }));
  };

  const editSlideCount = useMemo(() => parseSlidesMarkdown(editSlidesMd).length, [editSlidesMd]);
  const mainKnowledge = lesson?.knowledge_md?.trim() || lesson?.content_md || '';
  const richSlidesLesson: V5SlideLesson | null = useMemo(
    () => (lesson?.slides_json?.slides?.length ? lesson.slides_json : null),
    [lesson]
  );
  const vibeLesson: VibeLessonVideo | null = useMemo(() => {
    if (!lesson?.vibe_script_json?.scenes?.length) return null;
    return {
      ...lesson.vibe_script_json,
      audio_url: lesson.vibe_audio_url || lesson.vibe_script_json.audio_url || '',
      total_duration_ms:
        lesson.vibe_duration_ms || lesson.vibe_script_json.total_duration_ms || 0,
    };
  }, [lesson]);
  const isExportingMp4 =
    exportStarting ||
    exportJob?.status === 'queued' ||
    exportJob?.status === 'rendering';

  return (
    <div className="w-full h-screen flex overflow-hidden">
      {/* Left Persistent 6-Phase 68-Node Tree */}
      <aside className="w-72 shrink-0 h-full border-r border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col">
        <div className="p-3.5 border-b border-slate-100 dark:border-slate-800 space-y-2.5 shrink-0">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold text-slate-900 dark:text-white inline-flex items-center gap-1.5">
              <Layers className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
              68 节课程树
            </span>
            <span className="text-[11px] font-mono text-slate-400 tabular-nums">
              {curriculum?.total_nodes ?? 68} 节
            </span>
          </div>

          <button
            type="button"
            disabled={batchBuilding}
            onClick={handleBatchBuildPptx}
            className="w-full h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition-colors"
          >
            {batchBuilding ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Presentation className="w-3.5 h-3.5" />
            )}
            {batchBuilding ? '正在批量构建...' : '批量生成 68 节 PPTX'}
          </button>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜索节点编码或名称"
              className="w-full h-8 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950 text-xs text-slate-800 dark:text-slate-100 focus:outline-none focus:border-blue-500"
            />
          </div>

          <div className="flex items-center gap-1 flex-wrap">
            <button
              type="button"
              onClick={() => setPhaseFilter(null)}
              className={`px-2 py-0.5 rounded text-[11px] font-semibold transition-colors ${
                phaseFilter === null
                  ? 'bg-blue-600 text-white'
                  : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-slate-900'
              }`}
            >
              全
            </button>
            {[0, 1, 2, 3, 4, 5].map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setPhaseFilter(p)}
                className={`px-2 py-0.5 rounded text-[11px] font-semibold font-mono transition-colors ${
                  phaseFilter === p
                    ? 'bg-blue-600 text-white'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-slate-900'
                }`}
              >
                P{p}
              </button>
            ))}
          </div>
        </div>

        {/* Scrollable Phase Groups */}
        <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
          {treeLoading ? (
            <PageLoader compact />
          ) : treeError ? (
            <div className="p-3 text-xs text-red-600 dark:text-red-400">{treeError}</div>
          ) : filteredPhases.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-400">无匹配节点</div>
          ) : (
            filteredPhases.map((phaseGroup) => {
              const collapsed = Boolean(collapsedPhases[phaseGroup.phase]);
              return (
                <div key={phaseGroup.phase}>
                  <button
                    type="button"
                    onClick={() => togglePhase(phaseGroup.phase)}
                    className="w-full px-2 py-1.5 rounded-lg text-left hover:bg-slate-50 dark:hover:bg-slate-800/60 space-y-0.5"
                  >
                    <div className="flex items-center justify-between text-[11px] font-bold text-slate-500 dark:text-slate-400">
                      <span className="inline-flex items-center gap-1 truncate">
                        {collapsed ? (
                          <ChevronRight className="w-3.5 h-3.5 shrink-0" />
                        ) : (
                          <ChevronDown className="w-3.5 h-3.5 shrink-0" />
                        )}
                        <span className="truncate">
                          P{phaseGroup.phase} · {phaseGroup.title}
                        </span>
                      </span>
                      <span className="font-mono tabular-nums shrink-0 ml-1">
                        {phaseGroup.nodes.length}
                      </span>
                    </div>
                    {phaseGroup.stage_benchmark?.label && (
                      <div className="pl-4 text-[10px] text-blue-600/85 dark:text-sky-400/85 font-medium truncate">
                        → {phaseGroup.stage_benchmark.label}
                      </div>
                    )}
                  </button>

                  {!collapsed && (
                    <div className="mt-0.5 space-y-0.5">
                      {phaseGroup.nodes.map((node) => {
                        const active = node.id === selectedNodeId;
                        return (
                          <button
                            key={node.id}
                            type="button"
                            onClick={() => setSelectedNodeId(node.id)}
                            className={`w-full text-left px-2.5 py-2 rounded-lg transition-colors border ${
                              active
                                ? 'bg-blue-50/90 dark:bg-blue-950/50 border-blue-200 dark:border-blue-800/80'
                                : 'border-transparent hover:bg-slate-50 dark:hover:bg-slate-800/50'
                            }`}
                          >
                            <div className="flex items-center justify-between gap-1.5">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span
                                  className={`w-2 h-2 rounded-full shrink-0 ${
                                    node.has_pptx
                                      ? 'bg-emerald-500'
                                      : 'bg-slate-300 dark:bg-slate-600'
                                  }`}
                                  title={node.has_pptx ? 'PPTX 已就绪' : '尚未构建 PPTX'}
                                />
                                <span
                                  className={`text-xs font-medium truncate ${
                                    active
                                      ? 'text-blue-700 dark:text-blue-300 font-semibold'
                                      : 'text-slate-800 dark:text-slate-100'
                                  }`}
                                >
                                  {node.title}
                                </span>
                              </div>
                              <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px] font-mono text-slate-500 dark:text-slate-400 tabular-nums shrink-0">
                                {node.slides_count}页
                              </span>
                            </div>

                            <div className="mt-1 pl-3.5 flex items-center justify-between text-[10px] text-slate-400 font-mono tabular-nums">
                              <span className="truncate">{node.code}</span>
                              <span className="shrink-0">
                                例{node.example_count} · 练{node.practice_count}
                              </span>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* Right Studio Workspace */}
      <div className="flex-1 min-w-0 h-full flex flex-col overflow-hidden bg-[var(--surface-canvas)]">
        {/* Studio Header */}
        <header className="px-5 py-3 bg-white dark:bg-slate-900 border-b border-slate-200/80 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="min-w-0">
            {selectedNode ? (
              <>
                <div className="flex items-center gap-2 text-[11px] text-slate-400 font-mono">
                  <span>{selectedNode.code}</span>
                  <span>·</span>
                  <span>P{selectedNode.phase}</span>
                  {selectedNode.gesp_level ? <span>· GESP {selectedNode.gesp_level}</span> : null}
                </div>
                <h1 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                  {lesson?.title || selectedNode.lesson_title || selectedNode.title}
                </h1>
              </>
            ) : (
              <div className="text-sm font-semibold text-slate-400">请选择左侧课程节点</div>
            )}
          </div>

          {/* 4-Tab Switcher: 互动 PPT | Vibe 视频课 | 讲义与例题 | 在线编辑 */}
          <div className="inline-flex p-0.5 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs font-semibold">
            <button
              type="button"
              onClick={() => setStudioTab('slides')}
              className={`px-3 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                studioTab === 'slides'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <Presentation className="w-3.5 h-3.5" />
              互动 PPT
            </button>
            <button
              type="button"
              onClick={() => setStudioTab('vibe')}
              className={`px-3 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                studioTab === 'vibe'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <Clapperboard className="w-3.5 h-3.5" />
              Vibe 视频课
            </button>
            <button
              type="button"
              onClick={() => setStudioTab('lecture')}
              className={`px-3 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                studioTab === 'lecture'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <BookOpen className="w-3.5 h-3.5" />
              讲义与例题
            </button>
            <button
              type="button"
              onClick={() => setStudioTab('edit')}
              className={`px-3 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                studioTab === 'edit'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <Edit3 className="w-3.5 h-3.5" />
              在线编辑
            </button>
          </div>

          {/* Action Buttons */}
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <input
              ref={fileInputRef}
              type="file"
              accept=".pptx"
              onChange={handleUploadFileChange}
              className="hidden"
            />
            <button
              type="button"
              disabled={!selectedNode || !lesson || isExportingMp4}
              onClick={() => void handleExportMp4()}
              className="h-8 px-3 rounded-lg bg-slate-900 hover:bg-slate-800 dark:bg-sky-500 dark:hover:bg-sky-400 dark:text-slate-950 disabled:opacity-45 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition-colors"
              title="将本节 Vibe 视频课合成导出为 1080p MP4"
            >
              {isExportingMp4 ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Film className="w-3.5 h-3.5" />
              )}
              {isExportingMp4
                ? `导出中 ${exportJob?.progress ?? 0}%`
                : '导出 1080p 视频 (.mp4)'}
            </button>
            <button
              type="button"
              disabled={!lesson}
              onClick={() => {
                setAiError(null);
                setAiModalOpen(true);
              }}
              className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-45 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition-colors"
            >
              <Sparkles className="w-3.5 h-3.5" />
              AI 生成/重做 PPT
            </button>
            <button
              type="button"
              disabled={!lesson || uploadingPptx}
              onClick={() => fileInputRef.current?.click()}
              className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-45 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
            >
              <Upload className="w-3.5 h-3.5" />
              {uploadingPptx ? '上传中...' : '上传 .pptx'}
            </button>
            <button
              type="button"
              disabled={!lesson || downloadingPptx}
              onClick={handleDownloadPptx}
              className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-45 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
            >
              <Download className="w-3.5 h-3.5" />
              {downloadingPptx ? '下载中...' : '下载 .pptx'}
            </button>
          </div>
        </header>

        {/* Async 1080p MP4 Export Progress Bar */}
        {exportJob && (exportJob.status === 'queued' || exportJob.status === 'rendering' || exportJob.status === 'completed') && (
          <div className="px-5 py-2.5 bg-slate-50 dark:bg-slate-900/90 border-b border-slate-200/80 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3 text-xs shrink-0">
            <div className="flex items-center gap-3 flex-1 min-w-[260px]">
              <span className="font-semibold text-slate-700 dark:text-slate-200 shrink-0">
                {exportJob.status === 'completed'
                  ? `1080p MP4 导出完成${exportJob.cached ? '（缓存命中）' : ''}`
                  : exportJob.status === 'queued'
                  ? '排队等待渲染 1080p MP4...'
                  : `正在合成 1080p 视频 · ${exportJob.progress}%`}
              </span>
              <div className="flex-1 max-w-md h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    exportJob.status === 'completed' ? 'bg-emerald-500' : 'bg-blue-600'
                  }`}
                  style={{ width: `${exportJob.status === 'completed' ? 100 : Math.max(6, exportJob.progress)}%` }}
                />
              </div>
            </div>
            {exportJob.status === 'completed' && (
              <button
                type="button"
                onClick={() =>
                  void api.downloadTeacherExportMp4(
                    exportJob.job_id,
                    `${exportJob.node_code || 'vibe_lesson'}_1080p.mp4`
                  )
                }
                className="h-7 px-3 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1"
              >
                <Download className="w-3.5 h-3.5" />
                下载 .mp4
              </button>
            )}
          </div>
        )}

        {/* Transient Error / Success Strip */}
        {(actionError || actionNotice) && (
          <div
            className={`px-5 py-2 border-b text-xs flex items-center justify-between gap-2 shrink-0 ${
              actionError
                ? 'bg-red-50 dark:bg-red-950/40 border-red-200 dark:border-red-900 text-red-700 dark:text-red-300'
                : 'bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-900 text-emerald-700 dark:text-emerald-300 font-medium'
            }`}
          >
            <span>{actionError || actionNotice}</span>
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                setActionNotice(null);
              }}
              className="opacity-70 hover:opacity-100"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Main Studio Body */}
        <div className="flex-1 min-h-0 overflow-y-auto">
          {lessonLoading ? (
            <PageLoader />
          ) : !lesson ? (
            <div className="py-24 text-center text-sm text-slate-400">
              当前节点尚未绑定课件
            </div>
          ) : studioTab === 'slides' ? (
            <div className="w-full max-w-[1440px] mx-auto px-6 xl:px-8 py-6">
              {richSlidesLesson ? (
                <Suspense fallback={<PageLoader compact />}>
                  <RichSlideViewer key={lesson.id} lesson={richSlidesLesson} />
                </Suspense>
              ) : (
                <WebSlideViewer
                  slidesMd={lesson.slides_md || ''}
                  title={lesson.title}
                  onDownloadPptx={handleDownloadPptx}
                />
              )}
            </div>
          ) : studioTab === 'vibe' ? (
            <div className="w-full max-w-[1440px] mx-auto px-6 xl:px-8 py-6">
              {vibeLesson ? (
                <Suspense fallback={<PageLoader compact />}>
                  <VibeVideoPlayer key={lesson.id} video={vibeLesson} />
                </Suspense>
              ) : (
                <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-16 text-center text-sm text-slate-400">
                  当前节点尚未生成 V5.2 Vibe 视频脚本
                </div>
              )}
            </div>
          ) : studioTab === 'lecture' ? (
            <div className="w-full max-w-[1440px] mx-auto px-6 xl:px-8 py-6 space-y-5">
              {lesson.story_md && lesson.story_md.trim() && (
                <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-6 py-5 shadow-card">
                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer content={lesson.story_md} className="text-[15px] leading-relaxed" />
                  </Suspense>
                </section>
              )}

              <article className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-7 py-6 shadow-card">
                {mainKnowledge ? (
                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer content={mainKnowledge} className="text-[15.5px] leading-[1.8]" />
                  </Suspense>
                ) : (
                  <div className="py-10 text-center text-xs text-slate-400">暂无讲义正文</div>
                )}
              </article>

              {lesson.examples && lesson.examples.length > 0 && (
                <section className="space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                      配套黄金例题
                    </h2>
                    <span className="text-xs text-slate-400 tabular-nums">
                      {lesson.examples.length} 题
                    </span>
                  </div>
                  {lesson.examples.map((ex, idx) => (
                    <GoldenExampleCard key={ex.id} example={ex} index={idx} />
                  ))}
                </section>
              )}
            </div>
          ) : (
            /* Tab 4: Online Editor with live side-by-side WebSlideViewer preview */
            <div className="p-6 space-y-4 w-full max-w-[1600px] mx-auto">
              {/* Title + Save & Rebuild PPTX */}
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card flex flex-wrap items-center gap-3">
                <label className="text-xs font-semibold text-slate-500 shrink-0">课件标题</label>
                <input
                  type="text"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="flex-1 min-w-[220px] h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-semibold text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                />
                <button
                  type="button"
                  disabled={savingLesson}
                  onClick={handleSaveLesson}
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition-colors shrink-0"
                >
                  <Save className="w-3.5 h-3.5" />
                  {savingLesson ? '保存并重建中...' : '保存并重建 PPTX'}
                </button>
              </div>

              {/* Slides Markdown + Live Side-by-Side WebSlideViewer Preview */}
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
                <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden flex flex-col">
                  <div className="px-4 py-2.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-800 dark:text-slate-100">
                      幻灯片脚本 (slides_md · 使用 `---` 分页)
                    </span>
                    <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                      共 {editSlideCount} 页
                    </span>
                  </div>
                  <textarea
                    value={editSlidesMd}
                    onChange={(e) => setEditSlidesMd(e.target.value)}
                    rows={22}
                    placeholder="# 第 1 页标题&#10;&#10;---&#10;&#10;## 第 2 页要点"
                    className="w-full p-4 bg-slate-50/50 dark:bg-slate-950 text-xs font-mono text-slate-800 dark:text-slate-100 leading-relaxed focus:outline-none resize-y min-h-[480px]"
                  />
                </div>

                <div className="space-y-2">
                  <WebSlideViewer
                    slidesMd={previewSlidesMd}
                    title={editTitle || lesson.title}
                    onDownloadPptx={handleDownloadPptx}
                  />
                </div>
              </div>

              {/* Knowledge Markdown Editor */}
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
                <div className="px-4 py-2.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-800 dark:text-slate-100">
                    讲义正文 (knowledge_md)
                  </span>
                  <button
                    type="button"
                    onClick={() => setKnowledgePreview((v) => !v)}
                    className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:border-blue-500 inline-flex items-center gap-1"
                  >
                    <Eye className="w-3 h-3" />
                    {knowledgePreview ? '返回编辑' : '预览渲染'}
                  </button>
                </div>
                {knowledgePreview ? (
                  <div className="p-5 min-h-[260px]">
                    <Suspense fallback={<PageLoader compact />}>
                      <MarkdownRenderer content={editKnowledgeMd} />
                    </Suspense>
                  </div>
                ) : (
                  <textarea
                    value={editKnowledgeMd}
                    onChange={(e) => setEditKnowledgeMd(e.target.value)}
                    rows={14}
                    placeholder="核心知识点 Markdown + KaTeX 讲义..."
                    className="w-full p-4 bg-slate-50/50 dark:bg-slate-950 text-xs font-mono text-slate-800 dark:text-slate-100 leading-relaxed focus:outline-none resize-y"
                  />
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* AI Generate / Redo PPT Modal */}
      {aiModalOpen && lesson && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 flex items-center justify-center p-4">
          <form
            onSubmit={handleAiGeneratePpt}
            className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <span className="text-sm font-bold text-slate-900 dark:text-white inline-flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                AI 生成 / 重做 PPT
              </span>
              <button
                type="button"
                disabled={aiGenerating}
                onClick={() => setAiModalOpen(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs">
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="font-semibold text-slate-700 dark:text-slate-200">
                    目标页数
                  </label>
                  <span className="font-mono font-bold text-blue-600 dark:text-blue-400 tabular-nums">
                    {aiTargetSlides} 页
                  </span>
                </div>
                <input
                  type="range"
                  min={10}
                  max={14}
                  step={1}
                  value={aiTargetSlides}
                  onChange={(e) => setAiTargetSlides(Number(e.target.value))}
                  className="w-full accent-blue-600"
                />
                <div className="flex justify-between text-[10px] font-mono text-slate-400 mt-0.5">
                  <span>10</span>
                  <span>11</span>
                  <span>12</span>
                  <span>13</span>
                  <span>14</span>
                </div>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 dark:text-slate-200 mb-1.5">
                  备课侧重点（可选）
                </label>
                <textarea
                  rows={4}
                  value={aiFocusNotes}
                  onChange={(e) => setAiFocusNotes(e.target.value)}
                  placeholder="如：增加复杂度对比表格、强化边界条件和反例剖析"
                  className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-xs text-slate-800 dark:text-slate-100 focus:outline-none focus:border-blue-500"
                />
              </div>

              <label className="flex items-center gap-2 cursor-pointer text-slate-700 dark:text-slate-300">
                <input
                  type="checkbox"
                  checked={aiRebuildKnowledge}
                  onChange={(e) => setAiRebuildKnowledge(e.target.checked)}
                  className="rounded border-slate-300 text-blue-600"
                />
                <span>同步更新讲义正文</span>
              </label>

              {aiError && <div className="text-red-600 dark:text-red-400">{aiError}</div>}
            </div>

            <div className="px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2">
              <button
                type="button"
                disabled={aiGenerating}
                onClick={() => setAiModalOpen(false)}
                className="h-8 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs text-slate-600 dark:text-slate-300"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={aiGenerating}
                className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                {aiGenerating && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                {aiGenerating ? '生成中...' : '开始生成'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default TeacherCoursewarePage;
