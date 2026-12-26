export type UserRole = 'super_admin' | 'content_author' | 'coach' | 'student';
export type CompetitionType = 'oi' | 'llm';
export type ProblemKind = 'oi_objective' | 'oi_code' | 'llm_objective' | 'llm_prompt';
export type NodeMasteryStatus = 'unstarted' | 'weak' | 'learning' | 'mastered';

export type LearningPace = 'primary' | 'junior' | 'senior';
export type StudyMode = 'foundation' | 'sprint';
export type SprintTargetTier = 'T1_T2' | 'T3_T4' | 'ALL';
export type QualityTier = 'S' | 'A' | 'B';
export type CognitiveLevel = 'T1' | 'T2' | 'T3' | 'T4';
export type ClosedLoopStep = 'diagnose' | 'learn' | 'practice' | 'exam';
export type BootcampTier = 'A' | 'B' | 'C';
export type BootcampFeasibility = 'reachable' | 'borderline' | 'foundation';

export interface User {
  id: string;
  tenant_id: string;
  username: string;
  display_name: string;
  role: UserRole;
  email: string | null;
  target_track_code: string | null;
  exam_target_date: string | null;
  active_exam_attempt_id: string | null;
  oi_rating?: number;
  impl_rating?: number;
  model_rating?: number;
  thinking_rating?: number;
  opt_rating?: number;
  theory_rating?: number;
  learning_pace?: LearningPace;
  study_mode?: StudyMode;
  sprint_target_tier?: SprintTargetTier;
  stage_label?: string;
  active_bootcamp_id?: string | null;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface TrackSummary {
  id: string;
  code: string;
  name: string;
  competition: CompetitionType;
  stage: string;
  description: string;
  sort_order: number;
  node_count: number;
  mastery_avg: number;
}

export interface TrackRef {
  id: string;
  code: string;
  name: string;
  competition: CompetitionType;
  stage?: string;
}

export interface KnowledgeNodeWithMastery {
  id: string;
  code: string;
  title: string;
  phase?: number;
  gesp_level?: number | null;
  estimated_hours?: number;
  category: string;
  difficulty: number;
  exam_weight: number;
  position_x: number;
  position_y: number;
  summary: string;
  lesson_count: number;
  problem_count: number;
  example_count?: number;
  practice_count?: number;
  mastery_score: number;
  status: NodeMasteryStatus;
  unlocked: boolean;
  unlock_source?: string;
  auto_skipped?: boolean;
  quick_check_passed?: boolean;
  next_review_at: string | null;
}

export interface KnowledgeEdge {
  id: string;
  source_node_id: string;
  target_node_id: string;
  relation: string;
}

export interface TrackGraphResponse {
  track: TrackRef;
  nodes: KnowledgeNodeWithMastery[];
  edges: KnowledgeEdge[];
}

export interface NodeDetailResponse {
  node: KnowledgeNodeWithMastery;
  prerequisites: Array<{
    id: string;
    code: string;
    title: string;
    mastery_score: number;
  }>;
  lessons: Array<{
    id: string;
    title: string;
    estimated_minutes: number;
    has_video: boolean;
    completed: boolean;
  }>;
  problems: Array<{
    id: string;
    slug: string;
    pid: string;
    title: string;
    kind: ProblemKind;
    difficulty: number;
    solved: boolean;
    best_score: number;
  }>;
}

export interface InteractiveCodeBlock {
  id: string;
  type: 'code';
  title: string;
  language: string;
  code: string;
  stdin?: string;
}

export interface InteractivePromptBlock {
  id: string;
  type: 'prompt';
  title: string;
  system_prompt?: string;
  user_prompt?: string;
  test_input?: string;
  sample_output?: string;
}

export type InteractiveBlock = InteractiveCodeBlock | InteractivePromptBlock;

export interface SixPartAnalysis {
  problem_breakdown?: string;
  brute_force_bottleneck?: string;
  naive_bottleneck?: string;
  core_insight_walkthrough?: string;
  core_derivation?: string;
  pitfalls?: string[];
  annotated_code_notes?: string;
  code_walkthrough?: string;
  pattern_mantra?: string;
  editorial_md?: string;
}

export interface ProblemSolutionItem {
  id?: string;
  approach_name: string;
  time_complexity: string;
  space_complexity: string;
  target_stage: string;
  required_node_ids?: string[];
  required_node_codes?: string[];
  six_part_analysis: SixPartAnalysis;
  std_code: string;
  is_verified?: boolean;
}

export interface LessonExampleProblem {
  id: string;
  pid: string;
  title: string;
  difficulty_rating?: number;
  cognitive_level?: CognitiveLevel;
  source_series?: string;
  quality_tier?: QualityTier;
  content_md: string;
  samples?: Array<{ input: string; output: string }>;
  solutions: ProblemSolutionItem[];
}

export interface LessonQuickCheckItem {
  id: string;
  type: 'select' | 'multiselect' | 'input';
  prompt?: string;
  prompt_md?: string;
  choices?: string[];
}

export interface LessonQuickCheckResponse {
  passed: boolean;
  score: number;
  max_score: number;
  items: Array<{
    id: string;
    correct: boolean;
    expected_answer: string;
    explanation?: string;
  }>;
  unlocked_practice: boolean;
  mastery_score: number;
}

export interface LessonDetail {
  id: string;
  node_id: string;
  node_title: string;
  track_code: string;
  competition: CompetitionType;
  title: string;
  content_md: string;
  story_md?: string;
  knowledge_md?: string;
  slides_md?: string;
  has_pptx?: boolean;
  pptx_download_url?: string | null;
  quick_checks?: LessonQuickCheckItem[];
  quick_check_passed?: boolean;
  interactive_blocks: InteractiveBlock[];
  video_url: string | null;
  estimated_minutes: number;
  completed: boolean;
  examples?: LessonExampleProblem[];
  linked_problems: Array<{
    id: string;
    pid?: string;
    title: string;
    kind: ProblemKind;
    difficulty: number;
    solved: boolean;
  }>;
}

export interface RadarPoint {
  key?: string;
  dimension: string;
  rating?: number;
  score: number;
  full_mark: number;
}

export interface RoadmapNodeItem {
  id: string;
  code: string;
  title: string;
  phase: number;
  gesp_level: number | null;
  category: string;
  mastery_score: number;
  status: NodeMasteryStatus;
  unlocked: boolean;
  unlock_source: string;
  auto_skipped: boolean;
  quick_check_passed: boolean;
  lesson_id: string | null;
  problem_count: number;
}

export interface ClosedLoopResponse {
  stage: {
    phase: number;
    code: string;
    title: string;
    target_exam: string;
    oi_rating: number;
    next_stage_title: string;
    core_green_rate: number;
    core_green_count: number;
    core_total_count: number;
    rating_target: number;
    dual_condition_met: boolean;
  };
  profile: {
    oi_rating: number;
    impl_rating: number;
    model_rating: number;
    thinking_rating: number;
    opt_rating: number;
    theory_rating: number;
    learning_pace: LearningPace;
    study_mode: StudyMode;
    sprint_target_tier: SprintTargetTier;
  };
  radar_5dim: RadarPoint[];
  primary_action: {
    step: ClosedLoopStep;
    title: string;
    subtitle: string;
    node_id: string | null;
    node_title: string | null;
    target_id: string | null;
    route: string;
    reason: string;
  };
  track_view: {
    id: string;
    code: string;
    name: string;
    competition: CompetitionType;
    mastered_nodes: number;
    total_nodes: number;
    percent: number;
    auto_skipped_count: number;
  };
  roadmap_nodes: RoadmapNodeItem[];
  stats: {
    solved_count: number;
    due_reviews_count: number;
    pitfalls_count: number;
    ai_tokens_used_today: number;
    ai_tokens_limit_today: number;
  };
  active_bootcamp: {
    id: string;
    name: string;
    tier: BootcampTier | null;
    award_readiness: number;
    placement_completed: boolean;
  } | null;
  active_exam_lock: {
    locked: boolean;
    attempt_id: string | null;
    exam_id: string | null;
  };
}

export interface NextProblemResponse {
  problem: ProblemDetail | null;
  recommendation: {
    mode: string;
    gate1_unlocked_via_solution: string | null;
    gate2_cognitive_level: CognitiveLevel;
    gate3_target_dimension: string;
    gate3_target_dimension_label: string;
    gate4_target_rating: number;
    problem_rating: number;
    estimated_pass_prob: number;
    is_review: boolean;
    reason: string;
  } | null;
  alternatives: ProblemListItem[];
}

export interface JumpTestStartResponse {
  node_id: string;
  node_title: string;
  pass_threshold: number;
  questions: ProblemDetail[];
}

export interface JumpTestSubmitResponse {
  passed: boolean;
  score: number;
  max_score: number;
  accuracy: number;
  mastery_score: number;
  unlocked_node_ids: string[];
}

export interface PitfallsResponse {
  total_reflections: number;
  items: Array<{
    tag: string;
    label: string;
    count: number;
    advice: string;
    recent_problems: Array<{
      problem_id: string;
      title: string;
      note: string;
      created_at: string;
    }>;
  }>;
}

export interface AdaptiveTask {
  id: string;
  task_type: 'lesson' | 'problem' | 'review' | 'diagnostic';
  title: string;
  subtitle: string;
  node_id: string;
  node_title: string;
  target_id: string;
  problem_kind: ProblemKind | null;
  difficulty: number;
  reason: string;
  completed: boolean;
}

export interface DashboardResponse {
  track: TrackRef;
  exam_countdown_days: number | null;
  overall_mastery: number;
  stage_progress: {
    mastered_nodes: number;
    total_nodes: number;
    percent: number;
  };
  radar: RadarPoint[];
  today_tasks: AdaptiveTask[];
  stats: {
    solved_count: number;
    due_reviews_count: number;
    active_assignments_count: number;
    ai_tokens_used_today: number;
    ai_tokens_limit_today: number;
  };
  active_exam_lock: {
    locked: boolean;
    attempt_id: string | null;
    exam_id: string | null;
  };
}

export interface ObjectiveSchemaItem {
  id: string;
  type: 'select' | 'multiselect' | 'input';
  max_score: number;
  choices?: string[];
}

export interface DiagnosticQuestion {
  problem_id: string;
  node_id: string;
  node_title: string;
  title: string;
  kind: ProblemKind;
  content_md: string;
  objective_schema: ObjectiveSchemaItem[];
}

export interface DiagnosticResponse {
  track: { code: string; name: string; competition: CompetitionType };
  duration_minutes: number;
  questions: DiagnosticQuestion[];
}

export interface DiagnosticSubmitResponse {
  score: number;
  max_score: number;
  accuracy: number;
  radar: RadarPoint[];
  node_results: Array<{
    node_id: string;
    node_title: string;
    old_mastery: number;
    new_mastery: number;
    status: NodeMasteryStatus;
  }>;
  recommended_start_node: {
    id: string;
    code: string;
    title: string;
    mastery_score: number;
  } | null;
}

export interface ProblemListItem {
  id: string;
  slug: string;
  pid: string;
  title: string;
  competition: CompetitionType;
  kind: ProblemKind;
  difficulty: number;
  difficulty_rating?: number;
  cognitive_level?: CognitiveLevel;
  source_series?: string;
  quality_tier?: QualityTier;
  usage_pools?: string[];
  copyright_status?: string;
  track_code: string;
  node_id: string;
  node_title: string;
  tags: string[];
  solved: boolean;
  best_score: number;
}

export interface PromptRubricDimension {
  dimension: string;
  max_score: number;
  criteria: string;
}

export interface PromptSpec {
  scenario: string;
  constraints: string[];
  sample_inputs: Array<{ name: string; input: string }>;
  rubric: PromptRubricDimension[];
  starter_system_prompt?: string;
  starter_user_prompt?: string;
}

export interface ProblemDetail {
  id: string;
  slug: string;
  pid: string;
  title: string;
  competition: CompetitionType;
  kind: ProblemKind;
  difficulty: number;
  difficulty_rating?: number;
  cognitive_level?: CognitiveLevel;
  source_series?: string;
  quality_tier?: QualityTier;
  usage_pools?: string[];
  copyright_status?: string;
  track_code: string;
  node_id: string;
  node_title: string;
  content_md: string;
  tags: string[];
  time_limit_ms: number | null;
  memory_limit_mb: number | null;
  samples: Array<{ input: string; output: string }>;
  languages: string[];
  starter_code: Record<string, string>;
  objective_schema: ObjectiveSchemaItem[] | null;
  prompt_spec: PromptSpec | null;
  user_status: {
    solved: boolean;
    best_score: number;
    attempts: number;
  };
}

export interface CodeRunResponse {
  status: string;
  stdout: string;
  stderr: string;
  compile_output: string;
  time_ms: number;
  memory_kb: number;
  exit_code: number;
}

export interface PromptAssertionResult {
  name: string;
  passed: boolean;
  detail: string;
}

export interface PromptRunResponse {
  output: string;
  latency_ms: number;
  tokens_used: number;
  mode: string;
  preview_assertions: PromptAssertionResult[];
}

export interface ObjectiveGradeItem {
  id: string;
  correct: boolean;
  user_answer: string | string[];
  expected_answer: string | string[];
  score: number;
  max_score: number;
  explanation?: string;
}

export interface CodeTestcaseResult {
  id: string;
  subtask_id?: number;
  verdict: string;
  time_ms: number;
  memory_kb: number;
  score: number;
  message?: string;
}

export interface CodeSubtaskResult {
  id: number;
  verdict: string;
  score: number;
  max_score: number;
  cases: string[];
}

export interface PromptRubricScore {
  dimension: string;
  score: number;
  max_score: number;
  feedback: string;
}

export interface SubmissionDetail {
  id: string;
  problem_id: string;
  problem_title: string;
  kind: ProblemKind;
  status: string;
  verdict: string;
  score: number;
  max_score: number;
  time_ms: number | null;
  memory_kb: number | null;
  compile_output: string;
  language?: string | null;
  code?: string | null;
  coach_comment?: string | null;
  details: {
    subtasks?: CodeSubtaskResult[];
    cases?: CodeTestcaseResult[];
    items?: ObjectiveGradeItem[];
    wrong_items?: string[];
    mode?: string;
    rule_score?: number;
    rule_max_score?: number;
    rubric_score?: number;
    rubric_max_score?: number;
    case_outputs?: Array<{ case_name: string; input: string; output: string }>;
    rule_assertions?: PromptAssertionResult[];
    rubric_scores?: PromptRubricScore[];
    overall_feedback?: string;
    improvements?: string[];
    coach_comment?: string;
  };
  mastery_delta: number;
  added_to_mistakes: boolean;
  rating_delta?: number;
  new_oi_rating?: number;
  needs_reflection?: boolean;
  created_at: string;
}

export interface MistakeItem {
  id: string;
  problem_id: string;
  problem_title: string;
  problem_kind: ProblemKind;
  competition: CompetitionType;
  track_code: string;
  node_id: string;
  node_title: string;
  error_tag: string;
  last_score: number;
  status: 'open' | 'reviewing' | 'resolved';
  review_count: number;
  next_review_at: string | null;
  is_due: boolean;
  wrong_detail: Record<string, unknown>;
  updated_at: string;
}

export interface AiTutorResponse {
  session_id: string;
  level: 'L1' | 'L2' | 'L3';
  reply: string;
  refused_full_solution: boolean;
  detected_approach?: string | null;
  model_used: string;
  tokens_used: number;
  tokens_remaining_today: number;
}

export interface AiSessionMessage {
  role: 'user' | 'assistant';
  level?: 'L1' | 'L2' | 'L3';
  content: string;
  created_at: string;
}

export interface AiQuotaResponse {
  used_today: number;
  daily_limit: number;
  remaining: number;
  locked_by_exam: boolean;
}

export interface ExamListItem {
  id: string;
  title: string;
  competition: CompetitionType;
  track_code: string;
  duration_minutes: number;
  problem_count: number;
  strict_fullscreen: boolean;
  latest_attempt: {
    id: string;
    score: number;
    max_score: number;
    status: string;
    submitted_at: string | null;
  } | null;
}

export interface ExamStartResponse {
  attempt_id: string;
  exam_id: string;
  title: string;
  started_at: string;
  ends_at: string;
  duration_minutes: number;
  exam_locked: boolean;
  problems: ProblemDetail[];
}

export interface ExamReport {
  attempt_id: string;
  exam_id: string;
  exam_title: string;
  score: number;
  max_score: number;
  accuracy: number;
  duration_seconds: number;
  focus_loss_count: number;
  submitted_at: string;
  item_results: Array<{
    problem_id: string;
    title: string;
    kind: ProblemKind;
    verdict: string;
    score: number;
    max_score: number;
    submission_id: string;
  }>;
  node_breakdown: Array<{
    node_id: string;
    node_title: string;
    score: number;
    max_score: number;
    mastery_after: number;
  }>;
  weak_nodes: Array<{
    node_id: string;
    node_title: string;
    mastery_after?: number;
  }>;
}

export interface CoachClassItem {
  id: string;
  name: string;
  track_code: string;
  student_count: number;
}

export interface CoachHeatmapResponse {
  class_info: { id: string; name: string; track_code: string };
  track_code: string;
  nodes: Array<{ id: string; code: string; title: string; category: string }>;
  students: Array<{
    user_id: string;
    username: string;
    display_name: string;
    avg_mastery: number;
    solved_count: number;
    risk_level: 'low' | 'medium' | 'high';
    scores: Record<string, number>;
  }>;
}

export interface CoachStudentDetail {
  student: {
    id: string;
    username: string;
    display_name: string;
    target_track_code: string;
  };
  mastery: Array<{
    node_id: string;
    node_title: string;
    track_code: string;
    mastery_score: number;
    status: NodeMasteryStatus;
  }>;
  recent_submissions: SubmissionDetail[];
  mistakes_open_count: number;
  exam_attempts: Array<{
    attempt_id: string;
    exam_title: string;
    score: number;
    max_score: number;
    focus_loss_count: number;
    status: string;
    started_at: string;
    events: Array<{
      event_type: string;
      detail: string;
      created_at: string;
    }>;
  }>;
}

export interface CoachAssignmentItem {
  id: string;
  class_id: string;
  title: string;
  description?: string;
  track_code?: string;
  problem_ids: string[];
  due_at: string | null;
  created_at: string;
}

export interface HydroImportResponse {
  imported_count: number;
  problems: Array<{
    id: string;
    slug: string;
    pid: string;
    title: string;
    kind: ProblemKind;
    testcase_count: number;
    node_id: string | null;
  }>;
  warnings: string[];
}

export interface AiProviderItem {
  id: string;
  name: string;
  provider_type: string;
  base_url: string;
  model_name: string;
  purpose: 'general' | 'tutor' | 'judge' | 'authoring' | 'author';
  daily_token_limit_per_student: number;
  is_default: boolean;
  is_active: boolean;
  api_key_masked: string;
  has_api_key: boolean;
}

// --- V2 Authoring Studio & Curation Queue ---
export interface AuthoringFetchResponse {
  source: string;
  identifier: string;
  local_hit: boolean;
  local_problem_id: string | null;
  needs_manual_paste: boolean;
  title: string;
  raw_statement: string;
  samples: Array<{ input: string; output: string }>;
  difficulty_rating: number;
  source_tags: string[];
  time_limit_ms: number;
  memory_limit_mb: number;
  message: string;
}

export interface AuthoringAnalyzeResponse {
  mode: string;
  translated_title: string;
  content_md: string;
  difficulty_rating: number;
  cognitive_level: CognitiveLevel;
  suggested_nodes: Array<{
    node_id: string;
    code: string;
    title: string;
    is_primary: boolean;
    role: string;
  }>;
  dimension_weights: Record<string, number>;
  solutions: ProblemSolutionItem[];
  gen_code: string;
  validator_code: string;
}

export interface AuthoringGenerateTestdataResponse {
  ok: boolean;
  status: string;
  error: string;
  compile_output: string;
  target_dir: string;
  config_yaml: string;
  total_bytes: number;
  sample_results: Array<{
    sample_id: number;
    verdict: string;
    time_ms: number;
    memory_kb: number;
    actual_preview: string;
    expected_preview: string;
    message: string;
  }>;
  cases: Array<{
    case_id: number;
    in_bytes: number;
    out_bytes: number;
    time_ms: number;
    memory_kb: number;
    in_preview: string;
    out_preview: string;
    status: string;
    message: string;
  }>;
}

export interface CurationQueueResponse {
  summary: {
    total_problems: number;
    s_count: number;
    a_count: number;
    b_count: number;
    review_required_count: number;
    exam_reserved_count: number;
    nodes_with_s_example: number;
    total_nodes: number;
  };
  nodes: Array<{
    node_id: string;
    code: string;
    title: string;
    phase: number;
    gesp_level: number | null;
    s_count: number;
    a_count: number;
    b_count: number;
    example_count: number;
    practice_count: number;
    total_count: number;
    needs_curation: boolean;
  }>;
}

// --- V2 AI Smart Bootcamp ---
export interface BootcampSummary {
  id: string;
  name: string;
  class_id: string | null;
  days: number;
  daily_hours: number;
  total_hours: number;
  target_award: string;
  province_tier: 'strong' | 'normal' | 'light';
  start_date: string | null;
  member_count?: number;
  my_membership?: {
    tier: BootcampTier | null;
    feasibility: BootcampFeasibility | null;
    sub_goal: string;
    placement_completed: boolean;
    award_readiness: number;
  } | null;
}

export interface BootcampMemberRow {
  user_id: string;
  username: string;
  display_name: string;
  tier: BootcampTier | null;
  feasibility: BootcampFeasibility | null;
  sub_goal: string;
  placement_completed: boolean;
  placement_score: number | null;
  award_readiness: number;
  promotion_suggestion: string | null;
}

export interface BootcampDetailResponse extends BootcampSummary {
  benchmark: {
    code?: string;
    name?: string;
    target_award?: string;
    target_rating: number;
    target_green_rate: number;
    target_mock_score: number;
    max_mock_score?: number;
  };
  members: BootcampMemberRow[];
}

export interface BootcampPlacementStartResponse {
  bootcamp_id: string;
  duration_minutes: number;
  questions: ProblemDetail[];
}

export interface BootcampPlacementSubmitResponse {
  bootcamp_id: string;
  placement_score: number;
  max_score: number;
  gap_hours: number;
  total_hours: number;
  feasibility: BootcampFeasibility;
  sub_goal: string;
  tier: BootcampTier;
  award_readiness: number;
  day1_plan: BootcampDayPlan;
}

export interface BootcampScheduleTask {
  id?: string;
  type: 'lesson' | 'problem' | 'exam' | 'review' | 'upsolve';
  title: string;
  target_id: string;
  route?: string;
  node_title?: string;
  completed?: boolean;
}

export interface BootcampScheduleBlock {
  slot: string;
  title: string;
  tasks: BootcampScheduleTask[];
}

export interface BootcampDayPlan {
  day_index: number;
  day_type: string;
  theme?: string;
  blocks: BootcampScheduleBlock[];
}

export interface BootcampScheduleResponse {
  bootcamp: BootcampSummary;
  member: {
    tier: BootcampTier | null;
    feasibility: BootcampFeasibility | null;
    sub_goal: string;
    placement_completed: boolean;
    award_readiness: number;
    readiness_breakdown: {
      core_green_rate: number;
      rating_rate: number;
      mock_rate: number;
    };
    promotion_suggestion: string | null;
  };
  current_day: number;
  days: BootcampDayPlan[];
  upsolve_queue: ProblemListItem[];
}

export interface BootcampNightlyReport {
  bootcamp_id: string;
  bootcamp_name: string;
  day_index: number;
  generated_at: string;
  active_students: number;
  avg_readiness: number;
  tier_distribution: Record<string, number>;
  promotion_suggestions: Array<{
    student_id: string;
    display_name: string;
    current_tier: string;
    suggested_tier: string;
    reason: string;
  }>;
  student_summaries: Array<{
    student_id: string;
    display_name: string;
    tier: string | null;
    feasibility: string | null;
    award_readiness: number;
    solved_today: number;
    upsolve_pending: number;
  }>;
  share_text_md: string;
}
