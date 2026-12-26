import React from 'react';
import { AlertCircle, Lightbulb, Sparkles } from 'lucide-react';

export interface FriendlyErrorInfo {
  headline: string;
  detail?: string;
  line_no?: number | null;
  suggestion?: string;
}

/**
 * Lightweight client-side fallback translator if an endpoint returns raw compiler/runtime text
 * without a pre-computed `friendly_error` payload.
 */
export function fallbackFriendlyError(
  verdict?: string | null,
  compileOutput?: string | null,
  stderr?: string | null
): FriendlyErrorInfo | null {
  const raw = `${compileOutput || ''}\n${stderr || ''}`.trim();
  const v = (verdict || '').toUpperCase();

  if (raw) {
    const lineMatch = raw.match(/:(\d+):\d+:\s*error:/i) || raw.match(/line\s+(\d+)/i);
    const lineNo = lineMatch ? Number(lineMatch[1]) : null;
    const linePrefix = lineNo ? `第 ${lineNo} 行` : '代码里';

    if (/stray\s+'\\(357|343|274|277|302)/i.test(raw) || /[；，（）“”《》：！]/.test(raw)) {
      return {
        headline: `${linePrefix}混进了中文标点符号`,
        line_no: lineNo,
        suggestion: '按一下键盘上的 Shift 切回英文输入法，把中文分号、逗号、括号或引号删掉重打。',
      };
    }
    if (/expected\s+['"]?;['"]?/i.test(raw)) {
      return {
        headline: `${linePrefix}前面可能漏写了一个英文分号 ;`,
        line_no: lineNo,
        suggestion: '检查报错行和它的上一行末尾，每条语句结束都要加上英文分号 `;`。',
      };
    }
    if (/was not declared in this scope/i.test(raw)) {
      const sym = raw.match(/['‘]([^'’]+)['’]\s+was not declared/i)?.[1];
      return {
        headline: sym
          ? `${linePrefix}的 \`${sym}\` 还没定义或拼写有误`
          : `${linePrefix}有变量或函数名字拼错了，或者忘了先定义`,
        line_no: lineNo,
        suggestion: '核对大小写和拼写，确认是否已经写过类型定义（如 `int x;`）或 `#include` 头文件。',
      };
    }
    if (/expected\s+['"]?\}['"]?/i.test(raw)) {
      return {
        headline: '大括号 { } 没有配对闭合',
        line_no: lineNo,
        suggestion: '从上到下数一下每个 `{` 是否都有对应的 `}` 结尾。',
      };
    }
    if (/no match for ['"]?operator(<<|>>)['"]?/i.test(raw)) {
      return {
        headline: `${linePrefix}的 cout << 或 cin >> 箭头方向可能写反了`,
        line_no: lineNo,
        suggestion: '记住口诀：输入用 `cin >>`，输出用 `cout <<`。',
      };
    }
    if (/SIGSEGV|Segmentation fault/i.test(raw)) {
      return {
        headline: '运行时发生了数组越界访问（SIGSEGV）',
        line_no: lineNo,
        suggestion: '检查数组大小是否开得不够大，以及循环下标有没有超过数组范围。',
      };
    }
    if (/SIGFPE|Floating point exception/i.test(raw)) {
      return {
        headline: '运行时发生了除以 0（SIGFPE）',
        line_no: lineNo,
        suggestion: '检查除法 `/` 或取模 `%` 的分母，确保它不会等于 0。',
      };
    }
  }

  if (v === 'TLE') {
    return {
      headline: '运行超时（TLE）',
      suggestion: '检查循环条件有没有死循环，或想想是否可以用更高效的做法减少重复计算。',
    };
  }
  if (v === 'WA') {
    return {
      headline: '输出结果和标准答案不一致（WA）',
      suggestion: '对照样例逐字检查输出格式、空格/换行，再手算一下最小值、最大值等边界情况。',
    };
  }
  if (v === 'RE' || v === 'MLE') {
    return {
      headline: v === 'MLE' ? '内存超出限制（MLE）' : '程序运行异常退出（RE）',
      suggestion:
        v === 'MLE'
          ? '检查是否开了过大的全局/局部数组或无限递归。'
          : '重点检查数组越界、除零错误或递归深度过深。',
    };
  }
  if (v === 'CE') {
    return {
      headline: '代码编译没通过（CE）',
      suggestion: '先看上方第一条报错对应的行号，重点排查漏分号、括号不匹配或拼写错误。',
    };
  }
  return null;
}

interface FriendlyErrorCardProps {
  friendlyError?: FriendlyErrorInfo | null;
  aiErrorHint?: string | null;
  verdict?: string | null;
  compileOutput?: string | null;
  stderr?: string | null;
}

export const FriendlyErrorCard: React.FC<FriendlyErrorCardProps> = ({
  friendlyError,
  aiErrorHint,
  verdict,
  compileOutput,
  stderr,
}) => {
  const resolved =
    friendlyError && friendlyError.headline
      ? friendlyError
      : verdict && verdict !== 'AC' && verdict !== 'PASS' && verdict !== 'OK'
      ? fallbackFriendlyError(verdict, compileOutput, stderr)
      : null;

  if (!resolved && !aiErrorHint) return null;

  return (
    <div className="rounded-xl border border-amber-200/90 dark:border-amber-900/70 bg-amber-50/70 dark:bg-amber-950/30 p-3.5 space-y-2 text-xs">
      {resolved && (
        <div className="flex items-start gap-2">
          <AlertCircle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
          <div className="space-y-1 min-w-0">
            <div className="font-bold text-amber-950 dark:text-amber-200 flex flex-wrap items-center gap-2">
              <span>{resolved.headline}</span>
              {resolved.line_no ? (
                <span className="px-1.5 py-0.5 rounded bg-amber-200/70 dark:bg-amber-900/60 font-mono text-[11px]">
                  第 {resolved.line_no} 行
                </span>
              ) : null}
            </div>
            {resolved.detail && resolved.detail !== resolved.headline && (
              <div className="text-amber-900/80 dark:text-amber-300/90 leading-relaxed">
                {resolved.detail}
              </div>
            )}
            {resolved.suggestion && (
              <div className="text-amber-900 dark:text-amber-300 flex items-start gap-1.5 leading-relaxed">
                <Lightbulb className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
                <span>{resolved.suggestion}</span>
              </div>
            )}
          </div>
        </div>
      )}

      {aiErrorHint && (
        <div className="pt-2 border-t border-amber-200/70 dark:border-amber-900/50 flex items-start gap-2 text-slate-800 dark:text-slate-200">
          <Sparkles className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400 shrink-0 mt-0.5" />
          <div className="leading-relaxed">
            <span className="font-semibold text-blue-700 dark:text-blue-300 mr-1.5">
              AI 纠错提示：
            </span>
            {aiErrorHint}
          </div>
        </div>
      )}
    </div>
  );
};

export default FriendlyErrorCard;
