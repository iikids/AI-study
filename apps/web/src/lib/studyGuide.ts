import all from './studyGoals.json';
import type { User } from '@/types/api';

type Guide = { steps: string[]; tryNext: string; example: string; hint: string; answer: string; tip: string };
export const guides: Record<string, Guide> = all;
export const timeOptions = [10, 20, 40] as const;
export type StudyTime = typeof timeOptions[number];

export function readerPreference(user: User | null, field: string, value?: string) {
  if (!user) return null;
  const key = ['oi-reader', user.tenant_id, user.id, field].map(encodeURIComponent).join(':');
  try {
    if (value !== undefined) localStorage.setItem(key, value);
    return localStorage.getItem(key);
  } catch {
    // Private browsing can disable persistent storage. Reading should still work.
    return null;
  }
}

export function studyTime(user: User | null): StudyTime {
  const time = Number(readerPreference(user, 'minutes'));
  return timeOptions.find(m => m === time) || (user?.learning_pace === 'primary' ? 10 : 20);
}

// Split only at top-level lesson headings outside examples and expandable notes.
export function readingSections(md: string) {
  const parts: string[][] = [[]];
  let fence = '';
  let depth = 0;
  for (const line of md.split('\n')) {
    const delimiter = line.match(/^\s*(\x60{3,}|~{3,})/)?.[1];
    if (delimiter && !fence) fence = delimiter;
    else if (fence && delimiter?.startsWith(fence)) fence = '';
    else if (!fence) {
      if (depth === 0 && /^##\s+/.test(line) && parts[parts.length - 1].join('').trim()) parts.push([]);
      depth += (line.match(/<details\b/gi) || []).length - (line.match(/<\/details>/gi) || []).length;
    }
    parts[parts.length - 1].push(line);
  }
  return parts.map(chunk => chunk.join('\n')).filter(s => s.trim());
}
