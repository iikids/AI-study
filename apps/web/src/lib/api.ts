import type {
  AiProviderItem,
  AiQuotaResponse,
  AiSessionMessage,
  AiTutorResponse,
  AuthoringAnalyzeResponse,
  AuthoringFetchResponse,
  AuthoringGenerateTestdataResponse,
  AuthResponse,
  BatchBuildPptxResponse,
  BootcampDetailResponse,
  BootcampNightlyReport,
  BootcampPlacementStartResponse,
  BootcampPlacementSubmitResponse,
  BootcampScheduleResponse,
  BootcampSummary,
  BootcampTier,
  CampusItem,
  ChapterSummariesResponse,
  ClosedLoopResponse,
  CoachAssignmentItem,
  CoachClassItem,
  CoachHeatmapResponse,
  CoachStudentDetail,
  CodeRunResponse,
  CompetitionType,
  ConsoleAuditLogItem,
  ConsoleBatchImportResponse,
  ConsoleOverviewResponse,
  ConsoleUserItem,
  ConsoleUsersResponse,
  CopyrightQueueResponse,
  CurationQueueResponse,
  Curriculum68Response,
  DashboardResponse,
  DiagnosticFinishReport,
  DiagnosticPrescriptionStep,
  DiagnosticPresetCode,
  DiagnosticPresetsResponse,
  DiagnosticResponse,
  DiagnosticSessionDetail,
  DiagnosticSubmitCodeResponse,
  DiagnosticSubmitResponse,
  ExamListItem,
  ExamReadinessResponse,
  ExamReport,
  ExamStartResponse,
  ExampleSubmitResponse,
  HydroImportResponse,
  JumpTestStartResponse,
  JumpTestSubmitResponse,
  KeyboardProgressResponse,
  KeyboardSaveResponse,
  LearningPace,
  LessonDetail,
  LessonQuickCheckResponse,
  MistakeItem,
  NextProblemResponse,
  NodeDetailResponse,
  ParentReportLinkItem,
  PitfallsResponse,
  ProblemDetail,
  ProblemListItem,
  PromptRunResponse,
  PublicParentReport,
  QuickPlacementHistoryItem,
  QuickPlacementResponse,
  SmartExamGenerateResponse,
  SmartExamPreset,
  SprintTargetTier,
  StressTestRequest,
  StressTestResponse,
  StudentExamCenterResponse,
  StudentHomeResponse,
  StudentOnboardingResponse,
  StudentPoolResponse,
  PracticeTopicsResponse,
  StudyMode,
  SubmissionDetail,
  TeacherAiGeneratePptResponse,
  TeacherExamDetail,
  TeacherExamSummary,
  TeacherExportMp4Job,
  TeacherLessonSaveResponse,
  TeacherProblemDetail,
  TeacherProblemsResponse,
  TemplateCheatsheetResponse,
  TrackGraphResponse,
  TrackSummary,
  User,
  UserRole,
} from '@/types/api';

export interface ClassInbox {
  classes: { id: string; name: string }[];
  items: {
    id: string; class_id: string; class_name: string; student: string; topic: string; updated_at: string;
    node_id: string | null; state: 'waiting' | 'answered' | 'checking' | 'retry' | 'verified';
    diagnostic_context?: Record<string, string> | null;
    messages: { role: string; text: string; at: string }[];
  }[];
}

export class ApiError extends Error {
  status: number;
  code: string;
  expiresAt?: string | null;

  constructor(status: number, message: string, code = 'API_ERROR', expiresAt?: string | null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.expiresAt = expiresAt;
  }
}

export const TOKEN_STORAGE_KEY = 'smart-learning-token';

export function getApiBase(): string {
  if (typeof window !== 'undefined' && window.__DESKTOP_API_BASE__) {
    return window.__DESKTOP_API_BASE__.replace(/\/+$/, '');
  }
  return '';
}

function tokenStorage() {
  return window.location.hostname === '127.0.0.1' && window.sessionStorage.getItem('oi-demo') === '1'
    ? window.sessionStorage : window.localStorage;
}

export function getStoredToken(): string | null {
  if (typeof window === 'undefined') return null;
  return tokenStorage().getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (typeof window === 'undefined') return;
  if (token) {
    tokenStorage().setItem(TOKEN_STORAGE_KEY, token);
  } else {
    tokenStorage().removeItem(TOKEN_STORAGE_KEY);
  }
}

export async function request<T>(
  path: string,
  options: RequestInit = {},
  isFormData = false,
  skipAuth = false
): Promise<T> {
  const token = skipAuth ? null : getStoredToken();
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
    let expiresAt: string | null = null;
    try {
      const errBody = await response.json();
      if (typeof errBody.code === 'string') {
        code = errBody.code;
      } else if (typeof errBody.detail === 'string' && errBody.detail === 'ACCOUNT_EXPIRED') {
        code = 'ACCOUNT_EXPIRED';
      }
      if (typeof errBody.expires_at === 'string') {
        expiresAt = errBody.expires_at;
      }
      if (typeof errBody.message === 'string' && errBody.message) {
        detail = errBody.message;
      } else if (typeof errBody.detail === 'string') {
        detail = errBody.detail;
      } else if (errBody.detail && typeof errBody.detail === 'object') {
        if (typeof errBody.detail.code === 'string') code = errBody.detail.code;
        if (typeof errBody.detail.expires_at === 'string') expiresAt = errBody.detail.expires_at;
        if (typeof errBody.detail.message === 'string') detail = errBody.detail.message;
        else if (typeof errBody.detail.detail === 'string') detail = errBody.detail.detail;
      } else if (Array.isArray(errBody.detail) && errBody.detail[0]?.msg) {
        detail = errBody.detail[0].msg;
      }
    } catch {
      // ignore non-json error body
    }

    if (response.status === 401 && !path.startsWith('/auth/login') && !skipAuth) {
      setStoredToken(null);
      window.dispatchEvent(new CustomEvent('auth:unauthorized'));
    } else if (
      response.status === 403 &&
      code === 'ACCOUNT_EXPIRED' &&
      !path.startsWith('/auth/login') &&
      !skipAuth
    ) {
      setStoredToken(null);
      window.dispatchEvent(
        new CustomEvent('auth:expired', { detail: { message: detail, expiresAt } })
      );
    }

    throw new ApiError(response.status, detail, code, expiresAt);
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
    answers: Record<string, string | number | string[]>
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
    role?: 'example' | 'practice';
    copyright_status?: string;
    include_review_required?: boolean;
    include_archived?: boolean;
    q?: string;
    page?: number;
    page_size?: number;
  }) =>
    request<{ items: ProblemListItem[]; total: number; page: number; page_size: number }>(
      `/problems${qs(params)}`
    ),
  getProblem: (problemId: string) =>
    request<ProblemDetail>(`/problems/${encodeURIComponent(problemId)}`),
  runSandboxCode: (payload: {
    language: string;
    code: string;
    stdin?: string;
    debug_asan?: boolean;
  }) =>
    request<CodeRunResponse>('/run-code', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runProblemCode: (
    problemId: string,
    payload: { language: string; code: string; stdin: string; debug_asan?: boolean }
  ) =>
    request<CodeRunResponse>(`/problems/${encodeURIComponent(problemId)}/run`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  stressTestProblem: (problemId: string, payload: StressTestRequest) =>
    request<StressTestResponse>(`/problems/${encodeURIComponent(problemId)}/stress-test`, {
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
  classInbox: () => request<ClassInbox>('/class-questions'),
  askTeacher: (payload: {
    class_id: string;
    text: string;
    lesson_id?: string | null;
    problem_id?: string | null;
    diagnostic_context?: Record<string, string> | null;
  }) =>
    request<{ id: string }>('/class-questions', { method: 'POST', body: JSON.stringify(payload) }),
  replyToQuestion: (id: string, text: string) =>
    request<{ id: string }>('/class-questions/' + encodeURIComponent(id) + '/reply', {
      method: 'POST', body: JSON.stringify({ text }),
    }),
  questionPractice: (id: string) =>
    request<{ problem_id: string }>('/class-questions/' + encodeURIComponent(id) + '/practice', { method: 'POST' }),
  recordSolutionView: (problemId: string) =>
    request<{ ok: boolean }>(`/problems/${encodeURIComponent(problemId)}/view-solution`, { method: 'POST' }),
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

  // Socratic / Adaptive AI Teacher (V7 auto profile + selection + 10-turn memory)
  askTutor: (payload: {
    problem_id?: string | null;
    lesson_id?: string | null;
    level?: 'auto' | 'L1' | 'L2' | 'L3';
    message: string;
    selected_text?: string | null;
    action_hint?: 'explain' | 'analogy' | 'code_walkthrough' | null;
    code?: string | null;
    prompt_draft?: string | null;
    last_verdict?: string | null;
    session_id?: string | null;
  }) =>
    request<AiTutorResponse>('/ai/tutor', {
      method: 'POST',
      body: JSON.stringify({ level: 'auto', ...payload }),
    }),
  getAiSessions: (
    params?: string | { problem_id?: string | null; lesson_id?: string | null }
  ) => {
    const query =
      typeof params === 'string'
        ? { problem_id: params }
        : {
            problem_id: params?.problem_id || undefined,
            lesson_id: params?.lesson_id || undefined,
          };
    return request<{
      sessions: Array<{
        id: string;
        problem_id: string | null;
        lesson_id?: string | null;
        messages: AiSessionMessage[];
      }>;
    }>(`/ai/sessions${qs(query)}`);
  },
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

  // =========================================================================
  // V3/V8 Student Portal & Real Mixed Diagnostic (`测`)
  // =========================================================================
  getStudentHome: (params?: { competition?: CompetitionType }) =>
    request<StudentHomeResponse>(`/student/home${qs(params || {})}`),
  submitStudentOnboarding: (
    modeOrPayload:
      | 'zero_basis'
      | 'experienced'
      | {
          mode: 'zero_basis' | 'experienced';
          age_band?: 'early_primary' | 'upper_primary' | 'junior' | 'senior';
          entry_background?: 'zero' | 'scratch_python' | 'cpp_basic' | 'contest';
          study_goal_type?: 'interest' | 'gesp' | 'csp_j' | 'csp_s' | 'noip' | 'class_sync';
          exam_target_date?: string | null;
          weekly_days?: number;
          minutes?: 10 | 20 | 40;
        }
  ) =>
    request<StudentOnboardingResponse>('/student/onboarding', {
      method: 'POST',
      body: JSON.stringify(
        typeof modeOrPayload === 'string' ? { mode: modeOrPayload } : modeOrPayload
      ),
    }),
  updateStudentProfile: (payload: {
    age_band?: 'early_primary' | 'upper_primary' | 'junior' | 'senior';
    entry_background?: 'zero' | 'scratch_python' | 'cpp_basic' | 'contest';
    study_goal_type?: 'interest' | 'gesp' | 'csp_j' | 'csp_s' | 'noip' | 'class_sync';
    exam_target_date?: string | null;
    weekly_days?: number;
    reading_mode?: 'early' | 'guided' | 'standard' | 'contest';
    goal?: 'learn' | 'practice' | 'exam';
    minutes?: 10 | 20 | 40;
  }) =>
    request<Record<string, unknown>>('/student/profile', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  getPracticeTopics: (params?: {
    phase?: number;
    node_id?: string;
    min_rating?: number;
    max_rating?: number;
    solved?: 'all' | 'solved' | 'unsolved' | 'true' | 'false';
    chinese_only?: boolean;
    source_series?: string;
    quality_tier?: string;
    cognitive_level?: string;
    multi_solution_only?: boolean;
    audit_status?: string;
    q?: string;
    limit?: number;
    offset?: number;
  }) => request<PracticeTopicsResponse>(`/student/practice/topics${qs(params || {})}`),
  quickPlacement: (payload: {
    action: 'start' | 'answer';
    history?: QuickPlacementHistoryItem[];
    mode?: 'quick_5' | 'adaptive_8';
    age_band?: 'early_primary' | 'upper_primary' | 'junior' | 'senior';
    background?: 'zero' | 'scratch_python' | 'cpp_basic' | 'contest';
  }) =>
    request<QuickPlacementResponse>('/diagnostic/quick-placement', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getStudentCurriculum68: () => request<Curriculum68Response>('/student/curriculum-68'),
  getDiagnosticPresets: () => request<DiagnosticPresetsResponse>('/diagnostic/presets'),
  startDiagnosticSession: (payload: {
    preset: DiagnosticPresetCode;
    phase?: number | null;
    node_ids?: string[] | null;
    topic_category?: string | null;
    resume?: boolean;
  }) =>
    request<DiagnosticSessionDetail>('/diagnostic/sessions/start', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getDiagnosticSession: (sessionId: string) =>
    request<DiagnosticSessionDetail>(
      `/diagnostic/sessions/${encodeURIComponent(sessionId)}`
    ),
  runDiagnosticCode: (
    sessionId: string,
    payload: { problem_id: string; language: string; code: string; stdin: string }
  ) =>
    request<CodeRunResponse>(
      `/diagnostic/sessions/${encodeURIComponent(sessionId)}/run-code`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  submitDiagnosticCode: (
    sessionId: string,
    payload: { problem_id: string; language: string; code: string }
  ) =>
    request<DiagnosticSubmitCodeResponse>(
      `/diagnostic/sessions/${encodeURIComponent(sessionId)}/submit-code`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  finishDiagnosticSession: (
    sessionId: string,
    objectiveAnswers: Record<string, string | string[]>,
    objectiveMeta?: Record<string, { uncertain?: boolean; skipped?: boolean }>
  ) =>
    request<DiagnosticFinishReport>(
      `/diagnostic/sessions/${encodeURIComponent(sessionId)}/finish`,
      {
        method: 'POST',
        body: JSON.stringify({
          objective_answers: objectiveAnswers,
          objective_meta: objectiveMeta || {},
        }),
      }
    ),
  applyDiagnosticPlan: (sessionId: string, addMistakes = true) =>
    request<{
      ok: boolean;
      added_mistakes_count: number;
      applied_steps: DiagnosticPrescriptionStep[];
      next_route: string;
    }>(`/diagnostic/sessions/${encodeURIComponent(sessionId)}/apply-plan`, {
      method: 'POST',
      body: JSON.stringify({ add_mistakes: addMistakes }),
    }),

  // =========================================================================
  // V3 Teacher Portal (`/teacher/*`, Student Pool, Courseware PPT, Parent Links)
  // =========================================================================
  getTeacherStudentPool: (params?: {
    q?: string;
    campus_id?: string;
    phase?: number;
    unassigned_only?: boolean;
    exclude_class_id?: string;
    exclude_bootcamp_id?: string;
    page?: number;
    page_size?: number;
  }) => request<StudentPoolResponse>(`/teacher/student-pool${qs(params || {})}`),
  createCoachClass: (payload: {
    name: string;
    track_code: string;
    campus_id?: string | null;
  }) =>
    request<CoachClassItem>('/coach/classes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  addStudentsToClassBatch: (classId: string, studentIds: string[]) =>
    request<{ ok: boolean; added_count: number; total_students: number }>(
      `/coach/classes/${encodeURIComponent(classId)}/students/batch`,
      { method: 'POST', body: JSON.stringify({ student_ids: studentIds }) }
    ),
  removeStudentFromClass: (classId: string, studentId: string) =>
    request<{ ok: boolean }>(
      `/coach/classes/${encodeURIComponent(classId)}/students/${encodeURIComponent(studentId)}`,
      { method: 'DELETE' }
    ),
  enrollBootcampBatch: (bootcampId: string, studentIds: string[]) =>
    request<{ ok: boolean; enrolled_count: number; total_members: number }>(
      `/bootcamps/${encodeURIComponent(bootcampId)}/enroll-batch`,
      { method: 'POST', body: JSON.stringify({ student_ids: studentIds }) }
    ),
  updateStudentStage: (
    studentId: string,
    payload: {
      assigned_track_code?: string;
      learning_pace?: LearningPace;
      oi_rating?: number | null;
    }
  ) =>
    request<{
      ok: boolean;
      student_id: string;
      assigned_track_code: string;
      oi_rating: number;
      stage_label: string;
    }>(`/teacher/students/${encodeURIComponent(studentId)}/stage`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  getTeacherCurriculum68: () => request<Curriculum68Response>('/teacher/curriculum-68'),
  saveTeacherLesson: (
    lessonId: string,
    payload: {
      title?: string;
      story_md?: string;
      knowledge_md?: string;
      slides_md?: string;
      quick_checks?: unknown[];
      interactive_blocks?: unknown[];
      video_url?: string | null;
      estimated_minutes?: number;
      rebuild_pptx?: boolean;
    }
  ) =>
    request<TeacherLessonSaveResponse>(
      `/teacher/lessons/${encodeURIComponent(lessonId)}`,
      { method: 'PUT', body: JSON.stringify(payload) }
    ),
  aiGenerateLessonPpt: (
    lessonId: string,
    payload?: {
      focus_notes?: string;
      target_slides?: number;
      rebuild_knowledge?: boolean;
      rebuild_pptx?: boolean;
    }
  ) =>
    request<TeacherAiGeneratePptResponse>(
      `/teacher/lessons/${encodeURIComponent(lessonId)}/ai-generate-ppt`,
      {
        method: 'POST',
        body: JSON.stringify({
          focus_notes: payload?.focus_notes ?? '',
          target_slides: payload?.target_slides ?? 12,
          rebuild_knowledge: payload?.rebuild_knowledge ?? true,
          rebuild_pptx: payload?.rebuild_pptx ?? true,
        }),
      }
    ),
  batchBuildPptx: (payload?: { only_missing?: boolean; node_codes?: string[] | null }) =>
    request<BatchBuildPptxResponse>('/admin/lessons/batch-build-pptx', {
      method: 'POST',
      body: JSON.stringify(payload || { only_missing: false }),
    }),
  createParentReportLink: (studentId: string, expiresDays = 30) =>
    request<ParentReportLinkItem>(
      `/teacher/students/${encodeURIComponent(studentId)}/parent-report-link`,
      { method: 'POST', body: JSON.stringify({ expires_days: expiresDays }) }
    ),
  getParentReportLinks: (studentId: string) =>
    request<ParentReportLinkItem[]>(
      `/teacher/students/${encodeURIComponent(studentId)}/parent-report-links`
    ),
  revokeParentReportLink: (linkId: string) =>
    request<{ ok: boolean; id: string; revoked: boolean }>(
      `/teacher/parent-report-links/${encodeURIComponent(linkId)}`,
      { method: 'DELETE' }
    ),
  getPublicParentReport: (token: string) =>
    request<PublicParentReport>(
      `/public/parent-report/${encodeURIComponent(token)}`,
      {},
      false,
      true
    ),

  // =========================================================================
  // V3 Super Admin Console (`/console/*`, STRICT `super_admin`)
  // =========================================================================
  getConsoleOverview: () => request<ConsoleOverviewResponse>('/console/overview'),
  getConsoleAuditLogs: (params?: {
    action?: string;
    actor_username?: string;
    page?: number;
    page_size?: number;
  }) =>
    request<{ items: ConsoleAuditLogItem[]; total: number; page: number; page_size: number }>(
      `/console/audit-logs${qs(params || {})}`
    ),
  getConsoleUsers: (params?: {
    role?: string;
    campus_id?: string;
    q?: string;
    is_active?: boolean;
    expiring_within_days?: number;
    expired?: boolean;
    page?: number;
    page_size?: number;
  }) => request<ConsoleUsersResponse>(`/console/users${qs(params || {})}`),
  createConsoleUser: (payload: {
    username: string;
    password: string;
    display_name: string;
    email?: string | null;
    role: UserRole;
    campus_id?: string | null;
    enabled_competitions?: CompetitionType[];
    assigned_track_code?: string | null;
    learning_pace?: LearningPace;
    season_years?: number | null;
    custom_end_year?: number | null;
    expires_at?: string | null;
    class_id?: string | null;
  }) =>
    request<ConsoleUserItem>('/console/users', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateConsoleUser: (
    userId: string,
    payload: {
      display_name?: string;
      email?: string | null;
      role?: UserRole;
      campus_id?: string | null;
      enabled_competitions?: CompetitionType[];
      assigned_track_code?: string | null;
      learning_pace?: LearningPace;
      oi_rating?: number;
      is_active?: boolean;
      season_years?: number | null;
      custom_end_year?: number | null;
      expires_at?: string | null;
      new_password?: string | null;
    }
  ) =>
    request<ConsoleUserItem>(`/console/users/${encodeURIComponent(userId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  renewConsoleUser: (
    userId: string,
    payload: { season_years?: number; custom_end_year?: number | null }
  ) =>
    request<ConsoleUserItem>(`/console/users/${encodeURIComponent(userId)}/renew`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  resetConsoleUserPassword: (userId: string, newPassword?: string | null) =>
    request<{
      ok: boolean;
      user_id: string;
      username: string;
      temporary_password: string;
    }>(`/console/users/${encodeURIComponent(userId)}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password: newPassword || null }),
    }),
  batchImportConsoleUsers: (payload: {
    csv_text: string;
    campus_id?: string | null;
    class_id?: string | null;
    enabled_competitions?: CompetitionType[];
    assigned_track_code?: string | null;
    season_years?: number | null;
    custom_end_year?: number | null;
  }) =>
    request<ConsoleBatchImportResponse>('/console/users/batch-import', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getConsoleCampuses: () => request<CampusItem[]>('/console/campuses'),
  createConsoleCampus: (payload: {
    name: string;
    code: string;
    address?: string | null;
    is_active?: boolean;
  }) =>
    request<CampusItem>('/console/campuses', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateConsoleCampus: (
    campusId: string,
    payload: { name?: string; address?: string | null; is_active?: boolean }
  ) =>
    request<CampusItem>(`/console/campuses/${encodeURIComponent(campusId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  getConsoleCopyrightQueue: (params?: {
    status?: 'review_required' | 'archived' | 'all';
    q?: string;
    page?: number;
    page_size?: number;
  }) => request<CopyrightQueueResponse>(`/console/copyright-queue${qs(params || {})}`),
  resolveCopyrightItem: (
    problemId: string,
    payload: {
      action: 'archive' | 'approve_clean' | 'keep_quarantined';
      note?: string;
    }
  ) =>
    request<{
      ok: boolean;
      problem_id: string;
      copyright_status: string;
      is_archived: boolean;
    }>(`/console/copyright-queue/${encodeURIComponent(problemId)}/resolve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // =========================================================================
  // V4 Keyboard Dojo, Learn-by-Doing Examples & 13-Tier Official Smart Exams
  // =========================================================================
  getKeyboardProgress: () =>
    request<KeyboardProgressResponse>('/student/keyboard-progress'),
  saveKeyboardProgress: (payload: {
    stage_code: string;
    wpm: number;
    accuracy: number;
  }) =>
    request<KeyboardSaveResponse>('/student/keyboard-progress', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  runLessonExample: (
    lessonId: string,
    problemId: string,
    payload: { language: string; code: string; stdin: string; debug_asan?: boolean }
  ) =>
    request<CodeRunResponse>(
      `/lessons/${encodeURIComponent(lessonId)}/examples/${encodeURIComponent(problemId)}/run`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  submitLessonExample: (
    lessonId: string,
    problemId: string,
    payload: { language: string; code: string }
  ) =>
    request<ExampleSubmitResponse>(
      `/lessons/${encodeURIComponent(lessonId)}/examples/${encodeURIComponent(problemId)}/submit`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  hintLessonExample: (lessonId: string, problemId: string, code = '') =>
    request<{ problem_id: string; hint: string }>(
      `/lessons/${encodeURIComponent(lessonId)}/examples/${encodeURIComponent(problemId)}/hint`,
      { method: 'POST', body: JSON.stringify({ code }) }
    ),

  getStudentExamCenter: () =>
    request<StudentExamCenterResponse>('/exams/student-center'),
  smartGenerateStudentExam: (examLevel?: string | null) =>
    request<SmartExamGenerateResponse>('/exams/smart-generate', {
      method: 'POST',
      body: JSON.stringify({ exam_level: examLevel || null }),
    }),

  getTeacherExamPresets: () =>
    request<SmartExamPreset[]>('/teacher/exams/presets'),
  createTeacherSmartExamDraft: (payload: {
    exam_level: string;
    title?: string | null;
    target_class_id?: string | null;
    target_bootcamp_id?: string | null;
    focus_node_ids?: string[];
    duration_minutes?: number | null;
  }) =>
    request<TeacherExamDetail>('/teacher/exams/smart-draft', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getTeacherExams: () => request<TeacherExamSummary[]>('/teacher/exams'),
  getTeacherExamDetail: (examId: string) =>
    request<TeacherExamDetail>(`/teacher/exams/${encodeURIComponent(examId)}`),
  replaceTeacherExamSlot: (
    examId: string,
    payload: { slot_index: number; replacement_problem_id?: string | null }
  ) =>
    request<TeacherExamDetail>(
      `/teacher/exams/${encodeURIComponent(examId)}/replace-slot`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  updateTeacherExam: (
    examId: string,
    payload: {
      title?: string;
      duration_minutes?: number;
      slot_scores?: Record<string, number>;
    }
  ) =>
    request<TeacherExamDetail>(`/teacher/exams/${encodeURIComponent(examId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  publishTeacherExam: (
    examId: string,
    payload: {
      target_class_id?: string | null;
      target_bootcamp_id?: string | null;
      target_student_ids?: string[];
    }
  ) =>
    request<TeacherExamDetail>(
      `/teacher/exams/${encodeURIComponent(examId)}/publish`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),

  // =========================================================================
  // V5.2 Exam Readiness Estimator & Teacher Async 1080p MP4 Export
  // =========================================================================
  getStudentExamReadiness: () =>
    request<ExamReadinessResponse>('/student/exam-readiness'),
  getTeacherStudentExamReadiness: (studentId: string) =>
    request<ExamReadinessResponse>(
      `/teacher/students/${encodeURIComponent(studentId)}/exam-readiness`
    ),
  startTeacherExportMp4: (
    nodeIdOrCode: string,
    payload: { force_rebuild?: boolean; include_narration?: boolean } = {}
  ) =>
    request<TeacherExportMp4Job>(
      `/teacher/courseware/${encodeURIComponent(nodeIdOrCode)}/export-mp4`,
      {
        method: 'POST',
        body: JSON.stringify({
          force_rebuild: false,
          include_narration: true,
          ...payload,
        }),
      }
    ),
  getTeacherExportMp4Job: (jobId: string) =>
    request<TeacherExportMp4Job>(
      `/teacher/courseware/export-jobs/${encodeURIComponent(jobId)}`
    ),
  downloadTeacherExportMp4: async (jobId: string, filename = 'vibe_lesson_1080p.mp4') => {
    const token = getStoredToken();
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const url = `${getApiBase()}/api/v1/teacher/courseware/export-jobs/${encodeURIComponent(jobId)}/download`;
    const res = await fetch(url, { headers });
    if (!res.ok) {
      throw new ApiError(res.status, '1080p 视频下载失败', 'DOWNLOAD_ERROR');
    }
    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename.endsWith('.mp4') ? filename : `${filename}.mp4`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 2500);
  },

  // =========================================================================
  // V5.3 Chapter Summaries (Phase 0-5) & 68-Template C++17 Cheatsheet
  // =========================================================================
  getChapterSummaries: (phase?: number) =>
    request<ChapterSummariesResponse>(`/curriculum/chapter-summaries${qs({ phase })}`),
  getTemplateCheatsheet: (params?: { phase?: number; category?: string; q?: string }) =>
    request<TemplateCheatsheetResponse>(`/curriculum/templates${qs(params || {})}`),

  // =========================================================================
  // V7 Teacher Problem Audit Status, Multi-Solution Preview & Pool Management
  // =========================================================================
  getTeacherProblems: (params?: {
    q?: string;
    phase?: number;
    node_id?: string;
    quality_tier?: string;
    cognitive_level?: string;
    source?: string;
    source_series?: string;
    audit_status?: string;
    min_solutions?: number;
    exam_reserved_only?: boolean;
    include_archived?: boolean;
    page?: number;
    page_size?: number;
  }) => request<TeacherProblemsResponse>(`/teacher/problems${qs(params || {})}`),
  getTeacherProblemDetail: (problemId: string) =>
    request<TeacherProblemDetail>(`/teacher/problems/${encodeURIComponent(problemId)}`),
  updateTeacherProblemPool: (
    problemId: string,
    payload: {
      is_exam_reserved?: boolean;
      usage_pools?: string[];
      audit_status?: 'unreviewed' | 'verified' | 'needs_fix';
      audit_notes?: string;
    }
  ) =>
    request<{
      ok?: boolean;
      id?: string;
      is_exam_reserved?: boolean;
      usage_pools?: string[];
      audit_status?: 'unreviewed' | 'verified' | 'needs_fix';
      audit_notes?: string | null;
      audited_at?: string | null;
      audited_by?: string | null;
    }>(`/teacher/problems/${encodeURIComponent(problemId)}/pool`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
};
