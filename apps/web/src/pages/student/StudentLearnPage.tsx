import React, { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  Lock,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Presentation,
  Search,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  Curriculum68Node,
  Curriculum68Phase,
  InteractiveCodeBlock,
  InteractivePromptBlock,
  LessonDetail,
  LessonQuickCheckResponse,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { AiTutorDrawer } from '@/components/AiTutorDrawer';
import { WebSlideViewer } from '@/components/WebSlideViewer';
import { GoldenExampleCard } from '@/components/GoldenExampleCard';
import { FriendlyErrorCard } from '@/components/FriendlyErrorCard';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));
const KeyboardDojo = lazy(() => import('@/components/KeyboardDojo'));

const RunnableCodeCard: React.FC<{ block: InteractiveCodeBlock }> = ({ block }) => {
  const [code, setCode] = useState(block.code);
  const [stdin, setStdin] = useState(block.stdin || '');
  const [running, setRunning] = useState(false);
  const [output, setOutput] = useState<CodeRunResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const handleRun = async () => {
    setRunning(true);
    setErr(null);
    try {
      const res = await api.runSandboxCode({
        language: block.language || 'cpp17',
        code,
        stdin,
      });
      setOutput(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : '运行失败');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 overflow-hidden shadow-card">
      <div className="px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-slate-50/70 dark:bg-slate-800/40">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
            {block.title}
          </span>
          <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-200/70 dark:bg-slate-700 text-slate-600 dark:text-slate-300">
            {block.language}
          </span>
        </div>
        <button
          type="button"
          disabled={running}
          onClick={handleRun}
          className="h-7 px-3 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-medium inline-flex items-center gap-1"
        >
          <Play className="w-3 h-3" />
          {running ? '运行中' : '运行'}
        </button>
      </div>

      <div className="relative h-[220px] border-b border-slate-200 dark:border-slate-800">
        <div className="absolute inset-0">
          <Suspense fallback={<PageLoader compact />}>
            <CodeEditor value={code} onChange={setCode} language={block.language} height="100%" />
          </Suspense>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-200 dark:divide-slate-800">
        <div className="p-3">
          <div className="text-[11px] font-medium text-slate-400 mb-1">输入 (stdin)</div>
          <textarea
            value={stdin}
            onChange={(e) => setStdin(e.target.value)}
            rows={3}
            className="w-full text-xs font-mono bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded p-2 focus:outline-none focus:border-blue-500"
          />
        </div>
        <div className="p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-400 mb-1">
            <span>输出</span>
            {output && (
              <span className="inline-flex items-center gap-2 tabular-nums">
                <VerdictBadge verdict={output.status} />
                <span>{output.time_ms}ms</span>
              </span>
            )}
          </div>
          {err ? (
            <pre className="text-xs font-mono text-red-600 whitespace-pre-wrap">{err}</pre>
          ) : output ? (
            <pre className="text-xs font-mono text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-950 rounded p-2 min-h-[62px] whitespace-pre-wrap overflow-x-auto">
              {output.compile_output || output.stderr || output.stdout || '(无输出)'}
            </pre>
          ) : (
            <div className="text-xs text-slate-400 py-4 text-center">—</div>
          )}
        </div>
      </div>

      {output && output.status !== 'OK' && (
        <div className="p-3 border-t border-slate-200 dark:border-slate-800">
          <FriendlyErrorCard
            friendlyError={output.friendly_error}
            verdict={output.status}
            compileOutput={output.compile_output}
            stderr={output.stderr}
          />
        </div>
      )}
    </div>
  );
};

const PromptDemoCard: React.FC<{ block: InteractivePromptBlock }> = ({ block }) => (
  <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 overflow-hidden shadow-card">
    <div className="px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/40 text-xs font-semibold text-slate-800 dark:text-slate-100">
      {block.title}
    </div>
    <div className="p-4 space-y-3 text-xs">
      {block.system_prompt && (
        <div>
          <div className="text-[11px] font-medium text-slate-400 mb-1">System Prompt</div>
          <pre className="font-mono whitespace-pre-wrap rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 text-slate-800 dark:text-slate-200">
            {block.system_prompt}
          </pre>
        </div>
      )}
      {block.user_prompt && (
        <div>
          <div className="text-[11px] font-medium text-slate-400 mb-1">User Prompt</div>
          <pre className="font-mono whitespace-pre-wrap rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 text-slate-800 dark:text-slate-200">
            {block.user_prompt}
          </pre>
        </div>
      )}
      {block.sample_output && (
        <div>
          <div className="text-[11px] font-medium text-emerald-600 dark:text-emerald-400 mb-1">
            预期输出示例
          </div>
          <pre className="font-mono whitespace-pre-wrap rounded-lg bg-emerald-50/50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 p-3 text-slate-800 dark:text-slate-200">
            {block.sample_output}
          </pre>
        </div>
      )}
    </div>
  </div>
);

function extractChoiceKey(raw: string, idx: number): { key: string; label: string } {
  const m = raw.trim().match(/^([A-Z])(?:\s*[.、:：)\]]\s*|\s+)(.*)$/);
  if (m) return { key: m[1], label: m[2].trim() };
  return { key: String.fromCharCode(65 + idx), label: raw.trim() };
}

export const StudentLearnPage: React.FC = () => {
  const competition = useWorkspaceStore((s) => s.competition);
  const [searchParams, setSearchParams] = useSearchParams();

  const urlNodeId = searchParams.get('node') || searchParams.get('node_id');
  const urlLessonId = searchParams.get('lesson');
  const urlPhase = searchParams.get('phase');

  const [phases, setPhases] = useState<Curriculum68Phase[]>([]);
  const [totalNodes, setTotalNodes] = useState(0);
  const [masteredCount, setMasteredCount] = useState(0);
  const [syllabusLoading, setSyllabusLoading] = useState(true);
  const [syllabusError, setSyllabusError] = useState<string | null>(null);

  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [openPhases, setOpenPhases] = useState<Record<number, boolean>>({
    0: true,
    1: true,
    2: true,
    3: true,
    4: true,
    5: true,
  });

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [lesson, setLesson] = useState<LessonDetail | null>(null);
  const [lessonLoading, setLessonLoading] = useState(false);
  const [lessonError, setLessonError] = useState<string | null>(null);

  const [viewMode, setViewMode] = useState<'lecture' | 'slides'>('lecture');
  const [completing, setCompleting] = useState(false);
  const [downloadingPptx, setDownloadingPptx] = useState(false);
  const [tutorOpen, setTutorOpen] = useState(false);

  // Quick check inline state
  const [qcAnswers, setQcAnswers] = useState<Record<string, string>>({});
  const [qcSubmitting, setQcSubmitting] = useState(false);
  const [qcResult, setQcResult] = useState<LessonQuickCheckResponse | null>(null);
  const [qcError, setQcError] = useState<string | null>(null);

  // Load 68-Node Syllabus (OI) or LLM Track Syllabus (dual-subject LLM)
  const loadSyllabus = useCallback(async () => {
    setSyllabusLoading(true);
    setSyllabusError(null);
    try {
      if (competition === 'llm') {
        const tracks = await api.getTracks('llm');
        const trackPhases: Curriculum68Phase[] = [];
        let total = 0;
        let mastered = 0;
        let firstNodeId: string | null = null;
        for (let idx = 0; idx < tracks.length; idx++) {
          const t = tracks[idx];
          const graph = await api.getTrackGraph(t.code);
          const nodes: Curriculum68Node[] = (graph.nodes || []).map((n) => ({
            id: n.id,
            code: n.code,
            title: n.title,
            category: n.category,
            phase: idx,
            gesp_level: n.gesp_level ?? null,
            difficulty: n.difficulty,
            estimated_hours: n.estimated_hours ?? 2,
            summary: n.summary,
            mastery_score: n.mastery_score,
            status: n.status,
            unlocked: n.unlocked,
            lesson_id: null,
            slides_count: 0,
            has_pptx: false,
            example_count: n.example_count ?? 0,
            practice_count: n.problem_count ?? 0,
          }));
          const mCount = nodes.filter((n) => n.status === 'mastered').length;
          total += nodes.length;
          mastered += mCount;
          if (!firstNodeId && nodes[0]) firstNodeId = nodes[0].id;
          trackPhases.push({
            phase: idx,
            title: t.name,
            subtitle: t.stage || 'LLM 专项',
            total_nodes: nodes.length,
            mastered_nodes: mCount,
            nodes,
          });
        }
        setPhases(trackPhases);
        setTotalNodes(total);
        setMasteredCount(mastered);
        setSelectedNodeId((prev) => urlNodeId || prev || firstNodeId);
        return;
      }

      const res = await api.getStudentCurriculum68();
      const loadedPhases = res.phases || [];
      setPhases(loadedPhases);
      setTotalNodes(res.total_nodes || 0);
      setMasteredCount(res.mastered_count || 0);

      const allNodes = loadedPhases.flatMap((p) => p.nodes);
      let initialNode: Curriculum68Node | undefined;
      if (urlNodeId) {
        initialNode =
          allNodes.find((n) => n.id === urlNodeId || n.code === urlNodeId) ||
          (urlNodeId.startsWith('p0_01')
            ? loadedPhases.find((p) => p.phase === 0)?.nodes[0]
            : undefined);
      } else if (urlLessonId) {
        initialNode = allNodes.find((n) => n.lesson_id === urlLessonId);
      } else if (urlPhase !== null) {
        const pNum = Number(urlPhase);
        const phaseGroup = loadedPhases.find((p) => p.phase === pNum);
        initialNode =
          phaseGroup?.nodes.find((n) => n.status !== 'mastered') || phaseGroup?.nodes[0];
      }
      if (!initialNode && res.current_node_id) {
        initialNode = allNodes.find((n) => n.id === res.current_node_id);
      }
      if (!initialNode) {
        initialNode = allNodes[0];
      }

      if (initialNode) {
        setSelectedNodeId(initialNode.id);
        setOpenPhases((prev) => ({ ...prev, [initialNode!.phase]: true }));
      }
    } catch (err) {
      setSyllabusError(err instanceof ApiError ? err.message : '加载课程大纲失败');
    } finally {
      setSyllabusLoading(false);
    }
  }, [competition, urlNodeId, urlLessonId, urlPhase]);

  useEffect(() => {
    void loadSyllabus();
  }, [loadSyllabus]);

  const allNodes = useMemo(() => phases.flatMap((p) => p.nodes), [phases]);
  const activeNode = useMemo(
    () => allNodes.find((n) => n.id === selectedNodeId) || null,
    [allNodes, selectedNodeId]
  );

  // Load selected node's lesson
  useEffect(() => {
    if (!activeNode && !urlLessonId) return;
    let active = true;
    setLessonLoading(true);
    setLessonError(null);
    setViewMode('lecture');
    setQcAnswers({});
    setQcResult(null);
    setQcError(null);

    const resolveAndLoad = async () => {
      try {
        let targetLessonId = activeNode?.lesson_id || null;
        if (!targetLessonId && activeNode) {
          const detail = await api.getNodeDetail(activeNode.id);
          targetLessonId = detail.lessons?.[0]?.id || null;
        }
        if (!targetLessonId && urlLessonId) {
          targetLessonId = urlLessonId;
        }
        if (!targetLessonId) {
          if (active) setLesson(null);
          return;
        }
        const res = await api.getLesson(targetLessonId);
        if (active) setLesson(res);
      } catch (err) {
        if (active) {
          setLesson(null);
          setLessonError(err instanceof ApiError ? err.message : '加载课件失败');
        }
      } finally {
        if (active) setLessonLoading(false);
      }
    };

    void resolveAndLoad();
    return () => {
      active = false;
    };
  }, [activeNode, urlLessonId]);

  const handleSelectNode = (node: Curriculum68Node) => {
    setSelectedNodeId(node.id);
    setSearchParams({ node: node.id }, { replace: true });
  };

  const handleComplete = async () => {
    if (!lesson || completing) return;
    setCompleting(true);
    try {
      await api.completeLesson(lesson.id);
      setLesson({ ...lesson, completed: true });
      setPhases((prev) =>
        prev.map((p) => ({
          ...p,
          nodes: p.nodes.map((n) =>
            n.id === lesson.node_id ? { ...n, lesson_completed: true } : n
          ),
        }))
      );
    } catch (err) {
      setLessonError(err instanceof ApiError ? err.message : '标记失败');
    } finally {
      setCompleting(false);
    }
  };

  const handleDownloadPptx = async () => {
    if (!lesson || downloadingPptx) return;
    setDownloadingPptx(true);
    try {
      await api.downloadLessonPptx(lesson.id, `${lesson.title}.pptx`);
    } catch (err) {
      setLessonError(err instanceof ApiError ? err.message : '下载 PPTX 失败');
    } finally {
      setDownloadingPptx(false);
    }
  };

  const handleQuickCheckSubmit = async () => {
    if (!lesson || qcSubmitting) return;
    setQcSubmitting(true);
    setQcError(null);
    try {
      const res = await api.submitLessonQuickCheck(lesson.id, qcAnswers);
      setQcResult(res);
      if (res.passed) {
        setLesson({ ...lesson, quick_check_passed: true, completed: true });
        setPhases((prev) =>
          prev.map((p) => ({
            ...p,
            nodes: p.nodes.map((n) =>
              n.id === lesson.node_id
                ? { ...n, quick_check_passed: true, lesson_completed: true }
                : n
            ),
          }))
        );
      }
    } catch (err) {
      setQcError(err instanceof ApiError ? err.message : '提交失败');
    } finally {
      setQcSubmitting(false);
    }
  };

  const filteredPhases = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return phases;
    return phases
      .map((p) => ({
        ...p,
        nodes: p.nodes.filter(
          (n) =>
            n.title.toLowerCase().includes(q) ||
            n.code.toLowerCase().includes(q) ||
            n.category.toLowerCase().includes(q)
        ),
      }))
      .filter((p) => p.nodes.length > 0);
  }, [phases, searchQuery]);

  if (syllabusLoading) return <PageLoader />;

  const hasSlides = Boolean(lesson?.slides_md && lesson.slides_md.trim());
  const mainMarkdown = lesson?.knowledge_md?.trim() || lesson?.content_md || '';
  const quickChecks = lesson?.quick_checks || [];
  const examples = lesson?.examples || [];

  return (
    <div className="w-full h-[calc(100vh-3.5rem)] flex overflow-hidden">
      {/* Persistent Collapsible Left 6-Phase 68-Node Syllabus Tree */}
      {sidebarOpen && (
        <aside className="w-72 shrink-0 border-r border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col overflow-hidden">
          <div className="px-3.5 py-3 border-b border-slate-100 dark:border-slate-800 space-y-2.5 shrink-0">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-slate-900 dark:text-white">
                课程大纲（{totalNodes} 节）
              </span>
              <div className="flex items-center gap-2">
                <span className="text-[11px] font-mono text-emerald-600 dark:text-emerald-400 font-semibold tabular-nums">
                  {masteredCount}/{totalNodes}
                </span>
                <button
                  type="button"
                  onClick={() => setSidebarOpen(false)}
                  className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
                  title="收起大纲"
                  aria-label="收起大纲"
                >
                  <PanelLeftClose className="w-4 h-4" />
                </button>
              </div>
            </div>

            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="筛选知识点..."
                className="w-full h-8 pl-8 pr-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950 text-xs focus:outline-none focus:border-blue-500"
              />
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
            {syllabusError ? (
              <div className="p-3 text-xs text-red-600">{syllabusError}</div>
            ) : (
              filteredPhases.map((phase) => {
                const isOpen = searchQuery.trim() ? true : openPhases[phase.phase] ?? true;
                return (
                  <div key={phase.phase} className="space-y-0.5">
                    <button
                      type="button"
                      onClick={() =>
                        setOpenPhases((prev) => ({
                          ...prev,
                          [phase.phase]: !isOpen,
                        }))
                      }
                      className="w-full px-2.5 py-2 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-800/60 flex items-center justify-between text-left"
                    >
                      <div className="flex items-center gap-1.5 min-w-0">
                        {isOpen ? (
                          <ChevronDown className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                        ) : (
                          <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                        )}
                        <span className="text-xs font-bold text-slate-800 dark:text-slate-100 truncate">
                          {phase.title}
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-slate-400 tabular-nums shrink-0 ml-1">
                        {phase.mastered_nodes}/{phase.total_nodes}
                      </span>
                    </button>

                    {isOpen && (
                      <div className="pl-2 space-y-0.5">
                        {phase.nodes.map((node) => {
                          const isSelected = node.id === selectedNodeId;
                          const isMastered = node.status === 'mastered';
                          return (
                            <button
                              key={node.id}
                              type="button"
                              onClick={() => handleSelectNode(node)}
                              className={`w-full px-2.5 py-2 rounded-lg text-left flex items-center justify-between gap-2 transition-colors ${
                                isSelected
                                  ? 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-semibold'
                                  : 'text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/40'
                              }`}
                            >
                              <div className="flex items-center gap-2 min-w-0">
                                {isMastered ? (
                                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                                ) : !node.unlocked ? (
                                  <Lock className="w-3.5 h-3.5 text-slate-300 dark:text-slate-600 shrink-0" />
                                ) : isSelected ? (
                                  <span className="w-2 h-2 rounded-full bg-blue-600 shrink-0 ml-0.5" />
                                ) : (
                                  <span className="w-2 h-2 rounded-full border border-slate-300 dark:border-slate-600 shrink-0 ml-0.5" />
                                )}
                                <span className="text-xs truncate">{node.title}</span>
                              </div>
                              {node.slides_count > 0 && (
                                <span className="text-[10px] font-mono text-slate-400 shrink-0 tabular-nums">
                                  {node.slides_count}p
                                </span>
                              )}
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
      )}

      {/* Right 4-Piece Lesson Workspace */}
      <div className="flex-1 min-w-0 overflow-y-auto">
        {lessonLoading ? (
          <PageLoader />
        ) : !lesson ? (
          <div className="p-8 space-y-3">
            {!sidebarOpen && (
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium inline-flex items-center gap-1.5"
              >
                <PanelLeftOpen className="w-4 h-4" />
                展开 68 节大纲
              </button>
            )}
            <div className="py-16 text-center text-sm text-slate-400">
              {lessonError || '请选择左侧知识点开始精学'}
            </div>
          </div>
        ) : (
          <div className="max-w-4xl mx-auto px-6 py-5 space-y-5">
            {/* Slim Top Action Bar */}
            <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-2.5 min-w-0">
                {!sidebarOpen && (
                  <button
                    type="button"
                    onClick={() => setSidebarOpen(true)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-900 dark:hover:text-white shrink-0"
                    title="展开 68 节大纲"
                    aria-label="展开大纲"
                  >
                    <PanelLeftOpen className="w-4 h-4" />
                  </button>
                )}
                <div className="min-w-0">
                  <div className="text-xs text-slate-400 truncate">
                    {activeNode ? `Phase ${activeNode.phase} · ${activeNode.category}` : lesson.node_title}
                  </div>
                  <h1 className="text-lg font-bold text-slate-900 dark:text-white truncate">
                    {lesson.title}
                  </h1>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {hasSlides && (
                  <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs">
                    <button
                      type="button"
                      onClick={() => setViewMode('lecture')}
                      className={`px-2.5 py-1 rounded-md font-medium inline-flex items-center gap-1 transition-all ${
                        viewMode === 'lecture'
                          ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                          : 'text-slate-500'
                      }`}
                    >
                      <BookOpen className="w-3.5 h-3.5" />
                      讲义
                    </button>
                    <button
                      type="button"
                      onClick={() => setViewMode('slides')}
                      className={`px-2.5 py-1 rounded-md font-medium inline-flex items-center gap-1 transition-all ${
                        viewMode === 'slides'
                          ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                          : 'text-slate-500'
                      }`}
                    >
                      <Presentation className="w-3.5 h-3.5" />
                      PPT 放映
                    </button>
                  </div>
                )}

                {(lesson.has_pptx || hasSlides) && (
                  <button
                    type="button"
                    disabled={downloadingPptx}
                    onClick={handleDownloadPptx}
                    className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-medium inline-flex items-center gap-1"
                    title="下载 .pptx"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span className="hidden sm:inline">PPTX</span>
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => setTutorOpen((o) => !o)}
                  className={`h-8 px-3 rounded-lg border text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
                    tutorOpen
                      ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                      : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800'
                  }`}
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  AI
                </button>

                <button
                  type="button"
                  disabled={lesson.completed || completing}
                  onClick={handleComplete}
                  className={`h-8 px-3 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition-colors ${
                    lesson.completed
                      ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                      : 'bg-blue-600 hover:bg-blue-700 text-white'
                  }`}
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {lesson.completed ? '已学' : '标记已学'}
                </button>
              </div>
            </div>

            {lessonError && (
              <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-3.5 py-2 rounded-lg">
                {lessonError}
              </div>
            )}

            {viewMode === 'slides' && hasSlides ? (
              <WebSlideViewer
                slidesMd={lesson.slides_md || ''}
                title={lesson.title}
                onDownloadPptx={handleDownloadPptx}
              />
            ) : (
              <>
                {/* Phase 0 ONLY: Beginner Keyboard & C++ Symbol Trainer (Hidden on Phase 1-5) */}
                {activeNode?.phase === 0 && (
                  <Suspense fallback={null}>
                    <KeyboardDojo />
                  </Suspense>
                )}

                {lesson.video_url && (
                  <div className="rounded-xl overflow-hidden border border-slate-200 dark:border-slate-800 bg-black">
                    <video controls src={lesson.video_url} className="w-full max-h-[420px]" />
                  </div>
                )}

                {lesson.story_md && lesson.story_md.trim() && (
                  <section className="rounded-xl bg-slate-50/90 dark:bg-slate-900/80 border border-slate-200/80 dark:border-slate-800 px-5 py-4">
                    <Suspense fallback={<PageLoader compact />}>
                      <MarkdownRenderer content={lesson.story_md} className="text-sm" />
                    </Suspense>
                  </section>
                )}

                <article className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-6 shadow-card">
                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer content={mainMarkdown} />
                  </Suspense>
                </article>

                {lesson.interactive_blocks && lesson.interactive_blocks.length > 0 && (
                  <div className="space-y-4">
                    {lesson.interactive_blocks.map((block) =>
                      block.type === 'code' ? (
                        <RunnableCodeCard key={block.id} block={block} />
                      ) : (
                        <PromptDemoCard key={block.id} block={block} />
                      )
                    )}
                  </div>
                )}

                {examples.length > 0 && (
                  <section className="space-y-4">
                    <div className="flex items-center justify-between">
                      <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                        边学边练 · 互动例题舱
                      </h2>
                      <span className="text-xs text-slate-400 tabular-nums">
                        {examples.length} 题
                      </span>
                    </div>
                    {examples.map((ex, idx) => (
                      <GoldenExampleCard
                        key={ex.id}
                        example={ex}
                        index={idx}
                        lessonId={lesson.id}
                        interactiveMode
                      />
                    ))}
                  </section>
                )}

                {quickChecks.length > 0 && (
                  <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 p-5 shadow-card space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                          随堂确认
                        </h2>
                        {lesson.quick_check_passed && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-xs font-semibold">
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            已解锁「练」
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        disabled={qcSubmitting}
                        onClick={handleQuickCheckSubmit}
                        className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
                      >
                        {qcSubmitting ? '校验中...' : '提交确认'}
                      </button>
                    </div>

                    {qcError && <div className="text-xs text-red-600">{qcError}</div>}

                    <div className="space-y-4">
                      {quickChecks.map((qc, qIdx) => {
                        const promptText = qc.prompt || qc.prompt_md || '';
                        const graded = qcResult?.items?.find((it) => it.id === qc.id);
                        const chosen = qcAnswers[qc.id] || '';

                        return (
                          <div
                            key={qc.id}
                            className="rounded-lg border border-slate-200 dark:border-slate-800 p-4 space-y-2.5"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="flex items-start gap-2 text-sm font-medium text-slate-900 dark:text-white">
                                <span className="font-mono text-xs px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-500 mt-0.5">
                                  Q{qIdx + 1}
                                </span>
                                <Suspense fallback={<span>{promptText}</span>}>
                                  <MarkdownRenderer
                                    content={promptText}
                                    className="academic-prose-inline"
                                  />
                                </Suspense>
                              </div>
                              {graded &&
                                (graded.correct ? (
                                  <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                                ) : (
                                  <XCircle className="w-4 h-4 text-red-500 shrink-0" />
                                ))}
                            </div>

                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                              {(qc.choices || []).map((rawChoice, cIdx) => {
                                const { key, label } = extractChoiceKey(rawChoice, cIdx);
                                const active = chosen === key;
                                return (
                                  <button
                                    key={key}
                                    type="button"
                                    onClick={() =>
                                      setQcAnswers((prev) => ({ ...prev, [qc.id]: key }))
                                    }
                                    className={`text-left px-3 py-2 rounded-lg border text-xs flex items-start gap-2 transition-colors ${
                                      graded && graded.expected_answer === key
                                        ? 'border-emerald-500 bg-emerald-50/60 dark:bg-emerald-950/30'
                                        : active
                                        ? 'border-blue-600 bg-blue-50/70 dark:bg-blue-950/40'
                                        : 'border-slate-200 dark:border-slate-700 hover:border-blue-400'
                                    }`}
                                  >
                                    <span
                                      className={`w-5 h-5 rounded flex items-center justify-center font-semibold shrink-0 ${
                                        active
                                          ? 'bg-blue-600 text-white'
                                          : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                                      }`}
                                    >
                                      {key}
                                    </span>
                                    <span className="flex-1 leading-relaxed text-slate-800 dark:text-slate-200">
                                      <Suspense fallback={<span>{label}</span>}>
                                        <MarkdownRenderer
                                          content={label}
                                          className="academic-prose-inline"
                                        />
                                      </Suspense>
                                    </span>
                                  </button>
                                );
                              })}
                            </div>

                            {graded && graded.explanation && (
                              <div className="text-xs text-slate-500 dark:text-slate-400 pt-1">
                                {graded.explanation}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>

                    {(qcResult?.unlocked_practice || lesson.quick_check_passed) && (
                      <div className="pt-2 flex justify-end">
                        <Link
                          to={`/student/practice?node=${encodeURIComponent(lesson.node_id)}`}
                          className="h-9 px-5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                        >
                          进入「练」精准闯关
                          <ArrowRight className="w-3.5 h-3.5" />
                        </Link>
                      </div>
                    )}
                  </section>
                )}

                {/* Direct Practice CTA Footer */}
                <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-5 py-4 shadow-card flex items-center justify-between gap-3">
                  <div className="text-sm font-semibold text-slate-900 dark:text-white">
                    学完本节，进入智能推题巩固
                  </div>
                  <Link
                    to={`/student/practice?node=${encodeURIComponent(lesson.node_id)}`}
                    className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0"
                  >
                    开始对应练习
                    <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </div>
              </>
            )}
          </div>
        )}
      </div>

      {lesson && (
        <AiTutorDrawer
          open={tutorOpen}
          onClose={() => setTutorOpen(false)}
          lessonId={lesson.id}
        />
      )}
    </div>
  );
};

export default StudentLearnPage;
