import { useEffect, useRef, useState } from 'react';
import { useAuthStore } from '@/stores/authStore';
import { readerPreference } from '@/lib/studyGuide';
import { ArrowRight, CheckCircle2, Lightbulb } from 'lucide-react';

interface RecallPracticeProps {
  nodeCode: string;
  onContinue: () => void;
}

type Choice = { text: string; hint?: string };
type Question = {
  context: string;
  ask: string;
  choices: Choice[];
  why: string;
};

// The correct choice has no hint. These are low-stakes questions, never mastery evidence.
type Bank = Record<string, Question[]>;
const phases = import.meta.glob<Bank>('../lib/recall/p?.json', { import: 'default' });

function RecallSteps({ nodeCode, questions, onContinue }: RecallPracticeProps & { questions: Question[] }) {
  const user = useAuthStore(s => s.user);
  const bookmark = 'warmup-' + nodeCode;
  const [index, setIndex] = useState(() => {
    const saved = Number(readerPreference(user, bookmark));
    return Number.isInteger(saved) && saved >= 0 && saved < questions.length ? saved : 0;
  });
  const [choice, setChoice] = useState<number | null>(null);
  const [misses, setMisses] = useState(0);
  const [explained, setExplained] = useState(false);
  const question = questions[index];
  const picked = choice === null ? null : question.choices[choice];
  const solved = picked !== null && !picked.hint;
  const last = index === questions.length - 1;
  const done = solved || explained;
  const answer = question.choices.find(option => !option.hint);
  const prompt = useRef<HTMLParagraphElement>(null);

  function goTo(step: number) {
    setChoice(null);
    setMisses(0);
    setExplained(false);
    setIndex(step);
    readerPreference(user, bookmark, String(step));
    prompt.current?.focus({ preventScroll: true });
  }

  return (
    <section data-testid="lesson-recall" aria-label="先试一小题" className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-5 sm:px-7 py-5 space-y-4">
      <div className="flex flex-wrap justify-between items-center gap-2">
        <h2 className="text-base font-bold text-slate-900 dark:text-white">先试一小题</h2>
        <span className="text-sm text-slate-500 dark:text-slate-400 tabular-nums">
          不计分　{index + 1} / {questions.length}
        </span>
      </div>
      <div aria-live="polite" aria-atomic="true" className="space-y-2 text-[15px] leading-relaxed">
        <p ref={prompt} tabIndex={-1} className="whitespace-pre-line break-words text-slate-600 dark:text-slate-300">{question.context}</p>
        <p className="font-semibold text-slate-900 dark:text-white">{question.ask}</p>
      </div>
      <div role="group" aria-label={question.ask} className="flex flex-wrap gap-2.5">
        {question.choices.map((item, i) => (
          <button
            key={i}
            type="button"
            aria-pressed={choice === i}
            disabled={done}
            onClick={() => {
              setChoice(i);
              if (item.hint) setMisses(n => n + 1);
              else if (last) readerPreference(user, bookmark, '0');
            }}
            className={'min-h-11 max-w-full break-words text-left text-sm leading-relaxed rounded-xl px-4 py-2.5 border focus-visible:ring-2 focus-visible:ring-blue-500 ' + (
              (explained ? !item.hint : choice === i)
                ? done
                  ? 'bg-emerald-50 border-emerald-600 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200'
                  : 'bg-amber-50 border-amber-500 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200'
                : 'border-slate-200 text-slate-800 dark:border-slate-700 dark:text-slate-200 enabled:hover:border-blue-500'
            )}
          >
            {item.text}
          </button>
        ))}
      </div>
      <div role="status" aria-live="polite">
        {picked && (
          <div className="flex gap-2.5 items-start text-[15px] leading-relaxed text-slate-800 dark:text-slate-100">
            {solved ? <CheckCircle2 className="w-5 h-5 shrink-0 mt-0.5 text-emerald-600" /> : <Lightbulb className="w-5 h-5 shrink-0 mt-0.5 text-amber-600" />}
            <p className="break-words">
              {solved ? '答对了。' + question.why : explained ? (
                <><strong>可以选“{answer?.text}”。</strong>{question.why}</>
              ) : picked.hint}
            </p>
          </div>
        )}
      </div>
      <div className="flex items-center flex-wrap justify-between gap-3">
        <span className="text-sm text-slate-600 dark:text-slate-400">
          {done && last ? '下面可以读讲义，也可以直接做题。' : '想先看例子？讲义就在下面。'}
        </span>
        {!done && misses >= 2 && (
          <button type="button" className="min-h-10 text-sm font-medium text-blue-700 dark:text-sky-300" onClick={() => {
            setExplained(true);
            if (last) readerPreference(user, bookmark, '0');
          }}>看看这一步怎么想</button>
        )}
        {done && (
          <div className="flex flex-wrap items-center gap-3">
            {last && <button type="button" className="text-sm text-blue-700 dark:text-sky-300" onClick={() => goTo(0)}>再试一次</button>}
            <button type="button" onClick={() => last ? onContinue() : goTo(index + 1)}
              className="inline-flex gap-1.5 items-center rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-700">
              {last ? '去做随堂题' : '换个问法试试'}
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>
    </section>
  );
}

export function RecallPractice({ nodeCode, onContinue }: RecallPracticeProps) {
  const account = useAuthStore(s => s.user?.id);
  const phase = nodeCode.split('_')[0];
  const [bank, setBank] = useState<Bank>({});
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    setFailed(false);
    const load = phases['../lib/recall/' + phase + '.json'];
    if (load) {
      // The lesson remains readable even if the optional question pack is offline.
      void load().then(
        data => { if (active) setBank(data); },
        () => { if (active) setFailed(true); },
      );
    }
    return () => { active = false; };
  }, [phase, retry]);
  if (failed) return (
    <div className="text-sm text-slate-600 dark:text-slate-300" role="status">
      这几道小题没能加载出来，可以先读下面的讲义。
      <button type="button" className="ml-2 text-blue-700 underline dark:text-sky-300" onClick={() => setRetry(n => n + 1)}>再试一次</button>
    </div>
  );
  const questions = bank[nodeCode];
  if (!Array.isArray(questions) || !questions.length) return null;
  return <RecallSteps key={account + ':' + nodeCode} nodeCode={nodeCode} questions={questions} onContinue={onContinue} />;
}
