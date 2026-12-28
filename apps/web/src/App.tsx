import React, { lazy, Suspense, useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useParams } from 'react-router-dom';
import { getDefaultPortal, useAuthStore } from '@/stores/authStore';
import type { UserRole } from '@/types/api';
import { StudentShell } from '@/components/shells/StudentShell';
import { TeacherShell } from '@/components/shells/TeacherShell';
import { ConsoleShell } from '@/components/shells/ConsoleShell';
import { PageLoader } from '@/components/ui/PageLoader';

// Auth & Public Routes
const LoginPage = lazy(() => import('@/pages/LoginPage'));
const ParentReportPage = lazy(() => import('@/pages/ParentReportPage'));
const V5SampleShowcasePage = lazy(() => import('@/pages/V5SampleShowcasePage'));
const MockExamPage = lazy(() => import('@/pages/MockExamPage'));
const ProblemWorkspacePage = lazy(() => import('@/pages/ProblemWorkspacePage'));

// Portal 1 — Student Portal (`/student/*`)
const StudentHomePage = lazy(() => import('@/pages/student/StudentHomePage'));
const StudentTestPage = lazy(() => import('@/pages/student/StudentTestPage'));
const StudentLearnPage = lazy(() => import('@/pages/student/StudentLearnPage'));
const StudentPracticePage = lazy(() => import('@/pages/student/StudentPracticePage'));
const StudentExamPage = lazy(() => import('@/pages/student/StudentExamPage'));

// Portal 2 — Teacher Portal (`/teacher/*`)
const TeacherClassesPage = lazy(() => import('@/pages/teacher/TeacherClassesPage'));
const TeacherCoursewarePage = lazy(() => import('@/pages/teacher/TeacherCoursewarePage'));
const TeacherProblemsPage = lazy(() => import('@/pages/teacher/TeacherProblemsPage'));
const TeacherBootcampsPage = lazy(() => import('@/pages/teacher/TeacherBootcampsPage'));
const TeacherExamsPage = lazy(() => import('@/pages/teacher/TeacherExamsPage'));

// Portal 3 — Super Admin Console (`/console/*`)
const ConsoleOverviewPage = lazy(() => import('@/pages/console/ConsoleOverviewPage'));
const ConsoleUsersPage = lazy(() => import('@/pages/console/ConsoleUsersPage'));
const ConsoleCampusesPage = lazy(() => import('@/pages/console/ConsoleCampusesPage'));
const ConsoleCopyrightPage = lazy(() => import('@/pages/console/ConsoleCopyrightPage'));
const ConsoleAiPage = lazy(() => import('@/pages/console/ConsoleAiPage'));
const ConsoleOpsPage = lazy(() => import('@/pages/console/ConsoleOpsPage'));

const RequireAuth: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, initialized } = useAuthStore();
  if (!initialized) return <PageLoader />;
  if (!user) return <Navigate to="/login" replace />;
  return <>{children}</>;
};

const RequireRole: React.FC<{ roles: UserRole[]; children: React.ReactNode }> = ({
  roles,
  children,
}) => {
  const { user, initialized } = useAuthStore();
  if (!initialized) return <PageLoader />;
  if (!user) return <Navigate to="/login" replace />;
  if (!roles.includes(user.role)) return <Navigate to={getDefaultPortal(user)} replace />;
  return <>{children}</>;
};

const RoleLandingRedirect: React.FC = () => {
  const { user, initialized } = useAuthStore();
  if (!initialized) return <PageLoader />;
  if (!user) return <Navigate to="/login" replace />;
  return <Navigate to={getDefaultPortal(user)} replace />;
};

const LegacyLessonRedirect: React.FC = () => {
  const { lessonId } = useParams<{ lessonId: string }>();
  return (
    <Navigate
      to={lessonId ? `/student/learn?lesson=${encodeURIComponent(lessonId)}` : '/student/learn'}
      replace
    />
  );
};

const RoleProblemRedirect: React.FC = () => {
  const { problemId } = useParams<{ problemId: string }>();
  const user = useAuthStore((s) => s.user);
  const isStaff =
    user?.role === 'coach' ||
    user?.role === 'content_author' ||
    user?.role === 'super_admin';
  const prefix = isStaff ? '/teacher' : '/student';
  return <Navigate to={`${prefix}/problems/${problemId || ''}`} replace />;
};

export const App: React.FC = () => {
  const init = useAuthStore((s) => s.init);
  const logout = useAuthStore((s) => s.logout);

  useEffect(() => {
    void init();
    const onUnauthorized = () => logout();
    const onExpired = (evt: Event) => {
      const detail = (evt as CustomEvent<{ message?: string; expiresAt?: string | null }>).detail;
      const msg = detail?.expiresAt
        ? `${detail.message || '账号赛年有效期已到期，请联系老师续期'}（赛年截止日：${detail.expiresAt.slice(0, 10)}）`
        : detail?.message || '账号赛年有效期已到期，请联系老师续期';
      logout(msg);
    };
    window.addEventListener('auth:unauthorized', onUnauthorized);
    window.addEventListener('auth:expired', onExpired);
    return () => {
      window.removeEventListener('auth:unauthorized', onUnauthorized);
      window.removeEventListener('auth:expired', onExpired);
    };
  }, [init, logout]);

  return (
    <BrowserRouter>
      <Suspense fallback={<PageLoader />}>
        <Routes>
          {/* Public Routes */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/parent-report/:token" element={<ParentReportPage />} />
          <Route path="/v5-samples" element={<V5SampleShowcasePage />} />

          {/* Standalone Fullscreen Mock Exam Route (Zero Nav Chrome, Zero AI Tutor) */}
          <Route
            path="/exams/:examId/run"
            element={
              <RequireAuth>
                <MockExamPage />
              </RequireAuth>
            }
          />

          {/* Role-Based Root Landing */}
          <Route path="/" element={<RoleLandingRedirect />} />

          {/* PORTAL 1 — Student Portal (`/student/*`, Strictly 5 Nav Links) */}
          <Route
            path="/student"
            element={
              <RequireAuth>
                <StudentShell />
              </RequireAuth>
            }
          >
            <Route index element={<StudentHomePage />} />
            <Route path="test" element={<StudentTestPage />} />
            <Route path="diagnose" element={<Navigate to="/student/test" replace />} />
            <Route path="learn" element={<StudentLearnPage />} />
            <Route path="practice" element={<StudentPracticePage />} />
            <Route path="exam" element={<StudentExamPage />} />
            <Route path="exams" element={<Navigate to="/student/exam" replace />} />
            <Route path="problems/:problemId" element={<ProblemWorkspacePage />} />
          </Route>

          {/* PORTAL 2 — Teacher Workbench (`/teacher/*`) */}
          <Route
            path="/teacher"
            element={
              <RequireRole roles={['coach', 'content_author', 'super_admin']}>
                <TeacherShell />
              </RequireRole>
            }
          >
            <Route index element={<Navigate to="/teacher/classes" replace />} />
            <Route path="classes" element={<TeacherClassesPage />} />
            <Route path="courseware" element={<TeacherCoursewarePage />} />
            <Route path="problems" element={<TeacherProblemsPage />} />
            <Route
              path="problems/:problemId"
              element={<ProblemWorkspacePage heightClass="h-screen" />}
            />
            <Route
              path="authoring"
              element={<Navigate to="/teacher/problems?tab=authoring" replace />}
            />
            <Route path="bootcamps" element={<TeacherBootcampsPage />} />
            <Route path="exams" element={<TeacherExamsPage />} />
          </Route>

          {/* PORTAL 3 — Super Admin Console (`/console/*`, STRICT `super_admin`) */}
          <Route
            path="/console"
            element={
              <RequireRole roles={['super_admin']}>
                <ConsoleShell />
              </RequireRole>
            }
          >
            <Route index element={<ConsoleOverviewPage />} />
            <Route path="users" element={<ConsoleUsersPage />} />
            <Route path="campuses" element={<ConsoleCampusesPage />} />
            <Route path="copyright" element={<ConsoleCopyrightPage />} />
            <Route path="ai" element={<ConsoleAiPage />} />
            <Route path="ops" element={<ConsoleOpsPage />} />
          </Route>

          {/* Backward-Compatible Legacy Route Redirects */}
          <Route path="/diagnostic" element={<Navigate to="/student/test" replace />} />
          <Route path="/map" element={<Navigate to="/student/learn" replace />} />
          <Route path="/lessons/:lessonId" element={<LegacyLessonRedirect />} />
          <Route path="/practice" element={<Navigate to="/student/practice" replace />} />
          <Route
            path="/mistakes"
            element={<Navigate to="/student/practice?tab=mistakes" replace />}
          />
          <Route path="/exams" element={<Navigate to="/student/exam" replace />} />
          <Route path="/bootcamp" element={<Navigate to="/student" replace />} />
          <Route
            path="/problems"
            element={<Navigate to="/teacher/problems" replace />}
          />
          <Route
            path="/problems/:problemId"
            element={
              <RequireAuth>
                <RoleProblemRedirect />
              </RequireAuth>
            }
          />
          <Route path="/coach" element={<Navigate to="/teacher/classes" replace />} />
          <Route
            path="/authoring"
            element={<Navigate to="/teacher/problems?tab=authoring" replace />}
          />
          <Route path="/admin" element={<Navigate to="/console" replace />} />

          <Route path="*" element={<RoleLandingRedirect />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
};

export default App;
