import React, { memo, useMemo } from 'react';
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { KnowledgeEdge, KnowledgeNodeWithMastery } from '@/types/api';
import { useThemeStore } from '@/stores/themeStore';

interface MasteryNodeData extends Record<string, unknown> {
  item: KnowledgeNodeWithMastery;
  selected: boolean;
}

const STATUS_STYLE: Record<
  string,
  { border: string; bar: string; badge: string; label: string }
> = {
  unstarted: {
    border: 'border-slate-200 dark:border-slate-700',
    bar: 'bg-slate-300 dark:bg-slate-600',
    badge: 'text-slate-500 bg-slate-100 dark:bg-slate-800 dark:text-slate-400',
    label: '未学',
  },
  weak: {
    border: 'border-red-300 dark:border-red-800',
    bar: 'bg-red-500',
    badge: 'text-red-700 bg-red-50 dark:bg-red-950/70 dark:text-red-300',
    label: '薄弱',
  },
  learning: {
    border: 'border-amber-300 dark:border-amber-800',
    bar: 'bg-amber-500',
    badge: 'text-amber-700 bg-amber-50 dark:bg-amber-950/70 dark:text-amber-300',
    label: '进阶',
  },
  mastered: {
    border: 'border-emerald-300 dark:border-emerald-800',
    bar: 'bg-emerald-500',
    badge: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950/70 dark:text-emerald-300',
    label: '掌握',
  },
};

const MasteryNodeComponent: React.FC<NodeProps<Node<MasteryNodeData>>> = memo(
  ({ data }) => {
    const { item, selected } = data;
    const style = STATUS_STYLE[item.status] || STATUS_STYLE.unstarted;
    const score = Math.round(item.mastery_score || 0);

    return (
      <div
        className={`w-56 rounded-xl bg-white dark:bg-slate-900 border px-3.5 py-2.5 shadow-card transition-all cursor-pointer ${
          selected
            ? 'border-blue-600 ring-2 ring-blue-500/25 dark:border-blue-400'
            : `${style.border} hover:border-blue-400 dark:hover:border-blue-500`
        }`}
      >
        <Handle
          type="target"
          position={Position.Left}
          className="!w-2 !h-2 !bg-slate-400 !border-none"
        />
        <div className="flex items-center justify-between gap-2 mb-1">
          <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400 truncate">
            {item.category}
          </span>
          <span className={`text-[11px] font-semibold px-1.5 py-0.5 rounded tabular-nums ${style.badge}`}>
            {score}%
          </span>
        </div>
        <div className="text-sm font-semibold text-slate-900 dark:text-slate-100 leading-snug line-clamp-2">
          {item.title}
        </div>
        <div className="mt-2 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
          <div
            className={`h-full rounded-full transition-all ${style.bar}`}
            style={{ width: `${Math.max(4, Math.min(100, score))}%` }}
          />
        </div>
        <div className="mt-1.5 flex items-center justify-between text-[11px] text-slate-400 dark:text-slate-500 tabular-nums">
          <span>
            {item.lesson_count} 精学 · {item.problem_count} 题
          </span>
          <span>L{item.difficulty}</span>
        </div>
        <Handle
          type="source"
          position={Position.Right}
          className="!w-2 !h-2 !bg-slate-400 !border-none"
        />
      </div>
    );
  }
);

MasteryNodeComponent.displayName = 'MasteryNodeComponent';

const nodeTypes = {
  mastery: MasteryNodeComponent,
};

function hasBoundingBoxOverlap(items: KnowledgeNodeWithMastery[]): boolean {
  for (let i = 0; i < items.length; i += 1) {
    const a = items[i];
    for (let j = i + 1; j < items.length; j += 1) {
      const b = items[j];
      if (
        Math.abs(a.position_x - b.position_x) < 250 &&
        Math.abs(a.position_y - b.position_y) < 130
      ) {
        return true;
      }
    }
  }
  return false;
}

function computeAutoLayout(
  items: KnowledgeNodeWithMastery[],
  edges: KnowledgeEdge[]
): Map<string, { x: number; y: number }> {
  const coords = new Map<string, { x: number; y: number }>();
  const hasGoodCoords =
    items.length > 0 &&
    items.some((n) => n.position_x !== 0 || n.position_y !== 0) &&
    !hasBoundingBoxOverlap(items);

  if (hasGoodCoords) {
    items.forEach((n) => coords.set(n.id, { x: n.position_x, y: n.position_y }));
    return coords;
  }

  // Deterministic topological column layout
  const inDegree = new Map<string, number>();
  const children = new Map<string, string[]>();
  items.forEach((n) => {
    inDegree.set(n.id, 0);
    children.set(n.id, []);
  });
  edges.forEach((e) => {
    if (inDegree.has(e.target_node_id) && children.has(e.source_node_id)) {
      inDegree.set(e.target_node_id, (inDegree.get(e.target_node_id) ?? 0) + 1);
      children.get(e.source_node_id)!.push(e.target_node_id);
    }
  });

  const depth = new Map<string, number>();
  const queue: string[] = [];
  items.forEach((n) => {
    if ((inDegree.get(n.id) ?? 0) === 0) {
      depth.set(n.id, 0);
      queue.push(n.id);
    }
  });

  while (queue.length > 0) {
    const curr = queue.shift()!;
    const d = depth.get(curr) ?? 0;
    for (const next of children.get(curr) ?? []) {
      depth.set(next, Math.max(depth.get(next) ?? 0, d + 1));
      const rem = (inDegree.get(next) ?? 1) - 1;
      inDegree.set(next, rem);
      if (rem <= 0) queue.push(next);
    }
  }

  const columns = new Map<number, KnowledgeNodeWithMastery[]>();
  items.forEach((n) => {
    const col = depth.get(n.id) ?? 0;
    if (!columns.has(col)) columns.set(col, []);
    columns.get(col)!.push(n);
  });

  Array.from(columns.entries())
    .sort(([a], [b]) => a - b)
    .forEach(([col, list]) => {
      list.forEach((n, rowIdx) => {
        coords.set(n.id, { x: col * 290, y: rowIdx * 155 });
      });
    });

  return coords;
}

interface KnowledgeGraphCanvasProps {
  nodes: KnowledgeNodeWithMastery[];
  edges: KnowledgeEdge[];
  selectedNodeId: string | null;
  onSelectNode: (node: KnowledgeNodeWithMastery) => void;
}

export const KnowledgeGraphCanvas: React.FC<KnowledgeGraphCanvasProps> = memo(
  ({ nodes: rawNodes, edges: rawEdges, selectedNodeId, onSelectNode }) => {
    const theme = useThemeStore((s) => s.theme);
    const isDark = theme === 'dark';

    const { flowNodes, flowEdges } = useMemo(() => {
      const coords = computeAutoLayout(rawNodes, rawEdges);
      const fNodes: Node<MasteryNodeData>[] = rawNodes.map((item) => ({
        id: item.id,
        type: 'mastery',
        position: coords.get(item.id) || { x: 0, y: 0 },
        data: { item, selected: item.id === selectedNodeId },
      }));

      const fEdges: Edge[] = rawEdges.map((e) => ({
        id: e.id,
        source: e.source_node_id,
        target: e.target_node_id,
        type: 'smoothstep',
        animated: false,
        style: {
          stroke: isDark ? '#475569' : '#94a3b8',
          strokeWidth: 1.75,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: isDark ? '#64748b' : '#94a3b8',
          width: 16,
          height: 16,
        },
      }));

      return { flowNodes: fNodes, flowEdges: fEdges };
    }, [rawNodes, rawEdges, selectedNodeId, isDark]);

    return (
      <div className="w-full h-full">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.16 }}
          minZoom={0.25}
          maxZoom={1.5}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable
          onNodeClick={(_, node) => {
            const item = (node.data as MasteryNodeData)?.item;
            if (item) onSelectNode(item);
          }}
          proOptions={{ hideAttribution: true }}
        >
          <Background
            color={isDark ? '#1e293b' : '#e2e8f0'}
            gap={20}
            size={1}
          />
          <Controls
            showInteractive={false}
            className="!bg-white dark:!bg-slate-900 !border-slate-200 dark:!border-slate-700 !shadow-card"
          />
        </ReactFlow>
      </div>
    );
  }
);

KnowledgeGraphCanvas.displayName = 'KnowledgeGraphCanvas';

export default KnowledgeGraphCanvas;
