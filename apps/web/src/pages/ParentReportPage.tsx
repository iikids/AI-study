import React, { lazy, Suspense, useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import {
  AlertTriangle,
  Award,
  BookOpen,
  Flame,
  GraduationCap,
  ShieldAlert,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { PublicParentReport } from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';
import { ExamReadinessCard } from '@/components/ExamReadinessCard';

const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

/**
 * Public Zero-Auth Read-Only Parent Learning Report Card (`/parent-report/:token`).
 */
export const ParentReportPage: React.FC = () => {
  const { token } = useParams<{ token: string }>();
  const [report, setReport] = useState<PublicParentReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let active = true;
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    api
      .getPublicParentReport(token)
      .then((res) => {
        if (active) setReport(res);
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof ApiError) {
          setErrorStatus(err.status);
          setErrorMessage(err.message);
        } else {
          setErrorMessage('学情报告加载失败');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token]);

  if (loading) return <PageLoader />;

  if (!report) {
    return (
      <div className="min-h-screen bg-[var(--surface-canvas)] flex items-center justify-center p-6">
        <div className="max-w-sm w-full rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-card p-8 text-center space-y-3">
          <div className="w-11 h-11 rounded-full bg-amber-50 dark:bg-amber-950/50 text-amber-600 dark:text-amber-400 flex items-center justify-center mx-auto">
            <ShieldAlert className="w-5 h-5" />
          </div>
          <h1 className="text-base font-bold text-slate-900 dark:text-white">
            {errorStatus === 410 ? '学情报告链接已过期或已撤销' : '学情报告链接无效'}
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {errorMessage || '请联系授课老师重新生成家长学情报告链接'}
          </p>
        </div>
      </div>
    );
  }

  const {
    student,
    radar_5dim,
    curriculum_progress,
    recent_exams,
    pitfall_checklist,
    bootcamp_readiness,
    exam_readiness,
  } = report;

  return (
    <div className="min-h-screen bg-[var(--surface-canvas)] text-[var(--text-primary)] py-8 px-6">
      <div className="max-w-5xl mx-auto space-y-5">
        {/* Clean Brand + Student Identity Header */}
        <header className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="w-11 h-11 rounded-xl bg-blue-600 flex items-center justify-center text-white shadow-sm shrink-0">
              <GraduationCap className="w-6 h-6" />
            </div>
            <div>
              <div className="text-xs font-semibold text-blue-600 dark:text-blue-400">
                智竞学堂 · 家长专属学情报告
              </div>
              <h1 className="text-xl font-bold text-slate-900 dark:text-white mt-0.5">
                {student.display_name}
              </h1>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                {student.stage_label}
                {student.campus_name ? ` · ${student.campus_name}` : ''}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <div className="px-4 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/70 text-right">
              <div className="text-[11px] text-slate-400">综合能力分 (OI Rating)</div>
              <div className="text-xl font-bold font-mono text-slate-900 dark:text-white tabular-nums">
                {student.oi_rating}
              </div>
            </div>
            <div className="px-4 py-2.5 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/40 text-right">
              <div className="text-[11px] text-emerald-700 dark:text-emerald-300">大纲掌握</div>
              <div className="text-xl font-bold font-mono text-emerald-700 dark:text-emerald-300 tabular-nums">
                {curriculum_progress.mastered_nodes}/{curriculum_progress.total_nodes}
              </div>
            </div>
          </div>
        </header>

        {/* Bootcamp Award Readiness (if active) */}
        {bootcamp_readiness && (
          <section className="rounded-2xl bg-white dark:bg-slate-900 border border-amber-200/90 dark:border-amber-900/60 shadow-card p-5 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Flame className="w-4 h-4 text-amber-500" />
                <span>{bootcamp_readiness.bootcamp_name || bootcamp_readiness.name || '集训冲刺营'}</span>
                {bootcamp_readiness.tier && (
                  <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px]">
                    {bootcamp_readiness.tier} 班
                  </span>
                )}
              </div>
              {bootcamp_readiness.sub_goal && (
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  阶段目标：{bootcamp_readiness.sub_goal}
                </div>
              )}
            </div>
            <div className="text-right">
              <div className="text-[11px] text-slate-400">拿奖达成度</div>
              <div className="text-2xl font-bold font-mono text-amber-600 dark:text-amber-400 tabular-nums">
                {Math.round(bootcamp_readiness.award_readiness)}%
              </div>
            </div>
          </section>
        )}

        {/* Real-Time Competition Exam Readiness Summary */}
        {exam_readiness && (
          <ExamReadinessCard data={exam_readiness} compact readOnly />
        )}

        {/* Row: 5-Dim Radar + 6-Phase 68-Node Progress */}
        <div className="grid grid-cols-1 md:grid-cols-12 gap-5">
          <section className="md:col-span-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white mb-2">
              五维竞赛能力画像
            </h2>
            <Suspense fallback={<PageLoader compact />}>
              <MasteryRadarChart data={radar_5dim || []} height={240} />
            </Suspense>
          </section>

          <section className="md:col-span-7 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 space-y-3.5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                <BookOpen className="w-4 h-4 text-blue-600" />
                68 知识点分阶段进度
              </h2>
              <span className="text-xs font-mono font-semibold text-blue-600 tabular-nums">
                总进度 {Math.round(curriculum_progress.overall_pct)}%
              </span>
            </div>

            <div className="space-y-2.5">
              {(curriculum_progress.phases || []).map((p) => {
                const pct =
                  p.total_nodes > 0
                    ? Math.round((p.mastered_nodes / p.total_nodes) * 100)
                    : 0;
                return (
                  <div key={p.phase} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-800 dark:text-slate-200 truncate">
                        {p.title}
                      </span>
                      <span className="font-mono text-slate-500 tabular-nums shrink-0 ml-2">
                        {p.mastered_nodes}/{p.total_nodes} ({pct}%)
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                      <div
                        className={`h-full rounded-full ${
                          pct >= 80 ? 'bg-emerald-500' : 'bg-blue-600'
                        }`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        </div>

        {/* Row: Recent Exams + Personal Pitfalls */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center gap-1.5 text-sm font-bold text-slate-900 dark:text-white">
              <Award className="w-4 h-4 text-blue-600" />
              近期测评与模考记录
            </div>
            {!recent_exams || recent_exams.length === 0 ? (
              <div className="py-10 text-center text-xs text-slate-400">暂无测评模考记录</div>
            ) : (
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {recent_exams.slice(0, 6).map((ex, idx) => (
                  <div
                    key={idx}
                    className="px-5 py-3 flex items-center justify-between gap-3 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-slate-800 dark:text-slate-100 truncate">
                        {ex.exam_title || ex.title || '综合测评'}
                      </div>
                      {(ex.date || ex.submitted_at) && (
                        <div className="text-[11px] text-slate-400 mt-0.5 tabular-nums">
                          {new Date((ex.date || ex.submitted_at)!).toLocaleDateString('zh-CN')}
                        </div>
                      )}
                    </div>
                    <div className="font-mono font-bold text-slate-900 dark:text-white tabular-nums shrink-0">
                      {ex.score} / {ex.max_score}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center gap-1.5 text-sm font-bold text-slate-900 dark:text-white">
              <AlertTriangle className="w-4 h-4 text-amber-500" />
              考前高频避坑清单
            </div>
            {!pitfall_checklist || pitfall_checklist.length === 0 ? (
              <div className="py-10 text-center text-xs text-slate-400">暂无高频易错项记录</div>
            ) : (
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {pitfall_checklist.map((item) => (
                  <div key={item.tag} className="px-5 py-3 space-y-1 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-900 dark:text-white">
                        {item.label}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 font-bold tabular-nums">
                        {item.count} 次
                      </span>
                    </div>
                    <div className="text-slate-500 dark:text-slate-400 leading-relaxed">
                      {item.advice}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Footer */}
        <footer className="text-center text-[11px] text-slate-400 pt-2 tabular-nums">
          报告生成时间：{new Date(report.generated_at).toLocaleString('zh-CN')} · 链接有效期至{' '}
          {new Date(report.expires_at).toLocaleDateString('zh-CN')}
        </footer>
      </div>
    </div>
  );
};

export default ParentReportPage;
