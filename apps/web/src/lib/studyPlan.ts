import { request, getStoredToken } from './api';
import type { StudyTime } from './studyGuide';

export const modes = {
  early: '短句大字',
  guided: '一步一步读',
  standard: '普通讲解',
  contest: '先看挑战',
} as const;
export const goals = { learn: '按课往下学', practice: '多做练习', exam: '准备考试' } as const;
export type Mode = keyof typeof modes;
export interface Plan {
  reading_mode: Mode;
  goal: keyof typeof goals;
  minutes: StudyTime;
  node_id: string | null;
  step: 'lecture' | 'drill' | null;
  checkpoint: number;
}
const endpoint = '/student/study-plan';
let queue = Promise.resolve();
export const getPlan = () => request<Plan>(endpoint);
export function savePlan(change: Partial<Plan>) {
  const token = getStoredToken();
  const task = queue.then(() => {
    if (!token || token !== getStoredToken()) throw new Error('账号已切换');
    return request<Plan>(endpoint, { method: 'PATCH', body: JSON.stringify(change) });
  });
  queue = task.then(() => undefined, () => undefined);
  return task;
}
