import React from 'react';

const CPP_KEYWORDS = new Set([
  'using',
  'namespace',
  'int',
  'long',
  'double',
  'float',
  'char',
  'bool',
  'void',
  'string',
  'auto',
  'const',
  'return',
  'if',
  'else',
  'for',
  'while',
  'do',
  'break',
  'continue',
  'switch',
  'case',
  'struct',
  'class',
  'true',
  'false',
  'vector',
  'std',
]);

const CPP_STREAMS = new Set(['cout', 'cin', 'endl', 'printf', 'scanf', 'min', 'max', 'sort', 'lower_bound', 'upper_bound']);

const TOKEN_RE =
  /(\/\/[^\n]*|#\s*[a-zA-Z_]+|<[a-zA-Z0-9_./]+>|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b\d+(?:\.\d+)?\b|\b[a-zA-Z_][a-zA-Z0-9_]*\b|<<|>>|<=|>=|==|!=|&&|\|\|)/g;

/**
 * Lightweight zero-dependency C++ syntax highlighter returning React spans.
 * Safe for both dark editor windows and deterministic Vibe video frames.
 */
export function highlightCppLine(line: string): React.ReactNode[] {
  if (!line) return ['\u00A0'];
  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  TOKEN_RE.lastIndex = 0;
  let key = 0;

  while ((match = TOKEN_RE.exec(line)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(line.slice(lastIndex, match.index));
    }
    const token = match[0];
    let cls = 'text-slate-100';

    if (token.startsWith('//')) {
      cls = 'text-emerald-400/85 italic';
    } else if (token.startsWith('#')) {
      cls = 'text-fuchsia-400 font-semibold';
    } else if (token.startsWith('<') && token.endsWith('>') && token.length > 2) {
      cls = 'text-amber-300';
    } else if (token.startsWith('"') || token.startsWith("'")) {
      cls = 'text-amber-300';
    } else if (/^\d/.test(token)) {
      cls = 'text-cyan-300 font-semibold';
    } else if (CPP_KEYWORDS.has(token)) {
      cls = 'text-violet-300 font-semibold';
    } else if (CPP_STREAMS.has(token)) {
      cls = 'text-sky-300 font-semibold';
    } else if (/^(<<|>>|<=|>=|==|!=|&&|\|\|)$/.test(token)) {
      cls = 'text-rose-300 font-bold';
    }

    nodes.push(
      <span key={key++} className={cls}>
        {token}
      </span>
    );
    lastIndex = TOKEN_RE.lastIndex;
  }

  if (lastIndex < line.length) {
    nodes.push(line.slice(lastIndex));
  }
  return nodes;
}
