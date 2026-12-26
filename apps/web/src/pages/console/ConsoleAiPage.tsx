import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  FileArchive,
  Plus,
  Power,
  RefreshCw,
  Save,
  Star,
  Trash2,
  Upload,
  Zap,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  AiProviderItem,
  ConsoleOverviewResponse,
  HydroImportResponse,
  KnowledgeNodeWithMastery,
  TrackSummary,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';

type ProviderPurpose = 'authoring' | 'tutor' | 'judge' | 'general';

const PROVIDER_PRESETS: Record<
  string,
  { name: string; base_url: string; model_name: string }
> = {
  deepseek: {
    name: 'DeepSeek',
    base_url: 'https://api.deepseek.com/v1',
    model_name: 'deepseek-chat',
  },
  qwen: {
    name: '通义千问',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model_name: 'qwen-plus',
  },
  zhipu: {
    name: '智谱 GLM',
    base_url: 'https://open.bigmodel.cn/api/paas/v4',
    model_name: 'glm-4-flash',
  },
  ollama: {
    name: '本地 Ollama',
    base_url: 'http://host.docker.internal:11434/v1',
    model_name: 'qwen2.5:14b',
  },
};

const PURPOSE_META: Record<string, { label: string; badgeClass: string }> = {
  authoring: {
    label: '出题/生成PPT强模型',
    badgeClass: 'bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300',
  },
  author: {
    label: '出题/生成PPT强模型',
    badgeClass: 'bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300',
  },
  tutor: {
    label: '学生伴学快模型',
    badgeClass: 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300',
  },
  judge: {
    label: '评阅模型',
    badgeClass: 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300',
  },
  general: {
    label: '通用兜底',
    badgeClass: 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300',
  },
};

export const ConsoleAiPage: React.FC = () => {
  const [providers, setProviders] = useState<AiProviderItem[]>([]);
  const [aiUsage, setAiUsage] = useState<ConsoleOverviewResponse['ai_usage'] | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Per-provider inline state
  const [busyId, setBusyId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, { ok: boolean; text: string }>>({});
  const [quotaDrafts, setQuotaDrafts] = useState<Record<string, number>>({});

  // Create provider form
  const [provName, setProvName] = useState('');
  const [provBaseUrl, setProvBaseUrl] = useState('');
  const [provModel, setProvModel] = useState('');
  const [provApiKey, setProvApiKey] = useState('');
  const [provPurpose, setProvPurpose] = useState<ProviderPurpose>('authoring');
  const [provQuota, setProvQuota] = useState(50000);
  const [provDefault, setProvDefault] = useState(false);
  const [creating, setCreating] = useState(false);

  // Collapsible Hydro ZIP Importer
  const [hydroOpen, setHydroOpen] = useState(false);
  const [tracks, setTracks] = useState<TrackSummary[]>([]);
  const [selectedTrack, setSelectedTrack] = useState('oi_csp_j');
  const [nodes, setNodes] = useState<KnowledgeNodeWithMastery[]>([]);
  const [importNodeId, setImportNodeId] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<HydroImportResponse | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadData = useCallback(async (isRefresh = false) => {
    if (isRefresh) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const [provRes, ovRes] = await Promise.allSettled([
        api.getAiProviders(),
        api.getConsoleOverview(),
      ]);
      if (provRes.status === 'fulfilled') {
        setProviders(provRes.value);
        const nextQuotas: Record<string, number> = {};
        provRes.value.forEach((p) => {
          nextQuotas[p.id] = p.daily_token_limit_per_student;
        });
        setQuotaDrafts(nextQuotas);
      } else {
        throw provRes.reason;
      }
      if (ovRes.status === 'fulfilled') {
        setAiUsage(ovRes.value.ai_usage);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载 AI 网关配置失败');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadData(false);
  }, [loadData]);

  useEffect(() => {
    if (!hydroOpen || tracks.length > 0) return;
    api
      .getTracks()
      .then((list) => {
        setTracks(list);
        if (list.length > 0 && !list.some((t) => t.code === selectedTrack)) {
          setSelectedTrack(list[0].code);
        }
      })
      .catch(() => {});
  }, [hydroOpen, tracks.length, selectedTrack]);

  useEffect(() => {
    if (!hydroOpen || !selectedTrack) return;
    api
      .getTrackGraph(selectedTrack)
      .then((res) => setNodes(res.nodes || []))
      .catch(() => setNodes([]));
  }, [hydroOpen, selectedTrack]);

  const handleCreateProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    setError(null);
    setNotice(null);
    try {
      const created = await api.createAiProvider({
        name: provName.trim(),
        provider_type: 'openai_compatible',
        base_url: provBaseUrl.trim(),
        model_name: provModel.trim(),
        api_key: provApiKey.trim(),
        purpose: provPurpose,
        daily_token_limit_per_student: provQuota,
        is_active: true,
        is_default: provDefault || providers.length === 0,
      });
      setProviders((prev) => [...prev, created]);
      setQuotaDrafts((prev) => ({
        ...prev,
        [created.id]: created.daily_token_limit_per_student,
      }));
      setProvName('');
      setProvBaseUrl('');
      setProvModel('');
      setProvApiKey('');
      setProvDefault(false);
      setNotice(`已添加模型通道「${created.name}」`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '添加模型通道失败');
    } finally {
      setCreating(false);
    }
  };

  const handleToggleActive = async (p: AiProviderItem) => {
    setBusyId(p.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateAiProvider(p.id, { is_active: !p.is_active });
      setProviders((prev) => prev.map((item) => (item.id === p.id ? updated : item)));
      setNotice(`通道「${p.name}」已${updated.is_active ? '启用' : '停用'}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '更新通道状态失败');
    } finally {
      setBusyId(null);
    }
  };

  const handleSetDefault = async (p: AiProviderItem) => {
    setBusyId(p.id);
    setError(null);
    setNotice(null);
    try {
      await api.updateAiProvider(p.id, { is_default: true });
      await loadData(true);
      setNotice(`已将「${p.name}」设为默认通道`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '设置默认通道失败');
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveQuota = async (p: AiProviderItem) => {
    const nextQuota = quotaDrafts[p.id];
    if (!Number.isFinite(nextQuota) || nextQuota < 0) return;
    setBusyId(p.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateAiProvider(p.id, {
        daily_token_limit_per_student: nextQuota,
      });
      setProviders((prev) => prev.map((item) => (item.id === p.id ? updated : item)));
      setNotice(`已更新「${p.name}」学生日配额为 ${nextQuota.toLocaleString()} tokens`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '更新配额失败');
    } finally {
      setBusyId(null);
    }
  };

  const handleTestProvider = async (id: string) => {
    setTestResults((prev) => ({ ...prev, [id]: { ok: true, text: '测试中...' } }));
    try {
      const res = await api.testAiProvider(id);
      setTestResults((prev) => ({
        ...prev,
        [id]: {
          ok: res.ok,
          text: res.ok ? `OK · ${res.latency_ms}ms` : res.message || '连通失败',
        },
      }));
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [id]: {
          ok: false,
          text: err instanceof ApiError ? err.message : '连接失败',
        },
      }));
    }
  };

  const handleDeleteProvider = async (p: AiProviderItem) => {
    setBusyId(p.id);
    setError(null);
    setNotice(null);
    try {
      await api.deleteAiProvider(p.id);
      setProviders((prev) => prev.filter((item) => item.id !== p.id));
      setNotice(`已删除模型通道「${p.name}」`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '删除模型通道失败');
    } finally {
      setBusyId(null);
    }
  };

  const handleHydroImport = async () => {
    if (!zipFile || importing) return;
    setImporting(true);
    setImportError(null);
    setImportResult(null);
    try {
      const res = await api.importHydroZip(
        zipFile,
        selectedTrack || undefined,
        importNodeId || undefined
      );
      setImportResult(res);
      setZipFile(null);
    } catch (err) {
      setImportError(err instanceof ApiError ? err.message : 'Hydro ZIP 导入失败');
    } finally {
      setImporting(false);
    }
  };

  if (loading && providers.length === 0) {
    return (
      <div className="max-w-[1360px] w-full mx-auto px-6 py-6">
        <PageLoader />
      </div>
    );
  }

  return (
    <div className="max-w-[1360px] w-full mx-auto px-6 py-6 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
          AI 网关与配额
        </h1>
        <button
          type="button"
          disabled={refreshing}
          onClick={() => loadData(true)}
          className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          刷新
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/30 px-4 py-3 text-xs text-red-700 dark:text-red-300 flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            {error}
          </span>
          <button type="button" onClick={() => setError(null)} className="font-semibold hover:underline">
            关闭
          </button>
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/30 px-4 py-3 text-xs text-emerald-700 dark:text-emerald-300 flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice(null)} className="font-semibold hover:underline">
            关闭
          </button>
        </div>
      )}

      {/* AI Usage Stats Strip */}
      {aiUsage && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>24h Token 消耗</span>
              <Cpu className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {aiUsage.total_tokens_24h.toLocaleString()}
            </div>
          </div>

          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>24h API 调用</span>
              <Activity className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {aiUsage.calls_24h.toLocaleString()}
            </div>
          </div>

          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
            <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
              <span>7日累计 Tokens</span>
              <Zap className="w-4 h-4 text-amber-500" />
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900 dark:text-white tabular-nums">
              {aiUsage.total_tokens_7d.toLocaleString()}
            </div>
          </div>

          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card">
            <div className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-2">
              按用途分布
            </div>
            {aiUsage.by_purpose.length === 0 ? (
              <div className="text-xs text-slate-400">暂无记录</div>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {aiUsage.by_purpose.map((row) => (
                  <span
                    key={row.purpose}
                    className="px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-[11px] font-mono text-slate-700 dark:text-slate-300 tabular-nums"
                  >
                    {row.purpose}: {row.tokens.toLocaleString()}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Configured Dual-Model AI Providers */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden text-xs">
        <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            已配置双模型通道（{providers.length}）
          </h2>
        </div>

        {providers.length === 0 ? (
          <div className="py-10 text-center text-slate-400">暂无配置，请在下方新增模型通道</div>
        ) : (
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {providers.map((p) => {
              const meta = PURPOSE_META[p.purpose] || PURPOSE_META.general;
              const testRes = testResults[p.id];
              const draftQuota = quotaDrafts[p.id] ?? p.daily_token_limit_per_student;
              const quotaChanged = draftQuota !== p.daily_token_limit_per_student;
              const busy = busyId === p.id;

              return (
                <div
                  key={p.id}
                  className="px-5 py-4 flex flex-wrap items-center justify-between gap-4 hover:bg-slate-50/50 dark:hover:bg-slate-800/30 transition-colors"
                >
                  <div className="space-y-1.5 min-w-[260px]">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-sm text-slate-900 dark:text-white">
                        {p.name}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono text-slate-700 dark:text-slate-200">
                        {p.model_name}
                      </span>
                      <span className={`px-2 py-0.5 rounded font-medium ${meta.badgeClass}`}>
                        {meta.label} ({p.purpose})
                      </span>
                      {p.is_default && (
                        <span className="px-2 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 font-semibold">
                          默认
                        </span>
                      )}
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium ${
                          p.is_active
                            ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300'
                            : 'bg-slate-100 dark:bg-slate-800 text-slate-500'
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${
                            p.is_active ? 'bg-emerald-500' : 'bg-slate-400'
                          }`}
                        />
                        {p.is_active ? '启用' : '停用'}
                      </span>
                    </div>
                    <div className="text-slate-500 dark:text-slate-400 font-mono text-[11px]">
                      {p.base_url} · Key: {p.has_api_key ? p.api_key_masked : '未配置'}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {/* Per-Student Daily Token Quota */}
                    <div className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950 px-2 py-1">
                      <span className="text-[11px] text-slate-500 dark:text-slate-400">
                        生均日限
                      </span>
                      <input
                        type="number"
                        min={1000}
                        step={5000}
                        value={draftQuota}
                        onChange={(e) =>
                          setQuotaDrafts((prev) => ({
                            ...prev,
                            [p.id]: Number(e.target.value),
                          }))
                        }
                        className="w-20 bg-transparent font-mono text-right font-semibold text-slate-900 dark:text-white focus:outline-none tabular-nums"
                      />
                      {quotaChanged && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleSaveQuota(p)}
                          className="h-6 px-2 rounded bg-blue-600 hover:bg-blue-700 text-white text-[11px] font-semibold inline-flex items-center gap-1"
                        >
                          <Save className="w-3 h-3" />
                          保存
                        </button>
                      )}
                    </div>

                    {testRes && (
                      <span
                        className={`font-mono text-[11px] font-medium ${
                          testRes.ok
                            ? 'text-emerald-600 dark:text-emerald-400'
                            : 'text-red-600 dark:text-red-400'
                        }`}
                      >
                        {testRes.text}
                      </span>
                    )}

                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleTestProvider(p.id)}
                      className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 inline-flex items-center gap-1 font-medium text-slate-700 dark:text-slate-200"
                    >
                      <Zap className="w-3.5 h-3.5 text-amber-500" />
                      测试连通
                    </button>

                    {!p.is_default && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleSetDefault(p)}
                        className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-400 hover:text-blue-600 inline-flex items-center gap-1 text-slate-600 dark:text-slate-300"
                      >
                        <Star className="w-3.5 h-3.5" />
                        默认
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleToggleActive(p)}
                      className={`h-8 px-2.5 rounded-lg border inline-flex items-center gap-1 font-medium ${
                        p.is_active
                          ? 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-amber-400'
                          : 'border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300'
                      }`}
                    >
                      <Power className="w-3.5 h-3.5" />
                      {p.is_active ? '停用' : '启用'}
                    </button>

                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleDeleteProvider(p)}
                      className="h-8 w-8 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-red-300 hover:text-red-600 flex items-center justify-center text-slate-500"
                      aria-label="删除通道"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Add Provider Form */}
      <form
        onSubmit={handleCreateProvider}
        className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            新增 OpenAI 兼容模型通道
          </h2>
          <div className="flex flex-wrap items-center gap-1.5">
            {Object.entries(PROVIDER_PRESETS).map(([key, preset]) => (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setProvName(preset.name);
                  setProvBaseUrl(preset.base_url);
                  setProvModel(preset.model_name);
                }}
                className="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 hover:text-blue-600 dark:hover:text-blue-400 text-slate-600 dark:text-slate-300 font-medium transition-colors"
              >
                {preset.name}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
          <div>
            <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
              通道名称 *
            </label>
            <input
              required
              value={provName}
              onChange={(e) => setProvName(e.target.value)}
              placeholder="如 DeepSeek 出题强模型"
              className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
              Base URL *
            </label>
            <input
              required
              value={provBaseUrl}
              onChange={(e) => setProvBaseUrl(e.target.value)}
              placeholder="https://api.deepseek.com/v1"
              className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
              模型名称 *
            </label>
            <input
              required
              value={provModel}
              onChange={(e) => setProvModel(e.target.value)}
              placeholder="deepseek-chat / qwen-plus"
              className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
              API Key
            </label>
            <input
              type="password"
              value={provApiKey}
              onChange={(e) => setProvApiKey(e.target.value)}
              placeholder="sk-..."
              className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
              路由用途
            </label>
            <select
              value={provPurpose}
              onChange={(e) => setProvPurpose(e.target.value as ProviderPurpose)}
              className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
            >
              <option value="authoring">出题/生成PPT强模型 (authoring)</option>
              <option value="tutor">学生伴学快模型 (tutor)</option>
              <option value="judge">评阅模型 (judge)</option>
              <option value="general">通用兜底 (general)</option>
            </select>
          </div>
          <div>
            <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
              每生每日 Token 配额
            </label>
            <input
              type="number"
              min={1000}
              step={5000}
              value={provQuota}
              onChange={(e) => setProvQuota(Number(e.target.value))}
              className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono tabular-nums"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <label className="inline-flex items-center gap-2 cursor-pointer text-slate-600 dark:text-slate-300 font-medium">
            <input
              type="checkbox"
              checked={provDefault}
              onChange={(e) => setProvDefault(e.target.checked)}
              className="rounded border-slate-300 text-blue-600"
            />
            设为默认兜底通道
          </label>
          <button
            type="submit"
            disabled={creating}
            className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold inline-flex items-center gap-1.5"
          >
            <Plus className="w-3.5 h-3.5" />
            {creating ? '保存中...' : '添加通道'}
          </button>
        </div>
      </form>

      {/* Collapsible Hydro ZIP Batch Importer */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden text-xs">
        <button
          type="button"
          onClick={() => setHydroOpen((prev) => !prev)}
          className="w-full px-5 py-3.5 flex items-center justify-between text-left hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
        >
          <div className="flex items-center gap-2">
            <FileArchive className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            <span className="text-sm font-semibold text-slate-900 dark:text-white">
              Hydro ZIP 题包批量导入
            </span>
          </div>
          {hydroOpen ? (
            <ChevronUp className="w-4 h-4 text-slate-400" />
          ) : (
            <ChevronDown className="w-4 h-4 text-slate-400" />
          )}
        </button>

        {hydroOpen && (
          <div className="p-5 pt-2 border-t border-slate-100 dark:border-slate-800 space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              <div>
                <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
                  归属赛段
                </label>
                <select
                  value={selectedTrack}
                  onChange={(e) => {
                    setSelectedTrack(e.target.value);
                    setImportNodeId('');
                  }}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  {tracks.map((t) => (
                    <option key={t.code} value={t.code}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-medium text-slate-500 dark:text-slate-400 mb-1">
                  绑定知识节点（可选）
                </label>
                <select
                  value={importNodeId}
                  onChange={(e) => setImportNodeId(e.target.value)}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                >
                  <option value="">自动匹配</option>
                  {nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.title}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                const f = e.dataTransfer.files?.[0];
                if (f) setZipFile(f);
              }}
              onClick={() => fileInputRef.current?.click()}
              className={`rounded-xl border-2 border-dashed py-8 px-6 text-center cursor-pointer transition-colors ${
                dragOver
                  ? 'border-blue-500 bg-blue-50/40 dark:bg-blue-950/20'
                  : 'border-slate-300 dark:border-slate-700 hover:border-blue-400'
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".zip"
                className="hidden"
                onChange={(e) => setZipFile(e.target.files?.[0] || null)}
              />
              <Upload className="w-6 h-6 mx-auto text-slate-400 mb-1.5" />
              <div className="text-sm font-medium text-slate-700 dark:text-slate-200">
                {zipFile ? zipFile.name : '拖拽或点击选择 Hydro 标准 .zip 题包'}
              </div>
              <div className="mt-1 text-[11px] text-slate-400 font-mono">
                problem.yaml + problem_zh.md + testdata/config.yaml
              </div>
            </div>

            <div className="flex items-center justify-between gap-3">
              {importError ? (
                <span className="text-red-600 dark:text-red-400 font-medium">{importError}</span>
              ) : (
                <span />
              )}
              <button
                type="button"
                disabled={!zipFile || importing}
                onClick={handleHydroImport}
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-40 text-white font-semibold"
              >
                {importing ? '解析导入中...' : '开始导入'}
              </button>
            </div>

            {importResult && (
              <div className="rounded-lg border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50/50 dark:bg-emerald-950/20 p-4 space-y-2">
                <div className="flex items-center gap-1.5 font-semibold text-emerald-700 dark:text-emerald-300">
                  <CheckCircle2 className="w-4 h-4" />
                  成功导入 {importResult.imported_count} 题
                </div>
                <div className="divide-y divide-emerald-200/50 dark:divide-emerald-900/50 max-h-48 overflow-y-auto">
                  {importResult.problems.map((p) => (
                    <div key={p.id} className="py-1.5 flex items-center justify-between gap-2">
                      <span className="truncate">
                        <span className="font-mono text-slate-500 mr-2">{p.pid}</span>
                        <strong>{p.title}</strong>
                      </span>
                      <span className="text-slate-500 tabular-nums shrink-0">
                        {p.kind} · {p.testcase_count} 测试点
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};

export default ConsoleAiPage;
