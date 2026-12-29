import React, { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  BookMarked,
  CheckCircle2,
  Clock,
  Flame,
  ListFilter,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Target,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  Curriculum68Node,
  MistakeItem,
  NextProblemResponse,
  PitfallsResponse,
  PracticeTopicItem,
  ProblemListItem,
  SprintTargetTier,
  StudyMode,
  SubmissionDetail,
} from '@/types/api';
import { useAuthStore } from '@/stores/authStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars, VerdictBadge } from '@/components/ui/StatusBadge';
import { ProblemWorkbench } from '@/pages/ProblemWorkspacePage';

const TemplateCheatsheetDrawer = lazy(() => import('@/components/TemplateCheatsheetDrawer'));

/**
 * Student Portal `练` (`/student/practice`).
 * Clean 3 internal tabs: `智能推题` | `专题选刷` | `我的错题` (with 考前避坑清单).
 */
export const StudentPracticePage: React.FC = () => {
  const user = useAuthStore((s) => s.user);
  const competition = useWorkspaceStore((s) => s.competition);
  const [searchParams, setSearchParams] = useSearchParams();

  const tabParam = searchParams.get('tab');
  const activeTab: 'recommend' | 'topics' | 'mistakes' =
    tabParam === 'mistakes' || tabParam === 'pitfalls'
      ? 'mistakes'
      : tabParam === 'topics'
      ? 'topics'
      : 'recommend';
  const nodeId = searchParams.get('node') || searchParams.get('node_id') || undefined;

  // Tab 1: Smart Recommendation + Transparent Mastery Progress & Study Mode Switcher
  const [studyMode, setStudyMode] = useState<StudyMode>('foundation');
  const [sprintTier, setSprintTier] = useState<SprintTargetTier>('T1_T2');
  const [excludeIds, setExcludeIds] = useState<string[]>([]);
  const [recData, setRecData] = useState<NextProblemResponse | null>(null);
  const [recLoading, setRecLoading] = useState(true);
  const [recError, setRecError] = useState<string | null>(null);
  const [curriculumNodes, setCurriculumNodes] = useState<Curriculum68Node[]>([]);
  const [nodeMastery, setNodeMastery] = useState<{
    nodeId: string;
    title: string;
    score: number;
    remainingAc?: number;
    hintText?: string;
    nextNode?: { id: string; title: string } | null;
  } | null>(null);
  const [streakCount, setStreakCount] = useState(0);
  const [acToast, setAcToast] = useState<{
    score: number;
    masteryDelta: number;
    ratingDelta: number;
    streak: number;
  } | null>(null);
  const [unlockedNextNode, setUnlockedNextNode] = useState<{
    id: string;
    title: string;
  } | null>(null);

  // Tab 2: My Mistakes & Pitfalls
  const [mistakeSubTab, setMistakeSubTab] = useState<'list' | 'pitfalls'>(
    tabParam === 'pitfalls' ? 'pitfalls' : 'list'
  );
  const [mistakes, setMistakes] = useState<MistakeItem[]>([]);
  const [dueCount, setDueCount] = useState(0);
  const [mistakesLoading, setMistakesLoading] = useState(false);
  const [statusFilter, setStatusFilter] = useState('');
  const [dueOnly, setDueOnly] = useState(false);
  const [mistakeError, setMistakeError] = useState<string | null>(null);

  const [pitfalls, setPitfalls] = useState<PitfallsResponse | null>(null);
  const [pitfallsLoading, setPitfallsLoading] = useState(false);

  const [variantsModal, setVariantsModal] = useState<{
    nodeTitle: string;
    variants: ProblemListItem[];
  } | null>(null);
  const [variantsLoading, setVariantsLoading] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);

  // Tab 2: 专题选刷 (Topic Problem Picker with full V7 filters)
  const [topicPhase, setTopicPhase] = useState<number | null>(null);
  const [topicNodeId, setTopicNodeId] = useState<string>(nodeId || '');
  const [topicRatingBand, setTopicRatingBand] = useState<string>('all');
  const [topicSolved, setTopicSolved] = useState<'all' | 'unsolved' | 'solved'>('all');
  const [topicChineseOnly, setTopicChineseOnly] = useState<boolean>(false);
  const [topicMultiSolutionOnly, setTopicMultiSolutionOnly] = useState<boolean>(false);
  const [topicSourceSeries, setTopicSourceSeries] = useState<string>('');
  const [topicQualityTier, setTopicQualityTier] = useState<string>('');
  const [topicCognitiveLevel, setTopicCognitiveLevel] = useState<string>('');
  const [topicQuery, setTopicQuery] = useState('');
  const [topicOffset, setTopicOffset] = useState(0);
  const [topicItems, setTopicItems] = useState<PracticeTopicItem[]>([]);
  const [topicTotal, setTopicTotal] = useState(0);
  const [topicLoading, setTopicLoading] = useState(false);
  const [topicError, setTopicError] = useState<string | null>(null);
  const TOPIC_PAGE_SIZE = 20;

  const loadNext = useCallback(
    async (excludes: string[]) => {
      setRecLoading(true);
      setRecError(null);
      try {
        const res = await api.getNextProblem({
          node_id: nodeId,
          track_code:
            competition === 'oi'
              ? user?.assigned_track_code || user?.target_track_code || undefined
              : undefined,
          study_mode: studyMode,
          sprint_tier: studyMode === 'sprint' ? sprintTier : undefined,
          exclude_ids: excludes.length > 0 ? excludes.join(',') : undefined,
        });
        setRecData(res);
        if (res.node_progress) {
          setNodeMastery({
            nodeId: res.node_progress.node_id,
            title: res.node_progress.node_title,
            score: Math.round(res.node_progress.mastery_score),
            remainingAc: res.node_progress.remaining_ac_to_green,
            hintText: res.node_progress.hint_text,
            nextNode: res.node_progress.next_node
              ? {
                  id: res.node_progress.next_node.id,
                  title: res.node_progress.next_node.title,
                }
              : null,
          });
          if (typeof res.node_progress.ac_streak === 'number') {
            setStreakCount(res.node_progress.ac_streak);
          }
        }
      } catch (err) {
        setRecError(err instanceof ApiError ? err.message : '加载推荐题目失败');
      } finally {
        setRecLoading(false);
      }
    },
    [
      nodeId,
      competition,
      user?.assigned_track_code,
      user?.target_track_code,
      studyMode,
      sprintTier,
    ]
  );

  useEffect(() => {
    if (curriculumNodes.length > 0) return;
    api
      .getStudentCurriculum68()
      .then((res) => {
        setCurriculumNodes((res.phases || []).flatMap((p) => p.nodes || []));
      })
      .catch(() => {});
  }, [curriculumNodes.length]);

  useEffect(() => {
    if (activeTab === 'recommend') {
      setExcludeIds([]);
      setAcToast(null);
      setUnlockedNextNode(null);
      void loadNext([]);
    }
  }, [activeTab, loadNext]);

  const loadTopics = useCallback(async () => {
    setTopicLoading(true);
    setTopicError(null);
    try {
      let min_rating: number | undefined;
      let max_rating: number | undefined;
      if (topicRatingBand === 'entry') {
        max_rating = 1000;
      } else if (topicRatingBand === 'junior') {
        min_rating = 1000;
        max_rating = 1400;
      } else if (topicRatingBand === 'senior') {
        min_rating = 1400;
        max_rating = 1800;
      } else if (topicRatingBand === 'provincial') {
        min_rating = 1800;
      }
      const res = await api.getPracticeTopics({
        phase: topicPhase ?? undefined,
        node_id: topicNodeId || undefined,
        min_rating,
        max_rating,
        solved: topicSolved,
        chinese_only: topicChineseOnly || undefined,
        source_series: topicSourceSeries || undefined,
        quality_tier: topicQualityTier || undefined,
        cognitive_level: topicCognitiveLevel || undefined,
        multi_solution_only: topicMultiSolutionOnly || undefined,
        q: topicQuery.trim() || undefined,
        limit: TOPIC_PAGE_SIZE,
        offset: topicOffset,
      });
      setTopicItems(res.items || []);
      setTopicTotal(res.total || 0);
    } catch (err) {
      setTopicError(err instanceof ApiError ? err.message : '加载专题题库失败');
    } finally {
      setTopicLoading(false);
    }
  }, [
    topicPhase,
    topicNodeId,
    topicRatingBand,
    topicSolved,
    topicChineseOnly,
    topicSourceSeries,
    topicQualityTier,
    topicCognitiveLevel,
    topicMultiSolutionOnly,
    topicQuery,
    topicOffset,
  ]);

  useEffect(() => {
    if (activeTab !== 'topics') return;
    const timer = window.setTimeout(() => {
      void loadTopics();
    }, 120);
    return () => window.clearTimeout(timer);
  }, [activeTab, loadTopics]);

  // Sync current node mastery whenever active problem changes (fallback if server didn't attach node_progress)
  const activeProblemNodeId = recData?.problem?.node_id;
  const activeProblemNodeTitle = recData?.problem?.node_title;
  const hasServerNodeProgress = Boolean(recData?.node_progress);
  useEffect(() => {
    if (!activeProblemNodeId || hasServerNodeProgress) return;
    const found = curriculumNodes.find((n) => n.id === activeProblemNodeId);
    if (found) {
      setNodeMastery({
        nodeId: found.id,
        title: found.title,
        score: Math.round(found.mastery_score),
      });
    } else {
      api
        .getNodeDetail(activeProblemNodeId)
        .then((res) => {
          if (res.node) {
            setNodeMastery({
              nodeId: res.node.id,
              title: res.node.title,
              score: Math.round(res.node.mastery_score),
            });
          }
        })
        .catch(() => {
          setNodeMastery({
            nodeId: activeProblemNodeId,
            title: activeProblemNodeTitle || '',
            score: 0,
          });
        });
    }
  }, [activeProblemNodeId, activeProblemNodeTitle, curriculumNodes, hasServerNodeProgress]);

  const handleProblemSubmitted = useCallback(
    (sub: SubmissionDetail) => {
      const passed = sub.verdict === 'AC' || (sub.max_score > 0 && sub.score >= sub.max_score);
      if (!passed) {
        setStreakCount(typeof sub.ac_streak === 'number' ? sub.ac_streak : 0);
        return;
      }
      const nextStreak =
        typeof sub.ac_streak === 'number' && sub.ac_streak > 0
          ? sub.ac_streak
          : streakCount + 1;
      setStreakCount(nextStreak);
      const delta = Math.round(sub.mastery_delta || 0);
      setAcToast({
        score: sub.score,
        masteryDelta: delta,
        ratingDelta: Math.round(sub.rating_delta || 0),
        streak: nextStreak,
      });

      const currentNodeId = recData?.problem?.node_id;
      if (currentNodeId) {
        const prevScore = nodeMastery?.nodeId === currentNodeId ? nodeMastery.score : 0;
        const nextScore =
          typeof sub.new_node_mastery === 'number'
            ? Math.round(sub.new_node_mastery)
            : Math.min(100, prevScore + Math.max(delta, 0));
        const remAc =
          nextScore >= 80 ? 0 : Math.max(1, Math.ceil((80 - nextScore) / 22));
        setNodeMastery((prev) => ({
          nodeId: currentNodeId,
          title:
            (prev && prev.nodeId === currentNodeId ? prev.title : '') ||
            recData?.problem?.node_title ||
            '',
          score: nextScore,
          remainingAc: remAc,
          hintText:
            nextScore >= 80
              ? '本节已点亮绿灯，可进入下一节学习！'
              : `再独立 AC ${remAc} 题点亮绿灯解锁下一节`,
          nextNode: sub.next_node
            ? { id: sub.next_node.id, title: sub.next_node.title }
            : prev?.nextNode ?? null,
        }));

        if (sub.node_mastered_now || (nextScore >= 80 && prevScore < 80)) {
          const fallbackIdx = curriculumNodes.findIndex((n) => n.id === currentNodeId);
          const fallbackNext = fallbackIdx >= 0 ? curriculumNodes[fallbackIdx + 1] : undefined;
          const targetNext =
            sub.next_node || nodeMastery?.nextNode || fallbackNext;
          setUnlockedNextNode({
            id: targetNext?.id || currentNodeId,
            title: targetNext?.title || '下一节课程',
          });
        }
      }
    },
    [streakCount, recData?.problem?.node_id, recData?.problem?.node_title, nodeMastery, curriculumNodes]
  );

  const loadMistakes = useCallback(async () => {
    setMistakesLoading(true);
    setMistakeError(null);
    try {
      const res = await api.getMistakes({
        competition,
        status: statusFilter || undefined,
        due_only: dueOnly || undefined,
      });
      setMistakes(res.items || []);
      setDueCount(res.due_count || 0);
    } catch (err) {
      setMistakeError(err instanceof ApiError ? err.message : '加载错题失败');
    } finally {
      setMistakesLoading(false);
    }
  }, [competition, statusFilter, dueOnly]);

  useEffect(() => {
    if (activeTab !== 'mistakes') return;
    if (mistakeSubTab === 'list') {
      void loadMistakes();
    } else {
      setPitfallsLoading(true);
      api
        .getPitfalls()
        .then(setPitfalls)
        .catch((err) =>
          setMistakeError(err instanceof ApiError ? err.message : '加载避坑清单失败')
        )
        .finally(() => setPitfallsLoading(false));
    }
  }, [activeTab, mistakeSubTab, loadMistakes]);

  const handleSkipNext = () => {
    const currId = recData?.problem?.id;
    const nextExcludes = currId ? [...excludeIds.slice(-15), currId] : excludeIds;
    setExcludeIds(nextExcludes);
    void loadNext(nextExcludes);
  };

  const handleResolveMistake = async (id: string) => {
    setMistakeError(null);
    try {
      const updated = await api.resolveMistake(id);
      setMistakes((prev) => prev.map((m) => (m.id === id ? updated : m)));
    } catch (err) {
      setMistakeError(err instanceof ApiError ? err.message : '更新失败');
    }
  };

  const openVariants = async (id: string) => {
    setVariantsLoading(true);
    setMistakeError(null);
    try {
      const res = await api.getMistakeVariants(id);
      setVariantsModal({ nodeTitle: res.node_title, variants: res.variants || [] });
    } catch (err) {
      setMistakeError(err instanceof ApiError ? err.message : '加载变式题失败');
    } finally {
      setVariantsLoading(false);
    }
  };

  const switchMainTab = (next: 'recommend' | 'topics' | 'mistakes') => {
    if (next === 'recommend') {
      setSearchParams(nodeId ? { node: nodeId } : {}, { replace: true });
    } else if (next === 'topics') {
      setSearchParams({ tab: 'topics' }, { replace: true });
    } else {
      setSearchParams({ tab: 'mistakes' }, { replace: true });
    }
  };

  const activeProblemPhase = (() => {
    const nId = recData?.problem?.node_id || topicNodeId || nodeId;
    if (nId) {
      const hit = curriculumNodes.find((n) => n.id === nId);
      if (hit) return hit.phase;
    }
    return topicPhase;
  })();

  const filteredTopicNodes =
    topicPhase !== null
      ? curriculumNodes.filter((n) => n.phase === topicPhase)
      : curriculumNodes;

  const rec = recData?.recommendation;
  const masteryPct = Math.min(100, Math.max(0, nodeMastery?.score ?? 0));
  const remainingAc =
    nodeMastery?.remainingAc !== undefined
      ? nodeMastery.remainingAc
      : masteryPct >= 80
      ? 0
      : Math.max(1, Math.ceil((80 - masteryPct) / 22));
  const masteryHintText =
    nodeMastery?.hintText ||
    (remainingAc > 0 ? `再独立 AC ${remainingAc} 题点亮绿灯解锁下一节` : '已点亮绿灯');

  return (
    <div className="w-full h-[calc(100vh-3.5rem)] flex flex-col overflow-hidden">
      {/* Ultra-Clean 3-Tab Header (`智能推题` | `专题选刷` | `我的错题`) + Compact Mastery Progress */}
      <div className="h-11 shrink-0 px-4 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs font-semibold shrink-0">
            <button
              type="button"
              onClick={() => switchMainTab('recommend')}
              className={`px-3 py-1.5 rounded-md inline-flex items-center gap-1.5 transition-all ${
                activeTab === 'recommend'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <Target className="w-3.5 h-3.5" />
              智能推题
            </button>
            <button
              type="button"
              data-testid="practice-topics-tab"
              onClick={() => switchMainTab('topics')}
              className={`px-3 py-1.5 rounded-md inline-flex items-center gap-1.5 transition-all ${
                activeTab === 'topics'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <ListFilter className="w-3.5 h-3.5" />
              专题选刷
            </button>
            <button
              type="button"
              onClick={() => switchMainTab('mistakes')}
              className={`px-3 py-1.5 rounded-md inline-flex items-center gap-1.5 transition-all ${
                activeTab === 'mistakes'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              我的错题
            </button>
          </div>

          {activeTab === 'recommend' && nodeMastery && (
            <div className="hidden lg:flex items-center gap-2.5 text-xs min-w-0">
              <span className="font-medium text-slate-700 dark:text-slate-200 truncate max-w-[140px]">
                {nodeMastery.title}
              </span>
              <div className="w-20 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden shrink-0">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    masteryPct >= 80 ? 'bg-emerald-500' : 'bg-blue-600'
                  }`}
                  style={{ width: `${Math.min(100, Math.round((masteryPct / 80) * 100))}%` }}
                />
              </div>
              <span className="font-mono font-semibold text-slate-600 dark:text-slate-300 tabular-nums shrink-0">
                {masteryPct}% / 80%
              </span>
              <span className="text-[11px] text-slate-500 dark:text-slate-400 shrink-0">
                {masteryHintText}
              </span>
            </div>
          )}

          {activeTab === 'recommend' && acToast && (
            <span className="hidden xl:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-[11px] font-semibold tabular-nums shrink-0">
              <CheckCircle2 className="w-3.5 h-3.5" />
              AC {acToast.score}
              {acToast.masteryDelta > 0 ? ` · 掌握度 +${acToast.masteryDelta}%` : ''}
              {acToast.ratingDelta > 0 ? ` · Rating +${acToast.ratingDelta}` : ''}
              {acToast.streak > 1 ? (
                <span className="inline-flex items-center gap-0.5 text-amber-600 dark:text-amber-400">
                  <Flame className="w-3 h-3" />
                  连对 {acToast.streak}
                </span>
              ) : null}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {activeTab === 'recommend' && (
            <>
              {/* V7 Study Mode / Sprint Tier Capsule Switcher */}
              {competition === 'oi' && (
                <div
                  data-testid="practice-mode-switcher"
                  className="hidden md:inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-[11px] font-semibold"
                >
                  <button
                    type="button"
                    onClick={() => setStudyMode('foundation')}
                    className={`px-2 py-1 rounded-md transition-colors ${
                      studyMode === 'foundation'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-sky-400 shadow-sm'
                        : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                    }`}
                  >
                    基础爬坡
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setStudyMode('sprint');
                      setSprintTier('T1_T2');
                    }}
                    className={`px-2 py-1 rounded-md transition-colors ${
                      studyMode === 'sprint' && sprintTier === 'T1_T2'
                        ? 'bg-white dark:bg-slate-900 text-amber-600 dark:text-amber-400 shadow-sm'
                        : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                    }`}
                  >
                    冲刺 T1–T2
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setStudyMode('sprint');
                      setSprintTier('T3_T4');
                    }}
                    className={`px-2 py-1 rounded-md transition-colors ${
                      studyMode === 'sprint' && sprintTier === 'T3_T4'
                        ? 'bg-white dark:bg-slate-900 text-rose-600 dark:text-rose-400 shadow-sm'
                        : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                    }`}
                  >
                    冲刺 T3–T4
                  </button>
                </div>
              )}
              {rec?.problem_rating ? (
                <span className="hidden sm:inline px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[11px] font-mono font-semibold text-slate-600 dark:text-slate-300 tabular-nums">
                  {rec.gate2_cognitive_level ? `${rec.gate2_cognitive_level} · ` : ''}R{rec.problem_rating}
                </span>
              ) : null}
              {nodeId && (
                <button
                  type="button"
                  onClick={() => setSearchParams({}, { replace: true })}
                  className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
                >
                  全局推题
                </button>
              )}
              <button
                type="button"
                disabled={recLoading}
                onClick={handleSkipNext}
                className="h-7 px-3 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
              >
                <RefreshCw className={`w-3 h-3 ${recLoading ? 'animate-spin' : ''}`} />
                换一题
              </button>
            </>
          )}
          {competition === 'oi' && (
            <button
              type="button"
              data-testid="practice-templates-btn"
              onClick={() => setTemplatesOpen(true)}
              className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
              title="打开全站 68 节 C++17 模板速查手册"
            >
              <BookMarked className="w-3.5 h-3.5 text-blue-600 dark:text-sky-400" />
              <span>模板速查</span>
            </button>
          )}
        </div>
      </div>

      {/* Instant Green-Light Celebration Banner when Mastery Hits >= 80% */}
      {activeTab === 'recommend' && unlockedNextNode && (
        <div className="shrink-0 px-4 py-2 bg-emerald-50 dark:bg-emerald-950/50 border-b border-emerald-200 dark:border-emerald-900 flex items-center justify-between gap-3 text-xs">
          <div className="flex items-center gap-2 font-semibold text-emerald-800 dark:text-emerald-200">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span>
              本知识点已点亮绿灯（≥80%），已解锁下一节「{unlockedNextNode.title}」
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Link
              to={`/student/learn?node=${encodeURIComponent(unlockedNextNode.id)}`}
              className="h-7 px-3 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white font-semibold inline-flex items-center gap-1"
            >
              进入下一节「学」
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
            <button
              type="button"
              onClick={() => setUnlockedNextNode(null)}
              className="p-1 text-emerald-700/70 hover:text-emerald-900 dark:text-emerald-300"
              aria-label="关闭"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Body */}
      {activeTab === 'recommend' ? (
        <div className="flex-1 min-h-0">
          {recLoading && !recData ? (
            <PageLoader />
          ) : recError || !recData?.problem ? (
            <div className="max-w-xl mx-auto px-6 py-16 text-center space-y-4">
              <div className="text-sm text-slate-500">
                {recError || '当前暂无待练推荐题'}
              </div>
              <button
                type="button"
                onClick={() => {
                  setExcludeIds([]);
                  void loadNext([]);
                }}
                className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
              >
                重新推荐
              </button>
            </div>
          ) : (
            <ProblemWorkbench
              problem={recData.problem}
              heightClass="h-full"
              embedded
              showTemplatesButton={false}
              onSubmitted={handleProblemSubmitted}
            />
          )}
        </div>
      ) : activeTab === 'topics' ? (
        <div className="flex-1 overflow-y-auto">
          <div
            data-testid="practice-topics-panel"
            className="w-full max-w-[1560px] mx-auto px-6 xl:px-8 py-5 space-y-4"
          >
            {/* Filter Toolbar */}
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                {/* Phase Pills */}
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setTopicPhase(null);
                      setTopicNodeId('');
                      setTopicOffset(0);
                    }}
                    className={`px-2.5 py-1 rounded-md text-xs font-semibold transition-colors ${
                      topicPhase === null
                        ? 'bg-blue-600 text-white'
                        : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-slate-900'
                    }`}
                  >
                    全部阶段
                  </button>
                  {[0, 1, 2, 3, 4, 5].map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => {
                        setTopicPhase((prev) => (prev === p ? null : p));
                        setTopicNodeId('');
                        setTopicOffset(0);
                      }}
                      className={`px-2.5 py-1 rounded-md font-mono text-xs font-semibold transition-colors ${
                        topicPhase === p
                          ? 'bg-blue-600 text-white'
                          : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-slate-900'
                      }`}
                    >
                      P{p}
                    </button>
                  ))}
                </div>

                {/* Search Input */}
                <div className="relative w-full sm:w-64">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    data-testid="practice-topics-search"
                    value={topicQuery}
                    onChange={(e) => {
                      setTopicQuery(e.target.value);
                      setTopicOffset(0);
                    }}
                    placeholder="搜题号 / 标题 / 标签..."
                    className="w-full h-8 pl-8 pr-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950 text-xs focus:outline-none focus:border-blue-500"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  {/* Knowledge Node Dropdown */}
                  <select
                    aria-label="按知识点筛选"
                    value={topicNodeId}
                    onChange={(e) => {
                      setTopicNodeId(e.target.value);
                      setTopicOffset(0);
                    }}
                    className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-700 dark:text-slate-200 max-w-[220px]"
                  >
                    <option value="">全部知识点</option>
                    {filteredTopicNodes.map((n) => (
                      <option key={n.id} value={n.id}>
                        P{n.phase} · {n.title}
                      </option>
                    ))}
                  </select>

                  {/* Rating Band */}
                  <select
                    aria-label="按难度筛选"
                    value={topicRatingBand}
                    onChange={(e) => {
                      setTopicRatingBand(e.target.value);
                      setTopicOffset(0);
                    }}
                    className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-700 dark:text-slate-200"
                  >
                    <option value="all">全部难度</option>
                    <option value="entry">入门 (≤1000)</option>
                    <option value="junior">普及 (1000-1400)</option>
                    <option value="senior">提高 (1400-1800)</option>
                    <option value="provincial">省选 (1800+)</option>
                  </select>

                  {/* Solved Filter */}
                  <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs">
                    {[
                      { key: 'all' as const, label: '全部' },
                      { key: 'unsolved' as const, label: '未通过' },
                      { key: 'solved' as const, label: '已通过' },
                    ].map((s) => (
                      <button
                        key={s.key}
                        type="button"
                        onClick={() => {
                          setTopicSolved(s.key);
                          setTopicOffset(0);
                        }}
                        className={`px-2.5 py-1 rounded-md font-medium ${
                          topicSolved === s.key
                            ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                            : 'text-slate-500'
                        }`}
                      >
                        {s.label}
                      </button>
                    ))}
                  </div>

                  {/* V7 Extended Topic Filters: Source, Quality, Cognitive Tier, Chinese-only, Multi-solution */}
                  <select
                    aria-label="按来源筛选"
                    value={topicSourceSeries}
                    onChange={(e) => {
                      setTopicSourceSeries(e.target.value);
                      setTopicOffset(0);
                    }}
                    className="h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-700 dark:text-slate-200"
                  >
                    <option value="">全部来源</option>
                    <option value="ccf_gesp">GESP</option>
                    <option value="ccf_csp_j">CSP-J</option>
                    <option value="ccf_csp_s">CSP-S</option>
                    <option value="ccf_noip">NOIP</option>
                    <option value="codeforces">Codeforces</option>
                    <option value="atcoder_abc">AtCoder</option>
                    <option value="cses">CSES</option>
                    <option value="usaco">USACO</option>
                  </select>

                  <select
                    aria-label="按质量档筛选"
                    value={topicQualityTier}
                    onChange={(e) => {
                      setTopicQualityTier(e.target.value);
                      setTopicOffset(0);
                    }}
                    className="h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-700 dark:text-slate-200"
                  >
                    <option value="">质量 S/A/B</option>
                    <option value="S">S 级精品</option>
                    <option value="A">A 级核心</option>
                    <option value="B">B 级储备</option>
                  </select>

                  <select
                    aria-label="按认知层级筛选"
                    value={topicCognitiveLevel}
                    onChange={(e) => {
                      setTopicCognitiveLevel(e.target.value);
                      setTopicOffset(0);
                    }}
                    className="h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-700 dark:text-slate-200"
                  >
                    <option value="">层级 T1–T4</option>
                    <option value="T1">T1 模板</option>
                    <option value="T2">T2 变式</option>
                    <option value="T3">T3 融合</option>
                    <option value="T4">T4 思维</option>
                  </select>

                  <button
                    type="button"
                    data-testid="topics-chinese-only-btn"
                    onClick={() => {
                      setTopicChineseOnly((v) => !v);
                      setTopicOffset(0);
                    }}
                    className={`h-8 px-2.5 rounded-lg border text-xs font-medium transition-colors ${
                      topicChineseOnly
                        ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-sky-300'
                        : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    仅看中文题
                  </button>

                  <button
                    type="button"
                    data-testid="topics-multi-sol-btn"
                    onClick={() => {
                      setTopicMultiSolutionOnly((v) => !v);
                      setTopicOffset(0);
                    }}
                    className={`h-8 px-2.5 rounded-lg border text-xs font-medium transition-colors ${
                      topicMultiSolutionOnly
                        ? 'border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                        : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    多解法题
                  </button>
                </div>

                <span className="text-xs text-slate-400 tabular-nums">
                  共 {topicTotal} 道专题练习题
                </span>
              </div>
            </div>

            {topicError && (
              <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-3.5 py-2 rounded-lg">
                {topicError}
              </div>
            )}

            {/* Topic Problem Table */}
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
              {topicLoading ? (
                <PageLoader compact />
              ) : topicItems.length === 0 ? (
                <div className="py-16 text-center text-sm text-slate-400">
                  没有符合当前筛选条件的题目
                </div>
              ) : (
                <div className="divide-y divide-slate-100 dark:divide-slate-800">
                  {topicItems.map((item) => (
                    <div
                      key={item.id}
                      data-testid={`topic-problem-row-${item.id}`}
                      className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-4 hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                    >
                      <div className="flex items-center gap-3 min-w-0 flex-1">
                        {item.solved ? (
                          <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                        ) : (
                          <span className="w-4 h-4 rounded-full border border-slate-300 dark:border-slate-700 shrink-0" />
                        )}
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-mono text-xs text-slate-400 shrink-0">
                              {item.pid}
                            </span>
                            <Link
                              to={`/student/problems/${item.id}`}
                              className="text-sm font-semibold text-slate-900 dark:text-white hover:text-blue-600 truncate"
                            >
                              {item.title}
                            </Link>
                            {item.difficulty_rating ? (
                              <span className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-mono text-[11px] font-semibold tabular-nums">
                                R{item.difficulty_rating}
                              </span>
                            ) : null}
                            {item.cognitive_level && (
                              <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-mono text-[11px]">
                                {item.cognitive_level}
                              </span>
                            )}
                            {item.solution_count && item.solution_count > 1 ? (
                              <span className="px-1.5 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 text-[11px] font-medium">
                                {item.solution_count} 解
                              </span>
                            ) : null}
                          </div>
                          <div className="flex items-center gap-2.5 mt-0.5 text-xs text-slate-400">
                            {item.phase !== null && item.phase !== undefined && (
                              <span className="font-mono">P{item.phase}</span>
                            )}
                            {item.node_title && <span>{item.node_title}</span>}
                            {item.attempts && item.attempts > 0 ? (
                              <span className="tabular-nums">
                                已交 {item.attempts} 次 · 最高 {item.best_score} 分
                              </span>
                            ) : null}
                          </div>
                        </div>
                      </div>

                      <Link
                        to={`/student/problems/${item.id}`}
                        className="h-8 px-3.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1 shrink-0"
                      >
                        {item.solved ? '再刷一次' : '去做题'}
                        <ArrowRight className="w-3.5 h-3.5" />
                      </Link>
                    </div>
                  ))}
                </div>
              )}

              {/* Pagination Footer */}
              {topicTotal > TOPIC_PAGE_SIZE && (
                <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500">
                  <span className="tabular-nums">
                    第 {Math.floor(topicOffset / TOPIC_PAGE_SIZE) + 1} /{' '}
                    {Math.max(1, Math.ceil(topicTotal / TOPIC_PAGE_SIZE))} 页
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={topicOffset === 0}
                      onClick={() => setTopicOffset((o) => Math.max(0, o - TOPIC_PAGE_SIZE))}
                      className="h-7 px-3 rounded-md border border-slate-200 dark:border-slate-700 disabled:opacity-40"
                    >
                      上一页
                    </button>
                    <button
                      type="button"
                      disabled={topicOffset + TOPIC_PAGE_SIZE >= topicTotal}
                      onClick={() => setTopicOffset((o) => o + TOPIC_PAGE_SIZE)}
                      className="h-7 px-3 rounded-md border border-slate-200 dark:border-slate-700 disabled:opacity-40"
                    >
                      下一页
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto">
          <div className="w-full max-w-[1560px] mx-auto px-6 xl:px-8 py-5 space-y-4">
            {/* Sub-bar: Mistake List | Pitfall Checklist */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs font-semibold">
                  <button
                    type="button"
                    onClick={() => setMistakeSubTab('list')}
                    className={`px-3 py-1 rounded-md transition-all ${
                      mistakeSubTab === 'list'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                        : 'text-slate-500'
                    }`}
                  >
                    错题重刷
                  </button>
                  <button
                    type="button"
                    onClick={() => setMistakeSubTab('pitfalls')}
                    className={`px-3 py-1 rounded-md inline-flex items-center gap-1 transition-all ${
                      mistakeSubTab === 'pitfalls'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                        : 'text-slate-500'
                    }`}
                  >
                    <AlertTriangle className="w-3.5 h-3.5 text-amber-500" />
                    考前避坑清单
                  </button>
                </div>

                {mistakeSubTab === 'list' && (
                  <>
                    <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs">
                      {[
                        { key: '', label: '全部' },
                        { key: 'open', label: '待订正' },
                        { key: 'reviewing', label: '复刷中' },
                        { key: 'resolved', label: '已掌握' },
                      ].map((f) => (
                        <button
                          key={f.key}
                          type="button"
                          onClick={() => setStatusFilter(f.key)}
                          className={`px-2.5 py-1 rounded-md font-medium ${
                            statusFilter === f.key
                              ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                              : 'text-slate-500'
                          }`}
                        >
                          {f.label}
                        </button>
                      ))}
                    </div>

                    <button
                      type="button"
                      onClick={() => setDueOnly((v) => !v)}
                      className={`h-7 px-2.5 rounded-lg border text-xs font-medium inline-flex items-center gap-1 ${
                        dueOnly
                          ? 'border-amber-400 bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300'
                          : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
                      }`}
                    >
                      <Clock className="w-3.5 h-3.5" />
                      待复刷 ({dueCount})
                    </button>
                  </>
                )}
              </div>

              <span className="text-xs text-slate-400 tabular-nums">
                {mistakeSubTab === 'list'
                  ? `${mistakes.length} 条记录`
                  : `${pitfalls?.total_reflections ?? 0} 次复盘`}
              </span>
            </div>

            {mistakeError && (
              <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-3.5 py-2 rounded-lg">
                {mistakeError}
              </div>
            )}

            {mistakeSubTab === 'pitfalls' ? (
              pitfallsLoading ? (
                <PageLoader compact />
              ) : !pitfalls || pitfalls.items.length === 0 ? (
                <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 py-16 text-center text-sm text-slate-400">
                  暂无个人错因复盘记录
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {pitfalls.items.map((item) => (
                    <div
                      key={item.tag}
                      className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-bold text-slate-900 dark:text-white">
                          {item.label}
                        </span>
                        <span className="px-2 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 text-xs font-bold tabular-nums">
                          {item.count} 次
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                        {item.advice}
                      </p>
                      {item.recent_problems && item.recent_problems.length > 0 && (
                        <div className="pt-2 border-t border-slate-100 dark:border-slate-800 flex flex-wrap gap-1.5">
                          {item.recent_problems.slice(0, 4).map((rp, idx) => (
                            <Link
                              key={`${rp.problem_id}-${idx}`}
                              to={`/student/problems/${rp.problem_id}`}
                              className="px-2 py-1 rounded-md bg-slate-50 dark:bg-slate-800 hover:text-blue-600 text-xs text-slate-700 dark:text-slate-200"
                            >
                              {rp.title}
                            </Link>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )
            ) : (
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
                {mistakesLoading ? (
                  <PageLoader compact />
                ) : mistakes.length === 0 ? (
                  <div className="py-16 text-center text-sm text-slate-400">暂无错题记录</div>
                ) : (
                  <div className="divide-y divide-slate-100 dark:divide-slate-800">
                    {mistakes.map((m) => (
                      <div
                        key={m.id}
                        className="px-5 py-4 flex flex-wrap items-center justify-between gap-4 hover:bg-slate-50/70 dark:hover:bg-slate-800/30 transition-colors"
                      >
                        <div className="min-w-0 space-y-1">
                          <div className="flex items-center gap-2.5 flex-wrap">
                            <Link
                              to={`/student/problems/${m.problem_id}`}
                              className="text-sm font-semibold text-slate-900 dark:text-white hover:text-blue-600"
                            >
                              {m.problem_title}
                            </Link>
                            <VerdictBadge verdict={m.error_tag} />
                            {m.is_due && (
                              <span className="px-1.5 py-0.5 rounded text-[11px] font-medium bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300">
                                今日复刷
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-3 text-xs text-slate-400 tabular-nums">
                            <span>{m.node_title}</span>
                            <span>最近得分 {m.last_score}</span>
                            <span>已复刷 {m.review_count} 次</span>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <Link
                            to={`/student/problems/${m.problem_id}`}
                            className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium inline-flex items-center gap-1"
                          >
                            <RefreshCw className="w-3.5 h-3.5" />
                            重做
                          </Link>
                          <button
                            type="button"
                            disabled={variantsLoading}
                            onClick={() => void openVariants(m.id)}
                            className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                          >
                            <Sparkles className="w-3.5 h-3.5 text-blue-600" />
                            变式题
                          </button>
                          {m.status !== 'resolved' && (
                            <button
                              type="button"
                              onClick={() => void handleResolveMistake(m.id)}
                              className="h-8 px-3 rounded-lg border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/40 text-xs font-medium inline-flex items-center gap-1"
                            >
                              <CheckCircle2 className="w-3.5 h-3.5" />
                              已掌握
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Variants Modal */}
      {variantsModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/40 backdrop-blur-[1px] flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <span className="text-sm font-semibold text-slate-900 dark:text-white">
                {variantsModal.nodeTitle} · 同源变式题
              </span>
              <button
                type="button"
                onClick={() => setVariantsModal(null)}
                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 max-h-80 overflow-y-auto space-y-2">
              {variantsModal.variants.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-400">暂无同节点其他变式题</div>
              ) : (
                variantsModal.variants.map((v) => (
                  <Link
                    key={v.id}
                    to={`/student/problems/${v.id}`}
                    onClick={() => setVariantsModal(null)}
                    className="flex items-center justify-between px-3.5 py-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-sm"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono text-xs text-slate-400">{v.pid}</span>
                      <span className="font-medium text-slate-800 dark:text-slate-100 truncate">
                        {v.title}
                      </span>
                    </div>
                    <DifficultyStars level={v.difficulty} />
                  </Link>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {templatesOpen && (
        <Suspense fallback={null}>
          <TemplateCheatsheetDrawer
            open
            initialPhase={activeProblemPhase ?? null}
            onClose={() => setTemplatesOpen(false)}
          />
        </Suspense>
      )}
    </div>
  );
};

export default StudentPracticePage;
