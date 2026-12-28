import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Check,
  Code2,
  Copy,
  Loader2,
  Lock,
  Search,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { TemplateCheatsheetItem } from '@/types/api';
import { highlightCppLine } from '@/lib/cppHighlight';

interface TemplateCheatsheetDrawerProps {
  open: boolean;
  initialNodeCode?: string | null;
  initialPhase?: number | null;
  initialQuery?: string;
  onClose: () => void;
}

const PHASE_PLACEHOLDERS: Record<number, string> = {
  0: '搜 cin / cout / if / for / 循环 / 字符串...',
  1: '搜 函数 / 排序 / sort / 结构体 / 递归 / 模拟...',
  2: '搜 二分 / 前缀和 / 贪心 / BFS / DFS / 背包...',
  3: '搜 dijkstra / 并查集 / 树形 DP / KMP / 最短路...',
  4: '搜 线段树 / 树状数组 / LCA / Tarjan / 状态压缩...',
  5: '搜 线段树 / 网络流 / 字符串自动机 / 树链剖分...',
};

export const TemplateCheatsheetDrawer: React.FC<TemplateCheatsheetDrawerProps> = ({
  open,
  initialNodeCode,
  initialPhase = null,
  initialQuery = '',
  onClose,
}) => {
  const [templates, setTemplates] = useState<TemplateCheatsheetItem[]>([]);
  const [categories, setCategories] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [examLocked, setExamLocked] = useState(false);

  const [query, setQuery] = useState(initialQuery);
  const [phaseFilter, setPhaseFilter] = useState<number | null>(initialPhase);
  const [categoryFilter, setCategoryFilter] = useState<string>('');
  const [selectedCode, setSelectedCode] = useState<string | null>(initialNodeCode || null);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    if (initialQuery) setQuery(initialQuery);
    if (initialNodeCode) setSelectedCode(initialNodeCode);
    setPhaseFilter(initialPhase ?? null);
    setCategoryFilter('');
    const timer = window.setTimeout(() => searchRef.current?.focus(), 60);
    return () => window.clearTimeout(timer);
  }, [open, initialNodeCode, initialPhase, initialQuery]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  // Always revalidate with server on open so active-exam 403 EXAM_LOCKED can never be bypassed
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setExamLocked(false);
    setTemplates([]);
    setCategories([]);
    api
      .getTemplateCheatsheet()
      .then((res) => {
        if (cancelled) return;
        const list = res.items || res.templates || [];
        const cats =
          res.categories && res.categories.length > 0
            ? res.categories
            : Array.from(new Set(list.map((t) => t.category).filter(Boolean)));
        setTemplates(list);
        setCategories(cats);
      })
      .catch((err) => {
        if (cancelled) return;
        setTemplates([]);
        setCategories([]);
        if (err instanceof ApiError && (err.status === 403 || err.code === 'EXAM_LOCKED')) {
          setExamLocked(true);
          setError(err.message || '考试进行中，模板速查手册已锁定禁用');
        } else {
          setError(err instanceof ApiError ? err.message : '加载模板速查手册失败');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const tokens = q ? q.split(/\s+/).filter(Boolean) : [];
    return templates.filter((item) => {
      if (phaseFilter !== null && item.phase !== phaseFilter) return false;
      if (categoryFilter && item.category !== categoryFilter) return false;
      if (tokens.length === 0) return true;
      const haystack = [
        item.title,
        item.node_code,
        item.category,
        ...(item.keywords || []),
        item.when_to_use,
        item.pitfall_one_liner,
        item.code,
      ]
        .join(' ')
        .toLowerCase();
      return tokens.every((tok) => haystack.includes(tok));
    });
  }, [templates, query, phaseFilter, categoryFilter]);

  const activeTemplate = useMemo(() => {
    if (filtered.length === 0) return null;
    if (selectedCode) {
      const hit = filtered.find((t) => t.node_code === selectedCode);
      if (hit) return hit;
    }
    return filtered[0];
  }, [filtered, selectedCode]);

  const handleCopy = async (item: TemplateCheatsheetItem) => {
    try {
      await navigator.clipboard.writeText(item.code);
      setCopiedCode(item.node_code);
      window.setTimeout(() => {
        setCopiedCode((prev) => (prev === item.node_code ? null : prev));
      }, 1600);
    } catch {
      // fallback textarea copy
      const ta = document.createElement('textarea');
      ta.value = item.code;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      setCopiedCode(item.node_code);
      window.setTimeout(() => {
        setCopiedCode((prev) => (prev === item.node_code ? null : prev));
      }, 1600);
    }
  };

  if (!open) return null;

  const codeLines = activeTemplate ? activeTemplate.code.replace(/\r\n/g, '\n').split('\n') : [];

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-950/55 backdrop-blur-[2px] flex justify-end"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="C++17 算法与语法模板速查手册"
    >
      <div
        data-testid="template-cheatsheet-drawer"
        className="w-full max-w-[1160px] h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Search + Filter Bar */}
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50/75 dark:bg-slate-900/90 space-y-3 shrink-0">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-lg bg-slate-900 dark:bg-blue-600 text-white flex items-center justify-center shrink-0">
                <Code2 className="w-4 h-4" />
              </div>
              <div>
                <h2 className="text-base font-bold text-slate-900 dark:text-white leading-tight">
                  全站 C++17 模板速查手册
                </h2>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  覆盖 68 节标准模板 · 支持中英文关键词秒搜与一键复制
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2.5 flex-1 max-w-md justify-end">
              <div className="relative flex-1">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  ref={searchRef}
                  data-testid="template-search-input"
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={
                    phaseFilter !== null
                      ? PHASE_PLACEHOLDERS[phaseFilter] || '搜关键词或代码片段...'
                      : '搜 cin / 二分 / dijkstra / 线段树 / 背包...'
                  }
                  className="w-full h-9 pl-9 pr-8 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery('')}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                    aria-label="清空搜索"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              <button
                type="button"
                onClick={onClose}
                className="p-1.5 rounded-lg hover:bg-slate-200/70 dark:hover:bg-slate-800 text-slate-500 dark:text-slate-400"
                aria-label="关闭"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Phase + Category Filter Pills */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setPhaseFilter(null)}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold transition-colors ${
                  phaseFilter === null
                    ? 'bg-blue-600 text-white'
                    : 'bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-slate-900'
                }`}
              >
                全部阶段
              </button>
              {[0, 1, 2, 3, 4, 5].map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => setPhaseFilter((prev) => (prev === p ? null : p))}
                  className={`px-2.5 py-1 rounded-md font-mono text-xs font-semibold transition-colors ${
                    phaseFilter === p
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-slate-900'
                  }`}
                >
                  P{p}
                </button>
              ))}

              {categories.length > 0 && (
                <>
                  <span className="h-4 w-px bg-slate-300 dark:bg-slate-700 mx-1" />
                  {categories.map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setCategoryFilter((prev) => (prev === cat ? '' : cat))}
                      className={`px-2.5 py-1 rounded-md text-xs font-medium transition-colors ${
                        categoryFilter === cat
                          ? 'bg-slate-900 dark:bg-sky-500 text-white dark:text-slate-950 font-semibold'
                          : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-blue-400'
                      }`}
                    >
                      {cat}
                    </button>
                  ))}
                </>
              )}
            </div>

            <span className="text-[11px] font-mono text-slate-400 tabular-nums shrink-0">
              命中 {filtered.length} / {templates.length}
            </span>
          </div>
        </div>

        {/* Split Body: Left Index List + Right Highlighted C++17 Template Detail */}
        {loading ? (
          <div className="flex-1 flex items-center justify-center gap-2 text-sm text-slate-400">
            <Loader2 className="w-4 h-4 animate-spin" />
            正在加载 68 节标准模板库...
          </div>
        ) : error ? (
          <div className="p-6">
            <div
              data-testid={examLocked ? 'template-drawer-exam-locked' : 'template-drawer-error'}
              className={`rounded-xl border px-5 py-4 text-sm flex items-center gap-3 ${
                examLocked
                  ? 'bg-amber-50 dark:bg-amber-950/30 border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-200'
                  : 'bg-red-50 dark:bg-red-950/30 border-red-200 dark:border-red-900 text-red-600 dark:text-red-300'
              }`}
            >
              {examLocked && <Lock className="w-4 h-4 shrink-0" />}
              <span>{error}</span>
            </div>
          </div>
        ) : filtered.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-2 text-sm text-slate-400">
            <span>未找到匹配「{query}」的模板</span>
            <button
              type="button"
              onClick={() => {
                setQuery('');
                setPhaseFilter(null);
                setCategoryFilter('');
              }}
              className="text-xs font-semibold text-blue-600 dark:text-sky-400 hover:underline"
            >
              重置筛选
            </button>
          </div>
        ) : (
          <div className="flex-1 flex min-h-0 overflow-hidden">
            {/* Left Navigable Template List */}
            <aside className="w-72 sm:w-80 shrink-0 border-r border-slate-200 dark:border-slate-800 overflow-y-auto p-2.5 space-y-1 bg-slate-50/40 dark:bg-slate-950/30">
              {filtered.map((item) => {
                const isActive = activeTemplate?.node_code === item.node_code;
                return (
                  <button
                    key={item.node_code}
                    type="button"
                    data-testid={`template-item-${item.node_code}`}
                    onClick={() => setSelectedCode(item.node_code)}
                    className={`w-full text-left px-3 py-2.5 rounded-xl border transition-colors space-y-1 ${
                      isActive
                        ? 'bg-blue-50/90 dark:bg-blue-950/50 border-blue-300 dark:border-blue-800'
                        : 'bg-transparent border-transparent hover:bg-white dark:hover:bg-slate-900'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`text-xs font-bold truncate ${
                          isActive
                            ? 'text-blue-700 dark:text-sky-300'
                            : 'text-slate-800 dark:text-slate-100'
                        }`}
                      >
                        {item.title}
                      </span>
                      <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-200/80 dark:bg-slate-800 text-slate-600 dark:text-slate-300 shrink-0">
                        P{item.phase}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                      <span className="truncate">{item.category}</span>
                      <span className="font-mono text-[10px] shrink-0">{item.time_complexity}</span>
                    </div>
                  </button>
                );
              })}
            </aside>

            {/* Right Active C++17 Template Detail */}
            {activeTemplate && (
              <div className="flex-1 min-w-0 overflow-y-auto p-6 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-mono text-[11px] font-bold px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-sky-300">
                        Phase {activeTemplate.phase} · {activeTemplate.category}
                      </span>
                      <span className="font-mono text-xs text-slate-400">
                        {activeTemplate.node_code}
                      </span>
                    </div>
                    <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                      {activeTemplate.title}
                    </h3>
                  </div>

                  <button
                    type="button"
                    data-testid="template-copy-btn"
                    onClick={() => void handleCopy(activeTemplate)}
                    className={`h-9 px-4 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 shrink-0 transition-colors ${
                      copiedCode === activeTemplate.node_code
                        ? 'bg-emerald-600 text-white'
                        : 'bg-blue-600 hover:bg-blue-700 text-white'
                    }`}
                  >
                    {copiedCode === activeTemplate.node_code ? (
                      <>
                        <Check className="w-3.5 h-3.5" />
                        已复制 C++17 模板
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        一键复制模板
                      </>
                    )}
                  </button>
                </div>

                {/* Metadata Strip: When to Use + Complexities */}
                <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
                  <div className="md:col-span-8 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 px-4 py-3 flex items-start gap-2.5">
                    <BookOpen className="w-4 h-4 text-blue-600 dark:text-sky-400 shrink-0 mt-0.5" />
                    <div className="text-xs leading-relaxed text-slate-700 dark:text-slate-200">
                      <span className="font-semibold text-slate-900 dark:text-white mr-1.5">
                        适用场景：
                      </span>
                      {activeTemplate.when_to_use}
                    </div>
                  </div>
                  <div className="md:col-span-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 px-4 py-3 flex items-center justify-around gap-2 font-mono text-xs">
                    <div>
                      <div className="text-[10px] font-sans text-slate-400">时间复杂度</div>
                      <div className="font-bold text-slate-800 dark:text-slate-100">
                        {activeTemplate.time_complexity}
                      </div>
                    </div>
                    <div className="h-6 w-px bg-slate-200 dark:bg-slate-800" />
                    <div>
                      <div className="text-[10px] font-sans text-slate-400">空间复杂度</div>
                      <div className="font-bold text-slate-800 dark:text-slate-100">
                        {activeTemplate.space_complexity}
                      </div>
                    </div>
                  </div>
                </div>

                {/* 1-Line Exam Guardrail */}
                {activeTemplate.pitfall_one_liner && (
                  <div className="rounded-xl border border-amber-200/90 dark:border-amber-800/70 bg-amber-50/70 dark:bg-amber-950/25 px-4 py-2.5 flex items-center gap-2.5 text-xs text-amber-900 dark:text-amber-200">
                    <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
                    <span className="font-semibold shrink-0">考场红线：</span>
                    <span>{activeTemplate.pitfall_one_liner}</span>
                  </div>
                )}

                {/* Highlighted C++17 Code Card */}
                <div className="rounded-2xl bg-[#0B1220] border border-slate-800 overflow-hidden shadow-card">
                  <div className="px-4 py-2 border-b border-slate-800 flex items-center justify-between text-[11px] font-mono text-slate-400">
                    <span>C++17 标准核心模板 · {activeTemplate.node_code}.cpp</span>
                    <span>{codeLines.length} 行</span>
                  </div>
                  <div className="py-4 font-mono text-[13.5px] leading-[1.68] overflow-x-auto">
                    {codeLines.map((line, idx) => (
                      <div key={idx} className="px-4 flex items-start gap-4 hover:bg-slate-800/40">
                        <span className="w-6 text-right select-none shrink-0 text-slate-600 tabular-nums">
                          {idx + 1}
                        </span>
                        <span className="whitespace-pre text-slate-100 flex-1">
                          {highlightCppLine(line)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Searchable Keywords Chips */}
                {activeTemplate.keywords && activeTemplate.keywords.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 pt-1">
                    {activeTemplate.keywords.map((kw, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => setQuery(kw)}
                        className="px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 hover:bg-blue-50 dark:hover:bg-blue-950/50 text-[11px] font-mono text-slate-500 dark:text-slate-400 hover:text-blue-600 dark:hover:text-sky-300"
                      >
                        #{kw}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default TemplateCheatsheetDrawer;
