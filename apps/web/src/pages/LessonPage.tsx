import React, { lazy, Suspense, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Download,
  Play,
  Presentation,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  InteractiveCodeBlock,
  InteractivePromptBlock,
  LessonDetail,
  LessonQuickCheckResponse,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars, VerdictBadge } from '@/components/ui/StatusBadge';
import { AiTutorDrawer } from '@/components/AiTutorDrawer';
import { WebSlideViewer } from '@/components/WebSlideViewer';
import { GoldenExampleCard } from '@/components/GoldenExampleCard';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));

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
    </div>
  );
};

const PromptDemoCard: React.FC<{ block: InteractivePromptBlock }> = ({ block }) => {
  return (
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
};

function extractChoiceKey(raw: string, idx: number): { key: string; label: string } {
  const m = raw.trim().match(/^([A-Z])(?:\s*[.、:：)\]]\s*|\s+)(.*)$/);
  if (m) return { key: m[1], label: m[2].trim() };
  return { key: String.fromCharCode(65 + idx), label: raw.trim() };
}

export const LessonPage: React.FC = () => {
  const { lessonId } = useParams<{ lessonId: string }>();
  const navigate = useNavigate();

  const [lesson, setLesson] = useState<LessonDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [viewMode, setViewMode] = useState<'lecture' | 'slides'>('lecture');
  const [completing, setCompleting] = useState(false);
  const [downloadingPptx, setDownloadingPptx] = useState(false);
  const [tutorOpen, setTutorOpen] = useState(false);

  // Quick check inline state
  const [qcAnswers, setQcAnswers] = useState<Record<string, string>>({});
  const [qcSubmitting, setQcSubmitting] = useState(false);
  const [qcResult, setQcResult] = useState<LessonQuickCheckResponse | null>(null);
  const [qcError, setQcError] = useState<string | null>(null);

  useEffect(() => {
    if (!lessonId) return;
    let active = true;
    setLoading(true);
    setViewMode('lecture');
    setQcAnswers({});
    setQcResult(null);
    setQcError(null);
    api
      .getLesson(lessonId)
      .then((res) => {
        if (active) setLesson(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [lessonId]);

  const handleComplete = async () => {
    if (!lesson || completing) return;
    setCompleting(true);
    try {
      await api.completeLesson(lesson.id);
      setLesson({ ...lesson, completed: true });
    } finally {
      setCompleting(false);
    }
  };

  const handleDownloadPptx = async () => {
    if (!lesson || downloadingPptx) return;
    setDownloadingPptx(true);
    try {
      await api.downloadLessonPptx(lesson.id, `${lesson.title}.pptx`);
    } catch {
      // ignore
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
      }
    } catch (err) {
      setQcError(err instanceof ApiError ? err.message : '提交失败');
    } finally {
      setQcSubmitting(false);
    }
  };

  if (loading) return <PageLoader />;
  if (!lesson) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-12 text-center text-sm text-slate-400">
        课件不存在
      </div>
    );
  }

  const hasSlides = Boolean(lesson.slides_md && lesson.slides_md.trim());
  const mainMarkdown = lesson.knowledge_md?.trim() || lesson.content_md || '';
  const quickChecks = lesson.quick_checks || [];
  const examples = lesson.examples || [];

  return (
    <div className="w-full h-[calc(100vh-3.5rem)] flex overflow-hidden">
      <div className="flex-1 overflow-y-auto">
        <div className="w-full max-w-[1520px] mx-auto px-6 xl:px-8 py-6 space-y-5">
          {/* Top Action Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-200 dark:border-slate-800">
            <div className="flex items-center gap-3 min-w-0">
              <button
                type="button"
                onClick={() => navigate(`/map?node=${lesson.node_id}`)}
                className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-900 dark:hover:text-white shrink-0"
                aria-label="返回图谱"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <div className="min-w-0">
                <div className="text-xs text-slate-400 truncate">{lesson.node_title}</div>
                <h1 className="text-lg font-bold text-slate-900 dark:text-white truncate">
                  {lesson.title}
                </h1>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              {/* Lecture <-> Web PPT Segmented Switch */}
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

          {viewMode === 'slides' && hasSlides ? (
            <WebSlideViewer
              slidesMd={lesson.slides_md || ''}
              title={lesson.title}
              onDownloadPptx={handleDownloadPptx}
            />
          ) : (
            <>
              {/* Optional Video Player */}
              {lesson.video_url && (
                <div className="rounded-xl overflow-hidden border border-slate-200 dark:border-slate-800 bg-black">
                  <video controls src={lesson.video_url} className="w-full max-h-[420px]" />
                </div>
              )}

              {/* 1. Story / Scenario Intro */}
              {lesson.story_md && lesson.story_md.trim() && (
                <section className="rounded-xl bg-slate-50/90 dark:bg-slate-900/80 border border-slate-200/80 dark:border-slate-800 px-5 py-4">
                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer content={lesson.story_md} className="text-sm" />
                  </Suspense>
                </section>
              )}

              {/* 2. Core Knowledge Markdown */}
              <article className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-6 shadow-card">
                <Suspense fallback={<PageLoader compact />}>
                  <MarkdownRenderer content={mainMarkdown} />
                </Suspense>
              </article>

              {/* Interactive Runnable Blocks */}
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

              {/* 3. 6-Part Multi-Solution Golden Examples */}
              {examples.length > 0 && (
                <section className="space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                      黄金例题精讲
                    </h2>
                    <span className="text-xs text-slate-400 tabular-nums">
                      {examples.length} 题
                    </span>
                  </div>
                  {examples.map((ex, idx) => (
                    <GoldenExampleCard key={ex.id} example={ex} index={idx} />
                  ))}
                </section>
              )}

              {/* 4. Compact 2-Question Inline Quick Check -> Unlocks「练」 */}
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
                        to={`/practice?node=${lesson.node_id}`}
                        className="h-9 px-5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                      >
                        进入「练」精准闯关
                        <ArrowRight className="w-3.5 h-3.5" />
                      </Link>
                    </div>
                  )}
                </section>
              )}

              {/* Direct Practice Footer */}
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card">
                <div className="flex items-center justify-between mb-3">
                  <span className="text-sm font-semibold text-slate-900 dark:text-white">
                    对应实操闯关
                  </span>
                  <Link
                    to={`/practice?node=${lesson.node_id}`}
                    className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    进入「练」四维推题
                    <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </div>
                {lesson.linked_problems && lesson.linked_problems.length > 0 && (
                  <div className="divide-y divide-slate-100 dark:divide-slate-800">
                    {lesson.linked_problems.slice(0, 6).map((p) => (
                      <Link
                        key={p.id}
                        to={`/problems/${p.id}`}
                        className="py-2.5 flex items-center justify-between hover:text-blue-600 transition-colors text-sm"
                      >
                        <span className="font-medium text-slate-800 dark:text-slate-100">
                          {p.pid ? `${p.pid} · ` : ''}
                          {p.title}
                        </span>
                        <div className="flex items-center gap-2.5">
                          <DifficultyStars level={p.difficulty} />
                          {p.solved && <CheckCircle2 className="w-4 h-4 text-emerald-500" />}
                        </div>
                      </Link>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      <AiTutorDrawer
        open={tutorOpen}
        onClose={() => setTutorOpen(false)}
        lessonId={lesson.id}
      />
    </div>
  );
};

export default LessonPage;
