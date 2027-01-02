import type { V5SlideLesson, VibeLessonVideo } from '@/types/v5';

export type UserRole = 'super_admin' | 'content_author' | 'coach' | 'student';
export type CompetitionType = 'oi' | 'llm';
export type ProblemKind = 'oi_objective' | 'oi_code' | 'llm_objective' | 'llm_prompt';
export type NodeMasteryStatus = 'unstarted' | 'weak' | 'learning' | 'mastered';

export type LearningPace = 'primary' | 'junior' | 'senior';
export type StudyMode = 'foundation' | 'sprint';
export type SprintTargetTier = 'T1_T2' | 'T3_T4' | 'ALL';
export type QualityTier = 'S' | 'A' | 'B';
export type CognitiveLevel = 'T1' | 'T2' | 'T3' | 'T4';
export type ProblemAuditStatus = 'unreviewed' | 'verified' | 'needs_fix';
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
  campus_id?: string | null;
  campus_name?: string | null;
  enabled_competitions?: CompetitionType[];
  assigned_track_code?: string | null;
  target_track_code: string | null;
  exam_target_date: string | null;
  expires_at?: string | null;
  days_until_expiry?: number | null;
  default_portal?: '/student' | '/teacher' | '/console';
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
  expected_stdout?: string;
  expected_output?: string;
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
  required_node_titles?: string[];
  six_part_analysis?: SixPartAnalysis;
  std_code?: string;
  is_verified?: boolean;
}

export interface FriendlyError {
  headline: string;
  detail?: string;
  line_no?: number | null;
  suggestion?: string;
  category?: string;
}

export interface ExampleAttemptSummary {
  id: string;
  language: string;
  code: string;
  verdict: string;
  score: number;
  max_score: number;
  friendly_error?: FriendlyError | null;
  ai_error_hint?: string | null;
  created_at: string;
}

export type DrillTier = 'imitation' | 'core' | 'variation' | 'challenge';

export interface ExamValueMeta {
  label?: string;
  representative_exam?: string;
  points?: number;
  frequency?: string;
  tags?: string[];
  exams?: string[];
}

export interface StageBenchmark {
  phase: number;
  label: string;
  summary?: string;
  target_exam?: string;
  expected_min?: number;
  expected_max?: number;
}

export interface LessonExampleProblem {
  id: string;
  pid: string;
  slug?: string;
  title: string;
  difficulty_rating?: number;
  cognitive_level?: CognitiveLevel;
  source_series?: string;
  quality_tier?: QualityTier;
  drill_tier?: DrillTier | string | null;
  drill_tier_label?: string | null;
  sort_order?: number;
  content_md: string;
  samples?: Array<{ input: string; output: string }>;
  time_limit_ms?: number | null;
  memory_limit_mb?: number | null;
  starter_code?: Record<string, string>;
  attempts_count?: number;
  passed?: boolean;
  solution_unlocked?: boolean;
  latest_attempt?: ExampleAttemptSummary | null;
  solutions: ProblemSolutionItem[];
}

export interface LessonQuickCheckItem {
  shuffle_choices?: boolean;
  id: string;
  type: 'select' | 'multiselect' | 'input' | 'single_choice' | 'code_bug_hunt' | 'fill_blank' | string;
  prompt?: string;
  prompt_md?: string;
  choices?: string[];
  code_snippet?: string;
}

export interface LessonQuickCheckGradedItem {
  feedback?: string;
  needs_review?: boolean;
  id: string;
  type?: string;
  correct: boolean;
  user_answer?: string | number | string[] | null;
  expected_answer: string;
  bug_line?: number | null;
  accepted_answers?: string[];
  explanation?: string;
}

export interface LessonQuickCheckResponse {
  needs_review?: boolean;
  passed: boolean;
  score: number;
  max_score: number;
  correct_count?: number;
  total_count?: number;
  items: LessonQuickCheckGradedItem[];
  unlocked_practice: boolean;
  mastery_score: number;
  quick_check_pass_required?: number;
  quick_check_total?: number;
}

export interface LessonDetail {
  walkthrough?: {
    title: string; task: string; predict: string; walkthrough: string[];
    input: string; output: string; code: string; change: string;
  } | null;
  id: string;
  node_id: string;
  node_title: string;
  node_code?: string;
  phase?: number;
  track_code: string;
  competition: CompetitionType;
  title: string;
  content_md: string;
  story_md?: string;
  knowledge_md?: string;
  slides_md?: string;
  slides_json?: V5SlideLesson | null;
  vibe_script_json?: VibeLessonVideo | null;
  vibe_audio_url?: string | null;
  vibe_duration_ms?: number;
  exam_value_meta?: ExamValueMeta | null;
  has_vibe_video?: boolean;
  has_rich_slides?: boolean;
  has_pptx?: boolean;
  pptx_download_url?: string | null;
  quick_checks?: LessonQuickCheckItem[];
  quick_check_passed?: boolean;
  quick_check_pass_required?: number;
  quick_check_total?: number;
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

export interface NodeProgressSummary {
  node_id: string;
  node_title: string;
  mastery_score: number;
  unlock_threshold: number;
  is_mastered: boolean;
  remaining_ac_to_green: number | null;
  ac_streak: number;
  hint_text: string;
  next_node: {
    id: string;
    code: string;
    title: string;
    lesson_id: string | null;
  } | null;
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
    estimated_pass_prob: number | null;
    is_review: boolean;
    reason: string;
  } | null;
  node_progress?: NodeProgressSummary | null;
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
  exempted_phases?: number[];
  exempted_nodes_count?: number;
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
  is_archived?: boolean;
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
  is_archived?: boolean;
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
  phase?: number;
  solutions?: ProblemSolutionItem[];
  solution_unlocked?: boolean;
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
  exit_code?: number;
  friendly_error?: FriendlyError | null;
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
  learning?: { kind: string; message: string; independent: boolean; review_resolved?: boolean };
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
  friendly_error?: FriendlyError | null;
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
  new_node_mastery?: number;
  node_mastered_now?: boolean;
  ac_streak?: number;
  next_node?: {
    id: string;
    code: string;
    title: string;
    lesson_id: string | null;
  } | null;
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
  level?: 'auto' | 'L1' | 'L2' | 'L3';
  strategy_used?: 'explain' | 'debug' | 'hint' | 'step_by_step' | string;
  strategy_label?: string;
  reply: string;
  refused_full_solution: boolean;
  detected_approach?: string | null;
  model_used: string;
  tokens_used: number;
  tokens_remaining_today: number;
}

export interface AiSessionMessage {
  role: 'user' | 'assistant';
  level?: 'auto' | 'L1' | 'L2' | 'L3';
  strategy_used?: string;
  strategy_label?: string;
  selected_text?: string | null;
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
    node_id?: string | null;
    node_title?: string | null;
    subtasks?: CodeSubtaskResult[];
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
  exam_level?: string | null;
  exam_level_label?: string | null;
  pass_line?: number | null;
  award_line?: number | null;
  evaluation_badge?: string | null;
  evaluation_summary?: string | null;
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

// =========================================================================
// V3 Three-Portal Types (Student / Teacher / Console / Public Parent Report)
// =========================================================================

export interface StudentHomePhaseSummary {
  phase: number;
  title: string;
  subtitle: string;
  total_nodes: number;
  mastered_nodes: number;
  learning_nodes: number;
  avg_mastery: number;
}

export type AgeBand = 'early_primary' | 'upper_primary' | 'junior' | 'senior';
export type EntryBackground = 'zero' | 'scratch_python' | 'cpp_basic' | 'contest';
export type StudyGoalType = 'interest' | 'gesp' | 'csp_j' | 'csp_s' | 'noip' | 'class_sync';

export interface HomeSessionStep {
  step_type: 'warmup' | 'core' | 'verify';
  label: string;
  title: string;
  reason: string;
  est_minutes: number;
  route: string;
  node_id?: string | null;
}

export interface HomeStuckAlert {
  node_id: string;
  node_title: string;
  problem_id?: string;
  problem_title?: string;
  reason: string;
  review_route: string;
  easier_route: string;
}

export interface HomeTeacherUpdate {
  id: string;
  class_name: string;
  topic: string;
  state: 'answered' | 'checking';
  node_id: string | null;
  check_problem_id: string | null;
  reply_preview: string;
  updated_at: string | null;
}

export interface QuickPlacementSnapshot {
  completed_at?: string;
  correct_count: number;
  confident_correct?: number;
  total_questions: number;
  estimated_phase: number;
  recommended_preset: DiagnosticPresetCode;
  recommended_preset_name: string;
  recommended_start_node_code?: string;
  solid_topics?: string[];
  shaky_topics?: string[];
  weak_topics?: string[];
  unlearned_topics?: string[];
  summary: string;
}

export interface StudentHomeResponse {
  study_plan?: (import('@/lib/studyPlan').Plan & {
    reviews: StudentHomeResponse['primary_cta'][];
    alternative?: StudentHomeResponse['primary_cta'];
    session_steps?: HomeSessionStep[];
    coach_opening?: string;
    stuck_alert?: HomeStuckAlert | null;
    fast_track_hint?: { show: boolean; message: string; route: string } | null;
    refresh_node?: { id: string; title: string; route: string } | null;
  }) | null;
  profile?: {
    age_band: AgeBand;
    entry_background: EntryBackground | '';
    study_goal_type: StudyGoalType | '';
    weekly_days: number;
    exam_target_date: string | null;
    days_to_exam: number | null;
    weeks_to_exam: number | null;
    weekly_target_nodes: number | null;
    has_class: boolean;
    class_count: number;
  };
  weekly_activity?: {
    active_days_this_week: number;
    weekly_goal_days: number;
    days_since_last_active: number | null;
  };
  teacher_updates?: HomeTeacherUpdate[];
  keyboard_ready?: {
    completed_count: number;
    total_stages: number;
    all_passed: boolean;
    suggest_warmup: boolean;
  };
  current_phase_nodes?: Array<{
    id: string;
    code: string;
    title: string;
    status: NodeMasteryStatus;
    unlocked: boolean;
    exempt: boolean;
    is_current: boolean;
  }>;
  last_quick_placement?: QuickPlacementSnapshot | null;
  applied_prescription?: {
    session_id: string;
    preset_name: string;
    applied_at: string;
    focus_node_ids: string[];
    steps: DiagnosticPrescriptionStep[];
  } | null;
  student: {
    id: string;
    username: string;
    display_name: string;
    oi_rating: number;
    stage_label: string;
    assigned_track_code: string;
    enabled_competitions: CompetitionType[];
    campus_name?: string | null;
    expires_at?: string | null;
    days_until_expiry?: number | null;
  };
  current_stage: {
    phase: number;
    code: string;
    title: string;
    target_exam: string;
    oi_rating: number;
    rating_target: number;
    core_green_rate: number;
    core_green_count: number;
    core_total_count: number;
    next_stage_title: string;
    dual_condition_met: boolean;
  };
  radar_5dim: RadarPoint[];
  today_progress: {
    solved_today: number;
    target_daily: number;
    open_mistakes: number;
    due_reviews: number;
    mastered_nodes: number;
    total_nodes: number;
  };
  primary_cta: {
    course_phase?: number;
    node_code?: string;
    step: string;
    title: string;
    subtitle: string;
    route: string;
    node_id?: string | null;
    lesson_id?: string | null;
    problem_id?: string | null;
    exam_id?: string | null;
  };
  phase_summary: StudentHomePhaseSummary[];
  needs_onboarding?: boolean;
  first_node?: {
    id: string;
    code: string;
    title: string;
    lesson_id?: string | null;
  } | null;
  active_bootcamp: {
    id: string;
    name: string;
    target_award_name: string;
    current_day: number;
    total_days: number;
    tier: BootcampTier | null;
    feasibility: BootcampFeasibility | null;
    sub_goal: string;
    award_readiness: number;
    placement_completed: boolean;
    upsolve_count: number;
    today_plan: BootcampDayPlan | null;
  } | null;
}

export interface Curriculum68Node {
  independent?: boolean;
  review_due?: boolean;
  exempt?: boolean;
  missing_prereqs?: string[];
  id: string;
  code: string;
  title: string;
  category: string;
  phase: number;
  gesp_level: number | null;
  difficulty: number;
  estimated_hours: number;
  summary: string;
  mastery_score: number;
  status: NodeMasteryStatus;
  unlocked: boolean;
  auto_skipped?: boolean;
  needs_refresh?: boolean;
  lesson_id: string | null;
  lesson_title?: string | null;
  lesson_completed?: boolean;
  quick_check_passed?: boolean;
  slides_count: number;
  has_pptx: boolean;
  has_vibe_video?: boolean;
  has_rich_slides?: boolean;
  exam_value_meta?: ExamValueMeta | null;
  pptx_prebuilt?: boolean;
  example_count: number;
  practice_count: number;
  // Teacher enriched fields
  knowledge_len?: number;
  s_count?: number;
  pptx_download_url?: string | null;
  updated_at?: string | null;
}

export interface Curriculum68Phase {
  phase: number;
  title: string;
  subtitle: string;
  stage_benchmark?: StageBenchmark | null;
  total_nodes: number;
  mastered_nodes: number;
  nodes: Curriculum68Node[];
}

export interface Curriculum68Response {
  total_nodes: number;
  mastered_count: number;
  learning_count: number;
  current_node_id: string | null;
  phases: Curriculum68Phase[];
}

// --- V3/V8 Real Mixed Objective + C++ Coding Diagnostic ---
export type DiagnosticPresetCode =
  | 'sprout_25'
  | 'beginner_45'
  | 'csp_j_90'
  | 'csp_s_120'
  | 'noip_150'
  | 'provincial_180'
  | 'unit_30'
  | 'weakness_15';

export interface DiagnosticPresetItem {
  code: DiagnosticPresetCode;
  name: string;
  duration_minutes: number;
  objective_count: number;
  coding_count: number;
  objective_max_score: number;
  coding_max_score: number;
  target_phases: number[];
  audience: string;
  description: string;
}

export interface DiagnosticSessionSummary {
  id: string;
  preset: string;
  preset_name: string;
  duration_minutes: number;
  status: 'in_progress' | 'submitted' | string;
  started_at: string;
  ends_at: string;
  submitted_at?: string | null;
  objective_score: number;
  objective_max_score: number;
  coding_score: number;
  coding_max_score: number;
  total_score: number;
  max_score: number;
}

export interface DiagnosticPresetsResponse {
  recommended_preset: DiagnosticPresetCode;
  recommended_light_preset?: DiagnosticPresetCode;
  age_band?: AgeBand;
  entry_background?: EntryBackground | '';
  last_quick_placement?: QuickPlacementSnapshot | null;
  weakness_count?: number;
  recent_nodes?: Array<{ id: string; code: string; title: string; phase: number }>;
  topic_options?: Array<{
    phase: number;
    title: string;
    subtitle: string;
    unlocked_count: number;
    mastered_count: number;
    total_nodes: number;
    nodes: Array<{ id: string; title: string; status: string }>;
  }>;
  presets: DiagnosticPresetItem[];
  checkup_presets?: DiagnosticPresetItem[];
  zero_basis_entry?: {
    node_id: string;
    node_code: string;
    node_title: string;
    lesson_id: string | null;
    route: string;
  } | null;
  active_session: DiagnosticSessionSummary | null;
  recent_sessions: Array<DiagnosticSessionSummary & { accuracy?: number }>;
}

export interface DiagnosticObjectiveItem {
  item_id: string;
  problem_id: string;
  question_id: string;
  node_id: string;
  node_title: string;
  title: string;
  prompt_md: string;
  type: 'single' | 'multi' | 'select' | 'multiselect' | 'input' | 'blank';
  options?: Array<{ key: string; text: string }>;
  choices?: string[];
  points: number;
}

export interface DiagnosticCodingProblem {
  id: string;
  pid: string;
  slug: string;
  title: string;
  node_id: string;
  node_title: string;
  difficulty_rating?: number;
  source_series?: string;
  content_md: string;
  samples: Array<{ input: string; output: string }>;
  time_limit_ms: number;
  memory_limit_mb: number;
  languages: string[];
  starter_code: Record<string, string>;
  session_points: number;
  best_verdict: string | null;
  best_raw_score: number;
  best_scaled_score: number;
  last_submission_id: string | null;
}

export interface DiagnosticDiagnosisNode {
  node_id: string;
  node_title: string;
  reason: string;
  problem_id?: string | null;
  item_id?: string | null;
}

export interface DiagnosticPrescriptionStep {
  step_type: 'fix' | 'consolidate' | 'next';
  title: string;
  reason: string;
  node_id: string;
  problem_id?: string | null;
  route: string;
}

export interface DiagnosticFinishReport {
  placement_ready?: boolean;
  placement_note?: string;
  summary_text?: string;
  session_id: string;
  preset: string;
  preset_name: string;
  status: string;
  objective_score: number;
  objective_max_score: number;
  coding_score: number;
  coding_max_score: number;
  total_score: number;
  max_score: number;
  accuracy: number;
  oi_rating: number;
  stage_label: string;
  radar_5dim: RadarPoint[];
  objective_results: Array<{
    item_id: string;
    problem_id?: string;
    node_id: string;
    node_title: string;
    prompt_md?: string;
    correct: boolean;
    skipped?: boolean;
    uncertain?: boolean;
    user_answer: string | string[];
    correct_answer: string | string[];
    points: number;
    earned: number;
    explanation?: string;
  }>;
  coding_results: Array<{
    problem_id: string;
    pid: string;
    title: string;
    node_id: string;
    node_title: string;
    verdict: string;
    raw_score: number;
    scaled_score: number;
    session_points: number;
    submission_id: string | null;
  }>;
  updated_nodes: Array<{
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
  exempted_phases?: number[];
  exempted_nodes_count?: number;
  diagnosis?: {
    solid: DiagnosticDiagnosisNode[];
    shaky: DiagnosticDiagnosisNode[];
    weak: DiagnosticDiagnosisNode[];
    unlearned: DiagnosticDiagnosisNode[];
  };
  prescription?: DiagnosticPrescriptionStep[];
}

export interface DiagnosticSessionDetail {
  practice_only?: boolean;
  id: string;
  preset: string;
  preset_name: string;
  duration_minutes: number;
  status: 'in_progress' | 'submitted' | string;
  started_at: string;
  ends_at: string;
  objective_max_score: number;
  coding_max_score: number;
  max_score: number;
  objective_score: number;
  coding_score: number;
  total_score: number;
  objective_items: DiagnosticObjectiveItem[];
  coding_problems: DiagnosticCodingProblem[];
  saved_objective_answers: Record<string, string | string[]>;
  report: DiagnosticFinishReport | null;
}

export interface DiagnosticSubmitCodeResponse {
  submission: {
    id: string;
    problem_id: string;
    verdict: string;
    score: number;
    max_score: number;
    time_ms: number;
    memory_kb: number;
    compile_output: string;
    friendly_error?: FriendlyError | null;
    details: {
      cases?: CodeTestcaseResult[];
      summary?: string;
    };
  };
  session_problem_status: {
    problem_id: string;
    best_verdict: string;
    best_raw_score: number;
    best_scaled_score: number;
    session_points: number;
    last_submission_id: string;
  };
  coding_score: number;
  coding_max_score: number;
}

// --- V3 Teacher Portal Types ---
export interface StudentPoolItem {
  id: string;
  username: string;
  display_name: string;
  campus_id: string | null;
  campus_name: string | null;
  oi_rating: number;
  stage_label: string;
  assigned_track_code: string | null;
  enabled_competitions: CompetitionType[];
  expires_at: string | null;
  days_until_expiry: number | null;
  class_ids: string[];
  class_names: string[];
}

export interface StudentPoolResponse {
  items: StudentPoolItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface TeacherLessonSaveResponse {
  ok: boolean;
  id: string;
  node_id: string;
  title: string;
  slides_count: number;
  has_pptx: boolean;
  pptx_download_url: string | null;
}

export interface TeacherAiGeneratePptResponse {
  ok: boolean;
  lesson_id: string;
  title: string;
  slides_count: number;
  slides_md: string;
  knowledge_md: string;
  pptx_download_url: string | null;
  provider_used: string;
}

export interface BatchBuildPptxResponse {
  ok: boolean;
  built_count: number;
  skipped_count: number;
  total_lessons: number;
  results: Array<{
    lesson_id: string;
    node_code: string;
    slide_count: number;
    file_size_bytes: number;
  }>;
}

export interface ParentReportLinkItem {
  id: string;
  student_id: string;
  token: string;
  share_path: string;
  expires_at: string;
  revoked: boolean;
  created_at: string;
}

export interface PublicParentReport {
  student: {
    display_name: string;
    stage_label: string;
    oi_rating: number;
    campus_name?: string | null;
    assigned_track_code?: string | null;
  };
  radar_5dim: RadarPoint[];
  curriculum_progress: {
    mastered_nodes: number;
    learning_nodes: number;
    total_nodes: number;
    overall_pct: number;
    phases: StudentHomePhaseSummary[];
  };
  recent_exams: Array<{
    exam_title?: string;
    title?: string;
    score: number;
    max_score: number;
    accuracy?: number;
    date?: string;
    submitted_at?: string;
    type?: string;
  }>;
  pitfall_checklist: Array<{
    tag: string;
    label: string;
    count: number;
    advice: string;
  }>;
  bootcamp_readiness: {
    bootcamp_name?: string;
    name?: string;
    tier?: string | null;
    feasibility?: string | null;
    sub_goal?: string;
    award_readiness: number;
  } | null;
  exam_readiness?: ExamReadinessResponse | null;
  generated_at: string;
  expires_at: string;
}

// --- V3 Super Admin Console Types ---
export interface ConsoleUserItem {
  id: string;
  username: string;
  display_name: string;
  email: string | null;
  role: UserRole;
  is_active: boolean;
  campus_id: string | null;
  campus_name: string | null;
  enabled_competitions: CompetitionType[];
  assigned_track_code: string | null;
  learning_pace?: LearningPace;
  oi_rating: number;
  stage_label?: string;
  expires_at: string | null;
  days_until_expiry: number | null;
  is_expired?: boolean;
  class_names?: string[];
  created_at?: string;
}

export interface ConsoleAuditLogItem {
  id: string;
  actor_id: string | null;
  actor_username: string;
  action: string;
  target_type: string;
  target_id: string | null;
  detail: Record<string, unknown> | string;
  created_at: string;
}

export interface ConsoleOverviewResponse {
  counts: {
    campuses: number;
    teachers: number;
    students: number;
    active_students: number;
    expiring_30d: number;
    expired_students: number;
    classes: number;
    active_bootcamps: number;
    total_problems: number;
    active_clean_problems: number;
    quarantined_problems: number;
    archived_problems: number;
    exam_reserved_problems: number;
    total_submissions: number;
    submissions_24h: number;
  };
  expiring_students: ConsoleUserItem[];
  ai_usage: {
    total_tokens_7d: number;
    total_tokens_24h: number;
    calls_24h: number;
    by_purpose: Array<{ purpose: string; tokens: number; calls: number }>;
  };
  system_health: {
    db: string;
    redis: string;
    judge: string;
    disk_free_gb: number;
    disk_total_gb: number;
    disk_used_pct: number;
  };
  recent_audit_logs: ConsoleAuditLogItem[];
}

export interface ConsoleUsersResponse {
  items: ConsoleUserItem[];
  total: number;
  page: number;
  page_size: number;
  summary: {
    total_users: number;
    active_students: number;
    teachers: number;
    expiring_30d: number;
    expired_count: number;
  };
}

export interface ConsoleBatchImportResponse {
  created_count: number;
  skipped_count: number;
  created: Array<{
    id: string;
    username: string;
    display_name: string;
    initial_password: string;
    expires_at: string | null;
    assigned_track_code: string | null;
  }>;
  skipped: Array<{
    line: number;
    username: string;
    reason: string;
  }>;
}

export interface CampusItem {
  id: string;
  name: string;
  code: string;
  address: string | null;
  is_active: boolean;
  teacher_count: number;
  student_count: number;
  class_count: number;
  created_at?: string;
}

export interface CopyrightQueueItem {
  id: string;
  pid: string;
  slug: string;
  title: string;
  source_series: string;
  quality_tier: string;
  copyright_status: string;
  is_archived: boolean;
  usage_pools?: string[];
  difficulty_rating?: number;
  node_title?: string;
}

export interface CopyrightQueueResponse {
  items: CopyrightQueueItem[];
  total: number;
  page: number;
  page_size: number;
  summary: {
    review_required_count: number;
    archived_count: number;
    exam_reserved_count: number;
    clean_active_count: number;
  };
}

// =========================================================================
// V4 Keyboard Dojo, Interactive Examples & 13-Tier Official Smart Exams
// =========================================================================

export interface KeyboardStageItem {
  stage_code: string;
  best_wpm: number;
  best_accuracy: number;
  passed: boolean;
  updated_at?: string | null;
}

export interface KeyboardProgressResponse {
  stages: KeyboardStageItem[];
  completed_count: number;
  total_stages: number;
  all_passed: boolean;
}

export interface KeyboardSaveResponse extends KeyboardStageItem {
  completed_count?: number;
  total_stages?: number;
  all_passed?: boolean;
}

export interface ExampleSubmitResponse {
  attempt_id: string;
  lesson_id: string;
  problem_id: string;
  verdict: string;
  score: number;
  max_score: number;
  time_ms: number;
  memory_kb: number;
  compile_output: string;
  details: {
    cases?: CodeTestcaseResult[];
    subtasks?: CodeSubtaskResult[];
    summary?: string;
  };
  friendly_error?: FriendlyError | null;
  ai_error_hint?: string | null;
  attempts_count: number;
  passed: boolean;
  solution_unlocked: boolean;
  solutions: ProblemSolutionItem[];
  mastery_score?: number;
  mastery_delta?: number;
}

export interface SmartExamPreset {
  exam_level: string;
  name: string;
  category: string;
  duration_minutes: number;
  total_score: number;
  pass_line: number;
  award_line: number;
  structure_summary: string;
  slot_count: number;
}

export interface SmartExamCardItem {
  id: string;
  title: string;
  source_type: 'teacher_assigned' | 'smart_personal' | 'template' | string;
  exam_level: string | null;
  exam_level_label: string | null;
  duration_minutes: number;
  total_score: number;
  pass_line: number | null;
  award_line: number | null;
  problem_count: number;
  strict_fullscreen: boolean;
  created_at?: string;
  latest_attempt: {
    id: string;
    score: number;
    max_score: number;
    status: string;
    submitted_at: string | null;
  } | null;
}

export interface StudentExamCenterResponse {
  recommended_level: string;
  recommended_level_label: string;
  presets: SmartExamPreset[];
  teacher_assigned: SmartExamCardItem[];
  my_smart_exams: SmartExamCardItem[];
}

export interface SmartExamGenerateResponse {
  id: string;
  title: string;
  source_type: string;
  exam_level: string;
  exam_level_label: string;
  duration_minutes: number;
  total_score: number;
  pass_line: number;
  award_line: number;
  problem_count: number;
  paper_blueprint?: unknown[];
  created_at?: string;
}

export interface TeacherExamSlot {
  slot_index: number;
  slot_label: string;
  problem_id: string;
  pid: string;
  title: string;
  kind: ProblemKind;
  score: number;
  difficulty_rating?: number;
  source_series?: string;
  quality_tier?: string;
  node_id?: string;
  node_title?: string;
  target_rating_min?: number | null;
  target_rating_max?: number | null;
  content_md?: string;
  samples?: Array<{ input: string; output: string }>;
  std_code?: string | null;
}

export interface TeacherExamSummary {
  id: string;
  title: string;
  source_type: string;
  status: 'draft' | 'published' | string;
  exam_level: string | null;
  exam_level_label: string | null;
  duration_minutes: number;
  total_score: number;
  pass_line?: number | null;
  award_line?: number | null;
  problem_count: number;
  strict_fullscreen?: boolean;
  target_class_id?: string | null;
  target_class_name?: string | null;
  target_bootcamp_id?: string | null;
  target_student_ids?: string[];
  attempt_count: number;
  avg_score: number | null;
  created_at: string;
}

export interface TeacherExamDetail extends TeacherExamSummary {
  slots: TeacherExamSlot[];
  paper_blueprint?: unknown[];
  replaced_slot?: TeacherExamSlot | null;
}

// =========================================================================
// V5.2 Real-Time Exam Readiness Estimator & Teacher Async 1080p MP4 Export
// =========================================================================

export interface ExamReadinessItem {
  estimate_ready?: boolean;
  exam_code: string;
  exam_name: string;
  category: string;
  full_score: number;
  estimated_score: number;
  score_low: number;
  score_high: number;
  pass_line: number | null;
  skip_line: number | null;
  first_prize_line: number | null;
  strong_province_line: number | null;
  status_label: string;
  status_level: 'strong' | 'first_prize' | 'skip' | 'pass' | 'building' | string;
  calibrated_by_mock: boolean;
  mock_score: number | null;
  calibration_hint?: string | null;
  coverage_pct: number;
  mastered_nodes: number;
  total_nodes: number;
}

export interface ExamReadinessBoostNode {
  node_id: string;
  node_code: string;
  node_title: string;
  lesson_id?: string | null;
  phase: number;
  current_mastery: number;
  estimated_gain: number;
  target_exam_code: string;
  target_exam_name: string;
  exam_value_tag?: string | null;
}

export interface ExamReadinessResponse {
  current_phase: number;
  current_phase_title: string;
  current_phase_benchmark: StageBenchmark | null;
  primary_targets: ExamReadinessItem[];
  exams: ExamReadinessItem[];
  top_boost_nodes: ExamReadinessBoostNode[];
  computed_at?: string;
}

export interface TeacherExportMp4Job {
  job_id: string;
  node_id: string;
  node_code: string;
  status: 'queued' | 'rendering' | 'completed' | 'failed' | string;
  progress: number;
  cached: boolean;
  download_url?: string | null;
  api_download_url?: string | null;
  file_size_bytes?: number;
  duration_ms?: number;
  error?: string | null;
}

// =========================================================================
// V5.3 Chapter Summaries (Phase 0-5) & 68-Template C++17 Cheatsheet
// =========================================================================

export interface ChapterDecisionRow {
  signal: string;
  tool: string;
  node_code?: string;
  complexity?: string;
}

export interface ChapterPitfallItem {
  title: string;
  mistake: string;
  fix: string;
}

export interface ChapterSummaryItem {
  phase: number;
  title: string;
  subtitle?: string;
  node_count?: number;
  exam_anchor?: string | { label?: string; summary?: string } | null;
  core_takeaway: string;
  decision_table: ChapterDecisionRow[];
  top_pitfalls: ChapterPitfallItem[];
  study_playbook: string[];
}

export interface ChapterSummariesResponse {
  version?: string;
  chapters?: ChapterSummaryItem[];
  summaries?: ChapterSummaryItem[];
  items?: ChapterSummaryItem[];
}

export interface TemplateCheatsheetItem {
  node_code: string;
  title: string;
  phase: number;
  category: string;
  keywords: string[];
  when_to_use: string;
  time_complexity: string;
  space_complexity: string;
  pitfall_one_liner: string;
  code: string;
}

export interface TemplateCheatsheetResponse {
  version?: string;
  total?: number;
  categories?: string[];
  templates?: TemplateCheatsheetItem[];
  items?: TemplateCheatsheetItem[];
}

// =========================================================================
// V6 Student Onboarding & Practice Topic Picker
// =========================================================================

export interface StudentOnboardingResponse {
  ok: boolean;
  mode: 'zero_basis' | 'experienced';
  assigned_track_code: string;
  oi_rating: number;
  recommended_route: string;
  first_node?: {
    id: string;
    code: string;
    title: string;
    lesson_id?: string | null;
  } | null;
}

export interface PracticeTopicItem {
  id: string;
  slug: string;
  pid: string;
  title: string;
  kind: ProblemKind;
  difficulty: number;
  difficulty_rating?: number;
  cognitive_level?: CognitiveLevel;
  quality_tier?: QualityTier;
  source_series?: string;
  phase?: number | null;
  node_id: string | null;
  node_code?: string | null;
  node_title?: string | null;
  tags: string[];
  solved: boolean;
  best_score: number;
  attempts?: number;
  solution_count?: number;
  audit_status?: ProblemAuditStatus;
}

export interface PracticeTopicsResponse {
  items: PracticeTopicItem[];
  total: number;
  limit: number;
  offset: number;
}

// =========================================================================
// V7 Quick Placement, Stress Test & Teacher Audit/Multi-Solution Types
// =========================================================================

export interface QuickPlacementQuestion {
  id: string;
  question_id?: string;
  difficulty_tier: number;
  tier?: number;
  phase: number;
  phase_hint?: number | string;
  topic_label?: string;
  prompt_md: string;
  code_snippet?: string | null;
  options: Array<{ key: string; text: string }>;
}

export interface QuickPlacementHistoryItem {
  question_id: string;
  answer: string;
  uncertain?: boolean;
}

export interface QuickPlacementResponse {
  status?: 'in_progress' | 'completed';
  completed?: boolean;
  mode?: 'quick_5' | 'adaptive_8';
  question_index?: number;
  step?: number;
  total_questions?: number;
  total_steps?: number;
  current_question?: QuickPlacementQuestion | null;
  question?: QuickPlacementQuestion | null;
  history?: QuickPlacementHistoryItem[];
  correct_count?: number;
  confident_correct?: number;
  estimated_phase?: number;
  recommended_phase?: number;
  estimated_rating?: number;
  recommended_preset?: DiagnosticPresetCode;
  recommended_preset_name?: string;
  recommended_route?: string;
  recommended_start_node_code?: string;
  summary?: string;
  solid_topics?: string[];
  shaky_topics?: string[];
  weak_topics?: string[];
  unlearned_topics?: string[];
  items?: Array<{
    question_id: string;
    topic_label?: string;
    correct: boolean;
    skipped?: boolean;
    uncertain?: boolean;
    expected: string;
    prompt_md?: string;
    explanation?: string;
  }>;
}

export interface StressTestRequest {
  brute_code: string;
  sol_code: string;
  gen_code: string;
  gen_lang: 'python3' | 'cpp17';
  rounds?: number;
  language?: 'cpp17' | 'cpp20' | 'cpp14' | 'python3';
}

export interface StressTestResponse {
  matched?: boolean;
  status:
    | 'MATCHED'
    | 'MISMATCH'
    | 'CE'
    | 'GEN_ERROR'
    | 'BRUTE_ERROR'
    | 'SOL_ERROR'
    | 'TIMEOUT'
    | string;
  rounds_run: number;
  total_rounds?: number;
  round?: number | null;
  failed_round?: number | null;
  input?: string;
  failing_input?: string;
  brute_output?: string;
  sol_output?: string;
  message?: string;
  compile_output?: string;
  elapsed_ms?: number;
}

export interface ProblemSourceBreakdownItem {
  key: string;
  label: string;
  count: number;
}

export interface TeacherProblemListItem extends ProblemListItem {
  audit_status?: ProblemAuditStatus;
  audit_notes?: string | null;
  audited_at?: string | null;
  audited_by?: string | null;
  solution_count?: number;
  verified_solution_count?: number;
  is_exam_reserved?: boolean;
  source_key?: string;
  source_label?: string;
  source_uid?: string | null;
  source_url?: string | null;
  solutions_summary?: Array<{
    id?: string;
    approach_name: string;
    time_complexity?: string;
    is_verified?: boolean;
  }>;
}

export interface TeacherProblemsResponse {
  items: TeacherProblemListItem[];
  total: number;
  page: number;
  page_size: number;
  summary?: {
    total: number;
    verified: number;
    unreviewed: number;
    needs_fix: number;
    exam_reserved: number;
    multi_solution: number;
    source_breakdown?: ProblemSourceBreakdownItem[];
  };
}

export interface TeacherProblemDetail extends ProblemDetail {
  audit_status?: ProblemAuditStatus;
  audit_notes?: string | null;
  audited_at?: string | null;
  audited_by?: string | null;
  is_exam_reserved?: boolean;
  solution_count?: number;
  verified_solution_count?: number;
  source_key?: string;
  source_label?: string;
  source_uid?: string | null;
  source_url?: string | null;
}
