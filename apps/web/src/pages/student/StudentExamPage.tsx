import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Clock, FileText, Lock, Play } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { ExamListItem } from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';

export const StudentExamPage: React.FC = () => {
  const competition = useWorkspaceStore((s) => s.competition);
  const navigate = useNavigate();

  const [exams, setExams] = useState<ExamListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getExams({ competition })
      .then((res) => {
        if (active) setExams(res || []);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : '加载模考列表失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [competition]);

  if (loading) return <PageLoader />;

  return (
    <div className="max-w-[1100px] w-full mx-auto px-5 py-6 space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-bold text-slate-900 dark:text-white">全真防切屏模考</h1>
        <span className="text-xs text-slate-400 tabular-nums">{exams.length} 场</span>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 rounded-xl">
          {error}
        </div>
      )}

      {exams.length === 0 ? (
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 py-16 text-center text-sm text-slate-400">
          暂无已发布模考场次
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {exams.map((exam) => (
            <div
              key={exam.id}
              className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card flex flex-col justify-between gap-4"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-mono text-slate-400">{exam.track_code}</span>
                  {exam.strict_fullscreen && (
                    <span className="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                      <Lock className="w-3 h-3" />
                      全屏防切屏 · 禁用 AI
                    </span>
                  )}
                </div>
                <h2 className="mt-2 text-base font-bold text-slate-900 dark:text-white">
                  {exam.title}
                </h2>
                <div className="mt-2.5 flex items-center gap-4 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                  <span className="inline-flex items-center gap-1">
                    <Clock className="w-3.5 h-3.5" />
                    {exam.duration_minutes} 分钟
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <FileText className="w-3.5 h-3.5" />
                    {exam.problem_count} 题
                  </span>
                </div>
              </div>

              <div className="pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between">
                {exam.latest_attempt ? (
                  <span className="text-xs text-slate-500 tabular-nums">
                    上次得分{' '}
                    <strong className="text-slate-900 dark:text-white">
                      {exam.latest_attempt.score}/{exam.latest_attempt.max_score}
                    </strong>
                  </span>
                ) : (
                  <span className="text-xs text-slate-400">未参加</span>
                )}
                <button
                  type="button"
                  onClick={() => navigate(`/exams/${exam.id}/run`)}
                  className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                >
                  <Play className="w-3.5 h-3.5" />
                  进入模考
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default StudentExamPage;
