import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, request } from '@/lib/api';
import type { LessonQuickCheckResponse } from '@/types/api';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const titles = {
  repair: '换道题，再想想',
  day1: '上次的方法，还记得吗？',
  day3: '换一个例子，看看哪里容易出错',
  day7: '再试一次，看看还会不会',
  day14: '过了几天，还记得怎么做吗？',
  extra: '再练一道',
};
type Mode = keyof typeof titles;
type Question = { token: string; mode: Mode; focus: string; prompt: string; choices: string[] };
type Review = {
  ready: boolean;
  mode?: Mode | null;
  base_passed: boolean;
  next_review_at?: string | null;
  active?: Question | null;
  last?: (Question & { correct: boolean; choice: number; answer: number; why: string }) | null;
  fail_streak?: number;
};

function Text({ value }: { value: string }) {
  return (
    <Suspense fallback={<span>{value}</span>}>
      <MarkdownRenderer enableSelectionAsk={false} content={value} className="academic-prose-inline break-words" />
    </Suspense>
  );
}

const letter = (index: number) => String.fromCharCode(65 + index);
const button = 'min-h-10 rounded-lg bg-blue-600 text-white px-4 py-2 font-semibold hover:bg-blue-700 disabled:opacity-50';
const date = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: 'long', day: 'numeric' });

export default function LessonPracticeCard({ lessonId, result }: {
  lessonId: string; result: LessonQuickCheckResponse | null;
}) {
  const [data, setData] = useState<Review | null>(null);
  const [choice, setChoice] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const sequence = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);

  const send = useCallback(async (action: '' | '/start' | '/answer' = '', body?: { token: string; choice: number }) => {
    const current = ++sequence.current;
    setBusy(true);
    setError('');
    try {
      const response = await request<Review>('/lessons/' + encodeURIComponent(lessonId) + '/practice' + action, {
        method: action ? 'POST' : 'GET',
        body: body && JSON.stringify(body),
      });
      if (current !== sequence.current) return;
      setData(response);
      setChoice(null);
      if (action === '/start') heading.current?.focus();
    } catch (err) {
      if (current !== sequence.current) return;
      if (err instanceof ApiError && err.code === 'EXAM_LOCKED') {
        setData(null);
        return;
      }
      setError(err instanceof ApiError ? err.message : '暂时没连上。重新打开看看刚才的答案有没有保存。');
    } finally {
      if (current === sequence.current) setBusy(false);
    }
  }, [lessonId]);

  useEffect(() => {
    void send();
    return () => { sequence.current++; };
  }, [send, result]);

  if (error) {
    return <div role="alert" className="flex flex-wrap gap-3 items-center text-sm">
      {error}
      <button type="button" className="text-blue-700 dark:text-sky-300 underline" onClick={() => void send()}>重新打开</button>
    </div>;
  }
  if (!data?.ready) return null;

  const { active, last, mode, next_review_at: due } = data;
  const task = active || last;
  const delayed = mode === 'day1' || mode === 'day3' || mode === 'day7' || mode === 'day14';
  // During a delayed recall, keep yesterday's answer out of sight until the student tries.
  const hideLast = delayed && !active && !last;
  const reviewDate = due && !delayed && mode !== 'repair' ? date.format(new Date(due)) : null;

  return (
    <section data-testid="lesson-practice" aria-busy={busy}
      className="space-y-3 rounded-2xl border border-blue-200 bg-white p-5 text-sm leading-6 text-slate-800 shadow-card dark:border-blue-900 dark:bg-slate-900 dark:text-slate-100">
      <h2 tabIndex={-1} ref={heading} className="scroll-mt-24 text-base font-bold outline-none">
        {active ? titles[active.mode] : hideLast ? titles[mode] : last ? '刚才这题' : titles[mode || 'extra']}
      </h2>
      {task && !hideLast ? (
        <div className="space-y-3">
          <Text value={task.prompt} />
          <div role="group" aria-label="选择答案" className="space-y-2">
            {task.choices.map((option, i) => {
              const picked = (last?.choice ?? choice) === i;
              const correct = last?.answer === i;
              const color = correct
                ? 'border-emerald-500 bg-emerald-50 dark:bg-emerald-950/40'
                : last && picked ? 'border-amber-500 bg-amber-50 dark:bg-amber-950/40'
                : picked ? 'border-blue-500 bg-blue-50 dark:bg-blue-950/40'
                : 'border-slate-200 dark:border-slate-700 enabled:hover:border-blue-400';
              return (
                <button key={i} type="button" aria-pressed={picked}
                  className={'flex w-full items-start gap-3 rounded-lg border px-3 py-2.5 text-left ' + color}
                  disabled={!active || busy} onClick={() => setChoice(i)}>
                  <span className="font-semibold">{letter(i)}</span>
                  <span className="min-w-0 flex-1"><Text value={option} /></span>
                  {correct && <span className="text-xs">正确答案</span>}
                  {last && picked && !correct && <span className="text-xs">你的选择</span>}
                </button>
              );
            })}
          </div>
          {active && (
            <button type="button" className={button} disabled={busy || choice === null}
              onClick={() => choice !== null && void send('/answer', { token: active.token, choice })}>
              {busy ? '正在检查…' : '检查这题'}
            </button>
          )}
          {last && (
            <div role="status" className="space-y-2 rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
              <strong>{last.correct ? '答对了。' : '你选了 ' + letter(last.choice) + '，这题选 ' + letter(last.answer) + '。'}</strong>
              <Text value={last.why} />
              {!last.correct && (
                <button type="button" className="text-blue-700 dark:text-sky-300 underline"
                  onClick={() => window.dispatchEvent(new CustomEvent('student:ask-teacher', {
                    detail: { question: '我在练“' + last.focus + '”，选了 ' + letter(last.choice)
                      + '，没想明白为什么选 ' + letter(last.answer) + '。题目是' + last.prompt.slice(0, 270)
                      + '\n' + last.choices.map((opt, index) => letter(index) + '. ' + opt).join('\n') },
                  }))}>
                  {(data.fail_streak ?? 0) > 1 ? '这一步还是没弄懂，记下来上课问' : '还有疑问，问问老师'}
                </button>
              )}
            </div>
          )}
        </div>
      ) : (
        <p>{delayed ? '先别翻讲义，试着自己想一遍。' : '用一道新题试试刚才的方法。'}</p>
      )}
      {!active && (
        <div className="flex flex-wrap items-center gap-3">
          {mode && (
            <button type="button" className={button} disabled={busy} onClick={() => void send('/start')}>
              {delayed ? '开始复习' : mode === 'repair' ? '换一道试试' : '再练一道'}
            </button>
          )}
          <span className="text-slate-600 dark:text-slate-300">
            {reviewDate ? reviewDate + ' 再来做一道新题。' : !mode ? '这节课的加练题做完了。' : ''}
            {!data.base_passed && '随堂测还没通过，记得把原题也改一改。'}
          </span>
        </div>
      )}
    </section>
  );
}
