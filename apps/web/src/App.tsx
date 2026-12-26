import React, { lazy, Suspense, useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { useAuthStore } from '@/stores/authStore';
import type { UserRole } from '@/types/api';
import { AppShell } from '@/components/AppShell';
import { PageLoader } from '@/components/ui/PageLoader';

const LoginPage = lazy(() => import('@/pages/LoginPage'));
const DashboardPage = lazy(() => import('@/pages/DashboardPage'));
const DiagnosticPage = lazy(() => import('@/pages/DiagnosticPage'));
const KnowledgeMapPage = lazy(() => import('@/pages/KnowledgeMapPage'));
const LessonPage = lazy(() => import('@/pages/LessonPage'));
const PracticePage = lazy(() => import('@/pages/PracticePage'));
const ProblemsPage = lazy(() => import('@/pages/ProblemsPage'));
const ProblemWorkspacePage = lazy(() => import('@/pages/ProblemWorkspacePage'));
const MistakeBookPage = lazy(() => import('@/pages/MistakeBookPage'));
const ExamsPage = lazy(() => import('@/pages/ExamsPage'));
const MockExamPage = lazy(() => import('@/pages/MockExamPage'));
const BootcampPage = lazy(() => import('@/pages/BootcampPage'));
const CoachDashboardPage = lazy(() => import('@/pages/CoachDashboardPage'));
const AuthoringStudioPage = lazy(() => import('@/pages/AuthoringStudioPage'));
const AdminCmsPage = lazy(() => import('@/pages/AdminCmsPage'));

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
  const user = useAuthStore((s) => s.user);
  if (!user) return <Navigate to="/login" replace />;
  if (!roles.includes(user.role)) return <Navigate to="/" replace />;
  return <>{children}</>;
};

export const App: React.FC = () => {
  const init = useAuthStore((s) => s.init);
  const logout = useAuthStore((s) => s.logout);

  useEffect(() => {
    init();
    const onUnauthorized = () => logout();
    window.addEventListener('auth:unauthorized', onUnauthorized);
    return () => window.removeEventListener('auth:unauthorized', onUnauthorized);
  }, [init, logout]);

  return (
    <BrowserRouter>
      <Suspense fallback={<PageLoader />}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />

          {/* Standalone Fullscreen Mock Exam Route (Zero Nav Chrome, Zero AI Tutor) */}
          <Route
            path="/exams/:examId/run"
            element={
              <RequireAuth>
                <MockExamPage />
              </RequireAuth>
            }
          />

          {/* Main Workspace Routes with Clean「测 → 学 → 练 → 考」Top Rail */}
          <Route
            element={
              <RequireAuth>
                <AppShell />
              </RequireAuth>
            }
          >
            <Route path="/" element={<DashboardPage />} />
            <Route path="/diagnostic" element={<DiagnosticPage />} />
            <Route path="/map" element={<KnowledgeMapPage />} />
            <Route path="/lessons/:lessonId" element={<LessonPage />} />
            <Route path="/practice" element={<PracticePage />} />
            <Route path="/problems" element={<ProblemsPage />} />
            <Route path="/problems/:problemId" element={<ProblemWorkspacePage />} />
            <Route path="/mistakes" element={<MistakeBookPage />} />
            <Route path="/exams" element={<ExamsPage />} />
            <Route path="/bootcamp" element={<BootcampPage />} />
            <Route
              path="/coach"
              element={
                <RequireRole roles={['coach', 'content_author', 'super_admin']}>
                  <CoachDashboardPage />
                </RequireRole>
              }
            />
            <Route
              path="/authoring"
              element={
                <RequireRole roles={['coach', 'content_author', 'super_admin']}>
                  <AuthoringStudioPage />
                </RequireRole>
              }
            />
            <Route
              path="/admin"
              element={
                <RequireRole roles={['content_author', 'super_admin']}>
                  <AdminCmsPage />
                </RequireRole>
              }
            />
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
};

export default App;
