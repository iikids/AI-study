import { useState } from 'react';
import type { ProblemDetail, SubmissionDetail, User } from '@/types/api';

export type Confidence = 'sure' | 'unsure' | null;
type SampleRun = { index: number; status: string; matched: boolean; actual: string };

export function isOrdinaryPractice(
  user: User | null, problem: ProblemDetail, { pathname, search }: { pathname: string; search: string },
): boolean {
  const query = new URLSearchParams(search);
  return user?.role === 'student' && !user.active_exam_attempt_id
    && problem.competition === 'oi' && problem.kind === 'oi_code'
    && !problem.usage_pools?.includes('exam_reserved')
    && /^\/student\/(?:practice|problems\/[^/]+)\/?$/.test(pathname)
    && !['exam', 'exam_id', 'attempt', 'attempt_id', 'exam_attempt_id', 'diagnostic'].some(key => query.has(key));
}

const action = 'inline-flex min-h-8 items-center rounded-lg border border-slate-300 px-2.5 py-1 text-sm text-slate-700 hover:border-blue-500 hover:text-blue-700 dark:border-slate-600 dark:text-slate-100 dark:hover:text-sky-300';

export function CheckConfidence({ value, onChange, busy }: {
  value: Confidence; onChange: (next: Confidence) => void; busy: boolean;
}) {
  return (
    <div role="group" aria-label="提交前自评，选填"
      className="flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
      <span>这次能通过吗？<span className="text-xs">（选填）</span></span>
      {(['sure', 'unsure'] as const).map(key => (
        <button type="button" key={key} disabled={busy} aria-pressed={value === key}
          onClick={() => onChange(value === key ? null : key)}
          className={action + (value === key ? ' bg-blue-50 font-semibold ring-1 ring-blue-500 dark:bg-blue-950' : '')}>
          {key === 'sure' ? '有把握' : '还没把握'}
        </button>
      ))}
    </div>
  );
}

export function PausedPractice({ title, onResume, onRead }: {
  title: string; onResume: () => void; onRead?: () => void;
}) {
  return (
    <section className="m-auto max-w-md space-y-4 p-5 text-slate-800 dark:text-slate-100">
      <h2 className="font-semibold text-lg">{title}</h2>
      <p className="text-sm leading-6">代码已存在这台电脑上。休息一下，回来用同一个账号打开这道题，就能接着写。</p>
      <div className="flex flex-wrap items-center gap-3">
        <button className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
          type="button" onClick={onResume}>接着写</button>
        {onRead && <button type="button" className={action} onClick={onRead}>先看讲义</button>}
      </div>
    </section>
  );
}

export function normalizeOutputLines(raw: string): string[] {
  return (raw || '').replace(/\r\n/g, '\n').trimEnd().split('\n').map(line => line.replace(/[ \t]+$/, ''));
}

function difference(expected: string, actual: string) {
  const left = normalizeOutputLines(expected);
  const right = normalizeOutputLines(actual);
  for (let i = 0; i < Math.max(left.length, right.length); i++) {
    if (left[i] !== right[i]) return i + 1;
  }
  return null;
}

function checkNext(verdict: string) {
  switch (verdict) {
    case 'CE': return '先看第一条编译报错。找到它指的那一行，连同上一行一起读一遍。';
    case 'RE': return '先试题目允许的最小输入。把每次数组访问的下标写下来，有没有跑到范围外？';
    case 'TLE': return '先估一下最慢的那段代码要跑多少次。把题目允许的最大数据代进去算算。';
    case 'MLE': return '先找占空间最大的数组。把元素个数乘上每个元素占的字节数，再和题目的内存限制比一比。';
    case 'OLE': return '先数一数输出了几行。调试用的输出删干净了吗？循环能停下来吗？';
    default: return '找一组你能手算的数据。把每一步的结果写在纸上，再和程序跑出来的结果比一比。';
  }
}

interface RecoveryProps {
  problem: ProblemDetail;
  confidence: Confidence;
  result?: SubmissionDetail;
  samples: SampleRun[];
  onLoad: (input: string) => void;
  onRead?: () => void;
  onPause: () => void;
  onStatement: () => void;
}

export function CodingRecovery({
  problem, confidence, result, samples, onLoad, onRead, onPause, onStatement,
}: RecoveryProps) {
  const [step, setStep] = useState<'read' | 'compare' | null>(null);
  const failed = samples.find(s => !s.matched);
  const index = failed?.index ?? 0;
  const sample = problem.samples?.[index];
  const verdict = result?.verdict ?? failed?.status;
  if (!verdict || result?.learning?.kind === 'unverified' ||
    ['SE', 'SYSTEM_ERROR', 'PENDING', 'JUDGING', 'CANCELLED', 'SKIPPED', 'UNANSWERED'].includes(verdict)) return null;
  if (result && ['AC', 'PASS'].includes(verdict)) {
    return (
      <p className="text-sm leading-6 text-slate-700 dark:text-slate-200">
        {confidence === 'unsure'
          ? '刚才哪一步最拿不准？说说这次是怎么确认的，下次要用哪组数据再查一遍。'
          : '说给自己听，下次交题前，你会用哪组数据、检查哪一步？'}
      </p>
    );
  }
  const line = failed?.status === 'OK' && sample ? difference(sample.output, failed.actual) : null;
  const where = line ? '样例 ' + (index + 1) + ' 的第 ' + line + ' 行输出和题目不同。' : '';
  const samplePassed = samples.length > 0 && samples.every(s => s.matched);
  const cue = where || (samplePassed && result?.verdict === 'WA'
    ? '公开样例都过了。再找一组刚好碰到题目限制的数据，先手算，再运行。' : checkNext(verdict));
  const ask = () => {
    const detail = step === 'read' ? '我没读懂输入里每个数的意思。'
      : where || '这次评测的结果是 ' + verdict + '。';
    window.dispatchEvent(new CustomEvent('student:ask-teacher', {
      detail: { question: '《' + problem.title + '》' + detail + '能陪我走一遍' +
        (sample ? '样例 ' + (index + 1) : '一组小数据') + '吗？' },
    }));
  };
  const toggle = (next: 'read' | 'compare') => {
    setStep(step === next ? null : next);
    if (next === 'read' && step !== next) onStatement();
  };
  return (
    <section data-testid="coding-recovery" className="space-y-2 text-sm leading-6 text-slate-700 dark:text-slate-200">
      <p>{confidence === 'sure' && '和预想不一样，先查一处。'}{cue}</p>
      <div className="flex flex-wrap gap-1.5">
        <button className={action} type="button" aria-expanded={step === 'read'} onClick={() => toggle('read')}>没读懂题</button>
        {sample && <button className={action} type="button" aria-expanded={step === 'compare'}
          onClick={() => toggle('compare')}>核对样例 {index + 1}</button>}
        {onRead && <button className={action} type="button" onClick={onRead}>回讲义</button>}
        <button className={action} type="button" onClick={onPause}>存好代码，歇一会儿</button>
        <button className={action} type="button" onClick={ask}>问老师</button>
      </div>
      {step && (
        <div className="space-y-2 rounded-lg bg-blue-50 p-3 dark:bg-blue-950/40">
          {step === 'read' ? (
            <ol className="list-decimal space-y-1 pl-5">
              <li>看“输入格式”。每一行给了什么？试着给每个数起个名字。</li>
              <li>找出题目里说“求”或“输出”的那句话。用自己的话说一遍要算什么。</li>
              <li>{sample ? '只拿下面这组输入试一试，手算的结果能和样例对上吗？' : '自己写一组尽量小的输入，先在纸上算一遍。'}</li>
            </ol>
          ) : (
            <ol className="list-decimal space-y-1 pl-5">
              <li>只看这组输入，先写下你认为应该输出的结果。</li>
              <li>每读一个数，记一行变量值。第一次和你想的不一样，是在哪一步？</li>
              <li>{line ? '重点看第 ' + line + ' 行。改一处，重新运行同一组输入。' : '把这组输入放进自测，点“运行”，逐行对照。'}</li>
            </ol>
          )}
          {sample && (
            <>
              <p>样例 {index + 1} 的输入</p>
              <pre className="max-h-28 overflow-auto rounded bg-white p-2 dark:bg-slate-900">{sample.input || '（空输入）'}</pre>
              <details>
                <summary className="cursor-pointer text-blue-800 dark:text-sky-200">算完了，看样例输出</summary>
                <pre className="max-h-28 overflow-auto rounded bg-white p-2 dark:bg-slate-900">{sample.output || '（空输出）'}</pre>
                {failed?.status === 'OK' && (
                  <>
                    <p>你的输出</p>
                    <pre className="max-h-28 overflow-auto rounded bg-white p-2 dark:bg-slate-900">{failed.actual || '（没有输出）'}</pre>
                  </>
                )}
              </details>
              <button type="button" className={action} onClick={() => onLoad(sample.input)}>把这组输入放进自测</button>
            </>
          )}
        </div>
      )}
    </section>
  );
}
