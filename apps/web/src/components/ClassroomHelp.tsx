import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { MessageCircle, X } from 'lucide-react';
import { api, ApiError, type ClassInbox } from '@/lib/api';
import { useAuthStore } from '@/stores/authStore';
import { useAiTutorStore } from '@/stores/aiTutorStore';
import { readerPreference } from '@/lib/studyGuide';
import type { AiTutorContextPayload } from '@/stores/aiTutorStore';

type Props = { teacher?: boolean; context?: AiTutorContextPayload };
const status = { waiting: '等老师回复', answered: '老师已回复', checking: '等你试一试', retry: '还需要练习', verified: '新题已独立做对' };
const action = 'rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50';
const input = 'block w-full rounded-lg border border-slate-300 bg-transparent p-3 text-sm leading-6 dark:border-slate-700';

export function ClassroomHelp({ teacher = false, context }: Props) {
  const user = useAuthStore(s => s.user);
  const location = useLocation();
  const [seen, setSeen] = useState(() => readerPreference(user, 'last-class-reply') || '');
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const [box, setBox] = useState<ClassInbox>();
  const [pendingContext, setPendingContext] = useState<AiTutorContextPayload>();
  const [diagCtx, setDiagCtx] = useState<Record<string, string> | null>(null);
  const setAiOpen = useAiTutorStore((s) => s.setOpen);
  const [message, setMessage] = useState('');
  const [room, setRoom] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [active, setActive] = useState('');
  const [reply, setReply] = useState('');
  const [notice, setNotice] = useState('');
  const [focusId, setFocusId] = useState('');
  const [opened, setOpened] = useState(false);
  const sequence = useRef(0);
  const load = useCallback(async () => {
    const token = ++sequence.current;
    try {
      const next = await api.classInbox();
      if (token !== sequence.current) return;
      setBox(next);
      setRoom((id) => next.classes.some((c) => c.id === id) ? id : next.classes[0]?.id || '');
    } catch (e) {
      if (token === sequence.current) {
        setBox(undefined);
        setError(e instanceof ApiError ? e.message : '暂时没能读到提问，请稍后再试。');
      }
    }
  }, []);
  useEffect(() => {
    setMessage('');
    setReply('');
    setActive('');
    void load();
    const refresh = () => { if (document.visibilityState === 'visible') void load(); };
    const timer = window.setInterval(refresh, 60000);
    window.addEventListener('focus', refresh);
    window.addEventListener('student:practice-submitted', refresh);
    return () => {
      ++sequence.current;
      clearInterval(timer);
      window.removeEventListener('focus', refresh);
      window.removeEventListener('student:practice-submitted', refresh);
    };
  }, [load, location.pathname, location.search]);
  const open = useCallback(() => {
    setPendingContext({
      lessonId: context?.lessonId, problemId: context?.problemId, contextLabel: context?.contextLabel,
    });
    setOpened(true);
    setNotice('');
    setError('');
    dialog.current?.showModal();
    void load();
  }, [load, context?.lessonId, context?.problemId, context?.contextLabel]);
  useEffect(() => {
    if (teacher) {
      const focus = (event: Event) => {
        const id = (event as CustomEvent<string>).detail;
        setFocusId(id);
        setActive(id);
        setReply('');
        open();
      };
      window.addEventListener('teacher:question', focus);
      return () => window.removeEventListener('teacher:question', focus);
    }
    const ask = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      if (typeof detail.question === 'string') setMessage(detail.question.slice(0, 500));
      if (detail.diagnosticContext && typeof detail.diagnosticContext === 'object') {
        setDiagCtx(detail.diagnosticContext);
      } else {
        setDiagCtx(null);
      }
      if (detail.problemId || detail.lessonId || detail.contextLabel) {
        setPendingContext({
          lessonId: detail.lessonId,
          problemId: detail.problemId,
          contextLabel: detail.contextLabel,
        });
      }
      setOpened(true);
      setNotice('');
      setError('');
      dialog.current?.showModal();
      void load();
    };
    window.addEventListener('student:ask-teacher', ask);
    return () => window.removeEventListener('student:ask-teacher', ask);
  }, [teacher, open, load]);
  const run = async (task: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await task();
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '没能确认是否送达。请先刷新记录，再决定是否重发。');
    } finally {
      setBusy(false);
    }
  };
  const items = box?.items ?? [];
  const attention = teacher ? 'waiting' : 'answered';
  const count = items.filter(i => i.state === attention && (teacher || i.updated_at > seen)).length;
  const ordered = [...items].sort((a,b) => Number(b.id === focusId) - Number(a.id === focusId) || Number(b.state === attention) - Number(a.state === attention));
  const topic = pendingContext?.lessonId || pendingContext?.problemId ? pendingContext.contextLabel : null;
  const title = teacher ? '课堂答疑' : '问老师';
  return (
    <>
      <button type="button" onClick={open} className="inline-flex items-center gap-1.5 rounded-lg px-2 py-2 text-[13px] font-semibold text-blue-700 hover:bg-blue-50 dark:text-sky-300 dark:hover:bg-slate-800">
        <MessageCircle className="h-4 w-4" aria-hidden="true" />{title}
        {count > 0 && <span className="rounded-full bg-blue-600 px-1.5 text-xs text-white">{count}</span>}
      </button>
      <dialog ref={dialog} aria-label={title} onClose={() => {
        setOpened(false);
        setFocusId('');
        setDiagCtx(null);
        const last = items.find(i => i.state === 'answered')?.updated_at;
        if (!teacher && last && last > seen) {
          readerPreference(user, 'last-class-reply', last);
          setSeen(last);
        }
      }}
        className="m-auto max-h-[85vh] w-[min(94vw,36rem)] overflow-y-auto rounded-2xl bg-white p-0 text-slate-900 backdrop:bg-slate-950/40 dark:bg-slate-900 dark:text-slate-100">
        {opened && <div className="space-y-4 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-bold">{title}</h2>
            <button type="button" onClick={() => dialog.current?.close()} aria-label="关闭答疑" className="rounded p-2"><X size={18} /></button>
          </div>
          {!box && !error && <p>正在读取…</p>}
          {!teacher && box && (box.classes.length ? (
            <form className="space-y-3" onSubmit={(e) => {
              e.preventDefault();
              void run(async () => {
                await api.askTeacher({
                  class_id: room,
                  text: message.trim(),
                  lesson_id: pendingContext?.lessonId,
                  problem_id: pendingContext?.problemId,
                  diagnostic_context: diagCtx,
                });
                setMessage('');
                setDiagCtx(null);
                setNotice('发给老师啦，老师回复后会直接提醒你。');
              });
            }}>
              <label className="block text-sm">发给哪个班的老师？
                <select className={input + ' mt-1 dark:bg-slate-900'} value={room} onChange={e => setRoom(e.target.value)} required>
                  {box.classes.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </label>
              {topic && <div className="text-sm text-slate-600 dark:text-slate-300">正在看：{topic}</div>}
              {diagCtx && (
                <div className="rounded-lg bg-blue-50/80 dark:bg-blue-950/40 border border-blue-200/80 dark:border-blue-800 px-3 py-2 text-xs text-blue-800 dark:text-sky-200 flex items-center justify-between gap-2">
                  <span>
                    已附带卡点记录：{[diagCtx.preset_name, diagCtx.node_title, diagCtx.verdict].filter(Boolean).join(' · ')}
                  </span>
                  <button type="button" onClick={() => setDiagCtx(null)} className="text-blue-600 dark:text-sky-300 hover:underline shrink-0">移除</button>
                </div>
              )}
              <label className="block text-sm">哪一步没想明白？
                <textarea className={input + ' mt-1'} value={message} onChange={e => setMessage(e.target.value)} rows={3} maxLength={500}
                  placeholder="比如：我手算出来是 3，程序却输出 6，已经检查过循环次数了。" />
              </label>
              <p className="text-xs leading-5 text-slate-500">老师能看到你的名字、题目和写的内容（不会乱附个人隐私），请别留手机号或微信号。</p>
              <button type="submit" className={action} disabled={busy || !room || !message.trim()}>发给老师</button>
            </form>
          ) : (
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/70 p-4 space-y-2.5 text-sm">
              <p className="text-slate-700 dark:text-slate-200 leading-relaxed">
                你现在是自学模式，没绑定班级也没关系——右侧「AI 提示」随时都在，它会一步步带着你理顺思路。
              </p>
              <button
                type="button"
                onClick={() => {
                  dialog.current?.close();
                  setAiOpen(true);
                }}
                className={action}
              >
                打开 AI 提示问一问
              </button>
            </div>
          ))}
          {notice && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-300">{notice}</p>}
          {error && <p role="alert" className="text-sm text-rose-600 dark:text-rose-300">{error}</p>}
          <div className="flex items-center justify-between border-t pt-3 text-sm dark:border-slate-700">
            <strong>{teacher ? '学生提问' : '我的提问'}</strong>
            <button type="button" disabled={busy} className="text-blue-600 dark:text-sky-300" onClick={() => { setError(''); void load(); }}>刷新</button>
          </div>
          {box && !items.length && <p className="text-sm text-slate-500">暂时没有提问。</p>}
          {ordered.map(q => (
            <article key={q.id} className="space-y-3 rounded-xl bg-slate-50 p-4 text-sm dark:bg-slate-800">
              <div className="flex flex-wrap justify-between gap-1 text-xs">
                <span>{q.class_name}{teacher && '　' + q.student}</span>
                <strong className="text-blue-700 dark:text-sky-300">{teacher && q.state === 'waiting' ? '待回复' : teacher && q.state === 'checking' ? '学生正在做题' : status[q.state]}</strong>
              </div>
              <h3 className="font-semibold">{q.topic}</h3>
              {q.diagnostic_context && (
                <div className="rounded-lg bg-white/80 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs text-slate-600 dark:text-slate-300">
                  来源：{[q.diagnostic_context.preset_name, q.diagnostic_context.node_title, q.diagnostic_context.verdict, q.diagnostic_context.summary].filter(Boolean).join(' · ')}
                </div>
              )}
              {q.messages.map((m,i) => (
                <p key={i} className="whitespace-pre-wrap break-words leading-6">
                  <strong>{m.role === 'coach' ? '老师' : teacher ? q.student : '我'}　</strong>{m.text}
                </p>
              ))}
              {active === q.id ? <form className="space-y-2" onSubmit={(e) => {
                e.preventDefault();
                void run(async () => {
                  await api.replyToQuestion(q.id, reply.trim());
                  if (teacher) window.dispatchEvent(new Event('classroom:answered'));
                  setActive(''); setReply(''); setNotice('回复已发送。');
                });
              }}>
                <textarea aria-label="回复内容" autoFocus rows={2} maxLength={500} className={input} value={reply} onChange={e => setReply(e.target.value)} />
                <button type="submit" className={action} disabled={!reply.trim() || busy}>发送</button>
              </form> : <div className="flex flex-wrap items-center gap-4">
                <button type="button" className="text-blue-600 dark:text-sky-300" onClick={() => { setActive(q.id); setReply(''); }}>{teacher ? '回复' : '再问一句'}</button>
                {!teacher && q.node_id && q.state !== 'waiting' && q.state !== 'verified' && (
                  <button type="button" className={action} disabled={busy} onClick={() => void run(async () => {
                    const next = await api.questionPractice(q.id);
                    dialog.current?.close();
                    navigate('/student/problems/' + encodeURIComponent(next.problem_id));
                  })}>{q.state === 'checking' ? '继续做题' : '自己做一道新题'}</button>
                )}
                {!teacher && q.node_id && (
                  <button type="button" className="text-blue-600 dark:text-sky-300" onClick={() => {
                    dialog.current?.close();
                    navigate('/student/learn?node=' + encodeURIComponent(q.node_id!) + '&tab=lecture');
                  }}>回到讲义</button>
                )}
              </div>}
            </article>
          ))}
        </div>}
      </dialog>
    </>
  );
}
