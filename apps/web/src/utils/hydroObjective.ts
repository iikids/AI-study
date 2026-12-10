export type ObjectiveWidgetKind = 'select' | 'multiselect' | 'input';

export interface ObjectiveOption {
  key: string; // 'A', 'B', 'C', 'D', ...
  label: string;
}

export interface ObjectiveMarkdownSegment {
  type: 'markdown';
  content: string;
}

export interface ObjectiveQuestionSegment {
  type: 'question';
  id: string; // e.g., '1', '2'
  kind: ObjectiveWidgetKind;
  options: ObjectiveOption[];
}

export type ObjectiveSegment = ObjectiveMarkdownSegment | ObjectiveQuestionSegment;

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
const TAG_RE = /\{\{\s*(select|multiselect|input)\(\s*([^)]+?)\s*\)\s*\}\}/;
const OPTION_LINE_RE = /^\s*[-*]\s+(.*)$/;
const EXPLICIT_KEY_RE = /^([A-Z])(?:\s*[.、:：)\]]\s*|\s+)(.*)$/;

/**
 * Parses Hydro-compatible objective markdown containing:
 * - {{ select(n) }} followed by markdown bullet options (- A. ... or - ...)
 * - {{ multiselect(n) }} followed by markdown bullet options
 * - {{ input(n) }} inline or block fill-in-the-blank
 */
export function parseHydroObjective(markdown: string): ObjectiveSegment[] {
  const lines = markdown.replace(/\r\n/g, '\n').split('\n');
  const segments: ObjectiveSegment[] = [];
  let mdBuffer: string[] = [];

  const flushMd = () => {
    const joined = mdBuffer.join('\n').trim();
    if (joined) {
      segments.push({ type: 'markdown', content: joined });
    }
    mdBuffer = [];
  };

  let i = 0;
  let inFence = false;

  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      inFence = !inFence;
      mdBuffer.push(line);
      i += 1;
      continue;
    }

    if (inFence) {
      mdBuffer.push(line);
      i += 1;
      continue;
    }

    const match = line.match(TAG_RE);
    if (!match) {
      mdBuffer.push(line);
      i += 1;
      continue;
    }

    const kind = match[1] as ObjectiveWidgetKind;
    const rawId = match[2].trim();
    const before = line.slice(0, match.index).trim();
    const after = line.slice((match.index ?? 0) + match[0].length).trim();

    if (before) {
      mdBuffer.push(before);
    }
    flushMd();

    if (kind === 'input') {
      segments.push({
        type: 'question',
        id: rawId,
        kind: 'input',
        options: [],
      });
      if (after) {
        if (TAG_RE.test(after)) {
          lines[i] = after;
          continue;
        }
        mdBuffer.push(after);
      }
      i += 1;
      continue;
    }

    // select / multiselect: consume subsequent bullet list options
    if (after) {
      mdBuffer.push(after);
      flushMd();
    }

    const options: ObjectiveOption[] = [];
    i += 1;
    // Allow at most one blank line between {{ select(n) }} and its bullet options
    if (i < lines.length && lines[i].trim() === '' && i + 1 < lines.length && OPTION_LINE_RE.test(lines[i + 1])) {
      i += 1;
    }

    while (i < lines.length) {
      const optMatch = lines[i].match(OPTION_LINE_RE);
      if (!optMatch) break;
      const rawText = optMatch[1].trim();
      const explicit = rawText.match(EXPLICIT_KEY_RE);
      if (explicit) {
        options.push({ key: explicit[1], label: explicit[2].trim() });
      } else {
        const key = LETTERS[options.length] ?? String(options.length + 1);
        options.push({ key, label: rawText });
      }
      i += 1;
    }

    // Fallback default options A-D if markdown omitted list items
    const finalOptions =
      options.length > 0
        ? options
        : ['A', 'B', 'C', 'D'].map((key) => ({ key, label: `选项 ${key}` }));

    segments.push({
      type: 'question',
      id: rawId,
      kind,
      options: finalOptions,
    });
  }

  flushMd();
  return segments;
}

export function extractObjectiveQuestionIds(markdown: string): string[] {
  return parseHydroObjective(markdown)
    .filter((s): s is ObjectiveQuestionSegment => s.type === 'question')
    .map((s) => s.id);
}
