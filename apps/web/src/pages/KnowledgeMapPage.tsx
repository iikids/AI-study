import React, { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { BookOpen, CheckCircle2, Code2, Lock, X, Zap } from 'lucide-react';
import { api } from '@/lib/api';
import type {
  KnowledgeNodeWithMastery,
  NodeDetailResponse,
  TrackGraphResponse,
} from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars, getMasteryTier } from '@/components/ui/StatusBadge';
import { JumpTestModal } from '@/components/JumpTestModal';

const KnowledgeGraphCanvas = lazy(() => import('@/components/KnowledgeGraphCanvas'));

export const KnowledgeMapPage: React.FC = () => {
  const trackCode = useWorkspaceStore((s) => s.trackCode);
  const [searchParams, setSearchParams] = useSearchParams();
  const initialNodeRef = useRef<string | null>(searchParams.get('node'));

  const [graph, setGraph] = useState<TrackGraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(initialNodeRef.current);
  const [nodeDetail, setNodeDetail] = useState<NodeDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [phaseFilter, setPhaseFilter] = useState<number | undefined>(undefined);
  const [jumpModalOpen, setJumpModalOpen] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    setPhaseFilter(undefined);
  }, [trackCode]);

  useEffect(() => {
    if (!trackCode) return;
    let active = true;
    setLoading(true);
    api
      .getTrackGraph(trackCode, phaseFilter !== undefined ? { phase: phaseFilter } : undefined)
      .then((res) => {
        if (!active) return;
        setGraph(res);
        const pendingNodeId = initialNodeRef.current;
        initialNodeRef.current = null;
        if (pendingNodeId && res.nodes.some((n) => n.id === pendingNodeId)) {
          setSelectedNodeId(pendingNodeId);
        } else {
          setSelectedNodeId((prev) =>
            prev && res.nodes.some((n) => n.id === prev) ? prev : null
          );
        }
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [trackCode, phaseFilter, reloadTick]);

  useEffect(() => {
    if (!selectedNodeId) {
      setNodeDetail(null);
      return;
    }
    let active = true;
    setDetailLoading(true);
    api
      .getNodeDetail(selectedNodeId)
      .then((res) => {
        if (active) setNodeDetail(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedNodeId]);

  const handleSelect = (node: KnowledgeNodeWithMastery) => {
    setSelectedNodeId(node.id);
    setSearchParams({ node: node.id }, { replace: true });
  };

  const closePanel = () => {
    setSelectedNodeId(null);
    setSearchParams({}, { replace: true });
  };

  return (
    <div className="relative w-full h-[calc(100vh-3.5rem)] flex overflow-hidden">
      {/* Compact Legend + Phase Filter */}
      <div className="absolute left-4 top-4 z-10 flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-3 px-3 py-1.5 rounded-lg bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-700 shadow-card text-xs text-slate-600 dark:text-slate-300">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-slate-400" />
            未学
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-red-500" />
            薄弱
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-amber-500" />
            进阶
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-emerald-500" />
            掌握
          </span>
        </div>

        {trackCode.startsWith('oi_') && (
          <div className="inline-flex p-0.5 rounded-lg bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-700 shadow-card text-xs">
            <button
              type="button"
              onClick={() => setPhaseFilter(undefined)}
              className={`px-2 py-1 rounded font-medium ${
                phaseFilter === undefined
                  ? 'bg-blue-600 text-white'
                  : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              全部
            </button>
            {[0, 1, 2, 3, 4, 5].map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setPhaseFilter(p)}
                className={`px-2 py-1 rounded font-medium tabular-nums ${
                  phaseFilter === p
                    ? 'bg-blue-600 text-white'
                    : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                P{p}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* DAG Canvas */}
      <div className="relative flex-1 h-full min-w-0">
        <div className="absolute inset-0">
          {loading ? (
            <PageLoader />
          ) : graph && graph.nodes.length > 0 ? (
            <Suspense fallback={<PageLoader />}>
              <KnowledgeGraphCanvas
                nodes={graph.nodes}
                edges={graph.edges}
                selectedNodeId={selectedNodeId}
                onSelectNode={handleSelect}
              />
            </Suspense>
          ) : (
            <div className="h-full flex items-center justify-center text-sm text-slate-400">
              当前赛段暂无知识节点
            </div>
          )}
        </div>
      </div>

      {/* Slide-over Node Detail Panel */}
      {selectedNodeId && (
        <aside className="w-[380px] shrink-0 h-full border-l border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col overflow-hidden">
          {detailLoading || !nodeDetail ? (
            <PageLoader compact />
          ) : (
            <>
              <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 text-xs text-slate-400">
                    <span>{nodeDetail.node.category}</span>
                    <span>·</span>
                    <DifficultyStars level={nodeDetail.node.difficulty} />
                  </div>
                  <h2 className="mt-1 text-base font-bold text-slate-900 dark:text-white leading-snug">
                    {nodeDetail.node.title}
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={closePanel}
                  className="p-1 rounded-md text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                  aria-label="关闭"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">
                {/* Mastery Score */}
                <div className="rounded-lg bg-slate-50 dark:bg-slate-800/60 p-3.5">
                  <div className="flex items-center justify-between text-xs mb-1.5">
                    <span className="text-slate-500 dark:text-slate-400">掌握度</span>
                    <span
                      className={`px-1.5 py-0.5 rounded font-semibold tabular-nums ${
                        getMasteryTier(nodeDetail.node.mastery_score).colorClass
                      }`}
                    >
                      {Math.round(nodeDetail.node.mastery_score)}%
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-blue-600 transition-all"
                      style={{
                        width: `${Math.min(100, Math.max(0, nodeDetail.node.mastery_score))}%`,
                      }}
                    />
                  </div>
                  {nodeDetail.node.summary && (
                    <p className="mt-2.5 text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                      {nodeDetail.node.summary}
                    </p>
                  )}

                  {!nodeDetail.node.unlocked && (
                    <button
                      type="button"
                      onClick={() => setJumpModalOpen(true)}
                      className="mt-3 w-full h-8 rounded-lg border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300 text-xs font-semibold inline-flex items-center justify-center gap-1.5"
                    >
                      <Lock className="w-3.5 h-3.5" />
                      <Zap className="w-3.5 h-3.5" />
                      跳级挑战测解锁
                    </button>
                  )}
                </div>

                {/* Prerequisites */}
                {nodeDetail.prerequisites.length > 0 && (
                  <div>
                    <div className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2">
                      前置知识
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {nodeDetail.prerequisites.map((pre) => (
                        <button
                          key={pre.id}
                          type="button"
                          onClick={() => setSelectedNodeId(pre.id)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs border border-slate-200 dark:border-slate-700 hover:border-blue-400 text-slate-700 dark:text-slate-200"
                        >
                          <span>{pre.title}</span>
                          <span className="text-slate-400 tabular-nums">
                            {Math.round(pre.mastery_score)}%
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Lessons */}
                <div>
                  <div className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2">
                    交互精学
                  </div>
                  {nodeDetail.lessons.length === 0 ? (
                    <div className="text-xs text-slate-400">暂无课件</div>
                  ) : (
                    <div className="space-y-2">
                      {nodeDetail.lessons.map((lesson) => (
                        <Link
                          key={lesson.id}
                          to={`/lessons/${lesson.id}`}
                          className="flex items-center justify-between gap-2 px-3.5 py-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 hover:bg-blue-50/30 dark:hover:bg-blue-950/20 transition-colors"
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <BookOpen className="w-4 h-4 text-blue-600 shrink-0" />
                            <span className="text-xs font-medium text-slate-800 dark:text-slate-100 truncate">
                              {lesson.title}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            {lesson.completed && (
                              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                            )}
                            <span className="text-[11px] text-slate-400 tabular-nums">
                              {lesson.estimated_minutes}m
                            </span>
                          </div>
                        </Link>
                      ))}
                    </div>
                  )}
                </div>

                {/* Problems */}
                <div>
                  <div className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2">
                    分层实操
                  </div>
                  {nodeDetail.problems.length === 0 ? (
                    <div className="text-xs text-slate-400">暂无练习</div>
                  ) : (
                    <div className="space-y-2">
                      {nodeDetail.problems.map((prob) => (
                        <Link
                          key={prob.id}
                          to={`/problems/${prob.id}`}
                          className="flex items-center justify-between gap-2 px-3.5 py-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-blue-500 hover:bg-blue-50/30 dark:hover:bg-blue-950/20 transition-colors"
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <Code2 className="w-4 h-4 text-indigo-500 shrink-0" />
                            <span className="text-xs font-medium text-slate-800 dark:text-slate-100 truncate">
                              {prob.title}
                            </span>
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            <DifficultyStars level={prob.difficulty} />
                            {prob.solved && (
                              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                            )}
                          </div>
                        </Link>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </aside>
      )}

      {jumpModalOpen && nodeDetail && (
        <JumpTestModal
          nodeId={nodeDetail.node.id}
          nodeTitle={nodeDetail.node.title}
          onClose={() => setJumpModalOpen(false)}
          onPassed={() => setReloadTick((t) => t + 1)}
        />
      )}
    </div>
  );
};

export default KnowledgeMapPage;
