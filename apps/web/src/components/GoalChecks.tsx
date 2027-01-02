import { useEffect, useState } from 'react';
import { request, ApiError } from '@/lib/api';

interface Group {
  title: string;
  form: 'A' | 'B' | 'C' | null;
  questions: { id: string; prompt: string; choices: string[] }[];
  due?: string;
  last?: { form: string; correct: boolean[]; expected: string[]; explanations: string[]; review?: string };
}
type Check = { groups: Group[] };
const date = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: 'long', day: 'numeric' });

export function GoalChecks({ lesson, due }: { lesson: string; due: boolean }) {
  const [groups, setGroups] = useState<Group[]>([]);
  const [index, select] = useState(0);
  const [answers, fill] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [version, reload] = useState(0);
  const path = '/lessons/' + encodeURIComponent(lesson) + '/goals';
  const open = groups.some(g => g.form === 'C');
  useEffect(() => {
    let fresh = true;
    request<Check>(path).then(data => {
      if (!fresh) return;
      setGroups(data.groups);
      select(Math.max(0, data.groups.findIndex(g => g.form === 'C' || g.form === 'B')));
      setError('');
    }).catch(e => {
      if (fresh && !(e instanceof ApiError && ['EXAM_LOCKED', 'NO_GROUP'].includes(e.code))) setError('暂时打不开，稍后再试。');
    });
    return () => { fresh = false; };
  }, [path, version]);
  const group = groups[index];
  const submit = async () => {
    if (busy || !group.form) return;
    setBusy(true);
    try {
      const data = await request<Check>(path, { method: 'POST', body: JSON.stringify({
        goal: index, form: group.form, answers: group.questions.map(q => answers[q.id]),
      }) });
      setGroups(data.groups);
      setError('');
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '没能确认提交结果。可以重新打开，看看记录是否已经保存。');
    } finally { setBusy(false); }
  };
  const last = group?.last;
  const status = error && <div role="alert" className="text-sm text-amber-700 dark:text-amber-300">{error} <button className="underline" onClick={() => reload(v => v + 1)}>重新打开</button></div>;
  if (!group) return status || null;
  const next = groups.findIndex((g, i) => g.form && i !== index);
  return <details data-testid="goal-checks" open={due || open || undefined} className="rounded-2xl border bg-white p-5 text-sm leading-7 dark:border-slate-800 dark:bg-slate-900">
    <summary className="cursor-pointer text-base font-semibold">{open ? '上次学过的，换个例子再试一试' : '哪一步还没弄懂？选一组小题试试'}</summary>
    <p className="mt-2 text-slate-500 dark:text-slate-400">每组只记第一次作答。可以跳过，不计入编程成绩。</p>
    <div className="my-3 flex flex-wrap gap-2">{groups.map((g, i) => <button key={i} disabled={busy} aria-pressed={index === i}
      className={'rounded-lg px-3 py-2 ' + (index === i ? 'bg-blue-600 text-white' : 'bg-slate-100 dark:bg-slate-800')}
      onClick={() => select(i)}>{i + 1}　{g.title}</button>)}</div>
    {last && <div role="status" className="mb-4 space-y-2 rounded-lg bg-slate-50 p-4 dark:bg-slate-800">
      {last.correct.map((ok, i) => <p key={i}><strong>{i + 1}. {ok ? '答对了。' : '再看一遍，答案是 ' + last.expected[i] + '。'}</strong>{last.explanations[i]}</p>)}
      {last.review && <p>{last.review}</p>}
      {last.review && last.form !== 'A' && <button className="text-blue-700 dark:text-sky-300" onClick={() => window.dispatchEvent(new CustomEvent('student:ask-teacher', { detail: { question: '我做了“' + group.title + '”这组题，还有一步不明白。' } }))}>记下来问老师</button>}
    </div>}
    {group.form && <form className="space-y-4" onSubmit={e => { e.preventDefault(); void submit(); }}>
      {group.form === 'B' && <strong>换组数再做一遍</strong>}
      {group.questions.map((q, i) => <fieldset className="min-w-0 space-y-2" key={q.id}>
        <legend className="mb-1 font-medium">{i + 1}. {q.prompt}</legend>
        {q.choices.length ? q.choices.map(option => <label key={option} className="block cursor-pointer rounded-lg border px-3 py-2 dark:border-slate-700">
          <input type="radio" name={q.id} checked={answers[q.id] === option} required disabled={busy} onChange={() => fill(prev => ({ ...prev, [q.id]: option }))} />　{option}
        </label>) : <input className="w-full rounded-lg border bg-transparent px-3 py-2 dark:border-slate-700" value={answers[q.id] || ''} aria-label={'第 ' + (i + 1) + ' 题答案'} maxLength={180} disabled={busy} placeholder="填数字，多个数用空格隔开" required onChange={e => fill({ ...answers, [q.id]: e.target.value })} />}
      </fieldset>)}
      <button className="rounded-lg bg-blue-600 px-4 py-2 text-white disabled:opacity-50" disabled={busy || group.questions.some(q => !answers[q.id]?.trim())}>核对这一组</button>
    </form>}
    {group.due && <p>{date.format(new Date(group.due))} 有一道新题，再试试还记不记得。</p>}
    {!group.form && next >= 0 && <button className="mt-2 text-blue-700 dark:text-sky-300" onClick={() => select(next)}>再试一组</button>}
    {status}
  </details>;
}
