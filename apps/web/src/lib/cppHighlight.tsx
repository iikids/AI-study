import React from 'react';

const CPP_KEYWORDS = new Set([
  'using',
  'namespace',
  'int',
  'long',
  'short',
  'unsigned',
  'signed',
  'double',
  'float',
  'char',
  'bool',
  'void',
  'string',
  'auto',
  'const',
  'constexpr',
  'static',
  'extern',
  'inline',
  'typedef',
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
  'default',
  'struct',
  'class',
  'public',
  'private',
  'operator',
  'template',
  'typename',
  'new',
  'delete',
  'sizeof',
  'true',
  'false',
  'nullptr',
  'NULL',
  'std',
]);

const CPP_STL_TYPES = new Set([
  'vector',
  'queue',
  'priority_queue',
  'deque',
  'stack',
  'map',
  'unordered_map',
  'multimap',
  'set',
  'unordered_set',
  'multiset',
  'pair',
  'tuple',
  'array',
  'bitset',
  'list',
  'size_t',
  'll',
  'pii',
]);

const CPP_STREAMS = new Set([
  'cout',
  'cin',
  'cerr',
  'endl',
  'ios',
  'sync_with_stdio',
  'tie',
  'fixed',
  'setprecision',
  'getline',
  'printf',
  'scanf',
  'puts',
  'getchar',
  'putchar',
  'freopen',
  'min',
  'max',
  'swap',
  'abs',
  'fabs',
  'sqrt',
  'pow',
  'gcd',
  '__gcd',
  'sort',
  'stable_sort',
  'reverse',
  'unique',
  'lower_bound',
  'upper_bound',
  'binary_search',
  'next_permutation',
  'nth_element',
  'fill',
  'memset',
  'memcpy',
  'push_back',
  'emplace_back',
  'pop_back',
  'push',
  'pop',
  'top',
  'front',
  'back',
  'size',
  'empty',
  'clear',
  'resize',
  'reserve',
  'begin',
  'end',
  'insert',
  'erase',
  'find',
  'count',
  'make_pair',
  'first',
  'second',
  'substr',
  'length',
  'stoi',
  'stoll',
  'to_string',
]);

const TOKEN_RE =
  /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|#\s*[a-zA-Z_]+|<[a-zA-Z0-9_./]+>|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b0x[0-9a-fA-F]+\b|\b\d+(?:\.\d+)?(?:e[+-]?\d+)?(?:LL|ll|ULL|ull)?\b|\b[a-zA-Z_][a-zA-Z0-9_]*\b|<<|>>|<=|>=|==|!=|&&|\|\||->|::)/g;

/**
 * Lightweight zero-dependency C++ syntax highlighter returning React spans.
 * Safe for dark code blocks, MarkdownRenderer, GoldenExampleCard, QuickCheckPanel,
 * TemplateCheatsheetDrawer, and deterministic Vibe video frames.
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

    if (token.startsWith('//') || token.startsWith('/*')) {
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
    } else if (CPP_STL_TYPES.has(token)) {
      cls = 'text-teal-300 font-semibold';
    } else if (CPP_STREAMS.has(token)) {
      cls = 'text-sky-300 font-semibold';
    } else if (/^(<<|>>|<=|>=|==|!=|&&|\|\||->|::)$/.test(token)) {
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
