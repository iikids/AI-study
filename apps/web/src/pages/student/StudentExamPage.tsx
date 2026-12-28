import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Award,
  Clock,
  FileText,
  Lock,
  Play,
  Sparkles,
  UserCheck,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  ExamListItem,
  SmartExamCardItem,
  SmartExamPreset,
  StudentExamCenterResponse,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';

const ExamCard: React.FC<{
  exam: SmartExamCardItem;
  pinned?: boolean;
  onStart: (id: string) => void;
}> = ({ exam, pinned = false, onStart }) => {
  const latest = exam.latest_attempt;
  const passed =
    latest && exam.pass_line != null ? latest.score >= exam.pass_line : false;
  const awarded =
    latest && exam.award_line != null ? latest.score >= exam.award_line : false;

  return (
    <div
      className={`rounded-2xl bg-white dark:bg-slate-900 border p-5 shadow-card flex flex-col justify-between gap-4 transition-all ${
        pinned
          ? 'border-blue-300/90 dark:border-blue-800/80 ring-1 ring-blue-500/10'
          : 'border-slate-200/80 dark:border-slate-800'
      }`}
    >
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 flex-wrap">
            {pinned && (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-semibold">
                <UserCheck className="w-3 h-3" />
                老师派发
              </span>
            )}
            {exam.exam_level_label && (
              <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 text-[11px] font-semibold">
                {exam.exam_level_label}
              </span>
            )}
          </div>
          {exam.strict_fullscreen && (
            <span className="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400">
              <Lock className="w-3 h-3" />
              防切屏 · 禁用 AI
            </span>
          )}
        </div>

        <h3 className="text-base font-bold text-slate-900 dark:text-white leading-snug">
          {exam.title}
        </h3>

        <div className="flex flex-wrap items-center gap-3.5 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
          <span className="inline-flex items-center gap-1">
            <Clock className="w-3.5 h-3.5" />
            {exam.duration_minutes} 分钟
          </span>
          <span className="inline-flex items-center gap-1">
            <FileText className="w-3.5 h-3.5" />
            {exam.problem_count} 题 · 满分 {exam.total_score}
          </span>
          {exam.pass_line != null && exam.award_line != null && (
            <span className="text-[11px] text-slate-400">
              合格 {exam.pass_line} / 优奖 {exam.award_line}
            </span>
          )}
        </div>
      </div>

      <div className="pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2">
        {latest ? (
          <div className="flex items-center gap-2 text-xs tabular-nums">
            <span className="text-slate-500">
              最近得分{' '}
              <strong className="text-slate-900 dark:text-white">
                {latest.score}/{latest.max_score || exam.total_score}
              </strong>
            </span>
            {awarded ? (
              <span className="px-1.5 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-[11px] font-semibold">
                达优奖线
              </span>
            ) : passed ? (
              <span className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 text-[11px] font-semibold">
                已过线
              </span>
            ) : null}
          </div>
        ) : (
          <span className="text-xs text-slate-400">尚未作答</span>
        )}
        <button
          type="button"
          onClick={() => onStart(exam.id)}
          className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0"
        >
          <Play className="w-3.5 h-3.5" />
          {latest ? '再次作答' : '进入模考'}
        </button>
      </div>
    </div>
  );
};

export const StudentExamPage: React.FC = () => {
  const competition = useWorkspaceStore((s) => s.competition);
  const navigate = useNavigate();

  const [center, setCenter] = useState<StudentExamCenterResponse | null>(null);
  const [llmExams, setLlmExams] = useState<ExamListItem[]>([]);
  const [selectedLevel, setSelectedLevel] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadCenter = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (competition === 'llm') {
        const res = await api.getExams({ competition: 'llm' });
        setLlmExams(res || []);
        setCenter(null);
      } else {
        const res = await api.getStudentExamCenter();
        setCenter(res);
        setSelectedLevel((prev) => prev || res.recommended_level || 'csp_j_final');
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载智能模考中心失败');
    } finally {
      setLoading(false);
    }
  }, [competition]);

  useEffect(() => {
    void loadCenter();
  }, [loadCenter]);

  const activePreset: SmartExamPreset | undefined = useMemo(() => {
    if (!center?.presets) return undefined;
    return (
      center.presets.find((p) => p.exam_level === selectedLevel) ||
      center.presets.find((p) => p.exam_level === center.recommended_level) ||
      center.presets[0]
    );
  }, [center, selectedLevel]);

  const handleSmartGenerate = async () => {
    if (generating) return;
    setGenerating(true);
    setError(null);
    try {
      const created = await api.smartGenerateStudentExam(selectedLevel || null);
      navigate(`/exams/${encodeURIComponent(created.id)}/run`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '生成智能考卷失败');
    } finally {
      setGenerating(false);
    }
  };

  if (loading) return <PageLoader />;

  // LLM Dual-Subject fallback view
  if (competition === 'llm') {
    return (
      <div className="w-full max-w-[1560px] mx-auto px-6 xl:px-8 py-6 space-y-4">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-bold text-slate-900 dark:text-white">LLM 仿真模考</h1>
          <span className="text-xs text-slate-400 tabular-nums">{llmExams.length} 场</span>
        </div>
        {error && (
          <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 rounded-xl">
            {error}
          </div>
        )}
        {llmExams.length === 0 ? (
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 py-16 text-center text-sm text-slate-400">
            暂无 LLM 模考场次
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {llmExams.map((exam) => (
              <div
                key={exam.id}
                className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-5 shadow-card flex flex-col justify-between gap-4"
              >
                <div>
                  <div className="text-xs font-mono text-slate-400">{exam.track_code}</div>
                  <h2 className="mt-1.5 text-base font-bold text-slate-900 dark:text-white">
                    {exam.title}
                  </h2>
                  <div className="mt-2 flex items-center gap-4 text-xs text-slate-500 tabular-nums">
                    <span>{exam.duration_minutes} 分钟</span>
                    <span>{exam.problem_count} 题</span>
                  </div>
                </div>
                <div className="pt-3 border-t border-slate-100 dark:border-slate-800 flex justify-end">
                  <button
                    type="button"
                    onClick={() => navigate(`/exams/${exam.id}/run`)}
                    className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    <Play className="w-3.5 h-3.5" />
                    进入模考
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  const teacherAssigned = center?.teacher_assigned || [];
  const mySmartExams = center?.my_smart_exams || [];

  return (
    <div className="w-full max-w-[1560px] mx-auto px-6 xl:px-8 py-6 space-y-6">
      {error && (
        <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 rounded-xl">
          {error}
        </div>
      )}

      {/* Pinned Section 1: Teacher Assigned Exams */}
      {teacherAssigned.length > 0 && (
        <section data-testid="teacher-assigned-exams" className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <UserCheck className="w-4 h-4 text-blue-600 dark:text-blue-400" />
              老师派发考卷
            </h2>
            <span className="text-xs text-slate-400 tabular-nums">
              {teacherAssigned.length} 场
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {teacherAssigned.map((exam) => (
              <ExamCard
                key={exam.id}
                exam={exam}
                pinned
                onStart={(id) => navigate(`/exams/${id}/run`)}
              />
            ))}
          </div>
        </section>
      )}

      {/* Main Section 2: AI Smart Personalized Exam Generator */}
      <section
        data-testid="smart-exam-generator"
        className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6 space-y-5"
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 text-[11px] font-semibold">
                <Sparkles className="w-3 h-3" />
                AI 智能模拟考
              </span>
              {center?.recommended_level_label && (
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  当前水平推荐：
                  <strong className="text-slate-800 dark:text-slate-100">
                    {center.recommended_level_label}
                  </strong>
                </span>
              )}
            </div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-white">
              {activePreset ? activePreset.name : '个人专属仿真模拟卷'}
            </h1>
            {activePreset && (
              <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                <span className="inline-flex items-center gap-1">
                  <Clock className="w-3.5 h-3.5" />
                  {activePreset.duration_minutes} 分钟
                </span>
                <span>满分 {activePreset.total_score} 分</span>
                <span>{activePreset.structure_summary}</span>
                <span>
                  合格 {activePreset.pass_line} / 优奖 {activePreset.award_line}
                </span>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            {center?.presets && center.presets.length > 0 && (
              <select
                aria-label="选择模拟考级别"
                value={selectedLevel}
                onChange={(e) => setSelectedLevel(e.target.value)}
                className="h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-semibold text-slate-700 dark:text-slate-200 focus:outline-none focus:border-blue-500"
              >
                {center.presets.map((p) => (
                  <option key={p.exam_level} value={p.exam_level}>
                    {p.name} ({p.duration_minutes}分)
                    {p.exam_level === center.recommended_level ? ' · 推荐' : ''}
                  </option>
                ))}
              </select>
            )}

            <button
              type="button"
              disabled={generating}
              onClick={() => void handleSmartGenerate()}
              className="h-10 px-5 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-sm font-semibold inline-flex items-center gap-2 shadow-sm transition-colors"
            >
              <Sparkles className="w-4 h-4" />
              {generating ? '正在抽题组卷...' : '生成我的专属智能考卷'}
            </button>
          </div>
        </div>
      </section>

      {/* Section 3: My Generated Smart Exams */}
      <section data-testid="my-smart-exams" className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <Award className="w-4 h-4 text-slate-500" />
            我的智能模拟卷记录
          </h2>
          <span className="text-xs text-slate-400 tabular-nums">{mySmartExams.length} 场</span>
        </div>

        {mySmartExams.length === 0 ? (
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 py-12 text-center text-xs text-slate-400">
            点击上方「生成我的专属智能考卷」，系统将按你当前薄弱点生成一套零重复仿真模拟卷
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {mySmartExams.map((exam) => (
              <ExamCard
                key={exam.id}
                exam={exam}
                onStart={(id) => navigate(`/exams/${id}/run`)}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  );
};

export default StudentExamPage;
