import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuthStore } from '@/stores/authStore';
import { guides, readerPreference, readingSections, studyTime } from '@/lib/studyGuide';
import { getPlan, modes, savePlan, type Mode } from '@/lib/studyPlan';
import { PageLoader } from './ui/PageLoader';

const MarkdownRenderer = lazy(() => import('./MarkdownRenderer'));
const button = 'min-h-10 rounded-lg border border-slate-200 px-3 py-1.5 text-sm hover:border-blue-500 dark:border-slate-700';
const TraceLab = lazy(() => import('./TraceLab').then(m => ({ default: m.TraceLab })));
interface Props {
  code: string; text: string; nodeId: string; canSave: boolean; onCheck: () => void; onKeyboard?: () => void;
}

function ReadAloud({ text }: { text: string }) {
  const [voice, setVoice] = useState<SpeechSynthesisVoice>();
  const [speaking, setSpeaking] = useState(false);
  useEffect(() => {
    if (!('speechSynthesis' in window) || !('SpeechSynthesisUtterance' in window)) return;
    const refresh = () => setVoice(speechSynthesis.getVoices().find(v => v.localService && /^zh[-_]CN/i.test(v.lang)));
    refresh();
    speechSynthesis.addEventListener('voiceschanged', refresh);
    return () => speechSynthesis.removeEventListener('voiceschanged', refresh);
  }, []);
  useEffect(() => {
    setSpeaking(false);
  }, [text]);
  const current = useRef<SpeechSynthesisUtterance>();
  useEffect(() => () => {
    if (current.current) { current.current = undefined; speechSynthesis.cancel(); }
  }, [text]);
  if (!voice) return null;
  const spoken = text.replace(/\x60{3}[\s\S]*?\x60{3}/g, '请看代码。').replace(/!\[[^\]]*\]\([^)]*\)|<[^>]+>|[#*\x60]/g, '').trim();
  if (!spoken) return null;
  return <button type="button" className={button} onClick={() => {
    if (speaking) { speechSynthesis.cancel(); current.current = undefined; setSpeaking(false); return; }
    const msg = new SpeechSynthesisUtterance(spoken);
    msg.voice = voice;
    msg.lang = voice.lang;
    msg.rate = 0.9;
    current.current = msg;
    msg.onend = msg.onerror = () => { if (current.current === msg) { current.current = undefined; setSpeaking(false); } };
    setSpeaking(true);
    speechSynthesis.speak(msg);
  }}>{speaking ? '停止朗读' : '读给我听'}</button>;
}

export function LessonReader({ code, text, nodeId, canSave, onCheck, onKeyboard }: Props) {
  const user = useAuthStore(s => s.user);
  const guide = guides[code];
  const parts = useMemo(() => readingSections(text), [text]);
  const article = useRef<HTMLElement>(null);
  const [step, setStep] = useState(() => {
    const saved = Number(readerPreference(user, 'section-' + code));
    return Number.isInteger(saved) && saved > 0 && saved < parts.length ? saved : 0;
  });
  const [mode, setMode] = useState<Mode>(() => (readerPreference(user, 'mode') as Mode)
    || (user?.learning_pace === 'primary' ? 'early' : user?.learning_pace === 'junior' ? 'guided' : 'standard'));
  const [whole, setWhole] = useState(() => readerPreference(user, 'whole') === 'yes');
  const [font, setFont] = useState(() => readerPreference(user, 'large'));
  const [sync, setSync] = useState('');
  const [lead, setLead] = useState(studyTime(user));
  const [help, setHelp] = useState<'sample' | 'pause' | ''>('');
  const changed = useRef(false);
  const large = font ? font === 'yes' : mode === 'early';
  const showAll = whole || parts.length < 2;
  const remember = (next: number) => {
    changed.current = true;
    readerPreference(user, 'section-' + code, String(next));
    if (canSave) {
      setSync('正在保存…');
      void savePlan({ node_id: nodeId, step: 'lecture', checkpoint: next }).then(() => setSync('已记下读到的位置。'))
        .catch(() => setSync('暂时没能同步。下次用这台设备打开这节课试试。'));
    } else setSync('下次用这台设备打开这节课，可以接着读。');
  };
  const change = (next: number) => {
    setStep(next);
    setHelp('');
    remember(next);
    article.current?.scrollIntoView({ block: 'start' });
  };
  useEffect(() => {
    let live = true;
    void getPlan().then(plan => {
      if (!live || changed.current) return;
      setMode(plan.reading_mode);
      setLead(plan.minutes);
      if (plan.node_id === nodeId && plan.step === 'lecture' && plan.checkpoint < parts.length) {
        setStep(plan.checkpoint);
        readerPreference(user, 'section-' + code, String(plan.checkpoint));
      }
    }).catch(() => undefined);
    return () => { live = false; };
  }, [nodeId, parts.length, code, user]);
  const section = showAll ? text : parts[step] || text;
  return (
    <article ref={article} className="scroll-mt-20 space-y-5 rounded-2xl border border-slate-200 bg-white p-5 sm:p-7 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-sm font-medium text-slate-600 dark:text-slate-300">
          {showAll ? '完整讲义' : '第 ' + (step + 1) + ' 段，共 ' + parts.length + ' 段'}
        </div>
        <div className="flex flex-wrap gap-2">
          <select aria-label="讲义怎么读" className={button + ' bg-white dark:bg-slate-900'} value={mode} onChange={e => {
            const next = e.target.value as Mode;
            changed.current = true;
            setMode(next);
            setFont(null);
            readerPreference(user, 'large', '');
            readerPreference(user, 'mode', next);
            if (next === 'early' || next === 'guided') { setWhole(false); readerPreference(user, 'whole', 'no'); }
            void savePlan({ reading_mode: next }).catch(() => setSync('读法暂时只在这台设备上生效。'));
          }}>
            {Object.entries(modes).map(([k,v]) => <option value={k} key={k}>{v}</option>)}
          </select>
          {parts.length > 1 && <button type="button" className={button} onClick={() => {
            readerPreference(user, 'whole', whole ? 'no' : 'yes');
            setWhole(!whole);
          }}>{whole ? '分段读' : '看全文'}</button>}
          <button type="button" className={button} onClick={() => setFont(readerPreference(user, 'large', large ? 'no' : 'yes'))}>{large ? '标准字号' : '放大文字'}</button>
          {!showAll && <ReadAloud text={section} />}
        </div>
      </div>
      {guide && <details className="text-sm leading-7">
        <summary className="cursor-pointer text-blue-700 dark:text-sky-300">这节课要学会什么？</summary>
        <ol className="ml-6 mt-2 list-decimal">{guide.steps.map(goal => <li key={goal}>{goal}</li>)}</ol>
        <p className="mt-2">学完试一试　{guide.tryNext}</p>
      </details>}
      <Suspense fallback={<PageLoader compact />}>
        {guide && mode === 'contest' && <div className="rounded-xl bg-slate-50 p-4 leading-7 dark:bg-slate-800"><strong>先自己试一试</strong><p>{guide.tryNext}</p></div>}
        {guide && (mode === 'guided' || mode === 'early') && step === 0 && <div className={'rounded-xl bg-blue-50 p-4 leading-8 dark:bg-blue-950/40 ' + (large ? 'text-lg' : '')}>
          <strong>{mode === 'early' ? '先想一想' : '带着这个问题读'}</strong>
          {mode === 'early' ? <p>{guide.tip}</p> : <MarkdownRenderer content={guide.example} />}
          {mode === 'guided' && <MarkdownRenderer content={guide.hint} />}
        </div>}
        <MarkdownRenderer content={section} className={large ? 'text-[18px] leading-[1.9]' : 'text-[16px] leading-[1.8]'} />
        <TraceLab code={code} />
      </Suspense>
      <div className="space-y-3">
        <div className="flex flex-wrap gap-2">
          {guide && <button className={button} aria-expanded={help === 'sample'} onClick={() => setHelp(help === 'sample' ? '' : 'sample')}>还没看懂，拆开算一遍</button>}
          {onKeyboard && <button className={button} onClick={onKeyboard}>符号打不出来</button>}
          <button className={button} onClick={() => window.dispatchEvent(new CustomEvent('student:ask-teacher', { detail: { question: showAll ? '' : '读到第 ' + (step + 1) + ' 段，我不太明白' } }))}>问问老师</button>
          <button className={button} onClick={() => { remember(step); setHelp('pause'); }}>先歇一会儿</button>
        </div>
        {help === 'sample' && guide && <div className="space-y-2 rounded-xl bg-slate-50 p-4 leading-7 dark:bg-slate-800">
          <Suspense fallback={<PageLoader compact />}>
            <MarkdownRenderer content={guide.example} />
            <MarkdownRenderer content={guide.hint} />
            <details><summary className="cursor-pointer text-blue-700 dark:text-sky-300">我算好了，看看哪一步不一样</summary><MarkdownRenderer content={guide.answer} /></details>
          </Suspense>
        </div>}
        {(sync || help === 'pause') && <p role="status" className="text-sm leading-6 text-slate-600 dark:text-slate-300">{sync} {help === 'pause' && <Link className="text-blue-700 dark:text-sky-300" to="/student">回到首页</Link>}</p>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4 dark:border-slate-700">
        <div className="flex flex-wrap gap-2">
          {!showAll && step > 0 && <button type="button" className={button} onClick={() => change(step - 1)}>上一段</button>}
          {!showAll && step + 1 < parts.length && <button type="button" className={button} onClick={() => change(step + 1)}>接着读下一段</button>}
        </div>
        <button type="button" onClick={onCheck} className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700">试试随堂题</button>
      </div>
      {!showAll && lead === 10 && !sync && <p className="text-sm leading-6 text-slate-600 dark:text-slate-300">今天只读这一段也可以。点“先歇一会儿”记下位置。</p>}
    </article>
  );
}
