import type {
  AiProviderItem,
  AiQuotaResponse,
  AiSessionMessage,
  AiTutorResponse,
  AuthoringAnalyzeResponse,
  AuthoringFetchResponse,
  AuthoringGenerateTestdataResponse,
  AuthResponse,
  BootcampDetailResponse,
  BootcampNightlyReport,
  BootcampPlacementStartResponse,
  BootcampPlacementSubmitResponse,
  BootcampScheduleResponse,
  BootcampSummary,
  BootcampTier,
  ClosedLoopResponse,
  CoachAssignmentItem,
  CoachClassItem,
  CoachHeatmapResponse,
  CoachStudentDetail,
  CodeRunResponse,
  CompetitionType,
  CurationQueueResponse,
  DashboardResponse,
  DiagnosticResponse,
  DiagnosticSubmitResponse,
  ExamListItem,
  ExamReport,
  ExamStartResponse,
  HydroImportResponse,
  JumpTestStartResponse,
  JumpTestSubmitResponse,
  LearningPace,
  LessonDetail,
  LessonQuickCheckResponse,
  MistakeItem,
  NextProblemResponse,
  NodeDetailResponse,
  PitfallsResponse,
  ProblemDetail,
  ProblemListItem,
  PromptRunResponse,
  SprintTargetTier,
  StudyMode,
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
    learning_pace?: LearningPace;
    study_mode?: StudyMode;
    sprint_target_tier?: SprintTargetTier;
  }) =>
    request<User>('/auth/me', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  // Tracks, Graph, Lessons
  getTracks: (competition?: CompetitionType) =>
    request<TrackSummary[]>(`/tracks${qs({ competition })}`),
  getTrackGraph: (
    trackCode: string,
    params?: { gesp_level?: number; phase?: number }
  ) =>
    request<TrackGraphResponse>(
      `/tracks/${encodeURIComponent(trackCode)}/graph${qs(params || {})}`
    ),
  getNodeDetail: (nodeId: string) =>
    request<NodeDetailResponse>(`/nodes/${encodeURIComponent(nodeId)}`),
  getLesson: (lessonId: string) =>
    request<LessonDetail>(`/lessons/${encodeURIComponent(lessonId)}`),
  completeLesson: (lessonId: string) =>
    request<{ ok: boolean; node_id: string; mastery_score: number }>(
      `/lessons/${encodeURIComponent(lessonId)}/complete`,
      { method: 'POST' }
    ),
  submitLessonQuickCheck: (
    lessonId: string,
    answers: Record<string, string | string[]>
  ) =>
    request<LessonQuickCheckResponse>(
      `/lessons/${encodeURIComponent(lessonId)}/quick-check`,
      {
        method: 'POST',
        body: JSON.stringify({ answers }),
      }
    ),
  downloadLessonPptx: async (lessonId: string, filename = 'slides.pptx') => {
    const token = getStoredToken();
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const url = `${getApiBase()}/api/v1/lessons/${encodeURIComponent(lessonId)}/pptx`;
    const res = await fetch(url, { headers });
    if (!res.ok) {
      throw new ApiError(res.status, 'PPTX 下载失败', 'DOWNLOAD_ERROR');
    }
    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename.endsWith('.pptx') ? filename : `${filename}.pptx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);
  },
  uploadLessonPptx: (lessonId: string, file?: File) => {
    if (file) {
      const fd = new FormData();
      fd.append('file', file);
      return request<{
        ok: boolean;
        pptx_path: string;
        download_url: string;
        slide_count: number;
      }>(`/admin/lessons/${encodeURIComponent(lessonId)}/pptx`, { method: 'POST', body: fd }, true);
    }
    return request<{
      ok: boolean;
      pptx_path: string;
      download_url: string;
      slide_count: number;
    }>(`/admin/lessons/${encodeURIComponent(lessonId)}/pptx`, {
      method: 'POST',
      body: JSON.stringify({ generate_from_slides: true }),
    });
  },

  // Adaptive Closed-Loop Dashboard, 4-Dim Recommender, Jump-Test & Diagnostic
  getDashboard: (params: { track_code?: string; competition?: CompetitionType }) =>
    request<DashboardResponse>(`/adaptive/dashboard${qs(params)}`),
  getClosedLoop: (params: { track_code?: string; competition?: CompetitionType }) =>
    request<ClosedLoopResponse>(`/adaptive/closed-loop${qs(params)}`),
  getNextProblem: (params: {
    node_id?: string;
    track_code?: string;
    study_mode?: StudyMode;
    sprint_tier?: SprintTargetTier;
    exclude_ids?: string;
  }) => request<NextProblemResponse>(`/adaptive/next-problem${qs(params)}`),
  startJumpTest: (nodeId: string) =>
    request<JumpTestStartResponse>(
      `/adaptive/nodes/${encodeURIComponent(nodeId)}/jump-test`,
      { method: 'POST', body: JSON.stringify({ action: 'start' }) }
    ),
  submitJumpTest: (
    nodeId: string,
    answers: Record<string, Record<string, unknown>>
  ) =>
    request<JumpTestSubmitResponse>(
      `/adaptive/nodes/${encodeURIComponent(nodeId)}/jump-test`,
      { method: 'POST', body: JSON.stringify({ action: 'submit', answers }) }
    ),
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

  // Problems & Evaluation (4,000+ paginated pool)
  getProblems: (params: {
    competition?: CompetitionType;
    track_code?: string;
    node_id?: string;
    kind?: string;
    difficulty?: number;
    source_series?: string;
    quality_tier?: string;
    cognitive_level?: string;
    min_rating?: number;
    max_rating?: number;
    usage_pool?: string;
    copyright_status?: string;
    include_review_required?: boolean;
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
  reflectMistake: (payload: {
    problem_id: string;
    submission_id?: string;
    tag: 'idea_stuck' | 'boundary_bug' | 'overflow_oob' | 'complexity_tle';
    note?: string;
  }) =>
    request<{ id: string; problem_id: string; tag: string; label: string; created_at: string }>(
      '/mistakes/reflect',
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  getPitfalls: () => request<PitfallsResponse>('/mistakes/pitfalls'),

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
  coachUnlockNode: (studentId: string, nodeId: string, reason?: string) =>
    request<{ ok: boolean; student_id: string; node_id: string; override_type: string }>(
      `/coach/students/${encodeURIComponent(studentId)}/unlock-node`,
      { method: 'POST', body: JSON.stringify({ node_id: nodeId, reason }) }
    ),

  // V2 Multi-Source Authoring Studio & Curation Queue
  authoringFetch: (payload: {
    source: 'codeforces' | 'atcoder' | 'usaco' | 'cses' | 'paste' | 'original';
    identifier?: string | null;
    url?: string | null;
    raw_text?: string | null;
  }) =>
    request<AuthoringFetchResponse>('/authoring/fetch', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  authoringAnalyze: (payload: {
    title: string;
    raw_statement: string;
    samples: Array<{ input: string; output: string }>;
    source: string;
    difficulty_rating?: number;
    target_node_ids?: string[];
  }) =>
    request<AuthoringAnalyzeResponse>('/authoring/analyze', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  authoringGenerateTestdata: (payload: {
    slug: string;
    std_code: string;
    language: string;
    samples: Array<{ input: string; output: string }>;
    gen_code: string;
    validator_code?: string;
    case_count?: number;
    time_limit_ms?: number;
    memory_limit_mb?: number;
  }) =>
    request<AuthoringGenerateTestdataResponse>('/authoring/generate-testdata', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  authoringPublish: (payload: Record<string, unknown>) =>
    request<{
      ok: boolean;
      problem_id: string;
      slug: string;
      pid: string;
      quality_tier: string;
      usage_pools: string[];
      testdata_path: string;
      solution_count: number;
    }>('/authoring/publish', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getCurationQueue: (params?: {
    phase?: number;
    quality_tier?: string;
    copyright_status?: string;
  }) => request<CurationQueueResponse>(`/authoring/curation-queue${qs(params || {})}`),
  curateProblem: (problemId: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(
      `/authoring/problems/${encodeURIComponent(problemId)}/curate`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    ),

  // V2 AI Smart Bootcamp
  getBootcamps: () => request<BootcampSummary[]>('/bootcamps'),
  createBootcamp: (payload: {
    name: string;
    class_id?: string | null;
    days: number;
    daily_hours: number;
    target_award: string;
    province_tier: 'strong' | 'normal' | 'light';
    start_date?: string | null;
    student_ids?: string[];
  }) =>
    request<BootcampSummary>('/bootcamps', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getBootcampDetail: (bootcampId: string) =>
    request<BootcampDetailResponse>(`/bootcamps/${encodeURIComponent(bootcampId)}`),
  enrollBootcamp: (bootcampId: string, studentIds?: string[]) =>
    request<Record<string, unknown>>(
      `/bootcamps/${encodeURIComponent(bootcampId)}/enroll`,
      { method: 'POST', body: JSON.stringify(studentIds ? { student_ids: studentIds } : {}) }
    ),
  startBootcampPlacement: (bootcampId: string) =>
    request<BootcampPlacementStartResponse>(
      `/bootcamps/${encodeURIComponent(bootcampId)}/placement/start`,
      { method: 'POST' }
    ),
  submitBootcampPlacement: (
    bootcampId: string,
    answers: Record<string, Record<string, unknown>>
  ) =>
    request<BootcampPlacementSubmitResponse>(
      `/bootcamps/${encodeURIComponent(bootcampId)}/placement/submit`,
      { method: 'POST', body: JSON.stringify({ answers }) }
    ),
  getBootcampSchedule: (
    bootcampId: string,
    params?: { day_index?: number; student_id?: string }
  ) =>
    request<BootcampScheduleResponse>(
      `/bootcamps/${encodeURIComponent(bootcampId)}/schedule${qs(params || {})}`
    ),
  overrideBootcampTier: (
    bootcampId: string,
    studentId: string,
    tier: BootcampTier,
    reason?: string
  ) =>
    request<Record<string, unknown>>(
      `/bootcamps/${encodeURIComponent(bootcampId)}/members/${encodeURIComponent(studentId)}/tier`,
      { method: 'PATCH', body: JSON.stringify({ tier, reason }) }
    ),
  getBootcampNightlyReport: (bootcampId: string, dayIndex?: number) =>
    request<BootcampNightlyReport>(
      `/bootcamps/${encodeURIComponent(bootcampId)}/nightly-report${qs({ day_index: dayIndex })}`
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
