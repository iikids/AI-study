import { ClassroomHelp } from '@/components/ClassroomHelp';
import React, { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Award,
  BookOpen,
  ChevronDown,
  ClipboardCheck,
  GraduationCap,
  Home,
  LogOut,
  Moon,
  Server,
  Sparkles,
  Sun,
  Target,
} from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useThemeStore } from '@/stores/themeStore';
import { useAiTutorStore } from '@/stores/aiTutorStore';
import { ServerConfigModal } from '@/components/ServerConfigModal';
import { AiTutorDrawer } from '@/components/AiTutorDrawer';

/**
 * Portal 1 — Student Portal Shell (`/student/*`).
 * Strictly 5 navigation items (`首页 | 测 | 学 | 练 | 考`), zero track dropdowns,
 * zero mode toggles. Subject pill (`OI | LLM`) renders ONLY when the account has
 * BOTH `oi` and `llm` enabled in `user.enabled_competitions`.
 */
export const StudentShell: React.FC = () => {
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const { competition, setCompetition, activeAssessmentLocked } = useWorkspaceStore();
  const { theme, toggleTheme } = useThemeStore();
  const aiOpen = useAiTutorStore((s) => s.open);
  const aiContext = useAiTutorStore((s) => s.context);
  const setAiOpen = useAiTutorStore((s) => s.setOpen);
  const toggleAiOpen = useAiTutorStore((s) => s.toggleOpen);
  const clearAiContext = useAiTutorStore((s) => s.clearContext);
  const location = useLocation();
  const navigate = useNavigate();

  const [menuOpen, setMenuOpen] = useState(false);
  const [serverModalOpen, setServerModalOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  const allowAiDock =
    !activeAssessmentLocked && !location.pathname.startsWith('/student/exam');

  // Ensure AI dock closes immediately when entering locked exam/diagnostic session
  useEffect(() => {
    if (!allowAiDock && aiOpen) {
      setAiOpen(false);
    }
    if (!location.pathname.startsWith('/student/problems/') &&
        !location.pathname.startsWith('/student/learn') &&
        !location.pathname.startsWith('/student/practice') &&
        !location.pathname.startsWith('/student/test')) {
      clearAiContext();
    }
  }, [allowAiDock, aiOpen, setAiOpen, location.pathname, clearAiContext]);

  // Global Alt+A toggle for persistent right-docked AI Teacher
  useEffect(() => {
    if (!allowAiDock) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.altKey && !e.ctrlKey && !e.metaKey && e.key.toLowerCase() === 'a') {
        e.preventDefault();
        toggleAiOpen();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [allowAiDock, toggleAiOpen]);

  const isDesktop = Boolean(window.desktopExam?.isDesktopApp);
  const enabledCompetitions = user?.enabled_competitions ?? ['oi'];
  const showSubjectSwitcher =
    enabledCompetitions.includes('oi') && enabledCompetitions.includes('llm');

  // Ensure single-subject student stays pinned to their enabled competition
  useEffect(() => {
    if (enabledCompetitions.length === 1 && competition !== enabledCompetitions[0]) {
      setCompetition(enabledCompetitions[0]);
    }
  }, [enabledCompetitions, competition, setCompetition]);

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

  const handleLogout = () => {
    setMenuOpen(false);
    logout();
    navigate('/login', { replace: true });
  };

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 px-1.5 md:px-3.5 py-1.5 rounded-lg text-[13px] font-semibold transition-colors ${
      isActive
        ? 'bg-blue-600 text-white shadow-sm'
        : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800/80 hover:text-slate-900 dark:hover:text-white'
    }`;

  return (
    <div className="min-h-screen flex flex-col bg-[var(--surface-canvas)] text-[var(--text-primary)]">
      <header className="sticky top-0 z-30 h-14 border-b border-slate-200/80 dark:border-slate-800 bg-white/95 dark:bg-slate-900/95 backdrop-blur">
        <div className="h-full w-full max-w-[1800px] mx-auto px-2 md:px-6 flex items-center justify-between gap-1 md:gap-3">
          {/* Left: Brand + Conditional Dual-Subject Switcher ONLY */}
          <div className="flex items-center gap-1.5 md:gap-3 shrink-0">
            <Link to="/student" className="hidden sm:flex items-center gap-2 shrink-0">
              <div className="w-7 h-7 rounded-lg bg-blue-600 flex items-center justify-center text-white shadow-sm">
                <GraduationCap className="w-4 h-4" />
              </div>
              <span className="font-semibold text-[15px] tracking-tight text-slate-900 dark:text-white hidden sm:inline">
                智竞学堂
              </span>
            </Link>

            {showSubjectSwitcher && (
              <>
                <div className="h-4 w-px bg-slate-200 dark:bg-slate-700" />
                <div
                  className="inline-flex p-0.5 rounded-lg bg-slate-100 dark:bg-slate-800"
                  role="group"
                  aria-label="科目切换"
                >
                  <button
                    type="button"
                    onClick={() => setCompetition('oi')}
                    className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-all ${
                      competition === 'oi'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                        : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                    }`}
                  >
                    OI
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
                    LLM
                  </button>
                </div>
              </>
            )}
          </div>

          {/* Center: Strictly 5 Student Navigation Links */}
          <nav className="flex items-center gap-0 md:gap-1.5 [&_svg]:hidden md:[&_svg]:block" aria-label="学生主导航">
            <NavLink to="/student" end className={navClass}>
              <Home className="w-3.5 h-3.5" />
              <span>首页</span>
            </NavLink>
            <NavLink to="/student/test" className={navClass}>
              <ClipboardCheck className="w-3.5 h-3.5" />
              <span>测</span>
            </NavLink>
            <NavLink to="/student/learn" className={navClass}>
              <BookOpen className="w-3.5 h-3.5" />
              <span>学</span>
            </NavLink>
            <NavLink to="/student/practice" className={navClass}>
              <Target className="w-3.5 h-3.5" />
              <span>练</span>
            </NavLink>
            <NavLink to="/student/exam" className={navClass}>
              <Award className="w-3.5 h-3.5" />
              <span>考</span>
            </NavLink>
          </nav>

          {/* Theme, class questions, account */}
          <div className="flex items-center gap-1.5 shrink-0">
            {competition === 'oi' && user?.role === 'student' && allowAiDock && (
              <ClassroomHelp key={user.id} context={aiContext} />
            )}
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
                className="flex items-center gap-1.5 h-8 pl-1.5 pr-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              >
                <span className="w-6 h-6 rounded-full bg-blue-600/10 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300 text-xs font-semibold flex items-center justify-center">
                  {(user?.display_name || user?.username || 'S').slice(0, 1)}
                </span>
                <span className="text-xs font-medium text-slate-700 dark:text-slate-200 max-w-[84px] truncate hidden sm:inline">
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
                    <div className="text-[11px] text-slate-400 truncate tabular-nums">
                      @{user?.username}
                      {user?.oi_rating ? ` · R${user.oi_rating}` : ''}
                    </div>
                    {user?.expires_at && (
                      <div className="text-[11px] text-slate-400 mt-0.5 tabular-nums">
                        有效期至 {user.expires_at.slice(0, 10)}
                      </div>
                    )}
                  </div>

                  {isDesktop && (
                    <button
                      type="button"
                      onClick={() => {
                        setMenuOpen(false);
                        setServerModalOpen(true);
                      }}
                      className="w-full px-3 py-2 text-left text-xs text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-2"
                    >
                      <Server className="w-3.5 h-3.5 text-slate-400" />
                      服务器地址
                    </button>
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

      <main key={user?.id || 'anon'} className="flex-1 flex flex-col min-h-0">
        <Outlet />
      </main>

      {/* Persistent Right-Edge Floating Dock for AI Teacher (hidden on exam/test routes) */}
      {allowAiDock && !aiOpen && (
        <button
          type="button"
          data-testid="ai-dock-trigger"
          onClick={() => setAiOpen(true)}
          title="打开 AI 提示 (Alt+A)"
          aria-label="打开 AI 提示"
          className="fixed right-0 top-1/2 -translate-y-1/2 z-30 py-3 px-2 rounded-l-xl border border-r-0 border-slate-200/90 dark:border-slate-700 bg-white/95 dark:bg-slate-900/95 backdrop-blur-sm shadow-lg hover:bg-blue-50 dark:hover:bg-blue-950/60 hover:border-blue-300 dark:hover:border-blue-700 text-slate-700 dark:text-slate-200 hover:text-blue-600 dark:hover:text-sky-400 flex flex-col items-center gap-1.5 transition-all"
        >
          <Sparkles className="w-4 h-4 text-blue-600 dark:text-sky-400 shrink-0" />
          <span
            className="text-[11px] font-semibold tracking-wider select-none"
            style={{ writingMode: 'vertical-rl' }}
          >
            AI 提示
          </span>
        </button>
      )}

      {allowAiDock && (
        <AiTutorDrawer
          key={[user?.id, aiContext.lessonId, aiContext.problemId].join(':')}
          docked
          open={aiOpen}
          onClose={() => setAiOpen(false)}
          lessonId={aiContext.lessonId}
          problemId={aiContext.problemId}
          code={aiContext.code}
          promptDraft={aiContext.promptDraft}
          lastVerdict={aiContext.lastVerdict}
          contextLabel={aiContext.contextLabel}
        />
      )}

      <ServerConfigModal open={serverModalOpen} onClose={() => setServerModalOpen(false)} />
    </div>
  );
};

export default StudentShell;
