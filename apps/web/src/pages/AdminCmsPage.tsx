import React, { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Cpu,
  FileArchive,
  Network,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  Zap,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  AiProviderItem,
  HydroImportResponse,
  KnowledgeNodeWithMastery,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useAuthStore } from '@/stores/authStore';

type AdminTab = 'hydro' | 'graph' | 'llm' | 'providers';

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
    name: '通义千问 (DashScope)',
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

export const AdminCmsPage: React.FC = () => {
  const user = useAuthStore((s) => s.user);
  const tracks = useWorkspaceStore((s) => s.tracks);
  const isSuperAdmin = user?.role === 'super_admin';

  const [tab, setTab] = useState<AdminTab>('hydro');
  const [selectedTrack, setSelectedTrack] = useState('oi_csp_j');
  const [nodes, setNodes] = useState<KnowledgeNodeWithMastery[]>([]);

  // Hydro ZIP Import state
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [importNodeId, setImportNodeId] = useState('');
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<HydroImportResponse | null>(null);
  const [importError, setImportError] = useState<string | null>(null);

  // Node & Lesson state
  const [nodeCode, setNodeCode] = useState('');
  const [nodeTitle, setNodeTitle] = useState('');
  const [nodeCategory, setNodeCategory] = useState('核心考点');
  const [nodeDifficulty, setNodeDifficulty] = useState(2);
  const [lessonNodeId, setLessonNodeId] = useState('');
  const [lessonTitle, setLessonTitle] = useState('');
  const [lessonContent, setLessonContent] = useState('');
  const [lessonSlidesMd, setLessonSlidesMd] = useState('');
  const [lessonVideoUrl, setLessonVideoUrl] = useState('');
  const [lastCreatedLessonId, setLastCreatedLessonId] = useState<string | null>(null);
  const [cmsMsg, setCmsMsg] = useState<string | null>(null);

  // LLM Problem & Rubric Editor state
  const [probTrack, setProbTrack] = useState('llm_agent_innov');
  const [probNodes, setProbNodes] = useState<KnowledgeNodeWithMastery[]>([]);
  const [probNodeId, setProbNodeId] = useState('');
  const [probPid, setProbPid] = useState('L201');
  const [probSlug, setProbSlug] = useState('');
  const [probTitle, setProbTitle] = useState('');
  const [probKind, setProbKind] = useState<'llm_prompt' | 'llm_objective'>('llm_prompt');
  const [probContent, setProbContent] = useState('');
  const [probSpecJson, setProbSpecJson] = useState(
    JSON.stringify(
      {
        scenario: '设计结构化 JSON 信息抽取提示词',
        constraints: ['输出合法 JSON', '严禁臆造原文未提及信息'],
        sample_inputs: [{ name: '标准样例', input: '小明于 2026 年获得 CSP-J 一等奖' }],
        rule_assertions: [{ type: 'json_valid', name: '合法 JSON', score: 40 }],
        rubric: [
          { dimension: '结构清晰度', max_score: 30, criteria: '角色与约束明确' },
          { dimension: '边界稳健性', max_score: 30, criteria: '异常输入不幻觉' },
        ],
        starter_system_prompt: '',
        starter_user_prompt: '{{input}}',
      },
      null,
      2
    )
  );
  const [drafting, setDrafting] = useState(false);

  // AI Providers state
  const [providers, setProviders] = useState<AiProviderItem[]>([]);
  const [provName, setProvName] = useState('');
  const [provBaseUrl, setProvBaseUrl] = useState('');
  const [provModel, setProvModel] = useState('');
  const [provApiKey, setProvApiKey] = useState('');
  const [provPurpose, setProvPurpose] = useState<'general' | 'tutor' | 'judge' | 'authoring'>('tutor');
  const [provQuota, setProvQuota] = useState(50000);
  const [provTestResult, setProvTestResult] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!selectedTrack) return;
    api
      .getTrackGraph(selectedTrack)
      .then((res) => {
        const list = res.nodes || [];
        setNodes(list);
        setLessonNodeId((prev) =>
          list.some((n) => n.id === prev) ? prev : list[0]?.id || ''
        );
      })
      .catch(() => {
        setNodes([]);
        setLessonNodeId('');
      });
  }, [selectedTrack]);

  useEffect(() => {
    if (tab !== 'llm' || !probTrack) return;
    api
      .getTrackGraph(probTrack)
      .then((res) => {
        const list = res.nodes || [];
        setProbNodes(list);
        setProbNodeId((prev) =>
          list.some((n) => n.id === prev) ? prev : list[0]?.id || ''
        );
      })
      .catch(() => {
        setProbNodes([]);
        setProbNodeId('');
      });
  }, [tab, probTrack]);

  useEffect(() => {
    if (tab !== 'providers' || !isSuperAdmin) return;
    api
      .getAiProviders()
      .then(setProviders)
      .catch(() => {});
  }, [tab, isSuperAdmin]);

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
      setImportError(err instanceof ApiError ? err.message : '导入失败');
    } finally {
      setImporting(false);
    }
  };

  const handleCreateNode = async (e: React.FormEvent) => {
    e.preventDefault();
    setCmsMsg(null);
    try {
      await api.createNode({
        track_code: selectedTrack,
        code: nodeCode.trim(),
        title: nodeTitle.trim(),
        category: nodeCategory.trim(),
        difficulty: nodeDifficulty,
      });
      setNodeCode('');
      setNodeTitle('');
      const refreshed = await api.getTrackGraph(selectedTrack);
      setNodes(refreshed.nodes || []);
      setCmsMsg('节点已创建');
    } catch (err) {
      setCmsMsg(err instanceof ApiError ? err.message : '创建失败');
    }
  };

  const handleDeleteNode = async (id: string) => {
    setCmsMsg(null);
    try {
      await api.deleteNode(id);
      setNodes((prev) => {
        const remaining = prev.filter((n) => n.id !== id);
        if (lessonNodeId === id) setLessonNodeId(remaining[0]?.id || '');
        return remaining;
      });
      setCmsMsg('节点已删除');
    } catch (err) {
      setCmsMsg(err instanceof ApiError ? err.message : '删除节点失败');
    }
  };

  const handleCreateLesson = async (e: React.FormEvent) => {
    e.preventDefault();
    setCmsMsg(null);
    try {
      const created = await api.createLesson({
        node_id: lessonNodeId,
        title: lessonTitle.trim(),
        content_md: lessonContent,
        knowledge_md: lessonContent,
        slides_md: lessonSlidesMd,
        video_url: lessonVideoUrl.trim() || null,
        estimated_minutes: 45,
      });
      if (typeof created.id === 'string') {
        setLastCreatedLessonId(created.id);
      }
      setLessonTitle('');
      setLessonContent('');
      setLessonSlidesMd('');
      setLessonVideoUrl('');
      setCmsMsg('课件已保存');
    } catch (err) {
      setCmsMsg(err instanceof ApiError ? err.message : '保存失败');
    }
  };

  const handleBuildPptx = async (lessonId: string, file?: File) => {
    setCmsMsg(null);
    try {
      const res = await api.uploadLessonPptx(lessonId, file);
      setCmsMsg(`PPTX 已就绪 (${res.slide_count} 页)`);
    } catch (err) {
      setCmsMsg(err instanceof ApiError ? err.message : 'PPTX 生成/上传失败');
    }
  };

  const handleGenerateDraft = async () => {
    setDrafting(true);
    setCmsMsg(null);
    try {
      const draft = await api.generateAiDraft({
        mode: 'rubric',
        topic: probTitle.trim() || '结构化提示词工程',
        difficulty: 2,
      });
      if (draft.title && !probTitle) setProbTitle(draft.title);
      if (draft.content_md) setProbContent(draft.content_md);
      if (draft.eval_spec) setProbSpecJson(JSON.stringify(draft.eval_spec, null, 2));
      setCmsMsg(`已生成草稿 (${draft.mode})`);
    } catch (err) {
      setCmsMsg(err instanceof ApiError ? err.message : '生成失败');
    } finally {
      setDrafting(false);
    }
  };

  const handleCreateLlmProblem = async (e: React.FormEvent) => {
    e.preventDefault();
    setCmsMsg(null);
    try {
      const evalSpec = probSpecJson.trim() ? JSON.parse(probSpecJson) : {};
      await api.createProblem({
        track_code: probTrack,
        node_id: probNodeId,
        slug: probSlug.trim() || `llm-${Date.now()}`,
        pid: probPid.trim(),
        title: probTitle.trim(),
        competition: 'llm',
        kind: probKind,
        difficulty: 2,
        content_md: probContent,
        eval_spec: evalSpec,
      });
      setProbTitle('');
      setProbSlug('');
      setCmsMsg('题目已发布');
    } catch (err) {
      setCmsMsg(err instanceof Error ? err.message : '发布失败');
    }
  };

  const handleCreateProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    setCmsMsg(null);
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
        is_default: providers.length === 0,
      });
      setProviders((prev) => [...prev, created]);
      setProvName('');
      setProvBaseUrl('');
      setProvModel('');
      setProvApiKey('');
      setCmsMsg('模型通道已添加');
    } catch (err) {
      setCmsMsg(err instanceof ApiError ? err.message : '添加通道失败');
    }
  };

  const handleTestProvider = async (id: string) => {
    setProvTestResult((prev) => ({ ...prev, [id]: '测试中...' }));
    try {
      const res = await api.testAiProvider(id);
      setProvTestResult((prev) => ({
        ...prev,
        [id]: res.ok ? `OK · ${res.latency_ms}ms` : res.message,
      }));
    } catch (err) {
      setProvTestResult((prev) => ({
        ...prev,
        [id]: err instanceof Error ? err.message : '失败',
      }));
    }
  };

  const handleDeleteProvider = async (id: string) => {
    setCmsMsg(null);
    try {
      await api.deleteAiProvider(id);
      setProviders((prev) => prev.filter((p) => p.id !== id));
      setCmsMsg('模型通道已删除');
    } catch (err) {
      setCmsMsg(err instanceof ApiError ? err.message : '删除通道失败');
    }
  };

  return (
    <div className="max-w-[1320px] w-full mx-auto px-5 py-6 space-y-5">
      {/* Top Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex p-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs font-medium">
          <button
            type="button"
            onClick={() => setTab('hydro')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              tab === 'hydro'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <FileArchive className="w-3.5 h-3.5" />
            Hydro 题包导入
          </button>
          <button
            type="button"
            onClick={() => setTab('graph')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              tab === 'graph'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Network className="w-3.5 h-3.5" />
            图谱与课件
          </button>
          <button
            type="button"
            onClick={() => setTab('llm')}
            className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
              tab === 'llm'
                ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            LLM 题目与 Rubric
          </button>
          {isSuperAdmin && (
            <button
              type="button"
              onClick={() => setTab('providers')}
              className={`px-3.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition-all ${
                tab === 'providers'
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              <Cpu className="w-3.5 h-3.5" />
              AI 网关与配额
            </button>
          )}
        </div>

        {cmsMsg && (
          <span className="text-xs font-medium text-blue-600 dark:text-blue-400">
            {cmsMsg}
          </span>
        )}
      </div>

      {/* TAB 1: Hydro ZIP Batch Importer */}
      {tab === 'hydro' && (
        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-6 shadow-card space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div>
              <label className="block font-medium text-slate-500 mb-1">归属赛段</label>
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
              <label className="block font-medium text-slate-500 mb-1">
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
            className={`rounded-xl border-2 border-dashed py-12 px-6 text-center cursor-pointer transition-colors ${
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
            <Upload className="w-7 h-7 mx-auto text-slate-400 mb-2" />
            <div className="text-sm font-medium text-slate-700 dark:text-slate-200">
              {zipFile ? zipFile.name : '拖拽或点击上传 Hydro 标准 .zip 题包'}
            </div>
            <div className="mt-1 text-xs text-slate-400">
              支持单题包与批量多题包（problem.yaml + problem_zh.md + testdata/config.yaml）
            </div>
          </div>

          <div className="flex items-center justify-between">
            {importError ? (
              <span className="text-xs text-red-600">{importError}</span>
            ) : (
              <span />
            )}
            <button
              type="button"
              disabled={!zipFile || importing}
              onClick={handleHydroImport}
              className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-40 text-white text-xs font-semibold"
            >
              {importing ? '解析导入中...' : '开始导入'}
            </button>
          </div>

          {importResult && (
            <div className="rounded-lg border border-emerald-200 dark:border-emerald-800 bg-emerald-50/40 dark:bg-emerald-950/20 p-4 space-y-2 text-xs">
              <div className="flex items-center gap-1.5 font-semibold text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="w-4 h-4" />
                成功导入 {importResult.imported_count} 题
              </div>
              <div className="divide-y divide-emerald-200/50 dark:divide-emerald-900">
                {importResult.problems.map((p) => (
                  <div key={p.id} className="py-1.5 flex items-center justify-between">
                    <span>
                      <span className="font-mono text-slate-500 mr-2">{p.pid}</span>
                      <strong>{p.title}</strong>
                    </span>
                    <span className="text-slate-500 tabular-nums">
                      {p.kind} · {p.testcase_count} 测试点
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: Knowledge Nodes & Lessons */}
      {tab === 'graph' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 text-xs">
          <div className="lg:col-span-5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-slate-900 dark:text-white">
                知识节点
              </span>
              <select
                value={selectedTrack}
                onChange={(e) => setSelectedTrack(e.target.value)}
                className="h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              >
                {tracks.map((t) => (
                  <option key={t.code} value={t.code}>
                    {t.name}
                  </option>
                ))}
              </select>
            </div>

            <form onSubmit={handleCreateNode} className="grid grid-cols-2 gap-2">
              <input
                required
                value={nodeCode}
                onChange={(e) => setNodeCode(e.target.value)}
                placeholder="节点编码 (如 dp_knapsack)"
                className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              />
              <input
                required
                value={nodeTitle}
                onChange={(e) => setNodeTitle(e.target.value)}
                placeholder="节点名称"
                className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              />
              <input
                value={nodeCategory}
                onChange={(e) => setNodeCategory(e.target.value)}
                placeholder="分类"
                className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              />
              <div className="flex gap-2">
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={nodeDifficulty}
                  onChange={(e) => setNodeDifficulty(Number(e.target.value))}
                  className="w-16 h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
                <button
                  type="submit"
                  className="flex-1 h-8 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold"
                >
                  添加节点
                </button>
              </div>
            </form>

            <div className="divide-y divide-slate-100 dark:divide-slate-800 max-h-[380px] overflow-y-auto">
              {nodes.map((n) => (
                <div key={n.id} className="py-2 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-medium text-slate-800 dark:text-slate-100 truncate">
                      {n.title}
                    </div>
                    <div className="text-[11px] text-slate-400 font-mono">
                      {n.code} · {n.category} · L{n.difficulty}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDeleteNode(n.id)}
                    className="p-1 text-slate-400 hover:text-red-600"
                    aria-label="删除"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          <form
            onSubmit={handleCreateLesson}
            className="lg:col-span-7 rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-3"
          >
            <div className="text-sm font-semibold text-slate-900 dark:text-white">
              新建交互精学课件
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <select
                required
                value={lessonNodeId}
                onChange={(e) => setLessonNodeId(e.target.value)}
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              >
                <option value="">选择知识点</option>
                {nodes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.title}
                  </option>
                ))}
              </select>
              <input
                required
                value={lessonTitle}
                onChange={(e) => setLessonTitle(e.target.value)}
                placeholder="课件标题"
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              />
            </div>
            <input
              value={lessonVideoUrl}
              onChange={(e) => setLessonVideoUrl(e.target.value)}
              placeholder="微课视频 URL（可选）"
              className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
            />
            <textarea
              required
              rows={7}
              value={lessonContent}
              onChange={(e) => setLessonContent(e.target.value)}
              placeholder="# 课件 Markdown（支持 KaTeX 公式与代码块）"
              className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
            />
            <textarea
              rows={5}
              value={lessonSlidesMd}
              onChange={(e) => setLessonSlidesMd(e.target.value)}
              placeholder="PPT 幻灯片 Markdown（用 --- 分页，支持一键导出 .pptx）"
              className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              {lastCreatedLessonId ? (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleBuildPptx(lastCreatedLessonId)}
                    className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 font-medium"
                  >
                    从 Slides 生成 .pptx
                  </button>
                  <label className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 font-medium inline-flex items-center cursor-pointer">
                    上传 .pptx
                    <input
                      type="file"
                      accept=".pptx"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) handleBuildPptx(lastCreatedLessonId, f);
                      }}
                    />
                  </label>
                </div>
              ) : (
                <span />
              )}
              <button
                type="submit"
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold"
              >
                保存课件
              </button>
            </div>
          </form>
        </div>
      )}

      {/* TAB 3: LLM Problem & Rubric Editor */}
      {tab === 'llm' && (
        <form
          onSubmit={handleCreateLlmProblem}
          className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-6 shadow-card space-y-4 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-semibold text-slate-900 dark:text-white">
              创建 LLM 实操题 / Rubric 量表
            </span>
            <button
              type="button"
              disabled={drafting}
              onClick={handleGenerateDraft}
              className="h-8 px-3 rounded-lg border border-blue-200 dark:border-blue-800 bg-blue-50/70 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 font-semibold inline-flex items-center gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {drafting ? '生成中...' : 'AI 辅助出题'}
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <select
              value={probTrack}
              onChange={(e) => setProbTrack(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
            >
              {tracks
                .filter((t) => t.competition === 'llm')
                .map((t) => (
                  <option key={t.code} value={t.code}>
                    {t.name}
                  </option>
                ))}
            </select>
            <select
              required
              value={probNodeId}
              onChange={(e) => setProbNodeId(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
            >
              {probNodes.map((n) => (
                <option key={n.id} value={n.id}>
                  {n.title}
                </option>
              ))}
            </select>
            <select
              value={probKind}
              onChange={(e) => setProbKind(e.target.value as 'llm_prompt' | 'llm_objective')}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
            >
              <option value="llm_prompt">Prompt 实验题</option>
              <option value="llm_objective">AI 理论客观题</option>
            </select>
            <input
              required
              value={probPid}
              onChange={(e) => setProbPid(e.target.value)}
              placeholder="题号 (如 L201)"
              className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
            />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <input
              required
              value={probTitle}
              onChange={(e) => setProbTitle(e.target.value)}
              placeholder="题目标题"
              className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
            />
            <input
              value={probSlug}
              onChange={(e) => setProbSlug(e.target.value)}
              placeholder="URL Slug（可选）"
              className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div>
              <label className="block font-medium text-slate-500 mb-1">任务描述 (Markdown)</label>
              <textarea
                required
                rows={12}
                value={probContent}
                onChange={(e) => setProbContent(e.target.value)}
                className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-500 mb-1">
                Eval Spec &amp; Rubric (JSON)
              </label>
              <textarea
                rows={12}
                value={probSpecJson}
                onChange={(e) => setProbSpecJson(e.target.value)}
                className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono"
              />
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold"
            >
              发布题目
            </button>
          </div>
        </form>
      )}

      {/* TAB 4: AI Gateway Providers & Quota */}
      {tab === 'providers' && isSuperAdmin && (
        <div className="space-y-5 text-xs">
          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 font-semibold text-sm text-slate-900 dark:text-white">
              已配置模型通道
            </div>
            {providers.length === 0 ? (
              <div className="py-10 text-center text-slate-400">暂无配置</div>
            ) : (
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {providers.map((p) => (
                  <div
                    key={p.id}
                    className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-sm text-slate-900 dark:text-white">
                          {p.name}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono">
                          {p.model_name}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300">
                          {p.purpose}
                        </span>
                        {p.is_default && (
                          <span className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700">
                            默认
                          </span>
                        )}
                      </div>
                      <div className="text-slate-400 font-mono">
                        {p.base_url} · Key: {p.has_api_key ? p.api_key_masked : '未配置'} · 日限{' '}
                        {p.daily_token_limit_per_student.toLocaleString()} tokens
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {provTestResult[p.id] && (
                        <span className="text-slate-500 font-mono">{provTestResult[p.id]}</span>
                      )}
                      <button
                        type="button"
                        onClick={() => handleTestProvider(p.id)}
                        className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 inline-flex items-center gap-1 font-medium"
                      >
                        <Zap className="w-3.5 h-3.5 text-amber-500" />
                        连通测试
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteProvider(p.id)}
                        className="h-8 w-8 rounded-lg border border-slate-200 dark:border-slate-700 hover:text-red-600 flex items-center justify-center"
                        aria-label="删除"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form
            onSubmit={handleCreateProvider}
            className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-semibold text-slate-900 dark:text-white">
                新增 OpenAI 兼容模型通道
              </span>
              <div className="flex items-center gap-1.5">
                {Object.entries(PROVIDER_PRESETS).map(([k, v]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => {
                      setProvName(v.name);
                      setProvBaseUrl(v.base_url);
                      setProvModel(v.model_name);
                    }}
                    className="px-2.5 py-1 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-slate-600 dark:text-slate-300"
                  >
                    {v.name}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <input
                required
                value={provName}
                onChange={(e) => setProvName(e.target.value)}
                placeholder="显示名称"
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              />
              <input
                required
                value={provBaseUrl}
                onChange={(e) => setProvBaseUrl(e.target.value)}
                placeholder="Base URL (https://.../v1)"
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
              />
              <input
                required
                value={provModel}
                onChange={(e) => setProvModel(e.target.value)}
                placeholder="模型名 (如 deepseek-chat)"
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
              />
              <input
                type="password"
                value={provApiKey}
                onChange={(e) => setProvApiKey(e.target.value)}
                placeholder="API Key"
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
              />
              <select
                value={provPurpose}
                onChange={(e) =>
                  setProvPurpose(e.target.value as 'general' | 'tutor' | 'judge' | 'authoring')
                }
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
              >
                <option value="authoring">出题与多解法分析 (authoring)</option>
                <option value="tutor">日常启发伴学 (tutor)</option>
                <option value="judge">LLM 自动评测 (judge)</option>
                <option value="general">通用兜底 (general)</option>
              </select>
              <input
                type="number"
                min={1000}
                step={5000}
                value={provQuota}
                onChange={(e) => setProvQuota(Number(e.target.value))}
                placeholder="每生每日 Token 限额"
                className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 tabular-nums"
              />
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" />
                保存配置
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default AdminCmsPage;
