import React, { useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  Activity,
  Building2,
  Cpu,
  GraduationCap,
  LayoutDashboard,
  LogOut,
  Moon,
  Scale,
  Server,
  Shield,
  Sun,
  UserCog,
} from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { useThemeStore } from '@/stores/themeStore';
import { ServerConfigModal } from '@/components/ServerConfigModal';

/**
 * Portal 3 — Super Admin Institutional Control Center (`/console/*`).
 * Includes 1-click switch to Teacher Workbench (`/teacher`).
 */
export const ConsoleShell: React.FC = () => {
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const { theme, toggleTheme } = useThemeStore();
  const navigate = useNavigate();

  const [serverModalOpen, setServerModalOpen] = useState(false);
  const isDesktop = Boolean(window.desktopExam?.isDesktopApp);

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[13px] font-semibold transition-colors ${
      isActive
        ? 'bg-blue-600 text-white shadow-sm'
        : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800/80 hover:text-slate-900 dark:hover:text-white'
    }`;

  return (
    <div className="min-h-screen flex bg-[var(--surface-canvas)] text-[var(--text-primary)]">
      {/* Institutional Control Sidebar */}
      <aside className="w-56 shrink-0 border-r border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col sticky top-0 h-screen">
        {/* Brand */}
        <div className="h-14 px-4 border-b border-slate-100 dark:border-slate-800 flex items-center gap-2.5 shrink-0">
          <div className="w-7 h-7 rounded-lg bg-slate-900 dark:bg-blue-600 flex items-center justify-center text-white shadow-sm shrink-0">
            <Shield className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <div className="font-bold text-sm tracking-tight text-slate-900 dark:text-white truncate">
              智竞学堂
            </div>
            <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400 leading-tight">
              机构总控中心
            </div>
          </div>
        </div>

        {/* 1-Click Switch to Teacher Workbench */}
        <div className="px-3 pt-3">
          <Link
            to="/teacher/classes"
            className="w-full h-9 px-3 rounded-lg bg-blue-50 hover:bg-blue-100 dark:bg-blue-950/60 dark:hover:bg-blue-950 text-blue-700 dark:text-blue-300 border border-blue-200/80 dark:border-blue-800 text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors"
          >
            <GraduationCap className="w-3.5 h-3.5" />
            进入教学工作台
          </Link>
        </div>

        {/* 6 Core Console Modules */}
        <nav className="flex-1 p-3 space-y-1 overflow-y-auto" aria-label="总控中心导航">
          <NavLink to="/console" end className={navClass}>
            <LayoutDashboard className="w-4 h-4 shrink-0" />
            <span>总控大盘</span>
          </NavLink>
          <NavLink to="/console/users" className={navClass}>
            <UserCog className="w-4 h-4 shrink-0" />
            <span>账号管理</span>
          </NavLink>
          <NavLink to="/console/campuses" className={navClass}>
            <Building2 className="w-4 h-4 shrink-0" />
            <span>校区与授权</span>
          </NavLink>
          <NavLink to="/console/copyright" className={navClass}>
            <Scale className="w-4 h-4 shrink-0" />
            <span>版权与题库总控</span>
          </NavLink>
          <NavLink to="/console/ai" className={navClass}>
            <Cpu className="w-4 h-4 shrink-0" />
            <span>AI网关与配额</span>
          </NavLink>
          <NavLink to="/console/ops" className={navClass}>
            <Activity className="w-4 h-4 shrink-0" />
            <span>系统运维</span>
          </NavLink>
        </nav>

        {/* Footer */}
        <div className="p-3 border-t border-slate-100 dark:border-slate-800 space-y-2 shrink-0">
          <div className="px-2 py-1.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className="w-7 h-7 rounded-full bg-slate-900 dark:bg-blue-600 text-white text-xs font-bold flex items-center justify-center shrink-0">
                {(user?.display_name || user?.username || 'A').slice(0, 1)}
              </span>
              <div className="min-w-0">
                <div className="text-xs font-semibold text-slate-900 dark:text-white truncate">
                  {user?.display_name || user?.username}
                </div>
                <div className="text-[11px] text-slate-400 truncate">超级管理员</div>
              </div>
            </div>
            <button
              type="button"
              onClick={toggleTheme}
              className="w-7 h-7 rounded-lg flex items-center justify-center text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 shrink-0"
              aria-label="切换主题"
              title={theme === 'light' ? '深色模式' : '护眼浅色'}
            >
              {theme === 'light' ? <Moon className="w-3.5 h-3.5" /> : <Sun className="w-3.5 h-3.5" />}
            </button>
          </div>

          <div className="flex items-center gap-1.5">
            {isDesktop && (
              <button
                type="button"
                onClick={() => setServerModalOpen(true)}
                className="flex-1 h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 inline-flex items-center justify-center gap-1"
              >
                <Server className="w-3.5 h-3.5" />
                服务器
              </button>
            )}
            <button
              type="button"
              onClick={handleLogout}
              className="flex-1 h-8 px-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/30 inline-flex items-center justify-center gap-1"
            >
              <LogOut className="w-3.5 h-3.5" />
              退出
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content Canvas */}
      <main className="flex-1 min-w-0 flex flex-col min-h-screen">
        <Outlet />
      </main>

      <ServerConfigModal open={serverModalOpen} onClose={() => setServerModalOpen(false)} />
    </div>
  );
};

export default ConsoleShell;
