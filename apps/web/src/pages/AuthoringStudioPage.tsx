import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  Cpu,
  Download,
  Layers,
  Play,
  Plus,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wand2,
  X,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  AuthoringAnalyzeResponse,
  AuthoringFetchResponse,
  AuthoringGenerateTestdataResponse,
  CognitiveLevel,
  CurationQueueResponse,
  ProblemListItem,
  ProblemSolutionItem,
  QualityTier,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { VerdictBadge } from '@/components/ui/StatusBadge';

type SourceKind = 'codeforces' | 'atcoder' | 'usaco' | 'cses' | 'paste' | 'original';

const SOURCES: Array<{ key: SourceKind; label: string; placeholder: string }> = [
  { key: 'codeforces', label: 'Codeforces', placeholder: '如 1920A 或 URL' },
  { key: 'atcoder', label: 'AtCoder', placeholder: '如 abc350_d' },
  { key: 'usaco', label: 'USACO', placeholder: '题目 ID 或 URL' },
  { key: 'cses', label: 'CSES', placeholder: '如 1640' },
  { key: 'paste', label: '粘贴原文', placeholder: '标题（可选）' },
  { key: 'original', label: '原创出题', placeholder: '题目标题' },
];

const USAGE_POOL_OPTIONS = [
  { key: 'example', label: '例题' },
  { key: 'exercise', label: '随堂习题' },
  { key: 'practice_pool', label: '自动推题池' },
  { key: 'bootcamp', label: '集训专项' },
  { key: 'exam_reserved', label: '模考保留池（防泄题）' },
];

const DEFAULT_GEN = `import random, sys

idx = int(sys.argv[1]) if len(sys.argv) > 1 else 1
random.seed(2026 + idx)
a = random.randint(1, 10 ** min(idx, 9))
b = random.randint(1, 10 ** min(idx, 9))
print(a, b)
`;

export const AuthoringStudioPage: React.FC = () => {
  const tracks = useWorkspaceStore((s) => s.tracks);

  const [mainTab, setMainTab] = useState<'studio' | 'queue'>('studio');
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [allNodes, setAllNodes] = useState<
    Array<{ id: string; code: string; title: string; phase: number; gesp_level: number | null }>
  >([]);

  // Step 1: Fetch / Paste
  const [source, setSource] = useState<SourceKind>('codeforces');
  const [identifier, setIdentifier] = useState('');
  const [rawTitle, setRawTitle] = useState('');
  const [rawStatement, setRawStatement] = useState('');
  const [samples, setSamples] = useState<Array<{ input: string; output: string }>>([
    { input: '', output: '' },
  ]);
  const [fetching, setFetching] = useState(false);
  const [fetchMeta, setFetchMeta] = useState<AuthoringFetchResponse | null>(null);

  // Step 2: Analyze / Multi-Solution
  const [analyzing, setAnalyzing] = useState(false);
  const [analyzeRes, setAnalyzeRes] = useState<AuthoringAnalyzeResponse | null>(null);
  const [title, setTitle] = useState('');
  const [contentMd, setContentMd] = useState('');
  const [difficultyRating, setDifficultyRating] = useState(1200);
  const [cognitiveLevel, setCognitiveLevel] = useState<CognitiveLevel>('T2');
  const [primaryNodeId, setPrimaryNodeId] = useState('');
  const [solutions, setSolutions] = useState<ProblemSolutionItem[]>([]);
  const [dimWeights, setDimWeights] = useState<Record<string, number>>({
    impl: 0.25,
    model: 0.3,
    thinking: 0.25,
    opt: 0.15,
    theory: 0.05,
  });

  // Step 3: Sandbox Testdata Gen
  const [language, setLanguage] = useState('cpp17');
  const [stdCode, setStdCode] = useState('');
  const [genCode, setGenCode] = useState(DEFAULT_GEN);
  const [validatorCode, setValidatorCode] = useState('');
  const [caseCount, setCaseCount] = useState(10);
  const [timeLimitMs, setTimeLimitMs] = useState(1000);
  const [memoryLimitMb, setMemoryLimitMb] = useState(256);
  const [generating, setGenerating] = useState(false);
  const [genResult, setGenResult] = useState<AuthoringGenerateTestdataResponse | null>(null);

  // Step 4: Publish
  const [pid, setPid] = useState('');
  const [slug, setSlug] = useState('');
  const [trackCode, setTrackCode] = useState('oi_csp_j');
  const [qualityTier, setQualityTier] = useState<QualityTier>('A');
  const [copyrightStatus, setCopyrightStatus] = useState<'clean' | 'review_required'>('clean');
  const [usagePools, setUsagePools] = useState<string[]>(['practice_pool']);
  const [publishing, setPublishing] = useState(false);
  const [publishedId, setPublishedId] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  // Curation Queue Tab
  const [queuePhase, setQueuePhase] = useState<number | undefined>(undefined);
  const [queue, setQueue] = useState<CurationQueueResponse | null>(null);
  const [queueLoading, setQueueLoading] = useState(false);
  const [curateNode, setCurateNode] = useState<{ id: string; title: string } | null>(null);
  const [nodeProblems, setNodeProblems] = useState<ProblemListItem[]>([]);
  const [curateSavingId, setCurateSavingId] = useState<string | null>(null);

  useEffect(() => {
    api
      .getCurationQueue()
      .then((res) => {
        const mapped = (res.nodes || []).map((n) => ({
          id: n.node_id,
          code: n.code,
          title: n.title,
          phase: n.phase,
          gesp_level: n.gesp_level,
        }));
        setAllNodes(mapped);
        if (mapped[0] && !primaryNodeId) {
          setPrimaryNodeId(mapped[0].id);
        }
      })
      .catch((err) => {
        setStatusError(err instanceof ApiError ? err.message : '加载 68 节点失败');
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadQueue = useCallback(async () => {
    setQueueLoading(true);
    setStatusError(null);
    try {
      const res = await api.getCurationQueue(
        queuePhase !== undefined ? { phase: queuePhase } : undefined
      );
      setQueue(res);
    } catch (err) {
      setStatusError(err instanceof ApiError ? err.message : '加载打磨看板失败');
    } finally {
      setQueueLoading(false);
    }
  }, [queuePhase]);

  useEffect(() => {
    if (mainTab === 'queue') {
      loadQueue();
    }
  }, [mainTab, loadQueue]);

  const handleFetch = async () => {
    setFetching(true);
    setStatusError(null);
    try {
      const isUrl = /^https?:\/\//i.test(identifier.trim());
      const res = await api.authoringFetch({
        source,
        identifier: isUrl ? null : identifier.trim() || null,
        url: isUrl ? identifier.trim() : null,
        raw_text: source === 'paste' || source === 'original' ? rawStatement : null,
      });
      setFetchMeta(res);
      if (res.title) {
        setRawTitle(res.title);
        setTitle(res.title);
      }
      if (res.raw_statement) {
        setRawStatement(res.raw_statement);
        setContentMd(res.raw_statement);
      }
      if (res.samples && res.samples.length > 0) {
        setSamples(res.samples);
      }
      if (res.difficulty_rating) setDifficultyRating(res.difficulty_rating);
      if (res.time_limit_ms) setTimeLimitMs(res.time_limit_ms);
      if (res.memory_limit_mb) setMemoryLimitMb(res.memory_limit_mb);
      const cleanId = (res.identifier || identifier || `${Date.now()}`).replace(/[^a-zA-Z0-9_-]/g, '');
      setPid(`${source.slice(0, 2).toUpperCase()}${cleanId.toUpperCase()}`);
      setSlug(`${source}-${cleanId.toLowerCase()}-${Date.now().toString(36).slice(-4)}`);
    } catch (err) {
      setStatusError(err instanceof ApiError ? err.message : '拉取失败');
    } finally {
      setFetching(false);
    }
  };

  const handleAnalyze = async () => {
    setAnalyzing(true);
    setStatusError(null);
    try {
      const res = await api.authoringAnalyze({
        title: rawTitle || title || '未命名题目',
        raw_statement: rawStatement || contentMd,
        samples: samples.filter((s) => s.input.trim() || s.output.trim()),
        source,
        difficulty_rating: difficultyRating,
        target_node_ids: primaryNodeId ? [primaryNodeId] : [],
      });
      setAnalyzeRes(res);
      if (res.translated_title) setTitle(res.translated_title);
      if (res.content_md) setContentMd(res.content_md);
      if (res.difficulty_rating) setDifficultyRating(res.difficulty_rating);
      if (res.cognitive_level) setCognitiveLevel(res.cognitive_level);
      if (res.dimension_weights) setDimWeights(res.dimension_weights);
      if (res.suggested_nodes?.[0]?.node_id) {
        setPrimaryNodeId(res.suggested_nodes[0].node_id);
      }
      if (res.solutions && res.solutions.length > 0) {
        setSolutions(res.solutions);
        if (res.solutions[0].std_code) setStdCode(res.solutions[0].std_code);
      }
      if (res.gen_code) setGenCode(res.gen_code);
      if (res.validator_code) setValidatorCode(res.validator_code);
      setStep(2);
    } catch (err) {
      setStatusError(err instanceof ApiError ? err.message : 'AI 分析失败');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleGenerateTestdata = async () => {
    setGenerating(true);
    setStatusError(null);
    setGenResult(null);
    try {
      const targetSlug = slug.trim() || `custom-${Date.now().toString(36)}`;
      if (!slug.trim()) setSlug(targetSlug);
      const res = await api.authoringGenerateTestdata({
        slug: targetSlug,
        std_code: stdCode,
        language,
        samples: samples.filter((s) => s.input.trim() || s.output.trim()),
        gen_code: genCode,
        validator_code: validatorCode.trim() || undefined,
        case_count: caseCount,
        time_limit_ms: timeLimitMs,
        memory_limit_mb: Math.min(512, Math.max(32, memoryLimitMb)),
      });
      setGenResult(res);
    } catch (err) {
      setStatusError(err instanceof ApiError ? err.message : '沙箱造数据失败');
    } finally {
      setGenerating(false);
    }
  };

  const togglePool = (pool: string) => {
    setUsagePools((prev) =>
      prev.includes(pool) ? prev.filter((p) => p !== pool) : [...prev, pool]
    );
  };

  const handlePublish = async () => {
    if (!primaryNodeId || !title.trim()) {
      setStatusError('请填写标题并绑定主知识点');
      return;
    }
    setPublishing(true);
    setStatusError(null);
    try {
      const finalSlug = slug.trim() || `custom-${Date.now().toString(36)}`;
      const finalPid = pid.trim() || `P${Date.now().toString().slice(-4)}`;
      const res = await api.authoringPublish({
        problem_id: fetchMeta?.local_hit ? fetchMeta.local_problem_id : null,
        slug: finalSlug,
        pid: finalPid,
        title: title.trim(),
        competition: 'oi',
        kind: 'oi_code',
        content_md: contentMd,
        track_code: trackCode,
        node_links: [
          {
            node_id: primaryNodeId,
            is_primary: true,
            role: usagePools.includes('example') ? 'example' : 'practice',
            weight: 1.0,
          },
        ],
        difficulty: Math.max(1, Math.min(5, Math.round((difficultyRating - 600) / 400) + 1)),
        difficulty_rating: difficultyRating,
        cognitive_level: cognitiveLevel,
        source_series: source,
        quality_tier: qualityTier,
        usage_pools: usagePools.length > 0 ? usagePools : ['practice_pool'],
        copyright_status: copyrightStatus,
        dimension_weights: dimWeights,
        time_limit_ms: timeLimitMs,
        memory_limit_mb: memoryLimitMb,
        samples: samples.filter((s) => s.input.trim() || s.output.trim()),
        staging_testdata_dir: genResult?.ok ? genResult.target_dir : null,
        config_yaml: genResult?.ok ? genResult.config_yaml : null,
        solutions,
      });
      setPublishedId(res.problem_id);
    } catch (err) {
      setStatusError(err instanceof ApiError ? err.message : '入库失败');
    } finally {
      setPublishing(false);
    }
  };

  const openCurateNode = async (nodeId: string, nodeTitle: string) => {
    setCurateNode({ id: nodeId, title: nodeTitle });
    setStatusError(null);
    try {
      const res = await api.getProblems({
        node_id: nodeId,
        include_review_required: true,
        page_size: 40,
      });
      setNodeProblems(res.items || []);
    } catch (err) {
      setNodeProblems([]);
      setStatusError(err instanceof ApiError ? err.message : '加载节点题池失败');
    }
  };

  const quickCurate = async (
    problemId: string,
    patch: { quality_tier?: QualityTier; copyright_status?: string; usage_pools?: string[] }
  ) => {
    setCurateSavingId(problemId);
    setStatusError(null);
    try {
      await api.curateProblem(problemId, patch);
      setNodeProblems((prev) =>
        prev.map((p) => (p.id === problemId ? { ...p, ...patch } : p))
      );
      await loadQueue();
    } catch (err) {
      setStatusError(err instanceof ApiError ? err.message : '更新题目状态失败');
    } finally {
      setCurateSavingId(null);
    }
  };

  return (
    <div className="max-w-[1380px] w-full mx-auto px-5 py-6 space-y-5">
      {/* Header Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex p-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setMainTab('studio')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              mainTab === 'studio'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Wand2 className="w-3.5 h-3.5" />
            多源出题工坊
          </button>
          <button
            type="button"
            onClick={() => setMainTab('queue')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              mainTab === 'queue'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            68 节点打磨看板
          </button>
        </div>

        {statusError && <span className="text-xs text-red-600">{statusError}</span>}
      </div>

      {mainTab === 'studio' ? (
        <div className="space-y-4">
          {/* 4-Step Pipeline Stepper */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            {[
              { n: 1 as const, label: '1. 拉题 / 原创' },
              { n: 2 as const, label: '2. AI 翻译与多解法' },
              { n: 3 as const, label: '3. 标程与沙箱造数据' },
              { n: 4 as const, label: '4. 分级与防泄题入库' },
            ].map((s) => (
              <button
                key={s.n}
                type="button"
                onClick={() => setStep(s.n)}
                className={`h-10 px-3 rounded-xl border font-semibold transition-all text-left flex items-center justify-between ${
                  step === s.n
                    ? 'border-blue-600 bg-blue-50/70 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
                }`}
              >
                <span>{s.label}</span>
                {s.n === 3 && genResult?.ok && (
                  <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                )}
              </button>
            ))}
          </div>

          {/* STEP 1: Multi-Source Fetch */}
          {step === 1 && (
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4 text-xs">
              <div className="flex flex-wrap items-center gap-1.5">
                {SOURCES.map((s) => (
                  <button
                    key={s.key}
                    type="button"
                    onClick={() => setSource(s.key)}
                    className={`px-3 py-1.5 rounded-lg font-medium border transition-colors ${
                      source === s.key
                        ? 'border-blue-600 bg-blue-600 text-white'
                        : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    {s.label}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap gap-2">
                <input
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  placeholder={SOURCES.find((s) => s.key === source)?.placeholder}
                  className="flex-1 min-w-[240px] h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
                <button
                  type="button"
                  disabled={fetching}
                  onClick={handleFetch}
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold inline-flex items-center gap-1.5"
                >
                  <Download className="w-3.5 h-3.5" />
                  {fetching ? '拉取中...' : '拉取题目'}
                </button>
              </div>

              {fetchMeta && (
                <div className="px-3.5 py-2 rounded-lg bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-slate-700 dark:text-slate-200">
                    {fetchMeta.message || (fetchMeta.local_hit ? '命中本地库' : '已获取')}
                  </span>
                  <div className="flex items-center gap-2 font-mono text-[11px] text-slate-500">
                    {fetchMeta.difficulty_rating ? <span>R{fetchMeta.difficulty_rating}</span> : null}
                    {fetchMeta.source_tags?.slice(0, 4).map((t) => (
                      <span key={t} className="px-1.5 py-0.5 rounded bg-slate-200/70 dark:bg-slate-700">
                        {t}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="space-y-3">
                <input
                  value={rawTitle}
                  onChange={(e) => {
                    setRawTitle(e.target.value);
                    setTitle(e.target.value);
                  }}
                  placeholder="题目标题"
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
                <textarea
                  rows={8}
                  value={rawStatement}
                  onChange={(e) => {
                    setRawStatement(e.target.value);
                    setContentMd(e.target.value);
                  }}
                  placeholder="英文原题或中文题面 Markdown..."
                  className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
                />
              </div>

              {/* Official Samples */}
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-600 dark:text-slate-300">官方样例</span>
                  <button
                    type="button"
                    onClick={() => setSamples((prev) => [...prev, { input: '', output: '' }])}
                    className="text-blue-600 hover:underline inline-flex items-center gap-1 font-medium"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    加一组样例
                  </button>
                </div>
                {samples.map((s, idx) => (
                  <div key={idx} className="grid grid-cols-1 md:grid-cols-2 gap-2 relative">
                    <textarea
                      rows={3}
                      value={s.input}
                      onChange={(e) =>
                        setSamples((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, input: e.target.value } : x))
                        )
                      }
                      placeholder={`样例 ${idx + 1} 输入`}
                      className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-2 font-mono"
                    />
                    <div className="flex gap-1.5">
                      <textarea
                        rows={3}
                        value={s.output}
                        onChange={(e) =>
                          setSamples((prev) =>
                            prev.map((x, i) => (i === idx ? { ...x, output: e.target.value } : x))
                          )
                        }
                        placeholder={`样例 ${idx + 1} 输出`}
                        className="flex-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-2 font-mono"
                      />
                      {samples.length > 1 && (
                        <button
                          type="button"
                          onClick={() => setSamples((prev) => prev.filter((_, i) => i !== idx))}
                          className="p-2 text-slate-400 hover:text-red-600 self-start"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setStep(2)}
                  className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 font-medium"
                >
                  跳过 AI 直进编辑
                </button>
                <button
                  type="button"
                  disabled={analyzing}
                  onClick={handleAnalyze}
                  className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold inline-flex items-center gap-1.5"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  {analyzing ? 'AI 翻译与多解法拆解中...' : 'AI 翻译 + 多解法拆解打标'}
                </button>
              </div>
            </div>
          )}

          {/* STEP 2: Translated Statement & Multi-Solution Tagging */}
          {step === 2 && (
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4 text-xs">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
                <input
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="中文题目标题"
                  className="md:col-span-2 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-semibold"
                />
                <input
                  type="number"
                  min={600}
                  max={2800}
                  step={50}
                  value={difficultyRating}
                  onChange={(e) => setDifficultyRating(Number(e.target.value))}
                  className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
                <select
                  value={cognitiveLevel}
                  onChange={(e) => setCognitiveLevel(e.target.value as CognitiveLevel)}
                  className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  <option value="T1">T1 单点模板</option>
                  <option value="T2">T2 情境变式</option>
                  <option value="T3">T3 融合应用</option>
                  <option value="T4">T4 思维构造</option>
                </select>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-500 mb-1">绑定主知识点 (68 节点)</label>
                  <select
                    value={primaryNodeId}
                    onChange={(e) => setPrimaryNodeId(e.target.value)}
                    className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    {allNodes.map((n) => (
                      <option key={n.id} value={n.id}>
                        P{n.phase ?? 0} · {n.title}
                      </option>
                    ))}
                  </select>
                </div>
                {analyzeRes && (
                  <div className="flex items-end justify-end text-slate-400">
                    拆解模式：{analyzeRes.mode} · 解法数：{solutions.length}
                  </div>
                )}
              </div>

              <textarea
                rows={10}
                value={contentMd}
                onChange={(e) => setContentMd(e.target.value)}
                placeholder="规范中文 Hydro Markdown + KaTeX 题面"
                className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
              />

              {/* Multi-Solution List */}
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-700 dark:text-slate-200">
                    一题多解 ({solutions.length})
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setSolutions((prev) => [
                        ...prev,
                        {
                          approach_name: `解法 ${prev.length + 1}`,
                          time_complexity: 'O(N)',
                          space_complexity: 'O(N)',
                          target_stage: 'Phase 2',
                          six_part_analysis: {},
                          std_code: stdCode,
                        },
                      ])
                    }
                    className="text-blue-600 hover:underline inline-flex items-center gap-1"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    新增解法
                  </button>
                </div>
                {solutions.map((sol, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2"
                  >
                    <div className="grid grid-cols-1 md:grid-cols-4 gap-2">
                      <input
                        value={sol.approach_name}
                        onChange={(e) =>
                          setSolutions((prev) =>
                            prev.map((x, i) =>
                              i === idx ? { ...x, approach_name: e.target.value } : x
                            )
                          )
                        }
                        placeholder="解法名称"
                        className="md:col-span-2 h-8 px-2.5 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                      />
                      <input
                        value={sol.time_complexity}
                        onChange={(e) =>
                          setSolutions((prev) =>
                            prev.map((x, i) =>
                              i === idx ? { ...x, time_complexity: e.target.value } : x
                            )
                          )
                        }
                        placeholder="时间复杂度"
                        className="h-8 px-2.5 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                      />
                      <input
                        value={sol.target_stage}
                        onChange={(e) =>
                          setSolutions((prev) =>
                            prev.map((x, i) =>
                              i === idx ? { ...x, target_stage: e.target.value } : x
                            )
                          )
                        }
                        placeholder="适用阶段"
                        className="h-8 px-2.5 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                      />
                    </div>
                  </div>
                ))}
              </div>

              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => setStep(3)}
                  className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold"
                >
                  下一步：标程与沙箱造数据
                </button>
              </div>
            </div>
          )}

          {/* STEP 3: Real Sandbox Testdata Generator & Official Sample Verification */}
          {step === 3 && (
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4 text-xs">
              <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                >
                  <option value="cpp17">cpp17</option>
                  <option value="cpp20">cpp20</option>
                  <option value="python3">python3</option>
                </select>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={caseCount}
                  onChange={(e) => setCaseCount(Number(e.target.value))}
                  placeholder="组数"
                  className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
                <input
                  type="number"
                  min={100}
                  max={10000}
                  step={100}
                  value={timeLimitMs}
                  onChange={(e) => setTimeLimitMs(Number(e.target.value))}
                  placeholder="时限 ms"
                  className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
                <input
                  type="number"
                  min={32}
                  max={512}
                  step={32}
                  value={memoryLimitMb}
                  onChange={(e) => setMemoryLimitMb(Math.min(512, Number(e.target.value)))}
                  placeholder="内存 MB (≤512)"
                  className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                />
                <button
                  type="button"
                  disabled={generating}
                  onClick={handleGenerateTestdata}
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold inline-flex items-center justify-center gap-1.5"
                >
                  <Play className="w-3.5 h-3.5" />
                  {generating ? '沙箱执行中...' : '验真并造数据'}
                </button>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div>
                  <label className="block font-semibold text-slate-500 mb-1">
                    标程代码 (`std.cpp` / `std.py`)
                  </label>
                  <textarea
                    rows={12}
                    value={stdCode}
                    onChange={(e) => setStdCode(e.target.value)}
                    placeholder="#include <iostream>..."
                    className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
                  />
                </div>
                <div className="space-y-3">
                  <div>
                    <label className="block font-semibold text-slate-500 mb-1">
                      数据生成器 (`gen.py`, 接收 `sys.argv[1]` 为测试点编号)
                    </label>
                    <textarea
                      rows={7}
                      value={genCode}
                      onChange={(e) => setGenCode(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-500 mb-1">
                      数据校验器 (`validator.py`, 可选)
                    </label>
                    <textarea
                      rows={3}
                      value={validatorCode}
                      onChange={(e) => setValidatorCode(e.target.value)}
                      placeholder="校验标准输入范围（非 0 退出即拦截）"
                      className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-2.5 font-mono"
                    />
                  </div>
                </div>
              </div>

              {/* Sandbox Verification Output */}
              {genResult && (
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-4 space-y-3 bg-slate-50/50 dark:bg-slate-950/60">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <VerdictBadge verdict={genResult.ok ? 'PASS' : genResult.status} />
                      <span className="font-semibold text-slate-800 dark:text-slate-100">
                        {genResult.ok
                          ? `验真通过 · 生成 ${genResult.cases.length} 组测试点 (${(
                              genResult.total_bytes / 1024
                            ).toFixed(1)} KB)`
                          : genResult.error || genResult.status}
                      </span>
                    </div>
                    {genResult.ok && (
                      <button
                        type="button"
                        onClick={() => setStep(4)}
                        className="h-8 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold"
                      >
                        下一步：选池入库
                      </button>
                    )}
                  </div>

                  {genResult.compile_output && (
                    <pre className="rounded-lg bg-slate-900 text-red-300 p-3 font-mono whitespace-pre-wrap">
                      {genResult.compile_output}
                    </pre>
                  )}

                  {genResult.sample_results && genResult.sample_results.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {genResult.sample_results.map((sr) => (
                        <div
                          key={sr.sample_id}
                          className={`px-2.5 py-1.5 rounded-lg border inline-flex items-center gap-1.5 ${
                            sr.verdict === 'AC'
                              ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300'
                              : 'border-red-200 bg-red-50 text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300'
                          }`}
                        >
                          {sr.verdict === 'AC' ? (
                            <CheckCircle2 className="w-3.5 h-3.5" />
                          ) : (
                            <XCircle className="w-3.5 h-3.5" />
                          )}
                          <span>
                            样例 #{sr.sample_id} {sr.verdict} ({sr.time_ms}ms)
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  {genResult.cases && genResult.cases.length > 0 && (
                    <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                      <table className="w-full text-left border-collapse">
                        <thead>
                          <tr className="border-b border-slate-100 dark:border-slate-800 text-[11px] text-slate-400">
                            <th className="py-2 px-3">#</th>
                            <th className="py-2 px-3">大小 (in/out)</th>
                            <th className="py-2 px-3">耗时 / 内存</th>
                            <th className="py-2 px-3">输入预览</th>
                            <th className="py-2 px-3">输出预览</th>
                            <th className="py-2 px-3">状态</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono text-[11px]">
                          {genResult.cases.map((c) => (
                            <tr key={c.case_id}>
                              <td className="py-1.5 px-3">{c.case_id}</td>
                              <td className="py-1.5 px-3 tabular-nums">
                                {c.in_bytes}B / {c.out_bytes}B
                              </td>
                              <td className="py-1.5 px-3 tabular-nums">
                                {c.time_ms}ms · {Math.round(c.memory_kb / 1024)}MB
                              </td>
                              <td className="py-1.5 px-3 truncate max-w-[160px]">{c.in_preview}</td>
                              <td className="py-1.5 px-3 truncate max-w-[160px]">{c.out_preview}</td>
                              <td className="py-1.5 px-3">
                                <VerdictBadge verdict={c.status} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* STEP 4: Usage Pools (Anti-Leakage) + Quality Tier Publish */}
          {step === 4 && (
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4 text-xs">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
                <div>
                  <label className="block text-slate-500 mb-1">题号 PID</label>
                  <input
                    value={pid}
                    onChange={(e) => setPid(e.target.value)}
                    placeholder="如 CF1920A"
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-slate-500 mb-1">URL Slug</label>
                  <input
                    value={slug}
                    onChange={(e) => setSlug(e.target.value)}
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-slate-500 mb-1">归属赛道</label>
                  <select
                    value={trackCode}
                    onChange={(e) => setTrackCode(e.target.value)}
                    className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    {tracks
                      .filter((t) => t.competition === 'oi')
                      .map((t) => (
                        <option key={t.code} value={t.code}>
                          {t.name}
                        </option>
                      ))}
                  </select>
                </div>
                <div>
                  <label className="block text-slate-500 mb-1">质量等级</label>
                  <select
                    value={qualityTier}
                    onChange={(e) => setQualityTier(e.target.value as QualityTier)}
                    className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-semibold"
                  >
                    <option value="S">S 级（精品例题 / 黄金母题）</option>
                    <option value="A">A 级（核心过关题）</option>
                    <option value="B">B 级（存量储备题）</option>
                  </select>
                </div>
              </div>

              <div className="space-y-2">
                <div className="font-semibold text-slate-600 dark:text-slate-300">
                  用途池与模考防泄题隔离
                </div>
                <div className="flex flex-wrap gap-2">
                  {USAGE_POOL_OPTIONS.map((opt) => {
                    const active = usagePools.includes(opt.key);
                    return (
                      <button
                        key={opt.key}
                        type="button"
                        onClick={() => togglePool(opt.key)}
                        className={`px-3 py-1.5 rounded-lg border font-medium transition-colors ${
                          active
                            ? opt.key === 'exam_reserved'
                              ? 'border-amber-500 bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                              : 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                            : 'border-slate-200 dark:border-slate-700 text-slate-500'
                        }`}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-100 dark:border-slate-800">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-emerald-500" />
                  <select
                    value={copyrightStatus}
                    onChange={(e) =>
                      setCopyrightStatus(e.target.value as 'clean' | 'review_required')
                    }
                    className="h-8 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    <option value="clean">版权清白 (clean)</option>
                    <option value="review_required">待版权复核 (review_required)</option>
                  </select>
                </div>

                <button
                  type="button"
                  disabled={publishing}
                  onClick={handlePublish}
                  className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold inline-flex items-center gap-1.5"
                >
                  <Send className="w-3.5 h-3.5" />
                  {publishing ? '发布入库中...' : '一键发布入库'}
                </button>
              </div>

              {publishedId && (
                <div className="rounded-lg border border-emerald-200 dark:border-emerald-800 bg-emerald-50/50 dark:bg-emerald-950/30 px-4 py-3 flex items-center justify-between">
                  <span className="font-semibold text-emerald-700 dark:text-emerald-300 inline-flex items-center gap-1.5">
                    <CheckCircle2 className="w-4 h-4" />
                    题目已成功发布入库
                  </span>
                  <Link
                    to={`/problems/${publishedId}`}
                    className="text-blue-600 font-semibold hover:underline"
                  >
                    立即试做评测 →
                  </Link>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        /* TAB B: 68-Node Quality Curation Queue */
        <div className="space-y-4">
          {queue && (
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">总题量</div>
                <div className="mt-1 text-xl font-bold tabular-nums">
                  {queue.summary.total_problems.toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">S 级精品</div>
                <div className="mt-1 text-xl font-bold text-amber-600 tabular-nums">
                  {queue.summary.s_count}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">A 级核心</div>
                <div className="mt-1 text-xl font-bold text-blue-600 tabular-nums">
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
                <div className="mt-1 text-xl font-bold tabular-nums">
                  {queue.summary.exam_reserved_count}
                </div>
              </div>
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3.5 shadow-card">
                <div className="text-slate-400">S 例题覆盖节点</div>
                <div className="mt-1 text-xl font-bold text-emerald-600 tabular-nums">
                  {queue.summary.nodes_with_s_example}/{queue.summary.total_nodes}
                </div>
              </div>
            </div>
          )}

          <div className="flex items-center gap-1.5 text-xs">
            <button
              type="button"
              onClick={() => setQueuePhase(undefined)}
              className={`px-3 py-1.5 rounded-lg font-medium ${
                queuePhase === undefined
                  ? 'bg-blue-600 text-white'
                  : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600'
              }`}
            >
              全部 6 阶
            </button>
            {[0, 1, 2, 3, 4, 5].map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setQueuePhase(p)}
                className={`px-3 py-1.5 rounded-lg font-medium ${
                  queuePhase === p
                    ? 'bg-blue-600 text-white'
                    : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600'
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
                      <th className="py-3 px-3 w-24">阶段</th>
                      <th className="py-3 px-3 text-center w-16">S 级</th>
                      <th className="py-3 px-3 text-center w-16">A 级</th>
                      <th className="py-3 px-3 text-center w-16">B 级</th>
                      <th className="py-3 px-3 text-center w-24">例题 / 练习</th>
                      <th className="py-3 pl-3 pr-5 text-right w-28">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {queue.nodes.map((n) => (
                      <tr
                        key={n.node_id}
                        className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40"
                      >
                        <td className="py-2.5 pl-5 pr-3 font-medium text-slate-900 dark:text-slate-100">
                          {n.title}
                        </td>
                        <td className="py-2.5 px-3 text-slate-500 font-mono">
                          P{n.phase}
                          {n.gesp_level ? ` · G${n.gesp_level}` : ''}
                        </td>
                        <td className="py-2.5 px-3 text-center font-bold tabular-nums text-amber-600">
                          {n.s_count}
                        </td>
                        <td className="py-2.5 px-3 text-center font-semibold tabular-nums text-blue-600">
                          {n.a_count}
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-slate-500">
                          {n.b_count}
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-slate-500">
                          {n.example_count} / {n.practice_count}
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

      {/* Quick Problem Curation Modal */}
      {curateNode && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 flex items-center justify-center p-4">
          <div className="w-full max-w-3xl max-h-[82vh] rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated flex flex-col overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Cpu className="w-4 h-4 text-blue-600" />
                <span>{curateNode.title} · 题池分级打磨</span>
              </div>
              <button
                type="button"
                onClick={() => setCurateNode(null)}
                className="p-1 text-slate-400 hover:text-slate-700"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 text-xs">
              {nodeProblems.length === 0 ? (
                <div className="py-12 text-center text-slate-400">暂无关联题目</div>
              ) : (
                nodeProblems.map((p) => (
                  <div
                    key={p.id}
                    className="px-5 py-3 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-slate-400">{p.pid}</span>
                        <span className="font-semibold text-slate-800 dark:text-slate-100 truncate">
                          {p.title}
                        </span>
                        {p.copyright_status === 'review_required' && (
                          <span className="px-1.5 py-0.5 rounded bg-red-50 text-red-600 text-[10px] font-semibold">
                            待版权复核
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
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
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default AuthoringStudioPage;
