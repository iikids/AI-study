import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  BookOpen,
  ChevronDown,
  ClipboardCheck,
  Compass,
  FolderKanban,
  GraduationCap,
  LogOut,
  Moon,
  Network,
  RotateCcw,
  Server,
  Settings,
  Sun,
  TerminalSquare,
  Users,
} from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useThemeStore } from '@/stores/themeStore';

export const AppShell: React.FC = () => {
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const { competition, trackCode, tracks, tracksLoaded, loadTracks, setCompetition, setTrackCode } =
    useWorkspaceStore();
  const { theme, toggleTheme } = useThemeStore();
  const navigate = useNavigate();

  const [menuOpen, setMenuOpen] = useState(false);
  const [serverModalOpen, setServerModalOpen] = useState(false);
  const [serverUrl, setServerUrl] = useState('');
  const [serverSaving, setServerSaving] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const isDesktop = Boolean(window.desktopExam?.isDesktopApp);

  useEffect(() => {
    if (!tracksLoaded) {
      loadTracks(user?.target_track_code).catch(() => {});
    }
  }, [tracksLoaded, loadTracks, user?.target_track_code]);

  useEffect(() => {
    if (!menuOpen) return;
    const onClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    window.addEventListener('mousedown', onClick);
    return () => window.removeEventListener('mousedown', onClick);
  }, [menuOpen]);

  const filteredTracks = useMemo(
    () => tracks.filter((t) => t.competition === competition),
    [tracks, competition]
  );

  const isCoachOrAbove =
    user?.role === 'coach' ||
    user?.role === 'content_author' ||
    user?.role === 'super_admin';
  const isAdminOrAuthor =
    user?.role === 'content_author' || user?.role === 'super_admin';

  const openServerConfig = async () => {
    setMenuOpen(false);
    setServerError(null);
    if (window.desktopExam) {
      const url = await window.desktopExam.getServerUrl();
      setServerUrl(url);
    }
    setServerModalOpen(true);
  };

  const saveServerConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!window.desktopExam) return;
    setServerSaving(true);
    setServerError(null);
    try {
      const res = await window.desktopExam.setServerUrl(serverUrl.trim());
      if (!res.ok) {
        setServerError('请输入有效的 http:// 或 https:// 地址');
      } else {
        setServerModalOpen(false);
      }
    } catch {
      setServerError('保存失败');
    } finally {
      setServerSaving(false);
    }
  };

  const handleLogout = () => {
    setMenuOpen(false);
    logout();
    navigate('/login', { replace: true });
  };

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[13px] font-medium transition-colors ${
      isActive
        ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
        : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800/70 hover:text-slate-900 dark:hover:text-white'
    }`;

  return (
    <div className="min-h-screen flex flex-col bg-[var(--surface-canvas)] text-[var(--text-primary)]">
      <header className="sticky top-0 z-30 h-14 border-b border-slate-200/80 dark:border-slate-800 bg-white/95 dark:bg-slate-900/95 backdrop-blur">
        <div className="h-full max-w-[1600px] mx-auto px-4 flex items-center justify-between gap-3">
          {/* Left: Brand + Competition + Track */}
          <div className="flex items-center gap-3 min-w-0">
            <Link to="/" className="flex items-center gap-2 shrink-0 group">
              <div className="w-7 h-7 rounded-lg bg-blue-600 flex items-center justify-center text-white shadow-sm">
                <GraduationCap className="w-4 h-4" />
              </div>
              <span className="font-semibold text-[15px] tracking-tight text-slate-900 dark:text-white hidden sm:inline">
                智竞学堂
              </span>
            </Link>

            <div className="h-4 w-px bg-slate-200 dark:bg-slate-700 hidden sm:block" />

            {/* OI / LLM Switcher */}
            <div className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 shrink-0">
              <button
                type="button"
                onClick={() => setCompetition('oi')}
                className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-all ${
                  competition === 'oi'
                    ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                    : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                OI 信息学
              </button>
              <button
                type="button"
                onClick={() => setCompetition('llm')}
                className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-all ${
                  competition === 'llm'
                    ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                    : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                LLM 大赛
              </button>
            </div>

            {/* Track Switcher */}
            {filteredTracks.length > 0 && (
              <select
                aria-label="选择赛段"
                value={trackCode}
                onChange={(e) => setTrackCode(e.target.value)}
                className="h-8 max-w-[190px] truncate rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 text-xs font-medium text-slate-700 dark:text-slate-200 focus:outline-none focus:border-blue-500"
              >
                {filteredTracks.map((t) => (
                  <option key={t.code} value={t.code}>
                    {t.name}
                  </option>
                ))}
              </select>
            )}
          </div>

          {/* Center: Navigation */}
          <nav className="flex items-center gap-0.5 overflow-x-auto">
            <NavLink to="/" end className={navLinkClass}>
              <Compass className="w-3.5 h-3.5" />
              <span>导学</span>
            </NavLink>
            <NavLink to="/diagnostic" className={navLinkClass}>
              <ClipboardCheck className="w-3.5 h-3.5" />
              <span>诊断</span>
            </NavLink>
            <NavLink to="/map" className={navLinkClass}>
              <Network className="w-3.5 h-3.5" />
              <span>图谱</span>
            </NavLink>
            <NavLink to="/problems" className={navLinkClass}>
              <TerminalSquare className="w-3.5 h-3.5" />
              <span>题库</span>
            </NavLink>
            <NavLink to="/mistakes" className={navLinkClass}>
              <RotateCcw className="w-3.5 h-3.5" />
              <span>错题本</span>
            </NavLink>
            <NavLink to="/exams" className={navLinkClass}>
              <BookOpen className="w-3.5 h-3.5" />
              <span>模考</span>
            </NavLink>

            {isCoachOrAbove && (
              <>
                <div className="h-4 w-px bg-slate-200 dark:bg-slate-700 mx-1" />
                <NavLink to="/coach" className={navLinkClass}>
                  <Users className="w-3.5 h-3.5" />
                  <span>督学</span>
                </NavLink>
              </>
            )}
            {isAdminOrAuthor && (
              <NavLink to="/admin" className={navLinkClass}>
                <FolderKanban className="w-3.5 h-3.5" />
                <span>教研</span>
              </NavLink>
            )}
          </nav>

          {/* Right: Theme + User Menu */}
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={toggleTheme}
              className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-100 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              title={theme === 'light' ? '深色模式' : '护眼浅色'}
              aria-label="切换主题"
            >
              {theme === 'light' ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
            </button>

            <div className="relative" ref={menuRef}>
              <button
                type="button"
                onClick={() => setMenuOpen((o) => !o)}
                className="flex items-center gap-2 h-8 pl-1.5 pr-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              >
                <span className="w-6 h-6 rounded-full bg-blue-600/10 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300 text-xs font-semibold flex items-center justify-center">
                  {(user?.display_name || user?.username || 'U').slice(0, 1)}
                </span>
                <span className="text-xs font-medium text-slate-700 dark:text-slate-200 max-w-[84px] truncate hidden md:inline">
                  {user?.display_name || user?.username}
                </span>
                <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
              </button>

              {menuOpen && (
                <div className="absolute right-0 mt-1.5 w-48 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-elevated py-1.5 z-50">
                  <div className="px-3 py-2 border-b border-slate-100 dark:border-slate-800">
                    <div className="text-xs font-semibold text-slate-900 dark:text-slate-100 truncate">
                      {user?.display_name}
                    </div>
                    <div className="text-[11px] text-slate-400 truncate">
                      @{user?.username} · {user?.role}
                    </div>
                  </div>

                  {isDesktop && (
                    <button
                      type="button"
                      onClick={openServerConfig}
                      className="w-full px-3 py-2 text-left text-xs text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-2"
                    >
                      <Server className="w-3.5 h-3.5 text-slate-400" />
                      服务器地址
                    </button>
                  )}

                  {isAdminOrAuthor && (
                    <Link
                      to="/admin"
                      onClick={() => setMenuOpen(false)}
                      className="w-full px-3 py-2 text-left text-xs text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-2"
                    >
                      <Settings className="w-3.5 h-3.5 text-slate-400" />
                      教研与网关后台
                    </Link>
                  )}

                  <button
                    type="button"
                    onClick={handleLogout}
                    className="w-full px-3 py-2 text-left text-xs text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/30 flex items-center gap-2"
                  >
                    <LogOut className="w-3.5 h-3.5" />
                    退出登录
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      <main className="flex-1 flex flex-col min-h-0">
        <Outlet />
      </main>

      {serverModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/40 backdrop-blur-[1px] flex items-center justify-center p-4">
          <form
            onSubmit={saveServerConfig}
            className="w-full max-w-sm rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-5 shadow-elevated space-y-4"
          >
            <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              服务器地址
            </div>
            <input
              type="url"
              required
              value={serverUrl}
              onChange={(e) => setServerUrl(e.target.value)}
              placeholder="http://47.103.86.6"
              className="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-sm font-mono focus:outline-none focus:border-blue-500"
            />
            {serverError && <div className="text-xs text-red-600">{serverError}</div>}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setServerModalOpen(false)}
                className="px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={serverSaving}
                className="px-3.5 py-1.5 text-xs font-medium rounded-lg bg-blue-600 hover:bg-blue-700 text-white disabled:opacity-50"
              >
                {serverSaving ? '保存中...' : '保存并重载'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

export default AppShell;
