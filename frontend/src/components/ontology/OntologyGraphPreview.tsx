import { useMemo } from "react"
import dagre from "@dagrejs/dagre"
import type { Ontology } from "@/schemas/ontology"

const NODE_W = 140
const NODE_H = 40

export function OntologyGraphPreview({
  ontology,
  onSelectEntity,
  onSelectRelationship,
}: {
  ontology: Ontology
  onSelectEntity?: (name: string) => void
  onSelectRelationship?: (name: string) => void
}) {
  const layout = useMemo(() => {
    const g = new dagre.graphlib.Graph()
    g.setGraph({ rankdir: "LR", nodesep: 40, ranksep: 80 })
    g.setDefaultEdgeLabel(() => ({}))
    for (const entity of ontology.entities) {
      g.setNode(entity.name, { width: NODE_W, height: NODE_H })
    }
    ontology.relationships.forEach((rel, i) => {
      if (g.hasNode(rel.from) && g.hasNode(rel.to)) {
        g.setEdge(rel.from, rel.to, { name: rel.name, index: i })
      }
    })
    dagre.layout(g)
    const graph = g.graph()
    return {
      width: Math.max(graph.width ?? 320, 320),
      height: Math.max(graph.height ?? 180, 180),
      nodes: ontology.entities.map((entity) => ({ name: entity.name, ...g.node(entity.name) })),
      edges: ontology.relationships
        .filter((rel) => g.hasNode(rel.from) && g.hasNode(rel.to))
        .map((rel) => {
          const edge = g.edge(rel.from, rel.to)
          return { ...rel, points: edge?.points ?? [] }
        }),
    }
  }, [ontology])

  if (ontology.entities.length === 0) {
    return <p className="text-muted-foreground">표시할 엔티티가 없습니다</p>
  }

  return (
    <svg role="img" aria-label="온톨로지 그래프" width={layout.width} height={layout.height} className="max-w-full rounded-lg border">
      {layout.edges.map((edge) => {
        const points = edge.points.map((p: { x: number; y: number }) => `${p.x},${p.y}`).join(" ")
        const mid = edge.points[Math.floor(edge.points.length / 2)] ?? { x: 0, y: 0 }
        return (
          <g key={`${edge.name}-${edge.from}-${edge.to}`}>
            <polyline points={points} fill="none" stroke="currentColor" markerEnd="url(#arrow)" />
            <text x={mid.x} y={mid.y - 6} className="fill-current text-[10px]">
              {edge.name}
            </text>
            <foreignObject x={mid.x - 40} y={mid.y} width={80} height={24}>
              <button type="button" className="text-xs underline" onClick={() => onSelectRelationship?.(edge.name)}>
                {edge.name}
              </button>
            </foreignObject>
          </g>
        )
      })}
      {layout.nodes.map((node) => (
        <g key={node.name} transform={`translate(${(node.x ?? 0) - NODE_W / 2}, ${(node.y ?? 0) - NODE_H / 2})`}>
          <rect width={NODE_W} height={NODE_H} rx={8} className="fill-muted stroke-border" />
          <foreignObject width={NODE_W} height={NODE_H}>
            <button type="button" className="h-full w-full text-sm" onClick={() => onSelectEntity?.(node.name)}>
              {node.name}
            </button>
          </foreignObject>
        </g>
      ))}
      <defs>
        <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
          <path d="M0,0 L0,6 L6,3 z" fill="currentColor" />
        </marker>
      </defs>
    </svg>
  )
}
