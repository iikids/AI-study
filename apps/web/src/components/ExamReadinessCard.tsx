import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Award,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Sparkles,
  TrendingUp,
} from 'lucide-react';
import type { ExamReadinessItem, ExamReadinessResponse } from '@/types/api';

interface ExamReadinessCardProps {
  data: ExamReadinessResponse;
  /** Compact mode for Teacher drawer & Parent report */
  compact?: boolean;
  /** Hides interactive student jump/mock links (used in Teacher & Parent portals) */
  readOnly?: boolean;
  /** V7 breathable mode: shows 1 primary target + up to 2 boost nodes by default, with optional radar slot inside expanded drawer */
  singlePrimaryMode?: boolean;
  maxBoostNodes?: number;
  expandedExtra?: React.ReactNode;
  title?: string;
  expandLabel?: string;
  onStartNode?: (nodeId: string, lessonId?: string | null) => void;
}

const STATUS_BADGE_MAP: Record<string, string> = {
  strong: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border-emerald-200/80 dark:border-emerald-900',
  first_prize: 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300 border-blue-200/80 dark:border-blue-900',
  skip: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border-indigo-200/80 dark:border-indigo-900',
  pass: 'bg-sky-50 text-sky-700 dark:bg-sky-950/60 dark:text-sky-300 border-sky-200/80 dark:border-sky-900',
  building: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700',
};

const ExamScoreGauge: React.FC<{
  item: ExamReadinessItem;
  compact?: boolean;
  readOnly?: boolean;
}> = ({ item, compact = false, readOnly = false }) => {
  if (item.estimate_ready === false) {
    return (
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-4">
        <h3 className="text-sm font-semibold text-slate-900 dark:text-white">{item.exam_name}</h3>
        <p className="mt-1 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
          {item.calibration_hint || '先练几道题，等有更多记录再估分。'}
        </p>
      </div>
    );
  }
  const full = Math.max(1, Number.isFinite(item.full_score) ? item.full_score : 100);
  const est = Number.isFinite(item.estimated_score) ? item.estimated_score : 0;
  const low = Number.isFinite(item.score_low) ? item.score_low : Math.max(0, est - 6);
  const high = Number.isFinite(item.score_high) ? item.score_high : Math.min(full, est + 6);
  const covPct = Number.isFinite(item.coverage_pct)
    ? item.coverage_pct
    : item.total_nodes > 0
      ? (item.mastered_nodes / item.total_nodes) * 100
      : 0;
  const scorePct = Math.min(100, Math.max(0, (est / full) * 100));
  const lowPct = Math.min(100, Math.max(0, (low / full) * 100));
  const highPct = Math.min(100, Math.max(lowPct, (high / full) * 100));

  const thresholds = [
    item.pass_line != null ? { label: '合格', value: item.pass_line, color: 'bg-amber-400' } : null,
    item.skip_line != null ? { label: '跳级', value: item.skip_line, color: 'bg-indigo-400' } : null,
    item.first_prize_line != null
      ? { label: '一等', value: item.first_prize_line, color: 'bg-blue-500' }
      : null,
    item.strong_province_line != null
      ? { label: '强省', value: item.strong_province_line, color: 'bg-emerald-500' }
      : null,
  ].filter(Boolean) as Array<{ label: string; value: number; color: string }>;

  const badgeCls = STATUS_BADGE_MAP[item.status_level] || STATUS_BADGE_MAP.building;

  return (
    <div
      className={`rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/50 ${
        compact ? 'p-3.5 space-y-2.5' : 'p-4.5 space-y-3'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-sm font-bold text-slate-900 dark:text-white">
              {item.exam_name}
            </span>
            {item.status_label && (
              <span className={`px-2 py-0.5 rounded-md border text-[11px] font-semibold ${badgeCls}`}>
                {item.status_label}
              </span>
            )}
          </div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 tabular-nums">
            练过 {Math.round(covPct)}% 的考点，已掌握 {item.mastered_nodes ?? 0}/{item.total_nodes ?? 0} 节
            {item.calibrated_by_mock && item.mock_score != null
              ? ` · 上次模拟考 ${item.mock_score} 分`
              : ''}
          </div>
        </div>

        <div className="text-right shrink-0 tabular-nums">
          <div className="flex items-baseline justify-end gap-1">
            <span className="text-2xl font-extrabold font-mono text-slate-900 dark:text-white leading-none">
              {Math.round(est)}
            </span>
            <span className="text-xs font-mono text-slate-400">/ {full}</span>
          </div>
          <div className="text-[11px] font-mono text-slate-400 mt-0.5">
            区间 {Math.round(low)}–{Math.round(high)}
          </div>
        </div>
      </div>

      {/* Progress Bar with Official Threshold Markers */}
      <div className="space-y-1.5">
        <div className="relative h-2.5 rounded-full bg-slate-200/80 dark:bg-slate-800 overflow-visible">
          {/* Score confidence band */}
          <div
            className="absolute top-0 bottom-0 rounded-full bg-blue-200/80 dark:bg-blue-900/60"
            style={{ left: `${lowPct}%`, width: `${Math.max(2, highPct - lowPct)}%` }}
          />
          {/* Main estimated score bar */}
          <div
            className="absolute top-0 bottom-0 left-0 rounded-full bg-blue-600 dark:bg-sky-400 transition-all duration-300"
            style={{ width: `${scorePct}%` }}
          />
          {/* Official score line ticks */}
          {thresholds.map((th) => {
            const pct = Math.min(100, Math.max(0, (th.value / full) * 100));
            return (
              <div
                key={th.label}
                style={{ left: `${pct}%` }}
                title={`${th.label}线 ${th.value} 分`}
                className={`absolute -top-1 -bottom-1 w-0.5 ${th.color} rounded-full`}
              />
            );
          })}
        </div>

        {thresholds.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
            <div className="flex flex-wrap items-center gap-3">
              {thresholds.map((th) => (
                <span key={th.label} className="inline-flex items-center gap-1">
                  <span className={`w-1.5 h-1.5 rounded-full ${th.color}`} />
                  {th.label} {th.value}
                </span>
              ))}
            </div>
            {!item.calibrated_by_mock && !readOnly && (
              <Link
                to="/student/exam"
                className="text-blue-600 dark:text-blue-400 hover:underline font-medium"
              >
                试试模拟考 →
              </Link>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export const ExamReadinessCard: React.FC<ExamReadinessCardProps> = ({
  data,
  compact = false,
  readOnly = false,
  singlePrimaryMode = false,
  maxBoostNodes,
  expandedExtra,
  title,
  expandLabel,
  onStartNode,
}) => {
  const [expanded, setExpanded] = useState(false);

  const rawPrimary =
    data.primary_targets && data.primary_targets.length > 0
      ? data.primary_targets
      : (data.exams || []).slice(0, 2);
  const primaryTargets = singlePrimaryMode ? rawPrimary.slice(0, 1) : rawPrimary;
  const allExams = data.exams || [];
  const boostLimit = maxBoostNodes ?? (singlePrimaryMode ? 2 : 3);
  const boostNodes = (data.top_boost_nodes || []).slice(0, boostLimit);
  const canExpand = Boolean(expandedExtra) || allExams.length > primaryTargets.length;

  return (
    <section
      data-testid="exam-readiness-card"
      className={`rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card ${
        compact ? 'p-4 space-y-3.5' : 'p-6 space-y-4'
      }`}
    >
      {/* Clean Header */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-lg bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-sky-400 flex items-center justify-center shrink-0">
            <Award className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">
              {title || '备考进度'}
            </h2>
            {primaryTargets.some((item) => item.estimate_ready !== false) && data.current_phase_benchmark?.label && (
              <div className="text-xs text-slate-500 dark:text-slate-400 truncate">
                阶段目标：{data.current_phase_benchmark.label}
              </div>
            )}
          </div>
        </div>

        {canExpand && (
          <button
            type="button"
            data-testid="exam-readiness-expand-btn"
            onClick={() => setExpanded((v) => !v)}
            className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1 shrink-0"
          >
            <span>
              {expanded
                ? '收起详情'
                : expandLabel || `查看全部 ${allExams.length} 项赛事`}
            </span>
            {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>
        )}
      </div>

      {/* Primary Target Gauges (1-2 Focused Competitions) */}
      <div
        className={`grid gap-3.5 ${
          compact || primaryTargets.length === 1
            ? 'grid-cols-1'
            : 'grid-cols-1 lg:grid-cols-2'
        }`}
      >
        {primaryTargets.map((item) => (
          <ExamScoreGauge key={item.exam_code} item={item} compact={compact} readOnly={readOnly} />
        ))}
      </div>

      {/* Top-3 Highest-ROI Score Boost Nodes */}
      {boostNodes.length > 0 && (
        <div className="pt-1 space-y-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300">
            <TrendingUp className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
            <span>可以先练这些</span>
          </div>
          <div
            className={`grid gap-2.5 ${
              compact
                ? 'grid-cols-1'
                : boostNodes.length <= 2
                ? 'grid-cols-1 md:grid-cols-2'
                : 'grid-cols-1 md:grid-cols-3'
            }`}
          >
            {boostNodes.map((node) => {
              const inner = (
                <div className="flex items-center justify-between gap-2 w-full">
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-900 dark:text-slate-100 truncate">
                      {node.node_title || (node as { title?: string }).title || node.node_code}
                    </div>
                    <div className="text-[11px] text-slate-400 truncate mt-0.5 tabular-nums">
                      {node.exam_value_tag || `${node.target_exam_name} · 掌握 ${Math.round(node.current_mastery)}%`}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {allExams.some((ex) => ex.exam_code === node.target_exam_code && ex.estimate_ready !== false) && (
                      <span className="text-xs font-medium text-emerald-700 dark:text-emerald-300">
                        预计可提高 {Math.round(node.estimated_gain)} 分
                      </span>
                    )}
                    {!readOnly && <ArrowRight className="w-3.5 h-3.5 text-slate-400" />}
                  </div>
                </div>
              );

              if (readOnly) {
                return (
                  <div
                    key={node.node_id}
                    className="px-3.5 py-2.5 rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40"
                  >
                    {inner}
                  </div>
                );
              }

              if (onStartNode) {
                return (
                  <button
                    key={node.node_id}
                    type="button"
                    onClick={() => onStartNode(node.node_id, node.lesson_id)}
                    className="px-3.5 py-2.5 rounded-xl border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-950/40 hover:border-blue-500 text-left transition-colors"
                  >
                    {inner}
                  </button>
                );
              }

              return (
                <Link
                  key={node.node_id}
                  to={`/student/learn?node=${encodeURIComponent(node.node_id)}`}
                  className="px-3.5 py-2.5 rounded-xl border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-950/40 hover:border-blue-500 transition-colors"
                >
                  {inner}
                </Link>
              );
            })}
          </div>
        </div>
      )}

      {/* Expandable Radar + Full 12-Exam Score Coordinate Table */}
      {expanded && (
        <div
          data-testid="exam-readiness-expanded-panel"
          className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-4"
        >
          {expandedExtra}

          {allExams.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-400">
                    <th className="py-2 pr-3 font-medium">赛事等级</th>
                    <th className="py-2 px-3 font-medium text-right">当前预估</th>
                    <th className="py-2 px-3 font-medium text-right">官方分数线</th>
                    <th className="py-2 px-3 font-medium text-right">考点覆盖</th>
                    <th className="py-2 pl-3 font-medium text-right">达标状态</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
                  {allExams.map((ex) => {
                    const badgeCls = STATUS_BADGE_MAP[ex.status_level] || STATUS_BADGE_MAP.building;
                    const exFull = Math.max(1, Number.isFinite(ex.full_score) ? ex.full_score : 100);
                    const exEst = Number.isFinite(ex.estimated_score) ? ex.estimated_score : 0;
                    const exLow = Number.isFinite(ex.score_low) ? ex.score_low : Math.max(0, exEst - 6);
                    const exHigh = Number.isFinite(ex.score_high)
                      ? ex.score_high
                      : Math.min(exFull, exEst + 6);
                    const exCov = Number.isFinite(ex.coverage_pct)
                      ? ex.coverage_pct
                      : ex.total_nodes > 0
                        ? (ex.mastered_nodes / ex.total_nodes) * 100
                        : 0;
                    const linesText = [
                      ex.pass_line != null ? `合格 ${ex.pass_line}` : null,
                      ex.skip_line != null ? `跳级 ${ex.skip_line}` : null,
                      ex.first_prize_line != null ? `一等 ${ex.first_prize_line}` : null,
                      ex.strong_province_line != null ? `强省 ${ex.strong_province_line}` : null,
                    ]
                      .filter(Boolean)
                      .join(' / ');
                    return (
                      <tr key={ex.exam_code} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30">
                        <td className="py-2.5 pr-3 font-semibold text-slate-800 dark:text-slate-100 whitespace-nowrap">
                          <span className="inline-flex items-center gap-1.5">
                            {ex.calibrated_by_mock ? (
                              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                            ) : (
                              <Sparkles className="w-3.5 h-3.5 text-slate-300 dark:text-slate-600 shrink-0" />
                            )}
                            {ex.exam_name}
                          </span>
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono tabular-nums whitespace-nowrap">
                          {ex.estimate_ready === false ? '暂不估分' : (
                            <>
                              <span className="font-bold text-slate-900 dark:text-white">{Math.round(exEst)}</span>
                              <span className="text-slate-400"> / {exFull}</span>
                              <span className="text-[11px] text-slate-400 ml-1">
                                ({Math.round(exLow)}–{Math.round(exHigh)})
                              </span>
                            </>
                          )}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono text-[11px] text-slate-500 dark:text-slate-400 whitespace-nowrap">
                          {linesText || '—'}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono text-slate-600 dark:text-slate-300 tabular-nums whitespace-nowrap">
                          {Math.round(exCov)}%
                        </td>
                        <td className="py-2.5 pl-3 text-right whitespace-nowrap">
                          <span className={`px-2 py-0.5 rounded border text-[11px] font-semibold ${badgeCls}`}>
                            {ex.status_label || '夯实基础'}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
};

export default ExamReadinessCard;
