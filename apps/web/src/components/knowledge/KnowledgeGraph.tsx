"use client";

import type { KnowledgeGraph as KnowledgeGraphData } from "@/lib/knowledge";

// 知识库关系图谱（CR-20261222-383）：以纯 SVG 呈现笔记与 [[双链]] 构成的有向网络。
// 布局由 lib/knowledge.ts 的确定性力导向算法生成（不依赖随机数），点击节点打开对应笔记。

const VIEW_WIDTH = 820;
const VIEW_HEIGHT = 520;

function truncateLabel(title: string, max = 16): string {
  if (title.length <= max) return title;
  return `${title.slice(0, max - 1)}…`;
}

export default function KnowledgeGraph({
  graph,
  selectedId,
  onSelect,
}: {
  graph: KnowledgeGraphData;
  selectedId: string;
  onSelect: (noteId: string) => void;
}) {
  if (graph.nodes.length === 0) {
    return (
      <div className="rounded-card border border-dashed border-line px-4 py-12 text-center">
        <p className="text-sm text-ink">还没有可展示的笔记节点。</p>
        <p className="mt-1 text-xs text-ink-muted">
          在「笔记」中新建或导入内容后，关系图会自动生成。
        </p>
      </div>
    );
  }

  const neighbors = new Map<string, Set<string>>();
  const edges = graph.edges.filter((edge) => {
    if (!edge.source || !edge.target || edge.source === edge.target) return false;
    if (!neighbors.has(edge.source)) neighbors.set(edge.source, new Set());
    if (!neighbors.has(edge.target)) neighbors.set(edge.target, new Set());
    neighbors.get(edge.source)?.add(edge.target);
    neighbors.get(edge.target)?.add(edge.source);
    return true;
  });

  return (
    <div className="overflow-x-auto">
      <svg
        viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
        role="img"
        aria-label={`知识关系图谱：${graph.nodes.length} 篇笔记，${edges.length} 条双链`}
        className="h-auto w-full min-w-[620px] rounded-control bg-paper/60"
      >
        <defs>
          <marker
            id="knowledge-graph-arrow"
            viewBox="0 0 8 8"
            refX="7"
            refY="4"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M0 1 L7 4 L0 7 z" fill="var(--ink-muted)" opacity="0.55" />
          </marker>
        </defs>
        {edges.map((edge, index) => {
          const source = graph.nodes.find((node) => node.id === edge.source);
          const target = graph.nodes.find((node) => node.id === edge.target);
          if (!source || !target) return null;
          const active = selectedId === edge.source || selectedId === edge.target;
          return (
            <line
              key={`edge-${edge.source}-${edge.target}-${index}`}
              x1={source.x}
              y1={source.y}
              x2={target.x}
              y2={target.y}
              stroke={active ? "var(--accent)" : "var(--ink-muted)"}
              strokeOpacity={active ? 0.55 : 0.22}
              strokeWidth={active ? 1.4 : 1}
              markerEnd="url(#knowledge-graph-arrow)"
            />
          );
        })}
        {graph.nodes.map((node) => {
          const selected = node.id === selectedId;
          const neighbor = selectedId ? neighbors.get(selectedId)?.has(node.id) ?? false : false;
          const dim = Boolean(selectedId) && !selected && !neighbor;
          const radius = 6 + Math.min(6, node.degree) * 0.85;
          const label = truncateLabel(node.title);
          return (
            <g
              key={node.id}
              role="link"
              tabIndex={0}
              aria-label={`打开笔记 ${node.title}`}
              onClick={() => onSelect(node.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect(node.id);
                }
              }}
              className="cursor-pointer outline-none"
              opacity={dim ? 0.32 : 1}
            >
              <circle cx={node.x} cy={node.y} r={radius + 8} fill="transparent" />
              {selected ? (
                <circle
                  cx={node.x}
                  cy={node.y}
                  r={radius + 5}
                  fill="none"
                  stroke="var(--gold)"
                  strokeWidth="1.4"
                  strokeDasharray="3 3"
                />
              ) : null}
              <circle
                cx={node.x}
                cy={node.y}
                r={radius}
                fill={selected ? "var(--accent)" : "var(--surface)"}
                stroke={selected ? "var(--accent)" : "var(--accent)"}
                strokeWidth={selected ? 2 : 1.6}
                className="transition-opacity duration-150"
              />
              {selected ? (
                <circle cx={node.x} cy={node.y} r={Math.max(1.6, radius * 0.22)} fill="var(--paper)" />
              ) : null}
              <text
                x={node.x + radius + 6}
                y={node.y + 4}
                fontSize="12"
                fontWeight={selected ? 600 : 400}
                fill={selected ? "var(--ink)" : "var(--ink)"}
                stroke="var(--surface)"
                strokeWidth="3"
                paintOrder="stroke"
                className="pointer-events-none select-none font-sans"
              >
                {label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
