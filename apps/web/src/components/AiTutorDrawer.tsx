import React, { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Lock, Send, Sparkles, X } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { AiSessionMessage } from '@/types/api';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

interface AiTutorDrawerProps {
  open: boolean;
  onClose: () => void;
  problemId?: string | null;
  lessonId?: string | null;
  code?: string | null;
  promptDraft?: string | null;
  lastVerdict?: string | null;
}

const LEVELS: Array<{ key: 'L1' | 'L2' | 'L3'; label: string }> = [
  { key: 'L1', label: '给点提示' },
  { key: 'L2', label: '帮我找错' },
  { key: 'L3', label: '讲讲步骤' },
];

const LEVEL_LABEL_MAP: Record<'L1' | 'L2' | 'L3', string> = {
  L1: '给点提示',
  L2: '帮我找错',
  L3: '讲讲步骤',
};

const QUICK_QUESTION_CHIPS = [
  '这段代码啥意思？',
  '帮我看看哪写错了',
  '举个生活例子',
];

export const AiTutorDrawer: React.FC<AiTutorDrawerProps> = ({
  open,
  onClose,
  problemId,
  lessonId,
  code,
  promptDraft,
  lastVerdict,
}) => {
  const [level, setLevel] = useState<'L1' | 'L2' | 'L3'>('L1');
  const [input, setInput] = useState('');
  const [messages, setMessages] = useState<AiSessionMessage[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [detectedApproach, setDetectedApproach] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [examLocked, setExamLocked] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  // Reset conversation cleanly whenever the active lesson or problem changes
  useEffect(() => {
    setMessages([]);
    setSessionId(null);
    setDetectedApproach(null);
    setError(null);
    setInput('');
  }, [problemId, lessonId]);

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

    if (problemId) {
      api
        .getAiSessions(problemId)
        .then((res) => {
          if (!active) return;
          const latest = res.sessions?.[0];
          if (latest) {
            setSessionId(latest.id);
            setMessages(latest.messages || []);
          } else {
            setSessionId(null);
            setMessages([]);
          }
        })
        .catch(() => {});
    }
    return () => {
      active = false;
    };
  }, [open, problemId, lessonId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  if (!open) return null;

  const sendMessage = async (rawText: string) => {
    const text = rawText.trim();
    if (!text || sending || examLocked) return;

    setError(null);
    setInput('');
    const userMsg: AiSessionMessage = {
      role: 'user',
      level,
      content: text,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setSending(true);

    try {
      const res = await api.askTutor({
        problem_id: problemId ?? null,
        lesson_id: lessonId ?? null,
        level,
        message: text,
        code: code ?? null,
        prompt_draft: promptDraft ?? null,
        last_verdict: lastVerdict ?? null,
        session_id: sessionId,
      });
      setSessionId(res.session_id);
      if (res.detected_approach) {
        setDetectedApproach(res.detected_approach);
      }
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          level: res.level,
          content: res.reply,
          created_at: new Date().toISOString(),
        },
      ]);
    } catch (err) {
      if (err instanceof ApiError && (err.code === 'EXAM_LOCKED' || err.status === 403)) {
        setExamLocked(true);
        setError('模考进行中，AI 助教已锁定');
      } else if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError('请求失败，请重试');
      }
    } finally {
      setSending(false);
    }
  };

  const handleSend = async (e?: React.FormEvent) => {
    e?.preventDefault();
    await sendMessage(input);
  };

  return (
    <aside
      data-testid="ai-tutor-drawer"
      className="w-[360px] shrink-0 h-full border-l border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col"
    >
      <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-blue-600 dark:text-blue-400" />
          <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            AI 助教
          </span>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="p-1 rounded-md text-slate-400 hover:text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800"
          aria-label="关闭"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Friendly 3-Step Guidance Selector */}
      <div className="px-3 py-2 border-b border-slate-100 dark:border-slate-800 space-y-1.5">
        <div className="grid grid-cols-3 gap-1 p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800">
          {LEVELS.map((lv) => (
            <button
              key={lv.key}
              type="button"
              data-testid={`ai-tutor-level-${lv.key}`}
              onClick={() => setLevel(lv.key)}
              className={`py-1.5 text-xs font-medium rounded-md transition-all ${
                level === lv.key
                  ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
              }`}
            >
              {lv.label}
            </button>
          ))}
        </div>
        {detectedApproach && (
          <div className="text-[11px] text-blue-600 dark:text-blue-400 truncate px-0.5">
            思路对齐：{detectedApproach}
          </div>
        )}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-3.5 py-3 space-y-3">
        {examLocked ? (
          <div className="h-full flex flex-col items-center justify-center text-center text-slate-400 gap-2">
            <Lock className="w-6 h-6" />
            <span className="text-xs">模考中已锁定 AI 助教</span>
          </div>
        ) : messages.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center gap-3 px-2">
            <div className="text-xs text-slate-400">点一下快捷提问，或直接输入问题</div>
            <div className="flex flex-wrap justify-center gap-2">
              {QUICK_QUESTION_CHIPS.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  data-testid="ai-tutor-quick-chip"
                  disabled={sending}
                  onClick={() => void sendMessage(chip)}
                  className="px-3 py-1.5 rounded-full border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/80 hover:border-blue-400 hover:text-blue-600 dark:hover:text-blue-400 text-xs text-slate-700 dark:text-slate-200 transition-colors"
                >
                  {chip}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m, idx) => (
            <div
              key={idx}
              className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}
            >
              <div
                className={`max-w-[92%] rounded-xl px-3 py-2 text-sm ${
                  m.role === 'user'
                    ? 'bg-blue-600 text-white'
                    : 'bg-slate-50 dark:bg-slate-800/80 border border-slate-200/80 dark:border-slate-700 text-slate-800 dark:text-slate-100'
                }`}
              >
                {m.role === 'assistant' ? (
                  <Suspense fallback={<div className="text-xs">...</div>}>
                    <MarkdownRenderer content={m.content} className="text-[13px] leading-relaxed" />
                  </Suspense>
                ) : (
                  <div className="whitespace-pre-wrap leading-relaxed text-[13px]">{m.content}</div>
                )}
              </div>
              {m.level && m.role === 'assistant' && (
                <span className="mt-1 text-[10px] text-slate-400">
                  {LEVEL_LABEL_MAP[m.level] || m.level}
                </span>
              )}
            </div>
          ))
        )}
        {sending && (
          <div className="flex items-center gap-1.5 text-xs text-slate-400 px-1">
            <span className="w-1.5 h-1.5 rounded-full bg-blue-500 animate-pulse" />
            思考中
          </div>
        )}
        {error && (
          <div className="text-xs text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950/40 px-3 py-2 rounded-lg">
            {error}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Input */}
      <form
        onSubmit={handleSend}
        className="p-3 border-t border-slate-200 dark:border-slate-800 flex items-center gap-2"
      >
        <input
          type="text"
          disabled={examLocked || sending}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="输入卡点或疑问..."
          className="flex-1 h-9 px-3 text-sm rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100 focus:outline-none focus:border-blue-500 focus:bg-white dark:focus:bg-slate-900 disabled:opacity-50"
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
