// V5.1 Minimalist Rich Slide Deck & 0ms Beat-Synced Micro-Lesson Video Schema
// Aligned with #201 contract & backward-compatible with V5.0 fields.

export type V5SlideTheme = 'clean_light' | 'clean_dark' | 'bright_blocks' | 'dark_geek';

export type V5SlideLayout =
  | 'cover'
  | 'template_problem'
  | 'concept_focus'
  | 'code_focus'
  | 'step_dryrun'
  | 'pitfall_single'
  | 'summary_takeaway'
  // Legacy V5.0 fallbacks
  | 'story_card'
  | 'diagram'
  | 'bento_grid'
  | 'code_spotlight'
  | 'pitfall_vs'
  | 'quiz_card';

export interface V5ProblemCard {
  title?: string;
  statement: string;
  constraints?: string[];
  sample_in?: string;
  sample_out?: string;
  brute_force?: string;
  target_complexity?: string;
}

export interface V5SlideCard {
  title: string;
  body: string;
  accent?: string;
  tag?: string;
}

export interface V5SlideComparison {
  left_title: string;
  left_value: string;
  left_desc: string;
  right_title: string;
  right_value: string;
  right_desc: string;
}

export interface V5SlideDiagram {
  kind: string;
  caption?: string;
  svg?: string;
  data?: Record<string, unknown>;
}

export interface V5CodeAnnotation {
  line: number;
  text: string;
}

export interface V5SlideCode {
  lang: 'cpp' | 'python' | string;
  lines: string[];
  highlight_lines?: number[];
  annotations?: V5CodeAnnotation[];
  stdin?: string;
  stdout?: string;
}

export interface V5DryRunStep {
  step: number;
  label: string;
  array?: Array<number | string>;
  l?: number;
  r?: number;
  mid?: number | null;
  target?: number | string;
  eliminated?: number[];
  highlight_idx?: number[];
  vars?: Record<string, string | number>;
  note: string;
}

export interface V5SlidePitfall {
  bad_title: string;
  bad_code: string;
  bad_why: string;
  good_title: string;
  good_code: string;
  good_tip: string;
}

export interface V5SlideQuiz {
  question: string;
  code?: string;
  options: string[];
  answer: string;
  explanation: string;
}

export interface V5SlideSummary {
  points: string[];
  think_question?: V5SlideQuiz;
}

export interface V5Slide {
  id: string;
  layout: V5SlideLayout;
  step_index?: number;
  chapter?: string;
  eyebrow?: string;
  title: string;
  subtitle?: string;
  focus_point?: string;
  bullets?: string[];
  cards?: V5SlideCard[];
  comparison?: V5SlideComparison;
  problem_card?: V5ProblemCard;
  diagram?: V5SlideDiagram;
  code?: V5SlideCode;
  dryrun_steps?: V5DryRunStep[];
  pitfall?: V5SlidePitfall;
  quiz?: V5SlideQuiz;
  summary?: V5SlideSummary;
}

export interface V5SlideLesson {
  node_code: string;
  title: string;
  phase: number;
  track?: 'grammar' | 'algorithm' | string;
  theme: V5SlideTheme;
  stage_label?: string;
  exam_badge?: string;
  steps?: string[];
  slides: V5Slide[];
}

export interface V5SlidesDataset {
  version: string;
  lessons: Record<string, V5SlideLesson>;
}

// =========================================================================
// V5.1 0ms Atomic Beat-Synced Video Schema
// =========================================================================

export type VibeVideoStyle = 'clean_dark' | 'clean_light' | 'vibe_warm_dark' | 'vibe_cyber_dark';

export type VibeSceneType =
  | 'title_intro'
  | 'problem_brief'
  | 'concept_visual'
  | 'code_walkthrough'
  | 'array_dryrun'
  | 'dp_dryrun'
  | 'graph_dryrun'
  | 'pitfall_fix'
  | 'summary_close'
  // Legacy V5.0 fallbacks
  | 'title_burst'
  | 'pain_point_split'
  | 'memory_machine'
  | 'flow_branch_loop'
  | 'code_typewriter'
  | 'algo_visualizer'
  | 'pitfall_alert'
  | 'takeaway_cards';

export type VibeBeatSfx = 'soft_whoosh' | 'soft_tap' | 'soft_ding' | 'soft_alert' | string | null;

export interface VibeGraphNode {
  id: number | string;
  label?: string;
  x: number;
  y: number;
}

export interface VibeGraphEdge {
  u: number | string;
  v: number | string;
  w: number | string;
}

export interface VibeBeatFocus {
  // title_intro
  reveal?: 'badge' | 'headline' | 'all';
  // concept_visual
  highlight_side?: 'left' | 'right' | 'both';
  active_node_id?: string;
  // code_walkthrough
  reveal_lines?: number;
  highlight_lines?: number[];
  callout?: string;
  show_stdout_count?: number;
  // array_dryrun
  l?: number;
  r?: number;
  mid?: number | null;
  eliminated?: number[];
  status?: 'init' | 'check_mid' | 'narrow_right' | 'narrow_left' | 'found' | 'step' | 'pop' | 'relax' | 'done' | string;
  // dp_dryrun (V5.3)
  active_idx?: number | null;
  dp?: Array<number | string | null>;
  dp_values?: Array<number | string | null>;
  predecessors?: number[];
  best_prev?: number | null;
  formula?: string;
  ans?: number | string | null;
  done?: boolean;
  // graph_dryrun (V5.3)
  settled_nodes?: Array<number | string>;
  active_node?: number | string | null;
  active_edge?: [number | string, number | string] | { u: number | string; v: number | string } | null;
  dist?: Record<string, number | string | null>;
  prev_dist?: Record<string, number | string | null>;
  updated_nodes?: Array<number | string> | Record<string, string>;
  heap?: Array<
    | string
    | [number | string, number | string]
    | { dist: number | string; node: number | string }
  >;
  // pitfall_fix & problem_brief (V5.3)
  stage?: 'bad' | 'why' | 'fix' | 'statement' | 'sample' | 'constraints' | 'all' | string;
  // summary_close
  visible_count?: number;
  show_closing?: boolean;
  // shared caption
  caption?: string;
}

export interface VibeBeat {
  id: string;
  subtitle: string;
  tts_text?: string;
  sfx?: VibeBeatSfx;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  speech_end_ms?: number;
  think_prompt?: string | null;
  think_pause_ms?: number;
  focus?: VibeBeatFocus;
}

export interface VibeScene {
  id: string;
  type: VibeSceneType;
  step_index?: number;
  chapter_title?: string;
  title?: string;
  subtitle?: string;
  narration?: string;
  sfx?: string[];
  start_ms: number;
  duration_ms: number;
  visual?: Record<string, unknown>;
  beats?: VibeBeat[];
}

export interface VibeLessonVideo {
  node_code: string;
  title: string;
  phase: number;
  track?: 'grammar' | 'algorithm' | string;
  theme?: VibeVideoStyle;
  style?: VibeVideoStyle;
  stage_label?: string;
  exam_badge?: string;
  steps?: string[];
  voice?: string;
  voice_rate?: string;
  voice_pitch?: string;
  audio_url: string;
  total_duration_ms: number;
  scenes: VibeScene[];
}

export interface VibeVideoDataset {
  version: string;
  lessons: Record<string, VibeLessonVideo>;
}
