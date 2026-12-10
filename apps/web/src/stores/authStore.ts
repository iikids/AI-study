import { create } from 'zustand';
import { api, getStoredToken, setStoredToken } from '@/lib/api';
import type { User } from '@/types/api';

interface AuthState {
  user: User | null;
  token: string | null;
  initialized: boolean;
  loading: boolean;
  init: () => Promise<void>;
  login: (username: string, password: string) => Promise<User>;
  logout: () => void;
  setUser: (user: User) => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  token: getStoredToken(),
  initialized: false,
  loading: false,

  init: async () => {
    const token = getStoredToken();
    if (!token) {
      set({ user: null, token: null, initialized: true });
      return;
    }
    set({ loading: true });
    try {
      const user = await api.me();
      set({ user, token, initialized: true, loading: false });
    } catch {
      setStoredToken(null);
      set({ user: null, token: null, initialized: true, loading: false });
    }
  },

  login: async (username, password) => {
    set({ loading: true });
    try {
      const res = await api.login(username, password);
      setStoredToken(res.access_token);
      set({
        user: res.user,
        token: res.access_token,
        initialized: true,
        loading: false,
      });
      return res.user;
    } catch (err) {
      set({ loading: false });
      throw err;
    }
  },

  logout: () => {
    setStoredToken(null);
    set({ user: null, token: null, initialized: true });
  },

  setUser: (user) => set({ user }),
}));
