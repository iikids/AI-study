import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Library, RefreshCw, Sparkles } from 'lucide-react';
import { api } from '@/lib/api';
import type { NextProblemResponse } from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useAuthStore } from '@/stores/authStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { ProblemWorkbench } from '@/pages/ProblemWorkspacePage';

export const PracticePage: React.FC = () => {
  const { trackCode } = useWorkspaceStore();
  const user = useAuthStore((s) => s.user);
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const nodeId = searchParams.get('node') || searchParams.get('node_id') || undefined;
  const [excludeIds, setExcludeIds] = useState<string[]>([]);
  const [data, setData] = useState<NextProblemResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadNext = useCallback(
    async (excludes: string[]) => {
      setLoading(true);
      setError(null);
      try {
        const res = await api.getNextProblem({
          node_id: nodeId,
          track_code: trackCode || undefined,
          study_mode: user?.study_mode || 'foundation',
          sprint_tier: user?.sprint_target_tier || 'T1_T2',
          exclude_ids: excludes.length > 0 ? excludes.join(',') : undefined,
        });
        setData(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : '加载推荐题目失败');
      } finally {
        setLoading(false);
      }
    },
    [nodeId, trackCode, user?.study_mode, user?.sprint_target_tier]
  );

  useEffect(() => {
    setExcludeIds([]);
    loadNext([]);
  }, [loadNext]);

  const handleSkipNext = () => {
    const currId = data?.problem?.id;
    const nextExcludes = currId ? [...excludeIds.slice(-15), currId] : excludeIds;
    setExcludeIds(nextExcludes);
    loadNext(nextExcludes);
  };

  if (loading && !data) return <PageLoader />;

  if (error || !data?.problem) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-16 text-center space-y-4">
        <div className="text-sm text-slate-500">{error || '当前暂无待练推荐题'}</div>
        <div className="flex items-center justify-center gap-2.5">
          {excludeIds.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setExcludeIds([]);
                loadNext([]);
              }}
              className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200"
            >
              重新推荐
            </button>
          )}
          <Link
            to="/problems"
            className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Library className="w-3.5 h-3.5" />
            浏览全部题库
          </Link>
        </div>
      </div>
    );
  }

  const rec = data.recommendation;

  return (
    <div className="w-full h-[calc(100vh-3.5rem)] flex flex-col overflow-hidden">
      {/* Ultra-slim 4-Dim Recommendation Bar (h-10) */}
      <div className="h-10 shrink-0 px-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50/90 dark:bg-slate-950 flex items-center justify-between gap-3 text-xs overflow-x-auto">
        <div className="flex items-center gap-2 shrink-0">
          <Sparkles className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400 shrink-0" />
          {rec?.is_review && (
            <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300 font-semibold">
              遗忘保鲜
            </span>
          )}
          {rec?.gate2_cognitive_level && (
            <span className="px-1.5 py-0.5 rounded bg-blue-100/80 dark:bg-blue-950/70 text-blue-700 dark:text-blue-300 font-mono font-semibold">
              {rec.gate2_cognitive_level}
            </span>
          )}
          {rec?.problem_rating ? (
            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
              R{rec.problem_rating}
            </span>
          ) : null}
          {rec?.gate3_target_dimension_label && (
            <span className="text-slate-600 dark:text-slate-300">
              {rec.gate3_target_dimension_label}
            </span>
          )}
          {rec?.gate1_unlocked_via_solution && (
            <span className="text-emerald-700 dark:text-emerald-400 hidden lg:inline truncate max-w-[260px]">
              · 解法可达：{rec.gate1_unlocked_via_solution}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {data.alternatives && data.alternatives.length > 0 && (
            <div className="hidden xl:flex items-center gap-1">
              {data.alternatives.slice(0, 2).map((alt) => (
                <button
                  key={alt.id}
                  type="button"
                  onClick={() => navigate(`/problems/${alt.id}`)}
                  className="px-2 py-1 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-[11px] text-slate-600 dark:text-slate-300 truncate max-w-[140px]"
                  title={alt.title}
                >
                  {alt.pid} {alt.title}
                </button>
              ))}
            </div>
          )}

          <button
            type="button"
            disabled={loading}
            onClick={handleSkipNext}
            className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-slate-700 dark:text-slate-200 font-medium inline-flex items-center gap-1"
          >
            <RefreshCw className={`w-3 h-3 ${loading ? 'animate-spin' : ''}`} />
            换一题
          </button>
          <Link
            to="/problems"
            className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-slate-700 dark:text-slate-200 font-medium inline-flex items-center gap-1"
          >
            <Library className="w-3 h-3" />
            题库
          </Link>
        </div>
      </div>

      {/* Embedded Full-Height Problem Workbench */}
      <div className="flex-1 min-h-0">
        <ProblemWorkbench problem={data.problem} heightClass="h-full" />
      </div>
    </div>
  );
};

export default PracticePage;
