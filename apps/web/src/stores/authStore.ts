import { create } from 'zustand';
import { useAiTutorStore } from './aiTutorStore';
import { api, ApiError, getStoredToken, setStoredToken } from '@/lib/api';
import type { User } from '@/types/api';

export function getDefaultPortal(user: User | null): string {
  if (!user) return '/login';
  if (user.default_portal) return user.default_portal;
  if (user.role === 'super_admin') return '/console';
  if (user.role === 'coach' || user.role === 'content_author') return '/teacher';
  return '/student';
}

interface AuthState {
  user: User | null;
  token: string | null;
  initialized: boolean;
  loading: boolean;
  expiredNotice: string | null;
  init: () => Promise<void>;
  login: (username: string, password: string) => Promise<User>;
  logout: (expiredMsg?: string | null) => void;
  setUser: (user: User) => void;
  clearExpiredNotice: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  token: getStoredToken(),
  initialized: false,
  loading: false,
  expiredNotice: null,

  init: async () => {
    const token = getStoredToken();
    if (!token) {
      set({ user: null, token: null, initialized: true });
      return;
    }
    set({ loading: true });
    try {
      const user = await api.me();
      set({ user, token, initialized: true, loading: false, expiredNotice: null });
    } catch (err) {
      setStoredToken(null);
      const expiredMsg =
        err instanceof ApiError && err.code === 'ACCOUNT_EXPIRED'
          ? err.expiresAt
            ? `${err.message}（到期日 ${err.expiresAt.slice(0, 10)}）`
            : err.message
          : null;
      set({
        user: null,
        token: null,
        initialized: true,
        loading: false,
        expiredNotice: expiredMsg,
      });
    }
  },

  login: async (username, password) => {
    set({ loading: true, expiredNotice: null });
    try {
      const res = await api.login(username, password);
      setStoredToken(res.access_token);
      set({
        user: res.user,
        token: res.access_token,
        initialized: true,
        loading: false,
        expiredNotice: null,
      });
      return res.user;
    } catch (err) {
      set({ loading: false });
      throw err;
    }
  },

  logout: (expiredMsg = null) => {
    setStoredToken(null);
    useAiTutorStore.setState({ open: false, context: {}, pendingPrompt: null });
    set({
      user: null,
      token: null,
      initialized: true,
      expiredNotice: expiredMsg,
    });
  },

  setUser: (user) => set({ user }),
  clearExpiredNotice: () => set({ expiredNotice: null }),
}));
