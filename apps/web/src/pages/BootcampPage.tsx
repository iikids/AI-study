import React, { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  CheckCircle2,
  Clock,
  Flame,
  Play,
  RotateCcw,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  BootcampFeasibility,
  BootcampPlacementStartResponse,
  BootcampScheduleResponse,
  BootcampScheduleTask,
  BootcampSummary,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';
import { HydroObjectiveRenderer, type ObjectiveAnswers } from '@/components/HydroObjectiveRenderer';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));

const FEASIBILITY_META: Record<
  BootcampFeasibility,
  { label: string; dot: string; badge: string }
> = {
  reachable: {
    label: '冲刺可达',
    dot: 'bg-emerald-500',
    badge: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
  borderline: {
    label: '临界冲刺',
    dot: 'bg-amber-500',
    badge: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  },
  foundation: {
    label: '跨阶筑基',
    dot: 'bg-orange-500',
    badge: 'bg-orange-50 text-orange-700 dark:bg-orange-950/60 dark:text-orange-300',
  },
};

const TIER_LABEL: Record<string, string> = {
  A: 'A 班 · 冲奖拔高',
  B: 'B 班 · 核心通关',
  C: 'C 班 · 夯基追赶',
};

export const BootcampPage: React.FC = () => {
  const navigate = useNavigate();

  const [camps, setCamps] = useState<BootcampSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string>('');
  const [schedule, setSchedule] = useState<BootcampScheduleResponse | null>(null);
  const [selectedDay, setSelectedDay] = useState(1);
  const [loading, setLoading] = useState(true);
  const [enrolling, setEnrolling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Inline 45-min Placement Test
  const [placement, setPlacement] = useState<BootcampPlacementStartResponse | null>(null);
  const [placementAnswers, setPlacementAnswers] = useState<Record<string, Record<string, unknown>>>({});
  const [placementSubmitting, setPlacementSubmitting] = useState(false);

  const loadCamps = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.getBootcamps();
      setCamps(list || []);
      if (list && list.length > 0) {
        const enrolled = list.find((c) => Boolean(c.my_membership));
        setSelectedId((prev) => prev || enrolled?.id || list[0].id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载集训营失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadCamps();
  }, [loadCamps]);

  const activeCamp = camps.find((c) => c.id === selectedId) || null;

  const loadSchedule = useCallback(async (campId: string) => {
    try {
      const res = await api.getBootcampSchedule(campId);
      setSchedule(res);
      setSelectedDay(res.current_day || 1);
    } catch {
      setSchedule(null);
    }
  }, []);

  useEffect(() => {
    if (!selectedId || !activeCamp?.my_membership?.placement_completed) {
      setSchedule(null);
      return;
    }
    loadSchedule(selectedId);
  }, [selectedId, activeCamp?.my_membership?.placement_completed, loadSchedule]);

  const handleEnroll = async (campId: string) => {
    setEnrolling(true);
    setError(null);
    try {
      await api.enrollBootcamp(campId);
      await loadCamps();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '报名失败');
    } finally {
      setEnrolling(false);
    }
  };

  const handleStartPlacement = async (campId: string) => {
    setError(null);
    try {
      const res = await api.startBootcampPlacement(campId);
      setPlacement(res);
      const init: Record<string, Record<string, unknown>> = {};
      res.questions.forEach((q) => {
        if (q.kind === 'oi_code') {
          const lang = q.languages?.[0] || 'cpp17';
          init[q.id] = { language: lang, code: q.starter_code?.[lang] || '' };
        } else {
          init[q.id] = { answers: {} };
        }
      });
      setPlacementAnswers(init);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '无法开启定级测');
    }
  };

  const handleSubmitPlacement = async () => {
    if (!placement || placementSubmitting) return;
    setPlacementSubmitting(true);
    setError(null);
    try {
      await api.submitBootcampPlacement(placement.bootcamp_id, placementAnswers);
      setPlacement(null);
      await loadCamps();
      await loadSchedule(placement.bootcamp_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '提交定级测失败');
    } finally {
      setPlacementSubmitting(false);
    }
  };

  const openTask = (task: BootcampScheduleTask) => {
    if (task.route) {
      navigate(task.route);
      return;
    }
    if (task.type === 'lesson') navigate(`/lessons/${task.target_id}`);
    else if (task.type === 'exam') navigate(`/exams/${task.target_id}/run`);
    else navigate(`/problems/${task.target_id}`);
  };

  if (loading) return <PageLoader />;

  // Active Placement Test View
  if (placement) {
    return (
      <div className="max-w-4xl w-full mx-auto px-5 py-6 space-y-5">
        <div className="sticky top-14 z-20 rounded-xl bg-white/95 dark:bg-slate-900/95 backdrop-blur border border-slate-200 dark:border-slate-800 px-5 py-3 shadow-card flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Flame className="w-4 h-4 text-amber-500" />
            <span className="text-sm font-bold text-slate-900 dark:text-white">
              入班定级测（{placement.duration_minutes} 分钟）
            </span>
          </div>
          <button
            type="button"
            disabled={placementSubmitting}
            onClick={handleSubmitPlacement}
            className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
          >
            {placementSubmitting ? '定级分班中...' : '交卷并生成日程'}
          </button>
        </div>

        {error && <div className="text-xs text-red-600">{error}</div>}

        <div className="space-y-5">
          {placement.questions.map((q, idx) => (
            <div
              key={q.id}
              className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-5 shadow-card space-y-4"
            >
              <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-slate-800">
                <span className="text-sm font-bold text-slate-900 dark:text-white">
                  {idx + 1}. {q.title}
                </span>
                <span className="text-xs font-mono text-slate-400">{q.pid}</span>
              </div>

              {q.kind === 'oi_code' ? (
                <div className="space-y-3">
                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer content={q.content_md} className="text-sm" />
                  </Suspense>
                  <div className="relative h-[240px] rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden">
                    <div className="absolute inset-0">
                      <Suspense fallback={<PageLoader compact />}>
                        <CodeEditor
                          value={String(placementAnswers[q.id]?.code || '')}
                          onChange={(v) =>
                            setPlacementAnswers((prev) => ({
                              ...prev,
                              [q.id]: { ...(prev[q.id] || {}), code: v },
                            }))
                          }
                          language={String(placementAnswers[q.id]?.language || 'cpp17')}
                          height="100%"
                        />
                      </Suspense>
                    </div>
                  </div>
                </div>
              ) : (
                <HydroObjectiveRenderer
                  markdown={q.content_md}
                  answers={(placementAnswers[q.id]?.answers as ObjectiveAnswers) || {}}
                  onChange={(next) =>
                    setPlacementAnswers((prev) => ({ ...prev, [q.id]: { answers: next } }))
                  }
                />
              )}
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (camps.length === 0) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-16 text-center text-sm text-slate-400">
        当前暂无开放中的集训营
      </div>
    );
  }

  const membership = activeCamp?.my_membership;
  const activeDayPlan =
    schedule?.days.find((d) => d.day_index === selectedDay) || schedule?.days[0];
  const feasKey = (schedule?.member.feasibility || membership?.feasibility) as
    | BootcampFeasibility
    | undefined;
  const feasMeta = feasKey ? FEASIBILITY_META[feasKey] : null;

  return (
    <div className="max-w-[1320px] w-full mx-auto px-5 py-6 space-y-5">
      {/* Camp Switcher */}
      {camps.length > 1 && (
        <div className="flex flex-wrap items-center gap-2">
          {camps.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => setSelectedId(c.id)}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
                c.id === selectedId
                  ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                  : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
              }`}
            >
              {c.name}
            </button>
          ))}
        </div>
      )}

      {error && <div className="text-xs text-red-600">{error}</div>}

      {activeCamp && !membership && (
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-6 shadow-card flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <h1 className="text-lg font-bold text-slate-900 dark:text-white">{activeCamp.name}</h1>
            <div className="text-xs text-slate-500 tabular-nums">
              {activeCamp.days} 天 · 每日 {activeCamp.daily_hours}h · 目标 {activeCamp.target_award}
            </div>
          </div>
          <button
            type="button"
            disabled={enrolling}
            onClick={() => handleEnroll(activeCamp.id)}
            className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
          >
            {enrolling ? '报名中...' : '加入集训营'}
          </button>
        </div>
      )}

      {activeCamp && membership && !membership.placement_completed && (
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-6 shadow-card flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-600">
              <Flame className="w-3.5 h-3.5" />
              <span>{activeCamp.name}</span>
            </div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-white">
              入班定级测（45 分钟）
            </h1>
            <div className="text-xs text-slate-500">
              自动分配 A/B/C 班并生成 {activeCamp.days} 天专属日程
            </div>
          </div>
          <button
            type="button"
            onClick={() => handleStartPlacement(activeCamp.id)}
            className="h-10 px-5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold inline-flex items-center gap-2"
          >
            <Play className="w-4 h-4" />
            开始定级测
          </button>
        </div>
      )}

      {/* Active Placed Bootcamp Schedule Board */}
      {schedule && (
        <>
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="text-base font-bold text-slate-900 dark:text-white">
                    {schedule.bootcamp.name}
                  </h1>
                  {schedule.member.tier && (
                    <span className="px-2 py-0.5 rounded-md bg-blue-600 text-white text-xs font-bold">
                      {TIER_LABEL[schedule.member.tier] || `${schedule.member.tier} 班`}
                    </span>
                  )}
                  {feasMeta && (
                    <span
                      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-xs font-semibold ${feasMeta.badge}`}
                    >
                      <span className={`w-2 h-2 rounded-full ${feasMeta.dot}`} />
                      {feasMeta.label}
                    </span>
                  )}
                </div>
                {schedule.member.sub_goal && (
                  <div className="text-xs text-slate-600 dark:text-slate-300">
                    {schedule.member.sub_goal}
                  </div>
                )}
              </div>

              {/* Award Readiness Meter */}
              <div className="w-full sm:w-72 space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-500">拿奖达成度</span>
                  <span className="font-bold text-slate-900 dark:text-white tabular-nums">
                    {Math.round(schedule.member.award_readiness)}%
                  </span>
                </div>
                <div className="h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-blue-600 transition-all"
                    style={{
                      width: `${Math.min(100, Math.max(0, schedule.member.award_readiness))}%`,
                    }}
                  />
                </div>
                <div className="flex items-center justify-between text-[11px] text-slate-400 tabular-nums">
                  <span>绿灯 {Math.round(schedule.member.readiness_breakdown.core_green_rate)}%</span>
                  <span>Rating {Math.round(schedule.member.readiness_breakdown.rating_rate)}%</span>
                  <span>模考 {Math.round(schedule.member.readiness_breakdown.mock_rate)}%</span>
                </div>
              </div>
            </div>

            {/* Day Selector Strip */}
            <div className="flex items-center gap-1.5 overflow-x-auto pt-2 border-t border-slate-100 dark:border-slate-800">
              {schedule.days.map((d) => (
                <button
                  key={d.day_index}
                  type="button"
                  onClick={() => setSelectedDay(d.day_index)}
                  className={`h-8 px-3 rounded-lg text-xs font-semibold shrink-0 inline-flex items-center gap-1.5 tabular-nums transition-colors ${
                    d.day_index === selectedDay
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
                  }`}
                >
                  <span>Day {d.day_index}</span>
                  {d.day_type === 'exam' && (
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
                  )}
                </button>
              ))}
            </div>
          </div>

          {/* Today's 4-Block Schedule */}
          {activeDayPlan && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {activeDayPlan.blocks.map((block) => (
                <section
                  key={block.slot}
                  className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden flex flex-col"
                >
                  <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between bg-slate-50/60 dark:bg-slate-800/30">
                    <span className="text-xs font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                      <Clock className="w-3.5 h-3.5 text-blue-600" />
                      {block.title}
                    </span>
                    <span className="text-[11px] text-slate-400 tabular-nums">
                      {block.tasks.length} 项
                    </span>
                  </div>
                  <div className="divide-y divide-slate-100 dark:divide-slate-800 flex-1">
                    {block.tasks.length === 0 ? (
                      <div className="py-8 text-center text-xs text-slate-400">暂无任务</div>
                    ) : (
                      block.tasks.map((t, idx) => (
                        <button
                          key={`${t.target_id || t.route || t.title}-${idx}`}
                          type="button"
                          onClick={() => openTask(t)}
                          className="w-full text-left px-4 py-3 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors flex items-center justify-between gap-3 group"
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              {t.completed && (
                                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                              )}
                              <span className="text-xs font-medium text-slate-800 dark:text-slate-100 truncate">
                                {t.title}
                              </span>
                            </div>
                            {t.node_title && (
                              <div className="text-[11px] text-slate-400 truncate mt-0.5">
                                {t.node_title}
                              </div>
                            )}
                          </div>
                          <ArrowRight className="w-3.5 h-3.5 text-slate-300 group-hover:text-blue-600 shrink-0" />
                        </button>
                      ))
                    )}
                  </div>
                </section>
              ))}
            </div>
          )}

          {/* Upsolve Queue */}
          {schedule.upsolve_queue && schedule.upsolve_queue.length > 0 && (
            <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card space-y-2.5">
              <div className="flex items-center gap-2 text-xs font-bold text-slate-900 dark:text-white">
                <RotateCcw className="w-3.5 h-3.5 text-amber-500" />
                <span>待补题清单 ({schedule.upsolve_queue.length})</span>
              </div>
              <div className="flex flex-wrap gap-2">
                {schedule.upsolve_queue.map((p) => (
                  <Link
                    key={p.id}
                    to={`/problems/${p.id}`}
                    className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-medium text-slate-700 dark:text-slate-200"
                  >
                    {p.pid} · {p.title}
                  </Link>
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
};

export default BootcampPage;
