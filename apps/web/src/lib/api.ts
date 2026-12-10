import type {
  AiProviderItem,
  AiQuotaResponse,
  AiSessionMessage,
  AiTutorResponse,
  AuthResponse,
  CoachAssignmentItem,
  CoachClassItem,
  CoachHeatmapResponse,
  CoachStudentDetail,
  CodeRunResponse,
  CompetitionType,
  DashboardResponse,
  DiagnosticResponse,
  DiagnosticSubmitResponse,
  ExamListItem,
  ExamReport,
  ExamStartResponse,
  HydroImportResponse,
  LessonDetail,
  MistakeItem,
  NodeDetailResponse,
  ProblemDetail,
  ProblemListItem,
  PromptRunResponse,
  SubmissionDetail,
  TrackGraphResponse,
  TrackSummary,
  User,
} from '@/types/api';

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, message: string, code = 'API_ERROR') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export const TOKEN_STORAGE_KEY = 'smart-learning-token';

export function getApiBase(): string {
  if (typeof window !== 'undefined' && window.__DESKTOP_API_BASE__) {
    return window.__DESKTOP_API_BASE__.replace(/\/+$/, '');
  }
  return '';
}

export function getStoredToken(): string | null {
  if (typeof window === 'undefined') return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (typeof window === 'undefined') return;
  if (token) {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  isFormData = false
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (!isFormData && !headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const url = `${getApiBase()}/api/v1${path}`;
  const response = await fetch(url, { ...options, headers });

  if (!response.ok) {
    let detail = `请求失败 (${response.status})`;
    let code = 'API_ERROR';
    try {
      const errBody = await response.json();
      if (typeof errBody.detail === 'string') {
        detail = errBody.detail;
      } else if (Array.isArray(errBody.detail) && errBody.detail[0]?.msg) {
        detail = errBody.detail[0].msg;
      }
      if (errBody.code) code = errBody.code;
    } catch {
      // ignore non-json error body
    }

    if (response.status === 401 && !path.startsWith('/auth/login')) {
      setStoredToken(null);
      window.dispatchEvent(new CustomEvent('auth:unauthorized'));
    }

    throw new ApiError(response.status, detail, code);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') {
      sp.set(k, String(v));
    }
  });
  const str = sp.toString();
  return str ? `?${str}` : '';
}

export const api = {
  // Auth
  login: (username: string, password: string) =>
    request<AuthResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  register: (payload: {
    username: string;
    password: string;
    display_name: string;
    email?: string;
  }) =>
    request<AuthResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  me: () => request<User>('/auth/me'),
  updateMe: (payload: {
    display_name?: string;
    target_track_code?: string;
    exam_target_date?: string | null;
  }) =>
    request<User>('/auth/me', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  // Tracks, Graph, Lessons
  getTracks: (competition?: CompetitionType) =>
    request<TrackSummary[]>(`/tracks${qs({ competition })}`),
  getTrackGraph: (trackCode: string) =>
    request<TrackGraphResponse>(`/tracks/${encodeURIComponent(trackCode)}/graph`),
  getNodeDetail: (nodeId: string) =>
    request<NodeDetailResponse>(`/nodes/${encodeURIComponent(nodeId)}`),
  getLesson: (lessonId: string) =>
    request<LessonDetail>(`/lessons/${encodeURIComponent(lessonId)}`),
  completeLesson: (lessonId: string) =>
    request<{ ok: boolean; node_id: string; mastery_score: number }>(
      `/lessons/${encodeURIComponent(lessonId)}/complete`,
      { method: 'POST' }
    ),

  // Adaptive Dashboard & Diagnostic
  getDashboard: (params: { track_code?: string; competition?: CompetitionType }) =>
    request<DashboardResponse>(`/adaptive/dashboard${qs(params)}`),
  getDiagnostic: (trackCode: string) =>
    request<DiagnosticResponse>(`/diagnostic/${encodeURIComponent(trackCode)}`),
  submitDiagnostic: (
    trackCode: string,
    answers: Record<string, Record<string, string | string[]>>
  ) =>
    request<DiagnosticSubmitResponse>(
      `/diagnostic/${encodeURIComponent(trackCode)}/submit`,
      {
        method: 'POST',
        body: JSON.stringify({ answers }),
      }
    ),

  // Problems & Evaluation
  getProblems: (params: {
    competition?: CompetitionType;
    track_code?: string;
    node_id?: string;
    kind?: string;
    difficulty?: number;
    q?: string;
    page?: number;
    page_size?: number;
  }) =>
    request<{ items: ProblemListItem[]; total: number; page: number; page_size: number }>(
      `/problems${qs(params)}`
    ),
  getProblem: (problemId: string) =>
    request<ProblemDetail>(`/problems/${encodeURIComponent(problemId)}`),
  runSandboxCode: (payload: { language: string; code: string; stdin?: string }) =>
    request<CodeRunResponse>('/run-code', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runProblemCode: (
    problemId: string,
    payload: { language: string; code: string; stdin: string }
  ) =>
    request<CodeRunResponse>(`/problems/${encodeURIComponent(problemId)}/run`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runProblemPrompt: (
    problemId: string,
    payload: { system_prompt: string; user_prompt: string; test_input: string }
  ) =>
    request<PromptRunResponse>(`/problems/${encodeURIComponent(problemId)}/run`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  submitProblem: (problemId: string, payload: Record<string, unknown>) =>
    request<SubmissionDetail>(`/problems/${encodeURIComponent(problemId)}/submit`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getSubmissions: (params: { problem_id?: string; limit?: number }) =>
    request<SubmissionDetail[]>(`/submissions${qs(params)}`),
  getSubmission: (submissionId: string) =>
    request<SubmissionDetail>(`/submissions/${encodeURIComponent(submissionId)}`),

  // Mistake Book
  getMistakes: (params: {
    competition?: CompetitionType;
    track_code?: string;
    node_id?: string;
    status?: string;
    due_only?: boolean;
  }) =>
    request<{ items: MistakeItem[]; due_count: number; total: number }>(
      `/mistakes${qs(params)}`
    ),
  resolveMistake: (mistakeId: string, note?: string) =>
    request<MistakeItem>(`/mistakes/${encodeURIComponent(mistakeId)}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    }),
  getMistakeVariants: (mistakeId: string) =>
    request<{ node_id: string; node_title: string; variants: ProblemListItem[] }>(
      `/mistakes/${encodeURIComponent(mistakeId)}/variants`
    ),

  // Socratic AI Tutor
  askTutor: (payload: {
    problem_id?: string | null;
    lesson_id?: string | null;
    level: 'L1' | 'L2' | 'L3';
    message: string;
    code?: string | null;
    prompt_draft?: string | null;
    last_verdict?: string | null;
    session_id?: string | null;
  }) =>
    request<AiTutorResponse>('/ai/tutor', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getAiSessions: (problemId?: string) =>
    request<{
      sessions: Array<{
        id: string;
        problem_id: string | null;
        messages: AiSessionMessage[];
      }>;
    }>(`/ai/sessions${qs({ problem_id: problemId })}`),
  getAiQuota: () => request<AiQuotaResponse>('/ai/quota'),

  // Mock Exams
  getExams: (params: { competition?: CompetitionType; track_code?: string }) =>
    request<ExamListItem[]>(`/exams${qs(params)}`),
  startExam: (examId: string) =>
    request<ExamStartResponse>(`/exams/${encodeURIComponent(examId)}/start`, {
      method: 'POST',
    }),
  recordExamEvent: (
    examId: string,
    payload: {
      attempt_id: string;
      event_type: string;
      detail?: string;
      timestamp?: string;
    }
  ) =>
    request<{ ok: boolean; focus_loss_count: number }>(
      `/exams/${encodeURIComponent(examId)}/events`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),
  submitExam: (
    examId: string,
    payload: { attempt_id: string; answers: Record<string, Record<string, unknown>> }
  ) =>
    request<ExamReport>(`/exams/${encodeURIComponent(examId)}/submit`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getExamReport: (examId: string, attemptId: string) =>
    request<ExamReport>(
      `/exams/${encodeURIComponent(examId)}/attempts/${encodeURIComponent(attemptId)}/report`
    ),

  // Coach Portal
  getCoachClasses: () => request<CoachClassItem[]>('/coach/classes'),
  getClassHeatmap: (classId: string, trackCode?: string) =>
    request<CoachHeatmapResponse>(
      `/coach/classes/${encodeURIComponent(classId)}/heatmap${qs({ track_code: trackCode })}`
    ),
  getCoachStudent: (studentId: string) =>
    request<CoachStudentDetail>(`/coach/students/${encodeURIComponent(studentId)}`),
  getCoachAssignments: () => request<CoachAssignmentItem[]>('/coach/assignments'),
  createCoachAssignment: (payload: {
    class_id: string;
    title: string;
    description?: string;
    track_code: string;
    problem_ids: string[];
    due_at?: string | null;
  }) =>
    request<CoachAssignmentItem>('/coach/assignments', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  createCoachExam: (payload: {
    title: string;
    competition: CompetitionType;
    track_code: string;
    duration_minutes: number;
    problem_ids: string[];
    strict_fullscreen: boolean;
  }) =>
    request<ExamListItem>('/coach/exams', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  reviewSubmission: (
    submissionId: string,
    payload: { override_score?: number; coach_comment: string }
  ) =>
    request<SubmissionDetail>(
      `/coach/submissions/${encodeURIComponent(submissionId)}/review`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }
    ),

  // Admin & Author CMS
  importHydroZip: (file: File, trackCode?: string, nodeId?: string) => {
    const fd = new FormData();
    fd.append('file', file);
    if (trackCode) fd.append('track_code', trackCode);
    if (nodeId) fd.append('node_id', nodeId);
    return request<HydroImportResponse>(
      '/admin/problems/import-hydro',
      { method: 'POST', body: fd },
      true
    );
  },
  createNode: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/admin/nodes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateNode: (nodeId: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/admin/nodes/${encodeURIComponent(nodeId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteNode: (nodeId: string) =>
    request<void>(`/admin/nodes/${encodeURIComponent(nodeId)}`, {
      method: 'DELETE',
    }),
  createEdge: (payload: {
    track_code: string;
    source_node_id: string;
    target_node_id: string;
    relation?: string;
  }) =>
    request<Record<string, unknown>>('/admin/edges', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteEdge: (edgeId: string) =>
    request<void>(`/admin/edges/${encodeURIComponent(edgeId)}`, {
      method: 'DELETE',
    }),
  createLesson: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/admin/lessons', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateLesson: (lessonId: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/admin/lessons/${encodeURIComponent(lessonId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteLesson: (lessonId: string) =>
    request<void>(`/admin/lessons/${encodeURIComponent(lessonId)}`, {
      method: 'DELETE',
    }),
  createProblem: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>('/admin/problems', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateProblem: (problemId: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/admin/problems/${encodeURIComponent(problemId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteProblem: (problemId: string) =>
    request<void>(`/admin/problems/${encodeURIComponent(problemId)}`, {
      method: 'DELETE',
    }),
  generateAiDraft: (payload: {
    mode: 'variant' | 'explanation' | 'rubric';
    source_problem_id?: string;
    topic?: string;
    difficulty?: number;
  }) =>
    request<{
      title: string;
      content_md: string;
      eval_spec?: Record<string, unknown>;
      explanation?: string;
      mode: string;
    }>('/admin/ai/generate-draft', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getAiProviders: () => request<AiProviderItem[]>('/admin/ai-providers'),
  createAiProvider: (payload: Record<string, unknown>) =>
    request<AiProviderItem>('/admin/ai-providers', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAiProvider: (id: string, payload: Record<string, unknown>) =>
    request<AiProviderItem>(`/admin/ai-providers/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteAiProvider: (id: string) =>
    request<void>(`/admin/ai-providers/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  testAiProvider: (id: string) =>
    request<{ ok: boolean; latency_ms: number; message: string }>(
      `/admin/ai-providers/${encodeURIComponent(id)}/test`,
      { method: 'POST' }
    ),
};
