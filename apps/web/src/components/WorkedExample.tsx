import { lazy, Suspense, useState } from 'react';
import type { LessonDetail } from '@/types/api';

const MarkdownRenderer = lazy(() => import('./MarkdownRenderer'));

export function WorkedExample({ sample }: { sample: NonNullable<LessonDetail['walkthrough']> }) {
  const [count, setCount] = useState(0);
  const complete = count === sample.walkthrough.length;
  return <details className="rounded-2xl border border-slate-200 bg-white p-5 leading-7 dark:border-slate-800 dark:bg-slate-900">
    <summary className="cursor-pointer font-semibold">一起算一遍　{sample.title}</summary>
    <div className="mt-4 space-y-4">
      <p>{sample.task}</p>
      {sample.input && <div><span className="text-sm text-slate-500">输入</span>
        <pre className="overflow-auto rounded-lg bg-slate-50 p-3 dark:bg-slate-800">{sample.input}</pre></div>}
      <p className="font-medium">{sample.predict}</p>
      <ol className="ml-5 list-decimal space-y-2" aria-live="polite">
        {sample.walkthrough.slice(0, count).map((line, i) => <li key={i}>{line}</li>)}
      </ol>
      {complete && <>
        <div><span className="text-sm text-slate-500">输出</span>
          <pre className="overflow-auto rounded-lg bg-slate-50 p-3 dark:bg-slate-800">{sample.output}</pre></div>
        <details><summary className="cursor-pointer text-blue-700 dark:text-sky-300">看看程序怎么写</summary>
          <Suspense fallback={<p>正在打开例子…</p>}>
            <MarkdownRenderer content={'~~~cpp\n' + sample.code + '\n~~~'} />
          </Suspense>
        </details>
        <p><strong>换个条件</strong>　{sample.change}</p>
      </>}
      <button className="min-h-10 rounded-lg bg-blue-600 px-4 py-2 text-sm text-white hover:bg-blue-700"
        onClick={() => setCount(complete ? 0 : count + 1)}>{complete ? '合上答案再想一遍' : count === 0 ? '想好了，看看第一步' : '再看一步'}</button>
    </div>
  </details>;
}
