import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, GraduationCap, Server } from 'lucide-react';
import { getDefaultPortal, useAuthStore } from '@/stores/authStore';
import { ApiError } from '@/lib/api';

export const LoginPage: React.FC = () => {
  const login = useAuthStore((s) => s.login);
  const expiredNotice = useAuthStore((s) => s.expiredNotice);
  const clearExpiredNotice = useAuthStore((s) => s.clearExpiredNotice);
  const navigate = useNavigate();

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expiredInfo, setExpiredInfo] = useState<string | null>(null);

  const isDesktop = Boolean(window.desktopExam?.isDesktopApp);
  const [serverUrl, setServerUrl] = useState('');
  const [editingServer, setEditingServer] = useState(false);

  useEffect(() => {
    if (window.desktopExam) {
      window.desktopExam.getServerUrl().then(setServerUrl).catch(() => {});
    }
  }, []);

  useEffect(() => {
    if (expiredNotice) {
      setExpiredInfo(expiredNotice);
      clearExpiredNotice();
    }
  }, [expiredNotice, clearExpiredNotice]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setSubmitting(true);
    setError(null);
    setExpiredInfo(null);
    try {
      const user = await login(username.trim(), password);
      navigate(getDefaultPortal(user), { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.code === 'ACCOUNT_EXPIRED') {
        const dateText = err.expiresAt ? `（赛年截止日：${err.expiresAt.slice(0, 10)}）` : '';
        setExpiredInfo(`${err.message}${dateText}`);
      } else {
        setError(err instanceof ApiError ? err.message : '登录失败');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleServerSave = async () => {
    if (!window.desktopExam || !serverUrl.trim()) return;
    const res = await window.desktopExam.setServerUrl(serverUrl.trim());
    if (res.ok) setEditingServer(false);
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-[var(--surface-canvas)] px-4">
      <div className="w-full max-w-[360px]">
        <div className="flex items-center justify-center gap-2.5 mb-7">
          <div className="w-9 h-9 rounded-xl bg-blue-600 flex items-center justify-center text-white shadow-sm">
            <GraduationCap className="w-5 h-5" />
          </div>
          <span className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
            智竞学堂
          </span>
        </div>

        <form
          onSubmit={handleSubmit}
          className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 shadow-card p-6 space-y-4"
        >
          <div className="space-y-1.5">
            <label
              htmlFor="login-username"
              className="block text-xs font-medium text-slate-600 dark:text-slate-300"
            >
              账号
            </label>
            <input
              id="login-username"
              type="text"
              autoComplete="username"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="用户名"
              className="w-full h-10 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500/25 focus:border-blue-600"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="login-password"
              className="block text-xs font-medium text-slate-600 dark:text-slate-300"
            >
              密码
            </label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="输入密码"
              className="w-full h-10 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500/25 focus:border-blue-600"
            />
          </div>

          {expiredInfo && (
            <div
              role="alert"
              className="text-xs text-amber-800 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800/80 px-3 py-2.5 rounded-lg flex items-start gap-2"
            >
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
              <div className="leading-relaxed">{expiredInfo}</div>
            </div>
          )}

          {error && (
            <div className="text-xs text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950/40 px-3 py-2 rounded-lg">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full h-10 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-sm font-semibold transition-colors"
          >
            {submitting ? '登录中...' : '登录'}
          </button>
        </form>

        {isDesktop && (
          <div className="mt-4 flex items-center justify-center gap-2 text-xs text-slate-400">
            <Server className="w-3.5 h-3.5" />
            {editingServer ? (
              <div className="flex items-center gap-1.5">
                <input
                  type="url"
                  value={serverUrl}
                  onChange={(e) => setServerUrl(e.target.value)}
                  className="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-mono text-slate-700 dark:text-slate-200 w-44"
                />
                <button
                  type="button"
                  onClick={handleServerSave}
                  className="text-blue-600 hover:underline font-medium"
                >
                  应用
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setEditingServer(true)}
                className="font-mono hover:text-slate-600 dark:hover:text-slate-200 transition-colors"
              >
                {serverUrl || '配置服务器'}
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default LoginPage;
