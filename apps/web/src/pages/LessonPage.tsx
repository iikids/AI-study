import React, { lazy, Suspense, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Play,
  Sparkles,
} from 'lucide-react';
import { api } from '@/lib/api';
import type {
  CodeRunResponse,
  InteractiveCodeBlock,
  InteractivePromptBlock,
  LessonDetail,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars, VerdictBadge } from '@/components/ui/StatusBadge';
import { AiTutorDrawer } from '@/components/AiTutorDrawer';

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

export const LessonPage: React.FC = () => {
  const { lessonId } = useParams<{ lessonId: string }>();
  const navigate = useNavigate();

  const [lesson, setLesson] = useState<LessonDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [completing, setCompleting] = useState(false);
  const [tutorOpen, setTutorOpen] = useState(false);

  useEffect(() => {
    if (!lessonId) return;
    let active = true;
    setLoading(true);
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

  if (loading) return <PageLoader />;
  if (!lesson) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-12 text-center text-sm text-slate-400">
        课件不存在
      </div>
    );
  }

  return (
    <div className="w-full h-[calc(100vh-3.5rem)] flex overflow-hidden">
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-4xl mx-auto px-6 py-6 space-y-6">
          {/* Top Action Bar */}
          <div className="flex items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
            <div className="flex items-center gap-3 min-w-0">
              <button
                type="button"
                onClick={() => navigate(`/map?node=${lesson.node_id}`)}
                className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-900 dark:hover:text-white"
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

            <div className="flex items-center gap-2 shrink-0">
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
                AI 助教
              </button>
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
                {lesson.completed ? '已完成' : '标记已学'}
              </button>
            </div>
          </div>

          {/* Optional Video Player Slot */}
          {lesson.video_url && (
            <div className="rounded-xl overflow-hidden border border-slate-200 dark:border-slate-800 bg-black">
              <video controls src={lesson.video_url} className="w-full max-h-[420px]" />
            </div>
          )}

          {/* Markdown Content */}
          <article className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-6 shadow-card">
            <Suspense fallback={<PageLoader compact />}>
              <MarkdownRenderer content={lesson.content_md} />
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

          {/* Linked Practice Problems */}
          {lesson.linked_problems && lesson.linked_problems.length > 0 && (
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card">
              <div className="flex items-center justify-between mb-3">
                <span className="text-sm font-semibold text-slate-900 dark:text-white">
                  对应练习
                </span>
                <Link
                  to={`/problems/${lesson.linked_problems[0].id}`}
                  className="h-8 px-3.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                >
                  开始对应练习
                  <ArrowRight className="w-3.5 h-3.5" />
                </Link>
              </div>
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {lesson.linked_problems.map((p) => (
                  <Link
                    key={p.id}
                    to={`/problems/${p.id}`}
                    className="py-2.5 flex items-center justify-between hover:text-blue-600 transition-colors text-sm"
                  >
                    <span className="font-medium text-slate-800 dark:text-slate-100">
                      {p.title}
                    </span>
                    <div className="flex items-center gap-2.5">
                      <DifficultyStars level={p.difficulty} />
                      {p.solved && <CheckCircle2 className="w-4 h-4 text-emerald-500" />}
                    </div>
                  </Link>
                ))}
              </div>
            </div>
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
