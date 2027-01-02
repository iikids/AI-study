import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import { Check, ChevronRight, Code2, Copy, Lightbulb, Sparkles, X, ZoomIn } from 'lucide-react';
import { highlightCppLine } from '@/lib/cppHighlight';
import { useAiTutorStore, type AiActionHint } from '@/stores/aiTutorStore';

interface MarkdownRendererProps {
  content: string;
  className?: string;
  enableSelectionAsk?: boolean;
}

type MarkdownSegment =
  | { kind: 'markdown'; text: string }
  | { kind: 'details'; summary: string; body: string };

const HTML_ENTITY_MAP: Record<string, string> = {
  '&lt;': '<',
  '&gt;': '>',
  '&amp;': '&',
  '&quot;': '"',
  '&#39;': "'",
  '&apos;': "'",
  '&nbsp;': ' ',
};

function decodeHtmlEntities(str: string): string {
  return str.replace(/&(lt|gt|amp|quot|#39|apos|nbsp);/gi, (m) => {
    const low = m.toLowerCase();
    return HTML_ENTITY_MAP[low] ?? m;
  });
}

function isSafeUrl(url: string): boolean {
  const trimmed = url.trim().toLowerCase();
  return (
    trimmed.startsWith('http://') ||
    trimmed.startsWith('https://') ||
    trimmed.startsWith('/') ||
    trimmed.startsWith('./') ||
    trimmed.startsWith('data:image/')
  );
}

function detectCodeLang(rawLang: string | undefined, body: string): string {
  const norm = (rawLang || '').trim().toLowerCase();
  if (!norm || norm === 'language' || norm === 'plain' || norm === 'none') {
    if (/(#include\s*<|\bint\s+main\s*\(|\bstd::|\bcout\s*<<|\bcin\s*>>)/.test(body)) {
      return 'cpp';
    }
    return 'text';
  }
  if (norm === 'c++' || norm === 'cxx' || norm === 'cc') return 'cpp';
  return norm;
}

/**
 * Zero-XSS double-insurance fallback converting legacy raw HTML fragments
 * (`<h2>`, `<p>`, `<br />`, `<pre><code class="language-input1">`, `<strong>`, `<ul>/<li>`,
 * `&lt;/&gt;/&nbsp;`, literal ```` ```language ```` fences) into clean Markdown without
 * enabling `rehype-raw`. Preserves fenced code blocks and C++ `#include <iostream>`.
 */
function normalizeLegacyHtmlToMarkdown(raw: string): string {
  if (!raw) return '';

  // Step 1: Split around existing fenced code blocks so C++ headers like <iostream> stay intact
  const parts = raw.split(/(```[^\n]*\n[\s\S]*?```)/g);

  return parts
    .map((part, idx) => {
      // Odd indices are existing fenced blocks: only fix literal ```language labels
      if (idx % 2 === 1) {
        return part.replace(/^```([^\n]*)\n([\s\S]*?)```$/, (_m, lang: string, body: string) => {
          const cleanLang = detectCodeLang(lang, body);
          return `\`\`\`${cleanLang}\n${body}\`\`\``;
        });
      }

      const hasLegacyHtml =
        /<\/?(?:h[1-6]|p|br|pre|code|strong|b|em|i|ul|ol|li|div|span|section|blockquote|hr|img|a|table|thead|tbody|tr|td|th)\b/i.test(
          part
        );
      const hasEntities = /&(lt|gt|nbsp|quot|#39|apos);/i.test(part);

      if (!hasLegacyHtml && !hasEntities) {
        return part;
      }

      let s = part;

      // Convert <pre><code class="language-xxx">...</code></pre> first
      s = s.replace(
        /<pre\b[^>]*>\s*<code\b(?:\s+[^>]*?class=["'][^"']*language-([a-zA-Z0-9_+-]+)[^"']*["'])?[^>]*>([\s\S]*?)<\/code>\s*<\/pre>/gi,
        (_m, lang: string | undefined, inner: string) => {
          const decoded = decodeHtmlEntities(inner.replace(/<br\s*\/?>/gi, '\n')).replace(
            /^\n+|\n+$/g,
            ''
          );
          const cleanLang = detectCodeLang(lang, decoded);
          return `\n\n\`\`\`${cleanLang}\n${decoded}\n\`\`\`\n\n`;
        }
      );

      // Convert standalone <pre>...</pre>
      s = s.replace(/<pre\b[^>]*>([\s\S]*?)<\/pre>/gi, (_m, inner: string) => {
        const decoded = decodeHtmlEntities(
          inner.replace(/<br\s*\/?>/gi, '\n').replace(/<\/?code\b[^>]*>/gi, '')
        ).replace(/^\n+|\n+$/g, '');
        const cleanLang = detectCodeLang('', decoded);
        return `\n\n\`\`\`${cleanLang}\n${decoded}\n\`\`\`\n\n`;
      });

      // Convert headings <h1>..<h6>
      s = s.replace(/<h([1-6])\b[^>]*>([\s\S]*?)<\/h\1>/gi, (_m, lv: string, inner: string) => {
        const hashes = '#'.repeat(Number(lv));
        return `\n\n${hashes} ${inner.trim()}\n\n`;
      });

      // Inline formatting
      s = s.replace(/<(?:strong|b)\b[^>]*>([\s\S]*?)<\/(?:strong|b)>/gi, '**$1**');
      s = s.replace(/<(?:em|i)\b[^>]*>([\s\S]*?)<\/(?:em|i)>/gi, '*$1*');
      s = s.replace(/<code\b[^>]*>([\s\S]*?)<\/code>/gi, (_m, inner: string) => {
        return `\`${decodeHtmlEntities(inner)}\``;
      });

      // Safe images & links
      s = s.replace(/<img\b([^>]*?)\/?>/gi, (_m, attrs: string) => {
        const srcMatch = attrs.match(/src=["']([^"']+)["']/i);
        const altMatch = attrs.match(/alt=["']([^"']*)["']/i);
        if (srcMatch && isSafeUrl(srcMatch[1])) {
          return `\n\n![${altMatch?.[1] || ''}](${srcMatch[1]})\n\n`;
        }
        return '';
      });
      s = s.replace(
        /<a\b[^>]*href=["']([^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi,
        (_m, href: string, label: string) => {
          if (!isSafeUrl(href)) return label;
          return `[${label.trim()}](${href})`;
        }
      );

      // Lists, blockquotes, paragraphs, line breaks
      s = s.replace(/<hr\s*\/?>/gi, '\n\n---\n\n');
      s = s.replace(/<br\s*\/?>/gi, '\n');
      s = s.replace(/<li\b[^>]*>([\s\S]*?)<\/li>/gi, (_m, inner: string) => {
        return `\n- ${inner.trim()}`;
      });
      s = s.replace(/<\/?(?:ul|ol)\b[^>]*>/gi, '\n');
      s = s.replace(/<blockquote\b[^>]*>([\s\S]*?)<\/blockquote>/gi, (_m, inner: string) => {
        const quoted = inner
          .trim()
          .split('\n')
          .map((line) => `> ${line}`)
          .join('\n');
        return `\n\n${quoted}\n\n`;
      });
      s = s.replace(/<p\b[^>]*>([\s\S]*?)<\/p>/gi, (_m, inner: string) => `\n\n${inner.trim()}\n\n`);
      s = s.replace(/<\/?(?:div|span|section|article|header|footer)\b[^>]*>/gi, '\n');

      // Decode entities safely (ReactMarkdown never executes raw HTML)
      s = decodeHtmlEntities(s);
      s = s.replace(/\n{3,}/g, '\n\n');
      return s;
    })
    .join('');
}

function cleanThinkSummary(rawSummary?: string): string {
  const stripped = (rawSummary || '').replace(/<\/?[^>]+>/g, '').trim();
  if (!stripped) return '想一想';
  const cleaned = stripped
    .replace(/^先合上(?:讲义|书本|课本|笔记)?想一想/g, '想一想')
    .replace(/^合上(?:讲义|书本|课本|笔记)想一想/g, '想一想')
    .replace(/^先想一想[，,：:\s]*点击查看参考思路$/g, '想一想')
    .trim();
  return cleaned || '想一想';
}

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
        segments.push({ kind: 'markdown', text: normalizeLegacyHtmlToMarkdown(before) });
      }
    }
    const isHtmlDetails = match[0].startsWith('<');
    const summaryText = cleanThinkSummary(isHtmlDetails ? match[1] : match[3]);
    const bodyText = normalizeLegacyHtmlToMarkdown((isHtmlDetails ? match[2] : match[4])?.trim() || '');
    segments.push({
      kind: 'details',
      summary: summaryText,
      body: bodyText,
    });
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < raw.length) {
    const tail = raw.slice(lastIndex);
    if (tail.trim() || segments.length === 0) {
      segments.push({ kind: 'markdown', text: normalizeLegacyHtmlToMarkdown(tail) });
    }
  }

  return segments;
}

function extractCodeMeta(children: React.ReactNode): { text: string; lang: string } {
  let lang = '';
  const extractText = (node: React.ReactNode): string => {
    if (typeof node === 'string') return node;
    if (typeof node === 'number') return String(node);
    if (Array.isArray(node)) return node.map(extractText).join('');
    if (React.isValidElement(node)) {
      const props = node.props as { className?: string; children?: React.ReactNode };
      if (!lang && typeof props.className === 'string') {
        const m = props.className.match(/language-([a-zA-Z0-9_+-]+)/i);
        if (m) lang = m[1].toLowerCase();
      }
      return extractText(props.children);
    }
    return '';
  };
  const text = extractText(children).replace(/\n$/, '');
  return { text, lang };
}

function formatCodeBadge(lang: string): string | null {
  if (!lang || lang === 'text' || lang === 'plain' || lang === 'language') return null;
  if (lang === 'cpp' || lang === 'c++' || lang === 'cc' || lang === 'cxx' || lang === 'c') {
    return 'C++';
  }
  if (lang === 'python' || lang === 'py' || lang === 'python3') return 'Python';
  const inputM = lang.match(/^input(\d*)$/i);
  if (inputM) return inputM[1] ? `样例输入 ${inputM[1]}` : '样例输入';
  const outputM = lang.match(/^output(\d*)$/i);
  if (outputM) return outputM[1] ? `样例输出 ${outputM[1]}` : '样例输出';
  return lang.toUpperCase();
}

const CodeBlock: React.FC<{ children?: React.ReactNode }> = ({ children }) => {
  const [copied, setCopied] = useState(false);
  const { text, lang } = useMemo(() => extractCodeMeta(children), [children]);

  const isCpp =
    lang === 'cpp' ||
    lang === 'c++' ||
    lang === 'c' ||
    lang === 'cc' ||
    lang === 'cxx' ||
    ((!lang || lang === 'language') &&
      /(#include\s*<|\bint\s+main\s*\(|\bcout\s*<<|\bcin\s*>>)/.test(text));

  const badge = formatCodeBadge(isCpp ? 'cpp' : lang);

  const handleCopy = () => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    });
  };

  if (isCpp) {
    const lines = text.replace(/\r\n/g, '\n').split('\n');
    return (
      <div
        data-testid="markdown-cpp-codeblock"
        className="not-prose my-3.5 rounded-xl bg-[#0F172A] border border-slate-800 overflow-hidden shadow-sm"
      >
        <div className="px-3.5 py-1.5 border-b border-slate-800/90 bg-slate-900/90 flex items-center justify-between gap-2">
          <span className="text-[11px] font-mono font-semibold text-sky-300">
            {badge || 'C++'}
          </span>
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] rounded bg-slate-800 hover:bg-slate-700 text-slate-200 transition-colors"
            title="复制代码"
          >
            {copied ? (
              <Check className="w-3 h-3 text-emerald-400" />
            ) : (
              <Copy className="w-3 h-3" />
            )}
            {copied ? '已复制' : '复制'}
          </button>
        </div>
        <div className="overflow-x-auto py-3 px-2 font-mono text-[13px] leading-6">
          {lines.map((line, i) => (
            <div key={i} className="flex items-start gap-3 px-2 hover:bg-slate-800/45 rounded">
              <span className="w-7 text-right text-slate-500 select-none shrink-0 tabular-nums text-xs leading-6">
                {i + 1}
              </span>
              <span className="whitespace-pre text-slate-100">{highlightCppLine(line)}</span>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (badge) {
    return (
      <div className="not-prose my-3 rounded-xl bg-[#0F172A] border border-slate-800 overflow-hidden shadow-sm">
        <div className="px-3.5 py-1.5 border-b border-slate-800/90 bg-slate-900/90 flex items-center justify-between gap-2">
          <span className="text-[11px] font-mono font-semibold text-slate-300">{badge}</span>
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] rounded bg-slate-800 hover:bg-slate-700 text-slate-200 transition-colors"
            title="复制"
          >
            {copied ? (
              <Check className="w-3 h-3 text-emerald-400" />
            ) : (
              <Copy className="w-3 h-3" />
            )}
            {copied ? '已复制' : '复制'}
          </button>
        </div>
        <pre className="p-3.5 text-[13px] leading-6 font-mono text-slate-100 overflow-x-auto whitespace-pre">
          {text}
        </pre>
      </div>
    );
  }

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

interface LightboxImage {
  src: string;
  alt: string;
}

const MarkdownChunk: React.FC<{
  text: string;
  onZoomImage: (img: LightboxImage) => void;
}> = ({ text, onZoomImage }) => (
  <ReactMarkdown
    remarkPlugins={[remarkGfm, remarkMath]}
    rehypePlugins={[rehypeKatex]}
    components={{
      pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
      table: ({ children }) => (
        <div className="my-3 w-full max-w-full overflow-x-auto">
          <table className="w-full">{children}</table>
        </div>
      ),
      img: ({ src, alt }) => {
        if (!src) return null;
        const safeAlt = alt || '';
        return (
          <span className="block my-4 text-center">
            <span className="relative inline-block group/img max-w-full">
              <img
                src={src}
                alt={safeAlt}
                loading="lazy"
                onClick={() => onZoomImage({ src, alt: safeAlt })}
                className="rounded-xl border border-slate-200/80 dark:border-slate-700/80 shadow-sm max-w-full max-h-[460px] object-contain mx-auto bg-white p-2 cursor-zoom-in transition-shadow hover:shadow-md"
              />
              <span className="pointer-events-none absolute right-3 bottom-3 inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-900/70 text-white text-[11px] opacity-0 group-hover/img:opacity-100 transition-opacity">
                <ZoomIn className="w-3 h-3" />
                点击放大
              </span>
            </span>
            {safeAlt && (
              <span className="block mt-1.5 text-xs text-slate-500 dark:text-slate-400">
                {safeAlt}
              </span>
            )}
          </span>
        );
      },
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

const CollapsibleThinkCard: React.FC<{
  summary: string;
  body: string;
  onZoomImage: (img: LightboxImage) => void;
}> = ({ summary, body, onZoomImage }) => {
  const [open, setOpen] = useState(false);
  const isAdvancedTopic = /拔高|微专题|进阶/.test(summary);

  return (
    <div
      data-testid="collapsible-think-card"
      className={`not-prose my-3.5 rounded-xl border overflow-hidden ${
        isAdvancedTopic
          ? 'border-indigo-200/90 dark:border-indigo-800/70 bg-indigo-50/40 dark:bg-indigo-950/20'
          : 'border-amber-200/90 dark:border-amber-800/70 bg-amber-50/45 dark:bg-amber-950/20'
      }`}
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className={`w-full px-4 py-3 text-left flex items-center justify-between gap-3 transition-colors ${
          isAdvancedTopic
            ? 'hover:bg-indigo-50/90 dark:hover:bg-indigo-950/35'
            : 'hover:bg-amber-50/90 dark:hover:bg-amber-950/35'
        }`}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          {isAdvancedTopic ? (
            <Sparkles className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
          ) : (
            <Lightbulb className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
          )}
          <span className="text-sm font-semibold text-slate-900 dark:text-slate-100 leading-snug">
            {renderInlineSummaryText(summary)}
          </span>
        </div>
        <span
          className={`inline-flex items-center gap-1 text-xs font-medium shrink-0 ${
            isAdvancedTopic
              ? 'text-indigo-700 dark:text-indigo-300'
              : 'text-amber-700 dark:text-amber-300'
          }`}
        >
          <span>{open ? '收起' : isAdvancedTopic ? '展开微专题' : '查看思路'}</span>
          <ChevronRight
            className={`w-4 h-4 transition-transform ${open ? 'rotate-90' : ''}`}
          />
        </span>
      </button>
      {open && (
        <div
          className={`px-4 pb-4 pt-3 border-t bg-white/85 dark:bg-slate-900/75 academic-prose text-[14.5px] ${
            isAdvancedTopic
              ? 'border-indigo-200/70 dark:border-indigo-800/50'
              : 'border-amber-200/70 dark:border-amber-800/50'
          }`}
        >
          <MarkdownChunk text={body} onZoomImage={onZoomImage} />
        </div>
      )}
    </div>
  );
};

interface SelectionPopupState {
  text: string;
  x: number;
  y: number;
  looksLikeCode: boolean;
  openedAt: number;
}

function isSelectionAskAllowedByRoute(): boolean {
  if (typeof window === 'undefined') return false;
  const path = window.location.pathname || '';
  if (
    path.startsWith('/exams/') ||
    path.startsWith('/student/exam') ||
    path.startsWith('/student/test') ||
    path.startsWith('/parent-report') ||
    path.startsWith('/login')
  ) {
    return false;
  }
  return path.startsWith('/student');
}

export const MarkdownRenderer: React.FC<MarkdownRendererProps> = memo(
  ({ content, className = '', enableSelectionAsk = true }) => {
    const segments = useMemo(() => parseCollapsibleSegments(content || ''), [content]);
    const [zoomImage, setZoomImage] = useState<LightboxImage | null>(null);
    const [selectionPopup, setSelectionPopup] = useState<SelectionPopupState | null>(null);
    const containerRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
      if (!zoomImage) return;
      const onKeyDown = (e: KeyboardEvent) => {
        if (e.key === 'Escape') setZoomImage(null);
      };
      window.addEventListener('keydown', onKeyDown);
      return () => window.removeEventListener('keydown', onKeyDown);
    }, [zoomImage]);

    useEffect(() => {
      if (!selectionPopup) return;
      const openedAt = selectionPopup.openedAt;
      const dismiss = () => setSelectionPopup(null);
      const onKeyDown = (e: KeyboardEvent) => {
        if (e.key === 'Escape') dismiss();
      };
      const onMouseDown = (e: MouseEvent) => {
        const target = e.target as HTMLElement | null;
        if (target?.closest('[data-testid="highlight-ask-popover"]')) return;
        dismiss();
      };
      const onScroll = () => {
        // Ignore micro-scrolls or programmatic scrollIntoView right as popup opens
        if (Date.now() - openedAt < 280) return;
        dismiss();
      };
      window.addEventListener('keydown', onKeyDown);
      window.addEventListener('mousedown', onMouseDown);
      window.addEventListener('scroll', onScroll, true);
      return () => {
        window.removeEventListener('keydown', onKeyDown);
        window.removeEventListener('mousedown', onMouseDown);
        window.removeEventListener('scroll', onScroll, true);
      };
    }, [selectionPopup]);

    const handleMouseUp = useCallback(() => {
      if (!enableSelectionAsk || !isSelectionAskAllowedByRoute()) return;
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
        setSelectionPopup(null);
        return;
      }
      const container = containerRef.current;
      if (!container) return;
      const range = sel.getRangeAt(0);
      if (!container.contains(range.commonAncestorContainer)) return;

      const text = sel.toString().replace(/\s+/g, ' ').trim();
      if (text.length < 2 || text.length > 300) {
        setSelectionPopup(null);
        return;
      }

      const rect = range.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) return;

      const centerX = Math.max(150, Math.min(window.innerWidth - 150, rect.left + rect.width / 2));
      const topY = Math.max(64, rect.top - 10);
      const looksLikeCode =
        /[;{}()<>=[\]#]|<<|>>|\b(cin|cout|for|while|if|int|long|vector|return|void|struct)\b/.test(
          text
        );

      setSelectionPopup({ text, x: centerX, y: topY, looksLikeCode, openedAt: Date.now() });
    }, [enableSelectionAsk]);

    const triggerSelectionAsk = (actionHint: AiActionHint, message: string) => {
      if (!selectionPopup) return;
      const selectedText = selectionPopup.text;
      setSelectionPopup(null);
      window.getSelection()?.removeAllRanges();
      useAiTutorStore.getState().askWithSelection({
        selectedText,
        actionHint,
        message,
      });
    };

    if (segments.length === 0) {
      return <div className={`academic-prose ${className}`} />;
    }

    return (
      <>
        <div
          ref={containerRef}
          onMouseUp={handleMouseUp}
          onKeyUp={(event) => {
            if (event.key === 'Shift') handleMouseUp();
          }}
          className={`academic-prose ${className}`}
        >
          {segments.map((seg, idx) =>
            seg.kind === 'details' ? (
              <CollapsibleThinkCard
                key={idx}
                summary={seg.summary}
                body={seg.body}
                onZoomImage={setZoomImage}
              />
            ) : (
              <MarkdownChunk key={idx} text={seg.text} onZoomImage={setZoomImage} />
            )
          )}
        </div>

        {/* Highlight-to-Ask Floating Bubble (rendered in portal so ancestor transforms never clip fixed coords) */}
        {selectionPopup &&
          typeof document !== 'undefined' &&
          createPortal(
            <div
              data-testid="highlight-ask-popover"
              onMouseDown={(e) => e.preventDefault()}
              style={{
                left: `${selectionPopup.x}px`,
                top: `${selectionPopup.y}px`,
                transform: 'translate(-50%, -100%)',
              }}
              className="fixed z-[65] inline-flex items-center gap-1 p-1 rounded-full border border-slate-200 dark:border-slate-700 bg-white/95 dark:bg-slate-900/95 backdrop-blur-md shadow-xl text-xs"
            >
              <button
                type="button"
                data-testid="highlight-ask-explain"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => triggerSelectionAsk('explain', '这段内容是什么意思？请帮我通俗讲透。')}
                className="px-2.5 py-1 rounded-full hover:bg-blue-50 dark:hover:bg-blue-950/60 text-slate-700 dark:text-slate-200 hover:text-blue-600 dark:hover:text-sky-400 font-medium inline-flex items-center gap-1 transition-colors whitespace-nowrap"
              >
                <Sparkles className="w-3 h-3 text-blue-600 dark:text-sky-400" />
                这段啥意思
              </button>
              <span className="w-px h-3.5 bg-slate-200 dark:bg-slate-700" />
              <button
                type="button"
                data-testid="highlight-ask-analogy"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() =>
                  triggerSelectionAsk('analogy', '能举一个具体小例子带我走一遍这段内容吗？')
                }
                className="px-2.5 py-1 rounded-full hover:bg-blue-50 dark:hover:bg-blue-950/60 text-slate-700 dark:text-slate-200 hover:text-blue-600 dark:hover:text-sky-400 font-medium transition-colors whitespace-nowrap"
              >
                🎯 举个例子
              </button>
              <span className="w-px h-3.5 bg-slate-200 dark:bg-slate-700" />
              <button
                type="button"
                data-testid="highlight-ask-code"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() =>
                  triggerSelectionAsk('code_walkthrough', '请帮我逐行拆解这段代码的含义与执行过程。')
                }
                className={`px-2.5 py-1 rounded-full font-medium inline-flex items-center gap-1 transition-colors whitespace-nowrap ${
                  selectionPopup.looksLikeCode
                    ? 'bg-blue-600 text-white hover:bg-blue-700'
                    : 'text-slate-700 dark:text-slate-200 hover:bg-blue-50 dark:hover:bg-blue-950/60 hover:text-blue-600 dark:hover:text-sky-400'
                }`}
              >
                <Code2 className="w-3 h-3" />
                拆解代码
              </button>
            </div>,
            document.body
          )}

        {/* Click-to-zoom Image Lightbox */}
        {zoomImage && (
          <div
            data-testid="markdown-image-lightbox"
            role="dialog"
            aria-modal="true"
            aria-label={zoomImage.alt || '图片预览'}
            onClick={() => setZoomImage(null)}
            className="fixed inset-0 z-[70] bg-slate-950/80 backdrop-blur-sm flex flex-col items-center justify-center p-6 cursor-zoom-out"
          >
            <button
              type="button"
              onClick={() => setZoomImage(null)}
              aria-label="关闭预览"
              className="absolute top-4 right-4 p-2 rounded-full bg-white/15 hover:bg-white/25 text-white transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
            <img
              src={zoomImage.src}
              alt={zoomImage.alt}
              onClick={(e) => e.stopPropagation()}
              className="max-w-[92vw] max-h-[84vh] object-contain rounded-2xl bg-white p-3 shadow-2xl cursor-default"
            />
            {zoomImage.alt && (
              <div className="mt-3 px-4 py-1.5 rounded-full bg-slate-900/75 text-white text-xs max-w-2xl text-center">
                {zoomImage.alt}
              </div>
            )}
          </div>
        )}
      </>
    );
  }
);

MarkdownRenderer.displayName = 'MarkdownRenderer';

export default MarkdownRenderer;
