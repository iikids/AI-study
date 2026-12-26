import React, { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Award,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  Flame,
  Lock,
  RotateCcw,
  ShieldAlert,
  Target,
  Zap,
} from 'lucide-react';
import { api } from '@/lib/api';
import type {
  ClosedLoopResponse,
  ClosedLoopStep,
  RoadmapNodeItem,
  SprintTargetTier,
  StudyMode,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useAuthStore } from '@/stores/authStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { JumpTestModal } from '@/components/JumpTestModal';

const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

const STEP_META: Record<
  ClosedLoopStep,
  { badge: string; label: string; icon: React.ReactNode; btn: string }
> = {
  diagnose: {
    badge: '测',
    label: '定级诊断',
    icon: <ClipboardCheck className="w-4 h-4" />,
    btn: '开始诊断',
  },
  learn: {
    badge: '学',
    label: '精学四件套',
    icon: <BookOpen className="w-4 h-4" />,
    btn: '进入精学',
  },
  practice: {
    badge: '练',
    label: '四维精准闯关',
    icon: <Target className="w-4 h-4" />,
    btn: '开始闯关',
  },
  exam: {
    badge: '考',
    label: '全真模考',
    icon: <Award className="w-4 h-4" />,
    btn: '进入模考',
  },
};

const GOAL_VIEWS_OI = [
  { code: 'oi_gesp', label: 'GESP 1-8级' },
  { code: 'oi_csp_j', label: 'CSP-J' },
  { code: 'oi_csp_s', label: 'CSP-S' },
  { code: 'oi_noip', label: 'NOIP' },
  { code: 'oi_provincial', label: '省选' },
];

const PHASE_NAMES: Record<number, string> = {
  0: 'Phase 0 · 编程启蒙',
  1: 'Phase 1 · 思维建模',
  2: 'Phase 2 · 普及核心',
  3: 'Phase 3 · 提高核心',
  4: 'Phase 4 · NOIP 拔高',
  5: 'Phase 5 · 省选高阶',
};

export const DashboardPage: React.FC = () => {
  const { competition, trackCode, setTrackCode } = useWorkspaceStore();
  const setUser = useAuthStore((s) => s.setUser);
  const navigate = useNavigate();

  const [data, setData] = useState<ClosedLoopResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [phaseFilter, setPhaseFilter] = useState<number | 'all'>('all');
  const [gespFilter, setGespFilter] = useState<number | 'all'>('all');
  const [jumpTarget, setJumpTarget] = useState<{ id: string; title: string } | null>(null);
  const [updatingMode, setUpdatingMode] = useState(false);

  const loadClosedLoop = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getClosedLoop({
        track_code: trackCode || undefined,
        competition,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [trackCode, competition]);

  useEffect(() => {
    setPhaseFilter('all');
    setGespFilter('all');
    loadClosedLoop();
  }, [loadClosedLoop]);

  const handleStudyMode = async (mode: StudyMode, tier?: SprintTargetTier) => {
    if (updatingMode) return;
    setUpdatingMode(true);
    try {
      const updated = await api.updateMe({
        study_mode: mode,
        sprint_target_tier: tier || data?.profile.sprint_target_tier || 'T1_T2',
      });
      setUser(updated);
      await loadClosedLoop();
    } finally {
      setUpdatingMode(false);
    }
  };

  const phasesPresent = useMemo(() => {
    if (!data?.roadmap_nodes) return [];
    return Array.from(new Set(data.roadmap_nodes.map((n) => n.phase))).sort((a, b) => a - b);
  }, [data]);

  const visibleNodes = useMemo(() => {
    if (!data?.roadmap_nodes) return [];
    return data.roadmap_nodes.filter((n) => {
      if (data.track_view.code === 'oi_gesp' && gespFilter !== 'all') {
        return n.gesp_level === gespFilter;
      }
      if (phaseFilter !== 'all') return n.phase === phaseFilter;
      return true;
    });
  }, [data, phaseFilter, gespFilter]);

  if (loading && !data) return <PageLoader />;
  if (error || !data) {
    return (
      <div className="max-w-4xl mx-auto px-6 py-12 text-center text-sm text-slate-500">
        {error || '暂无学情数据'}
      </div>
    );
  }

  const stepMeta = STEP_META[data.primary_action.step] || STEP_META.learn;

  return (
    <div className="max-w-[1320px] w-full mx-auto px-5 py-5 space-y-5">
      {/* Active Exam Lock Strip */}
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

      {/* Compact Status Strip: Stage + OI Rating + Goal Views + Study Mode */}
      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-4 py-3 shadow-card flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="text-sm font-bold text-slate-900 dark:text-white">
              {data.stage.title}
            </span>
            <span className="px-2 py-0.5 rounded-md bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 text-xs font-mono font-bold tabular-nums">
              R {data.stage.oi_rating}
            </span>
          </div>
          <span className="text-xs text-slate-400 tabular-nums">
            绿灯 {data.stage.core_green_count}/{data.stage.core_total_count} (
            {Math.round(data.stage.core_green_rate)}%)
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* OI Goal Track View Pills */}
          {competition === 'oi' && (
            <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs">
              {GOAL_VIEWS_OI.map((v) => (
                <button
                  key={v.code}
                  type="button"
                  onClick={() => setTrackCode(v.code)}
                  className={`px-2.5 py-1 rounded-md font-medium transition-all ${
                    data.track_view.code === v.code
                      ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                      : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                  }`}
                >
                  {v.label}
                </button>
              ))}
            </div>
          )}

          {/* Study Mode Toggle: 筑基 / 冲刺 */}
          <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs">
            <button
              type="button"
              disabled={updatingMode}
              onClick={() => handleStudyMode('foundation')}
              className={`px-2.5 py-1 rounded-md font-medium transition-all ${
                data.profile.study_mode === 'foundation'
                  ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                  : 'text-slate-500'
              }`}
            >
              筑基
            </button>
            <button
              type="button"
              disabled={updatingMode}
              onClick={() => handleStudyMode('sprint', data.profile.sprint_target_tier)}
              className={`px-2.5 py-1 rounded-md font-medium transition-all ${
                data.profile.study_mode === 'sprint'
                  ? 'bg-blue-600 text-white shadow-sm'
                  : 'text-slate-500'
              }`}
            >
              冲刺
            </button>
          </div>

          {data.profile.study_mode === 'sprint' && (
            <div className="inline-flex items-center gap-1 text-[11px]">
              {(
                [
                  { k: 'T1_T2', l: 'T1+T2' },
                  { k: 'T3_T4', l: 'T3+T4' },
                  { k: 'ALL', l: '全题号' },
                ] as const
              ).map((t) => (
                <button
                  key={t.k}
                  type="button"
                  disabled={updatingMode}
                  onClick={() => handleStudyMode('sprint', t.k)}
                  className={`px-2 py-1 rounded-md border font-medium ${
                    data.profile.sprint_target_tier === t.k
                      ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                      : 'border-slate-200 dark:border-slate-700 text-slate-500'
                  }`}
                >
                  {t.l}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Main Row: Primary Action CTA + Quick Stats (Left 7) & 5-Dim Radar (Right 5) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 flex flex-col gap-4">
          {/* ONE Primary Action Card */}
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 p-6 shadow-card flex flex-col justify-between gap-5">
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-2 min-w-0">
                <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 text-xs font-semibold">
                  {stepMeta.icon}
                  <span>
                    下一步 · {stepMeta.badge}（{stepMeta.label}）
                  </span>
                </div>
                <h1 className="text-xl font-bold text-slate-900 dark:text-white tracking-tight">
                  {data.primary_action.title}
                </h1>
                {data.primary_action.reason && (
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {data.primary_action.reason}
                  </p>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-slate-100 dark:border-slate-800">
              <div className="flex items-center gap-3 text-xs text-slate-500 tabular-nums">
                <span>
                  {data.track_view.name} · {data.track_view.mastered_nodes}/
                  {data.track_view.total_nodes} 绿灯 ({Math.round(data.track_view.percent)}%)
                </span>
                {data.track_view.auto_skipped_count > 0 && (
                  <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                    跨赛段自动免学 {data.track_view.auto_skipped_count} 节
                  </span>
                )}
              </div>

              <button
                type="button"
                onClick={() => navigate(data.primary_action.route || '/practice')}
                className="h-10 px-5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold inline-flex items-center gap-2 shadow-sm transition-colors"
              >
                <span>{stepMeta.btn}</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Compact Stats + Optional Active Bootcamp Banner */}
          <div className="grid grid-cols-3 gap-3.5">
            <Link
              to="/practice"
              className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 hover:border-blue-400 p-4 shadow-card transition-colors"
            >
              <div className="text-xs text-slate-400">累计通过</div>
              <div className="mt-1.5 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
                {data.stats.solved_count}
              </div>
            </Link>

            <Link
              to="/mistakes"
              className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 hover:border-blue-400 p-4 shadow-card transition-colors"
            >
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span>待复刷</span>
                <RotateCcw className="w-3.5 h-3.5 text-amber-500" />
              </div>
              <div className="mt-1.5 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
                {data.stats.due_reviews_count}
              </div>
            </Link>

            <Link
              to="/mistakes?tab=pitfalls"
              className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 hover:border-blue-400 p-4 shadow-card transition-colors"
            >
              <div className="text-xs text-slate-400">避坑清单</div>
              <div className="mt-1.5 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
                {data.stats.pitfalls_count}
              </div>
            </Link>
          </div>

          {data.active_bootcamp && (
            <Link
              to="/bootcamp"
              className="rounded-xl bg-white dark:bg-slate-900 border border-amber-200 dark:border-amber-800/80 hover:border-amber-400 px-4 py-3 shadow-card flex items-center justify-between gap-3 transition-colors"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <Flame className="w-4 h-4 text-amber-500 shrink-0" />
                <span className="text-sm font-semibold text-slate-900 dark:text-white truncate">
                  {data.active_bootcamp.name}
                </span>
                {data.active_bootcamp.tier && (
                  <span className="px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 text-xs font-bold">
                    {data.active_bootcamp.tier} 班
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 text-xs font-semibold text-blue-600 dark:text-blue-400 shrink-0 tabular-nums">
                <span>
                  {data.active_bootcamp.placement_completed
                    ? `达成度 ${Math.round(data.active_bootcamp.award_readiness)}%`
                    : '去入班定级测'}
                </span>
                <ArrowRight className="w-3.5 h-3.5" />
              </div>
            </Link>
          )}
        </div>

        {/* Right: 5-Dimension Skill Radar */}
        <section className="lg:col-span-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card flex flex-col">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              五维能力画像
            </h2>
            <span className="text-xs font-mono text-slate-400 tabular-nums">
              目标 R{data.stage.rating_target}
            </span>
          </div>

          <div className="p-4 flex-1 flex flex-col justify-center">
            <Suspense fallback={<PageLoader compact />}>
              <MasteryRadarChart data={data.radar_5dim || []} height={225} />
            </Suspense>

            {data.radar_5dim && data.radar_5dim.length > 0 && (
              <div className="mt-2 pt-3 border-t border-slate-100 dark:border-slate-800 grid grid-cols-5 gap-1.5 text-center">
                {data.radar_5dim.map((dim) => (
                  <div key={dim.dimension} className="rounded-lg bg-slate-50 dark:bg-slate-800/60 py-1.5 px-1">
                    <div className="text-[10px] text-slate-400 truncate">
                      {dim.dimension.replace('力', '')}
                    </div>
                    <div className="mt-0.5 text-xs font-bold font-mono text-slate-800 dark:text-slate-100 tabular-nums">
                      {dim.rating ?? Math.round(dim.score)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Goal Track Progression Roadmap */}
      <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              {data.track_view.name} · 主干路线
            </h2>
            <span className="text-xs text-slate-400 tabular-nums">
              {visibleNodes.length} 节点
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            {data.track_view.code === 'oi_gesp' ? (
              <>
                <button
                  type="button"
                  onClick={() => setGespFilter('all')}
                  className={`px-2.5 py-1 rounded-md font-medium ${
                    gespFilter === 'all'
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                  }`}
                >
                  全部
                </button>
                {[1, 2, 3, 4, 5, 6, 7, 8].map((lv) => (
                  <button
                    key={lv}
                    type="button"
                    onClick={() => setGespFilter(lv)}
                    className={`px-2 py-1 rounded-md font-medium tabular-nums ${
                      gespFilter === lv
                        ? 'bg-blue-600 text-white'
                        : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    {lv}级
                  </button>
                ))}
              </>
            ) : (
              phasesPresent.length > 1 && (
                <>
                  <button
                    type="button"
                    onClick={() => setPhaseFilter('all')}
                    className={`px-2.5 py-1 rounded-md font-medium ${
                      phaseFilter === 'all'
                        ? 'bg-blue-600 text-white'
                        : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    全部
                  </button>
                  {phasesPresent.map((ph) => (
                    <button
                      key={ph}
                      type="button"
                      onClick={() => setPhaseFilter(ph)}
                      className={`px-2.5 py-1 rounded-md font-medium ${
                        phaseFilter === ph
                          ? 'bg-blue-600 text-white'
                          : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                      }`}
                    >
                      {PHASE_NAMES[ph] || `P${ph}`}
                    </button>
                  ))}
                </>
              )
            )}
          </div>
        </div>

        <div className="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
          {visibleNodes.map((node: RoadmapNodeItem) => {
            const isMastered = node.status === 'mastered';
            const isWeak = node.status === 'weak';
            const isLearning = node.status === 'learning';

            return (
              <div
                key={node.id}
                className={`rounded-xl border p-3.5 flex flex-col justify-between gap-3 transition-colors ${
                  isMastered
                    ? 'border-emerald-200 dark:border-emerald-900 bg-emerald-50/25 dark:bg-emerald-950/10'
                    : isWeak
                    ? 'border-red-200 dark:border-red-900/70 bg-white dark:bg-slate-900'
                    : isLearning
                    ? 'border-amber-200 dark:border-amber-900/70 bg-white dark:bg-slate-900'
                    : 'border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900'
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <span className="text-slate-400 truncate">
                      {node.gesp_level ? `GESP ${node.gesp_level}级` : `P${node.phase}`} ·{' '}
                      {node.category}
                    </span>
                    {isMastered ? (
                      <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-semibold shrink-0">
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        {node.auto_skipped ? '免学' : `${Math.round(node.mastery_score)}%`}
                      </span>
                    ) : !node.unlocked ? (
                      <Lock className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                    ) : (
                      <span
                        className={`font-semibold tabular-nums shrink-0 ${
                          isWeak
                            ? 'text-red-600'
                            : isLearning
                            ? 'text-amber-600'
                            : 'text-slate-400'
                        }`}
                      >
                        {Math.round(node.mastery_score)}%
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 text-sm font-semibold text-slate-900 dark:text-slate-100 line-clamp-1">
                    {node.title}
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-slate-800/80 text-xs">
                  {node.unlocked ? (
                    <div className="flex items-center gap-1.5 w-full">
                      {node.lesson_id && (
                        <Link
                          to={`/lessons/${node.lesson_id}`}
                          className="flex-1 h-7 rounded-md bg-slate-100 dark:bg-slate-800 hover:bg-blue-50 dark:hover:bg-blue-950/60 hover:text-blue-600 text-slate-700 dark:text-slate-200 font-medium flex items-center justify-center"
                        >
                          学
                        </Link>
                      )}
                      <Link
                        to={`/practice?node=${node.id}`}
                        className="flex-1 h-7 rounded-md bg-blue-600 hover:bg-blue-700 text-white font-medium flex items-center justify-center"
                      >
                        练
                      </Link>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setJumpTarget({ id: node.id, title: node.title })}
                      className="w-full h-7 rounded-md border border-amber-300 dark:border-amber-800 bg-amber-50/70 dark:bg-amber-950/40 hover:bg-amber-100 text-amber-800 dark:text-amber-300 font-medium inline-flex items-center justify-center gap-1"
                    >
                      <Zap className="w-3 h-3" />
                      跳级测
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {jumpTarget && (
        <JumpTestModal
          nodeId={jumpTarget.id}
          nodeTitle={jumpTarget.title}
          onClose={() => setJumpTarget(null)}
          onPassed={() => loadClosedLoop()}
        />
      )}
    </div>
  );
};

export default DashboardPage;
