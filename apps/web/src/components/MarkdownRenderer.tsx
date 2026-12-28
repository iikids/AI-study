import React, { memo, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import { Check, ChevronRight, Copy, Lightbulb } from 'lucide-react';

interface MarkdownRendererProps {
  content: string;
  className?: string;
}

type MarkdownSegment =
  | { kind: 'markdown'; text: string }
  | { kind: 'details'; summary: string; body: string };

/**
 * Safely splits `<details><summary>...</summary>...</details>` and `:::think ... :::`
 * blocks out of Markdown without enabling unsafe raw HTML parsing (zero XSS risk).
 */
function parseCollapsibleSegments(raw: string): MarkdownSegment[] {
  if (!raw) return [];
  const pattern =
    /<details\b[^>]*>\s*(?:<summary\b[^>]*>([\s\S]*?)<\/summary>)?([\s\S]*?)<\/details>|:::think[ \t]*([^\n]*)\n([\s\S]*?)\n:::/gi;
  const segments: MarkdownSegment[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(raw)) !== null) {
    if (match.index > lastIndex) {
      const before = raw.slice(lastIndex, match.index);
      if (before.trim()) {
        segments.push({ kind: 'markdown', text: before });
      }
    }
    const isHtmlDetails = match[0].startsWith('<');
    const summaryText = (isHtmlDetails ? match[1] : match[3])?.trim() || '先想一想，点击查看参考思路';
    const bodyText = (isHtmlDetails ? match[2] : match[4])?.trim() || '';
    segments.push({
      kind: 'details',
      summary: summaryText.replace(/<\/?[^>]+>/g, ''),
      body: bodyText,
    });
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < raw.length) {
    const tail = raw.slice(lastIndex);
    if (tail.trim() || segments.length === 0) {
      segments.push({ kind: 'markdown', text: tail });
    }
  }

  return segments;
}

const CodeBlock: React.FC<{ children?: React.ReactNode }> = ({ children }) => {
  const [copied, setCopied] = useState(false);

  const extractText = (node: React.ReactNode): string => {
    if (typeof node === 'string') return node;
    if (typeof node === 'number') return String(node);
    if (Array.isArray(node)) return node.map(extractText).join('');
    if (React.isValidElement(node)) {
      return extractText((node.props as { children?: React.ReactNode }).children);
    }
    return '';
  };

  const handleCopy = () => {
    const text = extractText(children).replace(/\n$/, '');
    navigator.clipboard?.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    });
  };

  return (
    <div className="relative group my-3">
      <button
        type="button"
        onClick={handleCopy}
        className="absolute right-2 top-2 inline-flex items-center gap-1 px-2 py-1 text-xs rounded bg-slate-800/90 hover:bg-slate-700 text-slate-200 opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity"
        title="复制"
      >
        {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
        {copied ? '已复制' : '复制'}
      </button>
      <pre>{children}</pre>
    </div>
  );
};

const MarkdownChunk: React.FC<{ text: string }> = ({ text }) => (
  <ReactMarkdown
    remarkPlugins={[remarkGfm, remarkMath]}
    rehypePlugins={[rehypeKatex]}
    components={{
      pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
    }}
  >
    {text}
  </ReactMarkdown>
);

function renderInlineSummaryText(text: string): React.ReactNode {
  if (!text || !text.includes('`')) return text;
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code
          key={idx}
          className="px-1.5 py-0.5 mx-0.5 rounded bg-amber-100/90 dark:bg-amber-900/50 text-amber-950 dark:text-amber-200 font-mono text-[12.5px] font-semibold"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

const CollapsibleThinkCard: React.FC<{ summary: string; body: string }> = ({ summary, body }) => {
  const [open, setOpen] = useState(false);

  return (
    <div className="not-prose my-3.5 rounded-xl border border-amber-200/90 dark:border-amber-800/70 bg-amber-50/45 dark:bg-amber-950/20 overflow-hidden">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="w-full px-4 py-3 text-left flex items-center justify-between gap-3 hover:bg-amber-50/90 dark:hover:bg-amber-950/35 transition-colors"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <Lightbulb className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
          <span className="text-sm font-semibold text-slate-900 dark:text-slate-100 leading-snug">
            {renderInlineSummaryText(summary)}
          </span>
        </div>
        <span className="inline-flex items-center gap-1 text-xs font-medium text-amber-700 dark:text-amber-300 shrink-0">
          <span>{open ? '收起' : '点击查看思路'}</span>
          <ChevronRight
            className={`w-4 h-4 transition-transform ${open ? 'rotate-90' : ''}`}
          />
        </span>
      </button>
      {open && (
        <div className="px-4 pb-4 pt-3 border-t border-amber-200/70 dark:border-amber-800/50 bg-white/80 dark:bg-slate-900/75 academic-prose text-[14.5px]">
          <MarkdownChunk text={body} />
        </div>
      )}
    </div>
  );
};

export const MarkdownRenderer: React.FC<MarkdownRendererProps> = memo(
  ({ content, className = '' }) => {
    const segments = useMemo(() => parseCollapsibleSegments(content || ''), [content]);

    if (segments.length === 0) {
      return <div className={`academic-prose ${className}`} />;
    }

    return (
      <div className={`academic-prose ${className}`}>
        {segments.map((seg, idx) =>
          seg.kind === 'details' ? (
            <CollapsibleThinkCard key={idx} summary={seg.summary} body={seg.body} />
          ) : (
            <MarkdownChunk key={idx} text={seg.text} />
          )
        )}
      </div>
    );
  }
);

MarkdownRenderer.displayName = 'MarkdownRenderer';

export default MarkdownRenderer;
