import { useRef, useState, type ReactNode } from 'react';

type Field = {
  label: string;
  answer: number;
  hint: string;
  limit?: number;
};

type Step = {
  ask: string;
  context: ReactNode;
  fields: Field[];
  why: string;
  check?: (values: number[]) => string | undefined;
};

type Lab = { title: string; steps: Step[] };

const loop = (
  <pre className="overflow-x-auto rounded-lg bg-slate-900 p-3 text-sm leading-6 text-slate-100">
    <code>{'int sum = 0;\nfor (int i = 2; i <= 5; i++) {\n    sum += i;\n}\ncout << sum;'}</code>
  </pre>
);

const singleLoop: Lab = {
  title: '从 2 加到 5，哪一轮停？',
  steps: [
    {
      context: loop,
      ask: '先别算总和。你猜 sum += i 一共会执行几次？',
      fields: [{
        label: '执行次数', answer: 4,
        hint: '第一次 i 就是 2。到 5 时，i <= 5 还成立吗？把这些数逐个写出来。',
      }],
      why: 'i 依次是 2、3、4、5。下一次 i 变成 6，条件不成立，所以只加了四次。',
    },
    {
      context: loop,
      ask: '每轮加完之后，sum 变成多少？按顺序填一填。',
      fields: [
        { label: '加 2 后', answer: 2, hint: '从 sum = 0 开始，第一轮加 2。' },
        { label: '加 3 后', answer: 5, hint: '上一轮的 2 还在。把 3 加到 2 上。' },
        { label: '加 4 后', answer: 9, hint: '前两轮合起来是 5，再加上这一轮的 4。' },
        { label: '加 5 后', answer: 14, hint: '第三轮已经加到了 9，最后再加一次 5。' },
      ],
      why: '每次都从上一个小计接着算。输出写在循环外，所以只显示最后的 14。',
    },
    {
      context: <code>{'for (int i = 2; i < ___; i++)'}</code>,
      ask: '改用小于号，仍要把 2、3、4、5 都加进去。空格里填几？',
      fields: [{
        label: 'i 要小于', answer: 6,
        hint: '试着把 5 代进去。条件要让 5 通过，却让下一个整数停下来。',
      }],
      why: '5 小于 6，6 不小于 6。这里 i < 6 和原来的 i <= 5 覆盖了同一组整数。',
    },
  ],
};

const prices = [2, 5, 5, 5, 8];

function PriceRow({ target }: { target: number }) {
  return (
    <div className="space-y-2">
      <p>找第一个价格不低于 {target} 元的位置。没有就填 −1。</p>
      <table className="w-full table-fixed text-center tabular-nums">
        <tbody>
          <tr className="text-slate-600 dark:text-slate-300">
            <th scope="row" className="w-16 font-normal">下标</th>
            {prices.map((_, i) => <td key={i}>{i}</td>)}
          </tr>
          <tr className="bg-white dark:bg-slate-900">
            <th scope="row" className="font-normal">价格</th>
            {prices.map((value, i) => <td key={i}>{value}</td>)}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

const binarySearch: Lab = {
  title: '三个 5 排在一起，怎样找到第一个？',
  steps: [
    {
      context: <PriceRow target={5} />,
      ask: '从闭区间 [0, 4] 开始，中点是下标 2。看过中点后，下一轮的右端点是多少？',
      fields: [{
        label: '新的右端点', answer: 2,
        hint: '中点已经满足条件，左边还可能有更早的位置。要查左边，也要把中点留下。',
      }],
      why: '把右端点移到中点，下一轮查 [0, 2]。光看中点，还无法断定它就是第一个。',
    },
    {
      context: <PriceRow target={5} />,
      ask: '接着查 [0, 2]。最后返回哪个下标？',
      fields: [{
        label: '第一个下标', answer: 1,
        hint: '下标 1 的价格也等于 5，继续看它左边的下标 0。',
      }],
      why: '下标 1 满足条件，先缩到 [0, 1]。下标 0 不满足，左端点移到 1，两端相遇。',
    },
    {
      context: <PriceRow target={6} />,
      ask: '这一排没有恰好 6 元的商品。还能找到符合要求的位置吗？',
      fields: [{
        label: '返回值', answer: 4,
        hint: '不低于 6 元也包括高于 6 元。题目要填的是下标。',
      }],
      why: '下标 2、3 的价格都是 5，都太低。下标 4 的 8 元符合条件，所以返回 4。',
    },
    {
      context: <PriceRow target={9} />,
      ask: '最后只剩下标 4。还需要检查它的价格吗？写出这次的返回值。',
      fields: [{
        label: '返回值', answer: -1,
        hint: '最后一个位置的价格是 8。若它也不够，回头看看没有答案时该填什么。',
      }],
      why: '8 仍然小于 9，整排都不满足条件。左右端点相遇后要再检查一次，这次返回 −1。',
    },
  ],
};

const networkFlow: Lab = {
  title: '中转站不能存货，最多能送到多少？',
  steps: [
    {
      context: (
        <div>
          <p>仓库 S 经 A、B 给学校 T 送货。每条路单向通行，A 还可以转给 B。中转站当天收到多少，就要送出多少。</p>
          <p className="mt-2 font-medium">每条路每天最多能送的箱数</p>
          <div className="grid grid-cols-2 gap-x-2 font-mono tabular-nums">
            <span>S → A　3</span><span>A → T　2</span>
            <span>S → B　2</span><span>B → T　3</span>
            <span>A → B　1</span>
          </div>
        </div>
      ),
      ask: '怎样让学校一天收到尽可能多的箱子？填入每条路实际运送的箱数。',
      fields: [
        { label: 'S → A', limit: 3, answer: 3, hint: 'A 还能把送不完的货转给 B。试试把 S 到 A 的路用满。' },
        { label: 'S → B', limit: 2, answer: 2, hint: '给 B 的两条来路合起来，能把 B 到学校的路用满吗？' },
        { label: 'A → B', limit: 1, answer: 1, hint: 'A 收到 3 箱，直达学校的路最多送 2 箱，剩余的箱子往哪走？' },
        { label: 'A → T', limit: 2, answer: 2, hint: 'A 留给学校的箱数，等于从仓库收到的减去转给 B 的。' },
        { label: 'B → T', limit: 3, answer: 3, hint: '把从仓库和从 A 收到的两份货加起来。' },
      ],
      check: ([sa, sb, ab, at, bt]) => {
        if (sa !== at + ab) return `A 收到 ${sa} 箱，送出 ${at + ab} 箱。看看直送和转运有没有算重。`;
        if (sb + ab !== bt) return `B 收到 ${sb + ab} 箱，送出 ${bt} 箱。别漏掉从 A 转来的货。`;
      },
      why: 'S 送出 3 + 2 = 5 箱，A 转给 B 一箱，T 收到 2 + 3 = 5 箱。源点的两条路都用满了，无法再多送。',
    },
    {
      context: <p>S 到 A、B 仍能送 3 箱和 2 箱，A 到 B 仍能转 1 箱。现在 A 和 B 到学校的路各限 2 箱。</p>,
      ask: '学校一天最多还能收到几箱？',
      fields: [{
        label: '送到学校', answer: 4,
        hint: '在学校门口数。无论怎样转运，每一箱最后都得经过通向 T 的两条路之一。',
      }],
      why: '把 T 单独放在一侧，跨过去的两条边容量合计为 4。让 A 和 B 各直送 2 箱就能达到这个上限。',
    },
    {
      context: <p>换成两项实验，收益分别为 7 万元和 5 万元。两项都需要同一台 9 万元的仪器，只需买一次。可以一项也不做。</p>,
      ask: '像讲义里那样建图。仪器到汇点的边容量是多少？最大净收益又是多少？金额都以万元为单位。',
      fields: [
        { label: '仪器到汇点', answer: 9, hint: '两个实验指向同一台仪器。仪器到汇点只记一次购买成本。' },
        { label: '最大净收益', answer: 3, hint: '分别算一下只做一项、两项都做和一项都不做时，最后能剩多少钱。' },
      ],
      why: '放弃两项要割掉 7 和 5。一起做，只割仪器到汇点的边，代价为 9。单做一项都亏钱。最小割为 9，最大净收益是 12 − 9 = 3 万元。',
    },
  ],
};

const labs = new Map<string, Lab>([
  ['p0_06_single_loop', singleLoop],
  ['p2_04_binary_search', binarySearch],
  ['p5_03_network_flow', networkFlow],
]);

function Exercise({ lab }: { lab: Lab }) {
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<string[]>([]);
  const [message, setMessage] = useState('');
  const [solved, setSolved] = useState(false);
  const heading = useRef<HTMLParagraphElement>(null);
  const step = lab.steps[index];
  const last = index + 1 === lab.steps.length;

  function changeStep(next: number) {
    setAnswers([]);
    setMessage('');
    setSolved(false);
    setIndex(next);
    heading.current?.focus();
  }

  function check() {
    const values: number[] = [];
    for (const [i, field] of step.fields.entries()) {
      const value = (answers[i] || '').trim().replace(/[−－]/g, '-');
      if (!/^-?\d+$/.test(value)) return setMessage(`请在“${field.label}”里填一个整数。`);
      const n = Number(value);
      if (field.limit !== undefined && (n < 0 || n > field.limit)) {
        return setMessage(`${field.label} 这条路每天可以送 0 到 ${field.limit} 箱。`);
      }
      values.push(n);
    }
    const problem = step.check?.(values);
    if (problem) return setMessage(problem);
    const wrong = step.fields.find((field, i) => field.answer !== values[i]);
    if (wrong) return setMessage(wrong.hint);
    setSolved(true);
    setMessage(step.why);
  }

  return (
    <details className="rounded-xl border border-blue-200 bg-blue-50/50 px-4 py-3 leading-7 text-slate-800 dark:border-blue-900 dark:bg-blue-950/30 dark:text-slate-100">
      <summary className="cursor-pointer font-medium text-blue-800 dark:text-blue-200">
        动手算一算　{lab.title}
      </summary>
      <form
        className="mt-3 space-y-3"
        onSubmit={event => {
          event.preventDefault();
          if (solved) changeStep(last ? 0 : index + 1);
          else check();
        }}
      >
        <p ref={heading} tabIndex={-1} className="text-sm text-slate-600 dark:text-slate-300">
          第 {index + 1} 步，共 {lab.steps.length} 步
        </p>
        {step.context}
        <fieldset key={index}>
          <legend className="mb-2">{step.ask}</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            {step.fields.map((field, i) => (
              <label key={field.label} className="flex flex-col gap-1">
                <span className="text-sm">{field.label}</span>
                <input
                  className="w-24 rounded-lg border border-slate-300 bg-white px-2 py-1 text-center tabular-nums focus:border-blue-500 focus:outline-blue-500 dark:border-slate-600 dark:bg-slate-900"
                  inputMode={lab === binarySearch ? 'text' : 'numeric'}
                  maxLength={6}
                  autoComplete="off"
                  readOnly={solved}
                  value={answers[i] || ''}
                  onChange={event => {
                    const next = [...answers];
                    next[i] = event.currentTarget.value;
                    setAnswers(next);
                    setMessage('');
                  }}
                />
              </label>
            ))}
          </div>
        </fieldset>
        <p role="status" className="empty:hidden">{message}</p>
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" className="min-h-10 rounded-lg bg-blue-700 px-4 py-1.5 text-sm font-medium text-white hover:bg-blue-800">
            {solved ? (last ? '再做一遍' : '下一步') : '核对一下'}
          </button>
          {!solved && (
            <button type="button" className="min-h-10 text-sm text-blue-800 underline underline-offset-4 dark:text-blue-200" onClick={() => {
              const todo = step.fields.find((field, i) => !answers[i]?.trim() || Number(answers[i]) !== field.answer);
              setMessage(todo?.hint || '可以核对一下，看看你的做法。');
            }}>
              看提示
            </button>
          )}
        </div>
      </form>
    </details>
  );
}

export function TraceLab({ code }: { code: string }) {
  const lab = labs.get(code);
  return lab ? <Exercise key={code} lab={lab} /> : null;
}
