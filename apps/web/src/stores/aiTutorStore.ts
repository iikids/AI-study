import { create } from 'zustand';

export type AiActionHint = 'explain' | 'analogy' | 'code_walkthrough';

export interface AiTutorContextPayload {
  lessonId?: string | null;
  problemId?: string | null;
  code?: string | null;
  promptDraft?: string | null;
  lastVerdict?: string | null;
  contextLabel?: string | null;
}

export interface PendingAiPrompt {
  id: number;
  message: string;
  selectedText?: string | null;
  actionHint?: AiActionHint | null;
}

interface AiTutorState {
  open: boolean;
  context: AiTutorContextPayload;
  pendingPrompt: PendingAiPrompt | null;
  setOpen: (open: boolean) => void;
  toggleOpen: () => void;
  setContext: (next: AiTutorContextPayload) => void;
  patchContext: (patch: Partial<AiTutorContextPayload>) => void;
  clearContext: () => void;
  askWithSelection: (payload: {
    selectedText: string;
    actionHint: AiActionHint;
    message: string;
  }) => void;
  clearPendingPrompt: (id?: number) => void;
}

let promptSeq = 1;

export const useAiTutorStore = create<AiTutorState>((set) => ({
  open: false,
  context: {},
  pendingPrompt: null,

  setOpen: (open) => set({ open }),
  toggleOpen: () => set((s) => ({ open: !s.open })),

  setContext: (next) => set({ context: next }),

  patchContext: (patch) =>
    set((s) => ({
      context: { ...s.context, ...patch },
    })),

  clearContext: () => set({ context: {} }),

  askWithSelection: ({ selectedText, actionHint, message }) =>
    set({
      open: true,
      pendingPrompt: {
        id: ++promptSeq,
        message,
        selectedText,
        actionHint,
      },
    }),

  clearPendingPrompt: (id) =>
    set((s) => {
      if (id !== undefined && s.pendingPrompt?.id !== id) return s;
      return { pendingPrompt: null };
    }),
}));
