import React, { lazy, Suspense, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Award,
  BookOpen,
  CheckCircle2,
  Compass,
  Flame,
  GraduationCap,
  Play,
  RotateCcw,
  Target,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { ExamReadinessResponse, StudentHomeResponse } from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { ExamReadinessCard } from '@/components/ExamReadinessCard';

const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

const FEASIBILITY_META: Record<string, { label: string; cls: string }> = {
  reachable: {
    label: '冲刺可达',
    cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
  borderline: {
    label: '临界冲刺',
    cls: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  },
  foundation: {
    label: '跨阶筑基',
    cls: 'bg-orange-50 text-orange-700 dark:bg-orange-950/60 dark:text-orange-300',
  },
};

function resolveCtaStepBadge(step?: string): string {
  const s = (step || '').trim().toLowerCase();
  if (s === 'diagnose' || s === 'test' || s === '测') return '测';
  if (s === 'practice' || s === '练') return '练';
  if (s === 'exam' || s === '考') return '考';
  if (s === 'review' || s === '错题' || s === '复刷') return '复刷';
  if (s === 'learn' || s === '学') return '学';
  return step || '学';
}

function resolveCtaButtonLabel(step?: string): string {
  const s = (step || '').trim().toLowerCase();
  if (s === 'diagnose' || s === '测' || s === 'test') return '去定级测评';
  if (s === 'practice' || s === '练') return '去刷题闯关';
  if (s === 'exam' || s === '考') return '去参加模考';
  if (s === 'review' || s === '错题' || s === '复刷') return '去复刷错题';
  if (s === 'learn' || s === '学') return '继续学习';
  return '立即开始';
}

function resolveCtaRoute(cta: StudentHomeResponse['primary_cta']): string {
  const base = cta.route || '/student/learn';
  if (base.startsWith('/student/learn')) {
    if (cta.node_id) return `/student/learn?node=${encodeURIComponent(cta.node_id)}`;
    if (cta.lesson_id) return `/student/learn?lesson=${encodeURIComponent(cta.lesson_id)}`;
    return '/student/learn';
  }
  if (base.startsWith('/student/practice')) {
    if (cta.node_id) return `/student/practice?node=${encodeURIComponent(cta.node_id)}`;
    return '/student/practice';
  }
  if (base.startsWith('/lessons/') && cta.lesson_id) {
    return `/student/learn?lesson=${encodeURIComponent(cta.lesson_id)}`;
  }
  if (base === '/diagnostic') return '/student/test';
  if (base === '/map') return '/student/learn';
  if (base === '/practice') {
    return cta.node_id
      ? `/student/practice?node=${encodeURIComponent(cta.node_id)}`
      : '/student/practice';
  }
  if (base === '/exams') return '/student/exam';
  return base;
}

function resolveBootcampTaskRoute(task: {
  type: string;
  target_id: string;
  route?: string;
}): string {
  if (task.type === 'lesson') {
    return `/student/learn?lesson=${encodeURIComponent(task.target_id)}`;
  }
  if (task.type === 'exam') {
    return `/exams/${encodeURIComponent(task.target_id)}/run`;
  }
  if (task.type === 'problem' || task.type === 'upsolve' || task.type === 'review') {
    return `/student/problems/${encodeURIComponent(task.target_id)}`;
  }
  return task.route || '/student/practice';
}

export const StudentHomePage: React.FC = () => {
  const competition = useWorkspaceStore((s) => s.competition);
  const navigate = useNavigate();

  const [data, setData] = useState<StudentHomeResponse | null>(null);
  const [readiness, setReadiness] = useState<ExamReadinessResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [onboardingBusy, setOnboardingBusy] = useState<'zero_basis' | 'experienced' | null>(null);
  const [onboardingError, setOnboardingError] = useState<string | null>(null);

  const handleOnboardingChoice = async (mode: 'zero_basis' | 'experienced') => {
    if (onboardingBusy) return;
    setOnboardingBusy(mode);
    setOnboardingError(null);
    try {
      const res = await api.submitStudentOnboarding(mode);
      if (mode === 'zero_basis') {
        const nodeId = res.first_node?.id || data?.first_node?.id || 'p0_01_computer_env';
        navigate(`/student/learn?node=${encodeURIComponent(nodeId)}`);
      } else {
        navigate(res.recommended_route || '/student/test');
      }
    } catch (err) {
      setOnboardingError(err instanceof ApiError ? err.message : '设置学习起点失败，请重试');
      setOnboardingBusy(null);
    }
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    Promise.all([
      api.getStudentHome({ competition }),
      competition === 'oi'
        ? api.getStudentExamReadiness().catch(() => null)
        : Promise.resolve(null),
    ])
      .then(([homeRes, readinessRes]) => {
        if (!active) return;
        setData(homeRes);
        setReadiness(readinessRes);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : '加载首页数据失败');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [competition]);

  if (loading) return <PageLoader />;
  if (error || !data) {
    return (
      <div className="max-w-3xl mx-auto px-5 py-16 text-center text-sm text-slate-400">
        {error || '暂无学习数据'}
      </div>
    );
  }

  const { student, current_stage, radar_5dim, today_progress, primary_cta, phase_summary, active_bootcamp } =
    data;

  const coreGreenPct = Math.min(
    100,
    Math.round(
      current_stage.core_green_rate <= 1 && current_stage.core_total_count > 0
        ? current_stage.core_green_rate * 100
        : current_stage.core_green_rate
    )
  );
  const ratingPct = Math.min(
    100,
    current_stage.rating_target > 0
      ? Math.round((current_stage.oi_rating / current_stage.rating_target) * 100)
      : 100
  );
  const ctaUrl = resolveCtaRoute(primary_cta);
  const ctaBtnLabel = resolveCtaButtonLabel(primary_cta.step);
  const showOnboardingCard = Boolean(data.needs_onboarding);

  return (
    <div className="w-full max-w-[1560px] mx-auto px-6 xl:px-8 py-6 space-y-5">
      {/* V6 Zero-Basis vs Experienced 2-Choice Onboarding Card */}
      {showOnboardingCard && (
        <section
          data-testid="student-onboarding-card"
          className="rounded-2xl bg-white dark:bg-slate-900 border border-blue-200/90 dark:border-blue-900/70 shadow-card p-5 space-y-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                选择你的 C++ 学习起点
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                系统将按你的当前基础匹配最合适的起点与 68 节课程路线
              </p>
            </div>
            {onboardingError && (
              <span className="text-xs text-red-600 dark:text-red-400">{onboardingError}</span>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
            <button
              type="button"
              data-testid="onboarding-zero-basis-btn"
              disabled={onboardingBusy !== null}
              onClick={() => void handleOnboardingChoice('zero_basis')}
              className="group text-left rounded-xl border border-slate-200 dark:border-slate-700 hover:border-blue-500 bg-slate-50/70 dark:bg-slate-800/50 hover:bg-blue-50/40 dark:hover:bg-blue-950/30 p-4 flex items-center justify-between gap-4 transition-all disabled:opacity-60"
            >
              <div className="flex items-start gap-3 min-w-0">
                <div className="w-10 h-10 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                  <GraduationCap className="w-5 h-5" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-bold text-slate-900 dark:text-white">
                    我是纯零基础 → 从第 1 课轻松开始
                  </div>
                  <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    跳过定级测，直接从认识电脑与第一行 C++ 起步
                  </div>
                </div>
              </div>
              <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-blue-600 shrink-0 transition-transform group-hover:translate-x-0.5" />
            </button>

            <button
              type="button"
              data-testid="onboarding-experienced-btn"
              disabled={onboardingBusy !== null}
              onClick={() => void handleOnboardingChoice('experienced')}
              className="group text-left rounded-xl border border-slate-200 dark:border-slate-700 hover:border-blue-500 bg-slate-50/70 dark:bg-slate-800/50 hover:bg-blue-50/40 dark:hover:bg-blue-950/30 p-4 flex items-center justify-between gap-4 transition-all disabled:opacity-60"
            >
              <div className="flex items-start gap-3 min-w-0">
                <div className="w-10 h-10 rounded-xl bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
                  <Compass className="w-5 h-5" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-bold text-slate-900 dark:text-white">
                    我学过 C++ → 测一测自动定级跳级
                  </div>
                  <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    摸底当前算法水平，自动免修已掌握的基础章节
                  </div>
                </div>
              </div>
              <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-blue-600 shrink-0 transition-transform group-hover:translate-x-0.5" />
            </button>
          </div>
        </section>
      )}

      {/* Row 1: Primary Learning Focus + 5-Dim Capability Radar */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left: Assigned Stage + Single Primary CTA + Today's Progress */}
        <section className="lg:col-span-7 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6 flex flex-col justify-between gap-6">
          <div className="space-y-4">
            {/* Stage & Rating Header */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-1">
                <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                  <span className="font-semibold text-blue-600 dark:text-blue-400">
                    {current_stage.target_exam}
                  </span>
                  {student.campus_name && (
                    <>
                      <span>·</span>
                      <span>{student.campus_name}</span>
                    </>
                  )}
                </div>
                <h1 className="text-xl font-bold text-slate-900 dark:text-white tracking-tight">
                  {current_stage.title}
                </h1>
              </div>

              <div className="px-3.5 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/80 border border-slate-200/70 dark:border-slate-700 text-right">
                <div className="text-[11px] text-slate-400 font-medium">OI Rating</div>
                <div className="text-lg font-bold font-mono text-slate-900 dark:text-white tabular-nums leading-tight">
                  {student.oi_rating}
                </div>
              </div>
            </div>

            {/* Dual-Condition Upgrade Progress */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5 pt-1">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500 dark:text-slate-400">本阶核心绿灯</span>
                  <span className="font-semibold text-slate-800 dark:text-slate-200 tabular-nums">
                    {current_stage.core_green_count} / {current_stage.core_total_count} ({coreGreenPct}%)
                  </span>
                </div>
                <div className="h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-emerald-500 transition-all duration-300"
                    style={{ width: `${coreGreenPct}%` }}
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500 dark:text-slate-400">
                    晋级 {current_stage.next_stage_title.split('·')[0].trim()} 目标分
                  </span>
                  <span className="font-semibold text-slate-800 dark:text-slate-200 font-mono tabular-nums">
                    {current_stage.oi_rating} / {current_stage.rating_target}
                  </span>
                </div>
                <div className="h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-blue-600 transition-all duration-300"
                    style={{ width: `${ratingPct}%` }}
                  />
                </div>
              </div>
            </div>

            <div className="text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
              本阶段已绿 {current_stage.core_green_count}/{current_stage.core_total_count} 节，达 75% + 过阶段考即晋级下一阶段
            </div>
          </div>

          {/* Primary Single CTA */}
          <div className="rounded-xl bg-slate-50/90 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80 p-4 flex flex-wrap items-center justify-between gap-4">
            <div className="min-w-0 space-y-0.5">
              <div className="flex items-center gap-2">
                <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-bold">
                  {resolveCtaStepBadge(primary_cta.step)}
                </span>
                <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
                  {primary_cta.title}
                </span>
              </div>
              {primary_cta.subtitle && (
                <div className="text-xs text-slate-500 dark:text-slate-400 truncate">
                  {primary_cta.subtitle}
                </div>
              )}
            </div>

            <div className="flex items-center gap-2.5 shrink-0">
              {!showOnboardingCard && data.first_node && today_progress.mastered_nodes === 0 && (
                <Link
                  to={`/student/learn?node=${encodeURIComponent(data.first_node.id)}`}
                  className="text-xs font-medium text-slate-500 hover:text-blue-600 dark:text-slate-400 dark:hover:text-blue-400"
                >
                  从第 1 课开始
                </Link>
              )}
              <button
                type="button"
                data-testid="home-primary-cta-btn"
                onClick={() => navigate(ctaUrl)}
                className="h-10 px-5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold inline-flex items-center gap-2 shadow-sm transition-colors shrink-0"
              >
                {ctaBtnLabel}
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Compact Today's Progress Strip */}
          <div className="grid grid-cols-3 gap-3 pt-1 border-t border-slate-100 dark:border-slate-800">
            <div className="flex items-center gap-2.5 pt-3">
              <div className="w-8 h-8 rounded-lg bg-blue-50 dark:bg-blue-950/50 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
                <Target className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[11px] text-slate-400">今日刷题</div>
                <div className="text-sm font-bold text-slate-900 dark:text-white tabular-nums">
                  {today_progress.solved_today} / {today_progress.target_daily}
                </div>
              </div>
            </div>

            <Link
              to="/student/learn"
              className="flex items-center gap-2.5 pt-3 hover:opacity-80 transition-opacity"
            >
              <div className="w-8 h-8 rounded-lg bg-emerald-50 dark:bg-emerald-950/50 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                <CheckCircle2 className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[11px] text-slate-400">全大纲掌握</div>
                <div className="text-sm font-bold text-slate-900 dark:text-white tabular-nums">
                  {today_progress.mastered_nodes} / {today_progress.total_nodes}
                </div>
              </div>
            </Link>

            <Link
              to="/student/practice?tab=mistakes"
              className="flex items-center gap-2.5 pt-3 hover:opacity-80 transition-opacity"
            >
              <div className="w-8 h-8 rounded-lg bg-amber-50 dark:bg-amber-950/50 text-amber-600 dark:text-amber-400 flex items-center justify-center shrink-0">
                <RotateCcw className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[11px] text-slate-400">待复刷错题</div>
                <div className="text-sm font-bold text-slate-900 dark:text-white tabular-nums">
                  {today_progress.due_reviews}
                </div>
              </div>
            </Link>
          </div>
        </section>

        {/* Right: 5-Dim Mastery Radar */}
        <section className="lg:col-span-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 flex flex-col">
          <div className="flex items-center justify-between mb-1">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">五维竞赛能力</h2>
            <Link
              to="/student/test"
              className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline"
            >
              综合测评 →
            </Link>
          </div>
          <div className="flex-1 flex items-center justify-center min-h-[245px]">
            <Suspense fallback={<PageLoader compact />}>
              <MasteryRadarChart data={radar_5dim || []} height={245} />
            </Suspense>
          </div>
        </section>
      </div>

      {/* Row 1.5: V5.2 Real-Time Competition Exam Readiness & Top Boost Nodes */}
      {readiness && (
        <ExamReadinessCard
          data={readiness}
          onStartNode={(nodeId) => navigate(`/student/learn?node=${encodeURIComponent(nodeId)}`)}
        />
      )}

      {/* Row 2 (Conditional): Embedded Today's Bootcamp Schedule — ONLY if enrolled */}
      {active_bootcamp && (
        <section className="rounded-2xl bg-white dark:bg-slate-900 border border-amber-200/90 dark:border-amber-900/60 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-amber-100 dark:border-amber-900/40 bg-amber-50/40 dark:bg-amber-950/20 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <Flame className="w-4 h-4 text-amber-500 shrink-0" />
              <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
                今日集训日程 · {active_bootcamp.name}
              </span>
              <span className="px-2 py-0.5 rounded bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-[11px] font-mono font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                Day {active_bootcamp.current_day} / {active_bootcamp.total_days}
              </span>
              {active_bootcamp.tier && (
                <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-bold">
                  {active_bootcamp.tier} 班
                </span>
              )}
              {active_bootcamp.feasibility && FEASIBILITY_META[active_bootcamp.feasibility] && (
                <span
                  className={`px-2 py-0.5 rounded text-[11px] font-semibold ${
                    FEASIBILITY_META[active_bootcamp.feasibility].cls
                  }`}
                >
                  {FEASIBILITY_META[active_bootcamp.feasibility].label}
                </span>
              )}
            </div>

            <div className="flex items-center gap-3 text-xs tabular-nums">
              <span className="text-slate-500 dark:text-slate-400">
                拿奖达成度{' '}
                <strong className="text-slate-900 dark:text-white">
                  {Math.round(active_bootcamp.award_readiness)}%
                </strong>
              </span>
              {active_bootcamp.upsolve_count > 0 && (
                <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300 font-semibold">
                  待补题 {active_bootcamp.upsolve_count}
                </span>
              )}
            </div>
          </div>

          <div className="p-5">
            {!active_bootcamp.placement_completed ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs text-slate-600 dark:text-slate-300">
                  目标：{active_bootcamp.target_award_name} · 完成入营定级测后自动生成每日课表
                </div>
                <Link
                  to="/student/test"
                  className="h-8 px-4 rounded-lg bg-amber-500 hover:bg-amber-600 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                >
                  <Play className="w-3.5 h-3.5" />
                  开始定级测评
                </Link>
              </div>
            ) : active_bootcamp.today_plan?.blocks &&
              active_bootcamp.today_plan.blocks.length > 0 ? (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
                {active_bootcamp.today_plan.blocks.map((block, bIdx) => (
                  <div
                    key={`${block.slot}-${bIdx}`}
                    className="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/50 p-3.5 space-y-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-900 dark:text-white">
                        {block.title}
                      </span>
                      <span className="text-[11px] font-mono text-slate-400">{block.slot}</span>
                    </div>
                    <div className="space-y-1.5">
                      {(block.tasks || []).map((t, tIdx) => (
                        <Link
                          key={`${t.target_id}-${tIdx}`}
                          to={resolveBootcampTaskRoute(t)}
                          className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200/70 dark:border-slate-800 hover:border-blue-500 text-xs transition-colors"
                        >
                          <span className="truncate font-medium text-slate-700 dark:text-slate-200">
                            {t.title}
                          </span>
                          {t.completed ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                          ) : (
                            <ArrowRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                          )}
                        </Link>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-xs text-slate-500 dark:text-slate-400 flex items-center justify-between">
                <span>{active_bootcamp.sub_goal || active_bootcamp.target_award_name}</span>
                <Link
                  to="/student/learn"
                  className="text-blue-600 dark:text-blue-400 font-semibold hover:underline"
                >
                  前往 68 节主线课程 →
                </Link>
              </div>
            )}
          </div>
        </section>
      )}

      {/* Row 3: 6-Phase 68-Node Mastery Strip */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            六阶 68 知识点进度
          </h2>
          <Link
            to="/student/learn"
            className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline"
          >
            打开完整课程大纲 →
          </Link>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {(phase_summary || []).map((p) => {
            const pct =
              p.total_nodes > 0 ? Math.round((p.mastered_nodes / p.total_nodes) * 100) : 0;
            const isCurrent = p.phase === current_stage.phase;
            return (
              <Link
                key={p.phase}
                to={`/student/learn?phase=${p.phase}`}
                className={`rounded-xl p-3.5 border transition-all bg-white dark:bg-slate-900 shadow-card hover:border-blue-500 ${
                  isCurrent
                    ? 'border-blue-500 ring-1 ring-blue-500/20'
                    : 'border-slate-200/80 dark:border-slate-800'
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[11px] font-mono font-bold text-blue-600 dark:text-blue-400">
                    P{p.phase}
                  </span>
                  <span className="text-[11px] font-semibold text-slate-600 dark:text-slate-300 tabular-nums">
                    {p.mastered_nodes}/{p.total_nodes}
                  </span>
                </div>
                <div className="mt-1.5 text-xs font-bold text-slate-900 dark:text-white truncate">
                  {p.title.replace(/^Phase \d+\s*·\s*/i, '')}
                </div>
                <div className="text-[11px] text-slate-400 truncate mt-0.5">{p.subtitle}</div>
                <div className="mt-2.5 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div
                    className={`h-full rounded-full ${
                      pct >= 80 ? 'bg-emerald-500' : 'bg-blue-600'
                    }`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </Link>
            );
          })}
        </div>
      </section>

      {/* Compact Exam Quick Entry Footer */}
      {current_stage.dual_condition_met && (
        <div className="rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 px-5 py-3.5 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-emerald-800 dark:text-emerald-300">
            <Award className="w-4 h-4" />
            <span>本阶段双达标已完成，可参加全真模拟赛检验冲刺水平</span>
          </div>
          <Link
            to="/student/exam"
            className="h-8 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1"
          >
            前往模考
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      )}
    </div>
  );
};

export default StudentHomePage;
