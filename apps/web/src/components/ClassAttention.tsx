import { useEffect, useState } from 'react';
import { request } from '@/lib/api';

const filters = { question: '等我回复', stuck: '连续卡住', late: '复习晚了', support: '需要独立试做', quiet: '一周没新记录', new: '尚无记录', recheck: '答疑后待验证' };
type Flag = keyof typeof filters;
type Student = {
  id: string; name: string; flags: Flag[]; days: number | null; topic: string | null; mastered: number;
  independent: number; assisted: number; due: number; late: number; pending: number;
  question_id: string | null; stuck: string | null; verified: number; recheck: number;
};
type Summary = { total: number; counts: Partial<Record<Flag, number>>; students: Student[] };

function detail(s: Student, f: Flag) {
  return {
    question: '有 ' + s.pending + ' 条提问等回复',
    stuck: s.stuck,
    late: '有 ' + s.late + ' 项复习到期超过两天',
    support: '近七天有提示后通过了 ' + s.assisted + ' 次，还没独立做对新题',
    quiet: '已有 ' + s.days + ' 天没有新的学习记录',
    new: '入班一周后仍没有学习记录，先确认能否登录',
    recheck: '有 ' + s.recheck + ' 条答疑还没有新题通过记录',
  }[f];
}

export function ClassAttention({ id, inspect }: { id: string; inspect: (student: string) => void }) {
  const [data, setData] = useState<Summary>();
  const [filter, select] = useState<Flag | 'all' | 'focus'>('focus');
  const [expand, setExpand] = useState(false);
  const [error, setError] = useState(false);
  const [version, refresh] = useState(0);
  useEffect(() => {
    let live = true;
    const update = () => {
      if (document.hidden) return;
      request<Summary>('/coach/classes/' + encodeURIComponent(id) + '/attention')
        .then(value => { if (live) { setData(value); setError(false); } })
        .catch(() => { if (live) { setData(undefined); setError(true); } });
    };
    update();
    const timer = window.setInterval(update, 60000);
    window.addEventListener('classroom:answered', update);
    window.addEventListener('focus', update);
    return () => {
      live = false;
      window.clearInterval(timer);
      window.removeEventListener('focus', update);
      window.removeEventListener('classroom:answered', update);
    };
  }, [id, version]);
  const rows = data?.students.filter(s => filter === 'all' || (filter === 'focus' ? s.flags.length : s.flags.includes(filter))) ?? [];
  const active = (v: string) => 'rounded-lg px-3 py-2 text-sm ' + (filter === v ? 'bg-blue-600 text-white' : 'bg-slate-100 dark:bg-slate-800');
  return <section aria-label="课堂跟进" className="space-y-3 rounded-xl border bg-white p-5 text-sm dark:border-slate-800 dark:bg-slate-900">
    <div className="flex items-center justify-between">
      <h2 className="font-semibold">课堂跟进</h2>
      <button className="text-blue-600 dark:text-sky-300" onClick={() => refresh(v => v + 1)}>更新记录</button>
    </div>
    {error ? <p role="alert">暂时读不到班级记录，请稍后再试。</p> : !data ? <p>正在读取班级记录…</p> : <>
      <div className="flex flex-wrap gap-2">
        <button aria-pressed={filter === 'focus'} className={active('focus')} onClick={() => { select('focus'); setExpand(false); }}>先看这几位 {data.students.filter(s => s.flags.length).length}</button>
        {(Object.keys(filters) as Flag[]).filter(k => data.counts[k]).map(k => <button key={k} aria-pressed={filter === k} className={active(k)} onClick={() => { select(k); setExpand(false); }}>{filters[k]} {data.counts[k]}</button>)}
        <button aria-pressed={filter === 'all'} className={active('all')} onClick={() => { select('all'); setExpand(false); }}>全班 {data.total}</button>
      </div>
      {!rows.length && <p className="text-slate-500">这里暂时没有需要跟进的学生。</p>}
      <ul className="divide-y dark:divide-slate-800">{rows.slice(0, expand ? undefined : 4).map(s => <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
        <div className="min-w-0 space-y-1">
          <p><strong>{s.name}</strong>　{s.topic || '暂无课程进度'}</p>
          {!!s.flags.length && <p className="leading-6">{s.flags.map(f => detail(s, f)).join('。')}</p>}
          <p className="text-xs leading-5 text-slate-500 dark:text-slate-400">近七天独立做对新题 {s.independent} 道　到期复习 {s.due} 项　答疑后独立通过 {s.verified} 次</p>
        </div>
        <div className="flex items-center gap-4 text-blue-600 dark:text-sky-300">
          <button onClick={() => inspect(s.id)}>看进度</button>
          {s.question_id && <button className="rounded-lg bg-blue-600 px-3 py-2 text-white" onClick={() => window.dispatchEvent(new CustomEvent('teacher:question', { detail: s.question_id }))}>去回复</button>}
        </div>
      </li>)}</ul>
      {rows.length > 4 && <button className="text-blue-600 dark:text-sky-300" onClick={() => setExpand(v => !v)}>{expand ? '收起' : '查看全部 ' + rows.length + ' 人'}</button>}
      <details className="text-xs leading-6 text-slate-500 dark:text-slate-400"><summary className="cursor-pointer">这些提醒怎么算？</summary>
        近七天同题连续两次没通过，或一课随堂练连续两次答错，就列入“连续卡住”。借助提示做对至少三次、还没独立通过新题，建议课堂上再试一道。复习晚两天会提醒。没有记录时先确认账号和上课安排。随堂题和例题不计入独立做对的新题。
      </details>
    </>}
  </section>;
}
