import React, { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  Award,
  BookMarked,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clapperboard,
  Code2,
  Keyboard,
  Lock,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Presentation,
  Search,
  Star,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  Curriculum68Node,
  Curriculum68Phase,
  ExamValueMeta,
  InteractiveCodeBlock,
  InteractivePromptBlock,
  LessonDetail,
  LessonQuickCheckResponse,
} from '@/types/api';
import type { V5SlideLesson, VibeLessonVideo } from '@/types/v5';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useAiTutorStore } from '@/stores/aiTutorStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { WebSlideViewer } from '@/components/WebSlideViewer';
import { GoldenExampleCard } from '@/components/GoldenExampleCard';
import { FriendlyErrorCard } from '@/components/FriendlyErrorCard';
import { QuickCheckPanel } from '@/components/QuickCheckPanel';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));
const KeyboardDojo = lazy(() => import('@/components/KeyboardDojo'));
const RichSlideViewer = lazy(() => import('@/components/RichSlideViewer'));
const VibeVideoPlayer = lazy(() => import('@/components/VibeVideoPlayer'));
const ChapterSummaryModal = lazy(() => import('@/components/ChapterSummaryModal'));
const TemplateCheatsheetDrawer = lazy(() => import('@/components/TemplateCheatsheetDrawer'));
const JumpTestModal = lazy(() => import('@/components/JumpTestModal'));

type LearnTab = 'vibe' | 'ppt' | 'lecture' | 'drill';

function isNodeMastered(node: Curriculum68Node): boolean {
  return node.status === 'mastered' || (node.mastery_score ?? 0) >= 80;
}

function isNodeLearned(node: Curriculum68Node): boolean {
  return Boolean(node.lesson_completed || node.quick_check_passed || isNodeMastered(node));
}

function formatPhaseBreadcrumb(phase: number, category: string): string {
  const cat = (category || '').trim();
  if (phase === 0) {
    return !cat || cat === '入门起步' ? '第 0 阶 · 入门起步' : `入门起步 · ${cat}`;
  }
  if (phase === 1) {
    return !cat || cat === '语法基础' ? '第 1 阶 · 语法基础' : `语法基础 · ${cat}`;
  }
  return cat ? `Phase ${phase} · ${cat}` : `Phase ${phase}`;
}

function formatExamValueTag(meta?: ExamValueMeta | null): string | null {
  if (!meta) return null;
  if (meta.label && meta.label.trim()) return meta.label.trim();
  if (meta.representative_exam) {
    return meta.points ? `${meta.representative_exam} · ${meta.points}分` : meta.representative_exam;
  }
  if (meta.tags && meta.tags.length > 0) return meta.tags[0];
  return null;
}

const RunnableCodeCard: React.FC<{
  block: InteractiveCodeBlock & { expected_output?: string };
}> = ({ block }) => {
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

  const expectedTrimmed = block.expected_output?.trim();
  const actualTrimmed = output?.stdout?.trim();
  const outputMatchesExpected =
    Boolean(expectedTrimmed) && output?.status === 'OK' && actualTrimmed === expectedTrimmed;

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
          title="运行代码 (Ctrl+Enter)"
          className="h-7 px-3 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-medium inline-flex items-center gap-1"
        >
          <Play className="w-3 h-3" />
          {running ? '运行中' : '运行'}
        </button>
      </div>

      <div className="relative h-[240px] border-b border-slate-200 dark:border-slate-800">
        <div className="absolute inset-0">
          <Suspense fallback={<PageLoader compact />}>
            <CodeEditor
              value={code}
              onChange={setCode}
              language={block.language}
              height="100%"
              onRunShortcut={() => void handleRun()}
            />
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
            <div className="flex items-center gap-2 tabular-nums">
              {expectedTrimmed && output?.status === 'OK' && (
                <span
                  className={`px-1.5 py-0.5 rounded font-semibold ${
                    outputMatchesExpected
                      ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                      : 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                  }`}
                >
                  {outputMatchesExpected ? '与预期一致' : `预期: ${expectedTrimmed}`}
                </span>
              )}
              {output && (
                <>
                  <VerdictBadge verdict={output.status} />
                  <span>{output.time_ms}ms</span>
                </>
              )}
            </div>
          </div>
          {err ? (
            <pre className="text-xs font-mono text-red-600 whitespace-pre-wrap">{err}</pre>
          ) : output ? (
            <pre className="text-xs font-mono text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-950 rounded p-2 min-h-[62px] whitespace-pre-wrap overflow-x-auto">
              {output.compile_output || output.stderr || output.stdout || '(无输出)'}
            </pre>
          ) : (
            <div className="text-xs text-slate-400 py-4 text-center">
              {expectedTrimmed ? `预期输出：${expectedTrimmed}` : '按 Ctrl+Enter 或点击运行'}
            </div>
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

export const StudentLearnPage: React.FC = () => {
  const competition = useWorkspaceStore((s) => s.competition);
  const [searchParams, setSearchParams] = useSearchParams();

  const urlNodeId = searchParams.get('node') || searchParams.get('node_id');
  const urlLessonId = searchParams.get('lesson');
  const urlPhase = searchParams.get('phase');
  const urlTab = searchParams.get('tab') as LearnTab | null;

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

  const [activeTab, setActiveTab] = useState<LearnTab>('vibe');
  const [completing, setCompleting] = useState(false);
  const [dojoModalOpen, setDojoModalOpen] = useState(false);
  const [summaryModalPhase, setSummaryModalPhase] = useState<number | null>(null);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [lockedModalNode, setLockedModalNode] = useState<Curriculum68Node | null>(null);
  const [jumpTestNode, setJumpTestNode] = useState<Curriculum68Node | null>(null);

  // Quick check state (supports single_choice / code_bug_hunt / fill_blank)
  const [qcAnswers, setQcAnswers] = useState<Record<string, string | number>>({});
  const [qcSubmitting, setQcSubmitting] = useState(false);
  const [qcResult, setQcResult] = useState<LessonQuickCheckResponse | null>(null);
  const [qcError, setQcError] = useState<string | null>(null);

  // Track live passed examples inside 随堂练
  const [passedExampleIds, setPassedExampleIds] = useState<Record<string, boolean>>({});

  // Load 68-Node Syllabus (OI) or LLM Track Syllabus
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
  const activeNodeId = activeNode?.id || null;
  const activeNodeLessonId = activeNode?.lesson_id || null;

  // Load selected node's lesson (keyed on primitive IDs so completing quick-check/lesson never resets state or tab)
  useEffect(() => {
    if (!activeNodeId && !urlLessonId) return;
    let active = true;
    setLessonLoading(true);
    setLessonError(null);
    setQcAnswers({});
    setQcResult(null);
    setQcError(null);
    setDojoModalOpen(false);

    const resolveAndLoad = async () => {
      try {
        let targetLessonId = activeNodeLessonId || null;
        if (!targetLessonId && activeNodeId) {
          const detail = await api.getNodeDetail(activeNodeId);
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
        if (!active) return;
        setLesson(res);

        // Initialize passed map for 随堂练 examples
        const passedMap: Record<string, boolean> = {};
        (res.examples || []).forEach((ex) => {
          if (ex.passed) passedMap[ex.id] = true;
        });
        setPassedExampleIds(passedMap);

        // Choose default tab cleanly: Vibe Video first when present, else PPT or Lecture
        if (urlTab && ['vibe', 'ppt', 'lecture', 'drill'].includes(urlTab)) {
          setActiveTab(urlTab);
        } else if (res.vibe_script_json?.scenes?.length) {
          setActiveTab('vibe');
        } else if (res.slides_json?.slides?.length || res.slides_md?.trim()) {
          setActiveTab('ppt');
        } else {
          setActiveTab('lecture');
        }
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
  }, [activeNodeId, activeNodeLessonId, urlLessonId, urlTab]);

  // Sync active lesson into right-docked AI Teacher (when not in drill, clear problemId)
  useEffect(() => {
    if (!lesson) return;
    if (activeTab !== 'drill') {
      useAiTutorStore.getState().setContext({
        lessonId: lesson.id,
        problemId: null,
        code: null,
        lastVerdict: null,
        contextLabel: `本节讲义 · ${lesson.title}`,
      });
    }
  }, [lesson, activeTab]);

  const handleSelectNode = (node: Curriculum68Node, bypassLock = false) => {
    if (!bypassLock && !node.unlocked && !isNodeLearned(node)) {
      setLockedModalNode(node);
      return;
    }
    setLockedModalNode(null);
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

  // Resolve Vibe lesson payload cleanly (merging vibe_audio_url if set separately)
  const vibeLesson: VibeLessonVideo | null = useMemo(() => {
    if (!lesson?.vibe_script_json || !lesson.vibe_script_json.scenes?.length) return null;
    return {
      ...lesson.vibe_script_json,
      audio_url: lesson.vibe_audio_url || lesson.vibe_script_json.audio_url || '',
      total_duration_ms:
        lesson.vibe_duration_ms || lesson.vibe_script_json.total_duration_ms || 0,
    };
  }, [lesson]);

  const richSlidesLesson: V5SlideLesson | null = useMemo(() => {
    if (!lesson?.slides_json || !lesson.slides_json.slides?.length) return null;
    return lesson.slides_json;
  }, [lesson]);

  const learnedNodesCount = useMemo(
    () => allNodes.filter((n) => isNodeLearned(n)).length,
    [allNodes]
  );

  const prevNodeForLockedModal = useMemo(() => {
    if (!lockedModalNode) return null;
    const idx = allNodes.findIndex((n) => n.id === lockedModalNode.id);
    if (idx <= 0) return allNodes.find((n) => n.unlocked) || allNodes[0] || null;
    for (let i = idx - 1; i >= 0; i--) {
      if (allNodes[i].unlocked || isNodeLearned(allNodes[i])) {
        return allNodes[i];
      }
    }
    return allNodes[idx - 1] || null;
  }, [lockedModalNode, allNodes]);

  if (syllabusLoading) return <PageLoader />;

  const hasVibe = Boolean(vibeLesson);
  const hasRichSlides = Boolean(richSlidesLesson);
  const hasMdSlides = Boolean(lesson?.slides_md && lesson.slides_md.trim());
  const hasAnySlides = hasRichSlides || hasMdSlides;
  const mainMarkdown = lesson?.knowledge_md?.trim() || lesson?.content_md || '';
  const quickChecks = lesson?.quick_checks || [];
  const examples = lesson?.examples || [];
  const passedExamplesCount = examples.filter((ex) => passedExampleIds[ex.id]).length;
  const examValueTag = formatExamValueTag(lesson?.exam_value_meta || activeNode?.exam_value_meta);
  const activePhase = activeNode?.phase ?? lesson?.phase;
  const isPhase0 = activePhase === 0;
  const isBeginnerPhase = activePhase !== undefined && activePhase <= 1;
  const displayProgressCount = Math.max(learnedNodesCount, masteredCount);

  return (
    <div className="w-full h-[calc(100vh-3.5rem)] flex overflow-hidden">
      {/* Persistent Collapsible Left 6-Phase 68-Node Syllabus Tree */}
      {sidebarOpen && (
        <aside className="w-72 xl:w-80 shrink-0 border-r border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col overflow-hidden">
          <div className="px-3.5 py-3 border-b border-slate-100 dark:border-slate-800 space-y-2.5 shrink-0">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-slate-900 dark:text-white">
                课程大纲（{totalNodes} 节）
              </span>
              <div className="flex items-center gap-2">
                <span
                  data-testid="syllabus-learned-counter"
                  className="text-[11px] font-mono text-emerald-600 dark:text-emerald-400 font-semibold tabular-nums"
                  title="已学 / 总节数"
                >
                  已学 {displayProgressCount}/{totalNodes}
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

          <div className="flex-1 overflow-y-auto p-2 space-y-2">
            {syllabusError ? (
              <div className="p-3 text-xs text-red-600">{syllabusError}</div>
            ) : (
              filteredPhases.map((phase) => {
                const isOpen = searchQuery.trim() ? true : openPhases[phase.phase] ?? true;
                return (
                  <div key={phase.phase} className="space-y-0.5">
                    <div className="px-2 py-1.5 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-800/60 space-y-0.5">
                      <div className="flex items-center justify-between gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            setOpenPhases((prev) => ({
                              ...prev,
                              [phase.phase]: !isOpen,
                            }))
                          }
                          className="flex items-center gap-1.5 min-w-0 flex-1 text-left"
                        >
                          {isOpen ? (
                            <ChevronDown className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                          ) : (
                            <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                          )}
                          <span className="text-xs font-bold text-slate-800 dark:text-slate-100 truncate">
                            {phase.title}
                          </span>
                        </button>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <span className="text-[10px] font-mono text-slate-400 tabular-nums">
                            {Math.max(
                              phase.nodes.filter((n) => isNodeLearned(n)).length,
                              phase.mastered_nodes
                            )}
                            /{phase.total_nodes}
                          </span>
                          {competition === 'oi' && (
                            <button
                              type="button"
                              data-testid={`phase-summary-btn-${phase.phase}`}
                              onClick={(e) => {
                                e.stopPropagation();
                                setSummaryModalPhase(phase.phase);
                              }}
                              className="px-1.5 py-0.5 rounded bg-blue-50/90 dark:bg-blue-950/60 hover:bg-blue-100 dark:hover:bg-blue-900/70 text-[10px] font-semibold text-blue-600 dark:text-sky-400 transition-colors"
                              title={`查看 Phase ${phase.phase} 章节权威总结与选型决策表`}
                            >
                              总结
                            </button>
                          )}
                        </div>
                      </div>
                      {phase.stage_benchmark?.label && (
                        <div className="pl-5 text-[10px] text-blue-600/90 dark:text-sky-400/90 font-medium truncate">
                          → {phase.stage_benchmark.label}
                        </div>
                      )}
                    </div>

                    {isOpen && (
                      <div className="pl-2 space-y-0.5">
                        {phase.nodes.map((node) => {
                          const isSelected = node.id === selectedNodeId;
                          const mastered = isNodeMastered(node);
                          const learned = isNodeLearned(node);
                          const locked = !node.unlocked && !learned;
                          return (
                            <button
                              key={node.id}
                              type="button"
                              data-testid={`syllabus-node-${node.code}`}
                              data-locked={locked ? 'true' : 'false'}
                              data-learned={learned ? 'true' : 'false'}
                              onClick={() => handleSelectNode(node)}
                              className={`w-full px-2.5 py-2 rounded-lg text-left flex items-center justify-between gap-2 transition-colors ${
                                isSelected
                                  ? 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-semibold'
                                  : locked
                                  ? 'text-slate-400 dark:text-slate-500 hover:bg-slate-50 dark:hover:bg-slate-800/40'
                                  : 'text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/40'
                              }`}
                            >
                              <div className="flex items-center gap-2 min-w-0">
                                {learned ? (
                                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 fill-emerald-500/15 shrink-0" />
                                ) : locked ? (
                                  <Lock className="w-3.5 h-3.5 text-slate-300 dark:text-slate-600 shrink-0" />
                                ) : isSelected ? (
                                  <span className="w-2 h-2 rounded-full bg-blue-600 shrink-0 ml-0.5" />
                                ) : (
                                  <span className="w-2 h-2 rounded-full border border-slate-300 dark:border-slate-600 shrink-0 ml-0.5" />
                                )}
                                <span className="text-xs truncate">{node.title}</span>
                              </div>
                              <div className="flex items-center gap-1 shrink-0">
                                {mastered && (
                                  <Star
                                    className="w-3 h-3 text-amber-400 fill-amber-400"
                                    aria-label="已掌握绿灯"
                                  />
                                )}
                                {node.needs_refresh && (
                                  <span
                                    title="超过 30 天未复刷，建议快速巩固"
                                    className="w-2 h-2 rounded-full bg-amber-400 shrink-0"
                                  />
                                )}
                                {node.has_vibe_video && (
                                  <Clapperboard
                                    className="w-3 h-3 text-slate-400"
                                    aria-label="含视频课"
                                  />
                                )}
                                {node.slides_count > 0 && (
                                  <span className="text-[10px] font-mono text-slate-400 tabular-nums">
                                    {node.slides_count}p
                                  </span>
                                )}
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
      )}

      {/* Right Widescreen V5.2 4-Tab Workspace */}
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
          <div className="w-full max-w-[1520px] mx-auto px-6 xl:px-8 py-5 space-y-5">
            {/* Compact Top Header */}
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
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs text-slate-400">
                      {activeNode && activePhase !== undefined
                        ? formatPhaseBreadcrumb(activePhase, activeNode.category || '')
                        : lesson.node_title}
                    </span>
                    {examValueTag && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-50 dark:bg-amber-950/50 border border-amber-200/80 dark:border-amber-900 text-amber-700 dark:text-amber-300 text-[11px] font-semibold">
                        <Award className="w-3 h-3 shrink-0" />
                        {examValueTag}
                      </span>
                    )}
                  </div>
                  <h1 className="text-xl font-bold text-slate-900 dark:text-white truncate mt-0.5">
                    {lesson.title}
                  </h1>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {/* Phase 0 ONLY: Compact Keyboard Dojo Modal Trigger */}
                {isPhase0 && (
                  <button
                    type="button"
                    onClick={() => setDojoModalOpen(true)}
                    className="h-8 px-3 rounded-lg border border-amber-200 dark:border-amber-800/80 bg-amber-50/70 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 hover:bg-amber-100/70 text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    <Keyboard className="w-3.5 h-3.5" />
                    键盘道场
                  </button>
                )}

                {competition === 'oi' && (
                  <button
                    type="button"
                    data-testid="open-templates-btn"
                    onClick={() => setTemplatesOpen(true)}
                    className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:border-blue-500 hover:text-blue-600 dark:hover:text-sky-400 text-xs font-semibold inline-flex items-center gap-1.5"
                    title="打开 C++17 代码模板速查"
                  >
                    <BookMarked className="w-3.5 h-3.5" />
                    <span>模板速查</span>
                  </button>
                )}

                <button
                  type="button"
                  disabled={lesson.completed || completing}
                  onClick={handleComplete}
                  className={`h-8 px-3.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition-colors ${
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

            {/* Clean 4-Tab Switcher: 视频课 | PPT | 讲义 | 随堂练 */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div
                className="inline-flex p-1 rounded-xl bg-slate-100 dark:bg-slate-800/90 border border-slate-200/70 dark:border-slate-700/70 text-xs font-semibold"
                role="tablist"
                aria-label="学习模式切换"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'vibe'}
                  onClick={() => setActiveTab('vibe')}
                  className={`px-4 py-2 rounded-lg inline-flex items-center gap-1.5 transition-colors duration-75 ${
                    activeTab === 'vibe'
                      ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-sky-400 shadow-sm'
                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                  }`}
                >
                  <Clapperboard className="w-3.5 h-3.5" />
                  <span>视频课</span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'ppt'}
                  onClick={() => setActiveTab('ppt')}
                  className={`px-4 py-2 rounded-lg inline-flex items-center gap-1.5 transition-colors duration-75 ${
                    activeTab === 'ppt'
                      ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-sky-400 shadow-sm'
                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                  }`}
                >
                  <Presentation className="w-3.5 h-3.5" />
                  <span>PPT</span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'lecture'}
                  onClick={() => setActiveTab('lecture')}
                  className={`px-4 py-2 rounded-lg inline-flex items-center gap-1.5 transition-colors duration-75 ${
                    activeTab === 'lecture'
                      ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-sky-400 shadow-sm'
                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                  }`}
                >
                  <BookOpen className="w-3.5 h-3.5" />
                  <span>讲义</span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'drill'}
                  onClick={() => setActiveTab('drill')}
                  className={`px-4 py-2 rounded-lg inline-flex items-center gap-1.5 transition-colors duration-75 ${
                    activeTab === 'drill'
                      ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-sky-400 shadow-sm'
                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                  }`}
                >
                  <Code2 className="w-3.5 h-3.5" />
                  <span>随堂练</span>
                  {(quickChecks.length > 0 || examples.length > 0) && (
                    <span className="ml-0.5 px-1.5 py-0.2 rounded bg-slate-200/80 dark:bg-slate-700 text-[10px] font-mono tabular-nums">
                      {quickChecks.length + examples.length}
                    </span>
                  )}
                </button>
              </div>

              <Link
                to={`/student/practice?node=${encodeURIComponent(lesson.node_id)}`}
                className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 bg-white dark:bg-slate-900 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
              >
                {isBeginnerPhase ? '去做课后练习' : '去「练」题库刷题'}
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </div>

            {lessonError && (
              <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-3.5 py-2 rounded-lg">
                {lessonError}
              </div>
            )}

            {/* TAB 1: Vibe 视频课 (Default Above-the-Fold 16:9 Stage) */}
            {activeTab === 'vibe' && (
              <div className="w-full max-w-[980px] min-[1800px]:max-w-[1240px] mx-auto space-y-3.5">
                {hasVibe && vibeLesson ? (
                  <Suspense fallback={<PageLoader compact />}>
                    <VibeVideoPlayer key={lesson.id} video={vibeLesson} />
                  </Suspense>
                ) : lesson.video_url ? (
                  <div className="rounded-2xl overflow-hidden border border-slate-200 dark:border-slate-800 bg-black">
                    <video controls src={lesson.video_url} className="w-full max-h-[680px]" />
                  </div>
                ) : (
                  <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-12 text-center space-y-3">
                    <div className="text-sm text-slate-500">本节视频课暂未生成</div>
                    <div className="flex items-center justify-center gap-2">
                      {hasAnySlides && (
                        <button
                          type="button"
                          onClick={() => setActiveTab('ppt')}
                          className="h-9 px-4 rounded-lg bg-blue-600 text-white text-xs font-semibold"
                        >
                          查看 PPT
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setActiveTab('lecture')}
                        className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold"
                      >
                        阅读讲义
                      </button>
                    </div>
                  </div>
                )}

                {/* Quick next-step bar below video */}
                <div className="flex flex-wrap items-center justify-end gap-2.5">
                  {hasAnySlides && (
                    <button
                      type="button"
                      onClick={() => setActiveTab('ppt')}
                      className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
                    >
                      <Presentation className="w-3.5 h-3.5" />
                      翻阅 PPT
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setActiveTab('drill')}
                    className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    进入随堂练
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}

            {/* TAB 2: PPT (V5.2 RichSlideViewer with WebSlideViewer fallback) */}
            {activeTab === 'ppt' && (
              <div className="w-full max-w-[980px] min-[1800px]:max-w-[1240px] mx-auto space-y-3.5">
                {hasRichSlides && richSlidesLesson ? (
                  <Suspense fallback={<PageLoader compact />}>
                    <RichSlideViewer key={lesson.id} lesson={richSlidesLesson} />
                  </Suspense>
                ) : hasMdSlides ? (
                  <WebSlideViewer
                    slidesMd={lesson.slides_md || ''}
                    title={lesson.title}
                  />
                ) : (
                  <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-12 text-center text-sm text-slate-400">
                    本节暂无 PPT
                  </div>
                )}
              </div>
            )}

            {/* TAB 3: 精读讲义 (Spacious 15.5px Reading Layout) */}
            {activeTab === 'lecture' && (
              <div className="w-full max-w-[1180px] mx-auto space-y-5">
                {lesson.story_md && lesson.story_md.trim() && (
                  <section className="rounded-2xl bg-slate-50/90 dark:bg-slate-900/80 border border-slate-200/80 dark:border-slate-800 px-7 py-5">
                    <Suspense fallback={<PageLoader compact />}>
                      <MarkdownRenderer
                        content={lesson.story_md}
                        className="text-[15.5px] leading-relaxed"
                      />
                    </Suspense>
                  </section>
                )}

                <article className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-8 py-7 shadow-card">
                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer
                      content={mainMarkdown}
                      className="text-[15.5px] leading-[1.8]"
                    />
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

                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => setActiveTab('drill')}
                    className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    进入随堂练
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}

            {/* TAB 4: 随堂练 (3-Type Interactive Quick Checks + Widescreen Tiered Coding Drills) */}
            {activeTab === 'drill' && (
              <div className="space-y-6">
                {/* Part A: 3-Type Interactive Quick Check */}
                <QuickCheckPanel
                  lessonNodeId={lesson.node_id}
                  items={quickChecks}
                  passRequired={
                    qcResult?.quick_check_pass_required ?? lesson.quick_check_pass_required
                  }
                  answers={qcAnswers}
                  onChangeAnswer={(id, val) =>
                    setQcAnswers((prev) => ({ ...prev, [id]: val }))
                  }
                  onSubmit={() => void handleQuickCheckSubmit()}
                  submitting={qcSubmitting}
                  result={qcResult}
                  passed={Boolean(lesson.quick_check_passed)}
                  error={qcError}
                />

                {/* Part B: Tiered Interactive Coding Drills (Widescreen 42%/58% Split) */}
                {examples.length > 0 && (
                  <section className="space-y-4">
                    <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-5 py-4 shadow-card flex flex-wrap items-center justify-between gap-4">
                      <div className="flex items-center gap-3">
                        <h2 className="text-base font-bold text-slate-900 dark:text-white">
                          阶梯编程练
                        </h2>
                        <span className="text-xs font-mono font-semibold text-blue-600 dark:text-sky-400 tabular-nums">
                          通关 {passedExamplesCount} / {examples.length}
                        </span>
                      </div>

                      <div className="flex items-center gap-3 flex-1 max-w-md">
                        <div className="flex-1 h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                          <div
                            className="h-full rounded-full bg-emerald-500 transition-all duration-300"
                            style={{
                              width: `${
                                examples.length > 0
                                  ? Math.round((passedExamplesCount / examples.length) * 100)
                                  : 0
                              }%`,
                            }}
                          />
                        </div>
                        <span className="text-xs font-mono text-slate-500 tabular-nums">
                          {examples.length > 0
                            ? Math.round((passedExamplesCount / examples.length) * 100)
                            : 0}
                          %
                        </span>
                      </div>
                    </div>

                    {examples.map((ex, idx) => (
                      <GoldenExampleCard
                        key={ex.id}
                        example={ex}
                        index={idx}
                        lessonId={lesson.id}
                        phase={activePhase}
                        interactiveMode
                        onPassedChange={(problemId, ok) => {
                          if (ok) {
                            setPassedExampleIds((prev) => ({ ...prev, [problemId]: true }));
                          }
                        }}
                      />
                    ))}
                  </section>
                )}

                {quickChecks.length === 0 && examples.length === 0 && (
                  <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-12 text-center text-sm text-slate-400">
                    本节暂无随堂练题目
                  </div>
                )}

                <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-6 py-4 shadow-card flex items-center justify-between gap-3">
                  <div className="text-sm font-semibold text-slate-900 dark:text-white">
                    学完本节，进入智能推题巩固
                  </div>
                  <Link
                    to={`/student/practice?node=${encodeURIComponent(lesson.node_id)}`}
                    className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0"
                  >
                    开始对应练习
                    <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Phase 0 ONLY Keyboard Dojo Modal */}
      {isPhase0 && dojoModalOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4"
          onClick={() => setDojoModalOpen(false)}
        >
          <div
            className="w-full max-w-4xl max-h-[90vh] overflow-y-auto rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated p-5 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold text-slate-900 dark:text-white inline-flex items-center gap-2">
                <Keyboard className="w-4 h-4 text-amber-500" />
                键盘道场 · C++ 符号打字热身
              </span>
              <button
                type="button"
                onClick={() => setDojoModalOpen(false)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
                aria-label="关闭键盘道场"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <Suspense fallback={<PageLoader compact />}>
              <KeyboardDojo defaultOpen embedded />
            </Suspense>
          </div>
        </div>
      )}

      {/* Gentle Guided Modal when clicking a Locked Node */}
      {lockedModalNode && (
        <div
          data-testid="locked-node-modal"
          className="fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px] flex items-center justify-center p-4"
          onClick={() => setLockedModalNode(null)}
        >
          <div
            className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-amber-50 dark:bg-amber-950/50 text-amber-600 dark:text-amber-400 flex items-center justify-center shrink-0">
                  <Lock className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-bold text-slate-900 dark:text-white">
                    {lockedModalNode.title}
                  </div>
                  <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                    需先完成前置知识，或通过跳级测直接解锁
                  </div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setLockedModalNode(null)}
                className="p-1 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
                aria-label="关闭"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {prevNodeForLockedModal && (
              <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 px-3.5 py-2.5 text-xs text-slate-600 dark:text-slate-300">
                建议先学：<strong className="text-slate-900 dark:text-white">{prevNodeForLockedModal.title}</strong>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
              {prevNodeForLockedModal && (
                <button
                  type="button"
                  data-testid="locked-modal-goto-prev"
                  onClick={() => {
                    const target = prevNodeForLockedModal;
                    setLockedModalNode(null);
                    handleSelectNode(target, true);
                  }}
                  className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200"
                >
                  去学上一节
                </button>
              )}
              <button
                type="button"
                data-testid="locked-modal-jump-test"
                onClick={() => {
                  const target = lockedModalNode;
                  setLockedModalNode(null);
                  setJumpTestNode(target);
                }}
                className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                我已掌握 → 跳级免修测试
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Jump-Test Modal for Locked Node Unlock */}
      {jumpTestNode && (
        <Suspense fallback={null}>
          <JumpTestModal
            nodeId={jumpTestNode.id}
            nodeTitle={jumpTestNode.title}
            onClose={() => setJumpTestNode(null)}
            onPassed={() => {
              const target = jumpTestNode;
              setJumpTestNode(null);
              void loadSyllabus().then(() => {
                handleSelectNode({ ...target, unlocked: true }, true);
              });
            }}
          />
        </Suspense>
      )}

      {/* Lazy V5.3 Chapter Summary Modal */}
      {summaryModalPhase !== null && (
        <Suspense fallback={null}>
          <ChapterSummaryModal
            open
            initialPhase={summaryModalPhase}
            onClose={() => setSummaryModalPhase(null)}
            onJumpToNodeCode={(nodeCode) => {
              const target = allNodes.find((n) => n.code === nodeCode);
              if (target) handleSelectNode(target);
            }}
          />
        </Suspense>
      )}

      {/* Lazy V5.3 C++17 Template Cheatsheet Drawer */}
      {templatesOpen && (
        <Suspense fallback={null}>
          <TemplateCheatsheetDrawer
            open
            initialNodeCode={activeNode?.code || lesson?.node_code || null}
            initialPhase={activePhase ?? null}
            onClose={() => setTemplatesOpen(false)}
          />
        </Suspense>
      )}
    </div>
  );
};

export default StudentLearnPage;
