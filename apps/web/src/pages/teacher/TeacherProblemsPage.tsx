import React, { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Layers,
  Search,
  Wand2,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CurationQueueResponse,
  Curriculum68Phase,
  ProblemKind,
  ProblemListItem,
  QualityTier,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars } from '@/components/ui/StatusBadge';

const AuthoringStudioPage = lazy(() => import('@/pages/AuthoringStudioPage'));

type ProblemsTab = 'catalog' | 'authoring' | 'queue';

const PAGE_SIZE = 25;

const SOURCE_SERIES_OPTIONS = [
  { value: '', label: '全部题源' },
  { value: 'ccf_gesp', label: 'CCF GESP' },
  { value: 'ccf_csp_j', label: 'CCF CSP-J' },
  { value: 'ccf_csp_s', label: 'CCF CSP-S' },
  { value: 'ccf_noip', label: 'CCF NOIP' },
  { value: 'codeforces', label: 'Codeforces' },
  { value: 'atcoder_abc', label: 'AtCoder ABC' },
  { value: 'atcoder_edpc', label: 'AtCoder EDPC' },
  { value: 'cses', label: 'CSES' },
  { value: 'usaco', label: 'USACO' },
  { value: 'joi', label: 'JOI' },
  { value: 'classic_original', label: '经典原创' },
];

const KIND_LABELS: Record<ProblemKind, string> = {
  oi_objective: 'OI 客观',
  oi_code: 'OI 编程',
  llm_objective: 'AI 理论',
  llm_prompt: 'Prompt',
};

function parseTab(raw: string | null): ProblemsTab {
  if (raw === 'authoring' || raw === 'queue' || raw === 'catalog') return raw;
  return 'catalog';
}

export const TeacherProblemsPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab: ProblemsTab = parseTab(searchParams.get('tab'));

  const setActiveTab = (tab: ProblemsTab) => {
    const next = new URLSearchParams(searchParams);
    next.set('tab', tab);
    setSearchParams(next, { replace: true });
  };

  // Shared 68-node dropdown data
  const [curriculumPhases, setCurriculumPhases] = useState<Curriculum68Phase[]>([]);

  // Tab 1: Catalog state
  const [query, setQuery] = useState('');
  const [sourceSeries, setSourceSeries] = useState('');
  const [qualityTier, setQualityTier] = useState('');
  const [cognitiveLevel, setCognitiveLevel] = useState('');
  const [role, setRole] = useState<'' | 'example' | 'practice'>('');
  const [nodeId, setNodeId] = useState('');
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<ProblemListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  // Tab 3: 68-Node Curation Queue state
  const [queuePhase, setQueuePhase] = useState<number | undefined>(undefined);
  const [queue, setQueue] = useState<CurationQueueResponse | null>(null);
  const [queueLoading, setQueueLoading] = useState(false);
  const [queueError, setQueueError] = useState<string | null>(null);

  // Quick Curate Modal
  const [curateNode, setCurateNode] = useState<{ id: string; title: string } | null>(null);
  const [nodeProblems, setNodeProblems] = useState<ProblemListItem[]>([]);
  const [nodeProblemsLoading, setNodeProblemsLoading] = useState(false);
  const [curateSavingId, setCurateSavingId] = useState<string | null>(null);
  const [curateError, setCurateError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getTeacherCurriculum68()
      .then((res) => setCurriculumPhases(res.phases || []))
      .catch(() => {});
  }, []);

  useEffect(() => {
    setPage(1);
  }, [query, sourceSeries, qualityTier, cognitiveLevel, role, nodeId]);

  useEffect(() => {
    if (activeTab !== 'catalog') return;
    let active = true;
    const timer = window.setTimeout(() => {
      setCatalogLoading(true);
      setCatalogError(null);
      api
        .getProblems({
          q: query.trim() || undefined,
          source_series: sourceSeries || undefined,
          quality_tier: qualityTier || undefined,
          cognitive_level: cognitiveLevel || undefined,
          role: role || undefined,
          node_id: nodeId || undefined,
          page,
          page_size: PAGE_SIZE,
        })
        .then((res) => {
          if (!active) return;
          setItems(res.items || []);
          setTotal(res.total || 0);
        })
        .catch((err) => {
          if (!active) return;
          setItems([]);
          setTotal(0);
          setCatalogError(err instanceof ApiError ? err.message : '加载题库列表失败');
        })
        .finally(() => {
          if (active) setCatalogLoading(false);
        });
    }, 160);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [activeTab, query, sourceSeries, qualityTier, cognitiveLevel, role, nodeId, page]);

  const loadQueue = useCallback(async () => {
    setQueueLoading(true);
    setQueueError(null);
    try {
      const res = await api.getCurationQueue(
        queuePhase !== undefined ? { phase: queuePhase } : undefined
      );
      setQueue(res);
    } catch (err) {
      setQueueError(err instanceof ApiError ? err.message : '加载 68 节点配题概览失败');
    } finally {
      setQueueLoading(false);
    }
  }, [queuePhase]);

  useEffect(() => {
    if (activeTab === 'queue') {
      loadQueue();
    }
  }, [activeTab, loadQueue]);

  const openCurateNode = async (targetNodeId: string, nodeTitle: string) => {
    setCurateNode({ id: targetNodeId, title: nodeTitle });
    setNodeProblemsLoading(true);
    setCurateError(null);
    try {
      const res = await api.getProblems({
        node_id: targetNodeId,
        include_review_required: true,
        page_size: 40,
      });
      setNodeProblems(res.items || []);
    } catch (err) {
      setNodeProblems([]);
      setCurateError(err instanceof ApiError ? err.message : '加载节点题目失败');
    } finally {
      setNodeProblemsLoading(false);
    }
  };

  const quickCurate = async (
    problemId: string,
    patch: { quality_tier?: QualityTier; copyright_status?: string; usage_pools?: string[] }
  ) => {
    setCurateSavingId(problemId);
    setCurateError(null);
    try {
      await api.curateProblem(problemId, patch);
      setNodeProblems((prev) =>
        prev.map((p) => (p.id === problemId ? { ...p, ...patch } : p))
      );
      await loadQueue();
    } catch (err) {
      setCurateError(err instanceof ApiError ? err.message : '更新题目分级失败');
    } finally {
      setCurateSavingId(null);
    }
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="w-full flex flex-col">
      {/* Unified 3-Tab Header */}
      <div className="px-6 pt-5 pb-3 border-b border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900">
        <div className="max-w-[1400px] mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex p-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs font-semibold">
            <button
              type="button"
              onClick={() => setActiveTab('catalog')}
              className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                activeTab === 'catalog'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <BookOpen className="w-3.5 h-3.5" />
              精选全库
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('authoring')}
              className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                activeTab === 'authoring'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <Wand2 className="w-3.5 h-3.5" />
              多源出题工坊
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('queue')}
              className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                activeTab === 'queue'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <Layers className="w-3.5 h-3.5" />
              68节点配题概览
            </button>
          </div>

          {activeTab === 'catalog' && (
            <span className="text-xs text-slate-400 tabular-nums">
              共 {total.toLocaleString()} 题
            </span>
          )}
        </div>
      </div>

      {/* TAB 1: Curated Problem Catalog */}
      {activeTab === 'catalog' && (
        <div className="max-w-[1400px] w-full mx-auto px-6 py-5 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索题号或标题"
                className="h-9 w-52 pl-8 pr-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-800 dark:text-slate-100 focus:outline-none focus:border-blue-500"
              />
            </div>

            <select
              aria-label="题源筛选"
              value={sourceSeries}
              onChange={(e) => setSourceSeries(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              {SOURCE_SERIES_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <select
              aria-label="质量等级"
              value={qualityTier}
              onChange={(e) => setQualityTier(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              <option value="">全部质量</option>
              <option value="S">S 级精品</option>
              <option value="A">A 级核心</option>
              <option value="B">B 级储备</option>
            </select>

            <select
              aria-label="认知层级"
              value={cognitiveLevel}
              onChange={(e) => setCognitiveLevel(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              <option value="">T1–T4 层级</option>
              <option value="T1">T1 模板</option>
              <option value="T2">T2 变式</option>
              <option value="T3">T3 融合</option>
              <option value="T4">T4 思维</option>
            </select>

            <select
              aria-label="题目角色"
              value={role}
              onChange={(e) => setRole(e.target.value as '' | 'example' | 'practice')}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              <option value="">全部角色</option>
              <option value="example">课堂例题</option>
              <option value="practice">课后练习</option>
            </select>

            <select
              aria-label="按68节点筛选"
              value={nodeId}
              onChange={(e) => setNodeId(e.target.value)}
              className="h-9 max-w-[230px] px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              <option value="">全部 68 节点</option>
              {curriculumPhases.map((ph) => (
                <optgroup key={ph.phase} label={`P${ph.phase} · ${ph.title}`}>
                  {(ph.nodes || []).map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.code} · {n.title}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>

            {(query || sourceSeries || qualityTier || cognitiveLevel || role || nodeId) && (
              <button
                type="button"
                onClick={() => {
                  setQuery('');
                  setSourceSeries('');
                  setQualityTier('');
                  setCognitiveLevel('');
                  setRole('');
                  setNodeId('');
                }}
                className="h-9 px-2.5 text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
              >
                重置
              </button>
            )}
          </div>

          {catalogError && (
            <div className="rounded-xl border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 text-xs text-red-700 dark:text-red-300">
              {catalogError}
            </div>
          )}

          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            {catalogLoading ? (
              <PageLoader compact />
            ) : items.length === 0 ? (
              <div className="py-16 text-center text-sm text-slate-400">暂无匹配题目</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800 text-[11px] font-semibold text-slate-400">
                      <th className="py-3 pl-5 pr-2.5 w-28">题号</th>
                      <th className="py-3 px-2.5">题目</th>
                      <th className="py-3 px-2.5 w-20">题型</th>
                      <th className="py-3 px-2.5 w-16">层级</th>
                      <th className="py-3 px-2.5 w-20">Rating</th>
                      <th className="py-3 px-2.5 w-16">质量</th>
                      <th className="py-3 px-2.5 w-28">题源</th>
                      <th className="py-3 pl-2.5 pr-5 w-44">主知识点</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
                    {items.map((p) => (
                      <tr
                        key={p.id}
                        className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
                      >
                        <td className="py-2.5 pl-5 pr-2.5 font-mono text-slate-500 dark:text-slate-400">
                          {p.pid}
                        </td>
                        <td className="py-2.5 px-2.5">
                          <div className="flex items-center gap-2 min-w-0">
                            <Link
                              to={`/teacher/problems/${p.id}`}
                              className="text-sm font-medium text-slate-900 dark:text-slate-100 hover:text-blue-600 dark:hover:text-blue-400 truncate"
                            >
                              {p.title}
                            </Link>
                            {p.usage_pools?.includes('exam_reserved') && (
                              <span className="px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 text-[10px] font-semibold shrink-0">
                                模考保留
                              </span>
                            )}
                            {p.usage_pools?.includes('example') && (
                              <span className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 text-[10px] font-semibold shrink-0">
                                例题
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-2.5 text-slate-500 dark:text-slate-400">
                          {KIND_LABELS[p.kind] || p.kind}
                        </td>
                        <td className="py-2.5 px-2.5">
                          {p.cognitive_level ? (
                            <span className="inline-flex px-1.5 py-0.5 rounded text-[11px] font-mono font-semibold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                              {p.cognitive_level}
                            </span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>
                        <td className="py-2.5 px-2.5 font-mono text-slate-600 dark:text-slate-300 tabular-nums">
                          {p.difficulty_rating ? (
                            p.difficulty_rating
                          ) : (
                            <DifficultyStars level={p.difficulty} />
                          )}
                        </td>
                        <td className="py-2.5 px-2.5">
                          {p.quality_tier ? (
                            <span
                              className={`inline-flex px-1.5 py-0.5 rounded text-[11px] font-bold ${
                                p.quality_tier === 'S'
                                  ? 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                                  : p.quality_tier === 'A'
                                  ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                                  : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                              }`}
                            >
                              {p.quality_tier}
                            </span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>
                        <td className="py-2.5 px-2.5 text-slate-500 dark:text-slate-400 truncate max-w-[120px]">
                          {p.source_series || '—'}
                        </td>
                        <td className="py-2.5 pl-2.5 pr-5 text-slate-500 dark:text-slate-400 truncate max-w-[180px]">
                          {p.node_title || '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {total > PAGE_SIZE && (
              <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500">
                <span className="tabular-nums">
                  第 {page} / {totalPages} 页
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 disabled:opacity-40 inline-flex items-center gap-1"
                  >
                    <ChevronLeft className="w-3.5 h-3.5" />
                    上一页
                  </button>
                  <button
                    type="button"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 disabled:opacity-40 inline-flex items-center gap-1"
                  >
                    下一页
                    <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Multi-Source Authoring Studio (Lazy Loaded) */}
      {activeTab === 'authoring' && (
        <Suspense fallback={<PageLoader />}>
          <AuthoringStudioPage />
        </Suspense>
      )}

      {/* TAB 3: 68-Node Curation Queue Overview */}
      {activeTab === 'queue' && (
        <div className="max-w-[1400px] w-full mx-auto px-6 py-5 space-y-4">
          {queueError && (
            <div className="rounded-xl border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 text-xs text-red-700 dark:text-red-300">
              {queueError}
            </div>
          )}

          {queue && (
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">总题量</div>
                <div className="mt-1 text-xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {queue.summary.total_problems.toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">S 级精品</div>
                <div className="mt-1 text-xl font-bold text-amber-600 dark:text-amber-400 tabular-nums">
                  {queue.summary.s_count}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">A 级核心</div>
                <div className="mt-1 text-xl font-bold text-blue-600 dark:text-blue-400 tabular-nums">
                  {queue.summary.a_count}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">B 级储备</div>
                <div className="mt-1 text-xl font-bold text-slate-600 dark:text-slate-300 tabular-nums">
                  {queue.summary.b_count}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">模考防泄题</div>
                <div className="mt-1 text-xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {queue.summary.exam_reserved_count}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">S 例题覆盖</div>
                <div className="mt-1 text-xl font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                  {queue.summary.nodes_with_s_example}/{queue.summary.total_nodes}
                </div>
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <button
              type="button"
              onClick={() => setQueuePhase(undefined)}
              className={`px-3 py-1.5 rounded-lg font-medium transition-colors ${
                queuePhase === undefined
                  ? 'bg-blue-600 text-white'
                  : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
              }`}
            >
              全部 6 阶
            </button>
            {[0, 1, 2, 3, 4, 5].map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setQueuePhase(p)}
                className={`px-3 py-1.5 rounded-lg font-medium transition-colors ${
                  queuePhase === p
                    ? 'bg-blue-600 text-white'
                    : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                }`}
              >
                Phase {p}
              </button>
            ))}
          </div>

          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            {queueLoading || !queue ? (
              <PageLoader compact />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-400">
                      <th className="py-3 pl-5 pr-3">知识点</th>
                      <th className="py-3 px-3 w-28">阶段</th>
                      <th className="py-3 px-3 text-center w-16">S 级</th>
                      <th className="py-3 px-3 text-center w-16">A 级</th>
                      <th className="py-3 px-3 text-center w-16">B 级</th>
                      <th className="py-3 px-3 text-center w-24">例题 / 练习</th>
                      <th className="py-3 px-3 text-center w-20">配题状态</th>
                      <th className="py-3 pl-3 pr-5 text-right w-24">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {queue.nodes.map((n) => (
                      <tr
                        key={n.node_id}
                        className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                      >
                        <td className="py-2.5 pl-5 pr-3 font-medium text-slate-900 dark:text-slate-100">
                          <span className="font-mono text-[11px] text-slate-400 mr-2">
                            {n.code}
                          </span>
                          {n.title}
                        </td>
                        <td className="py-2.5 px-3 text-slate-500 font-mono">
                          P{n.phase}
                          {n.gesp_level ? ` · G${n.gesp_level}` : ''}
                        </td>
                        <td className="py-2.5 px-3 text-center font-bold tabular-nums text-amber-600 dark:text-amber-400">
                          {n.s_count}
                        </td>
                        <td className="py-2.5 px-3 text-center font-semibold tabular-nums text-blue-600 dark:text-blue-400">
                          {n.a_count}
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-slate-500">
                          {n.b_count}
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-slate-600 dark:text-slate-300">
                          {n.example_count} / {n.practice_count}
                        </td>
                        <td className="py-2.5 px-3 text-center">
                          <span
                            className={`px-2 py-0.5 rounded text-[11px] font-semibold ${
                              n.needs_curation
                                ? 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300'
                                : 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300'
                            }`}
                          >
                            {n.needs_curation ? '待充实' : '达标'}
                          </span>
                        </td>
                        <td className="py-2.5 pl-3 pr-5 text-right">
                          <button
                            type="button"
                            onClick={() => openCurateNode(n.node_id, n.title)}
                            className="text-blue-600 dark:text-blue-400 font-semibold hover:underline"
                          >
                            打磨题池
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Quick Curate Modal */}
      {curateNode && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 flex items-center justify-center p-4">
          <div className="w-full max-w-3xl max-h-[82vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated flex flex-col overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Cpu className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                <span>{curateNode.title} · 题池分级打磨</span>
              </div>
              <button
                type="button"
                onClick={() => setCurateNode(null)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {curateError && (
              <div className="px-5 py-2 bg-red-50 dark:bg-red-950/40 border-b border-red-200 dark:border-red-900 text-xs text-red-700 dark:text-red-300">
                {curateError}
              </div>
            )}

            <div className="flex-1 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 text-xs">
              {nodeProblemsLoading ? (
                <PageLoader compact />
              ) : nodeProblems.length === 0 ? (
                <div className="py-12 text-center text-slate-400">暂无关联题目</div>
              ) : (
                nodeProblems.map((p) => {
                  const isReserved = Boolean(p.usage_pools?.includes('exam_reserved'));
                  return (
                    <div
                      key={p.id}
                      className="px-5 py-3 flex flex-wrap items-center justify-between gap-3"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-slate-400 shrink-0">{p.pid}</span>
                          <Link
                            to={`/teacher/problems/${p.id}`}
                            className="font-semibold text-slate-800 dark:text-slate-100 hover:text-blue-600 dark:hover:text-blue-400 truncate"
                          >
                            {p.title}
                          </Link>
                          {p.copyright_status === 'review_required' && (
                            <span className="px-1.5 py-0.5 rounded bg-red-50 dark:bg-red-950/60 text-red-600 dark:text-red-300 text-[10px] font-semibold shrink-0">
                              待版权复核
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0">
                        {(['S', 'A', 'B'] as const).map((tier) => (
                          <button
                            key={tier}
                            type="button"
                            disabled={curateSavingId === p.id}
                            onClick={() => quickCurate(p.id, { quality_tier: tier })}
                            className={`w-7 h-7 rounded-md font-bold border transition-colors ${
                              p.quality_tier === tier
                                ? 'bg-blue-600 border-blue-600 text-white'
                                : 'border-slate-200 dark:border-slate-700 text-slate-500 hover:border-blue-500'
                            }`}
                          >
                            {tier}
                          </button>
                        ))}
                        <button
                          type="button"
                          disabled={curateSavingId === p.id}
                          onClick={() => {
                            const curr = p.usage_pools || [];
                            const next = isReserved
                              ? curr.filter((x) => x !== 'exam_reserved')
                              : [...curr, 'exam_reserved'];
                            quickCurate(p.id, { usage_pools: next });
                          }}
                          className={`h-7 px-2.5 rounded-md border font-medium transition-colors ${
                            isReserved
                              ? 'border-amber-500 bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300'
                              : 'border-slate-200 dark:border-slate-700 text-slate-500 hover:border-amber-500'
                          }`}
                        >
                          {isReserved ? '模考保留' : '设保留'}
                        </button>
                        <button
                          type="button"
                          disabled={curateSavingId === p.id}
                          onClick={() =>
                            quickCurate(p.id, {
                              copyright_status:
                                p.copyright_status === 'review_required'
                                  ? 'clean'
                                  : 'review_required',
                            })
                          }
                          className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-blue-500"
                        >
                          {p.copyright_status === 'review_required' ? '标清白' : '标复核'}
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default TeacherProblemsPage;
