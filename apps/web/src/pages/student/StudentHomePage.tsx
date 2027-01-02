import { modes, goals, savePlan, type Plan } from '@/lib/studyPlan';
import { useAuthStore } from '@/stores/authStore';
import { useAiTutorStore } from '@/stores/aiTutorStore';
import { readerPreference, studyTime, timeOptions, type StudyTime } from '@/lib/studyGuide';
import React, { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Award,
  BookOpen,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Flame,
  Keyboard,
  MessageCircle,
  Play,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
  Target,
  X,
  Zap,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  AgeBand,
  EntryBackground,
  ExamReadinessResponse,
  RadarPoint,
  StudentHomeResponse,
  StudyGoalType,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { ExamReadinessCard } from '@/components/ExamReadinessCard';

const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

const FEASIBILITY_META: Record<string, { label: string; cls: string }> = {
  reachable: {
    label: '可以冲一冲',
    cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
  borderline: {
    label: '再练稳一点',
    cls: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
  },
  foundation: {
    label: '先把底子打牢',
    cls: 'bg-orange-50 text-orange-700 dark:bg-orange-950/60 dark:text-orange-300',
  },
};

const BEGINNER_DIM_LABEL_MAP: Record<string, string> = {
  代码实现: '代码基本功',
  实现能力: '代码基本功',
  数学建模: '审题转化',
  建模抽象: '审题转化',
  思维转化: '逻辑思维',
  算法思维: '逻辑思维',
  算法优化: '巧算提速',
  复杂度优化: '巧算提速',
  初赛理论: '概念常识',
  理论基础: '概念常识',
};

const AGE_BAND_OPTIONS: Array<{ value: AgeBand; title: string; desc: string }> = [
  { value: 'early_primary', title: '小学 3–4 年级', desc: '8–10 岁 · 大字慢节奏，每次 10 分钟起' },
  { value: 'upper_primary', title: '小学 5–6 年级', desc: '10–12 岁 · 一步步带读，打好基础' },
  { value: 'junior', title: '初中', desc: '12–15 岁 · 清楚高效，稳步冲考级和普及组' },
  { value: 'senior', title: '高中及以上', desc: '15 岁+ · 直接看重点，省时间冲竞赛' },
];

const BACKGROUND_OPTIONS: Array<{ value: EntryBackground; title: string; desc: string }> = [
  { value: 'zero', title: '完全没写过代码', desc: '从头认识电脑和第一句程序，不用先考试' },
  { value: 'scratch_python', title: '学过 Scratch 或 Python', desc: '有编程思路，先摸一下底再转 C++ 语法' },
  { value: 'cpp_basic', title: '写过一点 C++', desc: '先花几分钟测一下，把已经会的课跳过去' },
  { value: 'contest', title: '学过算法或打过比赛', desc: '直接做快速摸底，精准定位到合适阶段' },
];

const GOAL_TYPE_OPTIONS: Array<{ value: StudyGoalType; title: string; needsDate?: boolean }> = [
  { value: 'interest', title: '先培养兴趣，稳步学' },
  { value: 'gesp', title: '准备考 GESP', needsDate: true },
  { value: 'csp_j', title: '冲 CSP-J', needsDate: true },
  { value: 'csp_s', title: '冲 CSP-S', needsDate: true },
  { value: 'noip', title: '冲 NOIP / 省选', needsDate: true },
  { value: 'class_sync', title: '跟着班里老师走' },
];

const AGE_BAND_SHORT: Record<AgeBand, string> = {
  early_primary: '小学 3–4 年级',
  upper_primary: '小学 5–6 年级',
  junior: '初中',
  senior: '高中+',
};

function mapRadarForPhase(points: RadarPoint[], phase: number): RadarPoint[] {
  if (phase > 1) return points;
  return points.map((pt) => ({
    ...pt,
    dimension: BEGINNER_DIM_LABEL_MAP[pt.dimension] || pt.dimension,
  }));
}

function resolveCtaStepBadge(step?: string): string {
  const s = (step || '').trim().toLowerCase();
  if (s === '回想') return '复习';
  if (s === 'diagnose' || s === 'test' || s === '测') return '测';
  if (s === 'practice' || s === '练') return '练';
  if (s === 'exam' || s === '考') return '考';
  if (s === 'review' || s === '错题' || s === '复刷') return '复习';
  if (s === 'learn' || s === '学') return '学';
  return step || '学';
}

function resolveCtaButtonLabel(step?: string): string {
  const s = (step || '').trim().toLowerCase();
  if (s === 'diagnose' || s === '测' || s === 'test') return '去测一测';
  if (s === 'practice' || s === '练') return '自己做一道';
  if (s === 'exam' || s === '考') return '去挑套模拟卷';
  if (s === 'review' || s === '错题' || s === '复刷') return '去把错题过一遍';
  if (s === 'learn' || s === '学') return '开始这节课';
  if (step === '回想') return '做道复习小题';
  if (step === '续读') return '接着往下读';
  if (step === '回顾') return '回看例子';
  if (step === '随堂练') return '去做随堂题';
  return '现在就开始';
}

function resolveCtaRoute(cta: StudentHomeResponse['primary_cta']): string {
  const base = cta.route || '/student/learn';
  if (base.startsWith('/student/learn?')) return base;
  if (base.startsWith('/student/learn')) {
    if (cta.node_id) return `/student/learn?node=${encodeURIComponent(cta.node_id)}&tab=lecture`;
    if (cta.lesson_id) return `/student/learn?lesson=${encodeURIComponent(cta.lesson_id)}`;
    return '/student/learn';
  }
  if (base.startsWith('/student/practice')) {
    if (base.includes('?')) return base.includes('tab=mistakes') ? base + '&due=1' : base;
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
  const user = useAuthStore((s) => s.user);
  const setAiOpen = useAiTutorStore((s) => s.setOpen);
  const askWithSelection = useAiTutorStore((s) => s.askWithSelection);
  const [planNotice, showNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const [minutes, setMinutes] = useState<StudyTime>(() => studyTime(user));
  const competition = useWorkspaceStore((s) => s.competition);
  const navigate = useNavigate();

  const [data, setData] = useState<StudentHomeResponse | null>(null);
  const [readiness, setReadiness] = useState<ExamReadinessResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [fallbackRadarOpen, setFallbackRadarOpen] = useState(false);

  // 3-step natural onboarding state
  const [obStep, setObStep] = useState<1 | 2 | 3>(1);
  const [obAge, setObAge] = useState<AgeBand>('upper_primary');
  const [obBg, setObBg] = useState<EntryBackground>('zero');
  const [obGoal, setObGoal] = useState<StudyGoalType>('interest');
  const [obExamDate, setObExamDate] = useState<string>('');
  const [onboardingBusy, setOnboardingBusy] = useState(false);
  const [onboardingError, setOnboardingError] = useState<string | null>(null);

  // Profile / study preferences modal
  const [profileModalOpen, setProfileModalOpen] = useState(false);
  const [editAge, setEditAge] = useState<AgeBand>('junior');
  const [editGoalType, setEditGoalType] = useState<StudyGoalType>('interest');
  const [editExamDate, setEditExamDate] = useState<string>('');
  const [editWeeklyDays, setEditWeeklyDays] = useState<number>(3);
  const [editReadingMode, setEditReadingMode] = useState<Plan['reading_mode']>('standard');
  const [editPlanGoal, setEditPlanGoal] = useState<Plan['goal']>('learn');

  const refreshHome = async () => {
    const [homeRes, readinessRes] = await Promise.all([
      api.getStudentHome({ competition }),
      competition === 'oi' ? api.getStudentExamReadiness().catch(() => null) : Promise.resolve(null),
    ]);
    setData(homeRes);
    if (homeRes.study_plan && competition === 'oi') {
      setMinutes(homeRes.study_plan.minutes);
      readerPreference(user, 'minutes', String(homeRes.study_plan.minutes));
    }
    setReadiness(readinessRes);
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
        if (homeRes.study_plan && competition === 'oi') {
          setMinutes(homeRes.study_plan.minutes);
          readerPreference(user, 'minutes', String(homeRes.study_plan.minutes));
        }
        setReadiness(readinessRes);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : '首页没加载出来，刷新试试');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [competition, user]);

  const openProfileModal = () => {
    const prof = data?.profile;
    const plan = data?.study_plan;
    setEditAge((prof?.age_band as AgeBand) || 'junior');
    setEditGoalType((prof?.study_goal_type as StudyGoalType) || 'interest');
    setEditExamDate(prof?.exam_target_date || '');
    setEditWeeklyDays(prof?.weekly_days || 3);
    setEditReadingMode(plan?.reading_mode || 'standard');
    setEditPlanGoal(plan?.goal || 'learn');
    setProfileModalOpen(true);
  };

  const handleSaveProfileModal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (saving) return;
    setSaving(true);
    showNotice('');
    try {
      await api.updateStudentProfile({
        age_band: editAge,
        study_goal_type: editGoalType,
        exam_target_date: editExamDate.trim() ? editExamDate.trim() : null,
        weekly_days: editWeeklyDays,
        reading_mode: editReadingMode,
        goal: editPlanGoal,
      });
      await refreshHome();
      setProfileModalOpen(false);
    } catch {
      showNotice('刚才没存上，稍后再点一下试试。');
    } finally {
      setSaving(false);
    }
  };

  const handleFinishOnboarding = async (overrideZero?: boolean) => {
    if (onboardingBusy) return;
    setOnboardingBusy(true);
    setOnboardingError(null);
    const chosenBg: EntryBackground = overrideZero ? 'zero' : obBg;
    const mode: 'zero_basis' | 'experienced' = chosenBg === 'zero' ? 'zero_basis' : 'experienced';
    try {
      const res = await api.submitStudentOnboarding({
        mode,
        age_band: obAge,
        entry_background: chosenBg,
        study_goal_type: obGoal,
        exam_target_date: obExamDate.trim() ? obExamDate.trim() : null,
        weekly_days: obAge === 'early_primary' ? 3 : 4,
        minutes: obAge === 'early_primary' ? 10 : obAge === 'senior' ? 40 : 20,
      });
      if (mode === 'zero_basis') {
        const nodeId = res.first_node?.id || data?.first_node?.id || 'p0_01_computer_env';
        navigate(`/student/learn?node=${encodeURIComponent(nodeId)}&tab=lecture`);
      } else {
        navigate(res.recommended_route || '/student/test?quick=1');
      }
    } catch (err) {
      setOnboardingError(err instanceof ApiError ? err.message : '保存失败了，再点一次试试');
      setOnboardingBusy(false);
    }
  };

  const friendlyRadar = useMemo(() => {
    if (!data) return [];
    return mapRadarForPhase(data.radar_5dim || [], data.current_stage.phase);
  }, [data]);

  if (loading) return <PageLoader />;
  if (error || !data) {
    return (
      <div className="max-w-3xl mx-auto px-5 py-16 text-center text-sm text-slate-400">
        {error || '暂时还没有学习记录'}
      </div>
    );
  }

  const {
    student,
    current_stage,
    today_progress,
    primary_cta,
    phase_summary,
    active_bootcamp,
    profile,
    weekly_activity,
    teacher_updates,
    keyboard_ready,
    current_phase_nodes,
    applied_prescription,
  } = data;

  const plan = competition === 'oi' ? data.study_plan : null;
  const ageBand: AgeBand = profile?.age_band || 'junior';
  const isYoung = ageBand === 'early_primary';
  const isUpperPrimary = ageBand === 'upper_primary';
  const isSenior = ageBand === 'senior';
  const hasClass = Boolean(profile?.has_class);

  const updateMinutes = async (m: StudyTime) => {
    setMinutes(m);
    readerPreference(user, 'minutes', String(m));
    if (!plan) return;
    showNotice('');
    setSaving(true);
    try {
      await savePlan({ minutes: m });
      await refreshHome();
    } catch {
      showNotice('时长还没同步上，不过不影响你先学。');
    } finally {
      setSaving(false);
    }
  };

  const course = phase_summary.find(
    (p) => p.phase === (primary_cta.course_phase ?? current_stage.phase)
  );
  const isBeginner = (course?.phase ?? current_stage.phase) <= 1;
  const lessonCount = course?.total_nodes ?? current_stage.core_total_count;
  const mastered = course?.mastered_nodes ?? current_stage.core_green_count;
  const coreGreenPct = lessonCount ? Math.min(100, Math.round((100 * mastered) / lessonCount)) : 0;

  const sessionSteps = plan?.session_steps || [];
  const coachOpening = plan?.coach_opening || '';
  const stuckAlert = plan?.stuck_alert || null;
  const fastTrackHint = plan?.fast_track_hint || null;
  const ctaUrl = resolveCtaRoute(primary_cta);
  const ctaBtnLabel = resolveCtaButtonLabel(primary_cta.step);
  const showOnboardingCard = Boolean(data.needs_onboarding);

  const targetDaily = Math.max(1, today_progress.target_daily || 1);
  const dailyDonePct = Math.min(100, Math.round((today_progress.solved_today / targetDaily) * 100));
  const dailyGoalReached = today_progress.solved_today >= targetDaily;

  const ctaAlreadyPointsFirstNode =
    Boolean(data.first_node?.id) &&
    (primary_cta.node_id === data.first_node?.id ||
      ctaUrl.includes(encodeURIComponent(data.first_node?.id || '')));

  const radarExpandedContent = (
    <div className="rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-4">
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs font-bold text-slate-800 dark:text-slate-100">
          {isBeginner ? '五项基本功记录' : '五项竞赛能力图'}
        </span>
        <Link
          to="/student/test"
          className="text-xs font-medium text-blue-600 dark:text-sky-400 hover:underline"
        >
          去做个体检 →
        </Link>
      </div>
      <Suspense fallback={<PageLoader compact />}>
        <MasteryRadarChart data={friendlyRadar} height={220} />
      </Suspense>
    </div>
  );

  const selectedGoalMeta = GOAL_TYPE_OPTIONS.find((g) => g.value === obGoal);

  return (
    <div className="w-full max-w-[1380px] mx-auto px-5 sm:px-6 xl:px-8 py-6 space-y-5">
      {/* ================================================================= */}
      {/* 30-Second 3-Step Natural Chinese Onboarding                       */}
      {/* ================================================================= */}
      {showOnboardingCard && (
        <section
          data-testid="student-onboarding-card"
          className="rounded-2xl bg-white dark:bg-slate-900 border border-blue-200/90 dark:border-blue-900/70 shadow-card p-6 space-y-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-xs font-semibold text-blue-600 dark:text-sky-400">
                第一次见面 · 第 {obStep} / 3 步（随时都能改）
              </div>
              <h2 className="text-lg font-bold text-slate-900 dark:text-white mt-1">
                {obStep === 1 && '先认认人：你现在上几年级？'}
                {obStep === 2 && '以前写过代码吗？'}
                {obStep === 3 && '这次打算怎么学？'}
              </h2>
            </div>
            <button
              type="button"
              data-testid="onboarding-zero-basis-btn"
              disabled={onboardingBusy}
              onClick={() => void handleFinishOnboarding(true)}
              className="text-xs text-slate-500 hover:text-blue-600 dark:text-slate-400 dark:hover:text-sky-400 underline-offset-2 hover:underline"
            >
              跳过，直接从第 1 课开始
            </button>
          </div>

          {onboardingError && (
            <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-3 py-2 rounded-lg">
              {onboardingError}
            </div>
          )}

          {obStep === 1 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {AGE_BAND_OPTIONS.map((opt) => {
                const selected = obAge === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => {
                      setObAge(opt.value);
                      setObStep(2);
                    }}
                    className={`text-left rounded-xl border p-4 transition-all ${
                      selected
                        ? 'border-blue-500 bg-blue-50/50 dark:bg-blue-950/30'
                        : 'border-slate-200 dark:border-slate-700 hover:border-blue-400 bg-slate-50/50 dark:bg-slate-800/40'
                    }`}
                  >
                    <div className="text-sm font-bold text-slate-900 dark:text-white">{opt.title}</div>
                    <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">{opt.desc}</div>
                  </button>
                );
              })}
            </div>
          )}

          {obStep === 2 && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {BACKGROUND_OPTIONS.map((opt) => {
                  const selected = obBg === opt.value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      data-testid={opt.value === 'cpp_basic' ? 'onboarding-experienced-btn' : undefined}
                      onClick={() => {
                        setObBg(opt.value);
                        setObStep(3);
                      }}
                      className={`text-left rounded-xl border p-4 transition-all ${
                        selected
                          ? 'border-blue-500 bg-blue-50/50 dark:bg-blue-950/30'
                          : 'border-slate-200 dark:border-slate-700 hover:border-blue-400 bg-slate-50/50 dark:bg-slate-800/40'
                      }`}
                    >
                      <div className="text-sm font-bold text-slate-900 dark:text-white">{opt.title}</div>
                      <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">{opt.desc}</div>
                    </button>
                  );
                })}
              </div>
              <button
                type="button"
                onClick={() => setObStep(1)}
                className="text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
              >
                ← 回上一步改年级
              </button>
            </div>
          )}

          {obStep === 3 && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                {GOAL_TYPE_OPTIONS.map((opt) => {
                  const selected = obGoal === opt.value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setObGoal(opt.value)}
                      className={`text-left rounded-xl border px-3.5 py-3 text-sm font-medium transition-all ${
                        selected
                          ? 'border-blue-500 bg-blue-50/60 dark:bg-blue-950/40 text-blue-700 dark:text-sky-300'
                          : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:border-blue-400'
                      }`}
                    >
                      {opt.title}
                    </button>
                  );
                })}
              </div>

              {selectedGoalMeta?.needsDate && (
                <div className="flex flex-wrap items-center gap-3 text-sm text-slate-600 dark:text-slate-300">
                  <label htmlFor="ob-exam-date" className="inline-flex items-center gap-1.5">
                    <Calendar className="w-4 h-4 text-blue-600 dark:text-sky-400" />
                    大概什么时候考？（不填也行）
                  </label>
                  <input
                    id="ob-exam-date"
                    type="date"
                    value={obExamDate}
                    onChange={(e) => setObExamDate(e.target.value)}
                    className="h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-sm"
                  />
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 dark:border-slate-800">
                <button
                  type="button"
                  onClick={() => setObStep(2)}
                  className="text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
                >
                  ← 回上一步
                </button>
                <button
                  type="button"
                  disabled={onboardingBusy}
                  onClick={() => void handleFinishOnboarding(false)}
                  className="h-10 px-6 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-sm font-semibold inline-flex items-center gap-2 shadow-sm transition-colors"
                >
                  {onboardingBusy
                    ? '正在帮你排路线...'
                    : obBg === 'zero'
                    ? '好了，从第 1 课开始'
                    : '好了，先花几分钟摸个底'}
                  <ArrowRight className="w-4 h-4" />
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {!showOnboardingCard && (
        <>
          {/* =============================================================== */}
          {/* Top Conditional Banners: Teacher Reply / Stuck Aid / Fast Track */}
          {/* =============================================================== */}
          {hasClass && teacher_updates && teacher_updates.length > 0 && (
            <section
              data-testid="home-teacher-reply-banner"
              className="rounded-2xl bg-blue-50/90 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800/80 px-5 py-3.5 flex flex-wrap items-center justify-between gap-3"
            >
              <div className="flex items-start gap-3 min-w-0">
                <div className="w-9 h-9 rounded-xl bg-blue-600 text-white flex items-center justify-center shrink-0 mt-0.5">
                  <MessageCircle className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-bold text-slate-900 dark:text-white">
                    老师回消息啦 · {teacher_updates[0].topic}
                  </div>
                  <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 mt-0.5 line-clamp-1">
                    {teacher_updates[0].reply_preview
                      ? `老师说：“${teacher_updates[0].reply_preview}”`
                      : '点开看看老师的点拨，顺手做道新题确认学会。'}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {teacher_updates[0].check_problem_id && (
                  <button
                    type="button"
                    onClick={() =>
                      navigate(`/student/problems/${encodeURIComponent(teacher_updates[0].check_problem_id!)}`)
                    }
                    className="h-9 px-3.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
                  >
                    做 1 道新题验收
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => window.dispatchEvent(new CustomEvent('student:ask-teacher'))}
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1"
                >
                  去看看回复
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </section>
          )}

          {stuckAlert && (
            <section
              data-testid="home-stuck-aid-banner"
              className="rounded-2xl bg-amber-50/85 dark:bg-amber-950/35 border border-amber-200 dark:border-amber-800/80 px-5 py-4 flex flex-wrap items-center justify-between gap-3"
            >
              <div className="space-y-0.5 min-w-0">
                <div className="text-sm font-bold text-amber-900 dark:text-amber-200">
                  卡在「{stuckAlert.node_title}」了？先换个顺手点的办法
                </div>
                <p className="text-xs sm:text-sm text-amber-800/90 dark:text-amber-300/90">
                  {stuckAlert.reason}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <Link
                  to={stuckAlert.review_route}
                  className="h-8 px-3 rounded-lg bg-white dark:bg-slate-900 border border-amber-300 dark:border-amber-700 text-xs font-semibold text-amber-900 dark:text-amber-200 inline-flex items-center"
                >
                  回看讲义例子
                </Link>
                {hasClass ? (
                  <button
                    type="button"
                    onClick={() =>
                      window.dispatchEvent(
                        new CustomEvent('student:ask-teacher', {
                          detail: {
                            question: `我在「${stuckAlert.node_title}」这里连着卡住了，不知道哪一步想偏了。`,
                            problemId: stuckAlert.problem_id,
                            contextLabel: stuckAlert.node_title,
                            diagnosticContext: {
                              source: 'home_stuck',
                              node_title: stuckAlert.node_title,
                              summary: '连续两次没过，从首页求助',
                            },
                          },
                        })
                      )
                    }
                    className="h-8 px-3.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold"
                  >
                    带记录问老师
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() =>
                      askWithSelection({
                        selectedText: `我最近在「${stuckAlert.node_title}」这里卡住了`,
                        actionHint: 'analogy',
                        message: `我在「${stuckAlert.node_title}」连续卡壳了，能换个特别简单的生活例子帮我顺一下吗？`,
                      })
                    }
                    className="h-8 px-3.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold inline-flex items-center gap-1"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    找 AI 换个简单讲法
                  </button>
                )}
              </div>
            </section>
          )}

          {fastTrackHint?.show && (
            <section className="rounded-2xl bg-emerald-50/80 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800 px-5 py-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs sm:text-sm font-medium text-emerald-900 dark:text-emerald-200">
                <Zap className="w-4 h-4 text-emerald-600 shrink-0" />
                <span>{fastTrackHint.message}</span>
              </div>
              <Link
                to={fastTrackHint.route}
                className="h-8 px-3.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1 shrink-0"
              >
                去测一下跳级
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </section>
          )}

          {/* Optional Beginner Keyboard Warm-up Card (for 8-12 zero-basis starters) */}
          {keyboard_ready?.suggest_warmup && (
            <section className="rounded-2xl bg-white dark:bg-slate-900 border border-emerald-200/90 dark:border-emerald-900/60 shadow-card px-5 py-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-10 h-10 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                  <Keyboard className="w-5 h-5" />
                </div>
                <div className="min-w-0">
                  <div className={`${isYoung ? 'text-base' : 'text-sm'} font-bold text-slate-900 dark:text-white`}>
                    写代码前先热热手：认识英文分号和括号（已过 {keyboard_ready.completed_count}/{keyboard_ready.total_stages} 关）
                  </div>
                  <p className={`${isYoung ? 'text-sm' : 'text-xs'} text-slate-500 dark:text-slate-400 mt-0.5`}>
                    花 5 分钟把常用符号敲顺手，后面写 C++ 就不容易因为输错标点报错啦。
                  </p>
                </div>
              </div>
              <Link
                to={`/student/learn?node=${encodeURIComponent(data.first_node?.id || 'p0_01_computer_env')}&tab=drill`}
                className="h-9 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0"
              >
                去敲 5 分钟热身
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </section>
          )}

          {/* =============================================================== */}
          {/* Row 1: Coach Hero Card + Right Growth & Rhythm Card             */}
          {/* =============================================================== */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <section
              data-testid="home-today-focus-card"
              className="lg:col-span-8 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6 sm:p-7 flex flex-col justify-between gap-5"
            >
              <div className="space-y-3.5">
                {/* Header bar with Age/Profile switcher right on the surface */}
                <div className="flex flex-wrap items-center justify-between gap-2.5">
                  <div className="flex items-center gap-2 text-xs sm:text-sm text-slate-500 dark:text-slate-400 flex-wrap">
                    <span className="font-semibold text-blue-600 dark:text-sky-400">
                      {(course?.title || current_stage.title).replace(/^Phase \d+\s*·\s*/i, '')}
                    </span>
                    {!isYoung && (
                      <>
                        <span>·</span>
                        <span>{course?.subtitle || current_stage.target_exam}</span>
                      </>
                    )}
                    {applied_prescription?.preset_name && (
                      <span className="px-2 py-0.5 rounded-md bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-sky-300 text-[11px] font-medium">
                        按「{applied_prescription.preset_name}」体检安排
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    {!isBeginner && !isYoung && (
                      <span className="px-2.5 py-1 rounded-lg bg-slate-50 dark:bg-slate-800/80 border border-slate-200/70 dark:border-slate-700 text-xs font-mono text-slate-600 dark:text-slate-300 tabular-nums">
                        能力分 {student.oi_rating}
                      </span>
                    )}
                    {competition === 'oi' && (
                      <button
                        type="button"
                        data-testid="home-edit-profile-btn"
                        onClick={openProfileModal}
                        className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1.5 transition-colors"
                      >
                        <SlidersHorizontal className="w-3.5 h-3.5 text-blue-600 dark:text-sky-400" />
                        <span>{AGE_BAND_SHORT[ageBand]}</span>
                        <span className="text-slate-300 dark:text-slate-600">|</span>
                        <span>调一下安排</span>
                      </button>
                    )}
                  </div>
                </div>

                {/* Natural plain-Chinese Coach Opening + Focus Headline */}
                <div className="space-y-2 pt-0.5">
                  <div className={`${isYoung ? 'text-base' : 'text-sm'} text-slate-600 dark:text-slate-300 leading-relaxed`}>
                    {student.display_name}，{coachOpening || '今天先从这里开始，一步步来就行。'}
                  </div>
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <span className="px-2.5 py-0.5 rounded-md bg-blue-600 text-white text-xs font-bold shrink-0">
                      {resolveCtaStepBadge(primary_cta.step)}
                    </span>
                    <h1 className={`${isYoung ? 'text-2xl' : 'text-xl sm:text-2xl'} font-bold text-slate-900 dark:text-white tracking-tight`}>
                      {primary_cta.title}
                    </h1>
                  </div>
                  {primary_cta.subtitle && (
                    <p className={`${isYoung ? 'text-base' : 'text-sm'} text-slate-500 dark:text-slate-400 leading-relaxed`}>
                      {primary_cta.subtitle}
                    </p>
                  )}
                </div>

                {/* Time Budget Selector -> Real 1–3 Step Session Blueprint */}
                {competition === 'oi' && (
                  <div className="space-y-3 pt-1">
                    <div
                      role="group"
                      aria-label="今天打算学多久"
                      className="flex flex-wrap items-center gap-2 text-sm"
                    >
                      <span className="mr-1 text-slate-600 dark:text-slate-300 inline-flex items-center gap-1">
                        <Clock className="w-3.5 h-3.5 text-slate-400" />
                        今天有空学多久？
                      </span>
                      {timeOptions.map((m) => (
                        <button
                          key={m}
                          type="button"
                          disabled={saving}
                          aria-pressed={minutes === m}
                          onClick={() => void updateMinutes(m)}
                          className={
                            minutes === m
                              ? 'rounded-lg bg-blue-600 px-3.5 py-1.5 font-semibold text-white shadow-sm'
                              : 'rounded-lg bg-slate-100 hover:bg-slate-200/80 px-3.5 py-1.5 text-slate-700 dark:bg-slate-800 dark:text-slate-200 transition-colors'
                          }
                        >
                          {m} 分钟
                        </button>
                      ))}
                    </div>

                    {sessionSteps.length > 0 && (
                      <div
                        data-testid="home-session-steps"
                        className="rounded-xl bg-slate-50/80 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-800 p-3.5 space-y-2"
                      >
                        <div className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                          {sessionSteps.length === 1
                            ? '今天只干这一件事，做完就收工：'
                            : `帮你按 ${minutes} 分钟拆成了 ${sessionSteps.length} 小步：`}
                        </div>
                        <div className="space-y-1.5">
                          {sessionSteps.map((st, idx) => (
                            <Link
                              key={`${st.route}-${idx}`}
                              to={st.route}
                              className={`flex items-center justify-between gap-3 px-3 py-2.5 rounded-lg border transition-colors ${
                                idx === 0
                                  ? 'bg-white dark:bg-slate-900 border-blue-200 dark:border-blue-800/80 hover:border-blue-500'
                                  : 'bg-white/60 dark:bg-slate-900/50 border-slate-200/70 dark:border-slate-800 hover:border-blue-400'
                              }`}
                            >
                              <div className="flex items-start gap-2.5 min-w-0">
                                <span
                                  className={`w-5 h-5 rounded-full text-[11px] font-bold flex items-center justify-center shrink-0 mt-0.5 ${
                                    idx === 0
                                      ? 'bg-blue-600 text-white'
                                      : 'bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-200'
                                  }`}
                                >
                                  {idx + 1}
                                </span>
                                <div className="min-w-0">
                                  <div className={`${isYoung ? 'text-sm' : 'text-xs sm:text-sm'} font-semibold text-slate-900 dark:text-white truncate`}>
                                    <span className="text-blue-600 dark:text-sky-400 mr-1.5">
                                      [{st.label}]
                                    </span>
                                    {st.title}
                                  </div>
                                  <div className="text-xs text-slate-500 dark:text-slate-400 truncate mt-0.5">
                                    {st.reason}
                                  </div>
                                </div>
                              </div>
                              <span className="text-xs font-mono text-slate-400 shrink-0 tabular-nums">
                                约 {st.est_minutes} 分钟
                              </span>
                            </Link>
                          ))}
                        </div>
                      </div>
                    )}

                    {planNotice && (
                      <p role="status" className="text-xs text-amber-700 dark:text-amber-300">
                        {planNotice}
                      </p>
                    )}
                  </div>
                )}
              </div>

              {/* Hero Footer: Progress + Single Primary CTA */}
              <div className="flex flex-wrap items-center justify-between gap-4 pt-3 border-t border-slate-100 dark:border-slate-800">
                <div className="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                  <span>
                    这一阶段已掌握{' '}
                    <strong className="text-slate-800 dark:text-slate-100">
                      {mastered}/{lessonCount}
                    </strong>{' '}
                    课
                  </span>
                  <div className="w-24 h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-emerald-500 transition-all duration-300"
                      style={{ width: `${coreGreenPct}%` }}
                    />
                  </div>
                </div>

                <div className="flex items-center gap-3 shrink-0">
                  {plan?.alternative && (
                    <Link
                      to={resolveCtaRoute(plan.alternative)}
                      className="text-xs sm:text-sm text-blue-600 dark:text-sky-300 hover:underline"
                    >
                      {plan.alternative.step === '练'
                        ? '我想先做道题'
                        : plan.alternative.step === '复刷'
                        ? '先去改错题'
                        : '先学新课'}
                    </Link>
                  )}
                  {!plan?.alternative &&
                    data.first_node &&
                    primary_cta.step !== '复刷' &&
                    today_progress.mastered_nodes === 0 &&
                    today_progress.solved_today === 0 &&
                    !ctaAlreadyPointsFirstNode && (
                      <Link
                        to={`/student/learn?node=${encodeURIComponent(data.first_node.id)}`}
                        className="text-xs font-medium text-slate-500 hover:text-blue-600 dark:text-slate-400 dark:hover:text-sky-400"
                      >
                        从第 1 课开始
                      </Link>
                    )}
                  <button
                    type="button"
                    data-testid="home-primary-cta-btn"
                    onClick={() => navigate(ctaUrl)}
                    className={`${isYoung ? 'h-11 px-7 text-base' : 'h-10 px-6 text-sm'} rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-2 shadow-sm transition-colors`}
                  >
                    {ctaBtnLabel}
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            </section>

            {/* Right: Visible Daily Target, Non-Punitive Weekly Rhythm & Quick Links */}
            <section className="lg:col-span-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 flex flex-col gap-3.5">
              <div className="flex items-center justify-between">
                <h2 className={`${isYoung ? 'text-sm' : 'text-xs'} font-bold text-slate-600 dark:text-slate-300`}>
                  今天和这周的进步
                </h2>
                <Link
                  to="/student/learn"
                  className="text-xs font-medium text-blue-600 dark:text-sky-400 hover:underline"
                >
                  看课程表
                </Link>
              </div>

              <div className="space-y-2.5">
                {/* Daily Target Progress */}
                <div className="rounded-xl bg-slate-50/80 dark:bg-slate-800/50 px-4 py-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="w-8 h-8 rounded-lg bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-sky-400 flex items-center justify-center shrink-0">
                        <Target className="w-4 h-4" />
                      </div>
                      <span className={`${isYoung ? 'text-sm' : 'text-xs'} font-medium text-slate-700 dark:text-slate-200`}>
                        今天小目标
                      </span>
                    </div>
                    <span className="text-sm font-bold font-mono text-slate-900 dark:text-white tabular-nums">
                      {today_progress.solved_today} / {targetDaily} 题
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-200/80 dark:bg-slate-700 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${
                        dailyGoalReached ? 'bg-emerald-500' : 'bg-blue-600'
                      }`}
                      style={{ width: `${dailyDonePct}%` }}
                    />
                  </div>
                  {dailyGoalReached && (
                    <div className="text-[11px] text-emerald-700 dark:text-emerald-300 font-medium">
                      今天已经达标啦，可以歇会儿，想多练也行。
                    </div>
                  )}
                </div>

                {/* Weekly Non-Punitive Rhythm */}
                {weekly_activity && (
                  <div className="rounded-xl bg-slate-50/80 dark:bg-slate-800/50 px-4 py-3 flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="w-8 h-8 rounded-lg bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                        <Calendar className="w-4 h-4" />
                      </div>
                      <span className={`${isYoung ? 'text-sm' : 'text-xs'} font-medium text-slate-700 dark:text-slate-200`}>
                        这周已经学了
                      </span>
                    </div>
                    <span className="text-sm font-bold font-mono text-slate-900 dark:text-white tabular-nums">
                      {weekly_activity.active_days_this_week} / {weekly_activity.weekly_goal_days} 天
                    </span>
                  </div>
                )}

                {/* Exam Countdown Pacing (if student set a date) */}
                {profile?.weeks_to_exam != null && (
                  <div className="rounded-xl bg-blue-50/60 dark:bg-blue-950/30 border border-blue-200/70 dark:border-blue-900 px-4 py-2.5 flex items-center justify-between gap-2 text-xs">
                    <span className="text-blue-900 dark:text-sky-200 font-medium">
                      离考试还有 <strong>{profile.weeks_to_exam} 周</strong>
                    </span>
                    {profile.weekly_target_nodes && (
                      <span className="text-blue-700 dark:text-sky-300 tabular-nums">
                        每周约 {profile.weekly_target_nodes} 节
                      </span>
                    )}
                  </div>
                )}

                <Link
                  to="/student/learn"
                  className="rounded-xl bg-slate-50/80 dark:bg-slate-800/50 hover:bg-slate-100/80 dark:hover:bg-slate-800 px-4 py-2.5 flex items-center justify-between transition-colors"
                >
                  <div className="flex items-center gap-2.5">
                    <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                    <span className={`${isYoung ? 'text-sm' : 'text-xs'} font-medium text-slate-600 dark:text-slate-300`}>
                      已掌握知识点
                    </span>
                  </div>
                  <span className="text-sm font-bold font-mono text-slate-900 dark:text-white tabular-nums">
                    {today_progress.mastered_nodes}
                    <span className="text-xs font-normal text-slate-400">
                      {' '}
                      / {today_progress.total_nodes}
                    </span>
                  </span>
                </Link>

                <Link
                  to="/student/practice?tab=mistakes&due=1"
                  className="rounded-xl bg-slate-50/80 dark:bg-slate-800/50 hover:bg-slate-100/80 dark:hover:bg-slate-800 px-4 py-2.5 flex items-center justify-between transition-colors"
                >
                  <div className="flex items-center gap-2.5">
                    <RotateCcw className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
                    <span className={`${isYoung ? 'text-sm' : 'text-xs'} font-medium text-slate-600 dark:text-slate-300`}>
                      到期要复习的错题
                    </span>
                  </div>
                  <span
                    className={`text-sm font-bold font-mono tabular-nums ${
                      today_progress.due_reviews > 0
                        ? 'text-amber-600 dark:text-amber-400'
                        : 'text-slate-900 dark:text-white'
                    }`}
                  >
                    {today_progress.due_reviews}
                  </span>
                </Link>
              </div>

              {/* Self-Study Warm AI Nudge (never dead-ends with "you have no class") */}
              {!hasClass && competition === 'oi' && (
                <button
                  type="button"
                  onClick={() => setAiOpen(true)}
                  className="w-full rounded-xl border border-slate-200 dark:border-slate-700 hover:border-blue-400 px-3.5 py-2 text-xs text-slate-600 dark:text-slate-300 hover:text-blue-600 dark:hover:text-sky-400 flex items-center justify-between transition-colors"
                >
                  <span className="inline-flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-blue-600 dark:text-sky-400" />
                    自学卡壳了？随时找 AI 问一问
                  </span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              )}
            </section>
          </div>

          {/* =============================================================== */}
          {/* Row 2: Age-Adapted Progress / Readiness Card                    */}
          {/* =============================================================== */}
          {!isYoung && readiness && !isBeginner ? (
            <ExamReadinessCard
              data={readiness}
              singlePrimaryMode={!isSenior}
              maxBoostNodes={isSenior ? 3 : 2}
              title={isUpperPrimary ? '当前考级进度与提分建议' : '考力估分与提分建议'}
              expandLabel={`展开五项能力与全部 ${readiness.exams?.length || 12} 项考力`}
              expandedExtra={radarExpandedContent}
              onStartNode={(nodeId) =>
                navigate(`/student/learn?node=${encodeURIComponent(nodeId)}&tab=lecture`)
              }
            />
          ) : !isYoung ? (
            <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-bold text-slate-900 dark:text-white">
                  我的五项基本功
                </span>
                <button
                  type="button"
                  onClick={() => setFallbackRadarOpen((v) => !v)}
                  className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1"
                >
                  <span>{fallbackRadarOpen ? '收起' : '展开看看'}</span>
                  {fallbackRadarOpen ? (
                    <ChevronUp className="w-3.5 h-3.5" />
                  ) : (
                    <ChevronDown className="w-3.5 h-3.5" />
                  )}
                </button>
              </div>
              {fallbackRadarOpen && radarExpandedContent}
            </section>
          ) : null}
        </>
      )}

      {/* Row 3 (Conditional): Embedded Today's Bootcamp Schedule — ONLY if enrolled */}
      {active_bootcamp && (
        <section className="rounded-2xl bg-white dark:bg-slate-900 border border-amber-200/90 dark:border-amber-900/60 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-amber-100 dark:border-amber-900/40 bg-amber-50/40 dark:bg-amber-950/20 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <Flame className="w-4 h-4 text-amber-500 shrink-0" />
              <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
                今日集训日程 · {active_bootcamp.name}
              </span>
              <span className="px-2 py-0.5 rounded bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-[11px] font-mono font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                第 {active_bootcamp.current_day} / {active_bootcamp.total_days} 天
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
                目标达成度{' '}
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
                  目标：{active_bootcamp.target_award_name} · 做完入营摸底就会排好每天的课表
                </div>
                <Link
                  to="/student/test"
                  className="h-8 px-4 rounded-lg bg-amber-500 hover:bg-amber-600 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                >
                  <Play className="w-3.5 h-3.5" />
                  去做入营摸底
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
                  去看全部课程 →
                </Link>
              </div>
            )}
          </div>
        </section>
      )}

      {/* ================================================================= */}
      {/* Row 4: Age-Adapted Roadmap (Young = 4 Stepping Stones; Others = 6 Phases) */}
      {/* ================================================================= */}
      {!showOnboardingCard && (
        isYoung && current_phase_nodes && current_phase_nodes.length > 0 ? (
          <section
            data-testid="home-young-stepping-stones"
            className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card px-5 py-4 space-y-3"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-700 dark:text-slate-200 flex items-center gap-1.5">
                <BookOpen className="w-4 h-4 text-blue-600 dark:text-sky-400" />
                最近这几小步
              </h2>
              <Link
                to="/student/learn"
                className="text-xs font-medium text-blue-600 dark:text-sky-400 hover:underline"
              >
                看完整课程表 →
              </Link>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
              {current_phase_nodes.map((nd, idx) => (
                <Link
                  key={nd.id}
                  to={`/student/learn?node=${encodeURIComponent(nd.id)}&tab=lecture`}
                  className={`rounded-xl border px-3.5 py-3 transition-all flex items-center justify-between gap-2 ${
                    nd.is_current
                      ? 'border-blue-500 bg-blue-50/50 dark:bg-blue-950/30'
                      : 'border-slate-200 dark:border-slate-800 hover:border-blue-400 bg-slate-50/50 dark:bg-slate-950/40'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="text-[11px] font-semibold text-blue-600 dark:text-sky-400">
                      {nd.is_current ? '正在学这课' : nd.status === 'mastered' || nd.exempt ? '已经过关' : `第 ${idx + 1} 步`}
                    </div>
                    <div className="text-sm font-bold text-slate-900 dark:text-white truncate mt-0.5">
                      {nd.title}
                    </div>
                  </div>
                  {nd.status === 'mastered' || nd.exempt ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                  ) : (
                    <ArrowRight className="w-4 h-4 text-slate-400 shrink-0" />
                  )}
                </Link>
              ))}
            </div>
          </section>
        ) : (
          <section
            data-testid="home-phase-capsule-strip"
            className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card px-5 py-4 space-y-3"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-bold text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                <BookOpen className="w-3.5 h-3.5 text-blue-600 dark:text-sky-400" />
                六阶学习路线
              </h2>
              <Link
                to="/student/learn"
                className="text-xs font-medium text-blue-600 dark:text-sky-400 hover:underline"
              >
                打开完整课程大纲 →
              </Link>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
              {(phase_summary || [])
                .filter((p) => (!isUpperPrimary ? true : p.phase <= Math.max(2, current_stage.phase + 1)))
                .map((p) => {
                  const pct =
                    p.total_nodes > 0 ? Math.round((p.mastered_nodes / p.total_nodes) * 100) : 0;
                  const isCurrent = p.phase === (course?.phase ?? current_stage.phase);
                  const shortTitle = p.title.replace(/^Phase \d+\s*·\s*/i, '');
                  return (
                    <Link
                      key={p.phase}
                      to={`/student/learn?phase=${p.phase}`}
                      className={`flex-1 min-w-[140px] px-3 py-2 rounded-xl border transition-all flex flex-col gap-1.5 ${
                        isCurrent
                          ? 'border-blue-500 bg-blue-50/50 dark:bg-blue-950/30'
                          : 'border-slate-200/80 dark:border-slate-800 hover:border-blue-400 bg-slate-50/50 dark:bg-slate-950/40'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5 text-xs">
                        <span className="font-semibold text-slate-800 dark:text-slate-100 truncate">
                          <span className="font-mono text-blue-600 dark:text-sky-400 mr-1">
                            第{p.phase + 1}阶段
                          </span>
                          {shortTitle}
                        </span>
                        <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400 tabular-nums shrink-0">
                          {p.mastered_nodes}/{p.total_nodes}
                        </span>
                      </div>
                      <div className="h-1 rounded-full bg-slate-200/80 dark:bg-slate-800 overflow-hidden">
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
        )
      )}

      {/* Compact Exam Quick Entry Footer */}
      {current_stage.dual_condition_met && (
        <div className="rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 px-5 py-3.5 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs sm:text-sm font-semibold text-emerald-800 dark:text-emerald-300">
            <Award className="w-4 h-4" />
            <span>这一阶段学得差不多啦，可以挑一套模拟卷检验一下。</span>
          </div>
          <Link
            to="/student/exam"
            className="h-8 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1"
          >
            去选模拟卷
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      )}

      {/* ================================================================= */}
      {/* Clean Anytime Study Profile & Preferences Modal                   */}
      {/* ================================================================= */}
      {profileModalOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px] flex items-center justify-center p-4"
          onClick={() => setProfileModalOpen(false)}
        >
          <form
            onSubmit={handleSaveProfileModal}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-2xl p-5 space-y-4"
          >
            <div className="flex items-center justify-between pb-2 border-b border-slate-100 dark:border-slate-800">
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                调一下我的学习安排
              </h2>
              <button
                type="button"
                onClick={() => setProfileModalOpen(false)}
                className="p-1 rounded-md text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                aria-label="关闭"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3 text-sm">
              <label className="block">
                <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                  现在上几年级（会自动调整字号和页面节奏）
                </span>
                <select
                  value={editAge}
                  onChange={(e) => setEditAge(e.target.value as AgeBand)}
                  className="mt-1 w-full h-10 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  {AGE_BAND_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.title}（{o.desc}）
                    </option>
                  ))}
                </select>
              </label>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                    最近主要想干啥
                  </span>
                  <select
                    value={editPlanGoal}
                    onChange={(e) => setEditPlanGoal(e.target.value as Plan['goal'])}
                    className="mt-1 w-full h-10 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    {Object.entries(goals).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block">
                  <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                    讲义喜欢怎么读
                  </span>
                  <select
                    value={editReadingMode}
                    onChange={(e) => setEditReadingMode(e.target.value as Plan['reading_mode'])}
                    className="mt-1 w-full h-10 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    {Object.entries(modes).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                    目标方向
                  </span>
                  <select
                    value={editGoalType}
                    onChange={(e) => setEditGoalType(e.target.value as StudyGoalType)}
                    className="mt-1 w-full h-10 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    {GOAL_TYPE_OPTIONS.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.title}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block">
                  <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                    每周打算学几天
                  </span>
                  <select
                    value={editWeeklyDays}
                    onChange={(e) => setEditWeeklyDays(Number(e.target.value))}
                    className="mt-1 w-full h-10 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    {[2, 3, 4, 5, 6, 7].map((d) => (
                      <option key={d} value={d}>
                        每周 {d} 天
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block">
                <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                  目标考试日期（选填，填了首页会帮你算每周节奏）
                </span>
                <input
                  type="date"
                  value={editExamDate}
                  onChange={(e) => setEditExamDate(e.target.value)}
                  className="mt-1 w-full h-10 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
              </label>

              <p className="text-xs text-slate-500 dark:text-slate-400">
                随时都能改，换节奏和读法不会改你的成绩。
              </p>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
              <button
                type="button"
                onClick={() => setProfileModalOpen(false)}
                className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200"
              >
                先不改了
              </button>
              <button
                type="submit"
                disabled={saving}
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
              >
                {saving ? '保存中...' : '存好'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default StudentHomePage;
