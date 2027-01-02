import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useAuthStore } from '@/stores/authStore';
import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { Lock, Quote, RotateCcw, Send, Sparkles, X } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { AiSessionMessage } from '@/types/api';
import { useAiTutorStore, type AiActionHint } from '@/stores/aiTutorStore';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

interface AiTutorDrawerProps {
  open: boolean;
  onClose: () => void;
  problemId?: string | null;
  lessonId?: string | null;
  code?: string | null;
  promptDraft?: string | null;
  lastVerdict?: string | null;
  contextLabel?: string | null;
  /** When true, renders as fixed right-side docked panel (used inside StudentShell) */
  docked?: boolean;
}

const STRATEGY_FALLBACK_LABELS: Record<string, string> = {
  explain: '详解',
  debug: '找错',
  hint: '启发',
  step_by_step: '分步',
};

// Snapshot a short excerpt. Don't follow later edits in the student's editor.
function excerpt(source: string) {
  return source
    .replace(/"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/g,
      token => token.startsWith('/') ? ' ' + '\n'.repeat(token.split('\n').length - 1) : token)
    .replace(/[ \t]+\n/g, '\n').trim().split('\n').slice(0, 12).join('\n').slice(0, 1200);
}

const QUICK_QUESTION_CHIPS = [
  '这段代码是怎么运行的？',
  '帮我看看哪写错了',
  '举个生活例子',
];
const HOME_QUESTION_CHIPS = [
  '我最近老错哪类题？',
  '今天时间紧，先学哪节合适？',
  '帮我看看下一步怎么安排',
];
const TEST_REPORT_CHIPS = [
  '刚才错的那题怎么想？',
  '用简单例子讲讲这题',
  '接下来先补哪一块最划算？',
];

export const AiTutorDrawer: React.FC<AiTutorDrawerProps> = ({
  open,
  onClose,
  problemId,
  lessonId,
  code,
  promptDraft,
  lastVerdict,
  contextLabel,
  docked = false,
}) => {
  const isOi = useWorkspaceStore(s => s.competition === 'oi');
  const student = useAuthStore((s) => s.user?.role === 'student');
  const pendingPrompt = useAiTutorStore((s) => s.pendingPrompt);
  const clearPendingPrompt = useAiTutorStore((s) => s.clearPendingPrompt);
  const location = useLocation();
  const activeChips =
    problemId || lessonId
      ? QUICK_QUESTION_CHIPS
      : location.pathname.startsWith('/student/test')
      ? TEST_REPORT_CHIPS
      : HOME_QUESTION_CHIPS;

  const manualShare = student && isOi;
  const [snippet, setSnippet] = useState<string | null>(null);
  const [quote, setQuote] = useState<{ text: string; action?: AiActionHint | null } | null>(null);
  const clearAttachments = useCallback(() => {
    setSnippet(null);
    setQuote(null);
  }, []);
  useEffect(() => {
    if (!open) clearAttachments();
  }, [open, clearAttachments]);
  const [input, setInput] = useState('');
  const [messages, setMessages] = useState<AiSessionMessage[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [detectedApproach, setDetectedApproach] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [examLocked, setExamLocked] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const handledPromptIdRef = useRef<number>(0);

  // Reset local chat view when switching lesson/problem context
  useEffect(() => {
    setMessages([]);
    setSessionId(null);
    setDetectedApproach(null);
    setError(null);
    setInput('');
    clearAttachments();
  }, [problemId, lessonId, clearAttachments]);

  // Load exam lock state + persisted multi-turn history for active lesson or problem
  useEffect(() => {
    if (!open) return;
    let active = true;
    api
      .getAiQuota()
      .then((q) => {
        if (!active) return;
        setExamLocked(q.locked_by_exam);
      })
      .catch(() => {});

    if (problemId || lessonId) {
      api
        .getAiSessions({
          problem_id: problemId || undefined,
          lesson_id: !problemId ? lessonId || undefined : undefined,
        })
        .then((res) => {
          if (!active) return;
          const latest = res.sessions?.[0];
          if (latest) {
            setSessionId((prev) => prev || latest.id);
            setMessages((prev) => {
              const hist = latest.messages || [];
              if (prev.length === 0) return hist;
              // Preserve any in-flight Highlight-to-Ask message appended while sessions loaded
              return prev;
            });
          } else {
            setMessages((prev) => (prev.length > 0 ? prev : []));
          }
        })
        .catch(() => {});
    }

    const focusTimer = window.setTimeout(() => inputRef.current?.focus(), 80);
    return () => {
      active = false;
      window.clearTimeout(focusTimer);
    };
  }, [open, problemId, lessonId]);

  const sendMessage = useCallback(
    async (
      rawText: string,
      opts?: { selectedText?: string | null; actionHint?: AiActionHint | null }
    ) => {
      const text = rawText.trim();
      if (!text || sending || examLocked) return;

      setError(null);
      setInput('');
      const selected = manualShare ? quote?.text.trim() || null : opts?.selectedText ?? null;
      const sharedCode = manualShare ? snippet?.trim() || null : code ?? null;
      clearAttachments();
      const userMsg: AiSessionMessage = {
        role: 'user',
        content: text,
        selected_text: selected,
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, userMsg]);
      setSending(true);

      try {
        const res = await api.askTutor({
          problem_id: problemId ?? null,
          lesson_id: lessonId ?? null,
          level: 'auto',
          message: text,
          selected_text: selected,
          action_hint: manualShare ? (selected ? quote?.action ?? null : null) : opts?.actionHint ?? null,
          code: sharedCode,
          prompt_draft: manualShare ? null : promptDraft ?? null,
          last_verdict: lastVerdict ?? null,
          session_id: sessionId,
        });
        setSessionId(res.session_id);
        if (res.detected_approach) {
          setDetectedApproach(res.detected_approach);
        }
        const label =
          res.strategy_label ||
          (res.strategy_used ? STRATEGY_FALLBACK_LABELS[res.strategy_used] : undefined);
        setMessages((prev) => [
          ...prev,
          {
            role: 'assistant',
            strategy_used: res.strategy_used,
            strategy_label: label,
            content: res.reply,
            created_at: new Date().toISOString(),
          },
        ]);
      } catch (err) {
        if (err instanceof ApiError && (err.code === 'EXAM_LOCKED' || err.status === 403)) {
          setExamLocked(true);
          setError('模考进行中，AI 提示已锁定');
        } else if (err instanceof ApiError) {
          setError(err.message);
        } else {
          setError('请求失败，请重试');
        }
      } finally {
        setSending(false);
      }
    },
    [sending, examLocked, problemId, lessonId, manualShare, snippet, quote, clearAttachments, code, promptDraft, lastVerdict, sessionId]
  );

  // A student can check the selected words, remove them or edit the question before sending.
  useEffect(() => {
    if (!open || !pendingPrompt) return;
    if (handledPromptIdRef.current === pendingPrompt.id) return;
    handledPromptIdRef.current = pendingPrompt.id;
    const promptToSend = pendingPrompt;
    clearPendingPrompt(promptToSend.id);
    if (manualShare) {
      setInput(promptToSend.message);
      setSnippet(null);
      setQuote({ text: (promptToSend.selectedText || '').slice(0, 1500), action: promptToSend.actionHint });
      return;
    }
    void sendMessage(promptToSend.message, {
      selectedText: promptToSend.selectedText,
      actionHint: promptToSend.actionHint,
    });
  }, [open, pendingPrompt, manualShare, clearPendingPrompt, sendMessage]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  useEffect(() => {
    if (!open || !docked) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, docked, onClose]);

  if (!open) return null;

  const handleSend = async (e?: React.FormEvent) => {
    e?.preventDefault();
    await sendMessage(input);
  };

  const handleNewChat = () => {
    clearAttachments();
    setInput('');
    setMessages([]);
    setSessionId(null);
    setDetectedApproach(null);
    setError(null);
  };

  const containerCls = docked
    ? 'fixed top-14 right-0 bottom-0 z-40 w-[380px] max-w-[92vw] border-l border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl flex flex-col'
    : 'w-[360px] shrink-0 h-full border-l border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col';

  return (
    <aside data-testid="ai-tutor-drawer" className={containerCls}>
      {/* Calm Minimal Header */}
      <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 shrink-0">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-blue-600 dark:text-sky-400 shrink-0" />
            <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              AI 提示
            </span>
            {(manualShare ? snippet?.trim() : code) && (
              <span
                data-testid="ai-code-synced-badge"
                className="px-1.5 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-[10px] font-medium"
                title="下一次提问会附上这段代码"
              >
                附上代码
              </span>
            )}
          </div>
          {(contextLabel || detectedApproach) && (
            <div className="text-[11px] text-slate-400 truncate mt-0.5">
              {detectedApproach ? `可能用到的方法：${detectedApproach}` : contextLabel}
            </div>
          )}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {messages.length > 0 && (
            <button
              type="button"
              onClick={handleNewChat}
              className="p-1.5 rounded-md text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
              title="开启新对话"
              aria-label="开启新对话"
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-md text-slate-400 hover:text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
            title="收起 (Alt+A)"
            aria-label="关闭"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-3.5 py-3 space-y-3">
        {examLocked ? (
          <div className="h-full flex flex-col items-center justify-center text-center text-slate-400 gap-2">
            <Lock className="w-6 h-6" />
            <span className="text-xs">模考中已锁定 AI 提示</span>
          </div>
        ) : messages.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center gap-3 px-2 text-center">
            <div className="text-xs text-slate-500 dark:text-slate-400">
              {problemId || lessonId
                ? '说说哪一步卡住了，或者直接选中讲义里的一句话来问。'
                : '我能看到你最近的学习进度和薄弱点，想问什么直接说就行。'}
            </div>
            <div className="flex flex-wrap justify-center gap-2">
              {activeChips.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  data-testid="ai-tutor-quick-chip"
                  disabled={sending}
                  onClick={() => manualShare && (snippet !== null || quote) ? setInput(chip) : void sendMessage(chip)}
                  className="px-3 py-1.5 rounded-full border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/80 hover:border-blue-400 hover:text-blue-600 dark:hover:text-blue-400 text-xs text-slate-700 dark:text-slate-200 transition-colors"
                >
                  {chip}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m, idx) => {
            const quietStrategy =
              m.strategy_label ||
              (m.strategy_used ? STRATEGY_FALLBACK_LABELS[m.strategy_used] : undefined);
            return (
              <div
                key={idx}
                className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}
              >
                {m.role === 'user' && m.selected_text && (
                  <div className="max-w-[92%] mb-1 px-2.5 py-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 border-l-2 border-blue-500 text-[11px] text-slate-500 dark:text-slate-300 flex items-start gap-1.5">
                    <Quote className="w-3 h-3 text-blue-500 shrink-0 mt-0.5" />
                    <span className="line-clamp-2">{m.selected_text}</span>
                  </div>
                )}
                <div
                  className={`max-w-[92%] rounded-xl px-3 py-2 text-sm ${
                    m.role === 'user'
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-50 dark:bg-slate-800/80 border border-slate-200/80 dark:border-slate-700 text-slate-800 dark:text-slate-100'
                  }`}
                >
                  {m.role === 'assistant' ? (
                    <Suspense fallback={<div className="text-xs">...</div>}>
                      <MarkdownRenderer
                        content={m.content}
                        className="text-[13px] leading-relaxed"
                        enableSelectionAsk={false}
                      />
                    </Suspense>
                  ) : (
                    <div className="whitespace-pre-wrap leading-relaxed text-[13px]">
                      {m.content}
                    </div>
                  )}
                </div>
                {m.role === 'assistant' && quietStrategy && (
                  <span
                    data-testid="ai-strategy-pill"
                    className="mt-1 px-1.5 py-0.5 rounded text-[10px] text-slate-400 dark:text-slate-500"
                  >
                    {quietStrategy}
                  </span>
                )}
              </div>
            );
          })
        )}
        {sending && (
          <div className="flex items-center gap-1.5 text-xs text-slate-400 px-1">
            <span className="w-1.5 h-1.5 rounded-full bg-blue-500 animate-pulse" />
            思考中...
          </div>
        )}
        {error && (
          <div className="text-xs text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950/40 px-3 py-2 rounded-lg">
            {error}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {docked && student && isOi && !examLocked && !promptDraft && (error || messages.filter(m => m.role === 'assistant').length >= 2) && (
        <button type="button" className="px-4 py-2 text-sm text-blue-700 dark:text-sky-300" onClick={() => {
          onClose();
          window.dispatchEvent(new CustomEvent('student:ask-teacher'));
        }}>还是没想明白？问问班里的老师</button>
      )}
      {manualShare && !examLocked && (code || quote || snippet !== null) && (
        <div className="max-h-[40vh] shrink-0 space-y-2 overflow-y-auto px-4 pb-2 text-sm">
          {code && <label className="flex items-center gap-2">
            <input type="checkbox" checked={snippet !== null} disabled={sending}
              onChange={e => setSnippet(e.target.checked ? excerpt(code) : null)} />
            这次附上一小段代码
          </label>}
          {snippet !== null && (
            <label className="block">
              可以改掉或换掉下面这段代码。只留下要问的几行。
              <textarea aria-label="准备发送的代码" spellCheck={false} rows={4} maxLength={1200}
                className="mt-1 w-full rounded-lg border bg-transparent p-2 font-mono text-xs dark:border-slate-700"
                value={snippet} onChange={e => setSnippet(e.target.value)} />
            </label>
          )}
          {quote && <div>
            <button type="button" className="float-right text-blue-700 dark:text-sky-300"
              onClick={() => setQuote(null)}>移除选段</button>
            <label>选中的内容
              <textarea aria-label="准备发送的选段" rows={2} maxLength={1500}
                className="mt-1 w-full rounded-lg border bg-transparent p-2 dark:border-slate-700"
                value={quote.text} onChange={e => setQuote({ ...quote, text: e.target.value })} />
            </label>
          </div>}
          {(quote || snippet !== null) && <p className="text-xs leading-5 text-slate-600 dark:text-slate-300">
            按发送后，AI 会看到上面的片段和你的问题。先删掉姓名、学校和联系方式。
          </p>}
        </div>
      )}
      {/* Input */}
      <form
        onSubmit={handleSend}
        className="p-3 border-t border-slate-200 dark:border-slate-800 flex items-center gap-2 shrink-0"
      >
        <input
          ref={inputRef}
          type="text"
          disabled={examLocked || sending}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="写下你没想明白的地方"
          className="min-w-0 flex-1 h-9 px-3 text-sm rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100 focus:outline-none focus:border-blue-500 focus:bg-white dark:focus:bg-slate-900 disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={examLocked || sending || !input.trim()}
          className="h-9 w-9 shrink-0 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-40 text-white flex items-center justify-center transition-colors"
          aria-label="发送"
        >
          <Send className="w-4 h-4" />
        </button>
      </form>
    </aside>
  );
};

export default AiTutorDrawer;
