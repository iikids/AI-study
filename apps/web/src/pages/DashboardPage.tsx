import React, { lazy, Suspense, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  BookOpen,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Code2,
  Network,
  RotateCcw,
  ShieldAlert,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { AdaptiveTask, DashboardResponse } from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';

const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

const TASK_TYPE_META: Record<
  AdaptiveTask['task_type'],
  { label: string; icon: React.ReactNode; pillClass: string }
> = {
  lesson: {
    label: '精学',
    icon: <BookOpen className="w-3.5 h-3.5" />,
    pillClass: 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
  },
  problem: {
    label: '实操',
    icon: <Code2 className="w-3.5 h-3.5" />,
    pillClass: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
  },
  review: {
    label: '复刷',
    icon: <RotateCcw className="w-3.5 h-3.5" />,
    pillClass: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  },
  diagnostic: {
    label: '诊断',
    icon: <ClipboardCheck className="w-3.5 h-3.5" />,
    pillClass: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
};

export const DashboardPage: React.FC = () => {
  const { competition, trackCode } = useWorkspaceStore();
  const navigate = useNavigate();

  const [data, setData] = useState<DashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getDashboard({ track_code: trackCode || undefined, competition })
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err?.message || '加载失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [trackCode, competition]);

  const openTask = (task: AdaptiveTask) => {
    if (task.task_type === 'lesson') {
      navigate(`/lessons/${task.target_id}`);
    } else if (task.task_type === 'diagnostic') {
      navigate('/diagnostic');
    } else {
      navigate(`/problems/${task.target_id}`);
    }
  };

  if (loading && !data) return <PageLoader />;
  if (error || !data) {
    return (
      <div className="max-w-5xl mx-auto w-full px-6 py-12 text-center text-sm text-slate-500">
        {error || '暂无数据'}
      </div>
    );
  }

  return (
    <div className="max-w-[1320px] w-full mx-auto px-5 py-6 space-y-5">
      {/* Active Exam Lock Strip (only if actually locked) */}
      {data.active_exam_lock?.locked && data.active_exam_lock.exam_id && (
        <div className="rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 px-4 py-2.5 flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-medium text-amber-800 dark:text-amber-300">
            <ShieldAlert className="w-4 h-4" />
            <span>模考进行中，AI 助教已锁定</span>
          </div>
          <Link
            to={`/exams/${data.active_exam_lock.exam_id}/run`}
            className="text-xs font-semibold text-amber-900 dark:text-amber-200 hover:underline"
          >
            返回考场
          </Link>
        </div>
      )}

      {/* Top Metrics Row */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>阶段掌握度</span>
            <span className="tabular-nums">
              {data.stage_progress.mastered_nodes}/{data.stage_progress.total_nodes} 节点
            </span>
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {Math.round(data.overall_mastery)}%
            </span>
            <span className="text-xs text-slate-400 truncate">{data.track.name}</span>
          </div>
          <div className="mt-2.5 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
            <div
              className="h-full rounded-full bg-blue-600 transition-all"
              style={{ width: `${Math.min(100, Math.max(0, data.overall_mastery))}%` }}
            />
          </div>
        </div>

        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>备赛倒计时</span>
            <CalendarClock className="w-3.5 h-3.5 text-slate-400" />
          </div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {data.exam_countdown_days !== null ? data.exam_countdown_days : '—'}
            </span>
            {data.exam_countdown_days !== null && (
              <span className="text-xs text-slate-400">天</span>
            )}
          </div>
          <div className="mt-2 text-xs text-slate-400 truncate">
            {data.track.stage || data.track.code}
          </div>
        </div>

        <Link
          to="/mistakes"
          className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 hover:border-blue-300 dark:hover:border-blue-700 p-4 shadow-card transition-colors"
        >
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>待复刷错题</span>
            <RotateCcw className="w-3.5 h-3.5 text-amber-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {data.stats.due_reviews_count}
            </span>
            <span className="text-xs text-slate-400 tabular-nums">
              已解 {data.stats.solved_count} 题
            </span>
          </div>
          <div className="mt-2 text-xs text-blue-600 dark:text-blue-400 font-medium">
            进入错题本 →
          </div>
        </Link>

        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card flex flex-col justify-between">
          <div className="text-xs text-slate-500 dark:text-slate-400">快捷入口</div>
          <div className="mt-2 grid grid-cols-3 gap-1.5">
            <Link
              to="/diagnostic"
              className="flex flex-col items-center justify-center py-2 rounded-lg bg-slate-50 dark:bg-slate-800/80 hover:bg-blue-50 dark:hover:bg-blue-950/50 text-slate-700 dark:text-slate-200 hover:text-blue-600 transition-colors gap-1"
            >
              <ClipboardCheck className="w-4 h-4" />
              <span className="text-[11px] font-medium">诊断</span>
            </Link>
            <Link
              to="/map"
              className="flex flex-col items-center justify-center py-2 rounded-lg bg-slate-50 dark:bg-slate-800/80 hover:bg-blue-50 dark:hover:bg-blue-950/50 text-slate-700 dark:text-slate-200 hover:text-blue-600 transition-colors gap-1"
            >
              <Network className="w-4 h-4" />
              <span className="text-[11px] font-medium">图谱</span>
            </Link>
            <Link
              to="/exams"
              className="flex flex-col items-center justify-center py-2 rounded-lg bg-slate-50 dark:bg-slate-800/80 hover:bg-blue-50 dark:hover:bg-blue-950/50 text-slate-700 dark:text-slate-200 hover:text-blue-600 transition-colors gap-1"
            >
              <BookOpen className="w-4 h-4" />
              <span className="text-[11px] font-medium">模考</span>
            </Link>
          </div>
        </div>
      </div>

      {/* Main Content: Today's Adaptive Tasks + Mastery Radar */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <section className="lg:col-span-7 rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card flex flex-col">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              今日靶向任务
            </h2>
            <span className="text-xs text-slate-400 tabular-nums">
              {data.today_tasks.length} 项
            </span>
          </div>

          {data.today_tasks.length === 0 ? (
            <div className="flex-1 py-14 flex flex-col items-center justify-center gap-3 text-slate-400">
              <span className="text-sm">当前无待办任务</span>
              <Link
                to="/diagnostic"
                className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
              >
                开始学情诊断
              </Link>
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {data.today_tasks.map((task) => {
                const meta = TASK_TYPE_META[task.task_type] || TASK_TYPE_META.problem;
                return (
                  <button
                    key={task.id}
                    type="button"
                    onClick={() => openTask(task)}
                    className="w-full text-left px-5 py-3.5 hover:bg-slate-50/90 dark:hover:bg-slate-800/50 transition-colors flex items-center justify-between gap-4 group"
                  >
                    <div className="flex items-start gap-3 min-w-0">
                      <span
                        className={`mt-0.5 inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium shrink-0 ${meta.pillClass}`}
                      >
                        {meta.icon}
                        {meta.label}
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-medium text-slate-900 dark:text-slate-100 truncate">
                            {task.title}
                          </span>
                          {task.completed && (
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                          )}
                        </div>
                        <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-400 truncate">
                          <span>{task.node_title}</span>
                          {task.reason && (
                            <>
                              <span>·</span>
                              <span className="truncate">{task.reason}</span>
                            </>
                          )}
                        </div>
                      </div>
                    </div>
                    <ArrowRight className="w-4 h-4 text-slate-300 group-hover:text-blue-600 group-hover:translate-x-0.5 transition-all shrink-0" />
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <section className="lg:col-span-5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card flex flex-col">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              能力雷达
            </h2>
            <Link
              to="/map"
              className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline"
            >
              知识图谱
            </Link>
          </div>
          <div className="p-4 flex-1 flex flex-col justify-center">
            <Suspense fallback={<PageLoader compact />}>
              <MasteryRadarChart data={data.radar || []} height={260} />
            </Suspense>
            {data.radar && data.radar.length > 0 && (
              <div className="mt-2 pt-3 border-t border-slate-100 dark:border-slate-800 grid grid-cols-2 gap-x-4 gap-y-1.5">
                {data.radar.map((item) => (
                  <div
                    key={item.dimension}
                    className="flex items-center justify-between text-xs"
                  >
                    <span className="text-slate-500 dark:text-slate-400 truncate">
                      {item.dimension}
                    </span>
                    <span className="font-semibold text-slate-800 dark:text-slate-200 tabular-nums">
                      {Math.round(item.score)}%
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
};

export default DashboardPage;
