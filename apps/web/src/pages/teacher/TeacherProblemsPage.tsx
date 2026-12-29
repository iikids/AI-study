import React, { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Code2,
  Copy,
  Cpu,
  ExternalLink,
  Eye,
  Layers,
  Lock,
  Play,
  Search,
  Unlock,
  Wand2,
  X,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  CurationQueueResponse,
  Curriculum68Phase,
  ProblemAuditStatus,
  ProblemKind,
  ProblemListItem,
  QualityTier,
  TeacherProblemDetail,
  TeacherProblemListItem,
  TeacherProblemsResponse,
} from '@/types/api';
import { highlightCppLine } from '@/lib/cppHighlight';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars, VerdictBadge } from '@/components/ui/StatusBadge';

const AuthoringStudioPage = lazy(() => import('@/pages/AuthoringStudioPage'));
const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

type ProblemsTab = 'catalog' | 'authoring' | 'queue';

const PAGE_SIZE = 25;

const DEFAULT_SOURCE_OPTIONS: Array<{ key: string; label: string }> = [
  { key: 'ccf_gesp', label: 'CCF / GESP 真题' },
  { key: 'codeforces', label: 'Codeforces 精选' },
  { key: 'atcoder', label: 'AtCoder' },
  { key: 'usaco_intl', label: 'USACO / 国际赛' },
  { key: 'loj_cses', label: 'LOJ / CSES 经典' },
  { key: 'oi_mock', label: '国内模拟 / 原创' },
  { key: 'legacy_bank', label: '存量题库精选' },
];

const SOURCE_BADGE_CLS: Record<string, string> = {
  ccf_gesp:
    'bg-blue-50 text-blue-700 border-blue-200/80 dark:bg-blue-950/60 dark:text-sky-300 dark:border-blue-800',
  codeforces:
    'bg-indigo-50 text-indigo-700 border-indigo-200/80 dark:bg-indigo-950/60 dark:text-indigo-300 dark:border-indigo-800',
  atcoder:
    'bg-cyan-50 text-cyan-700 border-cyan-200/80 dark:bg-cyan-950/60 dark:text-cyan-300 dark:border-cyan-800',
  usaco_intl:
    'bg-violet-50 text-violet-700 border-violet-200/80 dark:bg-violet-950/60 dark:text-violet-300 dark:border-violet-800',
  loj_cses:
    'bg-emerald-50 text-emerald-700 border-emerald-200/80 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800',
  oi_mock:
    'bg-amber-50 text-amber-700 border-amber-200/80 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800',
  legacy_bank:
    'bg-slate-100 text-slate-600 border-slate-200/80 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
};

function isSafeHttpsUrl(url?: string | null): url is string {
  return Boolean(url && /^https:\/\/[^\s]+$/i.test(url.trim()));
}

const SourceBadge: React.FC<{ sourceKey?: string; label?: string | null }> = ({
  sourceKey,
  label,
}) => {
  const display =
    label ||
    DEFAULT_SOURCE_OPTIONS.find((o) => o.key === sourceKey)?.label ||
    '存量题库精选';
  const cls = (sourceKey && SOURCE_BADGE_CLS[sourceKey]) || SOURCE_BADGE_CLS.legacy_bank;
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded border text-[11px] font-medium whitespace-nowrap ${cls}`}
    >
      {display}
    </span>
  );
};

const KIND_LABELS: Record<ProblemKind, string> = {
  oi_objective: 'OI 客观',
  oi_code: 'OI 编程',
  llm_objective: 'AI 理论',
  llm_prompt: 'Prompt',
};

const AUDIT_BADGE_META: Record<
  ProblemAuditStatus,
  { label: string; cls: string; icon: React.ReactNode }
> = {
  verified: {
    label: '真机已验真',
    cls: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800',
    icon: <CheckCircle2 className="w-3 h-3 shrink-0" />,
  },
  unreviewed: {
    label: '待审校',
    cls: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800',
    icon: <AlertTriangle className="w-3 h-3 shrink-0" />,
  },
  needs_fix: {
    label: '需修复',
    cls: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800',
    icon: <XCircle className="w-3 h-3 shrink-0" />,
  },
};

function parseTab(raw: string | null): ProblemsTab {
  if (raw === 'authoring' || raw === 'queue' || raw === 'catalog') return raw;
  return 'catalog';
}

const AuditStatusBadge: React.FC<{ status?: ProblemAuditStatus }> = ({ status = 'unreviewed' }) => {
  const meta = AUDIT_BADGE_META[status] || AUDIT_BADGE_META.unreviewed;
  return (
    <span
      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[11px] font-semibold whitespace-nowrap ${meta.cls}`}
    >
      {meta.icon}
      {meta.label}
    </span>
  );
};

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

  // Tab 1: V7 Teacher Problem Catalog state
  const [query, setQuery] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [qualityTier, setQualityTier] = useState('');
  const [cognitiveLevel, setCognitiveLevel] = useState('');
  const [auditStatus, setAuditStatus] = useState<'' | ProblemAuditStatus>('');
  const [minSolutions, setMinSolutions] = useState<string>('');
  const [examReservedOnly, setExamReservedOnly] = useState(false);
  const [nodeId, setNodeId] = useState('');
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<TeacherProblemListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [catalogSummary, setCatalogSummary] = useState<TeacherProblemsResponse['summary'] | null>(
    null
  );
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  // V7 Teacher Problem Detail & Multi-Solution Drawer
  const [detailOpenId, setDetailOpenId] = useState<string | null>(null);
  const [detail, setDetail] = useState<TeacherProblemDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailSolIdx, setDetailSolIdx] = useState(0);
  const [detailAuditNotes, setDetailAuditNotes] = useState('');
  const [poolSaving, setPoolSaving] = useState(false);
  const [copiedCode, setCopiedCode] = useState(false);
  const [stdRunning, setStdRunning] = useState(false);
  const [stdRunResult, setStdRunResult] = useState<CodeRunResponse | null>(null);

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
  }, [
    query,
    sourceFilter,
    qualityTier,
    cognitiveLevel,
    auditStatus,
    minSolutions,
    examReservedOnly,
    nodeId,
  ]);

  const loadCatalog = useCallback(async () => {
    setCatalogLoading(true);
    setCatalogError(null);
    try {
      const res = await api.getTeacherProblems({
        q: query.trim() || undefined,
        source: sourceFilter || undefined,
        quality_tier: qualityTier || undefined,
        cognitive_level: cognitiveLevel || undefined,
        audit_status: auditStatus || undefined,
        min_solutions: minSolutions ? Number(minSolutions) : undefined,
        exam_reserved_only: examReservedOnly || undefined,
        node_id: nodeId || undefined,
        page,
        page_size: PAGE_SIZE,
      });
      setItems(res.items || []);
      setTotal(res.total || 0);
      setCatalogSummary(res.summary || null);
    } catch (err) {
      setItems([]);
      setTotal(0);
      setCatalogError(err instanceof ApiError ? err.message : '加载题库列表失败');
    } finally {
      setCatalogLoading(false);
    }
  }, [
    query,
    sourceFilter,
    qualityTier,
    cognitiveLevel,
    auditStatus,
    minSolutions,
    examReservedOnly,
    nodeId,
    page,
  ]);

  useEffect(() => {
    if (activeTab !== 'catalog') return;
    const timer = window.setTimeout(() => {
      void loadCatalog();
    }, 140);
    return () => window.clearTimeout(timer);
  }, [activeTab, loadCatalog]);

  const openProblemDetail = async (problemId: string) => {
    setDetailOpenId(problemId);
    setDetailLoading(true);
    setDetailError(null);
    setDetail(null);
    setDetailSolIdx(0);
    setStdRunResult(null);
    try {
      const res = await api.getTeacherProblemDetail(problemId);
      setDetail(res);
      setDetailAuditNotes(res.audit_notes || '');
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : '加载题目详情失败');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleUpdatePoolOrAudit = async (
    problemId: string,
    patch: {
      is_exam_reserved?: boolean;
      audit_status?: ProblemAuditStatus;
      audit_notes?: string;
    }
  ) => {
    setPoolSaving(true);
    setDetailError(null);
    try {
      const updated = await api.updateTeacherProblemPool(problemId, patch);
      setDetail((prev) =>
        prev && prev.id === problemId
          ? {
              ...prev,
              is_exam_reserved: updated.is_exam_reserved ?? prev.is_exam_reserved,
              usage_pools: updated.usage_pools ?? prev.usage_pools,
              audit_status: updated.audit_status ?? prev.audit_status,
              audit_notes: updated.audit_notes ?? prev.audit_notes,
              audited_at: updated.audited_at ?? prev.audited_at,
              audited_by: updated.audited_by ?? prev.audited_by,
            }
          : prev
      );
      setItems((prev) =>
        prev.map((item) =>
          item.id === problemId
            ? {
                ...item,
                is_exam_reserved: updated.is_exam_reserved ?? item.is_exam_reserved,
                usage_pools: updated.usage_pools ?? item.usage_pools,
                audit_status: updated.audit_status ?? item.audit_status,
                audit_notes: updated.audit_notes ?? item.audit_notes,
                audited_at: updated.audited_at ?? item.audited_at,
              }
            : item
        )
      );
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : '保存题目状态失败');
    } finally {
      setPoolSaving(false);
    }
  };

  const handleRunStdPreview = async (stdCode: string, sampleInput: string) => {
    if (!stdCode.trim() || stdRunning) return;
    setStdRunning(true);
    setStdRunResult(null);
    try {
      const res = await api.runSandboxCode({
        language: 'cpp17',
        code: stdCode,
        stdin: sampleInput,
      });
      setStdRunResult(res);
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : '试跑标程失败');
    } finally {
      setStdRunning(false);
    }
  };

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
      void loadQueue();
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
  const activeDetailSol = detail?.solutions?.[detailSolIdx] || detail?.solutions?.[0];

  return (
    <div className="w-full flex flex-col">
      {/* Unified 3-Tab Header */}
      <div className="px-6 pt-5 pb-3 border-b border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900">
        <div className="max-w-[1440px] mx-auto flex flex-wrap items-center justify-between gap-3">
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

      {/* TAB 1: V7 Curated Problem Catalog with Audit Status, Multi-Solution & Exam Pool */}
      {activeTab === 'catalog' && (
        <div className="max-w-[1440px] w-full mx-auto px-6 py-5 space-y-4">
          {catalogSummary && (
            <div
              data-testid="teacher-problems-summary"
              className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs"
            >
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-3.5 py-2.5 shadow-card">
                <div className="text-slate-400">全库题量</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                  {catalogSummary.total.toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-3.5 py-2.5 shadow-card">
                <div className="text-slate-400">真机已验真</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums text-emerald-600 dark:text-emerald-400">
                  {catalogSummary.verified.toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-3.5 py-2.5 shadow-card">
                <div className="text-slate-400">待审校</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums text-amber-600 dark:text-amber-400">
                  {catalogSummary.unreviewed.toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-3.5 py-2.5 shadow-card">
                <div className="text-slate-400">需修复</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums text-rose-600 dark:text-rose-400">
                  {catalogSummary.needs_fix.toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-3.5 py-2.5 shadow-card">
                <div className="text-slate-400">考试隔离池</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums text-blue-600 dark:text-sky-400">
                  {catalogSummary.exam_reserved.toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 px-3.5 py-2.5 shadow-card">
                <div className="text-slate-400">多解法覆盖</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums text-indigo-600 dark:text-indigo-400">
                  {catalogSummary.multi_solution.toLocaleString()}
                </div>
              </div>
            </div>
          )}

          {/* Compact Source Breakdown Strip (Clickable 1-Click Source Filter) */}
          {catalogSummary?.source_breakdown && catalogSummary.source_breakdown.length > 0 && (
            <div
              data-testid="teacher-source-breakdown"
              className="flex flex-wrap items-center gap-1.5 text-xs"
            >
              <span className="text-[11px] font-medium text-slate-400 mr-1">题目来源</span>
              <button
                type="button"
                onClick={() => setSourceFilter('')}
                className={`h-7 px-2.5 rounded-full border text-[11px] font-medium transition-colors ${
                  !sourceFilter
                    ? 'border-blue-600 bg-blue-600 text-white'
                    : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 hover:border-blue-400'
                }`}
              >
                全部 {catalogSummary.total.toLocaleString()}
              </button>
              {catalogSummary.source_breakdown.map((sb) => {
                const active = sourceFilter === sb.key;
                return (
                  <button
                    key={sb.key}
                    type="button"
                    onClick={() => setSourceFilter(active ? '' : sb.key)}
                    className={`h-7 px-2.5 rounded-full border text-[11px] font-medium inline-flex items-center gap-1.5 tabular-nums transition-colors ${
                      active
                        ? 'border-blue-600 bg-blue-600 text-white'
                        : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 hover:border-blue-400'
                    }`}
                  >
                    <span>{sb.label}</span>
                    <span className={active ? 'text-blue-100' : 'text-slate-400'}>
                      {sb.count.toLocaleString()}
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {/* Filter Bar */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索题号或标题"
                className="h-9 w-48 pl-8 pr-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-800 dark:text-slate-100 focus:outline-none focus:border-blue-500"
              />
            </div>

            <select
              aria-label="审核状态筛选"
              data-testid="teacher-audit-filter"
              value={auditStatus}
              onChange={(e) => setAuditStatus(e.target.value as '' | ProblemAuditStatus)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              <option value="">全部审核状态</option>
              <option value="verified">✅ 真机已验真</option>
              <option value="unreviewed">⚠️ 待审校</option>
              <option value="needs_fix">❌ 需修复</option>
            </select>

            <select
              aria-label="解法数量筛选"
              value={minSolutions}
              onChange={(e) => setMinSolutions(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              <option value="">全部解法数</option>
              <option value="1">≥1 种解法</option>
              <option value="2">≥2 种多解法</option>
            </select>

            <select
              aria-label="题目来源筛选"
              data-testid="teacher-source-filter"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
            >
              <option value="">全部来源</option>
              {(catalogSummary?.source_breakdown && catalogSummary.source_breakdown.length > 0
                ? catalogSummary.source_breakdown
                : DEFAULT_SOURCE_OPTIONS.map((o) => ({ ...o, count: null as number | null }))
              ).map((opt) => (
                <option key={opt.key} value={opt.key}>
                  {opt.count != null
                    ? `${opt.label} (${opt.count.toLocaleString()})`
                    : opt.label}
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
              <option value="">T1–T4</option>
              <option value="T1">T1 模板</option>
              <option value="T2">T2 变式</option>
              <option value="T3">T3 融合</option>
              <option value="T4">T4 思维</option>
            </select>

            <select
              aria-label="按68节点筛选"
              value={nodeId}
              onChange={(e) => setNodeId(e.target.value)}
              className="h-9 max-w-[200px] px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200"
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

            <button
              type="button"
              data-testid="teacher-exam-pool-filter"
              onClick={() => setExamReservedOnly((v) => !v)}
              className={`h-9 px-3 rounded-lg border text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
                examReservedOnly
                  ? 'border-amber-500 bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                  : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 hover:border-amber-400'
              }`}
            >
              <Lock className="w-3.5 h-3.5" />
              仅看考试隔离池
            </button>

            {(query ||
              sourceFilter ||
              qualityTier ||
              cognitiveLevel ||
              auditStatus ||
              minSolutions ||
              examReservedOnly ||
              nodeId) && (
              <button
                type="button"
                onClick={() => {
                  setQuery('');
                  setSourceFilter('');
                  setQualityTier('');
                  setCognitiveLevel('');
                  setAuditStatus('');
                  setMinSolutions('');
                  setExamReservedOnly(false);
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
                      <th className="py-3 pl-5 pr-2.5 w-24">题号</th>
                      <th className="py-3 px-2.5">题目与题池</th>
                      <th className="py-3 px-2.5 w-44">题目来源</th>
                      <th className="py-3 px-2.5 w-28">审核状态</th>
                      <th className="py-3 px-2.5 w-24">解法</th>
                      <th className="py-3 px-2.5 w-20">Rating</th>
                      <th className="py-3 px-2.5 w-16">质量</th>
                      <th className="py-3 px-2.5 w-36">主知识点</th>
                      <th className="py-3 pl-2.5 pr-5 w-28 text-right">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
                    {items.map((p) => {
                      const isReserved = Boolean(
                        p.is_exam_reserved || p.usage_pools?.includes('exam_reserved')
                      );
                      const solCount = p.solution_count ?? 0;
                      return (
                        <tr
                          key={p.id}
                          data-testid={`teacher-problem-row-${p.id}`}
                          className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
                        >
                          <td className="py-2.5 pl-5 pr-2.5 font-mono text-slate-500 dark:text-slate-400">
                            {p.pid}
                          </td>
                          <td className="py-2.5 px-2.5">
                            <div className="flex items-center gap-2 min-w-0 flex-wrap">
                              <button
                                type="button"
                                onClick={() => void openProblemDetail(p.id)}
                                className="text-sm font-medium text-slate-900 dark:text-slate-100 hover:text-blue-600 dark:hover:text-sky-400 truncate text-left"
                              >
                                {p.title}
                              </button>
                              <span className="text-[10px] text-slate-400">
                                {KIND_LABELS[p.kind] || p.kind}
                              </span>
                              {isReserved && (
                                <span
                                  data-testid={`exam-pool-badge-${p.id}`}
                                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 border border-amber-200/80 dark:border-amber-800 text-amber-700 dark:text-amber-300 text-[10px] font-semibold shrink-0"
                                >
                                  <Lock className="w-2.5 h-2.5" />
                                  考试隔离池
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="py-2.5 px-2.5">
                            <div className="space-y-0.5 min-w-0">
                              <div className="flex items-center gap-1.5">
                                <SourceBadge sourceKey={p.source_key} label={p.source_label} />
                                {isSafeHttpsUrl(p.source_url) && (
                                  <a
                                    href={p.source_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    onClick={(e) => e.stopPropagation()}
                                    title="查看原题链接"
                                    aria-label={`打开 ${p.title} 原题链接`}
                                    className="text-slate-400 hover:text-blue-600 dark:hover:text-sky-400 transition-colors shrink-0"
                                  >
                                    <ExternalLink className="w-3.5 h-3.5" />
                                  </a>
                                )}
                              </div>
                              {p.source_uid && (
                                <div className="font-mono text-[11px] text-slate-400 truncate max-w-[168px]">
                                  {p.source_uid}
                                </div>
                              )}
                            </div>
                          </td>
                          <td className="py-2.5 px-2.5">
                            <AuditStatusBadge status={p.audit_status} />
                          </td>
                          <td className="py-2.5 px-2.5">
                            <span
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold tabular-nums ${
                                solCount >= 2
                                  ? 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                                  : solCount === 1
                                  ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-sky-300'
                                  : 'bg-slate-100 text-slate-400 dark:bg-slate-800'
                              }`}
                            >
                              {solCount} 种解法
                            </span>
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
                          <td className="py-2.5 px-2.5 text-slate-500 dark:text-slate-400 truncate max-w-[150px]">
                            {p.node_title || '—'}
                          </td>
                          <td className="py-2.5 pl-2.5 pr-5 text-right whitespace-nowrap">
                            <button
                              type="button"
                              data-testid={`teacher-problem-detail-btn-${p.id}`}
                              onClick={() => void openProblemDetail(p.id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-blue-600 dark:text-sky-400 font-semibold transition-colors"
                            >
                              <Eye className="w-3 h-3" />
                              多解详情
                            </button>
                          </td>
                        </tr>
                      );
                    })}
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
        <div className="max-w-[1440px] w-full mx-auto px-6 py-5 space-y-4">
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

      {/* V7 Teacher Problem Detail, Audit Status & Multi-Solution Drawer */}
      {detailOpenId && (
        <div
          data-testid="teacher-problem-detail-drawer"
          className="fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px] flex justify-end"
          onClick={() => setDetailOpenId(null)}
        >
          <div
            className="w-full max-w-4xl h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Header */}
            <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono text-xs text-slate-400">{detail?.pid || '...'}</span>
                  <h2 className="text-base font-bold text-slate-900 dark:text-white truncate">
                    {detail?.title || '加载题目详情...'}
                  </h2>
                  {detail && <AuditStatusBadge status={detail.audit_status} />}
                  {detail && (
                    <SourceBadge sourceKey={detail.source_key} label={detail.source_label} />
                  )}
                </div>
                {detail?.audited_at && (
                  <div className="text-[11px] text-slate-400 mt-0.5 tabular-nums">
                    最近审校：{new Date(detail.audited_at).toLocaleString('zh-CN')}
                    {detail.audited_by ? ` · ${detail.audited_by}` : ''}
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2 shrink-0">
                {detail && (
                  <>
                    <button
                      type="button"
                      data-testid="teacher-toggle-pool-btn"
                      disabled={poolSaving}
                      onClick={() =>
                        void handleUpdatePoolOrAudit(detail.id, {
                          is_exam_reserved: !(
                            detail.is_exam_reserved ||
                            detail.usage_pools?.includes('exam_reserved')
                          ),
                        })
                      }
                      className={`h-8 px-3 rounded-lg border text-xs font-semibold inline-flex items-center gap-1.5 transition-colors ${
                        detail.is_exam_reserved || detail.usage_pools?.includes('exam_reserved')
                          ? 'border-amber-500 bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                          : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:border-amber-500'
                      }`}
                    >
                      {detail.is_exam_reserved || detail.usage_pools?.includes('exam_reserved') ? (
                        <>
                          <Lock className="w-3.5 h-3.5" />
                          考试隔离池（点此公开）
                        </>
                      ) : (
                        <>
                          <Unlock className="w-3.5 h-3.5" />
                          公开练习池（点此隔离）
                        </>
                      )}
                    </button>
                    <Link
                      to={`/teacher/problems/${detail.id}`}
                      className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center"
                    >
                      进入工作台
                    </Link>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => setDetailOpenId(null)}
                  className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                  aria-label="关闭详情"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto p-6 space-y-5">
              {detailLoading ? (
                <PageLoader compact />
              ) : detailError ? (
                <div className="rounded-xl bg-red-50 dark:bg-red-950/40 px-4 py-3 text-xs text-red-600">
                  {detailError}
                </div>
              ) : detail ? (
                <>
                  {/* Problem Source Metadata Strip */}
                  <div
                    data-testid="teacher-detail-source-meta"
                    className="rounded-xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-slate-400">题目来源</span>
                        <SourceBadge sourceKey={detail.source_key} label={detail.source_label} />
                      </div>
                      {detail.source_uid && (
                        <div className="flex items-center gap-1.5">
                          <span className="text-slate-400">原题编号</span>
                          <span className="font-mono font-medium text-slate-700 dark:text-slate-200">
                            {detail.source_uid}
                          </span>
                        </div>
                      )}
                      {detail.source_series &&
                        detail.source_series !== detail.source_label &&
                        detail.source_series !== detail.source_key &&
                        !/^[a-z0-9]+(?:_[a-z0-9]+)+$/.test(detail.source_series) && (
                          <div className="flex items-center gap-1.5">
                            <span className="text-slate-400">系列</span>
                            <span className="font-mono text-slate-600 dark:text-slate-300">
                              {detail.source_series}
                            </span>
                          </div>
                        )}
                    </div>
                    {isSafeHttpsUrl(detail.source_url) && (
                      <a
                        href={detail.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-blue-600 dark:text-sky-400 font-semibold inline-flex items-center gap-1 shrink-0 transition-colors"
                      >
                        原题链接
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </div>

                  {/* Quick Audit Control Strip */}
                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/50 p-4 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-800 dark:text-slate-100">
                        教研审校记录
                      </span>
                      <div className="flex items-center gap-1.5">
                        {(['verified', 'unreviewed', 'needs_fix'] as ProblemAuditStatus[]).map(
                          (st) => (
                            <button
                              key={st}
                              type="button"
                              disabled={poolSaving}
                              onClick={() =>
                                void handleUpdatePoolOrAudit(detail.id, {
                                  audit_status: st,
                                  audit_notes: detailAuditNotes,
                                })
                              }
                              className={`h-7 px-2.5 rounded-md border text-[11px] font-semibold transition-colors ${
                                (detail.audit_status || 'unreviewed') === st
                                  ? 'border-blue-600 bg-blue-600 text-white'
                                  : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 hover:border-blue-400'
                              }`}
                            >
                              {AUDIT_BADGE_META[st].label}
                            </button>
                          )
                        )}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={detailAuditNotes}
                        onChange={(e) => setDetailAuditNotes(e.target.value)}
                        placeholder="填写审校备注（例如：数据已真机验真、待补 Subtask）..."
                        className="flex-1 h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs"
                      />
                      <button
                        type="button"
                        disabled={poolSaving}
                        onClick={() =>
                          void handleUpdatePoolOrAudit(detail.id, {
                            audit_notes: detailAuditNotes,
                          })
                        }
                        className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200"
                      >
                        保存备注
                      </button>
                    </div>
                  </div>

                  {/* Multi-Solution Preview Panel */}
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-bold text-slate-900 dark:text-white inline-flex items-center gap-1.5">
                        <Code2 className="w-4 h-4 text-blue-600" />
                        多解法精讲与验真标程（{detail.solutions?.length || 0} 种）
                      </h3>
                      {detail.solutions && detail.solutions.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          {detail.solutions.map((sol, idx) => (
                            <button
                              key={sol.id || idx}
                              type="button"
                              onClick={() => {
                                setDetailSolIdx(idx);
                                setStdRunResult(null);
                              }}
                              className={`px-3 py-1 rounded-lg text-xs font-semibold inline-flex items-center gap-1 transition-colors ${
                                idx === detailSolIdx
                                  ? 'bg-blue-600 text-white shadow-sm'
                                  : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200'
                              }`}
                            >
                              {sol.is_verified && (
                                <CheckCircle2
                                  className={`w-3 h-3 ${
                                    idx === detailSolIdx ? 'text-emerald-200' : 'text-emerald-500'
                                  }`}
                                />
                              )}
                              {sol.approach_name || `解法 ${idx + 1}`}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    {activeDetailSol ? (
                      <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-4 space-y-3.5">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <div className="flex flex-wrap items-center gap-2 font-mono text-slate-500">
                            {activeDetailSol.time_complexity && (
                              <span>时间 {activeDetailSol.time_complexity}</span>
                            )}
                            {activeDetailSol.space_complexity && (
                              <span>空间 {activeDetailSol.space_complexity}</span>
                            )}
                            {activeDetailSol.target_stage && (
                              <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800">
                                {activeDetailSol.target_stage}
                              </span>
                            )}
                          </div>
                          {activeDetailSol.required_node_titles &&
                            activeDetailSol.required_node_titles.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1">
                                <span className="text-[11px] text-slate-400">前置：</span>
                                {activeDetailSol.required_node_titles.map((nt, i) => (
                                  <span
                                    key={i}
                                    className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-sky-300 text-[11px]"
                                  >
                                    {nt}
                                  </span>
                                ))}
                              </div>
                            )}
                        </div>

                        {/* 6-Step Editorial Summary */}
                        {activeDetailSol.six_part_analysis && (
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                            {[
                              {
                                label: '1. 题意拆解',
                                val: activeDetailSol.six_part_analysis.problem_breakdown,
                              },
                              {
                                label: '2. 直观想法',
                                val:
                                  activeDetailSol.six_part_analysis.brute_force_bottleneck ||
                                  activeDetailSol.six_part_analysis.naive_bottleneck,
                              },
                              {
                                label: '3. 解题思路',
                                val:
                                  activeDetailSol.six_part_analysis.core_insight_walkthrough ||
                                  activeDetailSol.six_part_analysis.core_derivation,
                              },
                              {
                                label: '4. 避坑提醒',
                                val: Array.isArray(activeDetailSol.six_part_analysis.pitfalls)
                                  ? activeDetailSol.six_part_analysis.pitfalls
                                      .map((p) => `- ${p}`)
                                      .join('\n')
                                  : '',
                              },
                              {
                                label: '6. 做题口诀',
                                val: activeDetailSol.six_part_analysis.pattern_mantra,
                              },
                            ]
                              .filter((s) => Boolean(s.val))
                              .map((s) => {
                                const hasWideTable = /(?:^|\n)\s*\|.+\|/.test(s.val || '');
                                return (
                                  <div
                                    key={s.label}
                                    className={`min-w-0 overflow-x-auto rounded-lg bg-slate-50/80 dark:bg-slate-950/60 border border-slate-100 dark:border-slate-800 p-3 space-y-1 ${
                                      hasWideTable ? 'md:col-span-2' : ''
                                    }`}
                                  >
                                    <div className="font-semibold text-slate-800 dark:text-slate-100">
                                      {s.label}
                                    </div>
                                    <Suspense fallback={<div>{s.val}</div>}>
                                      <MarkdownRenderer
                                        content={s.val || ''}
                                        className="text-xs leading-relaxed"
                                        enableSelectionAsk={false}
                                      />
                                    </Suspense>
                                  </div>
                                );
                              })}
                          </div>
                        )}

                        {/* Highlighted C++17 Standard Code + One-Click Run */}
                        {activeDetailSol.std_code && (
                          <div className="rounded-xl bg-[#0F172A] border border-slate-800 overflow-hidden">
                            <div className="px-3.5 py-2 border-b border-slate-800 bg-slate-900/90 flex items-center justify-between gap-2">
                              <span className="text-[11px] font-mono font-semibold text-sky-300">
                                5. 参考代码 (C++17)
                              </span>
                              <div className="flex items-center gap-2">
                                <button
                                  type="button"
                                  onClick={() => {
                                    navigator.clipboard
                                      ?.writeText(activeDetailSol.std_code || '')
                                      .then(() => {
                                        setCopiedCode(true);
                                        setTimeout(() => setCopiedCode(false), 1400);
                                      });
                                  }}
                                  className="h-6 px-2 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] inline-flex items-center gap-1"
                                >
                                  {copiedCode ? (
                                    <Check className="w-3 h-3 text-emerald-400" />
                                  ) : (
                                    <Copy className="w-3 h-3" />
                                  )}
                                  {copiedCode ? '已复制' : '复制'}
                                </button>
                                <button
                                  type="button"
                                  disabled={stdRunning}
                                  onClick={() =>
                                    void handleRunStdPreview(
                                      activeDetailSol.std_code || '',
                                      detail.samples?.[0]?.input || ''
                                    )
                                  }
                                  className="h-6 px-2.5 rounded bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-[11px] font-semibold inline-flex items-center gap-1"
                                >
                                  <Play className="w-3 h-3" />
                                  {stdRunning ? '运行中...' : '试跑样例 1'}
                                </button>
                              </div>
                            </div>
                            <div className="overflow-x-auto py-3 px-2 font-mono text-xs leading-6 max-h-80">
                              {activeDetailSol.std_code
                                .replace(/\r\n/g, '\n')
                                .split('\n')
                                .map((line, lIdx) => (
                                  <div key={lIdx} className="flex items-start gap-3 px-2">
                                    <span className="w-7 text-right text-slate-500 select-none shrink-0 tabular-nums">
                                      {lIdx + 1}
                                    </span>
                                    <span className="whitespace-pre text-slate-100">
                                      {highlightCppLine(line)}
                                    </span>
                                  </div>
                                ))}
                            </div>
                          </div>
                        )}

                        {stdRunResult && (
                          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3 text-xs font-mono space-y-1.5">
                            <div className="flex items-center gap-2 font-sans">
                              <VerdictBadge verdict={stdRunResult.status} />
                              <span className="text-slate-400 tabular-nums">
                                {stdRunResult.time_ms}ms
                              </span>
                            </div>
                            <pre className="whitespace-pre-wrap">
                              {stdRunResult.compile_output ||
                                stdRunResult.stderr ||
                                stdRunResult.stdout ||
                                '(无输出)'}
                            </pre>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="rounded-xl border border-dashed border-slate-200 dark:border-slate-800 p-6 text-center text-xs text-slate-400">
                        本题暂未收录解法，可前往「多源出题工坊」一键生成与验真
                      </div>
                    )}
                  </div>

                  {/* Problem Statement Preview */}
                  <div className="space-y-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                    <h3 className="text-xs font-bold text-slate-500">题面预览</h3>
                    <div className="rounded-xl border border-slate-200/80 dark:border-slate-800 p-4">
                      <Suspense fallback={<PageLoader compact />}>
                        <MarkdownRenderer
                          content={detail.content_md}
                          className="text-sm"
                          enableSelectionAsk={false}
                        />
                      </Suspense>
                    </div>
                  </div>
                </>
              ) : null}
            </div>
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
