import { ClassroomHelp } from '@/components/ClassroomHelp';
import React, { useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  ClipboardList,
  Flame,
  GraduationCap,
  LogOut,
  Moon,
  Presentation,
  Server,
  Shield,
  Sun,
  Users,
  Wand2,
} from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { useThemeStore } from '@/stores/themeStore';
import { ServerConfigModal } from '@/components/ServerConfigModal';

/**
 * Portal 2 — Teacher Workbench Shell (`/teacher/*`).
 * Independent sidebar navigation strictly separated from Student Portal.
 */
export const TeacherShell: React.FC = () => {
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const { theme, toggleTheme } = useThemeStore();
  const navigate = useNavigate();

  const [serverModalOpen, setServerModalOpen] = useState(false);
  const isDesktop = Boolean(window.desktopExam?.isDesktopApp);
  const isSuperAdmin = user?.role === 'super_admin';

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
      {/* Independent Left Sidebar */}
      <aside className="w-56 shrink-0 border-r border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col sticky top-0 h-screen">
        {/* Brand Header */}
        <div className="h-14 px-4 border-b border-slate-100 dark:border-slate-800 flex items-center gap-2.5 shrink-0">
          <div className="w-7 h-7 rounded-lg bg-blue-600 flex items-center justify-center text-white shadow-sm shrink-0">
            <GraduationCap className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <div className="font-bold text-sm tracking-tight text-slate-900 dark:text-white truncate">
              智竞学堂
            </div>
            <div className="text-[11px] font-medium text-blue-600 dark:text-blue-400 leading-tight">
              教学工作台
            </div>
          </div>
        </div>

        {/* Super Admin 1-Click Switch Back to Console */}
        {isSuperAdmin && (
          <div className="px-3 pt-3">
            <Link
              to="/console"
              className="w-full h-9 px-3 rounded-lg bg-slate-900 hover:bg-slate-800 dark:bg-slate-800 dark:hover:bg-slate-700 text-white text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors"
            >
              <Shield className="w-3.5 h-3.5 text-amber-400" />
              返回总控管理中心
            </Link>
          </div>
        )}

        {/* 5 Core Teacher Modules */}
        <nav className="flex-1 p-3 space-y-1 overflow-y-auto" aria-label="教师端导航">
          <NavLink to="/teacher/classes" className={navClass}>
            <Users className="w-4 h-4 shrink-0" />
            <span>我的班级</span>
          </NavLink>
          {user?.role === 'coach' && <ClassroomHelp teacher key={user.id} />}
          <NavLink to="/teacher/courseware" className={navClass}>
            <Presentation className="w-4 h-4 shrink-0" />
            <span>课程与PPT (68节)</span>
          </NavLink>
          <NavLink to="/teacher/problems" className={navClass}>
            <Wand2 className="w-4 h-4 shrink-0" />
            <span>出题与题库</span>
          </NavLink>
          <NavLink to="/teacher/bootcamps" className={navClass}>
            <Flame className="w-4 h-4 shrink-0" />
            <span>集训营</span>
          </NavLink>
          <NavLink to="/teacher/exams" className={navClass}>
            <ClipboardList className="w-4 h-4 shrink-0" />
            <span>考试与作业</span>
          </NavLink>
        </nav>

        {/* Footer Controls */}
        <div className="p-3 border-t border-slate-100 dark:border-slate-800 space-y-2 shrink-0">
          <div className="px-2 py-1.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className="w-7 h-7 rounded-full bg-blue-600/10 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300 text-xs font-bold flex items-center justify-center shrink-0">
                {(user?.display_name || user?.username || 'T').slice(0, 1)}
              </span>
              <div className="min-w-0">
                <div className="text-xs font-semibold text-slate-900 dark:text-white truncate">
                  {user?.display_name || user?.username}
                </div>
                <div className="text-[11px] text-slate-400 truncate">
                  {user?.campus_name || (isSuperAdmin ? '总控教研' : '授课教练')}
                </div>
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

export default TeacherShell;
